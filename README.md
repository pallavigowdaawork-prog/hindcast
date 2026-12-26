# hindcast

An AI that answers library questions looks good when you test it on questions whose answers are already in the docs,
or in its training data. hindcast tests it the other way round: it takes real GitHub discussion questions that have an
accepted answer, lets the agent search **only the documentation, code examples and source as they stood when the
question was asked**, and has what it says judged against that answer. It is a hindcast: a forecast for a day already past,
checked against what happened. Four libraries: FastAPI, SQLAlchemy, Starlette and Typer.

**Live: <https://pallavigowdaawork-prog.github.io/hindcast/>**, the saved results, read only. It has no ask box, and it
links to each question and accepted answer on GitHub instead of reprinting them (agents' answers that repeat some of the
asker's code are shown as they were). It is made with `hindcast export site` and published as plain files.

> **Status:** 96 scored questions from four libraries, verdicts by an AI model rather than a person. No clear winner
> between the two models.

![The chart: one band per agent, one circle per question, each model's release date drawn as a weather front](docs/chart.png)

## Run it

Needs Python 3.11+ and git. Run everything from this folder. The fetches need about 220 GitHub requests: set
`GITHUB_TOKEN`, because without one GitHub allows 60 an hour. A fetch that hits the limit says when it resets; run the
same command then and it continues. `run` and the chart need all four fetches finished. In Git Bash the second line is
`source .venv/Scripts/activate`, on Linux and macOS `source .venv/bin/activate`. The page is at http://127.0.0.1:8101;
the tests use no network. A later `fetch` asks for the discussion lists again.

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
hindcast fetch fastapi/fastapi --since 2026-02-01 --until 2026-12-25
hindcast fetch sqlalchemy/sqlalchemy --since 2026-02-01 --until 2026-12-25
hindcast fetch Kludex/starlette --since 2026-02-01 --until 2026-12-25
hindcast fetch fastapi/typer --since 2026-02-01 --until 2026-12-25
hindcast run --agent baseline
hindcast serve
pytest
```

**Without a key** all of the above works: the chart shows the `baseline` band (the top search hit, no model) and the two
model bands show the saved answers and their verdicts. The ask box sends nothing anywhere. It prints the best passage as
its answer only when the match is strong, which short questions seldom reach: otherwise it says "I don't know" and links
the closest page it found, which is not an answer.

**With a key** (free tier), put `GEMINI_API_KEY` in the environment, then:

```
hindcast run --agent gemini-3.1-flash-lite
hindcast run --agent gemini-3.5-flash-lite
```

Calls are paced, each answer is saved as it arrives, and a stopped run carries on where it left off. A verdict belongs
to one exact answer, so where your own run says something else it shows as "not judged yet". The answers behind the
table are in `labels/*.answers.jsonl`, each with a link to its question, and the page shows them for any
agent you have not run. Some answers repeat code from the public question. Questions, including those typed in the ask
box, go to Google and may be used to improve its products.

## Results

101 questions asked from 4 February to 20 December 2026, answered on 22, 25 and 26 December. For 5 of them the accepted
answer rests on something neither the docs, the examples nor the code held at the time. Those are not scored, which
leaves 96: FastAPI 42, SQLAlchemy 36, Starlette 12, Typer 6.

| agent | asked | solved | partial | wrong | don't know | of |
|---|---|---|---|---|---|---|
| gemini-3.1-flash-lite | before its release (7 May) | 17 | 9 | 12 | 0 | 38 |
| gemini-3.1-flash-lite | after | 29 | 20 | 9 | 0 | 58 |
| gemini-3.5-flash-lite | before its release (21 Jul) | 24 | 31 | 8 | 0 | 63 |
| gemini-3.5-flash-lite | after | 18 | 10 | 5 | 0 | 33 |
| baseline (top search hit, no model) | all | 3 | 5 | 63 | 25 | 96 |

- **No clear winner.** In full, 3.1 solved 46 and 3.5 solved 42. Counting partial answers, 3.1 did better on 17
  questions and 3.5 on 21 (sign test, p = 0.63). 3.5 was wrong less often (13 against 21) and partial more often.
- **Both solve fewer than half**, and neither ever said "I don't know": 34 of their 192 answers are plainly wrong.
- The before and after rows are different questions from different months, so the difference between them says
  nothing about training data.
- The page has a table per library. Starlette and Typer are too few to compare.
- The answers to all 101 questions took 265 (3.1) and 481 (3.5) requests, 0.9 and 2.3 million tokens.

## How the questions were chosen

- 24 FastAPI questions are from the first version. The other 77 come from a random draw (`hindcast draw`, seed 1225) of
  160 questions with an accepted answer.
- **Only 77 of those 160 could be scored.** For the other 83 the fix came later, the accepted answer is only a pointer or
  a maintainer's decision, or the cause lies outside the library. An AI model, Claude Sonnet, decided this from the files
  of that day, before any agent had answered. So the scores are about questions the docs and code could answer, not
  about everything people ask.
- Before the draw 17 questions were taken out: 9 because a change dated before the question reached the main branch after
  it (checked against GitHub's log of pushes), 3 because the question was edited after its answer was accepted, and 5
  used to try out the search on SQLAlchemy.
- Every question left out is in `labels/*.yaml` under `left_out`, with the reason.

## How much to trust this

- **Who judged:** an AI model, Claude Opus 5.6, not a person. It judged blind: for each question it saw the question,
  the accepted answer and one to three answers under a key, not who wrote them. One limit: the baseline returns a raw
  passage from the docs, so its form can give it away.
- **How many:** 288 answers, the 96 scored questions times three agents. Each verdict and its reason is in
  `labels/*.verdicts.yaml`.
- **A second opinion:** another AI model, Claude Sonnet, graded the same sheets separately. On the 57 answers of the first
  version it gave the same verdict on 45 (Cohen's kappa 0.70), on the 231 newer ones on 213 (kappa 0.89). One pair was a
  flat contradiction, solved against wrong (`b758f2162a`), and running the code showed that the published "wrong" was
  right. Only the first set is published, so these figures cannot be recomputed from this repository. Two models
  agreeing is not the same as being right.
- **Code that was run:** for some answers, not all. Of the newer ones, the point that decided the verdict was run for 13.
  It held for 12: `e633e2638e`, `6eeff192c5`, `811f9dbc70`, `f10114cfce` and `164a7486a5` on SQLAlchemy 2.1.0;
  `48d44a181f` and `70c5b2a41d` on 2.0.48; `d035224938` on FastAPI 0.124.0; `989806b38e` on pydantic 2.12.5;
  `2c70915ae1` and `73e9dbe69d` on Typer 0.26.5; `994498534f` on Typer 0.21.1. One changed, from solved to partial:
  `b018c690c9` raises a TypeError as written.
  Of the first version's, on FastAPI 0.141.1, `726ac31e68` and `b0d43428fd` give a 422. On 0.119.1 (with pydantic
  2.12.3; that question names 2.14.1) `b758f2162a` and the check in `2aad6de4a1` leave the same error. `60a7b512db`
  loads the docs page but its schema is a 404, `388d25bb38` fails at startup, `ed7b0b74ce` and `90c6cf2c93` raise
  ImportError and AttributeError, and `fd9e056661` works. The other verdicts rest on the judge's knowledge of the
  libraries.

## How it works

- **The time rule** is in `docs.py` (`Docs.commit_at`): for a question asked at T it walks the default branch's
  first-parent history oldest to newest and stops at the first commit not strictly older than T. Search (SQLite FTS5)
  only sees files at the commit before that point, and an agent gets a `search` function already bound to it.
- Searched, for a question about one of four libraries, only that library's repository:
  `fastapi/fastapi` (`docs/en/docs/**/*.md`, `fastapi/**/*.py`, `docs_src/**/*.py`), `fastapi/typer` (`docs/**/*.md`,
  `typer/**/*.py`, `docs_src/**/*.py`), `Kludex/starlette` (`docs/**/*.md`, `starlette/**/*.py`) and
  `sqlalchemy/sqlalchemy` (`doc/build/**/*.rst`, `lib/sqlalchemy/**/*.py`, `examples/**/*.py`), split by heading,
  function and class (SQLAlchemy's long sections are cut at 2,000 characters). Each commit has an index of its own, so how passages rank depends on that commit alone.
- The models pick their own searches (at most 5) and then answer, through the Interactions API with `store=False`,
  thinking `minimal`, and no tools but those two. They may also use what they learned in training, which is why
  each band is split at the model's release date.
- `labels/<owner>-<repo>.yaml` lists the questions, and why any of them is not scored. `hindcast sheet` writes the
  blind sheet; `labels/<owner>-<repo>.verdicts.yaml` holds a verdict per answer, keyed by a hash of the question number
  and the exact answer text.
- A crossed circle means the answer names a release of the library, written right after its name, that did not exist
  when the question was asked. None of the saved answers does.

## Known limits

- The question text is today's. `fetch` cannot see edits (the REST API has no edit history), so they were checked once
  through GitHub's GraphQL API. One scored question, FastAPI 14990, was edited after its answer: only a template
  checkbox was removed.
- The time rule goes by committer dates, not by when a commit reached the branch. Work dated before the question but
  pushed to the main branch after it (a later merge or fast-forward, a slow clock) is visible to the search. A clock set
  ahead does the opposite and hides documentation that was there. The scored questions were checked against GitHub's log
  of pushes and none is affected; a new question needs the same check.
- SQLAlchemy's main branch is the next version, 2.1, while many questions are about 2.0. The search sees the 2.1 docs.
- Many examples in `docs_src/` come in near-identical variants, which can take several of the eight search results.
- Other libraries' docs, code and discussions are not searched for a question (Pydantic's, for one), and some answers
  live there.

The typefaces in `src/hindcast/fonts/` are Overpass and Overpass Mono, under the SIL Open Font License beside them.
