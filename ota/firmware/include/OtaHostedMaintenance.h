#pragma once
#include <stdint.h>

namespace OtaHostedMaintenance {
// Owns the radio until reboot; the caller must first stop the application.
void run(uint32_t chipId);
}
