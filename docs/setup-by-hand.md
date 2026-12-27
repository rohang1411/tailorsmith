# Set up without an agent

The setup prompt does this with you in a conversation. By hand it takes an hour or two.

1. `tailorsmith init` creates `workspace/`.
2. `config.yaml`: roles, levels, years, degree, countries, work authorization. Each line has a comment.
3. `profile/resume.tex`: replace every `TODO` with your resume. One page, bullets of two lines at most, numbers in bold.
4. `profile/declarations.md`: your facts, your skills with where you used them, and what must never be claimed.
5. `profile/match_profile.md`: one page.
6. `profile/bullets/`: one file per job or project, in the form of `EXAMPLE.md`. Put in every good bullet you ever wrote.
7. `tailorsmith doctor` until nothing is left to fix, then `tailorsmith search --dry-run --max-minutes 5` to see what your filters keep.

Optional: [extras.md](extras.md) adds a reader for pages that need a browser, phone alerts, an inbox check and more. Nothing depends on them.

Searching, filtering, the free match estimate and the tracker need no AI at all. Scoring and tailoring are written for an agent. You can still do them yourself: give the output of `tailorsmith score` to any chat assistant and save its JSON, or write `keywords.json` and `edits.txt` by hand and let `tailorsmith resume build` and `tailorsmith resume check` do the measuring.
