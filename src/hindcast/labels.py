"""Labels say which facts a correct answer must contain; grading is plain phrase matching."""
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import yaml

from .model import Answer, Question, parse_time

LABELS_DIR = Path("labels")
SOLVED, PARTIAL, WRONG, DONT_KNOW = "solved", "partial", "wrong", "don't know"
VERDICTS = (SOLVED, PARTIAL, WRONG, DONT_KNOW)


class LabelError(ValueError):
    pass


@dataclass(frozen=True)
class Label:
    number: int
    facts: list[list[str]]  # each fact is a list of acceptable phrases
    checked_by: str
    in_docs: bool = True  # false: the accepted answer rests on something the docs could not have held then

    @property
    def human_checked(self) -> bool:
        return self.checked_by != "draft"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("`", "").replace("*", ""))


def has_fact(text: str, fact: list[str]) -> bool:
    """Whole words only: "pin" must not match inside "typing"."""
    text = _norm(text)
    for phrase in map(_norm, fact):
        # a version may be written "v1.46.1"; other words may not run into what comes before
        start = r"(?<![\d.])" if phrase[:1].isdigit() else r"(?<!\w)" if phrase[:1].isalnum() else ""
        end = r"(?!\w)" if phrase[-1:].isalnum() else ""
        if re.search(start + re.escape(phrase) + end, text):
            return True
    return False


def future_releases(text: str, version_then: str | None) -> list[str]:
    """FastAPI-style releases (0.x.y) named in an answer that did not exist yet when the question was asked."""
    if not version_then:
        return []
    number = lambda version: tuple(map(int, version.split(".")))
    return [v for v in dict.fromkeys(re.findall(r"\b0\.\d+\.\d+\b", text)) if number(v) > number(version_then)]


def grade(answer: Answer, label: Label) -> str:
    if answer.abstained:
        return DONT_KNOW
    found = sum(has_fact(answer.text, fact) for fact in label.facts)
    return SOLVED if found == len(label.facts) else PARTIAL if found else WRONG


def load_labelled(db: sqlite3.Connection, labels_dir: Path = LABELS_DIR) -> list[tuple[Question, Label]]:
    """Every label in labels/*.yaml with its question. A label whose facts are not
    in the accepted answer we fetched is refused: labels come from real answers only."""
    pairs = []
    for path in sorted(labels_dir.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        repo = data["repo"]
        for entry in data["labels"]:
            label = Label(entry["discussion"], entry["facts"], entry["checked_by"], entry.get("in_docs", True))
            row = db.execute("SELECT * FROM question WHERE repo = ? AND number = ?", (repo, label.number)).fetchone()
            if row is None:
                raise LabelError(f"{path.name}: discussion {label.number} has no fetched accepted answer; "
                                 f"run `hindcast fetch {repo} --since <date>` first")
            for fact in label.facts:
                if not has_fact(row["answer_body"], fact):
                    raise LabelError(f"{path.name}: discussion {label.number}: no phrase of {fact} "
                                     f"appears in its accepted answer")
            pairs.append((Question(repo, row["number"], row["title"], row["body"],
                                   parse_time(row["asked_at"]), row["url"]), label))
    if not pairs:
        raise LabelError(f"no labels found in {labels_dir}/*.yaml")
    return pairs
