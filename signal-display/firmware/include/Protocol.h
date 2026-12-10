#pragma once

#include <Arduino.h>
#include <cstring>

namespace Protocol {

constexpr uint8_t protocolVersion = 3;
constexpr uint8_t magic[4] = {'M', 'N', 'E', 'T'};

struct FirmwareVersion {
    uint8_t major;
    uint8_t minor;
    uint8_t patch;
};

constexpr FirmwareVersion localFirmware = {0, 7, 0};

enum class MessageType : uint8_t {
    hello = 1,
    ping = 2,
    pong = 3,
    rssiReport = 4,
    clientObservation = 5,
};

struct __attribute__((packed)) Message {
    uint8_t magic[4];
    uint8_t protocolVersion;
    MessageType type;
    FirmwareVersion firmware;
    uint32_t chipId;
    uint32_t sequence;
    uint32_t uptimeMs;
    uint32_t bootId;
    uint32_t marker;
};

static_assert(sizeof(Message) <= 32, "Keep discovery frames small");

inline Message makeHello(uint32_t chipId, uint32_t sequence, uint32_t uptimeMs,
                         uint32_t bootId, uint32_t marker)
{
    Message message = {};
    memcpy(message.magic, magic, sizeof(magic));
    message.protocolVersion = protocolVersion;
    message.type = MessageType::hello;
    message.firmware = localFirmware;
    message.chipId = chipId;
    message.sequence = sequence;
    message.uptimeMs = uptimeMs;
    message.bootId = bootId;
    message.marker = marker;
    return message;
}

inline bool isValid(const Message& message)
{
    return memcmp(message.magic, magic, sizeof(magic)) == 0
        && message.protocolVersion == protocolVersion
        && message.type == MessageType::hello;
}

inline int compareVersions(const FirmwareVersion& lhs, const FirmwareVersion& rhs)
{
    if (lhs.major != rhs.major) return lhs.major < rhs.major ? -1 : 1;
    if (lhs.minor != rhs.minor) return lhs.minor < rhs.minor ? -1 : 1;
    if (lhs.patch != rhs.patch) return lhs.patch < rhs.patch ? -1 : 1;
    return 0;
}

}  // namespace Protocol
