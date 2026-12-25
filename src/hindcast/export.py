"""The results page as plain files for a static host: no server, no script, and links instead of others' posts."""
import re
import shutil
from pathlib import Path

from .agents import DEFAULT_GEMINI
from .chart import NAMES
from .docs import LIBRARIES
from .web import load_page, select, short, templates

FONTS = Path(__file__).parent / "fonts"
MARKER = ".nojekyll"  # GitHub Pages wants it, and it marks a folder as one we may write into again
SHORT = "|".join(short(repo) for repo in LIBRARIES)
# the short name is optional so that a re-export also removes the pages of the one-repository version
PAGE = re.compile(rf"(index|(({SHORT})-)?\d+-({'|'.join(map(re.escape, NAMES))}))\.html")


def export(folder: Path) -> int:
    """Write index.html and one page per question and agent; returns the number of pages."""
    db, context = load_page()
    stations = [(band["agent"], s) for band in context["chart"] for s in band["stations"]]
    unfinished = [f"{agent} on {s.question.repo} {s.question.number}" for agent, s in stations
                  if s.result is None or s.state == "not judged yet"]
    if unfinished:
        raise ValueError(f"nothing exported: {len(unfinished)} answers are not run or not judged yet "
                         f"(first: {unfinished[0]}). See CONTRIBUTING.md, Adding a verdict.")
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir()) and not (folder / MARKER).exists()):
        raise ValueError(f"nothing exported: {folder} is not an empty folder or an earlier export (no {MARKER})")

    name = lambda question, agent: f"{short(question.repo)}-{question.number}-{agent}.html"
    context |= {"hosted": True, "link": lambda question, agent: f"{name(question, agent)}#detail"}
    template = templates.get_template("page.html")
    pages = {"index.html": template.render(select(db, context, *context["opening"], DEFAULT_GEMINI) | {"index": True})}
    for band in context["chart"]:
        asked, agent = band["stations"], band["agent"]
        for before, s, after in zip([None, *asked], asked, [*asked[1:], None]):
            shown = select(db, context, s.question.repo, s.question.number, agent)
            pages[name(s.question, agent)] = template.render(shown | {"before": before, "after": after})

    folder.mkdir(parents=True, exist_ok=True)
    (folder / MARKER).touch()
    for old in folder.iterdir():
        if PAGE.fullmatch(old.name):
            old.unlink()
    shutil.copytree(FONTS, folder / "fonts", dirs_exist_ok=True)
    for name, html in pages.items():
        (folder / name).write_text(html, encoding="utf-8", newline="\n")
    return len(pages)
