"""The rule: a search for a question asked at T sees only documentation older than T."""
import threading

import pytest

from conftest import at, docs_of
from hindcast import docs as docs_module, replay
from hindcast.model import Answer
from hindcast.docs import LIBRARIES, Docs, DocsError
from hindcast.store import connect


def sources(hits):
    return {(h.path, h.text) for h in hits}


def found(docs, word, second):
    return {h.path for h in docs.search(word, at(second))}


def test_document_added_after_the_question_is_invisible(db, repo):
    repo.commit(10, {"docs/old.md": "# Old\nzebra stripes"})
    repo.commit(100, {"docs/new.md": "# New\nzebra herds"})
    docs = docs_of(db, repo)
    assert found(docs, "zebra", 99) == {"docs/old.md"}
    assert found(docs, "zebra", 101) == {"docs/old.md", "docs/new.md"}


def test_document_changed_after_the_question_shows_its_old_text(db, repo):
    repo.commit(10, {"docs/a.md": "# A\nthe answer is apple"})
    repo.commit(100, {"docs/a.md": "# A\nthe answer is banana"})
    docs = docs_of(db, repo)
    before = docs.search("answer", at(50))
    assert [h.text for h in before] == ["# A\nthe answer is apple"]
    assert docs.search("banana", at(50)) == []
    assert docs.search("apple", at(150)) == []


def test_document_deleted_after_the_question_is_still_there(db, repo):
    repo.commit(10, {"docs/a.md": "# A\nquokka"})
    repo.commit(100, delete=["docs/a.md"], write={"docs/b.md": "# B\nother"})
    docs = docs_of(db, repo)
    assert found(docs, "quokka", 99) == {"docs/a.md"}
    assert found(docs, "quokka", 101) == set()


def test_document_deleted_before_the_question_is_gone(db, repo):
    repo.commit(10, {"docs/a.md": "# A\nquokka", "docs/b.md": "# B\nother"})
    repo.commit(20, delete=["docs/a.md"])
    assert found(docs_of(db, repo), "quokka", 50) == set()


def test_commit_in_the_same_second_as_the_question_is_excluded(db, repo):
    repo.commit(10, {"docs/a.md": "# A\nfirst"})
    repo.commit(100, {"docs/b.md": "# B\nsecond first"})
    docs = docs_of(db, repo)
    assert found(docs, "first", 100) == {"docs/a.md"}
    assert found(docs, "first", 101) == {"docs/a.md", "docs/b.md"}


def test_side_branch_commit_dated_before_but_merged_after_is_excluded(db, repo):
    repo.commit(10, {"docs/a.md": "# A\nbase"})
    repo.git("checkout", "-q", "-b", "feature")
    repo.commit(20, {"docs/feature.md": "# F\nokapi"})
    repo.git("checkout", "-q", "main")
    repo.commit(30, {"docs/main.md": "# M\nmain work"})
    repo.git("merge", "-q", "--no-ff", "-m", "merge", "feature", second=200)
    docs = docs_of(db, repo)
    assert found(docs, "okapi", 100) == set()
    assert found(docs, "okapi", 201) == {"docs/feature.md"}


def test_a_commit_with_a_clock_set_in_the_past_does_not_smuggle_in_later_work(db, repo):
    repo.commit(10, {"docs/a.md": "# A\nbase"})
    repo.commit(300, {"docs/late.md": "# L\nnarwhal"})
    repo.commit(20, {"docs/skewed.md": "# S\nskewed"})  # newest commit, but its clock says second 20
    docs = docs_of(db, repo)
    assert found(docs, "narwhal", 100) == set()
    assert found(docs, "skewed", 100) == set()


def test_question_older_than_all_history_is_an_error_not_an_empty_answer(db, repo):
    repo.commit(10, {"docs/a.md": "# A\nbase"})
    with pytest.raises(DocsError, match="no commit older than"):
        docs_of(db, repo).search("base", at(5))


def test_time_must_carry_a_timezone(db, repo):
    repo.commit(10, {"docs/a.md": "# A\nbase"})
    with pytest.raises(ValueError, match="timezone"):
        docs_of(db, repo).search("base", at(50).replace(tzinfo=None))


