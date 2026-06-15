import asyncio
import time
import pytest
from crawler.rate_limiter import RateLimiter


async def test_burst_allows_immediate_requests():
    limiter = RateLimiter(rate=10.0, burst=3.0)
    start = time.monotonic()
    for _ in range(3):
        await limiter.acquire()
    assert time.monotonic() - start < 0.1


async def test_rate_limits_beyond_burst():
    limiter = RateLimiter(rate=10.0, burst=1.0)
    await limiter.acquire()  # consume the burst
    start = time.monotonic()
    await limiter.acquire()  # must wait ~100ms
    assert time.monotonic() - start >= 0.08


async def test_rate_limiter_is_reusable():
    limiter = RateLimiter(rate=100.0, burst=5.0)
    for _ in range(5):
        await limiter.acquire()
    # should not raise or deadlock
