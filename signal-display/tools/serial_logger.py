#!/usr/bin/env python3
"""Capture focused ESP8266 validation logs from one serial port."""

from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import re
import sys
import time
from datetime import datetime


def _load_pyserial():
    try:
        import serial
        from serial.tools import list_ports

        return serial, list_ports
    except ModuleNotFoundError:
        platformio_python = Path.home() / ".platformio" / "penv" / "bin" / "python"
        current_python = Path(sys.executable).resolve()
        if platformio_python.exists() and platformio_python.resolve() != current_python:
            os.execv(
                str(platformio_python),
                [str(platformio_python), str(Path(__file__).resolve()), *sys.argv[1:]],
            )
        raise SystemExit(
            "PySerial is unavailable. Install PlatformIO Core or run this script with "
            "PlatformIO's Python environment."
        )


IMPORTANT_PREFIXES = (
    "Mobile Networks Sensor Node",
    "Node ID:",
    "Project:",
    "MAC:",
    "Channel:",
    "Radio ready:",
    "Signal host",
    "Signal client",
    "OTA maintenance:",
    "OTA Wi-Fi:",
    "OTA ready:",
    "OTA update:",
    "Factory erase",
    "FACTORY ERASE:",
    "Recovery requires",
    "ERROR:",
    "NODE ",
    "[HEALTH]",
    "[CAL]",
    "[OTA-STAGE]",
    "ELECTION ",
    "Exception",
    "Fatal exception",
    "rst cause:",
)
NODE_ID_PATTERN = re.compile(r"^Node ID:\s*([0-9A-Fa-f]+)\s*$")
NODE_SUMMARY_ID_PATTERN = re.compile(r"^NODE\s+([0-9A-Fa-f]+)\s+\|")


def should_keep(line: str) -> bool:
    """Return true for information useful to the current radio validation."""
    stripped = line.strip()
    if not stripped:
        return False
    if stripped.startswith(IMPORTANT_PREFIXES):
        return True
    # Peer records are the only firmware lines beginning with a dash and space.
    return line.lstrip().startswith("- ")


def likely_serial_ports(list_ports_module) -> list:
    ports = []
    for port in list_ports_module.comports():
        device = port.device
        if not device.startswith("/dev/cu."):
            continue
        lowered = f"{device} {port.description or ''}".lower()
        if "bluetooth-incoming-port" in lowered or "debug-console" in lowered:
            continue
        usb_markers = ("usbserial", "usbmodem", "wchusb", "slab_usbtouart", "usb uart")
        if port.vid is None and not any(marker in lowered for marker in usb_markers):
            continue
        ports.append(port)
    return sorted(ports, key=lambda item: item.device)


def node_id_from_line(line: str) -> str | None:
    stripped = line.strip()
    match = NODE_ID_PATTERN.match(stripped) or NODE_SUMMARY_ID_PATTERN.match(stripped)
    return match.group(1).upper() if match else None


def probe_node_id(serial_module, port: str, baud: int, timeout_seconds: float = 4.0) -> str | None:
    deadline = time.monotonic() + timeout_seconds
    with serial_module.Serial(port, baud, timeout=0.25) as connection:
        while time.monotonic() < deadline:
            raw = connection.readline()
            if not raw:
                continue
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            node_id = node_id_from_line(line)
            if node_id:
                return node_id
    return None


