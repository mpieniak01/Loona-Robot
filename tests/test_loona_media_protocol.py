import json
from queue import Queue
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from loona_webrtc import CameraSession


class MediaSignalingTest(unittest.TestCase):
    def setUp(self):
        self.robot = Mock()
        self.browser = SimpleNamespace(to_browser=Queue())
        self.session = CameraSession(self.robot, self.browser)
        self.session.session_id = "1234567890"
        self.session.client_id = "local-client"

    def test_requests_camera_and_opening_of_media_session(self):
        self.session.request()
        calls = self.robot.send.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].args, (100900, b"\x06\0\0\0\0\0\0\0"))
        command, payload = calls[1].args
        self.assertEqual(command, 100900)
        self.assertEqual(payload[:4], b"\x03\0\0\0")
        self.assertEqual(json.loads(payload[4:]), {
            "session_type": 0, "session_id": "1234567890", "result": False, "webrtc_status": -1,
        })

    def test_sdp_offer_preserves_line_endings_through_json(self):
        self.session.send_browser_message({"type": "offer", "sdp": "v=0\r\nm=audio\r\n"})
        command, payload = self.robot.send.call_args.args
        self.assertEqual(command, 100900)
        self.assertEqual(payload[:4], b"\x05\0\0\0")
        envelope = json.loads(payload[4:])
        self.assertEqual(envelope["action"], "SDP_OFFER")
        self.assertEqual(envelope["senderClientId"], "local-client")
        self.assertEqual(envelope["recipientClientId"], "")
        self.assertEqual(json.loads(envelope["messagePayload"]), {
            "type": "offer", "sdp": "v=0\r\nm=audio\r\n",
        })

    def test_sdp_answer_and_ice_reach_the_browser(self):
        answer = {"action": "SDP_ANSWER", "messagePayload": json.dumps({"sdp": r"v=0\r\nm=audio\r\n"})}
        ice = {"candidate": "candidate:1", "sdpMid": "audio", "sdpMLineIndex": 0}
        candidate = {"action": "ICE_CANDIDATE", "messagePayload": json.dumps(ice)}
        with patch("builtins.print"):
            for envelope in (answer, candidate):
                payload = b"\x05\0\0\0" + json.dumps(envelope).encode()
                self.session.receive(SimpleNamespace(command=100900, body=payload))
        self.assertEqual(self.browser.to_browser.get_nowait(), {"type": "answer", "sdp": "v=0\r\nm=audio\r\n"})
        self.assertEqual(self.browser.to_browser.get_nowait(), {**ice, "type": "ice"})

    def test_malformed_signal_does_not_reach_the_browser(self):
        malformed = (b"\x05\0\0\0", b"\x05\0\0\0[1]", b"\x05\0\0\0\xff",
                     b'\x05\0\0\0{"action":"SDP_ANSWER","messagePayload":"{\"sdp\":1}"}')
        for payload in malformed:
            with self.subTest(payload=payload):
                self.session.receive(SimpleNamespace(command=100900, body=payload))
        self.assertTrue(self.browser.to_browser.empty())
