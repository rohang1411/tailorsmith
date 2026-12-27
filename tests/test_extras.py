"""The optional extras: off without a key, careful with one, and never able to stop the rest."""
import datetime as dt
from email.message import EmailMessage

import pytest
import requests
from conftest import JD, FakeHttp, days_ago

from tailorsmith import extras, inbox, notify, search
from tailorsmith.boards import links
from tailorsmith.boards.firecrawl import clean, looks_empty
from tailorsmith.cli import main
from tailorsmith.search import Search, add
from tailorsmith.store import Store
from tailorsmith.util import HttpError, now_utc

SHELL = "<html><title>Careers</title><body>You need to enable JavaScript to run this app.</body></html>"
KEYS = ("FIRECRAWL_API_KEY", "NTFY_TOPIC", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "EMAIL_ADDRESS", "EMAIL_APP_PASSWORD")


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)


def put(cfg, **kv):
    (cfg.home / "keys.env").write_text("# mine\n" + "\n".join(f"{k}={v}" for k, v in kv.items()), encoding="utf-8")


# ---------------------------------------------------------------- Firecrawl
@pytest.fixture
def shells(make, monkeypatch):
    """Three jobs from a feed: one page is empty without a browser, one refuses, one is fine."""
    row = lambda i, t: {"company_name": f"C{i}", "title": t, "url": f"https://jobs.c{i}.com/{i}", "locations": ["Austin, TX"], "date_posted": 4e9, "active": True, "id": f"f{i}"}
    table = {"feed": [row(1, "Software Engineer"), row(2, "Backend Engineer"), row(3, "Platform Engineer")], "jobs.c1.com": SHELL, "jobs.c2.com": HttpError("HTTP 403", 403),
             "jobs.c3.com": f"<html><body>{JD}</body></html>", "api.firecrawl.dev": {"success": True, "data": {"markdown": "# Job\n" + JD, "metadata": {"title": "Software Engineer", "statusCode": 200}}}}
    http = FakeHttp(table)
    monkeypatch.setattr(search, "Http", lambda *a, **k: http)
    cfg = make(search={"companies_file": "", "roles": ["software"], "feeds": ["https://feed"]})
    return cfg, Store(cfg), table, http


def used(http):
    return sum("firecrawl" in u for u in http.calls)


def test_without_a_key_nothing_is_sent(shells):
    cfg, store, table, http = shells
    r = Search(cfg).run(store)
    assert used(http) == 0 and r["no_text"] == 2 and not store.jobs["feed-f1"].get("has_text")


def test_firecrawl_reads_only_the_page_that_needs_a_browser_and_only_once(shells):
    cfg, store, table, http = shells
    put(cfg, FIRECRAWL_API_KEY="fc-1")
    Search(cfg).run(store, dry=True)
    assert used(http) == 0
    Search(cfg).run(store)
    assert used(http) == 1 and "merchants" in store.jd("feed-f1") and store.jobs["feed-f1"]["has_text"]
    assert not store.jobs["feed-f2"].get("has_text") and store.state["firecrawl"]["pages"] == 1
    table["api.firecrawl.dev"] = {"success": True, "data": {"markdown": "Loading..."}}
    store.jobs["feed-f1"].update(has_text=False)
    store.save()
    Search(cfg).run(store)
    assert used(http) == 1


def test_firecrawl_stops_at_the_daily_limit_and_without_credits(shells):
    cfg, store, table, http = shells
    put(cfg, FIRECRAWL_API_KEY="fc-1")
    with store.edit():
        store.state["firecrawl"] = {"day": f"{now_utc():%Y-%m-%d}", "pages": 30}
    Search(cfg).run(store)
    assert used(http) == 0
    with store.edit():
        store.state["firecrawl"] = {"day": "2020-01-01", "pages": 30}
    table["api.firecrawl.dev"] = HttpError("HTTP 402", 402)
    assert "Firecrawl: no credits left" in Search(cfg).run(store)["failed"]


def test_add_uses_it_too(shells):
    cfg, store, table, http = shells
    with pytest.raises(SystemExit, match="extras.md"):
        add(store, cfg, url="https://jobs.c1.com/1", company="C1")
    put(cfg, FIRECRAWL_API_KEY="fc-1")
    r = add(store, cfg, url="https://jobs.c1.com/1", company="C1")
    assert r["title"] == "Software Engineer" and "merchants" in store.jd(r["id"]) and store.state["firecrawl"]["pages"] == 1


def test_page_text():
    assert looks_empty("x" * 299) and looks_empty("Please enable JavaScript. " * 20) and not looks_empty(JD)
    assert clean("![logo](a.png)\n## **Role**\n[Apply](https://x.y) now\n### Similar jobs\nother") == "Role\nApply now"


