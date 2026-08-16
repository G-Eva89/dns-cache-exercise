import logging
import random
import threading

from dns_cache.cache import DnsCache

logger = logging.getLogger(__name__)


class BackgroundRefresher:
    """Periodically calls DnsCache.refresh_popular_entries() on a timer.

    This runs in addition to, not instead of, the explicit
    refresh_popular_entries() call on DnsCache.

    An optional jitter can be added to the interval so that multiple
    replicas of this cache running on the same fixed interval don't all
    hit the refresh path (and upstream resolver) in lockstep.
    """

    def __init__(
        self,
        cache: DnsCache,
        interval: float = 5.0,
        *,
        jitter: float = 0.0,
        random_source: random.Random | None = None,
    ):
        self._cache = cache
        self._interval = interval
        self._jitter = jitter
        self._random = random_source or random.Random()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="dns-cache-refresher")
            self._thread.start()

    def stop(self, timeout: float | None = None) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def _next_interval(self) -> float:
        if not self._jitter:
            return self._interval
        lo = max(0.0, self._interval - self._jitter)
        hi = self._interval + self._jitter
        return self._random.uniform(lo, hi)

    def _run(self) -> None:
        while not self._stop.wait(self._next_interval()):
            try:
                self._cache.refresh_popular_entries()
            except Exception:
                logger.exception("background refresh failed")
