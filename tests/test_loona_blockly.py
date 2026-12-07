"""End-to-end Blockly exchange against a simulated Loona, with an actual HTTP download."""

from collections import deque
from io import BytesIO
import json
import unittest
from urllib.request import Request, urlopen
from zipfile import ZipFile

from loona_robot import protocol
from loona_robot.blockly import ProgramCancelled, run_ear_lights
from loona_robot.controller import PILOT_MODE, Pilot


class BlocklyRobot:
    def __init__(self, *, reject=False):
        self.reject = reject
        self.mode = PILOT_MODE
        self.posture = 50000
        self.battery, self.firmware, self.volume, self.brightness = 55, "1.5.22", 23, 40
        self.frames = []
        self.replies = deque()
        self.download = self.url = None
        self.pilot_confirmations = 0

    def send(self, command, body=b""):
        self.frames.append((command, body))
        if command == protocol.COMM_CURRENT_MODE:
            self.replies.append(protocol.Frame(command, protocol.int32(self.mode)))
        if command != protocol.PROGRAM_GAME_MODE:
            return
        kind = int.from_bytes(body[:4], "little")
        if kind == 1:
            self.replies.append(protocol.Frame(command, protocol.ints32(1, int(self.reject))))
        if kind == 3:
            self.mode = 20000
            self.url = json.loads(body[4:])["url"]
            with urlopen(Request(self.url, method="HEAD"), timeout=2) as response:
                self.archive_headers = response.headers
                self.head_body = response.read()
            with urlopen(self.url, timeout=2) as archive:
                self.download = archive.read()
            self.replies.extend([
                protocol.Frame(protocol.COMM_CURRENT_MODE, protocol.int32(self.mode)),
                protocol.Frame(command, protocol.ints32(3, 0)),
                protocol.Frame(command, protocol.int32(2) + b'{"error":""}'),
            ])

    def program_addresses(self):
        return "127.0.0.1", "127.0.0.1"

    def receive_until(self, matches, _timeout):
        # The real Reader invokes the callback for all frames in a single read.
        match = None
        while self.replies:
            frame = self.replies.popleft()
            if matches(frame) and match is None:
                match = frame
        return match

    def confirm_pilot(self):
        self.pilot_confirmations += 1
        self.mode = PILOT_MODE


class BlocklyTest(unittest.TestCase):
    def test_driver_downloads_led_archive_and_returns_to_pilot(self):
        robot = BlocklyRobot()
        pilot = Pilot("127.0.0.1")
        pilot.phase, pilot.mode = "active", PILOT_MODE
        pilot.drive_state = "stop_sent"
        operation = pilot.submit("blockly-ear-lights", {"enabled": False})
        receive = robot.receive_until

        def receive_until(matches, timeout):
            if pilot.operation(operation["id"])["state"] == "completed":
                pilot.submit("close", {})
            return receive(matches, timeout)

        robot.receive_until = receive_until
        pilot.drive_session(robot)

        self.assertEqual(pilot.operation(operation["id"])["state"], "completed")
        self.assertEqual(robot.pilot_confirmations, 1)
        self.assertEqual([cmd for cmd, _ in robot.frames],
                         [protocol.PROGRAM_GAME_MODE, protocol.PROGRAM_GAME_MODE, protocol.COMM_CURRENT_MODE])
        self.assertIn("3abecddf09b3d95a16eaf29264da03ec8502ce87.zip", robot.url)
        self.assertEqual(robot.head_body, b"")
        self.assertEqual(robot.archive_headers.get_content_type(), "application/zip")
        self.assertEqual(int(robot.archive_headers["Content-Length"]), len(robot.download))
        with ZipFile(BytesIO(robot.download)) as archive:
            self.assertEqual(archive.namelist(), ["graphical.py"])
            self.assertIn(b"module_obj.execute_ear_status(0,0)", archive.read("graphical.py"))

    def test_robot_rejection_omits_download_and_exit(self):
        robot = BlocklyRobot(reject=True)
        with self.assertRaisesRegex(ValueError, "nie przyjęła wejścia"):
            run_ear_lights(robot, False, receive=lambda _: None, cancelled=lambda: False,
                           progress=lambda *_: None)
        self.assertEqual(robot.frames, [(protocol.PROGRAM_GAME_MODE, protocol.int32(1))])

    def test_cancellation_after_enter_sends_exit_without_download(self):
        robot = BlocklyRobot()
        interrupted = False

        def progress(*_):
            nonlocal interrupted
            interrupted = True

        with self.assertRaises(ProgramCancelled):
            run_ear_lights(robot, False, receive=lambda _: None, cancelled=lambda: interrupted,
                           progress=progress)
        self.assertEqual(robot.frames, [(protocol.PROGRAM_GAME_MODE, protocol.int32(1)),
                                       (protocol.PROGRAM_GAME_MODE, protocol.int32(2))])
