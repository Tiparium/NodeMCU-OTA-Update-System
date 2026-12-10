"""Terminal presentation checks without devices or network changes."""
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ota_display import LiveDisplay, UploadOutput, paint, upload_order
from ota_session import Node, UpdatePass


class Terminal(io.StringIO):
    def isatty(self):
        return True


class DisplayTests(unittest.TestCase):
    def test_live_status_replaces_previous_block(self):
        output = Terminal()
        with patch.dict(os.environ, {"TERM": "xterm"}, clear=True):
            view = LiveDisplay(output)
            view.show(["A ready", "Waiting"])
            view.show(["A ready", "Stable"])
            view.finish()
        self.assertIn("\x1b[1A", output.getvalue())
        self.assertIn("\x1b[2K", output.getvalue())
        self.assertTrue(output.getvalue().endswith("Stable\n"))

    def test_plain_output_suppresses_repeated_waiting(self):
        output = io.StringIO()
        view = LiveDisplay(output)
        view.show(["Waiting for a host..."])
        view.show(["Waiting for a host..."])
        self.assertEqual(output.getvalue(), "Waiting for a host...\n")
        self.assertNotIn("\x1b", output.getvalue())

    def test_role_colors_and_no_color_fallback(self):
        output = Terminal()
        with patch.dict(os.environ, {"TERM": "xterm"}, clear=True):
            self.assertIn("38;2;255;170;80", paint("host", True, output))
            self.assertIn("38;2;112;200;255", paint("follower", False, output))
        with patch.dict(os.environ, {"TERM": "xterm", "NO_COLOR": "1"}, clear=True):
            self.assertEqual(paint("host", True, output), "host")

    def test_display_order_matches_update_order_for_each_host(self):
        for host_name in ("A", "B", "C"):
            nodes = tuple(Node(name, "1", name == host_name, True) for name in ("C", "A", "B"))
            update = UpdatePass(nodes)
            actual = []
            while (node := update.next_node()) is not None:
                actual.append(node)
                update.start(node)
                update.finish(uploaded=True)
            self.assertEqual(upload_order(nodes), actual)

    def test_uploader_extra_newline_is_removed_without_losing_progress(self):
        output = io.StringIO()
        source = io.BytesIO(b"Authenticating...OK\n\rUploading: 50%\rUploading: 100% Done...\r\n\n")
        forwarder = UploadOutput(source, False, output)
        forwarder.start()
        forwarder.join()
        self.assertEqual(output.getvalue(), "Authenticating...OK\n\rUploading: 50%\rUploading: 100% Done...\r\n")


if __name__ == "__main__":
    unittest.main()
