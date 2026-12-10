"""Interactive node-hosted fleet update; always restore the Mac's Wi-Fi."""
from __future__ import annotations

import base64
import select
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from ota_session import Staging, UpdatePass
from ota_staging_test import configured_password, detect_hosts, wait_for_snapshot
from ota_upload_test import choose_target
from ota_wifi_recovery import NetworkTransaction, observed_network
from ota_display import LiveDisplay, UploadOutput, paint, supports_color, upload_order, ORANGE, BLUE, RESET


def lock_host(nodes, password):
    """Atomically freeze exactly the identities confirmed by the operator."""
    identities = ",".join(f"{n.chip_id}-{int(n.session):08X}" for n in nodes)
    request = urllib.request.Request("http://192.168.4.1/lock",
        data=urllib.parse.urlencode({"nodes": identities}).encode(), method="POST")
    token = base64.b64encode(("ota:" + password).encode()).decode()
    request.add_header("Authorization", "Basic " + token)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=4) as response:
        if response.status != 200 or response.read(256) != b"locked":
            raise RuntimeError("The host did not confirm the locked participant list.")


def finish_host(password, interface, update_network):
    """Best-effort cleanup; host may already be rebooting or unreachable."""
    try:
        if observed_network(interface) != update_network:
            return False
    except (OSError, RuntimeError):
        return False
    request = urllib.request.Request("http://192.168.4.1/finish", data=b"", method="POST")
    token = base64.b64encode(("ota:" + password).encode()).decode()
    request.add_header("Authorization", "Basic " + token)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=2) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def report(update, names):
    print("\nNode-hosted OTA report")
    print("----------------------")
    for node in upload_order(update.participants):
        result = update.results[node.chip_id]
        detail = "upload complete" if result == "uploaded" else result
        print(paint(f"{names[node.chip_id]}{' (Host)' if node.host else ''}: {detail}", node.host))


