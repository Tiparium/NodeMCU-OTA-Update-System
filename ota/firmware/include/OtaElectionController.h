#pragma once

#include <Arduino.h>
#include "OtaElectionRadio.h"
#include "OtaHostElection.h"

// Radio-driven election only; AP/STA transition and OTA are separate.
class OtaElectionController {
public:
    OtaElectionController(uint32_t chipId, uint32_t session, uint32_t priority, uint32_t now);
    bool begin(uint8_t channel);
    void update(uint32_t now);
    void lock() { election_.lock(); }
    void setDiagnostics(const OtaHostElection::Diagnostics& diagnostics) { diagnostics_ = diagnostics; }
    void stop();
    OtaHostElection::Role role() const { return election_.role(); }
    OtaHostElection::Identity host() const { return election_.host(); }
    size_t peers(OtaHostElection::PeerView* output, size_t capacity) const {
        return election_.peers(output, capacity);
    }
    uint32_t sendFailures() const { return sendFailures_; }

private:
    OtaHostElection::Identity self_;
    OtaHostElection::Election election_;
    OtaElectionRadio radio_;
    uint32_t lastAnnouncement_ = 0;
    uint32_t lastDiagnostics_ = 0;
    uint32_t sendFailures_ = 0;
    OtaHostElection::Diagnostics diagnostics_{};
    bool active_ = false;
};
