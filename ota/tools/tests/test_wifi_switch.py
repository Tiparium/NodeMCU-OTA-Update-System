"""Exercise Wi-Fi switching decisions without touching macOS network settings."""

import contextlib
import io
import subprocess
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import wifi_switch_test as switch


def connected(name, interface="en0"):
    return {"version": 1, "operation": "current-ssid", "status": "ok",
            "interface": interface, "ssid": name}


class WiFiSwitchTests(unittest.TestCase):
    def test_password_free_diagnostic_reports_error_without_private_output(self):
        result = subprocess.CompletedProcess([], 0,
            "Failed to join network PRIVATE-NAME: error code -3905; PRIVATE-DATA", "")
        output = io.StringIO()
        with patch.object(switch, "networksetup", return_value=result), contextlib.redirect_stdout(output):
            self.assertEqual(switch.join("en0", "PRIVATE-NAME", diagnostics=True), 0)
        self.assertIn("exit status: 0", output.getvalue())
        self.assertIn("failed to join", output.getvalue())
        self.assertIn("-3905", output.getvalue())
        self.assertNotIn("PRIVATE", output.getvalue())

    def test_password_join_never_prints_system_output(self):
        result = subprocess.CompletedProcess([], 1, "SECRET", "SECRET")
        output = io.StringIO()
        with patch.object(switch, "networksetup", return_value=result), contextlib.redirect_stdout(output):
            switch.join("en0", "network", "SECRET", diagnostics=True)
        self.assertEqual(output.getvalue(), "")

    def test_scan_sorts_and_deduplicates_names(self):
        networks = [{"ssid": f"network-{i}", "rssi": -40 - i} for i in range(12)]
        networks.extend([{"ssid": "network-11", "rssi": -20},
                         {"ssid": "unknown", "rssi": 0}, {}, None])
        result = switch.strongest_networks(networks)
        self.assertEqual(len(result), 13)
        self.assertEqual(result[0], ("network-11", -20))
        self.assertEqual(len({name for name, _ in result}), 13)
        self.assertEqual(result[-1], ("unknown", None))

    def test_list_is_numbered_and_limited_but_all_names_remain_available(self):
        scan = {"status": "ok", "networks": [
            {"ssid": f"network-{i}", "rssi": -40 - i} for i in range(12)]}
        output = io.StringIO()
        with patch.object(switch, "scan_networks", return_value=scan), contextlib.redirect_stdout(output):
            nearby = switch.show_nearby_networks("original")
        self.assertEqual(len(nearby), 12)
        self.assertIn("[10] network-9", output.getvalue())
        self.assertNotIn("network-10", output.getvalue())

    def test_number_selection_and_literal_name(self):
        nearby = [("first network", -40), ("second network", -50)]
        with patch("builtins.input", side_effect=["2", "other network", "42"]):
            self.assertEqual(switch.prompt_for_network(nearby), "second network")
            self.assertEqual(switch.prompt_for_network(nearby), "other network")
            self.assertEqual(switch.prompt_for_network(nearby), "42")

    def test_completion_includes_names_outside_display_and_spaces(self):
        nearby = [(f"network {i}", -40 - i) for i in range(12)]
        def enter_name(_prompt):
            completer = switch.readline.get_completer()
            self.assertEqual(completer("network 11", 0), "network 11")
            self.assertIsNone(completer("network 11", 1))
            self.assertEqual(completer("network 1", 0), "network 1")
            self.assertEqual(completer("network 1", 1), "network 10")
            return "network 11"
        with patch("builtins.input", side_effect=enter_name):
            self.assertEqual(switch.prompt_for_network(nearby), "network 11")

    def test_scan_failure_allows_manual_entry(self):
        output = io.StringIO()
        with patch.object(sys, "argv", ["wifi-switch"]), \
             patch.object(switch, "current_ssid", side_effect=[connected("original"), connected("test-network")]), \
             patch.object(switch, "leave_network", return_value={"status": "disassociation_requested"}), \
             patch.object(switch, "scan_networks", side_effect=RuntimeError("unavailable")), \
             patch("builtins.input", return_value="test-network"), \
             patch.object(switch.getpass, "getpass", return_value=""), \
             patch.object(switch, "join", return_value=0), \
             patch.object(switch, "wait_for_network", return_value=True), \
             contextlib.redirect_stdout(output):
            self.assertEqual(switch.main(), 0)
        self.assertIn("enter the network name manually", output.getvalue())

    def test_check_does_not_scan(self):
        with patch.object(sys, "argv", ["wifi-switch", "--check"]), \
             patch.object(switch, "current_ssid", return_value=connected("original")), \
             patch.object(switch, "scan_networks") as scan, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(switch.main(), 0)
        scan.assert_not_called()

    def run_main(self, helper, join, wait, argv=None):
        with patch.object(sys, "argv", argv or ["wifi-switch", "--target", "test-network"]), \
             patch.object(switch, "current_ssid", side_effect=helper), \
             patch.object(switch, "leave_network", return_value={"status": "disassociation_requested"}) as native, \
             patch.object(switch, "join", side_effect=join) as join_mock, \
             patch.object(switch, "wait_for_network", side_effect=wait), \
             patch.object(switch.getpass, "getpass", return_value=""), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            result = switch.main()
        return result, join_mock.call_args_list, native.call_args_list

    def test_round_trip_restores_original(self):
        result, calls, native = self.run_main(
            [connected("original"), connected("test-network")], [0, 0], [True, True]
        )
        self.assertEqual(result, 0)
        self.assertEqual([call.args[1] for call in calls], ["test-network"])
        self.assertEqual(native[0].args, ("test-network", "en0"))

    def test_unknown_original_never_switches(self):
        result, calls, native = self.run_main([{"status": "ssid_unavailable"}], [], [])
        self.assertEqual(result, 1)
        self.assertFalse(calls)
        self.assertFalse(native)

    def test_failed_target_still_restores(self):
        result, calls, native = self.run_main(
            [connected("original"), connected("test-network")], [1, 0], [True]
        )
        self.assertEqual(result, 1)
        self.assertEqual([call.args[1] for call in calls], ["test-network"])
        self.assertEqual(native[0].args, ("test-network", "en0"))

    def test_interrupted_join_still_restores(self):
        result, calls, native = self.run_main(
            [connected("original"), connected("test-network")], [KeyboardInterrupt, 0], [True]
        )
        self.assertEqual(result, 130)
        self.assertEqual([call.args[1] for call in calls], ["test-network"])
        self.assertEqual(native[0].args, ("test-network", "en0"))

    def test_helper_failure_during_cleanup_still_attempts_restore(self):
        result, calls, native = self.run_main(
            [connected("original"), RuntimeError("helper unavailable")], [0, 0],
            [RuntimeError("helper unavailable"), True]
        )
        self.assertEqual(result, 1)
        self.assertEqual([call.args[1] for call in calls], ["test-network"])
        self.assertEqual(native[0].args, ("test-network", "en0"))

    def test_restore_can_retry_with_user_supplied_password(self):
        with patch.object(sys, "argv", ["wifi-switch", "--target", "test-network"]), \
             patch.object(switch, "current_ssid", side_effect=[connected("original"), connected("test-network")]), \
             patch.object(switch, "leave_network", return_value={"status": "disassociation_requested"}), \
             patch.object(switch, "join", side_effect=[0, 0]) as join, \
             patch.object(switch, "wait_for_network", side_effect=[True, False, True]), \
             patch.object(switch.getpass, "getpass", side_effect=["", "fallback-secret"]), \
             patch.object(sys.stdin, "isatty", return_value=True), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(switch.main(), 0)
        self.assertEqual(join.call_args_list[-1].args, ("en0", "original", "fallback-secret"))

    def test_temporary_helper_failure_is_retried(self):
        with patch.object(switch, "current_network", side_effect=[RuntimeError("unavailable"), "original"]), \
             patch.object(switch.time, "sleep"):
            self.assertTrue(switch.wait_for_network("en0", "original", 10))

    def test_different_interface_is_not_verified(self):
        with patch.object(switch, "current_ssid", return_value=connected("original", "en9")):
            with self.assertRaises(RuntimeError):
                switch.current_network("en0")


if __name__ == "__main__":
    unittest.main()
