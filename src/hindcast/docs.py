"""Documentation as it stood at a given moment.

THE RULE: for a question asked at T, search sees only the commits of the default
branch's first-parent history that, together with every commit before them on that
line, are strictly older than T. `Docs.commit_at` is the only place that decides
this, and `Docs.search` is the only way to read documentation or source code; both
are keyed by that commit. The ranking too: each commit is searched in an index of
its own, because BM25 counts words over the whole table it ranks.

The rule goes by committer dates, which say when a commit was made, not when it
reached the branch. So work dated before T but pushed to the default branch after
T (a later fast-forward or merge, or a slow clock) is visible. And a clock set
ahead hides documentation that was there.
"""
import re
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path

from .model import Hit
from .store import CACHE_DIR

Sources = list[tuple[str, str]]  # (directory prefix, file suffix) to index
SOURCES: dict[str, Sources] = {"fastapi/fastapi": [("docs/en/docs/", ".md"), ("fastapi/", ".py"), ("docs_src/", ".py")]}
DEFAULT_SOURCES: Sources = [("docs/", ".md")]
STOPWORDS = set("the and for with that this are you not but can how what when from have has was use using "
                "get does did why which would should could there their into your about any all one".split())
HEADING = re.compile(r"^(#{1,6})\s+(.*?)(\s*\{\s*#[\w-]+\s*\})?\s*$")
DEFINITION = re.compile(r"^( {0,4})(?:async def|def|class) (\w+)")


class DocsError(RuntimeError):
    pass


def clone_dir(repo: str) -> Path:
    return CACHE_DIR / "repos" / (repo.replace("/", "-") + ".git")


def sync_clone(repo: str) -> None:
    """Make the local bare clone current (full history: the rule needs every commit date)."""
    target = clone_dir(repo)
    if target.exists():
        run_git(target, "fetch", "--quiet", "origin", "+refs/heads/*:refs/heads/*")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "--bare", "--quiet", f"https://github.com/{repo}.git", str(target))


def run_git(git_dir: Path, *args: str) -> bytes:
    return git("--git-dir", str(git_dir), *args)


def git(*args: str) -> bytes:
    done = subprocess.run(["git", *args], capture_output=True)
    if done.returncode:
        raise DocsError(f"git {' '.join(args)} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def words(text: str) -> list[str]:
    """Lower-case words, with snake_case and CamelCase identifiers split into their parts."""
    return re.findall(r"[A-Za-z0-9]{3,}", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text).lower())


def query_terms(text: str, limit: int = 30) -> list[str]:
    return list(dict.fromkeys(w for w in words(text) if w not in STOPWORDS))[:limit]


def split_sections(path: str, text: str) -> list[tuple[str, str]]:
    """(heading, text) per markdown section or per Python function and class."""
    sections, heading, lines, fenced = [], "(intro)", [], False
    for line in text.splitlines():
        if path.endswith(".py"):
            match = DEFINITION.match(line)
        else:
            fenced ^= line.lstrip().startswith("```")  # '#' lines inside code fences are not headings
            match = None if fenced else HEADING.match(line)
        if match:
            sections.append((heading, "\n".join(lines)))
            heading, lines = match.group(2), []
        lines.append(line)
    sections.append((heading, "\n".join(lines)))
    return [(h, t) for h, t in sections if t.strip()]


