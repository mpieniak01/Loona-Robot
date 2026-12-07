"""Serve the cropped Hello Loona tablet preview as JPEG over local HTTP."""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


# The tablet must be in landscape with the Hello Loona camera view open.
CAPTURE_SIZE = "1280x768"
CROP = "768:512:256:120"
FRAME_TIMEOUT = 10
CAMERA_POLL_INTERVAL = 0.6
CAMERA_SAMPLE_TIMEOUT = 2
MIN_PRESENTATIONS = 3
FRAME_CONFIRMATION_DELAY = 1
MAX_PENDING_FRAMES = 90
MAX_JPEG_BYTES = 512 * 1024
BOUNDARY = b"loona-frame"
CAMERA_ACTIVITY = (
    "com.keyitech.loona/com.keyitech.cutedogbot.game.control.activity.ControlRemoteNewActivity"
)
CAMERA_LAYER = re.compile(
    rf"^(?:RequestedLayerState\{{)?([^{{}}]*SurfaceView\[{re.escape(CAMERA_ACTIVITY)}\]"
    r"\(BLAST\)#\d+)(?:[\s}]|$)"
)
CAMERA_STATE_COMMAND = (
    "dumpsys activity activities | grep topResumedActivity; "
    "dumpsys window | grep mCurrentFocus; "
    "dumpsys SurfaceFlinger --list | grep 'SurfaceView.*com.keyitech.loona' || true"
)
STREAM_PATHS = ("/stream.mjpg", "/api/resource/camera/stream.mjpg")


def read_jpeg_parts(pipe):
    while True:
        boundary = pipe.readline(4096)
        if not boundary:
            return
        if not boundary.startswith(b"--"):
            continue
        if boundary.rstrip(b"\r\n").endswith(b"--"):
            return

        headers = {}
        while True:
            line = pipe.readline(4096)
            if not line:
                return
            if line in (b"\r\n", b"\n"):
                break
            name, _, value = line.partition(b":")
            headers[name.lower()] = value.strip()
        length = int(headers.get(b"content-length", b"0"))
        if not 0 < length <= MAX_JPEG_BYTES:
            raise ValueError(f"Invalid JPEG part length: {length}")
        frame = pipe.read(length)
        if len(frame) != length:
            return
        yield frame


def camera_layer(state):
    """Return the unambiguous video layer while the pilot owns the foreground."""
    lines = state.splitlines()
    for property_name in ("topResumedActivity=", "mCurrentFocus="):
        if not any(property_name in line and CAMERA_ACTIVITY in line for line in lines):
            return False, None
    layers = {match[1].strip() for line in lines if (match := CAMERA_LAYER.match(line))}
    return True, next(iter(layers)) if len(layers) == 1 else None


def presentation_times(stats):
    # SurfaceFlinger reports desired, actual and buffer-ready times. Zero
    # and INT64_MAX are empty or pending entries in its history ring.
    times = set()
    for line in stats.splitlines():
        columns = line.split()
        if len(columns) == 3 and all(column.isdecimal() for column in columns):
            presented = int(columns[1])
            if 0 < presented < 2**63 - 1:
                times.add(presented)
    return times


def adb_read(adb, command):
    return subprocess.check_output(
        [*adb, "shell", command], stderr=subprocess.DEVNULL,
        encoding="utf-8", errors="replace", timeout=CAMERA_SAMPLE_TIMEOUT,
    )


def default_adb():
    platform_tools = Path("Android/Sdk/platform-tools/adb.exe")
    sdk_adb = Path(os.environ.get("LOCALAPPDATA", "")) / platform_tools
    if not sdk_adb.is_file():
        sdk_adb = Path.home() / "AppData/Local" / platform_tools
    return shutil.which("adb") or str(sdk_adb)


