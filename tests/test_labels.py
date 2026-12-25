import pytest

from pathlib import Path

import yaml

from hindcast.chart import station
from hindcast.labels import (Label, LabelError, Verdict, answer_key, draw, future_releases, load_answers,
                             load_labelled, load_verdicts, slug)
from hindcast.model import Question, parse_time
from hindcast.sheet import blind_sheet, save_answers


def test_only_releases_newer_than_the_question_count_as_from_the_future():
    named = lambda text, then="0.135.1": future_releases(text, "FastAPI", then)
    assert named("Upgrade from FastAPI 0.128.0 to FastAPI 0.140.2 (Starlette 0.147.2).") == ["0.140.2"]
    assert named("FastAPI v0.150, fastapi>=0.160.0, FastAPI 0.135.1") == ["0.150", "0.160.0"]
    assert named("Upgrade to 0.140.2") == [] and named("FastAPI 0.140.2", None) == []
    alchemy = "SQLAlchemy 2.1.0 or sqlalchemy==2.0.50 with pydantic 2.12.3, Flask-SQLAlchemy 3.1.1"
    assert future_releases(alchemy, "SQLAlchemy", "2.0.49") == ["2.1.0", "2.0.50"]
    assert future_releases("SQLAlchemy 2.1.0b2 and SQLAlchemy 2.1", "SQLAlchemy", "2.1.0b1") == []
    assert named("fastapi[standard]>=0.140.0") == ["0.140.0"]
    assert future_releases("sse-starlette 3.0.2", "Starlette", "1.0.0rc1") == []


def test_a_verdict_belongs_to_one_exact_answer():
    question = Question("fastapi/fastapi", 7, "t", "b", parse_time("2026-01-01T00:00:00+00:00"), "u")
    verdicts = {("fastapi-fastapi", answer_key(7, "Use Depends")): Verdict("solved", "Same advice.", "a model")}
    judged = lambda text: station(question, Label(7), {"answer": text, "docs_version": None}, verdicts).state
    assert judged("Use Depends") == "solved"
    assert judged("Use Depends.") == "not judged yet"
    assert ("fastapi-fastapi", answer_key(8, "Use Depends")) not in verdicts
    unscored = station(question, Label(7, "why"), {"answer": "Use Depends", "docs_version": None}, verdicts)
    assert unscored.state == "not scored" and unscored.verdict is None


@pytest.mark.parametrize("entries, complaint", [
    ("- {key: a, verdict: great, reason: r, judge: j}", "not one of"),
    ("- {key: a, verdict: wrong, reason: r, judge: j}\n- {key: a, verdict: solved, reason: r, judge: j}", "twice"),
])
def test_a_bad_verdict_file_is_refused(tmp_path, entries, complaint):
    (tmp_path / "fastapi-fastapi.verdicts.yaml").write_text(entries, encoding="utf-8")
    with pytest.raises(LabelError, match=complaint):
        load_verdicts(tmp_path)


def store_question(db, number):
    db.execute("INSERT INTO question VALUES ('fastapi/fastapi', ?, 't', 'b', '2026-01-01T00:00:00+00:00', 'u', 1, 'Use Depends here', 'a')",
               (number,))


def test_a_label_without_a_fetched_answer_is_refused(db, tmp_path):
    (tmp_path / "fastapi-fastapi.yaml").write_text("repo: fastapi/fastapi\nlabels:\n  - discussion: 7\n", encoding="utf-8")
    with pytest.raises(LabelError, match="no fetched accepted answer"):
        load_labelled(db, tmp_path)


