"""Run packaged Blockly programs over Loona's authenticated LAN session."""

from collections import deque
from contextlib import contextmanager, suppress
from hashlib import md5, sha1, sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import re
import socket
from threading import Thread
import time
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from . import protocol


ENTER = 1
EXIT = 2
SYNC = 3
DOWNLOAD_TIMEOUT = 20
MAX_DISPLAY_BYTES = 8 * 1024 * 1024
DISPLAY_TYPES = ("image/jpeg", "video/mp4")
DISPLAY_TIMEOUT = 20


class InvalidDisplayMedia(ValueError):
    """The uploaded content does not match a supported display format."""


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
    return program_archive(code)


def display_archive(content_type, data):
    if content_type not in DISPLAY_TYPES:
        raise InvalidDisplayMedia("Wybierz plik JPG lub MP4.")
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_DISPLAY_BYTES:
        raise InvalidDisplayMedia("Plik musi mieć od 1 bajtu do 8 MiB.")
    if content_type == "image/jpeg":
        if not (data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")):
            raise InvalidDisplayMedia("Plik nie jest poprawnym JPEG.")
        filename = "display.jpg"
        action = '  module_obj.execute_svg("./display.jpg")\n  time.sleep(2)\n'
    else:
        if not has_mp4_boxes(data):
            raise InvalidDisplayMedia("Plik nie jest poprawnym MP4.")
        filename = "display.mp4"
        action = '  module_obj.play_video("display.mp4",True)\n'
    code = (
        "# coding=utf-8\n"
        "import time\n"
        "import module\n"
        "def start():\n"
        "  module_obj = module.Module()\n"
        + action
    )
    code += f"# asset sha256: {sha256(data).hexdigest()}\n"
    return program_archive(code, (filename, data))


def has_mp4_boxes(data):
    remaining = memoryview(data)
    boxes = set()
    while len(remaining) >= 8:
        size = int.from_bytes(remaining[:4], "big")
        kind = bytes(remaining[4:8])
        header = 8
        if size == 1:
            header = 16
            size = int.from_bytes(remaining[8:16], "big")
        elif size == 0:
            size = len(remaining)
        if not header <= size <= len(remaining):
            return False
        if size > header:
            boxes.add(kind)
        remaining = remaining[size:]
    return not remaining and {b"ftyp", b"moov", b"mdat"} <= boxes


def program_archive(code, asset=None):
    name = sha1("".join(code.splitlines()).encode(), usedforsecurity=False).hexdigest() + ".zip"
    archive = BytesIO()
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as files:
        files.writestr("graphical.py", code)
        if asset:
            filename, data = asset
            files.writestr(filename, data, compress_type=ZIP_STORED)
    return name, archive.getvalue()


@contextmanager
def serve_archive(local_ip, robot_ip, name, data):
    path = "/down/downloadFile?fileName=" + name
    size = len(data)
    etag = md5(data, usedforsecurity=False).hexdigest()

    class ArchiveRequest(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            self.request.settimeout(2)
            super().setup()

        def send_archive(self, *, include_body):
            if self.path != path:
                self.send_error(404)
                return

            start, end = 0, size
            range_header = self.headers.get("Range", "")
            partial = range_header.startswith("bytes=")
            if partial:
                match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", range_header)
                if match is None or not any(match.groups()):
                    self.send_error(416)
                    return
                first, last = match.groups()
                # Hello Loona uses an exclusive end and serves the whole ZIP for suffix requests.
                if first:
                    start = int(first)
                    end = int(last) if last else size
                if start >= size or not start <= end <= size:
                    self.send_error(416)
                    return

            self.request.settimeout(DOWNLOAD_TIMEOUT)
            self.send_response(206 if partial else 200)
            self.send_header("ETag", etag)
            self.send_header("Content-Disposition", "attachment;filename=" + name)
            self.send_header("Accept-Ranges", "bytes")
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(end - start))
            self.end_headers()
            if include_body:
                self.wfile.write(data[start:end])

        def do_HEAD(self):
            self.send_archive(include_body=False)

        def do_GET(self):
            self.send_archive(include_body=True)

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
    run_program(robot, ear_lights_archive(enabled), receive=receive, cancelled=cancelled,
                progress=progress)


def run_program(robot, archive, *, receive, cancelled, progress, execution_timeout=5, leave_pilot=None):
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

    with serve_archive(local_ip, robot_ip, *archive) as url:
        if cancelled():
            raise ProgramCancelled("Przerwano przed wysłaniem programu Blockly.")
        if leave_pilot is not None:
            leave_pilot()
            if cancelled():
                raise ProgramCancelled("Przerwano przed wejściem w tryb Blockly.")
        robot.send(protocol.PROGRAM_GAME_MODE, protocol.int32(ENTER))
        exit_needed = True
        try:
            progress("sent", "Wysłano żądanie wejścia w tryb Blockly.")
            if wait_for(ENTER, 2 if leave_pilot is not None else 5) != protocol.int32(0):
                exit_needed = False
                raise ValueError("Loona nie przyjęła wejścia w tryb Blockly.")
            if cancelled():
                raise ProgramCancelled("Przerwano przed wysłaniem adresu programu.")
            payload = json.dumps({"url": url}, separators=(",", ":")).replace("=", r"\u003d")
            robot.send(protocol.PROGRAM_GAME_MODE, protocol.int32(SYNC) + payload.encode())
            if wait_for(SYNC, DOWNLOAD_TIMEOUT) != protocol.int32(0):
                raise ValueError("Loona nie przyjęła paczki Blockly.")
            progress("confirmed", "Loona przyjęła paczkę Blockly.")
            result = wait_for(EXIT, execution_timeout)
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
