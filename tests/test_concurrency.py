import asyncio

import pytest

from fastapi_users.concurrency import ConsumedTokenRegistry, KeyedLock


@pytest.mark.asyncio
async def test_keyed_lock_serializes_same_key():
    lock = KeyedLock()
    order: list[str] = []

    async def operation(name: str) -> None:
        async with lock("same-key"):
            order.append(f"{name}-start")
            await asyncio.sleep(0.05)
            order.append(f"{name}-end")

    await asyncio.gather(operation("a"), operation("b"))

    assert order == ["a-start", "a-end", "b-start", "b-end"]


@pytest.mark.asyncio
async def test_keyed_lock_does_not_block_different_keys():
    lock = KeyedLock()
    running = 0
    max_running = 0

    async def operation(key: str) -> None:
        nonlocal running, max_running
        async with lock(key):
            running += 1
            max_running = max(max_running, running)
            await asyncio.sleep(0.05)
            running -= 1

    await asyncio.gather(operation("key-a"), operation("key-b"))

    assert max_running == 2


@pytest.mark.asyncio
async def test_keyed_lock_releases_registry_entry():
    lock = KeyedLock()

    async with lock("key"):
        assert "key" in lock._locks

    assert "key" not in lock._locks


@pytest.mark.asyncio
async def test_consumed_token_registry_single_use():
    registry = ConsumedTokenRegistry()

    assert await registry.consume("jti-1") is True
    assert await registry.consume("jti-1") is False
    assert await registry.consume("jti-2") is True


@pytest.mark.asyncio
async def test_consumed_token_registry_evicts_expired_entries():
    registry = ConsumedTokenRegistry(retention_seconds=3600)

    await registry.consume("jti-1")
    registry._consumed["jti-1"] = -10000

    assert await registry.consume("jti-1") is True
    assert len(registry._consumed) == 1
