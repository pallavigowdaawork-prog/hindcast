import json

from fastapi.testclient import TestClient

from conftest import docs_of
from hindcast import web
from hindcast.chart import bands, compare, looked_up, sign_test, station
from hindcast.labels import Label, Verdict, answer_key
from hindcast.model import Question, parse_time
from hindcast.store import connect


def test_a_small_difference_is_not_called_a_difference():
    assert sign_test(5, 2) > 0.05 and sign_test(9, 0) < 0.05 and sign_test(0, 0) == 1.0
    assert compare({"stations": []}, {"stations": []}) is None


def test_the_page_says_what_to_do_when_nothing_is_fetched(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # an empty folder: no cache, no labels
    page = TestClient(web.app).get("/")
    assert page.status_code == 200 and "hindcast fetch fastapi/fastapi" in page.text


def test_the_ask_box_stops_at_the_daily_cap_without_calling_the_model(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(web, "DAILY_ASK_CAP", 0)
    reply = TestClient(web.app).post("/ask", json={"question": "why?"})
    assert [json.loads(line)["event"] for line in reply.text.splitlines()] == ["limit"]


def test_the_typefaces_are_served_from_here():
    client = TestClient(web.app)
    for name in ("overpass-latin-400-normal", "overpass-latin-700-normal", "overpass-mono-latin-400-normal"):
        assert client.get(f"/fonts/{name}.woff2").content[:4] == b"wOF2"


def test_the_ask_box_takes_json_only():
    assert TestClient(web.app).post("/ask", data={"question": "why?"}).status_code == 422


def test_an_answer_saved_in_the_repository_shows_where_nothing_was_run(db):
    db.execute("INSERT INTO question VALUES ('o/r', 7, 't', 'b', '2026-01-01T00:00:00+00:00', 'u', 1, 'real', 'a')")
    pairs = [(Question("o/r", 7, "t", "b", parse_time("2026-01-01T00:00:00+00:00"), "u"), Label(7))]
    verdicts = {answer_key(7, "Use Depends"): Verdict("solved", "Same advice.", "a model")}
    shown = bands(db, pairs, verdicts, {("baseline", 7): "Use Depends"})[2]["stations"][0]
    assert shown.state == "solved" and looked_up(shown.result) is None


def test_a_short_question_without_a_key_says_so_and_links_the_closest_page(tmp_path, repo, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    repo.commit(10, {"docs/cors.md": "# CORS\nHow to enable CORS with a middleware.", "docs/other.md": "# Other\ntext"})
    monkeypatch.setattr(web, "docs_for", lambda database, name: docs_of(database, repo))
    reply = TestClient(web.app).post("/ask", json={"question": "How do I enable CORS?"})
    last = json.loads(reply.text.splitlines()[-1])
    assert last["text"] == "I don't know" and last["closest"]["source"] == "docs/cors.md > CORS"
    assert last["closest"]["url"].startswith("https://github.com/fastapi/fastapi/blob/")
    assert last["closest"]["url"].endswith("/docs/cors.md")


def test_an_answer_is_shown_as_text_never_as_html(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "labels").mkdir()
    (tmp_path / "labels" / "o-r.yaml").write_text("repo: o/r\nlabels:\n  - discussion: 7\n", encoding="utf-8")
    db = connect()
    db.execute("INSERT INTO question VALUES ('o/r', 7, 't', 'b', '2026-01-01T00:00:00+00:00', 'u', 1, 'real', 'a')")
    db.execute("INSERT INTO result VALUES ('o/r', 'baseline', 7, '<img src=x onerror=alert(1)>', 0, '[]', 'c', "
               "'0.1.0', 1, 0, '[]', 0)")
    db.commit()
    page = TestClient(web.app).get("/?q=7&agent=baseline").text
    assert "<img" not in page and "&lt;img src=x" in page
    assert "not run</li>" in page  # the two model bands have the mark, so the key names it


def station_of(number, second, verdict, label=None):
    question = Question("o/r", number, "t", "b", parse_time(second), "u")
    return station(question, label or Label(number), {"answer": str(verdict), "docs_version": None},
                   {answer_key(number, str(verdict)): Verdict(verdict, "r", "j")})


def test_part_answers_count_and_each_side_is_credited_with_its_own_wins():
    first = [station_of(n, "2026-01-01T00:00:00+00:00", v) for n, v in enumerate(["partial", "solved", "wrong"])]
    second = [station_of(n, "2026-01-01T00:00:00+00:00", v) for n, v in enumerate(["wrong", "partial", "solved"])]
    result = compare({"name": "A", "stations": first}, {"name": "B", "stations": second})
    assert (result["ahead"], result["behind"]) == (2, 1)


def test_the_bands_are_split_at_the_release_date(db):
    pairs = [(Question("o/r", n, "t", "b", parse_time(when), "u"), Label(n))
             for n, when in ((1, "2026-02-01T00:00:00+00:00"), (2, "2026-11-01T00:00:00+00:00"))]
    before, after = bands(db, pairs, {})[0]["sides"]
    assert [s.question.number for s in before["stations"]] == [1]
    assert [s.question.number for s in after["stations"]] == [2]


def test_an_unscored_question_is_marked_so_whether_or_not_it_was_run():
    question = Question("o/r", 7, "t", "b", parse_time("2026-01-01T00:00:00+00:00"), "u")
    assert station(question, Label(7, "why"), None, {}).state == "not scored"
