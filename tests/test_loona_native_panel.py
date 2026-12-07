import unittest
from unittest.mock import patch

from loona_api import create_app
from loona_native_panel import NativePanel
from loona_status import Status


class NativePanelTest(unittest.TestCase):
    def test_native_panel_uses_read_only_transport_and_disables_other_commands(self):
        panel = NativePanel("192.0.2.10", "0" * 64, {}, {})
        app = create_app(panel, status_only=True)
        self.assertIn("/api/v1/status/refresh", app.openapi()["paths"])
        with patch("loona_native_panel.read_status", return_value=Status(90, "1.5.22", 40)) as read:
            with self.assertRaises(ValueError):
                panel.submit("open", {})
            read.assert_not_called()
            operation = panel.submit("read-state", {})
        self.assertEqual(operation["state"], "completed")
        self.assertEqual(panel.operation(operation["id"]), operation)
        self.assertEqual(panel.status()["readings"]["battery"], 90)
