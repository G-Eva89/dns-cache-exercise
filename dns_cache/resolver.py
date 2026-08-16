import socket
import threading
import time
from dataclasses import dataclass
from ipaddress import ip_address
from typing import Protocol

from dns_cache.models import IPAddr


class ResolutionError(Exception):
    """Raised when an FQDN cannot be resolved (NXDOMAIN / lookup failure)."""


@dataclass(frozen=True)
class ResolverResult:
    ips: frozenset[IPAddr]
    ttl: float


class Resolver(Protocol):
    def resolve(self, fqdn: str) -> ResolverResult: ...


class FakeResolver:
    """Deterministic, in-memory resolver for tests.

    Results/failures are scripted per-fqdn, an artificial delay can be added
    to force overlapping calls (for single-flight tests), and every call is
    logged so tests can assert on dedup counts.
    """

    def __init__(self, default_ttl: float = 60.0):
        self._results: dict[str, ResolverResult] = {}
        self._failures: set[str] = set()
        self._default_ttl = default_ttl
        self._delay = 0.0
        self._calls_lock = threading.Lock()
        self.calls: list[str] = []

    def set_result(self, fqdn: str, ips: list[str], ttl: float | None = None) -> None:
        self._results[fqdn] = ResolverResult(
            ips=frozenset(ip_address(ip) for ip in ips),
            ttl=ttl if ttl is not None else self._default_ttl,
        )
        self._failures.discard(fqdn)

    def set_failure(self, fqdn: str) -> None:
        self._failures.add(fqdn)
        self._results.pop(fqdn, None)

    def set_delay(self, seconds: float) -> None:
        self._delay = seconds

    def resolve(self, fqdn: str) -> ResolverResult:
        with self._calls_lock:
            self.calls.append(fqdn)
        if self._delay:
            time.sleep(self._delay)
        if fqdn in self._failures:
            raise ResolutionError(f"no such host: {fqdn}")
        try:
            return self._results[fqdn]
        except KeyError as exc:
            raise ResolutionError(f"no such host: {fqdn}") from exc


class SystemResolver:
    """Real-world resolver using socket.getaddrinfo.

    The stdlib has no way to read the actual DNS TTL, so a fixed
    default_ttl is applied instead. A real TTL would require a raw DNS
    client (e.g. dnspython), which is out of scope for a stdlib-only build.
    """

    def __init__(self, default_ttl: float = 60.0):
        self._default_ttl = default_ttl

    def resolve(self, fqdn: str) -> ResolverResult:
        try:
            infos = socket.getaddrinfo(fqdn, None)
        except socket.gaierror as exc:
            raise ResolutionError(str(exc)) from exc
        ips = frozenset(ip_address(info[4][0]) for info in infos)
        return ResolverResult(ips=ips, ttl=self._default_ttl)
