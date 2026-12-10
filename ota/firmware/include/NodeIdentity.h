#pragma once

#include <Arduino.h>

class NodeIdentity {
public:
    bool begin();
    uint32_t chipId() const { return chipId_; }
    const uint8_t* mac() const { return mac_; }

private:
    uint32_t chipId_ = 0;
    uint8_t mac_[6] = {};
};
