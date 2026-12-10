import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import urllib.error
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ota_staging_test as staging


class StagingDiagnosticTests(unittest.TestCase):
    def run_staging_simulation(self, snapshots, hosts=None):
        clock = [0.0]
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "ota" / "config").mkdir(parents=True)
            (root / "ota" / "config" / "nodes.json").write_text(json.dumps({"nodes": [
                {"chip_id": "000001", "name": "A"}, {"chip_id": "000002", "name": "B"}]}))
            with patch.object(staging, "ROOT", root), \
                 patch.object(staging, "detect_hosts", side_effect=hosts or [["MobileNet-OTA-000001"]]), \
                 patch.object(staging, "configured_password", return_value="test-password"), \
                 patch.object(staging, "NetworkTransaction") as transaction, \
                 patch.object(staging, "wait_for_snapshot", side_effect=snapshots), \
                 patch.object(staging.time, "monotonic", side_effect=lambda: clock[0]), \
                 patch.object(staging.time, "sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)), \
                 contextlib.redirect_stdout(output):
                transaction.return_value.__enter__.return_value = SimpleNamespace(interface="en0")
                try:
                    result = staging.main()
                except RuntimeError as error:
                    result = str(error)
                transaction.return_value.__exit__.assert_called_once()
        return result, output.getvalue()

    def test_diagnostic_waits_for_stability_then_restores(self):
        host = staging.Node("000001", "1", True, True)
        peer = staging.Node("000002", "1", False, True)
        result, output = self.run_staging_simulation(
            [[host, peer]] * 8,
            hosts=[["MobileNet-OTA-000001", "MobileNet-OTA-000002"], ["MobileNet-OTA-000001"]])
        self.assertEqual(result, 0)
        self.assertIn("Multiple hosts detected", output)
        self.assertIn("Network: stable", output)

    def test_diagnostic_times_out_when_a_follower_never_checks_in(self):
        host = staging.Node("000001", "1", True, True)
        peer = staging.Node("000002", "1", False, False)
        result, output = self.run_staging_simulation([[host, peer]] * 60)
        self.assertIn("Timed out", result)
        self.assertIn("Still waiting for Wi-Fi check-ins", output)

    def test_snapshot_rejects_invalid_addresses(self):
        class Opener:
            def open(self, *_args, **_kwargs):
                return io.BytesIO(b'{"version":1,"nodes":[{"chip_id":1,"session":2,"host":true,"ready":true,"ip":"not-an-ip"}]}')
        with patch.object(staging.urllib.request, "build_opener", return_value=Opener()):
            with self.assertRaises(RuntimeError):
                staging.read_snapshot()

    def test_snapshot_rejects_wrong_wire_types(self):
        class Opener:
            def open(self, *_args, **_kwargs):
                return io.BytesIO(b'{"version":1,"nodes":[{"chip_id":true,"session":2,"host":true,"ready":true}]}')
        with patch.object(staging.urllib.request, "build_opener", return_value=Opener()):
            with self.assertRaises(RuntimeError):
                staging.read_snapshot()

    def test_waiting_diagnostics_explain_connection_and_check_ins(self):
        node = staging.Node("ABCDEF", "1", False, False, (3, True, 4, 2))
        text = staging.describe_waiting(node)
        self.assertIn("Wi-Fi: connected", text)
        self.assertIn("4 sent, 2 failed", text)

    def test_wait_retries_transient_network_unreachable(self):
        node = staging.Node("000001", "2", True, True)
        with patch.object(staging, "read_snapshot", side_effect=[urllib.error.URLError("unreachable"), [node]]) as read, \
             patch.object(staging.time, "sleep"):
            self.assertEqual(staging.wait_for_snapshot("en0", timeout=30), [node])
        self.assertEqual(read.call_count, 2)

    def test_discovery_filters_deduplicates_and_keeps_competing_hosts(self):
        response = {"status": "ok", "networks": [
            {"ssid": "MobileNet-OTA-123abc"}, {"ssid": "MobileNet-OTA-123abc"},
            {"ssid": "MobileNet-OTA-654321"}, {"ssid": "unrelated"}, {}, None]}
        with patch.object(staging, "scan_networks", return_value=response):
            self.assertEqual(staging.detect_hosts(), ["MobileNet-OTA-123abc", "MobileNet-OTA-654321"])

    def test_snapshot_accepts_only_valid_typed_nodes(self):
        class Response(io.BytesIO):
            pass
        class Opener:
            def open(self, *_args, **_kwargs):
                return Response(b'{"version":1,"nodes":[{"chip_id":1,"session":2,"host":true,"ready":true,"host_udp_ready":true,"udp_received":5,"http_received":2,"ap_stations":3}]}')
        with patch.object(staging.urllib.request, "build_opener", return_value=Opener()):
            nodes = staging.read_snapshot()
        self.assertEqual((nodes[0].chip_id, nodes[0].session, nodes[0].host), ("000001", "2", True))
        self.assertEqual(nodes[0].host_diagnostics, (True, 5, 2, 3))
