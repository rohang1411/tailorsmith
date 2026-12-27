"""The resume as LaTeX: find its parts, change them, compile, and measure what was printed.

A part ("unit") is the Summary, one bullet or one Skills row. Its label is how every command names it:
"Summary", "Acme Corp, bullet 2", "Skills: Languages". `tailorsmith resume lines` prints the labels.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ..util import read_text, write_text


@dataclass
class Unit:
    label: str
    kind: str        # summary, bullet, skills, education, other
    section: str
    a: int           # the raw text that a new wording replaces is s[a:b]
    b: int
    text: str        # as printed


# ---------------------------------------------------------------- reading
def plain(t: str) -> str:
    """The printed text of a LaTeX fragment."""
    t = re.sub(r"(?<!\\)%.*", "", t).replace("}{", "} {")
    t = re.sub(r"\\href\{[^}]*\}", "", t)
    for a, b in ((r"$\times$", "\u00d7"), (r"$\sim$", "~"), (r"$\to$", "\u2192"), (r"$|$", "|"), ("---", "\u2014"), ("--", "\u2013"), ("``", '"'), ("''", '"'), ("~", " ")):
        t = t.replace(a, b)
    t = re.sub(r"\\([%&$#_{}])", r"\1", t)
    t = re.sub(r"\\vspace\*?\{[^}]*\}|\\[a-zA-Z]+\*?", " ", t)
    t = re.sub(r"(?<!\\)[{}$]", "", t)
    t = re.sub(r"\s+", " ", t.replace("\\\\", " ")).strip()
    return re.sub(r"(?<=[(\[]) | (?=[),;\]])", "", t)       # spaces that only the commands left behind


def group(s: str, i: int):
    """(start, end, after) of the content of the first {...} at or after i, or None."""
    j = s.find("{", i)
    if j < 0:
        return None
    d = 0
    for k in range(j, len(s)):
        if s[k] in "{}" and s[k - 1] != "\\":
            d += 1 if s[k] == "{" else -1
            if d == 0:
                return j + 1, k, k + 1
    return None


def groups(s: str, i: int, n: int) -> list[str]:
    out = []
    while len(out) < n:
        g = group(s, i)
        if not g:
            return out + [""] * (n - len(out))
        out.append(s[g[0]:g[1]])
        i = g[2]
    return out


def no_comments(raw: str) -> str:
    return "".join(ln for ln in raw.splitlines(keepends=True) if not ln.lstrip().startswith("%"))


HEADS = re.compile(r"\\resumeSubheading(?!\w)|\\resumeProjectHeading(?!\w)|\\resumeItem\{")
SKILL_ROW = re.compile(r"\\textbf\{([^{}]*)\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}")


def scan(s: str) -> list[Unit]:
    """Every unit of comment-free LaTeX, in page order."""
    d0 = s.rfind(r"\begin{document}")
    d0 = d0 + 16 if d0 >= 0 else 0
    first = s.find(r"\section{", d0)
    first = len(s) if first < 0 else first
    out = []
    top = s.rfind(r"\end{center}", d0, first)
    if top >= 0 and plain(s[top + 12:first]):
        out.append(Unit("Summary", "summary", "Summary", top + 12, first, plain(s[top + 12:first])))
    for m in re.finditer(r"\\section\*?\{([^}]*)\}", s[d0:]):
        name, a0 = plain(m.group(1)), d0 + m.end()
        end = s.find(r"\section", a0)
        end = s.find(r"\end{document}", a0) if end < 0 else end
        end = len(s) if end < 0 else end
        sec = s[a0:end]
        if re.search(r"\bskills?\b|technolog", name, re.I) and SKILL_ROW.search(sec):
            out += [Unit("Skills: " + plain(r.group(1)), "skills", name, a0 + r.start(2), a0 + r.end(2), plain(r.group(1)) + plain(r.group(2))) for r in SKILL_ROW.finditer(sec)]
            continue
        if re.search(r"\b(summary|profile|objective|about)\b", name, re.I) and "\\resumeItem{" not in sec:
            out.append(Unit("Summary", "summary", name, a0, end, plain(sec)))
            continue
        if re.search(r"\beducation\b", name, re.I):
            out.append(Unit("Education", "education", name, a0, end, plain(sec)))
            continue
        marks, heads = list(HEADS.finditer(sec)), {}
        for i, t in enumerate(marks):
            if "Item" not in t.group(0):
                g = groups(sec, t.end(), 4 if "Sub" in t.group(0) else 1)
                heads[i] = (plain(g[0]) if "Sub" in t.group(0) else re.split(r"\s[-\u2013\u2014|]\s?|\|", plain(g[0]))[0].strip(), plain(g[2]) if len(g) > 2 else "")
        twice = {n for n, c in Counter(h[0] for h in heads.values()).items() if c > 1}
        entry, n = name, 0
        for i, t in enumerate(marks):
            if i in heads:
                h, sub = heads[i]
                entry, n = f"{h} ({sub})" if h in twice and sub else h, 0
                continue
            g = group(sec, t.end() - 1)
            if g:
                n += 1
                out.append(Unit(f"{entry}, bullet {n}", "bullet", name, a0 + g[0], a0 + g[1], plain(sec[g[0]:g[1]])))
        if not marks and plain(sec):
            out.append(Unit(name, "other", name, a0, end, plain(sec)))
    return out


def units(tex) -> list[Unit]:
    return scan(no_comments(read_text(tex)))


# ---------------------------------------------------------------- editing
def parse_edits(path) -> list[tuple[str, str]]:
    """Lines `label ::: new LaTeX`; blank lines and lines that start with # are skipped."""
    out = []
    for ln in read_text(path).splitlines() if Path(path).exists() else []:
        if " ::: " in ln and not ln.lstrip().startswith("#"):
            a, b = ln.split(" ::: ", 1)
            out.append((a.strip(), b.strip()))
    return out


