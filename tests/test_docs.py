"""The documents must match the code."""
import re
import shlex

import pytest
import yaml
from conftest import ROOT

from tailorsmith import agent, config
from tailorsmith.cli import main, parser
from tailorsmith.config import DEFAULTS, PKG

DOCS = [ROOT / n for n in ("README.md", "AGENTS.md", "CONTRIBUTING.md")] + sorted((ROOT / "docs").glob("*.md")) + sorted((PKG / "prompts").glob("*.md")) + sorted((ROOT / "examples").rglob("README.md"))
TEMPLATE = (PKG / "templates/config.yaml").read_text(encoding="utf-8")


def commands():
    sub = next(a for a in parser()._actions if a.dest == "cmd")
    return sub.choices


@pytest.mark.parametrize("path", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_command_and_link_exists(path):
    text = path.read_text(encoding="utf-8")
    cmds = commands()
    code = "\n".join(re.findall(r"(?s)```[a-z]*\n(.*?)```", text) + re.findall(r"`([^`\n]+)`", re.sub(r"(?s)```.*?```", "", text)))
    for name, rest in re.findall(r"\btailorsmith ([a-z]+)((?: (?:--[a-z-]+|match|lines|try|build|check|review|setup|score|tailor)\b)*)", code):
        assert name in cmds, f"{path.name}: tailorsmith {name}"
        opts = {o for a in cmds[name]._actions for o in a.option_strings}
        for o in re.findall(r"--[a-z-]+", rest):
            assert o in opts, f"{path.name}: tailorsmith {name} {o}"
    for link in re.findall(r"\]\((?!https?://|#)([^)]+)\)", text):
        file, _, part = link.partition("#")
        assert (path.parent / file).exists(), f"{path.name}: {link}"
        if part:
            heads = re.findall(r"(?m)^#+ (.+)$", (path.parent / file).read_text(encoding="utf-8"))
            assert part in {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in heads}, f"{path.name}: {link}"


def test_the_config_template_matches_the_defaults(make):
    t = yaml.safe_load(TEMPLATE)
    for sec, values in DEFAULTS.items():
        assert set(t[sec]) <= set(values), sec
        missing = {k for k in values if not re.search(rf"(?m)^\s*#?\s*{k}:", TEMPLATE)} - {"max_job_pages", "workers", "extra_places"}
        assert not missing, missing
        for k, v in values.items():
            if k in t[sec] and k not in ("roles", "feeds"):
                assert t[sec][k] == v, f"{sec}.{k}"
    assert make(**t).countries == ["US"]


@pytest.mark.parametrize("line", re.findall(r"(?m)^\s*# (command: .+)$", TEMPLATE) + re.findall(r"(?m)^\s*#? ?(command: .+)$", (ROOT / "docs/automate.md").read_text(encoding="utf-8")))
def test_agent_lines_can_be_used(make, monkeypatch, line):
    monkeypatch.setattr(agent.shutil, "which", lambda x: "/bin/" + x)
    cmd = yaml.safe_load(line)["command"]
    got = agent.command(make(agent={"command": cmd}), 'say "hi" to $HOME')
    assert got.count('say "hi" to $HOME') == 1 and len(got) == len(shlex.split(cmd))


def test_prompts_are_filled_in(make):
    cfg = make()
    for step in agent.STEPS:
        t = agent.prompt_text(cfg, step)
        left = set(re.findall(r"\{\{([A-Z_]+)\}\}", t)) - {"MATCH", "CLAIMS", "DIDNOTFIT", "FAULTS", "LEDGER", "MISSING"}
        assert not left, (step, left)
    (cfg.home / "prompts").mkdir()
    (cfg.home / "prompts/score.md").write_text("mine {{DATA}}")
    assert agent.prompt_text(cfg, "score") == f"mine {cfg.data}"


def test_init_then_doctor_says_what_is_missing(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "ROOT", tmp_path)
    assert main(["list"]) == 1 and "tailorsmith init" in capsys.readouterr().err
    assert main(["init"]) == 0
    (tmp_path / "workspace/profile/declarations.md").write_text("mine")
    assert main(["init"]) == 0 and (tmp_path / "workspace/profile/declarations.md").read_text() == "mine"      # nothing is overwritten
    capsys.readouterr()
    assert main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "[FIX] master resume" in out and "[FIX] match_profile" in out and "[ok] declarations" in out
    assert main(["list"]) == 0


def test_the_github_workflow_in_the_docs_is_valid():
    text = (ROOT / "docs/automate.md").read_text(encoding="utf-8")
    w = yaml.safe_load(re.search(r"(?s)```yaml\n(   name: search.*?)```", text).group(1))
    keys = set(re.findall(r"(?m)^([A-Z_]+)=", (PKG / "templates/keys.env").read_text(encoding="utf-8")))
    assert set(w["jobs"]["search"]["env"]) == keys and any("search" in s.get("run", "") for s in w["jobs"]["search"]["steps"])
