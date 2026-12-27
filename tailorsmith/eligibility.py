"""Sentence-level eligibility checks: sponsorship, U.S. citizenship / U.S. person / clearance, and required years.

Employers write the same few ideas in dozens of ways: "We do not offer any type of employment-based immigration sponsorship",
"Visa sponsorship is not available for this position now or any time in the future", "H-1B and STEM OPT candidates cannot be
supported", "applicant must be a (i) U.S. citizen or national, (ii) U.S. lawful permanent resident ...", "Five or more years as a
software engineer". A list of exact phrases misses most of them.

So the checks here read a sentence for what it is made of: a subject (a sponsorship word, a citizenship or clearance word), a cue
that makes it a requirement or a refusal, and cues that soften it ("may", "preferred", "a plus"). Every function is pure (text in,
verdict out), free (no network, no model) and covered by the labelled sentences in tests/test_eligibility.py.

A drop needs a clear verdict. Anything softer stays, with a flag that says what to check.
"""
from __future__ import annotations

import re

from .util import norm_match


def _rx(*parts):
    return re.compile("|".join(parts), re.I)


# ======================================================================== sponsorship
# the words that make a sentence about immigration sponsorship (not "executive sponsor", "sponsored ads", "event sponsorship")
SPON_WORD = _rx(r"sponsor", r"\bimmigration\b", r"\bh-?1-?b\b", r"\bopt\b(?![- ](in|out|for|to|into|a)\b)", r"\bcpt\b", r"\bstem opt\b", r"\bwork (visas?|permits?)\b",
                r"\b(employment|temporary|student|entry|us|work)[- ](based )?visas?\b", r"\bvisas?\b(?= (sponsorship|status|support|assistance|transfer|categor|holder|requirement|restriction))",
                r"\bcurrent or future (employment|work|visa)", r"\bwork authori[sz]ation (sponsorship|support)", r"\bemployment[- ]based\b",
                r"\bgreen card (sponsorship|support)")
# a sentence that uses the word in another sense is left alone
SPON_NOT = _rx(r"sponsored (products|brands|ads|content|search|listings|links|posts|benefit|research|affinity|retirement|savings|events?|experiences?)",
               r"(company|employer|government|state|university)[- ]sponsored (life|insurance|benefit|retirement|plan|health|group|affinity|events?|activities|clubs?)",
               r"\b(executive|client|project|program|business|product|engineering|research) sponsors?\b", r"\bsponsors? (side|the )?(conferences?|events?|hackathons?|booths?)\b",
               r"booths|sponsorships?,? side events", r"private-market sponsors", r"conference and training sponsorship",
               r"sponsorship for an export licen[cs]e", r"export licen[cs]e.{0,30}sponsor", r"ads and sponsorships", r"\bsponsorship experiences\b",
               r"(sponsor|sponsorship)s? (and|or) (partner|affiliate|advertis)", r"foreign government sponsored", r"state-sponsored", r"\bsponsors? (of|for) the (fund|plan)",
               r"\b(tuition|training|conference|travel|learning|education|certification)\b.{0,30}sponsorship", r"sponsorship.{0,30}\b(tuition|training|conference|certification)\b")
# refusals, before the sponsorship word
NEG_BEFORE = _rx(r"\bnot\b", r"n't\b", r"\bno\b", r"\bnever\b", r"\bunable\b", r"\bcannot\b", r"\bcan ?not\b", r"\bunwilling\b", r"\bwon't\b",
                 r"\bneither\b", r"\bnor\b", r"\bdecline", r"\brefuse", r"\bwithout\b", r"\bineligible\b", r"\bunavailable\b")
# refusals, after it ("sponsorship is not available", "H-1B candidates cannot be supported", "visa categories ... cannot be accommodated")
NEG_AFTER = _rx(r"^\W*(?:[\w'’-]+\W+){0,12}?(?:(?:is|are|was|will|would|can|may|does|do|did)\s+)?(?:not|never)\b",
                r"^\W*(?:[\w'’-]+\W+){0,12}?(?:cannot|can ?not|can't|won't|unable|unavailable|ineligible|unsupported|unwilling)\b",
                r"^\W*(?:[\w'’-]+\W+){0,12}?(?:isn't|aren't|won't|doesn't|don't|wasn't)\b",
                r"^\W*(?:[\w'’-]+\W+){0,12}?(?:is|are|will be|would be|be)\s+(?:un|in)(?:available|eligible|supported|supportable)")
