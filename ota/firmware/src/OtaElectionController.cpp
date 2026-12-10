#include "OtaElectionController.h"
#include "OtaStatusLed.h"

OtaElectionController::OtaElectionController(uint32_t chipId, uint32_t session,
                                             uint32_t priority, uint32_t now)
    : self_{chipId, session, priority}, election_(self_, now),
      lastAnnouncement_(now - 600), lastDiagnostics_(now - 300) {}

bool OtaElectionController::begin(uint8_t channel)
{
    active_ = radio_.begin(channel);
    return active_;
}

void OtaElectionController::update(uint32_t now)
{
    if (!active_) return;
    OtaHostElection::Announcement message;
    while (radio_.receive(message)) election_.observe(message, now);
    uint32_t chipId = 0, session = 0;
    OtaHostElection::Diagnostics diagnostics{};
    while (radio_.receiveDiagnostics(chipId, session, diagnostics))
        election_.observeDiagnostics(chipId, session, diagnostics);
    election_.tick(now);
    digitalWrite(LED_BUILTIN, OtaStatusLed::illuminated(election_.role(), now) ? LOW : HIGH);
    if ((!election_.locked() || election_.role() == OtaHostElection::Role::host) && now - lastAnnouncement_ >= 600) {
        lastAnnouncement_ = now;
        if (!radio_.broadcast(election_.announcement())) ++sendFailures_;
    }
    if (!election_.locked() && now - lastDiagnostics_ >= 600) {
        lastDiagnostics_ = now;
        if (!radio_.broadcastDiagnostics(self_, diagnostics_)) ++sendFailures_;
    }
}

void OtaElectionController::stop()
{
    if (active_) radio_.stop();
    active_ = false;
    digitalWrite(LED_BUILTIN, HIGH);
}