def merged(edits) -> list[tuple[str, str]]:
    """The last line for a label wins; `label ::: =` takes that label's edit back."""
    d = {}
    for label, new in edits:
        d.pop(label, None)
        if new != "=":
            d[label] = new
    return list(d.items())


def _ops(s: str, edits):
    """[(label, new)] as replacements (a, b, new) on comment-free s."""
    spans, ops = {u.label: u for u in scan(s)}, []
    for label, new in edits:
        add, rm = label.startswith("after "), label.startswith("remove ")
        key = label[6:] if add else label[7:] if rm else label
        u = spans.get(key)
        if not u:
            raise EditError(f"there is no unit '{key}' on the page. Labels: " + "; ".join(spans))
        if not add and not rm and new.count("{") - new.count(r"\{") != new.count("}") - new.count(r"\}"):
            raise EditError(f"{label}: the braces do not balance")
        if u.kind == "skills":
            row = s.rfind("\\textbf", 0, u.a)              # \textbf{Label}{: items}, then \\ unless it is the last row
            tail = re.match(r"[ \t]*\\\\", s[u.b + 1:])
            if new.startswith("\\textbf") and not SKILL_ROW.match(new):
                raise EditError(f"{label}: a renamed or added Skills row must read \\textbf{{Label}}{{: items}}")
            if rm:
                if tail:
                    ops.append((s.rfind("\n", 0, row), u.b + 1 + tail.end(), ""))
                else:
                    prev = re.search(r"[ \t]*\\\\[ \t]*\n[ \t]*$", s[:row])
                    if not prev:
                        raise EditError("the only Skills row cannot be removed")
                    ops.append((prev.start(), u.b + 1, ""))
            elif add:
                if not new.startswith("\\textbf"):
                    raise EditError(f"{label}: an added Skills row must read \\textbf{{Label}}{{: items}}")
                ind = re.search(r"[ \t]*$", s[:row]).group(0)
                new = (" \\\\\n" + ind).join(re.split(r"\s*\\\\\s*(?=\\textbf\{)", new))
                ops.append((u.b + 1 + tail.end(),) * 2 + ("\n" + ind + new + " \\\\",) if tail else (u.b + 1, u.b + 1, " \\\\\n" + ind + new))
            elif new.startswith("\\textbf"):
                ops.append((row, u.b + 1, new))
            else:
                ops.append((u.a, u.b, ": " + new.lstrip(": ")))
        elif rm or add:
            if u.kind != "bullet":
                raise EditError(f"{label}: only a bullet or a Skills row can be added or removed")
            ops.append((s.rfind(r"\resumeItem{", 0, u.a), u.b + 1, "") if rm else (u.b + 1, u.b + 1, "\n        \\resumeItem{" + new + "}"))
        elif u.kind == "summary":
            m = re.search(r"\\small\s+(.*?)\s*$", s[u.a:u.b], re.S)
            ops.append((u.a + m.start(1), u.a + m.end(1), new) if m else (u.a, u.b, "\n" + new + "\n\n"))
        elif u.kind == "bullet":
            ops.append((u.a, u.b, new))
        else:
            raise EditError(f"{label}: change this part with `replace <exact text> ::: <new text>`")
    return ops


