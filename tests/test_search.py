import pytest
from conftest import JD, FakeHttp, days_ago
from openpyxl import load_workbook

from tailorsmith import score, search, sheets
from tailorsmith.search import Search, add, id_from_url, is_copy
from tailorsmith.store import Store


def gh(*jobs):
    return {"jobs": [{"id": i, "title": t, "location": {"name": loc}, "first_published": days_ago(age), "absolute_url": f"https://boards.greenhouse.io/acme/jobs/{i}", "content": jd} for i, t, loc, age, jd in jobs]}


ONE = (1, "Software Engineer", "Austin, TX", 1, JD)
SENIOR = (2, "Staff Software Engineer", "Austin, TX", 1, JD)
NURSE = (3, "Registered Nurse", "Austin, TX", 1, JD)
FAR = (4, "Software Engineer, Search", "Berlin, Germany", 1, JD + " Search team.")
OLD = (5, "Software Engineer, Maps", "Austin, TX", 90, JD + " Maps team.")


@pytest.fixture
def ws(make, monkeypatch):
    table = {"boards/acme/jobs": gh(ONE, SENIOR, NURSE, FAR, OLD)}
    cfg = make(search={"companies_file": "", "companies": [{"name": "Acme", "boards": [{"type": "greenhouse", "slug": "acme"}]}], "roles": ["software"], "feeds": ["https://feed/list.json"]})
    table["feed/list.json"] = [
        {"company_name": "Acme Inc", "title": "Software Engineer", "url": "https://boards.greenhouse.io/acme/jobs/1", "locations": ["Austin, TX"], "date_posted": 4e9, "active": True, "id": "f1"},
        {"company_name": "Other", "title": "Backend Engineer", "url": "https://jobs.other.com/9", "locations": ["Boston, MA"], "date_posted": 4e9, "active": True, "id": "f2"},
        {"company_name": "Gone", "title": "Backend Engineer", "url": "https://jobs.gone.com/9", "locations": ["Boston, MA"], "date_posted": 4e9, "active": False, "id": "f3"}]
    table["jobs.other.com/9"] = f"<html><title>Backend Engineer</title><body>{JD}</body></html>"
    monkeypatch.setattr(search, "Http", lambda *a, **k: FakeHttp(table))
    return cfg, Store(cfg), table


def test_a_search_keeps_drops_and_remembers(ws):
    cfg, store, table = ws
    r = Search(cfg).run(store)
    assert not r["failed"]
    assert {i: j["outcome"] for i, j in store.jobs.items()} == {"gh-acme-1": "keep", "gh-acme-2": "drop", "feed-f2": "keep"}
    assert (r["keep"], r["drop"], r["other_role"], r["elsewhere"], r["too_old"]) == (2, 1, 1, 1, 1)
    assert "merchants" in store.jd("feed-f2") and store.jobs["gh-acme-1"]["est"] is None      # no profile yet
    assert Search(cfg).run(store)["new"] == 0


def test_closed_after_two_complete_reads(ws):
    cfg, store, table = ws
    Search(cfg).run(store)
    table["boards/acme/jobs"] = gh(SENIOR, NURSE, FAR, OLD)
    table["feed/list.json"] = []
    Search(cfg).run(store)
    assert not store.jobs["gh-acme-1"].get("closed")
    Search(cfg).run(store)
    assert store.jobs["gh-acme-1"]["closed"]


def test_one_broken_board_never_stops_the_rest(ws):
    cfg, store, table = ws
    table["boards/acme/jobs"] = {"error": "x"}
    r = Search(cfg).run(store)
    assert len(r["failed"]) == 1 and "feed-f2" in store.jobs


def test_changed_settings_judge_stored_jobs_again(ws):
    cfg, store, table = ws
    Search(cfg).run(store)
    with store.edit():
        store.jobs["feed-f2"]["status"] = "Picked"
    cfg.search["exclude_titles"] = ["engineer"]
    Search(cfg).run(store)
    assert store.jobs["gh-acme-1"]["outcome"] == "drop" and store.jobs["feed-f2"]["outcome"] == "keep"     # your picks stay


