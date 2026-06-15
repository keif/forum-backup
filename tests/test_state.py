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
