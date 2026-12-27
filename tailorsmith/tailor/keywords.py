"""Matching a job's keywords against text, and the keyword bank (profile/keyword_bank.md)."""
from __future__ import annotations

import datetime
import re

SUFFIX = r"(?:s|es|ies|y|ing|ings|ed|d|e|er|ers|ment|ments|ion|ions|al|ging|ged|able|ible)?"
STRIP = ["ibility", "ability", "ments", "ment", "ings", "ing", "ions", "ion", "ies", "es", "s", "ed"]
# words that name no skill on their own; a keyword made only of these is generic job-posting language
FILLER = set("""improve improving maintain maintaining team teams software quality feature features required requirement development develop
developing systems system experience code facing high usage applications application full lifecycle best practices practice fast paced
fast-paced environment thinking technical problems problem analyze analyzing collaborate collaborative collaborating deadlines deliverables
efficiency efficient events feedback loop growing innovation innovative integrity intelligence internship iteration mission critical near own
initiative peers polished productivity professional growth promote alignment release safe sensitive service operations streamline supporting
adoption qualification trust versatile workflows workflow culture excellence continuous improvement core components needs demonstrating value
dependable educational materials changes oversee project projects execution autonomy codebase foundation solutions solution work works working
opportunities opportunity ability skills skill strong excellent great passion passionate drive driven impact impactful complex challenges
challenging ideas bold with and of the to in for a an on across our tools programming integrate production ship scale customers design""".split())
TOOL_TYPES = ("tool", "language", "category", "platform", "framework", "database", "cloud")
STATUSES = ("PLACE", "SKILLS", "BUILD", "CONTEXT", "ASK", "GAP", "GENERIC", "NOT-KW")
HEADER = "| Keyword | Also matches | Type | Status | Home | Wording that worked | Limits | Source | Seen in |"


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9+#]", "", s.lower())


def looks_generic(kw: str) -> bool:
    w = [x for x in re.split(r"[\s/]+", kw.strip()) if x]
    return kw == kw.lower() and not re.search(r"[0-9+#.]", kw) and all(x in FILLER for x in w)


def rx(phrase: str):
    """The phrase as a reader or an ATS would count it: word endings may differ, short names (Go, AI, AWS) match exactly."""
    parts = []
    for w in re.split(r"[\s\-/]+", phrase.strip()):
        if not w:
            continue
        if not re.fullmatch(r"[A-Za-z0-9]+", w):
            parts.append("(?i:" + re.escape(w) + ")")
            continue
        if len(w) <= 3:
            exact = any(c.isupper() for c in w) and (len(w) <= 2 or w.isupper())
            parts.append(w if exact else f"(?i:{w})")
            continue
        base = w
        for s in STRIP:
            if w.lower().endswith(s) and len(w) - len(s) >= (6 if "bility" in s else 3):
                base = w[: len(w) - len(s)]
                break
        suf = r"(?:ible|able|ibility|ability|ibilities|abilities)" if base != w and w.lower().endswith("bility") else SUFFIX
        parts.append(f"(?i:{re.escape(w)}|{re.escape(base)}{suf})")
    return re.compile(r"(?<![\w.#+])" + r"[\s\-/]+".join(parts) + r"(?![\w#+])") if parts else re.compile(r"(?!)")


def rx_evidence(phrase: str):
    """For evidence, the words themselves (plural allowed), never a stem: "requirement" must not hit "requires"."""
    parts = []
    for w in re.split(r"[\s\-/]+", phrase.strip()):
        if w:
            e = re.escape(w) + ("" if len(w) <= 2 else "(?:s|es)?")
            parts.append(e if len(w) <= 3 and any(c.isupper() for c in w) else f"(?i:{e})")
    return re.compile(r"(?<![\w.#+])" + r"[\s\-/]+".join(parts) + r"(?![\w#+])") if parts else re.compile(r"(?!)")


def forms(k: dict) -> list[str]:
    return [k["kw"], *(k.get("alts") or [])]


def has(k: dict, text: str) -> bool:
    return any(rx(f).search(text) for f in forms(k))


# ---------------------------------------------------------------- the bank
def bank_rows(path) -> list[dict]:
    rows = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| ") or line.startswith("| Keyword |"):
            continue
        c = [x.strip() for x in re.split(r"(?<!\\)\|", line.strip()[1:-1])]
        if len(c) == 9:
            rows.append({"kw": c[0], "forms": [c[0]] + [a.strip() for a in c[1].split(";") if a.strip()], "status": c[3], "home": c[4], "wording": c[5], "limits": c[6], "cells": c})
    return rows


def bank_hits(rows, jd: str) -> list[tuple[dict, str]]:
    """Bank rows whose keyword the job uses, best-known first."""
    out = []
    for r in rows:
        if r["status"] in ("NOT-KW", "GENERIC"):
            continue
        hit = next((f for f in r["forms"] if rx(f).search(jd)), None)
        if hit:
            out.append((r, hit))
    out.sort(key=lambda x: (STATUSES.index(x[0]["status"]) if x[0]["status"] in STATUSES else 9, x[0]["kw"].lower()))
    return out


