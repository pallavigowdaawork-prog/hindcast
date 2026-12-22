"""The blind sheet the judge reads (questions, accepted answers, and answers under their key only), and the
file that saves the judged answers in the repository."""
import json
import sqlite3

from .agents import QUESTION_CHARS
from .labels import LABELS_DIR, answer_key, load_labelled, load_verdicts


def blind_sheet(db: sqlite3.Connection) -> str:
    """Only what has no verdict yet."""
    judged = load_verdicts()
    parts = ["# Blind sheet", "Judge each answer against the accepted answer: solved, partial, wrong or dont_know."]
    for question, label in sorted(load_labelled(db), key=lambda pair: pair[0].asked_at):
        if label.unfindable:
            continue
        number = question.number
        accepted = db.execute("SELECT answer_body FROM question WHERE repo = ? AND number = ?",
                              (question.repo, number)).fetchone()[0]
        answers = {answer_key(number, row["answer"]): row["answer"] for row in
                   db.execute("SELECT answer FROM result WHERE repo = ? AND number = ?", (question.repo, number))}
        answers = {key: text for key, text in answers.items() if key not in judged}
        if not answers:
            continue
        parts += [f"## Question {number}, asked {question.asked_at:%d %b %Y}", "### The question",
                  _fenced(question.text[:QUESTION_CHARS]), "### Accepted answer", _fenced(accepted)]
        for key in sorted(answers):
            parts += [f"### Answer {key}", _fenced(answers[key])]
    return "\n\n".join(parts) + "\n"


def save_answers(db: sqlite3.Connection) -> str:
    """Write every scored answer beside the verdicts: our agents' words, no question or accepted answer."""
    lines: dict[str, list[str]] = {}
    for question, label in sorted(load_labelled(db), key=lambda pair: (pair[0].repo, pair[0].number)):
        rows = db.execute("SELECT agent, answer FROM result WHERE repo = ? AND number = ? ORDER BY agent",
                          (question.repo, question.number))
        for row in [] if label.unfindable else rows:
            entry = {"number": question.number, "url": question.url, "agent": row["agent"],
                     "key": answer_key(question.number, row["answer"]), "answer": row["answer"]}
            lines.setdefault(question.repo, []).append(json.dumps(entry, ensure_ascii=False) + "\n")
    for repo, entries in lines.items():
        path = LABELS_DIR / f"{repo.replace('/', '-')}.answers.jsonl"
        path.write_text("".join(entries), encoding="utf-8", newline="\n")
    return f"{sum(map(len, lines.values()))} scored answers saved in {LABELS_DIR}/"


def _fenced(text: str) -> str:
    return f"~~~~~~\n{text}\n~~~~~~"
