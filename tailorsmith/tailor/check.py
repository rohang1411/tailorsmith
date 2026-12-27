"""The check of a tailored page. It scores the page against the job's keywords, looks for proof of every keyword in your files, tests every
excuse for a missing one, compares the page with your master resume, and measures the print. It prints flags; a clean page has none.

keywords.json is a list the agent writes, one entry per keyword of the job:
    {"kw": "event-driven", "prio": "HIGH", "tier": "A", "type": "practice", "claim": "proven", "alts": [], "search": [], "why": "", "limits": "", "fit": []}

    kw      the job's exact wording            alts    other forms the job itself uses
    prio    HIGH or MEDIUM                      tier    A core skill, B supporting, C generic posting language (not scored)
    claim   proven, stretch or build            limits  what a stretch rests on, or what to build
    search  extra words or regexes for proof    why     the reason it is missing, or only in Skills (prompts/tailor.md lists them)
    fit     wordings that were tried: [{"unit": "Acme, bullet 1", "text": "...", "fault": "only if it fits: what is untrue or unreadable"}]
"""
from __future__ import annotations

import json
import re

from ..util import read_text
from . import evidence, latex
from .keywords import TOOL_TYPES, bank_hits, bank_rows, forms, has, looks_generic, norm, rx, rx_evidence

SKILLS_OK = [r"^no entry used it", r"^tool, not a task", r"^row label", r"^build item", r"^at length limit", r"^page plan: "]
MISSING_OK = [r"^no experience \((declared|industry: )", r"^ask: ", r"^soft skill", r"^company-specific", r"^eligibility", r"^off-page point: ", r"^context only: ", r"^build list full",
              r"^no natural sentence", r"^tried and failed: ", r"^at length limit", r"^page plan: "]
NOT_PLACEABLE = ("soft skill", "company-specific", "eligibility", "no experience", "ask:")
SUMMARY_NO = re.compile(r"(?i)\b(problem[- ]solving|debugging|troubleshooting|communication|collaboration|teamwork|mentoring|leadership|ownership|code reviews?|documentation|on-call|"
                        r"production support|incident response|root cause analysis)\b")
RANK = {"bullet": 4, "summary": 3, "education": 2, "other": 2, "skills": 1}
PLACE = {4: "a bullet", 3: "the Summary", 2: "Education", 1: "Skills", 0: "nowhere"}


class Page:
    def __init__(self, tex_text: str):
        self.raw = tex_text
        self.s = latex.no_comments(tex_text)
        self.units = latex.scan(self.s)

    def where(self, k: dict) -> tuple[str, str, bool, str]:
        """(kind, unit label, only another form of the keyword, the unit's text): the best place that shows it."""
        for words, alt in (([k["kw"]], False), (k.get("alts") or [], True)):
            hits = [u for u in self.units if any(rx(w).search(u.text) for w in words)]
            if hits:
                u = max(hits, key=lambda u: RANK[u.kind])
                return ("education" if u.kind == "other" else u.kind), u.label, alt, u.text
        return "", "", False, ""

    def text(self, kind: str) -> str:
        return " ".join(u.text for u in self.units if u.kind == kind)

    def skills(self) -> list[str]:
        out = []
        for u in self.units:
            if u.kind == "skills":
                out += [i.strip(" .") for i in re.split(r",\s*(?![^()]*\))", u.text.split(":", 1)[-1]) if i.strip(" .")]
        return out


def load_keywords(path) -> list[dict]:
    try:
        ks = json.loads(read_text(path))
    except FileNotFoundError:
        raise SystemExit(f"{path} is missing: write the keyword list first (prompts/tailor.md, step 2)")
    except ValueError as e:
        raise SystemExit(f"{path} is not valid JSON: {e}")
    seen = set()
    for k in ks if isinstance(ks, list) else [None]:
        if not isinstance(k, dict) or not str(k.get("kw", "")).strip():
            raise SystemExit(f"{path}: every entry needs \"kw\". Found: {str(k)[:100]}")
        if norm(k["kw"]) in seen:
            raise SystemExit(f"{path}: {k['kw']!r} is listed twice")
        seen.add(norm(k["kw"]))
        k["prio"] = "HIGH" if str(k.get("prio", "")).upper().startswith("H") else "MEDIUM"
        k["claim"] = str(k.get("claim") or "proven").lower()
        if k["claim"] not in ("proven", "stretch", "build"):
            raise SystemExit(f"{path}: {k['kw']}: claim must be proven, stretch or build")
        k["tier"] = str(k.get("tier") or "").upper()[:1]
        k["why"] = str(k.get("why") or "").strip()
    return ks


