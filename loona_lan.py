"""Sesja własnej Loony przez project_loona z Windowsa."""

import argparse
import getpass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import threading
import time

DATA = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "LoonaRobot"
SDK = Path(os.environ.get("LOONA_SDK_DIR", DATA / "project_loona-8539e662")).expanduser()
PROFILE = DATA / "account.json"
REGIONS = ("US", "EU", "JP", "CN")
PILOT_MODE = 1000
OBSERVATION_SECONDS = 60
PULSE_SECONDS = 0.3
PILOT_SPEED = 40
PILOT_POSE = dict(left_waist=400, right_waist=400, left_ear=1200, right_ear=1200)
VERSION_PATTERN = re.compile(rb"\b\d+\.\d+\.\d+(?:\.\d+)?\b")
if not (SDK / "loona/client.py").is_file():
    sys.exit("Brak lokalnego project_loona. Zobacz wymagania w README.md.")
sys.path.insert(0, str(SDK))
from loona import LoonaClient, protocol

LOGIN_LOCK = threading.Lock()


class Reader(LoonaClient):
    """Jedno gniazdo i synchroniczne zapytania bez inicjalizacji ustawień robota."""

    def __init__(self, *args, fingerprint=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fingerprint = fingerprint

    def open_reader(self, tls):
        if self.fingerprint is None:
            raise ValueError("Skonfiguruj odcisk SHA-256 certyfikatu własnej Loony.")
        if hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest() != self.fingerprint:
            raise ValueError("Odcisk urządzenia nie zgadza się z lokalną konfiguracją.")
        self._sock = tls
        self.connected = True
        self.posture = None
        self.firmware = None
        self.volume = None
        self.pulse()

    def _update_state(self, frame):
        super()._update_state(frame)
        if frame.command == protocol.COMM_CURRENT_MODE and len(frame.body) >= 4:
            mode = int.from_bytes(frame.body[:4], "little", signed=True)
            if mode >= 0:
                self.mode = mode
        elif frame.command == 404 and len(frame.body) >= 4:
            code = int.from_bytes(frame.body[:4], "little", signed=True)
            if code in (40000, 50000):
                self.posture = code
        elif frame.command == protocol.COMM_ASK_VERSION:
            versions = VERSION_PATTERN.findall(frame.body)
            if versions:
                self.firmware = " / ".join(value.decode("ascii") for value in dict.fromkeys(versions))
        elif (frame.command == protocol.SYSTEM_SETTING
              and frame.body.startswith(protocol.int32(protocol.SYSTEM_SETTING_GET_INFO))):
            try:
                info = json.loads(frame.body[4:])
            except (ValueError, UnicodeError):
                return
            volume = info.get("volume") if isinstance(info, dict) else None
            if isinstance(volume, str) and re.fullmatch(r"[0-9]{1,3}", volume):
                volume = int(volume)
            if type(volume) is int and 0 <= volume <= 100:
                self.volume = volume

    def request_readings(self, *, mode=False, details=False):
        if mode:
            self.send(protocol.COMM_CURRENT_MODE)
        self.send(protocol.COMM_BATTERY)
        if details:
            self.send(protocol.COMM_ASK_VERSION)
            self.send(protocol.SYSTEM_SETTING, protocol.int32(protocol.SYSTEM_SETTING_GET_INFO))

    def steer(self, angle=None, *, speed=PILOT_SPEED):
        """Angle=None sends neutral wheels with the default pilot pose."""
        self.drive(speed=0 if angle is None else speed, radian=angle or 0, **PILOT_POSE)

    def pulse(self):
        self.send(protocol.COMM_HEARTBEAT)
        self.next_heartbeat = time.monotonic() + 3

    def receive_until(self, matches, timeout):
        deadline = time.monotonic() + timeout
        previous_timeout = self._sock.gettimeout()
        try:
            while (now := time.monotonic()) < deadline:
                if now >= self.next_heartbeat:
                    self._sock.settimeout(1)
                    self.pulse()
                    continue
                self._sock.settimeout(min(deadline, self.next_heartbeat) - now)
                try:
                    data = self._sock.recv(16384)
                except TimeoutError:
                    continue
                if not data:
                    raise ConnectionError("Loona zamknęła sesję.")
                matched = None
                for frame in self._decoder.feed(data):
                    self._update_state(frame)
                    if matches(frame) and matched is None:
                        matched = frame
                if matched is not None:
                    return matched
            return None
        finally:
            self._sock.settimeout(previous_timeout)

    def send_and_wait(self, command, body=b"", timeout=5.0):
        self.send(command, body)
        return self.receive_until(lambda frame: frame.command == command, timeout)

    def confirm_pilot(self):
        self.mode = None
        self.enter_drive()
        join = protocol.int32(protocol.CONTROL_DRIVE_JOIN)
        accepted = False

        def ready(frame):
            nonlocal accepted
            if frame.command == protocol.CONTROL_DRIVE_MODEL and frame.body.startswith(join):
                if frame.body != join + protocol.int32(0):
                    raise ValueError("Loona nie potwierdziła wejścia w tryb pilota.")
                accepted = True
            return accepted and self.mode == PILOT_MODE

        if self.receive_until(ready, 1.5) is None:
            self.send(protocol.COMM_CURRENT_MODE)
            self.receive_until(ready, 4)
        if not accepted or self.mode != PILOT_MODE:
            raise ValueError("Brak potwierdzenia trybu pilota.")

    def observe_after_stop(self):
        changed = self.receive_until(
            lambda frame: frame.command == protocol.COMM_CURRENT_MODE
            and len(frame.body) >= 4
            and int.from_bytes(frame.body[:4], "little", signed=True) != PILOT_MODE,
            OBSERVATION_SECONDS,
        )
        if changed is not None:
            mode = int.from_bytes(changed.body[:4], "little", signed=True)
            raise ValueError(f"W trakcie obserwacji Loona zgłosiła zmianę trybu na {mode}.")
        print(f"Sesja pozostała otwarta przez {OBSERVATION_SECONDS} s po STOP.")


def account_profile(email, password, region):
    if region not in REGIONS:
        raise ValueError("Nieznany region.")
    if not email or not password:
        raise ValueError("Wpisz e-mail i hasło.")
    with LOGIN_LOCK:
        tools_path = str(SDK / "tools")
        if tools_path not in sys.path:
            sys.path.insert(0, tools_path)
        import loona_login

        host = loona_login.REGION_HOSTS[region]
        context_factory = loona_login._ssl_context
        context = context_factory()
        context.check_hostname = True
        loona_login._ssl_context = lambda: context
        try:
            result = loona_login.login(email, password, region)
        except SystemExit:
            raise ValueError("KEYi odrzuciło logowanie. Sprawdź region i dane konta.") from None
        finally:
            loona_login._ssl_context = context_factory
    account = result.get("user_info") or {}
    robots = account.get("robot_info") or []
    if not robots:
        raise ValueError("KEYi nie zwróciło żadnej Loony na tym koncie. Sprawdź region.")
    user_id = int(account.get("user_id") or 0)
    if user_id <= 0:
        raise ValueError("Brak ID konta w odpowiedzi KEYi.")
    guide = int(account.get("finish_guide") or 0)
    if 0 < guide < 50:
        guide = 50
    return {"user_id": user_id, "host": host, "guide": guide}


def login():
    if not sys.stdin.isatty():
        raise ValueError("Logowanie wymaga lokalnego terminala.")
    region = input("Region konta KEYi [EU/US/JP/CN, Enter = EU]: ").strip().upper() or "EU"
    email = input("E-mail konta Hello Loona: ").strip()
    password = getpass.getpass("Hasło Hello Loona (wpisywane znaki są ukryte): ")
    profile = account_profile(email, password, region)
    DATA.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=DATA, mode="w", delete=False, encoding="utf-8") as f:
        json.dump(profile, f)
    try:
        os.replace(f.name, PROFILE)
    finally:
        Path(f.name).unlink(missing_ok=True)
    print("Logowanie zakończone. Zapisano profil do następnych połączeń lokalnych.")
    return profile


