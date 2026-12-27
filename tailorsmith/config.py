"""The one settings file (config.yaml) and every path that comes from it.

Relative paths are read from the folder that holds config.yaml, so a workspace can be moved or synced as one folder.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path

import yaml

PKG = Path(__file__).resolve().parent
ROOT = PKG.parent                          # the clone (or site-packages, when pip installed it there)
DATA = PKG / "data"
ENV = "TAILORSMITH_CONFIG"

DEFAULTS = {
    "paths": {
        "context": ["context"], "declarations": "profile/declarations.md", "match_profile": "profile/match_profile.md",
        "bullets": "profile/bullets", "keyword_bank": "profile/keyword_bank.md", "master_resume": "profile/resume.tex",
        "output": "resumes", "data": "data",
    },
    "search": {
        "roles": ["software", "data_ml"], "include_titles": [], "exclude_titles": [], "exclude_companies": [],
        "levels": ["entry", "mid"], "senior_titles": "check_years",
        "years_experience": 1, "flag_years": None, "drop_years": None,
        "degree": "bachelor", "work_authorization": "citizen",
        "countries": ["US"], "places": [], "extra_places": {}, "remote": "any",
        "max_age_days": 14, "companies_file": "builtin", "companies": [], "only_companies": [],
        "feeds": ["https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"],
        "max_minutes": 15, "max_job_pages": 400, "workers": 8,
    },
    "tracker": {
        "excel": "data/jobs.xlsx", "today_size": 25, "today_max_age_days": 7, "min_score": 3.5,
        "google_sheet": {"enabled": False, "sheet_id": "", "credentials": "data/google-service-account.json"},
    },
    "tailoring": {
        "pages": 1, "folder": "{company}/{title} ({id})", "file_name": "{name}_Resume", "summary_lines": 3, "bullet_lines": 2, "skills_row_lines": 1,
        "builds": 4, "build_sections": ["Projects"], "auto": {"enabled": False, "per_day": 3, "min_score": 4.0},
    },
    "extras": {"firecrawl_per_day": 30, "alerts": ["scores", "resumes", "problems"], "alert_min_score": 4.0, "send_resume": False, "mark_applied": False},
    "agent": {"command": "", "timeout_minutes": 60, "scores_per_run": 20},
}
LEVELS = ("intern", "entry", "mid", "senior", "staff", "manager")
ALERTS = ("search", "scores", "resumes", "problems")
AUTH = ("citizen", "permanent_resident", "no_sponsorship_needed", "needs_sponsorship")


class ConfigError(SystemExit):
    pass


def _merge(base, over, where=""):
    out = dict(base)
    for k, v in (over or {}).items():
        if k not in base and where not in ("search.extra_places.",):
            raise ConfigError(f"config.yaml: unknown setting {where}{k}. Known here: {', '.join(base)}")
        if isinstance(base.get(k), dict) and k != "extra_places":
            if v is not None and not isinstance(v, dict):
                raise ConfigError(f"config.yaml: {where}{k} must hold settings, not a single value")
            out[k] = _merge(base[k], v, f"{where}{k}.")
        elif v is not None:
            out[k] = v
    return out


def find(explicit: str | None = None) -> Path | None:
    if explicit or os.environ.get(ENV):
        p = Path(explicit or os.environ[ENV]).expanduser()
        p = p / "config.yaml" if p.is_dir() else p
        if not p.exists():
            raise ConfigError(f"No settings file at {p}. Run `tailorsmith init` first, or fix --config / {ENV}.")
        return p.resolve()
    here = Path.cwd()
    for d in [here, *here.parents, ROOT]:
        for c in (d / "config.yaml", d / "workspace" / "config.yaml"):
            if c.exists() and "search:" in c.read_text(encoding="utf-8", errors="ignore"):
                return c.resolve()
    return None


def _country(v) -> str:
    # YAML reads an unquoted NO (Norway) as false
    return "NO" if v is False else str(v).strip().upper()


class Config:
    def __init__(self, path: Path, raw: dict):
        self.file, self.home, self.raw = path, path.parent, _merge(copy.deepcopy(DEFAULTS), raw)
        self.search, self.tracker, self.tailoring, self.extras, self.agent = (self.raw[k] for k in ("search", "tracker", "tailoring", "extras", "agent"))
        self._check()

    # ---- paths
    def path(self, value) -> Path:
        p = Path(os.path.expandvars(str(value))).expanduser()
        return p if p.is_absolute() else self.home / p

    def __getattr__(self, name):      # cfg.data, cfg.output, cfg.master_resume ...: the paths section, resolved
        paths = self.__dict__.get("raw", {}).get("paths", {})
        if name in paths and name != "context":
            return self.path(paths[name])
        raise AttributeError(name)

    @property
    def context(self) -> list[Path]:
        v = self.raw["paths"]["context"]
        return [self.path(x) for x in (v if isinstance(v, list) else [v]) if x]

    @property
    def bullet_files(self) -> list[Path]:
        """Your bullet files. EXAMPLE.md, which `tailorsmith init` writes, is not about you and is never read."""
        return [p for p in sorted(self.bullets.rglob("*.md")) if p.name != "EXAMPLE.md"] if self.bullets.is_dir() else []

    @property
    def excel(self) -> Path | None:
        return self.path(self.tracker["excel"]) if self.tracker["excel"] else None

    # ---- search answers
    @property
    def countries(self) -> list[str]:
        return [_country(c) for c in self.search["countries"]]

    @property
    def flag_years(self) -> int:
        v = self.search["flag_years"]
        return int(v) if v is not None else int(self.search["years_experience"]) + 2

    @property
    def drop_years(self) -> int:
        v = self.search["drop_years"]
        return int(v) if v is not None else max(self.flag_years + 1, int(self.search["years_experience"]) + 3)

    def authorization(self, country: str | None) -> str:
        v = self.search["work_authorization"]
        if isinstance(v, dict):
            v = {_country(k): x for k, x in v.items()}
            return v.get(country or "") or v.get("DEFAULT") or "needs_sponsorship"
        return v

    def fingerprint(self) -> str:
        """Changes when anything that decides a filter result changes: stored jobs are then judged again, with no download."""
        keys = ("roles", "include_titles", "exclude_titles", "exclude_companies", "levels", "senior_titles", "years_experience", "flag_years",
                "drop_years", "degree", "work_authorization", "countries", "places", "extra_places", "remote", "max_age_days")
        h = hashlib.sha256(json.dumps({k: self.search[k] for k in keys}, sort_keys=True, default=str).encode())
        for f in (DATA / "roles.yaml", DATA / "places.yaml", PKG / "filters.py", PKG / "eligibility.py"):
            h.update(f.read_bytes().replace(b"\r\n", b"\n"))
        return h.hexdigest()[:16]

    def _check(self):
        s = self.search
        packs = yaml.safe_load((DATA / "roles.yaml").read_text(encoding="utf-8"))["packs"]
        for k in ("roles", "include_titles", "exclude_titles", "exclude_companies", "levels", "countries", "places", "only_companies", "feeds", "companies"):
            if isinstance(s[k], str):
                s[k] = [s[k]]
            if not isinstance(s[k], list):
                raise ConfigError(f"config.yaml: search.{k} must be a list")
        bad = [r for r in s["roles"] if r not in packs]
        if bad:
            raise ConfigError(f"config.yaml: search.roles has {bad}. Choose from: {', '.join(packs)}")
        if not s["roles"] and not s["include_titles"]:
            raise ConfigError("config.yaml: give at least one of search.roles or search.include_titles")
        bad = [x for x in s["levels"] if x not in LEVELS]
        if bad or not s["levels"]:
            raise ConfigError(f"config.yaml: search.levels has {bad or 'nothing'}. Choose from: {', '.join(LEVELS)}")
        for key, allowed in (("senior_titles", ("check_years", "drop")), ("degree", ("none", "bachelor", "master", "phd")), ("remote", ("any", "only", "no"))):
            if s[key] is False:
                s[key] = "no"
            if s[key] not in allowed:
                raise ConfigError(f"config.yaml: search.{key} is {s[key]!r}. Choose from: {', '.join(allowed)}")
        auth = s["work_authorization"]
        for v in (auth.values() if isinstance(auth, dict) else [auth]):
            if v not in AUTH:
                raise ConfigError(f"config.yaml: search.work_authorization is {v!r}. Choose from: {', '.join(AUTH)}")
        for k in ("years_experience", "max_age_days", "max_minutes", "max_job_pages", "workers"):
            if not isinstance(s[k], (int, float)) or isinstance(s[k], bool) or s[k] < 0:
                raise ConfigError(f"config.yaml: search.{k} must be a number")
        x = self.extras["alerts"]
        if not isinstance(x, list) or [a for a in x if a not in ALERTS]:
            raise ConfigError(f"config.yaml: extras.alerts is {x!r}. Give a list with any of: {', '.join(ALERTS)}")
        known = yaml.safe_load((DATA / "places.yaml").read_text(encoding="utf-8"))
        bad = [c for c in self.countries if c not in known and c not in {_country(k) for k in s["extra_places"]}]
        if bad:
            raise ConfigError(f"config.yaml: search.countries has {bad}. Use two-letter codes (US, CA, GB, IN ...); for a country the kit does not know, "
                              "list its names and cities under search.extra_places")
        if self.drop_years < self.flag_years:
            raise ConfigError("config.yaml: search.drop_years must not be lower than search.flag_years")


def load(explicit: str | None = None) -> Config:
    p = find(explicit)
    if not p:
        raise ConfigError("No config.yaml found. Run `tailorsmith init` to create your workspace.")
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"{p} is not valid YAML: {e}")
    if not isinstance(raw, dict):
        raise ConfigError(f"{p} must hold settings (key: value)")
    return Config(p, raw)
