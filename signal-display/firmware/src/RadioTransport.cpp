#include "RadioTransport.h"

#include <ESP8266WiFi.h>
#include <cstring>
#include "ProjectConfig.h"

extern "C" {
#include <espnow.h>
#include <user_interface.h>
}

namespace {
constexpr uint8_t broadcastAddress[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

struct RxControl {
    signed rssi : 8; unsigned rate : 4; unsigned isGroup : 1; unsigned : 1;
    unsigned sigMode : 2; unsigned legacyLength : 12; unsigned daMatch0 : 1;
    unsigned daMatch1 : 1; unsigned bssidMatch0 : 1; unsigned bssidMatch1 : 1;
    unsigned mcs : 7; unsigned cwb : 1; unsigned htLength : 16;
    unsigned smoothing : 1; unsigned notSounding : 1; unsigned : 1;
    unsigned aggregation : 1; unsigned stbc : 2; unsigned fecCoding : 1;
    unsigned shortGuardInterval : 1; unsigned rxEndState : 8;
    unsigned ampduCount : 8; unsigned channel : 4; unsigned : 12;
};

struct SnifferBuffer {
    RxControl rxControl;
    uint8_t frame[112];
    uint16_t packetCount;
    uint16_t packetLength;
};

static_assert(sizeof(SnifferBuffer) == 128, "Unexpected ESP8266 sniffer ABI");

constexpr uint8_t actionFrameTypeSubtype = 0xD0;
constexpr uint8_t vendorActionCategory = 0x7F;
constexpr uint8_t vendorElementId = 0xDD;
constexpr uint8_t espNowOui[3] = {0x18, 0xFE, 0x34};
constexpr uint8_t espNowElementType = 0x04;
constexpr size_t ieee80211HeaderBytes = 24;

bool parseEspNowFrame(const uint8_t* frame, size_t available, Protocol::Message& output)
{
    if (available < ieee80211HeaderBytes + 8
        || (frame[0] & 0xFC) != actionFrameTypeSubtype) return false;

    bool outerSignatureFound = false;
    for (size_t i = ieee80211HeaderBytes; i + 4 <= available && i < 40; ++i) {
        if (frame[i] == vendorActionCategory
            && memcmp(frame + i + 1, espNowOui, sizeof(espNowOui)) == 0) {
            outerSignatureFound = true;
            break;
        }
    }
    if (!outerSignatureFound) return false;

    // ESP-NOW generations differ in whether a random field precedes this IE,
    // so validate and locate it instead of assuming one fixed offset.
    for (size_t i = ieee80211HeaderBytes; i + 7 + sizeof(output) <= available; ++i) {
        if (frame[i] != vendorElementId) continue;
        const uint8_t elementLength = frame[i + 1];
        const size_t bodyBytes = elementLength >= 5 ? elementLength - 5 : 0;
        if (bodyBytes < sizeof(output)
            || memcmp(frame + i + 2, espNowOui, sizeof(espNowOui)) != 0
            || frame[i + 5] != espNowElementType) continue;
        memcpy(&output, frame + i + 7, sizeof(output));
        return Protocol::isValid(output);
    }
    return false;
}
}  // namespace

RadioTransport* RadioTransport::instance_ = nullptr;

bool RadioTransport::begin(uint32_t chipId, bool listenOnly)
{
    chipId_ = chipId;
    listenOnly_ = listenOnly;
    WiFi.mode(WIFI_STA);
    WiFi.disconnect();
    delay(100);
    wifi_set_channel(ProjectConfig::wifiChannel);
    instance_ = this;
    if (listenOnly_) {
        wifi_set_promiscuous_rx_cb(onPromiscuousReceive);
        wifi_promiscuous_enable(1);
        mode_ = Mode::sensing;
        return true;
    }
    if (esp_now_init() != 0) return false;
    initialized_ = true;
    instance_ = this;
    if (esp_now_set_self_role(ESP_NOW_ROLE_COMBO) != 0) {
        stop();
        return false;
    }
    esp_now_register_send_cb(onEspNowSend);
    if (esp_now_add_peer(const_cast<uint8_t*>(broadcastAddress), ESP_NOW_ROLE_COMBO,
                         ProjectConfig::wifiChannel, nullptr, 0) != 0) {
        stop();
        return false;
    }
    wifi_set_promiscuous_rx_cb(onPromiscuousReceive);
    return true;
}

void RadioTransport::update(uint32_t now)
{
    (void)now; // A transmits; display nodes listen continuously.
}

void RadioTransport::enterSensing(uint32_t now)
{
    mode_ = Mode::sensing;
    sensingEndsAt_ = now + ProjectConfig::sensingWindowMs;
    ++modeSwitches_;
    wifi_promiscuous_enable(1);
}

void RadioTransport::leaveSensing(uint32_t now)
{
    wifi_promiscuous_enable(0);
    wifi_set_channel(ProjectConfig::wifiChannel);
    mode_ = Mode::transmitting;
    ++modeSwitches_;
    scheduleNextSensing(now);
}

void RadioTransport::scheduleNextSensing(uint32_t now)
{
    const uint32_t jitter = (chipId_ ^ now) % ProjectConfig::sensingGapJitterMs;
    nextSensingAt_ = now + ProjectConfig::sensingGapMinMs + jitter;
}

bool RadioTransport::send(const Protocol::Message& message)
{
    if (mode_ != Mode::transmitting) return false;
    const int result = esp_now_send(const_cast<uint8_t*>(broadcastAddress),
        reinterpret_cast<uint8_t*>(const_cast<Protocol::Message*>(&message)), sizeof(message));
    if (result == 0) { ++sendsAccepted_; return true; }
    ++sendsFailed_;
    return false;
}

bool RadioTransport::receive(ReceivedMessage& output)
{
    noInterrupts();
    if (queueTail_ == queueHead_) { interrupts(); return false; }
    const uint8_t tail = queueTail_;
    memcpy(&output, &queue_[tail], sizeof(output));
    queueTail_ = (tail + 1) % queueSize;
    interrupts();
    return true;
}

void RadioTransport::stop()
{
    if (listenOnly_ || mode_ == Mode::sensing) wifi_promiscuous_enable(0);
    if (initialized_) {
        esp_now_unregister_send_cb();
        esp_now_deinit();
        initialized_ = false;
    }
    instance_ = nullptr;
}

void RadioTransport::enqueue(const uint8_t* mac, const Protocol::Message& message,
                             bool hasRssi, int8_t rssi)
{
    const uint8_t head = queueHead_;
    const uint8_t next = (head + 1) % queueSize;
    if (next == queueTail_) { ++droppedMessages_; return; }
    ReceivedMessage& event = queue_[head];
    memcpy(event.sourceMac, mac, sizeof(event.sourceMac));
    memcpy(&event.message, &message, sizeof(event.message));
    event.hasRssi = hasRssi;
    event.rssi = rssi;
    __asm__ __volatile__("" ::: "memory");
    queueHead_ = next;
}

void RadioTransport::onEspNowSend(uint8_t*, uint8_t status)
{
    if (instance_ == nullptr) return;
    if (status == 0) ++instance_->sendCallbacksOk_;
    else ++instance_->sendCallbacksFailed_;
}

void RadioTransport::onPromiscuousReceive(uint8_t* buffer, uint16_t length)
{
    if (instance_ == nullptr || buffer == nullptr || length != sizeof(SnifferBuffer)) return;
    const auto* packet = reinterpret_cast<const SnifferBuffer*>(buffer);
    Protocol::Message message;
    if (!parseEspNowFrame(packet->frame, sizeof(packet->frame), message)) return;
    ++instance_->receivedFrames_;
    instance_->enqueue(packet->frame + 10, message, true, packet->rxControl.rssi);
}

RadioTransport::Diagnostics RadioTransport::diagnostics() const
{
    noInterrupts();
    const Diagnostics result = {receivedFrames_, droppedMessages_,
        sendsAccepted_, sendsFailed_, sendCallbacksOk_,
        sendCallbacksFailed_, modeSwitches_};
    interrupts();
    return result;
}
