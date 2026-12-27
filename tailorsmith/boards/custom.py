"""Readers for big-company career sites with their own search pages.

These sites change without notice. Each reader checks the shape of the answer and raises ShapeError, so a redesign shows up as a
failing board in the search summary, and the company's jobs still arrive through the feeds (search.feeds) meanwhile.
"""
from __future__ import annotations

import json
import re
import time
from urllib.parse import quote

from ..util import clean_text, iso, parse_time
from .. import places
from . import ShapeError, need, paged
from .ats import _job, ld_jobposting, ld_locations


class Amazon:
    def list_jobs(self, b, http, ctx, company="Amazon"):
        where = "".join(f"&country%5B%5D={places.iso3(c)}" for c in ctx.countries)

        def page(i):
            d = http.json("GET", "https://www.amazon.jobs/en/search.json?base_query=&sort=recent" + where
                          + f"&result_limit=100&offset={i * 100}")
            rows = need(d, "jobs")
            jobs = []
            for j in rows:
                jobs.append(_job("amzn", j.get("id_icims") or j.get("id"), company, j.get("title"),
                                 [j.get("normalized_location") or j.get("location", "")], j.get("posted_date"),
                                 "https://www.amazon.jobs" + j.get("job_path", ""),
                                 "Description\n" + clean_text(j.get("description")) + "\nBasic Qualifications\n"
                                 + clean_text(j.get("basic_qualifications")) + "\nPreferred Qualifications\n"
                                 + clean_text(j.get("preferred_qualifications")),
                                 j.get("id_icims"), j.get("team", {}).get("label", "") if isinstance(j.get("team"), dict) else j.get("job_category", "")))
            return jobs, d.get("hits")
        return paged(page, ctx, 100)

    def detail(self, b, http, job):
        return job


class Apple:
    """jobs.apple.com v1 API (CSRF token from /api/v1/CSRFToken, search, jobDetails). 20 per page, newest first."""

    def _token(self, http):
        r = http.get("https://jobs.apple.com/api/v1/CSRFToken")
        tok = r.headers.get("x-apple-csrf-token") or r.headers.get("X-Apple-CSRF-Token")
        if not tok:
            raise ShapeError("no CSRF token header")
        return tok

    def list_jobs(self, b, http, ctx, company="Apple"):
        h = {"x-apple-csrf-token": self._token(http), "Content-Type": "application/json"}

        def page(i):
            body = {"query": "", "filters": {"locations": [f"postLocation-{places.iso3(c)}" for c in ctx.countries]}, "page": i + 1, "locale": "en-us",
                    "sort": "newest", "format": {"longDate": "MMMM D, YYYY", "mediumDate": "MMM D, YYYY"}}
            d = http.json("POST", "https://jobs.apple.com/api/v1/search", json=body, headers=h)
            res = need(d, "res")
            rows = need(res, "searchResults")
            jobs = []
            for j in rows:
                locs = [", ".join(x for x in (l.get("city"), l.get("stateProvince"), l.get("countryName")) if x)
                        for l in j.get("locations") or []]
                pid = j.get("positionId") or j.get("id")
                jobs.append(_job("aapl", pid, company, j.get("postingTitle"), locs, j.get("postDateInGMT") or j.get("postingDate"),
                                 f"https://jobs.apple.com/en-us/details/{pid}/{j.get('transformedPostingTitle', '')}",
                                 clean_text(j.get("jobSummary")), pid, (j.get("team") or {}).get("teamName", "")))
                jobs[-1]["_short"] = True
                jobs[-1]["_h"] = h
            return jobs, res.get("totalRecords")
        return paged(page, ctx, 20)

    def detail(self, b, http, job):
        pid = job["id"].split("-", 1)[1]
        h = job.get("_h") or {"x-apple-csrf-token": self._token(http)}
        d = need(http.json("GET", f"https://jobs.apple.com/api/v1/jobDetails/{pid}?locale=en-us", headers=h), "res")
        parts = []
        for k, head in (("jobSummary", "Summary"), ("description", "Description"), ("minimumQualifications", "Minimum Qualifications"),
                        ("preferredQualifications", "Preferred Qualifications"), ("eeoContent", "")):
            if d.get(k):
                parts.append((head + "\n" if head else "") + clean_text(d[k]))
        if not parts:
            raise ShapeError("empty job details")
        job["jd"] = "\n\n".join(parts)
        locs = [", ".join(x for x in (l.get("city"), l.get("stateProvince"), l.get("countryName")) if x) for l in d.get("locations") or []]
        job["locations"] = [l for l in locs if l] or job["locations"]
        job.pop("_short", None)
        job.pop("_h", None)
        return job


