"""Filters (spec §4): location → role → experience → education → flags → fit.

`evaluate(posting, company_row, cfg, today)` returns a Verdict:
  keep / reason (why dropped) / tags (info) / flags (⚠ close calls, shown in the report) / experience
  text / job type / fit score. Each check is a small pure function, tested with
  tests/fixtures/filters/cases.yaml (real postings, labelled by hand).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from common.cse import has_department
from common.requirements import PREFERRED_RE, analyze_requirements
from common.text import norm_space

from . import HERE
from .posting import Posting, html_to_text

CONFIG_PATH = HERE / "config.yaml"
WARN_FLAGS = (">2 yrs", "3 yrs asked", "Master's required", "PhD required", "senior title", "talent pool")
# A standing CV pool rather than a specific opening ("Experienced Professionals – Talent Pool").
TALENT_POOL_RE = re.compile(r"talent\s+(?:pool|community|network|bank)|cv\s+(?:pool|bank|drop)|"
                            r"general\s+application|open\s+application|future\s+(?:openings|opportunities)",
                            re.I)


# --------------------------------------------------------------------------- config
def _words(items, case_sensitive=False) -> re.Pattern | None:
    items = [str(x).strip() for x in (items or []) if str(x).strip()]
    if not items:
        return None
    alts = "|".join(re.escape(x).replace(r"\ ", r"[\s\-]+") for x in sorted(items, key=len, reverse=True))
    return re.compile(rf"(?<![A-Za-z0-9])(?:{alts})(?![A-Za-z0-9])", 0 if case_sensitive else re.I)


@dataclass
class Config:
    raw: dict

    def __post_init__(self):
        c = self.raw
        ex, loc, role, edu = c.get("experience", {}), c.get("location", {}), c.get("role", {}), c.get("education", {})
        self.max_years = float(ex.get("max_years", 2))
        self.close_call_years = float(ex.get("close_call_years", 3))
        self.warn_senior_title = bool(ex.get("warn_senior_title", True))
        self.dhaka = _words(loc.get("dhaka"))
        self.greater = _words(loc.get("greater_dhaka"))
        self.other_bd = _words(loc.get("other_bd_cities"))
        self.generic = _words(loc.get("generic"))
        self.remote_ok = _words(loc.get("remote_ok"))
        self.tech = _words(role.get("tech_title"))
        self.tech_cs = _words(role.get("tech_title_case_sensitive"), case_sensitive=True)
        self.non_tech = _words(role.get("non_tech_title"))
        self.non_tech_over = _words(role.get("non_tech_overrides"))
        self.body_signals = _words(role.get("body_signals"))
        self.body_signals_min = int(role.get("body_signals_min", 2))
        self.drop_generic_mt = bool(role.get("drop_generic_management_trainee", True))
        self.mt_tech = _words(role.get("mt_tech_words"), case_sensitive=True)
        self.non_cse_fields = _words(edu.get("non_cse_fields"))
        self.fit_terms = _words(c.get("fit", {}).get("terms"))


def load_config(path: Path = CONFIG_PATH) -> Config:
    return Config(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


# --------------------------------------------------------------------------- verdict
@dataclass
class Verdict:
    keep: bool = True
    reason: str = ""                 # why it was dropped
    stage: str = ""                  # location / role / experience / education
    location_tag: str = ""           # dhaka / greater-dhaka / remote / location assumed / location unknown …
    tags: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    experience: str = ""             # what the posting asks, e.g. "1-2 yrs", "freshers welcome", "not stated"
    exp_min: float | None = None
    exp_max: float | None = None
    job_type: str = "job"            # job / internship
    fit: int = 0
    fit_terms: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        """keep / warn / drop: the label used in cases.yaml."""
        if not self.keep:
            return "drop"
        return "warn" if any(f in WARN_FLAGS for f in self.flags) else "keep"

    def drop(self, stage: str, reason: str) -> "Verdict":
        self.keep, self.stage, self.reason = False, stage, reason
        return self


def clean_text(p: Posting) -> str:
    d = p.description or ""
    if re.search(r"</?(?:br|p|li|strong|div)\b", d, re.I):
        d = html_to_text(d)
    return d


# --------------------------------------------------------------------------- location
COUNTRY_BD_RE = re.compile(r"^\s*(?:bd|bgd|bangladesh)\s*$", re.I)
REMOTE_RE = re.compile(r"\bremote\b|work\s+from\s+home|\bwfh\b", re.I)
FOREIGN_RE = re.compile(
    r"\b(?:united\s+states|usa|u\.s\.|united\s+kingdom|uk|england|london|ireland|scotland|wales|india|"
    r"pakistan|sri\s+lanka|nepal|vietnam|viet\s+nam|hanoi|ho\s+chi\s+minh|germany|berlin|netherlands|"
    r"amsterdam|france|paris|spain|italy|greece|athens|poland|sweden|stockholm|norway|oslo|denmark|"
    r"finland|canada|toronto|australia|sydney|melbourne|new\s+zealand|japan|tokyo|china|singapore|"
    r"malaysia|kuala\s+lumpur|indonesia|philippines|thailand|saudi|riyadh|jeddah|uae|dubai|abu\s+dhabi|"
    r"qatar|doha|kuwait|bahrain|oman|egypt|turkey|istanbul|kenya|nigeria|south\s+africa|brazil|mexico|"
    r"argentina|minnesota|texas|austin|california|new\s+york|florida|miami|washington|chicago|"
    r"massachusetts|boston|seattle|colorado|georgia|ontario|europe|emea|latam|north\s+america|americas)\b",
    re.I)


def check_location(p: Posting, row: dict, cfg: Config, text: str) -> tuple[bool, str, str]:
    """(keep, tag, reason). Tags: dhaka / greater-dhaka / remote / bangladesh (city not stated) /
    location assumed / location unknown."""
    loc = norm_space(p.location)
    country = norm_space(p.country)
    remote = bool(REMOTE_RE.search(loc)) or p.workplace.lower() == "remote"
    foreign_country = bool(country) and not COUNTRY_BD_RE.match(country)

    def has(rx, s):
        return bool(rx and s and rx.search(s))

    if has(cfg.dhaka, loc):
        return True, "dhaka", ""
    if has(cfg.greater, loc):
        return True, "greater-dhaka", ""
    if remote:
        scope = f"{loc} {country}"
        if foreign_country and not has(cfg.remote_ok, scope):
            return False, "", f"remote, limited to {country}"
        if FOREIGN_RE.search(loc) and not has(cfg.remote_ok, loc):
            return False, "", f"remote, limited to {loc}"
        return True, "remote", ""
    if foreign_country:
        return False, "", f"outside Bangladesh ({loc or country})"
    if has(cfg.other_bd, loc):
        return False, "", f"outside Dhaka ({loc})"
    if loc and FOREIGN_RE.search(loc):
        return False, "", f"outside Bangladesh ({loc})"
    if re.search(r"bangladesh|\bbd\b", loc, re.I):
        return True, "bangladesh (city not stated)", ""
    # 'BRAC Head Office' / 'Onsite' say where in the company, not where: treated as missing.
    if loc and not (cfg.generic and cfg.generic.search(loc)) and re.sub(r"[\W\d_]+", "", loc):
        return False, "", f"location not in Dhaka ({loc})"
    # No usable location: the title, then the start of the body, then the company's office.
    if FOREIGN_RE.search(p.title) and not has(cfg.dhaka, p.title):
        return False, "", f"outside Bangladesh (title: {p.title})"
    head = text[:2000]
    if has(cfg.dhaka, p.title) or has(cfg.dhaka, head):
        return True, "dhaka", ""
    if (row.get("dhaka_office") or "").lower() == "yes":
        return True, "location assumed", ""
    return True, "location unknown", ""


# --------------------------------------------------------------------------- role
MT_RE = re.compile(r"management\s+trainee|\bMTO?\b", re.I)


def check_role(p: Posting, cfg: Config, text: str) -> tuple[bool, list[str], str]:
    t = p.title
    tech = bool((cfg.tech and cfg.tech.search(t)) or (cfg.tech_cs and cfg.tech_cs.search(t)))
    if cfg.non_tech and cfg.non_tech.search(t) and not (cfg.non_tech_over and cfg.non_tech_over.search(t)):
        return False, [], f"non-tech role ({cfg.non_tech.search(t).group(0)})"
    if MT_RE.search(t) and not tech:
        if cfg.drop_generic_mt and not (cfg.mt_tech and (cfg.mt_tech.search(t) or cfg.mt_tech.search(text))):
            return False, [], "generic management trainee (no tech / IT / digital work)"
        return True, ["management trainee"], ""
    if tech:
        return True, [], ""
    found = {m.group(0).lower() for m in cfg.body_signals.finditer(text)} if cfg.body_signals else set()
    if len(found) >= cfg.body_signals_min:
        return True, ["role from description"], ""
    return False, [], "not a CSE role (title and description)"


# --------------------------------------------------------------------------- experience
WORDNUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15}
_NUM = r"(?:\d{1,2}(?:\.\d)?|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen)"
_NUMP = rf"{_NUM}(?:\s*\(\s*\d{{1,2}}\s*\))?"
EXP_MENTION_RE = re.compile(
    rf"(?P<a>{_NUMP})\s*(?:\+|plus)?\s*(?:(?:-|–|—|to|or)\s*(?P<b>{_NUMP})\s*\+?)?\s*"
    rf"(?:or\s+more\s+|and\s+above\s+|or\s+above\s+)?(?P<unit>years?|yrs?|year\(s\)|months?)\b", re.I)
EXP_AFTER_RE = re.compile(r"^['’]?\s*(?:\(s\)\s*)?(?:of\s+)?(?:\w+[\s,/&-]+){0,4}?(?:experience|exp\b)|"
                          r"^['’]?\s*(?:in|as|of|with|working|hands|professional|relevant|industry|"
                          r"practical|proven|[a-z]+ing)\b", re.I)
EXP_BEFORE_RE = re.compile(r"(?:experience|exp|minimum|min\.?|at\s+least|requires?|required)\s*[:\-–]?\s*"
                           r"(?:of\s+)?(?:\w+\s+)?$", re.I)
NOT_EXP_BEFORE_RE = re.compile(r"\bage[ds]?\b[^.\n]{0,20}$|over\s+the\s+(?:past|last)\s*$|"
                               r"(?:for|in)\s+the\s+(?:past|last)\s*$|since\s*$|founded[^.\n]{0,20}$", re.I)
NOT_EXP_AFTER_RE = re.compile(r"^\s*(?:old|of\s+age|ago|in\s+business|of\s+operation)", re.I)
FRESHER_RE = re.compile(
    r"freshers?\s+(?:are\s+)?(?:also\s+)?(?:highly\s+)?(?:encouraged|welcome|can\s+apply|may\s+apply|eligible)|"
    r"fresh\s+(?:graduates?|candidates?)\s+(?:are\s+)?(?:also\s+)?(?:highly\s+)?(?:encouraged|welcome|may|can|eligible)|"
    r"(?:freshers?|fresh\s+graduates?)\s+(?:and|or|/)\s+(?:experienced|students)|"
    r"no\s+(?:prior\s+)?(?:work\s+)?experience\s+(?:is\s+)?(?:required|needed|necessary)|"
    r"^\s*(?:freshers?|fresh\s+graduates?)\s*\.?\s*$|"
    r"(?:graduates?|students?)\s+or\s+final\s+(?:year|semester)|final\s+(?:year|semester)\s+students?|"
    r"entry[\s-]level\s+(?:role|position|job|opening|candidates?|engineers?|developers?)|"
    r"^\s*entry[\s-]level\s*(?:job|position)?\.?\s*$", re.I | re.M)
ENTRY_TITLE_RE = re.compile(r"\b(?:junior|jr\.?|trainee|intern(?:ship)?|apprentice|fresher|graduate\s+trainee|"
                            r"entry[\s-]level)\b|\bassociate\s+(?:\w+\s+)?(?:engineer|developer|sqa|qa|analyst)\b",
                            re.I)
SENIOR_TITLE_RE = re.compile(r"\b(?:senior|sr\.?|lead|principal|manager|head|architect|director|chief|staff|"
                             r"vp|vice\s+president|avp|deputy|agm|dgm|gm|executive\s+director)\b", re.I)
INTERN_RE = re.compile(r"\bintern(?:ship)?s?\b|\bapprentice", re.I)


def _num(s: str) -> float:
    s = re.sub(r"\(.*?\)", "", s).strip().lower()
    return float(WORDNUM[s]) if s in WORDNUM else float(s)


def experience_mentions(text: str) -> list[tuple[float, float | None, str, bool]]:
    """Required-experience ranges, one per sentence: [(min, max, sentence, is_field)]. A sentence with
    alternatives ('2 years as BA, or 2-4 years as lead') gives its lowest minimum. Mentions that are
    only 'preferred', ages and company history ('over the past five years') are skipped.
    is_field: a short 'Experience: 1-3 Years' field (the posting's own summary of the requirement)."""
    out = []
    lines = text.splitlines()
    for li, line in enumerate(lines):
        for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z(•\-])", line):
            if PREFERRED_RE.search(sent) and not re.search(r"freshers?|fresh\s+graduates?", sent, re.I):
                continue
            mins, maxs, field = [], [], False
            for m in EXP_MENTION_RE.finditer(sent):
                before, after = sent[max(0, m.start() - 40): m.start()], sent[m.end(): m.end() + 70]
                if NOT_EXP_BEFORE_RE.search(before) or NOT_EXP_AFTER_RE.search(after):
                    continue
                short_line = len(sent) <= 40 and any(re.search(r"experience|\bexp\b", lines[j], re.I)
                                                     for j in range(max(0, li - 2), li + 1))
                if not (EXP_AFTER_RE.search(after) or EXP_BEFORE_RE.search(before) or short_line
                        or re.search(r"experience|\bexp\b", sent, re.I) and len(sent) <= 120):
                    continue
                try:
                    a = _num(m.group("a"))
                    b = _num(m.group("b")) if m.group("b") else None
                except (ValueError, KeyError):
                    continue
                if m.group("unit").lower().startswith("month"):
                    a, b = a / 12, (b / 12 if b is not None else None)
                if a > 25 or (b is not None and (b > 25 or b < a)):
                    continue
                mins.append(a)
                maxs.append(b if b is not None else a)
                field = field or short_line
            if mins:
                out.append((min(mins), max(maxs), norm_space(sent)[:160], field))
    return out


