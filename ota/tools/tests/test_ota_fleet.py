"""Fleet orchestration checks without uploading or switching Wi-Fi."""
import contextlib
import io
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ota_fleet as fleet
from ota_session import Node


class FleetTests(unittest.TestCase):
    def test_confirm_then_follower_then_host_and_restore(self):
        host = Node("000001", "1", True, True, address="192.168.4.1")
        follower = Node("000002", "2", False, True, address="192.168.4.2")
        nodes = [host, follower]
        stage = MagicMock()
        stage.snapshot = tuple(nodes)
        stage.can_lock.return_value = True
        stage.lock.return_value = tuple(nodes)
        transaction = MagicMock()
        transaction.__enter__.return_value = SimpleNamespace(interface="en0")
        def finished_process(*args, **kwargs):
            process = MagicMock()
            process.poll.return_value = 0
            process.returncode = 0
            process.stdout = io.BytesIO(b"Authenticating...OK\nUploading: done\r\n\n")
            return process
        uploaded = MagicMock()
        stdin = io.StringIO("\n")
        with patch.object(fleet, "detect_hosts", return_value=["MobileNet-OTA-000001"]), \
             patch.object(fleet, "configured_password", return_value="test"), \
             patch.object(fleet, "observed_network", return_value="MobileNet-OTA-000001"), \
             patch.object(fleet, "NetworkTransaction", return_value=transaction), \
             patch.object(fleet, "wait_for_snapshot", return_value=nodes), \
             patch.object(fleet, "Staging", return_value=stage), \
             patch.object(fleet, "lock_host") as lock, \
             patch.object(fleet.select, "select", return_value=([stdin], [], [])), \
             patch.object(fleet.sys, "stdin", stdin), \
             patch.object(fleet.subprocess, "Popen", side_effect=finished_process) as popen, \
             contextlib.redirect_stdout(io.StringIO()):
            result = fleet.run_fleet("firmware.bin", "password", {"A":"000001", "B":"000002"},
                                     lambda address, *_: ["upload", address], uploaded)
        self.assertEqual(result, 0)
        lock.assert_called_once_with(tuple(nodes), "password")
        self.assertEqual([c.args[0][1] for c in popen.call_args_list], ["192.168.4.2", "192.168.4.1"])
        self.assertEqual(uploaded.call_args_list, [call("B", "000002"), call("A", "000001")])
        transaction.__exit__.assert_called_once()

    def test_confirmation_identity_encodes_session_as_hex(self):
        node = Node("000001", "16", True, True, address="192.168.4.1")
        response = MagicMock()
        response.__enter__.return_value.status = 200
        response.__enter__.return_value.read.return_value = b"locked"
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(fleet.urllib.request, "build_opener", return_value=opener):
            fleet.lock_host([node], "test")
        request = opener.open.call_args.args[0]
        self.assertIn(b"000001-00000010", request.data)
        self.assertEqual(request.get_method(), "POST")
        self.assertTrue(request.get_header("Authorization").startswith("Basic "))

    def test_host_loss_during_upload_aborts_and_terminates_uploader(self):
        host = Node("000001", "1", True, True, address="192.168.4.1")
        follower = Node("000002", "2", False, True, address="192.168.4.2")
        nodes = [host, follower]
        stage = MagicMock(snapshot=tuple(nodes))
        stage.can_lock.return_value = True
        stage.lock.return_value = tuple(nodes)
        transaction = MagicMock()
        transaction.__enter__.return_value = SimpleNamespace(interface="en0")
        process = MagicMock()
        process.poll.return_value = None
        process.stdout = io.BytesIO(b"")
        stdin = io.StringIO("\n")
        output = io.StringIO()
        with patch.object(fleet, "detect_hosts", return_value=["MobileNet-OTA-000001"]), \
             patch.object(fleet, "configured_password", return_value="test"), \
             patch.object(fleet, "observed_network", return_value="MobileNet-OTA-000001"), \
             patch.object(fleet, "NetworkTransaction", return_value=transaction), \
             patch.object(fleet, "wait_for_snapshot", side_effect=[nodes, nodes, nodes, [], []]), \
             patch.object(fleet, "Staging", return_value=stage), \
             patch.object(fleet, "lock_host"), \
             patch.object(fleet, "finish_host", return_value=False), \
             patch.object(fleet.select, "select", return_value=([stdin], [], [])), \
             patch.object(fleet.sys, "stdin", stdin), \
             patch.object(fleet.subprocess, "Popen", return_value=process), \
             patch.object(fleet.time, "sleep"), contextlib.redirect_stdout(output):
            result = fleet.run_fleet("firmware.bin", "password", {"A":"000001", "B":"000002"},
                                     lambda address, *_: ["upload", address], MagicMock())
        self.assertEqual(result, 1)
        self.assertIn("B: unknown", output.getvalue())
        self.assertIn("A (Host): not attempted", output.getvalue())
        process.terminate.assert_called_once()
        transaction.__exit__.assert_called_once()
