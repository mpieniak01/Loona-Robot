"""Read battery, firmware and mode from an authenticated Loona on the LAN."""

import argparse
from dataclasses import asdict, dataclass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl
import struct
import time
import tomllib

from loona_robot import protocol as protocol
from loona_robot.setup import connect_device, device_addresses, load_profile, valid_profile


PORT = 9676
MAX_FRAME = protocol.MAX_FRAME
CONNECT_TIMEOUT = 4.0
REPLY_TIMEOUT = 3.0
HEARTBEAT_INTERVAL = 3.0
VERSION = re.compile(rb"\b[0-9]+(?:\.[0-9]+){2,3}\b")


@dataclass(frozen=True)
class Status:
    battery: int
    firmware: str
    mode: int


class StatusError(ValueError):
    """The connection or response cannot be used to report device status."""


def load_config(path):
    try:
        with path.open("rb") as file:
            config = tomllib.load(file)
    except FileNotFoundError:
        raise StatusError("Local configuration missing. Copy loona.example.toml to loona.local.toml.") from None
    host, pin = config.get("host"), config.get("certificate_sha256")
    if not isinstance(host, str) or not isinstance(pin, str):
        raise StatusError("Set host and certificate_sha256 in the local configuration.")
    return host, pin, config


class ReadSession:
    def __init__(self, stream):
        self.stream = stream
        self.next_heartbeat = 0.0

    def _send(self, command, payload=b""):
        self.stream.sendall(protocol.encode_frame(command, payload))

    def _heartbeat(self):
        self.stream.settimeout(REPLY_TIMEOUT)
        self._send(protocol.COMM_HEARTBEAT)
        self.next_heartbeat = time.monotonic() + HEARTBEAT_INTERVAL

    def _read_exactly(self, count, deadline):
        data = bytearray()
        while len(data) < count:
            now = time.monotonic()
            if now >= deadline:
                raise TimeoutError("Loona did not return the requested status in time.")
            if now >= self.next_heartbeat:
                self._heartbeat()
                continue
            self.stream.settimeout(min(deadline, self.next_heartbeat) - now)
            try:
                chunk = self.stream.recv(count - len(data))
            except TimeoutError:
                continue
            if not chunk:
                raise ConnectionError("Loona closed the status connection.")
            data.extend(chunk)
        return data

    def _request(self, command, payload=b""):
        self.stream.settimeout(REPLY_TIMEOUT)
        self._send(command, payload)
        deadline = time.monotonic() + REPLY_TIMEOUT
        while True:
            size, = struct.unpack("<I", self._read_exactly(4, deadline))
            if not 4 <= size <= MAX_FRAME:
                raise StatusError("Loona returned an invalid frame length.")
            response = self._read_exactly(size, deadline)
            if int.from_bytes(response[:4], "little") == command:
                return response[4:]

    def read(self, profile):
        self._heartbeat()
        identity = {"id": str(profile["user_id"]), "host": profile["host"], "guide": profile["guide"]}
        response = self._request(protocol.COMM_CONNECT_INIT, json.dumps(identity).encode("utf-8"))
        try:
            authorization = json.loads(response)
        except ValueError:
            raise StatusError("Loona returned an invalid account response.") from None
        if not isinstance(authorization, dict) or authorization.get("res") is not True:
            raise StatusError("Loona did not authorize this account.")

        mode = self._request(protocol.COMM_CURRENT_MODE)
        if len(mode) < 4 or (mode_number := int.from_bytes(mode[:4], "little", signed=True)) < 0:
            raise StatusError("Loona returned an invalid operating mode.")
        battery = self._request(protocol.COMM_BATTERY)
        if len(battery) < 2 or (percent := int.from_bytes(battery[:2], "little")) > 100:
            raise StatusError("Loona returned an invalid battery reading.")
        firmware = VERSION.search(self._request(protocol.COMM_ASK_VERSION))
        if not firmware:
            raise StatusError("Loona returned no firmware version.")
        return Status(percent, firmware[0].decode("ascii"), mode_number)


def prepare_tls(host, fingerprint, *, ca, client_cert, client_key):
    pin = fingerprint.replace(":", "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", pin):
        raise StatusError("Set the verified SHA-256 fingerprint of your Loona.")
    return pin, device_tls_context(host, ca=ca, client_cert=client_cert, client_key=client_key)


