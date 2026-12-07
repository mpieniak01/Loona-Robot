"""Regresje pilota LAN sprawdzone wyłącznie na atrapie gniazda."""

from functools import partial
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

DATA = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "LoonaRobot"
SDK = Path(os.environ.get("LOONA_SDK_DIR", DATA / "project_loona-8539e662")).expanduser()


@unittest.skipUnless((SDK / "loona/client.py").is_file(), "Potrzebny lokalny project_loona")
class LanTest(unittest.TestCase):
    def setUp(self):
        import loona_lan

        self.lan = loona_lan
        self.protocol = loona_lan.protocol
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.enterContext(patch.object(loona_lan, "PROFILE", self.data / "account.json"))
        loona_lan.PROFILE.write_text(
            json.dumps({"user_id": 123, "host": "test.invalid", "guide": 50}), encoding="utf-8"
        )
        self.fingerprint = hashlib.sha256(b"test").hexdigest()
        self.reader = partial(loona_lan.Reader, fingerprint=self.fingerprint)
        self.enterContext(patch.object(loona_lan.sys.stdin, "isatty", return_value=True))
        self.enterContext(patch("builtins.input", return_value="SKRET"))
        self.enterContext(patch("builtins.print"))
        self.connect = self.enterContext(patch.object(loona_lan.socket, "create_connection"))
        context = self.enterContext(patch.object(loona_lan.Reader, "_ssl_context"))
        tls = context.return_value.wrap_socket.return_value.__enter__.return_value
        tls.getpeercert.return_value = b"test"
        tls.gettimeout.return_value = 4
        self.tls = tls
        self.commands = []
        tls.sendall.side_effect = self.capture
        tls.recv.side_effect = self.reply
        self.auth = {"res": True, "sn": "TEST"}
        self.join_result = 0

    def capture(self, payload):
        self.commands.extend(self.protocol.FrameDecoder().feed(payload))

    def reply(self, _size):
        p = self.protocol
        code = self.commands[-1].command
        if code == p.CONTROL_DRIVE_MODEL:
            return (p.encode_frame(p.COMM_CURRENT_MODE, p.int32(self.lan.PILOT_MODE))
                    + p.encode_frame(code, p.ints32(p.CONTROL_DRIVE_JOIN, self.join_result)))
        body = {
            p.COMM_CONNECT_INIT: json.dumps(self.auth).encode(),
            p.COMM_ASK_VERSION: b"robot 1.5.22",
            p.COMM_CURRENT_MODE: p.int32(1),
            p.COMM_BATTERY: b"\x2b\x00",
            p.SYSTEM_SETTING: p.int32(p.SYSTEM_SETTING_GET_INFO) + b'{"volume": 30}',
        }[code]
        return p.encode_frame(code, body)

    def drive_frames(self):
        return [frame.body for frame in self.commands
                if frame.command == self.protocol.CONTROL_DRIVE_MODEL]

    def test_rejected_account_blocks_movement(self):
        self.auth = {"res": False}
        with self.assertRaises(ValueError):
            self.lan.run("127.0.0.1", "turn-stop", self.fingerprint)
        self.assertEqual(self.drive_frames(), [])

    def test_wrong_server_pin_blocks_all_commands(self):
        with self.assertRaises(ValueError):
            self.lan.run("127.0.0.1", "turn-stop", "0" * 64)
        self.assertEqual(self.commands, [])

    def test_missing_server_pin_blocks_all_commands(self):
        with self.assertRaises(ValueError):
            self.lan.run("127.0.0.1", "status", None)
        self.assertEqual(self.commands, [])

    def test_status_uses_current_session_without_tablet_serial(self):
        self.auth = {"res": True, "sn": "NEW"}
        self.lan.run("127.0.0.1", "status", self.fingerprint)
        self.assertEqual(self.drive_frames(), [])
        self.assertEqual([f.command for f in self.commands[-2:]],
                         [self.protocol.COMM_CURRENT_MODE, self.protocol.COMM_ASK_VERSION])

    def test_interrupt_still_sends_stop_on_same_connection(self):
        with patch.object(self.lan.time, "sleep", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.lan.run("127.0.0.1", "turn-stop", self.fingerprint)
        self.connect.assert_called_once()
        p = self.protocol
        self.assertEqual(self.drive_frames(), [
            p.int32(p.CONTROL_DRIVE_JOIN),
            p.ints32(100, 40, 0, 400, 400, 1200, 1200),
            p.ints32(100, 0, 0, 400, 400, 1200, 1200),
        ])

    def test_refused_pilot_does_not_send_turn(self):
        self.join_result = 1
        with self.assertRaisesRegex(ValueError, "nie potwierdziła"):
            self.lan.run("127.0.0.1", "turn-stop", self.fingerprint)
        self.assertEqual(self.drive_frames(), [self.protocol.int32(self.protocol.CONTROL_DRIVE_JOIN)])

    def test_new_movements_send_one_command_and_stop(self):
        p = self.protocol
        for command, angle, confirmation in (
            ("turn-stop", 0, "SKRET"),
            ("opposite-turn-stop", 181, "SKRET"),
            ("forward-stop", 270, "RUCH"),
            ("backward-stop", 90, "RUCH"),
        ):
            with self.subTest(command=command):
                self.commands.clear()
                with (patch("builtins.input", return_value=confirmation),
                      patch.object(self.lan.time, "sleep") as pause,
                      patch.object(self.lan.Reader, "observe_after_stop")):
                    self.lan.run("127.0.0.1", command, self.fingerprint)
                pause.assert_called_once_with(0.3)
                self.assertEqual(self.drive_frames(), [
                    p.int32(p.CONTROL_DRIVE_JOIN),
                    p.ints32(100, 40, angle, 400, 400, 1200, 1200),
                    p.ints32(100, 0, 0, 400, 400, 1200, 1200),
                ])

    def test_panel_turns_follow_left_joystick_and_can_be_stopped_early(self):
        from loona_pilot_panel import Pilot

        p = self.protocol
        for action, samples, interrupt in (
            ("opposite-turn-stop", [(0, 3, 141), (35, 9, 154), (84, 15, 157), (116, 20, 159),
                                    (151, 28, 161), (183, 34, 162), (215, 42, 163), (248, 48, 165),
                                    (414, 59, 167), (533, 65, 170), (583, 70, 174), (816, 0, 0)], None),
            ("turn-stop", [(0, 12, 36), (31, 16, 30), (65, 18, 22), (101, 29, 16),
                           (132, 37, 16), (165, 44, 17), (251, 54, 17), (514, 62, 14),
                           (702, 0, 0)], None),
            ("turn-stop", [(0, 12, 36), (31, 0, 0)], "stop"),
            ("opposite-turn-stop", [(0, 3, 141), (35, 0, 0)], "close"),
        ):
            with self.subTest(action=action, interrupt=interrupt):
                self.commands.clear()
                now = 0.0
                sent_at = []
                with patch.object(self.lan.time, "monotonic", lambda: now):
                    pilot = Pilot("127.0.0.1")
                    pilot.phase = "active"
                    pilot.mode = self.lan.PILOT_MODE
                    robot = self.reader("127.0.0.1", auto_auth=False)
                    robot.open_reader(self.tls)
                    robot.mode = self.lan.PILOT_MODE
                    robot.posture = 50000

                    def send(payload):
                        self.capture(payload)
                        if self.commands[-1].command == p.CONTROL_DRIVE_MODEL:
                            sent_at.append(round(now * 1000))

                    def receive(_matches, delay):
                        nonlocal now
                        now += delay
                        if len(sent_at) == 1 and interrupt:
                            pilot.submit(interrupt, {})
                        elif len(sent_at) == len(samples):
                            pilot.submit("close", {})

                    pilot.submit(action, {"observed_ready": True})
                    with (patch.object(robot, "receive_until", side_effect=receive),
                          patch.object(self.tls, "sendall", side_effect=send)):
                        pilot.drive_session(robot)
                self.assertEqual(sent_at, [offset for offset, _speed, _angle in samples])
                self.assertEqual(self.drive_frames(), [
                    p.ints32(100, speed, angle, 400, 400, 1200, 1200)
                    for _offset, speed, angle in samples
                ])
                self.assertTrue(any("Wysłano STOP" in event["message"] for event in pilot.events))
                self.assertFalse(pilot.moving)

    def test_panel_reads_state_without_entering_pilot(self):
        from loona_pilot_panel import Pilot

        p = self.protocol
        pilot = Pilot("127.0.0.1", reader_factory=self.reader)
        self.tls.recv.side_effect = [
            p.encode_frame(p.COMM_CONNECT_INIT, json.dumps(self.auth).encode()),
            p.encode_frame(p.COMM_CURRENT_MODE, p.int32(1))
            + p.encode_frame(p.COMM_BATTERY, b"\x2b\x00")
            + p.encode_frame(p.COMM_ASK_VERSION, b"robot 1.5.22")
            + p.encode_frame(p.SYSTEM_SETTING, p.int32(p.SYSTEM_SETTING_GET_INFO) + b'{"volume": "30"}'),
        ]
        with patch("loona_pilot_panel.PROFILE", self.lan.PROFILE):
            pilot.run(read_only=True)
        self.assertEqual(self.drive_frames(), [])
        self.assertEqual([frame.command for frame in self.commands[-4:]], [
            p.COMM_CURRENT_MODE, p.COMM_BATTERY, p.COMM_ASK_VERSION, p.SYSTEM_SETTING,
        ])
        readings = pilot.status()["readings"]
        self.assertEqual((readings["battery"], readings["firmware"], readings["volume"],
                          readings["mode"]), (43, "1.5.22", 30, 1))

    def test_panel_stops_preset_as_well_as_wheels(self):
        from loona_pilot_panel import Pilot

        p = self.protocol
        now = 0.0
        with patch.object(self.lan.time, "monotonic", lambda: now):
            pilot = Pilot("127.0.0.1")
            pilot.phase = "active"
            pilot.mode = self.lan.PILOT_MODE
            robot = self.reader("127.0.0.1", auto_auth=False)
            robot.open_reader(self.tls)
            robot.mode = self.lan.PILOT_MODE
            robot.posture = 50000
            with self.assertRaisesRegex(ValueError, "Potwierdź"):
                pilot.submit("make-a-face", {})
            pilot.submit("make-a-face", {"observed_ready": True})

            def receive(_matches, delay):
                nonlocal now
                now += delay
                if len(self.drive_frames()) == 1:
                    pilot.submit("stop", {})
                else:
                    pilot.submit("close", {})

            with patch.object(robot, "receive_until", side_effect=receive):
                pilot.drive_session(robot)
        self.assertEqual(self.drive_frames(), [
            p.ints32(102, 21), p.ints32(102, 0), p.ints32(100, 0, 0, 400, 400, 1200, 1200),
        ])

    def test_panel_media_signals_on_existing_session_and_preserves_pilot_on_close(self):
        from loona_pilot_panel import Pilot, PilotMedia, wrtc

        p = self.protocol
        pilot = Pilot("127.0.0.1")
        robot = self.reader("127.0.0.1", auto_auth=False)
        robot.open_reader(self.tls)
        media = pilot.media = PilotMedia(robot)
        media.request()
        self.assertEqual(media.phase, "connecting")
        media.receive(p.Frame(wrtc.CMD, wrtc._sig(wrtc.SUB_SESSION, {
            "session_type": wrtc.ST_ACCEPTED, "result": True,
        })))
        self.assertEqual(media.to_browser.get_nowait(), {"type": "go"})
        media.to_robot.put({"type": "offer", "sdp": "v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\n"})
        media.to_robot.put({"type": "connected"})
        self.assertIsNone(media.process_messages(self.lan.time.monotonic()))
        self.assertEqual(media.phase, "connected")
        pilot.close_media("Stop audio i wideo")
        self.assertIsNone(pilot.get_media(media.client_id))
        self.assertEqual(media.to_browser.get_nowait(), {"type": "closed"})
        start, opening, offer, closing = self.drive_frames()
        self.assertEqual(start, p.ints32(wrtc.SUB_REMOTE_START, 0))
        self.assertEqual(wrtc._parse(opening)[1]["session_type"], wrtc.ST_START)
        self.assertEqual(wrtc._parse(offer)[1]["action"], wrtc.ACT_SDP_OFFER)
        self.assertEqual(wrtc._parse(closing)[1]["session_type"], wrtc.ST_STOP)

    def test_panel_dance_uses_its_own_mode_and_waits_for_acceptance(self):
        from loona_pilot_panel import Pilot

        p = self.protocol
        for result in (0, 1):
            with self.subTest(result=result):
                self.commands.clear()
                pilot = Pilot("127.0.0.1")
                robot = self.reader("127.0.0.1", auto_auth=False)
                robot.open_reader(self.tls)
                response = [p.Frame(p.GAME_DANCE, p.ints32(1, result)),
                            p.Frame(p.GAME_DANCE, p.ints32(201, 0)),
                            p.Frame(p.GAME_DANCE, p.ints32(3, 0))]
                with patch.object(robot, "receive_until", side_effect=response):
                    if result:
                        with self.assertRaisesRegex(ValueError, "odrzuciła"):
                            pilot.run_dance(robot, 201)
                    else:
                        pilot.run_dance(robot, 201)
                self.assertEqual(self.drive_frames(), [])
                numbers = [0, 3] if result else [0, 201, 3]
                self.assertEqual([frame.body for frame in self.commands if frame.command == p.GAME_DANCE],
                                 [p.int32(number) for number in numbers])

    def test_heartbeats_follow_stop_on_same_connection(self):
        p = self.protocol
        stop = p.ints32(100, 0, 0, 400, 400, 1200, 1200)
        now = 0

        def reply(size):
            nonlocal now
            if stop in self.drive_frames():
                now += self.tls.settimeout.call_args.args[0]
                raise TimeoutError
            return self.reply(size)

        self.tls.recv.side_effect = reply
        with (patch.object(self.lan.time, "monotonic", lambda: now),
              patch.object(self.lan.time, "sleep"),
              patch.object(self.lan, "OBSERVATION_SECONDS", 7)):
            self.lan.run("127.0.0.1", "turn-stop", self.fingerprint)
        self.connect.assert_called_once()
        stop_index = next(i for i, frame in enumerate(self.commands)
                          if frame.command == p.CONTROL_DRIVE_MODEL and frame.body == stop)
        self.assertEqual([frame.command for frame in self.commands[stop_index + 1:]],
                         [p.COMM_HEARTBEAT, p.COMM_HEARTBEAT])