class Google:
    """google.com/about/careers results pages embed the jobs as JSON in AF_initDataCallback; 20 per page."""

    def list_jobs(self, b, http, ctx, company="Google"):
        def page(i):
            r = http.get("https://www.google.com/about/careers/applications/jobs/results"
                         "?" + "".join(f"location={quote(places.label(c))}&" for c in ctx.countries) + f"sort_by=date&page={i + 1}")
            rows = _google_rows(r.text)
            jobs = []
            for row in rows:
                jid, title = str(row[0]), row[1]
                htmls = [x for x in _strings(row) if "<" in x and len(x) > 40]
                locs = _google_locs(row)
                jobs.append(_job("goog", jid, company, title, locs, None,
                                 f"https://www.google.com/about/careers/applications/jobs/results/{jid}",
                                 clean_text("\n".join(htmls)), jid))
            return jobs, None
        return paged(page, ctx, 20)

    def detail(self, b, http, job):
        return job


def _google_rows(page_html):
    m = re.search(r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(\[.*?\]), sideChannel", page_html, re.S)
    if not m:
        raise ShapeError("no ds:1 data block")
    data = json.loads(m.group(1))
    rows = data[0] if data and isinstance(data[0], list) else []
    rows = [r for r in rows if isinstance(r, list) and len(r) > 2 and isinstance(r[1], str)]
    if not rows and "jobs/results/" in page_html and "No jobs" not in page_html:
        raise ShapeError("ds:1 block has no job rows")
    return rows


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, list):
        for y in x:
            yield from _strings(y)


def _google_locs(row):
    locs = []
    for x in row:
        if isinstance(x, list) and x and all(isinstance(y, list) for y in x):
            for y in x:
                if y and isinstance(y[0], str) and ("," in y[0] or "USA" in y[0]) and len(y[0]) < 80:
                    locs.append(y[0])
    return list(dict.fromkeys(locs))


class Meta:
    """Meta's search needs a page session token; new Meta jobs come from the feeds and
    each job page is read through its schema.org JobPosting. list_jobs therefore returns nothing itself."""

    def list_jobs(self, b, http, ctx, company="Meta"):
        return [], False

    def detail(self, b, http, job):
        r = http.get(job["url"])
        p = ld_jobposting(r.text)
        if not p:
            raise ShapeError("no JobPosting on the Meta job page")
        job["jd"] = clean_text(p.get("description"))
        job["locations"] = ld_locations(p) or job["locations"]
        return job


