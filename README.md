# hindcast

An AI that answers library questions looks good when you test it on questions whose answers are already in the docs,
or in its training data. hindcast tests it the other way round: it takes real GitHub discussion questions that have an
accepted answer, lets the agent search **only the documentation and source code as they stood when the question was
asked**, and scores what it says against that answer. It is a hindcast: a forecast for a day already past, checked
against what happened. One repository so far, `fastapi/fastapi`.

> **Status, 22 Dec 2026: early version.** The replay works. The grading does not yet: it looks for phrases and often disagrees with a careful reading, so treat the scores below as placeholders. Better grading is planned next.

![The chart: one band per agent, one circle per question, each model's release date drawn as a weather front](docs/chart.png)

## Run it

Needs Python 3.11+ and git. Run everything from this folder. GitHub allows 60 requests an hour without a token (set
`GITHUB_TOKEN` to raise it). The two fetches need about 60 requests, a whole hour's allowance, so without a token they
may stop part way: `fetch` says when the limit resets; run the same command then and it continues. `run` and the chart
need both fetches finished.

```
python -m venv .venv
.venv\Scripts\activate          # Git Bash: source .venv/Scripts/activate ; Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
hindcast fetch fastapi/fastapi --since 2026-02-01 --until 2026-04-16
hindcast fetch fastapi/fastapi --since 2026-10-30 --until 2026-12-08
hindcast run --agent baseline
hindcast serve                  # http://127.0.0.1:8101
pytest                          # no network
```

**Without a key** all of the above works: the chart shows the `baseline` band (the top search hit, no model), and the
ask box returns the top hit without sending anything anywhere. The two model bands stay empty.

**With a key** (free tier), put `GEMINI_API_KEY` in the environment, then:

```
hindcast run --agent gemini-3.1-flash-lite
hindcast run --agent gemini-3.5-flash-lite
```

Calls are paced, each answer is saved as it arrives, and a stopped run carries on where it left off. Questions,
including those typed in the ask box, go to Google and may be used to improve its products.

## Results

From the saved answers of 22 Dec 2026: 24 questions (12 asked 4 Feb to 15 Apr, 12 asked 30 Oct to 7 Dec 2026).
**No answer key has been checked by a person.** For 6 questions the accepted answer rests on something neither the
docs nor the code held at the time (mostly another library's behaviour); they are left out of the scores.

| agent | asked | solved | partial | wrong | don't know | of |
|---|---|---|---|---|---|---|
| gemini-3.1-flash-lite | before its release (7 May) | 0 | 3 | 7 | 0 | 10 |
| gemini-3.1-flash-lite | after | 1 | 5 | 2 | 0 | 8 |
| gemini-3.5-flash-lite | before its release (21 Jul) | 0 | 5 | 5 | 0 | 10 |
| gemini-3.5-flash-lite | after | 2 | 3 | 3 | 0 | 8 |
| baseline | all | 0 | 2 | 15 | 1 | 18 |

- **The two models cannot be told apart.** On the 18 scored questions 3.1 solved 1 and 3.5 solved 2; counting partial
  answers, 3.1 did better on 2 and 3.5 on 4 (sign test, p = 0.69).
- The before and after rows are different questions from different months, so the difference between them says
  nothing about training data.
- Neither model ever said "I don't know".
- The saved answers took 67 (3.1) and 114 (3.5) requests.

**How much to trust the grader: not much.** 16 model answers were drawn at random (seeded, leaving out answers whose
grade had already been seen) and judged by hand against the accepted answer before the grader's verdict was read.
The judge was the AI model that wrote this code, not a person. First figure: they agreed on 7 of 16. The answer keys
were then revised, because several asked for side remarks and missed the point of the accepted answer, and the same
saved answers were graded again: 11 of 16. That second figure is not independent, since the revision came after the
check. The grader still calls some wrong answers partial because one phrase appears in them, and of the 3 answers
judged solved by hand it finds 1.

## How it works

- **The time rule** is in `docs.py` (`Docs.commit_at`): for a question asked at T it walks the default branch's
  first-parent history oldest to newest and stops at the first commit not strictly older than T. Search (SQLite FTS5)
  only sees files at the commit before that point, and an agent gets a `search` function already bound to it.
- Searched: `docs/en/docs/**/*.md` and `fastapi/**/*.py`, split by heading, function and class.
- The models pick their own searches (at most 5) and then answer, through the Interactions API with `store=False`,
  thinking `minimal`, and no tools but those two. They may also use what they learned in training, which is why
  each band is split at the model's release date.
- `labels/fastapi-fastapi.yaml` lists, per question, the facts a correct answer needs, each as acceptable phrases.
  Loading fails unless each fact appears in the accepted answer. All facts found is `solved`, some `partial`, none
  `wrong`. The phrases are drafts written by a machine.
- A crossed circle means the answer names a FastAPI release that did not exist when the question was asked. None of
  the saved answers does.

## Known limits

- The question text is today's. The REST API has no edit history, so a body edited after the answers arrived would
  leak. Nothing in these 24 looks edited, which is not proof.
- The time rule trusts committer dates. A clock set far in the future hides later documentation (safe, but lossy).
- Code examples under `docs_src/`, which the docs include by reference, are not searched. Neither are Starlette,
  Pydantic or other discussions, where some answers live.
- 24 questions from one repository are too few to rank anything.
