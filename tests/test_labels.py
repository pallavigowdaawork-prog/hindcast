import pytest

from pathlib import Path

import yaml

from hindcast.chart import station
from hindcast.labels import (Label, LabelError, Verdict, answer_key, future_releases, load_answers, load_labelled,
                             load_verdicts)
from hindcast.model import Question, parse_time
from hindcast.sheet import blind_sheet, save_answers


def test_only_releases_newer_than_the_question_count_as_from_the_future():
    assert future_releases("Upgrade from 0.128.0 to 0.140.2 (Starlette 0.47.2).", "0.135.1") == ["0.140.2"]
    assert future_releases("Use 0.140.2", None) == []


def test_a_verdict_belongs_to_one_exact_answer():
    question = Question("o/r", 7, "t", "b", parse_time("2026-01-01T00:00:00+00:00"), "u")
    verdicts = {answer_key(7, "Use Depends"): Verdict("solved", "Same advice.", "a model")}
    judged = lambda text: station(question, Label(7), {"answer": text, "docs_version": None}, verdicts).state
    assert judged("Use Depends") == "solved"
    assert judged("Use Depends.") == "not judged yet"
    assert answer_key(8, "Use Depends") not in verdicts
    unscored = station(question, Label(7, "why"), {"answer": "Use Depends", "docs_version": None}, verdicts)
    assert unscored.state == "not scored" and unscored.verdict is None


@pytest.mark.parametrize("entries, complaint", [
    ("- {key: a, verdict: great, reason: r, judge: j}", "not one of"),
    ("- {key: a, verdict: wrong, reason: r, judge: j}\n- {key: a, verdict: solved, reason: r, judge: j}", "twice"),
])
def test_a_bad_verdict_file_is_refused(tmp_path, entries, complaint):
    (tmp_path / "o-r.verdicts.yaml").write_text(entries, encoding="utf-8")
    with pytest.raises(LabelError, match=complaint):
        load_verdicts(tmp_path)


def store_question(db, number):
    db.execute("INSERT INTO question VALUES ('o/r', ?, 't', 'b', '2026-01-01T00:00:00+00:00', 'u', 1, 'Use Depends here', 'a')",
               (number,))


def test_a_label_without_a_fetched_answer_is_refused(db, tmp_path):
    (tmp_path / "o-r.yaml").write_text("repo: o/r\nlabels:\n  - discussion: 7\n", encoding="utf-8")
    with pytest.raises(LabelError, match="no fetched accepted answer"):
        load_labelled(db, tmp_path)


def test_the_blind_sheet_names_no_agent_and_shows_each_scored_answer_once(db, tmp_path, monkeypatch):
    (tmp_path / "labels").mkdir()
    (tmp_path / "labels" / "o-r.yaml").write_text(
        "repo: o/r\nlabels:\n  - discussion: 7\n  - discussion: 8\n    unfindable: later\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    for number in (7, 8):
        store_question(db, number)
        for agent, text in (("baseline", "same words"), ("gemini-x", "same words"), ("gemini-y", f"other {number}")):
            db.execute("INSERT INTO result VALUES ('o/r', ?, ?, ?, 0, '[]', 'c', '0.1.0', 1.5, 999, '[]', 3)",
                       (agent, number, text))
    sheet = blind_sheet(db)
    assert sheet.count("same words") == 1 and "other 7" in sheet and answer_key(7, "other 7") in sheet
    assert "Use Depends here" in sheet and "Question 8" not in sheet and "other 8" not in sheet
    assert not any(clue in sheet for clue in ("gemini", "baseline", "999", "1.5", "0.1.0"))
    (tmp_path / "labels" / "o-r.verdicts.yaml").write_text(
        f"- {{key: '{answer_key(7, 'same words')}', verdict: wrong, reason: r, judge: j}}", encoding="utf-8")
    sheet = blind_sheet(db)
    assert "same words" not in sheet and "other 7" in sheet

    save_answers(db)
    assert load_answers() == {("baseline", 7): "same words", ("gemini-x", 7): "same words", ("gemini-y", 7): "other 7"}
    saved = tmp_path / "labels" / "o-r.answers.jsonl"
    assert "Use Depends here" not in saved.read_text(encoding="utf-8") and '"url": "u"' in saved.read_text(encoding="utf-8")
    saved.write_text(saved.read_text(encoding="utf-8").replace("other 7", "other words"), encoding="utf-8")
    with pytest.raises(LabelError, match="changed after its key"):
        load_answers()


def test_the_published_answers_are_one_per_agent_for_every_scored_question():
    labels = Path(__file__).parents[1] / "labels"
    entries = yaml.safe_load((labels / "fastapi-fastapi.yaml").read_text(encoding="utf-8"))["labels"]
    scored = {e["discussion"] for e in entries if not e.get("unfindable")}
    agents = ("baseline", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite")
    assert set(load_answers(labels)) == {(agent, number) for agent in agents for number in scored}


def test_template_boilerplate_is_removed_from_the_question_but_the_question_stays():
    from hindcast.model import clean_body
    body = ("### First Check\n\n- [X] I added a very descriptive title here.\n- [x] I searched the FastAPI documentation, "
            "with the integrated search.\n- [ ] an unticked item stays\n\n### Commit to Help\n\n"
            "- [X] I commit to help with one of those options\n\n### Description\n\nCORS and websocket Origin.\n")
    cleaned = clean_body(body)
    assert "First Check" not in cleaned and "Commit to Help" not in cleaned and "searched the FastAPI" not in cleaned
    assert "an unticked item stays" in cleaned and "CORS and websocket Origin." in cleaned


def test_saving_answers_never_drops_a_published_one(db, tmp_path, monkeypatch):
    (tmp_path / "labels").mkdir()
    labels = tmp_path / "labels" / "o-r.yaml"
    labels.write_text("repo: o/r\nlabels:\n  - discussion: 7\n  - discussion: 8\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    agents = ("baseline", "gemini-x", "gemini-y")
    for number in (7, 8):
        store_question(db, number)
        for agent in agents:
            db.execute("INSERT INTO result VALUES ('o/r', ?, ?, ?, 0, '[]', 'c', '0.1.0', 1, 0, '[]', 0)",
                       (agent, number, f"{agent} {number}"))
    save_answers(db)
    published = load_answers()

    db.execute("DELETE FROM result WHERE agent != 'baseline'")  # a machine that only ran the baseline
    db.execute("UPDATE result SET answer = 'changed' WHERE number = 7")
    assert "4 of them kept" in save_answers(db)
    assert load_answers() == published | {("baseline", 7): "changed"}

    labels.write_text("repo: o/r\nlabels:\n  - discussion: 7\n  - discussion: 8\n    unfindable: later\n",
                      encoding="utf-8")
    save_answers(db)
    assert sorted(load_answers()) == [(agent, 7) for agent in agents]
