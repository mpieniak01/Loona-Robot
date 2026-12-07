"""End-to-end Blockly exchange against a simulated Loona, with an actual HTTP download."""

from collections import deque
from hashlib import md5
from io import BytesIO
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

from loona_robot import protocol
from loona_robot.blockly import InvalidDisplayMedia, ProgramCancelled, display_archive, run_ear_lights, serve_archive
from loona_robot.controller import PILOT_MODE, Pilot, PilotMedia


class BlocklyRobot:
    def __init__(self, *, reject=False, execution_error=False):
        self.reject = reject
        self.execution_error = execution_error
        self.mode = self.wire_mode = PILOT_MODE
        self.posture = 50000
        self.battery, self.firmware, self.volume, self.brightness = 55, "1.5.22", 23, 40
        self.frames = []
        self.replies = deque()
        self.download = self.url = None
        self.pilot_confirmations = 0

    def send(self, command, body=b""):
        self.frames.append((command, body))
        if command == protocol.COMM_CURRENT_MODE:
            self.replies.append(protocol.Frame(command, protocol.int32(self.wire_mode)))
        if command == protocol.CONTROL_DRIVE_MODEL and body == protocol.ints32(2, 0):
            self.wire_mode = 1
            self.replies.append(protocol.Frame(command, protocol.ints32(2, 0)))
        if command != protocol.PROGRAM_GAME_MODE:
            return
        kind = int.from_bytes(body[:4], "little")
        if kind == 1:
            self.replies.append(protocol.Frame(command, protocol.ints32(1, int(self.reject))))
        if kind == 3:
            self.wire_mode = 20000
            self.url = json.loads(body[4:])["url"]
            with urlopen(Request(self.url, method="HEAD"), timeout=2) as response:
                self.archive_headers = response.headers
                self.head_body = response.read()
            with urlopen(self.url, timeout=2) as archive:
                self.download = archive.read()
            result = b'{"error":"unsupported"}' if self.execution_error else b'{"error":""}'
            self.replies.extend([
                protocol.Frame(protocol.COMM_CURRENT_MODE, protocol.int32(self.wire_mode)),
                protocol.Frame(command, protocol.ints32(3, 0)),
                protocol.Frame(command, protocol.int32(2) + result),
            ])

    def program_addresses(self):
        return "127.0.0.1", "127.0.0.1"

    def receive_until(self, matches, _timeout):
        # The real Reader invokes the callback for all frames in a single read.
        match = None
        while self.replies:
            frame = self.replies.popleft()
            if frame.command == protocol.COMM_CURRENT_MODE:
                self.mode = int.from_bytes(frame.body[:4], "little")
            if matches(frame) and match is None:
                match = frame
        return match

    def confirm_pilot(self):
        self.pilot_confirmations += 1
        self.mode = self.wire_mode = PILOT_MODE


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
        self.assertEqual(robot.archive_headers["ETag"], md5(robot.download, usedforsecurity=False).hexdigest())
        self.assertEqual(robot.archive_headers["Content-Disposition"], "attachment;filename=" + robot.url.split("=")[-1])
        self.assertEqual(robot.archive_headers["Accept-Ranges"], "bytes")
        with ZipFile(BytesIO(robot.download)) as archive:
            self.assertEqual(archive.namelist(), ["graphical.py"])
            self.assertIn(b"module_obj.execute_ear_status(0,0)", archive.read("graphical.py"))

    def test_display_reuses_download_and_restores_pilot_after_success_and_error(self):
        def box(kind, data):
            return (8 + len(data)).to_bytes(4, "big") + kind + data

        jpg = b"\xff\xd8\xfffixture\xff\xd9"
        mp4 = box(b"ftyp", b"isom") + box(b"moov", b"fixture") + box(b"mdat", b"video")
        for mime, data, filename, snippet, error in (
            ("image/jpeg", jpg, "display.jpg", b'execute_svg("./display.jpg")', False),
            ("video/mp4", mp4, "display.mp4", b'play_video("display.mp4",True)', False),
            ("video/mp4", mp4, "display.mp4", b'play_video("display.mp4",True)', True),
        ):
            with self.subTest(mime=mime, playback_error=error):
                robot = BlocklyRobot(execution_error=error)
                pilot = Pilot("127.0.0.1")
                pilot.phase, pilot.mode = "active", PILOT_MODE
                pilot.drive_state = "stop_sent"
                previous_media = pilot.media = PilotMedia(robot)
                previous_media.phase = "connected"
                operation = pilot.submit("blockly-display", {"content_type": mime, "data": data})
                receive = robot.receive_until

                def receive_until(matches, timeout):
                    if pilot.operation(operation["id"])["state"] in ("completed", "failed"):
                        pilot.submit("close", {})
                    return receive(matches, timeout)

                robot.receive_until = receive_until
                pilot.drive_session(robot)

                self.assertEqual(pilot.operation(operation["id"])["state"], "failed" if error else "completed")
                self.assertEqual(pilot.mode, PILOT_MODE)
                self.assertEqual(robot.pilot_confirmations, 1)
                self.assertIsNone(pilot.media)
                self.assertIsNone(pilot.media_stopping)
                self.assertIsNone(pilot.pending_archive)
                self.assertEqual(previous_media.to_browser.get_nowait(), {"type": "closed"})
                self.assertEqual(robot.frames[0], (protocol.CONTROL_DRIVE_MODEL, protocol.ints32(2, 0)))
                self.assertEqual([cmd for cmd, _ in robot.frames], [
                    protocol.CONTROL_DRIVE_MODEL, protocol.PROGRAM_GAME_MODE,
                    protocol.PROGRAM_GAME_MODE, protocol.COMM_CURRENT_MODE,
                ])
                with ZipFile(BytesIO(robot.download)) as archive:
                    self.assertEqual(archive.namelist(), ["graphical.py", filename])
                    self.assertIn(snippet, archive.read("graphical.py"))
                    self.assertEqual(archive.read(filename), data)

    def test_archive_server_failure_does_not_release_pilot_or_preview(self):
        robot = BlocklyRobot()
        pilot = Pilot("127.0.0.1")
        pilot.phase, pilot.mode = "active", PILOT_MODE
        previous_media = pilot.media = PilotMedia(robot)
        previous_media.phase = "connected"
        pilot.blockly_running = True
        operation = pilot.new_operation("blockly-display")
        archive = display_archive("image/jpeg", b"\xff\xd8\xffexample\xff\xd9")

        with patch("loona_robot.blockly.serve_archive", side_effect=ValueError("test bind failure")):
            pilot.run_blockly(robot, operation, lambda _: None, archive)

        self.assertEqual(pilot.operation(operation["id"])["state"], "failed")
        self.assertFalse(pilot.blockly_running)
        self.assertEqual(robot.frames, [])
        self.assertIs(pilot.media, previous_media)
        self.assertFalse(previous_media.stopped)

    def test_display_is_rejected_while_pilot_is_moving(self):
        pilot = Pilot("127.0.0.1")
        pilot.phase, pilot.mode = "active", PILOT_MODE
        pilot.moving = True
        with self.assertRaisesRegex(ValueError, "zakończenie poprzedniej komendy"):
            pilot.submit("blockly-display", {
                "content_type": "image/jpeg", "data": b"\xff\xd8\xffexample\xff\xd9",
            })
        self.assertIsNone(pilot.pending)

    def test_display_rejects_mislabeled_data_without_queueing(self):
        pilot = Pilot("127.0.0.1")
        with self.assertRaises(InvalidDisplayMedia):
            pilot.submit("blockly-display", {"content_type": "video/mp4", "data": b"not an mp4"})
        self.assertIsNone(pilot.pending)
        self.assertNotEqual(
            display_archive("image/jpeg", b"\xff\xd8\xfffirst\xff\xd9")[0],
            display_archive("image/jpeg", b"\xff\xd8\xffsecond\xff\xd9")[0],
        )

    def test_range_download_matches_hello_loona(self):
        data = b"0123456789"
        with serve_archive("127.0.0.1", "127.0.0.1", "led.zip", data) as url:
            for header, expected, content_range in (
                ("bytes=2-5", b"234", "bytes 2-5/10"),
                ("bytes=2-", b"23456789", "bytes 2-10/10"),
                ("bytes=-3", data, "bytes 0-10/10"),
            ):
                with self.subTest(header=header), urlopen(Request(url, headers={"Range": header}), timeout=2) as res:
                    self.assertEqual(res.status, 206)
                    self.assertEqual(res.headers["Content-Range"], content_range)
                    self.assertEqual(int(res.headers["Content-Length"]), len(expected))
                    self.assertEqual(res.read(), expected)
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(url, headers={"Range": "bytes=10-"}), timeout=2)
            self.assertEqual(error.exception.code, 416)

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