def test_dry_run_saves_nothing(ws):
    cfg, store, _ = ws
    assert Search(cfg).run(store, dry=True)["keep"] == 2
    assert not (cfg.data / "jobs.json").exists()


def test_one_posting_per_city_is_one_job(ws):
    cfg, store, table = ws
    table["boards/acme/jobs"] = gh(ONE, (9, "Software Engineer", "Denver, CO", 1, JD))
    r = Search(cfg).run(store)
    assert r["copies"] == 1 and store.jobs["gh-acme-1"]["locations"] == ["Austin, TX", "Denver, CO"]
    assert not is_copy(JD, JD.replace("payments", "search").replace("Python", "Rust"))


def test_ids_agree_between_feed_links_and_boards():
    assert id_from_url("https://boards.greenhouse.io/acme/jobs/1?gh_src=x") == "gh-acme-1"
    assert id_from_url("https://acme.wd1.myworkdayjobs.com/Ext/job/Austin/SWE_R1000-1") == "wd-acme-R1000"
    assert id_from_url("https://example.com/careers") is None


def test_add_by_hand_is_never_dropped(ws):
    cfg, store, _ = ws
    r = add(store, cfg, jd=JD + "\n- 9+ years of professional software experience", company="Mine", title="Staff Software Engineer", location="Austin, TX")
    assert r["outcome"] == "review" and "your rules would drop" in r["flags"][0]
    with pytest.raises(SystemExit):
        add(store, cfg, jd="short", company="Mine", title="X")


def test_excel_round_trip(ws):
    cfg, store, _ = ws
    Search(cfg).run(store)
    with store.edit():
        assert sheets.sync(store, cfg, quiet=True)["written"]
    wb = load_workbook(cfg.excel)
    assert wb.sheetnames == ["Today", "Jobs", "Applied", "Dropped"]

    def put(tab, jid, col, value):
        ws_ = wb[tab]
        head = [c.value for c in ws_[1]]
        row = next(r for r in ws_.iter_rows(min_row=2) if r[head.index("Job ID")].value == jid)
        row[head.index(col)].value = value
    put("Today", "gh-acme-1", "Tailor", "x")
    put("Jobs", "feed-f2", "Status", "Applied")
    put("Jobs", "feed-f2", "Notes", "referral from Sam")
    put("Dropped", "gh-acme-2", "Restore", "x")
    wb.save(cfg.excel)
    with store.edit():
        assert sheets.sync(store, cfg, quiet=True)["edits"] == 4
    j = store.jobs
    assert (j["gh-acme-1"]["status"], j["feed-f2"]["status"], j["feed-f2"]["applied_at"][:2], j["gh-acme-2"]["outcome"]) == ("Picked", "Applied", "20", "review")
    # an old copy of the file must not undo a newer change made elsewhere
    with store.edit():
        store.set_status(store.jobs["gh-acme-1"], "Skipped")
        sheets.sync(store, cfg, quiet=True)
    assert store.jobs["gh-acme-1"]["status"] == "Skipped"


