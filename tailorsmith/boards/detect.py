"""Work out the companies entry for a careers page (`tailorsmith board <url>`)."""
from __future__ import annotations

import re
from urllib.parse import urlparse

RULES = [
    ("greenhouse", r"(?:boards|job-boards|boards-api)(?:\.eu)?\.greenhouse\.io/(?:v1/boards/|embed/job_board(?:/js)?\?for=)?(?P<slug>[\w-]+)"),
    ("ashby", r"(?:jobs\.ashbyhq\.com|api\.ashbyhq\.com/posting-api/job-board)/(?P<slug>[\w.%-]+)"),
    ("lever", r"(?:jobs|api)\.lever\.co/(?:v0/postings/)?(?P<slug>[\w-]+)"),
    ("smartrecruiters", r"(?:careers|jobs|api)\.smartrecruiters\.com/(?:v1/companies/)?(?P<slug>[\w-]+)"),
    ("workable", r"apply\.workable\.com/(?:api/v\d/accounts/)?(?P<slug>(?!api\b)[\w-]+)"),
    ("workday", r"(?P<host>(?P<tenant>[\w-]+)\.wd\d+\.myworkdayjobs\.com)/(?:wday/cxs/[\w-]+/)?(?:[a-z]{2}-[A-Z]{2}/)?(?P<site>[\w-]+)"),
    ("eightfold", r"(?P<host>[\w-]+\.eightfold\.ai)/careers\?(?:.*?&)?domain=(?P<domain>[\w.-]+)"),
    ("oracle", r"(?P<host>[\w.-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/[\w-]+/sites/(?P<site>[\w-]+)"),
]
NOT_SLUG = {"embed", "js", "v1", "api", "job_board", "assets", "careers", "static", "login", "wday", "jobs"}


def detect(url: str, http) -> list[dict]:
    """Every board the link itself, or the page behind it, points to."""
    found = _scan(url)
    if found:
        return found
    r = http.get(url)
    found = _scan(r.url) or _scan(r.text.replace("\\/", "/").replace("&amp;", "&"))
    if found:
        return found
    host = urlparse(r.url).netloc.lower()
    if re.search(r"eightfold", r.text, re.I):
        m = re.search(r"[\"']?domain[\"']?\s*[:=]\s*[\"']([\w.-]+\.\w+)[\"']", r.text)
        return [{"type": "eightfold", "host": host, "domain": m.group(1) if m else ".".join(host.split(".")[-2:])}]
    if re.search(r"jibecdn|jibe-app|data-jibe", r.text, re.I):
        return [{"type": "jibe", "host": host}]
    if re.search(r"tbcdn\.talentbrew|talentbrew", r.text, re.I):
        return [{"type": "talentbrew", "host": host}]
    if re.search(r"avature", r.text, re.I):
        return [{"type": "avature", "host": host, "path": urlparse(r.url).path.strip("/").rsplit("/", 1)[0] or "careers"}]
    return []


def _scan(text: str) -> list[dict]:
    out = []
    for kind, pat in RULES:
        for m in re.finditer(pat, text):
            b = {"type": kind, **m.groupdict()}
            if any(str(v).lower() in NOT_SLUG for k, v in b.items() if k in ("slug", "site")):
                continue
            if b not in out:
                out.append(b)
    return out[:5]
