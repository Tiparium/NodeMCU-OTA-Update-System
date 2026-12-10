#!/usr/bin/env python3
"""Exercise the node-hosted staging network; this does not upload firmware."""

import json
import ipaddress
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

from macos.wifi.client import scan_networks
from ota_wifi_recovery import NetworkTransaction
from ota_session import Node, Staging

ROOT = Path(__file__).resolve().parents[2]
HOST_PATTERN = re.compile(r"^MobileNet-OTA-[0-9a-fA-F]{6}$")
STAGING_TIMEOUT_SECONDS = 45


def configured_password() -> str:
    text = (ROOT / "ota" / "firmware" / "include" / "NetworkSecrets.local.h").read_text(encoding="utf-8")
    match = re.search(r'constexpr\s+char\s+hostedPassword\[\]\s*=\s*("(?:[^"\\]|\\.)*")\s*;', text)
    if not match:
        raise RuntimeError("Cannot read the locally configured node network password.")
    return json.loads(match.group(1))


def detect_hosts() -> list[str]:
    response = scan_networks()
    if response.get("status") != "ok" or not isinstance(response.get("networks"), list):
        raise RuntimeError("The Mac could not scan for update networks.")
    return sorted({item["ssid"] for item in response["networks"]
                   if isinstance(item, dict) and isinstance(item.get("ssid"), str)
                   and HOST_PATTERN.fullmatch(item["ssid"])})


def read_snapshot() -> list[Node]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open("http://192.168.4.1/status", timeout=3) as response:
        data = json.loads(response.read(8192))
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("nodes"), list):
        raise RuntimeError("The host returned an unsupported staging response.")
    result = []
    for node in data["nodes"]:
        if (not isinstance(node, dict) or type(node.get("chip_id")) is not int
                or type(node.get("session")) is not int or type(node.get("host")) is not bool
                or type(node.get("ready")) is not bool):
            raise RuntimeError("The host returned an invalid node record.")
        diagnostics = None
        if (type(node.get("wifi_status")) is int and type(node.get("udp_ready")) is bool
                and type(node.get("hello_sent")) is int and type(node.get("hello_failed")) is int):
            diagnostics = (node["wifi_status"], node["udp_ready"], node["hello_sent"], node["hello_failed"])
        host_diagnostics = None
        if (type(node.get("host_udp_ready")) is bool and type(node.get("udp_received")) is int
                and type(node.get("http_received")) is int and type(node.get("ap_stations")) is int):
            host_diagnostics = (node["host_udp_ready"], node["udp_received"], node["http_received"], node["ap_stations"])
        address = node.get("ip")
        if address is not None:
            if not isinstance(address, str):
                raise RuntimeError("The host returned an invalid node IP address.")
            try:
                address = str(ipaddress.IPv4Address(address))
            except (ValueError, ipaddress.AddressValueError) as error:
                raise RuntimeError("The host returned an invalid node IP address.") from error
        result.append(Node(f"{node['chip_id']:06X}", str(node["session"]),
                           node["host"], node["ready"], diagnostics, host_diagnostics, address))
    return result


def describe_waiting(node: Node) -> str:
    if node.diagnostics is None:
        return "radio seen; waiting for diagnostic data"
    status, udp, sent, failed = node.diagnostics
    statuses = {0: "idle", 1: "network not found", 2: "scan complete", 3: "connected",
                4: "connection failed", 5: "connection lost", 6: "wrong password", 7: "disconnected"}
    return (f"Wi-Fi: {statuses.get(status, f'status {status}')}; "
            f"UDP: {'ready' if udp else 'not ready'}; check-ins: {sent} sent, {failed} failed")


def wait_for_snapshot(interface: str, timeout: float = 30) -> list[Node]:
    """Association can precede DHCP and a usable route to the host."""
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            return read_snapshot()
        except (OSError, urllib.error.URLError, TimeoutError) as error:
            last_error = error
            time.sleep(1)
    try:
        result = subprocess.run(["/usr/sbin/ipconfig", "getifaddr", interface],
                                capture_output=True, text=True, timeout=5, check=False)
        address = result.stdout.strip() if result.returncode == 0 else "not assigned"
    except (OSError, subprocess.SubprocessError):
        address = "unavailable"
    raise RuntimeError(f"Node host did not respond within {timeout:g} seconds. "
                       f"Mac IPv4 address: {address or 'not assigned'}; "
                       f"expected node host: 192.168.4.1. Last error: {last_error}")


def main() -> int:
    print("OTA staging diagnostic: no firmware will be uploaded.")
    print("Waiting for exactly one node-hosted update network. Press Ctrl+C to stop.")
    while True:
        hosts = detect_hosts()
        if len(hosts) == 1:
            break
        print("No host detected." if not hosts else "Multiple hosts detected; waiting for them to converge.", flush=True)
        time.sleep(2)
    registry = json.loads(((ROOT / ".local" / "nodes.json") if (ROOT / ".local" / "nodes.json").exists() else (ROOT / "ota" / "config" / "nodes.json")).read_text(encoding="utf-8"))["nodes"]
    names = {str(entry["chip_id"]).upper(): entry["name"] for entry in registry}
    with NetworkTransaction(hosts[0], configured_password()) as network:
        print("Joined the node-hosted Wi-Fi; waiting for an IP address and host response. "
              "Press Ctrl+C to stop.", flush=True)
        staging = Staging()
        previous = None
        last_message = time.monotonic()
        nodes = wait_for_snapshot(network.interface)
        print("Node host responded.")
        staging_deadline = time.monotonic() + STAGING_TIMEOUT_SECONDS
        while True:
            staging.observe(nodes, time.monotonic(), mac_connected=True)
            view = (staging.snapshot, staging.can_lock(time.monotonic()))
            if view != previous:
                print("\nNode staging:")
                for node in staging.snapshot:
                    print(f"  {names.get(node.chip_id, node.chip_id)}: "
                          f"{'HOST' if node.host else 'follower'} / {'connected' if node.ready else 'joining'}")
                    if not node.ready:
                        print(f"    {describe_waiting(node)}")
                print("Network: " + ("stable" if view[1] else "waiting for connections or stability"), flush=True)
                previous = view
                last_message = time.monotonic()
                if view[1]:
                    print("Network is stable; restoring the original Wi-Fi network.")
                    return 0
            elif not view[1] and time.monotonic() - last_message >= 10:
                print("Still waiting for Wi-Fi check-ins:")
                for node in staging.snapshot:
                    if not node.ready:
                        print(f"  {names.get(node.chip_id, node.chip_id)}: {describe_waiting(node)}")
                    elif node.host and node.host_diagnostics is not None:
                        udp, received, http, stations = node.host_diagnostics
                        print(f"  Host: UDP {'ready' if udp else 'not ready'}; "
                              f"{received} UDP and {http} HTTP check-ins received; "
                              f"{stations} Wi-Fi clients")
                print("Radio announcements alone do not confirm a Wi-Fi connection.", flush=True)
                last_message = time.monotonic()
            if time.monotonic() >= staging_deadline:
                raise RuntimeError("Timed out waiting for all detected nodes to check in.")
            time.sleep(1)
            nodes = wait_for_snapshot(network.interface)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nStaging diagnostic stopped.")
        raise SystemExit(130)
    except (OSError, RuntimeError, ValueError, urllib.error.URLError) as error:
        print(f"Staging diagnostic failed: {error}", file=sys.stderr)
        raise SystemExit(1)
