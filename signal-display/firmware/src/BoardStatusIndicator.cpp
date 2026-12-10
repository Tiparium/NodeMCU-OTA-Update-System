#include "BoardStatusIndicator.h"

namespace {
bool deadlineReached(uint32_t now, uint32_t deadline)
{
    return static_cast<int32_t>(now - deadline) >= 0;
}

void setOnboardLed(bool on)
{
    // The NodeMCU onboard LED is active-low.
    digitalWrite(LED_BUILTIN, on ? LOW : HIGH);
}
}  // namespace

void BoardStatusIndicator::beginUnassigned()
{
    pinMode(LED_BUILTIN, OUTPUT);
    setOnboardLed(false);
    active_ = true;
    phase_ = 0;
    nextTransitionAt_ = 0;
}

void BoardStatusIndicator::update(uint32_t now)
{
    if (!active_ || !deadlineReached(now, nextTransitionAt_)) return;

    // Six phases produce ON/OFF three times. The final OFF phase is followed
    // by a longer pause before the burst repeats.
    const bool on = (phase_ % 2) == 0;
    setOnboardLed(on);
    ++phase_;
    if (phase_ >= 6) {
        phase_ = 0;
        nextTransitionAt_ = now + burstPauseMs;
    } else {
        nextTransitionAt_ = now + blinkMs;
    }
}

void BoardStatusIndicator::stop()
{
    active_ = false;
    setOnboardLed(false);
}
