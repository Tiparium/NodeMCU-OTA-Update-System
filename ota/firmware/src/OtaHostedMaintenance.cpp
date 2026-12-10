#include "OtaHostedMaintenance.h"
#include "OtaElectionController.h"
#include "OtaHostedStaging.h"
#include "OtaMaintenance.h"
#include "OtaNetworkConfig.h"
#include "OtaUploadService.h"
#include <Arduino.h>
#include <ESP8266WiFi.h>
extern "C" {
#include <user_interface.h>
}

namespace OtaHostedMaintenance {
void run(uint32_t chipId)
{
    WiFi.persistent(false);
    WiFi.disconnect();
    WiFi.mode(WIFI_STA);
    WiFi.setSleepMode(WIFI_NONE_SLEEP);
    const uint32_t session = os_random();
    // These objects include peer tables and radio queues. Keep them out of the
    // ESP8266's limited continuation stack, as in the standalone probe. This
    // mode exits only by rebooting, so their lifetime is the rest of this boot.
    static OtaElectionController election(chipId, session, os_random(), millis());
    static OtaHostedStaging staging(election, chipId, session);
    static OtaUploadService upload;
    Serial.printf("Hosted OTA: free stack at startup=%lu bytes.\n",
        static_cast<unsigned long>(ESP.getFreeContStack()));
    if (!election.begin(OtaNetworkConfig::channel) || !upload.begin(chipId)) {
        Serial.println("ERROR: hosted OTA initialization failed; rebooting.");
        delay(1000);
        ESP.restart();
        return;
    }
    Serial.println("Hosted OTA: hold FLASH 3 seconds to reboot, or hold 1.5 seconds and release for legacy OTA.");
    bool released = false, down = false;
    uint32_t downAt = 0;
    while (true) {
        const uint32_t now = millis();
        const bool pressed = digitalRead(0) == LOW;
        if (!released) released = !pressed;
        else if (pressed && !down) { down = true; downAt = now; }
        else if (pressed && down && now - downAt >= 3000) {
            Serial.println("Hosted OTA: rebooting normally.");
            ESP.restart();
        } else if (!pressed && down) {
            down = false;
            if (now - downAt >= 1500) {
                upload.stop();
                staging.stop();
                election.stop();
                OtaMaintenance::run(chipId);
                ESP.restart();
            }
        }
        upload.update();
        election.update(now);
        staging.update(now);
        election.setDiagnostics(staging.diagnostics());
        delay(10);
    }
}
}
