"""First-run configuration shared by the local web panel and CLI."""

import hashlib
from datetime import datetime
import json
import os
from functools import partial
from pathlib import Path
import socket
import ssl
import tempfile
import threading
import time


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


def save_config(path, host, fingerprint, profile, sdk_dir=None):
    lines = [f"host = {json.dumps(host)}", f"certificate_sha256 = {json.dumps(fingerprint)}"]
    if sdk_dir:
        lines.append(f"sdk_dir = {json.dumps(str(sdk_dir), ensure_ascii=False)}")
    lines.extend(["", "[account]", f"user_id = {profile['user_id']}",
                  f"host = {json.dumps(profile['host'])}", f"guide = {profile['guide']}"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False) as file:
        file.write("\n".join(lines) + "\n")
        temp = Path(file.name)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def client_sdk():
    try:
        import loona_lan
    except SystemExit:
        raise SetupError("sdk_missing", "Install or select the local project_loona library first.") from None
    return loona_lan


def fingerprint_for(host):
    sdk = client_sdk()
    robot = sdk.Reader(host, auto_auth=False)
    try:
        with socket.create_connection((host, robot.port), timeout=4) as raw:
            with robot._ssl_context().wrap_socket(raw, server_hostname=host) as tls:
                return hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()
    except ssl.SSLError:
        raise SetupError("device_tls", "Could not verify the robot's TLS connection.") from None
    except OSError:
        raise SetupError("device_unreachable", "The robot did not respond at that address.") from None


def verify_device(host, fingerprint, profile):
    sdk = client_sdk()
    robot = sdk.Reader(host, auto_auth=False, fingerprint=fingerprint)
    try:
        with socket.create_connection((host, robot.port), timeout=4) as raw:
            with robot._ssl_context().wrap_socket(raw, server_hostname=host) as tls:
                if hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest() != fingerprint:
                    raise SetupError("pin_mismatch", "The fingerprint changed. Inspect the robot again.")
                robot.open_reader(tls)
                try:
                    sdk.authenticate(robot, profile)
                except ValueError:
                    raise SetupError("account_rejected", "The robot did not accept this account.") from None
                robot.request_readings(mode=True, details=True)
                fields = ("mode", "battery", "firmware", "volume")
                robot.receive_until(lambda _: all(getattr(robot, field) is not None for field in fields), 3)
                readings = {field: getattr(robot, field) for field in fields}
                if all(value is None for value in readings.values()):
                    raise SetupError("state_unavailable", "The robot accepted the account but did not report its state.")
                return readings
    except ssl.SSLError:
        raise SetupError("device_tls", "Could not verify the robot's TLS connection.") from None
    except OSError:
        raise SetupError("device_unreachable", "The robot did not respond at that address.") from None


def native_pilot(config_file, config, host, pin):
    from loona_native_lan import Reader
    from loona_pilot_panel import Pilot
    from loona_status import configured_profile, prepare_connection

    fields = {"ca", "client_cert", "client_key"}
    values = config.get("tls")
    if not isinstance(values, dict) or set(values) != fields:
        raise ValueError("Set ca, client_cert and client_key in the [tls] section.")
    if any(not isinstance(value, str) or not value.strip() for value in values.values()):
        raise ValueError("TLS settings must be local file paths.")
    directory = config_file.resolve().parent
    tls = {key: directory / Path(os.path.expandvars(value)).expanduser() for key, value in values.items()}
    profile = configured_profile(config_file.resolve(), config)
    prepare_connection(host, pin, profile, **tls)
    return Pilot(host, profile=profile, reader_factory=partial(Reader, fingerprint=pin, tls=tls))


class Setup:
    def __init__(self, path, *, host=None, pin=None, profile=None, sdk_dir=None):
        self.path = path
        self.sdk_dir = sdk_dir
        self.lock = threading.Lock()
        self.configuring = False
        self.host = host
        self.profile = profile
        self.remembered = bool(host and pin and profile)
        self.pilot = self.make_pilot(host, pin, profile) if self.remembered else None

    @staticmethod
    def make_pilot(host, pin, profile):
        sdk = client_sdk()
        from loona_pilot_panel import Pilot

        return Pilot(host, reader_factory=partial(sdk.Reader, fingerprint=pin), profile=profile)

    def saved_profile(self):
        if self.profile:
            return self.profile
        try:
            return load_profile(client_sdk().PROFILE)
        except SetupError:
            return None

    def info(self):
        with self.lock:
            return {"configured": self.pilot is not None, "host": self.host,
                    "saved_account": self.saved_profile() is not None, "remembered": self.remembered}

    def apply(self, host, fingerprint, *, remember=False, region=None, email=None, password=None):
        with self.lock:
            if self.configuring or (self.pilot and self.pilot.status(touch=False)["phase"] != "idle"):
                raise SetupError("busy", "Close the current robot session first.")
            self.configuring = True
        try:
            if region is not None:
                try:
                    profile = client_sdk().account_profile(email, password, region)
                except SetupError:
                    raise
                except (ValueError, KeyError, TypeError, ImportError):
                    raise SetupError("login_failed", "KEYi sign-in failed or the account has no robot.") from None
                except OSError:
                    raise SetupError("keyi_unavailable", "The KEYi sign-in service did not respond.") from None
            else:
                profile = self.saved_profile()
                if profile is None:
                    raise SetupError("profile_missing", "Choose another account and sign in first.")
            readings = verify_device(host, fingerprint, profile)
            new_pilot = self.make_pilot(host, fingerprint, profile)
            new_pilot.readings = {**readings, "posture": None,
                                  "time": datetime.now().astimezone().isoformat(timespec="seconds")}
            new_pilot.readings_at = time.monotonic()
            if remember:
                try:
                    save_config(self.path, host, fingerprint, profile, self.sdk_dir)
                except OSError:
                    raise SetupError("save_failed", "Could not save the local configuration.") from None
            with self.lock:
                self.pilot, self.profile, self.host = new_pilot, profile, host
                self.remembered = remember
            return {"readings": readings, "remembered": remember}
        finally:
            with self.lock:
                self.configuring = False

    def status(self, *, touch=True):
        with self.lock:
            if self.pilot:
                return self.pilot.status(touch=touch)
            return {"phase": "idle", "mode": None, "posture": None, "busy": self.configuring,
                    "events": [], "readings": None, "media": None, "drive_state": "unknown"}

    def submit(self, action, parameters):
        with self.lock:
            if self.configuring or self.pilot is None:
                raise ValueError("Complete robot setup first.")
            return self.pilot.submit(action, parameters)

    def operation(self, identifier):
        with self.lock:
            return self.pilot.operation(identifier) if self.pilot else None

    def get_media(self, peer):
        with self.lock:
            return self.pilot.get_media(peer) if self.pilot else None

    def close(self):
        if self.pilot:
            self.pilot.close()
