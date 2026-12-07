"""Lokalny panel do pojedynczych prób ruchu Loony."""

import argparse
from collections import deque
from contextlib import ExitStack, suppress
from datetime import datetime
from functools import partial
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Empty, Full, Queue
import socket
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from loona_native_lan import (MOVEMENTS, PILOT_MODE, PILOT_POSE, PILOT_SPEED, PROFILE, PULSE_SECONDS,
                              Reader, authenticate, protocol)
from loona_webrtc import CameraSession, PAGE as MEDIA_PAGE, Video, chrome_path, wrtc


PAGE = Path(__file__).with_name("loona_pilot_panel.html")
PANEL_TIMEOUT = 30
READINGS_INTERVAL = 15
OPERATIONS_LIMIT = 150
SIGNAL_LIMIT = 65536
PRESET_ACTIONS = {
    "make-a-face": (21, "Zrób minę", 5),
    "shy": (20, "Zawstydzenie", 5),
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

    def status(self):
        return {"id": self.client_id, "phase": self.phase,
                "frame_age_seconds": self.video.status()["frame_age_seconds"]}

    def receive(self, frame):
        command, data = self.parse(frame)
        if command == wrtc.SUB_SESSION and data.get("session_type") == wrtc.ST_ACCEPTED:
            if self.phase == "connecting":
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
                self.phase = "connected"
            elif message["type"] in ("closed", "disconnected"):
                self.error = "Przeglądarka zakończyła połączenie WebRTC."
            else:
                self.send_browser_message(message)
        if self.phase != "connected" and now >= self.deadline:
            self.error = "Przekroczono czas łączenia audio i wideo."
        return self.error


class Pilot:
    def __init__(self, host, *, reader_factory=None, profile_path=None, profile=None):
        self.host = host
        self.reader_factory = reader_factory
        self.profile_path = Path(profile_path) if profile_path is not None else None
        self.profile = profile
        self.lock = threading.Lock()
        self.phase = "idle"
        self.mode = self.posture = None
        self.drive_state = "unknown"
        self.moving = False
        self.pending = None
        self.closing_operation = None
        self.worker = None
        self.last_seen = time.monotonic()
        self.events = deque(maxlen=150)
        self.event_number = 0
        self.operations = {}
        self.readings = None
        self.readings_at = None
        self.media = None
        self.media_request = None

    def log(self, message):
        self.event_number += 1
        self.events.append({
            "id": self.event_number,
            "time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "message": message,
        })

    def status(self, *, touch=True):
        with self.lock:
            now = time.monotonic()
            if touch:
                self.last_seen = now
            return {"phase": self.phase, "mode": self.mode, "posture": self.posture,
                    "busy": self.moving or self.pending is not None or self.closing_operation is not None,
                    "events": list(self.events),
                    "readings": {**self.readings, "age_seconds": max(0.0, now - self.readings_at)}
                    if self.readings is not None else None,
                    "dances": DANCES,
                    "drive_state": self.drive_state,
                    "media": self.media.status() if self.media else None}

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
            oldest = next((identifier for identifier, record in self.operations.items()
                           if record["state"] in TERMINAL_STATES or record["state"] == "confirmed"), None)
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
                    "mode": robot.mode, "posture": robot.posture}
        if all(value is None for value in readings.values()):
            return
        changed = self.readings is None or any(self.readings[key] != value for key, value in readings.items())
        if changed or received:
            self.readings = {**readings, "time": datetime.now().astimezone().isoformat(timespec="seconds")}
            self.readings_at = time.monotonic()

    def submit(self, action, message):
        with self.lock:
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
            if self.closing_operation is not None:
                raise ValueError("Poczekaj na zamknięcie bieżącej sesji.")
            if action in ("media-open", "media-close"):
                if self.phase != "active" or self.mode != PILOT_MODE or self.media_request:
                    raise ValueError("Poczekaj na gotową sesję pilota.")
                if action == "media-open" and (self.media or self.pending or self.moving):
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
                self.last_seen = time.monotonic()
                label = {"open": "Otwieranie sesji pilota", "read-state": "Odczyt stanu",
                         "dance": f"Otwieranie pokazu {dance}"}[action]
                self.log(label)
                operation = self.new_operation(action)
                self.worker = threading.Thread(target=self.run, args=(read_only, dance, operation),
                                               name="loona-pilot", daemon=True)
                self.worker.start()
                return operation.copy()
            if action not in MOVEMENTS and action not in PRESET_ACTIONS and action != "stand":
                raise ValueError("Nieznana akcja.")
            if self.phase != "active" or self.mode != PILOT_MODE or self.pending or self.moving:
                raise ValueError("Poczekaj na gotową sesję i zakończenie poprzedniej komendy.")
            if self.posture == 40000 and action != "stand":
                raise ValueError("Loona zgłosiła złożoną postawę. Najpierw użyj przycisku Wstań.")
            if action == "stand" and self.posture != 40000:
                raise ValueError("Przycisk Wstań jest dostępny po sygnale 40000.")
            if message.get("observed_ready") is not True:
                raise ValueError("Potwierdź gotowość robota i wolne miejsce.")
            self.pending = self.new_operation(action)
            return self.pending.copy()

    def submit_interrupt(self, action):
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
            with socket.create_connection((self.host, robot.port), timeout=4) as raw:
                with context.wrap_socket(raw, server_hostname=self.host) as tls:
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
                self.mode = self.posture = None
                self.drive_state = "unknown"
                self.pending = None
                self.moving = False
                self.media_request = None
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
        if media:
            media.video.close()
            media.to_browser.put({"type": "closed"})
            media.send_session(wrtc.ST_STOP)

    def drive_session(self, robot):
        deadline = 0.0
        turn_steps = deque()
        preset_running = False
        next_readings = time.monotonic() + 1
        travel = standing = refresh = opening_media = command = media_command = None
        refresh_deadline = standing_deadline = 0.0
        refreshed = set()
        failed = False

        def receive(frame):
            if frame.command in READING_COMMANDS:
                with self.lock:
                    self.update_readings(robot, received=True)
                refreshed.add(frame.command)
            media = self.media
            return media.receive(frame) if media else False

        try:
            while True:
                now = time.monotonic()
                interrupted = robot.mode != PILOT_MODE or robot.posture == 40000
                with self.lock:
                    if self.mode != robot.mode:
                        self.mode = robot.mode
                        self.log(f"Tryb zgłoszony przez Loonę · {self.mode}")
                    if self.posture != robot.posture:
                        self.posture = robot.posture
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
                    command, self.pending = self.pending, None
                    action = command["action"] if command else None
                    expired = now - self.last_seen > PANEL_TIMEOUT
                    start_move = ((action in MOVEMENTS or action in PRESET_ACTIONS)
                                  and not deadline and not interrupted and not expired)
                    if start_move:
                        self.moving = True
                stopping = action in ("stop", "close")
                if deadline and (now >= deadline or interrupted or expired or stopping):
                    turn_steps.clear()
                    deadline = 0.0
                    self.stop_wheels(robot, cancel_action=preset_running)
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
                if action == "read-state" or (not deadline and not start_move and now >= next_readings):
                    if action == "read-state":
                        with self.lock:
                            self.set_operation(refresh, "cancelled", "Zastąpiono odczyt nowym żądaniem.")
                        refresh, refresh_deadline = command, now + 3
                        refreshed.clear()
                    robot.request_readings(details=action == "read-state" or not robot.firmware)
                    next_readings = now + READINGS_INTERVAL
                    if action == "read-state":
                        with self.lock:
                            self.set_operation(refresh, "sent", "Wysłano zapytania o stan.")
                if action == "stand" and robot.posture == 40000:
                    with self.lock:
                        self.set_operation(standing, "cancelled", "Zastąpiono nowym żądaniem wstania.")
                    standing, standing_deadline = command, now + 8
                    robot.send(protocol.CONTROL_DRIVE_MODEL, protocol.ints32(104, 1))
                    with self.lock:
                        self.set_operation(standing, "sent", "Wysłano żądanie wstania.")
                        self.log("Wysłano Wstań · oczekiwanie na zdarzenie 50000")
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
                    angle, label, _ = MOVEMENTS[action]
                    now = time.monotonic()
                    travel = command
                    if action in TURN_PROFILES:
                        *steps, (duration, _, _) = TURN_PROFILES[action]
                        deadline = now + duration / 1000
                        turn_steps.extend((now + offset / 1000, speed, direction)
                                          for offset, speed, direction in steps)
                        detail = f"sekwencja lewego joysticka · plan {duration} ms"
                    else:
                        deadline = now + PULSE_SECONDS
                        robot.steer(angle)
                        with self.lock:
                            self.drive_state = "moving"
                            self.set_operation(travel, "sent", "Wysłano polecenie ruchu.")
                        detail = (f"prędkość {PILOT_SPEED} · kąt {angle} · "
                                  f"plan {int(PULSE_SECONDS * 1000)} ms")
                    with self.lock:
                        self.log(f"Rozpoczęto {label} · 100 · {detail}")
                elif action in {*MOVEMENTS, *PRESET_ACTIONS, "stand"}:
                    with self.lock:
                        self.set_operation(command, "cancelled", "Stan robota zmienił się przed wysłaniem.")
                if turn_steps and turn_steps[0][0] <= now:
                    _, speed, direction = turn_steps.popleft()
                    # A late wakeup should send the current speed without a burst of old samples.
                    while turn_steps and turn_steps[0][0] <= now:
                        _, speed, direction = turn_steps.popleft()
                    robot.steer(direction, speed=speed)
                    with self.lock:
                        self.drive_state = "moving"
                        if travel and travel["state"] == "queued":
                            self.set_operation(travel, "sent", "Wysłano pierwszą próbkę skrętu.")
                        self.log(f"Wysłano 100 · prędkość {speed} · kąt {direction} · "
                                 f"pozycja {PILOT_POSE['left_waist']}/{PILOT_POSE['right_waist']}")
                media_request = None
                if not deadline:
                    with self.lock:
                        media_command, self.media_request = self.media_request, None
                        media_request = media_command["action"] if media_command else None
                if media_request == "media-open":
                    media = PilotMedia(robot)
                    opening_media = media_command
                    with self.lock:
                        self.media = media
                        self.log("Otwieranie audio i wideo")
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
                if media and not deadline:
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
                next_wakeup = min(turn_steps[0][0], deadline) if turn_steps else deadline
                wait = min(0.06, max(0, next_wakeup - time.monotonic())) if next_wakeup else 0.06
                robot.receive_until(receive, wait)
        except (OSError, ValueError, TypeError) as error:
            failed = True
            with self.lock:
                for operation in (command, travel, standing, refresh, opening_media, media_command):
                    self.set_operation(operation, "failed", str(error))
                self.set_operation(self.closing_operation, "failed", str(error))
            raise
        finally:
            try:
                if deadline:
                    self.stop_wheels(robot, cancel_action=preset_running)
            finally:
                with suppress(OSError):
                    self.close_media("Zamknięto audio i wideo z sesją pilota")
                with self.lock:
                    if failed:
                        self.drive_state = "unknown"
                    for operation in (standing, refresh, opening_media):
                        self.set_operation(operation, "cancelled", "Sesja się zakończyła.")

    def stop_wheels(self, robot, *, cancel_action=False):
        try:
            if cancel_action:
                robot.send(protocol.CONTROL_DRIVE_MODEL, protocol.ints32(102, 0))
        finally:
            robot.steer()
        with self.lock:
            self.moving = False
            self.drive_state = "stop_sent"
            self.log(f"Wysłano STOP · 100 · prędkość 0 · kąt 0 · "
                     f"pozycja {PILOT_POSE['left_waist']}/{PILOT_POSE['right_waist']} · "
                     "sesja pozostaje otwarta")

    def close(self):
        with self.lock:
            worker = self.worker
            if self.phase != "idle":
                self.submit_interrupt("close")
        if worker:
            worker.join(timeout=15)