class FrameSource:
    def __init__(self, adb, ffmpeg):
        self.adb = adb
        self.ffmpeg = ffmpeg
        self.condition = threading.Condition()
        self.stopping = threading.Event()
        self.frame = None
        self.frames = 0
        self.restarts = 0
        self.last_frame = None
        self.last_activity = None
        self.camera_active = False
        self.video_layer = None
        self.last_presentation = None
        self.video_confirmed_at = None
        self.video_observed_at = None
        self.video_epoch = 0
        self.processes = ()
        self.worker = threading.Thread(target=self.capture, name="loona-usb", daemon=True)
        self.monitor = threading.Thread(target=self.watch_camera, name="loona-camera", daemon=True)

    def start(self):
        self.worker.start()
        self.monitor.start()

    def video_is_current(self):
        return (self.video_confirmed_at is not None
                and time.monotonic() - self.video_confirmed_at < CAMERA_SAMPLE_TIMEOUT)

    def capture(self):
        while not self.stopping.is_set():
            with self.condition:
                self.condition.wait_for(lambda: self.video_is_current() or self.stopping.is_set())
                if self.stopping.is_set():
                    return
                epoch = self.video_epoch
            processes = []
            try:
                capture = subprocess.Popen(
                    [*self.adb, "exec-out", "screenrecord", "--output-format=h264",
                     "--size", CAPTURE_SIZE, "--bit-rate", "4000000", "--time-limit", "0", "-"],
                    stdout=subprocess.PIPE,
                )
                processes.append(capture)
                with capture.stdout:
                    decoder = subprocess.Popen(
                        [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-probesize", "32",
                         "-analyzeduration", "0", "-flags", "low_delay", "-f", "h264",
                         "-i", "pipe:0", "-an", "-vf", f"crop={CROP}", "-c:v", "mjpeg",
                         "-q:v", "5", "-threads:v", "1", "-f", "mpjpeg", "pipe:1"],
                        stdin=capture.stdout, stdout=subprocess.PIPE,
                    )
                processes.append(decoder)

                with self.condition:
                    self.processes = tuple(processes)
                    self.last_activity = time.monotonic()
                    if self.stopping.is_set() or epoch != self.video_epoch or not self.video_is_current():
                        self.stop_capture()
                with decoder.stdout:
                    pending = deque(maxlen=MAX_PENDING_FRAMES)
                    for frame in read_jpeg_parts(decoder.stdout):
                        with self.condition:
                            if (self.stopping.is_set() or epoch != self.video_epoch
                                    or not self.video_is_current()):
                                break
                            self.receive_frame(pending, frame, time.monotonic())
            except (OSError, ValueError) as error:
                print(f"Capture error: {error}", flush=True)
            finally:
                for process in reversed(processes):
                    if process.poll() is None:
                        process.kill()
                    process.wait()
                with self.condition:
                    self.frame = None
                    self.processes = ()
                    self.last_activity = None
            with self.condition:
                if self.stopping.is_set() or epoch != self.video_epoch or not self.video_is_current():
                    continue
                self.restarts += 1
            print("Source interrupted. Retrying USB capture.", flush=True)
            if self.stopping.wait(2):
                break

    def receive_frame(self, pending, frame, received_at):
        # Retain frames until a later sample confirms the foreground and
        # presentation progress. Discard this queue when capture is revoked.
        self.last_activity = received_at
        pending.append((received_at, frame))
        confirmed_until = min(received_at - FRAME_CONFIRMATION_DELAY, self.video_observed_at)
        while pending and pending[0][0] <= confirmed_until:
            self.last_frame, self.frame = pending.popleft()
            self.frames += 1
        self.condition.notify_all()

    def watch_camera(self):
        while not self.stopping.is_set():
            active, layer, times = False, None, set()
            observed_at = time.monotonic()
            try:
                state = adb_read(self.adb, CAMERA_STATE_COMMAND)
                active, layer = camera_layer(state)
                if layer:
                    times = presentation_times(adb_read(
                        self.adb,
                        "dumpsys SurfaceFlinger --latency " + shlex.quote(layer)
                    ))
            except (OSError, subprocess.SubprocessError):
                pass
            self.observe_camera(active, layer, times, observed_at=observed_at)
            self.restart_if_stalled()
            self.stopping.wait(CAMERA_POLL_INTERVAL)

    def observe_camera(self, active, layer, times, *, observed_at=None):
        with self.condition:
            confirmed = (
                active and layer is not None and layer == self.video_layer
                and self.last_presentation is not None
                and sum(stamp > self.last_presentation for stamp in times) >= MIN_PRESENTATIONS
            )
            if self.video_confirmed_at is not None and (not confirmed or not self.video_is_current()):
                self.video_epoch += 1
                self.frame = None
                self.stop_capture()
            self.camera_active = active
            self.video_layer = layer
            self.last_presentation = max(times, default=None)
            self.video_confirmed_at = time.monotonic() if confirmed else None
            self.video_observed_at = observed_at if confirmed and observed_at is not None else self.video_confirmed_at
            self.condition.notify_all()

    def stop_capture(self):
        for process in self.processes:
            if process.poll() is None:
                process.kill()

    def restart_if_stalled(self):
        with self.condition:
            if self.last_activity is None or time.monotonic() - self.last_activity < FRAME_TIMEOUT:
                return
            self.stop_capture()

    def get_frame(self, after=-1, timeout=0, epoch=None):
        with self.condition:
            if epoch is None:
                epoch = self.video_epoch
            self.condition.wait_for(
                lambda: self.stopping.is_set() or epoch != self.video_epoch or not self.video_is_current()
                or (self.frame is not None and self.frames > after),
                timeout,
            )
            if (self.stopping.is_set() or epoch != self.video_epoch or not self.video_is_current()
                    or self.frames <= after):
                return None, after, epoch
            if self.last_frame is not None and time.monotonic() - self.last_frame >= FRAME_TIMEOUT:
                return None, after, epoch
            return self.frame, self.frames, epoch

    def status(self):
        with self.condition:
            age = None if self.last_frame is None else round(time.monotonic() - self.last_frame, 3)
            confirmed = self.video_is_current()
            return {
                "ready": confirmed and self.frame is not None and age < FRAME_TIMEOUT,
                "camera_active": self.camera_active,
                "camera_video_confirmed": confirmed,
                "frames": self.frames,
                "restarts": self.restarts,
                "frame_age_seconds": age,
            }

    def close(self):
        self.stopping.set()
        with self.condition:
            self.condition.notify_all()
            self.stop_capture()
        self.worker.join(timeout=3)
        self.monitor.join(timeout=3)


