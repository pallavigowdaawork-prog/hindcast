"""Fetch answered discussions from the GitHub REST API, cache-first.

Every response is saved to SQLite the moment it arrives, so a run stopped by the
rate limit resumes from the cache and spends no requests on what it already has.
"""
import json
import os
import re
import sqlite3
import time
from datetime import datetime, timezone

import httpx

from .model import parse_time

API = "https://api.github.com"
USER_AGENT = "hindcast/0.1"
LAST_PAGE = re.compile(r'[?&]page=(\d+)>; rel="last"')


class GitHubError(RuntimeError):
    pass


class RateLimited(GitHubError):
    pass


class GitHub:
    def __init__(self, db: sqlite3.Connection, client: httpx.Client | None = None, pause: float = 1.0):
        self.db = db
        self.pause = pause
        headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
        if token := os.environ.get("GITHUB_TOKEN"):
            headers["Authorization"] = f"Bearer {token}"
        self.client = client or httpx.Client(headers=headers, timeout=30)
        self.requests_made = 0

    def get(self, url: str, fresh: bool = False) -> tuple[list | dict, str]:
        """Return (json, Link header). Hits the network for URLs not yet cached, or when `fresh`."""
        row = None if fresh else self.db.execute("SELECT body, link FROM http_cache WHERE url = ?", (url,)).fetchone()
        if row:
            return json.loads(row["body"]), row["link"]
        if self.requests_made:
            time.sleep(self.pause)
        response = self._request(url)
        self.db.execute("INSERT OR REPLACE INTO http_cache VALUES (?, ?, ?)",
                        (url, response.text, response.headers.get("link", "")))
        self.db.commit()
        return response.json(), response.headers.get("link", "")

    def _request(self, url: str) -> httpx.Response:
        try:
            response = self.client.get(url)
        except httpx.HTTPError as error:
            raise GitHubError(f"could not reach GitHub for {url}: {error}") from error
        self.requests_made += 1
        if response.status_code in (403, 429) and response.headers.get("x-ratelimit-remaining") == "0":
            reset = datetime.fromtimestamp(int(response.headers["x-ratelimit-reset"]), timezone.utc)
            raise RateLimited(
                f"GitHub rate limit hit (60 an hour without GITHUB_TOKEN, shared by this machine). "
                f"It resets at {reset:%H:%M} UTC. Run the same command again then; "
                f"everything fetched so far is saved.")
        if response.status_code != 200:
            raise GitHubError(f"GitHub returned {response.status_code} for {url}: {response.text[:200]}")
        return response


def discussions_url(repo: str, page: int) -> str:
    return f"{API}/repos/{repo}/discussions?per_page=100&page={page}"


def comments_url(repo: str, number: int, page: int) -> str:
    return f"{API}/repos/{repo}/discussions/{number}/comments?per_page=100&page={page}"


def fetch_questions(gh: GitHub, repo: str, since: datetime, until: datetime | None = None) -> int:
    """Store every answered discussion created in [since, until), with its accepted answer."""
    # the lists are asked for again every time (they gain discussions and accepted answers); comments stay cached
    _, link = gh.get(discussions_url(repo, 1), fresh=True)
    last = int(match.group(1)) if (match := LAST_PAGE.search(link)) else 1
    stored = 0
    for page in range(last, 0, -1):  # the API ignores sort, so walk backwards from the newest page
        discussions, _ = gh.get(discussions_url(repo, page), fresh=page > 1)
        recent = [d for d in discussions if parse_time(d["created_at"]) >= since]
        for discussion in recent:
            if discussion["answer_html_url"] and (until is None or parse_time(discussion["created_at"]) < until):
                save_question(gh, repo, discussion)
                stored += 1
        if len(recent) < len(discussions):
            break
    return stored


def save_question(gh: GitHub, repo: str, discussion: dict) -> None:
    number = discussion["number"]
    comment_id = int(discussion["answer_html_url"].rsplit("discussioncomment-", 1)[1])
    answer = find_comment(gh, repo, number, comment_id)
    gh.db.execute(
        "INSERT OR REPLACE INTO question VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (repo, number, discussion["title"], discussion["body"] or "", discussion["created_at"],
         discussion["html_url"], comment_id, answer["body"], discussion["answer_html_url"]))
    gh.db.commit()


def find_comment(gh: GitHub, repo: str, number: int, comment_id: int) -> dict:
    page = 1
    while True:
        comments, _ = gh.get(comments_url(repo, number, page))
        for comment in comments:
            if comment["id"] == comment_id:
                return comment
        if len(comments) < 100:
            raise GitHubError(f"{repo} discussion {number}: accepted answer comment {comment_id} "
                              f"was not among its {len(comments) + 100 * (page - 1)} comments")
        page += 1
