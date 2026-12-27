"""Which job first. A free estimate for every job, replaced by the agent's score once a job has one."""
from __future__ import annotations

import re
from functools import lru_cache

from .config import DATA
from .util import age_days, now_utc, parse_time


@lru_cache(maxsize=1)
def vocabulary() -> list[tuple[str, re.Pattern]]:
    """data/skills.txt: one skill per line, spellings separated by |. A spelling with a capital letter after "=" is matched as written."""
    out = []
    for line in (DATA / "skills.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip() if not re.match(r"^[cf]#", line, re.I) else line.strip()
        if not line:
            continue
        exact, loose = [], []
        for f in (x.strip() for x in line.split("|")):
            (exact if f.startswith("=") else loose).append(re.escape(f.lstrip("=")))
        edge = (r"(?<![\w+#.])(?:", r")(?![\w+#])")
        parts = [f"(?i:{'|'.join(loose)})"] if loose else []
        parts += ["(?:" + "|".join(exact) + ")"] if exact else []
        out.append((line.split("|")[0].strip().lstrip("="), re.compile(edge[0] + "|".join(parts) + edge[1])))
    return out


def skills_in(text: str) -> set[str]:
    return {name for name, rx in vocabulary() if rx.search(text)}


def strip_tex(t: str) -> str:
    t = re.sub(r"(?m)(?<!\\)%.*$", " ", t)
    t = re.sub(r"\\(?:href|url)\{[^}]*\}", " ", t)
    t = t.replace(r"\#", "#").replace(r"\&", "&").replace(r"\%", "%").replace(r"\_", "_")
    t = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", " ", t)
    return re.sub(r"[{}$\\]", " ", t)


def profile_skills(cfg) -> set[str]:
    """Skills named anywhere in your resume, declarations, match profile and bullet files."""
    parts = []
    for p in (cfg.master_resume, cfg.declarations, cfg.match_profile):
        if p.is_file():
            t = p.read_text(encoding="utf-8", errors="ignore")
            t = re.split(r"(?im)^##+\s*(?:never claim|not used)\b", t)[0] if p == cfg.declarations else t
            parts.append(strip_tex(t) if p.suffix == ".tex" else t)
    parts += [p.read_text(encoding="utf-8", errors="ignore") for p in cfg.bullet_files]
    return skills_in("\n".join(parts))


def estimate(jd: str, mine: set[str]) -> int | None:
    """Share of the skills the job names that your files name too, 0 to 100. None when the text names too few to say anything."""
    want = skills_in(jd)
    if len(want) < 4 or not mine:
        return None
    return round(100 * len(want & mine) / len(want))


def rank(rec: dict, cfg, now=None) -> int:
    """0 to 100. The match counts most, then how fresh the posting is, then entry-level wording (if you want entry roles), then
    whether anything still has to be checked by hand."""
    now = now or now_utc()
    if rec.get("score") is not None:
        pts = max(0.0, min(1.0, (float(rec["score"]) - 1) / 4)) * 50
    else:
        pts = (rec["est"] if rec.get("est") is not None else 35) / 100 * 40
    a = age_days(rec, now)
    if rec.get("undated"):
        pts += 6
    elif a is not None:
        pts += 25 if a <= 1 else 20 if a <= 3 else 14 if a <= 7 else 7 if a <= 14 else 2
    if rec.get("entry") and "entry" in cfg.search["levels"]:
        pts += 15
    pts += max(0, 10 - 4 * len(rec.get("flags") or []))
    return round(min(pts, 100))


def fresh_enough(rec: dict, days: float, now=None) -> bool:
    a = age_days(rec, now)
    return a is None or a <= days


def today(store, cfg, now=None) -> list[dict]:
    """The short list: resumes ready to send, jobs you picked, then the best new jobs."""
    now, t = now or now_utc(), cfg.tracker
    mine = [r for r in store.live() if r.get("status") in ("Tailored", "Picked", "Tailoring") and not r.get("closed")]
    order = {"Tailored": 0, "Tailoring": 1, "Picked": 2}
    mine.sort(key=lambda r: (order[r["status"]], -(parse_time(r.get("picked_at")) or now).timestamp()))
    new = [r for r in store.live() if r.get("status", "New") == "New" and not r.get("closed") and fresh_enough(r, t["today_max_age_days"], now)
           and (r.get("score") is None or r["score"] >= t["min_score"])]
    new.sort(key=lambda r: (-rank(r, cfg, now), r["company"], r["id"]))
    return mine + new[: int(t["today_size"])]
