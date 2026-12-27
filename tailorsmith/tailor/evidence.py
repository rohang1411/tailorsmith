"""Your own files as searchable lines: bullets and declarations (facts you approved) and the context folders (raw material)."""
from __future__ import annotations

import hashlib
import re
import zipfile
from pathlib import Path

from ..util import clean_text, read_text, write_text

TEXT = {".md", ".txt", ".rst", ".tex", ".org", ".html", ".htm"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
NOT_MINE = re.compile(r"^#+\s*(not used|never claim|not yet declared|ask)\b", re.I)
MAX_BYTES = 20_000_000


def read_any(p: Path, cache: Path | None = None) -> str:
    """The text of one file. PDF and Word files are converted once and kept in the data folder."""
    ext = p.suffix.lower()
    if ext in TEXT:
        t = read_text(p)
        return clean_text(t) if ext in (".html", ".htm") else t
    if ext not in (".pdf", ".docx") or p.stat().st_size > MAX_BYTES:
        return ""
    st = p.stat()
    c = cache / (hashlib.sha1(f"{p}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()[:16] + ".txt") if cache else None
    if c and c.exists():
        return read_text(c)
    try:
        if ext == ".pdf":
            import pdfplumber
            with pdfplumber.open(p) as pdf:
                t = "\n".join(page.extract_text() or "" for page in pdf.pages)
        else:
            with zipfile.ZipFile(p) as z:
                x = z.read("word/document.xml").decode("utf-8", "ignore")
            t = clean_text(re.sub(r"</w:p>", "\n", x).replace("<w:tab/>", " "))
    except Exception as e:      # a damaged or protected file must not stop a run
        print(f"WARNING could not read {p.name}: {type(e).__name__}")
        return ""
    if c:
        write_text(c, t)
    return t


def files(cfg) -> tuple[list[Path], list[Path]]:
    """(your approved files, context files)"""
    own = [p for p in [cfg.declarations, *cfg.bullet_files] if p.is_file()]
    mine, ctx = {p.resolve() for p in own} | {cfg.keyword_bank.resolve(), cfg.master_resume.resolve()}, []
    for root in cfg.context:
        for p in [root] if root.is_file() else sorted(root.rglob("*")) if root.is_dir() else []:
            if p.is_file() and p.suffix.lower() in TEXT | {".pdf", ".docx"} and not SKIP_DIRS & set(p.parts) and p.resolve() not in mine and not p.name.startswith("~$") and p.name != "PUT_YOUR_FILES_HERE.txt" and p.parent != cfg.bullets:
                ctx.append(p)
    return own, ctx


def lines(cfg) -> tuple[list, list]:
    """Two lists of (file name, line number, text). Headings such as "Not used" in the declarations name things you have NOT done, so
    the lines under them are never evidence."""
    cache = cfg.data / "cache"
    own, ctx = files(cfg)
    out = ([], [])
    for group, dest in ((own, out[0]), (ctx, out[1])):
        for p in group:
            lack = False
            for n, line in enumerate(read_any(p, cache).splitlines(), 1):
                if p == cfg.declarations:
                    if line.startswith("#"):
                        lack = bool(NOT_MINE.match(line))
                    if lack or re.search(r"\b(not claimed|never claimed|have not used|not used)\b", line, re.I):
                        continue
                if line.strip() and not line.lstrip().startswith("<!--"):
                    dest.append((p.name, n, line))
    return out


def find(cfg, pattern: str, limit=40) -> str:
    try:
        r = re.compile(pattern, re.I)
    except re.error:
        r = re.compile(re.escape(pattern), re.I)
    own, ctx = lines(cfg)
    res = []
    for name, group in (("Bullets and declarations", own), ("Context", ctx)):
        hits = [(f, n, t) for f, n, t in group if r.search(t)]
        res.append(f"{name}: {len(hits)} line(s)")
        for f, n, t in hits[:limit]:
            m = r.search(t)
            a = max(0, m.start() - 160)
            res.append(f"  {f}:{n}: {'...' if a else ''}{t[a:m.end() + 200].strip()}")
    return "\n".join(res)
