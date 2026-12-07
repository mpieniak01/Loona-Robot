"""First-run configuration shared by the local web panel and CLI."""

from contextlib import contextmanager
import hashlib
import ipaddress
from datetime import datetime
import json
import os
import re
from functools import partial
from pathlib import Path
import socket
import ssl
import tempfile
import threading
import time
import tomllib


class SetupError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def load_profile(path):
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return profile if valid_profile(profile) else None


def valid_profile(profile):
    return (isinstance(profile, dict) and set(profile) == {"user_id", "host", "guide"}
            and type(profile["user_id"]) is int and profile["user_id"] > 0
            and isinstance(profile["host"], str) and bool(profile["host"])
            and type(profile["guide"]) is int)


def write_local(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    file = tempfile.NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False)
    temp = Path(file.name)
    try:
        with file:
            file.write(content)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def save_config(path, config, host, fingerprint, profile):
    def setting(key, value):
        literal = json.dumps(value, ensure_ascii=False).replace("\x7f", r"\u007f")
        return f"{key} = {literal}"

    lines = [setting("host", host), setting("certificate_sha256", fingerprint)]
    if "profile" in config:
        lines.append(setting("profile", config["profile"]))
    lines.extend(["", "[account]", *(setting(key, profile[key]) for key in ("user_id", "host", "guide"))])
    if "tls" in config:
        lines.extend(["", "[tls]", *(setting(key, value) for key, value in config["tls"].items())])
    write_local(path, "\n".join(lines) + "\n")


def device_addresses(host):
    """Resolve a Loona hostname and retain only private addresses."""
    addresses = []
    for family, _, _, _, address in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(address[0])
        if ip.is_private and not ip.is_unspecified and not ip.is_multicast:
            if family == socket.AF_INET6 and address[3] and "%" not in address[0]:
                addresses.append(f"{address[0]}%{address[3]}")
            else:
                addresses.append(address[0])
    if not addresses:
        raise SetupError("invalid_host", "Enter the private address of your own Loona.")
    return list(dict.fromkeys(addresses))


def connect_device(host, port, *, timeout):
    addresses = device_addresses(host)
    for address in addresses[:-1]:
        try:
            return socket.create_connection((address, port), timeout=timeout)
        except OSError:
            continue
    return socket.create_connection((addresses[-1], port), timeout=timeout)


@contextmanager
def open_device(host, context):
    from loona_robot.telemetry import CONNECT_TIMEOUT, PORT

    with connect_device(host, PORT, timeout=CONNECT_TIMEOUT) as raw:
        with context.wrap_socket(raw, server_hostname=host) as stream:
            yield stream


def fingerprint_for(host, tls):
    from loona_robot.telemetry import StatusError, device_tls_context

    try:
        context = device_tls_context(device_addresses(host)[0], **tls)
        with open_device(host, context) as stream:
            certificate = stream.getpeercert(binary_form=True)
            if not certificate:
                raise SetupError("device_tls", "Loona did not return a TLS certificate.")
            return hashlib.sha256(certificate).hexdigest()
    except StatusError as error:
        raise SetupError("device_tls", str(error)) from None
    except ssl.SSLError:
        raise SetupError("device_tls", "Could not verify the robot's TLS connection.") from None
    except OSError:
        raise SetupError("device_unreachable", "The robot did not respond at that address.") from None


def verify_device(host, fingerprint, profile, tls):
    from loona_robot.transport import Reader, authenticate
    from loona_robot.telemetry import StatusError

    robot = Reader(host, fingerprint=fingerprint, tls=tls)
    try:
        context = robot._ssl_context()
        with open_device(robot.host, context) as stream:
            try:
                robot.open_reader(stream)
            except ValueError:
                raise SetupError("pin_mismatch", "The fingerprint changed. Inspect the robot again.") from None
            try:
                authenticate(robot, profile)
            except ValueError:
                raise SetupError("account_rejected", "The robot did not accept this account.") from None
            robot.request_readings(mode=True, details=True)
            fields = ("mode", "battery", "firmware", "volume")
            robot.receive_until(lambda _: all(getattr(robot, field) is not None for field in fields), 3)
            readings = {field: getattr(robot, field) for field in fields}
            if all(value is None for value in readings.values()):
                raise SetupError("state_unavailable", "The robot accepted the account but did not report its state.")
            return readings
    except StatusError as error:
        raise SetupError("device_tls", str(error)) from None
    except ssl.SSLError:
        raise SetupError("device_tls", "Could not verify the robot's TLS connection.") from None
    except OSError:
        raise SetupError("device_unreachable", "The robot did not respond at that address.") from None


