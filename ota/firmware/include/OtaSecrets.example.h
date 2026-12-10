#pragma once

// This file is documentation only. Run `./run ota setup` to generate the
// ignored OtaSecrets.local.h used by the firmware.
namespace OtaSecrets {
constexpr char wifiSsid[] = "your-2.4-ghz-network";
constexpr char wifiPassword[] = "your-wifi-password";
constexpr char updatePassword[] = "choose-a-separate-update-password";
}  // namespace OtaSecrets
