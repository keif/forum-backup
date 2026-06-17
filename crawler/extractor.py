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
    # Paths not matching any known XenForo route (e.g. /pages/, /watched/) are
    # intentionally dropped — they're outside the scope of this content backup.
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
        if not href.strip():
            continue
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
        raw = urljoin(base_url, tag["src"])
        parsed_img = urlparse(raw)
        url = parsed_img._replace(fragment="", query="").geturl()
        if url in seen:
            continue
        seen.add(url)
        results.append((url, "asset", _PRIORITY["asset"]))

    return results
