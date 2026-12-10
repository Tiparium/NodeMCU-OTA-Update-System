#pragma once

#include <Arduino.h>
#include "Protocol.h"

class RadioTransport {
public:
    enum class Mode : uint8_t { transmitting, sensing };

    struct ReceivedMessage {
        uint8_t sourceMac[6];
        Protocol::Message message;
        bool hasRssi;
        int8_t rssi;
    };

    struct Diagnostics {
        uint32_t receivedFrames;
        uint32_t droppedMessages;
        uint32_t sendsAccepted;
        uint32_t sendsFailed;
        uint32_t sendCallbacksOk;
        uint32_t sendCallbacksFailed;
        uint32_t modeSwitches;
    };

    bool begin(uint32_t chipId, bool listenOnly);
    void update(uint32_t now);
    bool send(const Protocol::Message& message);
    bool receive(ReceivedMessage& output);
    void stop();
    Mode mode() const { return mode_; }
    Diagnostics diagnostics() const;

private:
    static constexpr uint8_t queueSize = 8;
    static void onEspNowSend(uint8_t* mac, uint8_t status);
    static void onPromiscuousReceive(uint8_t* buffer, uint16_t length);
    void enqueue(const uint8_t* mac, const Protocol::Message& message,
                 bool hasRssi, int8_t rssi);
    void enterSensing(uint32_t now);
    void leaveSensing(uint32_t now);
    void scheduleNextSensing(uint32_t now);

    static RadioTransport* instance_;
    bool initialized_ = false;
    bool listenOnly_ = false;
    Mode mode_ = Mode::transmitting;
    uint32_t chipId_ = 0;
    uint32_t sensingEndsAt_ = 0;
    uint32_t nextSensingAt_ = 0;
    ReceivedMessage queue_[queueSize] = {};
    volatile uint8_t queueHead_ = 0;
    volatile uint8_t queueTail_ = 0;
    volatile uint32_t receivedFrames_ = 0;
    volatile uint32_t droppedMessages_ = 0;
    volatile uint32_t sendsAccepted_ = 0;
    volatile uint32_t sendsFailed_ = 0;
    volatile uint32_t sendCallbacksOk_ = 0;
    volatile uint32_t sendCallbacksFailed_ = 0;
    uint32_t modeSwitches_ = 0;
};
