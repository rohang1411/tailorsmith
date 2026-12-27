#!/usr/bin/env python3
"""Look for personal data before you publish. Reads your own words from .private-patterns (one per line, # for comments, never committed)
and checks every file git would publish, their names, and the messages and authors of commits that are not on origin/main yet."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GENERIC = {
    "e-mail address": r"(?<![\w.+-])(?!no-reply@)[\w.+-]+@(?![\w-]+\.example\b)(?!example\.(?:com|org)\b)(?!users\.noreply\.github\.com\b)(?!anthropic\.com\b)[\w-]+\.[a-zA-Z]{2,}\b",
    "phone number": r"(?<![\w.-])(?:\+\d{1,3}[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY",
    "token": r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|sk-[A-Za-z0-9_-]{20,}|AIza[\w-]{30,}|xox[abp]-[\w-]{10,}|AKIA[A-Z0-9]{16})",
    "Google document id": r"/d/[A-Za-z0-9_-]{25,}",
    "home folder": r"(?:/home/|/Users/|C:\\Users\\)(?!you\b|user\b|name\b|me\b)[A-Za-z][\w.-]+",
}


def git(*a) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


def main() -> int:
    mine = ROOT / ".private-patterns"
    words = [w.strip() for w in mine.read_text(encoding="utf-8").splitlines() if w.strip() and not w.startswith("#")] if mine.exists() else []
    rules = {k: re.compile(v) for k, v in GENERIC.items()}
    rules.update({f"your word {w!r}": re.compile(r"(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])", re.I) for w in words})
    found = 0
    names = [n for n in git("ls-files", "-co", "--exclude-standard").splitlines() if (ROOT / n).is_file()]
    texts = [(n, n + "\n" + (ROOT / n).read_bytes().decode("utf-8", "ignore")) for n in names]
    new = "origin/main..HEAD" if git("rev-parse", "--verify", "-q", "origin/main") else "HEAD"
    texts.append(("commit messages", git("log", "--format=%an %ae %cn %ce%n%B", new)))
    for name, text in texts:
        for no, line in enumerate(text.splitlines()):
            for why, rx in rules.items():
                m = rx.search(line)
                if m:
                    found += 1
                    print(f"{name}:{no}: {why}: {line[max(0, m.start() - 40):m.end() + 40].strip()[:140]}")
    print(f"{len(names)} files checked, {len(words)} private words, {found} finding(s)" + ("" if words else ". Tip: list your own words in .private-patterns"))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
