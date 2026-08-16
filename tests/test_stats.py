from dns_cache.cache import DnsCache
from dns_cache.resolver import FakeResolver


def test_stats_counts_hits_misses_resolutions_coalesced_refresh(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.1.1.1"], ttl=10)
    cache = DnsCache(resolver, now=clock)

    cache.resolve("example.com")  # miss + resolution
    cache.resolve("example.com")  # hit

    clock.advance(9)
    cache.refresh_popular_entries()

    stats = cache.stats()
    assert stats.misses == 1
    assert stats.hits == 1
    assert stats.resolutions == 2
    assert stats.refresh_runs == 1
    assert stats.refreshed_entries == 1
    assert stats.entries == 1


def test_stats_entries_reflects_cache_size(resolver: FakeResolver, clock):
    resolver.set_result("a.example.com", ["1.1.1.1"], ttl=60)
    resolver.set_result("b.example.com", ["2.2.2.2"], ttl=60)
    cache = DnsCache(resolver, now=clock)

    cache.resolve("a.example.com")
    cache.resolve("b.example.com")

    assert cache.stats().entries == 2

    cache.invalidate("a.example.com")
    assert cache.stats().entries == 1


def test_hit_rate_and_miss_rate_computed_correctly(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.1.1.1"], ttl=60)
    cache = DnsCache(resolver, now=clock)

    cache.resolve("example.com")  # miss
    cache.resolve("example.com")  # hit
    cache.resolve("example.com")  # hit
    cache.resolve("example.com")  # hit

    stats = cache.stats()
    assert stats.hit_rate == 0.75
    assert stats.miss_rate == 0.25


def test_hit_rate_zero_when_no_queries(resolver: FakeResolver, clock):
    cache = DnsCache(resolver, now=clock)

    stats = cache.stats()
    assert stats.hit_rate == 0.0
    assert stats.miss_rate == 0.0


def test_stale_entry_count_reflects_expired_not_evicted(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.1.1.1"], ttl=10)
    cache = DnsCache(resolver, now=clock)
    cache.resolve("example.com")

    clock.advance(11)

    stats = cache.stats()
    assert stats.stale_entries == 1
    assert stats.entries == 1


def test_stale_entry_count_excludes_fresh_entries(resolver: FakeResolver, clock):
    resolver.set_result("stale.example.com", ["1.1.1.1"], ttl=10)
    resolver.set_result("fresh.example.com", ["2.2.2.2"], ttl=60)
    cache = DnsCache(resolver, now=clock)
    cache.resolve("stale.example.com")
    cache.resolve("fresh.example.com")

    clock.advance(11)

    stats = cache.stats()
    assert stats.stale_entries == 1
    assert stats.entries == 2