def _miss_status(r: dict) -> str:
    w = r.get("why") or ""
    if w.startswith(("soft skill", "company-specific", "eligibility")):
        return "NOT-KW"
    if w.startswith("off-page point"):
        return "PLACE"
    if r["own_hits"]:
        return "CONTEXT"          # never ASK or GAP while the bullets or declarations hold it
    if w.startswith("ask"):
        return "ASK"
    if w.startswith("no experience"):
        return "GAP"
    return "CONTEXT"              # a miss of this page, not a fact about the person


def update_bank(path, results: list[dict], company: str) -> str:
    """Write what one finished resume taught into the bank. Rows are added and improved, never deleted; a row whose Source starts
    with "me" was stated by the person, and only its Seen in column changes."""
    today = datetime.date.today().isoformat()
    text = path.read_text(encoding="utf-8") if path.exists() else "# Keyword bank\n\n" + HEADER + "\n"
    old = bank_rows(path)
    intro = [ln for ln in text.splitlines() if not ln.startswith("|")]
    rows = {norm(r["kw"]): r["cells"] for r in old}
    key_of = {norm(f): norm(r["kw"]) for r in old for f in r["forms"]}
    added = updated = 0
    clean = lambda s: str(s or "").replace("|", "/").replace("\n", " ").strip()
    for r in results:
        st = {"bullet": "PLACE", "summary": "PLACE", "education": "PLACE", "skills": "SKILLS"}.get(r["where"]) or _miss_status(r)
        if r["tier"] == "C" and (r.get("type") or "").lower() not in TOOL_TYPES:
            st = "GENERIC"
        if r["claim"] == "build" and r["where"]:
            st = "BUILD"          # not true until the declarations say it was built
        snippet = ""
        if r["where"] == "bullet":
            t, m = r["snippet"], rx(r["kw"]).search(r["snippet"])
            if m:
                a, b = max(0, m.start() - 60), min(len(t), m.end() + 60)
                a = t.find(" ", a) + 1 if a else 0
                b = t.rfind(" ", 0, b) if b < len(t) else b
                snippet = ("..." if a else "") + t[a:b].strip() + ("..." if b < len(t) else "")
        key = next((key_of[norm(f)] for f in forms(r) if norm(f) in key_of), None)
        src = f"auto ({company} {today})"
        if key:
            c = rows[key]
            before = list(c)
            c[8] = ", ".join(sorted({x.strip() for x in c[8].split(",") if x.strip(" -")} | {clean(company).replace(",", " ")}))
            if not c[7].lower().startswith("me"):
                have = {norm(x) for x in [c[0], *c[1].split(";")]}
                c[1] = "; ".join([x for x in [c[1]] if x] + [clean(f) for f in forms(r) if norm(f) not in have])
                if st == "GENERIC" and c[3] in ("CONTEXT", "ASK", "GAP"):
                    c[3] = "GENERIC"
                elif c[3] != st and (c[3] in ("GAP", "ASK", "CONTEXT", "BUILD", "GENERIC") and st in ("PLACE", "SKILLS", "BUILD") or c[3] == "SKILLS" and st == "PLACE"):
                    c[3], c[7] = st, f"{src}: {r['at']}"
                    c[4] = r.get("home") or r["at"]
                elif c[3] in ("GAP", "ASK") and r["own_hits"]:
                    c[3] = "CONTEXT"
                if st == "PLACE" and snippet and not c[5]:
                    c[5] = clean(snippet)
                if r.get("limits") and clean(r["limits"]) not in c[6]:
                    c[6] = "; ".join(x for x in [c[6], clean(r["limits"])] if x)
            updated += c != before
        else:
            why = r.get("why") or ""
            home = r.get("home") or r["at"] or (why[16:] if why.startswith("off-page point: ") else "")
            rows[norm(r["kw"])] = [clean(x) for x in (r["kw"], "; ".join(r.get("alts") or []), r.get("type", ""), st, home, snippet if st == "PLACE" else "", r.get("limits", ""),
                                                      src + (f": {why}" if why and st not in ("PLACE", "SKILLS") else ""), company.replace(",", " "))]
            key_of.update({norm(f): norm(r["kw"]) for f in forms(r)})
            added += 1
    body = sorted(rows.values(), key=lambda c: c[0].lower())
    out = "\n".join(intro).rstrip() + "\n\n" + HEADER + "\n" + "|---" * 9 + "|\n" + "".join("| " + " | ".join(c) + " |\n" for c in body)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(out, encoding="utf-8", newline="\n")
    if len(bank_rows(tmp)) < len(old):
        tmp.unlink()
        raise SystemExit("The keyword bank would lose rows; it was left unchanged.")
    tmp.replace(path)
    return f"Keyword bank: {added} added, {updated} updated, {len(body)} in all"
