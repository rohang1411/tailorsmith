"""Optional alerts to yourself: ntfy, Telegram, email. A channel is on when its keys are set. An alert that fails never stops anything."""
from __future__ import annotations

import smtplib
from email.message import EmailMessage
from pathlib import Path

import requests

from . import keys, rank
from .store import NEW
from .util import log

ON_GMAIL = {"SMTP": "smtp.gmail.com", "IMAP": "imap.gmail.com"}


def host(cfg, kind: str) -> str:
    return keys.get(cfg, f"EMAIL_{kind}_HOST", ON_GMAIL[kind])


def _post(url, **kw):
    r = requests.post(url, timeout=20, **kw)
    if not r.ok:
        why = ""
        try:
            why = str(r.json().get("description") or r.json().get("error") or "")
        except ValueError:
            pass
        raise RuntimeError(f"HTTP {r.status_code} {why[:120]}".strip())


def _ntfy(cfg, title, body, url, file):        # the topic name is the only lock, so it gets public facts about jobs and never a file
    _post(keys.get(cfg, "NTFY_SERVER", "https://ntfy.sh"), json={"topic": keys.get(cfg, "NTFY_TOPIC"), "title": title[:200], "message": body[:3500], **({"click": url} if url else {})})


def _telegram(cfg, title, body, url, file):
    api, chat = f"https://api.telegram.org/bot{keys.get(cfg, 'TELEGRAM_BOT_TOKEN')}", keys.get(cfg, "TELEGRAM_CHAT_ID")
    text = "\n".join(x for x in (title, body, url) if x)
    if file:
        with open(file, "rb") as f:
            _post(f"{api}/sendDocument", data={"chat_id": chat, "caption": text[:1000]}, files={"document": (Path(file).name, f, "application/pdf")})
    else:
        _post(f"{api}/sendMessage", json={"chat_id": chat, "text": text[:4000], "disable_web_page_preview": True})


def _email(cfg, title, body, url, file):
    me = keys.get(cfg, "EMAIL_ADDRESS")
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = me, me, " ".join(title.split())[:200]
    m.set_content("\n\n".join(x for x in (body, url) if x) + "\n")
    if file:
        m.add_attachment(Path(file).read_bytes(), maintype="application", subtype="pdf", filename=Path(file).name)
    with smtplib.SMTP_SSL(host(cfg, "SMTP"), 465, timeout=30) as s:
        s.login(me, keys.get(cfg, "EMAIL_APP_PASSWORD"))
        s.send_message(m)


CHANNELS = {"ntfy": (("NTFY_TOPIC",), _ntfy), "Telegram": (("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"), _telegram), "email": (("EMAIL_ADDRESS", "EMAIL_APP_PASSWORD"), _email)}


def channels(cfg) -> list[str]:
    return [n for n, (need, _) in CHANNELS.items() if all(keys.get(cfg, k) for k in need)]


def send(cfg, kind: str, title: str, body: str = "", url: str = "", file=None) -> dict[str, str]:
    """Tell the person on every channel that is on. Returns {channel: "" or what went wrong}."""
    out = {}
    if kind != "test" and kind not in cfg.extras["alerts"]:
        return out
    for name in channels(cfg):
        try:
            CHANNELS[name][1](cfg, title, body, url, file)
            out[name] = ""
        except Exception as e:      # the text of a network error can hold the address, and with it the Telegram token
            out[name] = str(e) if isinstance(e, RuntimeError) else "the login was refused" if isinstance(e, smtplib.SMTPAuthenticationError) else type(e).__name__
            log(f"WARNING the {name} alert was not sent: {out[name]}")
    return out


# ---------------------------------------------------------------- what is worth an alert
def _lines(rows, cfg, n=10) -> str:
    def one(r):
        s = f"{r['score']:.1f}  " if r.get("score") is not None else f"~{r['est']}%  " if r.get("est") is not None else ""
        return f"{s}{r['company']}, {r['title']}\n{r.get('url', '')}"
    return "\n\n".join(one(r) for r in rows[:n]) + (f"\n\n... and {len(rows) - n} more" if len(rows) > n else "")


def search(cfg, found):
    if found and "search" in cfg.extras["alerts"]:
        rows = sorted(found, key=lambda r: -rank.rank(r, cfg))
        send(cfg, "search", f"{len(rows)} new job{'s' * (len(rows) != 1)} found", _lines(rows, cfg))


def scores(cfg, store):
    """Every new job with a good score, once. Call it inside store.edit()."""
    if "scores" not in cfg.extras["alerts"] or not channels(cfg):
        return
    rows = [r for r in store.live() if r.get("status", NEW) == NEW and not r.get("closed") and not r.get("alerted") and (r.get("score") or 0) >= float(cfg.extras["alert_min_score"])
            and rank.fresh_enough(r, cfg.tracker["today_max_age_days"])]
    if rows:
        rows.sort(key=lambda r: -rank.rank(r, cfg))
        if "" in send(cfg, "scores", f"{len(rows)} good match{'es' * (len(rows) != 1)}", _lines(rows, cfg)).values():
            for r in rows:
                r["alerted"] = True


def resume(cfg, rec, pdf):
    send(cfg, "resumes", f"Resume ready: {rec['company']}, {rec['title']}", f"Keyword match {rec.get('match_before')}% before, {rec.get('match_after')}% after. Read review.md before you apply.",
         rec.get("url", ""), pdf if cfg.extras["send_resume"] else None)