def verify_host(host):
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or not all(re.fullmatch(r"(?!-)[a-zA-Z0-9-]{1,63}(?<!-)", part)
                                     for part in host.rstrip(".").split(".")):
            raise ValueError("Podaj adres IP lub nazwę własnej Loony w sieci.") from None
    else:
        if address.is_unspecified or address.is_multicast:
            raise ValueError("Podaj adres własnej Loony w sieci.")
    return host


def read_local_config(path):
    try:
        with path.open("rb") as file:
            return tomllib.load(file)
    except FileNotFoundError:
        return {}


def device_settings(config):
    host = config.get("host")
    fingerprint = config.get("certificate_sha256")
    if host is not None:
        if not isinstance(host, str):
            raise ValueError("W konfiguracji podaj host jako tekst.")
        host = verify_host(host)
    if fingerprint not in (None, ""):
        if not isinstance(fingerprint, str) or not host:
            raise ValueError("W konfiguracji podaj host i certificate_sha256.")
        fingerprint = fingerprint.replace(":", "").lower()
        if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
            raise ValueError("Odcisk SHA-256 musi zawierać 64 cyfry szesnastkowe.")
    return host, fingerprint or None


class Setup:
    def __init__(self, path, config, *, host=None, pin=None):
        from loona_robot.telemetry import configured_tls

        self.path = path
        self.config = config
        self.tls = configured_tls(path, config)
        profile = self.saved_profile()
        self.lock = threading.Lock()
        self.configuring = False
        self.host = host
        self.remembered = bool(host and pin and profile)
        self.pilot = self.make_pilot(host, pin, profile) if self.remembered else None

    def make_pilot(self, host, pin, profile):
        from loona_robot.transport import Reader
        from loona_robot.controller import Pilot

        return Pilot(host, reader_factory=partial(Reader, fingerprint=pin, tls=self.tls), profile=profile)

    def fingerprint(self, host):
        return fingerprint_for(host, self.tls)

    def saved_profile(self):
        from loona_robot.telemetry import configured_profile

        profile = configured_profile(self.path, self.config)
        return profile if valid_profile(profile) else None

    def info(self):
        with self.lock:
            return {"configured": self.pilot is not None, "host": self.host,
                    "saved_account": self.saved_profile() is not None, "remembered": self.remembered}

    def apply(self, host, fingerprint, *, remember=False, region=None, email=None, password=None):
        with self.lock:
            status = self.pilot.status(touch=False) if self.pilot else None
            if self.configuring or (status and (status["phase"] != "idle" or status["busy"])):
                raise SetupError("busy", "Close the current robot session first.")
            self.configuring = True
        try:
            if region is not None:
                from loona_robot.keyi import account_profile

                profile = account_profile(email, password, region, **self.tls)
            else:
                profile = self.saved_profile()
                if profile is None:
                    raise SetupError("profile_missing", "Choose another account and sign in first.")
            readings = verify_device(host, fingerprint, profile, self.tls)
            new_pilot = self.make_pilot(host, fingerprint, profile)
            new_pilot.readings = {**readings, "posture": None,
                                  "time": datetime.now().astimezone().isoformat(timespec="seconds")}
            new_pilot.readings_at = time.monotonic()
            if remember:
                try:
                    save_config(self.path, self.config, host, fingerprint, profile)
                except OSError:
                    raise SetupError("save_failed", "Could not save the local configuration.") from None
            with self.lock:
                if remember:
                    self.config = {**self.config, "account": profile}
                self.pilot, self.host = new_pilot, host
                self.remembered = remember
            return {"readings": readings, "remembered": remember}
        finally:
            with self.lock:
                self.configuring = False

    def status(self, *, touch=True):
        with self.lock:
            if self.pilot:
                status = self.pilot.status(touch=touch)
                return {**status, "busy": self.configuring or status["busy"]}
            return {"phase": "idle", "mode": None, "posture": None, "busy": self.configuring,
                    "events": [], "readings": None, "media": None, "drive_state": "unknown"}

    def submit(self, action, parameters):
        with self.lock:
            if self.configuring or self.pilot is None:
                raise ValueError("Complete robot setup first.")
            return self.pilot.submit(action, parameters)

    def refresh_session(self, identifier):
        with self.lock:
            return bool(self.pilot and self.pilot.refresh_session(identifier))

    def operation(self, identifier):
        with self.lock:
            return self.pilot.operation(identifier) if self.pilot else None

    def get_media(self, peer):
        with self.lock:
            return self.pilot.get_media(peer) if self.pilot else None

    def close(self, *, timeout=15):
        if self.pilot:
            self.pilot.close(timeout=timeout)
