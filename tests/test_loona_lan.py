"""Regresje pilota LAN sprawdzone wyłącznie na atrapie gniazda."""

from functools import partial
import hashlib
import json
import unittest
from unittest.mock import patch


class LanTest(unittest.TestCase):
    def setUp(self):
        import loona_native_lan
        import loona_pilot_panel

        self.lan = loona_native_lan
        self.panel = loona_pilot_panel
        self.protocol = loona_native_lan.protocol
        self.profile = {"user_id": 123, "host": "test.invalid", "guide": 50}
        self.fingerprint = hashlib.sha256(b"test").hexdigest()
        self.reader = partial(loona_native_lan.Reader, fingerprint=self.fingerprint)
        self.connect = self.enterContext(patch("loona_setup.socket.create_connection"))
        context = self.enterContext(patch.object(loona_native_lan.Reader, "_ssl_context"))
        tls = context.return_value.wrap_socket.return_value.__enter__.return_value
        tls.getpeercert.return_value = b"test"
        tls.gettimeout.return_value = 4
        self.tls = tls
        self.commands = []
        tls.sendall.side_effect = self.capture
        tls.recv.side_effect = self.reply
        self.auth = {"res": True, "sn": "TEST"}
        self.join_result = 0

    def pilot(self):
        return self.panel.Pilot("127.0.0.1", reader_factory=self.reader, profile=self.profile)

    def authenticated_reader(self):
        robot = self.reader("127.0.0.1", auto_auth=False)
        robot.open_reader(self.tls)
        self.lan.authenticate(robot, self.profile)
        return robot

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
        pilot = self.pilot()
        operation = pilot.new_operation("open")
        pilot.run(operation=operation)
        self.assertEqual(pilot.operation(operation["id"])["state"], "failed")
        self.assertEqual(self.drive_frames(), [])

    def test_wrong_server_pin_blocks_all_commands(self):
        with self.assertRaises(ValueError):
            robot = self.lan.Reader("127.0.0.1", auto_auth=False, fingerprint="0" * 64)
            robot.open_reader(self.tls)
        self.assertEqual(self.commands, [])

    def test_missing_server_pin_blocks_all_commands(self):
        with self.assertRaises(ValueError):
            robot = self.lan.Reader("127.0.0.1", auto_auth=False, fingerprint=None)
            robot.open_reader(self.tls)
        self.assertEqual(self.commands, [])

    def test_status_uses_current_session_without_tablet_serial(self):
        self.auth = {"res": True, "sn": "NEW"}
        robot = self.authenticated_reader()
        robot.ask_mode(timeout=2)
        robot.ask_version(timeout=2)
        self.assertEqual(self.drive_frames(), [])
        self.assertEqual([f.command for f in self.commands[-2:]],
                         [self.protocol.COMM_CURRENT_MODE, self.protocol.COMM_ASK_VERSION])

    def test_interrupt_still_sends_stop_on_same_connection(self):
        pilot = self.pilot()
        drive = pilot.drive_session
        p = self.protocol
        movement = p.ints32(100, 40, 270, 400, 400, 1200, 1200)

        def start_moving(robot):
            pilot.session_operation = "test"
            pilot.mode = robot.mode
            pilot.submit("forward-stop", {"observed_ready": True, "movement_token": pilot.status(touch=False)["movement_token"]})
            drive(robot)

        def reply(size):
            if movement in self.drive_frames():
                raise KeyboardInterrupt
            return self.reply(size)

        self.tls.recv.side_effect = reply
        with patch.object(pilot, "drive_session", side_effect=start_moving):
            with self.assertRaises(KeyboardInterrupt):
                pilot.run()
        self.connect.assert_called_once()
        self.assertEqual(self.drive_frames(), [
            p.int32(p.CONTROL_DRIVE_JOIN),
            movement,
            p.ints32(100, 0, 0, 400, 400, 1200, 1200),
            p.ints32(2, 0),
        ])

    def test_watchdog_writes_during_idle_tls_wait(self):
        import ssl
        from threading import Event
        from unittest.mock import Mock

        robot = self.authenticated_reader()
        pilot = self.pilot()
        pilot.phase, pilot.mode, pilot.session_operation = "active", self.lan.PILOT_MODE, "test"
        robot.mode, robot.posture = pilot.mode, 50000
        stream = robot._stream = Mock(spec=ssl.SSLSocket)
        stream.pending.return_value = 0
        stopped = Event()

        def send(data):
            self.tls.sendall(data)
            if len(self.drive_frames()) == 2:
                stopped.set()

        def idle(*_):
            self.assertTrue(stopped.wait(1.5), "TLS wait blocked the watchdog")
            pilot.submit("close", {})
            return []

        stream.sendall.side_effect = send
        token = pilot.status(touch=False)["movement_token"]
        pilot.submit("forward-stop", {"observed_ready": True, "movement_token": token})
        with patch("selectors.DefaultSelector") as factory:
            factory.return_value.__enter__.return_value.select.side_effect = idle
            pilot.drive_session(robot)
        self.assertEqual(len(self.drive_frames()), 2)
        self.assertEqual(self.drive_frames()[-1], self.protocol.ints32(100, 0, 0, 400, 400, 1200, 1200))

    def test_refused_pilot_does_not_send_turn(self):
        self.join_result = 1
        robot = self.authenticated_reader()
        with self.assertRaisesRegex(ValueError, "nie potwierdziła"):
            robot.confirm_pilot()
        self.assertEqual(self.drive_frames(), [self.protocol.int32(self.protocol.CONTROL_DRIVE_JOIN)])

    def test_straight_movements_send_one_command_and_stop(self):
        p = self.protocol
        for command, angle in (("forward-stop", 270), ("backward-stop", 90)):
            with self.subTest(command=command):
                self.commands.clear()
                robot = self.authenticated_reader()
                robot.mode, robot.posture = self.lan.PILOT_MODE, 50000
                pilot = self.pilot()
                pilot.phase, pilot.mode = "active", robot.mode
                pilot.session_operation = "test"
                now = 0.0
                stop_at = None

                def receive(_matches, delay):
                    nonlocal now, stop_at
                    if len(self.drive_frames()) == 2:
                        stop_at = now
                        pilot.submit("close", {})
                    now += delay

                pilot.submit(command, {"observed_ready": True, "movement_token": pilot.status(touch=False)["movement_token"]})
                with (patch.object(self.panel.time, "monotonic", lambda: now),
                      patch.object(robot, "receive_until", side_effect=receive)):
                    pilot.drive_session(robot)
                self.assertAlmostEqual(stop_at, 0.3)
                self.assertEqual(self.drive_frames(), [
                    p.ints32(100, 40, angle, 400, 400, 1200, 1200),
                    p.ints32(100, 0, 0, 400, 400, 1200, 1200),
                ])

    def test_head_actions_set_position_without_changing_drive_or_stop_frames(self):
        p = self.protocol
        robot = self.authenticated_reader()
        robot.mode, robot.posture = self.lan.PILOT_MODE, 50000
        pilot = self.pilot()
        pilot.phase, pilot.mode, pilot.posture = "active", robot.mode, robot.posture
        now = 0.0
        pilot.session_operation = "test"
        raised = pilot.submit("raise-head", {"observed_ready": True})
        lowered = None

        def receive(_matches, delay):
            nonlocal now, lowered
            now += delay
            if len(self.drive_frames()) == 1 and lowered is None:
                lowered = pilot.submit("lower-head", {"observed_ready": True})
            elif len(self.drive_frames()) == 2 and pilot.operation(lowered["id"])["state"] == "completed":
                if not pilot.moving and pilot.pending is None:
                    pilot.submit("forward-stop", {"observed_ready": True, "movement_token": pilot.status(touch=False)["movement_token"]})
            elif len(self.drive_frames()) >= 4:
                pilot.submit("close", {})

        with (patch.object(self.panel.time, "monotonic", lambda: now),
              patch.object(robot, "receive_until", side_effect=receive)):
            pilot.drive_session(robot)
        self.assertEqual(pilot.operation(raised["id"])["state"], "completed")
        self.assertEqual(pilot.operation(lowered["id"])["state"], "completed")
        self.assertEqual(self.drive_frames(), [
            p.ints32(100, 0, 0, 700, 700, 1200, 1200),
            p.ints32(100, 0, 0, 400, 400, 1200, 1200),
            p.ints32(100, 40, 270, 400, 400, 1200, 1200),
            p.ints32(100, 0, 0, 400, 400, 1200, 1200),
        ])

    def test_pose_moves_each_axis_independently_and_checks_range(self):
        p = self.protocol
        robot = self.authenticated_reader()
        robot.mode, robot.posture = self.lan.PILOT_MODE, 50000
        pilot = self.pilot()
        pilot.phase, pilot.mode, pilot.posture = "active", robot.mode, robot.posture
        with self.assertRaisesRegex(ValueError, "zakresu"):
            pilot.submit("pose", {"axis": "head", "position": 1301, "observed_ready": True})
        now = 0.0
        requests = iter((("head", 1300), ("left-ear", 600), ("right-ear", 2400), ("head", 100)))

        def queue_next():
            next_request = next(requests, None)
            if next_request is None:
                pilot.submit("stop", {})
            else:
                axis, position = next_request
                pilot.submit("pose", {"axis": axis, "position": position, "observed_ready": True})

        def receive(_matches, delay):
            nonlocal now
            now += delay
            if len(self.drive_frames()) < 5:
                queue_next()
            else:
                pilot.submit("close", {})

        queue_next()
        with (patch.object(self.panel.time, "monotonic", lambda: now),
              patch.object(robot, "receive_until", side_effect=receive)):
            pilot.drive_session(robot)
        self.assertEqual(self.drive_frames(), [
            p.ints32(100, 0, 0, 1300, 1300, 1200, 1200),
            p.ints32(100, 0, 0, 1300, 1300, 600, 1200),
            p.ints32(100, 0, 0, 1300, 1300, 600, 2400),
            p.ints32(100, 0, 0, 100, 100, 600, 2400),
            p.ints32(100, 0, 0, 100, 100, 600, 2400),
        ])
        self.assertEqual(pilot.status()["pose"], {"head": 100, "left-ear": 600, "right-ear": 2400})


    def test_brightness_requires_readback_and_never_uses_a_drive_frame(self):
        p = self.protocol
        robot = self.authenticated_reader()
        robot.mode, robot.posture = self.lan.PILOT_MODE, 50000
        pilot = self.pilot()
        pilot.phase, pilot.mode, pilot.posture = "active", robot.mode, robot.posture
        with self.assertRaisesRegex(ValueError, "zakresu"):
            pilot.submit("brightness", {"level": 0})
        pilot.readings = {"battery": robot.battery, "firmware": robot.firmware, "volume": robot.volume,
                          "mode": robot.mode, "posture": robot.posture, "time": "2026-12-07T10:00:00+00:00"}
        pilot.readings_at = 0.0
        pilot.update_readings(robot)
        robot.brightness = 46
        operation = pilot.submit("brightness", {"level": 46})
        now = 0.0
        received = False
        selector = p.int32(p.SYSTEM_SETTING_GET_INFO)
        reply = p.Frame(p.SYSTEM_SETTING, selector + b'{"brightness":"46"}')

        def receive(matches, delay):
            nonlocal now, received
            now += delay
            if received:
                self.assertEqual(self.drive_frames(), [])
                pilot.submit("close", {})
            else:
                self.assertEqual(pilot.operation(operation["id"])["state"], "sent")
                for body in (b'{"volume":30}', b'{"brightness":true}', b'{"brightness":"oops"}'):
                    incomplete = p.Frame(p.SYSTEM_SETTING, selector + body)
                    robot._record_telemetry(incomplete)
                    matches(incomplete)
                    self.assertEqual(pilot.operation(operation["id"])["state"], "sent")
                robot._record_telemetry(reply)
                matches(reply)
                received = True

        with (patch.object(self.panel.time, "monotonic", lambda: now),
              patch.object(robot, "receive_until", side_effect=receive)):
            pilot.drive_session(robot)
        self.assertEqual([frame.body for frame in self.commands if frame.command == p.SYSTEM_SETTING], [
            p.int32(p.SYSTEM_SETTING_BRIGHTNESS) + b"\x2e\x00",
            p.int32(p.SYSTEM_SETTING_GET_INFO),
        ])
        self.assertEqual(pilot.status()["readings"]["brightness"], 46)
        self.assertEqual(pilot.operation(operation["id"])["state"], "confirmed")

    def test_privacy_switch_requires_fresh_readback_and_never_uses_drive_frames(self):
        p = self.protocol
        robot = self.authenticated_reader()
        pilot = self.pilot()
        robot.mode, robot.posture = 1000, 50000
        pilot.phase, pilot.mode, pilot.posture = "active", robot.mode, robot.posture
        pilot.drive_state = "stop_sent"
        selector = p.int32(p.SYSTEM_SETTING_GET_INFO)
        before = p.Frame(p.SYSTEM_SETTING, selector + b'{"camera":1,"microphone":0,"face":["private"],"unknown":true}')
        robot._record_telemetry(before)
        pilot.update_readings(robot)
        self.assertEqual(pilot.status()["readings"]["settings"], {"camera": True, "microphone": False})
        with self.assertRaises(ValueError):
            pilot.submit("privacy", {"key": "is_auto_drive_out", "enabled": True})
        operation = pilot.submit("privacy", {"key": "microphone", "enabled": True})
        now = 0.0
        received = False

        def receive(matches, delay):
            nonlocal now, received
            now += delay
            if received:
                self.assertEqual(self.drive_frames(), [])
                pilot.submit("close", {})
            else:
                self.assertEqual(pilot.operation(operation["id"])["state"], "sent")
                for frame in (
                    p.Frame(p.SYSTEM_SETTING, p.ints32(p.SYSTEM_SETTING_PRIVACY, 0)),
                    before,
                ):
                    robot._record_telemetry(frame)
                    matches(frame)
                    self.assertEqual(pilot.operation(operation["id"])["state"], "sent")
                after = p.Frame(p.SYSTEM_SETTING, selector + b'{"camera":1,"microphone":1}')
                robot._record_telemetry(after)
                matches(after)
                received = True

        with (patch.object(self.panel.time, "monotonic", lambda: now),
              patch.object(robot, "receive_until", side_effect=receive)):
            pilot.drive_session(robot)
        self.assertEqual([frame.body for frame in self.commands if frame.command == p.SYSTEM_SETTING], [
            p.int32(p.SYSTEM_SETTING_PRIVACY) + b'{"microphone":1}',
            selector,
        ])
        self.assertEqual(pilot.status()["readings"]["settings"]["microphone"], True)
        self.assertEqual(pilot.operation(operation["id"])["state"], "confirmed")

    def test_panel_turns_follow_left_joystick_and_can_be_stopped_early(self):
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
                    pilot = self.pilot()
                    pilot.phase = "active"
                    pilot.session_operation = "test"
                    pilot.mode = self.lan.PILOT_MODE
                    robot = self.authenticated_reader()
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

                    pilot.submit(action, {"observed_ready": True, "movement_token": pilot.status(touch=False)["movement_token"]})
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
        p = self.protocol
        pilot = self.pilot()
        self.tls.recv.side_effect = [
            p.encode_frame(p.COMM_CONNECT_INIT, json.dumps(self.auth).encode()),
            p.encode_frame(p.COMM_CURRENT_MODE, p.int32(1))
            + p.encode_frame(p.COMM_BATTERY, b"\x2b\x00")
            + p.encode_frame(p.COMM_ASK_VERSION, b"robot 1.5.22")
            + p.encode_frame(p.SYSTEM_SETTING, p.int32(p.SYSTEM_SETTING_GET_INFO) + b'{"volume": "30"}'),
        ]
        pilot.run(read_only=True)
        self.assertEqual(self.drive_frames(), [])
        self.assertEqual([frame.command for frame in self.commands[-4:]], [
            p.COMM_CURRENT_MODE, p.COMM_BATTERY, p.COMM_ASK_VERSION, p.SYSTEM_SETTING,
        ])
        readings = pilot.status()["readings"]
        self.assertEqual((readings["battery"], readings["firmware"], readings["volume"],
                          readings["mode"]), (43, "1.5.22", 30, 1))

    def test_panel_stops_preset_as_well_as_wheels(self):
        p = self.protocol
        now = 0.0
        with patch.object(self.lan.time, "monotonic", lambda: now):
            pilot = self.pilot()
            pilot.phase = "active"
            pilot.mode = self.lan.PILOT_MODE
            robot = self.authenticated_reader()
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
        from loona_pilot_panel import PilotMedia, wrtc

        p = self.protocol
        pilot = self.pilot()
        robot = self.authenticated_reader()
        media = pilot.media = PilotMedia(robot)
        media.request()
        self.assertEqual(media.phase, "connecting")
        media.receive(p.Frame(wrtc.CMD, wrtc.encode_message(wrtc.SUB_SESSION, {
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
        self.assertEqual(wrtc.decode_message(opening)[1]["session_type"], wrtc.ST_START)
        self.assertEqual(wrtc.decode_message(offer)[1]["action"], wrtc.ACT_SDP_OFFER)
        self.assertEqual(wrtc.decode_message(closing)[1]["session_type"], wrtc.ST_STOP)

    def test_panel_dance_uses_its_own_mode_and_waits_for_acceptance(self):
        p = self.protocol
        for result in (0, 1):
            with self.subTest(result=result):
                self.commands.clear()
                pilot = self.pilot()
                robot = self.authenticated_reader()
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
              patch.object(self.lan, "OBSERVATION_SECONDS", 7)):
            robot = self.authenticated_reader()
            robot.confirm_pilot()
            robot.steer(270)
            robot.steer()
            robot.observe_after_stop()
        stop_index = next(i for i, frame in enumerate(self.commands)
                          if frame.command == p.CONTROL_DRIVE_MODEL and frame.body == stop)
        self.assertEqual([frame.command for frame in self.commands[stop_index + 1:]],
                         [p.COMM_HEARTBEAT, p.COMM_HEARTBEAT])
