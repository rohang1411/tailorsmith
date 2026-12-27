import pytest

from tailorsmith.filters import DROP, KEEP, MISMATCH, REVIEW, Filter

BASE = "About the role\nYou will build software with Python for our platform team and work with product people.\nRequirements\n"


def title(make, t, **s):
    return Filter(make(search={"roles": ["software"], "levels": ["entry", "mid"], **s})).title(t)


@pytest.mark.parametrize("t,want", [
    ("Software Engineer", KEEP), ("Backend Developer I", KEEP), ("New Grad Software Engineer, 2027", KEEP), ("Full-Stack Engineer", KEEP),
    ("Software Engineer Manufacturing Systems", KEEP), ("Account Executive", MISMATCH), ("Registered Nurse", MISMATCH), ("Research Analyst", MISMATCH),
    ("Data Scientist", MISMATCH), ("Software Engineer Intern", DROP), ("Staff Software Engineer", DROP), ("Engineering Manager, Software", DROP),
    ("RF Hardware Engineer, AI", DROP), ("Postdoctoral Researcher - AI", DROP)])
def test_titles(make, t, want):
    assert title(make, t).outcome == want


def test_title_settings(make):
    assert title(make, "Senior Software Engineer").outcome == KEEP          # the years in the text decide
    assert title(make, "Senior Software Engineer", senior_titles="drop").outcome == DROP
    assert title(make, "Senior Software Engineer", senior_titles="drop", levels=["senior"]).outcome == KEEP
    assert title(make, "Software Engineer Intern", levels=["intern"]).outcome == KEEP
    assert title(make, "Software Engineer", levels=["intern"]).outcome == DROP
    assert title(make, "Developer Advocate", include_titles=["developer advocate"], roles=[]).outcome == KEEP
    assert title(make, "Software Engineer, WordPress", exclude_titles=["wordpress"]).outcome == DROP
    assert title(make, "Product Designer", roles=["design"]).outcome == KEEP
    assert title(make, "Embedded Firmware Engineer", roles=["hardware"]).outcome == KEEP


def judge(make, text, title="Software Engineer", locations=("New York, NY",), **s):
    s = {"roles": ["software"], "years_experience": 1, **s}
    return Filter(make(search=s)).evaluate({"title": title, "company": "Example", "locations": list(locations)}, BASE + text)


@pytest.mark.parametrize("text,want", [
    ("- 2+ years of experience with Python", KEEP),
    ("- 3+ years of professional software experience", REVIEW),
    ("- 5+ years of professional software experience", DROP),
    ("- Minimum of six years of experience building software", DROP),
    ("- 0-2 years of experience", KEEP),
    ("Our company has 25 years of experience in payments.", KEEP)])
def test_years(make, text, want):
    d = judge(make, text)
    assert d.outcome == want, (d.flags, d.evidence)


def test_years_follow_the_config(make):
    assert judge(make, "- 5+ years of professional software experience", years_experience=5).outcome == KEEP
    assert judge(make, "- 3+ years of professional software experience", drop_years=3, flag_years=2).rule == "years"


def test_a_preferred_line_does_not_drop(make):
    assert judge(make, "- 1+ years of experience\nPreferred qualifications\n- 6+ years of experience with Java").outcome != DROP


@pytest.mark.parametrize("text", ["We are unable to sponsor visas for this position.", "Applicants must be authorized to work in the U.S. without sponsorship now or in the future."])
def test_sponsorship(make, text):
    assert judge(make, text).outcome == KEEP
    d = judge(make, text, work_authorization="needs_sponsorship")
    assert (d.outcome, d.rule) == (DROP, "sponsorship")
    d = judge(make, text, work_authorization={"US": "needs_sponsorship", "default": "citizen"})
    assert d.outcome == DROP


@pytest.mark.parametrize("text", ["Must be a U.S. citizen.", "An active Secret security clearance is required."])
def test_citizenship(make, text):
    assert judge(make, text).outcome != DROP
    d = judge(make, text, work_authorization="needs_sponsorship")
    assert (d.outcome, d.rule) == (DROP, "citizenship")


def test_equal_opportunity_text_is_not_a_citizenship_rule(make):
    t = "We do not discriminate on the basis of race, religion, citizenship status or national origin."
    assert judge(make, t, work_authorization="needs_sponsorship").outcome == KEEP


def test_degree(make):
    t = "- PhD in computer science required"
    assert any("PhD" in f for f in judge(make, t).flags)
    assert not judge(make, t, degree="phd").flags


@pytest.mark.parametrize("locs,cfg,want", [
    (["Berlin, Germany"], {}, DROP), (["Berlin, Germany"], {"countries": ["DE"]}, KEEP), (["Rome, GA"], {}, KEEP), (["Vienna, VA"], {}, KEEP), (["Bangalore, IN"], {}, DROP),
    (["London, UK", "Boston, MA"], {}, KEEP), (["Toronto, ON"], {"countries": ["CA"]}, KEEP), (["Boston, MA"], {"places": ["New York", "NJ"]}, DROP),
    (["Jersey City, NJ"], {"places": ["New York", "NJ"]}, KEEP), (["Remote - US"], {"remote": "only"}, KEEP), (["Boston, MA"], {"remote": "only"}, DROP)])
def test_locations(make, locs, cfg, want):
    d = judge(make, "- 1+ years of experience", locations=locs, **cfg)
    assert d.outcome == want, (d.flags, d.evidence)


def test_no_text_is_kept_and_flagged(make):
    d = Filter(make()).evaluate({"title": "Software Engineer", "locations": ["Austin, TX"]}, "")
    assert d.outcome == REVIEW and "could not be read" in d.flags[0]


def test_wrong_settings_are_explained(make):
    for bad, word in (({"roles": ["wizard"]}, "Choose from"), ({"levels": ["guru"]}, "Choose from"), ({"countries": ["XX"]}, "two-letter"), ({"colour": 1}, "unknown setting"),
                      ({"work_authorization": "maybe"}, "Choose from")):
        with pytest.raises(SystemExit) as e:
            make(search=bad)
        assert word in str(e.value)
    assert make(search={"countries": [False]}).countries == ["NO"]          # YAML reads an unquoted NO as false