class PanelHandler(BaseHTTPRequestHandler):
    def respond(self, status, content, payload, *, frame=False):
        self.send_response(status)
        self.send_header("Content-Type", content)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN" if frame else "DENY")
        self.end_headers()
        with suppress(OSError):
            self.wfile.write(payload)

    def json_response(self, status, data):
        self.respond(status, "application/json; charset=utf-8", json.dumps(data).encode("utf-8"))

    def do_GET(self):
        if self.headers.get("Host") != self.server.authority:
            return self.send_error(403)
        if self.path == "/":
            return self.respond(200, "text/html; charset=utf-8", self.server.page)
        if self.path == "/api/status":
            return self.json_response(200, self.server.pilot.status())
        target = urlsplit(self.path)
        if target.path in ("/media/", "/media/events"):
            media = self.server.pilot.get_media(parse_qs(target.query).get("peer", [None])[0])
            if not media:
                return self.send_error(410)
            if target.path == "/media/":
                return self.respond(200, "text/html; charset=utf-8", self.server.media_page, frame=True)
            try:
                event = media.to_browser.get(timeout=1)
            except Empty:
                event = None
            return self.json_response(200, event)
        self.send_error(404)

    def signal_media(self, peer, message):
        media = self.server.pilot.get_media(peer)
        if media is None:
            return self.send_error(410)
        kind = message.get("type")
        if (kind not in ("offer", "ice", "log", "error", "connected", "disconnected", "closed")
                or (kind == "offer" and not isinstance(message.get("sdp"), str))
                or (kind == "ice" and not isinstance(message.get("ice"), dict))):
            return self.send_error(400)
        try:
            media.to_robot.put_nowait(message)
        except Full:
            return self.send_error(429)
        return self.json_response(202, {"accepted": True})

    def do_POST(self):
        if (self.headers.get("Host") != self.server.authority
                or self.headers.get("Origin") != f"http://{self.server.authority}"):
            return self.send_error(403)
        target = urlsplit(self.path)
        if target.path not in ("/api/action", "/media/signal"):
            return self.send_error(404)
        if self.headers.get_content_type() != "application/json":
            return self.send_error(415)
        self.connection.settimeout(2)
        try:
            length = int(self.headers.get("Content-Length", 0))
            limit = SIGNAL_LIMIT if target.path == "/media/signal" else 2048
            if not 0 < length <= limit:
                return self.send_error(413)
            message = json.loads(self.rfile.read(length))
            if not isinstance(message, dict):
                raise ValueError("Oczekiwano obiektu JSON.")
            if target.path == "/media/signal":
                return self.signal_media(parse_qs(target.query).get("peer", [None])[0], message)
            if not isinstance(message.get("action"), str):
                raise ValueError("Podaj akcję.")
            self.server.pilot.submit(message["action"], message)
        except ValueError as error:
            return self.json_response(409, {"error": str(error)})
        except OSError:
            return
        self.json_response(202, {"accepted": True})

    def log_message(self, _format, *args):
        pass