def choose_port(
    requested: str | None,
    list_ports_module,
    serial_module,
    baud: int,
    expected_chip_id: str | None,
) -> str:
    if requested:
        if not expected_chip_id:
            return requested
        expected = expected_chip_id.upper()
        print(f"Verifying requested serial device {requested} for chip {expected}...")
        try:
            observed = probe_node_id(serial_module, requested, baud)
        except serial_module.SerialException as error:
            raise SystemExit(
                f"Could not inspect {requested}: {error}. Close any open serial "
                "monitor and retry."
            ) from error
        if observed != expected:
            raise SystemExit(
                f"Requested serial device {requested} reported "
                f"{observed or 'no node identity'}, not expected chip ID {expected}."
            )
        print(f"Verified {requested} for chip {expected}.")
        return requested

    ports = likely_serial_ports(list_ports_module)
    if not ports:
        raise SystemExit(
            "No USB serial device found. Connect one NodeMCU with a known data cable "
            "and run the logger again."
        )

    if expected_chip_id:
        expected = expected_chip_id.upper()
        print(f"Identifying {len(ports)} connected serial devices for chip {expected}...")
        matches = []
        for port in ports:
            try:
                observed = probe_node_id(serial_module, port.device, baud)
            except serial_module.SerialException as error:
                raise SystemExit(
                    f"Could not inspect {port.device}: {error}. Close any open serial "
                    "monitor and retry."
                ) from error
            print(f"  {port.device}: {observed or 'identity not detected'}")
            if observed == expected:
                matches.append(port.device)

        if len(matches) == 1:
            print(f"Selected {matches[0]} for chip {expected}.")
            return matches[0]
        if not matches:
            raise SystemExit(
                f"No connected serial device reported expected chip ID {expected}."
            )
        raise SystemExit(
            f"Multiple serial devices reported chip ID {expected}: {', '.join(matches)}"
        )

    if len(ports) == 1:
        return ports[0].device

    choices = "\n".join(
        f"  {port.device}  {port.description or ''}".rstrip() for port in ports
    )
    raise SystemExit(
        "More than one serial device is available and no node identity was supplied. "
        "Choose one with --port:\n" + choices
    )


def safe_port_name(port: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(port).name)