def test_index_built_for_a_later_question_does_not_leak_into_an_earlier_one(db, repo):
    repo.commit(10, {"docs/a.md": "# A\nlemur"})
    repo.commit(100, {"docs/a.md": "# A\nlemur and tapir"})
    docs = docs_of(db, repo)
    assert docs.search("tapir", at(150))      # index now holds the newer text
    assert docs.search("tapir", at(50)) == []
    assert docs.search("lemur", at(50))


def test_source_code_obeys_the_same_rule_and_is_split_by_function(db, repo):
    repo.commit(10, {"src/app.py": "def _serialize_sse_item(x):\n    return 'old'\n\n\ndef other():\n    return 1\n"})
    repo.commit(100, {"src/app.py": "def _serialize_sse_item(x):\n    return 'new'\n"})
    docs = docs_of(db, repo)
    hit = docs.search("serialize sse item", at(50))[0]
    assert (hit.path, hit.heading, "'old'" in hit.text) == ("src/app.py", "_serialize_sse_item", True)
    assert docs.search("ServerSentEvent", at(50)) == []
    assert "'new'" in docs.search("_serialize_sse_item", at(150))[0].text


def test_camel_case_identifiers_are_found_by_their_words(db, repo):
    repo.commit(10, {"src/a.py": "class ServerSentEvent:\n    pass\n"})
    assert docs_of(db, repo).search("a server sent event class", at(50))[0].heading == "ServerSentEvent"


def test_the_examples_folder_is_searched_as_it_stood_then(db, repo):
    repo.commit(10, {"docs_src/app/tutorial001.py": "def read():\n    return 'walrus one'\n"})
    repo.commit(100, {"docs_src/app/tutorial001.py": "def read():\n    return 'walrus two'\n"})
    docs = Docs(db, repo.path / ".git", LIBRARIES["fastapi/fastapi"].sources)
    assert ["one" in h.text for h in docs.search("walrus", at(50))] == [True]
    assert ["two" in h.text for h in docs.search("walrus", at(150))] == [True]


def ranked(docs, query, second):
    return [(h.source, h.score) for h in docs.search(query, at(second))]


EARLY = {"docs/a.md": "# A\nheron heron marsh", "docs/b.md": "# B\nmarsh marsh reeds heron", "docs/c.md": "# C\nreeds"}
LATE = {f"docs/late{n}.md": f"# L{n}\nheron " + "filler " * n for n in range(20)}


def test_later_file_versions_change_neither_the_hits_nor_their_order(db, repo):
    repo.commit(10, EARLY)
    before = ranked(docs_of(db, repo), "heron marsh", 50)
    repo.commit(100, LATE)
    docs = docs_of(db, repo)
    assert docs.search("heron", at(150))  # the later versions are stored now
    db.execute("DROP TABLE temp." + docs._snapshot(docs.commit_at(at(50))))  # rank afresh, not from the first search
    assert ranked(docs, "heron marsh", 50) == before


def test_a_fresh_database_ranks_like_one_that_has_seen_other_dates(tmp_path, repo):
    repo.commit(10, EARLY)
    repo.commit(100, LATE)
    used, fresh = docs_of(connect(tmp_path / "used.db"), repo), docs_of(connect(tmp_path / "fresh.db"), repo)
    used.search("heron", at(150))
    assert ranked(used, "heron marsh", 50) == ranked(fresh, "heron marsh", 50)
    assert len(ranked(fresh, "heron marsh", 50)) == 2


def test_a_replay_searches_at_the_time_of_the_question_not_now(db, repo, monkeypatch):
    repo.commit(10, {"docs/a.md": "# A\nibis"})
    repo.commit(100, {"docs/b.md": "# B\nibis"})
    monkeypatch.setattr(replay, "docs_for", lambda database, name: docs_of(database, repo))
    agent = lambda text, search: Answer(" ".join(h.path for h in search("ibis")))
    reply = replay.answer_at(db, agent, "o/r", "q", at(50))
    assert reply.answer.text == "docs/a.md" and reply.docs_commit == docs_of(db, repo).commit_at(at(50))


