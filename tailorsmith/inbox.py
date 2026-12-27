"""Optional: find application confirmations in your inbox and match them to your jobs (`tailorsmith applied`).

Runs on your computer over IMAP, opens the mailbox read-only, and uses plain text rules, no model. Only one clear match changes a
Status; anything else is shown for you to decide.
"""
from __future__ import annotations

import datetime as dt
import email
import email.policy
import imaplib
import re
from email.utils import parseaddr, parsedate_to_datetime

from . import keys
from .notify import host
from .store import AFTER_APPLY, APPLIED, NEW, SKIPPED
from .util import clean_text, iso, now_utc, parse_time

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()        # IMAP wants English names, whatever the computer's language
SUBJECT = re.compile(r"thank(?:s| you) for (?:applying|your application|submitting|your interest)|application (?:received|submitted|confirmation|was sent|has been (?:received|submitted))|"
                     r"received your application|your application (?:to|for|was sent|has been)|successfully (?:applied|submitted)|you(?:'ve| have)? applied|applying (?:to|at|for)", re.I)
NOT_SUBJECT = re.compile(r"update on|status update|follow.?up|unfortunately|regret|not (?:be )?moving forward|not selected|other candidates|invitation|interview|assessment|apply now|"
                         r"is hiring|job alert|recommended|reminder|(?:complete|finish|start) your application", re.I)
NOT_BODY = re.compile(r"unfortunately|regret to inform|not be moving forward|decided to (?:move forward|proceed) with (?:other|another)|not selected", re.I)
BODY = re.compile(r"(?:received|submitted) your application|your application (?:has been|was) (?:received|submitted|sent)|thank(?:s| you) for applying|you(?:'ve| have)(?: officially)? applied|"
                  r"application (?:is|has been) (?:received|complete|submitted)|we(?:'ve| have) received", re.I)
TITLES = [re.compile(p) for p in (
    r"(?:[Aa]pplication|[Aa]pplied|[Aa]pplying) (?:for|to) (?:the |our )?(?:position of |role of )?([^|\n]{3,120}?) (?:[Pp]osition|[Rr]ole|[Oo]pening|[Jj]ob)\b",
    r"(?:[Pp]osition|[Rr]ole) of (?:the )?([^|\n.]{3,120}?)(?: at |[.,]|$)",
    r"(?:[Aa]pplication|[Aa]pplying) (?:for|to) (?:the )?(.{3,120}?) at [A-Z0-9][\w .,&'-]{0,50}$")]
# senders that write for many companies: their name says nothing about the employer
SHARED = ("ashbyhq.com", "greenhouse-mail.io", "greenhouse.io", "myworkday.com", "myworkdayjobs.com", "icims.com", "lever.co", "smartrecruiters.com", "workablemail.com", "workable.com", "gem.com",
          "linkedin.com", "indeed.com", "jobvite.com", "taleo.net", "successfactors.com", "successfactors.eu", "oraclecloud.com", "eightfold.ai", "ultipro.com", "paylocity.com", "brassring.com",
          "avature.net", "rippling.com", "bamboohr.com", "recruitee.com", "teamtailor.com", "gmail.com", "google.com")


def norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"['\u2019]", "", str(s or "").lower().replace("&", " and "))).strip()


def has(text: str, words: str) -> bool:
    return bool(words) and f" {words} " in f" {text} "


def loose(title: str) -> str:
    return norm(re.sub(r"\([^)]*\)", " ", title or ""))


