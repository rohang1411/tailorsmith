"""Which country a location string is in. Free text in, a set of country codes out; an empty set means the text does not say."""
from __future__ import annotations

import re
from functools import lru_cache

import yaml

from .config import DATA, _country
from .util import norm_match

VAGUE = re.compile(r"^\s*(remote|anywhere|hybrid|virtual|in-?office|on-?site|multiple locations?|various|flexible|global|worldwide|"
                   r"\d+\s+locations?|tbd|n/?a|distributed|work from home|wfh)\s*$", re.I)


def _words(items):
    items = sorted({re.escape(str(i).lower()) for i in items if i}, key=len, reverse=True)
    return re.compile(r"(?<![\w])(" + "|".join(items) + r")(?![\w])", re.I) if items else None


class Places:
    def __init__(self, extra: dict | None = None):
        data = yaml.safe_load((DATA / "places.yaml").read_text(encoding="utf-8"))
        self.regions_multi = {k: set(v) for k, v in data.pop("_regions").items()}
        for c, v in (extra or {}).items():
            c = _country(c)
            v = {"cities": v} if isinstance(v, list) else v
            cur = data.setdefault(c, {})
            for k, items in v.items():
                cur[k] = list(cur.get(k) or []) + list(items)
        self.name, self.code, self.region, self.region_code, self.city = {}, {}, {}, {}, {}
        for c, v in data.items():
            for src, dst in (("names", self.name), ("codes", self.code), ("regions", self.region), ("region_codes", self.region_code), ("cities", self.city)):
                for item in v.get(src) or []:
                    dst.setdefault(str(item).lower() if src in ("names", "regions", "cities") else str(item), set()).add(c)
        self.rx_name, self.rx_region, self.rx_city = _words(self.name), _words(self.region), _words(self.city)
        self.rx_multi = _words(self.regions_multi)
        codes = "|".join(sorted(self.code, key=len, reverse=True))
        self.rx_code = re.compile(rf"(?:^|[,\s/(-])({codes})\s*\)?$|^({codes})\s*[,/-]")
        rc = "|".join(self.region_code)
        # "Austin, TX", "Austin - TX", "TX, Austin", "Toronto, ON, CA": a two-letter region counts only next to a comma or a dash
        self.rx_region_code = re.compile(rf"(?:,|\s-)\s*({rc})\b(?!\w)|^\s*({rc})\s*[,-]")

    def countries(self, loc: str) -> set[str]:
        raw = (loc or "").strip()
        n = norm_match(raw)
        if not raw or VAGUE.match(n):
            return set()
        hits = [m.group(1).lower() for m in self.rx_name.finditer(n)]
        # "New Mexico" is not Mexico
        hits = [h for h in hits if not (h == "mexico" and re.search(r"\bnew mexico\b", n) and not re.search(r"(?<!new )\bmexico\b", n))]
        found = set().union(*(self.name[h] for h in hits)) if hits else set()
        m = re.match(r"^\s*[^,]+,\s*([A-Z]{2})\s*$", raw)      # "Peru, IN" and "Mexico, MO" are U.S. towns; "Bangalore, IN" is handled below
        if found and not (m and m.group(1) in self.region_code and m.group(1) not in found):
            return found
        multi = [m.group(1).lower() for m in self.rx_multi.finditer(n)]
        region = set().union(*(self.region[m.group(1).lower()] for m in self.rx_region.finditer(n)), set())
        city = set().union(*(self.city[m.group(1).lower()] for m in self.rx_city.finditer(n)), set())
        rcodes = set().union(*(self.region_code[next(g for g in m.groups() if g)] for m in self.rx_region_code.finditer(raw)), set())
        m = self.rx_code.search(raw)
        code = self.code[next(g for g in m.groups() if g)] if m else set()
        if re.search(r"\b(ON|BC|QC|AB|MB|NS|NB|NL|SK)\s*,?\s*CA\b", raw):
            return {"CA"}                       # "Vancouver, BC, CA": here CA is Canada, not California
        tail = re.search(r",\s*([A-Z]{2})\s*$", raw)
        if tail and tail.group(1) in city and tail.group(1) not in ("US",):
            return {tail.group(1)}              # "Bangalore, IN" and "Berlin, DE": the code is a state too, but the city is in that country
        if city and code and not (city & code):
            return code                         # "Cambridge, GB"
        for s in (rcodes, region if not city or region & city else set(), code, city, region):
            if s:
                return s if len(s) == 1 or not city & s else city & s
        return set().union(*(self.regions_multi[x] for x in multi)) if multi else set()


@lru_cache(maxsize=4)
def _cached(key):
    return Places(dict(_thaw(key)) if key else None)


def _freeze(v):
    if isinstance(v, dict):
        return tuple(sorted((str(k) if k is not False else "NO", _freeze(x)) for k, x in v.items()))
    return tuple(map(str, v)) if isinstance(v, list) else v


def _thaw(key):
    for k, v in key:
        yield k, ({a: list(b) for a, b in v} if v and isinstance(v[0], tuple) else list(v))


def get(extra: dict | None = None) -> Places:
    return _cached(_freeze(extra) if extra else ())


@lru_cache(maxsize=1)
def _table() -> dict:
    return yaml.safe_load((DATA / "places.yaml").read_text(encoding="utf-8"))


def iso3(country: str) -> str:
    """US -> USA, for sites that filter by the three-letter code."""
    return next((c for c in _table().get(country, {}).get("codes", []) if len(c) == 3), country)


def label(country: str) -> str:
    """US -> United States, for sites that filter by name."""
    if country in ("US", "GB"):
        return {"US": "United States", "GB": "United Kingdom"}[country]
    names = _table().get(country, {}).get("names")
    return names[0].title() if names else country