_POS_PARTS = (r"\b(we|will|can|able to|happy to|does|do|is able to|are able to|glad to|open to|may|might|would|often|also|do sponsor|will also)\s+(?:also\s+)?(?:offer |provide |consider |support |pursue )?(?:visa |immigration |h-?1b |work )?(?:sponsor|sponsoring|sponsorship)",
               r"(visa |immigration |h-?1b |work )?sponsorship (is |will be |can be |may be )?(available|offered|provided|possible|supported|considered)",
               r"(offer|offers|provide|provides|support|supports|assist|assists|consider|considers|considering)\W+(?:with\W+)?(?:\w+\W+){0,3}(visa|immigration|h-?1b)\W+(?:sponsorship|support|transfers?|assistance)",
               r"\bwe sponsor\b", r"\bwill sponsor\b", r"\bsponsors? (visas?|h-?1b|work)\b", r"we do sponsor", r"open to sponsoring", r"(support|take over|assume) (h-?1b )?(visa )?transfers?",
               r"every reasonable effort to get you a visa", r"will consider sponsoring", r"can sponsor", r"eligible for (immigration )?sponsorship: yes", r"\bis eligible for (visa |immigration )?sponsorship\b(?! not)",
               r"will offer immigration sponsorship", r"\bwe do offer\b", r"will consider\b.{0,60}\brequire\w*\b.{0,50}sponsorship",
               r"eligible for (immigration )?sponsorship\??:?\s*yes")
EEO = _rx(r"without regard to", r"regardless of", r"on the basis of", r"discriminat", r"equal (employment )?opportunity", r"protected (status|class)", r"consideration for employment")
POS_LIST = [re.compile(x, re.I) for x in _POS_PARTS]
_NEGW = re.compile(r"\b(not|no|never|unable|cannot|can't|won't|neither|nor|without)\b|n't\b", re.I)


def _positive(n: str) -> bool:
    """A sentence that says the company sponsors: the pattern matches and no refusal word sits in front of it in its own clause."""
    for m in (m for rx in POS_LIST for m in rx.finditer(n)):
        clause = re.split(r"[;:]|\bbut\b|\bhowever\b|\balthough\b|\.\s", n[max(0, m.start() - 150): m.start()])[-1]
        if not _NEGW.search(clause + " " + n[m.start(): m.start() + 12]) and not re.search(r"\b(not|n't|no|never|unable|cannot)\b", n[m.start(): m.end()]):
            return True
    return False


# "authorized to work in the U.S. without sponsorship": a hard refusal when it says "now or in the future", otherwise only a flag
# (a student on OPT is authorized at first and can honestly say yes until an H-1B is needed)
AUTH_WITHOUT = _rx(r"\bwithout (?:the |a |any )?(?:(?:need|requirement|requiring|requirement) (?:for|of)?\s*)?(?:[\w'’-]+\s+){0,7}?sponsorship",
                   r"(do|does|will|would|should) not (now or in the future |currently or in the future )?(require|need) (employer |company |visa |immigration |employment )*(sponsorship|visa)",
                   r"(not|never) (require|need)s? (employer |company |visa |immigration |employment )*sponsorship")
FUTURE = _rx(r"(now|currently|presently|at (this|the) time|today|at the time of (hire|application))[,;]? (or|and|nor|as well as) (at any (point|time) )?(in )?(the )?(future|later|thereafter)",
             r"(now|currently|today)[,;]? (and|or|nor) (in )?(the )?(future|later)", r"(current|present|existing)[,;]? (or|and|nor) (future|prospective|ongoing)",
             r"at any (point|time) in the future", r"\bany time in the future", r"in the future", r"\bnow or later", r"either at the time of hire or",
             r"or (at any point )?thereafter", r"going forward", r"for the foreseeable future", r"\bnow as well as in the future", r"future (employment )?sponsorship")
# only the STEM OPT extension (second and third year) is refused: initial OPT still works, so it is a flag, not a drop
STEM_ONLY = _rx(r"stem opt (extension|training|plan)", r"i-?983", r"training plan", r"e-?verify")
# an application-form question, not a rule ("Will you now or in the future require sponsorship?")
QUESTION = re.compile(r"\?\s*$|\bplease (select|indicate|choose)\b|\banswer\b|\byes\b.*\bno\b", re.I)


