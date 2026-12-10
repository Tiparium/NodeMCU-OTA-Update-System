#!/usr/bin/env python3
"""Build and invoke the native macOS Wi-Fi helper via a versioned JSON response."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "SSIDHelper.swift"
PLIST = ROOT / "Info.plist"
APP = ROOT / "build" / "MobileNet Wi-Fi Helper.app"
EXECUTABLE = APP / "Contents" / "MacOS" / "MobileNetWiFiHelper"


def build_helper() -> None:
    if sys.platform != "darwin":
        raise RuntimeError("The Wi-Fi helper requires macOS.")
    if EXECUTABLE.exists() and all(
        EXECUTABLE.stat().st_mtime_ns >= path.stat().st_mtime_ns for path in (SOURCE, PLIST)
    ) and (APP / "Contents" / "Info.plist").exists():
        return
    EXECUTABLE.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PLIST, APP / "Contents" / "Info.plist")
    print("Building the native Wi-Fi helper...", file=sys.stderr, flush=True)
    subprocess.run(["/usr/bin/swiftc", "-parse-as-library", str(SOURCE), "-o", str(EXECUTABLE)], check=True)
    # Ad-hoc signing provides an app bundle identity without a developer account.
    # Whether macOS retains Location permission across rebuilds still needs testing.
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(APP)], check=True)


def request(operation: str, *arguments: str) -> dict:
    if operation not in {"current-ssid", "scan-networks", "join-saved", "leave-network"}:
        raise ValueError("Unsupported Wi-Fi helper operation.")
    if len(arguments) != (2 if operation in {"join-saved", "leave-network"} else 0):
        raise ValueError("Incorrect Wi-Fi helper arguments.")
    build_helper()
    with tempfile.TemporaryDirectory(prefix="mobilenet-wifi-") as directory:
        response = Path(directory) / "response.json"
        # Joining is a side effect; never relaunch it after an ambiguous failure.
        attempts = 1 if operation in {"join-saved", "leave-network"} else 3
        for attempt in range(attempts):
            try:
                launch = subprocess.run(
                    ["/usr/bin/open", "-n", "-W", str(APP), "--args", operation, "--response", str(response), *arguments],
                    capture_output=True, text=True, timeout=None if operation == "join-saved" else 50, check=False,
                )
            except subprocess.TimeoutExpired as error:
                raise RuntimeError("The helper did not finish in time.") from error
            if launch.returncode == 0:
                break
            if attempt < attempts - 1:
                time.sleep(0.5)
        if launch.returncode != 0:
            raise RuntimeError("macOS could not launch the Wi-Fi helper.")
        if not response.is_file():
            raise RuntimeError("The helper exited without a response; check Location Services permission.")
        try:
            result = json.loads(response.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise RuntimeError("The Wi-Fi helper returned an unreadable response.") from error
        if not isinstance(result, dict) or result.get("version") != 1 or result.get("operation") != operation:
            raise RuntimeError("The Wi-Fi helper returned an unsupported response.")
        return result


def current_ssid() -> dict:
    return request("current-ssid")


def scan_networks() -> dict:
    return request("scan-networks")


def join_saved(ssid: str, interface: str) -> dict:
    return request("join-saved", ssid, interface)


def leave_network(ssid: str, interface: str) -> dict:
    return request("leave-network", ssid, interface)


def main() -> int:
    parser = argparse.ArgumentParser(description="Test native macOS Wi-Fi network-name detection.")
    parser.add_argument("--build-only", action="store_true", help="Build the helper without launching it.")
    args = parser.parse_args()
    try:
        if args.build_only:
            build_helper()
            print(f"Helper built: {APP}")
            return 0
        result = current_ssid()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        print(f"Wi-Fi helper failed: {error}", file=sys.stderr)
        return 1
    if result.get("status") == "disconnected" and result.get("interface"):
        print(f"Wi-Fi interface: {result['interface']}")
        print("Current network: disconnected")
        return 0
    if result.get("status") != "ok" or not isinstance(result.get("ssid"), str) or not result["ssid"]:
        print(f"Wi-Fi helper: {result.get('status', 'invalid_response')}: "
              f"{result.get('message', 'No network name was returned.')}", file=sys.stderr)
        return 1
    print(f"Wi-Fi interface: {result.get('interface') or 'unknown'}")
    print(f"Current network: {result['ssid']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