class EditError(Exception):
    pass


def build(master_raw: str, edits) -> str:
    """The master's text, comments kept, with every edit applied. `replace` and `uncomment` run first, then the unit edits, whose labels
    are the master's own labels (removing bullet 1 does not renumber the others)."""
    raw, unit_edits = master_raw, []
    for label, new in edits:
        if label.startswith("uncomment "):
            ls = raw.splitlines(keepends=True)
            hit = [i for i, ln in enumerate(ls) if ln.lstrip().startswith("%") and label[10:] in ln]
            if len(hit) != 1:
                raise EditError(f"uncomment: '{label[10:][:60]}' is on {len(hit)} commented lines (it must be on one)")
            i = j = hit[0]
            body = lambda x: 0 <= x < len(ls) and ls[x].lstrip().startswith("%") and ls[x].strip("%- \n")
            while body(i - 1):
                i -= 1
            while body(j + 1):
                j += 1
            for x in range(i, j + 1):
                ls[x] = re.sub(r"^([ \t]*)% ?", r"\1", ls[x], count=1)
            raw = "".join(ls)
        elif label.startswith("replace "):
            old = label[8:]
            if raw.count(old) != 1:
                raise EditError(f"replace: '{old[:60]}' occurs {raw.count(old)} times (it must occur once)")
            raw = raw.replace(old, new)
        else:
            unit_edits.append((label, new))
    keep, c, r = [], 0, 0          # lines that are not comments: (position without comments, position with them, length)
    for ln in raw.splitlines(keepends=True):
        if not ln.lstrip().startswith("%"):
            keep.append((c, r, len(ln)))
            c += len(ln)
        r += len(ln)
    s = no_comments(raw)
    at = lambda p: next((r + p - c for c, r, n in keep if c <= p < c + n), len(raw))
    for i, (a, b, new) in sorted(enumerate(_ops(s, unit_edits)), key=lambda o: (-o[1][0], -o[0])):
        ra = at(a)
        raw = raw[:ra] + new + raw[ra if b == a else at(b - 1) + 1:]
    return raw


def page_label(label: str, new: str, edits) -> str | None:
    """Where a unit of the master (or an added bullet) sits on the built page."""
    if "Skills: " in label:
        m = SKILL_ROW.match(new)
        return "Skills: " + plain(m.group(1)) if m else label
    m = re.match(r"(after |remove )?(.*), bullet (\d+)$", label)
    if not m:
        return label
    pre, entry, k = m.group(1) or "", m.group(2), int(m.group(3))
    nums = lambda kind: [int(x.group(1)) for lb, _ in edits for x in [re.match(re.escape(kind + entry) + r", bullet (\d+)$", lb)] if x]
    if pre == "remove ":
        return None
    pos = k - sum(r < k for r in nums("remove ")) + sum(a < k for a in nums("after "))
    return f"{entry}, bullet {pos + (pre == 'after ')}"


# ---------------------------------------------------------------- compiling and measuring
class CompileError(Exception):
    pass


def pdflatex() -> str:
    exe = shutil.which("pdflatex")
    if not exe:
        raise CompileError("pdflatex is not installed. Run `tailorsmith doctor` for the install command of your system.")
    return exe


