import contextlib
import io
import itertools
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ota_wifi_recovery as recovery


class RecoveryTests(unittest.TestCase):
    def test_disconnected_start_can_join_and_restores_disconnected_state(self):
        initial = {"status": "disconnected", "interface": "en0"}
        with patch.object(recovery, "current_ssid", return_value=initial), \
             patch.object(recovery, "join") as join, \
             patch.object(recovery, "observed_network", return_value="update"), \
             patch.object(recovery, "restore_original") as restore:
            with recovery.NetworkTransaction("update", "secret"):
                pass
        join.assert_called_once_with("en0", "update", "secret")
        restore.assert_called_once_with("en0", None, "update", wait_seconds=20)

    def test_disconnected_cleanup_rejects_unknown_and_leaves_auto_joined_network(self):
        clock = [0.0]
        responses = itertools.chain([
            {"status": "ssid_unavailable", "interface": "en0"},
            {"status": "ok", "interface": "en0", "ssid": "auto-joined"},
        ], itertools.repeat({"status": "disconnected", "interface": "en0"}))
        with patch.object(recovery, "current_ssid", side_effect=responses), \
             patch.object(recovery, "leave_network") as leave, \
             patch.object(recovery.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(recovery.time, "sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            recovery.restore_original("en0", None, "update", wait_seconds=20)
        leave.assert_called_once_with("auto-joined", "en0")
        self.assertGreaterEqual(clock[0], 3)
        self.assertIn("disconnected state: verified", output.getvalue())

    def test_disconnected_start_restores_after_interrupted_join(self):
        with patch.object(recovery, "current_ssid", return_value={"status": "disconnected", "interface": "en0"}), \
             patch.object(recovery, "join", side_effect=KeyboardInterrupt), \
             patch.object(recovery, "restore_original") as restore:
            with self.assertRaises(KeyboardInterrupt):
                with recovery.NetworkTransaction("update", "secret"):
                    self.fail("Interrupted join must not enter the transaction")
        restore.assert_called_once_with("en0", None, "update", wait_seconds=20)

    def test_preexisting_update_network_does_not_overwrite_original(self):
        with patch.object(recovery, "current_ssid", return_value={"status": "ok", "interface": "en0", "ssid": "update"}), \
             patch.object(recovery, "join") as join, \
             patch.object(recovery, "restore_original") as restore:
            with self.assertRaises(RuntimeError):
                with recovery.NetworkTransaction("update", "secret"):
                    self.fail("An unknown original network must prevent switching")
        join.assert_not_called()
        restore.assert_not_called()

    def test_verification_failure_after_join_still_restores(self):
        with patch.object(recovery, "current_ssid", return_value={"status": "ok", "interface": "en0", "ssid": "original"}), \
             patch.object(recovery, "join", return_value=0), \
             patch.object(recovery, "observed_network", side_effect=RuntimeError("helper failed")), \
             patch.object(recovery, "restore_original") as restore:
            with self.assertRaises(RuntimeError):
                with recovery.NetworkTransaction("update", "secret"):
                    self.fail("An unverified connection must not enter the transaction")
        restore.assert_called_once_with("en0", "original", "update", wait_seconds=20)

    def test_unknown_original_prevents_any_network_switch(self):
        with patch.object(recovery, "current_ssid", return_value={"status": "ssid_unavailable"}), \
             patch.object(recovery, "join") as join, \
             patch.object(recovery, "restore_original") as restore:
            with self.assertRaises(RuntimeError):
                with recovery.NetworkTransaction("update", "secret"):
                    self.fail("Unknown original network must prevent switching")
        join.assert_not_called()
        restore.assert_not_called()

    def test_interrupt_during_join_still_attempts_recovery(self):
        with patch.object(recovery, "current_ssid", return_value={"status": "ok", "interface": "en0", "ssid": "original"}), \
             patch.object(recovery, "join", side_effect=KeyboardInterrupt), \
             patch.object(recovery, "restore_original") as restore:
            with self.assertRaises(KeyboardInterrupt):
                with recovery.NetworkTransaction("update", "secret"):
                    self.fail("Interrupted join must not enter the transaction")
        restore.assert_called_once_with("en0", "original", "update", wait_seconds=20)

    def test_update_network_already_gone_does_not_leave_another_network(self):
        with patch.object(recovery, "observed_network", side_effect=[None, "original"]), \
             patch.object(recovery, "leave_network") as leave, \
             contextlib.redirect_stdout(io.StringIO()):
            recovery.restore_original("en0", "original", "update")
        leave.assert_not_called()

    def test_different_interface_cannot_be_verified(self):
        with patch.object(recovery, "current_ssid", return_value={"status": "ok", "interface": "en9", "ssid": "original"}):
            with self.assertRaises(RuntimeError):
                recovery.observed_network("en0")

    def test_transaction_restores_when_join_raises(self):
        with patch.object(recovery, "current_ssid", return_value={"status": "ok", "interface": "en0", "ssid": "original"}), \
             patch.object(recovery, "join", side_effect=OSError("join failed")), \
             patch.object(recovery, "restore_original") as restore:
            with self.assertRaises(OSError):
                with recovery.NetworkTransaction("update", "secret"):
                    self.fail("A failed join cannot enter the transaction")
        restore.assert_called_once_with("en0", "original", "update", wait_seconds=20)

    def test_transaction_restores_after_interrupt(self):
        with patch.object(recovery, "current_ssid", return_value={"status": "ok", "interface": "en0", "ssid": "original"}), \
             patch.object(recovery, "join", return_value=0), \
             patch.object(recovery, "observed_network", return_value="update"), \
             patch.object(recovery, "restore_original") as restore:
            with self.assertRaises(KeyboardInterrupt):
                with recovery.NetworkTransaction("update", "secret"):
                    raise KeyboardInterrupt
        restore.assert_called_once_with("en0", "original", "update", wait_seconds=20)

    def test_already_original_does_not_leave(self):
        with patch.object(recovery, "observed_network", return_value="original"), \
             patch.object(recovery, "leave_network") as leave, \
             contextlib.redirect_stdout(io.StringIO()):
            recovery.restore_original("en0", "original", "update", wait_seconds=0)
        leave.assert_not_called()

    def test_update_network_is_left_and_original_is_verified(self):
        with patch.object(recovery, "observed_network", side_effect=["update", "original"]), \
             patch.object(recovery, "leave_network", return_value={"status": "disassociation_requested"}) as leave, \
             contextlib.redirect_stdout(io.StringIO()):
            recovery.restore_original("en0", "original", "update")
        leave.assert_called_once_with("update", "en0")

    def test_manual_retry_never_prints_secret(self):
        output = io.StringIO()
        with patch.object(recovery, "observed_network", side_effect=[None, None, "original"]), \
             patch.object(recovery.getpass, "getpass", side_effect=["secret", ""]), \
             patch.object(recovery, "join", side_effect=OSError("private error")) as join, \
             contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            recovery.restore_original("en0", "original", "update", wait_seconds=0)
        join.assert_called_once_with("en0", "original", "secret")
        self.assertNotIn("secret", output.getvalue())
        self.assertIn("verified", output.getvalue())
