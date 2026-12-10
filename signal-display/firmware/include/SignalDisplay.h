#pragma once

#include <Adafruit_NeoPixel.h>
#include <Arduino.h>

class SignalDisplay {
public:
    void begin(uint8_t red, uint8_t green, uint8_t blue);
    void stop();
    void showSignal(int16_t rssi, uint8_t lossPercent, bool stale, uint32_t now);
    void bootFlash(uint32_t now);
    bool active() const { return active_; }

private:
    static constexpr uint8_t dataPin = D2;
    static constexpr uint8_t pixelCount = 8;
    static constexpr uint8_t brightness = 32;
    static constexpr uint8_t strengthPixels = 6;
    static_assert(strengthPixels <= pixelCount, "Invalid LED split");

    Adafruit_NeoPixel pixels_{pixelCount, dataPin, NEO_GRB + NEO_KHZ800};
    bool active_ = false;
    uint8_t red_ = 0, green_ = 0, blue_ = 0;
    uint32_t bootFlashAt_ = 0;
    bool flashing_ = false;
};
