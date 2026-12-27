"""Time, text, file and HTTP helpers shared by every module."""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import threading
import time
from urllib.parse import urlparse

import requests

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36 tailorsmith (personal job search, low request rate)")


def log(msg: str):
    print(msg, flush=True)


# ---------------------------------------------------------------- time
def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t: dt.datetime | None) -> str | None:
    return t.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z") if t else None


def parse_time(v) -> dt.datetime | None:
    """Accepts ISO strings, epoch seconds or milliseconds; returns aware UTC or None."""
    if v in (None, "", 0):
        return None
    try:
        if isinstance(v, (int, float)):
            v = v / 1000 if v > 1e11 else v
            return dt.datetime.fromtimestamp(v, dt.timezone.utc)
        s = str(v).strip()
        if re.fullmatch(r"\d{10,13}", s):
            return parse_time(int(s))
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except (ValueError, OverflowError, OSError):
        pass
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%m/%d/%Y", "%d %B %Y", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            t = dt.datetime.strptime(str(v).strip(), fmt)
            return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
    return None


def age_days(rec: dict, now: dt.datetime | None = None) -> float | None:
    """Days since the job was posted (or first seen, when the board gives no date)."""
    t = parse_time(rec.get("posted")) or parse_time(rec.get("first_seen"))
    return max(0.0, ((now or now_utc()) - t).total_seconds() / 86400) if t else None


# ---------------------------------------------------------------- text
_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"(?i)<\s*(br|/p|p|/li|li|/div|div|/h[1-6]|h[1-6]|/ul|ul|/ol|ol|/tr|tr)\b[^>]*>")
_TRANS = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " ", "\u2013": "-",
                        "\u2014": "-", "\u2012": "-", "\u2010": "-", "\u2011": "-", "\u2212": "-", "\u2022": "\n- ",
                        "\u00b7": " ", "\u200b": "", "\ufeff": "", "\u2009": " ", "\u202f": " ", "\u2026": "..."})


def clean_text(s: str | None) -> str:
    """HTML (encoded once or twice) to plain text with normalised quotes, dashes and spaces."""
    if not s:
        return ""
    s = str(s)
    for _ in range(3):  # Greenhouse encodes its HTML twice
        u = html.unescape(s)
        if u == s:
            break
        s = u
    if "<" in s and ">" in s:
        s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
        s = _BLOCK.sub("\n", s)
        s = _TAG.sub(" ", s)
        s = html.unescape(s)
    s = s.translate(_TRANS)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


_ABBR = re.compile(r"\b(U\.S\.A\.|U\.S\.|e\.g\.|i\.e\.|etc\.|Sr\.|Jr\.|Inc\.|Ltd\.|Co\.|vs\.|No\.|approx\.|incl\.|Ph\.D\.|B\.S\.|M\.S\.|B\.A\.|M\.A\.|St\.)", re.I)


def sentences(text: str) -> list[str]:
    """Split cleaned text into sentences without breaking at U.S., e.g., Ph.D. and similar."""
    out = []
    for line in text.split("\n"):
        line = line.strip(" -*\t")
        if not line:
            continue
        prot = _ABBR.sub(lambda m: m.group(0).replace(".", "\u0001"), line)
        for part in re.split(r"(?<=[.!?;])\s+(?=[A-Z0-9(\"'])", prot):
            part = part.replace("\u0001", ".").strip()
            if part:
                out.append(part)
    return out


_US = re.compile(r"\b(?:U\.\s?S\.\s?A\.?|U\.\s?S\.?(?=[\s,;:)/-]|$)|United States(?: of America)?|USA)(?![a-z])", re.I)


def norm_match(s: str) -> str:
    """Lowercased text where every spelling of the United States reads 'us'."""
    return re.sub(r"\s+", " ", _US.sub("US", s)).strip().lower()


def safe_name(s: str, n: int = 80) -> str:
    """A file or folder name that works on Windows, macOS and Linux."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(s))
    s = re.sub(r"\s+", " ", s).strip(" .")[:n].strip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", s):
        s += "_"
    return s or "x"


def clean_cell(s: str) -> str:
    """Text without the control characters a spreadsheet file cannot hold."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(s))[:32000]


