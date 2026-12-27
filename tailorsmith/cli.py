"""The tailorsmith command. Every command prints plain text, exits 0 when it worked, and says what to run next when it did not."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import __version__, config, notify, rank
from .store import NEW, PICKED, SKIPPED, STATUSES, TAILORED, TAILORING, Store
from .util import age_days, log, now_utc, parse_time, read_text

TOP = """tailorsmith: find jobs that fit you, keep them in a spreadsheet, and tailor your resume to the ones you pick.

First time     init, then `tailorsmith prompt setup` in your agent, then doctor
Every day      search, score, pick, tailor (or `tailorsmith daily` for all of it)
Tailoring      start, resume match | try | build | check | review, finish
"""


def _config(a):
    return config.load(a.config)


def _sync(store, cfg):
    from .sheets import sync
    return sync(store, cfg)


def _pull(store, cfg):
    """Bring in what you ticked or typed in the tracker before acting on it."""
    with store.edit():
        _sync(store, cfg)


def _line(r, cfg) -> str:
    s = f"{r['score']:.1f}/5" if r.get("score") is not None else f"~{r['est']}%" if r.get("est") is not None else "  -"
    a = age_days(r)
    age = "date ?" if r.get("undated") and not r.get("posted") else f"{a:.0f}d" if a is not None else "?"
    st = r.get("status", NEW)
    return f"{r['id']:<28} {s:>6} {age:>6}  {r['company']}, {r['title']} [{'; '.join(r.get('locations') or [])[:50]}]" + (f"  {st.upper()}" if st != NEW else "") + ("  CLOSED" if r.get("closed") else "") \
        + (f"  check: {len(r['flags'])}" if r.get("flags") else "")


# ---------------------------------------------------------------- setup
def c_init(a):
    from .workspace import init
    f = init(Path(a.folder))
    print(f"\nNext:\n  1. Put everything about your work into {f / 'context'} (your current resume, project notes, reviews, READMEs), or list the folders under paths.context in {f / 'config.yaml'}."
          "\n  2. Open your agent in this folder and say: run `tailorsmith prompt setup` and follow it. (No agent? docs/setup-by-hand.md)\n  3. Run `tailorsmith doctor`.")


def c_doctor(a):
    from .workspace import doctor
    return 1 if doctor(_config(a)) else 0


def c_prompt(a):
    from .agent import prompt_text
    print(prompt_text(_config(a), a.step))


def c_board(a):
    from . import boards
    from .boards import Ctx
    from .boards.detect import detect
    from .util import Http
    http = Http()
    found = detect(a.url, http)
    if not found:
        raise SystemExit("No known job system found behind this page. Open one job on the site and try again with that job's link; its address often shows the system.")
    for b in found:
        try:
            jobs, _ = boards.get(b["type"]).list_jobs(b, http, Ctx(max_pages=1), company=a.name)
            state = f"works, {len(jobs)} jobs on the first page" if jobs else "answered, but lists no jobs"
        except Exception as e:
            state = f"did not answer ({type(e).__name__}: {str(e)[:120]})"
        print(f"# {state}\n    - name: {a.name}\n      boards: [{{{', '.join(f'{k}: {v}' for k, v in b.items())}}}]")
    print("\nPaste the entry that works under search.companies in config.yaml.")


# ---------------------------------------------------------------- finding jobs
def c_search(a):
    from .search import Search
    cfg = _config(a)
    store = Store(cfg)
    if not a.dry_run:
        _pull(store, cfg)
    r = Search(cfg, full=a.full, only=a.only, max_minutes=a.max_minutes).run(store, dry=a.dry_run)
    if not a.dry_run:
        with store.edit():
            res = _sync(store, cfg)
        notify.search(cfg, r["found"])
        if res["failed"] or len(r["failed"]) > r["boards"]:       # single boards fail now and then; most of them, or the tracker, is news
            notify.send(cfg, "problems", "The search had problems", "\n".join([*res["failed"], *r["failed"]][:8]))
    if a.json:
        print(json.dumps({**r, "found": [{k: v for k, v in x.items() if not k.startswith("_")} for x in r["found"]]}, indent=1))
        return
    print(f"\nRead {r['boards']} boards and feeds in {r['seconds']} s: {r['listed']} open jobs listed, {r['new']} new to you."
          f"\nKept {r['keep']}, kept with something to check {r['review']}, dropped by your rules {r['drop']}."
          f"\nPassed over: {r['other_role']} other kinds of job, {r['elsewhere']} in other places, {r['too_old']} too old, {r['copies']} copies of one posting.")
    if r["waiting"] or r["no_text"]:
        print(f"{r['waiting']} new jobs wait for the next search to be read; {r['no_text']} gave no readable description.")
    if r["boards_later"]:
        print(f"{r['boards_later']} boards were left for the next search (time or rate limit). Run `tailorsmith search` again in 20 minutes or later to go on.")
    for p in r["failed"][:8]:
        print(f"  could not read: {p}")
    if len(r["failed"]) > 8:
        print(f"  ... and {len(r['failed']) - 8} more")
    new = sorted(r["found"], key=lambda x: -rank.rank(x, cfg))
    for x in new[: 40 if a.dry_run else 10]:
        print("  " + _line(x, cfg))
    if a.dry_run:
        print("\nDry run: nothing was saved.")
    else:
        print("\nTracker: " + ("; ".join(res["written"]) or "not written") + "\nNext: `tailorsmith prompt score` in your agent, or `tailorsmith list`.")


def c_add(a):
    from .search import add
    cfg = _config(a)
    store = Store(cfg)
    r = add(store, cfg, url=a.url or "", jd=read_text(a.jd) if a.jd else "", company=a.company, title=a.title, location=a.location)
    with store.edit():
        if a.pick:
            store.set_status(store.jobs[r["id"]], PICKED)
        _sync(store, cfg)
    print("Saved " + _line(store.jobs[r["id"]], cfg) + "".join(f"\n  check: {f}" for f in r["flags"]))


def c_list(a):
    cfg = _config(a)
    store = Store(cfg)
    if a.status:
        want = next((s for s in STATUSES if s.lower() == a.status.lower()), None) or sys.exit(f"Statuses: {', '.join(STATUSES)}")
        rows = [r for r in store.jobs.values() if r.get("status", NEW) == want and r.get("outcome") != "drop"]
    elif a.dropped:
        rows = [r for r in store.jobs.values() if r.get("outcome") == "drop"]
    else:
        rows = store.live() if a.all else rank.today(store, cfg)
    if a.all or a.status or a.dropped:
        rows = sorted(rows, key=lambda r: -rank.rank(r, cfg))
    rows = rows[: a.limit] if a.limit else rows
    if a.json:
        print(json.dumps(rows, indent=1))
        return
    for r in rows:
        print(_line(r, cfg) + (f"  because {r.get('rule')}: {r.get('evidence', '')[:120]}" if a.dropped else ""))
    print(f"\n{len(rows)} job(s)." if rows else "No jobs here yet. Run `tailorsmith search`.")


def c_show(a):
    cfg = _config(a)
    store = Store(cfg)
    r = store.get(a.job)
    if a.json:
        print(json.dumps({**r, "jd": store.jd(r["id"])}, indent=1))
        return
    print(_line(r, cfg) + f"\nLink: {r.get('url', '')}")
    for k, name in (("why", "Why"), ("gaps", "Gaps"), ("flags", "Check first"), ("rule", "Dropped by"), ("evidence", "Because"), ("notes", "Notes"), ("resume", "Resume"), ("match_before", "Match before"), ("match_after", "Match after")):
        if r.get(k) not in (None, "", []):
            print(f"{name}: {'; '.join(r[k]) if isinstance(r[k], list) else r[k]}")
    print("\n" + (store.jd(r["id"]) or "No description saved."))


def c_score(a):
    from . import score
    cfg = _config(a)
    store = Store(cfg)
    if not a.file:
        print(score.shortlist(store, cfg, a.limit))
        return
    with store.edit():
        msg = score.take(store, a.file)
        notify.scores(cfg, store)
        _sync(store, cfg)
    print(msg + f"\n{len(score.waiting(store, cfg))} job(s) still unscored.")
    if "NOT SAVED" in msg:
        return 1


# ---------------------------------------------------------------- your decisions
def _mark(status):
    def run(a):
        cfg = _config(a)
        store = Store(cfg)
        with store.edit():
            _sync(store, cfg)
            for ref in a.job:
                r = store.get(ref)
                if status == PICKED and r.get("outcome") == "drop":
                    from .sheets import restore
                    restore(store, r)
                if status == PICKED and r.get("status") in (TAILORED, "Applied", "Interview", "Offer") and not a.again:
                    raise SystemExit(f"{r['company']}, {r['title']} is already {r['status']}. Add --again to tailor it once more.")
                store.set_status(r, a.status if status is None else status)
                if getattr(a, "note", ""):
                    r["notes"] = "; ".join(x for x in [r.get("notes", ""), a.note] if x)
                print(_line(r, cfg))
            _sync(store, cfg)
    return run


def c_restore(a):
    from .sheets import restore
    cfg = _config(a)
    store = Store(cfg)
    with store.edit():
        for ref in a.job:
            r = store.get(ref)
            if r.get("outcome") == "drop":
                restore(store, r)
            print(_line(r, cfg))
        _sync(store, cfg)


def c_sync(a):
    cfg = _config(a)
    store = Store(cfg)
    with store.edit():
        r = _sync(store, cfg)
    print(f"{r['edits']} of your changes taken. Written: {'; '.join(r['written']) or 'nothing'}")
    return 1 if r["failed"] else 0


# ---------------------------------------------------------------- tailoring
def _next(store):
    picked = [r for r in store.live() if r.get("status") == PICKED and not r.get("closed")]
    return min(picked, key=lambda r: r.get("picked_at") or "") if picked else None


def _closed(r) -> str:
    """A light look at the job's page, so that nobody tailors for a job that is gone."""
    from .util import Http, HttpError
    if not str(r.get("url", "")).startswith("http"):
        return ""
    try:
        Http(timeout=15).request("GET", r["url"], retries=0)
    except HttpError as e:
        if getattr(e, "status", 0) in (404, 410):
            return f"the job's page is gone (HTTP {e.status})"
    except Exception:
        pass
    return ""


