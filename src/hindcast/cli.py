import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

import uvicorn

from .agents import AgentError, get_agent
from .docs import DocsError, library, sync_clone
from .github import GitHub, GitHubError, fetch_questions
from .labels import LabelError, draw, load_labelled
from .replay import run_agent
from .sheet import blind_sheet, save_answers
from .store import connect

PORT = 8101


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hindcast")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="download answered discussions and the repo's history")
    fetch.add_argument("repo", help="owner/repo")
    fetch.add_argument("--since", required=True, help="YYYY-MM-DD, UTC")
    fetch.add_argument("--until", help="YYYY-MM-DD, UTC: leave out newer questions (saves requests)")
    drawn = commands.add_parser("draw", help="pick questions to label at random, the same ones for the same seed")
    drawn.add_argument("repo", help="owner/repo")
    drawn.add_argument("--count", type=int, required=True)
    drawn.add_argument("--seed", type=int, required=True)
    drawn.add_argument("--since", help="YYYY-MM-DD, UTC")
    drawn.add_argument("--until", help="YYYY-MM-DD, UTC: asked before this day")
    run = commands.add_parser("run", help="answer every labelled question")
    run.add_argument("--agent", required=True, help="baseline, gemini-3.1-flash-lite or gemini-3.5-flash-lite")
    commands.add_parser("sheet", help="write the blind sheet of answers not judged yet to standard output")
    commands.add_parser("answers", help="save the scored answers in labels/, next to the verdicts")
    commands.add_parser("serve", help=f"the chart on http://127.0.0.1:{PORT}")
    export = commands.add_parser("export", help="write the results page as plain files, for a static host")
    export.add_argument("folder", type=Path, help="empty, or an earlier export")
    args = parser.parse_args(argv)
    try:
        return {"fetch": do_fetch, "run": do_run, "sheet": do_sheet, "answers": do_answers, "serve": do_serve,
                "export": do_export, "draw": do_draw}[args.command](args)
    except (GitHubError, DocsError, LabelError, AgentError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


def do_fetch(args) -> int:
    library(args.repo)
    since, until = day(args.since), day(args.until)
    db = connect()
    sync_clone(args.repo)
    gh = GitHub(db)
    stored = fetch_questions(gh, args.repo, since, until)
    print(f"{stored} answered questions from {args.since} to {args.until or 'now'} saved ({gh.requests_made} GitHub requests made)")
    return 0


def day(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc) if text else None


def do_draw(args) -> int:
    library(args.repo)
    numbers = draw(connect(), args.repo, args.count, args.seed, day(args.since), day(args.until))
    for number in numbers:
        print(f"  - discussion: {number}")
    if len(numbers) < args.count:
        print(f"only {len(numbers)} fetched questions were left to draw", file=sys.stderr)
    return 0


def do_run(args) -> int:
    db = connect()
    print(run_agent(db, args.agent, get_agent(args.agent), load_labelled(db)))
    return 0


def do_sheet(args) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # redirected to a file, Windows would pick a narrower one
    print(blind_sheet(connect()), end="")
    return 0


def do_answers(args) -> int:
    print(save_answers(connect()))
    return 0


def do_export(args) -> int:
    from .export import export
    print(f"{export(args.folder)} pages written to {args.folder}")
    return 0


def do_serve(args) -> int:
    from .web import app
    uvicorn.run(app, host="127.0.0.1", port=PORT)
    return 0