def _fmt(x: float) -> str:
    return f"{x:g}" if x >= 1 or x == 0 else f"{round(x * 12)} months"


def check_experience(p: Posting, cfg: Config, text: str, v: Verdict) -> bool:
    title = p.title
    mentions = experience_mentions(text)
    fresher = bool(FRESHER_RE.search(text)) or bool(ENTRY_TITLE_RE.search(title))
    senior = bool(SENIOR_TITLE_RE.search(title)) and not ENTRY_TITLE_RE.search(title)
    if mentions:
        # The posting's own 'Experience: 1-3 Years' field wins over body sentences (Jabir's label on
        # BRAC IT's DevOps post); without one, the strictest requirement counts.
        fields = [m for m in mentions if m[3]]
        use = fields or mentions
        lo = max(m[0] for m in use)
        hi = max(m[1] for m in use)
        v.exp_min, v.exp_max = lo, hi
        v.experience = f"{_fmt(lo)}+ yrs" if hi == lo else f"{_fmt(lo)}-{_fmt(hi)} yrs"
        if FRESHER_RE.search(text):
            v.experience += ", freshers welcome"
            v.tags.append("freshers welcome")
            if lo <= cfg.max_years:
                return True
        if lo > cfg.close_call_years:
            v.drop("experience", f"{v.experience} asked")
            return False
        if lo > cfg.max_years:
            v.flags.append("3 yrs asked")
        elif hi > cfg.max_years:
            v.flags.append(">2 yrs")
        elif senior and cfg.warn_senior_title:
            v.flags.append("senior title")
        return True
    if fresher:
        v.experience = "entry level"
        return True
    if senior:
        v.experience = "not stated"
        v.drop("experience", "senior title, experience not stated")
        return False
    v.experience = "not stated"
    v.tags.append("experience not stated")
    return True


