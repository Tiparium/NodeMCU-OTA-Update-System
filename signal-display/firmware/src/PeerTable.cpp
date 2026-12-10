#include "PeerTable.h"

#include <cstring>

PeerRecord& PeerTable::findOrCreate(const uint8_t* mac, uint32_t now)
{
    PeerRecord* empty = nullptr;
    PeerRecord* oldest = &peers_[0];
    for (auto& peer : peers_) {
        if (peer.occupied && memcmp(peer.mac, mac, sizeof(peer.mac)) == 0) return peer;
        if (!peer.occupied && empty == nullptr) empty = &peer;
        if (peer.lastSeenMs < oldest->lastSeenMs) oldest = &peer;
    }

    PeerRecord& peer = empty != nullptr ? *empty : *oldest;
    peer = PeerRecord{};
    peer.occupied = true;
    peer.lastSeenMs = now;
    memcpy(peer.mac, mac, sizeof(peer.mac));
    return peer;
}

void PeerTable::observe(const uint8_t* mac, const Protocol::Message& message,
                        bool hasRssi, int8_t rssi, uint32_t now)
{
    PeerRecord& peer = findOrCreate(mac, now);
    peer.chipId = message.chipId;
    peer.firmware = message.firmware;
    peer.lastSequence = message.sequence;
    peer.lastSeenMs = now;
    if (!hasRssi) return;

    peer.latestRssi = rssi;
    peer.lastRssiMs = now;
    if (!peer.hasRssi) {
        peer.smoothedRssi = rssi;
        peer.hasRssi = true;
    } else {
        peer.smoothedRssi = static_cast<int16_t>((peer.smoothedRssi * 3 + rssi) / 4);
    }
    ++peer.rssiSamples;
}

uint8_t PeerTable::count() const
{
    uint8_t result = 0;
    for (const auto& peer : peers_) if (peer.occupied) ++result;
    return result;
}
