import asyncio
import pytest
import respx
import httpx
from pathlib import Path
from crawler.engine import Engine
from crawler.state import State
from crawler.rate_limiter import RateLimiter

BASE = "https://forums.rpgmakerweb.com"

FAST_CONFIG = {
    "concurrency": 1,
    "requests_per_second": 1000.0,
    "jitter": 0.0,
    "max_retries": 3,
    "timeout": 5,
}


@pytest.fixture
def state(tmp_path):
    s = State(str(tmp_path / "test.db"))
    s.enqueue(f"{BASE}/", "index", 1)
    return s


@pytest.fixture
def archive_dir(tmp_path):
    d = tmp_path / "archive"
    d.mkdir()
    return d


@pytest.fixture
def engine(state, archive_dir):
    limiter = RateLimiter(rate=1000.0, burst=10.0)
    return Engine(FAST_CONFIG, state, archive_dir, limiter)


@respx.mock
async def test_successful_fetch_saves_html(engine, archive_dir):
    respx.get(f"{BASE}/").mock(
        return_value=httpx.Response(200, content=b"<html></html>")
    )
    await engine.run()
    assert (archive_dir / "html" / "index.html").exists()


@respx.mock
async def test_successful_fetch_marks_done(engine, state):
    respx.get(f"{BASE}/").mock(
        return_value=httpx.Response(200, content=b"<html></html>")
    )
    await engine.run()
    counts = state.get_counts()
    assert any(r["status"] == "done" for r in counts)


@respx.mock
async def test_404_marks_skipped(engine, state):
    respx.get(f"{BASE}/").mock(return_value=httpx.Response(404))
    await engine.run()
    counts = state.get_counts()
    assert any(r["status"] == "skipped" for r in counts)


@respx.mock
async def test_discovered_links_are_enqueued(engine, state):
    html = b'<html><body><a href="/forums/general.2/">General</a></body></html>'
    respx.get(f"{BASE}/").mock(return_value=httpx.Response(200, content=html))
    respx.get(f"{BASE}/forums/general.2/").mock(
        return_value=httpx.Response(200, content=b"<html></html>")
    )
    await engine.run()
    counts = state.get_counts()
    done = sum(r["n"] for r in counts if r["status"] == "done")
    assert done == 2


@respx.mock
async def test_in_progress_reset_on_start(state, archive_dir):
    state.mark_in_progress(f"{BASE}/")
    limiter = RateLimiter(rate=1000.0, burst=10.0)
    engine = Engine(FAST_CONFIG, state, archive_dir, limiter)
    respx.get(f"{BASE}/").mock(
        return_value=httpx.Response(200, content=b"<html></html>")
    )
    await engine.run()
    counts = state.get_counts()
    assert any(r["status"] == "done" for r in counts)


@respx.mock
async def test_500_retries_and_eventually_succeeds(state, archive_dir):
    respx.get(f"{BASE}/").mock(
        side_effect=[
            httpx.Response(500),
            httpx.Response(200, content=b"<html></html>"),
        ]
    )
    limiter = RateLimiter(rate=1000.0, burst=10.0)
    config = {**FAST_CONFIG, "max_retries": 3}
    engine = Engine(config, state, archive_dir, limiter)
    await engine.run()
    counts = state.get_counts()
    assert any(r["status"] == "done" for r in counts)


@respx.mock
async def test_5xx_exhausts_retries_marks_failed(state, archive_dir):
    respx.get(f"{BASE}/").mock(return_value=httpx.Response(503))
    limiter = RateLimiter(rate=1000.0, burst=10.0)
    config = {**FAST_CONFIG, "max_retries": 2}
    engine = Engine(config, state, archive_dir, limiter)
    await engine.run()
    counts = state.get_counts()
    assert any(r["status"] == "failed" for r in counts)


@respx.mock
async def test_429_does_not_consume_retry_budget(state, archive_dir):
    respx.get(f"{BASE}/").mock(
        side_effect=[
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(200, content=b"<html></html>"),
        ]
    )
    limiter = RateLimiter(rate=1000.0, burst=10.0)
    config = {**FAST_CONFIG, "max_retries": 2}

    # Patch asyncio.sleep to avoid 60s waits in tests
    import unittest.mock
    with unittest.mock.patch("crawler.engine.asyncio.sleep", return_value=None):
        engine = Engine(config, state, archive_dir, limiter)
        await engine.run()

    counts = state.get_counts()
    assert any(r["status"] == "done" for r in counts)