def c_next(a):
    cfg = _config(a)
    store = Store(cfg)
    _pull(store, cfg)
    r = _next(store)
    print(_line(r, cfg) if r else "NOTHING PICKED. Pick a job in the tracker (Tailor column) or with `tailorsmith pick <id>`.")
    return 0 if r else 1


def c_start(a):
    from .tailor import run
    cfg = _config(a)
    store = Store(cfg)
    ref = a.job
    if not ref:
        _pull(store, cfg)
        r = _next(store)
        if not r:
            raise SystemExit("Nothing is picked. Pick a job in the tracker (Tailor column) or with `tailorsmith pick <id>`.")
        ref = r["id"]
    r = store.get(ref)
    gone = "" if a.offline or r.get("status") == TAILORING else _closed(r)
    if gone and not a.force:
        with store.edit():
            r = store.jobs[r["id"]]
            r["closed"] = now_utc().isoformat(timespec="seconds")
            _sync(store, cfg)
        raise SystemExit(f"CLOSED {r['company']}, {r['title']}: {gone}. Add --force to tailor it anyway.")
    d = run.start(cfg, store, r["id"])
    with store.edit():
        _sync(store, cfg)
    print(f"RUN FOLDER {d}\nRead {d / 'job.md'} first: the job, your files, the labels of your resume and the keyword bank rows this job uses.")


