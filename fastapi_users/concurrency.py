import asyncio
import time
from collections import OrderedDict
from types import TracebackType
from typing import Any


class KeyedLock:
    """
    Provide per-key asynchronous locks.

    Each key gets its own lock so that concurrent operations on different keys
    (e.g. registrations for two different e-mail addresses) never block each
    other. A lock is removed from the registry as soon as its reference count
    drops to zero, so the registry only keeps the keys of the batch currently
    in flight.
    """

    def __init__(self) -> None:
        self._locks: dict[Any, tuple[asyncio.Lock, int]] = {}

    def __call__(self, key: Any) -> "_KeyedLockContext":
        return _KeyedLockContext(self, key)

    def _acquire(self, key: Any) -> asyncio.Lock:
        entry = self._locks.get(key)
        if entry is None:
            lock = asyncio.Lock()
        else:
            lock, _ = entry
        self._locks[key] = (lock, (entry[1] if entry is not None else 0) + 1)
        return lock

    def _release(self, key: Any) -> None:
        entry = self._locks.get(key)
        if entry is None:
            return
        lock, references = entry
        references -= 1
        if references <= 0:
            self._locks.pop(key, None)
        else:
            self._locks[key] = (lock, references)


class _KeyedLockContext:
    def __init__(self, registry: KeyedLock, key: Any) -> None:
        self._registry = registry
        self._key = key
        self._lock: asyncio.Lock | None = None

    async def __aenter__(self) -> None:
        self._lock = self._registry._acquire(self._key)
        await self._lock.acquire()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        assert self._lock is not None
        self._lock.release()
        self._registry._release(self._key)


class ConsumedTokenRegistry:
    """
    Track one-time tokens through their unique identifier (`jti`).

    A token identifier is recorded on first use and any subsequent use is
    rejected. Entries expire after the retention period and are evicted in
    insertion order, so the registry cannot grow without bounds and only
    holds identifiers that may still be presented again.
    """

    def __init__(self, retention_seconds: int = 3600) -> None:
        self.retention_seconds = retention_seconds
        self._consumed: OrderedDict[str, float] = OrderedDict()
        self._lock = asyncio.Lock()

    async def consume(self, jti: str) -> bool:
        """
        Mark a token identifier as consumed.

        :return: True if the token was never used before, False otherwise.
        """
        async with self._lock:
            self._evict()
            if jti in self._consumed:
                return False
            self._consumed[jti] = time.monotonic()
            return True

    def _evict(self) -> None:
        now = time.monotonic()
        expired_before = now - self.retention_seconds
        for jti, consumed_at in list(self._consumed.items()):
            if consumed_at > expired_before:
                break
            self._consumed.pop(jti, None)
