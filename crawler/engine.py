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

                await asyncio.wait(set(tasks), return_when=asyncio.FIRST_COMPLETED)

    async def _process(self, client: httpx.AsyncClient, row: dict) -> None:
        url = row["url"]
        is_asset = row["type"] == "asset"

        await self._rate_limiter.acquire()
        jitter = self._config["jitter"]
        if jitter > 0:
            await asyncio.sleep(random.uniform(0, jitter))

        attempt = 0
        while attempt < self._config["max_retries"]:
            try:
                response = await client.get(url)

                if response.status_code == 404:
                    self._state.mark_skipped(url)
                    return

                if response.status_code == 429:
                    await asyncio.sleep(60)
                    await self._rate_limiter.acquire()
                    continue  # does NOT increment attempt

                if response.status_code >= 500:
                    if attempt < self._config["max_retries"] - 1:
                        await asyncio.sleep(2**attempt)
                    attempt += 1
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
                attempt += 1

            except Exception as exc:
                self._state.mark_failed(url, str(exc))
                return

        self._state.mark_failed(url, "max retries exceeded")
