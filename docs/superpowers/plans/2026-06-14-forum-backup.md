# Forum Backup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a resumable async crawler that archives all HTML pages and images from forums.rpgmakerweb.com to local disk.

**Architecture:** Five focused modules (rate_limiter, state, storage, extractor, engine) wired together by a Click CLI in main.py. SQLite tracks every URL's crawl status so the process can be killed and resumed at any point without re-crawling completed pages.

**Tech Stack:** Python 3.11+, uv, httpx[asyncio], beautifulsoup4, lxml, click, sqlite3 (stdlib), pytest, pytest-asyncio, respx

---

## File Map

| File | Responsibility |
|------|---------------|
| `pyproject.toml` | Dependencies, pytest config |
| `config.toml` | Runtime config (rate, concurrency, paths) |
| `crawler/__init__.py` | Empty package marker |
| `crawler/rate_limiter.py` | Token bucket — enforces req/sec ceiling across all workers |
| `crawler/state.py` | SQLite queue: enqueue, next_pending, mark_done/failed/skipped |
| `crawler/storage.py` | URL → file path mapping, write bytes to archive dir |
| `crawler/extractor.py` | Parse raw HTML, return typed (url, type, priority) tuples |
| `crawler/engine.py` | Async crawl loop: fetch → save → extract → enqueue |
| `main.py` | Click CLI: start, status, retry-failed, skip-members |
| `tests/test_rate_limiter.py` | Rate limiter tests |
| `tests/test_state.py` | SQLite state tests |
| `tests/test_storage.py` | Path generation and file write tests |
| `tests/test_extractor.py` | Link extraction tests |
| `tests/test_engine.py` | Engine integration tests (respx mocks) |
| `tests/test_cli.py` | CLI command tests |

---

## Task 1: Project Setup

**Files:**
- Create: `pyproject.toml`
- Create: `config.toml`
- Create: `crawler/__init__.py`
- Create: `tests/__init__.py`

- [ ] **Step 1: Create pyproject.toml**

```toml
[project]
name = "forum-backup"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "httpx[asyncio]>=0.27.0",
    "beautifulsoup4>=4.12.0",
    "lxml>=5.2.0",
    "click>=8.1.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0.0",
    "pytest-asyncio>=0.23.0",
    "respx>=0.21.0",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

- [ ] **Step 2: Create config.toml**

```toml
[crawler]
target_url = "https://forums.rpgmakerweb.com/"
requests_per_second = 2.0
jitter = 0.3
concurrency = 3
max_retries = 5
timeout = 30

[storage]
archive_dir = "./archive"
db_path = "./crawl.db"
```

- [ ] **Step 3: Create package markers**

```bash
touch crawler/__init__.py tests/__init__.py
```

- [ ] **Step 4: Install dependencies**

```bash
uv sync --extra dev
```

Expected: resolves and installs all packages, creates `.venv/`

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml config.toml crawler/__init__.py tests/__init__.py
git commit -m "chore: project setup with uv, httpx, bs4, click"
```

---

## Task 2: Rate Limiter

**Files:**
- Create: `crawler/rate_limiter.py`
- Create: `tests/test_rate_limiter.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_rate_limiter.py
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
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/test_rate_limiter.py -v
```

Expected: `ImportError: cannot import name 'RateLimiter'`

- [ ] **Step 3: Implement RateLimiter**

```python
# crawler/rate_limiter.py
import asyncio
import time


class RateLimiter:
    def __init__(self, rate: float, burst: float = 1.0):
        self._rate = rate
        self._burst = burst
        self._tokens = burst
        self._last = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            self._tokens = min(
                self._burst,
                self._tokens + (now - self._last) * self._rate,
            )
            self._last = now
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return
            wait = (1.0 - self._tokens) / self._rate
            self._tokens = 0.0
        await asyncio.sleep(wait)
```

- [ ] **Step 4: Run to verify passing**

```bash
uv run pytest tests/test_rate_limiter.py -v
```

Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
git add crawler/rate_limiter.py tests/test_rate_limiter.py
git commit -m "feat: token bucket rate limiter"
```

---

## Task 3: State (SQLite Queue)

**Files:**
- Create: `crawler/state.py`
- Create: `tests/test_state.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_state.py
import pytest
from crawler.state import State


