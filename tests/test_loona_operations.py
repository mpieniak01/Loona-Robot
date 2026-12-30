"""Operation states verified against in-memory transport."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch


class Robot:
    def __init__(self, mode):
        self.mode = mode
        self.posture = 50000
        self.battery, self.firmware, self.volume = 56, "1.5.22", 16
        self.brightness = None
        self.frames = []

    def steer(self, angle=None, *, speed=None):
        self.frames.append((angle, speed))

    def send(self, command, body):
        self.frames.append((command, body))


class OperationTest(unittest.TestCase):
    def setUp(self):
        import loona_pilot_panel as panel

        self.panel = panel
        self.now = 0.0
        self.enterContext(patch.object(panel.time, "monotonic", lambda: self.now))
        self.pilot = panel.Pilot("127.0.0.1")
        self.pilot.phase = "active"
        self.pilot.session_operation = "test"
        self.pilot.mode = panel.PILOT_MODE
        self.robot = Robot(panel.PILOT_MODE)

    def movement(self):
        return {"observed_ready": True, "movement_token": self.pilot.status(touch=False)["movement_token"]}

    def test_expired_request_preserves_fresh_token(self):
        expired = self.movement()
        self.now += 1.4
        fresh = self.movement()
        self.now += 0.11
        with self.assertRaises(ValueError):
            self.pilot.submit("forward-stop", expired)
        self.assertEqual(self.pilot.submit("forward-stop", fresh)["state"], "queued")

    def test_stopped_intent_cannot_be_replayed(self):
        intent = self.movement()
        self.pilot.submit("stop", {})
        self.pilot.pending = None
        with self.assertRaisesRegex(ValueError, "zgody"):
            self.pilot.submit("forward-stop", intent)
        self.assertEqual(self.robot.frames, [])

    def test_movement_expiry_includes_time_spent_in_queue(self):
        intent = self.movement()
        self.now += 1.4
        move = self.pilot.submit("forward-stop", intent)
        self.now += 0.11
        self.robot.receive_until = lambda *_: setattr(self, "now", self.now + 31)
        self.pilot.drive_session(self.robot)
        self.assertEqual(self.robot.frames, [])
        self.assertEqual(self.pilot.operation(move["id"])["state"], "cancelled")

    def test_watchdog_start_failure_does_not_send_a_movement(self):
        move = self.pilot.submit("turn-stop", self.movement())
        self.robot.receive_until = lambda *_: setattr(self, "now", self.now + 31)
        with patch("threading.Thread.start", side_effect=RuntimeError("test")):
            self.pilot.drive_session(self.robot)
        self.assertEqual(self.robot.frames, [])
        self.assertEqual(self.pilot.operation(move["id"])["state"], "failed")

    def test_stop_cancels_queued_motion_and_sends_only_stop(self):
        travel = self.pilot.submit("turn-stop", self.movement())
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
        motion = self.pilot.submit("forward-stop", self.movement())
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

    def test_streamed_steering_renews_until_link_loss_and_holds_last_sent_pose(self):
        # A simulated stream outlives the original pulse. Renewal stops with
        # one sample still queued and a new camera target awaiting dispatch.
        start = self.pilot._start_pulse
        lease = .2
        head = 430
        reads = []
        self.robot.request_readings = lambda **kwargs: reads.append(kwargs)
        self.robot.drive = lambda **kwargs: self.robot.frames.append(kwargs)

        def stream(robot, command, steps):
            start(robot, command, steps)
            self.pilot._pulse.teleop = True
            steps.clear()
            steps.extend([(0, 10, 270), (1.08, 16, 280), (2.5, 15, 290)])
            return lease

        def receive(_matches, wait):
            nonlocal lease, head
            self.now += wait
            self.assertLess(self.now, 3)
            if self.now < 2:
                lease = self.now + .2
            head = 430 if self.now < 1 else 350 if self.now < 2 else 510
            if self.pilot.drive_state == "stop_sent":
                self.pilot.submit("close", {})

        self.pilot._start_pulse = stream
        self.pilot._steer_head = lambda: head
        self.pilot._pulse_deadline = lambda pulse, deadline: lease if pulse.teleop else deadline
        self.robot.receive_until = receive
        self.pilot.submit("forward-stop", self.movement())
        with patch("threading.Thread.start"):
            self.pilot.drive_session(self.robot)
        self.assertEqual(reads, [{"details": False}])
        self.assertEqual(self.robot.frames, [
            dict(self.panel.PILOT_POSE, speed=speed, radian=angle, left_waist=h, right_waist=h)
            for speed, angle, h in ((10, 270, 430), (16, 280, 350), (0, 0, 350))
        ])
        self.assertEqual(self.pilot.pose["left_waist"], 350)
        self.assertEqual(self.pilot.drive_state, "stop_sent")

    def test_renewal_expiring_just_before_first_send_only_stops(self):
        motion = self.pilot.submit("forward-stop", self.movement())
        self.pilot._pulse_deadline = lambda pulse, deadline: self.now
        self.robot.receive_until = lambda *_: self.pilot.submit("close", {})
        with patch("threading.Thread.start"):
            self.pilot.drive_session(self.robot)
        self.assertEqual(self.pilot.operation(motion["id"])["state"], "cancelled")
        self.assertEqual(self.robot.frames, [(None, None)])

    def test_manual_stop_preserves_pose_outside_teleop_range(self):
        self.pilot.pose.update(left_waist=700, right_waist=700)
        pose = self.pilot.pose.copy()
        self.robot.drive = lambda **packet: self.robot.frames.append(packet)
        self.pilot.stop_wheels(self.robot)
        self.assertEqual(self.robot.frames, [dict(pose, speed=0, radian=0)])
        self.assertEqual(self.pilot.pose, pose)

    def test_invalid_head_target_blocks_motion_but_never_blocks_stop(self):
        self.pilot._steer_head = lambda: 551
        self.pilot.pose["left_waist"] = 700
        with self.assertRaises(ValueError):
            self.pilot._send_steering(self.robot, 270, 10)
        self.pilot.stop_wheels(self.robot)
        self.assertEqual(self.robot.frames, [(None, None)])
        self.assertEqual(self.pilot.pose, self.panel.PILOT_POSE)

    def test_transport_loss_reports_unknown_drive(self):
        motion = self.pilot.submit("forward-stop", self.movement())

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


    def test_operation_history_keeps_confirmed_show_and_media_negotiation(self):
        show = self.pilot.new_operation("dance")
        self.pilot.session_operation = show["id"]
        media = self.pilot.new_operation("media-open")
        for operation in (show, media):
            self.pilot.set_operation(operation, "confirmed", "Potwierdzono.")
        for _ in range(self.panel.OPERATIONS_LIMIT + 5):
            self.pilot.submit("note", {"text": "Test"})
        self.assertEqual(self.pilot.operation(show["id"])["state"], "confirmed")
        self.assertEqual(self.pilot.operation(media["id"])["state"], "confirmed")
        self.assertEqual(len(self.pilot.operations), self.panel.OPERATIONS_LIMIT)

    def test_heartbeat_cannot_extend_a_session_after_the_timeout_decision(self):
        self.pilot.session_operation = "owner"
        self.pilot.submit("forward-stop", self.movement())
        steer = self.robot.steer
        results = []

        def observe_steer(angle=None, *, speed=None):
            if angle is None:
                results.append(self.pilot.refresh_session("owner"))
            steer(angle, speed=speed)

        def receive(_matches, _wait):
            self.now += self.panel.PANEL_TIMEOUT + 1

        self.robot.steer = observe_steer
        self.robot.receive_until = receive
        self.pilot.drive_session(self.robot)
        self.assertEqual(results, [False])

    def test_lost_camera_stop_does_not_lock_the_pilot_or_authorize_a_new_peer(self):
        from loona_robot import media_protocol as wrtc

        self.pilot.submit("media-open", {})
        previous = None
        reopened = False
        self.robot.request_readings = lambda **kwargs: None

        def receive(matches, wait):
            nonlocal previous, reopened
            self.now += wait
            self.assertLess(self.now, 5)
            if previous is None:
                previous = self.pilot.media
                self.pilot.submit("media-close", {"media_id": previous.client_id})
            elif self.pilot.media_stopping:
                self.assertIsNone(self.pilot.get_media(previous.client_id))
                with self.assertRaisesRegex(ValueError, "zamknięcia mediów"):
                    self.pilot.submit("media-open", {})
            elif not reopened:
                self.assertGreaterEqual(self.now, 2)
                self.pilot.submit("media-open", {})
                reopened = True
            else:
                current = self.pilot.media
                self.assertNotEqual(current.session_id, previous.session_id)
                self.assertNotEqual(current.client_id, previous.client_id)
                for kind in (wrtc.ST_STOPPED, wrtc.ST_ACCEPTED):
                    matches(SimpleNamespace(command=wrtc.CMD, body=wrtc.encode_message(wrtc.SUB_SESSION, {
                        "session_id": previous.session_id, "session_type": kind, "result": True,
                    })))
                matches(SimpleNamespace(command=wrtc.CMD, body=wrtc.encode_message(wrtc.SUB_SESSION, {
                    "session_type": wrtc.ST_STOPPED,
                })))
                self.assertFalse(current.stopped)
                self.assertIsNone(current.error)
                self.assertEqual(current.phase, "connecting")
                matches(SimpleNamespace(command=wrtc.CMD, body=wrtc.encode_message(wrtc.SUB_SESSION, {
                    "session_id": current.session_id, "session_type": wrtc.ST_ACCEPTED, "result": True,
                })))
                current.to_robot.put({"type": "connected"})
                self.assertIsNone(current.process_messages(self.now))
                self.assertEqual(current.phase, "connected")
                self.assertEqual(self.pilot.session_operation, "test")
                self.pilot.submit("close", {})

        self.robot.receive_until = receive
        self.pilot.drive_session(self.robot)
        self.assertTrue(reopened)

    def test_browser_connection_without_acceptance_cannot_enable_camera(self):
        from loona_robot.controller import PilotMedia

        media = PilotMedia(self.robot)
        media.to_robot.put({"type": "connected"})
        self.assertIsNotNone(media.process_messages(self.now))
        self.assertNotEqual(media.phase, "connected")

    def test_media_reopen_waits_for_previous_stop_and_ignores_stale_stop(self):
        from loona_robot import media_protocol as wrtc

        self.pilot.submit("media-open", {})
        exchanges = 0

        def stopped(identifier=None):
            fields = {"session_type": wrtc.ST_STOPPED}
            if identifier is not None:
                fields["session_id"] = identifier
            return SimpleNamespace(command=wrtc.CMD, body=wrtc.encode_message(wrtc.SUB_SESSION, fields))

        def receive(matches, wait):
            nonlocal exchanges, previous
            self.now += wait
            if exchanges == 0:
                previous = self.pilot.media
                with self.assertRaises(ValueError):
                    self.pilot.submit("media-open", {})
                self.pilot.submit("media-close", {"media_id": previous.client_id})
            elif exchanges == 1:
                matches(stopped("unrelated"))
                self.assertTrue(self.pilot.status()["media_stopping"])
                with self.assertRaises(ValueError):
                    self.pilot.submit("media-open", {})
                matches(stopped())
                self.assertFalse(self.pilot.status()["media_stopping"])
                self.pilot.submit("media-open", {})
            else:
                current = self.pilot.media
                self.assertNotEqual(current.session_id, previous.session_id)
                matches(stopped(previous.session_id))
                self.assertIsNone(current.error)
                matches(stopped(current.session_id))
                self.assertTrue(current.stopped)
                self.pilot.submit("close", {})
            exchanges += 1

        previous = None
        self.robot.receive_until = receive
        self.pilot.drive_session(self.robot)
        self.assertEqual(exchanges, 3)


class ChargeCycleTest(unittest.TestCase):
    def make_pilot(self):
        from loona_robot.controller import Pilot
        from loona_robot.settings import RECHARGE_LIMITS, RECHARGE_SWITCHES

        pilot = Pilot("127.0.0.1")
        pilot.phase, pilot.mode, pilot.drive_state = "active", 1000, "stop_sent"
        pilot.session_operation = "previous-session"
        pilot.readings_at = 0.0
        pilot.readings = {"settings": {**dict.fromkeys(RECHARGE_SWITCHES, True),
                                       **{key: low for key, (low, _) in RECHARGE_LIMITS.items()}}}
        return pilot

    def test_settings_write_blocks_other_writes_and_charging_until_confirmed(self):
        pilot = self.make_pilot()
        pilot.readings["settings"]["camera"] = True
        first = pilot.submit("recharge", {"settings": {"auto_exit_charge_max_battery": 90}})
        operation, pilot.pending = pilot.pending, None
        pilot.set_operation(operation, "sent", "test")

        self.assertTrue(pilot.status(touch=False)["busy"])
        for action, message in (
            ("recharge", {"settings": {"recharge_battery": 30}}),
            ("privacy", {"key": "camera", "enabled": False}),
            ("charge-start", {"observed_ready": True}),
        ):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "potwierdzenie"):
                pilot.submit(action, message)

        pilot.readings["settings"].update(operation["settings"])
        pilot.set_operation(operation, "confirmed", "test")
        self.assertFalse(pilot.status(touch=False)["busy"])
        second = pilot.submit("recharge", {"settings": {"recharge_battery": 30}})
        self.assertEqual(second["settings"]["auto_exit_charge_max_battery"], 90)
        self.assertEqual(pilot.operation(first["id"])["state"], "confirmed")

    def test_cancelled_settings_write_releases_guard(self):
        pilot = self.make_pilot()
        pilot.readings["settings"]["camera"] = True
        pilot.submit("privacy", {"key": "camera", "enabled": False})
        operation, pilot.pending = pilot.pending, None
        pilot.set_operation(operation, "failed", "test")
        self.assertFalse(pilot.status(touch=False)["busy"])
        pilot.submit("recharge", {"settings": {"recharge_battery": 30}})
        pilot.submit("stop", {})
        self.assertFalse(pilot.settings_pending())

    def test_recovered_session_hold_ends_when_operator_returns(self):
        pilot = self.make_pilot()
        pilot.charge_hold_owner = pilot.session_operation
        pilot.charge_cycle = {"phase": "recovering"}
        pilot.status()
        self.assertEqual(pilot.charge_hold_owner, pilot.session_operation)
        pilot.charge_cycle["phase"] = "completed"
        pilot.status(touch=False)
        self.assertEqual(pilot.charge_hold_owner, pilot.session_operation)
        pilot.status()
        self.assertIsNone(pilot.charge_hold_owner)
        pilot.charge_hold_owner = pilot.session_operation
        self.assertTrue(pilot.refresh_session(pilot.session_operation))
        self.assertIsNone(pilot.charge_hold_owner)

    def test_requires_stopped_pilot_and_operator_confirmation(self):
        pilot = self.make_pilot()
        with self.assertRaises(ValueError):
            pilot.submit("charge-start", {})
        pilot.drive_state = "moving"
        with self.assertRaises(ValueError):
            pilot.submit("charge-start", {"observed_ready": True})

    def test_waits_for_charging_and_two_fresh_departure_samples(self):
        pilot = self.make_pilot()
        samples = iter([(85, 1), (55, 18000), (70, 18000), (70, 1), None, (71, 1), (71, 1)])
        seen = []

        def command(action, **_):
            if action == "close":
                return {"state": "completed"}
            sample = next(samples)
            seen.append(sample)
            if sample is None:
                return None
            battery, mode = sample
            pilot.readings = {"battery": battery, "mode": mode}
            pilot.readings_at = len(seen)
            return {"state": "confirmed"}

        with patch("threading.Thread.start"), patch.object(pilot, "charge_command", side_effect=command), \
                patch.object(pilot.charge_cancel, "wait"), \
                patch.object(pilot, "recover_charge_session", return_value="new-owner") as recover:
            operation = pilot.submit("charge-start", {"observed_ready": True})
            self.assertEqual(operation["state"], "confirmed")
            self.assertEqual(pilot.charge_cycle["previous_session_operation"], "previous-session")
            self.assertIsNone(pilot.status(touch=False)["movement_token"])
            with self.assertRaises(ValueError):
                pilot.submit("open", {})
            pilot.monitor_charge_cycle()
        self.assertEqual(len(seen), 7)
        recover.assert_called_once()
        self.assertEqual(pilot.charge_cycle["phase"], "completed")
        self.assertEqual(pilot.charge_cycle["session_operation"], "new-owner")

    def test_cancel_recovers_instead_of_waiting_for_departure(self):
        pilot = self.make_pilot()
        with patch("threading.Thread.start"), patch.object(pilot, "charge_command", return_value={"state": "completed"}), \
                patch.object(pilot, "recover_charge_session", return_value="new-owner"):
            pilot.submit("charge-start", {"observed_ready": True})
            pilot.submit("stop", {})
            pilot.monitor_charge_cycle()
        self.assertEqual(pilot.charge_cycle["phase"], "cancelled")
        self.assertEqual(pilot.charge_cycle["session_operation"], "new-owner")
