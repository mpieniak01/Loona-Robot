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

from loona_robot.media import CameraSession as SharedCameraSession, Video
from loona_robot import media_protocol as wrtc
from loona_robot import protocol as protocol
from loona_robot.setup import connect_device
from loona_robot.standalone.usb import MAX_JPEG_BYTES, ReceiverHandler, ReceiverServer


PAGE = Path(__file__).resolve().parents[1] / "web" / "media.html"
VIDEO_TIMEOUT = 12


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


class CameraSession(SharedCameraSession):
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
    from loona_robot.transport import Reader, authenticate
    from loona_robot.telemetry import configured_profile, configured_tls, load_config, prepare_connection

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


def main(argv=None, *, default_config=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=default_config or Path.cwd() / "loona.local.toml")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--seconds", type=float, default=0,
                        help="Czas próby od pierwszej klatki. Domyślnie do Ctrl+C.")
    args = parser.parse_args(argv)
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
