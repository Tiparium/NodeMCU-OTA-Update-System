#ifdef NODE_OTA_ELECTION_PROBE
#include <Arduino.h>
#include <ESP8266WiFi.h>
#include "NodeIdentity.h"
#include "OtaElectionController.h"
#include "OtaHostedStaging.h"
#include "OtaMaintenance.h"
#include "OtaNetworkConfig.h"
#include "OtaUploadService.h"
extern "C" {
#include <user_interface.h>
}

namespace {
NodeIdentity identity;
OtaElectionController* controller = nullptr;
OtaHostedStaging* staging = nullptr;
OtaUploadService upload;
OtaHostElection::Role previousRole = OtaHostElection::Role::candidate;
uint32_t previousHost = 0;
uint32_t lastStatus = 0;

const char* roleName(OtaHostElection::Role role)
{
    if (role == OtaHostElection::Role::host) return "host";
    if (role == OtaHostElection::Role::follower) return "follower";
    return "candidate";
}
}

void setup()
{
    Serial.begin(115200);
    delay(500);
    pinMode(LED_BUILTIN, OUTPUT);
    digitalWrite(LED_BUILTIN, HIGH);
    OtaMaintenance::begin();
    Serial.println("\nOTA ELECTION PROBE: election and network staging only; not node-hosted OTA.");
    Serial.println("Hold FLASH for 1.5 seconds to enter the existing legacy OTA mode.");
    if (!identity.begin()) {
        Serial.println("ERROR: node identity unavailable; legacy OTA remains accessible.");
        return;
    }
    WiFi.persistent(false);
    WiFi.disconnect();
    // Start with only the station interface. An enabled AP interface keeps
    // its 192.168.4.1 subnet even if its SSID is cleared.
    WiFi.mode(WIFI_STA);
    WiFi.setSleepMode(WIFI_NONE_SLEEP);
    const uint32_t session = os_random();
    const uint32_t priority = os_random();
    static OtaElectionController election(identity.chipId(), session, priority, millis());
    static OtaHostedStaging network(election, identity.chipId(), session);
    controller = &election;
    staging = &network;
    if (!controller->begin(OtaNetworkConfig::channel)) {
        Serial.println("ERROR: election radio initialization failed; legacy OTA remains accessible.");
        controller = nullptr;
        staging = nullptr;
        return;
    }
    if (!upload.begin(identity.chipId())) {
        Serial.println("ERROR: node-hosted OTA receiver is not configured.");
    }
    Serial.printf("Election ready: node=%06lX session=%08lX priority=%08lX channel=%u\n",
        static_cast<unsigned long>(identity.chipId()), static_cast<unsigned long>(session),
        static_cast<unsigned long>(priority), OtaNetworkConfig::channel);
}

void loop()
{
    const uint32_t now = millis();
    if (OtaMaintenance::requested(now)) {
        upload.stop();
        if (staging) staging->stop();
        if (controller) controller->stop();
        OtaMaintenance::run(identity.chipId());
        ESP.restart();
    }
    if (controller) {
        upload.update();
        controller->update(now);
        if (staging) {
            staging->update(now);
            controller->setDiagnostics(staging->diagnostics());
        }
        const auto role = controller->role();
        const auto host = controller->host();
        if (role != previousRole || host.chipId != previousHost || now - lastStatus >= 5000) {
            Serial.printf("ELECTION role=%s host=%06lX send_failures=%lu\n", roleName(role),
                static_cast<unsigned long>(host.chipId),
                static_cast<unsigned long>(controller->sendFailures()));
            Serial.printf("NODE %06lX | OTA staging diagnostic\n", static_cast<unsigned long>(identity.chipId()));
            if (staging) staging->printDiagnostics();
            previousRole = role;
            previousHost = host.chipId;
            lastStatus = now;
        }
    }
    delay(10);
}
#endif
