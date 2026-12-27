import pytest
import yaml
from conftest import JD, FakeHttp, days_ago

from tailorsmith import boards
from tailorsmith.boards import Ctx, ats, links
from tailorsmith.boards.detect import detect
from tailorsmith.config import DATA


def read(kind, cfg, table, **ctx):
    http = FakeHttp(table)
    jobs, complete = boards.get(kind).list_jobs({"type": kind, **cfg}, http, Ctx(**ctx), company="Acme")
    return jobs, complete, http


def test_greenhouse():
    jobs, complete, _ = read("greenhouse", {"slug": "acme"}, {"boards/acme/jobs": {"jobs": [
        {"id": 7, "title": "Software Engineer", "location": {"name": "Austin, TX"}, "first_published": days_ago(1), "absolute_url": "https://x/7", "content": "&lt;p&gt;Hello &amp;amp; welcome&lt;/p&gt;"}]}})
    assert complete and jobs[0]["id"] == "gh-acme-7" and jobs[0]["locations"] == ["Austin, TX"] and jobs[0]["jd"] == "Hello & welcome"


def test_ashby_lever_workable():
    j, _, _ = read("ashby", {"slug": "acme"}, {"job-board/acme": {"jobs": [{"id": "u1", "title": "SWE", "location": "NYC", "publishedAt": days_ago(0), "jobUrl": "https://x", "descriptionPlain": JD, "department": ["a", "b"]}]}})
    assert j[0]["id"] == "ab-acme-u1" and j[0]["team"] == "a; b"
    j, _, _ = read("lever", {"slug": "acme"}, {"postings/acme": [{"id": "u2", "text": "SWE", "categories": {"location": "NYC"}, "createdAt": 1700000000000, "hostedUrl": "https://x", "descriptionPlain": JD, "lists": []}]})
    assert j[0]["id"] == "lv-acme-u2" and j[0]["posted"].startswith("2023-11")
    j, _, _ = read("workable", {"slug": "acme"}, {"accounts/acme": {"jobs": [{"shortcode": "AB1", "title": "SWE", "city": "Boston", "state": "MA", "country": "United States", "description": JD}]}})
    assert j[0]["id"] == "wk-acme-AB1" and "Boston" in j[0]["locations"][0]


def test_workday_stops_at_known_pages_and_reads_the_page(monkeypatch):
    monkeypatch.setattr(ats, "WD_GAP", 0)

    def page(url, kw):
        o = kw["json"]["offset"]
        return {"total": 400, "jobPostings": [{"title": f"Software Engineer {o + i}", "externalPath": f"/job/Austin/SWE_R{1000 + o + i}", "locationsText": "Austin, TX", "postedOn": "Posted Today", "bulletFields": [f"R{1000 + o + i}"]} for i in range(20)]}
    b = {"host": "acme.wd1.myworkdayjobs.com", "tenant": "acme", "site": "Ext"}
    table = {"/wday/cxs/acme/Ext/jobs": page, "/wday/cxs/acme/Ext/job/": {"jobPostingInfo": {"location": "Austin, TX", "jobDescription": f"<p>{JD}</p>", "startDate": days_ago(2)[:10], "jobReqId": "R1000"}}}
    known = {f"wd-acme-R{i}" for i in range(1020, 1400)}
    jobs, complete, http = read("workday", b, table, known=known)
    assert not complete and len(http.calls) == 3 and jobs[0]["id"] == "wd-acme-R1000"        # one new page, then two known ones
    assert "payments team" in boards.get("workday").detail(b, http, jobs[0])["jd"]


def test_smartrecruiters_slug_with_a_dash():
    b = {"slug": "Acme-Co"}
    t = {"Acme-Co/postings?": {"content": [{"id": "743", "name": "SWE", "location": {"city": "Oslo", "country": "no"}, "releasedDate": days_ago(1)}], "totalFound": 1},
         "Acme-Co/postings/743": {"jobAd": {"sections": {"jobDescription": {"text": JD}}}}}
    jobs, complete, http = read("smartrecruiters", b, t)
    assert complete and jobs[0]["locations"] == ["Oslo, NO"]
    assert "merchants" in boards.get("smartrecruiters").detail(b, http, jobs[0])["jd"]


def test_a_changed_site_is_an_error_not_an_empty_list():
    with pytest.raises(boards.ShapeError):
        read("greenhouse", {"slug": "acme"}, {"boards/acme/jobs": {"message": "moved"}})


def test_link_with_structured_data():
    page = ('<html><title>x</title><script type="application/ld+json">{"@type":"JobPosting","title":"Data Engineer","datePosted":"2026-01-02","hiringOrganization":{"name":"Acme"},'
            '"jobLocation":{"address":{"addressLocality":"Denver","addressRegion":"CO","addressCountry":"US"}},"description":"<p>Build pipelines</p>"}</script></html>')
    j = links.resolve("https://jobs.acme.com/en/jobs/55", FakeHttp({"jobs.acme.com": page}))
    assert (j["company"], j["title"], j["jd"]) == ("Acme", "Data Engineer", "Build pipelines") and "Denver" in j["locations"][0]


@pytest.mark.parametrize("url,want", [
    ("https://boards.greenhouse.io/acme", {"type": "greenhouse", "slug": "acme"}),
    ("https://job-boards.greenhouse.io/acme/jobs/123", {"type": "greenhouse", "slug": "acme"}),
    ("https://jobs.ashbyhq.com/Acme", {"type": "ashby", "slug": "Acme"}),
    ("https://jobs.lever.co/acme/123", {"type": "lever", "slug": "acme"}),
    ("https://apply.workable.com/acme/j/AB/", {"type": "workable", "slug": "acme"}),
    ("https://acme.wd5.myworkdayjobs.com/en-US/External/job/x", {"type": "workday", "host": "acme.wd5.myworkdayjobs.com", "tenant": "acme", "site": "External"})])
def test_detect_from_the_link(url, want):
    assert detect(url, FakeHttp({})) == [want]


def test_detect_from_the_page():
    http = FakeHttp({"acme.com/careers": '<script src="https://boards.greenhouse.io/embed/job_board/js?for=acmeinc"></script>'})
    assert detect("https://acme.com/careers", http) == [{"type": "greenhouse", "slug": "acmeinc"}]


def test_builtin_companies(make):
    from tailorsmith.search import companies, norm_company
    cos = companies(make())
    assert len(cos) > 150 and len({norm_company(c["name"]) for c in cos}) == len(cos)
    assert yaml.safe_load((DATA / "companies.yaml").read_text(encoding="utf-8"))["companies"]
