#include "OtaElectionRadio.h"

#include <cstring>
extern "C" {
#include <espnow.h>
#include <user_interface.h>
}

namespace {
constexpr uint32_t magic = 0x4f544145; // Distinguishes election messages from sensing traffic.
constexpr uint32_t diagnosticsMagic = 0x4f544144;
constexpr uint8_t version = 1;
uint8_t broadcastMac[6] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff};
}

OtaElectionRadio* OtaElectionRadio::instance_ = nullptr;

bool OtaElectionRadio::begin(uint8_t channel)
{
    if (instance_ != nullptr || channel < 1 || channel > 13) return false;
    if (!wifi_set_channel(channel) || esp_now_init() != 0) return false;
    initialized_ = true;
    instance_ = this;
    if (esp_now_set_self_role(ESP_NOW_ROLE_COMBO) != 0 ||
        esp_now_register_recv_cb(onReceive) != 0 ||
        esp_now_add_peer(broadcastMac, ESP_NOW_ROLE_COMBO, channel, nullptr, 0) != 0) {
        stop();
        return false;
    }
    return true;
}

void OtaElectionRadio::stop()
{
    if (initialized_) {
        esp_now_unregister_recv_cb();
        esp_now_deinit();
        initialized_ = false;
    }
    if (instance_ == this) instance_ = nullptr;
    head_ = tail_ = 0;
    diagnosticHead_ = diagnosticTail_ = 0;
}

bool OtaElectionRadio::broadcastDiagnostics(const OtaHostElection::Identity& node,
                                            const OtaHostElection::Diagnostics& diagnostics)
{
    if (!initialized_) return false;
    DiagnosticFrame frame{diagnosticsMagic, version, node.chipId, node.session,
        diagnostics.wifiStatus, static_cast<uint8_t>(diagnostics.udpReady),
        diagnostics.localIp, diagnostics.gateway, diagnostics.helloSent, diagnostics.helloFailed};
    return esp_now_send(broadcastMac, reinterpret_cast<uint8_t*>(&frame), sizeof(frame)) == 0;
}

bool OtaElectionRadio::broadcast(const OtaHostElection::Announcement& announcement)
{
    if (!initialized_) return false;
    Frame frame{magic, version, static_cast<uint8_t>(announcement.role),
                announcement.node.chipId, announcement.node.session, announcement.node.priority};
    return esp_now_send(broadcastMac, reinterpret_cast<uint8_t*>(&frame), sizeof(frame)) == 0;
}

void OtaElectionRadio::onReceive(uint8_t*, uint8_t* payload, uint8_t length)
{
    if (instance_ == nullptr || payload == nullptr) return;
    if (length == sizeof(DiagnosticFrame)) {
        DiagnosticFrame frame;
        memcpy(&frame, payload, sizeof(frame));
        if (frame.magic != diagnosticsMagic || frame.version != version || frame.chipId == 0 || frame.udpReady > 1) return;
        const uint8_t next = (instance_->diagnosticHead_ + 1) % queueSize;
        if (next == instance_->diagnosticTail_) return;
        instance_->diagnosticQueue_[instance_->diagnosticHead_] = frame;
        __asm__ __volatile__("" ::: "memory");
        instance_->diagnosticHead_ = next;
        return;
    }
    if (length != sizeof(Frame)) return;
    Frame frame;
    memcpy(&frame, payload, sizeof(frame));
    if (frame.magic != magic || frame.version != version || frame.chipId == 0 ||
        frame.role > static_cast<uint8_t>(OtaHostElection::Role::host)) return;
    const uint8_t next = (instance_->head_ + 1) % queueSize;
    if (next == instance_->tail_) return;
    instance_->queue_[instance_->head_] = frame;
    __asm__ __volatile__("" ::: "memory");
    instance_->head_ = next;
}

bool OtaElectionRadio::receiveDiagnostics(uint32_t& chipId, uint32_t& session,
                                          OtaHostElection::Diagnostics& diagnostics)
{
    noInterrupts();
    if (diagnosticTail_ == diagnosticHead_) { interrupts(); return false; }
    const DiagnosticFrame frame = diagnosticQueue_[diagnosticTail_];
    diagnosticTail_ = (diagnosticTail_ + 1) % queueSize;
    interrupts();
    chipId = frame.chipId;
    session = frame.session;
    diagnostics = {frame.wifiStatus, frame.udpReady != 0, frame.localIp, frame.gateway,
                   frame.helloSent, frame.helloFailed};
    return true;
}

bool OtaElectionRadio::receive(OtaHostElection::Announcement& announcement)
{
    noInterrupts();
    if (tail_ == head_) { interrupts(); return false; }
    const Frame frame = queue_[tail_];
    tail_ = (tail_ + 1) % queueSize;
    interrupts();
    announcement = {{frame.chipId, frame.session, frame.priority},
                    static_cast<OtaHostElection::Role>(frame.role)};
    return true;
}
