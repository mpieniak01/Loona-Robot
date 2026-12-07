"""Account login checks with simulated KEYi responses."""

import json
from pathlib import Path
import ssl
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from loona_keyi import account_profile
from loona_setup import SetupError


TLS = {"ca": Path("ca.pem"), "client_cert": Path("client.pem"), "client_key": Path("client.key")}


class KeyiLoginTest(unittest.TestCase):
    def setUp(self):
        self.https = self.enterContext(patch("loona_keyi.http.client.HTTPSConnection"))
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.load_identity = self.enterContext(patch.object(self.context, "load_cert_chain"))
        self.enterContext(patch("loona_keyi.ssl.create_default_context", return_value=self.context))
        self.connection = self.https.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200

    def test_login_builds_profile_and_verifies_the_regional_host(self):
        self.response.read.return_value = json.dumps({
            "result": 200, "data": {"user_info": {
                "user_id": "123", "finish_guide": 12, "robot_info": [{}],
            }},
        }).encode()
        profile = account_profile("test@example.com", "example", "EU", **TLS)
        self.assertEqual(profile, {"user_id": 123, "host": "euloona.keyirobot.cn", "guide": 50})
        self.https.assert_called_once_with(profile["host"], context=self.context, timeout=25)
        self.assertTrue(self.context.check_hostname)
        self.assertEqual(self.context.verify_mode, ssl.CERT_REQUIRED)
        self.load_identity.assert_called_once_with(TLS["client_cert"], TLS["client_key"])
        request = self.connection.request.call_args
        self.assertEqual(request.args, ("POST", "/api/v1/user/login"))
        envelope = json.loads(parse_qs(request.kwargs["body"].decode())["param"][0])
        self.assertEqual(json.loads(envelope["arg"])["region"], "EU")
        self.connection.close.assert_called_once()

    def test_rejection_does_not_return_server_message(self):
        self.response.read.return_value = b'{"result":401,"msg":"untrusted response"}'
        with self.assertRaises(SetupError) as error:
            account_profile("test@example.com", "example", "EU", **TLS)
        self.assertEqual(error.exception.code, "login_failed")
        self.assertNotIn("untrusted response", str(error.exception))
        self.connection.close.assert_called_once()
