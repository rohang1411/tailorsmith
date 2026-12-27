"""Board adapters. Each adapter turns one board config into job dicts.

A job dict has: id, company, title, locations (list), posted (ISO or None), url, jd (plain text, may be ""),
req_id, team, remote. Adapters that can't give JD text in the list set jd="" and implement detail().

list_jobs(board, http, ctx, company) -> (jobs, complete)
    Paged boards read newest first and stop after 2 pages in a row that hold nothing new, or nothing young enough,
    unless ctx.full. complete=True only when every open job was read (needed before anything is marked closed).
detail(board, http, job) -> job with jd (and better locations) filled in
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..util import OutOfTime, Throttled, parse_time


@dataclass
class Ctx:
    known: set = field(default_factory=set)   # job ids already recorded
    full: bool = False        # read every page
    max_pages: int = 400
    oldest: object = None     # datetime: postings before it are too old to matter
    countries: list = field(default_factory=lambda: ["US"])   # two-letter codes, for sites that can filter by country
    throttled: bool = False   # a rate limit stopped the read after at least one page: the jobs returned are partial


class ShapeError(Exception):
    """The board answered, but not in the shape the adapter expects (site redesign, changed JSON)."""


def need(obj, *keys):
    """Walk keys and raise ShapeError if any is missing: every adapter checks the response shape."""
    cur = obj
    for k in keys:
        try:
            cur = cur[k]
        except (KeyError, IndexError, TypeError):
            raise ShapeError(f"missing {'/'.join(map(str, keys))}")
    return cur


def _old(job, ctx: Ctx) -> bool:
    t = parse_time(job.get("posted"))
    return bool(ctx.oldest and t and t < ctx.oldest)


def paged(fetch_page, ctx: Ctx, page_size: int):
    """Generic newest-first pager: fetch_page(i) -> (jobs, total|None). Stops after 2 pages in a row with nothing to gain."""
    out, idle, i = [], 0, 0
    complete = False
    while i < ctx.max_pages:
        try:
            jobs, total = fetch_page(i)
        except (Throttled, OutOfTime):
            if not out:
                raise
            ctx.throttled = True   # the newest pages are in `out`: keep them, but this is never a complete read
            return out, False
        out.extend(jobs)
        if not jobs or len(jobs) < page_size or (total is not None and (i + 1) * page_size >= total):
            complete = True
            break
        if not ctx.full:
            idle = idle + 1 if all(j["id"] in ctx.known or _old(j, ctx) for j in jobs) else 0
            if idle >= 2:
                break
        i += 1
    return out, complete


NO_LIST = {"meta", "feed"}   # board types with no list call: a feed (search.feeds) finds their jobs


def table() -> dict:
    from . import ats, custom
    return {
        "greenhouse": ats.Greenhouse, "ashby": ats.Ashby, "lever": ats.Lever, "smartrecruiters": ats.SmartRecruiters, "workable": ats.Workable,
        "workday": ats.Workday, "eightfold": ats.Eightfold, "oracle": ats.Oracle, "jibe": ats.Jibe, "avature": ats.Avature, "talentbrew": ats.Talentbrew,
        "amazon": custom.Amazon, "apple": custom.Apple, "google": custom.Google, "meta": custom.Meta, "uber": custom.Uber,
        "goldman": custom.Goldman, "ibm": custom.IBM, "atlassian": custom.Atlassian, "feed": custom.FeedOnly,
    }


# what each type needs in companies.yaml
KEYS = {"greenhouse": ["slug"], "ashby": ["slug"], "lever": ["slug"], "smartrecruiters": ["slug"], "workable": ["slug"], "workday": ["host", "tenant", "site"],
        "eightfold": ["host", "domain"], "oracle": ["host", "site"], "jibe": ["host"], "avature": ["host"], "talentbrew": ["host"]}


def get(kind: str):
    t = table()
    if kind not in t:
        raise KeyError(f"no reader for board type {kind!r}. Types: {', '.join(t)}")
    return t[kind]()


def board_key(company: str, board: dict) -> str:
    keys = [str(board.get(k)) for k in ("slug", "host", "site", "domain") if board.get(k)]
    return f"{company} / {board['type']}" + (f" / {'/'.join(keys)}" if keys else "")
