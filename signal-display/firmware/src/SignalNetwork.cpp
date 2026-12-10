#include "SignalNetwork.h"
#include "ProjectConfig.h"

bool SignalNetwork::begin(bool host)
{
    host_ = host;
    WiFi.persistent(false);
    WiFi.disconnect();
    if (host_) {
        WiFi.mode(WIFI_AP);
        WiFi.setSleepMode(WIFI_NONE_SLEEP);
        if (!WiFi.softAP(ProjectConfig::signalSsid, ProjectConfig::signalPassword,
                         ProjectConfig::wifiChannel)) return false;
        if (!udp_.begin(ProjectConfig::signalPort)) return false;
        active_ = true;
        Serial.print("Signal host ready: ");
        Serial.print(ProjectConfig::signalSsid);
        Serial.print(" at ");
        Serial.println(WiFi.softAPIP());
    } else {
        WiFi.mode(WIFI_STA);
        WiFi.setSleepMode(WIFI_NONE_SLEEP);
        WiFi.setAutoReconnect(true);
        WiFi.begin(ProjectConfig::signalSsid, ProjectConfig::signalPassword);
        active_ = true;
        lastReconnectAt_ = millis();
        Serial.println("Signal client: connecting to A's access point.");
    }
    return true;
}

void SignalNetwork::update(uint32_t now)
{
    if (!active_ || host_) return;
    const bool online = WiFi.status() == WL_CONNECTED;
    if (online && !lastConnected_) {
        udp_.stop();
        if (!udp_.begin(ProjectConfig::signalPort)) {
            Serial.println("ERROR: Could not open signal UDP port; will retry.");
            return;
        }
        Serial.print("Signal client connected: ");
        Serial.println(WiFi.localIP());
    } else if (!online && lastConnected_) {
        udp_.stop();
        Serial.println("Signal client disconnected; reconnecting.");
    }
    lastConnected_ = online;
    if (!online && now - lastReconnectAt_ >= 10000) {
        lastReconnectAt_ = now;
        WiFi.begin(ProjectConfig::signalSsid, ProjectConfig::signalPassword);
    }
}

bool SignalNetwork::connected() const
{
    return active_ && (host_ || (lastConnected_ && WiFi.status() == WL_CONNECTED));
}

bool SignalNetwork::send(const Protocol::Message& message)
{
    if (!active_ || !host_) return false;
    IPAddress destination = WiFi.softAPIP();
    destination[3] = 255;
    if (!udp_.beginPacket(destination, ProjectConfig::signalPort)) return false;
    if (udp_.write(reinterpret_cast<const uint8_t*>(&message), sizeof(message)) != sizeof(message)) {
        udp_.endPacket();
        return false;
    }
    return udp_.endPacket() == 1;
}

bool SignalNetwork::receive(Protocol::Message& message, int8_t& rssi)
{
    if (host_ || !connected()) return false;
    const int size = udp_.parsePacket();
    if (size <= 0) return false;
    const IPAddress sender = udp_.remoteIP();
    if (size != static_cast<int>(sizeof(message)) || sender != WiFi.gatewayIP()) {
        while (udp_.available()) udp_.read();
        return false;
    }
    if (udp_.read(reinterpret_cast<uint8_t*>(&message), sizeof(message)) != sizeof(message)
        || !Protocol::isValid(message)) return false;
    const int32_t reading = WiFi.RSSI();
    if (reading >= 0 || reading < -127) return false;
    rssi = static_cast<int8_t>(reading);
    return true;
}

void SignalNetwork::stop()
{
    udp_.stop();
    if (host_) WiFi.softAPdisconnect(true);
    else WiFi.disconnect();
    WiFi.mode(WIFI_OFF);
    active_ = false;
    lastConnected_ = false;
}
