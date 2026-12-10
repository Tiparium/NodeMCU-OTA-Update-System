"""Safety checks for the one-follower upload experiment; no real network or process."""

import contextlib
import io
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ota_session import Node
import ota_upload_test as upload


class UploadDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.host = Node("000001", "10", True, True, address="192.168.4.1")
        self.follower = Node("000002", "20", False, True, address="192.168.4.2")
        self.registry = {"A": "000001", "B": "000002"}

    def test_only_registered_non_host_is_selected(self):
        host, target = upload.choose_target([self.host, self.follower], self.registry)
        self.assertEqual((host, target), (self.host, self.follower))
        with self.assertRaises(RuntimeError):
            upload.choose_target([self.host, self.follower], self.registry, requested="A")

    def test_reboot_requires_new_session_and_original_host(self):
        self.assertFalse(upload.follower_rejoined([self.host, self.follower], self.follower, self.host))
        rebooted = Node("000002", "21", False, True, address="192.168.4.2")
        self.assertTrue(upload.follower_rejoined([self.host, rebooted], self.follower, self.host))
        self.assertFalse(upload.follower_rejoined([rebooted], self.follower, self.host))
        self.assertFalse(upload.follower_rejoined([self.host, Node("000002", "21", False, False)],
                                                   self.follower, self.host))

    def test_untrusted_or_duplicate_addresses_are_rejected(self):
        for address in (None, "10.0.0.1", "192.168.4.1", "192.168.4.255"):
            with self.subTest(address=address), self.assertRaises(RuntimeError):
                upload.choose_target([self.host, Node("000002", "20", False, True, address=address)], self.registry)
        duplicate = Node("000003", "30", False, True, address="192.168.4.2")
        with self.assertRaises(RuntimeError):
            upload.choose_target([self.host, self.follower, duplicate], self.registry)

    def test_host_loss_stops_active_upload_and_exits_network_context(self):
        process = MagicMock()
        process.poll.return_value = None
        process.wait.return_value = -15
        transaction = MagicMock()
        transaction.__enter__.return_value = SimpleNamespace(interface="en0")
        snapshot = [self.host, self.follower]
        with patch.object(upload, "detect_hosts", return_value=["MobileNet-OTA-000001"]), \
             patch.object(upload, "configured_password", return_value="node-password"), \
             patch.object(upload, "NetworkTransaction", return_value=transaction), \
             patch.object(upload, "wait_for_snapshot", side_effect=[snapshot, [], []]), \
             patch.object(upload, "Staging") as staging, \
             patch.object(upload.subprocess, "Popen", return_value=process), \
             patch.object(upload.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
            staging.return_value.can_lock.return_value = True
            staging.return_value.lock.return_value = tuple(snapshot)
            result = upload.run_test("probe.bin", "ota-password", self.registry,
                                     lambda *_args: ["fake-uploader"])
        self.assertEqual(result, 1)
        process.terminate.assert_called_once()
        transaction.__exit__.assert_called_once()

    def test_success_records_flash_and_exits_network_context(self):
        process = MagicMock()
        process.poll.return_value = 0
        process.returncode = 0
        transaction = MagicMock()
        transaction.__enter__.return_value = SimpleNamespace(interface="en0")
        snapshot = [self.host, self.follower]
        recorded = MagicMock()
        with patch.object(upload, "detect_hosts", return_value=["MobileNet-OTA-000001"]), \
             patch.object(upload, "configured_password", return_value="node-password"), \
             patch.object(upload, "NetworkTransaction", return_value=transaction), \
             patch.object(upload, "wait_for_snapshot", return_value=snapshot), \
             patch.object(upload, "Staging") as staging, \
             patch.object(upload.subprocess, "Popen", return_value=process), \
             patch.object(upload, "wait_for_reboot", return_value=True), \
             contextlib.redirect_stdout(io.StringIO()):
            staging.return_value.can_lock.return_value = True
            staging.return_value.lock.return_value = tuple(snapshot)
            result = upload.run_test("probe.bin", "ota-password", self.registry,
                                     lambda *_args: ["fake-uploader"], on_uploaded=recorded)
        self.assertEqual(result, 0)
        recorded.assert_called_once_with("B", "000002")
        transaction.__exit__.assert_called_once()

    def test_interrupt_terminates_upload_restores_network_and_does_not_record(self):
        process = MagicMock()
        process.poll.return_value = None
        transaction = MagicMock()
        transaction.__enter__.return_value = SimpleNamespace(interface="en0")
        snapshot = [self.host, self.follower]
        recorded = MagicMock()
        with patch.object(upload, "detect_hosts", return_value=["MobileNet-OTA-000001"]), \
             patch.object(upload, "configured_password", return_value="node-password"), \
             patch.object(upload, "NetworkTransaction", return_value=transaction), \
             patch.object(upload, "wait_for_snapshot", side_effect=[snapshot, KeyboardInterrupt]), \
             patch.object(upload, "Staging") as staging, \
             patch.object(upload.subprocess, "Popen", return_value=process), \
             contextlib.redirect_stdout(io.StringIO()):
            staging.return_value.can_lock.return_value = True
            staging.return_value.lock.return_value = tuple(snapshot)
            with self.assertRaises(KeyboardInterrupt):
                upload.run_test("probe.bin", "ota-password", self.registry,
                                lambda *_args: ["fake-uploader"], on_uploaded=recorded)
        process.terminate.assert_called_once()
        recorded.assert_not_called()
        transaction.__exit__.assert_called_once()


if __name__ == "__main__":
    unittest.main()
