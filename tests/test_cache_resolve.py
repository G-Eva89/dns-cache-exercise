from dns_cache.cache import DnsCache
from dns_cache.resolver import FakeResolver, ResolutionError
import pytest


def test_resolve_hits_cache_without_second_resolver_call(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.2.3.4"], ttl=60)
    cache = DnsCache(resolver, now=clock)

    first = cache.resolve("example.com")
    second = cache.resolve("example.com")

    assert first == ["1.2.3.4"]
    assert second == ["1.2.3.4"]
    assert resolver.calls == ["example.com"]
    assert cache.stats().hits == 1
    assert cache.stats().misses == 1


def test_resolve_miss_calls_resolver_once(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.2.3.4"], ttl=60)
    cache = DnsCache(resolver, now=clock)

    cache.resolve("example.com")

    assert cache.stats().misses == 1
    assert cache.stats().resolutions == 1


def test_resolve_failure_propagates(resolver: FakeResolver, clock):
    resolver.set_failure("nosuchhost.example.com")
    cache = DnsCache(resolver, now=clock)

    with pytest.raises(ResolutionError):
        cache.resolve("nosuchhost.example.com")


def test_expired_entry_triggers_new_resolution(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.2.3.4"], ttl=10)
    cache = DnsCache(resolver, now=clock)

    cache.resolve("example.com")
    clock.advance(11)
    resolver.set_result("example.com", ["9.9.9.9"], ttl=10)
    result = cache.resolve("example.com")

    assert result == ["9.9.9.9"]
    assert resolver.calls == ["example.com", "example.com"]


def test_fqdn_normalization_shares_cache_entry(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.2.3.4"], ttl=60)
    cache = DnsCache(resolver, now=clock)

    cache.resolve("Example.com.")
    cache.resolve("EXAMPLE.COM")

    assert resolver.calls == ["example.com"]
