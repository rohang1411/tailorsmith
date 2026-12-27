"""One tailoring run: the folder an agent works in, the resume commands, and the finished files.

data/runs/<job id>/   job.md  jd.txt  keywords.json  edits.txt  resume.tex  draft.md  review.md  check.json
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..store import NEW, PICKED, SKIPPED, TAILORED, TAILORING
from ..util import iso, load_json, now_utc, parse_time, read_text, safe_name, save_json, write_text
from . import latex
from .check import Check, Page, coverage, load_keywords
from .keywords import bank_hits, bank_rows, has, update_bank


class Run:
    def __init__(self, cfg, folder: Path):
        self.cfg, self.dir = cfg, folder
        self.job = load_json(folder / "job.json", {})
        if not self.job:
            raise SystemExit(f"{folder} is not a run folder. Run `tailorsmith start <job id>` first.")

    def p(self, name) -> Path:
        return self.dir / name

    @property
    def jd(self) -> str:
        return read_text(self.p("jd.txt"))

    @property
    def master(self) -> str:
        return read_text(self.cfg.master_resume)

    def tex(self) -> str:
        return read_text(self.p("resume.tex")) if self.p("resume.tex").exists() else self.master


def folder_of(cfg, jid: str) -> Path:
    return cfg.data / "runs" / re.sub(r"[^\w.-]+", "_", jid)[:100]


def open_run(cfg, store, ref: str = "") -> Run:
    """The run named, else the one the current folder belongs to, else the only one in progress."""
    if ref:
        return Run(cfg, folder_of(cfg, store.get(ref)["id"]))
    if (Path.cwd() / "job.json").exists():
        return Run(cfg, Path.cwd())
    going = [r for r in store.jobs.values() if r.get("status") == TAILORING]
    if len(going) != 1:
        raise SystemExit("No run in progress. Start one with `tailorsmith start <job id>`." if not going else
                         "Several runs are in progress. Add --job <id>:\n" + "\n".join(f"  {r['id']}  {r['company']}, {r['title']}" for r in going))
    return Run(cfg, folder_of(cfg, going[0]["id"]))


# ---------------------------------------------------------------- start, finish, release
def start(cfg, store, ref: str) -> Path:
    rec = store.get(ref)
    d = folder_of(cfg, rec["id"])
    if rec.get("status") == TAILORING and (d / "job.json").exists() and (now_utc() - (parse_time(rec.get("claimed_at")) or now_utc())).total_seconds() < 6 * 3600 and rec.get("claimed_at"):
        print("This job is already in progress; carrying on in its folder.")
        return d
    if rec.get("status") in ("Applied", "Interview", "Offer", "Rejected"):
        raise SystemExit(f"{rec['company']}, {rec['title']} is already marked {rec['status']}.")
    jd = store.jd(rec["id"])
    if len(jd) < 200:
        raise SystemExit(f"There is no job description for this one yet. Copy it from {rec.get('url', 'the posting')} into a file and run:\n"
                         f"  tailorsmith add \"{rec.get('url', '')}\" --jd job.txt --company \"{rec['company']}\" --title \"{rec['title']}\"")
    if not cfg.master_resume.is_file():
        raise SystemExit(f"Your master resume is missing: {cfg.master_resume}. The setup prompt (`tailorsmith prompt setup`) creates it.")
    d.mkdir(parents=True, exist_ok=True)
    write_text(d / "jd.txt", jd)
    save_json(d / "job.json", {k: rec.get(k) for k in ("id", "company", "title", "url", "locations", "posted", "flags", "score", "why", "gaps")})
    own = [cfg.master_resume, cfg.declarations, cfg.match_profile, cfg.keyword_bank]
    files = "\n".join(f"- {p}" for p in own if p.exists()) + "\n" + "\n".join(f"- {p}" for p in cfg.bullet_files)
    hits = bank_hits(bank_rows(cfg.keyword_bank), jd)
    cut = lambda s, n: s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "..."
    table = "\n".join(f"| {r['kw']} ({f}) | {r['status']} | {cut(r['home'], 90)} | {cut(r['wording'], 120)} | {cut(r['limits'], 140)} |" for r, f in hits)
    write_text(d / "job.md", f"# {rec['title']}, {rec['company']}\n\n- Id: {rec['id']}\n- Link: {rec.get('url', '')}\n- Location: {'; '.join(rec.get('locations') or [])}\n"
               f"- Posted: {(rec.get('posted') or 'unknown')[:10]}\n- Match score: {rec.get('score') or 'not scored'}. {rec.get('why', '')}\n"
               + "".join(f"- Check by hand: {f}\n" for f in rec.get("flags") or [])
               + f"\n## Your files\n\n{files}\n- Context folders: {', '.join(str(p) for p in cfg.context)}\n"
               + "\n## Units of the master resume (labels for edits.txt)\n\n" + "\n".join(f"- {u.label}: {u.text}" for u in Page(read_text(cfg.master_resume)).units)
               + f"\n\n## Keyword bank rows this job uses ({len(hits)})\n\n" + (f"| Keyword (job's form) | Status | Home | Wording that worked | Limits |\n|---|---|---|---|---|\n{table}\n" if hits else "None yet: the bank fills up as you tailor.\n")
               + f"\n## Job description\n\n{jd}\n")
    with store.edit():
        rec = store.jobs[rec["id"]]
        rec["before_run"] = rec["status"] if rec.get("status", NEW) != TAILORING else rec.get("before_run", PICKED)
        store.set_status(rec, TAILORING)
        rec["claimed_at"] = iso(now_utc())
    return d


def release(cfg, store, ref: str, reason: str, skip=False):
    with store.edit():
        rec = store.get(ref)
        if rec.get("status") != TAILORING:
            raise SystemExit(f"{rec['company']}, {rec['title']} is not in progress (status {rec.get('status', NEW)}).")
        store.set_status(rec, SKIPPED if skip else rec.pop("before_run", PICKED))
        rec.pop("claimed_at", None)
        rec["notes"] = "; ".join(x for x in [rec.get("notes", ""), f"not tailored: {reason}"] if x)
    return rec


def output_folder(cfg, rec: dict) -> Path:
    v = {"company": safe_name(rec["company"], 60), "title": safe_name(rec["title"], 90), "id": safe_name(rec["id"], 40), "date": datetime.date.today().isoformat()}
    try:
        rel = cfg.tailoring["folder"].format(**v)
    except (KeyError, IndexError, ValueError) as e:
        raise SystemExit(f"config.yaml: tailoring.folder can use {{company}}, {{title}}, {{id}} and {{date}} ({e})")
    parts = [safe_name(p, 120) for p in re.split(r"[\\/]+", rel) if p.strip(". ")]
    return cfg.output.joinpath(*parts)


def person(tex: str) -> str:
    """The name at the top of the resume, for the file name."""
    m = re.search(r"\\begin\{center\}(.*?)\\end\{center\}", latex.no_comments(tex), re.S)
    name = latex.plain(re.split(r"\\\\|\n\s*\\small|\\vspace", m.group(1).strip())[0]) if m else ""
    return safe_name(re.sub(r"[^\w .'-]", "", name), 50).replace(" ", "_") if name else "Resume"


def finish(cfg, store, ref: str = "", force=False) -> dict:
    """Check once more, make the PDF, save everything in the output folder, and teach the keyword bank."""
    run = open_run(cfg, store, ref)
    for f in ("resume.tex", "keywords.json", "review.md"):
        if not run.p(f).exists():
            raise SystemExit(f"{run.p(f)} is missing. The steps are in `tailorsmith prompt tailor`.")
    tex = run.tex()
    c = _checked(run, tex)
    if c["flags"] and not force:
        raise SystemExit(f"The page still has {len(c['flags'])} flag(s). Run `tailorsmith resume check`, clear them, then finish. (--force saves it anyway.)\n- " + "\n- ".join(c["flags"][:12]))
    rec = store.get(run.job["id"])
    out = output_folder(cfg, rec)
    out.mkdir(parents=True, exist_ok=True)
    name = safe_name(cfg.tailoring["file_name"].format(name=person(tex), company=safe_name(rec["company"], 40).replace(" ", "_"), title=safe_name(rec["title"], 60).replace(" ", "_")), 120)
    if (out / f"{name}.tex").exists() and read_text(out / f"{name}.tex") != tex:      # never overwrite a page you may have edited or sent
        k = next(i for i in range(1, 1000) if not (out / f"earlier_{i}").exists())
        (out / f"earlier_{k}").mkdir()
        for f in [p for p in out.iterdir() if p.is_file()]:
            shutil.move(str(f), out / f"earlier_{k}" / f.name)
    pdf = latex.compile_pdf(tex, out / f"{name}.pdf", cfg.master_resume.parent)
    write_text(out / f"{name}.tex", tex)
    for f in ("review.md", "jd.txt"):
        shutil.copyfile(run.p(f), out / f)
    msg = update_bank(cfg.keyword_bank, c["results"], rec["company"])
    with store.edit():
        rec = store.jobs[rec["id"]]
        store.set_status(rec, TAILORED)
        for k in ("before_run", "claimed_at"):
            rec.pop(k, None)
        rec.update(tailored_at=iso(now_utc()), match_before=c["before"], match_after=c["after"], resume=str(pdf))
        if c["flags"]:
            rec["flags"] = [f"saved with {len(c['flags'])} open flag(s) on the resume", *[f for f in rec.get("flags", []) if "open flag" not in f]]
    return {"rec": rec, "folder": out, "pdf": pdf, "bank": msg, "flags": c["flags"]}


# ---------------------------------------------------------------- the resume commands
def _key(run, tex) -> str:
    h = hashlib.sha256()
    for part in (tex, read_text(run.p("keywords.json")), run.jd, run.master, json.dumps(run.cfg.tailoring, sort_keys=True, default=str)):
        h.update(part.encode())
    return h.hexdigest()


def _checked(run, tex) -> dict:
    """The check result, from the last run when nothing changed since."""
    key, old = _key(run, tex), load_json(run.p("check.json"), {})
    if old.get("key") == key:
        return old
    c = Check(run.cfg, tex, load_keywords(run.p("keywords.json")), run.jd).run()
    res = {"key": key, "flags": c.flags, "before": c.before, "after": c.after, "sections": c.sections(), "text": c.text(), "final": c.text(final=True),
           "results": [{k: v for k, v in r.items() if k != "row"} for r in c.results]}
    save_json(run.p("check.json"), res)
    return res


def cmd_match(run) -> str:
    ks = load_keywords(run.p("keywords.json"))
    m = Page(run.master)
    miss = [k for k in ks if k["tier"] != "C" and not m.where(k)[0]]
    return (f"The master resume shows {coverage(m, ks)}% of {sum(k['tier'] != 'C' for k in ks)} scored keywords.\nNot on it: "
            + ", ".join(f"{k['kw']}{' (HIGH)' if k['prio'] == 'HIGH' else ''}" for k in miss))


def cmd_build(run, full=False) -> str:
    edits = latex.merged(latex.parse_edits(run.p("edits.txt")))
    try:
        t = latex.build(run.master, edits)
        write_text(run.p("resume.tex"), t)
        return f"Built {run.p('resume.tex')} from {len(edits)} edit(s).\n" + latex.report(latex.measure(t, run.cfg), full)
    except (latex.EditError, latex.CompileError) as e:
        raise SystemExit(f"ERROR {e}")


def cmd_lines(run) -> str:
    try:
        return latex.report(latex.measure(run.tex(), run.cfg))
    except latex.CompileError as e:
        raise SystemExit(f"ERROR {e}")


def cmd_try(run, path, accept=False, together=False) -> str:
    """Print each candidate wording on top of the current edits. With accept, the first one that fits for each unit goes into edits.txt."""
    cands = latex.parse_edits(path)
    if not cands:
        raise SystemExit(f"{path} holds no lines of the form `label ::: new LaTeX`")
    base = latex.merged(latex.parse_edits(run.p("edits.txt")))
    kf = run.p("keywords.json")
    ks = load_keywords(kf) if kf.exists() else []
    now = {u.label: u.text for u in Page(latex.build(run.master, base)).units}
    keep = [f for k in ks for f in [k["kw"], *(k.get("alts") or [])]]

    def trial(edits):
        try:
            return latex.measure(latex.build(run.master, latex.merged([*base, *edits])), run.cfg, passes=1)
        except (latex.EditError, latex.CompileError) as e:
            return str(e)

    def line(label, new, M) -> tuple[bool, str]:
        if isinstance(M, str):
            return False, f"ERROR {label}: {M}"
        fl, at = latex.page_flags(M), latex.page_label(label, new, latex.merged([*base, (label, new)]))
        u = next((x for x in M["units"] if x["label"] == at), None)
        t = f"{'FAIL' if fl else 'OK  '} {label}: " + (f"{u['n']} line(s), {u['chars']} chars" + (f", room for ~{u['room']} more" if u["room"] and not fl else "") + "; " if u else "") + f"{M['spare']:.0f} pt spare"
        if ks and not label.startswith(("after ", "remove ", "replace ", "uncomment ")):
            a, b = now.get(at, ""), latex.plain(new)
            g, lost = [k["kw"] for k in ks if has(k, b) and not has(k, a)], [k["kw"] for k in ks if has(k, a) and not has(k, b)]
            t += (f" | gains {', '.join(g)}" if g else "") + (f" | LOSES {', '.join(lost)}" if lost else "")
        return not fl, t + "".join("\n       " + x for x in fl)

    out, took = [], []
    if together:
        M = trial(cands)
        ok = not isinstance(M, str) and not latex.page_flags(M)
        out.append(M if isinstance(M, str) else "TOGETHER " + ("OK" if ok else "FAIL") + "\n" + latex.report(M, full=False))
        took = cands if ok else []
    else:
        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 2)) as ex:
            Ms = list(ex.map(lambda c: trial([c]), cands))
        done = set()
        for (label, new), M in zip(cands, Ms):
            ok, t = line(label, new, M)
            out.append(t)
            if ok and label not in done:
                took.append((label, new))
                done.add(label)
            elif not ok and not isinstance(M, str) and not label.startswith(("after ", "remove ", "replace ", "uncomment ")):
                for shorter, gone in list(latex.trims(new, keep))[-1:]:         # the shortest safe trim, compiled like the rest
                    ok2, t2 = line(label, shorter, trial([(label, shorter)]))
                    out.append(f"  without \"{', '.join(gone)}\": {t2}" + (f"\n  wording: {shorter}" if ok2 else ""))
                    if ok2 and label not in done:
                        took.append((label, shorter))
                        done.add(label)
    if accept and took:
        with open(run.p("edits.txt"), "a", encoding="utf-8", newline="\n") as f:
            f.writelines(f"{a} ::: {b}\n" for a, b in took)
    if accept:
        out.append("Accepted into edits.txt: " + ("; ".join(a for a, _ in took) or "nothing") + (". Run `tailorsmith resume build` next." if took else ""))
    return "\n".join(out)


def cmd_check(run, final=False) -> str:
    if not run.p("resume.tex").exists():
        raise SystemExit("Run `tailorsmith resume build` first.")
    try:
        c = _checked(run, run.tex())
    except latex.CompileError as e:
        raise SystemExit(f"ERROR {e}")
    return c["final" if final else "text"]


def cmd_review(run) -> str:
    """draft.md with its {{PLACEHOLDERS}} filled from the last check, written to review.md."""
    if not run.p("draft.md").exists():
        raise SystemExit(f"{run.p('draft.md')} is missing (step 8 of the tailor prompt)")
    c, pg = _checked(run, run.tex()), Page(run.tex())
    units = {u.label: u for u in pg.units}
    sec = {**c["sections"], "FLAGS": "\n".join("- " + f for f in c["flags"]) or "None"}
    bad = []

    def fill(m):
        key = m.group(1).strip()
        if key.upper().startswith("UNIT:"):
            u = units.get(key[5:].strip())
            return f"```latex\n{pg.s[u.a:u.b].strip()}\n```" if u else bad.append(key) or ""
        if key.upper() not in sec:
            return bad.append(key) or ""
        return sec[key.upper()] or "\x00"
    text = re.sub(r"\{\{(.+?)\}\}", fill, read_text(run.p("draft.md")))
    text = re.sub(r"(?m)^#+ [^\n]*\n(?:[ \t]*\n)*\x00[ \t]*\n?", "", text).replace("\x00", "")       # a heading with nothing under it goes too
    if bad:
        raise SystemExit(f"Unknown placeholders in draft.md: {', '.join(bad)}. Known: {', '.join(sec)}, UNIT: <label>")
    write_text(run.p("review.md"), re.sub(r"\n{3,}", "\n\n", text))
    return f"Wrote {run.p('review.md')}"