@pytest.fixture
def state(tmp_path):
    return State(str(tmp_path / "test.db"))


def test_enqueue_returns_true_for_new_url(state):
    assert state.enqueue("https://example.com/", "index", 1) is True


def test_enqueue_returns_false_for_duplicate(state):
    state.enqueue("https://example.com/", "index", 1)
    assert state.enqueue("https://example.com/", "index", 1) is False


def test_next_pending_returns_lowest_priority_first(state):
    state.enqueue("https://example.com/members/foo.1/", "member", 5)
    state.enqueue("https://example.com/threads/bar.2/", "thread", 3)
    state.enqueue("https://example.com/forums/gen.4/", "category", 2)
    row = state.next_pending()
    assert row["type"] == "category"


def test_next_pending_returns_none_when_empty(state):
    assert state.next_pending() is None


def test_mark_done_removes_from_pending(state):
    state.enqueue("https://example.com/", "index", 1)
    state.mark_done("https://example.com/", "html/index.html", 200)
    assert state.next_pending() is None


def test_mark_done_stores_file_path(state):
    state.enqueue("https://example.com/", "index", 1)
    state.mark_done("https://example.com/", "html/index.html", 200)
    counts = state.get_counts()
    assert any(r["status"] == "done" for r in counts)


def test_mark_failed_removes_from_pending(state):
    state.enqueue("https://example.com/", "index", 1)
    state.mark_failed("https://example.com/", "timeout")
    assert state.next_pending() is None


def test_reset_failed_restores_to_pending(state):
    state.enqueue("https://example.com/", "index", 1)
    state.mark_failed("https://example.com/", "timeout")
    state.reset_failed()
    assert state.next_pending() is not None


def test_mark_skipped_removes_from_pending(state):
    state.enqueue("https://example.com/missing/", "thread", 3)
    state.mark_skipped("https://example.com/missing/")
    assert state.next_pending() is None


def test_skip_members_marks_all_member_urls(state):
    state.enqueue("https://example.com/members/alice.1/", "member", 5)
    state.enqueue("https://example.com/members/bob.2/", "member", 5)
    state.enqueue("https://example.com/threads/game.3/", "thread", 3)
    state.skip_members()
    row = state.next_pending()
    assert row["type"] == "thread"


def test_reset_in_progress_restores_to_pending(state):
    state.enqueue("https://example.com/", "index", 1)
    state.mark_in_progress("https://example.com/")
    state.reset_in_progress()
    assert state.next_pending() is not None


def test_get_counts_groups_by_status_and_type(state):
    state.enqueue("https://example.com/", "index", 1)
    state.enqueue("https://example.com/threads/foo.1/", "thread", 3)
    counts = state.get_counts()
    assert len(counts) >= 2
    assert all("status" in r and "type" in r and "n" in r for r in counts)
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/test_state.py -v
```

Expected: `ImportError: cannot import name 'State'`

- [ ] **Step 3: Implement State**

```python
# crawler/state.py
import sqlite3
from typing import Optional