def device_tls_context(host, *, ca, client_cert, client_key):
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        raise StatusError("Use the private IP address of your Loona.") from None
    if ip.is_global or ip.is_unspecified or ip.is_multicast:
        raise StatusError("Use the private IP address of your Loona.")
    try:
        context = ssl.create_default_context(cafile=str(ca))
    except FileNotFoundError:
        raise StatusError("TLS CA file missing. Check [tls].ca.") from None
    # Loona's chain has pathLen without keyCertSign. Python 3.13 enables
    # strict X.509 checks by default. Keep CA verification and the device pin.
    context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    # The pinned fingerprint identifies the device in place of a DNS name.
    context.check_hostname = False
    try:
        context.load_cert_chain(certfile=str(client_cert), keyfile=str(client_key))
    except FileNotFoundError:
        missing = [field for field, path in (("client_cert", client_cert), ("client_key", client_key))
                   if not Path(path).is_file()]
        fields = ", ".join(missing) or "client_cert and client_key"
        raise StatusError(f"TLS client file missing. Check [tls] fields: {fields}.") from None
    return context


def prepare_connection(host, fingerprint, profile, *, ca, client_cert, client_key):
    if not valid_profile(profile):
        raise StatusError("Set a saved profile for the account paired with your Loona.")
    return prepare_tls(device_addresses(host)[0], fingerprint, ca=ca, client_cert=client_cert, client_key=client_key)


def read_status(host, fingerprint, profile, *, ca, client_cert, client_key):
    """Query a local device using an authorized, explicitly supplied TLS identity."""
    pin, context = prepare_connection(host, fingerprint, profile, ca=ca,
                                      client_cert=client_cert, client_key=client_key)
    with connect_device(host, PORT, timeout=CONNECT_TIMEOUT) as connection:
        with context.wrap_socket(connection, server_hostname=host) as stream:
            device_cert = stream.getpeercert(binary_form=True)
            if not device_cert or hashlib.sha256(device_cert).hexdigest() != pin:
                raise StatusError("Loona's certificate fingerprint does not match the configuration.")
            return ReadSession(stream).read(profile)


def configured_profile(config_file, config):
    if "account" in config:
        return config["account"]
    return load_profile(configured_profile_path(config_file, config))


def configured_profile_path(config_file, config):
    if "profile" in config:
        value = config["profile"]
        if not isinstance(value, str) or not value.strip():
            raise StatusError("Set profile to the path of a local account JSON file.")
        path = config_file.resolve().parent / Path(os.path.expandvars(value)).expanduser()
    else:
        data = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
        path = data / "LoonaRobot" / "account.json"
    return path


def configured_tls(config_file, config):
    fields = ("ca", "client_cert", "client_key")
    default_directory = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "LoonaRobot" / "tls"
    values = config.get("tls", {
        "ca": str(default_directory / "ca.pem"),
        "client_cert": str(default_directory / "client.pem"),
        "client_key": str(default_directory / "client.key"),
    })
    if not isinstance(values, dict) or set(values) != set(fields):
        raise StatusError("Set ca, client_cert and client_key in the [tls] section.")
    if any(not isinstance(value, str) or not value.strip() for value in values.values()):
        raise StatusError("TLS settings must be local file paths.")
    directory = config_file.resolve().parent
    return {key: directory / Path(os.path.expandvars(values[key])).expanduser() for key in fields}


def main(argv=None, *, default_config=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=default_config or Path.cwd() / "loona.local.toml")
    parser.add_argument("--ca", type=Path, help="Trusted device CA in PEM format")
    parser.add_argument("--client-cert", type=Path, help="Authorized client certificate in PEM format")
    parser.add_argument("--client-key", type=Path, help="Local key for the authorized certificate")
    parser.add_argument("--check-config", action="store_true", help="Validate local settings without connecting")
    args = parser.parse_args(argv)
    try:
        host, pin, config = load_config(args.config)
        profile = configured_profile(args.config, config)
        tls_files = {"ca": args.ca, "client_cert": args.client_cert, "client_key": args.client_key}
        if all(value is None for value in tls_files.values()):
            tls_files = configured_tls(args.config, config)
        elif any(value is None for value in tls_files.values()):
            raise StatusError("Supply all three TLS flags or use the [tls] section.")
        if args.check_config:
            prepare_connection(host, pin, profile, **tls_files)
            print("Local configuration passed. Robot acceptance is checked during a live status read.")
            return 0
        status = read_status(host, pin, profile, **tls_files)
    except (OSError, ValueError, TypeError) as error:
        parser.exit(1, f"Could not read Loona status: {error}\n")
    print(json.dumps(asdict(status)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