def c_release(a):
    from .tailor import run
    cfg = _config(a)
    store = Store(cfg)
    r = run.release(cfg, store, a.job, a.reason, skip=a.skip)
    with store.edit():
        _sync(store, cfg)
    print(_line(r, cfg))


def c_resume(a):
    from .tailor import run
    cfg = _config(a)
    r = run.open_run(cfg, Store(cfg), a.job)
    if a.what == "try":
        if not a.file:
            raise SystemExit("Give the file with the wordings: tailorsmith resume try cands.txt")
        f = Path(a.file) if Path(a.file).exists() else r.p(a.file)
        if not f.exists():
            raise SystemExit(f"No file {a.file} here or in {r.dir}")
        print(run.cmd_try(r, f, accept=a.accept or a.build, together=a.together))
        if a.build:
            print(run.cmd_build(r))
    elif a.what == "build":
        print(run.cmd_build(r, full=a.full))
    elif a.what == "check":
        print(run.cmd_check(r, final=a.final))
    else:
        print({"match": run.cmd_match, "lines": run.cmd_lines, "review": run.cmd_review}[a.what](r))


def c_find(a):
    from .tailor import evidence
    cfg = _config(a)
    for p in a.pattern:
        print(f"## {p}\n{evidence.find(cfg, p, a.limit)}")


