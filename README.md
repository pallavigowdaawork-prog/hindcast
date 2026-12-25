# hindcast

An AI that answers library questions looks good when you test it on questions whose answers are already in the docs,
or in its training data. hindcast tests it the other way round: it takes real GitHub discussion questions that have an
accepted answer, lets the agent search **only the documentation, code examples and source as they stood when the
question was asked**, and has what it says judged against that answer. It is a hindcast: a forecast for a day already past,
checked against what happened. One repository so far, `fastapi/fastapi`.

**Live: <https://pallavigowdaawork-prog.github.io/hindcast/>**, the saved results, read only. It has no ask box, and it
links to each question and accepted answer on GitHub instead of reprinting them (agents' answers that repeat some of the
asker's code are shown as they were). It is made with `hindcast export site` and published as plain files.

> **Status: v0.1.0, released 24 Dec 2026.** One repository, 19 scored questions, verdicts by an AI model rather than a
> person.

![The chart: one band per agent, one circle per question, each model's release date drawn as a weather front](docs/chart.png)

## Run it

Needs Python 3.11+ and git. Run everything from this folder. GitHub allows 60 requests an hour without a token (set
`GITHUB_TOKEN` to raise it). The two fetches need about 60 requests, a whole hour's allowance, so without a token they
may stop part way: `fetch` says when the limit resets; run the same command then and it continues. `run` and the chart
need both fetches finished. In Git Bash the second line is `source .venv/Scripts/activate`, on Linux and macOS
`source .venv/bin/activate`. The page is at http://127.0.0.1:8101; the tests use no network. A later `fetch` asks for
the discussion lists again.

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
hindcast fetch fastapi/fastapi --since 2026-02-01 --until 2026-04-16
hindcast fetch fastapi/fastapi --since 2026-10-30 --until 2026-12-08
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
table are in `labels/fastapi-fastapi.answers.jsonl`, each with a link to its question, and the page shows them for any
agent you have not run. Some answers repeat code from the public question. Questions, including those typed in the ask
box, go to Google and may be used to improve its products.

## Results

Answers saved on 22 Dec 2026 to 24 questions (12 asked 4 Feb to 15 Apr, 12 asked 30 Oct to 7 Dec 2026). For 5 of them
the accepted answer rests on something neither the docs, the examples nor the code held at the time (a later release,
a maintainer's ruling, another library's behaviour). Those are not scored, which leaves 19.

| agent | asked | solved | partial | wrong | don't know | of |
|---|---|---|---|---|---|---|
| gemini-3.1-flash-lite | before its release (7 May) | 5 | 3 | 3 | 0 | 11 |
| gemini-3.1-flash-lite | after | 3 | 4 | 1 | 0 | 8 |
| gemini-3.5-flash-lite | before its release (21 Jul) | 3 | 7 | 1 | 0 | 11 |
| gemini-3.5-flash-lite | after | 4 | 2 | 2 | 0 | 8 |
| baseline (top search hit, no model) | all | 1 | 2 | 13 | 3 | 19 |

- **19 questions show where the answers fail; they cannot rank the two models.** In full, 3.1 solved 8 and 3.5 solved 7.
  Counting partial answers, each did better than the other on 4 questions (sign test, p = 1.00).
- The before and after rows are different questions from different months, so the difference between them says
  nothing about training data.
- Neither model ever said "I don't know".
- The answers to all 24 questions, scored or not, took 68 (3.1) and 127 (3.5) requests.

## How much to trust this

- **Who judged:** an AI model, Claude Opus 5.6, not a person. It judged blind: for each question it saw the question,
  the accepted answer and one to three answers under a key, not who wrote them. It took two rounds, because fixing how
  search ranks passages changed 40 of the answers. One limit: the baseline returns a raw passage from the docs, so its
  form can give it away.
- **How many:** 57 answers, the 19 scored questions times three agents. Each verdict and its reason is in
  `labels/fastapi-fastapi.verdicts.yaml`.
- **A second opinion:** another AI model, Claude Sonnet, graded the same sheets separately and gave the same verdict on
  45 of the 57 (Cohen's kappa 0.70). One was a flat contradiction, solved against wrong (`b758f2162a`); running the
  code showed that the published "wrong" was right. The other 11 were one step apart. Only the first set is published.
  Two models agreeing is not the same as being right. Because the second set is not published, 45 of 57 and the kappa
  cannot be recomputed from this repository.
- **Code that was run:** for some answers, not all. On FastAPI 0.141.1, `726ac31e68` and `b0d43428fd` give a 422. On
  0.119.1 (with pydantic 2.12.3; that question names 2.14.1) `b758f2162a` and the check in `2aad6de4a1` leave the same
  error. `60a7b512db` loads the docs page but its schema is a 404, `388d25bb38` fails at startup, `ed7b0b74ce` and
  `90c6cf2c93` raise ImportError and AttributeError, and `fd9e056661` works. The other verdicts rest on the judge's
  knowledge of the libraries.
- An earlier phrase-matching grader disagreed too often with a careful reading and was removed.

## How it works

- **The time rule** is in `docs.py` (`Docs.commit_at`): for a question asked at T it walks the default branch's
  first-parent history oldest to newest and stops at the first commit not strictly older than T. Search (SQLite FTS5)
  only sees files at the commit before that point, and an agent gets a `search` function already bound to it.
- Searched, for a question about one of four libraries, only that library's repository:
  `fastapi/fastapi` (`docs/en/docs/**/*.md`, `fastapi/**/*.py`, `docs_src/**/*.py`), `fastapi/typer` (`docs/**/*.md`,
  `typer/**/*.py`, `docs_src/**/*.py`), `Kludex/starlette` (`docs/**/*.md`, `starlette/**/*.py`) and
  `sqlalchemy/sqlalchemy` (`doc/build/**/*.rst`, `lib/sqlalchemy/**/*.py`, `examples/**/*.py`), split by heading,
  function and class. Each commit has an index of its own, so how passages rank depends on that commit alone.
- The models pick their own searches (at most 5) and then answer, through the Interactions API with `store=False`,
  thinking `minimal`, and no tools but those two. They may also use what they learned in training, which is why
  each band is split at the model's release date.
- `labels/fastapi-fastapi.yaml` lists the questions, and why any of them is not scored. `hindcast sheet` writes the
  blind sheet; `labels/fastapi-fastapi.verdicts.yaml` holds a verdict per answer, keyed by a hash of the question number
  and the exact answer text.
- A crossed circle means the answer names a release of the library, written right after its name, that did not exist
  when the question was asked. None of the saved answers does.

## Known limits

- The question text is today's. The REST API has no edit history, so a body edited after the answers arrived would
  leak. Nothing in these 24 looks edited, which is not proof.
- The time rule goes by committer dates, not by when a commit reached the branch. Work dated before the question but
  pushed to `master` after it (a later merge or fast-forward, a slow clock) is visible to the search. A clock set ahead
  does the opposite and hides documentation that was there. An AI agent checked the 24 questions and found none
  affected.
- Many examples in `docs_src/` come in near-identical variants, which can take several of the eight search results.
- Other libraries' docs, code and discussions are not searched for a question (Pydantic's, for one), and some answers
  live there.

The typefaces in `src/hindcast/fonts/` are Overpass and Overpass Mono, under the SIL Open Font License beside them.
