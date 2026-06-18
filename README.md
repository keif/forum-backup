# forum-backup

Resumable async crawler that archives a XenForo forum to local disk — raw HTML pages plus every image and attachment, persisted in a SQLite-backed queue so a multi-day crawl can pause, resume, and recover from failures without losing progress.

Currently configured for `https://forums.rpgmakerweb.com/` (~58k category/thread pages + ~142k assets + ~82k member profiles at last count).

## Why this exists

Community forums are fragile. Hosting bills, owner attention, and platform decisions can all take a site offline overnight, and a forum that has been the canonical place for a community for fifteen years can disappear with no warning and no export. RPGMakerWeb's forum is the motivating example: a large, guest-readable XenForo install full of tutorials, scripts, and conversations that nothing else captures.

This project builds a faithful local archive — the HTML the site actually serves, plus every asset linked from it — so the content survives independent of the live site. Processing the archive into structured formats (JSON, Markdown, search indexes) is deliberately a separate later step, run against this archive as the source of truth.

## What it captures

- **Categories and thread index pages** (`html/forums/...`)
- **Threads and all their pagination** (`html/threads/.../page-N.html`)
- **Member profiles** (`html/members/...`) — can be skipped at runtime
- **Images and attachments** (`assets/...`), including third-party hosts proxied under `assets/proxy/<host>/...`

## What it skips

- Anything behind login (staff areas, private conversations) — the crawler runs as a guest
- JavaScript-rendered content not present in the server HTML
- Incremental re-crawl / diff detection (one-shot snapshot; see Future work)
- Processing into structured formats — the raw archive is the deliverable

## How it works

The crawler is an async pipeline coordinated through a SQLite queue. Every URL discovered enters the queue; workers pull from it, fetch, parse, and write back any new URLs found. State on disk is the only source of truth, which is what makes the crawl resumable.

```
                ┌────────────────────┐
                │   config.toml      │
                │ (target, rate, …)  │
                └─────────┬──────────┘
                          │
                          ▼
   ┌──────────────────────────────────────────┐
   │  CLI (main.py)                           │
   │  start │ status │ retry-failed │ skip-…  │
   └─────────────────────┬────────────────────┘
                         │
                         ▼
   ┌──────────────────────────────────────────┐
   │  Engine (asyncio task pool, N workers)   │
   │                                          │
   │   ┌─────────┐  acquire   ┌────────────┐  │
   │   │  Rate   │◀──────────▶│  Worker N  │  │
   │   │ limiter │            │            │  │
   │   └─────────┘            │  1. fetch  │  │
   │                          │  2. save   │  │
   │   ┌─────────┐            │  3. parse  │  │
   │   │  State  │◀──────────▶│  4. enq.   │  │
   │   │ (sqlite)│            └────────────┘  │
   │   └─────────┘                            │
   └──────────────────────────────────────────┘
                         │
                         ▼
                  archive/ + crawl.db
```

### The pieces

