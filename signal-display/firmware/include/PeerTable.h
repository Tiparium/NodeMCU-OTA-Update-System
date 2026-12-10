#pragma once

#include <Arduino.h>

#include "ProjectConfig.h"
#include "Protocol.h"

struct PeerRecord {
    bool occupied = false;
    uint8_t mac[6] = {};
    uint32_t chipId = 0;
    Protocol::FirmwareVersion firmware = {};
    uint32_t lastSequence = 0;
    uint32_t lastSeenMs = 0;
    bool hasRssi = false;
    int8_t latestRssi = 0;
    int16_t smoothedRssi = 0;
    uint32_t lastRssiMs = 0;
    uint32_t rssiSamples = 0;
};

class PeerTable {
public:
    void observe(const uint8_t* mac, const Protocol::Message& message,
                 bool hasRssi, int8_t rssi, uint32_t now);
    const PeerRecord& at(uint8_t index) const { return peers_[index]; }
    uint8_t capacity() const { return ProjectConfig::maxPeers; }
    uint8_t count() const;

private:
    PeerRecord& findOrCreate(const uint8_t* mac, uint32_t now);
    PeerRecord peers_[ProjectConfig::maxPeers] = {};
};