def run_fleet(firmware, password, registry, uploader_command, on_uploaded):
    names = {chip: name for name, chip in registry.items()}
    update = None
    display = LiveDisplay()
    display.show(["Put the nodes into hosted OTA mode. Ctrl+C cancels.", "Waiting for a host..."])
    try:
        # Discovery and staging may restart until an operator locks a pass.
        while update is None:
            hosts = detect_hosts()
            if len(hosts) != 1:
                display.show(["Put the nodes into hosted OTA mode. Ctrl+C cancels.",
                              "Waiting for a host..." if not hosts else "Multiple hosts detected; waiting for convergence..."])
                time.sleep(2)
                continue
            try:
                display.show(["Put the nodes into hosted OTA mode. Ctrl+C cancels.", "Connecting to the host..."])
                with NetworkTransaction(hosts[0], configured_password()) as network:
                    try:
                        staging = Staging()
                        previous = None
                        while True:
                            nodes = wait_for_snapshot(network.interface, timeout=8)
                            staging.observe(nodes, time.monotonic(), mac_connected=True)
                            host_nodes = [n for n in nodes if n.host]
                            if len(host_nodes) != 1 or int(host_nodes[0].chip_id, 16) != int(hosts[0][-6:], 16):
                                raise RuntimeError("Host identity changed during staging.")
                            view = (staging.snapshot, staging.can_lock(time.monotonic()))
                            if view != previous:
                                lines = ["Detected nodes:"]
                                for n in upload_order(staging.snapshot):
                                    line = (f"  {names.get(n.chip_id, n.chip_id + ' (unregistered)')}: "
                                            f"{'HOST' if n.host else 'follower'} / {'ready' if n.ready else 'joining'}")
                                    lines.append(paint(line, n.host, display.stream))
                                lines.append("Stable: press Enter to lock and update." if view[1] else "Waiting for a stable network.")
                                display.show(lines)
                                previous = view
                            if select.select([sys.stdin], [], [], 1)[0]:
                                if sys.stdin.readline() == "":
                                    raise RuntimeError("Terminal input closed before confirmation.")
                                if sys.stdin.isatty():
                                    display.input_received()
                                if not staging.can_lock(time.monotonic()):
                                    display.show(["Network is not stable yet."])
                                    previous = None
                                    continue
                                # Recheck the snapshot after Enter so a recent change
                                # cannot be silently included in the locked pass.
                                current = wait_for_snapshot(network.interface, timeout=5)
                                staging.observe(current, time.monotonic(), mac_connected=True)
                                if not staging.can_lock(time.monotonic()):
                                    display.show(["Participants changed; wait for stability and confirm again."])
                                    previous = None
                                    continue
                                participants = staging.lock(time.monotonic())
                                if any(n.chip_id not in names for n in participants):
                                    raise RuntimeError("An unregistered node is present; register it before updating.")
                                if next(n for n in participants if n.host).address != "192.168.4.1":
                                    raise RuntimeError("The host reported an invalid update-network address.")
                                for n in participants:
                                    if not n.host:
                                        choose_target(participants, registry, names[n.chip_id])
                                if observed_network(network.interface) != hosts[0]:
                                    raise RuntimeError("The Mac left the update network before locking.")
                                lock_host(participants, password)
                                update = UpdatePass(participants)
                                display.finish()
                                break
                        # UpdatePass keeps followers ahead of the host, whose
                        # reboot will take down the shared network.
                        while (node := update.next_node()) is not None:
                            current = wait_for_snapshot(network.interface, timeout=6)
                            update.observe(current)
                            if update.aborted:
                                print("Host lost; aborting this update pass.")
                                break
                            if update.results[node.chip_id] != "pending":
                                continue
                            update.start(node)
                            print(paint(f"\nUpdating {names[node.chip_id]}{' (Host)' if node.host else ''}...", node.host), flush=True)
                            process = subprocess.Popen(uploader_command(node.address, password, firmware),
                                                       start_new_session=True, stdout=subprocess.PIPE,
                                                       stderr=subprocess.STDOUT, bufsize=0)
                            output = UploadOutput(process.stdout, node.host)
                            output.start()
                            try:
                                missed = 0
                                while process.poll() is None:
                                    if not node.host:
                                        try:
                                            current = wait_for_snapshot(network.interface, timeout=3)
                                            valid = any(n.host and n.ready and n.chip_id == update.host.chip_id and n.session == update.host.session for n in current)
                                            missed = 0 if valid else missed + 1
                                            if valid:
                                                present = {(n.chip_id, n.session) for n in current if n.ready}
                                                for pending in update.participants:
                                                    if update.results[pending.chip_id] == "pending" and (pending.chip_id, pending.session) not in present:
                                                        update.results[pending.chip_id] = "ineligible"
                                        except (OSError, RuntimeError):
                                            missed += 1
                                        # A lost host makes an active follower upload
                                        # uncertain; abort rather than elect mid-pass.
                                        if missed >= 2:
                                            print("Host lost during upload; aborting.")
                                            update.abort()
                                            break
                                    time.sleep(0.5)
                                if update.aborted:
                                    break
                                success = process.returncode == 0
                                update.finish(uploaded=success)
                                if success:
                                    output.join()
                                    if supports_color(sys.stdout):
                                        sys.stdout.write(ORANGE if node.host else BLUE)
                                        sys.stdout.flush()
                                    try:
                                        on_uploaded(names[node.chip_id], node.chip_id)
                                    finally:
                                        if supports_color(sys.stdout):
                                            sys.stdout.write(RESET)
                                            sys.stdout.flush()
                            finally:
                                if process.poll() is None:
                                    process.terminate()
                                    try:
                                        process.wait(timeout=5)
                                    except subprocess.TimeoutExpired:
                                        process.kill()
                                        process.wait()
                                output.join()
                        report(update, names)
                        return 1 if update.aborted or any(v != "uploaded" for v in update.results.values()) else 0
                    except KeyboardInterrupt:
                        display.finish()
                        if update is None and not finish_host(password, network.interface, hosts[0]):
                            print("Could not request node cleanup; hold FLASH for 3 seconds on nodes still in OTA mode.")
                        raise
                    finally:
                        display.finish()
                        if update is not None and (update.aborted or update.results[update.host.chip_id] != "uploaded"):
                            if not finish_host(password, network.interface, hosts[0]):
                                print("Could not request node cleanup; hold FLASH for 3 seconds on any node still in OTA mode.")
            except (OSError, RuntimeError, urllib.error.URLError) as error:
                display.finish()
                if update is not None:
                    update.abort()
                    print(f"Update pass aborted: {error}")
                    report(update, names)
                    return 1
                print(f"Staging interrupted: {error}. Returning to host selection.", flush=True)
    except KeyboardInterrupt:
        display.finish()
        if update is not None:
            update.abort()
            report(update, names)
        print("\nOTA cancelled.")
        return 130
