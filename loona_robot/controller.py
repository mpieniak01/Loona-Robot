"""Lokalny panel do pojedynczych prób ruchu Loony."""

from collections import deque
from contextlib import suppress
from datetime import datetime
import json
from pathlib import Path
from queue import Empty, Queue
import threading
import time
from uuid import uuid4

from loona_robot.transport import (MOVEMENTS, PILOT_MODE, PILOT_POSE, PILOT_SPEED, PROFILE, PULSE_SECONDS,
                              Reader, authenticate, protocol, system_info_values)
from .settings import PRIVACY_SWITCHES, recharge_matches, recharge_settings, system_settings_values
from .setup import Setup, connect_device, device_settings, read_local_config
from .media import CameraSession, Video, wrtc
from .blockly import DISPLAY_TIMEOUT, ProgramCancelled, display_archive, run_ear_lights, run_program


PANEL_TIMEOUT = 30
MEDIA_CLOSE_TIMEOUT = 2.0
MOVEMENT_TOKEN_SECONDS = 1.5
MOVEMENT_QUEUE_SECONDS = 0.350
BLOCKLY_ACTIONS = ("blockly-ear-lights", "blockly-display")
READINGS_INTERVAL = 15
CHARGING_MODE = 18000
CHARGE_ACTIVE = {'releasing', 'waiting_for_dock', 'charging', 'recovering'}
BRIGHTNESS_MIN = 10
BRIGHTNESS_MAX = 100
OPERATIONS_LIMIT = 150
PRESET_ACTIONS = {
    "make-a-face": (21, "Zrób minę", 5),
    "shy": (20, "Zawstydzenie", 5),
}
HEAD_ACTIONS = {
    "raise-head": (700, "Podnieś głowę"),
    "lower-head": (PILOT_POSE["left_waist"], "Opuść głowę"),
}
POSE_AXES = {
    "head": (("left_waist", "right_waist"), 100, 1300, "Pozycja głowy"),
    "left-ear": (("left_ear",), 600, 2400, "Lewe ucho"),
    "right-ear": (("right_ear",), 600, 2400, "Prawe ucho"),
}
DANCES = (101, 201, 301, 401)
TERMINAL_STATES = {"completed", "cancelled", "failed"}
READING_COMMANDS = {protocol.COMM_CURRENT_MODE, protocol.COMM_BATTERY, protocol.COMM_ASK_VERSION,
                    protocol.SYSTEM_SETTING, 404}
# Time offsets in milliseconds, speeds and angles from the left joystick in
# Wesoły wyścig before any head input. The final row is the separate STOP.
TURN_PROFILES = {
    "opposite-turn-stop": (
        (0, 3, 141), (35, 9, 154), (84, 15, 157), (116, 20, 159), (151, 28, 161),
        (183, 34, 162), (215, 42, 163), (248, 48, 165), (414, 59, 167), (533, 65, 170),
        (583, 70, 174), (816, 0, 0),
    ),
    "turn-stop": (
        (0, 12, 36), (31, 16, 30), (65, 18, 22), (101, 29, 16), (132, 37, 16),
        (165, 44, 17), (251, 54, 17), (514, 62, 14), (702, 0, 0),
    ),
}


class PilotMedia(CameraSession):
    def __init__(self, robot):
        self.to_browser = Queue()
        self.to_robot = Queue(maxsize=128)
        super().__init__(robot, self)
        self.phase = "connecting"
        self.error = None
        self.deadline = time.monotonic() + 15
        self.video = Video()
        self.close_deadline = 0.0

    def status(self):
        return {"id": self.client_id, "phase": self.phase,
                "frame_age_seconds": self.video.status()["frame_age_seconds"]}

    def receive(self, frame):
        command, data = self.parse(frame)
        if command == wrtc.SUB_SESSION and data.get("session_type") == wrtc.ST_ACCEPTED:
            if self.phase == "connecting" and self.matches_session(data):
                if data.get("result") is True:
                    self.phase = "accepted"
                    self.to_browser.put({"type": "go"})
                else:
                    self.error = "Loona odmówiła otwarcia audio i wideo."
            return False
        try:
            return super().receive(frame)
        except ConnectionError as error:
            self.error = str(error)
            return False

    def process_messages(self, now):
        for _ in range(4):
            try:
                message = self.to_robot.get_nowait()
            except Empty:
                break
            if message["type"] == "connected":
                # A browser signal alone cannot establish a fresh robot session.
                if self.phase == "connecting":
                    self.error = "Brak potwierdzenia otwarcia WebRTC przez Loonę."
                    break
                self.phase = "connected"
            elif message["type"] in ("closed", "disconnected"):
                self.error = "Przeglądarka zakończyła połączenie WebRTC."
            else:
                self.send_browser_message(message)
        if self.phase != "connected" and now >= self.deadline:
            self.error = "Przekroczono czas łączenia audio i wideo."
        return self.error


class _Pulse:
    """One wheel impulse. Only the session loop may start another one."""

    def __init__(self, deadline, operation):
        self.deadline = deadline
        self.operation = operation
        self.interrupt = threading.Event()
        self.teleop = False
        self.stopped = False
        self.error = None