class Uber:
    """Uber's careers site (jobs.uber.com, since late 2026; the old uber.com/api search is gone). The page is a Next.js page whose
    first load carries the 10 newest jobs as JSON inside self.__next_f.push(...) script chunks (id, title, exact publish time, team,
    locations, link); the page and pagesize parameters are ignored by the server, so only those 10 can be read. That is enough to
    catch a new job within the hour unless more than 10 open between two polls (the feeds cover new-grad roles meanwhile).
    A new job's own page is read for the text (schema.org JobPosting)."""
    URL = "https://jobs.uber.com/en/jobs/"   # the bare address is refused (403) to cloud servers; any query string is let through
    CHUNK = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')

    @staticmethod
    def payload(page_html: str):
        """The decoded text of the page's script chunks, joined."""
        parts = []
        for m in Uber.CHUNK.finditer(page_html):
            try:
                parts.append(json.loads('"' + m.group(1) + '"'))
            except ValueError:
                continue
        return "".join(parts)

    @staticmethod
    def parse_page(page_html: str):
        """(jobs, total): jobs are dicts id/title/url/posted/locations/team, as the page lists them."""
        text = Uber.payload(page_html)
        m = re.search(r'"initialData":\s*', text)
        if not m:
            raise ShapeError("jobs.uber.com page has no initialData job list (site redesign?)")
        try:
            data, _ = json.JSONDecoder().raw_decode(text, m.end())
            rows = data["jobs"]
        except (ValueError, KeyError, TypeError) as e:
            raise ShapeError(f"jobs.uber.com job list could not be read: {type(e).__name__}") from e
        jobs = []
        for r in rows:
            if not (r.get("Id") and r.get("Title")):
                continue
            locs = []
            for l in r.get("Locations") or []:
                name = l.get("Address") or ", ".join(x for x in (l.get("City"), l.get("Region"), l.get("Country")) if x)
                if name and name not in locs:
                    locs.append(name)
            url = ((r.get("Urls") or [{}])[0].get("Url")) or f"/en/jobs/{r['Id']}/"
            jobs.append({"id": str(r["Id"]), "title": clean_text(r["Title"]), "url": "https://jobs.uber.com" + url, "posted": r.get("DisplayDate"),
                         "locations": locs, "team": clean_text(r.get("AdditionalText") or ", ".join(r.get("Teams") or []))})
        return jobs, data.get("totalJobs")

    def list_jobs(self, b, http, ctx, company="Uber"):
        r = http.get(f"{self.URL}?page=1&_={int(time.time())}", headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"})
        rows, total = self.parse_page(r.text)
        if not rows:
            raise ShapeError("jobs.uber.com page lists no jobs (site redesign?)")
        out = [_job("uber", c["id"], company, c["title"], c["locations"], c["posted"], c["url"], "", c["id"], c["team"]) for c in rows]
        return out, False   # only the newest few are visible, so nothing can be called closed from this list

    def detail(self, b, http, job):
        r = http.get(job["url"])
        p = ld_jobposting(r.text)
        if p:
            job["jd"] = clean_text(p.get("description"))
            job["locations"] = ld_locations(p) or job["locations"]
            job["posted"] = iso(parse_time(p.get("datePosted"))) or job.get("posted")
        m = (re.search(r'(?is)<meta[^>]+property="article:published_time"[^>]+content="([^"]+)"', r.text)
             or re.search(r'(?is)<meta[^>]+content="([^"]+)"[^>]+property="article:published_time"', r.text))
        if m:   # the exact time beats the date-only value
            job["posted"] = iso(parse_time(m.group(1))) or job.get("posted")
        return job


class Goldman:
    """Goldman Sachs (higher.gs.com): the GraphQL service behind the site. Roles come newest first with their posting time and
    full text in the list, so no job page is read."""
    URL = "https://api-higher.gs.com/gateway/api/v1/graphql"
    QUERY = ("query GetRoles($searchQueryInput: RoleSearchQueryInput!) { roleSearch(searchQueryInput: $searchQueryInput) { totalCount items "
             "{ roleId jobTitle corporateTitle jobFunction division descriptionHtml lastPostedDate createdDate "
             "locations { primary state country city } externalSource { sourceId } } } }")
    PAGE = 50

    def list_jobs(self, b, http, ctx, company="Goldman Sachs"):
        def page(i):
            body = {"operationName": "GetRoles", "query": self.QUERY, "variables": {"searchQueryInput": {
                "page": {"pageSize": self.PAGE, "pageNumber": i}, "sort": {"sortStrategy": "POSTED_DATE", "sortOrder": "DESC"},
                "filters": [], "experiences": ["PROFESSIONAL", "EARLY_CAREER"], "searchTerm": ""}}}
            d = http.json("POST", self.URL, json=body, headers={"Accept": "application/json"})
            if d.get("errors"):
                raise ShapeError("graphql error: " + str(d["errors"][0].get("message"))[:120])
            rs = need(d, "data", "roleSearch")
            jobs = []
            for r in need(rs, "items"):
                locs = [", ".join(x for x in (l.get("city"), l.get("state"), l.get("country")) if x) for l in r.get("locations") or []]
                sid = (r.get("externalSource") or {}).get("sourceId") or str(r["roleId"]).split("_")[0]
                jobs.append(_job("gs", r["roleId"], company, r.get("jobTitle"), locs, r.get("lastPostedDate") or r.get("createdDate"),
                                 f"https://higher.gs.com/roles/{sid}", clean_text(r.get("descriptionHtml")), sid,
                                 " / ".join(x for x in (r.get("division"), r.get("jobFunction")) if x)))
            return jobs, rs.get("totalCount")
        return paged(page, ctx, self.PAGE)

    def detail(self, b, http, job):
        return job


class IBM:
    def list_jobs(self, b, http, ctx, company="IBM"):
        def page(i):
            body = {"appId": "careers", "scopes": ["careers2"], "query": {"bool": {"must": []}},
                    "post_filter": {"terms": {"field_keyword_05": [places.label(c) for c in ctx.countries]}}, "size": 100, "from": i * 100,
                    "sort": [{"dcdate": "desc"}], "lang": "zz", "localLang": "zz", "sm": {"query": "", "lang": "zz"},
                    "_source": ["_id", "title", "url", "description", "field_keyword_17", "field_keyword_08",
                                "field_keyword_18", "field_keyword_19", "dcdate"]}
            d = http.json("POST", "https://www-api.ibm.com/search/api/v2", json=body)
            hits = need(d, "hits", "hits")
            jobs = []
            for h in hits:
                s = h.get("_source") or {}
                url = s.get("url", "")
                native = re.search(r"(\d{4,})", url)
                jobs.append(_job("ibm", native.group(1) if native else h.get("_id"), company, s.get("title"),
                                 [s.get("field_keyword_19") or s.get("field_keyword_17") or places.label(ctx.countries[0])], s.get("dcdate"),
                                 url, "", native.group(1) if native else "", s.get("field_keyword_08", "")))
            total = (d.get("hits") or {}).get("total")
            return jobs, total.get("value") if isinstance(total, dict) else total
        return paged(page, ctx, 100)

    def detail(self, b, http, job):
        r = http.get(job["url"])
        p = ld_jobposting(r.text)
        if p:
            job["jd"] = clean_text(p.get("description"))
            job["locations"] = ld_locations(p) or job["locations"]
        else:
            m = re.search(r'(?is)<div[^>]+class="[^"]*(article__content|job-description)[^"]*"[^>]*>(.*)', r.text)
            job["jd"] = clean_text((m.group(2) if m else r.text)[:60000])
        return job


class Atlassian:
    def list_jobs(self, b, http, ctx, company="Atlassian"):
        d = http.json("GET", "https://www.atlassian.com/endpoint/careers/listings")
        if not isinstance(d, list):
            raise ShapeError("expected a list of listings")
        out = []
        for j in d:
            post = j.get("portalJobPost") or {}
            jd = "\n\n".join(clean_text(j.get(k)) for k in ("overview", "responsibilities", "qualifications"))
            out.append(_job("atl", j.get("id"), company, j.get("title"), j.get("locations") or [], post.get("updatedDate"),
                            post.get("portalUrl") or f"https://www.atlassian.com/company/careers/details/{j.get('id')}",
                            jd, post.get("id", ""), j.get("category", "")))
        return out, True

    def detail(self, b, http, job):
        return job


class FeedOnly:
    """A company whose own site cannot be read by a script. Its jobs come from the feeds, and each job page is read directly."""

    def list_jobs(self, b, http, ctx, company=""):
        return [], False

    def detail(self, b, http, job):
        return job
