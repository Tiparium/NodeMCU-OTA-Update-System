#pragma once

#include <stdint.h>
#include "NetworkSecrets.local.h"

// Node-hosted maintenance network settings, independent of the LED project.
namespace OtaNetworkConfig {
constexpr uint8_t channel = 1;
constexpr char ssidPrefix[] = "MobileNet-OTA-";
static constexpr auto& password = NetworkSecrets::hostedPassword;
}  // namespace OtaNetworkConfig
