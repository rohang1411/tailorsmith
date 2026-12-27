"""The filter rules. Every posting ends as keep, review, drop or mismatch, and nothing here uses a model or the network.

    keep      passes every rule
    review    passes, with flags that say what to check by hand
    drop      a confident match on a written rule; the drop carries the rule and the exact words that triggered it
    mismatch  the title is a different job altogether (a recruiter, a chef); counted, never listed

When a rule is unsure, the job stays and is flagged. The answers come from the `search` section of config.yaml.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import yaml

from . import places as places_mod
from .config import DATA, Config
from .eligibility import DEGREES, citizenship_class, degree_tag, pick_years, sponsorship_class
from .util import clean_text, norm_match, sentences

KEEP, REVIEW, DROP, MISMATCH = "keep", "review", "drop", "mismatch"


@dataclass
class Decision:
    outcome: str = KEEP
    flags: list = field(default_factory=list)   # what to check by hand
    rule: str = ""                              # the rule that dropped it: role, level, location, years, citizenship, sponsorship, degree, company
    evidence: str = ""                          # the words behind the drop
    senior: bool = False                        # a senior title when senior is not on your list: the years in the text decide
    entry: str = ""                             # why the job reads as an entry-level one ("" when it does not)
    country: str = ""                           # the country of yours the job is in, when the location says so

    def flag(self, rule: str, why: str, text: str = ""):
        f = f"{rule}: {why}" + (f' ("{text[:220]}")' if text else "")
        if f not in self.flags:
            self.flags.append(f)

    def drop(self, rule: str, text: str):
        if self.outcome != DROP:
            self.outcome, self.rule, self.evidence = DROP, rule, text[:500]


def _rx(*parts):
    return re.compile("|".join(parts), re.I) if parts else None


# ---------------------------------------------------------------- level words in a title
INTERN = _rx(r"\bintern(ship)?s?\b", r"\bco-?op\b", r"\bsummer analyst", r"\bworking student", r"\bstudent researcher", r"\bplacement\b", r"\btrainee\b")
NEW_GRAD = _rx(r"new[- ]?grads?\b", r"new college grad", r"\bcollege grad", r"\bcampus\b", r"\buniversity\b(?! of)", r"\bearly[- ]careers?\b", r"\bentry[- ]level\b",
               r"\bgraduate\b(?! (student|research|degree|school|assistant))", r"\bgrads?\b", r"\bclass of 20\d\d\b", r"\b20[23]\d\s*(start|cohort|new grad|grad|university|early career)",
               r"\[20[23]\d\]", r"\brecent grad", r"\bapprentice")
JUNIOR = _rx(r"\bjunior\b", r"\bjr\.?(?=\s|,|$)", r"^\W*associate\b(?! (director|vice|principal|partner|general|manager|professor|vp|product manager))",
             r"\bassociate (software|swe|sde|developer|engineer|data|ml|ai|machine|backend|back-end|front|full|systems|product|applied|technical|designer|analyst)",
             r"\b(engineer|developer|swe|sde|scientist|analyst|programmer|designer)\s*[,-]?\s*(i|1)(?![\w+])", r"\blevel (i|1)\b(?!\w)", r"\bl3\b", r"\bic[12]\b")
MID = _rx(r"\biii\b", r"(engineer|developer|scientist)\s*3\b", r"mid[- ]?level", r"\bmid\b")
SENIOR = _rx(r"\bsenior\b", r"\bsr\.?(?=\s|$|,|/)")
# numbered ladders ("Engineer 5", "(L5)", IC4, SMTS) read like "Senior": the years in the text decide
NUMBERED_SENIOR = _rx(r"(engineer|developer|scientist)\s*[45]\b", r"\bl5\b", r"\bic4\+?(?!\d)", r"\bsmts\b")
STAFF = _rx(r"(?<!technical )\bstaff\b(?! (of|engineer(ing)? (co-?op|intern)))", r"\bprincipal\b", r"(?-i:\b(Lead|LEAD|lead|Leads|leads)\b)", r"(?<!solutions )(?<!solution )\barchitect\b",
            r"\bdistinguished\b", r"\bfellow\b(?!ship)", r"\b(iv|v|vi|vii)\b(?=\s*$|\s*[,(/-])", r"(engineer|developer|scientist)\s*[6-9]\b", r"\bl[6-9]\b", r"\bexpert\b",
            r"\b[pl]mts\b", r"\btechnical leader\b", r"\bic[5-9]\b")
MANAGER = _rx(r"\bmanager\b", r"\bmgr\b", r"\bmanagement\b(?! (system|platform|software|tool|service|api))", r"\bdirector\b", r"\bhead of\b", r"\bvice president\b", r"\b[as]?vp\b",
              r"\bsupervisor\b", r"\bexecutive\b", r"\bchief\b")
# job names that hold a level word without being that level
LEVEL_FREE = _rx(r"(product|program|project|account|community|brand|content|social media|customer success|partner|delivery|engagement|office|growth|campaign|marketing|category|case) (manager|management)",
                 r"account executive", r"executive assistant", r"chief of staff", r"lead generation", r"(assistant|associate) staff")
PHD_TITLE = _rx(r"\bph\.?d\b", r"\bdoctora", r"\bpost-?doc")
POSTDOC = _rx(r"\bpost-?doc")
JD_ENTRY = _rx(r"\bnew[- ]?grad(uate)?s?\b", r"\brecent (college |university )?graduates?\b", r"\bclass of 20[23]\d\b", r"\bentry[- ]level\b", r"\bearly[- ]career\b", r"\buniversity (grad|recruit)",
               r"\b0\s*[-\u2013to]+\s*[1-3]\+?\s*years?\b", r"\bno (prior |previous )?(professional |work )?experience (is )?(required|necessary|needed)\b", r"\bnew college\b")
JD_ENTRY_NOT = _rx(r"\b(no|not|isn't|without)\b.{0,25}\b(new[- ]?grads?|entry[- ]level|recent graduates?)\b")

# ---------------------------------------------------------------- what the text of a software job talks about
HW_JD = {"verilog": r"verilog|systemverilog", "vhdl": r"\bvhdl\b", "rtl": r"\brtl\b", "uvm": r"\buvm\b", "fpga": r"\bfpga", "asic": r"\basics?\b",
         "tapeout": r"tape-?out", "physical design": r"physical design|place (and|&) route|floorplan", "logic design": r"logic design|logic synthesis|digital design",
         "eda": r"synopsys|cadence|virtuoso|innovus|\beda\b|mentor graphics", "spice": r"\bspice\b|hspice|spectre", "analog": r"\banalog\b|mixed-signal",
         "dsp": r"\bdsp\b|digital signal processing", "rf": r"\brf\b|radio frequency|antenna|\bphy\b", "board": r"\bpcb\b|schematic|oscilloscope|logic analy[sz]er|lab equipment",
         "firmware": r"firmware|\brtos\b|bare[- ]metal|device drivers?|microcontroller|\bbsp\b", "silicon": r"\bsilicon\b|\bsoc\b|semiconductor|wafer|\bcmos\b",
         "circuit": r"\bcircuits?\b|transistor|power integrity|signal integrity"}
SW_JD = _rx(r"\bpython\b", r"\bjava\b", r"javascript", r"typescript", r"\bgolang\b", r"\bgo\b(?= (or|and|,))", r"\bsql\b", r"\breact\b", r"\bnode\.?js",
            r"\baws\b", r"\bgcp\b", r"\bazure\b", r"kubernetes", r"\bdocker\b", r"\brest(ful)? api", r"microservice", r"machine learning", r"pytorch",
            r"tensorflow", r"\bllms?\b", r"\bspark\b", r"back-?end", r"front-?end", r"full-?stack", r"distributed system", r"\bkafka\b", r"web (application|service)",
            r"cloud (service|platform|infrastructure|native)", r"data pipeline", r"\bapis?\b")
_HW_RX = {k: re.compile(v, re.I) for k, v in HW_JD.items()}


def jd_domain(text: str) -> tuple[list, int]:
    """(hardware topics the JD names, count of software topics): a software title over a chip, RF or firmware job (Qualcomm's DSP
    Applications Software Engineer) reads as hardware here and not in its title."""
    t = norm_match(text[:12000])
    hw = [k for k, rx in _HW_RX.items() if rx.search(t)]
    sw = len({m.group(0) for m in SW_JD.finditer(t)})
    return hw, sw


# ---------------------------------------------------------------- reading the text by section
REQ_HEAD = _rx(r"minimum qualifications?", r"basic qualifications?", r"required qualifications?", r"\brequirements?\b",
               r"what you('ll| will)? (need|bring)", r"must[- ]haves?", r"you (have|bring|should have)", r"who you are",
               r"qualifications?", r"about you", r"what we('re| are) looking for", r"skills (and|&) experience",
               r"your (background|experience|skills)", r"we('re| are) looking for", r"what you('ll| will)? have")
PREF_HEAD = _rx(r"preferred", r"nice[- ]to[- ]haves?", r"bonus", r"\bplus(es)?\b", r"desired", r"\bideally\b", r"extra credit",
                r"stand out", r"additional(ly)? (qualifications|skills)", r"good to have", r"not required")
# "The ideal candidate will have 5+ years": the company's real bar written as a portrait, not a wish list
IDEAL_HEAD = _rx(r"ideal (candidate|credentials|background|profile|engineer|hire)", r"ideal [\w ]{0,40}(will|should|would) (have|bring|be)",
                 r"ideal [\w ]{0,40}(has|brings|is)\b")
OTHER_HEAD = _rx(r"about (us|the (team|company|role))", r"benefits", r"(compensation|salary|pay) (range|transparency)",
                 r"what we offer", r"perks", r"equal (employment )?opportunit", r"responsibilities", r"what you('ll| will) do",
                 r"the role", r"our (mission|team|culture)", r"how we work", r"why (join|work)")


def sections(text: str) -> list[tuple[str, str]]:
    """(section, sentence) pairs; section is 'required', 'preferred' or 'other' from the nearest heading."""
    cur = "other"
    out = []
    for line in text.split("\n"):
        s = line.strip(" -*:\t")
        if not s:
            continue
        if len(s) <= 80 and not re.search(r"[.!?]\s*$", s) and len(s.split()) <= 9:
            if IDEAL_HEAD.search(s):
                cur = "required"
                continue
            if PREF_HEAD.search(s):
                cur = "preferred"
                continue
            if REQ_HEAD.search(s):
                cur = "required"
                continue
            if OTHER_HEAD.search(s):
                cur = "other"
                continue
        for sent in sentences(s):
            out.append((cur, sent))
    return out


# ---------------------------------------------------------------- years of experience
NUMW = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "twelve": 12, "fifteen": 15}
_NUM = r"(\d{1,2}|" + "|".join(NUMW) + r")"
YEARS = re.compile(r"(?:(?:minimum|at least|min\.?)\s+(?:of\s+)?)?" + _NUM + r"\s*(?:\(\d+\)\s*)?(?:\+|plus)?\s*(?:(?:-|to|–)\s*"
                   + _NUM + r"\s*)?(?:\+\s*)?(?:(?:or|and)\s+(?:more|greater|above|higher|up)\s+)?(?:years?|yrs?)\b", re.I)
EXP_WORD = re.compile(r"experience|\bexp\b|professional|industry|in (software|engineering|the field)|working (in|on|with)|"
                      r"developing|building|programming|coding|hands-on|\broles?\b|\bpositions?\b|engineer", re.I)
REQ_CUE = _rx(r"required", r"\bmust\b", r"minimum", r"at least", r"you have", r"you'll need", r"you will need", r"requires?",
              r"\bbring\b", r"you('ve| have) (spent|worked)", r"we('re| are) looking for", r"should have", r"\d\+ (years|yrs)")
PREF_CUE = _rx(r"preferred", r"nice to have", r"\bbonus\b", r"\bplus\b", r"\bideal(ly)?\b", r"desired", r"a plus",
               r"would be (great|nice)", r"not required", r"\bpreferably\b", r"advantageous")
# Words that make "5 years" something other than a requirement: a company talking about itself, not "We're looking for engineers with 5+ years".
NOT_EXP = _rx(r"years? (of age|old)", r"\bwe(?:'ve|\u2019ve| have| are|'re|\u2019re)? (?:been|built|served|worked|spent|delivered|operated|helped|grown|launched|started|founded|existed|more than|over)\b",
              r"\bour (company|team|founders?|platform|customers|clients|firm|organi[sz]ation|business)\b[^.]{0,30}\b(has|have|is|are|with|for)\b",
              r"founded", r"(company|team) (has|with)", r"\bago\b", r"anniversar", r"years? (in|of) (business|operation)", r"warranty",
              r"multi-year", r"next (few|\d+) years", r"years? of (employment|service|tenure)", r"(in|over) the (last|past) \d+ years",
              r"\bspent \d+ years", r"for (the )?(past|last|over|more than) \d+ years", r"\bafter \d+ years", r"employer will accept",
              r"as equivalent to", r"in lieu of", r"equivalent to (a|the) (master|bachelor)", r"years? of age", r"\bat (google|amazon|meta|apple|microsoft)\b.{0,20}years")


def _num(s):
    return NUMW.get(s.lower()) if not s.isdigit() else int(s)


def _window(sent, m, before=80, after=120):
    return sent[max(0, m.start() - before): m.end() + after]


def clip(sent: str, limit=300) -> str:
    """Evidence for a years rule: the sentence, or the words around its first number of years when it is a run-on."""
    m = YEARS.search(sent) if len(sent) > limit else None
    return _window(sent, m).strip() + " ..." if m else sent


# "5+ years of experience, preferably with distributed systems" requires the years and prefers the domain; only a cue
# before the number, or "preferred" / "a plus" in the number's own clause, makes the years themselves a preference
PREF_AFTER = re.compile(r"^[^,;.()]*?\b(preferred|a plus|nice to have|desired|is a bonus|advantageous|not required|"
                        r"would be (great|nice))\b", re.I)


def _preferred(sent, m) -> bool:
    before = re.sub(r"\bplus\s*$|\)\s*plus\b", "", sent[max(0, m.start() - 120): m.start()], flags=re.I)  # "degree plus 2 years"
    return bool(PREF_CUE.search(before) or PREF_AFTER.search(sent[m.end():]))


# the "or" that joins two ways to qualify ("..., or Master's with 3 years"), as opposed to an "or" inside a list of skills
_ALT = re.compile(r"(?:^|[;,.)]\s*|\s)or\s+[^,;.]{0,45}$", re.I)


# "Bachelor's degree or four or more years of work experience": the years are the other way in, for people without the degree.
_DEGREE_OR = re.compile(r"(degree|diploma|bachelor'?s?|master'?s?|\bb\.?s\.?|\bm\.?s\.?|internships?( experience)?|certifications?|training|co-?op)\W+(?:in [^,;.]{0,50}\W+)?or\s+(?:at least |a minimum of |minimum of |over |more than )?$", re.I)
# Amazon's "Employer will accept a Bachelor's degree ... and five years ... as equivalent to a master's degree" is an equivalence clause
_EQUIV = re.compile(r"^\W*(alternatively,? )?(the )?employer will (accept|consider)", re.I)


def years_in(sent: str, skip_preferred: bool = False, loose: bool = False, degree: str = "bachelor"):
    """Minimum years a sentence asks for, or None.
    Several numbers: alternatives ("5 years, or a Master's and 3 years") take the path of your degree, and a list ("5+ years of X,
    with at least 2 years of Y") takes the largest.
    loose: the sentence sits under a requirements heading, so "5+ years in supply planning" counts without the word "experience"."""
    parts, last, has_or = [], 0, False
    if _EQUIV.search(sent):
        return None
    for m in YEARS.finditer(sent):
        w = _window(sent, m)   # some boards run a whole JD into one "sentence": judge the words near the number
        if (not (loose or EXP_WORD.search(w))) or NOT_EXP.search(w) or (skip_preferred and _preferred(sent, m)):
            continue
        lo = _num(m.group(1))
        if lo is not None and 0 <= lo <= 20:
            between = sent[last: m.start()]
            if not parts and DEGREES.get(degree, 1) >= 1 and _DEGREE_OR.search(sent[max(0, m.start() - 120): m.start()]):
                continue    # the years are only one of two ways in, and the other is the degree
            if parts and _ALT.search(between):
                has_or = True
            before = re.split(r"\bor\b|;", between[-70:], flags=re.I)[-1]
            after = re.split(r"\bor\b|;|\.\s", sent[m.end(): m.end() + 70], flags=re.I)[0]
            parts.append((lo, degree_tag(before, after)))
            last = m.end()
    return pick_years(parts, has_or, degree)


_BULLET = re.compile(r"^\W*(at least |a minimum of |minimum( of)? |over |more than |\d|(one|two|three|four|five|six|seven|eight|nine|ten) |bachelor|master|ph\.?d|b\.?[sa]\.?[ /,]|m\.?s\.?[ /,]|ba/bs|doctorate|or |and )", re.I)


def _bullet(sent: str) -> bool:
    """A short line that begins with a number of years or a degree reads as a requirement bullet even when the page has no heading
    the parser knows ("5+ years of industry experience ..." under "What we're looking for in you")."""
    return len(sent) <= 320 and bool(_BULLET.search(sent))


def _merge_alternatives(secs):
    """Microsoft and others write the ways in on separate lines: "Master's Degree AND 3+ years", then "OR Bachelor's Degree AND 4+
    years". Read alone, the second line says 4. Lines that begin with OR are joined to the line before."""
    out = []
    for sec, sent in secs:
        if out and re.match(r"^\W*or\b", sent, re.I) and out[-1][0] == sec:
            out[-1] = (sec, out[-1][1] + " " + sent)
        else:
            out.append((sec, sent))
    return out


PHD_REQ = _rx(r"ph\.?d\.?( degree)? (is |are )?(required|mandatory)", r"(must|required to) (have|hold|possess) (a |an )?(ph\.?d|doctora)",
              r"requires? (a |an )?(ph\.?d|doctora)", r"currently (pursuing|enrolled in) (a )?ph\.?d")
MASTER_REQ = _rx(r"master'?s?( degree)? (is |are )?(required|mandatory)", r"(must|required to) (have|hold|possess) (a |an )?(master|m\.?s\.?\b)", r"requires? (a |an )?master")
US_PERSON_TITLE = _rx(r"us persons?", r"us citizens?(hip)?", r"\bclearance\b", r"ts/sci", r"public trust", r"\bpolygraph\b")
THIS_ROLE = re.compile(r"\b(this|the) (role|position|job|opportunity|posting|vacancy)\b|\bfor this\b|\bat this time\b", re.I)
PR_OK = _rx(r"permanent residen", r"\bus persons?\b", r"green card", r"\bprotected individual")
JOB_NOUN = _rx(r"engineer", r"developer", r"scientist", r"\banalyst\b", r"programmer", r"technical staff", r"\bmts\b")
REMOTE = _rx(r"\bremote\b", r"work from home", r"\bwfh\b", r"\bdistributed\b", r"\banywhere\b")
SOFTWARE_PACKS = {"software", "data_ml", "data_science"}


class Filter:
    """All rules for one config. Build it once, then call title() on every posting and evaluate() on the ones whose text was read."""

    def __init__(self, cfg: Config):
        s = self.s = cfg.search
        self.cfg = cfg
        d = yaml.safe_load((DATA / "roles.yaml").read_text(encoding="utf-8"))
        mine = [d["packs"][r] for r in s["roles"]]
        self.sure, self.listed, self.weak = (_rx(*[x for p in mine for x in p[k]]) for k in ("sure", "listed", "weak"))
        self.blockers = [(b["why"], _rx(*b.get("hard", [])), _rx(*b.get("soft", [])), _rx(*b.get("team", [])), bool(b.get("quiet")))
                         for b in d["blockers"] if not set(b["packs"]) & set(s["roles"])]
        self.include, self.exclude = self._plain(s["include_titles"]), self._plain(s["exclude_titles"])
        self.no_company = {re.sub(r"[^a-z0-9]+", "", str(c).lower()) for c in s["exclude_companies"]}
        self.levels = set(s["levels"])
        self.places = places_mod.get(s["extra_places"])
        self.countries = set(cfg.countries)
        self.degree = s["degree"]
        self.check_domain = bool(set(s["roles"]) & SOFTWARE_PACKS) and "hardware" not in s["roles"]
        self.near = self._plain(s["places"])

    @staticmethod
    def _plain(items):
        """Plain words from the settings, matched as whole words in any case."""
        items = [re.escape(str(i).strip()) for i in items if str(i).strip()]
        return re.compile(r"(?<!\w)(?:" + "|".join(items) + r")(?!\w)", re.I) if items else None

    # ------------------------------------------------------------ title
    def title(self, title: str, team: str = "", company: str = "") -> Decision:
        """Everything the title and team can decide, with no text and no network."""
        d, t, team = Decision(), clean_text(title), (team or "").strip()
        if company and re.sub(r"[^a-z0-9]+", "", company.lower()) in self.no_company:
            d.drop("company", f"{company} is on your search.exclude_companies list")
            return d
        if self.exclude and self.exclude.search(t):
            d.drop("role", f"Title: {t} (your exclude_titles: \"{self.exclude.search(t).group(0)}\")")
            return d
        if not (self.include and self.include.search(t)):
            self._role(t, team, d)
            if d.outcome in (MISMATCH, DROP):
                return d
        self._level(t, d)
        if d.outcome != DROP and US_PERSON_TITLE.search(norm_match(t)):
            self._citizen(norm_match(t), f"Title: {t}", "drop", d)
        if d.outcome != DROP and PHD_TITLE.search(t) and DEGREES[self.degree] < 3:
            if POSTDOC.search(t):
                d.drop("degree", f"Title: {t}")
            else:
                d.flag("degree", "the title names a PhD", t)
        return d

    def _role(self, t, team, d):
        sure = self.sure and self.sure.search(t)
        listed = self.listed and self.listed.search(t)
        weak = self.weak and self.weak.search(t)
        on_team = bool(team and self.sure and self.sure.search(team) and JOB_NOUN.search(t))
        if not (sure or listed or weak or on_team):
            d.outcome = MISMATCH
            return
        flagged = None
        for why, hard, soft, tm, quiet in self.blockers:
            h = hard and hard.search(t)
            if h:
                return d.drop("role", f"Title: {t} ({why}: \"{h.group(0)}\")")
            s = soft and soft.search(t)
            if s and not sure:
                return d.drop("role", f"Title: {t} ({why}: \"{s.group(0)}\")")
            if tm and team and tm.search(team) and (s or not listed):
                return d.drop("role", f"Title: {t} ({why}: the team is \"{team}\")")
            if s and not quiet and not flagged:
                flagged = f"{why} wording \"{s.group(0)}\" in the title"
        if flagged:
            d.flag("role", flagged, t)
        elif not listed:
            d.flag("role", "the title only hints at your roles", t)

    def _level(self, t, d):
        mine = self.levels
        t2 = LEVEL_FREE.sub(" ", t)
        intern, grad, junior, mid = INTERN.search(t2), NEW_GRAD.search(t2), JUNIOR.search(t2), MID.search(t2)
        senior, num = SENIOR.search(t2), NUMBERED_SENIOR.search(t2)
        staff, manager = STAFF.search(t2), MANAGER.search(t2)
        if intern:
            if "intern" not in mine:
                d.drop("level", f"Title: {t} (matched \"{intern.group(0).strip()}\")")
            return
        if mine == {"intern"}:
            return d.drop("level", f"Title: {t} (not an internship)")
        if (grad or junior) and not (senior or staff or manager):
            d.entry = f"title says \"{(grad or junior).group(0).strip()}\""
        top = [x for x, m in (("staff", staff), ("manager", manager)) if m]
        if top:
            hit = (staff or manager).group(0).strip()
            if set(top) & mine:
                return
            if grad or mid:       # "Entry level & Lead Engineer": one posting for several levels
                return d.flag("level", f"\"{hit}\" next to an entry or mid level word", t)
            return d.drop("level", f"Title: {t} (matched \"{hit}\")")
        if senior or num:
            if "senior" in mine:
                return
            if self.s["senior_titles"] == "drop" and not (grad or mid):
                return d.drop("level", f"Title: {t} (matched \"{(senior or num).group(0).strip()}\")")
            d.senior = True
            return
        if mid and "mid" not in mine and "senior" not in mine:
            d.flag("level", f"level \"{mid.group(0).strip()}\"", t)
        if d.entry and not mine & {"entry", "mid"}:
            return d.drop("level", f"Title: {t} ({d.entry})")
        if not mine & {"entry", "mid", "senior"} and not mine & set(top):
            d.drop("level", f"Title: {t} (names no {' or '.join(sorted(mine))} level)")

    # ------------------------------------------------------------ location
    def location(self, locations, d, remote="", jd=""):
        locs = [str(l).strip() for l in locations or [] if l and str(l).strip()]
        found = [self.places.countries(l) for l in locs]
        is_remote = bool(REMOTE.search(" ".join(locs) + " " + (remote or "")))
        hit = next((c for f in found for c in self.cfg.countries if c in f), "")
        if hit:
            d.country = hit
        elif any(found) and all(f or places_mod.VAGUE.match(norm_match(l)) for f, l in zip(found, locs)):
            return d.drop("location", "Locations: " + "; ".join(locs))       # "Berlin; Hybrid" is still Berlin
        elif self.countries == {"US"} and jd and re.search(r"(remote|work from|based) (in|within|anywhere in) (the )?us\b|us[- ]based|within the us\b|"
                                                           r"(located|reside|live) in the us\b", norm_match(jd[:4000])):
            d.country = "US"
        else:
            d.flag("location", "location unclear", "; ".join(locs) or "no location listed")
        want = self.s["remote"]
        if want == "only" and not is_remote:
            if jd and re.search(r"\b(fully|100%|completely|is a) remote\b|remote[- ](first|position|role|job)", jd, re.I):
                d.flag("location", "the text says remote, the location does not", "; ".join(locs))
            elif jd or locs:
                return d.drop("location", "Not remote: " + ("; ".join(locs) or "no remote wording"))
        if want == "no" and is_remote and all(REMOTE.search(l) for l in locs or ["remote"]):
            return d.drop("location", "Remote only: " + "; ".join(locs))
        if self.near and hit and not (is_remote and want != "no") and not any(self.near.search(l) for l in locs):
            return d.drop("location", "Not in your search.places: " + "; ".join(locs))

    # ------------------------------------------------------------ the text
    def domain(self, jd, d, title):
        hw, sw = jd_domain(jd)
        names = ", ".join(hw[:6])
        if len(hw) >= 4 and sw <= len(hw) + 1 or len(hw) >= 3 and sw <= 2:
            d.drop("role", f"The text is chip, RF or firmware work (names {names}; {sw} software topics)")
        elif len(hw) >= 2 and sw <= 2 and not (self.sure and self.sure.search(title)):
            d.drop("role", f"The text is hardware work (names {names}; {sw} software topics)")
        elif len(hw) >= 3:
            d.flag("role", f"the text mentions hardware work ({names}): check it is software")

    def years(self, secs, d):
        flag, drop = self.cfg.flag_years, self.cfg.drop_years
        worst = None    # (years, sentence, confident)
        for sec, sent in _merge_alternatives(secs):
            if sec == "preferred":
                continue
            y = years_in(sent, skip_preferred=True, loose=(sec == "required"), degree=self.degree)
            if y is None:
                continue
            sure = sec == "required" or bool(REQ_CUE.search(sent)) or _bullet(sent)
            if worst is None or (sure, y) > (worst[2], worst[0]):     # a requirement beats a stray number elsewhere
                worst = (y, clip(sent), sure)
        if d.senior:        # a senior title stays only when the text asks for years you have
            if not worst:
                d.flag("level", "senior title and the text states no years: check the level")
            elif worst[0] >= flag and worst[2]:
                d.drop("years", f"Senior title and {worst[0]}+ years: {worst[1]}")
            elif worst[0] >= flag:
                d.flag("years", f"senior title and {worst[0]}+ years outside a requirements list", worst[1])
            else:
                d.flag("level", f"senior title, but the text asks for {worst[0]} years", worst[1])
            return
        if not worst:
            return
        y, sent, sure = worst
        if y >= drop:
            if d.entry:     # an entry-level title beside a high number is a copied text more often than not
                d.flag("years", f"entry-level title, but the text asks {y}+ years", sent)
            elif sure:
                d.drop("years", sent)
            else:
                d.flag("years", f"{y}+ years outside a requirements list", sent)
        elif y >= flag:
            d.flag("years", f"minimum {y} years", sent)

    def _citizen(self, n, sent, verdict, d):
        """One citizenship or clearance sentence, judged for your own status."""
        auth = self.cfg.authorization("US")
        clear = re.search(r"clearance|ts/sci|secret|polygraph|public trust", n)
        if auth == "citizen":
            if clear and verdict == "drop":
                d.flag("citizenship", "needs a security clearance", sent[:400])
            return
        if auth == "permanent_resident" and not clear and PR_OK.search(n):
            return
        if verdict == "drop":
            d.drop("citizenship", sent[:400])
        else:
            d.flag("citizenship", "U.S. person, export control or clearance wording", sent[:400])

    def citizenship(self, secs, d):
        review = None
        for sec, sent in secs:
            verdict, _ = citizenship_class(sent, sec)
            if verdict == "drop" and sec != "preferred":
                self._citizen(norm_match(sent), sent, "drop", d)
                if d.outcome == DROP:
                    return
            elif verdict and review is None:
                review = sent
        if review:
            self._citizen(norm_match(review), review, "flag", d)

    def sponsorship(self, secs, d, company=""):
        """A clear refusal drops the job. "Authorized to work without sponsorship" with nothing about the future only flags it.
        A company that sponsors in general and refuses for this role still drops."""
        no = soft = unclear = None
        yes = False
        for _, sent in secs:
            cls, why = sponsorship_class(sent, company)
            if cls == "no":
                no = no or sent
                if THIS_ROLE.search(sent):
                    return d.drop("sponsorship", sent[:400])
            elif cls == "yes":
                yes = True
            elif cls == "soft":
                soft = soft or (sent, why)
            elif cls == "unclear":
                unclear = unclear or (sent, why)
        if no and not yes:
            d.drop("sponsorship", no[:400])
        elif no:
            d.flag("sponsorship", "says both that it sponsors and that it does not", no[:400])
        elif soft and not yes:
            d.flag("sponsorship", soft[1], soft[0][:400])
        elif unclear and not yes:
            d.flag("sponsorship", "mentions sponsorship without saying yes or no", unclear[0][:400])

    def degree_rule(self, secs, d):
        have = DEGREES[self.degree]
        for sec, sent in secs:
            n = sent.lower()
            if PREF_CUE.search(n) or sec == "preferred":
                continue
            lower = re.search(r"\b(bachelor|master|b\.?s\.?|m\.?s\.?|bs/ms|undergrad|or equivalent)\b", n)
            if have < 3 and not lower and (PHD_REQ.search(n) or sec == "required" and re.search(r"\bph\.?d\b|doctora", n)):
                return d.flag("degree", "PhD required", sent)
            if have < 2 and MASTER_REQ.search(n) and not re.search(r"bachelor|\bb\.?s\b|undergrad|or equivalent", n):
                return d.flag("degree", "Master's required", sent)

    # ------------------------------------------------------------ everything
    def evaluate(self, job: dict, jd: str = "") -> Decision:
        """The full decision for one job (keys: title, locations, team, company, remote, feed_sponsorship)."""
        title = job.get("title", "")
        d = self.title(title, job.get("team", ""), job.get("company", ""))
        if d.outcome in (MISMATCH, DROP):
            return d
        self.location(job.get("locations"), d, job.get("remote", ""), jd)
        needs = self.cfg.authorization(d.country or None) == "needs_sponsorship"
        if jd:
            secs = sections(jd)
            if self.check_domain:
                self.domain(jd, d, title)
            self.years(secs, d)
            if d.country == "US" or (not d.country and "US" in self.countries):
                self.citizenship(secs, d)
            if needs:
                self.sponsorship(secs, d, job.get("company", ""))
            self.degree_rule(secs, d)
            if not d.entry and not d.senior:
                m = JD_ENTRY.search(jd[:2500])
                if m and not JD_ENTRY_NOT.search(jd[max(0, m.start() - 40): m.end() + 40]):
                    d.entry = f"text says \"{m.group(0).strip()}\""
        else:
            d.flag("text", "the job description could not be read: years, sponsorship and degree not checked")
        fs = (job.get("feed_sponsorship") or "").strip().lower()
        if needs and fs == "does not offer sponsorship":
            d.drop("sponsorship", "SimplifyJobs says: Does Not Offer Sponsorship")
        elif fs == "u.s. citizenship is required" and "US" in self.countries:
            self._citizen("us citizen", "SimplifyJobs says: U.S. Citizenship is Required", "drop", d)
        if d.outcome == KEEP and d.flags:
            d.outcome = REVIEW
        return d
