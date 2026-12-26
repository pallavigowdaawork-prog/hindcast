# Contributing

Issues and pull requests are welcome. For anything larger than a fix, open an issue first.

## Set up

Needs Python 3.11 or newer and git. On Windows the second command is `.venv\Scripts\activate`.

```
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Rules for this project

- The time rule comes first: nothing newer than the question may reach an agent. A change to `docs.py` needs a test with a real git history.
- A question is left unscored only with a reason (`unfindable`) in `labels/<owner>-<repo>.yaml`.
- Pick questions with `hindcast draw <repo> --count N --seed S` (`--since`, `--until` to narrow), which prints label
  lines drawn at random from the fetched ones. A drawn question you do not use goes in that file's `left_out:` list,
  as `- {discussion: 1, why: "..."}`, so it is not drawn again.
- Fetched discussions and clones stay in `cache/` and are never committed.

## Adding a verdict

1. Run the agent, then write the blind sheet: `hindcast sheet > cache/sheet.md`. It shows each scored question, its
   accepted answer and every answer not judged yet, under a key, without saying who wrote it.
2. Judge each answer against the accepted one before looking up its author.
3. Save the judged answers with `hindcast answers`. In each `labels/<owner>-<repo>.answers.jsonl` it replaces the lines of
   what you have run and keeps the rest.
4. Add one line per answer to that repository's `labels/<owner>-<repo>.verdicts.yaml`, keeping the quotes around the key:

```
- {key: "0123456789", verdict: partial, reason: "One or two sentences.", judge: "name of the model"}
```

Name the real judge, and never present an AI model's verdict as a person's.

`verdict` is `solved`, `partial`, `wrong` or `dont_know`. A key judged twice in one file or an unknown verdict is refused. The page
and the README say an AI model judged; change that wording if a person does.

## Pull requests

Branch from `main`, keep one change per pull request, and say how you checked it. `main` takes changes only through pull requests with a green `ci` check.
