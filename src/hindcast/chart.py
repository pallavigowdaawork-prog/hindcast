"""Turns saved results into the weather chart: one band per agent, one station per question."""
import json
import sqlite3
from collections import Counter
from dataclasses import dataclass
from math import comb

from .agents import GEMINI_MODELS, RELEASED
from .labels import PARTIAL, SOLVED, VERDICTS, Label, future_releases, grade
from .model import Answer, Question

AGENTS = [*GEMINI_MODELS, "baseline"]
NAMES = {"gemini-3.1-flash-lite": "Gemini 3.1 Flash-Lite", "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite",
         "baseline": "Top search hit, no model"}
RANK = {SOLVED: 2, PARTIAL: 1}  # a wrong answer and "I don't know" both rank 0


@dataclass(frozen=True)
class Station:
    question: Question
    label: Label
    result: sqlite3.Row | None
    verdict: str | None  # None: not run yet
    future: list[str]  # releases named in the answer that did not exist when the question was asked


def station(question: Question, label: Label, result: sqlite3.Row | None) -> Station:
    if result is None:
        return Station(question, label, None, None, [])
    answer = Answer(result["answer"], abstained=bool(result["abstained"]))
    return Station(question, label, result, grade(answer, label), future_releases(answer.text, result["docs_version"]))


def tally(stations: list[Station]) -> dict:
    """Counts over the questions run, keeping apart those whose answer could not be found at the time."""
    findable = [s for s in stations if s.verdict and s.label.in_docs]
    counts = Counter(s.verdict for s in findable)
    return {"run": len(findable), "counts": [(name, counts[name]) for name in VERDICTS],
            "solved": counts[SOLVED], "unfindable": sum(1 for s in stations if s.verdict and not s.label.in_docs),
            "unfindable_solved": sum(s.verdict == SOLVED and not s.label.in_docs for s in stations)}


def bands(db: sqlite3.Connection, pairs: list[tuple[Question, Label]]) -> list[dict]:
    results = {(r["repo"], r["agent"], r["number"]): r for r in db.execute("SELECT * FROM result")}
    ordered = sorted(pairs, key=lambda pair: pair[0].asked_at)
    chart = []
    for agent in AGENTS:
        stations = [station(q, label, results.get((q.repo, agent, q.number))) for q, label in ordered]
        released = RELEASED.get(agent)
        sides = [stations] if released is None else [[s for s in stations if s.question.asked_at < released],
                                                     [s for s in stations if s.question.asked_at >= released]]
        chart.append({"agent": agent, "name": NAMES[agent], "released": released, "stations": stations,
                      "sides": [{"stations": side, "tally": tally(side)} for side in sides], "tally": tally(stations)})
    return chart


def sign_test(wins: int, losses: int) -> float:
    """Chance of a split at least this lopsided if neither agent were better (two-sided)."""
    n = wins + losses
    return min(1.0, 2 * sum(comb(n, k) for k in range(min(wins, losses) + 1)) / 2 ** n) if n else 1.0


def compare(first: dict, second: dict) -> dict | None:
    """The two bands on the questions both have answered and whose answer could be found."""
    pairs = [(a, b) for a, b in zip(first["stations"], second["stations"]) if a.verdict and b.verdict and a.label.in_docs]
    if not pairs:
        return None
    ahead = sum(RANK.get(a.verdict, 0) > RANK.get(b.verdict, 0) for a, b in pairs)
    behind = sum(RANK.get(a.verdict, 0) < RANK.get(b.verdict, 0) for a, b in pairs)
    leader = None
    if sign_test(ahead, behind) < 0.05:
        leader = first["name"] if ahead > behind else second["name"]
    return {"n": len(pairs), "ahead": ahead, "behind": behind, "leader": leader,
            "solved": [sum(s.verdict == SOLVED for s in side) for side in zip(*pairs)]}


def looked_up(result: sqlite3.Row) -> list[dict]:
    return json.loads(result["searches"])
