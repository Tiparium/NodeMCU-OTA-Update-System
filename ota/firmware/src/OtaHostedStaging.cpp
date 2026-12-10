#include "OtaHostedStaging.h"
#include "OtaNetworkConfig.h"
#include <stdlib.h>
#if __has_include("OtaSecrets.local.h")
#include "OtaSecrets.local.h"
#define OTA_LOCK_AUTH 1
#else
#define OTA_LOCK_AUTH 0
#endif

namespace {
constexpr uint16_t presencePort = 4217;
constexpr uint32_t presenceMagic = 0x4f544150;
constexpr uint32_t finishMagic = 0x4f544146;
constexpr uint32_t presenceTimeoutMs = 5000;
void hostSsid(uint32_t chipId, char* output, size_t size)
{
    snprintf(output, size, "%s%06lx", OtaNetworkConfig::ssidPrefix, static_cast<unsigned long>(chipId));
}
}

OtaHostedStaging::OtaHostedStaging(OtaElectionController& election, uint32_t chipId, uint32_t session)
    : election_(election), chipId_(chipId), session_(session)
{
    server_.on("/status", HTTP_GET, [this]() { status(); });
    server_.on("/presence", HTTP_GET, [this]() { httpPresence(); });
    server_.on("/lock", HTTP_POST, [this]() { lockPass(); });
    server_.on("/finish", HTTP_POST, [this]() { finishPass(); });
}

void OtaHostedStaging::finishPass()
{
#if OTA_LOCK_AUTH
    if (!server_.authenticate("ota", OtaSecrets::updatePassword)) {
        server_.requestAuthentication();
        return;
    }
    const Hello finish{finishMagic, chipId_, session_};
    for (unsigned int i = 0; i < 3; ++i) {
        if (udp_.beginPacket(IPAddress(192, 168, 4, 255), presencePort)) {
            udp_.write(reinterpret_cast<const uint8_t*>(&finish), sizeof(finish));
            udp_.endPacket();
        }
        delay(20);
    }
    server_.send(200, "text/plain", "restarting");
    delay(150);
    ESP.restart();
#else
    server_.send(503, "text/plain", "OTA not configured");
#endif
}

void OtaHostedStaging::lockPass()
{
#if OTA_LOCK_AUTH
    if (!server_.authenticate("ota", OtaSecrets::updatePassword)) {
        server_.requestAuthentication();
        return;
    }
    if (locked_) { server_.send(409, "text/plain", "already locked"); return; }
    // Revalidate the operator-approved chip/session list against the host’s
    // current peers and actual Wi-Fi check-ins before freezing the pass.
    const String requested = "," + server_.arg("nodes") + ",";
    char identity[24];
    snprintf(identity, sizeof(identity), ",%06lX-%08lX,", static_cast<unsigned long>(chipId_), static_cast<unsigned long>(session_));
    if (requested.indexOf(identity) < 0) { server_.send(409, "text/plain", "host changed"); return; }
    OtaHostElection::PeerView peers[OtaHostElection::Election::maxPeers];
    const size_t count = election_.peers(peers, OtaHostElection::Election::maxPeers);
    size_t commas = 0;
    for (size_t i = 0; i < requested.length(); ++i) if (requested[i] == ',') ++commas;
    if (commas != count + 2) { server_.send(409, "text/plain", "membership changed"); return; }
    const uint32_t now = millis();
    for (size_t i = 0; i < count; ++i) {
        const auto& peer = peers[i];
        snprintf(identity, sizeof(identity), ",%06lX-%08lX,", static_cast<unsigned long>(peer.node.chipId), static_cast<unsigned long>(peer.node.session));
        bool ready = false;
        for (const auto& connection : connections_)
            if (connection.chipId == peer.node.chipId && connection.session == peer.node.session && now - connection.seen < presenceTimeoutMs) ready = true;
        if (peer.role != OtaHostElection::Role::follower || !ready || requested.indexOf(identity) < 0) {
            server_.send(409, "text/plain", "membership changed"); return;
        }
    }
    election_.lock();
    locked_ = true;
    server_.send(200, "text/plain", "locked");
#else
    server_.send(503, "text/plain", "OTA not configured");
#endif
}