def sponsorship_class(sentence: str, company: str = "") -> tuple[str, str]:
    """('no' | 'soft' | 'yes' | 'unclear' | '', why).

    no      a clear refusal: no sponsorship, no support for H-1B or OPT, "must be authorized to work without sponsorship now or in the
            future". Drops the job (rule 7).
    soft    "authorized to work without sponsorship" with no word about the future, or a refusal that covers only the STEM OPT
            extension. Flag only: a student on OPT can honestly say yes at first.
    yes     the company says it sponsors.
    unclear the sentence talks about sponsorship in a way the checks do not read. Flag only.
    """
    n = norm_match(sentence)
    if "sponsor" not in n and not SPON_WORD.search(n):
        return "", ""
    # a company called Visa: its own name is not a visa
    if company and re.fullmatch(r"visa( inc\.?)?", company.strip(), re.I):
        n = re.sub(r"\bvisa\b(?! (sponsorship|status|support|assistance|transfer))", " ", n)
        if not SPON_WORD.search(n):
            return "", ""
    # equal-opportunity wording lists "immigration status" among things the company does not discriminate on: not a refusal
    if EEO.search(n) and not re.search(r"\bsponsor", n):
        return "", ""
    if re.search(r"(successfully|previously|have|has|had|already)\s+sponsored\b", n) and not re.search(r"\b(not|n't|no longer)\b.{0,30}\bsponsor", n):
        return "yes", "says it has sponsored candidates"
    if re.search(r"(company|employer|corporate)[- ]sponsored\b|sponsored-products|amazon\.jobs|https?://", n) and not re.search(r"\b(visa|immigration|h-?1b|opt|cpt|work authori[sz]ation|employment[- ]based|work permit)\b", n):
        return "", ""
    if SPON_NOT.search(n) and not re.search(r"\b(visa|immigration|h-?1b|opt|cpt|work authori[sz]ation|employment[- ]based|work permit)\b", n):
        return "", ""
    if not SPON_WORD.search(n):
        return "", ""
    if QUESTION.search(sentence.strip()) and len(sentence) < 400 and not re.search(r"\b(we|will|must|cannot|unable)\b", n):
        return "unclear", "an application question about sponsorship"
    pos = _positive(n)
    # a refusal: a refusal word in front of a sponsorship word, or right after it
    neg_hit = None
    for m in SPON_WORD.finditer(n):
        before = n[max(0, m.start() - 170): m.start()]
        # the clause nearest the word decides: "...but we will not sponsor" and "we sponsor, however ..." are judged by the part next to it
        clause = re.split(r"[;:]|\bbut\b|\bhowever\b|\balthough\b|\bwhile\b|\bthough\b|\.\s", before)[-1]
        after = n[m.end(): m.end() + 140]
        a_clause = re.split(r"[;:]|\bbut\b|\bhowever\b|\balthough\b|\bwhile\b|\.\s", after)[0]
        # "do not require", "will not need": the candidate's own need, handled below as a request for no sponsorship
        if re.search(r"(?:not|n't)\s+(?:currently\s+|now\s+)?(?:require|need|want|seek|request)\w*\s+(?:\w+\s+){0,3}$", clause + " "):
            continue
        if re.search(r"\bwithout\b[^,;.]{0,70}$", clause) and not re.search(r"\b(not|no|never|unable|cannot)\b[^,;.]{0,40}\bwithout\b", clause):
            continue   # "authorized to work without sponsorship" is judged as a whole below
        if NEG_BEFORE.search(clause[-160:]):
            neg_hit = m.group(0)
            break
        if NEG_AFTER.search(a_clause):
            neg_hit = m.group(0)
            break
    if neg_hit and not pos and re.search(r"(?:\bnot|n't)\b.{0,40}\b(every|all|each)\b.{0,12}\b(roles?|candidates?|positions?|applicants?|jobs?)\b", n):
        return "unclear", "does not sponsor for every role"
    if neg_hit and not pos:
        if STEM_ONLY.search(n) and not re.search(r"\b(h-?1b|visa|immigration|sponsor|work authori[sz]ation|opt\b(?! training)|cpt)\b", STEM_ONLY.sub(" ", n)):
            return "soft", "refuses only the STEM OPT extension"
        return "no", "refuses sponsorship"
    if neg_hit and pos:
        # "We sponsor H-1B but will not sponsor OPT": the refusal that covers students wins; a general "may not be able" softens
        if re.search(r"(not|n't|unable|cannot)\W+(?:\w+\W+){0,4}(?:sponsor\w*|support|offer|provide|assist)\W+(?:\w+\W+){0,6}?(opt|cpt|f-?1|students?|h-?1b cap|cap[- ]subject|new h-?1b|initial h-?1b)", n):
            return "no", "refuses sponsorship for OPT or F-1"
        return "unclear", "says both that it sponsors and that it does not"
    # "authorized to work without sponsorship" and its cousins
    m = AUTH_WITHOUT.search(n)
    if m and not pos:
        if FUTURE.search(n):
            return "no", "needs no sponsorship now or in the future"
        return "soft", "asks for authorization without sponsorship (fine on OPT; an H-1B later is the question)"
    if pos:
        return "yes", "says it sponsors"
    if "sponsor" in n:
        return "unclear", "mentions sponsorship but matches no pattern"
    return "", ""