# --------------------------------------------------------------------------- education
EDU_HEAD_RE = re.compile(r"^(?:educational\s+(?:requirements?|qualifications?)|education(?:\s+qualification)?|"
                         r"academic\s+qualifications?|qualifications?)\s*[:\-–]?\s*(.*)$", re.I)
NEXT_HEAD_RE = re.compile(r"^(?:experience|responsibilit|job\s+|additional|skills|what\s+we|benefits|"
                          r"salary|compensation|location|about|requirements?\s*:|key\s+)", re.I)
DEGREE_RE = re.compile(r"\b(?:bachelor|master|degree|graduat\w*|diploma|b\.?\s?sc|m\.?\s?sc|bba|mba|b\.?com|"
                       r"m\.?com|hsc|ssc|mbbs|llb|phd)\b", re.I)
CSE_ACCEPT_RE = re.compile(r"computer|engineering|\bscience\b|technical|information\s+technology|"
                           r"\bany\s+(?:discipline|subject|field|background|major)|statistics|mathematics|"
                           r"physics|\beee\b|\bete\b|\bece\b", re.I)


def education_section(text: str) -> str:
    lines = text.splitlines()
    for i, l in enumerate(lines):
        m = EDU_HEAD_RE.match(l.strip())
        if not m:
            continue
        sec = [m.group(1)] if m.group(1) else []
        for nxt in lines[i + 1: i + 6]:
            if NEXT_HEAD_RE.match(nxt.strip()):
                break
            sec.append(nxt)
        s = norm_space(" ".join(sec))
        if DEGREE_RE.search(s):
            return s[:500]
    return ""


