"""Operation states verified against in-memory transport."""

import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


DATA = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "LoonaRobot"
SDK = Path(os.environ.get("LOONA_SDK_DIR", DATA / "project_loona-8539e662")).expanduser()


class Robot:
    def __init__(self, mode):
        self.mode = mode
        self.posture = 50000
        self.battery, self.firmware, self.volume = 56, "1.5.22", 16
        self.frames = []

    def steer(self, angle=None, *, speed=None):
        self.frames.append((angle, speed))

    def send(self, command, body):
        self.frames.append((command, body))


@unittest.skipUnless((SDK / "loona/client.py").is_file(), "Potrzebny lokalny project_loona")
class OperationTest(unittest.TestCase):
    def setUp(self):
        import loona_pilot_panel as panel

        self.panel = panel
        self.now = 0.0
        self.enterContext(patch.object(panel.time, "monotonic", lambda: self.now))
        self.pilot = panel.Pilot("127.0.0.1")
        self.pilot.phase = "active"
        self.pilot.mode = panel.PILOT_MODE
        self.robot = Robot(panel.PILOT_MODE)

    def test_stop_cancels_queued_motion_and_sends_only_stop(self):
        travel = self.pilot.submit("turn-stop", {"observed_ready": True})
        stop = self.pilot.submit("stop", {})
        self.assertEqual(self.pilot.operation(travel["id"])["state"], "cancelled")
        self.assertEqual(self.pilot.submit("stop", {}), stop)

        def receive(_matches, wait):
            self.now += wait
            self.pilot.submit("close", {})

        self.robot.receive_until = receive
        self.pilot.drive_session(self.robot)
        self.assertEqual(self.robot.frames, [(None, None)])
        self.assertEqual(self.pilot.operation(stop["id"])["state"], "completed")
        self.assertEqual(self.pilot.status()["drive_state"], "stop_sent")

    def test_motion_reports_send_then_protocol_level_completion(self):
        motion = self.pilot.submit("forward-stop", {"observed_ready": True})
        states = []

        def receive(_matches, wait):
            self.now += wait
            state = self.pilot.operation(motion["id"])["state"]
            if not states or state != states[-1]:
                states.append(state)
            if state == "completed":
                self.pilot.submit("close", {})

        self.robot.receive_until = receive
        self.pilot.drive_session(self.robot)
        self.assertEqual(states, ["sent", "completed"])
        self.assertEqual(self.robot.frames, [(270, None), (None, None)])

    def test_transport_loss_reports_unknown_drive(self):
        motion = self.pilot.submit("forward-stop", {"observed_ready": True})

        def receive(_matches, _wait):
            raise ConnectionError("Testowe zerwanie połączenia.")

        self.robot.receive_until = receive
        with self.assertRaises(ConnectionError):
            self.pilot.drive_session(self.robot)
        self.assertEqual(self.pilot.operation(motion["id"])["state"], "failed")
        self.assertEqual(self.pilot.status()["drive_state"], "unknown")

    def test_stop_cancels_stand_without_forcing_neutral_pose(self):
        self.pilot.posture = self.robot.posture = 40000
        stand = self.pilot.submit("stand", {"observed_ready": True})
        stop = None

        def receive(_matches, wait):
            nonlocal stop
            self.now += wait
            if stop is None:
                stop = self.pilot.submit("stop", {})
            else:
                self.pilot.submit("close", {})

        self.robot.receive_until = receive
        self.pilot.drive_session(self.robot)
        p = self.panel.protocol
        self.assertEqual(self.robot.frames, [(p.CONTROL_DRIVE_MODEL, p.ints32(104, value))
                                             for value in (1, 2)])
        self.assertEqual(self.pilot.operation(stand["id"])["state"], "cancelled")
        self.assertEqual(self.pilot.operation(stop["id"])["state"], "completed")
        self.assertEqual(self.pilot.status()["drive_state"], "unknown")

    def test_reading_age_uses_response_time_even_when_value_stays_the_same(self):
        reading = self.pilot.submit("read-state", {})
        response_commands = (self.panel.protocol.COMM_BATTERY, self.panel.protocol.COMM_ASK_VERSION,
                             self.panel.protocol.SYSTEM_SETTING)
        self.robot.request_readings = lambda **_options: None
        observation = []

        def receive(matches, wait):
            self.now += wait
            if not observation:
                self.now = 0.5
                observation.append(self.pilot.status(touch=False)["readings"]["age_seconds"])
                for command in response_commands:
                    matches(SimpleNamespace(command=command))
                observation.append(self.pilot.status(touch=False)["readings"]["age_seconds"])
            else:
                self.pilot.submit("close", {})

        self.robot.receive_until = receive
        self.pilot.drive_session(self.robot)
        self.assertEqual(observation, [0.5, 0.0])
        self.assertEqual(self.pilot.operation(reading["id"])["state"], "confirmed")

    def test_old_operations_and_journal_entries_are_bounded(self):
        first = self.pilot.submit("note", {"text": "Test"})
        for _ in range(self.panel.OPERATIONS_LIMIT):
            latest = self.pilot.submit("note", {"text": "Test"})
        self.assertIsNone(self.pilot.operation(first["id"]))
        self.assertEqual(self.pilot.operation(latest["id"])["state"], "completed")
        events = self.pilot.status()["events"]
        self.assertEqual([event["id"] for event in events], list(range(2, 152)))

    def test_media_status_tracks_actual_frames_and_closes_collector(self):
        media = self.pilot.media = self.panel.PilotMedia(self.robot)
        self.assertIsNone(self.pilot.status()["media"]["frame_age_seconds"])
        media.video.publish(b"test")
        self.now += 3
        self.assertEqual(self.pilot.status()["media"]["frame_age_seconds"], 3.0)
        self.assertIsNone(media.video.get_frame()[0])
        self.pilot.close_media("Media zamknięte")
        self.assertTrue(media.video.closed)
        self.assertIsNone(self.pilot.status()["media"])
