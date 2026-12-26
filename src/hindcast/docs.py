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
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .model import Hit
from .store import CACHE_DIR

Sources = list[tuple[str, str]]  # (directory prefix, file suffix) to index


@dataclass(frozen=True)
class Library:
    name: str
    sources: Sources
    version_file: str  # holds __version__


LIBRARIES = {
    "fastapi/fastapi": Library("FastAPI", [("docs/en/docs/", ".md"), ("fastapi/", ".py"), ("docs_src/", ".py")],
                               "fastapi/__init__.py"),
    "fastapi/typer": Library("Typer", [("docs/", ".md"), ("typer/", ".py"), ("docs_src/", ".py")], "typer/__init__.py"),
    "Kludex/starlette": Library("Starlette", [("docs/", ".md"), ("starlette/", ".py")], "starlette/__init__.py"),
    "sqlalchemy/sqlalchemy": Library("SQLAlchemy", [("doc/build/", ".rst"), ("lib/sqlalchemy/", ".py"),
                                                    ("examples/", ".py")], "lib/sqlalchemy/__init__.py"),
}
RST_PIECE_CHARS = 2000  # an agent reads no more of a passage than this
STOPWORDS = set("the and for with that this are you not but can how what when from have has was use using "
                "get does did why which would should could there their into your about any all one".split())
HEADING = re.compile(r"^(#{1,6})\s+(.*?)(\s*\{\s*#[\w-]+\s*\})?\s*$")
DEFINITION = re.compile(r"^( {0,4})(?:async def|def|class) (\w+)")
RULER = re.compile(r"([!-/:-@\[-`{-~])\1*\s*$")  # one punctuation character, repeated


class DocsError(RuntimeError):
    pass


def library(repo: str) -> Library:
    if repo not in LIBRARIES:
        raise DocsError(f"unknown repository {repo!r}; hindcast knows {', '.join(LIBRARIES)}")
    return LIBRARIES[repo]


def clone_dir(repo: str) -> Path:
    return CACHE_DIR / "repos" / (repo.replace("/", "-") + ".git")


def sync_clone(repo: str) -> None:
    """Make the local bare clone current (full history: the rule needs every commit date)."""
    target = clone_dir(repo)
    if target.exists():
        run_git(target, "fetch", "--quiet", "origin", "+refs/heads/*:refs/heads/*",
                "+refs/tags/*:refs/tags/*")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "--bare", "--quiet", f"https://github.com/{repo}.git", str(target))


def run_git(git_dir: Path, *args: str, stdin: bytes | None = None) -> bytes:
    return git("--git-dir", str(git_dir), *args, stdin=stdin)


def git(*args: str, stdin: bytes | None = None) -> bytes:
    done = subprocess.run(["git", *args], input=stdin, capture_output=True)
    if done.returncode:
        raise DocsError(f"git {' '.join(args)} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def words(text: str) -> list[str]:
    """Lower-case words, with snake_case and CamelCase identifiers split into their parts."""
    return re.findall(r"[A-Za-z0-9]{3,}", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text).lower())


def query_terms(text: str, limit: int = 30) -> list[str]:
    return list(dict.fromkeys(w for w in words(text) if w not in STOPWORDS))[:limit]


def split_sections(path: str, text: str) -> list[tuple[str, str]]:
    """(heading, text) per markdown or RST section, or per Python function and class."""
    if path.endswith(".rst"):
        return _split_rst(text)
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


def _split_rst(text: str) -> list[tuple[str, str]]:
    """A title starts a block and is underlined at least as far as it is long; an overline belongs to it."""
    lines, sections, heading, start = text.splitlines(), [], "(intro)", 0
    for i, (title, under) in enumerate(zip(lines, lines[1:])):
        under = under.rstrip()
        if not title.strip() or RULER.match(title) or not RULER.match(under) or len(under) < len(title.rstrip()):
            continue
        over = i > 0 and bool(RULER.match(lines[i - 1])) and lines[i - 1][0] == under[0]
        begin = i - over
        if (title[0].isspace() and not over) or (begin and lines[begin - 1].strip()):  # indented block, or mid-text
            continue
        sections.append((heading, "\n".join(lines[start:begin])))
        heading, start = title.strip(), begin
    sections.append((heading, "\n".join(lines[start:])))
    return [(h, piece) for h, t in sections for piece in _pieces(t) if piece.strip()]


def _pieces(text: str) -> list[str]:
    """Cut at blank lines so that each piece can be read whole; a longer paragraph stays one piece."""
    pieces: list[str] = []
    for block in re.split(r"\n(?=[ \t]*\n)", text):
        if pieces and len(pieces[-1]) + 1 + len(block) <= RST_PIECE_CHARS:
            pieces[-1] += "\n" + block
        else:
            pieces.append(block)
    return pieces


class Docs:
    def __init__(self, db: sqlite3.Connection, git_dir: Path, sources: Sources, version_file: str = ""):
        self.db, self.git_dir, self.sources, self.version_file = db, git_dir, sources, version_file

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

    def version(self, asked_at: datetime) -> str | None:
        """The library's own __version__ at that moment, or else the last release tagged before it."""
        if not self.version_file:
            return None
        try:
            commit = self.commit_at(asked_at)
            source = run_git(self.git_dir, "show", f"{commit}:{self.version_file}").decode()
            if found := re.search(r'__version__ = "([^"]+)"', source):
                return found.group(1)
            return run_git(self.git_dir, "describe", "--tags", "--abbrev=0", commit).decode().strip().removeprefix("v")
        except DocsError:
            return None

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
        texts = self._read({b: p for p, b in files if b not in known})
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

    def _read(self, wanted: dict[str, str]) -> dict[str, tuple[str, str]]:
        """blob -> (path, text), all from one git process. Each answer is "<sha> blob <size>", then that many bytes."""
        out = run_git(self.git_dir, "cat-file", "--batch", stdin="".join(f"{blob}\n" for blob in wanted).encode())
        texts, at = {}, 0
        for blob, path in wanted.items():
            end = out.index(b"\n", at)
            header = out[at:end].split()
            if len(header) != 3:
                raise DocsError(f"git could not read {path} ({blob}) in {self.git_dir}")
            at, size = end + 1, int(header[2])
            texts[blob] = (path, out[at:at + size].decode("utf-8", errors="replace"))
            at += size + 1
        return texts

    def _chunked(self) -> set[str]:
        return {r[0] for r in self.db.execute("SELECT blob FROM chunked")}


def _parse_tree(listing: bytes):
    for entry in listing.decode().split("\0"):
        if entry:
            info, path = entry.split("\t", 1)
            yield info.split()[2], path


def docs_for(db: sqlite3.Connection, repo: str) -> Docs:
    known = library(repo)
    return Docs(db, clone_dir(repo), known.sources, known.version_file)