def c_finish(a):
    from .tailor import run
    cfg = _config(a)
    store = Store(cfg)
    r = run.finish(cfg, store, a.job, force=a.force)
    with store.edit():
        _sync(store, cfg)
    notify.resume(cfg, r["rec"], r["pdf"])
    print(f"DONE {r['rec']['company']}, {r['rec']['title']}: keyword match {r['rec']['match_before']}% before, {r['rec']['match_after']}% after\nResume: {r['pdf']}\nReview: {r['folder'] / 'review.md'}\n{r['bank']}")


# ---------------------------------------------------------------- optional extras
def c_extras(a):
    from . import extras
    cfg = _config(a)
    if not a.test:
        print(extras.show(cfg))
        return 0
    text, bad = extras.test(cfg)
    print(text)
    return 1 if bad else 0


def c_applied(a):
    from . import inbox
    cfg = _config(a)
    store = Store(cfg)
    messages = inbox.fetch(cfg, a.days)
    with store.edit():
        _sync(store, cfg)
        lines = inbox.run(store, messages, a.save)
        if a.save:
            _sync(store, cfg)
    print("\n".join(lines) or "No new application confirmations.")
    if lines and not a.save:
        print("\nNothing was changed. Add --save to set the clear ones to Applied.")


# ---------------------------------------------------------------- with an agent
def c_run(a):
    from . import agent
    cfg = _config(a)
    if a.step != "tailor":
        return agent.run(cfg, a.step)
    store = Store(cfg)
    _pull(store, cfg)
    jobs = [store.get(j)["id"] for j in a.job]
    if not jobs:
        waiting = sorted((r for r in store.live() if r.get("status") == PICKED and not r.get("closed")), key=lambda r: r.get("picked_at") or "")
        jobs = [r["id"] for r in (waiting[: a.limit] if a.limit else waiting)]
    if not jobs:
        print("Nothing is picked.")
        return 0
    return _tailor_each(cfg, store, jobs)


def _tailor_each(cfg, store, jobs) -> int:
    """One agent run per job: a fresh context for each keeps every run cheap and stops one job's facts from leaking into another."""
    from . import agent
    failed = 0
    for jid in jobs:
        code = agent.run(cfg, "tailor", jid)
        r = store.load().get(jid)
        if r.get("status") == TAILORED:
            print(f"DONE {r['company']}, {r['title']}: {r.get('match_before')}% to {r.get('match_after')}%  {r.get('resume', '')}")
        else:
            failed += 1
            notify.send(cfg, "problems", f"Not finished: {r['company']}, {r['title']}", f"The agent stopped before the resume was saved (exit code {code}). Run it again to carry on.")
            print(f"NOT FINISHED {r['company']}, {r['title']} (status {r.get('status')}, agent exit code {code}). The log is in {cfg.data / 'logs'}. Run it again to carry on.")
    return 1 if failed else 0


