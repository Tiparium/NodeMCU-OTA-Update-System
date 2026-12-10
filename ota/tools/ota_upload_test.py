"""One-node node-hosted OTA experiment; not the fleet updater."""

from __future__ import annotations

import ipaddress
import subprocess
import time

from ota_session import Staging
from ota_staging_test import configured_password, detect_hosts, wait_for_snapshot
from ota_wifi_recovery import NetworkTransaction

NODE_SUBNET = ipaddress.IPv4Network("192.168.4.0/24")


def choose_target(nodes, registry, requested=None):
    """Allow only a registered, ready non-host with a usable node-network IP."""
    hosts = [node for node in nodes if node.host]
    if len(hosts) != 1 or not hosts[0].ready or hosts[0].address != "192.168.4.1":
        raise RuntimeError("Cannot identify a single ready update-network host.")
    candidates = [node for node in nodes if not node.host and node.ready]
    if requested is not None:
        chip = registry[requested]
        candidates = [node for node in candidates if node.chip_id == chip]
    else:
        registered = set(registry.values())
        candidates = [node for node in candidates if node.chip_id in registered]
    if not candidates:
        raise RuntimeError("No eligible registered follower is ready for this test.")
    target = candidates[0]
    if target.address is None:
        raise RuntimeError("The selected follower did not report an IP address.")
    address = ipaddress.IPv4Address(target.address)
    if address not in NODE_SUBNET or address in (NODE_SUBNET.network_address,
            NODE_SUBNET.broadcast_address, ipaddress.IPv4Address("192.168.4.1")):
        raise RuntimeError("The selected follower reported an invalid update-network address.")
    if sum(node.address == target.address for node in nodes) != 1:
        raise RuntimeError("Multiple nodes reported the same IP address.")
    return hosts[0], target


def follower_rejoined(nodes, previous, host) -> bool:
    """A new session confirms reboot; it does not identify the running image."""
    if not any(node.host and node.ready and node.chip_id == host.chip_id
               and node.session == host.session for node in nodes):
        return False
    return any(node.chip_id == previous.chip_id and not node.host and node.ready
               and node.session != previous.session for node in nodes)


def wait_for_reboot(interface, previous, host, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if follower_rejoined(wait_for_snapshot(interface, timeout=3), previous, host):
                return True
        except (OSError, RuntimeError):
            pass
        time.sleep(0.5)
    return False


def run_test(firmware, password, registry, uploader_command, requested=None, on_uploaded=None):
    print("Node-hosted OTA diagnostic: this will reflash one follower with the election probe.")
    print("Waiting for one update network; Ctrl+C cancels and restores the original Wi-Fi.")
    while True:
        hosts = detect_hosts()
        if len(hosts) == 1:
            break
        print("No host found." if not hosts else "Multiple hosts found; waiting for convergence.", flush=True)
        time.sleep(2)
    with NetworkTransaction(hosts[0], configured_password()) as network:
        staging = Staging()
        deadline = time.monotonic() + 45
        while True:
            nodes = wait_for_snapshot(network.interface)
            staging.observe(nodes, time.monotonic(), mac_connected=True)
            if staging.can_lock(time.monotonic()):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("The update network did not stabilize.")
            time.sleep(1)
        host, target = choose_target(staging.lock(time.monotonic()), registry, requested)
        if int(host.chip_id, 16) != int(hosts[0][-6:], 16):
            raise RuntimeError("The host identity does not match the selected network.")
        label = next(name for name, chip in registry.items() if chip == target.chip_id)
        print(f"Host: {host.chip_id}; test target: NodeMCU {label} at {target.address}.")
        print("Starting one diagnostic upload; a completed upload does not yet verify reboot.", flush=True)
        process = subprocess.Popen(uploader_command(target.address, password, firmware),
                                   start_new_session=True)
        try:
            missed = 0
            while process.poll() is None:
                try:
                    current = wait_for_snapshot(network.interface, timeout=3)
                    same_host = any(node.host and node.ready and node.chip_id == host.chip_id
                                    and node.session == host.session for node in current)
                    missed = 0 if same_host else missed + 1
                except (OSError, RuntimeError):
                    missed += 1
                if missed >= 2:
                    print("Host lost during upload; stopping. The target's update state is unknown.")
                    return 1
                time.sleep(0.5)
            if process.returncode != 0:
                print("Upload did not complete; the target's update state is unknown.")
                return 1
            print("Upload completed; checking whether the follower reboots and rejoins.")
            if on_uploaded is not None:
                on_uploaded(label, target.chip_id)
            if wait_for_reboot(network.interface, target, host):
                print("Follower reboot and rejoin: verified. Running firmware version: not verified.")
            else:
                print("Follower reboot and rejoin: not verified before timeout.")
            return 0
        except KeyboardInterrupt:
            print("Upload interrupted; the target's update state is unknown.")
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
