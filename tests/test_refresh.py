import random
import time

from dns_cache.cache import DnsCache
from dns_cache.refresher import BackgroundRefresher
from dns_cache.resolver import FakeResolver


def test_refresh_selects_top_n_by_query_count_near_expiry(resolver: FakeResolver, clock):
    resolver.set_result("popular.example.com", ["1.1.1.1"], ttl=10)
    resolver.set_result("rare.example.com", ["2.2.2.2"], ttl=10)
    cache = DnsCache(resolver, now=clock, refresh_fraction=0.2, top_n=1)

    cache.resolve("popular.example.com")
    cache.resolve("popular.example.com")
    cache.resolve("popular.example.com")
    cache.resolve("rare.example.com")

    # Move within the last 20% of the 10s TTL (i.e. remaining <= 2s).
    clock.advance(8.5)
    resolver.calls.clear()

    report = cache.refresh_popular_entries()

    assert report.refreshed == ("popular.example.com",)
    assert resolver.calls == ["popular.example.com"]


def test_refresh_ignores_entries_not_near_expiry(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.1.1.1"], ttl=100)
    cache = DnsCache(resolver, now=clock, refresh_fraction=0.2)
    cache.resolve("example.com")
    resolver.calls.clear()

    report = cache.refresh_popular_entries()

    assert report.refreshed == ()
    assert resolver.calls == []


def test_refresh_updates_expiry_and_ips(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.1.1.1"], ttl=10)
    cache = DnsCache(resolver, now=clock)
    cache.resolve("example.com")

    clock.advance(9)
    resolver.set_result("example.com", ["9.9.9.9"], ttl=10)
    cache.refresh_popular_entries()

    # No new resolver call should be triggered by resolve() right after refresh.
    resolver.calls.clear()
    result = cache.resolve("example.com")

    assert result == ["9.9.9.9"]
    assert resolver.calls == []


def test_refresh_skips_fqdn_already_inflight(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.1.1.1"], ttl=10)
    cache = DnsCache(resolver, now=clock)
    cache.resolve("example.com")
    clock.advance(9)

    from concurrent.futures import Future

    fake_future = Future()
    cache._inflight["example.com"] = fake_future
    try:
        report = cache.refresh_popular_entries()
        assert report.refreshed == ()
        assert report.candidates_considered == 0
    finally:
        fake_future.set_result(None)
        cache._inflight.pop("example.com", None)


def test_refresh_records_failures(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.1.1.1"], ttl=10)
    cache = DnsCache(resolver, now=clock)
    cache.resolve("example.com")

    clock.advance(9)
    resolver.set_failure("example.com")
    report = cache.refresh_popular_entries()

    assert report.failed == ("example.com",)
    assert cache.stats().refresh_failures == 1


def test_background_refresher_smoke(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.1.1.1"], ttl=10)
    cache = DnsCache(resolver, now=clock)
    cache.resolve("example.com")
    clock.advance(9)
    resolver.calls.clear()

    refresher = BackgroundRefresher(cache, interval=0.05)
    refresher.start()
    try:
        deadline = time.monotonic() + 2.0
        while not resolver.calls and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        refresher.stop(timeout=1.0)

    assert resolver.calls == ["example.com"]


def test_next_interval_within_jitter_bounds(resolver: FakeResolver, clock):
    cache = DnsCache(resolver, now=clock)
    refresher = BackgroundRefresher(cache, interval=1.0, jitter=0.3, random_source=random.Random(1))

    for _ in range(50):
        assert 0.7 <= refresher._next_interval() <= 1.3


def test_next_interval_clamps_to_nonnegative(resolver: FakeResolver, clock):
    cache = DnsCache(resolver, now=clock)
    refresher = BackgroundRefresher(cache, interval=0.1, jitter=5.0, random_source=random.Random(1))

    assert all(refresher._next_interval() >= 0.0 for _ in range(50))


def test_next_interval_without_jitter_is_unchanged(resolver: FakeResolver, clock):
    cache = DnsCache(resolver, now=clock)
    refresher = BackgroundRefresher(cache, interval=2.5)

    assert refresher._next_interval() == 2.5


def test_background_refresher_smoke_with_jitter(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.1.1.1"], ttl=10)
    cache = DnsCache(resolver, now=clock)
    cache.resolve("example.com")
    clock.advance(9)
    resolver.calls.clear()

    refresher = BackgroundRefresher(cache, interval=0.05, jitter=0.02)
    refresher.start()
    try:
        deadline = time.monotonic() + 2.0
        while not resolver.calls and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        refresher.stop(timeout=1.0)

    assert resolver.calls == ["example.com"]
