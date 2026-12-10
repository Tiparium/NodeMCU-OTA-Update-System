# OTA system architecture

This directory contains the firmware and computer-side tools for the fleet updater. The [project README](../README.md) covers setup and use. This guide explains the current implementation; the signal-display application is an example payload, not part of the updater's design.

## Components

| Component | Responsibility |
| --- | --- |
| `firmware/src/OtaHostedMaintenance.cpp` | Runs the node's maintenance loop and coordinates election, network staging, and the upload receiver. |
| `firmware/src/OtaElectionRadio.cpp` | Sends and receives ESP-NOW announcements on the configured channel. |
| `firmware/src/OtaHostElection.cpp` | Tracks peers and elects a host independently of the radio and Wi-Fi implementations. |
| `firmware/src/OtaHostedStaging.cpp` | Starts or joins the update network, tracks follower check-ins, and serves host status and control requests. |
| `firmware/src/OtaUploadService.cpp` | Wraps the ESP8266 ArduinoOTA receiver used to accept firmware. |
| `run.py` and `tools/ota_fleet.py` | Build the image, interact with the operator, coordinate the fleet update, and report results. |
| `tools/ota_session.py` | Tracks stable membership, the locked update pass, and per-node outcomes. |
| `tools/ota_wifi_recovery.py` and `tools/macos/wifi/` | Switch the Mac to the update network and restore its previous Wi-Fi state. |

The repository-root `./run` is the user-facing launcher. OTA is separated from the signal-display firmware, though the current PlatformIO build combines both into one image.

## 1. Enter maintenance mode and elect a host

A FLASH-button hold puts each participating node into maintenance mode. Each node starts as a candidate with its chip ID, a random session ID, and a random priority. The session distinguishes separate entries into maintenance mode by the same board.

Nodes broadcast compact **binary ESP-NOW frames**, rather than JSON, about every 600 ms. Election frames include identity, priority, and current role. Separate diagnostic frames report Wi-Fi and check-in information. Magic values and a version identify the frame type and format; they are not authentication.

A candidate waits for a three-second period without discovering a new participant. If no known active peer has a higher priority, it declares itself host. Priority ties use the higher chip ID. A candidate that hears an established host becomes its follower, even if the candidate's own priority is higher. If competing hosts hear one another, the higher-priority host wins. Peers expire after five seconds without an announcement; a follower that loses its host returns to candidacy before a pass is locked.

This is a lightweight, best-effort election, not Raft or a consensus guarantee. It assumes nearby nodes can hear one another; radio loss or partitions can cause competing views. The computer waits if it detects multiple host networks.

## 2. Form and verify the update network

The elected host starts a password-protected Wi-Fi access point whose name includes its chip ID. Followers connect to it, and the macOS tool finds and joins the host network. The host exposes an HTTP status endpoint at `192.168.4.1`.

ESP-NOW announcements establish which peers the host has heard, but **radio discovery alone does not prove a follower joined Wi-Fi**. Followers send UDP presence messages and also make HTTP check-ins. The host matches each check-in to a known follower's chip ID and session, records the sender's IP address, and reports whether the check-in is recent. Diagnostic announcements help explain connection problems; they do not substitute for this check-in.

The computer displays the host's status and waits until exactly one host and all reported participants are ready, with an unchanged snapshot for three seconds. It validates node identities and addresses and requires all participants to be registered locally. On operator confirmation, it refreshes the snapshot and sends an authenticated lock request containing the exact chip IDs and sessions. The host checks membership and recent follower presence before locking. Nodes that enter later are not part of that pass.

## 3. Upload followers, then host

The computer uses the PlatformIO `espota` uploader to send the built image to each eligible follower's IP address. Each node's ArduinoOTA receiver handles the transfer and update; nodes reboot independently after receiving their firmware. The elected host provides the Wi-Fi network; the computer directs each upload to its target through that network. It does not first upload a shared image to the host for redistribution.

The participant list stays fixed for the pass. A follower that disappears before its turn becomes ineligible. If the host is lost during follower uploads, the pass aborts; an in-progress upload may have an unknown outcome. The host is updated last because its reboot takes down the network. The report records upload completion, **not confirmation that the new application booted**.

## 4. Cleanup and recovery

Before switching networks, the macOS tool records whether it was connected and, if so, to which network. On completion, cancellation, or an error, it attempts to return to that network or to the original disconnected state and verifies the result. If automatic reconnection fails, it can prompt for the original network password and continues recovery until the state is verified. The update network may already have disappeared when the host reboots, so restoration does not assume it is still connected.

Before a pass is locked, a staging interruption returns the tool to host discovery after network restoration. After locking, the system aborts rather than attempting automatic host replacement. Cleanup can request that a reachable host end the session; if that fails, the tool tells the operator how to exit maintenance mode manually.

## Configuration and security boundaries

`./run ota setup` creates ignored local configuration for the hosted Wi-Fi and OTA update passwords. The local registry maps permanent fleet names to chip IDs and records assignment history. `./run ota setup legacy` separately configures an existing Wi-Fi network for the legacy path. Password changes must also be installed in the nodes' firmware.

The node-hosted Wi-Fi uses a password. ArduinoOTA uses an update password, and host lock/finish requests use HTTP Basic authentication. This prototype does not implement signed firmware or verify the application after reboot; it should not be treated as a hardened update service. The Mac-side network management depends on macOS.

## Tests

`./run test ota-offline` runs the computer-side mocked tests and the host-election simulation without hardware or network changes. The `ota-staging` and `ota-node` diagnostics exercise physical nodes; see `./run test --help` for details.
