#include "OtaMaintenance.h"

#include <ArduinoOTA.h>
#include <ESP8266WiFi.h>

#if __has_include("OtaSecrets.local.h")
#include "OtaSecrets.local.h"
#define MOBILENET_OTA_CONFIGURED 1
#else
#define MOBILENET_OTA_CONFIGURED 0
#endif

namespace OtaMaintenance {
namespace {
constexpr uint8_t requestButtonPin = 0;  // NodeMCU FLASH button after boot.
constexpr uint32_t requestHoldMs = 1500;
constexpr uint32_t maintenanceExitHoldMs = 3000;
constexpr uint32_t factoryResetTapDebounceMs = 1000;
constexpr uint32_t factoryResetConfirmMs = 5000;
constexpr uint32_t factoryResetBlinkMs = 100;
constexpr uint32_t wifiConnectTimeoutMs = 30000;
constexpr uint32_t maintenanceTimeoutMs = 300000;
bool buttonDown = false;
bool requestConsumed = false;
uint32_t buttonDownAt = 0;

#if MOBILENET_OTA_CONFIGURED
bool deadlineReached(uint32_t now, uint32_t deadline)
{
    return static_cast<int32_t>(now - deadline) >= 0;
}

void makeHostname(uint32_t chipId, char* output, size_t outputSize)
{
    snprintf(output, outputSize, "mobilenet-%06x", chipId);
}

[[noreturn]] void eraseProjectFirmware()
{
    Serial.println("FACTORY ERASE: removing saved Wi-Fi state and project firmware.");
    Serial.println("Recovery requires a USB flash.");
    Serial.flush();

    WiFi.disconnect(true);
    WiFi.mode(WIFI_OFF);
    delay(100);
    const bool configErased = ESP.eraseConfig();
    const bool applicationErased = ESP.flashEraseSector(0);
    if (!configErased || !applicationErased) {
        Serial.printf("ERROR: factory erase was incomplete (config=%s, app=%s).\n",
            configErased ? "ok" : "failed", applicationErased ? "ok" : "failed");
        Serial.flush();
    }

    delay(100);
    ESP.restart();
    while (true) { delay(1000); }
}
#endif
}  // namespace

void begin()
{
    pinMode(requestButtonPin, INPUT_PULLUP);
}

bool configured()
{
#if MOBILENET_OTA_CONFIGURED
    return OtaSecrets::wifiSsid[0] != '\0' && OtaSecrets::updatePassword[0] != '\0';
#else
    return false;
#endif
}

bool requested(uint32_t now)
{
    const bool pressed = digitalRead(requestButtonPin) == LOW;
    if (!pressed) {
        buttonDown = false;
        requestConsumed = false;
        return false;
    }
    if (!buttonDown) {
        buttonDown = true;
        buttonDownAt = now;
        return false;
    }
    if (!requestConsumed && now - buttonDownAt >= requestHoldMs) {
        requestConsumed = true;
        return true;
    }
    return false;
}

void run(uint32_t chipId)
{
    if (!configured()) {
        Serial.println("ERROR: OTA is not configured in this firmware.");
        return;
    }

#if MOBILENET_OTA_CONFIGURED
    char hostname[32];
    makeHostname(chipId, hostname, sizeof(hostname));
    Serial.printf("OTA maintenance: joining %s as %s.local\n",
        OtaSecrets::wifiSsid, hostname);

    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.disconnect();
    delay(100);
    WiFi.hostname(hostname);
    WiFi.begin(OtaSecrets::wifiSsid, OtaSecrets::wifiPassword);

    digitalWrite(LED_BUILTIN, LOW);
    const uint32_t connectDeadline = millis() + wifiConnectTimeoutMs;
    while (WiFi.status() != WL_CONNECTED && !deadlineReached(millis(), connectDeadline)) {
        delay(250);
    }
    if (WiFi.status() != WL_CONNECTED) {
        Serial.printf("ERROR: OTA Wi-Fi connection timed out (status %d).\n",
            static_cast<int>(WiFi.status()));

        WiFi.disconnect();
        const int networkCount = WiFi.scanNetworks();
        bool configuredNetworkSeen = false;
        for (int i = 0; i < networkCount; ++i) {
            if (WiFi.SSID(i) != OtaSecrets::wifiSsid) {
                continue;
            }
            configuredNetworkSeen = true;
            Serial.printf("OTA Wi-Fi: configured network visible on channel %d at %d dBm.\n",
                WiFi.channel(i), WiFi.RSSI(i));
            break;
        }
        if (!configuredNetworkSeen) {
            Serial.println("OTA Wi-Fi: configured network was not visible to the ESP8266.");
        }
        WiFi.scanDelete();
        Serial.println("OTA maintenance: restarting after connection failure.");
        delay(1000);
        ESP.restart();
    }

    ArduinoOTA.setHostname(hostname);
    ArduinoOTA.setPassword(OtaSecrets::updatePassword);
    ArduinoOTA.onStart([]() {
        Serial.println("OTA update: receiving firmware.");
        digitalWrite(LED_BUILTIN, LOW);
    });
    ArduinoOTA.onEnd([]() { Serial.println("OTA update: complete; restarting."); });
    ArduinoOTA.onError([](ota_error_t error) {
        Serial.printf("ERROR: OTA update failed (%u).\n", error);
    });
    ArduinoOTA.begin();

    Serial.print("OTA ready: ");
    Serial.print(hostname);
    Serial.print(".local at ");
    Serial.println(WiFi.localIP());
    Serial.println("OTA maintenance expires in 5 minutes.");
    Serial.println("Hold FLASH for 3 seconds to return to normal mode.");
    Serial.println("Factory erase: tap FLASH three times, one second apart, then tap once during the rapid blink.");

    digitalWrite(LED_BUILTIN, HIGH);
    const uint32_t maintenanceDeadline = millis() + maintenanceTimeoutMs;
    uint32_t lastBlinkAt = millis();
    bool exitButtonReleased = digitalRead(requestButtonPin) == HIGH;
    bool exitButtonDown = false;
    uint32_t exitButtonDownAt = 0;
    uint32_t tapDebounceUntil = 0;
    uint8_t resetTapCount = 0;
    bool factoryResetConfirming = false;
    uint32_t factoryResetConfirmDeadline = 0;
    while (!deadlineReached(millis(), maintenanceDeadline)) {
        ArduinoOTA.handle();
        const uint32_t now = millis();
        const bool exitPressed = digitalRead(requestButtonPin) == LOW;
        if (factoryResetConfirming && deadlineReached(now, factoryResetConfirmDeadline)) {
            factoryResetConfirming = false;
            resetTapCount = 0;
            digitalWrite(LED_BUILTIN, HIGH);
            lastBlinkAt = now;
            Serial.println("Factory erase cancelled; confirmation window expired.");
        }
        if (!exitButtonReleased) {
            exitButtonReleased = !exitPressed;
        } else if (!exitPressed && exitButtonDown) {
            const uint32_t heldMs = now - exitButtonDownAt;
            exitButtonDown = false;
            if (!factoryResetConfirming && heldMs < maintenanceExitHoldMs
                && deadlineReached(now, tapDebounceUntil)) {
                ++resetTapCount;
                tapDebounceUntil = now + factoryResetTapDebounceMs;
                Serial.printf("Factory erase gesture: tap %u of 3.\n", resetTapCount);
                if (resetTapCount >= 3) {
                    factoryResetConfirming = true;
                    factoryResetConfirmDeadline = now + factoryResetConfirmMs;
                    lastBlinkAt = now;
                    Serial.println("FACTORY ERASE ARMED for 5 seconds; tap FLASH once more to confirm.");
                }
            }
        } else if (!exitButtonDown) {
            if (exitPressed && deadlineReached(now, tapDebounceUntil)) {
                if (factoryResetConfirming) {
                    eraseProjectFirmware();
                }
                exitButtonDown = true;
                exitButtonDownAt = now;
            }
        } else if (now - exitButtonDownAt >= maintenanceExitHoldMs) {
            Serial.println("OTA maintenance: FLASH held for 3 seconds; restarting normally.");
            digitalWrite(LED_BUILTIN, HIGH);
            delay(250);
            ESP.restart();
        }
        const uint32_t blinkInterval = factoryResetConfirming ? factoryResetBlinkMs : 1000;
        if (now - lastBlinkAt >= blinkInterval) {
            lastBlinkAt = now;
            digitalWrite(LED_BUILTIN, !digitalRead(LED_BUILTIN));
        }
        yield();
    }
    Serial.println("OTA maintenance: timed out; restarting project firmware.");
    delay(250);
    ESP.restart();
#endif
}

}  // namespace OtaMaintenance
