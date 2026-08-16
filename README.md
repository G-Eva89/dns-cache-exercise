# DNS Cache & FQDN Lookup Engine

An in-memory DNS cache with bidirectional FQDN ↔ IP lookup, TTL-based
expiry, proactive refresh of frequently-used entries, and thread-safe
request coalescing.

## Running it

```bash
pip install -e ".[dev]"
pytest
```

No external services are required — the test suite runs entirely against a
`FakeResolver` (see below), never touching the network.

## API

```python
from dns_cache import DnsCache, FakeResolver

resolver = FakeResolver()
resolver.set_result("example.com", ["93.184.216.34"], ttl=60)

cache = DnsCache(resolver)
cache.resolve("example.com")            # -> ["93.184.216.34"]
cache.lookup_fqdns_by_ip("93.184.216.34")  # -> ["example.com"]
cache.refresh_popular_entries()
cache.invalidate("example.com")
cache.stats()
```

For real DNS, pass `SystemResolver()` instead of `FakeResolver()`.

## Design decisions

### Resolver abstraction

DNS lookups go through a `Resolver` `typing.Protocol` (`resolve(fqdn) ->
ResolverResult`, raising `ResolutionError` on failure) rather than an ABC —
no inheritance boilerplate is needed for a one-method interface. Two
implementations are provided:

- `FakeResolver` — scriptable, deterministic, used by every test. Supports
  per-fqdn results/failures, an artificial delay (used to force overlapping
  calls in concurrency tests), and a `calls` log for asserting dedup counts.
- `SystemResolver` — a real implementation using `socket.getaddrinfo`.
  Not exercised by tests. The stdlib has no way to read the actual DNS TTL
  from a response, so it applies a fixed `default_ttl` instead; a real TTL
  would require a raw DNS client such as `dnspython`, which is out of scope
  for a stdlib-only build.

### Cache data structures

- `_records: dict[str, CacheRecord]` — the forward map, FQDN → record.
- `_reverse: dict[IPAddr, set[str]]` — the reverse index, IP → FQDNs.
- `_inflight: dict[str, Future]` — the single-flight registry (see below).

`CacheRecord` is an **immutable** frozen dataclass (`fqdn`, `ips`, `ttl`,
`fetched_at`, `expires_at`, `query_count`, `last_queried_at`,
`is_negative`). Every update constructs a new record via
`dataclasses.replace(...)` and swaps the dict entry under the lock, so a
reader can never observe a partially-mutated record.

**Keeping the forward and reverse maps consistent** (core requirement 3)
is handled by `_store_result_locked`: when an FQDN re-resolves, it diffs
`old.ips - new.ips` to find exactly the IPs that fell off, prunes only
those from `_reverse` (deleting the reverse-index entry entirely once its
FQDN set is empty, so no dead keys accumulate), then adds the new IPs.
Both maps are written inside one lock acquisition, so no other thread can
ever observe one map updated and the other stale.

**Tradeoff on expiry vs. the reverse index**: `_reverse` is only mutated on
re-resolution or `invalidate()`, not swept proactively on pure TTL expiry.
`lookup_fqdns_by_ip()` instead filters out any FQDN whose forward record
has expired at read time. This keeps the write path simple (exactly one
place mutates `_reverse` on the resolve path) while still guaranteeing
expired entries are never *returned* — a genuinely dead entry for an FQDN
nobody re-queries just sits in memory until an eviction policy is added
(see Bonus/Not Implemented below).

### TTL and refresh policy

A cache entry is a refresh **candidate** if it is not a negative entry, not
already in flight, and is near expiry:

```
remaining = expires_at - now
candidate if remaining <= ttl * refresh_fraction   (default refresh_fraction = 0.2)
         or remaining <= 0                          (already expired)
```

Candidates are ranked by lifetime `query_count` (descending) and the top
`top_n` (default 10) are refreshed — i.e. "refresh the top-N most-queried
FQDNs when they're within the last 20% of their TTL," matching the
example given in the spec. `query_count` is not reset on refresh; a
decayed/windowed popularity counter would be a natural enhancement but
adds complexity not required here.

Refresh can be triggered two ways, both funneling through the same method:

- **Explicitly**, via `cache.refresh_popular_entries()` (matches the
  suggested API).
- **On a timer**, via the optional `BackgroundRefresher` daemon thread,
  which calls `refresh_popular_entries()` on an interval using an
  interruptible `Event.wait()` sleep.

Refreshes within a single `refresh_popular_entries()` call are done
**sequentially**. `top_n` is small by design, so this keeps the code
trivial to reason about; parallelizing via a small thread pool would be
the natural next step if refresh latency ever mattered in practice.

### Concurrency approach

**`threading`, not `asyncio`.** The spec's own vocabulary ("thread-safety",
"multiple threads") points at a threaded model, and the one real I/O point
(`socket.getaddrinfo` in `SystemResolver`) is a blocking syscall anyway —
an asyncio version would just wrap it in an executor, adding a second
concurrency paradigm for no real benefit. A single `threading.RLock`
guarding the three dicts, plus stdlib `concurrent.futures.Future` for
request coalescing, is something a reviewer can verify correct by
inspection, and tests can exercise it directly with a `ThreadPoolExecutor`.

**Single-flight / request coalescing** (core requirement 5) is implemented
with `_inflight: dict[str, Future]`, shared by both `resolve()` and
`refresh_popular_entries()`:

