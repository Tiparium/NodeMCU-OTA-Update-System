#include "OtaUploadService.h"
#include <ArduinoOTA.h>

#if __has_include("OtaSecrets.local.h")
#include "OtaSecrets.local.h"
#define OTA_UPLOAD_CONFIGURED 1
#else
#define OTA_UPLOAD_CONFIGURED 0
#endif

bool OtaUploadService::begin(uint32_t chipId)
{
    if (active_) return true;
#if OTA_UPLOAD_CONFIGURED
    if (OtaSecrets::updatePassword[0] == '\0') return false;
    char hostname[32];
    snprintf(hostname, sizeof(hostname), "mobilenet-%06lx", static_cast<unsigned long>(chipId));
    ArduinoOTA.setHostname(hostname);
    ArduinoOTA.setPassword(OtaSecrets::updatePassword);
    ArduinoOTA.onStart([]() { Serial.println("Node-hosted OTA: receiving firmware."); });
    ArduinoOTA.onEnd([]() { Serial.println("Node-hosted OTA: upload complete; rebooting."); });
    ArduinoOTA.onError([](ota_error_t error) {
        Serial.printf("ERROR: node-hosted OTA failed (%u).\n", error);
    });
    // IPs are supplied by the staging host; multicast DNS is not required.
    ArduinoOTA.begin(false);
    active_ = true;
    return true;
#else
    (void)chipId;
    return false;
#endif
}

void OtaUploadService::update()
{
    if (active_) ArduinoOTA.handle();
}

void OtaUploadService::stop()
{
    if (!active_) return;
    ArduinoOTA.end();
    active_ = false;
}
