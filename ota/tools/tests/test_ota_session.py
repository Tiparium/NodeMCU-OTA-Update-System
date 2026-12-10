"""Exercise staging and locked-membership behavior without hardware."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ota_session import Node, Staging, UpdatePass


class StagingTests(unittest.TestCase):
    def test_staging_rejects_empty_unready_or_unconnected_sets(self):
        staging = Staging(1)
        staging.observe([], 0, mac_connected=True)
        self.assertFalse(staging.can_lock(10))
        staging.observe([Node("A", "1", True, False)], 11, mac_connected=True)
        self.assertFalse(staging.can_lock(20))
        staging.observe([Node("A", "1", True, True)], 21, mac_connected=False)
        self.assertFalse(staging.can_lock(30))
        with self.assertRaises(RuntimeError):
            staging.lock(30)
        self.assertIsNone(staging.locked)

    def test_duplicate_hardware_or_sessions_are_rejected(self):
        staging = Staging()
        for nodes in ([Node("A", "1", True, True)] * 2,
                      [Node("A", "1", True, True), Node("A", "2", False, True)]):
            with self.subTest(nodes=nodes), self.assertRaises(ValueError):
                staging.observe(nodes, 0, mac_connected=True)

    def test_host_reboot_during_pass_aborts_and_upload_is_unknown(self):
        host = Node("A", "1", True, True)
        follower = Node("B", "1", False, True)
        update = UpdatePass((host, follower))
        update.start(follower)
        update.observe([Node("A", "2", True, True), follower])
        self.assertTrue(update.aborted)
        self.assertEqual(update.results["B"], "unknown")

    def test_dropped_node_stays_ineligible_if_it_reappears(self):
        host = Node("A", "1", True, True)
        follower = Node("B", "1", False, True)
        update = UpdatePass((host, follower))
        update.observe([host])
        update.observe([host, follower])
        self.assertEqual(update.results["B"], "ineligible")
        self.assertEqual(update.next_node(), host)

    def test_cancelled_upload_cannot_be_resumed_as_success(self):
        host = Node("A", "1", True, True)
        follower = Node("B", "1", False, True)
        update = UpdatePass((host, follower))
        update.start(follower)
        update.abort()
        self.assertEqual(update.results["B"], "unknown")
        self.assertEqual(update.results["A"], "not attempted")
        self.assertIsNone(update.next_node())
        with self.assertRaises(RuntimeError):
            update.finish(uploaded=True)
    def test_changing_diagnostic_counters_does_not_restart_stability(self):
        staging = Staging(2)
        staging.observe([Node("A", "1", True, True, (3, True, 1, 0))], 0, mac_connected=True)
        staging.observe([Node("A", "1", True, True, (3, True, 2, 0))], 1, mac_connected=True)
        self.assertTrue(staging.can_lock(2))

    def test_completed_node_reboot_does_not_make_it_ineligible(self):
        host = Node("A", "1", True, True)
        follower = Node("B", "1", False, True)
        update = UpdatePass((host, follower))
        update.start(follower)
        update.finish(uploaded=True)
        update.observe([host])
        self.assertEqual(update.results["B"], "uploaded")
        self.assertEqual(update.next_node(), host)

    def test_host_loss_aborts_active_upload_and_disqualifies_remaining_nodes(self):
        host = Node("A", "1", True, True)
        follower = Node("B", "1", False, True)
        update = UpdatePass((host, follower))
        update.start(follower)
        update.observe([follower])
        self.assertTrue(update.aborted)
        self.assertEqual(update.results["B"], "unknown")
        self.assertIsNone(update.next_node())

    def test_host_loss_preserves_finished_result_and_marks_untouched_nodes(self):
        host = Node("A", "1", True, True)
        first = Node("B", "1", False, True)
        second = Node("C", "1", False, True)
        third = Node("D", "1", False, True)
        update = UpdatePass((host, first, second, third))
        update.start(first)
        update.finish(uploaded=True)
        update.start(second)
        update.observe([second, third])
        self.assertTrue(update.aborted)
        self.assertEqual(update.results, {"A": "not attempted", "B": "uploaded",
                                          "C": "unknown", "D": "not attempted"})

    def test_host_goes_last_and_loss_during_host_upload_is_not_claimed_success(self):
        host = Node("A", "1", True, True)
        follower = Node("B", "1", False, True)
        update = UpdatePass((host, follower))
        with self.assertRaises(RuntimeError):
            update.start(host)
        update.start(follower)
        update.finish(uploaded=True)
        update.start(host)
        update.observe([])
        self.assertFalse(update.aborted)
        update.finish(uploaded=False)
        self.assertEqual(update.results["A"], "unknown")

    def test_stability_and_competing_hosts_block_lock(self):
        staging = Staging(3)
        host = Node("A", "1", True, True)
        second_host = Node("B", "1", True, True)
        staging.observe([host, second_host], 0, mac_connected=True)
        self.assertFalse(staging.can_lock(5))
        follower = Node("B", "1", False, True)
        staging.observe([host, follower], 5, mac_connected=True)
        self.assertFalse(staging.can_lock(7))
        self.assertTrue(staging.can_lock(8))

    def test_late_arrivals_and_reappearing_nodes_do_not_join_locked_pass(self):
        staging = Staging(1)
        a = Node("A", "1", True, True)
        b = Node("B", "1", False, True)
        staging.observe([a, b], 0, mac_connected=True)
        staging.lock(1)
        staging.observe([a, Node("C", "1", False, True)], 2, mac_connected=True)
        staging.observe([a, b], 3, mac_connected=True)
        self.assertIn(("B", "1"), staging.ineligible)
        self.assertEqual([node.chip_id for node in staging.locked], ["A", "B"])

    def test_mac_disconnect_resets_stability(self):
        staging = Staging(2)
        a = Node("A", "1", True, True)
        staging.observe([a], 0, mac_connected=True)
        staging.observe([a], 3, mac_connected=False)
        staging.observe([a], 4, mac_connected=True)
        self.assertFalse(staging.can_lock(5))
        self.assertTrue(staging.can_lock(6))


if __name__ == "__main__":
    unittest.main()
