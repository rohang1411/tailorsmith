"""`tailorsmith init` (make your workspace) and `tailorsmith doctor` (is everything ready?)."""
from __future__ import annotations

import platform
import re
import shutil
import sys
from pathlib import Path

from .config import PKG, Config
from .util import log, read_text

FILES = {"config.yaml": "config.yaml", "declarations.md": "profile/declarations.md", "match_profile.md": "profile/match_profile.md", "resume.tex": "profile/resume.tex",
         "bullets.md": "profile/bullets/EXAMPLE.md", "context.txt": "context/PUT_YOUR_FILES_HERE.txt", "keys.env": "keys.env", "gitignore": ".gitignore"}
TODO = "TODO"           # every template marks what you must fill in with this word
LATEX = {"Darwin": "brew install --cask basictex, open a new terminal, then: sudo tlmgr update --self && sudo tlmgr install titlesec enumitem preprint fancyhdr cm-super",
         "Windows": "winget install MiKTeX.MiKTeX, then open MiKTeX Console once and allow it to install missing packages without asking",
         "Linux": "sudo apt-get install -y texlive-latex-recommended texlive-latex-extra texlive-fonts-recommended cm-super  (Fedora: sudo dnf install texlive-scheme-medium)"}


def init(folder: Path) -> Path:
    folder = folder.expanduser().resolve()
    made = []
    for src, dst in FILES.items():
        p = folder / dst
        if p.exists():
            continue                    # never overwrite what you already have
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PKG / "templates" / src, p)
        made.append(dst)
    log(f"Workspace: {folder}\nCreated: {', '.join(made) or 'nothing, every file was already there'}")
    return folder


def doctor(cfg: Config) -> int:
    """Print what is ready and what is not. Returns the number of problems that stop a step from working."""
    bad = 0

    def say(ok, what, fix="", needed=True):
        nonlocal bad
        bad += bool(not ok and needed)
        print(f"[{'ok' if ok else 'FIX' if needed else 'note'}] {what}" + (f"\n      {fix}" if not ok and fix else ""))
    say(sys.version_info >= (3, 10), f"Python {platform.python_version()}", "Python 3.10 or newer is needed")
    say(True, f"settings: {cfg.file}")
    from .search import companies
    n = len(companies(cfg))
    s = cfg.search
    say(True, f"search: {', '.join(s['roles'] + s['include_titles'])}; levels {', '.join(s['levels'])}; {', '.join(cfg.countries)}; {s['years_experience']} years of experience "
              f"(flagged from {cfg.flag_years}, dropped from {cfg.drop_years}); {n} companies and {len(s['feeds'])} feed(s)")
    for name in ("declarations", "match_profile"):
        p = getattr(cfg, name)
        t = read_text(p) if p.is_file() else ""
        say(bool(t) and TODO not in t, f"{name}: {p}", "missing" if not t else f"still has {t.count(TODO)} {TODO} mark(s). Fill it in, or let your agent do it: `tailorsmith prompt setup`")
    b = cfg.bullet_files
    say(bool(b), f"bullet files: {len(b)} in {cfg.bullets}", "None yet. The setup prompt writes one per job or project from your context files.", needed=False)
    missing = [str(p) for p in cfg.context if not p.exists()]
    from .tailor import evidence
    n = len(evidence.files(cfg)[1])
    say(n and not missing, f"context: {n} readable file(s) in {', '.join(str(p) for p in cfg.context)}",
        f"not found: {', '.join(missing)}" if missing else "Put your current resume and notes about your work there. The setup starts from them.", needed=False)
    say(cfg.keyword_bank.is_file(), f"keyword bank: {cfg.keyword_bank}", "not there yet; the first finished resume creates it", needed=False)

    tex = shutil.which("pdflatex")
    say(bool(tex), f"pdflatex{': ' + tex if tex else ''}", f"Needed to tailor. Install: {LATEX.get(platform.system(), LATEX['Linux'])}")
    from .tailor import latex
    m = cfg.master_resume
    text = read_text(m) if m.is_file() else ""
    say(bool(text) and TODO not in text, f"master resume: {m}", "missing" if not text else f"still has {text.count(TODO)} {TODO} mark(s). The setup prompt fills it from your current resume.")
    if text:
        us = latex.scan(latex.no_comments(text))
        kinds = {k: sum(u.kind == k for u in us) for k in ("summary", "bullet", "skills")}
        say(kinds["bullet"] > 0 and kinds["skills"] > 0, f"parts found on it: {kinds['summary']} summary, {kinds['bullet']} bullets, {kinds['skills']} skills rows",
            "The kit reads \\resumeItem{...} bullets and \\textbf{Label}{: items} skills rows. See docs/files.md, \"The master resume\".")
        dup = {u.label for u in us if sum(x.label == u.label for x in us) > 1}
        say(not dup, "every part has its own name" if not dup else f"two parts share a name: {', '.join(sorted(dup))}", "Give the entries different headings")
        if tex:
            try:
                M = latex.measure(text, cfg)
                f = latex.page_flags(M)
                say(not f, f"it compiles: {M['pages']} page(s), {max(M['spare'], 0):.0f} pt spare", "\n      ".join(f) + "\n      Shorten these on the master, or raise the limits under `tailoring` in config.yaml.")
                lost = [u["label"] for u in M["units"] if u["n"] is None]
                say(not lost, "every part was found in the PDF" if not lost else f"not found in the PDF: {', '.join(lost)}", "Their length can't be checked. Usually a symbol that prints differently.", needed=False)
            except latex.CompileError as e:
                say(False, "it does not compile", str(e))
    if cfg.tracker["google_sheet"]["enabled"]:
        try:
            from .sheets.google import GoogleSheet
            GoogleSheet(cfg).read()
            say(True, "Google Sheet: connected")
        except (Exception, SystemExit) as e:
            say(False, "Google Sheet", f"{type(e).__name__}: {str(e)[:300]}\n      Steps: docs/google-sheet.md")
    from .extras import status
    on = [x["name"] for x in status(cfg) if x["on"]]
    say(True, f"optional extras: {', '.join(on) or 'none'} on. `tailorsmith extras` lists them all")
    if cfg.agent["command"]:
        from .agent import command
        try:
            say(True, f"agent: {command(cfg, '...')[0]}")
        except SystemExit as e:
            say(False, "agent", str(e))
    else:
        say(False, "agent.command is empty", "Only `tailorsmith run` and `tailorsmith daily` need it. You can always open your agent in this folder and ask it.", needed=False)
    print("\nEverything is ready." if not bad else f"\n{bad} thing(s) to fix.")
    return bad
