# Contributing

Issues and pull requests are welcome. For anything larger than a fix, open an issue first.

## Set up

Needs Python 3.11 or newer and git.

```
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

## Rules for this project

- The time rule comes first: nothing newer than the question may reach an agent. A change to `docs.py` needs a test with a real git history.
- Each fact in a label needs at least one phrase that appears in the accepted answer; loading fails otherwise. Set `checked_by` to who checked it; never mark a machine-drafted label as human-checked.
- Fetched discussions and clones stay in `cache/` and are never committed.

## Pull requests

Branch from `main`, keep one change per pull request, and say how you checked it. `main` takes changes only through pull requests with a green `ci` check.
