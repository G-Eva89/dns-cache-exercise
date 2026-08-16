import pytest

from dns_cache.cache import DnsCache
from dns_cache.resolver import FakeResolver, ResolutionError


def test_negative_result_is_cached_and_not_reresolved(resolver: FakeResolver, clock):
    resolver.set_failure("nosuchhost.example.com")
    cache = DnsCache(resolver, now=clock, negative_ttl=10)

    with pytest.raises(ResolutionError):
        cache.resolve("nosuchhost.example.com")
    assert resolver.calls == ["nosuchhost.example.com"]

    with pytest.raises(ResolutionError):
        cache.resolve("nosuchhost.example.com")
    assert resolver.calls == ["nosuchhost.example.com"]


def test_negative_entry_expires_and_reresolves(resolver: FakeResolver, clock):
    resolver.set_failure("example.com")
    cache = DnsCache(resolver, now=clock, negative_ttl=10)

    with pytest.raises(ResolutionError):
        cache.resolve("example.com")

    clock.advance(11)
    resolver.set_result("example.com", ["1.2.3.4"], ttl=60)

    result = cache.resolve("example.com")

    assert result == ["1.2.3.4"]
    assert resolver.calls == ["example.com", "example.com"]


def test_success_after_prior_negative_entry_clears_it(resolver: FakeResolver, clock):
    resolver.set_failure("example.com")
    cache = DnsCache(resolver, now=clock, negative_ttl=10)

    with pytest.raises(ResolutionError):
        cache.resolve("example.com")

    clock.advance(11)
    resolver.set_result("example.com", ["1.2.3.4"], ttl=60)
    cache.resolve("example.com")

    assert cache.lookup_fqdns_by_ip("1.2.3.4") == ["example.com"]


def test_negative_cache_hit_counts_as_hit_not_miss(resolver: FakeResolver, clock):
    resolver.set_failure("example.com")
    cache = DnsCache(resolver, now=clock, negative_ttl=10)

    with pytest.raises(ResolutionError):
        cache.resolve("example.com")
    with pytest.raises(ResolutionError):
        cache.resolve("example.com")

    stats = cache.stats()
    assert stats.misses == 1
    assert stats.hits == 1