def c_daily(a):
    """search, score, pick the best (only if tailoring.auto is on), tailor what is picked"""
    from . import agent, score
    cfg = _config(a)
    a.full, a.only, a.dry_run, a.max_minutes, a.json = False, None, False, None, False
    c_search(a)
    if cfg.extras["mark_applied"]:
        a.days, a.save = 14, True
        try:
            c_applied(a)
        except SystemExit as e:
            notify.send(cfg, "problems", "Your inbox could not be read", str(e))
            print(f"WARNING {e}")
    if not cfg.agent["command"]:
        print("\nagent.command is empty in config.yaml, so scoring and tailoring wait for you.")
        return 0
    store = Store(cfg)
    if score.waiting(store, cfg):
        agent.run(cfg, "score")
    store.load()
    auto = cfg.tailoring["auto"]
    if auto["enabled"]:
        with store.edit():
            day = now_utc() - dt.timedelta(hours=24)
            used = sum(1 for r in store.jobs.values() if r.get("auto") and (parse_time(r.get("picked_at")) or day) > day)
            best = [r for r in store.live() if r.get("status", NEW) == NEW and not r.get("closed") and (r.get("score") or 0) >= float(auto["min_score"])
                    and rank.fresh_enough(r, cfg.tracker["today_max_age_days"])]
            for r in sorted(best, key=lambda r: -rank.rank(r, cfg))[: max(0, int(auto["per_day"]) - used)]:
                store.set_status(r, PICKED)
                r["auto"] = True
                print(f"Picked by itself: {_line(r, cfg)}")
            _sync(store, cfg)
    jobs = [r["id"] for r in sorted((r for r in store.live() if r.get("status") == PICKED and not r.get("closed")), key=lambda r: r.get("picked_at") or "")]
    return _tailor_each(cfg, store, jobs) if jobs else 0


