"""Read the salary a posting states, as monthly BDT.

Handles Tk / Tk. / BDT / ৳ / taka / টাকা, Bangla digits, Indian-style commas (1,20,000),
ranges (35,000–45,000, 35-45k, 30k to 40k), k / thousand / lakh / lac, yearly figures
(per annum, annual, yearly → ÷12), "Negotiable", and "as per company policy" (not a figure).

A number is read only after a salary cue (salary, remuneration, compensation, stipend, pay
scale, বেতন…), so "Tk 500 application fee" is never taken for a salary.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from common.text import norm_space, to_ascii_digits

CUE_RE = re.compile(
    r"\b(?:salary|salaries|remuneration|compensation|stipend|wages?|honorarium|"
    r"pay\s*(?:scale|package|range|grade)|(?:monthly|gross|basic)\s+pay|pay\s*:)|বেতন|সম্মানী",
    re.I,
)
# Stop reading at the next field of the posting.
STOP_RE = re.compile(
    r"\b(?:deadline|last\s+date|experience|location|job\s+(?:type|location|nature|context)|vacanc|"
    r"age\b|education|apply|application|benefits?|responsibilit|requirement|workplace|employment\s+status)",
    re.I,
)
# The rest of the cue's own label ("Salary & benefits:", "Salary Range (Gross):"), skipped
# before looking for the next field.
LEAD_RE = re.compile(
    r"(?:\s*(?:(?:&|and|/)\s*(?:benefits?|allowances?|facilities)|range|offered|package|details|"
    r"\((?:gross|net|monthly|consolidated)\)))*\s*[:\-–]?",
    re.I,
)
NEG_RE = re.compile(r"negotiable|আলোচনা\s*সাপেক্ষে", re.I)
POLICY_RE = re.compile(
    r"as\s+per\s+(?:the\s+)?(?:company|university|organi[sz]ation|institution(?:al)?|bank|govt\.?|government|our)?\s*"
    r"(?:pay\s*)?(?:policy|policies|rules?|norms?|scale|structure|standard)|"
    r"\bcompetitive\b|\battractive\b|commensurate|best\s+in\s+(?:the\s+)?industry|market\s+standard",
    re.I,
)
AMOUNT_RE = re.compile(
    r"(?P<cur>\btk\.?|\bbdt\b|৳|\btaka\b)?\s*"
    r"(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"\s*(?P<suf>k\b|thousand\b|lakhs?\b|lacs?\b)?\s*(?:/-)?\s*"
    r"(?P<cur2>\btk\b\.?|\bbdt\b|\btaka\b|টাকা)?",
    re.I,
)
RANGE_SEP_RE = re.compile(r"^\s*(?:-|–|—|~|to|and)\s*$", re.I)
MONTHLY_RE = re.compile(r"per\s+month|/\s*month|\bmonthly\b|\ba\s+month\b|/\s*mo\b|\bp\.?\s?m\.?(?=\W|$)|মাসিক|প্রতি\s*মাসে", re.I)
YEARLY_RE = re.compile(r"per\s+(?:annum|year)|\byearly\b|\bannual(?:ly)?\b|/\s*(?:year|yr)\b|\ba\s+year\b|"
                       r"\bp\.?\s?a\.?(?=\W|$)|\bLPA\b|বার্ষিক", re.I)

MIN_MONTHLY, MAX_MONTHLY = 1000, 2_000_000
ASSUME_YEARLY_FROM = 400_000   # a figure this big with no period stated is read as yearly


@dataclass
class Salary:
    listed: str = ""              # the posting's own words, e.g. "Tk. 35,000-45,000 (Monthly)"
    min_bdt: int | None = None    # monthly BDT
    max_bdt: int | None = None
    negotiable: bool = False
    note: str = ""

    @property
    def found(self) -> bool:
        return self.min_bdt is not None or self.negotiable


def _value(m: re.Match) -> float:
    v = float(m.group("num").replace(",", ""))
    suf = (m.group("suf") or "").lower()
    if suf in ("k", "thousand"):
        v *= 1000
    elif suf.startswith(("lakh", "lac")):
        v *= 100_000
    return v


def _strong(m: re.Match) -> bool:
    """Has a currency, a k/lakh suffix or thousands commas: clearly an amount of money."""
    return bool(m.group("cur") or m.group("cur2") or m.group("suf") or "," in m.group("num"))


def _plausible_bare(v: float) -> bool:
    return v >= 5000 and not (1900 <= v <= 2100)   # not a year


def _amounts(window: str) -> tuple[list[float], int] | None:
    """The amount (or range) at the start of a salary window: (values, end index)."""
    ms = [m for m in AMOUNT_RE.finditer(window) if m.group("num")]
    for i, m in enumerate(ms):
        nxt = ms[i + 1] if i + 1 < len(ms) else None
        if nxt and RANGE_SEP_RE.match(window[m.end(): nxt.start()]) and (_strong(m) or _strong(nxt)):
            a, b = _value(m), _value(nxt)
            if not m.group("suf") and nxt.group("suf") and "," not in m.group("num"):
                a = _value(nxt) / float(nxt.group("num").replace(",", "")) * a   # "35-45k"
            if min(a, b) >= 1000:
                return [a, b], nxt.end()
        v = _value(m)
        if _strong(m) and v >= 1000 or _plausible_bare(v):
            return [v], m.end()
    return None


def parse_salary(text: str) -> Salary:
    raw = norm_space(text)
    t = to_ascii_digits(raw)          # same length, so indices line up with `raw`
    out = Salary()
    policy_note = ""
    for cue in CUE_RE.finditer(t):
        start = cue.end()
        stop = STOP_RE.search(t, LEAD_RE.match(t, start).end(), start + 160)
        end = stop.start() if stop else min(len(t), start + 140)
        window = t[start:end]
        neg = NEG_RE.search(window)
        found = _amounts(window)
        if found:
            vals, a_end = found
            before = t[max(0, cue.start() - 25): cue.start()]
            period_zone = before + window
            yearly = YEARLY_RE.search(period_zone) and not MONTHLY_RE.search(period_zone)
            note = ""
            if not yearly and not MONTHLY_RE.search(period_zone) and max(vals) >= ASSUME_YEARLY_FROM:
                yearly, note = True, "period not stated; large figure read as yearly"
            if yearly:
                vals = [v / 12 for v in vals]
                note = note or "yearly figure ÷ 12"
            lo, hi = round(min(vals)), round(max(vals))
            if not (MIN_MONTHLY <= lo and hi <= MAX_MONTHLY):
                continue
            # Listed text: from the cue to the end of the amount, plus a trailing period word.
            tail = re.match(r"\s*(?:\(?\s*(?:per\s+\w+|monthly|yearly|annual(?:ly)?|p\.?\s?[ma]\.?|/\s*\w+)\s*\)?)?",
                            window[a_end:])
            last = start + a_end + (tail.end() if tail else 0)
            if neg:
                last = max(last, start + neg.end())
            out.listed = norm_space(raw[cue.start(): last])[:160]
            out.min_bdt, out.max_bdt = lo, hi
            out.negotiable = bool(neg)
            out.note = "; ".join(x for x in (note, "negotiable" if neg else "") if x)
            return out
        if neg and not out.negotiable:
            out.negotiable = True
            out.listed = norm_space(raw[cue.start(): start + neg.end()])[:160]
        elif not policy_note:
            pm = POLICY_RE.search(window)
            if pm:
                policy_note = "posting says: " + norm_space(raw[cue.start(): start + pm.end()])[:100]
    if out.negotiable:
        out.note = "Negotiable in posting"
    elif policy_note:
        out.note = policy_note
    return out
