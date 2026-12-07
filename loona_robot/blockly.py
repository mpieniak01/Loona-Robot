"""Run the mapped ear LED program over Loona's authenticated LAN session."""

from collections import deque
from contextlib import contextmanager, suppress
from hashlib import sha1
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import socket
from threading import Thread
import time
from zipfile import ZIP_DEFLATED, ZipFile

from . import protocol


ENTER = 1
EXIT = 2
SYNC = 3


class ProgramCancelled(Exception):
    """The pilot operator interrupted the program."""


def ear_lights_archive(enabled):
    code = (
        "# coding=utf-8\n"
        "import module\n"
        "def start():\n"
        "  module_obj = module.Module()\n"
        f"  module_obj.execute_ear_status(0,{int(enabled)})\n"
    )
    name = sha1("".join(code.splitlines()).encode(), usedforsecurity=False).hexdigest() + ".zip"
    archive = BytesIO()
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as files:
        files.writestr("graphical.py", code)
    return name, archive.getvalue()


@contextmanager
def serve_archive(local_ip, robot_ip, name, data):
    path = "/down/downloadFile?fileName=" + name

    class ArchiveRequest(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(2)
            super().setup()

        def send_archive_headers(self):
            if self.path != path:
                self.send_error(404)
                return False
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return True

        def do_HEAD(self):
            self.send_archive_headers()

        def do_GET(self):
            if self.send_archive_headers():
                self.wfile.write(data)

        def log_message(self, _format, *_args):
            pass

    class ArchiveServer(ThreadingHTTPServer):
        address_family = socket.AF_INET6 if ":" in local_ip else socket.AF_INET

        def verify_request(self, _request, client_address):
            return client_address[0] == robot_ip

    host = f"[{local_ip.replace('%', '%25')}]" if ":" in local_ip else local_ip
    try:
        server = ArchiveServer((local_ip, 0), ArchiveRequest)
    except OSError as error:
        raise ValueError(f"Nie udało się udostępnić paczki Blockly w LAN: {error}") from error
    with server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        worker.start()
        try:
            yield f"http://{host}:{server.server_port}{path}"
        finally:
            server.shutdown()
            worker.join()


def run_ear_lights(robot, enabled, *, receive, cancelled, progress):
    local_ip, robot_ip = robot.program_addresses()
    replies = deque()

    def collect(frame):
        if frame.command == protocol.PROGRAM_GAME_MODE:
            replies.append(frame.body)
        elif frame.command == protocol.POSTURE and frame.body.startswith(protocol.int32(60000)):
            raise ProgramCancelled("Loona przerwała program.")
        else:
            receive(frame)
        return bool(replies)

    def wait_for(kind, seconds):
        marker = protocol.int32(kind)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if cancelled():
                raise ProgramCancelled("Przerwano program Blockly.")
            for body in tuple(replies):
                if body.startswith(marker):
                    replies.remove(body)
                    return body[4:]
            if any(body.startswith(protocol.int32(EXIT)) for body in replies):
                raise ValueError("Loona zakończyła tryb Blockly przed potwierdzeniem programu.")
            robot.receive_until(collect, min(0.06, max(0, deadline - time.monotonic())))
        raise ValueError(f"Loona nie odpowiedziała na Blockly 101200/{kind}.")

    with serve_archive(local_ip, robot_ip, *ear_lights_archive(enabled)) as url:
        if cancelled():
            raise ProgramCancelled("Przerwano przed wysłaniem programu Blockly.")
        robot.send(protocol.PROGRAM_GAME_MODE, protocol.int32(ENTER))
        exit_needed = True
        try:
            progress("sent", "Wysłano żądanie wejścia w tryb Blockly.")
            if wait_for(ENTER, 5) != protocol.int32(0):
                exit_needed = False
                raise ValueError("Loona nie przyjęła wejścia w tryb Blockly.")
            if cancelled():
                raise ProgramCancelled("Przerwano przed wysłaniem adresu programu.")
            payload = json.dumps({"url": url}, separators=(",", ":")).replace("=", r"\u003d")
            robot.send(protocol.PROGRAM_GAME_MODE, protocol.int32(SYNC) + payload.encode())
            if wait_for(SYNC, 20) != protocol.int32(0):
                raise ValueError("Loona nie przyjęła paczki Blockly.")
            progress("confirmed", "Loona przyjęła paczkę Blockly.")
            result = wait_for(EXIT, 5)
            exit_needed = False
            if result and result != protocol.int32(0):
                try:
                    parsed = json.loads(result)
                except (ValueError, RecursionError):
                    raise ValueError("Loona zwróciła niepoprawny wynik programu Blockly.") from None
                if not isinstance(parsed, dict) or parsed.get("error"):
                    raise ValueError("Loona zgłosiła błąd programu Blockly.")
        finally:
            if exit_needed:
                with suppress(OSError):
                    robot.send(protocol.PROGRAM_GAME_MODE, protocol.int32(EXIT))
