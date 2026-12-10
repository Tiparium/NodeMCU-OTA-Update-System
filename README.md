# NodeMCU Fleet OTA Updates

A class project for updating ESP8266 NodeMCU fleets over a node-hosted Wi-Fi network. It also includes an optional signal-strength LED demonstration.

For the design and implementation, see the [OTA architecture guide](ota/README.md).

## Requirements

- **macOS**: the updater and Wi-Fi tools currently depend on macOS. Other operating systems are not officially supported.
- Python 3.
- [PlatformIO Core](https://docs.platformio.org/en/latest/core/installation/index.html).
- Xcode Command Line Tools (`xcode-select --install`).
- ESP8266 NodeMCU boards.
- USB power for each board.
- A data-capable USB cable for initial setup and recovery.

PlatformIO downloads the board platform and libraries on the first build. The macOS Wi-Fi helper may request Location Services permission.

## Setup

1. Clone the repository, open a terminal in its root, and run `./run check`.
2. Run `./run ota setup`. Choose an OTA update password and a node-hosted Wi-Fi password. Use the same configuration for every board in the fleet.
3. Connect each board with a **data-capable USB cable** and run `./run flash --name A`, replacing `A` with a unique name for each board. The tool prompts for an optional project name. If multiple boards are connected, use `./run devices` to find the port and pass `--port PORT`.

The initial USB flash installs the firmware needed for later wireless updates. Configuration and the fleet registry are stored locally and ignored by Git. Changing a password requires installing the matching firmware on the boards.

## Update the fleet

1. Run `./run ota flash`.
2. Press and hold the FLASH button on each board for 1.5 seconds to place it into update mode. The boards automatically begin an election to determine a host node. The host node’s LED double-blinks; follower nodes single-blink.
3. When the intended boards appear in the terminal and the network is stable, press Enter to start the update. Ctrl+C cancels and attempts to restore the original Wi-Fi connection.

The report confirms uploads, not successful boots. Keep a USB data cable available for recovery; automatic Wi-Fi restoration depends on macOS and the original network.

## Registry

The registry tracks the boards in your fleet:

- `ota/config/nodes.json` is the empty template included in the repository.
- `ota/config/nodes.example.json` shows a fictional entry for reference purposes.
- `.local/nodes.json` is your private registry, created when you register a board and ignored by Git.

Run `./run nodes list` to see your fleet. Use `./run nodes config --help` to change a name or project. Back up `.local/nodes.json` if you want to preserve its assignment history.

## Legacy OTA (optional)

To use an existing Wi-Fi network instead, first run `./run ota setup legacy` and enter its credentials. Flash the updated configuration to the boards, then use `./run ota flash legacy`. The computer and boards must be able to reach each other on that network. See `./run ota flash --help` for options.

## Other commands

- `./run build`: build the firmware.
- `./run devices` / `./run monitor`: list USB devices / open the serial monitor.
- `./run test --help`: see available diagnostics.
- `./run help`: see all commands.

This is a class prototype, not a hardened update service. Protect local credentials and assess network access and firmware authenticity before sensitive use.