def test_google_sheet_round_trip(ws):
    cfg, store, _ = ws
    from tailorsmith.sheets.google import GoogleSheet
    Search(cfg).run(store)

    class Session:
        tabs, sent = {}, []

        def request(self, method, url, **kw):
            class R:
                status_code, text = 200, ""
            if ":batchUpdate" in url:
                for q in kw["json"]["requests"]:
                    if "addSheet" in q:
                        self.tabs[q["addSheet"]["properties"]["title"]] = {"id": len(self.tabs) + 1, "rows": []}
                    if "updateCells" in q and "rows" in q["updateCells"]:
                        t = next(t for t in self.tabs.values() if t["id"] == q["updateCells"]["start"]["sheetId"])
                        t["rows"] = [[next(iter(c.get("userEnteredValue", {"x": ""}).values())) for c in r["values"]] for r in q["updateCells"]["rows"]]
                body = {}
            elif "values:batchGet" in url:
                body = {"valueRanges": [{"values": self.tabs[v.strip("'")]["rows"]} for k, v in kw["params"] if k == "ranges"]}
            else:
                body = {"sheets": [{"properties": {"sheetId": v["id"], "title": k, "gridProperties": {"rowCount": 1000, "columnCount": 26}}} for k, v in self.tabs.items()]}
            R.json = staticmethod(lambda: body)
            return R
    cfg.tracker["google_sheet"].update(sheet_id="https://docs.google.com/spreadsheets/d/abc/edit")
    s = Session()
    g = GoogleSheet(cfg, s)
    assert g.id == "abc" and g.read() == {}
    g.write(sheets.tables(store, cfg))
    rows = g.read()["Jobs"]
    assert {r["Job ID"] for r in rows} == {"gh-acme-1", "feed-f2"}
    store.state["synced"]["google"] = {r["Job ID"]: {"status": "New", "notes": ""} for r in rows}
    rows[0]["Tailor"] = True
    assert sheets.take_edits(store, "google", {"Jobs": rows}) == 1


def test_scores(ws, tmp_path):
    cfg, store, _ = ws
    Search(cfg).run(store)
    out = score.shortlist(store, cfg)
    assert "=== gh-acme-1" in out and "merchants" in out
    f = tmp_path / "s.json"
    f.write_text('```json\n[{"id": "gh-acme-1", "score": 4.4, "why": "fits", "gaps": "Go, Rust", "closes": "2030-01-02"}, {"id": "nope", "score": 3}, {"id": "feed-f2", "score": 9}]\n```')
    with store.edit():
        msg = score.take(store, f)
    r = store.jobs["gh-acme-1"]
    assert msg.startswith("Saved 1") and msg.count("NOT SAVED") == 2 and r["gaps"] == ["Go", "Rust"] and "2030-01-02" in r["flags"][0]
    assert [x["id"] for x in score.waiting(store, cfg)] == ["feed-f2"]


def test_a_site_that_says_too_many_requests_rests_for_a_while(ws, monkeypatch):
    cfg, store, table = ws
    http = FakeHttp(table)
    monkeypatch.setattr(search, "Http", lambda *a, **k: http)
    s = Search(cfg)
    s.http = http
    real = s._read_boards
    s._read_boards = lambda *a: (http.blocked.add("workday"), real(*a))[1]
    s.run(store)
    assert "workday" in store.state["resting"]
    Search(cfg).run(store)
    assert http.blocked == {"workday"}
    with store.edit():
        store.state["resting"]["workday"] = days_ago(1)
    Search(cfg).run(store)
    assert http.blocked == set() and store.state["resting"] == {}


def test_workday_gets_time_to_calm_down_and_others_do_not(monkeypatch):
    from tailorsmith import util
    now, answers, asked = [1000.0], [], []
    monkeypatch.setattr(util.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(util.time, "monotonic", lambda: now[0])

    class R:
        def __init__(self, code):
            self.status_code = code
    http = util.Http()
    monkeypatch.setattr(http.s, "request", lambda m, u, **k: (asked.append(now[0]), R(answers.pop(0)))[1])
    answers[:] = [429, 429, 200]
    assert http.get("https://a.wd1.myworkdayjobs.com/x").status_code == 200 and asked[1] - asked[0] >= 20
    answers[:] = [429] * 5
    with pytest.raises(util.Throttled):
        http.get("https://b.wd1.myworkdayjobs.com/x")
    assert not answers and http.blocked == {"workday"}
    answers[:] = [429, 200]
    with pytest.raises(util.Throttled):
        http.get("https://other.com/x")
    assert len(answers) == 1


def test_all_workday_sites_share_one_queue(monkeypatch):
    from tailorsmith import util
    slept, http = [], util.Http(min_interval=1.0)
    monkeypatch.setattr(util.time, "sleep", slept.append)
    for h in ("a.wd1.myworkdayjobs.com", "b.wd5.myworkdayjobs.com", "jobs.other.com"):
        http._wait(h)
    assert len(slept) == 1 and slept[0] > 0.9
