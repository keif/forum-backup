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