bool OtaHostedStaging::recordPresence(uint32_t chipId, uint32_t session,
                                      const IPAddress& ip, uint32_t now)
{
    OtaHostElection::PeerView peers[OtaHostElection::Election::maxPeers];
    const size_t count = election_.peers(peers, OtaHostElection::Election::maxPeers);
    // A Wi-Fi check-in counts only for a follower from the current election;
    // ESP-NOW discovery by itself does not establish network reachability.
    bool known = false;
    for (size_t i = 0; i < count; ++i) {
        if (peers[i].node.chipId == chipId && peers[i].node.session == session &&
            peers[i].role == OtaHostElection::Role::follower) { known = true; break; }
    }
    if (!known) return false;
    Connection* slot = nullptr;
    for (auto& connection : connections_) {
        if (connection.chipId == chipId) { slot = &connection; break; }
        if (!slot && (connection.chipId == 0 || now - connection.seen >= presenceTimeoutMs)) slot = &connection;
    }
    if (!slot) return false;
    slot->chipId = chipId;
    slot->session = session;
    slot->seen = now;
    slot->ip = ip;
    return true;
}

void OtaHostedStaging::httpPresence()
{
    const String chip = server_.arg("chip");
    const String session = server_.arg("session");
    char *chipEnd = nullptr, *sessionEnd = nullptr;
    const unsigned long chipId = strtoul(chip.c_str(), &chipEnd, 16);
    const unsigned long sessionId = strtoul(session.c_str(), &sessionEnd, 16);
    if (chip.length() != 6 || session.length() != 8 || !chipEnd || *chipEnd ||
        !sessionEnd || *sessionEnd || chipId == 0 ||
        !recordPresence(chipId, sessionId, server_.client().remoteIP(), millis())) {
        server_.send(409, "text/plain", "not registered");
        return;
    }
    ++httpReceived_;
    server_.send(200, "text/plain", "ok");
}

void OtaHostedStaging::transition(OtaHostElection::Role role, uint32_t hostId, uint32_t now)
{
    if (serving_) {
        server_.stop();
        serving_ = false;
        WiFi.softAPdisconnect(true);
    }
    udp_.stop();
    udpReady_ = false;
    WiFi.disconnect();
    for (auto& connection : connections_) connection = Connection{};
    currentRole_ = role;
    hostId_ = hostId;
    if (role == OtaHostElection::Role::host) {
        char ssid[32];
        hostSsid(chipId_, ssid, sizeof(ssid));
        if (WiFi.softAP(ssid, OtaNetworkConfig::password, OtaNetworkConfig::channel, false, 8)) {
            udpReady_ = udp_.begin(presencePort);
            server_.begin();
            serving_ = true;
            Serial.printf("OTA staging AP: %s at %s\n", ssid, WiFi.softAPIP().toString().c_str());
        } else {
            Serial.println("ERROR: could not start OTA staging AP.");
        }
    } else if (role == OtaHostElection::Role::follower && hostId != 0) {
        char ssid[32];
        hostSsid(hostId, ssid, sizeof(ssid));
        WiFi.begin(ssid, OtaNetworkConfig::password, OtaNetworkConfig::channel);
        lastConnect_ = now;
        Serial.printf("OTA staging: joining %s\n", ssid);
    }
}

void OtaHostedStaging::update(uint32_t now)
{
    const auto role = election_.role();
    const uint32_t host = election_.host().chipId;
    // Role changes start, join, or tear down the appropriate Wi-Fi network.
    if (role != currentRole_ || host != hostId_) transition(role, host, now);
    if (role == OtaHostElection::Role::host && serving_) {
        server_.handleClient();
        while (udp_.parsePacket() > 0) {
            const IPAddress sender = udp_.remoteIP();
            Hello hello{};
            const int length = udp_.read(reinterpret_cast<uint8_t*>(&hello), sizeof(hello));
            if (length != sizeof(hello) || hello.magic != presenceMagic || hello.chipId == 0) continue;
            ++helloReceived_;
            recordPresence(hello.chipId, hello.session, sender, now);
        }
    } else if (role == OtaHostElection::Role::follower && hostId_ != 0) {
        if (WiFi.status() == WL_CONNECTED) {
            if (!udpReady_) udpReady_ = udp_.begin(presencePort);
            while (udpReady_ && udp_.parsePacket() > 0) {
                const IPAddress sender = udp_.remoteIP();
                Hello message{};
                const int length = udp_.read(reinterpret_cast<uint8_t*>(&message), sizeof(message));
                const auto host = election_.host();
                if (length == sizeof(message) && message.magic == finishMagic && sender == WiFi.gatewayIP() &&
                    message.chipId == host.chipId && message.session == host.session) {
                    Serial.println("OTA pass finished; restarting normally.");
                    delay(100);
                    ESP.restart();
                }
            }
            if (udpReady_ && now - lastHello_ >= 1000) {
                lastHello_ = now;
                const Hello hello{presenceMagic, chipId_, session_};
                if (udp_.beginPacket(WiFi.gatewayIP(), presencePort)) {
                    udp_.write(reinterpret_cast<const uint8_t*>(&hello), sizeof(hello));
                    if (udp_.endPacket() == 1) ++helloSent_;
                    else ++helloSendFailures_;
                } else ++helloSendFailures_;
            }
            // UDP sends can be accepted locally without reaching the host.
            // An HTTP check-in gives the host a second, acknowledged path.
            if (now - lastHttpPresence_ >= 3000) {
                lastHttpPresence_ = now;
                WiFiClient client;
                client.setTimeout(250);
                if (client.connect(WiFi.gatewayIP(), 80)) {
                    client.printf("GET /presence?chip=%06lX&session=%08lX HTTP/1.0\r\nHost: staging\r\nConnection: close\r\n\r\n",
                        static_cast<unsigned long>(chipId_), static_cast<unsigned long>(session_));
                    const uint32_t deadline = millis() + 250;
                    while (client.connected() && !client.available() && static_cast<int32_t>(millis() - deadline) < 0) delay(1);
                    if (client.available()) client.readStringUntil('\n');
                    client.stop();
                }
            }
        } else if (now - lastConnect_ >= 10000) {
            char ssid[32];
            hostSsid(hostId_, ssid, sizeof(ssid));
            WiFi.begin(ssid, OtaNetworkConfig::password, OtaNetworkConfig::channel);
            lastConnect_ = now;
        }
    }
}