# ---------------------------------------------------------------- arguments
def parser() -> argparse.ArgumentParser:
    P = argparse.ArgumentParser(prog="tailorsmith", description=TOP, formatter_class=argparse.RawDescriptionHelpFormatter)
    P.add_argument("--version", action="version", version=__version__)
    P.add_argument("--config", help="config.yaml or the folder that holds it (default: found from the current folder, or TAILORSMITH_CONFIG)")
    S = P.add_subparsers(dest="cmd", required=True, metavar="command")

    def add(name, fn, about, *args):
        p = S.add_parser(name, help=about, description=about)
        p.set_defaults(fn=fn)
        for names, kw in args:
            p.add_argument(*([names] if isinstance(names, str) else names), **kw)
        return p
    flag = {"action": "store_true"}
    many = ("job", {"nargs": "+", "help": "job id, or a unique part of its id, company and title"})
    one = ("--job", {"default": "", "help": "job id (default: the run in progress)"})
    js = ("--json", {**flag, "help": "print JSON"})

    add("init", c_init, "create your workspace folder with config.yaml and the files to fill in", ("folder", {"nargs": "?", "default": "workspace"}))
    add("doctor", c_doctor, "check that everything is ready")
    add("prompt", c_prompt, "print a prompt for your agent, with your own paths filled in", ("step", {"choices": ["setup", "score", "tailor"]}))
    add("search", c_search, "find new jobs and update the tracker", ("--full", {**flag, "help": "read every page of every board (slow; finds closed jobs)"}),
        ("--only", {"nargs": "+", "metavar": "COMPANY", "help": "only these companies"}), ("--dry-run", {**flag, "help": "show what would be kept, save nothing"}),
        ("--max-minutes", {"type": float, "help": "time limit for this run"}), js)
    add("add", c_add, "add one job you found yourself", ("url", {"nargs": "?"}), ("--jd", {"help": "text file with the job description"}), ("--company", {"default": ""}), ("--title", {"default": ""}),
        ("--location", {"default": ""}), ("--pick", {**flag, "help": "pick it for tailoring right away"}))
    add("list", c_list, "today's short list", ("--all", {**flag, "help": "every job that passed your filters"}), ("--status", {"help": "only jobs with this status"}),
        ("--dropped", {**flag, "help": "jobs your rules dropped, and why"}), ("--limit", {"type": int}), js)
    add("show", c_show, "one job with its full description", ("job", {}), js)
    add("score", c_score, "print the jobs to score, or save scores from a JSON file", ("file", {"nargs": "?"}), ("--limit", {"type": int, "help": "how many jobs to print"}))
    add("pick", _mark(PICKED), "pick jobs for tailoring", many, ("--again", {**flag, "help": "also when it was tailored before"}))
    add("skip", _mark(SKIPPED), "hide jobs you do not want", many, ("--note", {"default": ""}))
    add("mark", _mark(None), "set a status yourself, for example: tailorsmith mark Applied <id>", ("status", {"choices": STATUSES}), many, ("--note", {"default": ""}))
    add("restore", c_restore, "bring back jobs your rules dropped", many)
    add("sync", c_sync, "take your changes from the tracker and write it again")
    add("next", c_next, "the next picked job")
    add("start", c_start, "begin tailoring: makes the run folder (default: the next picked job)", ("job", {"nargs": "?", "default": ""}), ("--force", {**flag, "help": "also when the job's page is gone"}),
        ("--offline", {**flag, "help": "do not look at the job's page"}))
    add("resume", c_resume, "work on the page of the run in progress: match, lines, try, build, check, review", ("what", {"choices": ["match", "lines", "try", "build", "check", "review"]}),
        ("file", {"nargs": "?", "help": "try: the file with the wordings"}), one, ("--accept", {**flag, "help": "try: keep the first wording that fits for each part"}),
        ("--build", {**flag, "help": "try: --accept, then build the page"}), ("--together", {**flag, "help": "try: test all wordings on one page"}),
        ("--full", {**flag, "help": "build: print the length of every part"}), ("--final", {**flag, "help": "check: with the ledger and the sentences to read"}))
    add("find", c_find, "search your bullets, declarations and context files", ("pattern", {"nargs": "+", "help": "words or regular expressions"}), ("--limit", {"type": int, "default": 12}))
    add("finish", c_finish, "check, make the PDF, save everything in the output folder", ("job", {"nargs": "?", "default": ""}), ("--force", {**flag, "help": "save it with open flags"}))
    add("release", c_release, "stop a run without a resume", ("job", {}), ("reason", {}), ("--skip", {**flag, "help": "and do not offer the job again"}))
    add("board", c_board, "find the settings entry for a company's careers page", ("url", {}), ("--name", {"default": "Company"}))
    add("run", c_run, "let your agent do a step (needs agent.command)", ("step", {"choices": ["setup", "score", "tailor"]}), ("job", {"nargs": "*", "help": "tailor: these jobs (default: every picked one)"}), ("--limit", {"type": int}))
    add("extras", c_extras, "the optional services: which are on, what each one adds", ("--test", {**flag, "help": "try every one that is on, and send yourself a test alert"}))
    add("applied", c_applied, "find application confirmations in your inbox (optional, needs the email keys)", ("--save", {**flag, "help": "set the clear matches to Applied"}),
        ("--days", {"type": int, "default": 30, "help": "how far back to look (default 30)"}))
    add("daily", c_daily, "search, score, then tailor every picked job (for a daily schedule)")
    return P


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")       # a Windows console may not know every character of a job title
    a = parser().parse_args(argv)
    try:
        return a.fn(a) or 0
    except KeyboardInterrupt:
        log("Stopped.")
        return 130
    except BrokenPipeError:
        return 0
    except SystemExit as e:
        if isinstance(e.code, str):
            print(f"ERROR {e.code}", file=sys.stderr)
            return 1
        raise
