import json
import shutil

import pytest

from tailorsmith import config
from tailorsmith.cli import main
from tailorsmith.tailor import keywords, latex
from tailorsmith.tailor.check import Check, coverage, load_keywords
from tailorsmith.util import read_text

needs_tex = pytest.mark.skipif(not shutil.which("pdflatex"), reason="pdflatex is not installed")
JOB = "own-tidepool-freight-backend-engineer"


def cli(ws, *args):
    return main(["--config", str(ws), *args])


@pytest.fixture
def run(example, capsys):
    """The example job, started, with the example's keyword list and edits in place."""
    assert cli(example, "add", "--jd", str(example / "jobs/tidepool_backend.txt"), "--company", "Tidepool Freight", "--title", "Backend Engineer", "--location", "Chicago, IL", "--pick") == 0
    assert cli(example, "start") == 0
    d = example / "data" / "runs" / JOB
    for f in (example / "run").iterdir():
        shutil.copyfile(f, d / f.name)
    capsys.readouterr()
    return example, d


def tex(example):
    return read_text(example / "profile/resume.tex")


# ---------------------------------------------------------------- reading and editing LaTeX
def test_parts_of_the_page(example):
    us = latex.scan(latex.no_comments(tex(example)))
    assert [u.label for u in us][:4] == ["Summary", "Education", "Northgate Freight, bullet 1", "Northgate Freight, bullet 2"]
    assert us[2].text.startswith("Cut order-routing latency by 35% (1.4s \u2192 0.9s)")
    assert [u.label for u in us if u.kind == "skills"] == ["Skills: Languages", "Skills: Frameworks", "Skills: Data & Cloud", "Skills: Tools & Practices"]


def test_edits_change_only_what_they_name(example):
    t = tex(example)
    assert latex.build(t, []) == t
    new = latex.build(t, [("remove Northgate Freight, bullet 1", "-"), ("after Northgate Freight, bullet 2", "Added one"), ("Northgate Freight, bullet 3", "Changed"),
                          ("Skills: Languages", "Java"), ("after Skills: Languages", r"\textbf{New}{: X}"), ("remove Skills: Tools & Practices", "-"), ("Summary", "Engineer.")])
    got = {u.label: u.text for u in latex.scan(latex.no_comments(new))}
    assert got["Northgate Freight, bullet 1"].startswith("Prevented") and got["Northgate Freight, bullet 2"] == "Added one" and got["Northgate Freight, bullet 3"] == "Changed"
    assert got["Skills: Languages"] == "Languages: Java" and got["Skills: New"] == "New: X" and "Skills: Tools & Practices" not in got and got["Summary"] == "Engineer."
    assert latex.build(t, latex.merged([("Summary", "A"), ("Summary", "=")])) == t
    for bad in (("Nobody, bullet 1", "x"), ("Summary", r"\textbf{open"), ("replace nothing here", "x")):
        with pytest.raises(latex.EditError):
            latex.build(t, [bad])


def test_a_reserve_entry_comes_back():
    t = "\\begin{document}\n\\section{Experience}\n  \\resumeSubheading{A}{}{Dev}{}\n  \\resumeItem{One}\n  % \\resumeSubheading{B}{}{Dev}{}\n  % \\resumeItem{Two}\n\\end{document}\n"
    assert len(latex.scan(latex.no_comments(t))) == 1
    got = latex.build(t, [("uncomment {B}{}{Dev}", "+")])
    assert [u.label for u in latex.scan(latex.no_comments(got))] == ["A, bullet 1", "B, bullet 1"]


# ---------------------------------------------------------------- keywords
@pytest.mark.parametrize("kw,text,hit", [
    ("REST APIs", "designed a REST API", True), ("microservices", "one microservice", True), ("Go", "we go fast", False), ("Go", "written in Go", True), ("Java", "JavaScript", False),
    ("C", "C++ and C#", False), ("C++", "in C++ and", True), ("event-driven", "event driven systems", True), ("maintainability", "maintainable code", True), ("AI", "said", False), (".NET", "C#/.NET", True)])
def test_matching(kw, text, hit):
    assert bool(keywords.rx(kw).search(text)) == hit