void OtaHostedStaging::printDiagnostics() const
{
    Serial.printf("[OTA-STAGE] wifi_status=%d ip=%s gateway=%s udp=%s hello_sent=%lu hello_failed=%lu hello_received=%lu ap_stations=%u\n",
        static_cast<int>(WiFi.status()), WiFi.localIP().toString().c_str(),
        WiFi.gatewayIP().toString().c_str(), udpReady_ ? "ready" : "not-ready",
        static_cast<unsigned long>(helloSent_), static_cast<unsigned long>(helloSendFailures_),
        static_cast<unsigned long>(helloReceived_), serving_ ? WiFi.softAPgetStationNum() : 0);
}

OtaHostElection::Diagnostics OtaHostedStaging::diagnostics() const
{
    return {static_cast<uint8_t>(WiFi.status()), udpReady_, static_cast<uint32_t>(WiFi.localIP()),
            static_cast<uint32_t>(WiFi.gatewayIP()), helloSent_, helloSendFailures_};
}

void OtaHostedStaging::status()
{
    const uint32_t now = millis();
    String result = "{\"version\":1,\"host\":" + String(chipId_) + ",\"session\":" + String(session_) + ",\"locked\":" + String(locked_ ? "true" : "false") + ",\"nodes\":[";
    result += "{\"chip_id\":" + String(chipId_) + ",\"session\":" + String(session_) + ",\"host\":true,\"ready\":true,\"ip\":\"" + WiFi.softAPIP().toString() + "\"";
    result += ",\"host_udp_ready\":" + String(udpReady_ ? "true" : "false") + ",\"udp_received\":" + String(helloReceived_);
    result += ",\"http_received\":" + String(httpReceived_) + ",\"ap_stations\":" + String(WiFi.softAPgetStationNum()) + "}";
    OtaHostElection::PeerView peers[OtaHostElection::Election::maxPeers];
    const size_t count = election_.peers(peers, OtaHostElection::Election::maxPeers);
    for (size_t i = 0; i < count; ++i) {
        const auto& peer = peers[i];
        const Connection* found = nullptr;
        for (const auto& connection : connections_) {
            if (connection.chipId == peer.node.chipId && connection.session == peer.node.session &&
                now - connection.seen < presenceTimeoutMs) { found = &connection; break; }
        }
        result += ",{\"chip_id\":" + String(peer.node.chipId) + ",\"session\":" + String(peer.node.session);
        result += ",\"host\":" + String(peer.role == OtaHostElection::Role::host ? "true" : "false");
        result += ",\"ready\":" + String(found ? "true" : "false");
        if (peer.hasDiagnostics) {
            const auto& d = peer.diagnostics;
            result += ",\"wifi_status\":" + String(d.wifiStatus) + ",\"udp_ready\":" + String(d.udpReady ? "true" : "false");
            result += ",\"node_ip\":\"" + IPAddress(d.localIp).toString() + "\",\"gateway\":\"" + IPAddress(d.gateway).toString() + "\"";
            result += ",\"hello_sent\":" + String(d.helloSent) + ",\"hello_failed\":" + String(d.helloFailed);
        }
        if (found) result += ",\"ip\":\"" + found->ip.toString() + "\"";
        result += "}";
    }
    result += "]}";
    server_.send(200, "application/json", result);
}

void OtaHostedStaging::stop()
{
    if (serving_) server_.stop();
    udp_.stop();
    if (serving_) WiFi.softAPdisconnect(true);
    WiFi.disconnect();
    serving_ = udpReady_ = false;
}
