"""Shared WebRTC signaling and frame buffer for Loona."""

import json
import threading
import time
import uuid

from . import media_protocol as wrtc, protocol

FRESH_SECONDS = 2
_session_id_lock = threading.Lock()
_last_session_id = 0


def next_session_id():
    global _last_session_id
    with _session_id_lock:
        # Keep the decimal timestamp format while distinguishing rapid reopens.
        _last_session_id = max(int(time.time()), _last_session_id + 1)
        return str(_last_session_id)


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


class CameraSession:
    def __init__(self, robot, browser):
        self.robot = robot
        self.browser = browser
        self.session_id = next_session_id()
        self.stopped = False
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

    def matches_session(self, data):
        identifier = data.get("session_id")
        return identifier in (None, "") or str(identifier) == self.session_id

    def wait_session(self, kind, timeout):
        def match(frame):
            command, data = self.parse(frame)
            return (command == wrtc.SUB_SESSION and data.get("session_type") == kind
                    and self.matches_session(data))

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
        if command == wrtc.SUB_SESSION and self.matches_session(data):
            if data.get("session_type") == wrtc.ST_READY:
                print(f"WebRTC gotowe wg Loony ({data.get('webrtc_status')}).", flush=True)
            elif data.get("session_type") == wrtc.ST_STOPPED:
                self.stopped = True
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
