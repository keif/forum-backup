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