# ---------------------------------------------------------------- files
def load_json(path, default):
    """The file's data, or default when it does not exist. A damaged file is an error, never silently replaced."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except ValueError as e:
        raise SystemExit(f"{path} is damaged ({e}). Restore it from a backup (the .bak file beside it) or delete it to start again.")


def save_json(path, data, indent=1, backup=False):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=indent, sort_keys=True, ensure_ascii=False)
        f.write("\n")
    if backup and os.path.exists(path):
        os.replace(path, f"{path}.bak")
    os.replace(tmp, path)


def read_text(path) -> str:
    with open(path, encoding="utf-8", errors="ignore") as f:
        return f.read()


def write_text(path, text: str):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


# ---------------------------------------------------------------- http
class HttpError(Exception):
    def __init__(self, msg, status=0):
        super().__init__(msg)
        self.status = status


class Throttled(HttpError):
    """The site said 429: it is left alone for the rest of this search. Not a failure of the board."""


class OutOfTime(HttpError):
    """The search's time is used up: the board is read first next time."""


# Public job-board APIs built to be called by many career pages get a shorter gap than the default second.
FAST_HOSTS = {"boards-api.greenhouse.io": 0.12, "api.lever.co": 0.12, "api.ashbyhq.com": 0.12, "apply.workable.com": 0.25}


# Workday says "too many requests" on and off to addresses that many people share, such as GitHub's machines: rest, ask again, and give up
# after this many refusals in a row. Every other site is left alone at the first one.
PATIENT, REST_SECONDS = {"workday": 5}, 20


def _group(host: str) -> str:
    """Hosts that share one rate limit: every Workday company site counts as one."""
    return "workday" if host.endswith("myworkdayjobs.com") else host


class Http:
    """requests with retries and a polite gap per host. A host that answers 429 is left alone; see PATIENT for the one exception."""

    def __init__(self, min_interval: float = 1.0, timeout: float = 30.0):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
                               "Accept-Language": "en-US,en;q=0.9"})
        self.min_interval, self.timeout = min_interval, timeout
        self._last: dict[str, float] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._glock = threading.Lock()
        self.blocked: set[str] = set()
        self.strikes: dict[str, int] = {}
        self.count = 0
        self.stop_at: float | None = None   # wall-clock time after which no request starts

    def _wait(self, host: str):
        host = _group(host)         # Workday answers 429 to an address that asks many of its company sites at once, so they share one queue
        with self._glock:
            lock = self._locks.setdefault(host, threading.Lock())
        with lock:
            want = min(self.min_interval, FAST_HOSTS.get(host, self.min_interval))
            gap = time.monotonic() - self._last.get(host, -1e9)
            if gap < want:
                time.sleep(want - gap)
            self._last[host] = time.monotonic()

    def request(self, method: str, url: str, retries: int = 2, **kw) -> requests.Response:
        host = urlparse(url).netloc
        kw.setdefault("timeout", self.timeout)
        err: Exception | None = None
        attempt = 0
        while attempt <= retries:
            if self.stop_at and time.time() > self.stop_at:
                raise OutOfTime(f"out of time before reading {host}")
            if _group(host) in self.blocked:
                raise Throttled(f"{_group(host)} is rate-limited: left alone until the next search", 429)
            self._wait(host)
            if self.stop_at and time.time() > self.stop_at or _group(host) in self.blocked:
                continue            # the wait was long: look again
            try:
                self.count += 1
                r = self.s.request(method, url, **kw)
            except requests.RequestException as e:
                err = HttpError(f"{type(e).__name__} from {host}: {str(e)[:160]}")
            else:
                if r.status_code == 200:
                    self.strikes.pop(_group(host), None)
                    return r
                if r.status_code == 429 and _group(host) in PATIENT:
                    n = self.strikes[_group(host)] = self.strikes.get(_group(host), 0) + 1
                    if n < PATIENT[_group(host)]:
                        self._last[_group(host)] = time.monotonic() + REST_SECONDS      # nobody asks before that
                        continue
                if r.status_code == 429:
                    self.blocked.add(_group(host))
                    raise Throttled(f"HTTP 429 from {host}: left alone until the next search", 429)
                err = HttpError(f"HTTP {r.status_code} from {host}", r.status_code)
                if 400 <= r.status_code < 500 and attempt >= 1:
                    break
            if attempt < retries:
                time.sleep(min(2 ** attempt * 1.5, 10))
            attempt += 1
        raise err

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def json(self, method, url, **kw):
        r = self.request(method, url, **kw)
        try:
            return r.json()
        except ValueError as e:
            raise HttpError(f"not JSON from {urlparse(url).netloc}: {r.text[:120]!r}", r.status_code) from e