# ---------------------------------------------------------------- reading
def fetch(cfg, days: int) -> list[dict]:
    """Messages whose subject looks like a confirmation: {id, date, subject, sender, body}."""
    me, pw = keys.get(cfg, "EMAIL_ADDRESS"), keys.get(cfg, "EMAIL_APP_PASSWORD")
    if not me or not pw:
        raise SystemExit("EMAIL_ADDRESS and EMAIL_APP_PASSWORD are not set in keys.env. docs/extras.md shows how to get an app password.")
    d = now_utc() - dt.timedelta(days=days)
    since = f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year}"
    try:
        M = imaplib.IMAP4_SSL(host(cfg, "IMAP"), 993, timeout=60)
    except OSError as e:
        raise SystemExit(f"{host(cfg, 'IMAP')} did not answer ({type(e).__name__})")
    out = []
    try:
        try:
            M.login(me, pw)
        except imaplib.IMAP4.error:
            raise SystemExit("The mail login was refused. It needs an app password, not your normal one (docs/extras.md).")
        ok, _ = M.select('"' + keys.get(cfg, "EMAIL_FOLDER", "INBOX") + '"', readonly=True)
        if ok != "OK":
            raise SystemExit("EMAIL_FOLDER in keys.env is not a folder of this mailbox")
        ids = set()
        for word in ("application", "applying", "applied", "submitting", "interest"):         # whole words: Gmail does not search inside them
            ids |= set((M.search(None, "SINCE", since, "SUBJECT", f'"{word}"')[1][0] or b"").split())
        ids = sorted(ids, key=int)
        want = []
        for i in range(0, len(ids), 100):
            for part in M.fetch(b",".join(ids[i:i + 100]).decode(), "(BODY.PEEK[HEADER.FIELDS (SUBJECT)])")[1]:
                if isinstance(part, tuple) and _subject(str(email.message_from_bytes(part[1], policy=email.policy.default)["subject"] or "")):
                    want.append(part[0].split()[0].decode())
        for n in want:
            part = next((p for p in M.fetch(n, "(BODY.PEEK[])")[1] if isinstance(p, tuple)), None)
            if part:
                out.append(parse(part[1]))
    finally:
        try:
            M.logout()
        except (OSError, imaplib.IMAP4.error):
            pass
    return [m for m in out if parseaddr(m["sender"])[1].lower() != me.lower()]


def parse(raw: bytes) -> dict:
    m = email.message_from_bytes(raw, policy=email.policy.default)
    try:
        date = parsedate_to_datetime(str(m["date"]))
        date = date if date.tzinfo else date.replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        date = now_utc()
    try:
        part = m.get_body(("plain", "html"))
        body = part.get_content() if part else ""
    except (LookupError, KeyError, ValueError):
        body = ""
    return {"id": str(m["message-id"] or "").strip(), "date": date, "subject": clean_text(str(m["subject"] or "")), "sender": str(m["from"] or ""),
            "body": " ".join(re.sub(r"\(?https?://\S+", " ", clean_text(body)).split())[:6000]}


# ---------------------------------------------------------------- deciding
def _subject(s: str) -> bool:
    s = clean_text(s)
    return bool(SUBJECT.search(s)) and not NOT_SUBJECT.search(s)


def confirms(m) -> bool:
    head = m["body"][:1500]
    return _subject(m["subject"]) and not NOT_BODY.search(head) and bool(BODY.search(head) or re.search(r"applying|application (?:received|submitted)|you applied", m["subject"], re.I))


def company_of(m, names: list[str]) -> list[str]:
    """The tracker's companies this message is about: from the subject and sender, or else from the first lines."""
    who, addr = parseaddr(m["sender"])
    dom = addr.lower().rpartition("@")[2]
    label = "" if any(dom == s or dom.endswith("." + s) for s in SHARED) else (dom.split(".")[-2] if dom.count(".") else dom)
    keyed = {n: re.sub(r" (?:inc|llc|corp|corporation|co|company|ltd|limited|plc)$", "", norm(n)) for n in names}

    def hits(text, label=""):
        got = [n for n, k in keyed.items() if len(k) >= 3 and (has(text, k) or label and re.sub(r"(?:jobs|careers|talent|recruiting|hr)$", "", label) == k.replace(" ", ""))]
        return [n for n in got if not any(o != n and has(keyed[o], keyed[n]) and keyed[o] != keyed[n] for o in got)]       # "Acme" inside "Acme Robotics": the longer name
    return hits(norm(f"{m['subject']} | {who}"), label) or hits(norm(m["body"][:600]))


