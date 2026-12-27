"""Adapters for the standard applicant tracking systems."""
from __future__ import annotations

import json
import re
import threading
import time
from urllib.parse import quote, quote_plus

from ..util import clean_text, iso, parse_time
from . import ShapeError, need, paged


def _text(v):
    """Some boards give a list (Ashby departments) or a dict where a plain string is expected."""
    if isinstance(v, (list, tuple)):
        return "; ".join(str(x).strip() for x in v if x)
    if isinstance(v, dict):
        return str(v.get("name") or v.get("label") or "")
    return str(v).strip() if v else ""


def _job(prefix, native, company, title, locations, posted, url, jd="", req_id="", team="", remote=""):
    return {"id": f"{prefix}-{native}", "company": company, "title": (title or "").strip(),
            "locations": [l for l in (locations or []) if l], "posted": iso(parse_time(posted)) if posted else None,
            "url": url, "jd": jd, "req_id": str(req_id or ""), "team": _text(team), "remote": _text(remote)}


class Greenhouse:
    """Public job board API. One call returns every open job; with content=true (the default) each job carries its text.
    Startup boards set light: true: the list has no text (a board can be megabytes), and detail() reads one job when it is new."""

    def list_jobs(self, b, http, ctx, company=""):
        slug = b["slug"]
        light = bool(b.get("light"))
        data = http.json("GET", f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs" + ("" if light else "?content=true"))
        jobs = need(data, "jobs")
        out = []
        for j in jobs:
            locs = [need(j, "location").get("name", "")] + [o.get("location") or o.get("name", "") for o in j.get("offices", [])]
            meta = {m.get("name", "").lower(): m.get("value") for m in j.get("metadata") or [] if isinstance(m, dict)}
            out.append(_job(f"gh-{slug}", j["id"], company, j.get("title"), list(dict.fromkeys(l for l in locs if l)),
                            j.get("first_published") or j.get("updated_at"), j.get("absolute_url"),
                            clean_text(j.get("content")), j.get("requisition_id") or j.get("internal_job_id"),
                            ", ".join(d.get("name", "") for d in j.get("departments", [])), str(meta.get("remote") or "")))
        return out, True

    def detail(self, b, http, job):
        if job.get("jd") or not b.get("light"):
            return job
        native = job["id"].rsplit("-", 1)[-1]
        d = http.json("GET", f"https://boards-api.greenhouse.io/v1/boards/{b['slug']}/jobs/{native}")
        job["jd"] = clean_text(d.get("content"))
        job["team"] = job.get("team") or ", ".join(x.get("name", "") for x in d.get("departments") or [])
        if not job["locations"]:
            job["locations"] = [(d.get("location") or {}).get("name", "")]
        return job


class Workable:
    """Workable's public widget API (what its embeddable careers widget calls): one call lists the board with each job's text."""

    @staticmethod
    def _places(j):
        out = []
        for p in j.get("locations") or []:
            if isinstance(p, dict) and not p.get("hidden"):
                out.append(", ".join(x for x in (p.get("city"), p.get("region") or p.get("state"), p.get("country")) if x))
        flat = ", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)
        return [l for l in dict.fromkeys(out or [flat]) if l]

    @staticmethod
    def _body(d):
        parts = [clean_text(d.get(k)) for k in ("description", "requirements", "benefits")]
        return "\n\n".join(dict.fromkeys(p for p in parts if p))

    def list_jobs(self, b, http, ctx, company=""):
        slug = b["slug"]
        data = http.json("GET", f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true")
        out = []
        for j in need(data, "jobs"):
            code = j.get("shortcode") or j.get("code")
            if not code or not j.get("title"):
                continue
            out.append(_job(f"wk-{slug}", code, company or data.get("name") or slug, j.get("title"), self._places(j),
                            j.get("published_on") or j.get("created_at"),
                            j.get("url") or j.get("shortlink") or f"https://apply.workable.com/{slug}/j/{code}/",
                            self._body(j), "", j.get("department") or "", "Remote" if j.get("telecommuting") else ""))
        return out, True

    def detail(self, b, http, job):
        if job.get("jd"):
            return job
        d = http.json("GET", f"https://apply.workable.com/api/v2/accounts/{b['slug']}/jobs/{job['id'].rsplit('-', 1)[-1]}")
        job["jd"] = self._body(d)
        return job


class Ashby:
    def list_jobs(self, b, http, ctx, company=""):
        slug = b["slug"]
        data = http.json("GET", f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=false")
        out = []
        for j in need(data, "jobs"):
            if j.get("isListed") is False:
                continue
            locs = [j.get("location", "")] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
            country = ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
            if country and not any(country.lower() in l.lower() for l in locs):
                locs.append(f"{j.get('location', '')}, {country}")
            remote = "Remote" if j.get("isRemote") or j.get("workplaceType") == "Remote" else (j.get("workplaceType") or "")
            out.append(_job(f"ab-{slug}", j["id"], company, j.get("title"), list(dict.fromkeys(l for l in locs if l)),
                            j.get("publishedAt"), j.get("jobUrl"),
                            clean_text(j.get("descriptionPlain") or j.get("descriptionHtml")), "", j.get("team") or j.get("department"), remote))
        return out, True

    def detail(self, b, http, job):
        return job


class Lever:
    def list_jobs(self, b, http, ctx, company=""):
        slug = b["slug"]
        data = http.json("GET", f"https://api.lever.co/v0/postings/{slug}?mode=json")
        if not isinstance(data, list):
            raise ShapeError("expected a list of postings")
        out = []
        for j in data:
            cat = j.get("categories") or {}
            locs = cat.get("allLocations") or [cat.get("location", "")]
            if j.get("country") and not any(j["country"] in l for l in locs):
                locs = locs + [f"{cat.get('location', '')}, {j['country']}"]
            parts = [j.get("descriptionPlain") or clean_text(j.get("description"))]
            for lst in j.get("lists") or []:
                parts.append(lst.get("text", ""))
                parts.append(clean_text(lst.get("content", "")))
            parts.append(j.get("additionalPlain") or clean_text(j.get("additional")))
            out.append(_job(f"lv-{slug}", j["id"], company, j.get("text"), locs, j.get("createdAt"), j.get("hostedUrl"),
                            "\n".join(p for p in parts if p), "", cat.get("team", ""), j.get("workplaceType", "")))
        return out, True

    def detail(self, b, http, job):
        return job


class SmartRecruiters:
    def list_jobs(self, b, http, ctx, company=""):
        slug = b["slug"]

        def page(i):
            d = http.json("GET", f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100&offset={i * 100}")
            rows = need(d, "content")
            jobs = []
            for j in rows:
                loc = j.get("location") or {}
                txt = ", ".join(x for x in (loc.get("city"), loc.get("region"), (loc.get("country") or "").upper()) if x)
                if loc.get("remote"):
                    txt = (txt + " (Remote)").strip()
                jobs.append(_job(f"sr-{slug.lower()}", j["id"], company, j.get("name"), [txt], j.get("releasedDate"),
                                 f"https://jobs.smartrecruiters.com/{slug}/{j['id']}", "", j.get("refNumber", ""),
                                 (j.get("department") or {}).get("label", ""), "Remote" if loc.get("remote") else ""))
            return jobs, d.get("totalFound")
        return paged(page, ctx, 100)

    def detail(self, b, http, job):
        native = job["id"].rsplit("-", 1)[-1]
        d = http.json("GET", f"https://api.smartrecruiters.com/v1/companies/{b['slug']}/postings/{native}")
        secs = need(d, "jobAd", "sections")
        job["jd"] = "\n\n".join(clean_text((secs.get(k) or {}).get("text")) for k in
                                ("jobDescription", "qualifications", "additionalInformation", "companyDescription"))
        job["url"] = d.get("postingUrl") or job["url"]
        return job


def wd_req(bullets, path: str) -> str:
    """The requisition id in a Workday posting: the bullet that looks like one (bullets can also hold labels such as
    'Spotlight Job'), else the id at the end of the job path."""
    for b in bullets or []:
        if re.fullmatch(r"[A-Za-z]{0,4}[-_]?\d{3,}[\w-]*", str(b).strip()):
            return str(b).strip()
    m = re.search(r"_([A-Za-z]{0,4}[-_]?\d{3,}[\w]*?)(?:-\d)?$", path)
    return m.group(1) if m else path.rsplit("/", 1)[-1]


_WD_LOCK = threading.Lock()
_WD_LAST = [0.0]
WD_GAP = 0.9   # seconds between any two Workday calls: it answers 429 to an address that reads many companies in a burst


def _wd_wait():
    with _WD_LOCK:
        gap = time.monotonic() - _WD_LAST[0]
        if gap < WD_GAP:
            time.sleep(WD_GAP - gap)
        _WD_LAST[0] = time.monotonic()


class Workday:
    """Workday's career-site JSON (the same calls the site makes). 20 jobs per page, newest first."""

    def _base(self, b):
        return f"https://{b['host']}/wday/cxs/{b['tenant']}/{b['site']}"

    def list_jobs(self, b, http, ctx, company=""):
        base = self._base(b)

        def page(i):
            body = {"appliedFacets": {}, "limit": 20, "offset": i * 20, "searchText": ""}
            origin = f"https://{b['host']}"
            hdr = {"Content-Type": "application/json"}
            if not b.get("plain"):
                hdr.update({"Origin": origin, "Referer": f"{origin}/{b['site']}"})
            _wd_wait()
            d = http.json("POST", base + "/jobs", json=body, headers=hdr)
            rows = need(d, "jobPostings")
            jobs = []
            for j in rows:
                path = j.get("externalPath") or ""
                if not path or not j.get("title"):
                    continue
                req = wd_req(j.get("bulletFields"), path)
                native = req
                loc = j.get("locationsText") or ""
                jobs.append(_job(f"wd-{b['tenant']}", native, company, j.get("title"), [loc], _wd_posted(j.get("postedOn")),
                                 f"https://{b['host']}/{b['site']}{path}", "", req, "", ""))
                jobs[-1]["_path"] = path
            return jobs, d.get("total") if i == 0 else None
        jobs, complete = paged(page, ctx, 20)
        return jobs, complete

    def detail(self, b, http, job):
        path = job.get("_path") or "/job/" + job["url"].split("/job/", 1)[-1]
        _wd_wait()
        d = http.json("GET", self._base(b) + path)
        info = need(d, "jobPostingInfo")
        locs = [info.get("location", "")] + list(info.get("additionalLocations") or [])
        if info.get("country", {}).get("descriptor") if isinstance(info.get("country"), dict) else False:
            locs.append(f"{info.get('location', '')}, {info['country']['descriptor']}")
        job["locations"] = [l for l in locs if l] or job["locations"]
        job["jd"] = clean_text(info.get("jobDescription"))
        job["posted"] = iso(parse_time(info.get("startDate"))) or job.get("posted")
        job["req_id"] = info.get("jobReqId") or job.get("req_id")
        job["url"] = info.get("externalUrl") or job["url"]
        job["remote"] = info.get("remoteType") or job.get("remote", "")
        return job


def _wd_posted(s):
    """'Posted Today' / 'Posted Yesterday' / 'Posted 3 Days Ago' -> ISO date; '30+ Days Ago' -> 31 days ago."""
    import datetime as dt
    from ..util import now_utc
    if not s:
        return None
    s = s.lower()
    if "today" in s:
        return iso(now_utc())
    if "yesterday" in s:
        return iso(now_utc() - dt.timedelta(days=1))
    m = re.search(r"(\d+)\s+days? ago", s)
    m = m or re.search(r"(\d+)\+ days? ago", s)
    if m:
        return iso(now_utc() - dt.timedelta(days=int(m.group(1)) + ("+" in s)))
    return None


class Eightfold:
    """Eightfold career sites (Microsoft, Netflix, Qualcomm, PayPal). Tries the v2 API, then the newer PCSX API."""

    def list_jobs(self, b, http, ctx, company=""):
        host, domain = b["host"], b["domain"]
        pref = f"ef-{domain.split('.')[0]}"
        mode = {"api": None}

        def page(i):
            start = i * 10
            if mode["api"] in (None, "v2"):
                try:
                    d = http.json("GET", f"https://{host}/api/apply/v2/jobs?domain={domain}&start={start}&num=10&sort_by=timestamp")
                    rows = need(d, "positions")
                    mode["api"] = "v2"
                    jobs = [_job(pref, p["id"], company, p.get("name"), p.get("locations") or [p.get("location", "")],
                                 p.get("t_create"), p.get("canonicalPositionUrl") or f"https://{host}/careers/job/{p['id']}",
                                 clean_text(p.get("job_description")), p.get("display_job_id") or p.get("ats_job_id"),
                                 p.get("department", ""), p.get("work_location_option", "")) for p in rows]
                    return jobs, d.get("count")
                except Exception:
                    if mode["api"] == "v2":
                        raise
                    mode["api"] = "pcsx"
            d = http.json("GET", f"https://{host}/api/pcsx/search?domain={domain}&query=&location=&start={start}&sort_by=timestamp")
            rows = need(d, "data", "positions")
            jobs = [_job(pref, p["id"], company, p.get("name"), p.get("standardizedLocations") or p.get("locations") or [],
                         p.get("postedTs") or p.get("creationTs"), f"https://{host}{p.get('positionUrl') or '/careers/job/' + str(p['id'])}",
                         "", p.get("displayJobId") or p.get("atsJobId"), p.get("department", ""), p.get("workLocationOption", ""))
                    for p in rows]
            return jobs, (d.get("data") or {}).get("count")
        return paged(page, ctx, 10)

    def detail(self, b, http, job):
        host, domain = b["host"], b["domain"]
        native = job["id"].rsplit("-", 1)[-1]
        try:
            d = http.json("GET", f"https://{host}/api/apply/v2/jobs/{native}?domain={domain}")
            job["jd"] = clean_text(d.get("job_description"))
            job["locations"] = d.get("locations") or job["locations"]
        except Exception:
            d = http.json("GET", f"https://{host}/api/pcsx/position_details?position_id={native}&domain={domain}")
            data = need(d, "data")
            job["jd"] = clean_text(data.get("jobDescription"))
            job["locations"] = data.get("standardizedLocations") or data.get("locations") or job["locations"]
        return job


class Oracle:
    """Oracle Recruiting Cloud requisitions endpoint, newest postings first, 25 per page."""

    def list_jobs(self, b, http, ctx, company=""):
        host, site = b["host"], b["site"]

        def page(i):
            finder = (f"findReqs;siteNumber={site},facetsList=LOCATIONS,limit=25,offset={i * 25},sortBy=POSTING_DATES_DESC")
            url = (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true"
                   f"&expand=requisitionList.secondaryLocations&finder={quote(finder, safe='=;,')}")
            d = http.json("GET", url)
            item = need(d, "items", 0)
            rows = need(item, "requisitionList")
            jobs = []
            for r in rows:
                locs = [r.get("PrimaryLocation", "")] + [s.get("Name", "") for s in r.get("secondaryLocations") or []]
                if r.get("PrimaryLocationCountry"):
                    locs[0] = f"{locs[0]}, {r['PrimaryLocationCountry']}"
                jobs.append(_job(f"orc-{host.split('.')[0]}", r["Id"], company, r.get("Title"), locs, r.get("PostedDate"),
                                 f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{r['Id']}",
                                 clean_text(r.get("ShortDescriptionStr")), r["Id"], r.get("Department", ""),
                                 r.get("WorkplaceType", "")))
                jobs[-1]["_short"] = True
            return jobs, item.get("TotalJobsCount")
        return paged(page, ctx, 25)

    def detail(self, b, http, job):
        host, site = b["host"], b["site"]
        native = job["id"].rsplit("-", 1)[-1]   # the host can hold hyphens (fa-extu-saasfaprod1), the requisition id cannot
        url = (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
               f"&finder=ById;Id=%22{native}%22,siteNumber={site}")
        d = http.json("GET", url)
        it = need(d, "items", 0)
        job["jd"] = "\n\n".join(clean_text(it.get(k)) for k in
                                ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr"))
        job.pop("_short", None)
        return job


class Jibe:
    """Jibe/iCIMS career sites with /api/jobs (AMD). Full description in the list."""

    def list_jobs(self, b, http, ctx, company=""):
        host = b["host"]

        def page(i):
            d = http.json("GET", f"https://{host}/api/jobs?page={i + 1}&limit=100&sortBy=posted_date&descending=true&internal=false")
            rows = need(d, "jobs")
            jobs = []
            for r in rows:
                j = r.get("data") or r
                locs = [j.get("full_location") or ", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)]
                locs += [l.get("full_location", "") if isinstance(l, dict) else str(l) for l in j.get("additional_locations") or []]
                jobs.append(_job(f"jb-{host.split('.')[1] if host.count('.') > 1 else host}", j.get("req_id") or j.get("slug"),
                                 company, j.get("title"), locs, j.get("posted_date") or j.get("create_date"),
                                 j.get("apply_url") or f"https://{host}/jobs/{j.get('slug') or j.get('req_id')}",
                                 clean_text(j.get("description")) + "\n" + clean_text(j.get("qualifications")),
                                 j.get("req_id"), j.get("department") or j.get("category", ""), ""))
            return jobs, d.get("totalCount") or d.get("count")
        return paged(page, ctx, 100)

    def detail(self, b, http, job):
        return job


class Avature:
    """Avature career sites (Bloomberg). HTML only: links to /JobDetail/ pages; JD read from the page."""

    def list_jobs(self, b, http, ctx, company=""):
        host, path = b["host"], b.get("path", "careers")

        def page(i):
            r = http.get(f"https://{host}/{path}/SearchJobs/?jobOffset={i * 50}&jobRecordsPerPage=50&sortBy=date")
            found = list(re.finditer(r'href="(https?://[^"]+/JobDetail/[^"]+?/(\d+))"[^>]*>\s*([^<]{3,200}?)\s*<', r.text))
            if not found and i == 0 and "JobDetail" not in r.text:
                raise ShapeError("no JobDetail links on the search page")
            seen, jobs = set(), []
            for m in found:
                url, native, title = m.groups()
                if native in seen:
                    continue
                seen.add(native)
                loc = re.search(r'list-item-location">([^<]+)<', r.text[m.end(): m.end() + 3000])   # EA's cards show the place
                jobs.append(_job(f"av-{host.split('.')[0]}", native, company, clean_text(title), [clean_text(loc.group(1))] if loc else [], None, url))
            return jobs, None
        return paged(page, ctx, 50)

    def detail(self, b, http, job):
        r = http.get(job["url"])
        body = r.text
        locs = re.findall(r'(?is)field__label">\s*Locations?\s*</div>\s*<div[^>]*field__value">\s*(.*?)\s*</div>', body)
        if not locs:   # EA: <strong>Locations</strong>: Shanghai, Shanghai, China<br>
            locs = re.findall(r'(?is)<strong>\s*Locations?\s*</strong>\s*:\s*([^<]+?)(?:&nbsp;|\s)*<br', body)
        if locs:
            job["locations"] = [clean_text(x) for x in locs if clean_text(x)]
        main = re.search(r'(?is)<div[^>]+class="[^"]*(article__content|job-description|section__content)[^"]*"[^>]*>(.*)', body)
        job["jd"] = clean_text((main.group(2) if main else body)[:60000])
        return job


class Talentbrew:
    """Radancy / TalentBrew career sites (Arm, Schwab, Palo Alto Networks, Intuit): HTML search pages that also come as JSON
    from /search-jobs/results. Every card links to /job/<city>/<title>/<org id>/<job id>. The list has no dates, so a new job's
    page is read (detail) for its JSON-LD posting date and text. The sort order is not trusted, so every page is read."""

    CARD = re.compile(r'(?is)<a\b([^>]*?)href="([^"]*?/job/[^"]*?/(\d+))"([^>]*)>(.*?)</a>')

    @classmethod
    def parse_cards(cls, html_text: str, host: str):
        out, seen = [], set()
        matches = list(cls.CARD.finditer(html_text))
        for i, m in enumerate(matches):
            native = m.group(3)
            if native in seen:
                continue
            seen.add(native)
            inner = m.group(5)
            h2 = re.search(r"(?is)<h2[^>]*>(.*?)</h2>", inner)
            title = clean_text(h2.group(1) if h2 else inner) or clean_text(re.search(r'data-title="([^"]*)"', m.group(0)).group(1)
                                                                          if re.search(r'data-title="([^"]*)"', m.group(0)) else "")
            seg = html_text[m.start(): matches[i + 1].start() if i + 1 < len(matches) else m.end() + 1500]
            loc = re.search(r'(?is)class="[^"]*location[^"]*"[^>]*>(.*?)</span>', seg)
            cat = re.search(r'(?is)class="[^"]*category[^"]*"[^>]*>(.*?)</span>', seg)
            req = re.search(r"(?is)Requisition ID:\s*</b>\s*([^<]+)", seg)
            href = m.group(2)
            url = href if href.startswith("http") else f"https://{host}{href}"
            out.append({"native": native, "title": title, "url": url, "location": clean_text(loc.group(1)) if loc else "",
                        "team": clean_text(cat.group(1)) if cat else "", "req": clean_text(req.group(1)) if req else ""})
        return out

    def list_jobs(self, b, http, ctx, company=""):
        host, base = b["host"], b.get("path", "")
        page_size = int(b.get("page_size", 100))
        prefix = f"tb-{host.split('.')[-2]}"
        home = http.get(f"https://{host}{base}/search-jobs").text
        if not self.CARD.search(home) and "search-results" not in home:
            raise ShapeError("no search results on the career site's search page")
        module = re.search(r'data-search-results-module-name="([^"]*)"', home)
        org = re.search(r'/job/[^"\s]*?/(\d+)/\d+"', home)
        params = {"RecordsPerPage": page_size, "SearchResultsModuleName": module.group(1) if module else "Search Results",
                  "SearchFiltersModuleName": "Search Filters", "SearchType": 5, "SortCriteria": 0, "SortDirection": 1,
                  "Distance": 50, "ActiveFacetID": 0}
        if org:
            params["OrganizationIds"] = org.group(1)
        qs = "&".join(f"{k}={quote_plus(str(v))}" for k, v in params.items())
        url = f"https://{host}{base}/search-jobs/results"
        jobs, seen, i, total_pages = [], set(), 1, None
        while i <= ctx.max_pages:
            d = http.json("GET", f"{url}?CurrentPage={i}&{qs}")
            html_text = need(d, "results")   # the JSON also has "filters": the page's filter panel
            if total_pages is None:
                tp = re.search(r'data-total-pages="(\d+)"', html_text)
                total_pages = int(tp.group(1)) if tp else 1
            cards = self.parse_cards(html_text, host)
            if not cards and i == 1:
                raise ShapeError("the results page has no job cards")
            for c in cards:
                if c["native"] in seen:
                    continue
                seen.add(c["native"])
                jobs.append(_job(prefix, c["native"], company, c["title"], [c["location"]], None, c["url"], "", c["req"], c["team"]))
                jobs[-1]["_short"] = True
            if not cards or i >= total_pages:
                return jobs, True
            i += 1
        return jobs, False

    def detail(self, b, http, job):
        r = http.get(job["url"])
        p = ld_jobposting(r.text)
        if p:
            job["jd"] = clean_text(p.get("description"))
            job["locations"] = ld_locations(p) or job["locations"]
            job["posted"] = iso(parse_time(p.get("datePosted"))) or job.get("posted")
        else:
            m = re.search(r'(?is)<(?:div|section)[^>]+class="[^"]*(?:ats-description|job-description)[^"]*"[^>]*>(.*)', r.text)
            job["jd"] = clean_text((m.group(1) if m else r.text)[:60000])
        job.pop("_short", None)
        return job


def ld_jobposting(html_text: str):
    """The first schema.org JobPosting in a page, or None."""
    for m in re.finditer(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html_text):
        try:
            data = json.loads(m.group(1).strip())
        except ValueError:
            continue
        for d in data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []:
            if isinstance(d, dict) and d.get("@type") in ("JobPosting", ["JobPosting"]):
                return d
    return None


def ld_locations(p: dict) -> list:
    locs = []
    jl = p.get("jobLocation") or []
    for l in jl if isinstance(jl, list) else [jl]:
        a = (l or {}).get("address") or {}
        if isinstance(a, dict):
            c = a.get("addressCountry")
            c = c.get("name") if isinstance(c, dict) else c
            locs.append(", ".join(x for x in (a.get("addressLocality"), a.get("addressRegion"), c) if x))
    if p.get("jobLocationType") == "TELECOMMUTE":
        req = p.get("applicantLocationRequirements") or {}
        req = req if isinstance(req, list) else [req]
        locs.append("Remote, " + ", ".join(str(r.get("name", "")) for r in req if isinstance(r, dict)))
    return [l for l in locs if l]
