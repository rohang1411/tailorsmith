"""Optional: read a job page that is empty without a browser, through Firecrawl (one credit a page). Off until a key is set."""
from __future__ import annotations

import re
import threading

from .. import keys
from ..util import HttpError, OutOfTime, clean_text, now_utc

API = "https://api.firecrawl.dev/v2"
SHELL = re.compile(r"enable javascript|javascript is (?:required|disabled)|loading\.\.\.\s*$", re.I)
REFUSED = (401, 403, 404, 410, 429)     # the page is gone, or the site does not want to be read: left alone


def is_shell(text: str | None) -> bool:
    """A page that only says that it needs a browser."""
    t = (text or "").strip()
    return len(t) < 1500 and bool(SHELL.search(t[:400]))


def looks_empty(text: str | None) -> bool:
    return len((text or "").strip()) < 300 or is_shell(text)


def clean(md: str) -> str:
    """Page markdown to plain text: no images, no link targets, and nothing after the list of similar jobs."""
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", md)
    md = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", md)
    md = re.split(r"(?i)\n#+\s*(?:similar|related|recommended|more) jobs\b", md, maxsplit=1)[0]
    return clean_text(re.sub(r"[*_`]{2,}|^#+\s*|\\(?=[-*_#.])", "", md, flags=re.M))


class Reader:
    """Counts the pages of the day, so that a free account lasts the month."""

    def __init__(self, cfg, http, state: dict):
        self.http, self.key = http, keys.get(cfg, "FIRECRAWL_API_KEY")
        self.day, old = f"{now_utc():%Y-%m-%d}", state.get("firecrawl") or {}
        self.before = old.get("pages", 0) if old.get("day") == self.day else 0
        self.limit, self.used, self.error, self._lock = int(cfg.extras["firecrawl_per_day"]), 0, "", threading.Lock()

    @property
    def on(self) -> bool:
        return bool(self.key) and not self.error and self.before + self.used < self.limit

    def read(self, url: str) -> tuple[str, str]:
        """(text, page title), or two empty strings."""
        with self._lock:
            if not self.on or not str(url).startswith("http"):
                return "", ""
            self.used += 1
        try:
            r = self.http.request("POST", f"{API}/scrape", retries=0, timeout=90, headers={"Authorization": f"Bearer {self.key}"},
                                  json={"url": url, "formats": ["markdown"], "onlyMainContent": True, "waitFor": 2000, "timeout": 60000}).json()
        except OutOfTime:                   # nothing was sent, so nothing is counted
            self.used -= 1
            raise
        except HttpError as e:
            s = getattr(e, "status", 0)
            if s in (401, 402, 429):        # wrong key, no credits left, or too fast: no more pages in this run
                self.error = {401: "the key was refused", 402: "no credits left"}.get(s, "too many requests at once")
            return "", ""
        except ValueError:
            return "", ""
        d = r.get("data") or {}
        text = clean(d.get("markdown") or "")
        status = (d.get("metadata") or {}).get("statusCode") or 200
        return ("", "") if looks_empty(text) or status >= 400 else (text, clean_text((d.get("metadata") or {}).get("title")))

    def save(self, state: dict):
        if self.used:
            state["firecrawl"] = {"day": self.day, "pages": self.before + self.used}