def test_a_side_branch_commit_newer_than_mains_is_still_excluded_until_merged(db, repo):
    repo.commit(10, {"docs/a.md": "# A\nbase"})
    repo.git("checkout", "-q", "-b", "feature")
    repo.commit(40, {"docs/feature.md": "# F\nokapi"})
    repo.git("checkout", "-q", "main")
    repo.commit(30, {"docs/main.md": "# M\nmain work"})
    repo.git("merge", "-q", "--no-ff", "-m", "merge", "feature", second=200)
    assert found(docs_of(db, repo), "okapi", 100) == set()


def test_the_committer_date_decides_not_the_author_date(db, repo):
    repo.commit(10, {"docs/a.md": "# A\nbase"})
    repo.commit(300, {"docs/rebased.md": "# R\nbison"}, authored=20)  # written early, on the branch late
    assert found(docs_of(db, repo), "bison", 100) == set()


def test_two_searches_indexing_the_same_commit_at_once_both_answer(tmp_path, repo, monkeypatch):
    repo.commit(10, {"docs/a.md": "# A\ngecko"})
    both, real, results = threading.Barrier(2, timeout=30), docs_module.run_git, []

    def run_git(git_dir, *args, **stdin):
        if args[0] == "cat-file":
            both.wait()  # each has seen that nothing is indexed yet
        return real(git_dir, *args, **stdin)

    monkeypatch.setattr(docs_module, "run_git", run_git)
    connect(tmp_path / "shared.db").close()

    def work():
        try:
            results.append(len(docs_of(connect(tmp_path / "shared.db"), repo).search("gecko", at(50))))
        except Exception as error:
            results.append(error)

    threads = [threading.Thread(target=work) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [1, 1]


RST = """.. _top:

=========
Overlined
=========

intro of it

Underlined
----------

Example::

    Not a title
    ===========

    def f():
        pass

======  =====
name    value
======  =====
a       1
======  =====

=====
Short
==

A line that
runs on
-------

Last
^^^^
end
"""


def test_rst_is_split_at_its_titles_only():
    sections = docs_module.split_sections("doc/build/a.rst", RST)
    assert [h for h, _ in sections] == ["(intro)", "Overlined", "Underlined", "Last"]
    assert sections[1][1].startswith("=========\nOverlined\n=========") and "=====\nOverlined" not in sections[0][1]
    assert "Not a title" in sections[2][1] and "a       1" in sections[2][1] and "runs on" in sections[2][1]


def test_an_unknown_repository_is_an_error_that_names_the_four(db):
    with pytest.raises(DocsError, match="fastapi/fastapi, fastapi/typer, Kludex/starlette, sqlalchemy/sqlalchemy"):
        docs_module.docs_for(db, "o/r")


def test_long_rst_sections_are_cut_at_blank_lines_and_keep_their_heading():
    paragraphs = [f"paragraph {n} " + "word " * 100 for n in range(9)] + ["long " * 600]
    text = "Title\n=====\n\n" + "\n\n".join(paragraphs)
    pieces = docs_module.split_sections("doc/build/a.rst", text)
    assert {h for h, _ in pieces} == {"Title"} and len(pieces) > 3
    assert all(len(t) <= 2000 for _, t in pieces[:-1]) and pieces[-1][1].strip() == paragraphs[-1].strip()
    assert " ".join(t for _, t in pieces).split() == text.split()
    assert len(docs_module.split_sections("docs/a.md", "# Title\n\n" + "\n\n".join(paragraphs))) == 1


def test_without_a_version_string_the_last_tag_before_the_question_counts(db, repo, tmp_path, monkeypatch):
    repo.commit(10, {"docs/a.md": "# A", "src/__init__.py": "from ._version import __version__\n"})
    repo.git("tag", "v1.2.0")
    bare = tmp_path / "bare.git"
    docs_module.git("clone", "--bare", "--quiet", str(repo.path), str(bare))
    repo.commit(20, {"docs/b.md": "# B"})
    repo.commit(100, {"docs/c.md": "# C"})
    repo.git("tag", "1.3.0")
    repo.git("tag", "1.2.5", "HEAD~1")  # a tag added to a commit the clone would fetch anyway
    monkeypatch.setattr(docs_module, "clone_dir", lambda name: bare)
    docs_module.sync_clone("Kludex/starlette")
    docs = Docs(db, bare, [("docs/", ".md")], "src/__init__.py")
    assert [docs.version(at(second)) for second in (15, 50, 150)] == ["1.2.0", "1.2.5", "1.3.0"]
