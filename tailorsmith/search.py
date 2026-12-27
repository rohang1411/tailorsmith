"""Find new jobs: read the boards and feeds, drop what does not fit, read the text of the rest, and save the result.

Nothing here uses a model. The network part runs first and holds no lock; the results are then written in one short step.
"""
from __future__ import annotations

import datetime as dt
import re
import time
from concurrent.futures import ThreadPoolExecutor

import yaml

from . import boards, rank
from .boards import Ctx, board_key, firecrawl, links
from .config import DATA, ConfigError
from .filters import DROP, KEEP, MISMATCH, REVIEW, Filter
from .store import NEW, Store
from .util import Http, OutOfTime, Throttled, iso, log, now_utc, parse_time

RECORD = ("id", "company", "title", "locations", "posted", "url", "req_id", "team", "remote", "feed_sponsorship", "undated")
REST_MINUTES = 20      # how long a site that said "too many requests" is left alone, also by the next search
MAX_TRIES = 3          # times a job page is tried before the job is listed without its text


# ---------------------------------------------------------------- companies
def companies(cfg, only=None) -> list[dict]:
    s = cfg.search
    f = s["companies_file"]
    out = []
    if f:
        p = DATA / "companies.yaml" if f == "builtin" else cfg.path(f)
        if not p.exists():
            raise ConfigError(f"search.companies_file: {p} does not exist")
        out = list((yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("companies") or [])
    names = {norm_company(c.get("name", "")): i for i, c in enumerate(out)}
    for c in s["companies"]:          # your own entries win over the built-in ones
        i = names.get(norm_company(c.get("name", "")))
        if i is None:
            out.append(c)
        else:
            out[i] = c
    table = boards.table()
    for c in out:
        if not c.get("name") or not c.get("boards"):
            raise ConfigError(f"companies: every entry needs a name and boards: {c}")
        for b in c["boards"]:
            if b.get("type") not in table:
                raise ConfigError(f"companies: {c['name']} has an unknown board type {b.get('type')!r}. Types: {', '.join(table)}")
            missing = [k for k in boards.KEYS.get(b["type"], []) if not b.get(k)]
            if missing:
                raise ConfigError(f"companies: {c['name']}: a {b['type']} board needs {', '.join(missing)}")
    skip = {norm_company(x) for x in s["exclude_companies"]}
    want = {norm_company(x) for x in (only or s["only_companies"])}
    out = [c for c in out if norm_company(c["name"]) not in skip and (not want or norm_company(c["name"]) in want)]
    lost = want - {norm_company(c["name"]) for c in out}
    if lost and only:
        raise SystemExit(f"Not in your companies: {', '.join(sorted(lost))}. Add them under search.companies (`tailorsmith board <careers page url>` finds the entry).")
    return out


def norm_company(s: str) -> str:
    s = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|technologies|technology|the)\b\.?", "", str(s or "").lower())
    return re.sub(r"[^a-z0-9]+", "", s)


def norm_title(s: str) -> str:
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", (s or "").lower())
    return re.sub(r"\s+", " ", re.sub(r"[-\u2013\u2014,/|:]+", " ", s)).strip()


def same_title(a: str, b: str) -> bool:
    """Titles from two sources for one job often differ by a suffix ("... - Machine Learning Engineering")."""
    a, b = norm_title(a), norm_title(b)
    return bool(a and b) and (a == b or a.startswith(b + " ") or b.startswith(a + " "))


