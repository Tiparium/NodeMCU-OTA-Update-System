#include "OtaHostElection.h"
#include "OtaStatusLed.h"
#include <cassert>

using namespace OtaHostElection;

int main()
{
    assert(OtaStatusLed::illuminated(Role::host, 0));
    assert(!OtaStatusLed::illuminated(Role::host, 150));
    assert(OtaStatusLed::illuminated(Role::host, 300));
    assert(!OtaStatusLed::illuminated(Role::host, 500));
    assert(OtaStatusLed::illuminated(Role::follower, 0));
    assert(!OtaStatusLed::illuminated(Role::follower, 1000));
    // A new participant restarts the discovery quiet period.
    Election waiting({10, 1, 10}, 0);
    waiting.observe({{11, 1, 5}, Role::candidate}, 2500);
    waiting.tick(3000);
    assert(waiting.role() == Role::candidate);
    waiting.tick(5500);
    assert(waiting.role() == Role::host);

    // A silent higher-priority candidate expires; it cannot block forever.
    Election recovering({20, 1, 5}, 0);
    recovering.observe({{21, 1, 10}, Role::candidate}, 0);
    recovering.tick(3000);
    assert(recovering.role() == Role::candidate);
    recovering.tick(5000);
    assert(recovering.role() == Role::host);

    // A stale host with the same ID but a new session is a different host.
    Election follower({30, 1, 1}, 0);
    follower.observe({{31, 1, 10}, Role::host}, 0);
    follower.observe({{31, 2, 20}, Role::host}, 100);
    assert(follower.host().session == 2);

    // Timers use unsigned elapsed time and continue across millis() rollover.
    Election rollover({40, 1, 1}, UINT32_MAX - 999);
    rollover.tick(2000);
    assert(rollover.role() == Role::host);
    const Identity a{1, 11, 100}, b{2, 22, 200}, c{3, 33, 300};
    Election contenderA(a, 0), contenderB(b, 0), contenderC(c, 0);
    contenderA.observe(contenderB.announcement(), 100);
    contenderA.observe(contenderC.announcement(), 100);
    contenderB.observe(contenderA.announcement(), 100);
    contenderB.observe(contenderC.announcement(), 100);
    contenderC.observe(contenderA.announcement(), 100);
    contenderC.observe(contenderB.announcement(), 100);
    contenderA.tick(3100); contenderB.tick(3100); contenderC.tick(3100);
    assert(contenderA.role() == Role::candidate);
    assert(contenderB.role() == Role::candidate);
    assert(contenderC.role() == Role::host);
    contenderA.observe(contenderC.announcement(), 3200);
    contenderB.observe(contenderC.announcement(), 3200);
    assert(contenderA.host().chipId == c.chipId && contenderB.host().chipId == c.chipId);
    Diagnostics report{3, true, 1, 2, 5, 0};
    contenderC.observeDiagnostics(b.chipId, b.session + 1, report);
    PeerView observed[Election::maxPeers]{};
    size_t peerCount = contenderC.peers(observed, Election::maxPeers);
    for (size_t i = 0; i < peerCount; ++i) assert(!observed[i].hasDiagnostics);
    contenderC.observeDiagnostics(b.chipId, b.session, report);
    peerCount = contenderC.peers(observed, Election::maxPeers);
    bool foundReport = false;
    for (size_t i = 0; i < peerCount; ++i)
        if (observed[i].node.chipId == b.chipId) foundReport = observed[i].hasDiagnostics && observed[i].diagnostics.helloSent == 5;
    assert(foundReport);
    Election first(a, 0);
    first.tick(3000);
    assert(first.role() == Role::host);

    // A late arrival follows the established host despite its higher roll.
    Election late(c, 4000);
    late.observe(first.announcement(), 4100);
    late.tick(8000);
    assert(late.role() == Role::follower && late.host().chipId == a.chipId);

    // Competing hosts converge on the higher roll; followers do not preempt.
    Election competing(b, 0);
    competing.tick(3000);
    first.observe(competing.announcement(), 4500);
    assert(first.role() == Role::follower && first.host().chipId == b.chipId);
    competing.observe(late.announcement(), 4500);
    assert(competing.role() == Role::host);

    // A missing host triggers a fresh staging election; a locked pass doesn't.
    first.tick(9500);
    assert(first.role() == Role::candidate);
    first.tick(12500);
    assert(first.role() == Role::host);
    late.lock();
    late.tick(20000);
    assert(late.role() == Role::follower);
    late.observe({b, Role::host}, 20100);
    assert(late.host().chipId == a.chipId);

    // Tied priorities use the hardware ID.
    Election low({5, 1, 77}, 0), high({6, 1, 77}, 0);
    low.tick(3000); high.tick(3000);
    low.observe(high.announcement(), 3500);
    assert(low.role() == Role::follower && low.host().chipId == 6);
    return 0;
}