def authenticate(robot, profile):
    result = robot.authenticate(**profile, timeout=4)
    if not result:
        raise ValueError("Brak odpowiedzi na logowanie lokalne.")
    if result.get("res") is not True:
        raise ValueError("Robot odrzucił autoryzację konta.")
    print("Loona zaakceptowała konto.")


def read_status(robot, profile):
    authenticate(robot, profile)
    mode = robot.ask_mode(timeout=2)
    if mode is None or len(mode.body) < 4 or robot.mode is None:
        raise ValueError("Brak potwierdzonego trybu urządzenia.")
    print(f"Tryb urządzenia: {robot.mode}.")
    version = robot.ask_version(timeout=2)
    if version is None or not version.body:
        raise ValueError("Brak danych wersji w odpowiedzi robota.")
    if robot.firmware:
        print("Wersja:", robot.firmware)
    else:
        print(f"Odpowiedź na odczyt wersji: {len(version.body)} B.")


MOVEMENTS = {
    "turn-stop": (0, "skręt w prawo", "SKRET"),
    "opposite-turn-stop": (181, "skręt w lewo", "SKRET"),
    "forward-stop": (270, "jazdę do przodu", "RUCH"),
    "backward-stop": (90, "jazdę do tyłu", "RUCH"),
}


def move_and_stop(robot, angle, label):
    """Wyślij pojedynczy ruch i STOP także po przerwaniu oczekiwania."""
    robot.confirm_pilot()
    if robot.posture == 40000:
        raise ValueError("Loona zgłosiła złożoną postawę. Potrzebuje osobnego polecenia wstania.")
    print(f"Loona potwierdziła tryb pilota ({PILOT_MODE}). Wysyłam {label}.", flush=True)
    try:
        robot.steer(angle)
        time.sleep(PULSE_SECONDS)
    finally:
        try:
            robot.steer()
        except OSError:
            print("Błąd wysyłki STOP. Zatrzymaj robot fizycznie!", file=sys.stderr, flush=True)
            raise
    print(f"Wysłano osobny STOP. Sesja pozostaje otwarta przez {OBSERVATION_SECONDS} s.", flush=True)
    robot.observe_after_stop()


