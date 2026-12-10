"""Network restoration for node-hosted OTA, separate from upload logic."""

from __future__ import annotations

import getpass
import signal
import subprocess
import sys
import time

from macos.wifi.client import current_ssid, leave_network
from wifi_switch_test import join


def observed_network(interface: str) -> str | None:
    response = current_ssid()
    if response.get("status") in {"ssid_unavailable", "disconnected"}:
        return None
    if response.get("status") != "ok" or response.get("interface") != interface:
        raise RuntimeError("Cannot verify the original Wi-Fi interface.")
    name = response.get("ssid")
    if not isinstance(name, str) or not name:
        raise RuntimeError("Cannot verify the current Wi-Fi network.")
    return name


class NetworkTransaction:
    """Capture the original network and verify restoration on every exit."""

    def __init__(self, update_network: str, password: str, *, timeout: float = 20):
        if not update_network or timeout <= 0:
            raise ValueError("An update network and positive timeout are required.")
        self.update_network = update_network
        self.password = password
        self.timeout = timeout
        self.original: str | None = None
        self.interface: str | None = None
        self.switch_attempted = False

    def __enter__(self):
        response = current_ssid()
        if response.get("status") not in {"ok", "disconnected"}:
            raise RuntimeError("Cannot identify the original Wi-Fi network; no switch attempted.")
        interface, original = response.get("interface"), response.get("ssid")
        if not isinstance(interface, str) or not interface:
            raise RuntimeError("Cannot identify the original Wi-Fi network; no switch attempted.")
        if response["status"] == "disconnected":
            original = None
        elif not isinstance(original, str) or not original:
            raise RuntimeError("Cannot identify the original Wi-Fi network; no switch attempted.")
        if original == self.update_network:
            raise RuntimeError("The Mac is already on the update network; original network is unknown.")
        self.interface, self.original = interface, original
        try:
            self.switch_attempted = True
            join(interface, self.update_network, self.password)
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                if observed_network(interface) == self.update_network:
                    return self
                time.sleep(0.5)
            raise RuntimeError("The update network could not be verified.")
        except BaseException:
            self._restore()
            raise

    def _restore(self):
        if self.switch_attempted:
            restore_original(self.interface, self.original, self.update_network,
                             wait_seconds=self.timeout)
            self.switch_attempted = False

    def __exit__(self, exc_type, exc, tb):
        self._restore()
        return False


def restore_original(interface: str, original: str | None, update_network: str,
                     *, wait_seconds: float = 20) -> None:
    """Remain in recovery until the saved original network is verified.

    This is deliberately interactive: the caller must not invoke it without a
    terminal, since giving up silently would violate the restoration contract.
    """
    if not interface or not update_network or original == "":
        raise ValueError("A valid original state, update network and interface are required.")
    previous_handler = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        if original is None:
            restore_disconnected(interface, wait_seconds=wait_seconds)
            return
        try:
            current = observed_network(interface)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            print(f"Cannot inspect Wi-Fi yet: {error}", file=sys.stderr)
            current = None
        if current == original:
            print("Original network: verified")
            return
        if current == update_network:
            try:
                result = leave_network(update_network, interface)
                print(f"Leaving update network: {result.get('status', 'unknown')}")
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                print(f"Could not leave update network: {error}", file=sys.stderr)

        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            try:
                if observed_network(interface) == original:
                    print("Original network: verified")
                    return
            except (OSError, RuntimeError, subprocess.SubprocessError):
                pass
            time.sleep(0.5)

        while True:
            print(f"Reconnect to {original!r}; recovery continues until it is verified.")
            try:
                password = getpass.getpass("Original network password (Enter to check again): ")
            except EOFError:
                # Do not return success or spin if the terminal disappears.
                print("Terminal unavailable; waiting to verify the original network.", file=sys.stderr)
                while True:
                    try:
                        if observed_network(interface) == original:
                            print("Original network: verified")
                            return
                    except (OSError, RuntimeError, subprocess.SubprocessError):
                        pass
                    time.sleep(2)
            if password:
                try:
                    join(interface, original, password)
                except (OSError, RuntimeError, subprocess.SubprocessError):
                    print("Password retry did not complete; recovery is still active.", file=sys.stderr)
                finally:
                    password = ""
            try:
                if observed_network(interface) == original:
                    print("Original network: verified")
                    return
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                print(f"Original network not verified: {error}", file=sys.stderr)
    finally:
        signal.signal(signal.SIGINT, previous_handler)


def restore_disconnected(interface: str, *, wait_seconds: float = 20) -> None:
    """Leave any network and confirm a disconnected state, including auto-joins."""
    deadline = time.monotonic() + wait_seconds
    disconnected_since = None
    while True:
        try:
            response = current_ssid()
            if response.get("interface") != interface:
                raise RuntimeError("Wi-Fi interface could not be verified.")
            if response.get("status") == "disconnected":
                if disconnected_since is None:
                    disconnected_since = time.monotonic()
                elif time.monotonic() - disconnected_since >= 2:
                    print("Original disconnected state: verified")
                    return
            elif response.get("status") == "ok" and response.get("ssid"):
                disconnected_since = None
                leave_network(response["ssid"], interface)
            else:
                disconnected_since = None
        except (OSError, RuntimeError, subprocess.SubprocessError):
            disconnected_since = None
        if time.monotonic() >= deadline:
            print("Disconnect Wi-Fi from any network; waiting to verify the original disconnected state.")
            deadline = time.monotonic() + max(wait_seconds, 20)
        time.sleep(0.5)
