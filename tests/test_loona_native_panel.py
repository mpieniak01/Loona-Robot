from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import tomllib
import unittest
from unittest.mock import call, patch

from loona_api import main
from loona_robot import LoonaController
from loona_robot.transport import Reader
from loona_setup import Setup, SetupError, connect_device
import loona_protocol as protocol

from test_loona_status import FINGERPRINT, PROFILE, DeviceStream


class NativePanelTest(unittest.TestCase):
    def test_serve_starts_native_pilot_with_local_config(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        path = directory / "loona.local.toml"
        pin = "0" * 64
        path.write_text(
            f'host = "192.0.2.10"\ncertificate_sha256 = "{pin}"\n'
            '[tls]\nca = "ca.pem"\nclient_cert = "client.pem"\nclient_key = "private.key"\n'
            '[account]\nuser_id = 123\nhost = "account.example"\nguide = 50\n',
            encoding="utf-8",
        )
        with (patch("loona_pilot_panel.Pilot") as pilot,
              patch("loona_api.uvicorn.run") as serve):
            self.assertEqual(main(["serve", "--config", str(path)]), 0)
        pilot.assert_called_once()
        self.assertEqual(serve.call_args.kwargs["host"], "127.0.0.1")
        self.assertEqual(serve.call_args.kwargs["port"], 8780)
        reader_factory = pilot.call_args.kwargs["reader_factory"]
        self.assertIs(reader_factory.func, Reader)
        self.assertEqual(reader_factory.keywords["fingerprint"], pin)
        schema = serve.call_args.args[0].openapi()["paths"]
        self.assertIn("/api/v1/status/refresh", schema)
        self.assertIn("/api/v1/pilot", schema)
        self.assertIn("/api/v1/media/{peer}/signal", schema)
        self.assertIn("/api/v1/setup", schema)
        self.assertIn("/api/v1/setup/device", schema)
        self.assertIn("/api/v1/setup/apply", schema)
        self.assertEqual(reader_factory.keywords["tls"], {
            "ca": directory / "ca.pem",
            "client_cert": directory / "client.pem",
            "client_key": directory / "private.key",
        })
        self.assertEqual(pilot.call_args.kwargs["profile"], PROFILE)

    def test_wizard_reads_fingerprint_logs_in_and_remembers_the_native_device(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        path = directory / "loona.local.toml"
        config = {"tls": {"ca": "ca.pem", "client_cert": "client.pem", "client_key": "client.key"}}
        setup = Setup(path, config)
        responses = b"".join((
            protocol.encode_frame(protocol.COMM_CONNECT_INIT, b'{"res":true}'),
            protocol.encode_frame(protocol.COMM_CURRENT_MODE, protocol.int32(1)),
            protocol.encode_frame(protocol.COMM_BATTERY, b"\x57\x00"),
            protocol.encode_frame(protocol.COMM_ASK_VERSION, b"1.5.22"),
            protocol.encode_frame(protocol.SYSTEM_SETTING,
                                  protocol.int32(protocol.SYSTEM_SETTING_GET_INFO) + b'{"volume":23}'),
        ))

        class WizardStream(DeviceStream):
            def gettimeout(self):
                return 4

        inspection = WizardStream(b"")
        verification = WizardStream(responses)
        with (patch("loona_status.ssl.create_default_context") as factory,
              patch("loona_setup.socket.create_connection"),
              patch("loona_keyi.account_profile", return_value=PROFILE) as login):
            factory.return_value.wrap_socket.side_effect = [inspection, verification]
            self.assertEqual(setup.fingerprint("192.0.2.10"), FINGERPRINT)
            result = setup.apply("192.0.2.10", FINGERPRINT, remember=True,
                                 region="EU", email="test@example.com", password="example")
        login.assert_called_once_with("test@example.com", "example", "EU", **setup.tls)
        self.assertTrue(result["remembered"])
        self.assertEqual(result["readings"], {"mode": 1, "battery": 87, "firmware": "1.5.22", "volume": 23})
        self.assertEqual(inspection.sent, [])
        self.assertEqual([command for command, _ in verification.sent], [
            protocol.COMM_HEARTBEAT, protocol.COMM_CONNECT_INIT, protocol.COMM_CURRENT_MODE,
            protocol.COMM_BATTERY, protocol.COMM_ASK_VERSION, protocol.SYSTEM_SETTING,
        ])
        saved = tomllib.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved, {**config, "host": "192.0.2.10", "certificate_sha256": FINGERPRINT,
                                 "account": PROFILE})
        self.assertTrue(setup.info()["configured"])

    def test_rejected_device_does_not_replace_configuration_or_send_commands(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        path = directory / "loona.local.toml"
        original = 'host = "192.0.2.11"\n'
        path.write_text(original, encoding="utf-8")
        setup = Setup(path, {"account": PROFILE})
        device = DeviceStream(b"")
        with (patch("loona_status.ssl.create_default_context") as factory,
              patch("loona_setup.socket.create_connection")):
            factory.return_value.wrap_socket.return_value = device
            with self.assertRaises(SetupError) as error:
                setup.apply("192.0.2.10", "0" * 64, remember=True)
        self.assertEqual(error.exception.code, "pin_mismatch")
        self.assertEqual(device.sent, [])
        self.assertEqual(path.read_text(encoding="utf-8"), original)
        self.assertFalse(setup.info()["configured"])

    def test_running_setup_sees_a_profile_written_later(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        profile_path = directory / "owner.json"
        setup = Setup(directory / "loona.local.toml", {"profile": profile_path.name})
        self.assertFalse(setup.info()["saved_account"])

        profile_path.write_text(json.dumps(PROFILE), encoding="utf-8")

        self.assertTrue(setup.info()["saved_account"])
        self.assertEqual(setup.saved_profile(), PROFILE)

    def test_login_rejects_profile_paths_that_overlap_configuration_or_tls(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        path = directory / "loona.local.toml"
        with (patch("sys.stdin.isatty", return_value=True),
              patch("builtins.input") as prompt,
              patch("loona_keyi.account_profile") as login):
            for filename in (path.name, "ca.pem", "client.pem", "client.key"):
                with self.subTest(filename=filename):
                    original = (
                        f'profile = "{filename}"\n'
                        '[tls]\nca = "ca.pem"\nclient_cert = "client.pem"\nclient_key = "client.key"\n'
                    )
                    path.write_text(original, encoding="utf-8")
                    stderr = StringIO()
                    with redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
                        main(["login", "--config", str(path)])
                    self.assertEqual(error.exception.code, 1)
                    self.assertIn("Profil konta wymaga osobnego pliku", stderr.getvalue())
                    self.assertEqual(path.read_text(encoding="utf-8"), original)
            prompt.assert_not_called()
            login.assert_not_called()

    def test_connection_falls_back_to_another_private_address_only(self):
        resolved = [
            (socket.AF_INET6, socket.SOCK_STREAM, 0, "", ("fd00::10", 0, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("8.8.8.8", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("192.168.10.2", 0)),
        ]
        connection = object()
        with (patch("loona_setup.socket.getaddrinfo", return_value=resolved),
              patch("loona_setup.socket.create_connection",
                    side_effect=[TimeoutError(), connection]) as connect):
            self.assertIs(connect_device("loona.local", 9676, timeout=4), connection)
        self.assertEqual(connect.call_args_list, [
            call(("fd00::10", 9676), timeout=4),
            call(("192.168.10.2", 9676), timeout=4),
        ])


    def test_temporary_account_does_not_replace_the_saved_profile(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        profile_path = directory / "owner.json"
        setup = Setup(directory / "loona.local.toml", {"profile": profile_path.name})
        temporary = {**PROFILE, "user_id": 456}
        readings = {"battery": 87, "mode": 1, "firmware": "1.5.22", "volume": 23}
        with (patch("loona_keyi.account_profile", return_value=temporary),
              patch("loona_setup.verify_device", return_value=readings) as verify):
            setup.apply("192.0.2.10", FINGERPRINT, region="EU")
            self.assertFalse(setup.info()["saved_account"])
            self.assertIsNone(setup.saved_profile())
            self.assertEqual(setup.pilot.profile, temporary)

            profile_path.write_text(json.dumps(PROFILE), encoding="utf-8")
            self.assertTrue(setup.info()["saved_account"])
            setup.apply("192.0.2.10", FINGERPRINT)
            verify.assert_called_with("192.0.2.10", FINGERPRINT, PROFILE, setup.tls)
            self.assertEqual(setup.pilot.profile, PROFILE)

    def test_status_reports_busy_while_reconfiguring_an_existing_pilot(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        setup = Setup(directory / "loona.local.toml", {"account": PROFILE},
                      host="192.0.2.10", pin=FINGERPRINT)
        self.assertFalse(setup.status()["busy"])

        def verify(*_args):
            status = setup.status()
            self.assertEqual(status["phase"], "idle")
            self.assertTrue(status["busy"])
            return {"mode": 1, "battery": 87, "firmware": "1.5.22", "volume": 23}

        with patch("loona_setup.verify_device", side_effect=verify):
            setup.apply("192.0.2.10", FINGERPRINT)
        self.assertFalse(setup.status()["busy"])


    def test_controller_loads_configuration_without_contacting_the_robot(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        path = directory / "loona.local.toml"
        path.write_text(
            f'host = "192.0.2.10"\ncertificate_sha256 = "{FINGERPRINT}"\n'
            '[account]\nuser_id = 123\nhost = "account.example"\nguide = 50\n',
            encoding="utf-8",
        )
        with (patch("loona_setup.socket.create_connection") as connect,
              patch("loona_setup.socket.getaddrinfo") as resolve):
            controller = LoonaController(path)
            self.assertTrue(controller.info()["configured"])
            self.assertEqual(controller.status(touch=False)["phase"], "idle")
            controller.close(timeout=0)
            connect.assert_not_called()
            resolve.assert_not_called()

    def test_only_the_opening_operation_can_refresh_the_current_session(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        controller = Setup(directory / "loona.local.toml", {"account": PROFILE},
                           host="192.0.2.10", pin=FINGERPRINT)
        with patch("loona_robot.controller.threading.Thread"):
            self.assertFalse(controller.refresh_session(None))
            operation = controller.submit("open", {})
            self.assertFalse(controller.refresh_session("another-session"))
            self.assertTrue(controller.refresh_session(operation["id"]))
            controller.submit("close", {})
            self.assertFalse(controller.refresh_session(operation["id"]))


    def test_configuration_writer_preserves_del_and_unicode_in_toml_strings(self):
        from loona_robot.setup import read_local_config, save_config

        directory = Path(self.enterContext(TemporaryDirectory()))
        path = directory / "loona.local.toml"
        profile = {"user_id": 123, "host": "account.example", "guide": 50}
        for filename in ("account.json", "konto\x7f-\U0001f319.json"):
            with self.subTest(filename=filename):
                save_config(path, {"profile": filename}, "192.0.2.10", "0" * 64, profile)
                self.assertEqual(read_local_config(path)["profile"], filename)
