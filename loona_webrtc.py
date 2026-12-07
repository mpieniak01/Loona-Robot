"""Udostępnia lokalny obraz WebRTC Loony jako strumień MJPEG."""

import argparse
from contextlib import contextmanager, suppress
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Empty, Full, Queue
import subprocess
import sys
import tempfile
import threading
import time
import uuid

import loona_media_protocol as wrtc
import loona_protocol as protocol
from loona_setup import connect_device
from loona_usb_receiver import MAX_JPEG_BYTES, ReceiverHandler, ReceiverServer


PAGE = Path(__file__).with_name("loona_webrtc.html")
FRESH_SECONDS = 2
VIDEO_TIMEOUT = 12


class Video:
    def __init__(self):
        self.condition = threading.Condition()
        self.frame = None
        self.frames = 0
        self.last_frame = 0.0
        self.closed = False

    def publish(self, jpeg):
        with self.condition:
            self.frame = jpeg
            self.frames += 1
            self.last_frame = time.monotonic()
            self.condition.notify_all()

    def get_frame(self, after=-1, timeout=0, epoch=None):
        with self.condition:
            deadline = time.monotonic() + timeout
            while not self.closed:
                age = time.monotonic() - self.last_frame
                if self.frame is None or age >= FRESH_SECONDS:
                    break
                if self.frames > after:
                    return self.frame, self.frames, 1
                remaining = min(deadline - time.monotonic(), FRESH_SECONDS - age)
                if remaining <= 0:
                    break
                self.condition.wait(remaining)
            return None, after, 1

    def status(self):
        with self.condition:
            age = time.monotonic() - self.last_frame if self.frames else None
            return {"ready": not self.closed and age is not None and age < FRESH_SECONDS,
                    "frames": self.frames, "frame_age_seconds": age}

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()


class BrowserHandler(ReceiverHandler):
    def handle(self):
        with suppress(ConnectionError, TimeoutError):
            super().handle()

    def do_GET(self):
        if self.headers.get("Host") != self.server.authority:
            return self.send_error(403)
        if self.path == "/":
            return self.send_payload("text/html; charset=utf-8", self.server.page)
        if self.path == "/events":
            try:
                event = self.server.to_browser.get(timeout=1)
            except Empty:
                event = None
            return self.send_payload("application/json", json.dumps(event).encode())
        self.send_error(404)

    def do_POST(self):
        if (self.headers.get("Host") != self.server.authority
                or self.headers.get("Origin") != f"http://{self.server.authority}"):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.send_error(400)
        if not 0 < length <= MAX_JPEG_BYTES:
            return self.send_error(413)
        self.connection.settimeout(3)
        data = self.rfile.read(length)
        if len(data) != length:
            return self.send_error(400)
        if self.path == "/frame" and self.headers.get_content_type() == "image/jpeg":
            if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
                return self.send_error(400)
            self.server.video.publish(data)
        elif self.path == "/signal" and self.headers.get_content_type() == "application/json":
            try:
                message = json.loads(data)
                if not isinstance(message, dict):
                    return self.send_error(400)
                self.server.to_robot.put_nowait(message)
            except (ValueError, Full):
                return self.send_error(400)
        else:
            return self.send_error(404)
        self.send_payload("text/plain", b"")