class State:
    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._create_schema()

    def _create_schema(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS urls (
                id            INTEGER PRIMARY KEY,
                url           TEXT UNIQUE NOT NULL,
                type          TEXT NOT NULL,
                priority      INTEGER NOT NULL,
                status        TEXT NOT NULL DEFAULT 'pending',
                file_path     TEXT,
                status_code   INTEGER,
                error         TEXT,
                retry_count   INTEGER DEFAULT 0,
                discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                crawled_at    TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_status_priority
                ON urls(status, priority);
        """)
        self._conn.commit()

    def enqueue(self, url: str, type_: str, priority: int) -> bool:
        self._conn.execute(
            "INSERT OR IGNORE INTO urls (url, type, priority) VALUES (?, ?, ?)",
            (url, type_, priority),
        )
        self._conn.commit()
        changed = self._conn.execute("SELECT changes()").fetchone()[0]
        return changed > 0

    def next_pending(self) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            """SELECT * FROM urls
               WHERE status = 'pending'
               ORDER BY priority ASC, discovered_at ASC
               LIMIT 1"""
        ).fetchone()

    def mark_in_progress(self, url: str) -> None:
        self._conn.execute(
            "UPDATE urls SET status = 'in_progress' WHERE url = ?", (url,)
        )
        self._conn.commit()

    def mark_done(self, url: str, file_path: str, status_code: int) -> None:
        self._conn.execute(
            """UPDATE urls
               SET status = 'done', file_path = ?, status_code = ?,
                   crawled_at = CURRENT_TIMESTAMP
               WHERE url = ?""",
            (file_path, status_code, url),
        )
        self._conn.commit()

    def mark_failed(self, url: str, error: str) -> None:
        self._conn.execute(
            """UPDATE urls
               SET status = 'failed', error = ?,
                   retry_count = retry_count + 1,
                   crawled_at = CURRENT_TIMESTAMP
               WHERE url = ?""",
            (error, url),
        )
        self._conn.commit()

    def mark_skipped(self, url: str) -> None:
        self._conn.execute(
            """UPDATE urls
               SET status = 'skipped', crawled_at = CURRENT_TIMESTAMP
               WHERE url = ?""",
            (url,),
        )
        self._conn.commit()

    def reset_failed(self) -> None:
        self._conn.execute(
            "UPDATE urls SET status = 'pending', error = NULL WHERE status = 'failed'"
        )
        self._conn.commit()

    def reset_in_progress(self) -> None:
        self._conn.execute(
            "UPDATE urls SET status = 'pending' WHERE status = 'in_progress'"
        )
        self._conn.commit()

    def skip_members(self) -> None:
        self._conn.execute(
            "UPDATE urls SET status = 'skipped' WHERE type = 'member' AND status = 'pending'"
        )
        self._conn.commit()

    def get_counts(self) -> list[dict]:
        rows = self._conn.execute(
            """SELECT status, type, COUNT(*) as n
               FROM urls
               GROUP BY status, type
               ORDER BY status, type"""
        ).fetchall()
        return [dict(r) for r in rows]
```

- [ ] **Step 4: Run to verify passing**

```bash
uv run pytest tests/test_state.py -v
```

Expected: `13 passed`

- [ ] **Step 5: Commit**

```bash
git add crawler/state.py tests/test_state.py
git commit -m "feat: sqlite crawl state with queue and status tracking"
```

---

## Task 4: Storage

**Files:**
- Create: `crawler/storage.py`
- Create: `tests/test_storage.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_storage.py
import pytest
from pathlib import Path
from crawler.storage import url_to_file_path, save


# url_to_file_path tests

def test_forum_root():
    assert url_to_file_path("https://forums.rpgmakerweb.com/") == "html/index.html"

def test_category_first_page():
    result = url_to_file_path("https://forums.rpgmakerweb.com/forums/general.2/")
    assert result == "html/forums/general.2/index.html"

def test_category_page_two():
    result = url_to_file_path("https://forums.rpgmakerweb.com/forums/general.2/page-2")
    assert result == "html/forums/general.2/page-2.html"

def test_thread_first_page():
    result = url_to_file_path("https://forums.rpgmakerweb.com/threads/my-game.123/")
    assert result == "html/threads/my-game.123/index.html"

def test_thread_page_three():
    result = url_to_file_path("https://forums.rpgmakerweb.com/threads/my-game.123/page-3")
    assert result == "html/threads/my-game.123/page-3.html"

def test_member_profile():
    result = url_to_file_path("https://forums.rpgmakerweb.com/members/alice.456/")
    assert result == "html/members/alice.456/index.html"

def test_asset_attachment():
    result = url_to_file_path(
        "https://forums.rpgmakerweb.com/data/attachments/1/2/foo.png",
        is_asset=True,
    )
    assert result == "assets/data/attachments/1/2/foo.png"

def test_asset_external_image():
    result = url_to_file_path(
        "https://i.imgur.com/abc123.jpg",
        is_asset=True,
    )
    assert result == "assets/proxy/i.imgur.com/abc123.jpg"


# save tests

def test_save_creates_file_and_parents(tmp_path):
    path = save(tmp_path, "html/threads/foo.1/index.html", b"<html></html>")
    assert path.exists()
    assert path.read_bytes() == b"<html></html>"

def test_save_overwrites_existing_file(tmp_path):
    save(tmp_path, "html/index.html", b"old")
    path = save(tmp_path, "html/index.html", b"new")
    assert path.read_bytes() == b"new"
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/test_storage.py -v
```

Expected: `ImportError: cannot import name 'url_to_file_path'`

- [ ] **Step 3: Implement storage**

```python
# crawler/storage.py
import re
from pathlib import Path
from urllib.parse import urlparse


_BASE_HOST = "forums.rpgmakerweb.com"


def url_to_file_path(url: str, is_asset: bool = False) -> str:
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")

    if is_asset:
        if parsed.netloc == _BASE_HOST:
            return f"assets{path}"
        return f"assets/proxy/{parsed.netloc}{path}"

    page_match = re.search(r"/page-(\d+)$", path)
    if page_match:
        page_num = page_match.group(1)
        base = path[: page_match.start()]
        return f"html{base}/page-{page_num}.html"

    if not path:
        return "html/index.html"

    return f"html{path}/index.html"


def save(archive_dir: Path, file_path: str, content: bytes) -> Path:
    full_path = archive_dir / file_path
    full_path.parent.mkdir(parents=True, exist_ok=True)
    full_path.write_bytes(content)
    return full_path
```

- [ ] **Step 4: Run to verify passing**

```bash
uv run pytest tests/test_storage.py -v
```

Expected: `10 passed`

- [ ] **Step 5: Commit**

```bash
git add crawler/storage.py tests/test_storage.py
git commit -m "feat: url-to-path mapping and file save"
```

---

## Task 5: Extractor

**Files:**
- Create: `crawler/extractor.py`
- Create: `tests/test_extractor.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_extractor.py
from crawler.extractor import extract_links

BASE = "https://forums.rpgmakerweb.com/"

SAMPLE_HTML = b"""
<html><body>
  <a href="/forums/general-discussion.2/">General</a>
  <a href="/forums/general-discussion.2/page-2">General page 2</a>
  <a href="/threads/my-game.123/">My Game</a>
  <a href="/threads/my-game.123/page-3">My Game page 3</a>
  <a href="/members/alice.456/">Alice</a>
  <a href="https://external.com/page">External site</a>
  <a href="#anchor">Fragment only</a>
  <img src="/data/attachments/1/img.png" />
  <img src="https://i.imgur.com/abc.jpg" />
</body></html>
"""


def _by_type(links, type_):
    return [(u, t, p) for u, t, p in links if t == type_]


def test_extracts_category_links():
    links = extract_links(SAMPLE_HTML, BASE)
    cats = _by_type(links, "category")
    assert len(cats) == 2


def test_extracts_thread_links():
    links = extract_links(SAMPLE_HTML, BASE)
    threads = _by_type(links, "thread")
    assert len(threads) == 2


def test_extracts_member_links():
    links = extract_links(SAMPLE_HTML, BASE)
    members = _by_type(links, "member")
    assert len(members) == 1


def test_excludes_external_links():
    links = extract_links(SAMPLE_HTML, BASE)
    urls = [u for u, _, _ in links]
    assert not any("external.com" in u for u in urls)


def test_excludes_fragment_only_links():
    links = extract_links(SAMPLE_HTML, BASE)
    urls = [u for u, _, _ in links]
    assert not any(u.endswith("#anchor") for u in urls)


def test_extracts_same_domain_images_as_assets():
    links = extract_links(SAMPLE_HTML, BASE)
    assets = _by_type(links, "asset")
    assert any("attachments/1/img.png" in u for u, _, _ in assets)


def test_extracts_external_images_as_assets():
    links = extract_links(SAMPLE_HTML, BASE)
    assets = _by_type(links, "asset")
    assert any("imgur.com" in u for u, _, _ in assets)


def test_no_duplicate_urls():
    links = extract_links(SAMPLE_HTML, BASE)
    urls = [u for u, _, _ in links]
    assert len(urls) == len(set(urls))


def test_priority_ordering():
    links = extract_links(SAMPLE_HTML, BASE)
    by_type = {t: p for _, t, p in links}
    assert by_type["category"] < by_type["thread"]
    assert by_type["thread"] < by_type["asset"]
    assert by_type["asset"] < by_type["member"]
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/test_extractor.py -v
```

Expected: `ImportError: cannot import name 'extract_links'`

- [ ] **Step 3: Implement extractor**

```python
# crawler/extractor.py
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse

_PRIORITY = {
    "index": 1,
    "category": 2,
    "thread": 3,
    "asset": 4,
    "member": 5,
}


def _classify_path(path: str) -> tuple[str, int] | None:
    if path in ("/", ""):
        return ("index", _PRIORITY["index"])
    if path.startswith("/forums/"):
        return ("category", _PRIORITY["category"])
    if path.startswith("/threads/"):
        return ("thread", _PRIORITY["thread"])
    if path.startswith("/members/"):
        return ("member", _PRIORITY["member"])
    if any(
        path.startswith(p)
        for p in ("/attachments/", "/data/", "/styles/", "/proxy/")
    ):
        return ("asset", _PRIORITY["asset"])
    return None


def extract_links(
    html: bytes, base_url: str
) -> list[tuple[str, str, int]]:
    soup = BeautifulSoup(html, "lxml")
    base_host = urlparse(base_url).netloc
    seen: set[str] = set()
    results: list[tuple[str, str, int]] = []

    for tag in soup.find_all("a", href=True):
        href = tag["href"]
        if href.startswith("#"):
            continue
        url = urljoin(base_url, href)
        parsed = urlparse(url)
        if parsed.netloc != base_host:
            continue
        clean = parsed._replace(fragment="", query="").geturl().rstrip("/") + (
            "/" if parsed.path.endswith("/") else ""
        )
        if clean in seen:
            continue
        classification = _classify_path(parsed.path)
        if classification:
            seen.add(clean)
            results.append((clean, *classification))

    for tag in soup.find_all(["img", "source"], src=True):
        url = urljoin(base_url, tag["src"])
        if url in seen:
            continue
        seen.add(url)
        results.append((url, "asset", _PRIORITY["asset"]))

    return results
```

- [ ] **Step 4: Run to verify passing**

```bash
uv run pytest tests/test_extractor.py -v
```

Expected: `9 passed`

- [ ] **Step 5: Commit**

```bash
git add crawler/extractor.py tests/test_extractor.py
git commit -m "feat: html link and asset extractor with xenforo url classification"
```

---

## Task 6: Engine

**Files:**
- Create: `crawler/engine.py`
- Create: `tests/test_engine.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_engine.py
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
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/test_engine.py -v
```

Expected: `ImportError: cannot import name 'Engine'`

- [ ] **Step 3: Implement Engine**

```python
# crawler/engine.py
import asyncio
import random
import httpx
from pathlib import Path

from .extractor import extract_links
from .rate_limiter import RateLimiter
from .state import State
from .storage import save, url_to_file_path


class Engine:
    def __init__(
        self,
        config: dict,
        state: State,
        archive_dir: Path,
        rate_limiter: RateLimiter,
    ):
        self._config = config
        self._state = state
        self._archive_dir = archive_dir
        self._rate_limiter = rate_limiter

    async def run(self) -> None:
        self._state.reset_in_progress()
        tasks: set[asyncio.Task] = set()

        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=self._config["timeout"],
        ) as client:
            while True:
                while len(tasks) < self._config["concurrency"]:
                    row = self._state.next_pending()
                    if row is None:
                        break
                    self._state.mark_in_progress(row["url"])
                    task = asyncio.create_task(
                        self._process(client, dict(row))
                    )
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)

                if not tasks:
                    break

                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)

    async def _process(self, client: httpx.AsyncClient, row: dict) -> None:
        url = row["url"]
        is_asset = row["type"] == "asset"

        await self._rate_limiter.acquire()
        jitter = self._config["jitter"]
        if jitter > 0:
            await asyncio.sleep(random.uniform(-jitter, jitter))

        for attempt in range(self._config["max_retries"]):
            try:
                response = await client.get(url)

                if response.status_code == 404:
                    self._state.mark_skipped(url)
                    return

                if response.status_code == 429:
                    await asyncio.sleep(60)
                    continue

                if response.status_code >= 500:
                    await asyncio.sleep(2**attempt)
                    continue

                file_path = url_to_file_path(url, is_asset=is_asset)
                save(self._archive_dir, file_path, response.content)
                self._state.mark_done(url, file_path, response.status_code)

                if not is_asset:
                    for link_url, link_type, priority in extract_links(
                        response.content, url
                    ):
                        self._state.enqueue(link_url, link_type, priority)
                return

            except httpx.TimeoutException:
                if attempt == self._config["max_retries"] - 1:
                    self._state.mark_failed(url, "timeout")
                    return
                await asyncio.sleep(2**attempt)

            except Exception as exc:
                self._state.mark_failed(url, str(exc))
                return

        self._state.mark_failed(url, "max retries exceeded")
```

- [ ] **Step 4: Run to verify passing**

```bash
uv run pytest tests/test_engine.py -v
```

Expected: `5 passed`

- [ ] **Step 5: Commit**

```bash
git add crawler/engine.py tests/test_engine.py
git commit -m "feat: async crawl engine with retry, rate limiting, and link discovery"
```

---

## Task 7: CLI

**Files:**
- Create: `main.py`
- Create: `tests/test_cli.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_cli.py
import pytest
from click.testing import CliRunner
from unittest.mock import patch, MagicMock
from main import cli


@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture
def config_file(tmp_path):
    cfg = tmp_path / "config.toml"
    db = tmp_path / "crawl.db"
    archive = tmp_path / "archive"
    archive.mkdir()
    cfg.write_text(f"""
[crawler]
target_url = "https://forums.rpgmakerweb.com/"
requests_per_second = 2.0
jitter = 0.0
concurrency = 1
max_retries = 3
timeout = 5

[storage]
archive_dir = "{archive}"
db_path = "{db}"
""")
    return str(cfg)


def test_status_shows_empty_when_no_db(runner, config_file):
    result = runner.invoke(cli, ["--config", config_file, "crawl", "status"])
    assert result.exit_code == 0


def test_retry_failed_succeeds(runner, config_file):
    result = runner.invoke(cli, ["--config", config_file, "crawl", "retry-failed"])
    assert result.exit_code == 0
    assert "pending" in result.output


def test_skip_members_succeeds(runner, config_file):
    result = runner.invoke(cli, ["--config", config_file, "crawl", "skip-members"])
    assert result.exit_code == 0
    assert "skipped" in result.output
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/test_cli.py -v
```

Expected: `ImportError: cannot import name 'cli' from 'main'`

- [ ] **Step 3: Implement main.py**

```python
# main.py
import asyncio
import tomllib
from pathlib import Path

import click

from crawler.engine import Engine
from crawler.rate_limiter import RateLimiter
from crawler.state import State


def _load_config(path: str) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


@click.group()
@click.option("--config", default="config.toml", help="Path to config file")
@click.pass_context
def cli(ctx: click.Context, config: str) -> None:
    ctx.ensure_object(dict)
    ctx.obj["config"] = _load_config(config)


@cli.group()
def crawl() -> None:
    pass


@crawl.command()
@click.pass_context
def start(ctx: click.Context) -> None:
    cfg = ctx.obj["config"]
    state = State(cfg["storage"]["db_path"])
    archive_dir = Path(cfg["storage"]["archive_dir"])
    archive_dir.mkdir(parents=True, exist_ok=True)

    if state.next_pending() is None:
        state.enqueue(cfg["crawler"]["target_url"], "index", 1)
        click.echo(f"Seeded queue with {cfg['crawler']['target_url']}")

    rate_limiter = RateLimiter(
        rate=cfg["crawler"]["requests_per_second"],
        burst=cfg["crawler"]["concurrency"],
    )
    engine = Engine(cfg["crawler"], state, archive_dir, rate_limiter)

    click.echo("Starting crawl. Press Ctrl+C to pause (resume with start).")
    try:
        asyncio.run(engine.run())
        click.echo("Crawl complete.")
    except KeyboardInterrupt:
        click.echo("\nPaused. Run 'start' to resume.")


@crawl.command()
@click.pass_context
def status(ctx: click.Context) -> None:
    cfg = ctx.obj["config"]
    state = State(cfg["storage"]["db_path"])
    counts = state.get_counts()
    if not counts:
        click.echo("No URLs in database yet.")
        return
    click.echo(f"{'STATUS':<12} {'TYPE':<12} {'COUNT':>8}")
    click.echo("-" * 34)
    for row in counts:
        click.echo(f"{row['status']:<12} {row['type']:<12} {row['n']:>8}")


@crawl.command("retry-failed")
@click.pass_context
def retry_failed(ctx: click.Context) -> None:
    cfg = ctx.obj["config"]
    state = State(cfg["storage"]["db_path"])
    state.reset_failed()
    click.echo("Reset failed URLs to pending.")


@crawl.command("skip-members")
@click.pass_context
def skip_members(ctx: click.Context) -> None:
    cfg = ctx.obj["config"]
    state = State(cfg["storage"]["db_path"])
    state.skip_members()
    click.echo("Marked pending member URLs as skipped.")


if __name__ == "__main__":
    cli()
```

- [ ] **Step 4: Run to verify passing**

```bash
uv run pytest tests/test_cli.py -v
```

Expected: `3 passed`

- [ ] **Step 5: Run the full test suite**

```bash
uv run pytest -v
```

Expected: all tests pass across all modules

- [ ] **Step 6: Commit**

```bash
git add main.py tests/test_cli.py
git commit -m "feat: click cli with start, status, retry-failed, skip-members"
```

---

## Task 8: End-to-End Smoke Test

Verify the full pipeline works against a locally mocked mini-forum.

**Files:**
- Create: `tests/test_e2e.py`

- [ ] **Step 1: Write the e2e test**

```python
# tests/test_e2e.py
import asyncio
import pytest
import respx
import httpx
from pathlib import Path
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


@respx.mock
async def test_full_crawl_pipeline(tmp_path):
    respx.get(f"{BASE}/").mock(return_value=httpx.Response(200, content=INDEX_HTML))
    respx.get(f"{BASE}/forums/rpg-maker-mv.5/").mock(
        return_value=httpx.Response(200, content=CATEGORY_HTML)
    )
    respx.get(f"{BASE}/forums/rpg-maker-mv.5/page-2").mock(
        return_value=httpx.Response(200, content=CATEGORY_PAGE2_HTML)
    )
    respx.get(f"{BASE}/threads/great-game.100/").mock(
        return_value=httpx.Response(200, content=THREAD_HTML)
    )
    respx.get(f"{BASE}/threads/another-game.101/").mock(
        return_value=httpx.Response(200, content=THREAD2_HTML)
    )
    respx.get(f"{BASE}/data/attachments/1/banner.png").mock(
        return_value=httpx.Response(200, content=IMAGE_BYTES)
    )
    respx.get(f"{BASE}/members/alice.1/").mock(
        return_value=httpx.Response(200, content=b"<html></html>")
    )

    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    state = State(str(tmp_path / "crawl.db"))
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

    counts = state.get_counts()
    failed = sum(r["n"] for r in counts if r["status"] == "failed")
    assert failed == 0
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/test_e2e.py -v
```

Expected: `FAILED` — the test infrastructure works but the pipeline has a gap to find (likely path handling for category page-2 URL without trailing slash)

- [ ] **Step 3: Fix any gaps found, re-run**

```bash
uv run pytest tests/test_e2e.py -v
```

Expected: `1 passed`

- [ ] **Step 4: Run the full suite one final time**

```bash
uv run pytest -v
```

Expected: all tests pass

- [ ] **Step 5: Commit**

```bash
git add tests/test_e2e.py
git commit -m "test: end-to-end smoke test covering full crawl pipeline"
```

---

## Self-Review Notes

**Spec coverage check:**
- ✅ Architecture (5 modules) — Tasks 2–7
- ✅ SQLite schema with all columns — Task 3
- ✅ Priority table (index 1 → member 5) — Task 5 extractor
- ✅ File layout (html/ + assets/ + proxy/) — Task 4
- ✅ in_progress reset on startup — Task 6 engine.run()
- ✅ Retry/backoff per error type — Task 6 _process()
- ✅ CLI commands (start, status, retry-failed, skip-members) — Task 7
- ✅ config.toml with all keys — Task 1

**Type consistency:**
- `State` methods: `enqueue`, `next_pending`, `mark_in_progress`, `mark_done`, `mark_failed`, `mark_skipped`, `reset_failed`, `reset_in_progress`, `skip_members`, `get_counts` — consistent across Tasks 3, 6, 7
- `url_to_file_path(url, is_asset=False)` — consistent across Tasks 4, 6
- `save(archive_dir, file_path, content)` — consistent across Tasks 4, 6
- `extract_links(html, base_url)` → `list[tuple[str, str, int]]` — consistent across Tasks 5, 6
- `Engine(config, state, archive_dir, rate_limiter)` — consistent across Tasks 6, 7, 8
