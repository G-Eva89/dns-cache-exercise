import threading
import time
from concurrent.futures import Future
from dataclasses import replace
from ipaddress import ip_address
from typing import Callable

from dns_cache.models import CacheRecord, CacheStats, IPAddr, RefreshReport
from dns_cache.resolver import ResolutionError, Resolver, ResolverResult


def _normalize(fqdn: str) -> str:
    return fqdn.strip().rstrip(".").lower()


class DnsCache:
    def __init__(
        self,
        resolver: Resolver,
        *,
        top_n: int = 10,
        refresh_fraction: float = 0.2,
        now: Callable[[], float] = time.monotonic,
        negative_ttl: float = 5.0,
        max_size: int | None = None,
    ):
        self._resolver = resolver
        self._top_n = top_n
        self._refresh_fraction = refresh_fraction
        self._now = now
        self._negative_ttl = negative_ttl
        self._max_size = max_size
        self._lock = threading.RLock()
        self._records: dict[str, CacheRecord] = {}
        self._reverse: dict[IPAddr, set[str]] = {}
        self._inflight: dict[str, Future] = {}
        self._stats = CacheStats()

    def resolve(self, fqdn: str) -> list[str]:
        fqdn = _normalize(fqdn)
        now = self._now()
        with self._lock:
            record = self._records.get(fqdn)
            if record is not None and not record.is_expired(now):
                self._stats.hits += 1
                record = self._touch_locked(fqdn, record, now)
                if record.is_negative:
                    raise ResolutionError(f"{fqdn}: cached negative result")
                return [str(ip) for ip in record.ips]
            self._stats.misses += 1
            future = self._inflight.get(fqdn)
            if future is None:
                future = Future()
                self._inflight[fqdn] = future
                leader = True
            else:
                self._stats.coalesced += 1
                leader = False

        if leader:
            self._do_resolve(fqdn, future)

        record = future.result()
        with self._lock:
            record = self._touch_locked(fqdn, self._records.get(fqdn, record), self._now())
        return [str(ip) for ip in record.ips]

    def lookup_fqdns_by_ip(self, ip: str) -> list[str]:
        addr = ip_address(ip)
        now = self._now()
        with self._lock:
            candidates = self._reverse.get(addr, ())
            return [
                fqdn
                for fqdn in candidates
                if (r := self._records.get(fqdn)) is not None
                and not r.is_expired(now)
                and not r.is_negative
            ]

    def invalidate(self, fqdn: str) -> bool:
        fqdn = _normalize(fqdn)
        with self._lock:
            record = self._records.pop(fqdn, None)
            if record is None:
                return False
            self._prune_reverse_locked(fqdn, record.ips)
            return True

    def refresh_popular_entries(self, top_n: int | None = None) -> RefreshReport:
        n = top_n if top_n is not None else self._top_n
        now = self._now()
        with self._lock:
            candidates = [
                r
                for r in self._records.values()
                if not r.is_negative
                and r.fqdn not in self._inflight
                and self._is_near_expiry(r, now)
            ]
            candidates.sort(key=lambda r: r.query_count, reverse=True)
            selected = candidates[:n]
            futures: dict[str, Future] = {}
            for record in selected:
                future = Future()
                self._inflight[record.fqdn] = future
                futures[record.fqdn] = future
            self._stats.refresh_runs += 1

        refreshed: list[str] = []
        failed: list[str] = []
        for fqdn, future in futures.items():
            self._do_resolve(fqdn, future)
            try:
                future.result()
                refreshed.append(fqdn)
            except ResolutionError:
                failed.append(fqdn)

        with self._lock:
            self._stats.refreshed_entries += len(refreshed)
            self._stats.refresh_failures += len(failed)

        return RefreshReport(len(candidates), tuple(refreshed), tuple(failed))

    def stats(self) -> CacheStats:
        now = self._now()
        with self._lock:
            stale = sum(1 for r in self._records.values() if r.is_expired(now))
            return replace(self._stats, entries=len(self._records), stale_entries=stale)

    def _is_near_expiry(self, record: CacheRecord, now: float) -> bool:
        remaining = record.expires_at - now
        return remaining <= record.ttl * self._refresh_fraction

    def _do_resolve(self, fqdn: str, future: Future) -> None:
        try:
            result = self._resolver.resolve(fqdn)
        except ResolutionError as exc:
            with self._lock:
                self._stats.resolutions += 1
                self._store_result_locked(
                    fqdn,
                    ResolverResult(ips=frozenset(), ttl=self._negative_ttl),
                    is_negative=True,
                )
                self._inflight.pop(fqdn, None)
            future.set_exception(exc)
            return

        with self._lock:
            self._stats.resolutions += 1
            record = self._store_result_locked(fqdn, result)
            self._inflight.pop(fqdn, None)
        future.set_result(record)

    def _store_result_locked(
        self, fqdn: str, result: ResolverResult, *, is_negative: bool = False
    ) -> CacheRecord:
        now = self._now()
        old = self._records.get(fqdn)
        new_ips = frozenset(result.ips)
        record = CacheRecord(
            fqdn=fqdn,
            ips=new_ips,
            ttl=result.ttl,
            fetched_at=now,
            expires_at=now + result.ttl,
            query_count=old.query_count if old else 0,
            last_queried_at=old.last_queried_at if old else now,
            is_negative=is_negative,
        )
        self._records[fqdn] = record
        if old is not None:
            self._prune_reverse_locked(fqdn, old.ips - new_ips)
        for ip in new_ips:
            self._reverse.setdefault(ip, set()).add(fqdn)
        self._evict_if_needed_locked()
        return record

    def _evict_if_needed_locked(self) -> None:
        if self._max_size is None:
            return
        while len(self._records) > self._max_size:
            # Plain dict order is insertion order, not access order, so we
            # can't evict "the first key" and call it LRU. A linear scan by
            # last_queried_at is O(n) but touches exactly this one function,
            # which is simpler to keep correct than maintaining access order
            # on every read path (OrderedDict.move_to_end on every hit).
            victim_fqdn = min(self._records, key=lambda f: self._records[f].last_queried_at)
            victim = self._records.pop(victim_fqdn)
            self._prune_reverse_locked(victim_fqdn, victim.ips)

    def _prune_reverse_locked(self, fqdn: str, ips: frozenset[IPAddr]) -> None:
        for ip in ips:
            fqdns = self._reverse.get(ip)
            if fqdns:
                fqdns.discard(fqdn)
                if not fqdns:
                    del self._reverse[ip]

    def _touch_locked(self, fqdn: str, record: CacheRecord, now: float) -> CacheRecord:
        record = replace(record, query_count=record.query_count + 1, last_queried_at=now)
        self._records[fqdn] = record
        return record
