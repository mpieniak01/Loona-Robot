"""Contract tests over loopback HTTP with a fake pilot and no hardware."""

import http.client
from importlib.util import find_spec
import json
from queue import Queue
import re
import socket
import threading
import time
from types import SimpleNamespace
import unittest
from uuid import UUID


ROOT = "/api/v1"
NOW = "2026-12-07T12:00:00+00:00"


class FakePilot:
    def __init__(self):
        self.calls = []
        self.operations = {}
        self.rejected = set()
        self.events = []
        self.media = {}

    def status(self, **_options):
        return {
            "phase": "idle",
            "mode": None,
            "posture": None,
            "drive_state": "unknown",
            "busy": False,
            "readings": None,
            "media": None,
            "events": self.events,
            "dances": [101, 201, 301, 401],
        }

    def submit(self, action, payload):
        self.calls.append((action, payload))
        if action in self.rejected:
            raise ValueError("Sesja jest już otwarta.")
        identifier = str(UUID(int=len(self.operations) + 1))
        operation = {
            "id": identifier,
            "action": action,
            "state": "queued",
            "created_at": NOW,
            "updated_at": NOW,
            "detail": None,
        }
        self.operations[identifier] = operation
        return operation

    def operation(self, identifier):
        return self.operations.get(str(identifier))

    def get_media(self, identifier):
        return self.media.get(identifier)

    def close(self):
        pass


class FakeVideo:
    def __init__(self):
        self.frame = None

    def publish(self, frame):
        self.frame = frame

    def get_frame(self):
        return self.frame, 0, 0