# ======================================================================== U.S. citizenship, U.S. person, clearance
# who the sentence asks for: a citizen, a permanent resident, a "U.S. person"
CIT_SUBJ = _rx(r"\bus citizen", r"\bus citizenship\b", r"\bunited states citizen", r"citizens? of the (us|united states)", r"\bus nationals?\b",
               r"\bus persons?\b", r"\bus lawful,? permanent resident", r"\bus permanent resident", r"\blawful,? permanent resident", r"\bpermanent residen(t|cy)\b",
               r"\bgreen card\b", r"\b(refugee|asylee)\b", r"\bnaturali[sz]ed\b", r"\bus citizen or national\b", r"\bprotected individuals?\b",
               r"\bpermanent work authori[sz]ation\b", r"\bcitizens? (and|or) (lawful|permanent|green)")
CLEAR_SUBJ = _rx(r"\bclearance\b", r"\bts/sci\b", r"\btop[- ]secret\b", r"\bsecret[- ]level\b", r"\bsecret security\b", r"\bdod secret\b", r"\bdow secret\b",
                 r"\bsci\b", r"\bpolygraph\b", r"\bpublic trust\b", r"\bsap (program|access|area)\b", r"\bnational security vetting\b")
# the clearance is the government's (not customs, patents, "clearance sale", "code clearance")
CLEAR_GOV = _rx(r"security|secret|ts/sci|\bsci\b|top secret|dod|dow\b|doe\b|government|federal|interim|polygraph|classified|public trust|\bsap\b|national|poly\b|vetting")
CLEAR_NOT = _rx(r"customs clearance", r"clearance (sale|rack|item)", r"freedom-to-operate", r"patentab", r"non-infringement", r"legal clearance", r"credit clearance",
                r"clearance (of|for) (funds|payments?|checks?|invoices?)", r"\b(code|release|legal|brand|rights?|content|music|trademark) clearance", r"clearing and settlement", r"\bclearing\b", r"polygraph protection")
# a sentence is a requirement when it says so
REQ_CUE = _rx(r"\bmust\b", r"\brequired?\b", r"\brequires?\b", r"\brequirements?\b", r"\bmandatory\b", r"\bmandates?\b", r"\bonly\b", r"\bsolely\b",
              r"\bexclusively\b", r"\brestricted\b", r"\blimited to\b", r"\bcontingent (up)?on\b", r"\bneed(s|ed)? to\b", r"\bprerequisite\b", r"\bpre-requisite\b",
              r"\beligibility\b", r"\bnecessary\b", r"\bto be considered\b", r"\bshall\b", r"\bwill need\b", r"\bhave to\b", r"\bmaintain\b", r"\bproof of\b",
              r"\bverif(y|ication|ied)\b", r"\bin order to comply\b", r"\bto conform\b", r"\bapplicants? must\b", r"\bcandidates? must\b", r"\bselected\b")
HAS_CUE = _rx(r"\b(able|ability|eligible|eligibility|willing(ness)?|capable) to (obtain|get|acquire|receive|hold|have|maintain|be granted|undergo|pass|qualify)\b",
              r"\bobtain and (hold|maintain)\b", r"\b(currently|already) (possess|hold|have)\w*\b", r"\b(active|current|valid|existing)\b.{0,40}\b(clearance|ts/sci|secret|top secret)\b",
              r"\b(possess|hold|holds|have|has|maintain|obtain)\b.{0,30}\b(clearance|ts/sci|secret|top secret)\b", r"\bin-scope\b", r"\bclearance\b.{0,15}\b(is|are)? ?required\b")