def test_the_blind_sheet_names_no_agent_and_shows_each_scored_answer_once(db, tmp_path, monkeypatch):
    (tmp_path / "labels").mkdir()
    (tmp_path / "labels" / "fastapi-fastapi.yaml").write_text(
        "repo: fastapi/fastapi\nlabels:\n  - discussion: 7\n  - discussion: 8\n    unfindable: later\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    for number in (7, 8):
        store_question(db, number)
        for agent, text in (("baseline", "same words"), ("gemini-x", "same words"), ("gemini-y", f"other {number}")):
            db.execute("INSERT INTO result VALUES ('fastapi/fastapi', ?, ?, ?, 0, '[]', 'c', '0.1.0', 1.5, 999, '[]', 3)",
                       (agent, number, text))
    sheet = blind_sheet(db)
    assert sheet.count("same words") == 1 and "other 7" in sheet and answer_key(7, "other 7") in sheet
    assert "Use Depends here" in sheet and "Question 8" not in sheet and "other 8" not in sheet
    assert not any(clue in sheet for clue in ("gemini", "baseline", "999", "1.5", "0.1.0"))
    (tmp_path / "labels" / "fastapi-fastapi.verdicts.yaml").write_text(
        f"- {{key: '{answer_key(7, 'same words')}', verdict: wrong, reason: r, judge: j}}", encoding="utf-8")
    sheet = blind_sheet(db)
    assert "same words" not in sheet and "other 7" in sheet

    save_answers(db)
    assert load_answers() == {("fastapi-fastapi", "baseline", 7): "same words", ("fastapi-fastapi", "gemini-x", 7): "same words",
                              ("fastapi-fastapi", "gemini-y", 7): "other 7"}
    saved = tmp_path / "labels" / "fastapi-fastapi.answers.jsonl"
    assert "Use Depends here" not in saved.read_text(encoding="utf-8") and '"url": "u"' in saved.read_text(encoding="utf-8")
    saved.write_text(saved.read_text(encoding="utf-8").replace("other 7", "other words"), encoding="utf-8")
    with pytest.raises(LabelError, match="changed after its key"):
        load_answers()


def test_the_published_answers_are_one_per_agent_for_every_scored_question_and_all_judged():
    labels = Path(__file__).parents[1] / "labels"
    files = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in labels.glob("*.yaml") if ".verdicts" not in p.name]
    scored = {(slug(f["repo"]), e["discussion"]) for f in files for e in f["labels"] if not e.get("unfindable")}
    agents = ("baseline", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite")
    answers = load_answers(labels)
    assert set(answers) == {(repo, agent, number) for agent in agents for repo, number in scored}
    assert {(repo, answer_key(number, text)) for (repo, _, number), text in answers.items()} == set(load_verdicts(labels))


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
    labels = tmp_path / "labels" / "fastapi-fastapi.yaml"
    labels.write_text("repo: fastapi/fastapi\nlabels:\n  - discussion: 7\n  - discussion: 8\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    agents = ("baseline", "gemini-x", "gemini-y")
    for number in (7, 8):
        store_question(db, number)
        for agent in agents:
            db.execute("INSERT INTO result VALUES ('fastapi/fastapi', ?, ?, ?, 0, '[]', 'c', '0.1.0', 1, 0, '[]', 0)",
                       (agent, number, f"{agent} {number}"))
    save_answers(db)
    published = load_answers()

    db.execute("DELETE FROM result WHERE agent != 'baseline'")  # a machine that only ran the baseline
    db.execute("UPDATE result SET answer = 'changed' WHERE number = 7")
    assert "4 of them kept" in save_answers(db)
    assert load_answers() == published | {("fastapi-fastapi", "baseline", 7): "changed"}

    labels.write_text("repo: fastapi/fastapi\nlabels:\n  - discussion: 7\n  - discussion: 8\n    unfindable: later\n",
                      encoding="utf-8")
    save_answers(db)
    assert sorted(load_answers()) == [("fastapi-fastapi", agent, 7) for agent in agents]


def test_draw_gives_the_same_list_twice_and_never_a_labelled_or_left_out_question(db, tmp_path):
    for number in range(1, 41):
        store_question(db, number)
    (tmp_path / "fastapi-fastapi.yaml").write_text(
        "repo: fastapi/fastapi\nlabels:\n  - discussion: 7\nleft_out:\n  - {discussion: 8, why: a duplicate}\n",
        encoding="utf-8")
    take = lambda count, seed=3, **window: draw(db, "fastapi/fastapi", count, seed, labels_dir=tmp_path, **window)
    assert take(10) == take(10) and take(10) != take(10, seed=4)
    assert sorted(take(99)) == [n for n in range(1, 41) if n not in (7, 8)]
    assert take(5) == take(99)[:5]
    assert take(5, since=parse_time("2026-01-02T00:00:00+00:00")) == []
    assert [label.number for _, label in load_labelled(db, tmp_path)] == [7]  # left_out is not scored
