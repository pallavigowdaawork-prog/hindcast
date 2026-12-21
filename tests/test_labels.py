import pytest

from hindcast.labels import PARTIAL, SOLVED, WRONG, DONT_KNOW, Label, LabelError, grade, load_labelled, future_releases, has_fact
from hindcast.model import Answer

LABEL = Label(1, [["use Depends"], ["status_code=201", "201 Created"]], "draft")


def test_grading():
    assert grade(Answer("Use `Depends` and return 201 Created"), LABEL) == SOLVED
    assert grade(Answer("use  depends"), LABEL) == PARTIAL
    assert grade(Answer("something else"), LABEL) == WRONG
    assert grade(Answer("I don't know", abstained=True), LABEL) == DONT_KNOW


def test_a_fact_matches_whole_words_only():
    assert not has_fact("Fix the typing of the mapping.", ["pin"])
    assert has_fact("Pin `starlette`.", ["pin"]) and has_fact("v1.46.1 is released", ["1.46.1"])
    assert not has_fact("Use 11.46.1", ["1.46.1"])


def test_only_releases_newer_than_the_question_count_as_from_the_future():
    assert future_releases("Upgrade from 0.128.0 to 0.140.2 (Starlette 0.47.2).", "0.135.1") == ["0.140.2"]
    assert future_releases("Use 0.140.2", None) == []


def test_abstaining_is_judged_before_facts():
    assert grade(Answer("use Depends 201 Created", abstained=True), LABEL) == DONT_KNOW


def write_labels(tmp_path, facts):
    (tmp_path / "o-r.yaml").write_text(
        f"repo: o/r\nlabels:\n  - discussion: 7\n    checked_by: draft\n    facts: {facts}\n", encoding="utf-8")


def store_question(db):
    db.execute("INSERT INTO question VALUES ('o/r', 7, 't', 'b', '2026-01-01T00:00:00+00:00', 'u', 1, 'Use Depends here', 'a')")


def test_label_must_come_from_the_fetched_accepted_answer(db, tmp_path):
    store_question(db)
    write_labels(tmp_path, '[["use depends"]]')
    assert load_labelled(db, tmp_path)[0][1].number == 7
    write_labels(tmp_path, '[["use depends"], ["an invented fact"]]')
    with pytest.raises(LabelError, match="invented fact"):
        load_labelled(db, tmp_path)


def test_label_without_a_fetched_answer_is_refused(db, tmp_path):
    write_labels(tmp_path, '[["x"]]')
    with pytest.raises(LabelError, match="no fetched accepted answer"):
        load_labelled(db, tmp_path)


def test_template_boilerplate_is_removed_from_the_question_but_the_question_stays():
    from hindcast.model import clean_body
    body = ("### First Check\n\n- [X] I added a very descriptive title here.\n- [x] I searched the FastAPI documentation, "
            "with the integrated search.\n- [ ] an unticked item stays\n\n### Commit to Help\n\n"
            "- [X] I commit to help with one of those options\n\n### Description\n\nCORS and websocket Origin.\n")
    cleaned = clean_body(body)
    assert "First Check" not in cleaned and "Commit to Help" not in cleaned and "searched the FastAPI" not in cleaned
    assert "an unticked item stays" in cleaned and "CORS and websocket Origin." in cleaned
