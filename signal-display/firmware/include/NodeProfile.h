#pragma once

#include <Arduino.h>

namespace NodeProfile {

enum class Role : uint8_t {
    unassigned,
    mobile,
    display,
};

struct Profile {
    const char* name;
    const char* project;
    Role role;
    bool displayEnabled;
    uint8_t colorRed;
    uint8_t colorGreen;
    uint8_t colorBlue;
};

Profile resolve(uint32_t chipId);
uint32_t mobileChipId();
const char* roleName(Role role);

}  // namespace NodeProfile
