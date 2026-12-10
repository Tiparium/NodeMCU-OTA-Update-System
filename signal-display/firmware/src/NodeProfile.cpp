#include "NodeProfile.h"

namespace NodeProfile {
namespace {
struct GeneratedProfile {
    uint32_t chipId;
    const char* name;
    const char* project;
    Role role;
    bool displayEnabled;
    uint8_t colorRed;
    uint8_t colorGreen;
    uint8_t colorBlue;
};

#include "NodeProfiles.generated.h"
}  // namespace

Profile resolve(uint32_t chipId)
{
    for (const GeneratedProfile& profile : generatedProfiles) {
        if (profile.chipId == chipId) {
            return {profile.name, profile.project, profile.role, profile.displayEnabled,
                profile.colorRed, profile.colorGreen, profile.colorBlue};
        }
    }
    return {"unregistered", "", Role::unassigned, false,
        defaultProjectColorRed, defaultProjectColorGreen, defaultProjectColorBlue};
}

uint32_t mobileChipId()
{
    for (const GeneratedProfile& profile : generatedProfiles) {
        if (profile.role == Role::mobile) return profile.chipId;
    }
    return 0;
}

const char* roleName(Role role)
{
    switch (role) {
    case Role::mobile:
        return "mobile";
    case Role::display:
        return "display";
    default:
        return "unassigned";
    }
}

}  // namespace NodeProfile