# ---------------------------------------------------------------- feeds
def id_from_url(url: str, hosts: dict | None = None) -> str | None:
    """The id a board reader would give the same job, so a job found in both places is recorded once."""
    for rx, make in (
            (r"greenhouse\.io/(?:[\w-]+/)?([\w-]+)/jobs/(\d+)", "gh-{0}-{1}"),
            (r"greenhouse\.io/embed/job_app\?.*?for=([\w-]+).*?token=(\d+)", "gh-{0}-{1}"),
            (r"jobs\.(?:eu\.)?lever\.co/([\w-]+)/([0-9a-f-]{36})", "lv-{0}-{1}"),
            (r"jobs\.ashbyhq\.com/([\w.-]+)/([0-9a-f-]{36})", "ab-{0}-{1}"),
            (r"apply\.workable\.com/([\w-]+)/j/([0-9A-Za-z]+)", "wk-{0}-{1}"),
            (r"//([\w-]+)\.wd\d+\.myworkdayjobs\.com/.*_([A-Za-z]{0,4}[-_]?\d{3,}[A-Za-z0-9]*?)(?:-\d)?(?:\?|$)", "wd-{0}-{1}"),
            (r"amazon\.jobs/en/jobs/(\d+)", "amzn-{0}"), (r"jobs\.apple\.com/[\w-]+/details/([\w-]+?)(?:/|$)", "aapl-{0}"),
            (r"metacareers\.com/(?:v2/)?jobs/(\d+)", "meta-{0}"), (r"google\.com/about/careers/applications/jobs/results/(\d+)", "goog-{0}")):
        m = re.search(rx, url)
        if m:
            return make.format(*m.groups())
    m = re.search(r"jobs\.smartrecruiters\.com/([\w-]+)/(\d+)", url)
    if m:
        return f"sr-{m.group(1).lower()}-{m.group(2)}"
    m = re.search(r"//([^/]+)/(?:careers/job|jobs)/(\d+)", url)
    if m and m.group(1).lower() in (hosts or {}):
        return f"{hosts[m.group(1).lower()]}-{m.group(2)}"
    return None


def host_prefixes(cos) -> dict:
    out = {}
    for c in cos:
        for b in c["boards"]:
            if b["type"] == "eightfold":
                out[b["host"].lower()] = f"ef-{b['domain'].split('.')[0]}"
            elif b["type"] == "jibe":
                h = b["host"].lower()
                out[h] = f"jb-{h.split('.')[1] if h.count('.') > 1 else h}"
    return out


def read_feed(url: str, http, cfg, cos, cutoff) -> list[dict]:
    """A public list of jobs in the SimplifyJobs format (company_name, title, url, locations, date_posted, active)."""
    rows = http.json("GET", url)
    if not isinstance(rows, list) or (rows and "company_name" not in rows[0]):
        raise boards.ShapeError("the feed is not a list of jobs in the SimplifyJobs format")
    names, hosts = {}, host_prefixes(cos)
    for c in cos:
        for n in [c["name"], *(c.get("also_called") or [])]:
            names[norm_company(n)] = c["name"]
    want = {norm_company(x) for x in cfg.search["only_companies"]}
    out = []
    for r in rows:
        if not r.get("active") or r.get("is_visible") is False or (r.get("date_posted") or 0) < cutoff.timestamp() or not r.get("url"):
            continue
        name = names.get(norm_company(r["company_name"]), r["company_name"])
        if want and norm_company(name) not in want:
            continue
        jid = id_from_url(r["url"], hosts) or f"feed-{str(r.get('id', ''))[:13]}"
        out.append({"id": jid, "company": name, "title": (r.get("title") or "").strip(), "locations": r.get("locations") or [], "posted": iso(parse_time(r["date_posted"])),
                    "url": r["url"], "jd": "", "req_id": "", "team": "", "remote": "", "feed_sponsorship": r.get("sponsorship") or "", "_board": None})
    return out


# ---------------------------------------------------------------- same posting twice
def shingles(text, k=5):
    w = re.findall(r"[a-z0-9]+", text.lower())
    return {" ".join(w[i:i + k]) for i in range(max(1, len(w) - k + 1))}


def is_copy(a: str, b: str) -> bool:
    """Near-identical text: one posting listed once per city."""
    if not a or not b:
        return False
    x, y = shingles(a), shingles(b)
    return len(x & y) / max(1, len(x | y)) > 0.9