# softeners: not a requirement
SOFT_CUE = _rx(r"\bmay\b", r"\bmight\b", r"\bcould\b", r"\bcertain (positions|roles|jobs)\b", r"\bsome (positions|roles|jobs)\b", r"\bdepending\b", r"\bprefer(red|ence|ably)?\b",
               r"\ba plus\b", r"\bplus\b(?! of)", r"\bbonus\b", r"\bdesired\b", r"\bdesirable\b", r"\bbeneficial\b", r"\bhelpful\b", r"\badvantageous\b", r"\bappreciated\b", r"\bvaluable\b", r"\bnice[- ]to[- ]have\b", r"\bwelcome\b", r"\bencouraged\b", r"\bideally\b",
               r"\bwhere (required|permitted|applicable|appropriate)\b", r"\bif (required|applicable|needed|necessary)\b", r"\bnot (be )?required\b", r"\bnot (a )?requirement\b",
               r"\bdoes not require\b", r"\bdo not require\b", r"\bno (security )?clearance\b", r"\bdoes not need\b", r"\bis not necessary\b", r"\bfor some\b",
               r"\bsome of our\b", r"\bin some cases\b", r"\bcertain customers\b", r"\bat the discretion\b", r"\bopportunity\b", r"\bwill receive a\b", r"\bdifferential\b",
               r"\bcan work on sensitive\b", r"\bnot necessary\b", r"\bnot mandatory\b", r"\bwill be asked\b", r"\bmay result in\b", r"\bexperience (with|in|of|supporting)\b",
               r"\bknowledge of\b", r"\bfamiliar", r"\bsupport(ing|s)? (the )?(security|compliance)", r"\bsecurity professionals?\b", r"\bprograms? (for|that)\b")
# a person describing what an export rule is, not asking for it
DEFINITION = _rx(r"\bas defined by\b", r"\bis defined as\b", r"\bgenerally,? a\b", r"\bare considered (to be )?a\b", r"\bmeans?\b.{0,30}\bu\.?s\.? person", r"\blearn more\b", r"\bsee (here|below)\b",
                 r"\bthe term\b", r"\bfor purposes of\b")
BENIGN = _rx(r"fair (employment|chance)", r"equal opportunity", r"without regard to", r"discriminat", r"does not (charge|require a fee)", r"citizenship (status|or immigration status)(?! (is )?required)",
             r"\bveterans?\b", r"employee privacy", r"personal (data|information)", r"\bcitizen services\b", r"\bcitizen engagement\b", r"\bcitizen developer", r"immigration status")
# the definite blockers
CIT_REQ = _rx(
    r"\b(must|need to|needs to|required to|have to|will need to|shall|should)\b.{0,50}\b(be|hold|possess|have|become|remain)\b.{0,25}\b(an? |the |either )?(current |valid |active )?(us )?(citizens?|nationals?|us persons?|us citizen or national)\b",
    r"\bus citizens?\b.{0,40}\b(only|required|mandatory|needed|necessary)\b", r"\b(only|solely|exclusively|restricted to|limited to|open to|available to|eligible for)\b.{0,25}\b(us )?(citizens?|persons?|nationals?|permanent residents?)\b",
    r"\b(us )?citizenship\b.{0,30}\b(is |are |will be )?(required|mandatory|needed|necessary|a requirement|a prerequisite|verified|verification)\b",
    r"\b(requires?|requiring|require|requirements? (is|are|include)s?|includes?|mandates?|contingent upon|prerequisite (for|to|of))\b.{0,70}\b(us )?(citizen(ship)?|us person|us national|permanent resident)\b",
    r"\bto (comply|conform|meet)\b.{0,90}\b(must|need|only)\b.{0,60}\b(us )?(citizen|person|national|permanent resident)\b",
    r"\bapplicants?\b.{0,20}\bmust be\b.{0,40}\(i\)", r"\b(must|need to) be (either )?(an? )?us citizen",
    r"\bproof of us citizenship\b", r"\bverification of us citizen", r"\bcitizenship[- ]based (legal )?restrictions\b(?!.{0,40}\bwhere\b)",
    r"\bmandates that all\b.{0,80}\bbe (united states|us) citizens\b", r"\bbe (a )?us persons?\b(?! (as )?defined)", r"\bus citizens? (or|and) (lawful )?(permanent|us permanent|green)",
    r"\bus citizens?,? (us )?(lawful,? )?(permanent|green)")