def check_education(text: str, cfg: Config) -> tuple[bool, str]:
    sec = education_section(text)
    if not sec:
        return True, ""
    if has_department(sec) or CSE_ACCEPT_RE.search(sec):
        return True, ""
    if cfg.non_cse_fields and cfg.non_cse_fields.search(sec):
        return False, f"education asks for non-CSE degrees: {sec[:120]}"
    return True, ""


# --------------------------------------------------------------------------- flags + fit
NOT_A_DEGREE_RE = re.compile(r"\bMS[\s-]?(?:SQL|Office|Excel|Word|Azure|Dynamics|Teams|Project|Access|Visio)\b|"
                             r"\bmaster\b(?!['’]?s\b|\s+(?:of|in|degree)\b)|scrum\s*master|mastery|mastercard",
                             re.I)


def check_flags(p: Posting, text: str, today: dt.date, v: Verdict):
    req = analyze_requirements(NOT_A_DEGREE_RE.sub(" ", f"{p.title}\n{text}"))
    if req["masters"] == "required":
        v.flags.append("Master's required")
    if req["phd"] == "required":
        v.flags.append("PhD required")
    if TALENT_POOL_RE.search(p.title):
        v.flags.append("talent pool")
    if p.deadline and p.deadline < today.isoformat():
        v.flags.append("deadline passed")


