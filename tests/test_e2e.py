import pytest
import respx
import httpx
from crawler.engine import Engine
from crawler.state import State
from crawler.rate_limiter import RateLimiter

BASE = "https://forums.rpgmakerweb.com"

INDEX_HTML = b"""
<html><body>
  <a href="/forums/rpg-maker-mv.5/">RPG Maker MV</a>
  <a href="/members/alice.1/">Alice</a>
</body></html>
"""

CATEGORY_HTML = b"""
<html><body>
  <a href="/threads/great-game.100/">Great Game</a>
  <a href="/forums/rpg-maker-mv.5/page-2">Page 2</a>
</body></html>
"""

CATEGORY_PAGE2_HTML = b"""
<html><body>
  <a href="/threads/another-game.101/">Another Game</a>
  <img src="/data/attachments/1/banner.png" />
</body></html>
"""

THREAD_HTML = b"<html><body><p>Thread content</p></body></html>"
THREAD2_HTML = b"<html><body><p>Another thread</p></body></html>"
IMAGE_BYTES = b"\x89PNG\r\n"


@respx.mock()
async def test_full_crawl_pipeline(tmp_path, respx_mock):
    respx_mock.get(f"{BASE}/").mock(return_value=httpx.Response(200, content=INDEX_HTML))
    respx_mock.get(f"{BASE}/forums/rpg-maker-mv.5/").mock(
        return_value=httpx.Response(200, content=CATEGORY_HTML)
    )
    respx_mock.get(f"{BASE}/forums/rpg-maker-mv.5/page-2").mock(
        return_value=httpx.Response(200, content=CATEGORY_PAGE2_HTML)
    )
    respx_mock.get(f"{BASE}/threads/great-game.100/").mock(
        return_value=httpx.Response(200, content=THREAD_HTML)
    )
    respx_mock.get(f"{BASE}/threads/another-game.101/").mock(
        return_value=httpx.Response(200, content=THREAD2_HTML)
    )
    respx_mock.get(f"{BASE}/data/attachments/1/banner.png").mock(
        return_value=httpx.Response(200, content=IMAGE_BYTES)
    )
    respx_mock.get(f"{BASE}/members/alice.1/").mock(
        return_value=httpx.Response(200, content=b"<html></html>")
    )

    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()

    with State(str(tmp_path / "crawl.db")) as state:
        state.enqueue(f"{BASE}/", "index", 1)

        config = {
            "concurrency": 2,
            "requests_per_second": 1000.0,
            "jitter": 0.0,
            "max_retries": 3,
            "timeout": 5,
        }
        engine = Engine(config, state, archive_dir, RateLimiter(rate=1000.0, burst=5.0))
        await engine.run()

        assert (archive_dir / "html" / "index.html").exists()
        assert (archive_dir / "html" / "forums" / "rpg-maker-mv.5" / "index.html").exists()
        assert (archive_dir / "html" / "forums" / "rpg-maker-mv.5" / "page-2.html").exists()
        assert (archive_dir / "html" / "threads" / "great-game.100" / "index.html").exists()
        assert (archive_dir / "html" / "threads" / "another-game.101" / "index.html").exists()
        assert (archive_dir / "assets" / "data" / "attachments" / "1" / "banner.png").exists()
        assert (archive_dir / "html" / "members" / "alice.1" / "index.html").exists()

        counts = state.get_counts()
        done = sum(r["n"] for r in counts if r["status"] == "done")
        failed = sum(r["n"] for r in counts if r["status"] == "failed")
        assert failed == 0
        assert done == 7  # index + category + category_page2 + thread1 + thread2 + image + member
