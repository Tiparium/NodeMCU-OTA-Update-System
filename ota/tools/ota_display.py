"""Terminal-only presentation for node-hosted OTA."""
from __future__ import annotations

import codecs
import os
import sys
import threading

DEFAULT_COLOR_HEX = "#FF5000"
ORANGE = "\x1b[38;2;255;170;80m"
BLUE = "\x1b[38;2;112;200;255m"
RESET = "\x1b[0m"


def upload_order(nodes):
    """Keep followers in their existing order, followed by the host."""
    return sorted(nodes, key=lambda node: node.host)


def supports_color(stream):
    return stream.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"


def paint(text, host, stream=None):
    stream = stream or sys.stdout
    return f"{ORANGE if host else BLUE}{text}{RESET}" if supports_color(stream) else text


class LiveDisplay:
    """Replace the current status block on terminals; deduplicate plain output."""
    def __init__(self, stream=None):
        self.stream = stream or sys.stdout
        self.interactive = self.stream.isatty() and os.environ.get("TERM") != "dumb"
        self.lines = 0
        self.last = None

    def show(self, lines):
        current = tuple(lines)
        if current == self.last:
            return
        if self.interactive:
            self._erase()
            self.stream.write("\n".join(lines))
            self.lines = len(lines)
        else:
            self.stream.write("\n".join(lines) + "\n")
        self.stream.flush()
        self.last = current

    def input_received(self):
        # The terminal echoes Enter and advances the cursor one line.
        if self.interactive and self.lines:
            self.lines += 1

    def _erase(self):
        for i in range(self.lines):
            if i:
                self.stream.write("\x1b[1A")
            self.stream.write("\r\x1b[2K")
        self.lines = 0

    def finish(self):
        if self.interactive and self.lines:
            self.stream.write("\n")
            self.stream.flush()
        self.lines = 0
        self.last = None


class UploadOutput:
    """Drain uploader output while preserving live carriage-return progress."""
    def __init__(self, source, host, stream=None):
        self.source = source
        self.stream = stream or sys.stdout
        self.host = host
        self.thread = threading.Thread(target=self._forward, daemon=True)

    def start(self):
        self.thread.start()

    def join(self):
        self.thread.join()

    def _forward(self):
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        previous_newline = False
        try:
            while True:
                data = self.source.read(1024)
                if not data:
                    break
                chunk = decoder.decode(data)
                filtered = []
                for char in chunk:
                    if char == "\n" and previous_newline:
                        continue
                    filtered.append(char)
                    previous_newline = char == "\n" or (char == "\r" and previous_newline)
                if filtered:
                    self.stream.write(paint("".join(filtered), self.host, self.stream))
                    self.stream.flush()
            remainder = decoder.decode(b"", final=True)
            if remainder:
                self.stream.write(paint(remainder, self.host, self.stream))
            if not previous_newline:
                self.stream.write("\n")
            self.stream.flush()
        finally:
            self.source.close()
