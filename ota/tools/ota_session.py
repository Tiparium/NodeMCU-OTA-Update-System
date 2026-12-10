"""Staging rules for a node-hosted OTA session, independent of transport."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Node:
    chip_id: str
    session: str
    host: bool
    ready: bool
    diagnostics: tuple[int, bool, int, int] | None = field(default=None, compare=False)
    host_diagnostics: tuple[bool, int, int, int] | None = field(default=None, compare=False)
    address: str | None = None


class Staging:
    """Observe verified snapshots and lock a stable set for one update pass."""

    def __init__(self, stability_seconds: float = 3):
        if stability_seconds <= 0:
            raise ValueError("stability_seconds must be positive")
        self.stability_seconds = stability_seconds
        self.snapshot: tuple[Node, ...] = ()
        self.changed_at = 0.0
        self.locked: tuple[Node, ...] | None = None
        self.ineligible: set[tuple[str, str]] = set()

    def observe(self, nodes: list[Node], now: float, *, mac_connected: bool) -> None:
        identities = [(node.chip_id, node.session) for node in nodes]
        if len(identities) != len(set(identities)) or len({node.chip_id for node in nodes}) != len(nodes):
            raise ValueError("duplicate node identity")
        current = tuple(sorted(nodes, key=lambda node: node.chip_id))
        if self.locked is not None:
            active = {(node.chip_id, node.session) for node in current if node.ready}
            self.ineligible.update((node.chip_id, node.session) for node in self.locked
                                   if (node.chip_id, node.session) not in active)
            return
        if current != self.snapshot or mac_connected != getattr(self, "mac_connected", False):
            self.changed_at = now
        self.snapshot = current
        self.mac_connected = mac_connected

    def can_lock(self, now: float) -> bool:
        return (self.locked is None and getattr(self, "mac_connected", False)
                and bool(self.snapshot) and all(node.ready for node in self.snapshot)
                and sum(node.host for node in self.snapshot) == 1
                and now - self.changed_at >= self.stability_seconds)

    def lock(self, now: float) -> tuple[Node, ...]:
        if not self.can_lock(now):
            raise RuntimeError("OTA network is not ready to lock")
        self.locked = self.snapshot
        return self.locked


class UpdatePass:
    """Track a locked pass without relying on rebooted nodes staying online."""

    def __init__(self, participants: tuple[Node, ...]):
        if not participants or sum(node.host for node in participants) != 1:
            raise ValueError("A pass requires exactly one host")
        if len({node.chip_id for node in participants}) != len(participants):
            raise ValueError("A pass requires distinct nodes")
        self.participants = participants
        self.host = next(node for node in participants if node.host)
        self.results = {node.chip_id: "pending" for node in participants}
        self.active: Node | None = None
        self.aborted = False

    def observe(self, nodes: list[Node]) -> None:
        present = {(node.chip_id, node.session) for node in nodes if node.ready}
        host_present = (self.host.chip_id, self.host.session) in present
        # The host normally disappears when its own final upload causes a reboot;
        # that outcome is determined by the uploader, not this snapshot alone.
        if not host_present and self.active != self.host:
            self.abort()
        for node in self.participants:
            if (node.chip_id, node.session) in present:
                continue
            if self.results[node.chip_id] == "pending":
                self.results[node.chip_id] = "ineligible"
            elif self.results[node.chip_id] == "uploading" and node != self.host:
                self.results[node.chip_id] = "unknown"

    def next_node(self) -> Node | None:
        if self.aborted or self.active is not None:
            return None
        for node in self.participants:
            if not node.host and self.results[node.chip_id] == "pending":
                return node
        return self.host if self.results[self.host.chip_id] == "pending" else None

    def start(self, node: Node) -> None:
        if node != self.next_node():
            raise RuntimeError("Node is not eligible to start the next upload")
        self.active = node
        self.results[node.chip_id] = "uploading"

    def finish(self, *, uploaded: bool) -> None:
        if self.active is None:
            raise RuntimeError("No OTA upload is active")
        # Upload success does not prove that the new firmware booted.
        if self.results[self.active.chip_id] == "uploading":
            self.results[self.active.chip_id] = "uploaded" if uploaded else "unknown"
        self.active = None

    def abort(self) -> None:
        self.aborted = True
        if self.active is not None and self.results[self.active.chip_id] == "uploading":
            self.results[self.active.chip_id] = "unknown"
        for chip_id, result in self.results.items():
            if result == "pending":
                self.results[chip_id] = "not attempted"
        self.active = None