# ---------------------------------------------------------------- the run
class Search:
    def __init__(self, cfg, full=False, only=None, max_minutes=None):
        self.cfg, self.full, self.only = cfg, full, only
        self.filter = Filter(cfg)
        self.http = Http()
        self.t0 = time.time()
        self.budget = 60 * float(max_minutes if max_minutes is not None else cfg.search["max_minutes"])
        self.now = now_utc()
        self.cutoff = self.now - dt.timedelta(days=float(cfg.search["max_age_days"]))
        self.count = dict.fromkeys(("listed", "new", "keep", "review", "drop", "other_role", "elsewhere", "too_old", "copies", "no_text", "waiting"), 0)
        self.problems: list[str] = []
        self.reader = None          # the optional browser reader

    def left(self) -> float:
        return self.budget - (time.time() - self.t0)

    def run(self, store: Store, dry=False) -> dict:
        """One search. Returns the summary."""
        changed = store.state.get("filters") != self.cfg.fingerprint()
        known = set(store.jobs) if changed else store.known()
        cos = companies(self.cfg, self.only)
        resting = {g: t for g, t in store.state.get("resting", {}).items() if (parse_time(t) or self.now) > self.now}
        self.http.blocked = set(resting)
        reads = self._read_boards(cos, store, known)
        fresh = self._collect(reads, cos, store, known)
        self.reader = None if dry else firecrawl.Reader(self.cfg, self.http, store.state)      # a dry run spends nothing
        self._details(fresh, store)
        if dry:
            self._judge(fresh, store, dry=True)
            return self.summary(reads)
        with store.edit():
            if changed:
                self._rejudge(store)
            self._judge(fresh, store)
            self._closed(reads, store)
            self._estimates(store)
            store.state["resting"] = {g: resting.get(g) or iso(now_utc() + dt.timedelta(minutes=REST_MINUTES)) for g in self.http.blocked}
            self.reader.save(store.state)
            if self.reader.error:
                self.problems.append(f"Firecrawl: {self.reader.error}")
            store.state["filters"] = self.cfg.fingerprint()
            store.state["last_search"] = iso(self.now)
            store.trim()
        return self.summary(reads)

    # ---- network
    def _parallel(self, fn, items, slow) -> list:
        """Run fn on every item. The slow ones share one queue (Workday), so they get one worker of their own and never hold up the rest."""
        with ThreadPoolExecutor(max_workers=max(1, int(self.cfg.search["workers"]))) as ex, ThreadPoolExecutor(max_workers=1) as lane:
            jobs = [(lane if slow(x) else ex).submit(fn, x) for x in items]
            return [j.result() for j in jobs]

    def _read_boards(self, cos, store, known):
        todo = [(c, b, board_key(c["name"], b)) for c in cos for b in c["boards"] if b["type"] not in boards.NO_LIST]
        last = store.state["boards"]
        todo.sort(key=lambda x: (last.get(x[2]) or {}).get("read", ""))     # never read, then longest ago: a short budget still gets round to all
        self.http.stop_at = self.t0 + self.budget * 0.65                    # keep time for the job pages

        def one(x):
            c, b, key = x
            res = {"company": c, "board": b, "key": key, "jobs": [], "complete": False, "error": "", "skipped": False}
            ctx = Ctx(known=known, full=self.full, oldest=None if self.full else self.cutoff, countries=self.cfg.countries)
            try:
                res["jobs"], res["complete"] = boards.get(b["type"]).list_jobs(b, self.http, ctx, company=c["name"])
                res["partial"] = ctx.throttled
            except (Throttled, OutOfTime) as e:
                res.update(skipped=True, error=str(e))
            except Exception as e:
                res["error"] = f"{type(e).__name__}: {str(e)[:200]}"
            return res

        log(f"Reading {len(todo)} job boards ...")
        reads = self._parallel(one, todo, lambda x: x[1]["type"] == "workday")
        for url in self.cfg.search["feeds"]:
            res = {"company": {"name": "feed"}, "board": {"type": "feed"}, "key": url, "jobs": [], "complete": False, "error": "", "skipped": False}
            try:
                self.http.stop_at = None
                rows = read_feed(url, self.http, self.cfg, cos, self.cutoff)
                if self.only:
                    ok = {norm_company(c["name"]) for c in cos}
                    rows = [r for r in rows if norm_company(r["company"]) in ok]
                res["jobs"] = rows
            except Exception as e:
                res["error"] = f"{type(e).__name__}: {str(e)[:200]}"
            reads.append(res)
        return reads

    def _collect(self, reads, cos, store, known):
        """New jobs that pass the title, age and location rules, plus stored jobs whose text is still missing."""
        out, ids, by_company = [], set(), {}
        for r in store.jobs.values():
            by_company.setdefault(norm_company(r["company"]), []).append(r["title"])
        self.settled = {}        # id -> why it needs no further look
        byname = {c["name"]: c for c in cos}
        for res in reads:
            if res["error"] and not res["skipped"]:
                self.problems.append(f"{res['key']}: {res['error']}")
            first = not (store.state["boards"].get(res["key"]) or {}).get("read")
            is_feed = res["board"]["type"] == "feed"
            for j in res["jobs"]:
                self.count["listed"] += 1
                if j["id"] in ids or not j.get("title"):
                    continue
                if is_feed and any(same_title(t, j["title"]) for t in by_company.get(norm_company(j["company"]), [])):
                    continue
                ids.add(j["id"])
                rec = store.jobs.get(j["id"])
                if rec or j["id"] in known:
                    if rec and self._wants_text(rec):
                        out.append({**rec, **{k: v for k, v in j.items() if v}, "_board": self._board_of(res, byname, j)})
                    continue
                by_company.setdefault(norm_company(j["company"]), []).append(j["title"])
                j["_board"], j["_key"] = self._board_of(res, byname, j), res["key"]
                if not j.get("posted") and first:
                    j["undated"] = True      # a board read for the first time: everything looks new, so the date is honestly unknown
                self.count["new"] += 1
                why = self._screen(j)
                if why:
                    self.settled[j["id"]] = why
                else:
                    out.append(j)
        keys = {board_key(c["name"], b): b for c in cos for b in c["boards"]}
        for r in store.jobs.values():      # jobs an earlier search had no time to read
            if r["id"] not in ids and self._wants_text(r) and (not self.only or r["company"] in byname):
                out.append({**r, "_board": keys.get(r.get("board"))})
        return out

    @staticmethod
    def _board_of(res, byname, j):
        if res["board"]["type"] != "feed":
            return res["board"]
        c = byname.get(j["company"])
        return next((b for b in (c or {}).get("boards", []) if b["type"] == "meta"), None)

    def _wants_text(self, rec) -> bool:
        return (not rec.get("has_text") and rec.get("outcome") != DROP and not rec.get("closed") and rec.get("tries", 0) < MAX_TRIES)

    def _screen(self, j) -> str:
        """'' when the job deserves a look at its text, else the count it belongs to. Title drops are kept as jobs, so you can see them."""
        t = parse_time(j.get("posted"))
        d = self.filter.title(j["title"], j.get("team", ""), j["company"])
        if d.outcome == MISMATCH:
            self.count["other_role"] += 1
            return "other_role"
        if t and t < self.cutoff:
            self.count["too_old"] += 1
            return "too_old"
        if j.get("locations"):
            loc = type(d)()
            self.filter.location(j["locations"], loc, j.get("remote", ""))
            if loc.outcome == DROP and loc.evidence.startswith(("Locations:", "Not in", "Remote only")):
                self.count["elsewhere"] += 1
                return "elsewhere"
        j["_title_drop"] = d.outcome == DROP
        return ""

    def _details(self, jobs, store):
        """Read the job pages the lists did not include, newest first, while there is time."""
        need = [j for j in jobs if not j.get("_title_drop") and (len(j.get("jd") or "") < 500 or j.get("_short"))]
        need.sort(key=lambda j: j.get("posted") or "", reverse=True)
        cap = int(self.cfg.search["max_job_pages"])
        for j in need[cap:]:
            j["_waiting"] = True
        need = need[:cap]
        self.http.stop_at = self.t0 + self.budget

        def one(j):
            b = j.get("_board")
            try:
                if b:
                    boards.get(b["type"]).detail(b, self.http, j)
                else:
                    r = links.resolve(j["url"], self.http, j["company"])
                    j["jd"] = r.get("jd") or j.get("jd", "")
                    j["locations"] = j["locations"] or r.get("locations", [])
                    j["posted"] = j.get("posted") or r.get("posted")
                j["tries"] = j.get("tries", 0) + 1
            except (Throttled, OutOfTime):
                j["_waiting"] = True
                return
            except Exception as e:
                j["tries"] = j.get("tries", 0) + 1
                j["_error"] = f"{type(e).__name__}: {str(e)[:120]}"
                if getattr(e, "status", 0) in firecrawl.REFUSED:
                    return
            if self.reader and self.reader.on and not j.get("fc") and (firecrawl.looks_empty(j.get("jd")) or j.get("_short") and j.get("_error")):
                j["fc"] = True          # once per job, whatever comes back
                try:
                    text, _ = self.reader.read(j["url"])
                except OutOfTime:
                    j.pop("fc")
                    return
                if text:
                    j["jd"] = text
                    for k in ("_short", "_error"):
                        j.pop(k, None)
        if need:
            log(f"Reading {len(need)} job descriptions ...")
        self._parallel(one, need, lambda j: "myworkdayjobs.com" in j["url"])
        self.http.stop_at = None

    # ---- results
    def judge(self, j: dict, jd: str) -> dict:
        """The record of one job after the filters."""
        d = self.filter.evaluate(j, jd)
        rec = {k: j[k] for k in RECORD if j.get(k)}
        rec.setdefault("locations", [])
        rec.update(outcome=d.outcome, flags=d.flags, first_seen=j.get("first_seen") or iso(self.now), last_listed=iso(self.now))
        rec.update({k: v for k, v in (("rule", d.rule), ("evidence", d.evidence), ("entry", d.entry), ("tries", j.get("tries")), ("fc", j.get("fc")), ("has_text", bool(jd))) if v})
        return rec

    def _judge(self, jobs, store, dry=False):
        today = iso(self.now)[:10]
        by_title = {}
        for r in store.live():
            by_title.setdefault((norm_company(r["company"]), norm_title(r["title"])), []).append(r)
        for jid, why in self.settled.items():
            store.seen[jid] = today
        found = []
        for j in jobs:
            jd = j.get("jd") or ""
            if len(jd) < 200 or firecrawl.is_shell(jd) or j.get("_short") and (j.get("_waiting") or j.get("_error")):
                jd = ""         # nothing, or only the teaser from the list: the rules need the whole text
            t = parse_time(j.get("posted"))
            if t and t < self.cutoff and j["id"] not in store.jobs:      # the page gave the real date
                self.count["too_old"] += 1
                store.seen[j["id"]] = today
                continue
            rec = self.judge(j, jd)
            old = store.jobs.get(j["id"])
            if old:
                if old.get("restored") and rec["outcome"] == DROP:
                    rec["outcome"] = REVIEW
                rec = {**old, **rec, "first_seen": old["first_seen"]}
            if rec["outcome"] == DROP and rec.get("rule") == "location" and not old:
                self.count["elsewhere"] += 1
                store.seen[j["id"]] = today
                continue
            if rec["outcome"] == MISMATCH:
                store.seen[j["id"]] = today
                continue
            if j.get("_key"):
                rec["board"] = j["_key"]
            if rec["outcome"] in (KEEP, REVIEW):
                if not jd:
                    self.count["waiting" if j.get("_waiting") else "no_text"] += 1
                key = (norm_company(rec["company"]), norm_title(rec["title"]))
                twin = next((o for o in by_title.get(key, []) if o["id"] != rec["id"] and is_copy(jd, o.get("_jd") or store.jd(o["id"]))), None)
                if twin and not old:
                    self.count["copies"] += 1
                    twin["locations"] = list(dict.fromkeys([*twin["locations"], *rec["locations"]]))
                    twin.setdefault("copies", []).append({"id": rec["id"], "url": rec.get("url", ""), "locations": rec["locations"]})
                    store.seen[rec["id"]] = today
                    continue
                by_title.setdefault(key, []).append(rec)
            rec.setdefault("status", NEW)
            if not old:
                self.count[rec["outcome"]] += 1
                found.append(rec)
            store.jobs[rec["id"]] = rec
            if jd and not dry:
                store.write_jd(rec["id"], jd)
            elif jd:
                rec["_jd"] = jd
        self.found = [r for r in found if r["outcome"] in (KEEP, REVIEW)]

    def _rejudge(self, store):
        """Your settings or the rules changed: judge the stored jobs again from their saved text. Your own marks are never touched."""
        n = 0
        store.seen.clear()
        for r in list(store.jobs.values()):
            if r.get("status", NEW) != NEW or r.get("added"):
                continue
            new = self.judge(r, store.jd(r["id"]))
            if new["outcome"] == MISMATCH:
                new.update(outcome=DROP, rule="role", evidence=f"Title: {r['title']} (not one of your roles)")
            if new["outcome"] == DROP and r.get("restored"):
                new.update(outcome=REVIEW)
            n += new["outcome"] != r.get("outcome")
            for k in ("rule", "evidence", "entry"):
                r.pop(k, None)
            r.update({k: v for k, v in new.items() if k not in ("first_seen", "last_listed")})
        if n:
            log(f"Your filter settings changed: {n} stored jobs moved between Jobs and Dropped.")

    def _closed(self, reads, store):
        """A job missing from two complete reads in a row is closed. A sudden fall in a board's size is treated as a broken read."""
        for res in reads:
            if res["board"]["type"] == "feed" or res["skipped"]:
                continue
            src = store.state["boards"].setdefault(res["key"], {})
            n, before = len(res["jobs"]), src.get("count", 0)
            if not res["error"] and res["complete"] and before >= 20 and n < before / 2 or not res["error"] and not n and before >= 5:
                res["error"] = f"listed {n} jobs, {before} last time: ignored as a broken read"
                self.problems.append(f"{res['key']}: {res['error']}")
            if res["error"]:
                src["error"], src["failures"] = res["error"], src.get("failures", 0) + 1
                continue
            src.update(read=iso(self.now), failures=0, error="")
            if res["complete"]:
                src["count"] = n
            ids = {j["id"] for j in res["jobs"]}
            for r in store.jobs.values():
                if r["id"] in ids:
                    r.update(last_listed=iso(self.now), missing=0)
                    r.pop("closed", None)
                elif res["complete"] and r.get("board") == res["key"] and not r.get("closed"):
                    r["missing"] = r.get("missing", 0) + 1
                    if r["missing"] >= 2:
                        r["closed"] = iso(self.now)
            today = iso(self.now)[:10]
            for i in ids & set(store.seen):
                store.seen[i] = today

    def _estimates(self, store):
        mine = rank.profile_skills(self.cfg)
        for r in store.live():
            if r.get("score") is None and r.get("has_text"):
                r["est"] = rank.estimate(store.jd(r["id"]), mine)

    def summary(self, reads) -> dict:
        skipped = [r["key"] for r in reads if r["skipped"] or r.get("partial")]
        return {**self.count, "boards": sum(1 for r in reads if not r["error"] and not r["skipped"]), "boards_later": len(skipped), "later": skipped,
                "failed": self.problems, "seconds": round(time.time() - self.t0), "found": getattr(self, "found", [])}