def test_an_oracle_site_with_a_name():
    http = FakeHttp({"/hcmUI/": '<link href="/favicon?siteNumber=CX_12">', "siteNumber=CX_12": {"items": [{"Title": "Engineer", "PrimaryLocation": "Austin, TX, United States", "ExternalDescriptionStr": JD}]}})
    j = links.resolve("https://acme.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/careers/job/77", http, "Acme")
    assert j["title"] == "Engineer" and "merchants" in j["jd"]


# ---------------------------------------------------------------- alerts
class Net:
    def __init__(self, monkeypatch, fail=None):
        self.sent, self.fail = [], fail
        monkeypatch.setattr(notify.requests, "post", self.post)

    def post(self, url, **kw):
        if self.fail:
            raise self.fail
        self.sent.append((url, kw))
        r = requests.Response()
        r.status_code = 200
        return r


def test_alerts_need_a_key_and_a_kind(make, monkeypatch):
    net, cfg = Net(monkeypatch), make()
    assert notify.send(cfg, "scores", "x") == {} and not net.sent
    put(cfg, NTFY_TOPIC="topic")
    assert notify.send(cfg, "search", "x") == {} and notify.send(cfg, "scores", "x") == {"ntfy": ""}


def test_only_telegram_and_email_ever_get_the_resume(make, monkeypatch, tmp_path):
    net, pdf = Net(monkeypatch), tmp_path / "r.pdf"
    pdf.write_bytes(b"%PDF")
    rec = {"company": "Acme", "title": "Engineer", "url": "https://a.b", "match_before": 40, "match_after": 80}
    cfg = make()
    put(cfg, NTFY_TOPIC="topic", TELEGRAM_BOT_TOKEN="1:abc", TELEGRAM_CHAT_ID="5")
    notify.resume(cfg, rec, pdf)
    assert [u.rsplit("/", 1)[-1] for u, _ in net.sent] == ["ntfy.sh", "sendMessage"]
    net.sent.clear()
    cfg = make(extras={"send_resume": True})
    notify.resume(cfg, rec, pdf)
    assert "files" not in net.sent[0][1] and net.sent[1][0].endswith("sendDocument") and net.sent[1][1]["files"]


def test_a_failed_alert_shows_no_token_and_stops_nothing(make, monkeypatch, capsys):
    Net(monkeypatch, fail=requests.ConnectionError("url: /bot1:SECRET/sendMessage"))
    cfg = make()
    put(cfg, TELEGRAM_BOT_TOKEN="1:SECRET", TELEGRAM_CHAT_ID="5")
    assert notify.send(cfg, "test", "x") == {"Telegram": "ConnectionError"}
    assert "SECRET" not in capsys.readouterr().out + extras.show(cfg)


def test_a_good_score_is_told_once(make, monkeypatch):
    net, cfg = Net(monkeypatch), make()
    put(cfg, NTFY_TOPIC="topic")
    store = Store(cfg)
    job = lambda i, s: {"id": i, "company": "Acme", "title": f"Engineer {i}", "outcome": "keep", "status": "New", "score": s, "first_seen": days_ago(0), "locations": [], "flags": []}
    with store.edit():
        store.jobs.update(a=job("a", 4.5), b=job("b", 3.9))
        notify.scores(cfg, store)
        notify.scores(cfg, store)
    assert len(net.sent) == 1 and "Engineer a" in net.sent[0][1]["json"]["message"] and "Engineer b" not in net.sent[0][1]["json"]["message"]


def test_extras_command(make, capsys, monkeypatch):
    cfg = make()
    assert main(["--config", str(cfg.home), "extras"]) == 0
    out = capsys.readouterr().out
    assert "[on ]" not in out and all(k in out for k in KEYS)
    assert main(["--config", str(cfg.home), "extras", "--test"]) == 0
    assert main(["--config", str(cfg.home), "applied"]) == 1 and "extras.md" in capsys.readouterr().err


# ---------------------------------------------------------------- the inbox
def job(jid, company, title, status="New", req="", seen=5):
    return {"id": jid, "company": company, "title": title, "status": status, "req_id": req, "outcome": "keep", "first_seen": days_ago(seen), "locations": [], "flags": []}


JOBS = [job("a1", "Acme", "Software Engineer"), job("a2", "Acme", "Software Engineer II"), job("r1", "Acme Robotics", "Backend Engineer", req="JR-12345"),
        job("g1", "Globex Corp", "Data Engineer (Remote)"), job("g2", "Globex Corp", "Platform Engineer", status="Applied"), job("n1", "Initech", "Backend Engineer"), job("n2", "Initech", "Backend Engineer")]


def mail(subject, body="", sender="Hiring <no-reply@greenhouse-mail.io>", days=1):
    m = EmailMessage()
    m["Subject"], m["From"], m["To"], m["Message-ID"] = subject, sender, "me@example.com", f"<{abs(hash(subject + body))}@example.com>"
    m["Date"] = (now_utc() - dt.timedelta(days=days)).strftime("%a, %d %b %Y %H:%M:%S +0000")
    m.set_content(body or "We received your application.")
    return inbox.parse(m.as_bytes())