@unittest.skipUnless(find_spec("fastapi") and find_spec("uvicorn"), "Potrzebne FastAPI i Uvicorn")
class ApiContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import uvicorn

        from loona_api import create_app

        cls.pilot = FakePilot()
        listener = socket.socket()
        cls.addClassCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        cls.port = listener.getsockname()[1]
        cls.server = uvicorn.Server(uvicorn.Config(
            create_app(cls.pilot), access_log=False, log_level="critical",
            timeout_graceful_shutdown=1,
        ))
        cls.thread = threading.Thread(target=cls.server.run, kwargs={"sockets": [listener]}, daemon=True)
        cls.addClassCleanup(cls.stop_server)
        cls.thread.start()
        deadline = time.monotonic() + 5
        while not cls.server.started and cls.thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        if not cls.server.started:
            raise RuntimeError("Testowy serwer Loony nie rozpoczął nasłuchiwania.")

    @classmethod
    def stop_server(cls):
        cls.server.should_exit = True
        cls.thread.join(timeout=3)
        if cls.thread.is_alive():
            raise RuntimeError("Testowy serwer Loony nie zakończył pracy.")

    def setUp(self):
        self.pilot.calls.clear()
        self.pilot.operations.clear()
        self.pilot.rejected.clear()
        self.pilot.events.clear()
        self.pilot.media.clear()

    def request(self, method, path, data=None, *, origin=None, content_type="application/json"):
        headers = {}
        body = None
        if data is not None:
            headers["Content-Type"] = content_type
            body = data if isinstance(data, bytes) else json.dumps(data).encode()
        if origin is not None:
            headers["Origin"] = origin
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            payload = response.read()
            content_type = response.headers.get_content_type()
            if content_type == "application/json" or content_type.endswith("+json"):
                payload = json.loads(payload)
            return response.status, response.headers, payload
        finally:
            connection.close()

    def assert_problem(self, response, expected_status):
        code, headers, body = response
        self.assertEqual(code, expected_status)
        self.assertEqual(headers.get_content_type(), "application/problem+json")
        self.assertEqual(body["status"], expected_status)
        self.assertTrue(body["title"])
        self.assertTrue(body["detail"])
        return body

    def test_openapi_31_documents_versioned_contract(self):
        code, _, schema = self.request("GET", "/openapi.json")
        self.assertEqual(code, 200)
        self.assertTrue(schema["openapi"].startswith("3.1."))
        paths = {re.sub(r"\{[^}]+\}", "{id}", path): methods
                 for path, methods in schema["paths"].items()}
        for path, methods in {
            "/status": ("get",),
            "/status/refresh": ("post",),
            "/capabilities": ("get",),
            "/pilot": ("post", "delete"),
            "/movements": ("post",),
            "/actions": ("post",),
            "/brightness": ("post",),
            "/settings/privacy": ("post",),
            "/blockly/display": ("post",),
            "/pose": ("post",),
            "/shows": ("post",),
            "/stop": ("post",),
            "/operations/{id}": ("get",),
        }.items():
            with self.subTest(path=path):
                self.assertTrue(set(methods) <= paths[ROOT + path].keys())

    def test_status_and_capabilities_are_passive(self):
        code, _, status = self.request("GET", ROOT + "/status")
        self.assertEqual(code, 200)
        self.assertEqual(status["phase"], "idle")
        self.assertEqual(status["drive_state"], "unknown")
        self.assertIsNone(status["readings"])
        code, _, capabilities = self.request("GET", ROOT + "/capabilities")
        self.assertEqual(code, 200)
        self.assertEqual(set(capabilities["movements"]), {"forward", "backward", "left", "right"})
        self.assertEqual({action["id"] for action in capabilities["actions"]},
                         {"make-a-face", "shy", "raise-head", "lower-head"})
        self.assertEqual(capabilities["pose"]["head"], {"min": 100, "max": 1300, "home": 400})
        self.assertEqual(capabilities["brightness"], {"min": 10, "max": 100})
        self.assertTrue(capabilities["blockly_display"])
        self.assertEqual(set(capabilities["privacy_switches"]), {"camera", "microphone", "voice_interaction", "ai_draw"})
        self.assertEqual(capabilities["shows"], [101, 201, 301, 401])
        self.assertEqual(capabilities["media"], {"video": True, "listen": True, "talk": True})
        self.assertEqual(self.pilot.calls, [])

    def test_display_upload_uses_operation_contract_and_bounds_content(self):
        path = ROOT + "/blockly/display"
        for media_type in ("image/jpeg", "video/mp4"):
            with self.subTest(media_type=media_type):
                code, headers, operation = self.request("POST", path, b"example", content_type=media_type)
                self.assertEqual(code, 202)
                self.assertEqual(self.pilot.calls[-1], (
                    "blockly-display", {"content_type": media_type, "data": b"example"},
                ))
                self.assertEqual(headers["Location"], ROOT + "/operations/" + operation["id"])
        calls = len(self.pilot.calls)
        for media_type, data, expected in (
            ("application/octet-stream", b"example", 415),
            ("video/mp4", b"", 422),
            ("image/jpeg", b"x" * (8 * 1024 * 1024 + 1), 413),
        ):
            with self.subTest(expected=expected):
                code, _, _ = self.request("POST", path, data, content_type=media_type)
                self.assertEqual(code, expected)
        self.assertEqual(len(self.pilot.calls), calls)

    def test_commands_return_location_and_preserve_pilot_action_mapping(self):
        cases = (
            ("POST", "/status/refresh", None, "read-state"),
            ("POST", "/pilot", None, "open"),
            ("POST", "/movements", {"direction": "left", "operator_ready": True, "movement_token": "a" * 36},
             "opposite-turn-stop"),
            ("POST", "/actions", {"action": "raise-head", "operator_ready": True}, "raise-head"),
            ("POST", "/actions", {"action": "lower-head", "operator_ready": True}, "lower-head"),
            ("POST", "/pose", {"axis": "left-ear", "position": 1500, "operator_ready": True}, "pose"),
            ("POST", "/brightness", {"level": 46}, "brightness"),
            ("POST", "/settings/privacy", {"key": "camera", "enabled": True}, "privacy"),
            ("POST", "/stop", None, "stop"),
            ("DELETE", "/pilot", None, "close"),
        )
        origin = f"http://127.0.0.1:{self.port}"
        for method, path, data, action in cases:
            with self.subTest(path=path, method=method):
                code, headers, accepted = self.request(method, ROOT + path, data, origin=origin)
                self.assertEqual(code, 202)
                self.assertEqual(accepted["state"], "queued")
                location = ROOT + "/operations/" + accepted["id"]
                self.assertEqual(headers["Location"], location)
                self.assertEqual(self.pilot.calls[-1][0], action)
                if data and "operator_ready" in data:
                    self.assertIs(self.pilot.calls[-1][1]["observed_ready"], True)
                code, _, operation = self.request("GET", location)
                self.assertEqual(code, 200)
                self.assertEqual(operation["id"], accepted["id"])
                self.assertEqual(operation["state"], "queued")

    def test_movement_validation_returns_problem_details_without_submission(self):
        for data in (
            {"direction": "left"},
            {"direction": "left", "operator_ready": False},
            {"direction": "left", "operator_ready": "true"},
            {"direction": "left", "operator_ready": 1},
            {"direction": "diagonal", "operator_ready": True},
            {"direction": "left", "operator_ready": True, "speed": 100},
        ):
            with self.subTest(data=data):
                self.assert_problem(self.request("POST", ROOT + "/movements", {**data, "movement_token": "a" * 36}), 422)
        self.assertEqual(self.pilot.calls, [])

    def test_session_conflict_and_unknown_operation_return_problem_details(self):
        self.pilot.rejected.add("open")
        self.assert_problem(self.request("POST", ROOT + "/pilot"), 409)
        self.assert_problem(self.request("GET", ROOT + "/operations/" + str(UUID(int=0))), 404)

    def test_foreign_origin_cannot_start_a_pilot_session(self):
        response = self.request("POST", ROOT + "/pilot", origin="http://example.test")
        self.assert_problem(response, 403)
        self.assertEqual(self.pilot.calls, [])

    def test_journal_uses_an_exclusive_event_cursor(self):
        self.pilot.events[:] = [
            {"id": identifier, "time": NOW, "message": f"Zdarzenie {identifier}"}
            for identifier in (1, 2, 3, 4)
        ]
        code, _, first = self.request("GET", ROOT + "/events?after=1&limit=2")
        self.assertEqual(code, 200)
        self.assertEqual([event["id"] for event in first["events"]], [2, 3])
        self.assertEqual(first["next_after"], 3)
        code, _, second = self.request("GET", ROOT + "/events?after=3&limit=2")
        self.assertEqual(code, 200)
        self.assertEqual([event["id"] for event in second["events"]], [4])
        self.assertEqual(second["next_after"], 4)

    def test_media_rejects_stale_session_and_invalid_frames(self):
        identifier = str(UUID(int=1))
        path = ROOT + f"/media/{identifier}"
        self.assert_problem(self.request("GET", path + "/frame.jpg"), 410)

        video = FakeVideo()
        self.pilot.media[identifier] = SimpleNamespace(video=video)
        self.assert_problem(self.request("GET", path + "/frame.jpg"), 503)
        self.assert_problem(self.request(
            "POST", path + "/frame", b"invalid frame", content_type="image/jpeg"), 400)
        self.assert_problem(self.request(
            "POST", path + "/frame", b"\xff\xd8" + bytes(512 * 1024) + b"\xff\xd9",
            content_type="image/jpeg"), 413)
        self.assertIsNone(video.frame)

        jpeg = b"\xff\xd8fixture\xff\xd9"
        code, _, reply = self.request("POST", path + "/frame", jpeg, content_type="image/jpeg")
        self.assertEqual((code, reply), (204, b""))
        code, headers, frame = self.request("GET", path + "/frame.jpg")
        self.assertEqual(code, 200)
        self.assertEqual(headers.get_content_type(), "image/jpeg")
        self.assertEqual(frame, jpeg)

    def test_media_signals_are_typed_and_queued_for_the_right_session(self):
        identifier = str(UUID(int=1))
        path = ROOT + f"/media/{identifier}"
        browser_events = Queue()
        robot_signals = Queue(maxsize=1)
        self.pilot.media[identifier] = SimpleNamespace(
            to_browser=browser_events, to_robot=robot_signals)

        browser_events.put_nowait({"type": "go"})
        code, _, event = self.request("GET", path + "/events")
        self.assertEqual((code, event), (200, {"type": "go"}))

        self.assert_problem(self.request("POST", path + "/signal",
                                         {"type": "offer", "sdp": 123}), 422)
        self.assertTrue(robot_signals.empty())
        offer = {"type": "offer", "sdp": "v=0\r\n"}
        code, _, reply = self.request("POST", path + "/signal", offer)
        self.assertEqual((code, reply), (204, b""))
        self.assert_problem(self.request("POST", path + "/signal", {"type": "connected"}), 429)
        self.assertEqual(robot_signals.get_nowait(), offer)
        self.assert_problem(self.request("POST", ROOT + f"/media/{UUID(int=2)}/signal",
                                         {"type": "connected"}), 410)
        self.assertTrue(robot_signals.empty())


if __name__ == "__main__":
    unittest.main()
