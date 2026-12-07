from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from loona_api import main


class NativePanelTest(unittest.TestCase):
    def test_serve_starts_native_pilot_without_loading_legacy_sdk(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        path = directory / "loona.local.toml"
        pin = "0" * 64
        path.write_text(
            f'host = "192.0.2.10"\ncertificate_sha256 = "{pin}"\n'
            '[tls]\nca = "ca.pem"\nclient_cert = "client.pem"\nclient_key = "private.key"\n'
            '[account]\nuser_id = 123\nhost = "account.example"\nguide = 50\n',
            encoding="utf-8",
        )
        with (patch("loona_api.client_sdk", side_effect=AssertionError("legacy SDK requested")),
              patch("loona_status.prepare_connection") as prepare,
              patch("loona_pilot_panel.Pilot") as pilot,
              patch("loona_api.uvicorn.run") as serve):
            self.assertEqual(main(["serve", "--config", str(path)]), 0)
        prepare.assert_called_once_with(
            "192.0.2.10", pin, {"user_id": 123, "host": "account.example", "guide": 50},
            ca=directory / "ca.pem", client_cert=directory / "client.pem", client_key=directory / "private.key",
        )
        pilot.assert_called_once()
        reader_factory = pilot.call_args.kwargs["reader_factory"]
        self.assertEqual(reader_factory.func.__module__, "loona_native_lan")
        self.assertEqual(reader_factory.keywords["fingerprint"], pin)
        schema = serve.call_args.args[0].openapi()["paths"]
        self.assertIn("/api/v1/status/refresh", schema)
        self.assertIn("/api/v1/pilot", schema)
        self.assertIn("/api/v1/media/{peer}/signal", schema)
        self.assertNotIn("/api/v1/setup/apply", schema)
