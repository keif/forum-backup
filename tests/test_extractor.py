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


def test_empty_href_not_enqueued():
    html = b'<html><body><a href="">Home</a></body></html>'
    links = extract_links(html, BASE)
    index_links = [u for u, t, _ in links if t == "index"]
    assert len(index_links) == 0


def test_source_tag_extracted_as_asset():
    html = b'<html><body><picture><source src="/data/img@2x.png"></picture></body></html>'
    links = extract_links(html, BASE)
    assets = [(u, t, p) for u, t, p in links if t == "asset"]
    assert any("img@2x.png" in u for u, _, _ in assets)
