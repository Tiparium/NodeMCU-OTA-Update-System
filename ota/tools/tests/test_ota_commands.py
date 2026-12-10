"""Exercise the extracted CLI with mocked hardware and network operations."""
import contextlib
import argparse
import io
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from ota.run import HostServices, OtaCommands


class OtaCommandTests(unittest.TestCase):
    def setUp(self):
        services = {name: MagicMock() for name in HostServices.__dataclass_fields__}
        self.host = HostServices(**services)
        self.host.load_node_registry.return_value = {"A": "000001", "B": "000002"}
        self.host.entries_for_names.return_value = []
        self.host.project_color_assignments.return_value = {}
        self.host.format_node_name.side_effect = lambda name, *args: name
        self.host.execute.return_value = 0
        self.commands = OtaCommands(self.host)
        self.args = SimpleNamespace(skip=[], node=None, ip=None, timeout=1, election_probe=False, mode="legacy")

    def test_setup_hosted_then_legacy_preserves_passwords(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            local = root / ".local"
            include = root / "include"
            include.mkdir()
            config = local / "ota.json"
            ota_header = include / "OtaSecrets.local.h"
            network_header = include / "NetworkSecrets.local.h"
            with patch("ota.run.PROJECT_ROOT", root), \
                 patch("ota.run.OTA_LOCAL_DIR", local), \
                 patch("ota.run.OTA_CONFIG_FILE", config), \
                 patch("ota.run.OTA_SECRETS_HEADER", ota_header), \
                 patch("ota.run.NETWORK_SECRETS_HEADER", network_header), \
                 patch("builtins.input", side_effect=AssertionError("unexpected network prompt")), \
                 patch("getpass.getpass", side_effect=["update-pass", "update-pass", "hosted-pass"]), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(self.commands.command_ota_setup(SimpleNamespace(setup_mode=None)), 0)
            data = json.loads(config.read_text())
            self.assertEqual(data["wifi_ssid"], "")
            self.assertIn('signalPassword[] = "hosted-pass"', network_header.read_text())
            old_network = network_header.read_text()
            with patch("ota.run.PROJECT_ROOT", root), \
                 patch("ota.run.OTA_LOCAL_DIR", local), \
                 patch("ota.run.OTA_CONFIG_FILE", config), \
                 patch("ota.run.OTA_SECRETS_HEADER", ota_header), \
                 patch("ota.run.NETWORK_SECRETS_HEADER", network_header), \
                 patch("builtins.input", return_value="example-network"), \
                 patch("getpass.getpass", return_value="legacy-pass"), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(self.commands.command_ota_setup(SimpleNamespace(setup_mode="legacy")), 0)
            self.assertEqual(json.loads(config.read_text())["wifi_ssid"], "example-network")
            self.assertEqual(json.loads(config.read_text())["update_password"], "update-pass")
            self.assertEqual(network_header.read_text(), old_network)

    def test_flash_defaults_to_hosted_and_legacy_is_explicit(self):
        parser = argparse.ArgumentParser()
        self.commands.register_commands(parser, {}, ("A", "B"))
        self.assertEqual(parser.parse_args(["flash"]).mode, "hosted")
        self.assertEqual(parser.parse_args(["flash", "legacy"]).mode, "legacy")

    def test_legacy_fleet_upload_calls_shared_services_for_each_success(self):
        with patch.object(self.commands, "load_ota_config", return_value={"update_password": "test"}), \
             patch.object(self.commands, "build_ota_firmware", return_value=Path("firmware.bin")), \
             patch.object(self.commands, "detect_ota_target", side_effect=["192.0.2.1", "192.0.2.2"]), \
             patch.object(self.commands, "ota_upload_command", side_effect=lambda ip, *_: ["upload", ip]), \
             patch("builtins.input", return_value=""), contextlib.redirect_stdout(io.StringIO()):
            result = self.commands.command_ota_flash(self.args)
        self.assertEqual(result, 0)
        self.assertEqual(self.host.execute.call_count, 2)
        self.assertEqual(self.host.complete_node_registration.call_count, 2)
        self.host.complete_node_registration.assert_any_call("A", "000001", replace=True)
        self.host.complete_node_registration.assert_any_call("B", "000002", replace=True)

    def test_skip_all_does_not_build_or_upload(self):
        self.args.skip = ["ALL"]
        with patch.object(self.commands, "load_ota_config", return_value={"update_password": "test"}), \
             patch.object(self.commands, "build_ota_firmware") as build, \
             contextlib.redirect_stdout(io.StringIO()):
            result = self.commands.command_ota_flash(self.args)
        self.assertEqual(result, 0)
        build.assert_not_called()
        self.host.execute.assert_not_called()
        self.host.complete_node_registration.assert_not_called()


if __name__ == "__main__":
    unittest.main()
