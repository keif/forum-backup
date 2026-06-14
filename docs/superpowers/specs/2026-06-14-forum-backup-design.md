# Forum Backup — Design Spec

**Target:** https://forums.rpgmakerweb.com/ (XenForo)  
**Date:** 2026-06-14  
**Stack:** Python + uv  

---

## Goal

Produce a faithful raw archive of the RPG Maker Web forums — HTML pages and all images/attachments — stored locally, with a crawl that is resumable, polite, and observable.

Processing the archive into structured formats (JSON, Markdown, SQL) is out of scope for this phase.

---

## Scale

- Estimated crawl duration: ~24 days at conservative rate
- Estimated HTML-only size: 100–200 GB
- With images/attachments: 500 GB–1 TB+
- Storage: local disk first; upload destination to be decided separately

---

## Architecture

Five modules, each with one job:

```
forum-backup/
  pyproject.toml
  config.toml          # delay, concurrency, archive dir, target URL
  main.py              # CLI entry point
  crawler/
    __init__.py
    engine.py          # main async crawl loop
    state.py           # SQLite queue + crawl state
    extractor.py       # extract links & asset URLs from raw HTML
    storage.py         # write files to disk, build directory paths
    rate_limiter.py    # token bucket — enforces req/sec ceiling
  archive/             # gitignored — all downloaded files land here
```

**Data flow:**

```
seed URL → state.py (queue) → engine.py pulls next URL
  → httpx fetches → storage.py writes to disk
  → extractor.py finds new URLs → state.py enqueues unseen ones
  → repeat until queue empty
```

The SQLite state DB is the spine of the system — it survives process kills and makes resume automatic.

---

## Data Model

Single `urls` table drives queue, progress tracking, and resume:

```sql
CREATE TABLE urls (
  id            INTEGER PRIMARY KEY,
  url           TEXT UNIQUE NOT NULL,
  type          TEXT NOT NULL,        -- 'index'|'category'|'thread'|'asset'|'member'
  priority      INTEGER NOT NULL,     -- lower number = crawled first
  status        TEXT NOT NULL DEFAULT 'pending', -- 'pending'|'done'|'failed'|'skipped'
  file_path     TEXT,                 -- path relative to archive/
  status_code   INTEGER,
  error         TEXT,
  retry_count   INTEGER DEFAULT 0,
  discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  crawled_at    TIMESTAMP
);

CREATE INDEX idx_status_priority ON urls(status, priority);
```

**Priority values:**

| Type | Priority | Reason |
|------|----------|--------|
| `index` | 1 | Seeds all categories |
| `category` | 2 | Seeds all threads |
| `thread` | 3 | Core content |
| `asset` | 4 | Images and attachments |
| `member` | 5 | Secondary — crawled last |

---

## File Layout

Files mirror the URL path structure for easy correlation and navigability:

```
archive/
  html/
    index.html
    forums/
      general-discussion.2/
        index.html                  # category page 1
        page-2.html
        ...
      mapping-development.7/
        index.html
        ...
    threads/
      my-awesome-game.12345/
        index.html                  # thread page 1
        page-2.html
        ...
    members/
      username.456/
        index.html
  assets/
    data/
      attachments/
        ...
    styles/
      ...
    proxy/                          # external images fetched and stored locally
      ...
```

- First page of any paginated resource: `index.html`
- Subsequent pages: `page-N.html`
- External images referenced in posts: stored under `assets/proxy/` with domain preserved in path
- `file_path` in SQLite is relative to `archive/` so the archive root is portable

---

## Crawl Flow

**Startup:**
1. If DB is empty, seed with the forum index URL
2. Engine pulls next `pending` URL ordered by `priority ASC, discovered_at ASC`
3. Fetch → save to disk → extract new URLs → enqueue unseen → mark done
4. On restart: DB already has state; resumes automatically from pending rows

**Concurrency & rate limiting:**
- 3 concurrent workers (asyncio semaphore)
- Token bucket: max 2 req/sec across all workers combined
- Random jitter: ±0.3s per request

---

## Error Handling

| Scenario | Behaviour |
|----------|-----------|
| 429 Too Many Requests | Back off 60s, retry up to 5× |
| 503 / 5xx | Exponential backoff (2s, 4s, 8s…), retry up to 5× |
| 404 Not Found | Mark `skipped`, do not retry |
| Network timeout | Retry up to 3×, then mark `failed` |
| 5 consecutive failures | Mark `failed`, log, move on |

`failed` = hit an error and gave up (re-queueable)  
`skipped` = intentionally ignored (404s, deprioritized members)

---

## CLI

```
uv run main.py crawl start          # begin or resume crawl
uv run main.py crawl status         # show counts by status and type
uv run main.py crawl retry-failed   # reset all failed → pending
uv run main.py crawl skip-members   # mark all member URLs skipped
```

---

## Configuration (`config.toml`)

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

---

## Out of Scope (This Phase)

- Processing raw HTML into JSON, Markdown, or SQL
- Upload to remote storage (R2, B2, GitHub)
- Authentication / crawling logged-in content
- Incremental re-crawl / diff detection