# ---------------------------------------------------------------- one job by hand
def add(store, cfg, url="", jd="", company="", title="", location="") -> dict:
    """Record one job you found yourself. The filters only flag it: you chose it, so it is never dropped."""
    s = Search(cfg)
    j = {"id": "", "company": company, "title": title, "locations": [location] if location else [], "url": url, "jd": jd, "posted": None}
    reader = firecrawl.Reader(cfg, Http(), store.state)
    if url and not jd:
        err, r = None, {}
        try:
            r = links.resolve(url, Http(), company)
        except Exception as e:
            err = e
        if reader.on and firecrawl.looks_empty(r.get("jd")) and getattr(err, "status", 0) not in firecrawl.REFUSED:
            text, name = reader.read(url)
            if text:
                r, err = {**r, "jd": text, "title": name or r.get("title", "")}, None
        if err:
            raise SystemExit(f"Could not read {url} ({err}).\nSave the job description as a text file and run:\n"
                             "  tailorsmith add <url> --jd job.txt --company NAME --title TITLE")
        j.update({k: v for k, v in r.items() if v and not (k in ("company", "title") and j[k])})
    j["id"] = (id_from_url(url, host_prefixes(companies(cfg))) if url else "") or j["id"] or "own-" + re.sub(r"[^a-z0-9]+", "-", f"{company} {title}".lower()).strip("-")[:60]
    if not j["company"] or not j["title"]:
        raise SystemExit("The page does not say which company or title this is. Add --company and --title.")
    if len(j.get("jd") or "") < 200:
        raise SystemExit("The page gave no job description (it may need a browser; docs/extras.md has an optional reader for that). Copy the text into a file and add --jd job.txt.")
    with store.edit():
        rec = s.judge(j, j["jd"])
        if rec["outcome"] in (DROP, MISMATCH):
            why = f"your rules would drop this job ({rec.pop('rule', 'role')}: \"{rec.pop('evidence', 'not one of your roles')[:200]}\")"
            rec["flags"] = [why, *rec["flags"]]
            rec["outcome"] = REVIEW
        old = store.jobs.get(j["id"]) or {}
        rec = {"status": NEW, **old, **rec, "added": True, "first_seen": old.get("first_seen") or rec["first_seen"]}
        store.jobs[j["id"]] = rec
        store.seen.pop(j["id"], None)
        store.write_jd(j["id"], j["jd"])
        reader.save(store.state)
        rec["est"] = rank.estimate(j["jd"], rank.profile_skills(cfg))
    return rec
