"""Everything the kit remembers, as plain files in the data folder.

    jobs.json    every job that reached the filters, by id (kept, dropped, picked, tailored, applied)
    seen.json    ids that never need another look (another kind of job, too old, another country), with the day they were last listed
    state.json   when each board was read, and what was last written to Excel and the Google Sheet
    jds/         the text of each job description
"""
from __future__ import annotations

import os
import re
import time
from contextlib import contextmanager
from pathlib import Path

from .util import iso, load_json, now_utc, parse_time, read_text, save_json, write_text

NEW, PICKED, TAILORING, TAILORED, APPLIED, SKIPPED = "New", "Picked", "Tailoring", "Tailored", "Applied", "Skipped"
STATUSES = [NEW, PICKED, TAILORING, TAILORED, APPLIED, "Interview", "Offer", "Rejected", SKIPPED]
AFTER_APPLY = {APPLIED, "Interview", "Offer", "Rejected"}


class Store:
    def __init__(self, cfg):
        self.dir = Path(cfg.data)
        self.load()

    def load(self):
        self.jobs: dict = load_json(self.dir / "jobs.json", {})
        self.seen: dict = load_json(self.dir / "seen.json", {})
        self.state: dict = load_json(self.dir / "state.json", {})
        self.state.setdefault("boards", {})
        self.state.setdefault("synced", {})
        return self

    def save(self):
        save_json(self.dir / "jobs.json", self.jobs, backup=True)
        save_json(self.dir / "seen.json", self.seen, indent=0)
        save_json(self.dir / "state.json", self.state)

    @contextmanager
    def edit(self, wait: float = 90):
        """Load, change, save, with a lock so that two commands never write at the same time."""
        self.dir.mkdir(parents=True, exist_ok=True)
        lock, t0 = self.dir / ".lock", time.time()
        while True:
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                break
            except FileExistsError:
                try:
                    stale = time.time() - lock.stat().st_mtime > 600     # left behind by a command that was killed
                except FileNotFoundError:
                    continue
                if stale:
                    lock.unlink(missing_ok=True)
                    continue
                if time.time() - t0 > wait:
                    raise SystemExit(f"Another tailorsmith command is still writing ({lock}). Try again in a minute, or delete that file if nothing is running.")
                time.sleep(0.3)
        try:
            self.load()
            yield self
            self.save()
        finally:
            lock.unlink(missing_ok=True)

    # ---- job text
    def jd_path(self, jid: str) -> Path:
        return self.dir / "jds" / (re.sub(r"[^\w.-]+", "_", jid)[:120] + ".txt")

    def jd(self, jid: str) -> str:
        p = self.jd_path(jid)
        return read_text(p) if p.exists() else ""

    def write_jd(self, jid: str, text: str):
        write_text(self.jd_path(jid), text.strip() + "\n")

    # ---- lookups
    def known(self) -> set:
        return set(self.jobs) | set(self.seen)

    def get(self, ref: str) -> dict:
        """A job by its id, a unique part of its id, its link, or a unique "company title" text."""
        ref = ref.strip()
        if ref in self.jobs:
            return self.jobs[ref]
        low = ref.lower()
        for test in (lambda r: low in r["id"].lower(), lambda r: low == (r.get("url") or "").lower(),
                     lambda r: all(w in f"{r['company']} {r['title']}".lower() for w in low.split())):
            hits = [r for r in self.jobs.values() if test(r)]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                raise SystemExit(f"{ref!r} fits {len(hits)} jobs. Use one of these ids:\n" + "\n".join(f"  {r['id']}  {r['company']}, {r['title']}" for r in hits[:15]))
        raise SystemExit(f"No job matches {ref!r}. `tailorsmith list --all` shows the ids.")

    def live(self):
        """Jobs that passed the filters."""
        return [r for r in self.jobs.values() if r.get("outcome") in ("keep", "review")]

    # ---- status
    def set_status(self, rec: dict, status: str):
        if status not in STATUSES:
            raise SystemExit(f"Unknown status {status!r}. Use one of: {', '.join(STATUSES)}")
        if rec.get("status", NEW) == status:
            return
        now = iso(now_utc())
        rec["status"] = status
        if status == PICKED:
            rec["picked_at"] = now
        elif status == TAILORED:
            rec.setdefault("tailored_at", now)
        elif status in AFTER_APPLY:
            rec.setdefault("applied_at", now)

    def trim(self, days_dropped=45, days_idle=90):
        """Forget old rows nobody acted on. Their ids stay in seen.json, so they never come back as new."""
        now = now_utc()
        for jid, r in list(self.jobs.items()):
            if r.get("status", NEW) != NEW or r.get("notes") or r.get("restored"):
                continue
            t = parse_time(r.get("last_listed")) or parse_time(r.get("first_seen")) or now
            age = (now - t).days
            if age > (days_dropped if r.get("outcome") == "drop" or r.get("closed") else days_idle):
                self.seen[jid] = iso(now)[:10]
                del self.jobs[jid]
                self.jd_path(jid).unlink(missing_ok=True)
        cut = iso(now)[:10]
        for jid, day in list(self.seen.items()):
            if (now - (parse_time(day) or now)).days > 180 and day < cut:
                del self.seen[jid]
