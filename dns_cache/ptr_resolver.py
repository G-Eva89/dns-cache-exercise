import socket
from typing import Protocol


class PtrResolver(Protocol):
    def resolve_ptr(self, ip: str) -> str | None: ...


class FakePtrResolver:
    """Deterministic, in-memory PTR resolver for tests."""

    def __init__(self):
        self._names: dict[str, str] = {}
        self.calls: list[str] = []

    def set_name(self, ip: str, hostname: str) -> None:
        self._names[ip] = hostname

    def resolve_ptr(self, ip: str) -> str | None:
        self.calls.append(ip)
        return self._names.get(ip)


class SystemPtrResolver:
    """Real reverse-DNS lookup using socket.gethostbyaddr.

    This is intentionally a separate, standalone class rather than a method
    on DnsCache: DnsCache.lookup_fqdns_by_ip() is local-cache-only and
    network-free by requirement, while PTR lookup is an independent,
    possibly-live-network operation that is never cross-checked against the
    forward cache. Keeping them apart avoids conflating the two.
    """

    def resolve_ptr(self, ip: str) -> str | None:
        try:
            hostname, _, _ = socket.gethostbyaddr(ip)
        except (socket.herror, socket.gaierror):
            return None
        return hostname
