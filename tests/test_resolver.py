import pytest

from dns_cache.resolver import FakeResolver, ResolutionError


def test_set_result_returns_scripted_ips(resolver: FakeResolver):
    resolver.set_result("example.com", ["1.2.3.4", "5.6.7.8"], ttl=30)
    result = resolver.resolve("example.com")
    assert {str(ip) for ip in result.ips} == {"1.2.3.4", "5.6.7.8"}
    assert result.ttl == 30


def test_unscripted_fqdn_raises(resolver: FakeResolver):
    with pytest.raises(ResolutionError):
        resolver.resolve("unknown.example.com")


def test_set_failure_raises(resolver: FakeResolver):
    resolver.set_result("example.com", ["1.2.3.4"])
    resolver.set_failure("example.com")
    with pytest.raises(ResolutionError):
        resolver.resolve("example.com")


def test_calls_are_logged(resolver: FakeResolver):
    resolver.set_result("example.com", ["1.2.3.4"])
    resolver.resolve("example.com")
    resolver.resolve("example.com")
    assert resolver.calls == ["example.com", "example.com"]
