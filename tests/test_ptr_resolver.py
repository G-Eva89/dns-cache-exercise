from dns_cache.ptr_resolver import FakePtrResolver


def test_fake_ptr_resolver_returns_configured_hostname():
    resolver = FakePtrResolver()
    resolver.set_name("93.184.216.34", "example.com")

    assert resolver.resolve_ptr("93.184.216.34") == "example.com"


def test_fake_ptr_resolver_returns_none_for_unknown_ip():
    resolver = FakePtrResolver()

    assert resolver.resolve_ptr("8.8.8.8") is None


def test_fake_ptr_resolver_logs_calls():
    resolver = FakePtrResolver()
    resolver.set_name("1.2.3.4", "example.com")

    resolver.resolve_ptr("1.2.3.4")
    resolver.resolve_ptr("8.8.8.8")

    assert resolver.calls == ["1.2.3.4", "8.8.8.8"]
