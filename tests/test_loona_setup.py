import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from loona_api import setup_terminal
from loona_setup import Setup, SetupError


class SetupTests(unittest.TestCase):
    profile = {"user_id": 15, "host": "account.example", "guide": 50}
    pin = "a" * 64

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "loona.local.toml"
        self.verify = self.enterContext(patch("loona_setup.verify_device", return_value={"mode": 1}))
        self.make = self.enterContext(patch.object(Setup, "make_pilot"))
        self.make.return_value.status.return_value = {"phase": "idle"}
        self.setup = Setup(self.path, profile=self.profile)

    def test_existing_account_and_temporary_choice_leave_file_alone(self):
        self.path.write_text("existing configuration", encoding="utf-8")
        result = self.setup.apply("robot.local", self.pin)
        self.verify.assert_called_once_with("robot.local", self.pin, self.profile)
        self.assertFalse(result["remembered"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), "existing configuration")
        self.assertTrue(self.setup.info()["configured"])

    def test_new_account_saves_only_validated_metadata(self):
        password = "temporary-secret"
        sdk = Mock()
        sdk.account_profile.return_value = self.profile
        with patch("loona_setup.client_sdk", return_value=sdk):
            self.setup.apply("robot.local", self.pin, remember=True, region="EU",
                             email="owner@example.com", password=password)
        saved = self.path.read_text(encoding="utf-8")
        self.assertNotIn(password, saved)
        self.assertNotIn("owner@", saved)
        self.assertEqual(tomllib.loads(saved)["account"], self.profile)

    def test_failure_retains_the_running_profile_and_saved_file(self):
        self.setup.apply("original.local", self.pin, remember=True)
        original = self.path.read_bytes()
        self.verify.side_effect = SetupError("account_rejected", "Rejected")
        with self.assertRaises(SetupError):
            self.setup.apply("other.local", self.pin, remember=True)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.setup.info()["host"], "original.local")

    def test_active_robot_session_blocks_reconfiguration(self):
        self.setup.apply("original.local", self.pin)
        self.make.return_value.status.return_value = {"phase": "active"}
        with self.assertRaises(SetupError) as error:
            self.setup.apply("other.local", self.pin)
        self.assertEqual(error.exception.code, "busy")
        self.assertEqual(self.verify.call_count, 1)

    def test_terminal_can_reuse_a_profile_without_asking_for_a_password(self):
        with (patch("sys.stdin.isatty", return_value=True),
              patch("builtins.input", side_effect=["robot.local", "y", "", ""]),
              patch("builtins.print"),
              patch("loona_api.fingerprint_for", return_value=self.pin),
              patch("loona_api.getpass") as ask_password):
            setup_terminal(self.setup, "en")
        ask_password.assert_not_called()
        self.assertFalse(self.path.exists())
        self.verify.assert_called_once_with("robot.local", self.pin, self.profile)
