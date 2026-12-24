"""One SQLite file holds everything fetched and everything computed."""
import sqlite3
from pathlib import Path

CACHE_DIR = Path("cache")
DB_PATH = CACHE_DIR / "hindcast.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS http_cache (url TEXT PRIMARY KEY, body TEXT NOT NULL, link TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS question (
    repo TEXT, number INTEGER, title TEXT, body TEXT, asked_at TEXT, url TEXT,
    answer_comment_id INTEGER, answer_body TEXT, answer_url TEXT,
    PRIMARY KEY (repo, number));
CREATE TABLE IF NOT EXISTS tree_file (commit_sha TEXT, path TEXT, blob TEXT, PRIMARY KEY (commit_sha, path));
CREATE INDEX IF NOT EXISTS tree_file_blob ON tree_file (commit_sha, blob);
CREATE TABLE IF NOT EXISTS chunked (blob TEXT PRIMARY KEY);
CREATE VIRTUAL TABLE IF NOT EXISTS chunk USING fts5(blob UNINDEXED, heading, text, title UNINDEXED, raw UNINDEXED, tokenize='porter unicode61');
CREATE TABLE IF NOT EXISTS result (
    repo TEXT, agent TEXT, number INTEGER, answer TEXT, abstained INTEGER, sources TEXT,
    docs_commit TEXT, docs_version TEXT, seconds REAL, tokens INTEGER, searches TEXT, requests INTEGER,
    PRIMARY KEY (repo, agent, number));
CREATE TABLE IF NOT EXISTS ask_count (day TEXT PRIMARY KEY, n INTEGER NOT NULL);
"""


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=60, check_same_thread=False)  # wait out another writer
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db
