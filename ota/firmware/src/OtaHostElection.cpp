#include "OtaHostElection.h"

namespace OtaHostElection {

Election::Election(Identity self, uint32_t now) : self_(self), lastDiscovery_(now) {}

bool Election::higher(const Identity& left, const Identity& right)
{
    if (left.priority != right.priority) return left.priority > right.priority;
    return left.chipId > right.chipId;
}

bool Election::sameSession(const Identity& left, const Identity& right)
{
    return left.chipId == right.chipId && left.session == right.session;
}

void Election::expire(uint32_t now)
{
    for (auto& peer : peers_) {
        if (peer.used && now - peer.lastSeen >= peerTimeoutMs) peer.used = false;
    }
}

void Election::observe(const Announcement& message, uint32_t now)
{
    if (locked_ || message.node.chipId == self_.chipId || message.node.chipId == 0) return;
    expire(now);
    Peer* slot = nullptr;
    for (auto& peer : peers_) {
        if (peer.used && peer.node.chipId == message.node.chipId) { slot = &peer; break; }
        if (!peer.used && slot == nullptr) slot = &peer;
    }
    if (slot == nullptr) return;
    const bool isNew = !slot->used || !sameSession(slot->node, message.node);
    if (isNew) *slot = {};
    slot->node = message.node;
    slot->lastSeen = now;
    slot->used = true;
    slot->role = message.role;
    // Only a newly discovered session extends the candidate quiet period.
    if (isNew && role_ == Role::candidate) lastDiscovery_ = now;

    // An established host takes precedence over candidates, including late
    // arrivals with a higher roll. Competing hosts resolve by priority and ID.
    if (message.role != Role::host) return;
    if (role_ == Role::host && !higher(message.node, self_)) return;
    if (role_ == Role::follower && !sameSession(host_, message.node)
        && !higher(message.node, host_)) return;
    host_ = message.node;
    lastHostSeen_ = now;
    role_ = Role::follower;
}

size_t Election::peers(PeerView* output, size_t capacity) const
{
    size_t count = 0;
    for (const auto& peer : peers_) {
        if (peer.used && count < capacity) output[count++] = {peer.node, peer.role, peer.hasDiagnostics, peer.diagnostics};
    }
    return count;
}

void Election::observeDiagnostics(uint32_t chipId, uint32_t session, const Diagnostics& diagnostics)
{
    if (locked_) return;
    for (auto& peer : peers_) {
        if (peer.used && peer.node.chipId == chipId && peer.node.session == session) {
            peer.hasDiagnostics = true;
            peer.diagnostics = diagnostics;
            return;
        }
    }
}

void Election::tick(uint32_t now)
{
    if (locked_) return;
    expire(now);
    // Before locking, a missing host restarts discovery; a locked pass never
    // elects a replacement during an update.
    if (role_ == Role::follower && now - lastHostSeen_ >= peerTimeoutMs) {
        role_ = Role::candidate;
        host_ = {};
        lastDiscovery_ = now;
    }
    if (role_ != Role::candidate || now - lastDiscovery_ < discoveryQuietMs) return;
    // Promote only when discovery is quiet and no live peer outranks us.
    for (const auto& peer : peers_) {
        if (peer.used && higher(peer.node, self_)) return;
    }
    role_ = Role::host;
    host_ = self_;
}
}  // namespace OtaHostElection