def coverage(page: Page, ks: list[dict]) -> int:
    """Share of the scored keywords the page shows, in percent."""
    scored = [k for k in ks if k["tier"] != "C"]
    return round(100 * sum(bool(page.where(k)[0]) for k in scored) / max(len(scored), 1))


def required_part(jd: str) -> str:
    out, on = [], False
    for ln in jd.splitlines():
        h = ln.strip().lower().rstrip(":")
        if len(h) < 60 and (re.match(r"(required|minimum|basic|must[- ]have)\b", h) or re.search(r"(required|minimum|basic) qualifications|^(key |job )?requirements$|what you.ll need", h)):
            on = True
        elif len(h) < 60 and (re.match(r"(preferred|nice|bonus|desired|plus|additional|benefits|about|what we offer|responsibilities)\b", h) or "preferred" in h):
            on = False
        elif on:
            out.append(ln)
    return "\n".join(out)


class Check:
    def __init__(self, cfg, tex_text: str, ks: list[dict], jd: str):
        self.cfg, self.ks, self.jd = cfg, ks, jd
        self.page = Page(tex_text)
        self.master = Page(read_text(cfg.master_resume))
        self.own, self.ctx = evidence.lines(cfg)
        self.bank = bank_rows(cfg.keyword_bank)
        self.by_form = {norm(f): r for r in self.bank for f in r["forms"]}
        self.flags, self.results, self.didnt_fit, self.faults, self.flow = [], [], [], [], []
        self.build_in = {s.lower() for s in cfg.tailoring["build_sections"]}
        self._fits: dict = {}

    def run(self) -> "Check":
        req = required_part(self.jd)
        for k in self.ks:
            self._keyword(k, req)
        self._not_listed()
        self._against_master()
        on_page = [r for r in self.results if r["claim"] == "build" and r["where"]]
        if len(on_page) > int(self.cfg.tailoring["builds"]):
            self.flags.append(f"BUILDS: {len(on_page)} on the page, limit {self.cfg.tailoring['builds']}: keep the HIGH ones and named tools")
        self.M = latex.measure(self.page.raw, self.cfg)
        self.flags += latex.page_flags(self.M)
        self.before, self.after = coverage(self.master, self.results), coverage(self.page, self.results)
        return self

    # ---- one keyword
    def _keyword(self, k, req):
        row = next((self.by_form[norm(f)] for f in forms(k) if norm(f) in self.by_form), None)
        pats = [rx_evidence(f) for f in forms(k) + (row["forms"] if row else [])]
        for x in k.get("search") or []:
            try:
                pats.append(re.compile(x, re.I))
            except re.error:
                pats.append(re.compile(re.escape(x), re.I))
        own = [f"{f}:{n}" for f, n, t in self.own if any(p.search(t) for p in pats)]
        ctx = [f"{f}:{n}" for f, n, t in self.ctx if any(p.search(t) for p in pats)]
        where, at, alt, text = self.page.where(k)
        why, high, typ = k["why"], k["prio"] == "HIGH", (k.get("type") or "").lower()
        soft = typ.startswith("soft") or why.startswith("soft skill")
        tier = k["tier"] or ("C" if row and row["status"] == "GENERIC" else "A" if typ in TOOL_TYPES or typ == "domain" else "B")
        flag = lambda msg: self.flags.append(f"{k['kw']}: {msg}")

        if tier == "C" and typ in TOOL_TYPES:
            flag("tier C is for posting language that names no skill; a named technology is tier A")
        if tier != "C" and looks_generic(k["kw"]) and not k.get("tier_why"):
            flag('looks like generic posting language: make it tier C, or add "tier_why" with the skill it shows on this page')
        if tier == "C" and where == "summary" and not has(k, self.master.text("summary")):
            flag("a generic phrase does not belong in the Summary")
        if soft and where == "skills":
            flag('a soft skill never goes in Skills: use a bullet whose work shows it, or the reason "soft skill"')
        if not high and tier != "C":
            if req and any(rx(f).search(req) for f in forms(k)):
                flag("it is in the required qualifications, so it is HIGH")
            elif not why.startswith(("company-specific", "eligibility")) and sum(len(rx(f).findall(self.jd)) for f in forms(k)) >= 3:
                flag("the job repeats it, so it is HIGH")
        if alt and not why.startswith("at length limit"):
            flag(f"only another form of it is on the page ({at}): write the job's exact form where a sentence allows")

        if where == "skills" and not any(re.search(p, why) for p in SKILLS_OK) and tier != "C":
            flag(f'in Skills only, which needs one of these reasons: no entry used it; tool, not a task; row label; build item; at length limit (now: {why or "none"})')
        if not where and tier != "C":
            self._missing(k, row, own, ctx, flag, high, tier, typ)
        if k["claim"] == "build" and where:
            self._build(k, flag)
        if why.startswith("build item") and k["claim"] != "build":
            flag("the reason \"build item\" needs \"claim\": \"build\"")
        if k["claim"] != "proven" and where and not k.get("limits"):
            flag(f"a {k['claim']} needs \"limits\": " + ("what it rests on" if k["claim"] == "stretch" else "what to build before an interview"))
        if k["claim"] == "proven" and where and not own and not ctx and not has(k, " ".join(u.text for u in self.master.units)):
            flag("nothing in your files or on the master resume shows it: mark it stretch or build with \"limits\", or take it off the page")
        if where != "bullet" and tier != "C" and why.startswith(("at length limit", "off-page point", "no natural sentence", "tried and failed", "context only")):
            self._tested(k, flag, bool(own or ctx or row and row["status"] in ("PLACE", "SKILLS", "CONTEXT")))
        self.results.append({**k, "tier": tier, "soft": soft, "where": where, "at": at, "alt": alt, "snippet": text, "own_hits": own, "ctx_hits": ctx, "row": row})

    def _missing(self, k, row, own, ctx, flag, high, tier, typ):
        why = k["why"]
        if not any(re.search(p, why) for p in MISSING_OK):
            return flag(f"missing, with no accepted reason (now: {why or 'none'}). Proof found in your files: {', '.join(own[:3]) or 'none'}; in context: {', '.join(ctx[:3]) or 'none'}")
        final = why.startswith(("off-page point", "at length limit", "eligibility", "page plan"))
        if high and not why.startswith(NOT_PLACEABLE):
            flag("HIGH and provable, so it must be on the page: a bullet, the Summary, or Skills as the last resort")
        elif own and not final:
            flag(f"your files show it ({', '.join(own[:3])}): place it, or give \"off-page point: <which bullet of your files>\"")
        elif why.startswith(("no experience", "ask:")) and ctx and "hits read" not in why:
            flag(f"your context mentions it ({', '.join(ctx[:3])}): read those lines, then place it or write \"{why} (hits read: <why not>)\"")
        elif row and row["status"] in ("PLACE", "SKILLS") and not final:
            flag(f"the keyword bank says {row['status']}: {row['home']}")
        if typ in TOOL_TYPES and own:
            flag(f"a {typ} you have used goes in Skills at least")
        if why.startswith("company-specific") and not any(c.isupper() for c in k["kw"]):
            flag("company-specific is for the company's own product names only")
        if why.startswith("no natural sentence") and tier == "A":
            flag("a core keyword with no natural sentence goes in Skills")
        if row and row["status"] == "BUILD" and not why.startswith(("build list full", "ask:", "eligibility")):
            flag("the keyword bank says BUILD: list it again, or give \"build list full\"")

    def _build(self, k, flag):
        for u in self.page.units:
            if any(rx(f).search(u.text) for f in forms(k)) and u.kind != "skills" and u.section.lower() not in self.build_in:
                flag(f"a build is not done yet, so it goes only in Skills or {' / '.join(self.cfg.tailoring['build_sections'])}, not in {u.label}")

    def _tested(self, k, flag, basis):
        """"It does not fit" must be shown: each tried wording is compiled again, and one that fits ends the excuse."""
        why, tried = k["why"], k.get("fit") or []
        name = why.split(":")[0]
        style = why.startswith(("no natural sentence", "tried and failed", "context only"))
        if style and not basis:
            return flag(f"\"{name}\" needs a basis in your files; with none, the reason is \"ask: ...\" or \"no experience (...)\"")
        if not tried:
            return flag(f"\"{name}\" needs \"fit\": the wordings you tried on the page (`tailorsmith resume try`)")
        if style and len(tried) < 2:
            flag(f"\"{name}\" needs two different tried wordings in \"fit\"")
        for t in tried:
            unit, text, fault = t.get("unit", ""), t.get("text", ""), (t.get("fault") or "").strip()
            if not has(k, latex.plain(text)):
                flag(f"the tried wording for {unit} does not hold the keyword")
                continue
            if (unit, text) not in self._fits:
                try:
                    self._fits[unit, text] = latex.measure(latex.build(self.page.raw, [(unit, text)]), self.cfg, passes=1)
                except (latex.EditError, latex.CompileError) as e:
                    self._fits[unit, text] = str(e)
            M = self._fits[unit, text]
            if isinstance(M, str):
                flag(f"tried wording: {M}")
            elif latex.page_flags(M):
                self.didnt_fit.append((k["kw"], k["prio"], unit, latex.page_flags(M)[0], text))
            elif style and len(fault) >= 25:
                self.faults.append((k["kw"], unit, fault, text))
            else:
                flag(f"\"{name}\" does not hold: {unit} with this wording fits ({M['spare']:.0f} pt spare). Place it" + (", or name its \"fault\"" if style else ""))

    def _not_listed(self):
        listed = {norm(f) for k in self.ks for f in forms(k)}
        for r, f in bank_hits(self.bank, self.jd):
            if not any(norm(x) in listed for x in r["forms"]) and not any(rx(k["kw"]).search(f) or any(rx(x).search(k["kw"]) for x in r["forms"]) for k in self.ks):
                self.flags.append(f"NOT LISTED: the job says '{f}' and your keyword bank knows it ({r['status']}: {r['home'] or r['kw']}). Add it to keywords.json")

    # ---- against the master
    def _against_master(self):
        P, O, fl = self.page, self.master, self.flags
        summ, osum = P.text("summary"), O.text("summary")
        first = " ".join(self.jd.strip().splitlines()[:2]).lower()
        for r in self.results:
            if has(r, summ) and not has(r, osum):
                if r["soft"]:
                    fl.append(f"SUMMARY: '{r['kw']}' is a soft skill; show it in a bullet instead")
                elif r["claim"] == "build":
                    fl.append(f"SUMMARY: '{r['kw']}' is a build; the Summary holds only what you have done")
                elif not r["own_hits"] and r["claim"] == "proven":
                    fl.append(f"SUMMARY: '{r['kw']}' is not in your bullets or declarations; add it to your declarations first, or keep it out of the Summary")
            a, b = max([RANK[u.kind] for u in O.units if has(r, u.text)] or [0]), max([RANK[u.kind] for u in P.units if has(r, u.text)] or [0])
            if b < a and not r["why"].startswith("page plan:"):
                fl.append(f"REGRESSION: '{r['kw']}' is in {PLACE[a]} on the master and in {PLACE[b]} here; restore it, or write \"page plan: <the point you removed>\" in why")
        for w in sorted({m.group(0).lower() for m in SUMMARY_NO.finditer(summ)}):
            if w not in osum.lower() and w not in first:
                fl.append(f"SUMMARY: '{w}' reads as a stuffed keyword there; a bullet can show it")
        m = re.search(r"(?i)\b(?:with|and|of|having)\s+(?:[\w\-/]+\s+){0,4}skills\b", summ)
        if m and not re.search(r"(?i)\bskills\b", osum):
            fl.append(f"SUMMARY: '{m.group(0)}' is a stock phrase; say what you build instead")
        have = {norm(x) for x in O.skills()}
        bullets = P.text("bullet")
        for it in P.skills():
            if norm(it) in have or any(rx(f).search(it) or rx(it).search(f) for r in self.results for f in forms(r)) or rx(it).search(bullets):
                continue
            fl.append(f"SKILLS: '{it}' is new and not a keyword of this job; remove it")
        now = {norm(x) for x in P.skills()}
        self.dropped_skills = [x for x in O.skills() if norm(x) not in now]
        old = {u.label: u for u in O.units}
        for u in P.units:
            o = old.get(u.label)
            if u.kind not in ("bullet", "summary") or not o or o.text == u.text:
                continue
            w0, w1 = (set(re.findall(r"[a-z0-9]+", x.text.lower())) for x in (o, u))
            if len(w0 & w1) < 0.4 * len(w0):
                continue                     # another point was put in this slot; it is not a rewrite
            lost = sorted({x for x in re.findall(r"\d[\d,.]*\d%?|\d%", o.text) if x not in u.text})
            if lost:
                fl.append(f"NUMBER LOST in {u.label}: {', '.join(lost)}. Every number stays next to what it measures")
            new = sorted({x for x in re.findall(r"\d[\d,.]*\d%?|\d%", u.text) if x not in o.text and not any(x in t for _, _, t in self.own)})
            if new:
                fl.append(f"NEW NUMBER in {u.label}: {', '.join(new)} is not in your bullets or declarations")
            add = [r for r in self.results if r["tier"] != "C" and has(r, u.text) and not has(r, o.text)]
            phrases = [r["kw"].lower() for r in add if (r.get("type") or "").lower() not in TOOL_TYPES]
            phrases = [x for x in phrases if not any(x != y and x in y for y in phrases)]
            if u.kind == "bullet" and len(phrases) > 4:
                fl.append(f"{u.label}: {len(phrases)} new phrases in one sentence ({', '.join(phrases)}); four at most")
            if add:
                self.flow.append((u.label, [r["kw"] for r in add], u.text))

    # ---- output
    def match_line(self) -> str:
        rs = [r for r in self.results if r["tier"] != "C"]
        n, on = max(len(rs), 1), lambda *w: sum(r["where"] in w for r in rs)
        hi = [r for r in rs if r["prio"] == "HIGH"]
        return (f"KEYWORD MATCH: before {self.before}%, after {self.after}% ({sum(bool(r['where']) for r in rs)} of {len(rs)}); in bullets or Summary {round(100 * on('bullet', 'summary') / n)}%, "
                f"Skills only {round(100 * on('skills') / n)}%; HIGH {sum(bool(r['where']) for r in hi)} of {len(hi)}; stretch {sum(r['claim'] == 'stretch' and bool(r['where']) for r in rs)}, "
                f"build {sum(r['claim'] == 'build' and bool(r['where']) for r in rs)}")

    def sections(self) -> dict[str, str]:
        rs = sorted([r for r in self.results if r["tier"] != "C"], key=lambda r: (r["prio"] != "HIGH", not r["where"], r["kw"].lower()))
        name = {"bullet": "In a bullet", "summary": "In the Summary", "education": "In Education", "skills": "Skills only", "": "Missing"}
        led = ["| Keyword | Priority | Status | Where, or why not | Claim |", "|---|---|---|---|---|"]
        for r in rs:
            note = r["at"] + (f" ({r['why']})" if r["where"] == "skills" and r["why"] else "") if r["where"] else r["why"]
            led.append(f"| {r['kw']} | {r['prio']} | {name[r['where']]} | {note} | {r['claim'] if r['where'] else '-'} |")
        soft = [r for r in rs if r["claim"] != "proven" and r["where"]]
        gap = {}
        for r in rs:
            if not r["where"]:
                gap.setdefault(re.sub(r"\s*\(hits read.*", "", r["why"]) or "no reason", []).append(r["kw"])
        return {
            "MATCH": self.match_line(), "LEDGER": "\n".join(led),
            "CLAIMS": "\n".join(f"- **{r['kw']}** ({r['claim']}, {r['at']}): {r.get('limits') or 'NEEDS limits'}" for r in soft),
            "MISSING": "\n".join(f"- {w}: {', '.join(ks)}" for w, ks in gap.items()),
            "DIDNOTFIT": "\n".join(f"- {kw} ({p}), {u}: {over}\n  `{t}`" for kw, p, u, over, t in self.didnt_fit),
            "FLOW": "\n".join(f"- {lb} | added: {', '.join(a)} | {t}" for lb, a, t in self.flow),
            "FAULTS": "\n".join(f"- {kw}, {u}: {why}\n  `{t}`" for kw, u, why, t in self.faults),
        }

    def text(self, final=False) -> str:
        out, sec = [], self.sections()
        todo = [r for r in self.results if r["tier"] != "C" and r["where"] in ("", "skills")]
        if todo and not final:
            out += ["Not in a sentence yet (proof in your files / in context):"]
            out += [f"  {r['kw']} | {r['prio']} | {'Skills only' if r['where'] else 'missing'} | {' '.join(r['own_hits'][:3]) or '-'} / {' '.join(r['ctx_hits'][:3]) or '-'} | {r['why'] or 'no reason'}" for r in todo]
        if final:
            for key, head in (("LEDGER", "Ledger"), ("CLAIMS", "Stretches and builds"), ("FLOW", "Read each of these aloud: does it say what was done, how, and why?"),
                              ("FAULTS", "Faults claimed: is each one real? If not, place the keyword"), ("DIDNOTFIT", "Tested and did not fit"), ("MISSING", "Missing")):
                if sec[key]:
                    out += [f"-- {head} --", sec[key], ""]
        if self.dropped_skills:
            out.append("Skills of your master that this page leaves out: " + ", ".join(self.dropped_skills))
        out += [latex.report(self.M, full=final).split("\nFLAGS")[0], self.match_line()]
        gen = [r["kw"] for r in self.results if r["tier"] == "C"]
        if gen:
            out.append(f"Generic posting language, not scored: {', '.join(gen)}")
        out.append("FLAGS: " + ("none" if not self.flags else f"{len(self.flags)}" + "".join("\n- " + f for f in self.flags)
                                + "\nClear each one by changing the page or the entry in keywords.json, never by explaining it away."))
        return "\n".join(out)
