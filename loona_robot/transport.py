"""Local Loona control for a device and account that the operator owns."""

import hashlib
import hmac
import json
import struct
import os
from pathlib import Path
import selectors
import ssl
import threading
import time

from loona_robot import protocol as protocol
from loona_robot.settings import PRIVACY_SWITCHES, system_settings_values
from loona_robot.setup import device_addresses, valid_profile
from loona_robot.telemetry import HEARTBEAT_INTERVAL, PORT, VERSION, prepare_tls


PROFILE = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "LoonaRobot" / "account.json"
PILOT_MODE = 1000
PULSE_SECONDS = 0.3
PILOT_SPEED = 40
PILOT_POSE = {"left_waist": 400, "right_waist": 400, "left_ear": 1200, "right_ear": 1200}
MOVEMENTS = {
    "turn-stop": (0, "skręt w prawo", "SKRET"),
    "opposite-turn-stop": (181, "skręt w lewo", "SKRET"),
    "forward-stop": (270, "jazdę do przodu", "RUCH"),
    "backward-stop": (90, "jazdę do tyłu", "RUCH"),
}
OBSERVATION_SECONDS = 60


def system_info_values(frame):
    if (frame.command != protocol.SYSTEM_SETTING
            or not frame.body.startswith(protocol.int32(protocol.SYSTEM_SETTING_GET_INFO))):
        return {}
    try:
        values = json.loads(frame.body[4:])
    except (ValueError, RecursionError):
        return {}
    if not isinstance(values, dict):
        return {}
    readings = {}
    for key in ("volume", "brightness"):
        value = values.get(key)
        if isinstance(value, str) and len(value) <= 3 and value.isascii() and value.isdecimal():
            value = int(value)
        if type(value) is int and 0 <= value <= 100:
            readings[key] = value
    return readings