class Docs:
    def __init__(self, db: sqlite3.Connection, git_dir: Path, sources: Sources):
        self.db, self.git_dir, self.sources = db, git_dir, sources

    def commit_at(self, asked_at: datetime) -> str:
        if asked_at.tzinfo is None:
            raise ValueError("asked_at must carry a timezone")
        log = run_git(self.git_dir, "log", "--first-parent", "--reverse", "--format=%H %ct", "HEAD")
        newest_ok = None
        for line in log.decode().splitlines():
            sha, committed = line.split()
            if int(committed) >= asked_at.timestamp():
                break  # this commit, and anything after it on the line, may postdate the question
            newest_ok = sha
        if newest_ok is None:
            raise DocsError(f"no commit older than {asked_at.isoformat()} in {self.git_dir}")
        return newest_ok

    def version(self, asked_at: datetime, package: str) -> str | None:
        """The library's own __version__ at that moment."""
        try:
            source = run_git(self.git_dir, "show", f"{self.commit_at(asked_at)}:{package}/__init__.py").decode()
        except DocsError:
            return None
        found = re.search(r'__version__ = "([^"]+)"', source)
        return found.group(1) if found else None

    def search(self, query: str, asked_at: datetime, limit: int = 8) -> list[Hit]:
        commit = self.commit_at(asked_at)
        table = self._snapshot(commit)
        terms = query_terms(query)
        if not terms:
            return []
        match = " OR ".join(f'"{t}"' for t in terms)
        rows = self.db.execute(
            f"SELECT path, title, raw, bm25({table}) AS score FROM temp.{table} WHERE {table} MATCH ? "
            "ORDER BY score, rowid LIMIT ?", (match, limit)).fetchall()
        return [Hit(r["path"], r["title"], r["raw"], r["score"]) for r in rows]

    def _snapshot(self, commit: str) -> str:
        """A temporary full-text index of this commit alone, filled in path order so that ties
        rank the same way whatever else the database holds."""
        table = f"snapshot_{commit}"
        if self.db.execute("SELECT 1 FROM temp.sqlite_master WHERE name = ?", (table,)).fetchone():
            return table
        self._index(commit)
        self.db.execute(f"CREATE VIRTUAL TABLE temp.{table} USING fts5("
                        "path UNINDEXED, heading, text, title UNINDEXED, raw UNINDEXED, tokenize='porter unicode61')")
        self.db.execute(  # CROSS JOIN: read the stored chunks once and look each one up in the tree
            f"INSERT INTO temp.{table} SELECT s.path, c.heading, c.text, c.title, c.raw "
            "FROM chunk c CROSS JOIN tree_file s ON s.blob = c.blob WHERE s.commit_sha = ? "
            "ORDER BY s.path, c.rowid", (commit,))
        self.db.commit()
        return table

    def _index(self, commit: str) -> None:
        if self.db.execute("SELECT 1 FROM tree_file WHERE commit_sha = ? LIMIT 1", (commit,)).fetchone():
            return
        listing = run_git(self.git_dir, "ls-tree", "-r", "-z", commit, "--", *(prefix for prefix, _ in self.sources))
        files = [(path, blob) for blob, path in _parse_tree(listing)
                 if any(path.startswith(prefix) and path.endswith(suffix) for prefix, suffix in self.sources)]
        if not files:
            raise DocsError(f"nothing under {[p for p, _ in self.sources]} at commit {commit[:10]} in {self.git_dir}")
        # read everything from git before writing, so the database is locked for the writing only
        known = self._chunked()
        texts = {blob: (path, run_git(self.git_dir, "cat-file", "blob", blob).decode("utf-8", errors="replace"))
                 for blob, path in {b: p for p, b in files if b not in known}.items()}
        self.db.execute("BEGIN IMMEDIATE")  # one writer at a time; another may have indexed some of this meanwhile
        known = self._chunked()
        for blob, (path, text) in texts.items():
            if blob in known:
                continue
            self.db.executemany("INSERT INTO chunk (blob, heading, text, title, raw) VALUES (?, ?, ?, ?, ?)",
                                [(blob, " ".join(words(h)), " ".join(words(t)), h, t) for h, t in split_sections(path, text)])
            self.db.execute("INSERT INTO chunked VALUES (?)", (blob,))
        self.db.executemany("INSERT OR IGNORE INTO tree_file VALUES (?, ?, ?)", [(commit, p, b) for p, b in files])
        self.db.commit()

    def _chunked(self) -> set[str]:
        return {r[0] for r in self.db.execute("SELECT blob FROM chunked")}


def _parse_tree(listing: bytes):
    for entry in listing.decode().split("\0"):
        if entry:
            info, path = entry.split("\t", 1)
            yield info.split()[2], path


def docs_for(db: sqlite3.Connection, repo: str) -> Docs:
    return Docs(db, clone_dir(repo), SOURCES.get(repo, DEFAULT_SOURCES))
