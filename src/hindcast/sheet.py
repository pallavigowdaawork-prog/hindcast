"""The blind sheet the judge reads (questions, accepted answers, and answers under their key only), and the
file that saves the judged answers in the repository."""
import json
import sqlite3

from .agents import QUESTION_CHARS
from .labels import LABELS_DIR, answer_key, load_labelled, load_verdicts, read_answers, slug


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
        answers = {key: text for key, text in answers.items() if (slug(question.repo), key) not in judged}
        if not answers:
            continue
        parts += [f"## Question {number} in {question.repo}, asked {question.asked_at:%d %b %Y}", "### The question",
                  _fenced(question.text[:QUESTION_CHARS]), "### Accepted answer", _fenced(accepted)]
        for key in sorted(answers):
            parts += [f"### Answer {key}", _fenced(answers[key])]
    return "\n\n".join(parts) + "\n"


def save_answers(db: sqlite3.Connection) -> str:
    """Write every scored answer beside the verdicts: our agents' words, no question or accepted answer.

    What the file already holds stays: only a run made here replaces a line, so an agent not run
    on this machine keeps its published answers. A question no longer scored drops out."""
    repos: dict[str, list] = {}
    for question, label in load_labelled(db):
        repos.setdefault(question.repo, []).extend([] if label.unfindable else [question])
    saved = kept = 0
    for repo, questions in repos.items():
        path = LABELS_DIR / f"{slug(repo)}.answers.jsonl"
        urls = {q.number: q.url for q in questions}
        entries = {(e["number"], e["agent"]): e for e in (read_answers(path) if path.exists() else [])
                   if e["number"] in urls}
        published = set(entries)
        for number, url in urls.items():
            for row in db.execute("SELECT agent, answer FROM result WHERE repo = ? AND number = ?", (repo, number)):
                entries[number, row["agent"]] = {"number": number, "url": url, "agent": row["agent"],
                                                 "key": answer_key(number, row["answer"]), "answer": row["answer"]}
                published.discard((number, row["agent"]))
        lines = [json.dumps(entries[at], ensure_ascii=False) + "\n" for at in sorted(entries)]
        path.write_text("".join(lines), encoding="utf-8", newline="\n")
        saved, kept = saved + len(lines), kept + len(published)
    return f"{saved} scored answers saved in {LABELS_DIR}/, {kept} of them kept from the file (not run here)"


def _fenced(text: str) -> str:
    return f"~~~~~~\n{text}\n~~~~~~"
