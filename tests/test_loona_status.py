"""Read-only client tests with a simulated device and no external SDK."""

from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import runpy
import ssl
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import loona_status


PROFILE = {"user_id": 123, "host": "account.example", "guide": 50}
CERTIFICATE = b"test certificate bytes"
FINGERPRINT = hashlib.sha256(CERTIFICATE).hexdigest()
TLS_FILES = {"ca": Path("ca.pem"), "client_cert": Path("client.pem"), "client_key": Path("client.key")}


def frame(command, payload=b""):
    return (len(payload) + 4).to_bytes(4, "little") + command.to_bytes(4, "little") + payload


class DeviceStream:
    def __init__(self, response):
        self.response = io.BytesIO(response)
        self.sent = []

    def settimeout(self, seconds):
        pass

    def sendall(self, message):
        length, command = struct.unpack_from("<II", message)
        assert length == len(message) - 4
        self.sent.append((command, message[8:]))

    def recv(self, count):
        return self.response.read(min(count, 3))

    def getpeercert(self, *, binary_form):
        assert binary_form
        return CERTIFICATE

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class StatusTest(unittest.TestCase):
    def transport(self, responses):
        stream = DeviceStream(responses)
        factory = self.enterContext(patch("loona_status.ssl.create_default_context"))
        connect = self.enterContext(patch("loona_setup.socket.create_connection"))
        context = factory.return_value
        context.wrap_socket.return_value = stream
        return stream, factory, connect, context

    def test_reads_all_fields_across_fragmented_frames_using_only_status_commands(self):
        stream, factory, connect, context = self.transport(
            frame(2) + frame(1, b'{"res":true}') + frame(22, b"notification")
            + frame(4, bytes.fromhex("28000000")) + frame(3, bytes.fromhex("5700"))
            + frame(8, b"firmware: 1.5.22\x00")
        )
        status = loona_status.read_status("192.168.10.2", FINGERPRINT, PROFILE, **TLS_FILES)
        self.assertEqual(status, loona_status.Status(battery=87, firmware="1.5.22", mode=40))
        self.assertEqual([command for command, _ in stream.sent], [2, 1, 4, 3, 8])
        self.assertEqual(json.loads(stream.sent[1][1]), {"id": "123", "host": "account.example", "guide": 50})
        self.assertTrue(all(not payload for command, payload in stream.sent if command != 1))
        factory.assert_called_once_with(cafile="ca.pem")
        context.load_cert_chain.assert_called_once_with(certfile="client.pem", keyfile="client.key")
        self.assertEqual(context.minimum_version, ssl.TLSVersion.TLSv1_3)
        connect.assert_called_once_with(("192.168.10.2", 9676), timeout=4.0)

    def test_status_accepts_large_protocol_frames_before_the_requested_reply(self):
        large_notification = frame(22, b"x" * 65536)
        self.transport(frame(2) + frame(1, b'{"res":true}') + large_notification
                       + frame(4, bytes.fromhex("28000000")) + frame(3, bytes.fromhex("5700"))
                       + frame(8, b"firmware: 1.5.22"))
        status = loona_status.read_status("192.168.10.2", FINGERPRINT, PROFILE, **TLS_FILES)
        self.assertEqual(status.battery, 87)

    def test_legacy_entry_points_pass_config_relative_to_the_script(self):
        from loona_robot.standalone import webrtc

        root = Path(__file__).resolve().parents[1]
        for name, module in (("loona_status.py", loona_status), ("loona_webrtc.py", webrtc)):
            with self.subTest(name=name), patch.object(module, "main", return_value=0) as main:
                with self.assertRaises(SystemExit) as result:
                    runpy.run_path(str(root / name), run_name="__main__")
                self.assertEqual(result.exception.code, 0)
                main.assert_called_once_with(default_config=root / "loona.local.toml")

    def test_loona_chain_compatibility_keeps_ca_verification(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.verify_flags |= ssl.VERIFY_X509_STRICT
        original = context.verify_flags
        with (patch("loona_status.ssl.create_default_context", return_value=context),
              patch.object(context, "load_cert_chain")):
            pin, result = loona_status.prepare_tls("192.168.10.2", FINGERPRINT, **TLS_FILES)
        self.assertEqual(pin, FINGERPRINT)
        self.assertEqual(result.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(result.verify_flags, original & ~ssl.VERIFY_X509_STRICT)

    def test_fingerprint_mismatch_sends_no_application_commands(self):
        stream, _, _, _ = self.transport(b"")
        with self.assertRaisesRegex(loona_status.StatusError, "fingerprint does not match"):
            loona_status.read_status("192.168.10.2", "0" * 64, PROFILE, **TLS_FILES)
        self.assertEqual(stream.sent, [])

    def test_check_config_loads_tls_identity_without_opening_a_connection(self):
        _, factory, connect, context = self.transport(b"")
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        config = folder / "loona.local.toml"
        config.write_text(
            f'host = "192.0.2.10"\ncertificate_sha256 = "{FINGERPRINT}"\n'
            '[account]\nuser_id = 123\nhost = "account.example"\nguide = 50\n'
            '[tls]\nca = "ca.pem"\nclient_cert = "client.pem"\nclient_key = "client.key"\n',
            encoding="utf-8",
        )
        output = io.StringIO()
        with redirect_stdout(output):
            result = loona_status.main(["--config", str(config), "--check-config"])
        self.assertEqual(result, 0)
        factory.assert_called_once_with(cafile=str(folder / "ca.pem"))
        context.load_cert_chain.assert_called_once_with(
            certfile=str(folder / "client.pem"), keyfile=str(folder / "client.key")
        )
        connect.assert_not_called()
        self.assertIn("Local configuration passed.", output.getvalue())
        self.assertNotIn("account.example", output.getvalue())

    def test_account_rejection_sends_no_read_requests(self):
        stream = DeviceStream(frame(1, b'{"res":false}'))
        with self.assertRaisesRegex(loona_status.StatusError, "did not authorize"):
            loona_status.ReadSession(stream).read(PROFILE)
        self.assertEqual([command for command, _ in stream.sent], [2, 1])

    def test_invalid_frame_length_fails_before_reads(self):
        stream = DeviceStream(b"\xff\xff\xff\xff")
        with self.assertRaisesRegex(loona_status.StatusError, "invalid frame length"):
            loona_status.ReadSession(stream).read(PROFILE)
        self.assertEqual([command for command, _ in stream.sent], [2, 1])

    def test_disconnect_mid_frame_rejects_partial_result(self):
        stream = DeviceStream(frame(1, b'{"res":true}') + frame(4, b"\x01\x00\x00\x00")[:-1])
        with self.assertRaises(ConnectionError):
            loona_status.ReadSession(stream).read(PROFILE)
        self.assertEqual([command for command, _ in stream.sent], [2, 1, 4])

    def test_reports_invalid_battery_instead_of_guessing(self):
        stream = DeviceStream(frame(1, b'{"res":true}') + frame(4, b"\x01\x00\x00\x00")
                              + frame(3, bytes.fromhex("6500")))
        with self.assertRaisesRegex(loona_status.StatusError, "invalid battery"):
            loona_status.ReadSession(stream).read(PROFILE)
        self.assertEqual([command for command, _ in stream.sent], [2, 1, 4, 3])
