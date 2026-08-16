from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address

IPAddr = IPv4Address | IPv6Address


@dataclass(frozen=True)
class CacheRecord:
    fqdn: str
    ips: frozenset[IPAddr]
    ttl: float
    fetched_at: float
    expires_at: float
    query_count: int = 0
    last_queried_at: float = 0.0
    is_negative: bool = False

    def is_expired(self, now: float) -> bool:
        return now >= self.expires_at


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0
    resolutions: int = 0
    coalesced: int = 0
    refresh_runs: int = 0
    refreshed_entries: int = 0
    refresh_failures: int = 0
    entries: int = 0
    stale_entries: int = 0

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0

    @property
    def miss_rate(self) -> float:
        total = self.hits + self.misses
        return self.misses / total if total else 0.0


@dataclass(frozen=True)
class RefreshReport:
    candidates_considered: int
    refreshed: tuple[str, ...]
    failed: tuple[str, ...]
