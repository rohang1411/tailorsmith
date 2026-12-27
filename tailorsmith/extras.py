"""The optional extras: which are on, and do they work (`tailorsmith extras`)."""
from __future__ import annotations

import requests

from . import keys, notify
from .boards.firecrawl import API

ABOUT = [
    ("Firecrawl", ("FIRECRAWL_API_KEY",), "reads job pages that need a browser", "such jobs are listed without their text; paste it with `tailorsmith add <url> --jd file`"),
    ("ntfy", ("NTFY_TOPIC",), "alerts on your phone, no account", "look at the tracker"),
    ("Telegram", ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"), "alerts in Telegram, with the PDF if you want", "look at the tracker"),
    ("email", ("EMAIL_ADDRESS", "EMAIL_APP_PASSWORD"), "alerts by email, and `tailorsmith applied` finds confirmations in your inbox", "set Status to Applied yourself"),
]


def status(cfg) -> list[dict]:
    out = [{"name": n, "on": all(keys.get(cfg, k) for k in need), "missing": [k for k in need if not keys.get(cfg, k)], "does": does, "without": without, "where": "keys.env"} for n, need, does, without in ABOUT]
    out.append({"name": "Google Sheet", "on": bool(cfg.tracker["google_sheet"]["enabled"]), "missing": ["tracker.google_sheet"], "does": "the tracker online and on your phone", "without": "the Excel file", "where": "config.yaml"})
    out.append({"name": "agent command", "on": bool(cfg.agent["command"]), "missing": ["agent.command"], "does": "`tailorsmith run` and `tailorsmith daily` start your agent", "without": "open your agent and ask it", "where": "config.yaml"})
    return out


def show(cfg) -> str:
    out = ["Everything here is optional. How to set each one up: docs/extras.md\n"]
    for x in status(cfg):
        out.append(f"[{'on ' if x['on'] else 'off'}] {x['name']}: {x['does']}" + ("" if x["on"] else f"\n      Needs {', '.join(x['missing'])} in {x['where']}. Without it: {x['without']}."))
    return "\n".join(out)


def test(cfg) -> tuple[str, int]:
    """Try every extra that is on. Sends one test alert to yourself; spends no Firecrawl page."""
    out, bad = [], 0

    def say(name, err, ok="works"):
        nonlocal bad
        bad += bool(err)
        out.append(f"[{'FIX' if err else 'ok'}] {name}: {err or ok}")
    key = keys.get(cfg, "FIRECRAWL_API_KEY")
    if key:
        try:
            r = requests.get(f"{API}/team/credit-usage", headers={"Authorization": f"Bearer {key}"}, timeout=30)
            left = (r.json().get("data") or {}).get("remainingCredits") if r.ok else None
            say("Firecrawl", "" if r.ok else f"the key was refused (HTTP {r.status_code})", f"works, {left} pages left")
        except (requests.RequestException, ValueError) as e:
            say("Firecrawl", f"did not answer ({type(e).__name__})")
    token = keys.get(cfg, "TELEGRAM_BOT_TOKEN")
    if token and not keys.get(cfg, "TELEGRAM_CHAT_ID"):
        say("Telegram", _chats(token))
    for name, err in notify.send(cfg, "test", "tailorsmith", "This is a test. Alerts work.").items():
        say(f"{name} alert", err, "sent")
    if keys.get(cfg, "EMAIL_ADDRESS") and keys.get(cfg, "EMAIL_APP_PASSWORD"):
        from . import inbox
        try:
            n = len(inbox.fetch(cfg, 30))
            say("inbox", "", f"works, {n} message(s) in 30 days look like application confirmations")
        except SystemExit as e:
            say("inbox", str(e))
        except Exception as e:
            say("inbox", type(e).__name__)
    return "\n".join(out) or "No extra with a key is on. docs/extras.md shows how to set them up.", bad


def _chats(token: str) -> str:
    try:
        r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=30)
        rows = r.json().get("result") or [] if r.ok else None
    except (requests.RequestException, ValueError) as e:
        return f"did not answer ({type(e).__name__})"
    if rows is None:
        return "the token was refused. Copy it again from @BotFather"
    chats = {c["id"]: c.get("first_name") or c.get("title") or "" for u in rows for c in [(u.get("message") or {}).get("chat")] if c}
    if not chats:
        return "send your bot any message in Telegram, then run this again"
    return "put your own chat into keys.env: " + "; ".join(f"TELEGRAM_CHAT_ID={i} ({n})" for i, n in chats.items())
