"""Turns saved results into the weather chart: one band per agent, one station per question."""
import json
import sqlite3
from collections import Counter
from dataclasses import dataclass
from math import comb

from .agents import GEMINI_MODELS, RELEASED
from .docs import library
from .labels import VERDICTS, Label, Verdict, answer_key, future_releases, slug
from .model import Question

AGENTS = [*GEMINI_MODELS, "baseline"]
NAMES = {"gemini-3.1-flash-lite": "Gemini 3.1 Flash-Lite", "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite",
         "baseline": "Top search hit, no model"}
SHOWN = dict(zip(VERDICTS, ("solved", "partial", "wrong", "don't know")))
RANK = {"solved": 2, "partial": 1}  # a wrong answer and "I don't know" both rank 0


@dataclass(frozen=True)
class Station:
    question: Question
    label: Label
    result: sqlite3.Row | None
    judged: Verdict | None
    future: list[str]  # releases named in the answer that did not exist when the question was asked

    @property
    def library(self) -> str:
        return library(self.question.repo).name

    @property
    def verdict(self) -> str | None:
        """None for a station that counts nowhere: not run, not judged, or not scored."""
        return self.judged.verdict if self.judged else None

    @property
    def state(self) -> str:
        if self.label.unfindable:
            return "not scored"
        if self.result is None:
            return "not run"
        return SHOWN[self.verdict] if self.verdict else "not judged yet"


def station(question: Question, label: Label, result: sqlite3.Row | None, verdicts: dict[tuple[str, str], Verdict]) -> Station:
    if result is None:
        return Station(question, label, None, None, [])
    key = (slug(question.repo), answer_key(question.number, result["answer"]))
    judged = None if label.unfindable else verdicts.get(key)
    future = future_releases(result["answer"], library(question.repo).name, result["docs_version"])
    return Station(question, label, result, judged, future)


def tally(stations: list[Station]) -> dict:
    """Counts over the judged answers; what is left out is counted beside them."""
    counts = Counter(s.verdict for s in stations if s.verdict)
    states = Counter(s.state for s in stations)
    return {"judged": sum(counts.values()), "counts": [(SHOWN[v], counts[v]) for v in VERDICTS],
            "unjudged": states["not judged yet"], "unscored": states["not scored"]}


def saved(answer: str | None) -> dict | None:
    """An answer from the repository standing in for a run not made here: no commit, version or search log."""
    return None if answer is None else {"answer": answer, "docs_commit": None, "docs_version": None, "searches": None}


def bands(db: sqlite3.Connection, pairs: list[tuple[Question, Label]], verdicts: dict[tuple[str, str], Verdict],
          answers: dict[tuple[str, str, int], str] | None = None) -> list[dict]:
    results = {(r["repo"], r["agent"], r["number"]): r for r in db.execute("SELECT * FROM result")}
    answers = answers or {}
    ordered = sorted(pairs, key=lambda pair: pair[0].asked_at)
    chart = []
    for agent in AGENTS:
        stations = [station(q, label, results.get((q.repo, agent, q.number)) or saved(answers.get((slug(q.repo), agent, q.number))),
                            verdicts) for q, label in ordered]
        released = RELEASED.get(agent)
        sides = [stations] if released is None else [[s for s in stations if s.question.asked_at < released],
                                                     [s for s in stations if s.question.asked_at >= released]]
        chart.append({"agent": agent, "name": NAMES[agent], "released": released, "stations": stations,
                      "sides": [{"stations": side, "tally": tally(side)} for side in sides]})
    return chart


def by_library(chart: list[dict]) -> list[dict]:
    """The same counts again, one library at a time."""
    names = dict.fromkeys(s.library for s in chart[0]["stations"])
    return [{"library": name, "rows": [(band["name"], tally([s for s in band["stations"] if s.library == name]))
                                       for band in chart]} for name in sorted(names)]


def sign_test(wins: int, losses: int) -> float:
    """Chance of a split at least this lopsided if neither agent were better (two-sided)."""
    n = wins + losses
    return min(1.0, 2 * sum(comb(n, k) for k in range(min(wins, losses) + 1)) / 2 ** n) if n else 1.0


def compare(first: dict, second: dict) -> dict | None:
    """The two bands on the questions where both answers are judged."""
    pairs = [(a, b) for a, b in zip(first["stations"], second["stations"]) if a.verdict and b.verdict]
    if not pairs:
        return None
    ahead = sum(RANK.get(a.verdict, 0) > RANK.get(b.verdict, 0) for a, b in pairs)
    behind = sum(RANK.get(a.verdict, 0) < RANK.get(b.verdict, 0) for a, b in pairs)
    leader = None
    if sign_test(ahead, behind) < 0.05:
        leader = first["name"] if ahead > behind else second["name"]
    return {"n": len(pairs), "ahead": ahead, "behind": behind, "leader": leader,
            "solved": [sum(s.verdict == "solved" for s in side) for side in zip(*pairs)]}


def looked_up(result: sqlite3.Row | dict) -> list[dict] | None:
    return None if result["searches"] is None else json.loads(result["searches"])
