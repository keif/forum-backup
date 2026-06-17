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

def test_save_raises_on_path_traversal(tmp_path):
    with pytest.raises(ValueError, match="escapes archive dir"):
        save(tmp_path, "../etc/passwd", b"bad")

def test_asset_empty_path_raises():
    with pytest.raises(ValueError, match="empty path"):
        url_to_file_path("https://forums.rpgmakerweb.com", is_asset=True)

def test_url_to_file_path_custom_base_host():
    result = url_to_file_path(
        "https://other-forum.com/data/img.png",
        is_asset=True,
        base_host="other-forum.com",
    )
    assert result == "assets/data/img.png"