def safe_label(label: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", label).strip("-.")
    return cleaned or "serial"


def format_duration(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    minutes, seconds = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


class ProgressDisplay:
    """Show timed-test progress without adding it to the evidence log."""

    def __init__(self, duration: float, started_monotonic: float):
        self.duration = duration
        self.started_monotonic = started_monotonic
        self.enabled = duration > 0 and sys.stderr.isatty()
        self.last_rendered = 0.0

    def clear(self) -> None:
        if self.enabled:
            sys.stderr.write("\r\033[2K")
            sys.stderr.flush()

    def render(self, force: bool = False) -> None:
        if not self.enabled:
            return
        now = time.monotonic()
        if not force and now - self.last_rendered < 0.25:
            return
        elapsed = min(now - self.started_monotonic, self.duration)
        fraction = elapsed / self.duration
        filled = min(30, int(fraction * 30))
        bar = "#" * filled + "-" * (30 - filled)
        remaining = max(0.0, self.duration - elapsed)
        status = (
            f"[{bar}] {fraction:6.1%}  "
            f"{format_duration(elapsed)} / {format_duration(self.duration)}  "
            f"remaining {format_duration(remaining)}"
        )
        sys.stderr.write(f"\r\033[2K{status}")
        sys.stderr.flush()
        self.last_rendered = now

    def finish(self) -> None:
        if self.enabled:
            self.render(force=True)
            sys.stderr.write("\n")
            sys.stderr.flush()


def write_record(handle, message: str, progress: ProgressDisplay | None = None) -> None:
    timestamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
    record = f"{timestamp} {message}"
    if progress:
        progress.clear()
    print(record, flush=True)
    handle.write(record + "\n")
    handle.flush()
    if progress:
        progress.render(force=True)


def run_self_test() -> int:
    retained = [
        " Mobile Networks Sensor Node v0.4",
        "Node ID: 123456",
        "Project: Mobile Networking",
        "MAC:     02:00:00:00:00:03",
        "Channel: 1",
        "Radio ready: ESP-NOW transmit + filtered RSSI receive.",
        "Factory erase gesture: tap 2 of 3.",
        "FACTORY ERASE: removing saved Wi-Fi state and project firmware.",
        "NODE 123456 | Firmware v0.3.0 | Radio TX",
        "- ABCDEF (02:00:00:00:00:02), RSSI -42 dBm avg (-41 latest, 10 ms ago)",
        "[HEALTH] peers=2 rx=10 tx=8/0 txcb=8/0 dropped=0 switches=3",
        "[CAL] boot=12345678 seq=20 rssi=-50 gap=1 marker=2",
        "ERROR: Radio initialization failed.",
    ]
    discarded = ["", "==================================", "Peers:", "unrelated chatter"]
    failures = [line for line in retained if not should_keep(line)]
    failures.extend(line for line in discarded if should_keep(line))
    if node_id_from_line("Node ID: 123456") != "123456":
        failures.append("node ID parser")
    if node_id_from_line("NODE 123456 | Firmware v0.2.0") != "123456":
        failures.append("node summary ID parser")
    if format_duration(0) != "00:00" or format_duration(65) != "01:05":
        failures.append("short duration formatting")
    if format_duration(3661) != "1:01:01":
        failures.append("long duration formatting")

    class FakePort:
        def __init__(self, device: str):
            self.device = device
            self.description = "CP2102"
            self.vid = 1

    class FakeListPorts:
        @staticmethod
        def comports():
            return [FakePort("/dev/cu.usbserial-a"), FakePort("/dev/cu.usbserial-b")]

    class FakeConnection:
        def __init__(self, node_id: str):
            self.node_id = node_id

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def readline(self):
            if self.node_id is None:
                return b""
            node_id = self.node_id
            self.node_id = None
            return f"Node ID: {node_id}\n".encode()

    class FakeSerial:
        class SerialException(Exception):
            pass

        @staticmethod
        def Serial(port, _baud, timeout):
            del timeout
            identities = {
                "/dev/cu.usbserial-a": "123456",
                "/dev/cu.usbserial-b": "ABCDEF",
            }
            return FakeConnection(identities[port])

    with redirect_stdout(io.StringIO()):
        resolved = choose_port(None, FakeListPorts, FakeSerial, 115200, "ABCDEF")
    if resolved != "/dev/cu.usbserial-b":
        failures.append("multi-port node resolution")

    class FakeWrongDeviceOnly:
        @staticmethod
        def comports():
            return [FakePort("/dev/cu.usbserial-b")]

    try:
        with redirect_stdout(io.StringIO()):
            choose_port(None, FakeWrongDeviceOnly, FakeSerial, 115200, "123456")
        failures.append("missing-node rejection")
    except SystemExit as error:
        if "No connected serial device reported expected chip ID 123456" not in str(error):
            failures.append("missing-node error message")

    try:
        with redirect_stdout(io.StringIO()):
            choose_port(
                "/dev/cu.usbserial-b",
                FakeListPorts,
                FakeSerial,
                115200,
                "123456",
            )
        failures.append("manual-port identity rejection")
    except SystemExit as error:
        if "not expected chip ID 123456" not in str(error):
            failures.append("manual-port identity error message")
    if failures:
        print("Filter self-test failed:", failures, file=sys.stderr)
        return 1
    print("Filter self-test passed.")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Capture only startup identity, errors, peer/RSSI summaries, and health "
            "counters from one Mobile Networks ESP8266 node."
        )
    )
    parser.add_argument("--port", help="Serial device, such as /dev/cu.usbserial-110")
    parser.add_argument(
        "--expected-chip-id",
        help="Expected hardware chip ID; used to resolve and verify the serial port.",
    )
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument(
        "--duration",
        type=float,
        default=900,
        help="Capture duration in seconds; default: 900 (15 minutes). Use 0 until Ctrl-C.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "test" / "results",
    )
    parser.add_argument(
        "--label",
        default="serial",
        help="Test label included in the log filename and metadata.",
    )
    parser.add_argument(
        "--subject",
        default="unspecified",
        help="Hardware subject included in the log filename and metadata.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Retain all non-empty serial lines instead of the focused default.",
    )
    parser.add_argument("--list", action="store_true", help="List serial devices and exit.")
    parser.add_argument(
        "--identify",
        action="store_true",
        help="Print the connected node's six-digit chip ID and exit.",
    )
    parser.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.self_test:
        return run_self_test()

    serial, list_ports = _load_pyserial()
    if args.list:
        ports = likely_serial_ports(list_ports)
        if not ports:
            print("No USB serial devices found.")
            return 0
        for port in ports:
            print(f"{port.device}\t{port.description or ''}")
        return 0

    if args.identify:
        port = choose_port(args.port, list_ports, serial, args.baud, None)
        try:
            observed = probe_node_id(serial, port, args.baud, timeout_seconds=6.0)
        except serial.SerialException as error:
            raise SystemExit(f"Could not inspect {port}: {error}") from error
        if not observed:
            raise SystemExit(
                f"No node identity was received from {port}. Press RESET on the "
                "connected NodeMCU and retry registration."
            )
        print(observed)
        return 0

    port = choose_port(
        args.port,
        list_ports,
        serial,
        args.baud,
        args.expected_chip_id,
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    started = datetime.now().astimezone()
    label = safe_label(args.label)
    subject = safe_label(args.subject)
    filename = (
        f"{started.strftime('%Y%m%d-%H%M%S')}_{label}_{subject}_"
        f"{safe_port_name(port)}.log"
    )
    output_path = args.output_dir / filename
    kept = 0
    ignored = 0
    observed_chip_id = None
    started_monotonic = time.monotonic()
    progress = ProgressDisplay(args.duration, started_monotonic)

    print(f"Capturing {port} at {args.baud} baud")
    print(f"Focused log: {output_path}")
    print("Press Ctrl-C to stop early. Press the NodeMCU RESET button if startup lines do not appear.")

    with output_path.open("w", encoding="utf-8") as handle:
        handle.write("# Mobile Networks serial validation log\n")
        handle.write(f"# started={started.isoformat(timespec='seconds')}\n")
        handle.write(f"# port={port}\n")
        handle.write(f"# baud={args.baud}\n")
        handle.write(f"# test={label}\n")
        handle.write(f"# subject={subject}\n")
        handle.write(f"# filter={'all' if args.all else 'focused'}\n")
        handle.flush()

        try:
            with serial.Serial(port, args.baud, timeout=0.25) as connection:
                progress.render(force=True)
                while args.duration == 0 or time.monotonic() - started_monotonic < args.duration:
                    raw = connection.readline()
                    if not raw:
                        progress.render()
                        continue
                    line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    if not line.strip():
                        continue
                    line_chip_id = node_id_from_line(line)
                    if line_chip_id:
                        observed_chip_id = line_chip_id
                    if args.all or should_keep(line):
                        write_record(handle, line.strip(), progress)
                        kept += 1
                    else:
                        ignored += 1
                        progress.render()
        except KeyboardInterrupt:
            progress.clear()
            print("Capture stopped by user.")
        except serial.SerialException as error:
            progress.clear()
            handle.write(f"# serial_error={error}\n")
            print(f"Serial error: {error}", file=sys.stderr)
            return 1
        finally:
            progress.finish()
            elapsed = time.monotonic() - started_monotonic
            handle.write(f"# elapsed_seconds={elapsed:.1f}\n")
            handle.write(f"# retained_lines={kept}\n")
            handle.write(f"# ignored_lines={ignored}\n")

    if args.expected_chip_id:
        expected = args.expected_chip_id.upper()
        if observed_chip_id is None:
            print(
                f"Identity verification failed: expected chip {expected}, but no startup "
                "identity was captured. Reset the board after logging starts and retry.",
                file=sys.stderr,
            )
            return 2
        if observed_chip_id != expected:
            print(
                f"Identity verification failed: expected chip {expected}, observed "
                f"{observed_chip_id}.",
                file=sys.stderr,
            )
            return 2

    print(f"Saved {kept} relevant lines; ignored {ignored} other lines.")
    print(output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
