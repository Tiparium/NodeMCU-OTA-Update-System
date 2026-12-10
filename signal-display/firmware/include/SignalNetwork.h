#pragma once

#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <WiFiUdp.h>
#include "Protocol.h"

// Application network only. OTA maintenance remains a separate subsystem.
class SignalNetwork {
public:
    bool begin(bool host);
    void update(uint32_t now);
    bool send(const Protocol::Message& message);
    bool receive(Protocol::Message& message, int8_t& rssi);
    bool connected() const;
    void stop();
private:
    WiFiUDP udp_;
    bool host_ = false;
    bool active_ = false;
    bool lastConnected_ = false;
    uint32_t lastReconnectAt_ = 0;
};
