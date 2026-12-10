#pragma once

#include <Arduino.h>
#include "OtaHostElection.h"

// ESP-NOW transport for staging announcements. Does not start OTA or an AP.
class OtaElectionRadio {
public:
    bool begin(uint8_t channel);
    void stop();
    bool broadcast(const OtaHostElection::Announcement& announcement);
    bool broadcastDiagnostics(const OtaHostElection::Identity& node, const OtaHostElection::Diagnostics& diagnostics);
    bool receive(OtaHostElection::Announcement& announcement);
    bool receiveDiagnostics(uint32_t& chipId, uint32_t& session, OtaHostElection::Diagnostics& diagnostics);

private:
    struct __attribute__((packed)) Frame {
        uint32_t magic;
        uint8_t version;
        uint8_t role;
        uint32_t chipId;
        uint32_t session;
        uint32_t priority;
    };
    struct __attribute__((packed)) DiagnosticFrame {
        uint32_t magic;
        uint8_t version;
        uint32_t chipId;
        uint32_t session;
        uint8_t wifiStatus;
        uint8_t udpReady;
        uint32_t localIp;
        uint32_t gateway;
        uint32_t helloSent;
        uint32_t helloFailed;
    };
    static constexpr uint8_t queueSize = 16;
    static OtaElectionRadio* instance_;
    static void onReceive(uint8_t* sender, uint8_t* payload, uint8_t length);
    Frame queue_[queueSize]{};
    volatile uint8_t head_ = 0;
    volatile uint8_t tail_ = 0;
    DiagnosticFrame diagnosticQueue_[queueSize]{};
    volatile uint8_t diagnosticHead_ = 0;
    volatile uint8_t diagnosticTail_ = 0;
    bool initialized_ = false;
};
