import pytest
from click.testing import CliRunner
from unittest.mock import AsyncMock, MagicMock, patch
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


def test_start_seeds_and_runs(runner, config_file):
    with patch("main.Engine") as MockEngine:
        mock_engine = MagicMock()
        mock_engine.run = AsyncMock(return_value=None)
        MockEngine.return_value = mock_engine
        result = runner.invoke(cli, ["--config", config_file, "crawl", "start"])
    assert result.exit_code == 0
    assert "Seeded queue" in result.output
    assert "Crawl complete" in result.output
