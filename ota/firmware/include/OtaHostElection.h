#pragma once

#include <stdint.h>
#include <stddef.h>

// Pure election state: the radio and the update network are managed separately.
namespace OtaHostElection {

enum class Role : uint8_t { candidate, follower, host };

struct Identity {
    uint32_t chipId;
    uint32_t session;
    uint32_t priority;
};

struct Announcement {
    Identity node;
    Role role;
};

struct Diagnostics {
    uint8_t wifiStatus;
    bool udpReady;
    uint32_t localIp;
    uint32_t gateway;
    uint32_t helloSent;
    uint32_t helloFailed;
};

struct PeerView {
    Identity node;
    Role role;
    bool hasDiagnostics;
    Diagnostics diagnostics;
};

class Election {
public:
    static constexpr size_t maxPeers = 16;
    static constexpr uint32_t discoveryQuietMs = 3000;
    static constexpr uint32_t peerTimeoutMs = 5000;

    explicit Election(Identity self, uint32_t now);
    void observe(const Announcement& message, uint32_t now);
    void observeDiagnostics(uint32_t chipId, uint32_t session, const Diagnostics& diagnostics);
    void tick(uint32_t now);
    void lock() { locked_ = true; }
    Role role() const { return role_; }
    Identity host() const { return host_; }
    Announcement announcement() const { return {self_, role_}; }
    bool locked() const { return locked_; }
    size_t peers(PeerView* output, size_t capacity) const;

private:
    struct Peer { Identity node; uint32_t lastSeen; bool used; Role role; bool hasDiagnostics; Diagnostics diagnostics; };
    static bool higher(const Identity& left, const Identity& right);
    static bool sameSession(const Identity& left, const Identity& right);
    void expire(uint32_t now);
    Identity self_;
    Identity host_{};
    Role role_ = Role::candidate;
    Peer peers_[maxPeers]{};
    uint32_t lastDiscovery_;
    uint32_t lastHostSeen_ = 0;
    bool locked_ = false;
};
}  // namespace OtaHostElection
