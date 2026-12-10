#pragma once

#include <Arduino.h>
#include "NetworkSecrets.local.h"

namespace ProjectConfig {

constexpr uint8_t wifiChannel = 1;
constexpr char signalSsid[] = "MobileNet-Signal";
static constexpr auto& signalPassword = NetworkSecrets::signalPassword;
constexpr uint16_t signalPort = 4210;
constexpr uint8_t maxPeers = 12;
constexpr uint32_t helloIntervalMs = 250;
constexpr uint32_t peerSummaryIntervalMs = 2000;
constexpr uint32_t healthIntervalMs = 5000;
constexpr uint32_t peerStaleMs = 10000;

// Retained for the earlier ESP-NOW sensing experiment; v0.7 uses SignalNetwork.
constexpr uint32_t sensingWindowMs = 350;
constexpr uint32_t sensingGapMinMs = 1600;
constexpr uint32_t sensingGapJitterMs = 700;

}  // namespace ProjectConfig
