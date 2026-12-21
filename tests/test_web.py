import json

from fastapi.testclient import TestClient

from hindcast import web
from hindcast.chart import compare, sign_test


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


def test_the_ask_box_takes_json_only():
    assert TestClient(web.app).post("/ask", data={"question": "why?"}).status_code == 422