@contextmanager
def serve(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


class CameraSession:
    def __init__(self, robot, browser):
        self.robot = robot
        self.browser = browser
        self.session_id = str(int(time.time()))
        self.client_id = str(uuid.uuid4())

    def send_session(self, kind):
        self.robot.send(wrtc.CMD, wrtc.encode_message(wrtc.SUB_SESSION, {
            "session_type": kind, "session_id": self.session_id,
            "result": False, "webrtc_status": -1,
        }))

    @staticmethod
    def parse(frame):
        if frame.command != wrtc.CMD:
            return None, {}
        return wrtc.decode_message(frame.body)

    def wait_session(self, kind, timeout):
        def match(frame):
            command, data = self.parse(frame)
            return command == wrtc.SUB_SESSION and data.get("session_type") == kind

        frame = self.robot.receive_until(match, timeout)
        return self.parse(frame)[1] if frame else {}

    def request(self):
        self.robot.send(wrtc.CMD, protocol.ints32(wrtc.SUB_REMOTE_START, 0))
        self.send_session(wrtc.ST_START)

    def start(self):
        self.robot.confirm_pilot()
        self.request()
        if self.wait_session(wrtc.ST_ACCEPTED, 10).get("result") is not True:
            raise ValueError("Loona nie potwierdziła sesji wideo.")
        print("Loona przyjęła sesję wideo.", flush=True)
        self.browser.to_browser.put({"type": "go"})

    def receive(self, frame):
        command, data = self.parse(frame)
        if command == wrtc.SUB_SESSION:
            if data.get("session_type") == wrtc.ST_READY:
                print(f"WebRTC gotowe wg Loony ({data.get('webrtc_status')}).", flush=True)
            elif data.get("session_type") == wrtc.ST_STOPPED:
                raise ConnectionError("Loona zakończyła sesję wideo.")
        if command == wrtc.SUB_SIGNALING:
            action = data.get("action")
            try:
                message = json.loads(data.get("messagePayload") or "{}")
            except (TypeError, ValueError, RecursionError):
                return False
            if not isinstance(message, dict):
                return False
            if action == wrtc.ACT_SDP_ANSWER and isinstance(message.get("sdp"), str) and message["sdp"]:
                self.browser.to_browser.put({"type": "answer", "sdp": wrtc.decode_sdp(message["sdp"])})
                print("Odebrano odpowiedź SDP.", flush=True)
            elif action == wrtc.ACT_ICE_CANDIDATE and isinstance(message.get("candidate"), str) and message["candidate"]:
                self.browser.to_browser.put({**message, "type": "ice"})
        return False

    def send_browser_message(self, message):
        kind = message.get("type")
        if kind == "log":
            print(f"Chrome: {message.get('text')}", flush=True)
            return
        if kind == "error":
            raise ValueError(f"WebRTC w Chrome: {message.get('text')}")
        if kind == "offer":
            action = wrtc.ACT_SDP_OFFER
            payload = wrtc.encode_offer(message["sdp"])
        elif kind == "ice":
            action = wrtc.ACT_ICE_CANDIDATE
            payload = wrtc.json_message(message["ice"])
        else:
            return
        self.robot.send(wrtc.CMD, wrtc.encode_message(wrtc.SUB_SIGNALING, {
            "action": action, "recipientClientId": "", "senderClientId": self.client_id,
            "messagePayload": payload,
        }))

    def monitor(self, process, seconds):
        first_frame = None
        startup_deadline = time.monotonic() + 30
        while process.poll() is None:
            while not self.browser.to_robot.empty():
                self.send_browser_message(self.browser.to_robot.get_nowait())
            self.robot.receive_until(self.receive, 0.15)
            status = self.browser.video.status()
            now = time.monotonic()
            if status["ready"] and first_frame is None:
                first_frame = now
                print("Odebrano pierwszą klatkę z kamery.", flush=True)
            if first_frame is None and now >= startup_deadline:
                raise TimeoutError("Brak pierwszej klatki WebRTC.")
            if first_frame is not None and status["frame_age_seconds"] >= VIDEO_TIMEOUT:
                raise TimeoutError("Strumień WebRTC przestał dostarczać klatki.")
            if status["ready"] and seconds and now - first_frame >= seconds:
                print(f"Odebrano {status['frames']} klatek.", flush=True)
                return
        raise ConnectionError("Chrome zakończył pracę.")

    def close(self):
        try:
            self.send_session(wrtc.ST_STOP)
            if self.wait_session(wrtc.ST_STOPPED, 2):
                print("Loona potwierdziła zamknięcie wideo.", flush=True)
            else:
                print("Loona nie potwierdziła zamknięcia wideo.", flush=True)
        finally:
            self.robot.exit_drive()


def chrome_path():
    for variable, relative in (
        ("ProgramFiles", "Google/Chrome/Application/chrome.exe"),
        ("ProgramFiles(x86)", "Microsoft/Edge/Application/msedge.exe"),
    ):
        executable = Path(os.environ.get(variable, "")) / relative
        if executable.is_file():
            return executable
    raise FileNotFoundError("Podaj ścieżkę Chrome albo Edge przez --chrome.")


def run(args):
    from loona_native_lan import Reader, authenticate
    from loona_status import configured_profile, configured_tls, load_config, prepare_connection

    host, pin, config = load_config(args.config)
    profile = configured_profile(args.config, config)
    tls_files = configured_tls(args.config, config)
    prepare_connection(host, pin, profile, **tls_files)

    video = Video()
    browser = ThreadingHTTPServer(("127.0.0.1", 0), BrowserHandler)
    browser.authority = f"127.0.0.1:{browser.server_port}"
    browser.page = PAGE.read_bytes()
    browser.video = video
    browser.to_robot = Queue(maxsize=256)
    browser.to_browser = Queue()
    executable = args.chrome or chrome_path()
    with (serve(browser), serve(ReceiverServer((args.bind, args.port), video)) as stream,
          tempfile.TemporaryDirectory(prefix="loona-webrtc-", ignore_cleanup_errors=True) as temp):
        print(f"MJPEG: http://{args.bind}:{stream.server_port}/stream.mjpg", flush=True)
        with subprocess.Popen([
            str(executable), "--headless", f"--user-data-dir={temp}", "--no-first-run",
            "--disable-background-networking", "--autoplay-policy=no-user-gesture-required",
            "--disable-features=WebRtcHideLocalIpsWithMdns", f"http://{browser.authority}/",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW) as chrome:
            try:
                if browser.to_robot.get(timeout=12).get("type") != "hello":
                    raise ConnectionError("Brak potwierdzenia uruchomienia strony lokalnej.")
                robot = Reader(host, fingerprint=pin, tls=tls_files)
                with connect_device(robot.host, robot.port, timeout=4) as raw:
                    with robot._ssl_context().wrap_socket(raw, server_hostname=robot.host) as tls:
                        robot.open_reader(tls)
                        authenticate(robot, profile)
                        session = CameraSession(robot, browser)
                        try:
                            session.start()
                            session.monitor(chrome, args.seconds)
                        finally:
                            video.close()
                            with suppress(OSError):
                                session.close()
            finally:
                if chrome.poll() is None:
                    chrome.terminate()
                    try:
                        chrome.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        chrome.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=PAGE.with_name("loona.local.toml"))
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--seconds", type=float, default=0,
                        help="Czas próby od pierwszej klatki. Domyślnie do Ctrl+C.")
    args = parser.parse_args()
    if args.seconds < 0:
        parser.error("--seconds musi być nieujemne")
    try:
        run(args)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, Empty) as error:
        print(f"Podgląd przerwany. {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
