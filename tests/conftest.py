import datetime as dt
import json
import shutil
from pathlib import Path

import pytest

from tailorsmith import config
from tailorsmith.util import HttpError, now_utc

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "jordan-avery"


@pytest.fixture
def make(tmp_path):
    """make(search={...}, tracker={...}) gives a Config for an empty workspace."""
    def f(**sections):
        sections.setdefault("search", {}).setdefault("feeds", [])
        (tmp_path / "config.yaml").write_text("search: {}\n", encoding="utf-8")
        return config.Config(tmp_path / "config.yaml", sections)
    return f


@pytest.fixture
def example(tmp_path):
    ws = tmp_path / "ws"
    shutil.copytree(EXAMPLE, ws)
    return ws


def days_ago(n):
    return (now_utc() - dt.timedelta(days=n)).isoformat(timespec="seconds")


class Resp:
    def __init__(self, text, url="https://example.com"):
        self.text, self.url, self.status_code = text, url, 200

    def json(self):
        return json.loads(self.text)


class FakeHttp:
    """Answers from a table {part of the url: object, text or exception}. The longest match wins."""

    def __init__(self, table):
        self.table, self.calls, self.stop_at = table, [], None

    def request(self, method, url, **kw):
        self.calls.append(url)
        hit = max((k for k in self.table if k in url), key=len, default=None)
        if hit is None:
            raise HttpError(f"HTTP 404 from {url}", 404)
        v = self.table[hit]
        v = v(url, kw) if callable(v) else v
        if isinstance(v, Exception):
            raise v
        return Resp(v if isinstance(v, str) else json.dumps(v), url)

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def json(self, method, url, **kw):
        return self.request(method, url, **kw).json()


JD = """About the role
We are looking for a software engineer to build backend services in Python and PostgreSQL for our payments team.
What you will do
- Design, build and run REST APIs used by thousands of merchants
- Write tests and review code
Requirements
- 1+ years of experience with Python or Java
- Bachelor's degree in computer science or equivalent experience
We offer health insurance and a 401(k)."""
