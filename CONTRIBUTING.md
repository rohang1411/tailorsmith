# Contributing

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q
python scripts/privacy_scan.py
```

The tests need no network. The tailoring tests need `pdflatex` and are skipped without it.

## How the code is laid out

| Part | Files |
|---|---|
| Settings and paths | `tailorsmith/config.py` (defaults and checks), `tailorsmith/templates/config.yaml` (what people see) |
| Job sites | `tailorsmith/boards/`: `ats.py` (Greenhouse, Workday, ...), `custom.py` (single companies), `links.py` (one job from a link), `detect.py` |
| Filters | `tailorsmith/filters.py`, `tailorsmith/eligibility.py`, `tailorsmith/places.py`, and the word lists in `tailorsmith/data/` |
| The search | `tailorsmith/search.py`, `tailorsmith/rank.py`, `tailorsmith/store.py` (files and lock) |
| Tracker | `tailorsmith/sheets/` |
| Tailoring | `tailorsmith/tailor/`: `latex.py` (parts, edits, measuring), `keywords.py` (matching, bank), `evidence.py` (your files), `check.py` (the flags), `run.py` (run folder, finish) |
| Optional extras | `tailorsmith/extras.py` (list and test), `tailorsmith/keys.py`, `tailorsmith/boards/firecrawl.py`, `tailorsmith/notify.py`, `tailorsmith/inbox.py`. Each must stay off without its key, and nothing else may depend on it |
| Agents | `tailorsmith/prompts/`, `tailorsmith/agent.py`, `AGENTS.md` |

## Rules for a change

- **Keep it small.** The kit ends with a saved resume. Outreach, interview preparation and automatic applying are out of scope.
- **Code decides what code can decide**; prompts are for judgment. A rule that can be checked belongs in `check.py`, with a flag that says how to clear it.
- **Nothing personal, nothing that fits only one person.** A preference becomes a setting with a sensible default.
- A filter fix comes with the real title or sentence that went wrong, as a test, without the company's name.
- A new setting goes in `DEFAULTS`, in the config template with a comment, and in the docs if it needs more than that. A test compares the first two.
- A job that a rule can't judge is kept and flagged, never dropped silently.
- Plain words in messages and docs. Say what to do next.

New company: run `tailorsmith board <careers page>` and add the entry to `tailorsmith/data/companies.yaml`. New job system: a class in `boards/ats.py` with `list_jobs` and `detail`, an entry in `boards/__init__.py`, a rule in `detect.py`, and a test with a fake answer.

## Bringing improvements over from a private setup

Many people will grow their own version. To share an improvement without sharing yourself:

1. Describe the change as a rule that helps anyone, and drop what was about you: names, employers, schools, projects, numbers, links, ids.
2. Write it into this code or these prompts by hand. Never copy whole files, outputs, logs or git history from a private repository.
3. Write a test with invented data. Use the example person in `examples/jordan-avery`.
4. List your private words, one per line (names, employers, project names, sheet ids), in a file named `.private-patterns` in this folder. Git ignores that file.
5. Run `python scripts/privacy_scan.py`. It looks for those words, and for e-mail addresses, phone numbers and keys, in every file and in the commit messages that are not on `main` yet. Only push when it is clean.
6. Raise `__version__` in `tailorsmith/__init__.py` and add a line to `CHANGELOG.md`.
