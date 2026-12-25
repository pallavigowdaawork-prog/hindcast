"""The local page: the chart, one question in detail, and the ask box."""
import json
import os
import queue
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from .agents import DEFAULT_GEMINI, AgentError, QuotaExhausted, get_agent
from .chart import NAMES, bands, by_library, compare, looked_up
from .docs import LIBRARIES, DocsError, docs_for
from .labels import LabelError, load_answers, load_labelled, load_verdicts
from .model import clean_body
from .store import connect

DAILY_ASK_CAP = 20
REPO = "fastapi/fastapi"

app = FastAPI()
app.mount("/fonts", StaticFiles(directory=Path(__file__).parent / "fonts"), name="fonts")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


def short(repo: str) -> str:
    """What links and file names call a repository."""
    return repo.split("/")[1]


@app.get("/", response_class=HTMLResponse)
def home(request: Request, repo: str | None = None, q: int | None = None, agent: str = DEFAULT_GEMINI):
    local = {"gemini_on": bool(os.environ.get("GEMINI_API_KEY")), "ask_name": NAMES[ask_agent()], "cap": DAILY_ASK_CAP,
             "link": lambda question, name: f"?repo={short(question.repo)}&q={question.number}&agent={name}#detail"}
    try:
        db, context = load_page()
    except (LabelError, DocsError) as error:
        return templates.TemplateResponse(request, "page.html", local | {"problem": str(error)})
    named = {short(full): full for full in LIBRARIES}
    opened = context["opening"] if q is None else (named.get(repo or short(REPO)), q)  # old links carry no repo
    context = select(db, context | local, *opened, agent) | {"asked_for": q}
    return templates.TemplateResponse(request, "page.html", context)


def load_page() -> tuple[sqlite3.Connection, dict]:
    """What every page shows, whichever station is selected."""
    db = connect()
    pairs, verdicts, answers = load_labelled(db), load_verdicts(), load_answers()
    chart = bands(db, pairs, verdicts, answers)
    judged = [s.judged for band in chart for s in band["stations"] if s.judged]
    # open on something worth reading: a question the two models did not answer equally well
    first = next((a.question for a, b in zip(chart[0]["stations"], chart[1]["stations"]) if a.state != b.state),
                 pairs[0][0])
    return db, {"chart": chart, "comparison": compare(chart[0], chart[1]), "opening": (first.repo, first.number),
                "table": by_library(chart), "judges": ", ".join(sorted({v.judge for v in judged}))}


def select(db: sqlite3.Connection, context: dict, repo: str | None, number: int, agent: str) -> dict:
    """The page with one question and agent open."""
    context = context | {"agent": agent if agent in NAMES else DEFAULT_GEMINI}
    for band in context["chart"]:
        for station in band["stations"]:
            if (station.question.repo, station.question.number) == (repo, number) and band["agent"] == context["agent"]:
                row = db.execute("SELECT answer_body, answer_url FROM question WHERE repo = ? AND number = ?",
                                 (repo, number)).fetchone()
                context["detail"] = {
                    "station": station, "name": band["name"], "real": row["answer_body"], "real_url": row["answer_url"],
                    "body": clean_body(station.question.body),
                    "searches": looked_up(station.result) if station.result else []}
    return context


def ask_agent() -> str:
    return DEFAULT_GEMINI if os.environ.get("GEMINI_API_KEY") else "baseline"


class Ask(BaseModel):  # JSON only: another website cannot post it here without a CORS preflight, which fails
    question: str = Field(min_length=1, max_length=2000)


def count_ask(db) -> bool:
    """Count before calling Google: a failed question uses quota too."""
    day = f"{datetime.now(timezone.utc):%Y-%m-%d}"
    asked = db.execute("SELECT n FROM ask_count WHERE day = ?", (day,)).fetchone()
    if (asked["n"] if asked else 0) >= DAILY_ASK_CAP:
        return False
    db.execute("INSERT INTO ask_count VALUES (?, 1) ON CONFLICT(day) DO UPDATE SET n = n + 1", (day,))
    db.commit()
    return True


def answer_events(question: str, emit) -> None:
    try:
        db, name, now = connect(), ask_agent(), datetime.now(timezone.utc)
        if name != "baseline" and not count_ask(db):
            return emit(event="limit", message=f"Today's {DAILY_ASK_CAP} questions are used up. The limit resets at 00:00 UTC.")
        docs = docs_for(db, REPO)
        found = []

        def search(query):
            hits = docs.search(query, now)
            found.extend(hits[:1])
            emit(event="search", query=query[:200], found=[h.source for h in hits])
            return hits

        answer = get_agent(name)(question, search)
        commit, closest = docs.commit_at(now), None
        if name == "baseline" and answer.abstained and found:  # too weak to be an answer, still worth a look
            closest = {"source": found[0].source, "url": f"https://github.com/{REPO}/blob/{commit}/{found[0].path}"}
        emit(event="answer", text=answer.text, sources=answer.sources, commit=commit[:10], closest=closest)
    except QuotaExhausted:
        emit(event="limit", message="Google's free limit is used up for now. Try again later.")
    except AgentError as error:
        emit(event="error", message=str(error))
    except sqlite3.Error as error:
        emit(event="error", message=f"The local database could not be used ({error}). Try again in a minute.")
    except DocsError as error:
        emit(event="error", message=f"No copy of the docs to search. Run hindcast fetch first. ({error})")


@app.post("/ask")
def ask(body: Ask):
    events: queue.Queue = queue.Queue()

    def work():
        try:
            answer_events(body.question, lambda **event: events.put(event))
        finally:
            events.put(None)

    threading.Thread(target=work, daemon=True).start()
    return StreamingResponse((json.dumps(e) + "\n" for e in iter(events.get, None)), media_type="application/x-ndjson")