class Reader:
    """Track one authenticated TLS session and the telemetry arriving on it."""

    def __init__(self, host, *, auto_auth=False, fingerprint=None, tls=None):
        if auto_auth:
            raise ValueError("The native client requires explicit account authorization.")
        self._io_lock = threading.RLock()
        self.host = host
        self.port = PORT
        self.fingerprint = fingerprint
        self.tls = tls
        self._stream = None
        self._decoder = protocol.FrameDecoder()
        self.authenticated = False
        self.next_heartbeat = 0.0
        self.battery = self.mode = self.posture = self.firmware = self.volume = self.brightness = None
        self.settings = None

    def _ssl_context(self):
        if not self.tls:
            raise ValueError("Configure authorized client and device TLS files first.")
        self.fingerprint, context = prepare_tls(device_addresses(self.host)[0], self.fingerprint, **self.tls)
        return context

    def open_reader(self, stream):
        self.authenticated = False
        self._stream = None
        certificate = stream.getpeercert(binary_form=True)
        if not self.fingerprint or not certificate or not hmac.compare_digest(
            hashlib.sha256(certificate).hexdigest(), self.fingerprint
        ):
            raise ValueError("Odcisk urządzenia nie zgadza się z lokalną konfiguracją.")

        self.battery = self.mode = self.posture = self.firmware = self.volume = self.brightness = None
        self.settings = None
        self._decoder = protocol.FrameDecoder()
        self._stream = stream
        self.pulse()

    def send(self, command, body=b""):
        if self._stream is None:
            raise ConnectionError("The Loona TLS session is closed.")
        if not self.authenticated and command not in (protocol.COMM_CONNECT_INIT, protocol.COMM_HEARTBEAT):
            raise PermissionError("The Loona account is not authorized for this session.")
        with self._io_lock:
            self._stream.sendall(protocol.encode_frame(command, body))

    def pulse(self):
        self.send(protocol.COMM_HEARTBEAT)
        self.next_heartbeat = time.monotonic() + HEARTBEAT_INTERVAL

    def _record_telemetry(self, frame):
        command, body = frame.command, frame.body
        if command == protocol.COMM_BATTERY and len(body) >= 2:
            battery = int.from_bytes(body[:2], "little")
            if battery <= 100:
                self.battery = battery
        elif command == protocol.COMM_CURRENT_MODE and len(body) >= 4:
            mode = int.from_bytes(body[:4], "little", signed=True)
            if mode >= 0:
                self.mode = mode
        elif command == protocol.POSTURE and len(body) >= 4:
            posture = int.from_bytes(body[:4], "little")
            if posture in (40000, 50000):
                self.posture = posture
        elif command == protocol.COMM_ASK_VERSION:
            versions = dict.fromkeys(match.decode("ascii") for match in VERSION.findall(body))
            if versions:
                self.firmware = " / ".join(versions)
        elif command == protocol.SYSTEM_SETTING:
            for key, value in system_info_values(frame).items():
                setattr(self, key, value)
            settings = system_settings_values(frame)
            if settings is not None:
                self.settings = settings

    def receive_until(self, matches, timeout):
        if self._stream is None:
            raise ConnectionError("The Loona TLS session is closed.")
        stream = self._stream
        deadline = time.monotonic() + timeout
        while (now := time.monotonic()) < deadline:
            if now >= self.next_heartbeat:
                with self._io_lock:
                    previous_timeout = stream.gettimeout()
                    try:
                        stream.settimeout(1)
                        self.pulse()
                    finally:
                        stream.settimeout(previous_timeout)
                continue
            wait = min(deadline, self.next_heartbeat) - now
            # Keep TLS operations serial, but let STOP through during an idle
            # socket wait. Never invoke a pilot callback with the I/O lock held.
            if isinstance(stream, ssl.SSLSocket):
                with self._io_lock:
                    buffered = stream.pending()
                if not buffered:
                    with selectors.DefaultSelector() as selector:
                        selector.register(stream, selectors.EVENT_READ)
                        if not selector.select(wait):
                            continue
                wait = min(wait, 0.005)
            with self._io_lock:
                previous_timeout = stream.gettimeout()
                try:
                    stream.settimeout(wait)
                    chunk = stream.recv(16384)
                except TimeoutError:
                    continue
                finally:
                    stream.settimeout(previous_timeout)
            if not chunk:
                self.authenticated = False
                raise ConnectionError("Loona zamknęła sesję.")
            match = None
            for frame in self._decoder.feed(chunk):
                self._record_telemetry(frame)
                if matches(frame) and match is None:
                    match = frame
            if match is not None:
                return match
        return None

    def send_and_wait(self, command, body=b"", timeout=5.0):
        self.send(command, body)
        return self.receive_until(lambda frame: frame.command == command, timeout)

    def authenticate(self, *, user_id, host, guide, timeout=4):
        self.authenticated = False
        identity = {"id": str(user_id), "host": host, "guide": guide}
        reply = self.send_and_wait(protocol.COMM_CONNECT_INIT, json.dumps(identity).encode("utf-8"), timeout)
        if reply is None:
            return None
        try:
            result = json.loads(reply.body)
        except (ValueError, RecursionError):
            raise ValueError("Loona zwróciła niepoprawne potwierdzenie konta.") from None
        if not isinstance(result, dict):
            raise ValueError("Loona zwróciła niepoprawne potwierdzenie konta.")
        self.authenticated = result.get("res") is True
        return result

    def program_addresses(self):
        """Use the local interface and peer of the authenticated connection."""
        if not self.authenticated or self._stream is None:
            raise ValueError("Blockly wymaga uwierzytelnionej sesji Loony.")
        local, peer = self._stream.getsockname(), self._stream.getpeername()
        local_ip = f"{local[0]}%{local[3]}" if len(local) == 4 and local[3] else local[0]
        return local_ip, peer[0]

    def request_readings(self, *, mode=False, details=False):
        if mode:
            self.send(protocol.COMM_CURRENT_MODE)
        self.send(protocol.COMM_BATTERY)
        if details:
            self.send(protocol.COMM_ASK_VERSION)
            self.request_system_info()

    def request_system_info(self):
        self.send(protocol.SYSTEM_SETTING, protocol.int32(protocol.SYSTEM_SETTING_GET_INFO))

    def set_brightness(self, level):
        self.send(protocol.SYSTEM_SETTING, struct.pack("<ih", protocol.SYSTEM_SETTING_BRIGHTNESS, level))

    def set_privacy(self, key, enabled):
        if key not in PRIVACY_SWITCHES or type(enabled) is not bool:
            raise ValueError("Nieobsługiwane ustawienie prywatności.")
        body = json.dumps({key: int(enabled)}, separators=(",", ":")).encode("utf-8")
        self.send(protocol.SYSTEM_SETTING, protocol.int32(protocol.SYSTEM_SETTING_PRIVACY) + body)

    def set_recharge(self, settings):
        payload = json.dumps({key: int(value) for key, value in settings.items()}, separators=(",", ":")).encode("utf-8")
        self.send(protocol.SYSTEM_SETTING, protocol.int32(protocol.SYSTEM_SETTING_RECHARGE) + payload)

    def ask_mode(self, timeout=5.0):
        return self.send_and_wait(protocol.COMM_CURRENT_MODE, timeout=timeout)

    def ask_version(self, timeout=5.0):
        return self.send_and_wait(protocol.COMM_ASK_VERSION, timeout=timeout)

    def enter_drive(self):
        self.send(protocol.CONTROL_DRIVE_MODEL, protocol.int32(protocol.CONTROL_DRIVE_JOIN))

    def confirm_pilot(self):
        self.mode = None
        self.enter_drive()
        marker = protocol.int32(protocol.CONTROL_DRIVE_JOIN)
        acknowledged = False

        def confirmed(frame):
            nonlocal acknowledged
            if frame.command == protocol.CONTROL_DRIVE_MODEL and frame.body.startswith(marker):
                if frame.body != marker + protocol.int32(0):
                    raise ValueError("Loona nie potwierdziła wejścia w tryb pilota.")
                acknowledged = True
            return acknowledged and self.mode == PILOT_MODE

        if self.receive_until(confirmed, 1.5) is None:
            self.send(protocol.COMM_CURRENT_MODE)
            self.receive_until(confirmed, 4)
        if not acknowledged or self.mode != PILOT_MODE:
            raise ValueError("Brak potwierdzenia trybu pilota.")

    def drive(self, *, speed, radian, left_waist, right_waist, left_ear, right_ear):
        data = protocol.ints32(protocol.CONTROL_DRIVE_WHEELS, speed, radian,
                               left_waist, right_waist, left_ear, right_ear)
        self.send(protocol.CONTROL_DRIVE_MODEL, data)

    def steer(self, angle=None, *, speed=PILOT_SPEED):
        if angle is None:
            self.drive(speed=0, radian=0, **PILOT_POSE)
        else:
            self.drive(speed=speed, radian=angle, **PILOT_POSE)

    def observe_after_stop(self):
        changed = self.receive_until(
            lambda frame: frame.command == protocol.COMM_CURRENT_MODE and self.mode != PILOT_MODE,
            OBSERVATION_SECONDS,
        )
        if changed is not None:
            raise ValueError(f"W trakcie obserwacji Loona zgłosiła zmianę trybu na {self.mode}.")


def authenticate(reader, profile):
    if not valid_profile(profile):
        raise ValueError("Sprawdź format lokalnego profilu Loony.")
    result = reader.authenticate(**profile, timeout=4)
    if result is None:
        raise ValueError("Brak odpowiedzi na logowanie lokalne.")
    if result.get("res") is not True:
        raise ValueError("Robot odrzucił autoryzację konta.")