def main():
    from loona_lan import Reader as LegacyReader

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--fingerprint", required=True, help="Odcisk SHA-256 certyfikatu robota.")
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--open-browser", action="store_true",
                        help="Otwórz panel w Chrome lub Edge z lokalnymi kandydatami WebRTC.")
    args = parser.parse_args()
    pilot = Pilot(args.host, reader_factory=partial(LegacyReader, fingerprint=args.fingerprint))
    with ThreadingHTTPServer(("127.0.0.1", args.port), PanelHandler) as server, ExitStack() as stack:
        server.authority = f"127.0.0.1:{server.server_port}"
        server.pilot = pilot
        server.page = PAGE.read_bytes()
        server.media_page = MEDIA_PAGE.read_bytes()
        url = f"http://{server.authority}/"
        print(f"Panel Loony · {url}", flush=True)
        if args.open_browser:
            profile = stack.enter_context(tempfile.TemporaryDirectory(
                prefix="loona-panel-chrome-", ignore_cleanup_errors=True))
            browser = stack.enter_context(subprocess.Popen([
                str(chrome_path()), f"--user-data-dir={profile}", "--no-first-run",
                "--disable-features=WebRtcHideLocalIpsWithMdns", url,
            ]))
            stack.callback(lambda: browser.terminate() if browser.poll() is None else None)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            pilot.close()


if __name__ == "__main__":
    main()
