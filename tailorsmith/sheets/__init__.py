"""The tracker tables (Today, Jobs, Applied, Dropped) and the two-way sync with Excel and Google Sheets.

You own four columns: Tailor, Status, Notes and Restore. Everything else is rewritten from the data folder. What was last written
to each file is remembered, so a cell that differs from it is your edit, and an old copy of a file can never undo a newer change.
"""
from __future__ import annotations

from .. import rank
from ..store import AFTER_APPLY, NEW, PICKED, SKIPPED, STATUSES
from ..util import log, now_utc

MAIN = ["Tailor", "Status", "Score", "Est. match %", "Company", "Title", "Location", "Posted", "Check first", "Why", "Link", "Resume", "Match after", "Notes", "Job ID"]
COLUMNS = {
    "Today": MAIN,
    "Jobs": MAIN,
    "Applied": ["Status", "Company", "Title", "Location", "Applied on", "Link", "Resume", "Match after", "Notes", "Job ID"],
    "Dropped": ["Restore", "Company", "Title", "Location", "Rule", "Because", "Posted", "Link", "Job ID"],
}
WIDTH = {"Tailor": 8, "Restore": 9, "Status": 11, "Score": 7, "Est. match %": 12, "Company": 20, "Title": 46, "Location": 28, "Posted": 12, "Applied on": 12, "Check first": 50,
         "Why": 60, "Link": 8, "Resume": 34, "Match after": 12, "Notes": 34, "Job ID": 26, "Rule": 13, "Because": 80}
BOXES, DROPPED_ROWS = ("Tailor", "Restore"), 1500
TRUE = {"true", "x", "yes", "y", "1", "\u2713", "\u2714", "tailor", "restore"}


def ticked(v) -> bool:
    return v is True or str(v).strip().lower() in TRUE


def _row(r: dict, cfg, now) -> dict:
    flags = [f for f in r.get("flags") or []]
    if r.get("closed"):
        flags.insert(0, "CLOSED on the company's site")
    why = r.get("why", "")
    if r.get("gaps"):
        why += ("  Gaps: " if why else "Gaps: ") + "; ".join(r["gaps"])
    return {"Tailor": r.get("status") == PICKED, "Restore": False, "Status": r.get("status", NEW), "Score": r.get("score"), "Est. match %": r.get("est"),
            "Company": r["company"], "Title": r["title"], "Location": "; ".join(r.get("locations") or [])[:200],
            "Posted": "unknown" if r.get("undated") and not r.get("posted") else (r.get("posted") or r.get("first_seen") or "")[:10],
            "Check first": "; ".join(flags)[:600], "Why": why[:600], "Link": r.get("url", ""), "Resume": r.get("resume", ""),
            "Match after": f"{r['match_after']}%" if r.get("match_after") is not None else "", "Notes": r.get("notes", ""), "Job ID": r["id"],
            "Applied on": (r.get("applied_at") or "")[:10], "Rule": r.get("rule", ""), "Because": r.get("evidence", "")}


def tables(store, cfg) -> dict[str, list[dict]]:
    now = now_utc()
    live = [r for r in store.live() if r.get("status", NEW) not in AFTER_APPLY]
    done = [r for r in store.jobs.values() if r.get("status") in AFTER_APPLY]
    drop = [r for r in store.jobs.values() if r.get("outcome") == "drop" and r.get("status", NEW) not in AFTER_APPLY]
    live.sort(key=lambda r: (bool(r.get("closed")), r.get("status") == SKIPPED, -rank.rank(r, cfg, now), r["company"], r["id"]))
    done.sort(key=lambda r: r.get("applied_at") or "", reverse=True)
    drop.sort(key=lambda r: r.get("first_seen") or "", reverse=True)
    rows = {"Today": rank.today(store, cfg, now), "Jobs": live, "Applied": done, "Dropped": drop[:DROPPED_ROWS]}
    return {tab: [_row(r, cfg, now) for r in rs] for tab, rs in rows.items()}


def restore(store, rec):
    rec.update(outcome="review", restored=True)
    rec["flags"] = [f"you restored it (was dropped for {rec.pop('rule', 'a rule')}: \"{rec.pop('evidence', '')[:160]}\")", *(rec.get("flags") or [])]


def take_edits(store, name: str, tabs: dict[str, list[dict]]) -> int:
    """Apply what the user changed in one file since it was last written."""
    last, n, done = store.state["synced"].get(name) or {}, 0, set()
    for tab in ("Today", "Jobs", "Applied", "Dropped"):
        for row in tabs.get(tab) or []:
            jid = str(row.get("Job ID") or "").strip().lstrip("'")
            rec, was = store.jobs.get(jid), last.get(jid)
            if not rec or was is None:
                continue
            if tab == "Dropped":
                if ticked(row.get("Restore")) and rec.get("outcome") == "drop":
                    restore(store, rec)
                    n += 1
                continue
            status = next((s for s in STATUSES if s.lower() == str(row.get("Status") or "").strip().lower()), None)
            if status and status != was["status"] and (jid, "status") not in done:
                store.set_status(rec, status)
                done.add((jid, "status"))
                n += 1
            elif "Tailor" in row and ticked(row["Tailor"]) != (was["status"] == PICKED) and (jid, "status") not in done:
                if ticked(row["Tailor"]) and rec.get("status", NEW) in (NEW, SKIPPED):
                    store.set_status(rec, PICKED)
                elif not ticked(row["Tailor"]) and rec.get("status") == PICKED:
                    store.set_status(rec, NEW)
                else:
                    continue
                done.add((jid, "status"))
                n += 1
            notes = str(row.get("Notes") or "").strip().lstrip("'")
            if "Notes" in row and notes != was["notes"] and (jid, "notes") not in done:
                rec["notes"] = notes
                done.add((jid, "notes"))
                n += 1
    return n


def backends(cfg) -> list:
    out = []
    if cfg.excel:
        from .excel import Excel
        out.append(Excel(cfg))
    if cfg.tracker["google_sheet"]["enabled"]:
        from .google import GoogleSheet
        out.append(GoogleSheet(cfg))
    return out


def sync(store, cfg, quiet=False) -> dict:
    """Read your edits from every file, then write every file. Call it inside store.edit(). A file that fails never stops the others."""
    bs, res = backends(cfg), {"edits": 0, "written": [], "failed": []}
    ready = []
    for b in bs:
        try:
            res["edits"] += take_edits(store, b.name, b.read())
            ready.append(b)
        except Exception as e:
            res["failed"].append(f"{b.label}: could not be read ({type(e).__name__}: {str(e)[:200]}); it was left as it is")
    t = tables(store, cfg)
    now_values = {r["Job ID"]: {"status": r["Status"], "notes": r["Notes"]} for rows in t.values() for r in rows}
    for b in ready:
        try:
            b.write(t)
            store.state["synced"][b.name] = now_values
            res["written"].append(b.label)
        except Exception as e:
            res["failed"].append(f"{b.label}: {getattr(e, 'hint', '') or f'could not be written ({type(e).__name__}: {str(e)[:200]})'}")
    if not quiet:
        if res["edits"]:
            log(f"Took {res['edits']} changes you made in the tracker.")
        for f in res["failed"]:
            log(f"WARNING {f}")
    return res
