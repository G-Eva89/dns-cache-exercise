from dns_cache.cache import DnsCache
from dns_cache.resolver import FakeResolver


def test_lookup_returns_all_fqdns_for_shared_ip(resolver: FakeResolver, clock):
    resolver.set_result("a.example.com", ["1.2.3.4"], ttl=60)
    resolver.set_result("b.example.com", ["1.2.3.4"], ttl=60)
    cache = DnsCache(resolver, now=clock)

    cache.resolve("a.example.com")
    cache.resolve("b.example.com")

    assert set(cache.lookup_fqdns_by_ip("1.2.3.4")) == {"a.example.com", "b.example.com"}


def test_lookup_unknown_ip_returns_empty(resolver: FakeResolver, clock):
    cache = DnsCache(resolver, now=clock)
    assert cache.lookup_fqdns_by_ip("8.8.8.8") == []


def test_lookup_excludes_expired_entries(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.2.3.4"], ttl=10)
    cache = DnsCache(resolver, now=clock)
    cache.resolve("example.com")

    clock.advance(11)

    assert cache.lookup_fqdns_by_ip("1.2.3.4") == []


def test_reresolve_with_changed_ips_updates_both_maps(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.1.1.1"], ttl=10)
    cache = DnsCache(resolver, now=clock)
    cache.resolve("example.com")
    assert cache.lookup_fqdns_by_ip("1.1.1.1") == ["example.com"]

    clock.advance(11)
    resolver.set_result("example.com", ["2.2.2.2"], ttl=10)
    cache.resolve("example.com")

    assert cache.lookup_fqdns_by_ip("1.1.1.1") == []
    assert cache.lookup_fqdns_by_ip("2.2.2.2") == ["example.com"]


def test_reresolve_partial_overlap_keeps_shared_ip(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.1.1.1", "2.2.2.2"], ttl=10)
    cache = DnsCache(resolver, now=clock)
    cache.resolve("example.com")

    clock.advance(11)
    resolver.set_result("example.com", ["2.2.2.2", "3.3.3.3"], ttl=10)
    cache.resolve("example.com")

    assert cache.lookup_fqdns_by_ip("1.1.1.1") == []
    assert cache.lookup_fqdns_by_ip("2.2.2.2") == ["example.com"]
    assert cache.lookup_fqdns_by_ip("3.3.3.3") == ["example.com"]


def test_invalidate_removes_forward_and_reverse_entries(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.2.3.4"], ttl=60)
    cache = DnsCache(resolver, now=clock)
    cache.resolve("example.com")

    assert cache.invalidate("example.com") is True
    assert cache.lookup_fqdns_by_ip("1.2.3.4") == []
    assert cache.invalidate("example.com") is False


def test_invalidate_unknown_fqdn_returns_false(resolver: FakeResolver, clock):
    cache = DnsCache(resolver, now=clock)
    assert cache.invalidate("never-resolved.example.com") is False
