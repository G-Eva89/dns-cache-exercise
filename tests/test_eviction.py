from dns_cache.cache import DnsCache
from dns_cache.resolver import FakeResolver


def test_eviction_caps_cache_at_max_size(resolver: FakeResolver, clock):
    for i in range(5):
        resolver.set_result(f"host{i}.example.com", [f"10.0.0.{i}"], ttl=60)
    cache = DnsCache(resolver, now=clock, max_size=3)

    for i in range(5):
        cache.resolve(f"host{i}.example.com")
        clock.advance(1)

    assert cache.stats().entries == 3


def test_evicted_entry_removed_from_forward_and_reverse(resolver: FakeResolver, clock):
    for i in range(3):
        resolver.set_result(f"host{i}.example.com", [f"10.0.0.{i}"], ttl=60)
    cache = DnsCache(resolver, now=clock, max_size=2)

    cache.resolve("host0.example.com")
    clock.advance(1)
    cache.resolve("host1.example.com")
    clock.advance(1)
    cache.resolve("host2.example.com")  # evicts host0 (oldest last_queried_at)

    assert cache.lookup_fqdns_by_ip("10.0.0.0") == []
    resolver.calls.clear()

    cache.resolve("host0.example.com")
    assert resolver.calls == ["host0.example.com"]


def test_recently_touched_entry_survives_eviction(resolver: FakeResolver, clock):
    for i in range(3):
        resolver.set_result(f"host{i}.example.com", [f"10.0.0.{i}"], ttl=60)
    cache = DnsCache(resolver, now=clock, max_size=2)

    cache.resolve("host0.example.com")
    clock.advance(1)
    cache.resolve("host1.example.com")
    clock.advance(1)

    cache.resolve("host0.example.com")  # touch host0, making host1 the oldest
    clock.advance(1)
    cache.resolve("host2.example.com")  # should evict host1, not host0

    assert cache.lookup_fqdns_by_ip("10.0.0.0") == ["host0.example.com"]
    assert cache.lookup_fqdns_by_ip("10.0.0.1") == []