CLEAR_REQ = _rx(r"\b(must|need to|required to|have to|will need to|shall)\b.{0,70}\b(have|hold|possess|maintain|obtain|get|acquire|be eligible|be able|be granted|be cleared)\b",
                r"\b(able|ability|eligible|eligibility|willing(ness)?|capable) (to|for)\b.{0,40}\b(obtain|get|acquire|receive|hold|have|maintain|be granted|undergo|pass)\b",
                r"\bobtain and (hold|maintain)\b", r"\b(requires?|required|requirement|mandatory)\b.{0,40}\b(clearance|ts/sci|secret|top secret)\b", r"\b(clearance|ts/sci)\b.{0,30}\b(is |are )?(required|mandatory|needed|a requirement)\b",
                r"\b(currently|already)\b.{0,15}\b(possess|hold|have)\w*", r"\b(active|current|valid)\b.{0,25}\b(clearance|ts/sci|top secret|secret)\b", r"\bin-scope\b.{0,40}\bclearance\b",
                r"^(?:\W*)(active |current )?(ts ?/ ?sci|top secret|secret)( clearance)?(\W|$)", r"\bability to have a secret\b", r"\bsecret clearance or ability\b", r"\bclearance:?\s*(secret|top secret|ts)\b",
                r"\bto be considered for this position\b", r"\bprior to start\b", r"\bat the time of application\b")


CLAUSE_SPLIT = re.compile(r",\s*(?=(?:the )?(?:candidates?|applicants?|you|they)\s+(?:must|need|will need|should)\b)|;|\bbut\b(?!\s+(?:not|is not|are not|isn't|aren't|never)\b)|\bhowever\b|\btherefore\b|\bthough\b|\bwhereas\b|\band thus\b|\bso that\b", re.I)
EXPORT_SUBJ = re.compile(r"\bitar\b|export[- ](control|licen|admin|compliance|regul)|\bear\b(?=[ ,.)])|deemed export|controlled (technology|information|item)")
CIT_DIRECT = re.compile(r"\b(must|need to|needs to|required to|have to|shall)\b.{0,50}\b(be|hold|possess|have|become)\b.{0,25}\b(an? |the |either )?(us )?(citizens?|nationals?)\b|"
                        r"\bus persons? (is |are )?(required|mandatory|only)\b|\bcitizenship\b.{0,25}\brequirements?\b|\bus citizens?( or national)?\b.{0,25}\b(required|only)\b")
CLEAR_NONE = re.compile(r"required\W*(for start|to start|prior to start)?\W*(:|-)?\W*(none|no|n/a)\b|\bno (security )?clearance\b(?! (is )?(needed|required)?.{0,60}\bmust\b)|polygraph protection", re.I)


FOREIGN_GOV = re.compile(r"\b(australia\w*|aus|canad\w*|uk|british|nato|nv[12]|baseline|defence|new zealand|german\w*|singapore\w*)\b", re.I)
TIER = re.compile(r"\b(secret|ts|top secret|sci|poly\w*|active|dod|dow|doe|public trust|interim|cleared|level|eligible|obtain|hold|possess)\b", re.I)


def _clause(c: str, cit: bool, clear: bool, whole: str, section: str, short: bool) -> str:
    """'drop', 'flag' or '' for one clause (a sentence is split at ';', 'but', 'however', 'therefore')."""
    soft = bool(SOFT_CUE.search(c))
    direct = bool(CIT_DIRECT.search(c))
    if cit and (direct or CIT_REQ.search(c)) and (direct or not DEFINITION.search(whole)):
        if not soft:
            return "drop"
        if re.search(r"\b(must|required|requires|only)\b", c) and not re.search(r"\b(may|might|could|certain|some|depending|if|where|prefer\w*|plus|bonus)\b", c):
            return "drop"
    if clear and not soft:
        if CLEAR_REQ.search(c) or re.search(r"\bfully cleared\b", c) or re.search(r"\bcleared\b", c) and re.search(r"\b(must|required|need)\b", c):
            return "drop"
        if section == "required" and short and TIER.search(c):
            return "drop"    # a bare "TS/SCI with polygraph" or "Public Trust clearance" under a requirements heading
    if cit and not soft and section == "required" and short and not DEFINITION.search(whole):
        return "drop"        # "U.S. citizenship" as a bullet under a requirements heading
    return ""


