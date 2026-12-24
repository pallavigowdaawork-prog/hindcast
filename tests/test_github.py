import httpx
import pytest

from conftest import at
from hindcast.github import GitHub, GitHubError, RateLimited, fetch_questions


def discussion(number, second, answered=True):
    return {"number": number, "title": f"q{number}", "body": "body", "created_at": at(second).isoformat(),
            "html_url": f"https://github.com/o/r/discussions/{number}",
            "answer_html_url": f"https://github.com/o/r/discussions/{number}#discussioncomment-{number * 10}" if answered else None}


class FakeGitHub:
    """Two pages, oldest first, like the real API. Counts requests; can run out of quota."""

    def __init__(self, quota=100):
        self.quota, self.calls = quota, []
        self.pages = {1: [discussion(1, 0), discussion(2, 10)], 2: [discussion(3, 100), discussion(4, 110, answered=False),
                                                                      discussion(5, 120)]}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if len(self.calls) >= self.quota:
            return httpx.Response(403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1800000000"},
                                  json={"message": "API rate limit exceeded"})
        self.calls.append(str(request.url))
        parts = request.url.path.split("/")
        if parts[-1] == "discussions":
            page = int(request.url.params["page"])
            return httpx.Response(200, json=self.pages[page], headers={"link": '<https://x?page=2>; rel="last"'})
        number = int(parts[-2])
        return httpx.Response(200, json=[{"id": number * 10, "body": f"accepted answer {number}"}])


def make(db, fake):
    return GitHub(db, httpx.Client(transport=httpx.MockTransport(fake)), pause=0)


def test_walks_back_from_the_last_page_and_stores_only_answered_questions_in_the_window(db):
    fake = FakeGitHub()
    assert fetch_questions(make(db, fake), "o/r", at(50)) == 2
    rows = db.execute("SELECT number, answer_body FROM question ORDER BY number").fetchall()
    assert [(r["number"], r["answer_body"]) for r in rows] == [(3, "accepted answer 3"), (5, "accepted answer 5")]
    assert not any(c.endswith("/discussions?per_page=100&page=1") for c in fake.calls[1:])  # stopped before older pages


def test_a_rate_limit_stops_with_a_clear_message_and_a_rerun_resumes_from_the_cache(db):
    fake = FakeGitHub(quota=3)  # page 1 (for the Link header), page 2, one comment page, then the wall
    with pytest.raises(RateLimited, match="resets at .* UTC.*saved"):
        fetch_questions(make(db, fake), "o/r", at(50))
    assert db.execute("SELECT COUNT(*) FROM http_cache").fetchone()[0] == 3
    fake.quota = 100
    before = len(fake.calls)
    assert fetch_questions(make(db, fake), "o/r", at(50)) == 2
    again = fake.calls[before:]  # both lists, and only the comment page that was never fetched
    assert ["/comments" in c for c in again] == [False, False, True]


def test_accepted_answer_that_is_not_among_the_comments_is_an_error(db):
    fake = FakeGitHub()
    fake.pages[2] = [discussion(3, 100)]
    fake.pages[2][0]["answer_html_url"] = "https://github.com/o/r/discussions/3#discussioncomment-999"
    with pytest.raises(GitHubError, match="accepted answer comment 999 was not among"):
        fetch_questions(make(db, fake), "o/r", at(50))


def test_other_http_errors_name_the_status(db):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404, json={"message": "Not Found"})))
    with pytest.raises(GitHubError, match="404"):
        fetch_questions(GitHub(db, client, pause=0), "o/r", at(0))


def test_until_leaves_out_newer_questions_and_their_comment_requests(db):
    fake = FakeGitHub()
    assert fetch_questions(make(db, fake), "o/r", at(50), until=at(105)) == 1  # only discussion 3 (second 100)
    assert [r["number"] for r in db.execute("SELECT number FROM question")] == [3]
    assert not any("/discussions/5/" in c for c in fake.calls)


def test_a_later_fetch_finds_new_and_newly_answered_discussions(db):
    fake = FakeGitHub()
    assert fetch_questions(make(db, fake), "o/r", at(50)) == 2
    fake.pages[2][1] = discussion(4, 110)  # answered since
    fake.pages[2].append(discussion(6, 130))  # new since
    before = len(fake.calls)
    assert fetch_questions(make(db, fake), "o/r", at(50)) == 4
    assert [r["number"] for r in db.execute("SELECT number FROM question ORDER BY number")] == [3, 4, 5, 6]
    assert sum("/comments" in c for c in fake.calls[before:]) == 2  # comments already fetched stay cached