def fit_score(p: Posting, text: str, cfg: Config) -> tuple[int, list[str]]:
    if not cfg.fit_terms:
        return 0, []
    terms = sorted({m.group(0).lower() for m in cfg.fit_terms.finditer(f"{p.title}\n{text}")})
    title_bonus = 2 if cfg.fit_terms.search(p.title) else 0
    return len(terms) + title_bonus, terms


# --------------------------------------------------------------------------- main entry
def evaluate(p: Posting, row: dict, cfg: Config, today: dt.date | None = None) -> Verdict:
    today = today or dt.date.today()
    text = clean_text(p)
    v = Verdict()
    v.job_type = "internship" if INTERN_RE.search(p.title) else "job"

    ok, tag, why = check_location(p, row, cfg, text)
    v.location_tag = tag
    if not ok:
        return v.drop("location", why)
    if tag not in ("dhaka", ""):
        v.tags.append(tag)

    ok, tags, why = check_role(p, cfg, text)
    v.tags += tags
    if not ok:
        return v.drop("role", why)

    if not check_experience(p, cfg, text, v):
        return v

    ok, why = check_education(text, cfg)
    if not ok:
        return v.drop("education", why)

    check_flags(p, text, today, v)
    v.fit, v.fit_terms = fit_score(p, text, cfg)
    if v.job_type == "internship":
        v.tags.append("internship")
    return v