1. Inside `resolve()`, the check for an existing in-flight `Future` and the
   installation of a new one happen in one atomic critical section under
   the lock — so there's no window where two threads could both decide
   they're the "leader" for the same FQDN.
2. The **leader** (the thread that installs the `Future`) calls the
   resolver *outside* the lock — essential, since otherwise every other
   thread would block on the lock itself for the full resolution latency,
   not just on waiting for the result.
3. **Followers** — any thread, or the background refresher, that finds an
   existing `Future` — call `future.result()`, which blocks until the
   leader publishes a result or exception. At most one resolver call is
   ever made per FQDN, no matter how many concurrent callers ask for it.
4. `_inflight.pop(fqdn, ...)` happens on both the success and failure
   paths, so an FQDN can never get stuck "in flight" forever.

The same registry is what keeps `refresh_popular_entries()` from racing
with concurrent `resolve()` calls: the refresher's candidate filter skips
any FQDN a `resolve()` call is already resolving, and once the refresher
claims a slot (inserting a `Future` under the lock), a `resolve()` call
that comes in afterward finds it and becomes a follower instead of issuing
a second resolver call. One shared registry, one rule — no separate
coordination path needed between the two triggers.

`Future` was chosen deliberately over hand-rolling a `Condition`: its
`set_result` / `set_exception` / `result()` are already internally
synchronized, so there's no custom wait/notify logic to get wrong.

### Testability

`DnsCache` takes an injectable clock, `now: Callable[[], float]`, instead
of calling `time.monotonic()` directly. Tests pass a simple `FakeClock`
whose value can be advanced by hand, so TTL-expiry and near-expiry-refresh
behavior can be tested deterministically without real `time.sleep()` calls
(the one exception is `test_background_refresher_smoke`, which uses a
short real interval to prove the background thread actually fires).

### Normalization

FQDNs are normalized (`strip().rstrip(".").lower()`) before every cache
operation, since DNS names are case-insensitive and a trailing root dot is
cosmetic — `"Example.com."` and `"example.com"` hit the same entry.

## Test coverage

All tests run against `FakeResolver` — no real network access anywhere.

| Area | File |
|---|---|
| Cache hit / miss, TTL expiry, normalization | `tests/test_cache_resolve.py` |
| IP→FQDN lookup, changed-IP updates, no stale reverse entries, invalidate | `tests/test_reverse_index.py` |
| Single-flight dedup, concurrent access, forward/reverse invariants under stress | `tests/test_concurrency.py` |
| Proactive refresh policy, background refresher, jittered scheduling | `tests/test_refresh.py` |
| Stats counters, hit/miss rate, stale-entry count | `tests/test_stats.py` |
| Resolver abstraction itself | `tests/test_resolver.py` |
| Negative caching | `tests/test_negative_cache.py` |
| Max cache size + LRU eviction | `tests/test_eviction.py` |
| PTR resolver abstraction | `tests/test_ptr_resolver.py` |

## Implemented (bonus)

All five bonus items from the spec are implemented, each opt-in via a
constructor default that reproduces the original core behavior when unused
(so every original test still passes unmodified):

- **Negative caching** — `DnsCache(..., negative_ttl=5.0)`. A failed
  resolution is cached as a `CacheRecord` with `is_negative=True` and an
  empty `ips` set (so it never pollutes the reverse index). A cache hit
  against a negative record raises `ResolutionError` without calling the
  resolver again, until the negative TTL expires. `refresh_popular_entries`
  already excluded `is_negative` records from its candidates — re-hammering
  a domain that just failed would defeat the point.
- **Max cache size + eviction** — `DnsCache(..., max_size=N)`. Eviction
  runs at the end of every write (`_store_result_locked`), evicting the
  entry with the oldest `last_queried_at` (LRU) via a linear scan. A plain
  `dict` preserves insertion order, not access order, so a scan is used
  instead of relying on dict ordering — it touches exactly one function and
  is easy to verify correct, versus threading `OrderedDict.move_to_end`
  through every read path.
- **Jittered refresh scheduling** — `BackgroundRefresher(cache, interval=5.0,
  jitter=1.0)`. Each wait is randomized within `[interval - jitter, interval
  + jitter]` (clamped to ≥ 0) via an injectable `random.Random`, so tests
  stay deterministic. With `jitter=0` (the default) the timing is byte-
  identical to no jitter at all. This matters if multiple cache instances
  run on the same fixed interval — without jitter they'd all hit the
  refresh path, and the upstream resolver, in lockstep.
- **Metrics** — `stats().hit_rate` / `stats().miss_rate` are computed
  properties derived from `hits`/`misses` at read time (never stale, no
  div-by-zero). `stats().stale_entries` counts records present but past
  TTL expiry at the moment `stats()` is called — this requires an O(n)
  scan under the lock, an accepted cost since `stats()` is a monitoring
  call, not on the hot `resolve()` path.
- **Reverse DNS / PTR lookup** — `dns_cache/ptr_resolver.py`, a fully
  separate module (`PtrResolver` protocol, `FakePtrResolver`,
  `SystemPtrResolver` using `socket.gethostbyaddr`). Deliberately **not**
  a method on `DnsCache` and not wired into it at all: `lookup_fqdns_by_ip`
  is local-cache-only and network-free by core requirement, while PTR
  lookup is independent, possibly-live-network, and never cross-checked
  against the forward cache — keeping them on separate classes avoids
  conflating the two, per the spec's explicit "clearly distinct" wording.
  Results are not cached by default; a caching wrapper would need its own
  private state, never touching `DnsCache`'s internals.