@pytest.mark.parametrize("m, want", [
    (mail("Thank you for applying to Acme", "Thank you for applying for the Software Engineer role at Acme."), ("applied", ["a1"])),
    (mail("Thanks for applying to Acme!", "We have received your application for the Software Engineer II position."), ("applied", ["a2"])),
    (mail("Application received", "Thank you for applying. Reference JR-12345.", "Acme Robotics <no-reply@myworkday.com>"), ("applied", ["r1"])),
    (mail("Your application to Globex", "We received your application for the Data Engineer position.", "jobs@globex.example"), ("applied", ["g1"])),
    (mail("Thank you for applying to Globex", "We received your application."), ("already", ["g2"])),
    (mail("Thank you for applying to Acme", "We received your application."), ("unsure", ["a1", "a2"])),
    (mail("Thank you for applying to Initech", "We received your application for the Backend Engineer role."), ("unsure", ["n1", "n2"])),
    (mail("Thank you for applying to Acme", "We received your application for the Sales Manager role."), ("unknown", [])),
    (mail("Thank you for applying to Hooli", "We received your application for the Backend Engineer role."), ("unknown", [])),
    (mail("Thank you for applying to Acme", "We received your application for the Software Engineer role.", days=20), ("unknown", []))])
def test_which_job_a_confirmation_means(m, want):
    assert inbox.confirms(m)
    what, rows = inbox.decide(m, JOBS)
    assert (what, [r["id"] for r in rows]) == want


@pytest.mark.parametrize("m", [mail("An update on your application to Acme"), mail("Interview invitation: Software Engineer"), mail("Complete your application to Acme"),
                               mail("Thank you for applying to Acme", "Unfortunately we decided to proceed with other candidates.")])
def test_other_mail_is_left_alone(m):
    assert not inbox.confirms(m)


def test_nothing_changes_without_save_and_your_later_choice_stays(make):
    cfg = make()
    store = Store(cfg)
    m = mail("Thank you for applying to Acme", "Thank you for applying for the Software Engineer role at Acme.")
    with store.edit():
        store.jobs.update({j["id"]: dict(j) for j in JOBS})
        assert "Would set" in inbox.run(store, [m], save=False)[0] and store.jobs["a1"]["status"] == "New"
        assert inbox.run(store, [m], save=True) and store.jobs["a1"]["status"] == "Applied"
        assert store.jobs["a1"]["applied_at"][:10] == f"{m['date']:%Y-%m-%d}"
        store.set_status(store.jobs["a1"], "New")
        assert inbox.run(store, [m], save=True) == [] and store.jobs["a1"]["status"] == "New"


def test_the_mailbox_is_read_only(make, monkeypatch):
    raw = {b"1": b"Subject: Thank you for applying to Acme\r\nFrom: a@b.c\r\nMessage-ID: <1>\r\n\r\nWe received your application.", b"2": b"Subject: Your application is due\r\nFrom: a@b.c\r\n\r\nx"}
    log = []

    class Imap:
        def __init__(self, host, port, timeout):
            log.append(host)

        def login(self, u, p):
            log.append((u, p))

        def select(self, folder, readonly):
            log.append((folder, readonly))
            return "OK", [b"2"]

        def search(self, charset, *q):
            return "OK", [b"1 2" if q[-1] in ('"application"', '"applying"') else b""]

        def fetch(self, ids, what):
            assert "PEEK" in what
            return "OK", [x for i in ids.split(",") for x in ((i.encode() + b" (BODY[] {9}", raw[i.encode()]), b")")]

        def logout(self):
            log.append("out")
    monkeypatch.setattr(inbox.imaplib, "IMAP4_SSL", Imap)
    cfg = make()
    put(cfg, EMAIL_ADDRESS="me@example.com", EMAIL_APP_PASSWORD="abcd efgh")
    got = inbox.fetch(cfg, 30)
    assert [m["subject"] for m in got] == ["Thank you for applying to Acme"]
    assert log == ["imap.gmail.com", ("me@example.com", "abcd efgh"), ('"INBOX"', True), "out"]


def test_an_email_goes_only_to_yourself(make, monkeypatch, tmp_path):
    got = []

    class Smtp:
        def __init__(self, host, port, timeout):
            got.append(host)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def login(self, *a):
            got.append(a)

        def send_message(self, m):
            got.append(m)
    monkeypatch.setattr(notify.smtplib, "SMTP_SSL", Smtp)
    pdf = tmp_path / "Jordan.pdf"
    pdf.write_bytes(b"%PDF")
    cfg = make()
    put(cfg, EMAIL_ADDRESS="me@example.com", EMAIL_APP_PASSWORD="pw")
    assert notify.send(cfg, "resumes", "Résumé\nready", "body", "https://a.b", pdf) == {"email": ""}
    m = got[2]
    assert m["To"] == m["From"] == "me@example.com" and m["Subject"] == "Résumé ready" and [a.get_filename() for a in m.iter_attachments()] == ["Jordan.pdf"]
