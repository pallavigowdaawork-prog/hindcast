import os
import subprocess
from datetime import datetime, timezone

import pytest

from hindcast.docs import Docs
from hindcast.store import connect


@pytest.fixture
def db(tmp_path):
    return connect(tmp_path / "test.db")


def at(second: int) -> datetime:
    return datetime.fromtimestamp(1_700_000_000 + second, timezone.utc)


class Repo:
    """A throwaway git repo whose commits carry the dates the test chooses."""

    def __init__(self, path):
        self.path = path
        path.mkdir()
        self.git("init", "-q", "-b", "main")

    def git(self, *args, second=None, authored=None):
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        if second is not None:
            stamp = f"{1_700_000_000 + second} +0000"
            written = stamp if authored is None else f"{1_700_000_000 + authored} +0000"
            env.update(GIT_AUTHOR_DATE=written, GIT_COMMITTER_DATE=stamp)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.path, env=env,
                       check=True, capture_output=True)

    def commit(self, second, write=None, delete=(), authored=None):
        for name, text in (write or {}).items():
            (self.path / name).parent.mkdir(parents=True, exist_ok=True)
            (self.path / name).write_text(text, encoding="utf-8")
        for name in delete:
            (self.path / name).unlink()
        self.git("add", "-A", second=second)
        self.git("commit", "-q", "-m", f"at {second}", "--allow-empty", second=second, authored=authored)


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "work")


def docs_of(db, repo) -> Docs:
    return Docs(db, repo.path / ".git", [("docs/", ".md"), ("src/", ".py")])