def test_bank_learns_and_never_forgets(tmp_path):
    p = tmp_path / "bank.md"
    r = {"kw": "Kafka", "alts": ["Apache Kafka"], "type": "tool", "tier": "A", "claim": "proven", "why": "", "where": "skills", "at": "Skills: Data", "snippet": "", "own_hits": []}
    keywords.update_bank(p, [r, {**r, "kw": "Rust", "alts": [], "where": "", "at": "", "why": "no experience (declared)"}], "Acme | Co")
    keywords.update_bank(p, [{**r, "where": "bullet", "at": "X, bullet 1", "snippet": "built Kafka consumers"}], "Beta")
    rows = {x["kw"]: x for x in keywords.bank_rows(p)}
    assert rows["Kafka"]["status"] == "PLACE" and rows["Kafka"]["cells"][8] == "Acme / Co, Beta" and rows["Rust"]["status"] == "GAP"
    assert [x[0]["kw"] for x in keywords.bank_hits(keywords.bank_rows(p), "Apache Kafka needed")] == ["Kafka"]
    text = read_text(p).replace("auto (Acme", "me (Acme")       # rows you wrote yourself keep their meaning
    p.write_text(text)
    keywords.update_bank(p, [{**r, "kw": "Rust", "alts": [], "where": "bullet", "at": "Y"}], "Gamma")
    assert {x["kw"]: x for x in keywords.bank_rows(p)}["Rust"]["status"] == "GAP"


# ---------------------------------------------------------------- the whole run
@needs_tex
def test_the_example_run_from_start_to_saved_resume(run, capsys):
    ws, d = run
    job = read_text(d / "job.md")
    assert "Northgate Freight, bullet 1" in job and "Kubernetes" in job
    assert cli(ws, "resume", "match") == 0 and "42%" in capsys.readouterr().out
    assert cli(ws, "resume", "build") == 0
    assert cli(ws, "resume", "check") == 0
    out = capsys.readouterr().out
    assert "FLAGS: none" in out and "after 88%" in out, out
    assert cli(ws, "resume", "review") == 0
    review = read_text(d / "review.md")
    assert "{{" not in review and "## Did not fit" not in review and "| Kubernetes | MEDIUM | Missing |" in review
    assert cli(ws, "finish") == 0
    folder = ws / "resumes" / "Tidepool Freight" / f"Backend Engineer ({JOB})"
    assert sorted(p.name for p in folder.iterdir()) == ["Jordan_Avery_Resume.pdf", "Jordan_Avery_Resume.tex", "jd.txt", "review.md"]
    rec = json.loads(read_text(ws / "data/jobs.json"))[JOB]
    assert (rec["status"], rec["match_before"], rec["match_after"]) == ("Tailored", 42, 88)
    assert (ws / "profile/keyword_bank.md").exists() and (ws / "data/jobs.xlsx").exists()
    assert cli(ws, "pick", JOB) == 1 and cli(ws, "pick", JOB, "--again") == 0       # not twice by accident
    capsys.readouterr()
    assert cli(ws, "start") == 0 and "Keyword bank rows this job uses (2" in read_text(d / "job.md")


def check(ws, d, edits=None, **change):
    """Flags of the example page after more edits and changed keyword entries."""
    cfg = config.load(str(ws))
    ks = load_keywords(d / "keywords.json")
    for k in ks:
        k.update(change.get(k["kw"].replace(" ", "_").replace("-", "_"), {}))
    base = latex.parse_edits(d / "edits.txt")
    page = latex.build(read_text(cfg.master_resume), latex.merged([*base, *(edits or [])]))
    return "\n".join(Check(cfg, page, ks, read_text(d / "jd.txt")).run().flags)


