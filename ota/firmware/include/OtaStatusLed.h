#pragma once

#include <stdint.h>
#include "OtaHostElection.h"

namespace OtaStatusLed {

// Returns the logical state; the NodeMCU onboard LED is active-low.
inline bool illuminated(OtaHostElection::Role role, uint32_t elapsedMs)
{
    if (role == OtaHostElection::Role::host) {
        const uint32_t phase = elapsedMs % 2000;
        return phase < 120 || (phase >= 250 && phase < 370);
    }
    return (elapsedMs / 1000) % 2 == 0;
}
}  // namespace OtaStatusLed