def run(host, command, fingerprint):
    movement = MOVEMENTS.get(command)
    if command == "login":
        profile = login()
    elif command == "status" or movement:
        if not PROFILE.is_file():
            raise ValueError("Brak profilu. Uruchom jednorazowo python -m loona_api login.")
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        if movement:
            _, label, confirmation = movement
            if not sys.stdin.isatty() or input(
                "Loona na podłodze, wolne miejsce i operator przy robocie. "
                f"Wpisz {confirmation}, aby wykonać {label}: "
            ).strip() != confirmation:
                raise ValueError("Odwołano próbę ruchu.")
    robot = Reader(host, auto_auth=False, fingerprint=fingerprint)
    context = robot._ssl_context()
    with socket.create_connection((host, robot.port), timeout=4) as raw:
        with context.wrap_socket(raw, server_hostname=host) as tls:
            robot.open_reader(tls)
            print(f"{tls.version()} na {host}. Łańcuch i odcisk serwera zgodne.")
            if command == "probe":
                tls.settimeout(2)
                try:
                    if not tls.recv(4096):
                        raise ConnectionError("Serwer zakończył połączenie.")
                except TimeoutError:
                    pass
                if not tls.session.has_ticket:
                    raise ValueError("Brak biletu sesji TLS. Wynik nierozstrzygnięty.")
                print("Odebrano bilet sesji TLS. Autoryzacja konta wymaga polecenia status.")
            else:
                read_status(robot, profile)
                if movement:
                    angle, label, _ = movement
                    move_and_stop(robot, angle, label)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("probe", "login", "status", *MOVEMENTS))
    parser.add_argument("--host", required=True)
    parser.add_argument("--fingerprint", required=True, help="Odcisk SHA-256 certyfikatu robota.")
    args = parser.parse_args()
    try:
        run(args.host, args.command, args.fingerprint)
    except (OSError, ValueError, http.client.HTTPException, EOFError) as exc:
        print(f"Próba przerwana. {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
