#pragma once

#include <ESP8266WebServer.h>
#include <WiFiUdp.h>
#include "OtaElectionController.h"

// Network formation and host-side membership locking.
class OtaHostedStaging {
public:
    OtaHostedStaging(OtaElectionController& election, uint32_t chipId, uint32_t session);
    void update(uint32_t now);
    void stop();
    void printDiagnostics() const;
    OtaHostElection::Diagnostics diagnostics() const;

private:
    struct Hello { uint32_t magic; uint32_t chipId; uint32_t session; };
    struct Connection { uint32_t chipId = 0; uint32_t session = 0; uint32_t seen = 0; IPAddress ip; };
    void transition(OtaHostElection::Role role, uint32_t hostId, uint32_t now);
    void status();
    void httpPresence();
    void lockPass();
    void finishPass();
    bool recordPresence(uint32_t chipId, uint32_t session, const IPAddress& ip, uint32_t now);
    OtaElectionController& election_;
    ESP8266WebServer server_{80};
    WiFiUDP udp_;
    Connection connections_[OtaHostElection::Election::maxPeers]{};
    uint32_t chipId_;
    uint32_t session_;
    uint32_t hostId_ = 0;
    uint32_t lastHello_ = 0;
    uint32_t lastConnect_ = 0;
    uint32_t helloSent_ = 0;
    uint32_t helloSendFailures_ = 0;
    uint32_t helloReceived_ = 0;
    uint32_t httpReceived_ = 0;
    uint32_t lastHttpPresence_ = 0;
    OtaHostElection::Role currentRole_ = OtaHostElection::Role::candidate;
    bool serving_ = false;
    bool udpReady_ = false;
    bool locked_ = false;
};
