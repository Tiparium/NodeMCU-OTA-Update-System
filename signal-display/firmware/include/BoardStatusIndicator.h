#pragma once

#include <Arduino.h>

class BoardStatusIndicator {
public:
    void beginUnassigned();
    void update(uint32_t now);
    void stop();

private:
    static constexpr uint32_t blinkMs = 100;
    static constexpr uint32_t burstPauseMs = 700;

    bool active_ = false;
    uint8_t phase_ = 0;
    uint32_t nextTransitionAt_ = 0;
};
