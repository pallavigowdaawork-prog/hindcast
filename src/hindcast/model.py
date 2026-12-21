import re
from dataclasses import dataclass, field
from datetime import datetime

# FastAPI's discussion template: ticked checkboxes and two boilerplate headings that say nothing about the question
TEMPLATE = re.compile(r"^(- \[[xX]\] .*|#{1,6} (First Check|Commit to Help)\s*)$\n?", re.MULTILINE)


def clean_body(body: str) -> str:
    return TEMPLATE.sub("", body).strip()


@dataclass(frozen=True)
class Question:
    repo: str
    number: int
    title: str
    body: str
    asked_at: datetime
    url: str

    @property
    def text(self) -> str:
        return f"{self.title}\n\n{clean_body(self.body)}"


@dataclass(frozen=True)
class Hit:
    path: str
    heading: str
    text: str
    score: float  # bm25, lower is better

    @property
    def source(self) -> str:
        return f"{self.path} > {self.heading}"


@dataclass(frozen=True)
class Answer:
    text: str
    sources: list[str] = field(default_factory=list)
    abstained: bool = False
    tokens: int = 0
    searches: list[dict] = field(default_factory=list)  # {"query": ..., "found": [sources]}, in order
    requests: int = 0  # calls made to the model, retries included


def parse_time(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp)
