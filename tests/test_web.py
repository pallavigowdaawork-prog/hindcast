import json

from fastapi.testclient import TestClient

from hindcast import web
from hindcast.chart import bands, compare, looked_up, sign_test
from hindcast.labels import Label, Verdict, answer_key
from hindcast.model import Question, parse_time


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
    station = bands(db, pairs, verdicts, {("baseline", 7): "Use Depends"})[2]["stations"][0]
    assert station.state == "solved" and looked_up(station.result) is None
