#pragma once

#include <Arduino.h>

namespace OtaMaintenance {

void begin();
bool configured();
bool requested(uint32_t now);
void run(uint32_t chipId);

}  // namespace OtaMaintenance
