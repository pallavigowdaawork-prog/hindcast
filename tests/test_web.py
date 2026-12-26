import json
import re

import pytest
from fastapi.testclient import TestClient

from conftest import docs_of
from hindcast import web
from hindcast.chart import AGENTS, bands, compare, looked_up, sign_test, station
from hindcast.export import export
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
    db.execute("INSERT INTO question VALUES ('fastapi/fastapi', 7, 't', 'b', '2026-01-01T00:00:00+00:00', 'u', 1, 'real', 'a')")
    pairs = [(Question("fastapi/fastapi", 7, "t", "b", parse_time("2026-01-01T00:00:00+00:00"), "u"), Label(7))]
    verdicts = {("fastapi-fastapi", answer_key(7, "Use Depends")): Verdict("solved", "Same advice.", "a model")}
    shown = bands(db, pairs, verdicts, {("fastapi-fastapi", "baseline", 7): "Use Depends"})[2]["stations"][0]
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
    (tmp_path / "labels" / "fastapi-fastapi.yaml").write_text("repo: fastapi/fastapi\nlabels:\n  - discussion: 7\n", encoding="utf-8")
    db = connect()
    db.execute("INSERT INTO question VALUES ('fastapi/fastapi', 7, 't', 'b', '2026-01-01T00:00:00+00:00', 'u', 1, 'real', 'a')")
    db.execute("INSERT INTO result VALUES ('fastapi/fastapi', 'baseline', 7, '<img src=x onerror=alert(1)>', 0, '[]', 'c', "
               "'0.1.0', 1, 0, '[]', 0)")
    db.commit()
    page = TestClient(web.app).get("/?q=7&agent=baseline").text
    assert "<img" not in page and "&lt;img src=x" in page
    assert "not run</li>" in page  # the two model bands have the mark, so the key names it


def station_of(number, second, verdict, label=None):
    question = Question("fastapi/fastapi", number, "t", "b", parse_time(second), "u")
    return station(question, label or Label(number), {"answer": str(verdict), "docs_version": None},
                   {("fastapi-fastapi", answer_key(number, str(verdict))): Verdict(verdict, "r", "j")})


def test_part_answers_count_and_each_side_is_credited_with_its_own_wins():
    first = [station_of(n, "2026-01-01T00:00:00+00:00", v) for n, v in enumerate(["partial", "solved", "wrong"])]
    second = [station_of(n, "2026-01-01T00:00:00+00:00", v) for n, v in enumerate(["wrong", "partial", "solved"])]
    result = compare({"name": "A", "stations": first}, {"name": "B", "stations": second})
    assert (result["ahead"], result["behind"]) == (2, 1)


def test_the_bands_are_split_at_the_release_date(db):
    pairs = [(Question("fastapi/fastapi", n, "t", "b", parse_time(when), "u"), Label(n))
             for n, when in ((1, "2026-02-01T00:00:00+00:00"), (2, "2026-11-01T00:00:00+00:00"))]
    before, after = bands(db, pairs, {})[0]["sides"]
    assert [s.question.number for s in before["stations"]] == [1]
    assert [s.question.number for s in after["stations"]] == [2]


def test_an_unscored_question_is_marked_so_whether_or_not_it_was_run():
    question = Question("fastapi/fastapi", 7, "t", "b", parse_time("2026-01-01T00:00:00+00:00"), "u")
    assert station(question, Label(7, "why"), None, {}).state == "not scored"


def write_verdict(folder):
    (folder / "labels" / "fastapi-fastapi.verdicts.yaml").write_text(
        f'- {{key: "{answer_key(7, "Use Depends")}", verdict: solved, reason: Same advice., judge: a model}}\n',
        encoding="utf-8")


def saved_runs(folder, judged=True):
    """A made-up project: question 7 is scored, question 8 is not."""
    (folder / "labels").mkdir()
    (folder / "labels" / "fastapi-fastapi.yaml").write_text(
        "repo: fastapi/fastapi\nlabels:\n  - discussion: 7\n  - discussion: 8\n    unfindable: a later release\n", encoding="utf-8")
    if judged:
        write_verdict(folder)
    db = connect()
    for number in (7, 8):
        db.execute("INSERT INTO question VALUES ('fastapi/fastapi', ?, 'A title', 'SECRETBODY of the asker', "
                   "'2026-01-01T00:00:00+00:00', 'https://example.org/q', 1, 'SECRETANSWER', 'https://example.org/a')",
                   (number,))
        for agent in AGENTS:  # the baseline searches with the question itself, body and all
            query = "A title\n\nSECRETBODY" if agent == "baseline" else "an ordinary query"
            searches = json.dumps([{"query": query, "found": []}])
            db.execute("INSERT INTO result VALUES ('fastapi/fastapi', ?, ?, 'Use Depends', 0, '[]', 'c', '0.1.0', 1, 0, ?, 0)",
                       (agent, number, searches))
    db.commit()