class ReceiverServer(ThreadingHTTPServer):
    def __init__(self, address, source):
        self.source = source
        super().__init__(address, ReceiverHandler)


class ReceiverHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        source = self.server.source
        path = urlsplit(self.path).path
        if path == "/health":
            payload = json.dumps(source.status()).encode("utf-8")
            return self.send_payload("application/json", payload)
        if path != "/frame.jpg" and path not in STREAM_PATHS:
            return self.send_error(404)

        frame, index, epoch = source.get_frame()
        if frame is None:
            return self.send_error(503, "No confirmed camera frame")
        if path == "/frame.jpg":
            return self.send_payload("image/jpeg", frame)

        self.connection.settimeout(FRAME_TIMEOUT)
        self.send_response(200)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY.decode()}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        while frame is not None:
            headers = f"\r\nContent-Type: image/jpeg\r\nContent-Length: {len(frame)}\r\n\r\n"
            try:
                self.wfile.write(b"--" + BOUNDARY + headers.encode() + frame + b"\r\n")
            except OSError:
                return
            frame, index, _ = source.get_frame(after=index, timeout=FRAME_TIMEOUT, epoch=epoch)
        try:
            self.wfile.write(b"--" + BOUNDARY + b"--\r\n")
        except OSError:
            pass

    def send_payload(self, content_type, payload):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except OSError:
            pass

    def log_message(self, _format, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1", help="Listen on a Windows interface (default: loopback)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--adb", default=default_adb())
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--serial", help="ADB device serial when more than one device is attached")
    args = parser.parse_args()
    for executable in (args.adb, args.ffmpeg):
        if not shutil.which(executable):
            parser.error(f"Executable not found: {executable}")

    adb = [args.adb]
    if args.serial:
        adb.extend(["-s", args.serial])
    source = FrameSource(adb, args.ffmpeg)
    with ReceiverServer((args.bind, args.port), source) as server:
        source.start()
        print(f"MJPEG: http://{args.bind}:{server.server_port}/stream.mjpg", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            source.close()


if __name__ == "__main__":
    main()