| Module | Responsibility |
|---|---|
| `crawler/rate_limiter.py` | Token-bucket limiter, asyncio-safe, supports burst |
| `crawler/state.py` | SQLite-backed URL queue with full status lifecycle (`pending → in_progress → done\|failed\|skipped`), WAL mode, context manager |
| `crawler/storage.py` | URL → file path mapping with a path-traversal guard; routes third-party assets under `assets/proxy/<host>/` |
| `crawler/extractor.py` | BeautifulSoup/lxml link extraction, classifies XenForo URLs by type (`thread`, `forum`, `member`, `asset`, …) |
| `crawler/engine.py` | Async worker pool, retry loop (429 doesn't consume retry budget), jitter between requests |
| `main.py` | Click CLI; wraps every command in a `State` context manager so the DB closes cleanly |

### Lifecycle of a single URL

1. **Enqueued** — discovered by the extractor (or seeded by `start`); inserted with `status='pending'`, ordered by `(priority ASC, discovered_at ASC)`.
2. **Claimed** — a worker calls `next_pending()` and flips it to `in_progress`. Crashes here leave it stuck until a manual reset, which is fine for a single-operator tool.
3. **Fetched** — worker waits for a rate-limiter token, then issues the HTTP request. Failures retry with backoff; HTTP 429 retries without consuming the retry budget so a polite-but-throttled crawl doesn't permanently fail URLs.
4. **Saved** — response body is written to disk under `archive/`. The path is computed from the URL and then verified to land inside `archive/` (path-traversal guard).
5. **Parsed** — HTML responses go through the extractor; any newly-discovered URLs are `enqueue`d. Assets skip this step.
6. **Marked done** — status flips to `done` with `file_path`, `status_code`, and `crawled_at` recorded. Failures flip to `failed` with the error captured for later inspection.

### Why these choices

- **SQLite over an in-memory queue.** State on disk means `Ctrl+C` is safe at any point; `crawl start` just resumes from `pending`. No "where was I?" recovery code to write.
- **`httpx + asyncio` over Scrapy.** Scrapy's middleware/pipeline abstraction fights a "save raw HTML faithfully" use case. Direct httpx is more transparent and pauses cleanly.
- **One `urls` table, priority as an integer.** Queue, history, and reporting all live in one place. Re-prioritization is a `SQL UPDATE`, not a refactor.
- **Conservative crawl rate (2 req/s, 3 workers).** This is a multi-week crawl; being polite is cheaper than getting IP-banned. Numbers are tunable in `config.toml`.
- **Raw HTML first, processing later.** Structured extraction is destructive — you decide what to keep. Raw HTML is the source of truth to re-process from when the format requirements change.

## Quickstart

Requires Python 3.11+ and [`uv`](https://github.com/astral-sh/uv).

```bash
uv sync
uv run main.py crawl start
```

The crawl seeds itself with `config.toml`'s `target_url` on first run, then expands from there. Press `Ctrl+C` to pause; re-run `start` to resume.

In a second terminal:

```bash
uv run main.py crawl status
```

## CLI reference

```
uv run main.py [--config <path>] crawl <command>
```

| Command | What it does |
|---|---|
| `start` | Seeds the queue (first run) and runs the async worker pool until queue drains |
| `status` | Prints counts grouped by `(status, type)` — what's pending, in-progress, done, failed |
| `retry-failed` | Resets every `failed` URL back to `pending` so the next `start` re-tries them |
| `skip-members` | Marks all pending member-profile URLs as `skipped` (the ~82k member crawl is ~11 hours and is often the lowest-value chunk) |

`--config` defaults to `./config.toml`.

## Configuration

`config.toml`:

```toml
[crawler]
target_url           = "https://forums.rpgmakerweb.com/"
requests_per_second  = 2.0    # token-bucket fill rate
jitter               = 0.3    # random delay (0..jitter seconds) added per request
concurrency          = 3      # worker pool size; also the burst size of the rate limiter
max_retries          = 5      # per-URL retry budget (429s don't count)
timeout              = 30     # httpx request timeout, seconds

[storage]
archive_dir = "./archive"
db_path     = "./crawl.db"
```

## Archive layout

```
archive/
├── html/
│   ├── index.html
│   ├── forums/<slug>/index.html
│   ├── forums/<slug>/page-2.html
│   ├── threads/<slug>/index.html
│   ├── threads/<slug>/page-3.html
│   └── members/<slug>/index.html
└── assets/
    ├── data/attachments/<id>/<filename>
    ├── styles/...
    └── proxy/<external-host>/<original-path>
```

URLs map deterministically to paths, so any tool can navigate the archive without consulting the database. The DB is only authoritative for *queue state*, not for *what's on disk*.

## Tests

```bash
uv run pytest
```

52 tests covering the rate limiter, state machine, storage path mapping (including traversal guard), extractor, engine retry/queue behavior, CLI commands, and an end-to-end pipeline smoke test with strict `respx` mocking (`assert_all_called=True`).

## Operational notes

- **SQLite WAL files.** While a crawl is running, `crawl.db-shm` and `crawl.db-wal` exist alongside `crawl.db`. Don't copy or delete the DB during an active crawl; use `crawl status` to read it safely.
- **Disk usage.** This archive is expected to land in the 500 GB – 1 TB range once assets finish. Check `df -h .` before the asset wave (status will show a large pending count for `type='asset'`).
- **Failures.** A few `failed` URLs are normal — transient 5xxs, deleted attachments. `crawl status` will surface them; `retry-failed` is the recovery path.

## Future work

Tracked here so the design intent is recoverable later:

- **Upload destination** for the completed archive. Candidates: Cloudflare R2, Backblaze B2, Internet Archive. (GitHub is too large.)
- **Processing pipeline** — HTML → JSON/Markdown/SQL. Deliberately deferred until the raw archive is complete.
- **Incremental re-crawl** — no diff detection today. If the forum stays active, periodic refreshes need a strategy (Last-Modified? ETag? full re-fetch?).
- **Authenticated content** — currently guest-only. Staff areas and private content aren't captured.

## Project layout

```
.
├── crawler/                 # library code
│   ├── engine.py
│   ├── extractor.py
│   ├── rate_limiter.py
│   ├── state.py
│   └── storage.py
├── tests/                   # pytest suite
├── docs/superpowers/
│   ├── specs/               # design spec (the "why and what")
│   └── plans/               # TDD implementation plan (the "how")
├── main.py                  # CLI entrypoint
├── config.toml              # runtime configuration
└── pyproject.toml
```

For the original design rationale and the task-by-task implementation plan, see `docs/superpowers/specs/` and `docs/superpowers/plans/`.