def test_the_export_is_complete_in_itself_and_leaves_out_others_posts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    saved_runs(tmp_path)
    site = tmp_path / "site"
    assert export(site) == 1 + 2 * len(AGENTS)
    (site / "CNAME").write_text("not ours", encoding="utf-8")
    assert export(site) == 1 + 2 * len(AGENTS)  # a second run replaces the first and nothing else
    assert (site / "CNAME").read_text(encoding="utf-8") == "not ours"
    for page in site.glob("*.html"):
        text = page.read_text(encoding="utf-8")
        links = re.findall(r'href="([^"]*)"', text) + re.findall(r"url\((fonts/[^)]*|/[^)]*)\)", text)
        for link in (link for link in links if not link.startswith(("https://", "#"))):
            assert not link.startswith("/") and (site / link.split("#")[0]).is_file(), link
        assert "<script" not in text and "<textarea" not in text and "SECRET" not in text
        assert "judged by an AI model" in text and "Read the accepted answer on GitHub" in text
    chart, question = ((site / name).read_text(encoding="utf-8") for name in ("index.html", "fastapi-7-baseline.html"))
    assert 'id="at-fastapi-7-baseline"' in chart and 'href="index.html#at-fastapi-7-baseline"' in question
    assert 'class="station' not in question and "<table" not in question
    assert 'href="fastapi-8-baseline.html#detail"' in question and "Previous question" not in question
    local = TestClient(web.app).get("/?q=7").text
    assert "SECRETBODY" in local and "<textarea" in local and 'href="?repo=fastapi&amp;q=8&amp;agent=baseline#detail"' in local


def test_the_export_writes_nothing_when_it_should_not(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    saved_runs(tmp_path, judged=False)
    with pytest.raises(ValueError, match="not judged"):
        export(tmp_path / "site")
    assert not (tmp_path / "site").exists()
    write_verdict(tmp_path)
    connect().execute("DELETE FROM result WHERE number = 8").connection.commit()  # unscored, and now not run
    with pytest.raises(ValueError, match="3 answers are not run"):
        export(tmp_path / "site")
    assert not (tmp_path / "site").exists()


def test_the_export_does_not_write_into_somebody_elses_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    saved_runs(tmp_path)
    (tmp_path / "labels" / "index.html").write_text("mine", encoding="utf-8")
    with pytest.raises(ValueError, match="nojekyll"):
        export(tmp_path / "labels")
    assert (tmp_path / "labels" / "index.html").read_text(encoding="utf-8") == "mine"


def test_two_repositories_with_the_same_number_keep_their_own_answers_verdicts_and_pages(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "labels").mkdir()
    db = connect()
    for repo, verdict in (("fastapi/fastapi", "solved"), ("fastapi/typer", "wrong")):
        name = repo.replace("/", "-")
        (tmp_path / "labels" / f"{name}.yaml").write_text(f"repo: {repo}\nlabels:\n  - discussion: 7\n", encoding="utf-8")
        db.execute("INSERT INTO question VALUES (?, 7, ?, 'b', '2026-01-01T00:00:00+00:00', 'u', 1, ?, 'a')",
                   (repo, f"title of {name}", f"real of {name}"))
        entry = {"number": 7, "url": "u", "agent": "baseline", "answer": "I don't know",
                 "key": answer_key(7, "I don't know")}  # the same words to the same number in both
        (tmp_path / "labels" / f"{name}.answers.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
        (tmp_path / "labels" / f"{name}.verdicts.yaml").write_text(
            f'- {{key: "{entry["key"]}", verdict: {verdict}, reason: about {name}, judge: a model}}\n', encoding="utf-8")
    db.commit()
    client = TestClient(web.app)
    for link, name, other in (("?q=7", "fastapi-fastapi", "fastapi-typer"),
                              ("?repo=typer&q=7", "fastapi-typer", "fastapi-fastapi")):
        page = client.get(f"/{link}&agent=baseline").text
        assert f"real of {name}" in page and f"about {name}" in page
        assert f"real of {other}" not in page and f"about {other}" not in page
        assert page.count('aria-current="true"') == 2  # one station and one agent
    for agent in AGENTS[:-1]:  # the export wants every agent run and judged
        for repo in ("fastapi/fastapi", "fastapi/typer"):
            db.execute("INSERT INTO result VALUES (?, ?, 7, 'I don''t know', 1, '[]', 'c', '0.1.0', 1, 0, '[]', 0)",
                       (repo, agent))
    db.commit()
    (tmp_path / "site").mkdir()
    for stale in (".nojekyll", "7-baseline.html"):
        (tmp_path / "site" / stale).touch()
    assert export(tmp_path / "site") == 1 + 2 * len(AGENTS)
    assert not (tmp_path / "site" / "7-baseline.html").exists()
    for short, verdict in (("fastapi", "solved"), ("typer", "wrong")):
        assert f"Its answer: {verdict}" in (tmp_path / "site" / f"{short}-7-baseline.html").read_text(encoding="utf-8")