@needs_tex
@pytest.mark.parametrize("edits,change,want", [
    ([("Northgate Freight, bullet 1", "Cut latency by batching PostgreSQL relational database lookups in Java and Spring Boot microservices that assign orders to 40 warehouses")], {}, "NUMBER LOST"),
    ([("Northgate Freight, bullet 1", r"Cut order-routing latency by \textbf{75\% (1.4s $\to$ 0.9s)} and 35\% by batching relational database (PostgreSQL) lookups in Java and Spring Boot microservices for 40 warehouses")], {}, "NEW NUMBER"),
    ([("Northgate Freight, bullet 2", "Raised reliability with Terraform")], {}, "a build is not done yet"),
    ([("Skills: Languages", "Java, Python, TypeScript, SQL, Haskell")], {}, "'Haskell' is new"),
    ([("Summary", "Software Engineer with strong communication skills")], {}, "SUMMARY"),
    ([], {"Kubernetes": {"why": "tried and failed: no room"}}, "needs a basis"),
    ([], {"SQL": {"why": ""}}, "in Skills only, which needs one of these reasons"),
    ([], {"microservices": {"limits": ""}}, 'needs "limits"'),
    ([], {"Kubernetes": {"why": "no room"}}, "no accepted reason"),
    ([], {"Docker": {"why": "at length limit", "fit": [{"unit": "Trailmap, bullet 2", "text": r"Reduced database load by \textbf{60\%} by caching searches in Redis on Docker"}]}}, "does not hold"),
    ([("Northgate Freight, bullet 1", "Cut " + "order routing latency and " * 12 + r"\textbf{35\% (1.4s $\to$ 0.9s)}")], {}, "TOO LONG")])
def test_what_the_check_catches(run, edits, change, want):
    ws, d = run
    flags = check(ws, d, edits, **change)
    assert want in flags, flags


@needs_tex
def test_a_lost_master_keyword_is_a_regression(run):
    ws, d = run
    assert "REGRESSION: 'on-call'" in check(ws, d, [("Northgate Freight, bullet 3", "Improved observability with Prometheus")], on_call={"why": ""})


@needs_tex
def test_try_keeps_the_first_wording_that_fits(run, capsys):
    ws, d = run
    long = "Halved false pages (22 to 11 a week) " + "for the rotation and " * 12 + "observability"
    (d / "cands.txt").write_text(f"Northgate Freight, bullet 3 ::: {long}\nNorthgate Freight, bullet 3 ::: Halved false pages (22 to 11 a week) for on-call\nSkills: Languages ::: Java, SQL, Python\n")
    assert cli(ws, "resume", "try", "cands.txt", "--build") == 0
    out = capsys.readouterr().out
    assert "FAIL Northgate Freight, bullet 3" in out and "LOSES observability" in out and "Built" in out
    e = dict(latex.merged(latex.parse_edits(d / "edits.txt")))
    assert e["Northgate Freight, bullet 3"].endswith("for on-call") and e["Skills: Languages"] == "Java, SQL, Python"


@needs_tex
def test_finish_refuses_a_page_with_flags_and_keeps_earlier_versions(run, capsys):
    ws, d = run
    (d / "review.md").write_text("x")
    ks = json.loads(read_text(d / "keywords.json"))
    for k in ks:
        if k["kw"] == "SQL":
            k["why"] = ""
    (d / "keywords.json").write_text(json.dumps(ks))
    cli(ws, "resume", "build")
    assert cli(ws, "finish") == 1 and "flag(s)" in capsys.readouterr().err
    assert cli(ws, "finish", "--force") == 0
    assert cli(ws, "pick", JOB, "--again") == 0 and cli(ws, "start") == 0
    with open(d / "edits.txt", "a") as f:
        f.write("Skills: Languages ::: Java, SQL\n")
    cli(ws, "resume", "build")
    (d / "review.md").write_text("y")
    assert cli(ws, "finish", "--force") == 0
    folder = ws / "resumes" / "Tidepool Freight" / f"Backend Engineer ({JOB})"
    assert read_text(folder / "earlier_1" / "review.md") == "x" and read_text(folder / "review.md") == "y"


def test_release_gives_the_job_back(run):
    ws, d = run
    assert cli(ws, "release", JOB, "no time") == 0
    r = json.loads(read_text(ws / "data/jobs.json"))[JOB]
    assert r["status"] == "Picked" and "no time" in r["notes"]


def test_bad_keyword_files_are_explained(tmp_path):
    p = tmp_path / "k.json"
    for body, word in (("{", "not valid JSON"), ('[{"x": 1}]', "needs"), ('[{"kw": "a"}, {"kw": "A"}]', "twice"), ('[{"kw": "a", "claim": "maybe"}]', "claim must be")):
        p.write_text(body)
        with pytest.raises(SystemExit) as e:
            load_keywords(p)
        assert word in str(e.value)
    p.write_text('[{"kw": "Java", "tier": "A"}, {"kw": "fast-paced", "tier": "C"}]')
    from tailorsmith.tailor.check import Page
    assert coverage(Page(r"\begin{document}\section{X}\resumeItem{Java}\end{document}"), load_keywords(p)) == 100
