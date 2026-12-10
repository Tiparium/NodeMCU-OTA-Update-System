#include "SignalDisplay.h"
#include <cmath>

namespace {
constexpr int weakRssiDbm = -100;
constexpr int strongRssiDbm = -35;
// 1.0 is linear; 0.5 is a square-root curve that keeps strong readings fuller.
constexpr float strengthCurveExponent = 0.5f;
constexpr int firstWarningMinimum = 96;
constexpr int severeLossPercent = 25;
}

void SignalDisplay::begin(uint8_t red, uint8_t green, uint8_t blue)
{
    red_ = red; green_ = green; blue_ = blue;
    pixels_.begin();
    pixels_.setBrightness(brightness);
    pixels_.clear();
    pixels_.show();
    active_ = true;
}

void SignalDisplay::bootFlash(uint32_t now)
{
    flashing_ = true;
    bootFlashAt_ = now;
}

void SignalDisplay::showSignal(int16_t rssi, uint8_t lossPercent, bool stale, uint32_t now)
{
    if (!active_) return;
    pixels_.clear();
    if (flashing_ && now - bootFlashAt_ < 1500) {
        if (((now - bootFlashAt_) / 250) % 2 == 0) {
            for (uint8_t i = 0; i < strengthPixels; ++i)
                pixels_.setPixelColor(i, pixels_.Color(red_, green_, blue_));
            for (uint8_t i = strengthPixels; i < pixelCount; ++i)
                pixels_.setPixelColor(i, pixels_.Color(0, 0, 255));
        }
    } else {
        flashing_ = false;
        // Provisional fixed scale; calibration will replace these limits.
        const int value = constrain(static_cast<int>(rssi), weakRssiDbm, strongRssiDbm) - weakRssiDbm;
        const float normalized = static_cast<float>(value) / (strongRssiDbm - weakRssiDbm);
        const float curved = powf(normalized, strengthCurveExponent);
        const int units = static_cast<int>(curved * strengthPixels * 255);
        for (uint8_t i = 0; i < strengthPixels; ++i) {
            int level = constrain(units - i * 255, 0, 255);
            if (stale) level /= 4;
            pixels_.setPixelColor(i, pixels_.Color(red_ * level / 255,
                green_ * level / 255, blue_ * level / 255));
        }
        const uint8_t warnings = pixelCount - strengthPixels;
        if (warnings > 0 && (lossPercent > 0 || stale)) {
            const uint8_t level = stale ? 255 : constrain(
                firstWarningMinimum + lossPercent * (255 - firstWarningMinimum) / severeLossPercent,
                firstWarningMinimum, 255);
            pixels_.setPixelColor(pixelCount - 1, pixels_.Color(0, 0, level));
        }
        if (warnings > 1 && (lossPercent >= severeLossPercent || stale)) {
            const bool on = !stale || (now / 400) % 2 == 0;
            if (on) pixels_.setPixelColor(pixelCount - 2, pixels_.Color(0, 0, 255));
        }
    }
    pixels_.show();
}

void SignalDisplay::stop()
{
    if (!active_) return;
    pixels_.clear();
    pixels_.show();
    pinMode(dataPin, INPUT);
    active_ = false;
}
