"""Which questions are replayed (labels/*.yaml), what the judge said about each answer (*.verdicts.yaml), and
the answers that were judged (*.answers.jsonl).

A verdict is keyed by the question and the exact answer text: a changed answer is simply not judged yet.
"""
import hashlib
import json
import random
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from .model import Question, parse_time

LABELS_DIR = Path("labels")
VERDICTS = ("solved", "partial", "wrong", "dont_know")


class LabelError(RuntimeError):
    pass


@dataclass(frozen=True)
class Label:
    number: int
    unfindable: str = ""  # why neither docs nor source held the answer then; such a question is not scored


@dataclass(frozen=True)
class Verdict:
    verdict: str
    reason: str
    judge: str


def slug(repo: str) -> str:
    """The repository as the label, verdict and answer file names say it."""
    return repo.replace("/", "-")


def load_labelled(db: sqlite3.Connection, labels_dir: Path = LABELS_DIR) -> list[tuple[Question, Label]]:
    """Every label with its question, which must have been fetched with an accepted answer."""
    pairs = []
    for path in sorted(labels_dir.glob("*.yaml")):
        if path.name.endswith(".verdicts.yaml"):
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        repo = data["repo"]
        for entry in data["labels"]:
            label = Label(entry["discussion"], entry.get("unfindable", ""))
            row = db.execute("SELECT * FROM question WHERE repo = ? AND number = ?", (repo, label.number)).fetchone()
            if row is None:
                raise LabelError(f"{path.name}: discussion {label.number} has no fetched accepted answer; "
                                 f"run `hindcast fetch {repo} --since <date>` first")
            pairs.append((Question(repo, row["number"], row["title"], row["body"],
                                   parse_time(row["asked_at"]), row["url"]), label))
    if not pairs:
        raise LabelError(f"no labels found in {labels_dir}/*.yaml")
    return pairs


def answer_key(number: int, answer: str) -> str:
    return hashlib.sha256(f"{number}\n{answer}".encode()).hexdigest()[:10]


def draw(db: sqlite3.Connection, repo: str, count: int, seed: int, since: datetime | None = None,
         until: datetime | None = None, labels_dir: Path = LABELS_DIR) -> list[int]:
    """Fetched questions neither labelled nor left out, in an order the seed alone decides."""
    path = labels_dir / f"{slug(repo)}.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    taken = {entry["discussion"] for part in ("labels", "left_out") for entry in data.get(part) or []}
    numbers = sorted(row["number"] for row in db.execute("SELECT number, asked_at FROM question WHERE repo = ?", (repo,))
                     if row["number"] not in taken and (since is None or parse_time(row["asked_at"]) >= since)
                     and (until is None or parse_time(row["asked_at"]) < until))
    random.Random(seed).shuffle(numbers)
    return numbers[:count]


def load_verdicts(labels_dir: Path = LABELS_DIR) -> dict[tuple[str, str], Verdict]:
    """By (repository slug, answer key): the same words can be judged differently under another repository."""
    verdicts: dict[tuple[str, str], Verdict] = {}
    for path in sorted(labels_dir.glob("*.verdicts.yaml")):
        repo = path.name.removesuffix(".verdicts.yaml")
        for entry in yaml.safe_load(path.read_text(encoding="utf-8")) or []:
            key, verdict = str(entry["key"]), Verdict(entry["verdict"], entry["reason"], entry["judge"])
            if verdict.verdict not in VERDICTS:
                raise LabelError(f"{path.name}: {key}: verdict {verdict.verdict!r} is not one of {', '.join(VERDICTS)}")
            if (repo, key) in verdicts:
                raise LabelError(f"{path.name}: {key} is judged twice")
            verdicts[repo, key] = verdict
    return verdicts


def load_answers(labels_dir: Path = LABELS_DIR) -> dict[tuple[str, str, int], str]:
    """The saved answers, by (repository slug, agent, question number): the ones the published figures are about."""
    return {(path.name.removesuffix(".answers.jsonl"), e["agent"], e["number"]): e["answer"]
            for path in sorted(labels_dir.glob("*.answers.jsonl")) for e in read_answers(path)}


def read_answers(path: Path) -> list[dict]:
    """The entries of one answers file, each checked against its key."""
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]  # not splitlines
    for entry in entries:
        if entry["key"] != answer_key(entry["number"], entry["answer"]):
            raise LabelError(f"{path.name}: {entry['key']}: the answer was changed after its key was made")
    return entries


def future_releases(text: str, library: str, version_then: str | None) -> list[str]:
    """Releases of this library named in an answer that did not exist yet when the question was asked. Only a version
    written right after the name counts: 2.1.0 or 0.47.2 alone is often another library's."""
    if not version_then:
        return []
    number = lambda version: tuple(map(int, re.match(r"\d+(?:\.\d+)*", version).group().split(".")))  # not b1, rc1
    named = re.findall(rf"(?<![\w.-]){library}(?:\[[\w,-]*\])?(?:\s*(?:==|>=|~=)\s*|\s+v?)(\d+(?:\.\d+)+)", text, re.IGNORECASE)
    return [v for v in dict.fromkeys(named) if number(v) > number(version_then)]
