from concurrent.futures import ThreadPoolExecutor

from dns_cache.cache import DnsCache
from dns_cache.resolver import FakeResolver


def test_concurrent_resolve_single_flight(resolver: FakeResolver, clock):
    resolver.set_result("example.com", ["1.2.3.4"], ttl=60)
    resolver.set_delay(0.2)
    cache = DnsCache(resolver, now=clock)

    n = 8
    with ThreadPoolExecutor(max_workers=n) as pool:
        results = list(pool.map(lambda _: cache.resolve("example.com"), range(n)))

    assert all(r == ["1.2.3.4"] for r in results)
    assert resolver.calls == ["example.com"]
    assert cache.stats().resolutions == 1
    assert cache.stats().coalesced == n - 1


def test_concurrent_resolve_different_fqdns_each_resolve_once(resolver: FakeResolver, clock):
    fqdns = [f"host{i}.example.com" for i in range(5)]
    for fqdn in fqdns:
        resolver.set_result(fqdn, ["1.2.3.4"], ttl=60)
    resolver.set_delay(0.05)
    cache = DnsCache(resolver, now=clock)

    with ThreadPoolExecutor(max_workers=len(fqdns)) as pool:
        list(pool.map(cache.resolve, fqdns))

    assert sorted(resolver.calls) == sorted(fqdns)
    assert cache.stats().resolutions == len(fqdns)


def test_thread_safety_stress_forward_reverse_invariant(resolver: FakeResolver, clock):
    fqdns = [f"host{i}.example.com" for i in range(10)]
    for i, fqdn in enumerate(fqdns):
        resolver.set_result(fqdn, [f"10.0.0.{i}"], ttl=60)
    cache = DnsCache(resolver, now=clock)

    def worker(i: int) -> None:
        fqdn = fqdns[i % len(fqdns)]
        cache.resolve(fqdn)
        cache.lookup_fqdns_by_ip(f"10.0.0.{i % len(fqdns)}")
        if i % 7 == 0:
            cache.invalidate(fqdn)

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(worker, range(200)))

    # Invariant: every fqdn listed under an IP in the reverse index must
    # still hold that IP in its forward record.
    with cache._lock:
        for ip, mapped_fqdns in cache._reverse.items():
            for fqdn in mapped_fqdns:
                record = cache._records.get(fqdn)
                assert record is not None
                assert ip in record.ips