def title_of(m) -> str:
    for text in (m["subject"], m["body"][:4000]):
        for rx in TITLES:
            x = rx.search(text)
            if x:
                t = re.sub(r"\(\s*(?:job\s*)?id:?[^)]*\)|\bid:?\s*\d+\b", " ", x.group(1), flags=re.I).strip(" \"'.")
                if t and len(t.split()) <= 14 and not re.search(r"[.!?;] ", t):
                    return " ".join(t.split())
    return ""


def decide(m, jobs: list[dict]) -> tuple[str, list[dict]]:
    """("applied", [job]), ("already", jobs), ("unsure", jobs) or ("unknown", [])."""
    names = company_of(m, sorted({r["company"] for r in jobs}))
    if len({norm(n) for n in names}) != 1:
        return "unknown", []
    late = m["date"] + dt.timedelta(days=1)
    rows = [r for r in jobs if r["company"] in names and (parse_time(r.get("first_seen")) or late) <= late]       # listed after the email: not the one
    text = norm(m["subject"] + " " + m["body"])
    t = title_of(m)
    hit = [r for r in rows if re.search(r"\d", str(r.get("req_id") or "")) and len(str(r["req_id"])) >= 4 and has(text, norm(r["req_id"]))]
    if not hit and t:
        hit = [r for r in rows if norm(r["title"]) == norm(t)] or [r for r in rows if loose(r["title"]) == loose(t)]
        if not hit:
            a = set(loose(t).split())
            near = [r for r in rows if len(a & (b := set(loose(r["title"]).split()))) / max(1, len(a | b)) >= 0.75]
            return ("unsure", near) if near else ("unknown", [])
    elif not hit:
        hit = [r for r in rows if len(loose(r["title"]).split()) >= 3 and has(text, loose(r["title"]))]
        hit = [r for r in hit if not any(o is not r and loose(o["title"]) != loose(r["title"]) and has(loose(o["title"]), loose(r["title"])) for o in hit)]
        if not hit:                     # the message names no role
            rows = [r for r in rows if r.get("status", NEW) != SKIPPED]
            done = [r for r in rows if r.get("status") in AFTER_APPLY]
            return ("already", done) if done else ("unsure", rows) if rows else ("unknown", [])
    done = [r for r in hit if r.get("status") in AFTER_APPLY]
    return ("already", done) if done else ("applied", hit) if len(hit) == 1 else ("unsure", hit)


def run(store, messages, save: bool) -> list[str]:
    """What the confirmations say, as lines to print. With save, clear matches become Applied, dated by the message."""
    seen, out = store.state.setdefault("mail", []), []
    unknown = 0
    for m in sorted(messages, key=lambda m: m["date"]):
        if m["id"] in seen or not confirms(m):
            continue
        what, rows = decide(m, [r for r in store.jobs.values() if r.get("outcome") != "drop" or r.get("status", NEW) != NEW])
        day = f"{m['date']:%Y-%m-%d}"
        if what == "applied":
            r = rows[0]
            if save:
                r["applied_at"] = iso(m["date"])
                store.set_status(r, APPLIED)
            out.append(f"{'Applied' if save else 'Would set Applied'} ({day}): {r['company']}, {r['title']}")
        elif what == "unsure":
            out.append(f"Not sure which ({day}): {rows[0]['company']}. If it is one of these, run `tailorsmith mark Applied <id>`:" + "".join(f"\n    {r['id']}  {r['title']}" for r in rows[:4])
                       + (f"\n    ... and {len(rows) - 4} more" if len(rows) > 4 else ""))
        unknown += what == "unknown"
        if save and m["id"]:
            seen.append(m["id"])
    del seen[:-1000]
    if unknown:
        out.append(f"{unknown} confirmation(s) for jobs that are not in your tracker.")
    return out
