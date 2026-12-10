#!/usr/bin/env python3
"""Safely test a macOS Wi-Fi round trip without changing firmware."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import getpass
import itertools
import readline
import re
import signal
import subprocess
import sys
import threading
import time

from macos.wifi.client import current_ssid, leave_network, scan_networks


@contextmanager
def scan_progress():
    """Show activity without guessing how long the macOS scan will take."""
    if not sys.stdout.isatty():
        print("Scanning for nearby networks...", flush=True)
        yield
        return

    stop = threading.Event()
    stream = sys.stdout

    def animate():
        for position in itertools.cycle(range(12)):
            bar = " " * position + "=" + " " * (11 - position)
            print(f"\rScanning for nearby networks [{bar}]", end="", file=stream, flush=True)
            if stop.wait(0.1):
                break

    worker = threading.Thread(target=animate, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join()
        print("\r\033[2K", end="", file=stream, flush=True)


@contextmanager
def rejoin_progress(duration: float):
    """Display elapsed wait time without claiming the connection has progressed."""
    if not sys.stdout.isatty():
        print(f"Waiting up to {duration:g} seconds for automatic rejoin...", flush=True)
        yield
        return

    stop = threading.Event()
    stream = sys.stdout
    started = time.monotonic()

    def animate():
        while True:
            elapsed = min(time.monotonic() - started, duration)
            filled = int(20 * elapsed / duration)
            bar = "=" * filled + " " * (20 - filled)
            print(f"\rWaiting for automatic rejoin [{bar}] {elapsed:4.1f}/{duration:g}s",
                  end="", file=stream, flush=True)
            if stop.wait(0.1):
                break

    worker = threading.Thread(target=animate, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join()
        print("\r\033[2K", end="", file=stream, flush=True)


def strongest_networks(networks: list) -> list[tuple[str, int | None]]:
    """Sort distinct visible names using the strongest access point for each."""
    strongest: dict[str, int | None] = {}
    for network in networks:
        if not isinstance(network, dict):
            continue
        name, rssi = network.get("ssid"), network.get("rssi")
        if not isinstance(name, str) or not name:
            continue
        if type(rssi) is not int or rssi >= 0:
            rssi = None
        if name not in strongest or (rssi is not None and
                                     (strongest[name] is None or rssi > strongest[name])):
            strongest[name] = rssi
    return sorted(strongest.items(), key=lambda item: (
        item[1] is None, -(item[1] or 0), item[0].casefold(), item[0]
    ))


def show_nearby_networks(original: str) -> list[tuple[str, int | None]]:
    try:
        with scan_progress():
            result = scan_networks()
        networks = result.get("networks")
        if result.get("status") != "ok" or not isinstance(networks, list):
            raise RuntimeError("scan unavailable")
        nearby = strongest_networks(networks)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        print("Could not scan nearby networks; enter the network name manually.")
        return []
    if not nearby:
        print("No visible networks found; enter the network name manually.")
        return []
    print("Nearby networks (strongest first):")
    for index, (name, rssi) in enumerate(nearby[:10], 1):
        safe_name = "".join(char if char.isprintable() else "?" for char in name)
        strength = f"{rssi} dBm" if rssi is not None else "signal unavailable"
        print(f"  [{index}] {safe_name} ({strength})" + (" [current]" if name == original else ""))
    return nearby


def prompt_for_network(nearby: list[tuple[str, int | None]]) -> str:
    # Match the entire line, including spaces in network names.
    names = [name for name, _ in nearby if name.isprintable()]
    previous_completer = readline.get_completer()
    previous_delimiters = readline.get_completer_delims()

    def complete(text: str, state: int) -> str | None:
        matches = [name for name in names if name.startswith(text)]
        return matches[state] if state < len(matches) else None

    try:
        readline.set_completer_delims("")
        readline.set_completer(complete)
        readline.parse_and_bind("bind ^I rl_complete" if "libedit" in (readline.__doc__ or "")
                                else "tab: complete")
        value = input("Test network (number or name; Tab to complete): ").strip()
    finally:
        readline.set_completer(previous_completer)
        readline.set_completer_delims(previous_delimiters)
    if value.isascii() and value.isdecimal() and 1 <= int(value) <= min(10, len(nearby)):
        return nearby[int(value) - 1][0]
    return value

def networksetup(*args: str, timeout: float = 20) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["/usr/sbin/networksetup", *args], capture_output=True, text=True,
        timeout=timeout, check=False,
    )


def wifi_connection() -> tuple[str, str | None]:
    """Read both values from the same authorized CoreWLAN snapshot."""
    result = current_ssid()
    status = result.get("status")
    if status == "ssid_unavailable":
        return "", None
    if status != "ok":
        raise RuntimeError(result.get("message") or f"Wi-Fi helper returned {status!r}.")
    device, ssid = result.get("interface"), result.get("ssid")
    if not isinstance(device, str) or not device or not isinstance(ssid, str) or not ssid:
        raise RuntimeError("The Wi-Fi helper did not return an interface and network name.")
    return device, ssid


def current_network(device: str) -> str | None:
    observed_device, ssid = wifi_connection()
    if ssid is not None and observed_device != device:
        raise RuntimeError("The helper reported a different Wi-Fi interface; refusing to verify it.")
    return ssid


def wait_for_network(device: str, expected: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            if current_network(device) == expected:
                return True
            last_error = None
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            last_error = error
        time.sleep(0.5)
    if last_error is not None:
        raise RuntimeError(f"Could not verify the current network: {last_error}") from last_error
    return False


def join(device: str, name: str, password: str = "", *, diagnostics: bool = False) -> int:
    arguments = ["-setairportnetwork", device, name]
    if password:
        arguments.append(password)
    try:
        result = networksetup(*arguments)
        if diagnostics and not password:
            print(f"Password-free reconnect command exit status: {result.returncode}")
            # Only report recognized messages and numeric error codes; never echo
            # arbitrary system output, which may contain private information.
            output = (result.stdout or "") + "\n" + (result.stderr or "")
            if output.strip():
                lowered = output.lower()
                if "failed to join" in lowered:
                    print("macOS reports: failed to join the network.")
                elif "could not find" in lowered or "not found" in lowered:
                    print("macOS reports: network not found.")
                elif "password" in lowered or "authentication" in lowered:
                    print("macOS reports a password or authentication problem.")
                else:
                    print("macOS returned additional output (withheld to protect private information).")
                codes = re.findall(r"\b(?:error|code)\s*[:=]?\s*(-\d+|\d+)\b", output, re.IGNORECASE)
                if codes:
                    print("macOS error code(s): " + ", ".join(dict.fromkeys(codes)))
            else:
                print("macOS returned no diagnostic message.")
        return result.returncode
    except subprocess.TimeoutExpired:
        if diagnostics and not password:
            print("Password-free reconnect command timed out.")
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", help="Test network name; prompted for if omitted.")
    parser.add_argument("--timeout", type=float, default=20,
                        help="Seconds allowed for each connection, default 20.")
    parser.add_argument("--check", action="store_true",
                        help="Only check whether the current network can be identified.")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be greater than zero")
    try:
        device, original = wifi_connection()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Cannot inspect Wi-Fi: {error}", file=sys.stderr)
        return 1
    if device:
        print(f"Wi-Fi adapter: {device}")
    if not original:
        print("Cannot reliably identify the current Wi-Fi network. No switch was attempted. "
              "Check macOS Wi-Fi/location permissions and run this from your own terminal.",
              file=sys.stderr)
        return 1
    print(f"Current network: {original}")
    if args.check:
        print("Read-only check complete; no network settings changed.")
        return 0

    try:
        if args.target is None:
            nearby = show_nearby_networks(original)
            target = prompt_for_network(nearby)
        else:
            target = args.target
        if not target or target == original:
            print("Choose a nonempty test network different from the current network.", file=sys.stderr)
            return 1
        print("If needed, the password is passed briefly to macOS's network tool and may be "
              "visible to other local processes. Leave blank for an open or saved network.")
        password = getpass.getpass("Test network password (optional): ")
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled before switching.")
        return 130

    print(f"Switching from {original!r} to {target!r}; the original network will be restored.")
    switched = False
    restored = False
    interrupted = False
    try:
        result = join(device, target, password)
        password = ""
        switched = result == 0 and wait_for_network(device, target, args.timeout)
        print("Target network: " + ("verified" if switched else "not verified"))
    except KeyboardInterrupt:
        interrupted = True
        print("\nInterrupted; restoring the original network.")
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Switch failed: {error}", file=sys.stderr)
    finally:
        # A second Ctrl+C must not interrupt the restore attempt.
        previous_handler = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            print(f"Leaving the test network and waiting for macOS to rejoin {original!r}...")
            try:
                restored = current_network(device) == original
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                print(f"Could not check the current network: {error}; attempting restoration anyway.",
                      file=sys.stderr)
            if not restored:
                try:
                    native_result = leave_network(target, device)
                    status = native_result.get("status", "unknown")
                    print(f"Leaving test network: {status}")
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    print(f"Could not leave the test network: {error}", file=sys.stderr)
                try:
                    with rejoin_progress(args.timeout):
                        restored = wait_for_network(device, original, args.timeout)
                    print("Reconnect verification: " +
                          ("original network detected" if restored else
                           "original network not detected before timeout"))
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    print(f"Could not verify restoration: {error}", file=sys.stderr)
                if not restored and sys.stdin.isatty():
                    signal.signal(signal.SIGINT, previous_handler)
                    try:
                        print("If automatic rejoin did not work, you can retry with a password. "
                              "It may be briefly visible to other local processes.")
                        restore_password = getpass.getpass(
                            "Original network password (Enter to skip): ")
                        if restore_password:
                            signal.signal(signal.SIGINT, signal.SIG_IGN)
                            join(device, original, restore_password)
                            restore_password = ""
                            restored = wait_for_network(device, original, args.timeout)
                    except (KeyboardInterrupt, EOFError):
                        print("\nPassword retry skipped.")
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            print(f"Restore failed: {error}", file=sys.stderr)
        finally:
            signal.signal(signal.SIGINT, previous_handler)

    print("Original network: " + ("verified" if restored else "NOT VERIFIED"))
    if not restored:
        print(f"Check the connection to {original!r} in macOS Wi-Fi settings; reconnect there "
              "if necessary. It may require credentials or a sign-in page.", file=sys.stderr)
    if interrupted:
        return 130
    return 0 if switched and restored else 1


if __name__ == "__main__":
    raise SystemExit(main())
