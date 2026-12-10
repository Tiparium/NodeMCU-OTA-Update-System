#ifndef NODE_OTA_ELECTION_PROBE
#include <Arduino.h>

#include "BoardStatusIndicator.h"
#include "NodeIdentity.h"
#include "NodeProfile.h"
#include "OtaMaintenance.h"
#include "OtaHostedMaintenance.h"
#include "PeerTable.h"
#include "ProjectConfig.h"
#include "Protocol.h"
#include "SignalNetwork.h"
#include "SignalDisplay.h"
extern "C" {
#include <user_interface.h>
}

namespace {
NodeIdentity identity;
SignalNetwork signalNetwork;
SignalDisplay display;
BoardStatusIndicator boardStatus;
NodeProfile::Profile profile = NodeProfile::resolve(0);
uint32_t sequenceNumber = 0;
uint32_t lastHelloMs = 0;
uint32_t lastSummaryMs = 0;
uint32_t lastHealthMs = 0;
bool nodeReady = false;
bool radioReady = false;
uint32_t bootId = 0;
uint32_t markerId = 0;
bool markerButtonDown = false;
uint32_t markerButtonDownAt = 0;
uint32_t markerLedUntil = 0;
bool targetSeen = false;
uint32_t targetBootId = 0;
uint32_t targetSequence = 0;
uint32_t targetMarker = 0;
uint32_t targetLastSeen = 0;
uint32_t missingTotal = 0;
uint32_t receivedTotal = 0;
uint32_t lastDisplayUpdate = 0;
bool targetStale = false;
uint16_t recentGaps[20] = {};
uint8_t recentCount = 0;
uint8_t recentIndex = 0;
int16_t targetRssi = -90;

void observeTarget(const Protocol::Message& message, int8_t rssi, uint32_t now)
{
    if (message.chipId != NodeProfile::mobileChipId()) return;
    const bool newBoot = !targetSeen || targetBootId != message.bootId;
    uint32_t gap = 0;
    if (newBoot) {
        targetBootId = message.bootId;
        targetSequence = message.sequence;
        targetMarker = message.marker;
        targetRssi = rssi;
        missingTotal = receivedTotal = 0;
        recentCount = recentIndex = 0;
        targetSeen = true;
        display.bootFlash(now);
        Serial.printf("[CAL] boot=%08lX event=discovered seq=%lu marker=%lu\n",
            static_cast<unsigned long>(targetBootId), static_cast<unsigned long>(message.sequence),
            static_cast<unsigned long>(message.marker));
    } else {
        const int32_t delta = static_cast<int32_t>(message.sequence - targetSequence);
        if (delta <= 0) return; // Ignore duplicate and out-of-order beacons.
        gap = static_cast<uint32_t>(delta - 1);
        targetSequence = message.sequence;
        targetRssi = (targetRssi * 3 + rssi) / 4;
        if (message.marker != targetMarker) {
            Serial.printf("[CAL] boot=%08lX event=marker previous=%lu marker=%lu seq=%lu\n",
                static_cast<unsigned long>(targetBootId), static_cast<unsigned long>(targetMarker),
                static_cast<unsigned long>(message.marker), static_cast<unsigned long>(message.sequence));
            targetMarker = message.marker;
        }
    }
    targetLastSeen = now;
    if (targetStale) {
        Serial.printf("[CAL] event=signal-recovered boot=%08lX seq=%lu\n",
            static_cast<unsigned long>(targetBootId), static_cast<unsigned long>(message.sequence));
        targetStale = false;
    }
    ++receivedTotal;
    missingTotal += gap;
    recentGaps[recentIndex] = static_cast<uint16_t>(gap > 1000 ? 1000 : gap);
    recentIndex = (recentIndex + 1) % 20;
    if (recentCount < 20) ++recentCount;
    Serial.printf("[CAL] boot=%08lX seq=%lu uptime=%lu rssi=%d smooth=%d gap=%lu received=%lu missing=%lu marker=%lu rssi_source=connected_ap\n",
        static_cast<unsigned long>(targetBootId), static_cast<unsigned long>(message.sequence),
        static_cast<unsigned long>(message.uptimeMs), rssi, targetRssi,
        static_cast<unsigned long>(gap), static_cast<unsigned long>(receivedTotal),
        static_cast<unsigned long>(missingTotal), static_cast<unsigned long>(message.marker));
}

void printMac(const uint8_t* mac)
{
    Serial.printf("%02X:%02X:%02X:%02X:%02X:%02X",
        mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

void printVersion(const Protocol::FirmwareVersion& version)
{
    Serial.printf("v%u.%u.%u", version.major, version.minor, version.patch);
}

void printPeerSummary(uint32_t now)
{
    Serial.printf("NODE %06X | Firmware ", identity.chipId());
    printVersion(Protocol::localFirmware);
    Serial.printf(" | Signal network %s\n", signalNetwork.connected() ? "ONLINE" : "OFFLINE");
    if (profile.role == NodeProfile::Role::display && targetSeen)
        Serial.printf("- Host RSSI %d dBm smoothed, last message %lu ms ago\n",
            targetRssi, static_cast<unsigned long>(now - targetLastSeen));
}

void printHealth()
{
    Serial.printf("[HEALTH] network=%s received=%lu missing=%lu sent=%lu\n",
        signalNetwork.connected() ? "online" : "offline",
        static_cast<unsigned long>(receivedTotal), static_cast<unsigned long>(missingTotal),
        static_cast<unsigned long>(sequenceNumber));
}
}  // namespace

void setup()
{
    Serial.begin(115200);
    delay(1000);
    pinMode(LED_BUILTIN, OUTPUT);
    digitalWrite(LED_BUILTIN, HIGH);
    OtaMaintenance::begin();
    Serial.println("\n==================================");
    Serial.print(" Mobile Networks Sensor Node ");
    printVersion(Protocol::localFirmware);
    Serial.println();
    Serial.println("==================================");
    Serial.printf("Last reset: %s\n", ESP.getResetReason().c_str());
    if (!identity.begin()) { Serial.println("ERROR: Could not read station MAC."); return; }
    bootId = os_random();
    profile = NodeProfile::resolve(identity.chipId());
    Serial.printf("Node ID: %06X\nMAC:     ", identity.chipId());
    printMac(identity.mac());
    Serial.printf("\nNode:    %s\nProject: %s\nRole:    %s\nChannel: %u\n",
        profile.name, profile.project[0] ? profile.project : "none",
        NodeProfile::roleName(profile.role), ProjectConfig::wifiChannel);
    if (profile.displayEnabled) {
        display.begin(profile.colorRed, profile.colorGreen, profile.colorBlue);
        Serial.printf("Display: 8 pixels on D2, project color #%02X%02X%02X at brightness 32/255.\n",
            profile.colorRed, profile.colorGreen, profile.colorBlue);
    } else {
        Serial.println("Display: disabled; D2 left untouched.");
    }
    if (profile.role == NodeProfile::Role::unassigned) {
        boardStatus.beginUnassigned();
        Serial.println("Status: unregistered node; onboard LED repeats three-blink bursts.");
    }
    if (profile.role != NodeProfile::Role::unassigned) {
        if (!signalNetwork.begin(profile.role == NodeProfile::Role::mobile)) {
            Serial.println("ERROR: Signal network initialization failed."); return;
        }
        radioReady = true;
    }
    nodeReady = true;
    Serial.println("Radio ready: local access point / connected client RSSI.");
    if (OtaMaintenance::configured()) {
        Serial.println("OTA maintenance: hold FLASH for 1.5 seconds to begin.");
    } else {
        Serial.println("OTA maintenance: not configured in this firmware.");
    }
}

void loop()
{
    const uint32_t now = millis();
    if (OtaMaintenance::requested(now)) {
        if (OtaMaintenance::configured()) {
            display.stop();
            boardStatus.stop();
            if (radioReady) {
                signalNetwork.stop();
                radioReady = false;
            }
        }
        OtaHostedMaintenance::run(identity.chipId());
    }
    boardStatus.update(now);
    if (!nodeReady) {
        delay(100);
        return;
    }

    if (profile.role == NodeProfile::Role::mobile) {
        const bool pressed = digitalRead(0) == LOW;
        if (pressed && !markerButtonDown) { markerButtonDown = true; markerButtonDownAt = now; }
        if (!pressed && markerButtonDown) {
            const uint32_t held = now - markerButtonDownAt;
            markerButtonDown = false;
            if (held >= 40 && held < 1000) {
                ++markerId;
                markerLedUntil = now + 250;
                Serial.printf("[CAL] event=marker-sent boot=%08lX marker=%lu\n",
                    static_cast<unsigned long>(bootId), static_cast<unsigned long>(markerId));
            }
        }
        digitalWrite(LED_BUILTIN, static_cast<int32_t>(markerLedUntil - now) > 0 ? LOW : HIGH);
    }
    signalNetwork.update(now);
    Protocol::Message received;
    int8_t rssi = 0;
    while (profile.role == NodeProfile::Role::display && signalNetwork.receive(received, rssi)) {
        observeTarget(received, rssi, now);
    }

    if (profile.role == NodeProfile::Role::mobile && now - lastHelloMs >= ProjectConfig::helloIntervalMs) {
        lastHelloMs = now;
        const Protocol::Message hello = Protocol::makeHello(identity.chipId(), sequenceNumber, now, bootId, markerId);
        if (signalNetwork.send(hello)) ++sequenceNumber;
    }
    if (profile.role == NodeProfile::Role::display && targetSeen && now - lastDisplayUpdate >= 50) {
        lastDisplayUpdate = now;
        uint32_t gaps = 0;
        for (uint8_t i = 0; i < recentCount; ++i) gaps += recentGaps[i];
        const uint8_t loss = gaps + recentCount ? gaps * 100 / (gaps + recentCount) : 0;
        const bool stale = now - targetLastSeen >= ProjectConfig::peerStaleMs;
        if (stale && !targetStale) {
            targetStale = true;
            Serial.printf("[CAL] event=signal-stale boot=%08lX last_seq=%lu age_ms=%lu\n",
                static_cast<unsigned long>(targetBootId), static_cast<unsigned long>(targetSequence),
                static_cast<unsigned long>(now - targetLastSeen));
        }
        display.showSignal(targetRssi, loss, stale, now);
    }
    if (now - lastSummaryMs >= ProjectConfig::peerSummaryIntervalMs) {
        lastSummaryMs = now;
        printPeerSummary(now);
    }
    if (now - lastHealthMs >= ProjectConfig::healthIntervalMs) {
        lastHealthMs = now;
        printHealth();
    }
    yield();
}
#endif  // NODE_OTA_ELECTION_PROBE
