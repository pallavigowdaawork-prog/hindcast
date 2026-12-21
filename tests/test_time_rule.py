"""The rule: a search for a question asked at T sees only documentation older than T."""
import pytest

from conftest import at, docs_of
from hindcast.docs import DocsError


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
