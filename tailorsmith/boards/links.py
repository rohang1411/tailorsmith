"""Read one job from a link (`tailorsmith add <url>` and jobs that came from a feed).

Known ATS links go to that ATS's API; anything else is read as a page (schema.org JobPosting first, then
the page text). If the JD can't be read, the job is still recorded with a flag, never dropped for it.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from ..util import clean_text
from .ats import _job, ld_jobposting, ld_locations


def site_label(host: str) -> str:
    """The company part of a career-site host: jobs.citi.com and www.citi.com are both "citi" (the first label was "jobs"
    for every company on a jobs. site, so their ids would collide)."""
    labels = host.split(":")[0].lower().split(".")
    i = -3 if len(labels) >= 3 and labels[-2] in ("co", "com", "org", "ac", "gov") else -2
    return re.sub(r"[^a-z0-9]+", "", labels[i] if len(labels) >= -i else labels[0]) or "site"


def resolve(url: str, http, company: str = "") -> dict:
    u = urlparse(url)
    host, path = u.netloc.lower(), u.path
    try:
        m = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", url) or (
            re.search(r"greenhouse\.io/embed/job_app", url) and None)
        if "greenhouse.io" in host:
            q = parse_qs(u.query)
            slug, jid = (m.group(1), m.group(2)) if m else ((q.get("for") or [""])[0], (q.get("token") or [""])[0])
            if slug and jid:
                j = http.json("GET", f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{jid}")
                return _job(f"gh-{slug}", jid, company, j.get("title"), [(j.get("location") or {}).get("name", "")],
                            j.get("first_published") or j.get("updated_at"), j.get("absolute_url") or url, clean_text(j.get("content")))
        if host.endswith("lever.co"):
            parts = [p for p in path.split("/") if p]
            if len(parts) >= 2:
                j = http.json("GET", f"https://api.lever.co/v0/postings/{parts[0]}/{parts[1]}?mode=json")
                cat = j.get("categories") or {}
                txt = [j.get("descriptionPlain", "")] + [l.get("text", "") + "\n" + clean_text(l.get("content")) for l in j.get("lists") or []]
                return _job(f"lv-{parts[0]}", parts[1], company, j.get("text"), cat.get("allLocations") or [cat.get("location", "")],
                            j.get("createdAt"), j.get("hostedUrl") or url, "\n".join(txt) + "\n" + (j.get("additionalPlain") or ""))
        if "ashbyhq.com" in host:
            parts = [p for p in path.split("/") if p]
            if len(parts) >= 2:
                d = http.json("GET", f"https://api.ashbyhq.com/posting-api/job-board/{parts[0]}?includeCompensation=false")
                for j in d.get("jobs", []):
                    if j.get("id") == parts[1]:
                        return _job(f"ab-{parts[0]}", j["id"], company, j.get("title"), [j.get("location", "")],
                                    j.get("publishedAt"), j.get("jobUrl") or url, clean_text(j.get("descriptionPlain")))
        if host == "apply.workable.com":
            parts = [p for p in path.split("/") if p]
            if len(parts) >= 3 and parts[1] == "j":
                from .ats import Workable
                wk = Workable()
                d = http.json("GET", f"https://apply.workable.com/api/v2/accounts/{parts[0]}/jobs/{parts[2]}")
                locs = wk._places(d.get("location") or {}) if isinstance(d.get("location"), dict) else []
                return _job(f"wk-{parts[0]}", parts[2], company, d.get("title"), locs, d.get("published") or d.get("created"),
                            url, wk._body(d), "", d.get("department") or "", "")
        if "myworkdayjobs.com" in host:
            m = re.search(r"myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)(/job/.+)$", url)
            if m:
                tenant = host.split(".")[0]
                d = http.json("GET", f"https://{host}/wday/cxs/{tenant}/{m.group(1)}{m.group(2)}")
                info = d.get("jobPostingInfo") or {}
                return _job(f"wd-{tenant}", info.get("jobReqId") or m.group(2).rsplit("_", 1)[-1], company, info.get("title"),
                            [info.get("location", "")] + list(info.get("additionalLocations") or []), info.get("startDate"),
                            info.get("externalUrl") or url, clean_text(info.get("jobDescription")), info.get("jobReqId"))
        if host.endswith("oraclecloud.com"):
            m = re.search(r"/sites/([\w-]+)/job/(\d+)", path)
            if m:
                site = m.group(1)
                if not re.fullmatch(r"CX(_\d+)?", site):       # a site with a name: its page says which number is behind it
                    n = re.search(r"siteNumber[^A-Za-z]{1,12}(CX(?:_\d+)?)\b", http.get(url).text)
                    site = n.group(1) if n else site
                d = http.json("GET", f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true&finder=ById;Id=%22{m.group(2)}%22,siteNumber={site}")
                it = (d.get("items") or [None])[0]
                if it:
                    return _job(f"orc-{host.split('.')[0]}", m.group(2), company, it.get("Title"), [it.get("PrimaryLocation", "")], it.get("ExternalPostedStartDate"), url,
                                "\n\n".join(clean_text(it.get(k)) for k in ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr")))
        if "smartrecruiters.com" in host:
            parts = [p for p in path.split("/") if p]
            if len(parts) >= 2:
                jid = parts[1].split("-")[0]
                d = http.json("GET", f"https://api.smartrecruiters.com/v1/companies/{parts[0]}/postings/{jid}")
                secs = (d.get("jobAd") or {}).get("sections") or {}
                loc = d.get("location") or {}
                return _job(f"sr-{parts[0].lower()}", jid, company, d.get("name"),
                            [", ".join(x for x in (loc.get("city"), loc.get("region"), (loc.get("country") or "").upper()) if x)],
                            d.get("releasedDate"), url, "\n\n".join(clean_text((v or {}).get("text")) for v in secs.values()))
    except Exception as e:  # fall through to the page reader
        last = e
    else:
        last = None
    r = http.get(url)
    p = ld_jobposting(r.text)
    native = re.sub(r"\W+", "", path.rstrip("/").rsplit("/", 1)[-1])[:40] or "x"
    pref = "url-" + site_label(host)
    if p:
        org = p.get("hiringOrganization")
        org = clean_text(org.get("name") if isinstance(org, dict) else org)
        return _job(pref, native, company or org, clean_text(p.get("title")), ld_locations(p), p.get("datePosted"), url,
                    clean_text(p.get("description")))
    title = re.search(r"(?is)<title>(.*?)</title>", r.text)
    job = _job(pref, native, company, clean_text(title.group(1)) if title else "", [], None, url,
               clean_text(re.sub(r"(?is)<(nav|header|footer)[^>]*>.*?</\1>", " ", r.text))[:40000])
    if last:
        job["_note"] = f"ATS API failed ({last}); read the page instead"
    return job
