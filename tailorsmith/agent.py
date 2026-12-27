"""Start your own coding agent (Claude Code, Codex, Gemini CLI or any other command) on one of the prompts."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from .config import PKG
from .util import log, now_utc, read_text

STEPS = ("setup", "score", "tailor")


def prompt_text(cfg, step: str) -> str:
    """One prompt, with this workspace's real paths filled in. A copy in <workspace>/prompts/ wins, so you can change it."""
    if step not in STEPS:
        raise SystemExit(f"Prompts: {', '.join(STEPS)}")
    own = cfg.home / "prompts" / f"{step}.md"
    t = read_text(own if own.exists() else PKG / "prompts" / f"{step}.md")
    T = cfg.tailoring
    values = {"WORKSPACE": cfg.home, "CONFIG": cfg.file, "CONTEXT": ", ".join(str(p) for p in cfg.context), "DECLARATIONS": cfg.declarations, "MATCH_PROFILE": cfg.match_profile,
              "BULLETS": cfg.bullets, "KEYWORD_BANK": cfg.keyword_bank, "MASTER": cfg.master_resume, "OUTPUT": cfg.output, "DATA": cfg.data, "BUILDS": T["builds"],
              "BUILD_SECTIONS": " or ".join(T["build_sections"]) or "no section", "SUMMARY_LINES": T["summary_lines"], "BULLET_LINES": T["bullet_lines"], "PAGES": T["pages"]}
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: str(values.get(m.group(1), m.group(0))), t)


def command(cfg, prompt: str) -> list[str]:
    c = cfg.agent["command"]
    if not c:
        raise SystemExit("No agent is set. Either open your agent in this folder and ask it, or set agent.command in config.yaml "
                         "(the file has ready lines for Claude Code, Codex and Gemini).")
    parts = [str(x) for x in c] if isinstance(c, list) else shlex.split(c)
    if not any("{prompt}" in p for p in parts):
        parts.append("{prompt}")
    exe = shutil.which(parts[0])
    if not exe:
        raise SystemExit(f"agent.command starts with {parts[0]!r}, which is not installed or not on your PATH")
    return [exe] + [p.replace("{prompt}", prompt) for p in parts[1:]]


def run(cfg, step: str, job: str = "") -> int:
    """Run the agent on one step and wait for it. Its output goes to the terminal and to data/logs/."""
    ask = f"Run the command `tailorsmith prompt {step}` and follow every instruction it prints, to the end."
    if step == "tailor":
        ask += f" The job is {job}. Nobody is watching this run: decide everything yourself and write open questions in the review."
    elif step == "score":
        ask += " Nobody is watching this run: do not ask questions."
    cmd = command(cfg, ask)
    env = dict(os.environ, TAILORSMITH_CONFIG=str(cfg.file), PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""))
    if step == "setup":        # the setup asks you questions, so it keeps the terminal
        return subprocess.run(cmd, cwd=cfg.home, env=env).returncode
    logs = cfg.data / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / f"{now_utc():%Y%m%d-%H%M%S}-{step}{'-' + re.sub(r'[^A-Za-z0-9.-]+', '_', job)[:50] if job else ''}.log"
    log(f"Starting the agent: {step} {job} (log: {path})")
    with open(path, "w", encoding="utf-8", errors="replace") as f:
        try:
            return subprocess.run(cmd, cwd=cfg.home, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, timeout=60 * float(cfg.agent["timeout_minutes"])).returncode
        except subprocess.TimeoutExpired:
            log(f"The agent was stopped after {cfg.agent['timeout_minutes']} minutes (agent.timeout_minutes)")
            return 124