def citizenship_class(sentence: str, section: str = "other") -> tuple[str, str]:
    """('drop' | 'flag' | '', why) for one sentence about U.S. citizenship, a "U.S. person", export control or a clearance.

    drop  the job needs a citizen, a permanent resident or a U.S. person, or an active (or obtainable) U.S. clearance.
    flag  the sentence may or might require it, mentions export control or a U.S. person without saying who is eligible, or says a
          clearance is preferred. The job stays; the flag says what to check.

    A sentence is read clause by clause: "No clearance is required to start, but must be able to obtain a Secret clearance" drops
    on its second half; "Active clearance preferred; must be eligible to obtain one" drops; "TS/SCI preferred but not required" does not.
    """
    n = norm_match(sentence)
    if BENIGN.search(n) and not re.search(r"\b(must|required|requires)\b.{0,40}\bus (citizen|person)", n):
        return "", ""
    if FOREIGN_GOV.search(n) and not re.search(r"\b(us|united states)\b|u\.s\.", n):
        return "", ""      # an Australian or UK clearance is not a U.S. one (such jobs leave on location anyway)
    n = re.sub(r"\([^)]*\b(prefer\w*|plus|desired|bonus|nice to have)\b[^)]*\)", " ", n)   # "Secret clearance (Top Secret preferred)"
    cit = bool(CIT_SUBJ.search(n))
    clear = bool(CLEAR_SUBJ.search(n)) and not CLEAR_NOT.search(n) and (bool(CLEAR_GOV.search(n)) or bool(re.search(r"\bclearance\b", n)) and (len(n) < 70 or section == "required"))
    exp = bool(EXPORT_SUBJ.search(n))
    if not (cit or clear or exp):
        return "", ""
    if clear and CLEAR_NONE.search(n) and not re.search(r"\bmust\b|\bobtain\b", n):
        return "", ""
    short = len(n) <= 170
    verdicts = [_clause(c, cit, clear, n, section, short) for c in CLAUSE_SPLIT.split(n)]
    if "drop" in verdicts:
        return "drop", ("needs a U.S. security clearance" if clear and not cit else "needs U.S. citizenship, permanent residence or U.S. person status")
    if re.search(r"\b(us person|export|itar|clearance|citizen|permanent resident|national|polygraph)\w*", n):
        return "flag", "U.S. person, export control or clearance wording"
    return "", ""


# ======================================================================== degree alternatives in a years sentence
PHD_ALT = re.compile(r"ph\.?\s?d|doctora|doctoral", re.I)
MASTER_ALT = re.compile(r"master|\bm\.?s\.?c?\b|\bmba\b|advanced degree|graduate degree|post-?graduate", re.I)
BACH_ALT = re.compile(r"bachelor|\bb\.?s\.?c?\b|\bb\.?a\.?\b|undergrad|associate'?s?|equivalent practical|high school|diploma", re.I)


def degree_tag(before: str, after: str) -> str:
    """Which degree a years figure belongs to: "Master's AND 6+ years" (before the number) or "2+ years with a graduate degree" (after)."""
    for seg in (before, after):
        if PHD_ALT.search(seg):
            return "phd"
        if MASTER_ALT.search(seg):
            return "master"
        if BACH_ALT.search(seg):
            return "bachelor"
    return ""


DEGREES = {"": 0, "none": 0, "associate": 0, "bachelor": 1, "master": 2, "phd": 3}


def pick_years(parts: list[tuple[int, str]], has_or: bool, degree: str = "bachelor") -> int | None:
    """parts: [(years, degree tag)]. A sentence that offers one path per degree ("Bachelor's and 5 years, or Master's and 3 years, or
    PhD and 1 year") means the path of your highest degree, never one above it. Without degree words, alternatives joined by "or"
    take the smallest, and a list joined by "and" the largest."""
    if not parts:
        return None
    if has_or and any(t for _, t in parts):
        have = DEGREES.get(degree, 1)
        mine = [(DEGREES[t], y) for y, t in parts if t and DEGREES[t] <= have]
        if mine:
            top = max(d for d, _ in mine)
            return min(y for d, y in mine if d == top)
        plain = [y for y, t in parts if not t]
        return min(plain) if plain else max(y for y, _ in parts)
    ys = [y for y, _ in parts]
    return min(ys) if has_or else max(ys)
