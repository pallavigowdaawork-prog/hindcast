"""Replay labelled questions through an agent, saving each answer."""
import json
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime

from .agents import Agent, QuotaExhausted
from .docs import docs_for
from .labels import Label
from .model import Answer, Question


@dataclass(frozen=True)
class Replayed:
    answer: Answer
    docs_commit: str
    docs_version: str | None
    seconds: float


def answer_at(db: sqlite3.Connection, agent: Agent, repo: str, text: str, asked_at: datetime) -> Replayed:
    docs = docs_for(db, repo)
    started = time.perf_counter()
    answer = agent(text, lambda query: docs.search(query, asked_at))
    seconds = time.perf_counter() - started
    return Replayed(answer, docs.commit_at(asked_at), docs.version(asked_at, repo.split("/")[1]), seconds)


def run_agent(db: sqlite3.Connection, name: str, agent: Agent, pairs: list[tuple[Question, Label]]) -> str:
    """Answer every labelled question not answered yet, saving each answer as it arrives."""
    done = {(r["repo"], r["number"]) for r in db.execute("SELECT repo, number FROM result WHERE agent = ?", (name,))}
    todo = [q for q, _ in pairs if (q.repo, q.number) not in done]
    for count, question in enumerate(todo):
        print(f"{count + 1}/{len(todo)}: {name}, discussion {question.number}", flush=True)
        try:
            reply = answer_at(db, agent, question.repo, question.text, question.asked_at)
        except QuotaExhausted as stop:
            return f"stopped after {count} of {len(todo)} new answers. {stop}"
        answer = reply.answer
        db.execute("INSERT INTO result VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            question.repo, name, question.number, answer.text, int(answer.abstained), json.dumps(answer.sources),
            reply.docs_commit, reply.docs_version, reply.seconds, answer.tokens, json.dumps(answer.searches), answer.requests))
        db.commit()
    return f"{len(todo)} new answers ({len(pairs) - len(todo)} were already saved)"
