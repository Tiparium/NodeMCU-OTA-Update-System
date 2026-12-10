#pragma once

#include <Arduino.h>

// Authenticated firmware receiver. The caller owns Wi-Fi and decides when
// maintenance mode starts and ends; the LED project is not involved.
class OtaUploadService {
public:
    bool begin(uint32_t chipId);
    void update();
    void stop();

private:
    bool active_ = false;
};