def compile_pdf(tex_text: str, out: Path, home: Path | None = None, passes=2) -> Path:
    """Compile LaTeX text into the PDF file `out`."""
    exe = pdflatex()
    with tempfile.TemporaryDirectory() as d:
        write_text(os.path.join(d, "t.tex"), tex_text)
        env = dict(os.environ)
        if home:
            env["TEXINPUTS"] = f".{os.pathsep}{home}{os.pathsep}{env.get('TEXINPUTS', '')}"
        for _ in range(passes):
            try:
                subprocess.run([exe, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape", "t.tex"], cwd=d, env=env, capture_output=True, timeout=180, stdin=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                raise CompileError("pdflatex did not finish in 3 minutes")
        pdf = Path(d) / "t.pdf"
        if not pdf.exists():
            log = read_text(os.path.join(d, "t.log")) if os.path.exists(os.path.join(d, "t.log")) else ""
            err = [ln for ln in log.splitlines() if ln.startswith(("!", "l."))][:4]
            raise CompileError("LaTeX error: " + " / ".join(err or ["no log"]))
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pdf, out)
    return out


def _squash(t: str) -> str:
    """Letters and digits only, without ligature pairs, so that text read back from a PDF compares equal to the source."""
    out = []
    for w in t.lower().split():
        w = re.sub(r"[^a-z0-9]", "", w)
        for g in ("ffi", "ffl", "ff", "fi", "fl"):
            w = w.replace(g, "")
        out.append(w)
    return "".join(out)


def _printed(text, lines, start):
    want = _squash(text)
    for i in range(start, len(lines)):
        got = _squash(lines[i]["text"])
        if len(got) < 4 or not want.startswith(got[:20]):
            continue
        pos, k, mine = 0, i, []
        while k < len(lines) and pos < len(want):
            g = _squash(lines[k]["text"])
            if g and want.startswith(g, pos):
                pos += len(g)
                mine.append(lines[k])
            elif g:
                break
            k += 1
        if pos >= len(want) * 0.9:
            return mine, k
    return None, start


def measure(tex_text: str, cfg, passes=2) -> dict:
    """Pages, free space, and per unit its printed lines, characters, room left on the last line and any overflow."""
    import pdfplumber
    t = cfg.tailoring
    limits = {"summary": int(t["summary_lines"]), "bullet": int(t["bullet_lines"]), "skills": int(t["skills_row_lines"])}
    with tempfile.TemporaryDirectory() as d:
        pdf = compile_pdf(tex_text, Path(d) / "p.pdf", cfg.master_resume.parent, passes)
        with pdfplumber.open(pdf) as doc:
            pages = [(p.height, sorted(({"text": x["text"], "top": x["top"], "bottom": x["bottom"], "x0": x["x0"], "x1": x["x1"]} for x in p.extract_text_lines(return_chars=False)),
                                       key=lambda x: (round(x["top"]), x["x0"]))) for p in doc.pages]
    want = int(t["pages"])
    lines = [x for _, ls in pages for x in ls]
    if not lines:
        raise CompileError("the page is empty")
    last = pages[min(want, len(pages)) - 1]
    limit = last[0] - 18                      # a quarter inch from the paper's edge
    bottom = max((x["bottom"] for x in last[1]), default=0)
    over = sum(max(x["bottom"] for x in ls) - min(x["top"] for x in ls) + 2 for _, ls in pages[want:] if ls)
    margin = max(x["x1"] for x in lines)
    gaps = sorted(b["top"] - a["top"] for a, b in zip(lines, lines[1:]) if 9 < b["top"] - a["top"] < 16)
    lh = gaps[len(gaps) // 2] if gaps else 12.0
    M = {"pages": len(pages), "want": want, "bottom": bottom, "limit": limit, "spare": -over if len(pages) > want else limit - bottom + (want - len(pages)) * (limit - 36), "lh": lh, "units": []}
    pos = 0
    for u in scan(no_comments(tex_text)):
        if u.kind not in limits:
            continue
        ls, nxt = _printed(u.text, lines, pos)
        if ls is None and pos:
            ls, _ = _printed(u.text, lines, 0)
        elif ls:
            pos = nxt
        r = {"label": u.label, "kind": u.kind, "text": u.text, "chars": len(u.text), "words": len(u.text.split()), "n": len(ls) if ls else None, "room": None, "over": "", "max": limits[u.kind]}
        if ls:
            end = ls[-1]
            per = (end["x1"] - end["x0"]) / max(len(end["text"]), 1)
            r["room"] = max(0, int((margin - end["x1"]) / per)) if len(ls) <= r["max"] else 0
            r["over"] = " ".join(x["text"] for x in ls[r["max"]:])
        M["units"].append(r)
    return M


def page_flags(M) -> list[str]:
    f = []
    if M["pages"] > M["want"]:
        f.append(f"PAGES: {M['pages']}, and the limit is {M['want']} (about {-M['spare']:.0f} pt too much)")
    elif M["spare"] < 0:
        f.append(f"BOTTOM: the page runs {-M['spare']:.1f} pt too low")
    for u in M["units"]:
        if u["n"] and u["n"] > u["max"]:
            f.append(f"TOO LONG: {u['label']} prints {u['n']} lines, limit {u['max']}; over by {len(u['over'])} characters (\"{u['over'][:80]}\")")
    return f


def report(M, full=True) -> str:
    n = int(max(M["spare"], 0) // M["lh"])
    out = [f"{M['pages']} page(s); {M['spare']:.1f} pt spare, about {n} more line(s) of {M['lh']:.1f} pt"]
    for u in M["units"] if full else []:
        shown = "? lines (not found in the PDF)" if u["n"] is None else f"{u['n']} line(s)"
        room = f", room for ~{u['room']} more" if u["room"] is not None else ""
        out.append(f"{u['label']}: {shown}, {u['chars']} chars{room}")
    fl = page_flags(M)
    return "\n".join(out + ["FLAGS: " + ("none" if not fl else "".join("\n- " + x for x in fl))])


# ---------------------------------------------------------------- safe trims
TRIMS = [
    (r"\b(?:currently|also|directly|fully|newly|overall|additionally|actively|successfully|effectively|efficiently)\s+", ""),
    (r"\bin order to\b", "to"), (r"\bas well as\b", "and"), (r"\b(?:a variety of|a number of|a range of)\s+", ""), (r"\bdue to the fact that\b", "because"), (r"\bwith the goal of\b", "to"),
    (r"\b(?:that|which) (reduced|improved|enabled|cut|raised|lowered|eliminated|supported|allowed|drove)\b",
     lambda m: {"reduced": "reducing", "improved": "improving", "enabled": "enabling", "cut": "cutting", "raised": "raising", "lowered": "lowering", "eliminated": "eliminating",
                "supported": "supporting", "allowed": "allowing", "drove": "driving"}[m.group(1).lower()]),
]


def trims(new: str, keep=()):
    """Shorter wordings that drop only filler words. Numbers, bold text, names and the given keywords stay. Yields (wording, removed)."""
    locked = []

    def lock(m):
        locked.append(m.group(0))
        return chr(0xE000 + len(locked) - 1)
    t = re.sub(r"\\textbf\{(?:[^{}]|\{[^{}]*\})*\}", lock, new)
    for f in sorted(keep, key=len, reverse=True):
        t = re.sub(r"(?<![\w\ue000-\uf8ff])" + re.escape(f) + r"(?![\w\ue000-\uf8ff])", lock, t, flags=re.I)
    t = re.sub(r"[^\s\ue000-\uf8ff]*\d[^\s\ue000-\uf8ff]*", lock, t)
    t = re.sub(r"(?<=[a-z,] )[A-Z][\w+#./-]*", lock, t)
    removed = []
    for pat, rep in TRIMS:
        nxt = re.sub(pat, rep, t, flags=re.I)
        if nxt != t:
            removed += [m.group(0).strip() for m in re.finditer(pat, t, flags=re.I)]
            t = re.sub(r"  +", " ", nxt)
            yield re.sub(r"[\ue000-\uf8ff]", lambda m: locked[ord(m.group(0)) - 0xE000], t), list(removed)