class Pilot:
    def __init__(self, host, *, reader_factory=None, profile_path=None, profile=None):
        self.host = host
        self.reader_factory = reader_factory
        self.profile_path = Path(profile_path) if profile_path is not None else None
        self.profile = profile
        self.lock = threading.RLock()
        self._tokens = deque(maxlen=32)
        self._movement_until = 0.0
        self._movement_session = None
        self._pulse = None
        self._drive_failed = False
        self.phase = "idle"
        self.mode = self.posture = None
        self.drive_state = "unknown"
        self.pose = PILOT_POSE.copy()
        self.moving = False
        self.pending = None
        self.pending_archive = None
        self.settings_operation = None
        self.closing_operation = None
        self.worker = None
        self.session_operation = None
        self.session_expiring = False
        self.last_seen = time.monotonic()
        self.events = deque(maxlen=150)
        self.event_number = 0
        self.operations = {}
        self.readings = None
        self.readings_at = None
        self.media = None
        self.media_request = None
        self.media_stopping = None
        self.blockly_running = False
        self.charge_cycle = None
        self.charge_worker = None
        self.charge_cancel = threading.Event()
        self.charge_shutdown = threading.Event()
        self.charge_hold_owner = None

    def log(self, message):
        self.event_number += 1
        self.events.append({
            "id": self.event_number,
            "time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "message": message,
        })

    def _movement_token(self, now):
        if (not self.session_operation or self.phase != "active" or self.mode != PILOT_MODE or self.posture == 40000
                or self.pending or self.moving or self.blockly_running or self._drive_failed
                or self.session_expiring or self.closing_operation or self.charging_active()):
            return None
        token = str(uuid4())
        self._tokens.append((token, self.session_operation, now + MOVEMENT_TOKEN_SECONDS))
        return token

    def _consume_movement(self, token, submitted):
        now = time.monotonic()
        for value, session, expiry in self._tokens:
            if value == token and session == self.session_operation:
                until = min(expiry, submitted + MOVEMENT_QUEUE_SECONDS)
                if now < until and not self._drive_failed:
                    self._tokens.clear()
                    self._movement_session = session
                    self._movement_until = until
                    return
                break
        raise ValueError("Brak aktualnej zgody na ruch. Odśwież stan i ponownie wybierz kierunek.")

    def settings_pending(self):
        return self.settings_operation is not None and self.settings_operation["state"] in ("queued", "sent")

    def touch_session(self, now):
        self.last_seen = now
        if not self.charging_active():
            self.charge_hold_owner = None

    def status(self, *, touch=True):
        with self.lock:
            now = time.monotonic()
            if touch:
                self.touch_session(now)
            return {"phase": self.phase, "mode": self.mode, "posture": self.posture,
                    "movement_token": self._movement_token(now),
                    "charge_cycle": self.charge_cycle.copy() if self.charge_cycle else None,
                    "busy": (self.charging_active() or self.moving or self.blockly_running or self.pending is not None
                             or self.settings_pending() or self.closing_operation is not None),
                    "events": list(self.events),
                    "readings": {**self.readings, "age_seconds": max(0.0, now - self.readings_at)}
                    if self.readings is not None else None,
                    "dances": DANCES,
                    "drive_state": self.drive_state,
                    "pose": {axis: self.pose[fields[0]] for axis, (fields, _, _, _) in POSE_AXES.items()}
                    if self.phase == "active" else None,
                    "media_stopping": self.media_stopping is not None,
                    "media": self.media.status() if self.media else None}

    def refresh_session(self, identifier):
        with self.lock:
            if (not identifier or self.session_operation != identifier or self.session_expiring
                    or self.closing_operation is not None):
                return False
            self.touch_session(time.monotonic())
            return True

    def operation(self, identifier):
        with self.lock:
            operation = self.operations.get(str(identifier))
            return operation.copy() if operation is not None else None

    def new_operation(self, action):
        now = datetime.now().astimezone().isoformat(timespec="milliseconds")
        operation = {"id": str(uuid4()), "action": action, "state": "queued",
                     "created_at": now, "updated_at": now, "detail": None}
        self.operations[operation["id"]] = operation
        if len(self.operations) > OPERATIONS_LIMIT:
            # Reads and other one-shot commands may finish at "confirmed".
            # A confirmed pilot/show or media negotiation still has an owner.
            oldest = next((identifier for identifier, record in self.operations.items()
                           if record["state"] in TERMINAL_STATES
                           or (record["state"] == "confirmed" and identifier != self.session_operation
                               and record["action"] != "media-open")), None)
            if oldest is not None:
                del self.operations[oldest]
        return operation

    @staticmethod
    def set_operation(operation, state, detail):
        if operation is not None and operation["state"] not in TERMINAL_STATES:
            operation.update(state=state, detail=detail,
                             updated_at=datetime.now().astimezone().isoformat(timespec="milliseconds"))

    def get_media(self, peer):
        with self.lock:
            return self.media if self.media and self.media.client_id == peer else None

    def update_readings(self, robot, *, received=False):
        readings = {"battery": robot.battery, "firmware": robot.firmware, "volume": robot.volume,
                    "brightness": robot.brightness, "mode": robot.mode, "posture": robot.posture,
                    "settings": getattr(robot, "settings", None)}
        if all(value is None for value in readings.values()):
            return
        changed = self.readings is None or any(self.readings.get(key) != value for key, value in readings.items())
        if changed or received:
            self.readings = {**readings, "time": datetime.now().astimezone().isoformat(timespec="seconds")}
            self.readings_at = time.monotonic()

    def submit(self, action, message):
        submitted = time.monotonic()
        archive = None
        if action == "blockly-display":
            archive = display_archive(message.get("content_type"), message.get("data"))
        with self.lock:
            if action == "charge-start":
                return self.start_charge_cycle(message)
            if action == "charge-cancel" or (action == "stop" and self.charging_active()
                                                and threading.current_thread() is not self.charge_worker):
                if not self.charging_active():
                    raise ValueError("Brak bieżącego cyklu ładowania.")
                self.charge_cancel.set()
                operation = self.new_operation(action)
                self.set_operation(operation, "confirmed", "Zlecono odzyskanie sesji.")
                return operation.copy()
            if self.charging_active() and threading.current_thread() is not self.charge_worker and action != "note":
                raise ValueError("Trwa cykl ładowania. Użyj przycisku odzyskania sesji.")
            if action == "note":
                note = message.get("text")
                if not isinstance(note, str) or not note.strip() or len(note) > 280:
                    raise ValueError("Wpisz obserwację do 280 znaków.")
                operation = self.new_operation(action)
                self.log("Obserwacja operatora · " + note.strip())
                self.set_operation(operation, "completed", "Zapisano obserwację.")
                return operation.copy()
            if action in ("stop", "close"):
                return self.submit_interrupt(action).copy()
            if self.closing_operation is not None or self.session_expiring:
                raise ValueError("Poczekaj na zamknięcie bieżącej sesji.")
            if self.blockly_running:
                raise ValueError("Poczekaj na zakończenie programu Blockly.")
            if action in ("media-open", "media-close"):
                if self.phase != "active" or self.mode != PILOT_MODE or self.media_request:
                    raise ValueError("Poczekaj na gotową sesję pilota.")
                if action == "media-open":
                    if self.media_stopping:
                        raise ValueError("Loona nie potwierdziła jeszcze zamknięcia mediów. "
                                         "Poczekaj chwilę przed otwarciem nowego podglądu.")
                    if self.media or self.pending or self.moving:
                        raise ValueError("Audio i wideo są otwarte lub trwa inna akcja.")
                if action == "media-close" and "media_id" in message and (
                        self.media is None or self.media.client_id != message["media_id"]):
                    raise ValueError("Ta sesja audio i wideo została już zamknięta.")
                self.media_request = self.new_operation(action)
                return self.media_request.copy()
            if action in ("open", "read-state", "dance"):
                if action == "read-state" and self.phase == "active":
                    if self.pending is not None or self.moving:
                        raise ValueError("Poczekaj na zakończenie bieżącej komendy.")
                    self.pending = self.new_operation(action)
                    return self.pending.copy()
                if self.phase != "idle":
                    raise ValueError("Sesja jest już otwarta lub trwa jej otwieranie.")
                read_only = action == "read-state"
                dance = None
                if action == "dance":
                    dance = message.get("number")
                    if type(dance) is not int or dance not in DANCES:
                        raise ValueError("Wybierz wariant pokazu z listy.")
                    if message.get("observed_ready") is not True:
                        raise ValueError("Potwierdź gotowość robota i wolne miejsce.")
                self.phase = "reading" if read_only else "dance-starting" if dance else "connecting"
                self.mode = self.posture = None
                self.drive_state = "unknown"
                self.pose = PILOT_POSE.copy()
                self.last_seen = time.monotonic()
                label = {"open": "Otwieranie sesji pilota", "read-state": "Odczyt stanu",
                         "dance": f"Otwieranie pokazu {dance}"}[action]
                self.log(label)
                operation = self.new_operation(action)
                if action != "read-state":
                    self.session_operation = operation["id"]
                self.worker = threading.Thread(target=self.run, args=(read_only, dance, operation),
                                               name="loona-pilot", daemon=True)
                self.worker.start()
                return operation.copy()
            if (action not in MOVEMENTS and action not in PRESET_ACTIONS and action not in HEAD_ACTIONS
                    and action not in ("stand", "pose", "brightness", "privacy", "recharge", *BLOCKLY_ACTIONS)):
                raise ValueError("Nieznana akcja.")
            if self.phase != "active" or self.mode != PILOT_MODE or self.pending or self.moving:
                raise ValueError("Poczekaj na gotową sesję i zakończenie poprzedniej komendy.")
            if self.posture == 40000 and action not in ("stand", "brightness", "privacy", "recharge", *BLOCKLY_ACTIONS):
                raise ValueError("Loona zgłosiła złożoną postawę. Najpierw użyj przycisku Wstań.")
            if action == "stand" and self.posture != 40000:
                raise ValueError("Przycisk Wstań jest dostępny po sygnale 40000.")
            if action in BLOCKLY_ACTIONS:
                if self.media_request or self.media_stopping or (self.media and self.media.phase != "connected"):
                    raise ValueError("Poczekaj na zakończenie przełączania wideo.")
                enabled = message.get("enabled")
                if action == "blockly-ear-lights" and type(enabled) is not bool:
                    raise ValueError("Wybierz, czy włączyć obie diody uszu.")
                self.pending = self.new_operation(action)
                if archive is None:
                    self.pending["enabled"] = enabled
                self.pending_archive = archive
                return self.pending.copy()
            if action in ("privacy", "recharge") and self.settings_pending():
                raise ValueError("Poczekaj na potwierdzenie bieżącego ustawienia.")
            if action == "recharge":
                if self.drive_state != "stop_sent":
                    raise ValueError("Najpierw zatrzymaj napęd Loony.")
                settings = (self.readings or {}).get("settings") or {}
                values = recharge_settings(settings, message.get("settings") or {})
                self.pending = self.new_operation(action)
                self.pending["settings"] = values
                self.settings_operation = self.pending
                return self.pending.copy()
            if action == "privacy":
                key, enabled = message.get("key"), message.get("enabled")
                if key not in PRIVACY_SWITCHES or type(enabled) is not bool:
                    raise ValueError("Nieobsługiwane ustawienie prywatności.")
                if self.drive_state != "stop_sent":
                    raise ValueError("Najpierw zatrzymaj napęd Loony.")
                settings = (self.readings or {}).get("settings") or {}
                if key not in settings:
                    raise ValueError("Loona nie zwróciła tego ustawienia.")
                self.pending = self.new_operation(action)
                self.pending.update(key=key, enabled=enabled)
                self.settings_operation = self.pending
                return self.pending.copy()
            if action == "brightness":
                level = message.get("level")
                if type(level) is not int or not BRIGHTNESS_MIN <= level <= BRIGHTNESS_MAX:
                    raise ValueError(f"Wybierz jasność z zakresu {BRIGHTNESS_MIN}–{BRIGHTNESS_MAX}.")
                self.pending = self.new_operation(action)
                self.pending["level"] = level
                return self.pending.copy()
            if message.get("observed_ready") is not True:
                raise ValueError("Potwierdź gotowość robota i wolne miejsce.")
            if action in MOVEMENTS:
                self._consume_movement(message.get("movement_token"), submitted)
            if action == "pose":
                axis = message.get("axis")
                position = message.get("position")
                if axis not in POSE_AXES:
                    raise ValueError("Wybierz głowę lub jedno ucho.")
                _, minimum, maximum, _ = POSE_AXES[axis]
                if type(position) is not int or not minimum <= position <= maximum:
                    raise ValueError(f"Wybierz pozycję z zakresu {minimum}–{maximum}.")
                self.pending = self.new_operation(action)
                self.pending.update(axis=axis, position=position)
            else:
                self.pending = self.new_operation(action)
            return self.pending.copy()

    def charging_active(self):
        return bool(self.charge_cycle and self.charge_cycle["phase"] in CHARGE_ACTIVE)

    def start_charge_cycle(self, message):
        if self.settings_pending():
            raise ValueError("Poczekaj na potwierdzenie bieżącego ustawienia.")
        if (message.get("observed_ready") is not True or self.charging_active()
                or self.phase != "active" or self.mode != PILOT_MODE or self.drive_state != "stop_sent"
                or self.pending or self.moving or self.blockly_running or self.media or self.media_request
                or self.media_stopping or self.closing_operation or self.session_expiring):
            raise ValueError("Potwierdź wolny przejazd, zatrzymaj robota i zamknij audio/wideo.")
        settings = (self.readings or {}).get("settings") or {}
        if settings.get("is_auto_drive_out") is not True:
            raise ValueError("Włącz automatyczny wyjazd po naładowaniu.")
        target = recharge_settings(settings, {"is_auto_drive_out": True})["auto_exit_charge_max_battery"]
        operation = self.new_operation("charge-start")
        self.charge_cycle = {
            "id": operation["id"], "phase": "releasing", "target_battery": target,
            "battery": None, "mode": None, "detail": "Zwalnianie pilota do dokowania.",
            "session_operation": None, "previous_session_operation": self.session_operation,
        }
        self._tokens.clear()
        self.charge_cancel.clear()
        self.charge_shutdown.clear()
        self.set_operation(operation, "confirmed", "Uruchomiono monitorowanie ładowania.")
        self.charge_worker = threading.Thread(target=self.monitor_charge_cycle, daemon=True, name="loona-charge")
        self.charge_worker.start()
        return operation.copy()

    def charge_update(self, **values):
        with self.lock:
            self.charge_cycle.update(values)

    def charge_command(self, action, *, wait_idle=False):
        operation = self.submit(action, {})
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not self.charge_shutdown.is_set():
            record = self.operation(operation["id"])
            status = self.status(touch=action in ("open", "stop"))
            if record and record["state"] in {"failed", "cancelled"}:
                return None
            if (record and record["state"] in {"confirmed", "completed"}
                    and (not wait_idle or status["phase"] == "idle")):
                return record
            self.charge_shutdown.wait(0.2)
        return None

    def recover_charge_session(self):
        self.charge_update(phase="recovering", detail="Odzyskiwanie pilota i potwierdzanie STOP.")
        for _ in range(5):
            if self.charge_shutdown.is_set():
                return None
            if self.status(touch=False)["phase"] == "idle":
                owner = self.charge_command("open")
                if owner:
                    stopped = self.charge_command("stop")
                    with self.lock:
                        if (stopped and self.phase == "active" and self.mode == PILOT_MODE
                                and self.drive_state == "stop_sent" and self.session_operation == owner["id"]):
                            self.charge_hold_owner = owner["id"]
                            return owner["id"]
                if self.status(touch=False)["phase"] == "active":
                    self.charge_command("close", wait_idle=True)
            self.charge_shutdown.wait(12)
        return None

    def monitor_charge_cycle(self):
        try:
            if not self.charge_command("close", wait_idle=True):
                raise ValueError("Nie potwierdzono zwolnienia pilota.")
            self.charge_update(phase="waiting_for_dock", detail="Oczekiwanie na dokowanie Loony.")
            # A fresh charging mode is required before a departure can be inferred.
            charging_seen = False
            departure_samples = 0
            deadline = time.monotonic() + 8 * 3600
            while not self.charge_cancel.is_set() and not self.charge_shutdown.is_set():
                if time.monotonic() >= deadline:
                    raise ValueError("Upłynął czas oczekiwania na zakończenie ładowania.")
                before = self.readings_at
                reading = self.charge_command("read-state", wait_idle=True)
                with self.lock:
                    sample = self.readings or {}
                    battery, mode = sample.get("battery"), sample.get("mode")
                    fresh = reading and self.readings_at != before and type(battery) is int and type(mode) is int
                if fresh:
                    self.charge_update(battery=battery, mode=mode)
                    if mode == CHARGING_MODE:
                        charging_seen = True
                        departure_samples = 0
                        self.charge_update(phase="charging", detail="Loona potwierdziła tryb ładowania.")
                    elif charging_seen and battery >= self.charge_cycle["target_battery"] and mode in (1, 3000):
                        departure_samples += 1
                        if departure_samples >= 2:
                            break
                    else:
                        departure_samples = 0
                else:
                    departure_samples = 0
                self.charge_cancel.wait(15)
            if self.charge_shutdown.is_set():
                return
            owner = self.recover_charge_session()
            if not owner:
                raise ValueError("Nie udało się odzyskać pilota i potwierdzić STOP.")
            cancelled = self.charge_cancel.is_set()
            self.charge_update(phase="cancelled" if cancelled else "completed",
                               session_operation=owner, detail="Odzyskano pilota. Wysłano STOP.")
        except (ValueError, OSError) as error:
            self.charge_update(phase="failed", detail=str(error))

    def submit_interrupt(self, action):
        self._tokens.clear()
        if self._pulse:
            self._pulse.interrupt.set()
        if self.closing_operation is not None:
            return self.closing_operation
        if action == "stop" and self.pending and self.pending["action"] == "stop":
            return self.pending
        operation = self.new_operation(action)
        if self.phase == "idle":
            self.set_operation(operation, "completed", "Brak aktywnej sesji. Stan napędu jest nieznany.")
            return operation
        self.set_operation(self.pending, "cancelled", "Polecenie zastąpił STOP lub zamknięcie sesji.")
        if self.media_request and (action == "close" or self.media_request["action"] == "media-open"):
            self.set_operation(self.media_request, "cancelled", "Przerwano otwieranie lub zamknięto sesję.")
            self.media_request = None
        self.pending = operation
        self.pending_archive = None
        if action == "close":
            self.closing_operation = operation
        return operation

    def run(self, read_only=False, dance=None, operation=None):
        failure = None
        try:
            profile_path = self.profile_path or PROFILE
            profile = self.profile if self.profile is not None else json.loads(
                profile_path.read_text(encoding="utf-8"))
            robot = (self.reader_factory or Reader)(self.host, auto_auth=False)
            context = robot._ssl_context()
            with connect_device(robot.host, robot.port, timeout=4) as raw:
                with context.wrap_socket(raw, server_hostname=robot.host) as tls:
                    robot.open_reader(tls)
                    authenticate(robot, profile)
                    with self.lock:
                        if self.pending is not None:
                            self.set_operation(operation, "cancelled", "Przerwano otwieranie połączenia.")
                            return
                    if dance:
                        self.run_dance(robot, dance, operation)
                        return
                    if read_only:
                        robot.request_readings(mode=True, details=True)
                        with self.lock:
                            self.set_operation(operation, "sent", "Wysłano zapytania o stan.")
                        robot.receive_until(lambda _frame: robot.battery is not None and robot.mode is not None
                                            and robot.firmware is not None and robot.volume is not None, 3)
                        with self.lock:
                            self.update_readings(robot, received=True)
                            has_readings = any(getattr(robot, field) is not None
                                               for field in ("battery", "mode", "firmware", "volume"))
                            detail = ("Zakończono odczyt stanu Loony." if has_readings
                                      else "Loona nie zwróciła stanu.")
                            self.set_operation(operation, "confirmed" if has_readings else "failed", detail)
                            self.log(detail)
                        return
                    robot.confirm_pilot()
                    with self.lock:
                        self.phase = "active"
                        self.set_operation(operation, "confirmed", "Loona potwierdziła tryb pilota.")
                        self.log("Loona potwierdziła sesję pilota")
                    try:
                        self.drive_session(robot)
                    finally:
                        try:
                            robot.send(protocol.CONTROL_DRIVE_MODEL, protocol.ints32(2, 0))
                        except OSError:
                            with self.lock:
                                self.set_operation(self.closing_operation, "failed",
                                                   "Nie udało się potwierdzić wysyłki wyjścia z pilota.")
                        else:
                            with self.lock:
                                self.set_operation(self.closing_operation, "completed",
                                                   "Wysłano wyjście z pilota.")
        except (OSError, ValueError, TypeError) as error:
            with self.lock:
                failure = ("Sprawdź format lokalnego profilu Loony."
                           if isinstance(error, TypeError) else str(error))
                if operation and (operation["state"] != "confirmed" or dance is not None):
                    self.set_operation(operation, "failed", failure)
                self.log(f"Sesja przerwana · {failure}")
        finally:
            with self.lock:
                if self.pending and self.pending["action"] in ("stop", "close") and failure is None:
                    self.set_operation(self.pending, "completed", "Sesja zakończona. Stan napędu jest nieznany.")
                else:
                    self.set_operation(self.pending, "failed" if failure else "cancelled",
                                       failure or "Sesja się zakończyła.")
                self.set_operation(self.media_request, "failed" if failure else "cancelled",
                                   failure or "Sesja się zakończyła.")
                if operation and operation["state"] in ("queued", "sent"):
                    self.set_operation(operation, "failed" if failure else "cancelled",
                                       failure or "Sesja się zakończyła.")
                self.phase = "idle"
                self.session_operation = None
                self.charge_hold_owner = None
                self._tokens.clear()
                self._drive_failed = False
                self.session_expiring = False
                self.mode = self.posture = None
                self.drive_state = "unknown"
                self.pending = None
                self.pending_archive = None
                self.settings_operation = None
                self.moving = False
                self.media_request = None
                self.media_stopping = None
                self.closing_operation = None
                self.log("Połączenie zamknięte")

    def run_dance(self, robot, number, operation=None):
        begin_deadline = time.monotonic() + 5
        selected = False
        interrupted = False
        with self.lock:
            if self.pending is not None:
                self.set_operation(operation, "cancelled", "Przerwano otwieranie pokazu.")
                return
        robot.send(protocol.GAME_DANCE, protocol.int32(0))
        end_command = None
        with self.lock:
            self.set_operation(operation, "sent", "Wysłano żądanie wejścia w pokaz.")
        try:
            while True:
                now = time.monotonic()
                with self.lock:
                    self.mode = robot.mode
                    self.update_readings(robot)
                    if self.pending or now - self.last_seen > PANEL_TIMEOUT:
                        self.session_expiring = True
                        end_command = self.pending
                        self.pending = None
                        interrupted = True
                        return
                if not selected and now >= begin_deadline:
                    raise ValueError("Loona nie potwierdziła wejścia w pokaz.")
                frame = robot.receive_until(
                    lambda item: item.command == protocol.GAME_DANCE and len(item.body) >= 8, 0.06)
                if frame is None:
                    continue
                step = int.from_bytes(frame.body[:4], "little", signed=True)
                result = int.from_bytes(frame.body[4:8], "little", signed=True)
                if step == 1 and not selected:
                    if result != 0:
                        raise ValueError("Loona odrzuciła wejście w pokaz.")
                    with self.lock:
                        if self.pending:
                            end_command = self.pending
                            self.pending = None
                            interrupted = True
                            return
                    robot.send(protocol.GAME_DANCE, protocol.int32(number))
                    selected = True
                    with self.lock:
                        self.phase = "dancing"
                        self.drive_state = "moving"
                        self.set_operation(operation, "sent", f"Wysłano wariant pokazu {number}.")
                        self.log(f"Wysłano wariant pokazu {number}")
                elif step == number and selected:
                    if result != 0:
                        raise ValueError("Loona odrzuciła wybrany wariant pokazu.")
                    with self.lock:
                        self.set_operation(operation, "confirmed", f"Loona przyjęła wariant pokazu {number}.")
                        self.log(f"Loona przyjęła wariant pokazu {number}")
                elif step == 3:
                    with self.lock:
                        self.set_operation(operation, "completed", "Loona zgłosiła zakończenie pokazu.")
                    return
        finally:
            try:
                robot.send(protocol.GAME_DANCE, protocol.int32(3))
            except OSError:
                with self.lock:
                    self.drive_state = "unknown"
                    self.set_operation(end_command, "failed", "Nie udało się wysłać wyjścia z pokazu.")
                raise
            else:
                with self.lock:
                    if interrupted:
                        self.set_operation(operation, "cancelled", "Przerwano pokaz.")
                    self.set_operation(end_command, "completed", "Wysłano wyjście z pokazu.")
                    self.drive_state = "stop_sent"
                    self.log("Wysłano wyjście z pokazu · 100000/3")

    def close_media(self, reason):
        with self.lock:
            media, self.media = self.media, None
            if media:
                self.log(reason)
                if not media.stopped:
                    media.close_deadline = time.monotonic() + MEDIA_CLOSE_TIMEOUT
                    self.media_stopping = media
        if media:
            media.video.close()
            media.to_browser.put({"type": "closed"})
            if not media.stopped:
                media.send_session(wrtc.ST_STOP)

    def forget_blockly_media(self):
        with self.lock:
            self.media_stopping = None
            if self.media:
                self.media.stopped = True
        self.close_media("Poprzedni podgląd wygaszono po przełączeniu trybu robota.")

    def run_blockly(self, robot, command, receive, archive=None):
        def cancelled():
            with self.lock:
                return self.pending is not None or time.monotonic() - self.last_seen > PANEL_TIMEOUT

        def progress(state, detail):
            with self.lock:
                self.set_operation(command, state, detail)
                self.log(detail)

        def mode_reply(frame):
            receive(frame)
            return frame.command == protocol.COMM_CURRENT_MODE and len(frame.body) >= 4

        transition_started = False

        def left_pilot(frame):
            receive(frame)
            return (frame.command == protocol.CONTROL_DRIVE_MODEL
                    and frame.body.startswith(protocol.int32(2)))

        def leave_pilot():
            nonlocal transition_started
            progress("sent", "Zlecono chwilowe wyjście z trybu pilota.")
            transition_started = True
            robot.send(protocol.CONTROL_DRIVE_MODEL, protocol.ints32(2, 0))
            reply = robot.receive_until(left_pilot, 1.5)
            if reply is None or reply.body not in (protocol.int32(2), protocol.ints32(2, 0)):
                raise ValueError("Loona nie potwierdziła wyjścia z trybu pilota.")
            self.forget_blockly_media()

        try:
            try:
                if archive is None:
                    run_ear_lights(robot, command["enabled"], receive=receive, cancelled=cancelled, progress=progress)
                else:
                    run_program(robot, archive, receive=receive, cancelled=cancelled, progress=progress,
                                execution_timeout=DISPLAY_TIMEOUT, leave_pilot=leave_pilot)
                outcome = "completed", "Loona zgłosiła zakończenie programu Blockly."
            except ProgramCancelled as error:
                outcome = "cancelled", str(error)
            except ValueError as error:
                outcome = "failed", str(error)

            with self.lock:
                closing = self.closing_operation is not None or time.monotonic() - self.last_seen > PANEL_TIMEOUT
            if not closing and (archive is None or transition_started):
                if transition_started:
                    robot.mode = None
                robot.send(protocol.COMM_CURRENT_MODE)
                robot.receive_until(mode_reply, 0.6)
                if robot.mode != PILOT_MODE:
                    if transition_started:
                        self.forget_blockly_media()
                    try:
                        robot.confirm_pilot()
                    except (OSError, ValueError) as error:
                        raise ValueError(f"Nie udało się przywrócić pilota po Blockly. {error}") from error
                with self.lock:
                    self.mode = PILOT_MODE
        finally:
            with self.lock:
                self.blockly_running = False
        progress(*outcome)

    def _pulse_deadline(self, pulse, deadline):
        """Under lock. A supervised pilot may renew a short-lived deadline."""
        return deadline

    def _steer_head(self):
        """Optional camera target for the wheel packet. Manual pilots use the default pose."""
        return None

    def _send_steering(self, robot, direction=None, speed=None):
        # The drive frame carries both wheel and pose fields. On STOP never
        # execute a queued head change: retain only the last pose actually sent.
        target = self._steer_head()
        pose = PILOT_POSE.copy()
        if direction is None and target is None and self.pose != PILOT_POSE:
            robot.drive(speed=0, radian=0, **self.pose)
            return
        if target is not None and direction is None:
            target = self.pose["left_waist"]
            if type(target) is not int or not 300 <= target <= 550:
                target = None
        if target is not None:
            if type(target) is not int or not 300 <= target <= 550:
                raise ValueError("Invalid steering head target")
            pose.update(left_waist=target, right_waist=target)
            velocity = PILOT_SPEED if speed is None else speed
            robot.drive(speed=velocity if direction is not None else 0, radian=direction or 0, **pose)
        elif direction is None:
            robot.steer()
        elif speed is None:
            robot.steer(direction)
        else:
            robot.steer(direction, speed=speed)
        self.pose = pose

    def _watch_pulse(self, robot, pulse):
        pulse.interrupt.wait(max(0, pulse.deadline - time.monotonic()))
        with self.lock:
            if self._pulse is pulse:
                self._stop_pulse(robot, pulse)

    def _stop_pulse(self, robot, pulse):
        # Both the watchdog and the normal loop enter here under the same lock.
        if pulse.stopped:
            return
        pulse.stopped = True
        pulse.interrupt.set()
        try:
            self.stop_wheels(robot)
        except (OSError, ValueError, TypeError) as error:
            pulse.error = error
            self._drive_failed = True
            self.drive_state = "unknown"
            self.set_operation(pulse.operation, "failed", str(error))
        finally:
            # Stay busy until the session loop has discarded all turn samples.
            self.moving = True

    def _end_motion(self, robot, preset_running):
        with self.lock:
            pulse = self._pulse
            if pulse is None:
                self.stop_wheels(robot, cancel_action=preset_running)
                return
            self._stop_pulse(robot, pulse)
            self._pulse = None
            self.moving = False
            if pulse.error:
                raise pulse.error

    def _start_pulse(self, robot, command, turn_steps):
        action = command["action"]
        angle, label, _ = MOVEMENTS[action]
        with self.lock:
            now = time.monotonic()
            if (now >= self._movement_until or self._movement_session != self.session_operation
                    or self.pending or self._drive_failed or robot.mode != PILOT_MODE
                    or robot.posture == 40000 or now - self.last_seen > PANEL_TIMEOUT):
                self.moving = False
                self.set_operation(command, "cancelled", "Wygasła zgoda na ruch lub zmieniła się sesja.")
                return 0.0
            if action in TURN_PROFILES:
                *steps, (duration, _, _) = TURN_PROFILES[action]
                turn_steps.extend((now + offset / 1000, speed, direction)
                                  for offset, speed, direction in steps)
                deadline = now + duration / 1000
                detail = f"sekwencja lewego joysticka · plan {duration} ms"
            else:
                deadline = now + PULSE_SECONDS
                detail = f"prędkość {PILOT_SPEED} · kąt {angle} · plan {int(PULSE_SECONDS * 1000)} ms"
            pulse = _Pulse(deadline, command)
            try:
                threading.Thread(target=self._watch_pulse, args=(robot, pulse),
                                 name="loona-stop", daemon=True).start()
            except RuntimeError as error:
                turn_steps.clear()
                self.moving = False
                self.set_operation(command, "failed", f"Nie uruchomiono nadzoru STOP. {error}")
                return 0.0
            self._pulse = pulse
            self.log(f"Rozpoczęto {label} · 100 · {detail}")
            return deadline

    def drive_session(self, robot):
        deadline = 0.0
        turn_steps = deque()
        preset_running = False
        next_readings = time.monotonic() + 1
        travel = standing = refresh = opening_media = command = media_command = None
        refresh_deadline = standing_deadline = brightness_deadline = 0.0
        brightness_change = None
        privacy_change = None
        privacy_deadline = privacy_next_read = 0.0
        refreshed = set()
        failed = False

        missing_close = False

        def receive(frame):
            nonlocal brightness_change, privacy_change, missing_close
            if frame.command in READING_COMMANDS:
                with self.lock:
                    self.update_readings(robot, received=True)
                refreshed.add(frame.command)
            with self.lock:
                if (brightness_change
                        and system_info_values(frame).get("brightness") == brightness_change["level"]):
                    detail = f"Jasność ekranu · Loona potwierdziła {brightness_change['level']}"
                    self.set_operation(brightness_change, "confirmed", detail)
                    self.log(detail)
                    brightness_change = None
                if privacy_change:
                    settings = system_settings_values(frame)
                    if settings is not None and (
                            recharge_matches(settings, privacy_change["settings"])
                            if privacy_change["action"] == "recharge"
                            else settings.get(privacy_change["key"]) is privacy_change["enabled"]):
                        detail = "Loona potwierdziła ustawienia ładowania." if privacy_change["action"] == "recharge" else f"Loona potwierdziła ustawienie {privacy_change['key']}."
                        self.set_operation(privacy_change, "confirmed", detail)
                        self.log(detail)
                        privacy_change = None
                if missing_close and self.media and self.media.phase == "connecting":
                    command, data = self.media.parse(frame)
                    if (command == wrtc.SUB_SESSION and data.get("session_type") == wrtc.ST_STOPPED
                            and data.get("session_id") in (None, "")):
                        # One uncorrelated close may belong to the expired peer.
                        missing_close = False
                        return False
                if self.media and self.media.phase != "connecting":
                    missing_close = False
                stopping = self.media_stopping
                if stopping:
                    command, data = stopping.parse(frame)
                    if (command == wrtc.SUB_SESSION and data.get("session_type") == wrtc.ST_STOPPED
                            and stopping.matches_session(data)):
                        self.media_stopping = None
                        self.log("Loona potwierdziła zamknięcie WebRTC.")
                media = self.media
            return media.receive(frame) if media else False

        try:
            while True:
                now = time.monotonic()
                interrupted = robot.mode != PILOT_MODE or robot.posture == 40000
                with self.lock:
                    # ST_STOPPED is sometimes absent after the browser closes ICE.
                    # The old peer is already detached. Only a new operator request
                    # can open another one, with fresh client and wire session IDs.
                    if self.media_stopping and now >= self.media_stopping.close_deadline:
                        missing_close = True
                        self.media_stopping = None
                        self.log("Brak potwierdzenia zamknięcia WebRTC. Następny podgląd użyje nowej sesji mediów.")
                    if self.mode != robot.mode:
                        self.mode = robot.mode
                        self.log(f"Tryb zgłoszony przez Loonę · {self.mode}")
                    if self.posture != robot.posture:
                        self.posture = robot.posture
                        if self.posture == 40000:
                            self.pose = PILOT_POSE.copy()
                        self.log(f"Zdarzenie postawy · {self.posture}")
                    self.update_readings(robot)
                    if standing and robot.posture == 50000:
                        self.set_operation(standing, "confirmed", "Loona zgłosiła postawę 50000.")
                        standing = None
                    elif standing and now >= standing_deadline:
                        self.set_operation(standing, "failed", "Brak potwierdzenia wstania.")
                    if refresh:
                        fields = {protocol.COMM_BATTERY, protocol.COMM_ASK_VERSION, protocol.SYSTEM_SETTING}
                        if fields <= refreshed or now >= refresh_deadline:
                            if fields & refreshed:
                                self.set_operation(refresh, "confirmed", "Loona zwróciła dane stanu.")
                            else:
                                self.set_operation(refresh, "failed", "Brak odpowiedzi na odczyt stanu.")
                            refresh = None
                    if brightness_change and now >= brightness_deadline:
                        self.set_operation(brightness_change, "failed", "Loona nie potwierdziła ustawienia jasności.")
                        brightness_change = None
                    if privacy_change and now >= privacy_deadline:
                        self.set_operation(privacy_change, "failed", "Loona nie potwierdziła ustawienia.")
                        privacy_change = None
                    if interrupted:
                        self._tokens.clear()
                    command, self.pending = self.pending, None
                    archive, self.pending_archive = self.pending_archive, None
                    action = command["action"] if command else None
                    expired = (now - self.last_seen > PANEL_TIMEOUT
                               and not (self.session_operation and self.charge_hold_owner == self.session_operation))
                    self.session_expiring = expired
                    start_move = ((action in MOVEMENTS or action in PRESET_ACTIONS)
                                  and not deadline and not interrupted and not expired)
                    if start_move or action in ("stop", "close"):
                        self.moving = True
                    pulse = self._pulse
                    streaming = pulse is not None and pulse.teleop
                    pulse_stopped = pulse is not None and (
                        pulse.stopped or now >= self._pulse_deadline(pulse, deadline)
                    )
                stopping = action in ("stop", "close")
                if deadline and (pulse_stopped or (pulse is None and now >= deadline)
                                 or interrupted or expired or stopping):
                    with self.lock:
                        turn_steps.clear()
                    deadline = 0.0
                    self._end_motion(robot, preset_running)
                    with self.lock:
                        self.set_operation(travel, "cancelled" if stopping or interrupted or expired else "completed",
                                           "Wysłano osobną ramkę STOP.")
                        if action == "stop":
                            self.set_operation(command, "completed", "Wysłano STOP.")
                    travel, preset_running = None, False
                elif (stopping or expired) and standing and robot.mode == PILOT_MODE and robot.posture == 40000:
                    robot.send(protocol.CONTROL_DRIVE_MODEL, protocol.ints32(104, 2))
                    with self.lock:
                        self.log("Wysłano anulowanie wstania · 104/2")
                        self.set_operation(standing, "cancelled", "Wysłano anulowanie wstania.")
                        if action == "stop":
                            self.set_operation(command, "completed", "Wysłano anulowanie wstania.")
                    standing = None
                elif not interrupted and (action == "stop" or
                                          (action == "close" and self.drive_state != "stop_sent")):
                    self.stop_wheels(robot)
                    if action == "stop":
                        with self.lock:
                            self.set_operation(command, "completed", "Wysłano STOP.")
                elif action == "stop":
                    with self.lock:
                        self.set_operation(command, "failed", "Robot zmienił tryb lub pozycję. STOP nie został wysłany.")
                if stopping:
                    with self.lock:
                        self.moving = False
                        self.set_operation(standing, "cancelled", "Przerwano oczekiwanie na postawę.")
                        self.set_operation(refresh, "cancelled", "Przerwano odczyt stanu.")
                    standing = refresh = None
                if action == "close" or expired:
                    if not stopping:
                        with self.lock:
                            self.set_operation(command, "cancelled", "Czas sesji upłynął.")
                    return
                if robot.mode != PILOT_MODE:
                    raise ValueError("Loona zmieniła tryb pilota.")
                if command and not stopping:
                    with self.lock:
                        if self.pending and self.pending["action"] in ("stop", "close"):
                            self.set_operation(command, "cancelled", "Polecenie zastąpił STOP lub zamknięcie sesji.")
                            if start_move:
                                self.moving = False
                            continue
                if action in BLOCKLY_ACTIONS:
                    with self.lock:
                        if deadline or self.moving or self.drive_state == "moving":
                            self.set_operation(command, "cancelled", "Poczekaj na zatrzymanie ruchu.")
                            continue
                        if self.pending is not None or standing is not None or self.media_request is not None:
                            self.set_operation(command, "cancelled", "Inne polecenie zmieniło stan sesji.")
                            continue
                        self.blockly_running = True
                    self.run_blockly(robot, command, receive, archive)
                    archive = None
                    continue
                if action == "read-state" or ((streaming or not deadline) and not start_move and now >= next_readings):
                    if action == "read-state":
                        with self.lock:
                            self.set_operation(refresh, "cancelled", "Zastąpiono odczyt nowym żądaniem.")
                        refresh, refresh_deadline = command, now + 3
                        refreshed.clear()
                    robot.request_readings(details=action == "read-state" or (not streaming and not robot.firmware))
                    next_readings = now + READINGS_INTERVAL
                    if action == "read-state":
                        with self.lock:
                            self.set_operation(refresh, "sent", "Wysłano zapytania o stan.")
                if action in ("privacy", "recharge"):
                    with self.lock:
                        self.set_operation(privacy_change, "cancelled", "Zastąpiono ustawienie.")
                        privacy_change, privacy_deadline = command, now + 5
                        privacy_next_read = now + 1
                    if action == "recharge":
                        robot.set_recharge(command["settings"])
                    else:
                        robot.set_privacy(command["key"], command["enabled"])
                    robot.request_system_info()
                    with self.lock:
                        self.set_operation(privacy_change, "sent", "Wysłano ustawienie.")
                elif privacy_change and now >= privacy_next_read and action is None:
                    robot.request_system_info()
                    privacy_next_read = now + 1
                elif action == "brightness":
                    with self.lock:
                        self.set_operation(brightness_change, "cancelled", "Zastąpiono ustawienie jasności.")
                        brightness_change, brightness_deadline = command, now + 4
                    robot.set_brightness(command["level"])
                    robot.request_system_info()
                    with self.lock:
                        self.set_operation(brightness_change, "sent", "Wysłano ustawienie jasności.")
                elif action == "stand" and robot.posture == 40000:
                    with self.lock:
                        self.set_operation(standing, "cancelled", "Zastąpiono nowym żądaniem wstania.")
                    standing, standing_deadline = command, now + 8
                    robot.send(protocol.CONTROL_DRIVE_MODEL, protocol.ints32(104, 1))
                    with self.lock:
                        self.set_operation(standing, "sent", "Wysłano żądanie wstania.")
                        self.log("Wysłano Wstań · oczekiwanie na zdarzenie 50000")
                elif (action == "pose" or action in HEAD_ACTIONS) and not interrupted and not deadline:
                    if action == "pose":
                        axis, target = command["axis"], command["position"]
                        fields, _, _, label = POSE_AXES[axis]
                    else:
                        target, label = HEAD_ACTIONS[action]
                        fields = POSE_AXES["head"][0]
                    pose = {**self.pose, **dict.fromkeys(fields, target)}
                    robot.drive(speed=0, radian=0, **pose)
                    detail = (f"{label} · wysłano pozycję {target} · prędkość kół 0"
                              f" · głowa {pose['left_waist']} · lewe ucho {pose['left_ear']}"
                              f" · prawe ucho {pose['right_ear']}")
                    with self.lock:
                        self.pose = pose
                        self.drive_state = "stop_sent"
                        self.set_operation(command, "completed", detail)
                        self.log(detail)
                elif start_move and action in PRESET_ACTIONS:
                    number, label, seconds = PRESET_ACTIONS[action]
                    preset_running = True
                    deadline = time.monotonic() + seconds
                    travel = command
                    robot.send(protocol.CONTROL_DRIVE_MODEL, protocol.ints32(102, number))
                    with self.lock:
                        self.drive_state = "moving"
                        self.set_operation(travel, "sent", f"Wysłano akcję {label}.")
                        self.log(f"Wysłano akcję {label} · 102/{number}")
                elif start_move:
                    deadline = self._start_pulse(robot, command, turn_steps)
                    if not deadline:
                        continue
                    travel = command
                    now = time.monotonic()
                    with self.lock:
                        if not turn_steps and not self._pulse.teleop:
                            turn_steps.append((now, None, MOVEMENTS[action][0]))
                elif action in {*MOVEMENTS, *PRESET_ACTIONS, *HEAD_ACTIONS, "stand", "pose"}:
                    with self.lock:
                        self.set_operation(command, "cancelled", "Stan robota zmienił się przed wysłaniem.")
                with self.lock:
                    if turn_steps and turn_steps[0][0] <= now:
                        _, speed, direction = turn_steps.popleft()
                        # A late wakeup should send the current speed without a burst of old samples.
                        while turn_steps and turn_steps[0][0] <= now:
                            _, speed, direction = turn_steps.popleft()
                        instant = time.monotonic()
                        first = travel["state"] == "queued"
                        if (self._pulse.stopped or self.pending
                                or instant >= self._pulse_deadline(self._pulse, deadline)
                                or self._movement_session != self.session_operation
                                or (first and instant >= self._movement_until)):
                            if first:
                                self.set_operation(travel, "cancelled", "Anulowano rozpoczęcie ruchu.")
                            self._stop_pulse(robot, self._pulse)
                            continue
                        self._send_steering(robot, direction, speed)
                        self.drive_state = "moving"
                        if first:
                            self.set_operation(travel, "sent", "Wysłano polecenie ruchu.")
                        self.log(f"Wysłano 100 · prędkość {speed if speed is not None else PILOT_SPEED} · "
                                 f"kąt {direction} · pozycja {self.pose['left_waist']}/{self.pose['right_waist']}")
                media_request = None
                if not deadline:
                    with self.lock:
                        media_command = self.media_request
                        media_request = media_command["action"] if media_command else None
                        if media_request == "media-open":
                            media = self.media = PilotMedia(robot)
                            opening_media = media_command
                            self.log("Otwieranie audio i wideo")
                        self.media_request = None
                if media_request == "media-open":
                    media.request()
                    with self.lock:
                        self.set_operation(opening_media, "sent", "Wysłano żądanie rozpoczęcia WebRTC.")
                elif media_request == "media-close":
                    self.close_media("Zamknięto audio i wideo")
                    with self.lock:
                        self.set_operation(opening_media, "cancelled", "Zamknięto media w trakcie negocjacji.")
                        self.set_operation(media_command, "completed", "Zamknięto sesję WebRTC.")
                    opening_media = None
                media = self.media
                if media and (streaming or not deadline):
                    try:
                        error = media.process_messages(now)
                    except (ValueError, KeyError, TypeError) as problem:
                        error = str(problem)
                    if error:
                        with self.lock:
                            self.set_operation(opening_media, "failed", error)
                        opening_media = None
                        self.close_media(f"Audio i wideo · {error}")
                    elif opening_media and media.phase == "connected":
                        with self.lock:
                            self.set_operation(opening_media, "completed", "Połączono sesję WebRTC.")
                        opening_media = None
                    elif opening_media and media.phase == "accepted" and opening_media["state"] == "sent":
                        with self.lock:
                            self.set_operation(opening_media, "confirmed", "Loona przyjęła żądanie WebRTC.")
                with self.lock:
                    next_wakeup = self._pulse_deadline(self._pulse, deadline) if self._pulse else deadline
                    if turn_steps:
                        next_wakeup = min(turn_steps[0][0], next_wakeup)
                wait = min(0.06, max(0, next_wakeup - time.monotonic())) if next_wakeup else 0.06
                robot.receive_until(receive, wait)
        except (OSError, ValueError, TypeError) as error:
            failed = True
            with self.lock:
                for operation in (command, travel, standing, refresh, opening_media, media_command, brightness_change, privacy_change):
                    self.set_operation(operation, "failed", str(error))
                self.set_operation(self.closing_operation, "failed", str(error))
            raise
        finally:
            try:
                if deadline:
                    self._end_motion(robot, preset_running)
            finally:
                with suppress(OSError):
                    self.close_media("Zamknięto audio i wideo z sesją pilota")
                with self.lock:
                    self._tokens.clear()
                    if failed:
                        self._drive_failed = True
                        self.drive_state = "unknown"
                    for operation in (standing, refresh, opening_media, brightness_change, privacy_change):
                        self.set_operation(operation, "cancelled", "Sesja się zakończyła.")

    def stop_wheels(self, robot, *, cancel_action=False):
        try:
            if cancel_action:
                robot.send(protocol.CONTROL_DRIVE_MODEL, protocol.ints32(102, 0))
        finally:
            with self.lock:
                self._send_steering(robot)
        with self.lock:
            self.moving = False
            self.drive_state = "stop_sent"
            self.log(f"Wysłano STOP · 100 · prędkość 0 · kąt 0 · "
                     f"pozycja {self.pose['left_waist']}/{self.pose['right_waist']} · "
                     "sesja pozostaje otwarta")

    def close(self, *, timeout=15):
        self.charge_shutdown.set()
        self.charge_cancel.set()
        if self.charge_worker and self.charge_worker.is_alive():
            self.charge_worker.join(timeout=timeout)
        with self.lock:
            worker = self.worker
            if self.phase != "idle":
                self.submit_interrupt("close")
        if worker:
            worker.join(timeout=timeout)



class LoonaController(Setup):
    """Own configuration and the robot session without starting an HTTP service."""

    def __init__(self, config_path: Path):
        path = Path(config_path).expanduser().resolve()
        config = read_local_config(path)
        host, pin = device_settings(config)
        super().__init__(path, config, host=host, pin=pin)
