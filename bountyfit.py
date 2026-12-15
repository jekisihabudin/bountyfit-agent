#!/usr/bin/env python3
"""BountyFit — paste a bounty/hackathon text, get deadline (WIB),
eligibility flags, a GO / MAYBE / NO-GO score, a checklist and an .ics file.

Stdlib only, no network, no API key. Built for a phone-only, free-entry,
no-deposit, no-KYC-without-permission builder in Indonesia (Asia/Jakarta),
but the profile penalties are plain constants you can edit below.

Usage:
    python3 bountyfit.py "Deadline 19 Dec 2026 11:59 PM PT, prize $1,500, free entry"
    python3 bountyfit.py --file examples/sample-bounty.txt --ics deadline.ics
    python3 bountyfit.py --file bounty.txt --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

WIB = timezone(timedelta(hours=7), "WIB")

# Fixed offsets. PT/ET are treated as standard time (PST/EST) because bounty
# pages in December almost always mean that; PDT/EDT are honoured if written.
TZ_OFFSETS = {
    "WIB": 7, "WITA": 8, "WIT": 9, "SGT": 8, "JST": 9, "KST": 9,
    "UTC": 0, "GMT": 0, "CET": 1, "CEST": 2, "EET": 2, "BST": 1,
    "AEST": 10, "AEDT": 11, "ACST": 9.5, "AWST": 8, "NZST": 12,
    "HKT": 8, "PKT": 5, "PACIFIC": -8,
    "PT": -8, "PST": -8, "PDT": -7, "ET": -5, "EST": -5, "EDT": -4,
    "CT": -6, "CST": -6, "MT": -7, "MST": -7, "IST": 5.5,  # IST = India here
    "ASIA/JAKARTA": 7, "ASIA/MAKASSAR": 8, "ASIA/JAYAPURA": 9,
    "PACIFICTIME": -8, "PACIFICSTANDARDTIME": -8, "EASTERNTIME": -5,
    "EASTERNSTANDARDTIME": -5, "CENTRALTIME": -6, "MOUNTAINTIME": -7,
}

MONTHS = {}
for i, names in enumerate([
    ("jan", "january", "januari"), ("feb", "february", "februari"),
    ("mar", "march", "maret"), ("apr", "april"),
    ("may", "mei"), ("jun", "june", "juni"),
    ("jul", "july", "juli"), ("aug", "august", "agu", "agustus"),
    ("sep", "sept", "september"), ("oct", "october", "okt", "oktober"),
    ("nov", "november"), ("dec", "december", "des", "desember"),
], start=1):
    for n in names:
        MONTHS[n] = i

# TZ suffix: named zones, ISO "Z", explicit offsets ("UTC+7", "GMT-8",
# "+07:00", "-0800"). The trailing (?![A-Za-z]) stops "IST" matching the
# head of "ISTANBUL" and "Z" matching "Zoom".
# Outer (?:...) so a following "?" in patterns makes the whole suffix
# optional, not just the lookahead.
TZ_RE = (r"(?:\(?((?:UTC|GMT)\s*[+-]\d{1,2}(?::?\d{2})?|[+-]\d{2}:?\d{2}"
         r"|Asia/Jakarta|Asia/Makassar|Asia/Jayapura|WIB|WITA|WIT|SGT|JST|KST"
         r"|Pacific Standard Time|Eastern Standard Time|Pacific Time"
         r"|Eastern Time|Central Time|Mountain Time|Pacific"
         r"|UTC|GMT|CEST|CET|EET|BST|AEST|AEDT|ACST|AWST|NZST|HKT|PKT"
         r"|PST|PDT|EST|EDT|CST|MST|IST|PT|ET|CT|MT|Z)"
         r"(?![A-Za-z])\)?)")
# HH:MM[:SS] with optional am/pm (incl. a.m./p.m.), or hour-only "11 PM"
# (minutes group empty; _mk rejects hour-only without am/pm so a stray
# number after the date is not mistaken for a time).
TIME_RE = (r"(?:at\s+|pukul\s+|jam\s+)?(\d{1,2})(?:[:.](\d{2})(?::\d{2})?)?"
           r"\s*(a\.m\.|p\.m\.|am|pm|noon|midnight)?")
DEADLINE_STRONG = ("deadline", "submission", "submit", "due", "batas",
                   "ditutup", "tutup", "tenggat")
DEADLINE_WEAK = ("closes", "close", "closing", "ends", "end", "before",
                 "berakhir", "sampai")
# Dates near these words are usually kickoff/registration/announcement,
# not the submission deadline (unless a strong word is also present).
NON_DEADLINE_WORDS = ("registration", "register", "kickoff", "kick-off",
                      "starts", "start", "opens", "opening", "announced",
                      "announcement", "winners")


@dataclass
class Deadline:
    raw: str
    dt_wib: datetime
    tz_assumed: bool = False
    time_assumed: bool = False  # date-only text: 23:59 assumed

    @property
    def iso_wib(self) -> str:
        return self.dt_wib.strftime("%Y-%m-%d %H:%M WIB")


def _tz_offset(tz_name: str | None) -> float:
    if tz_name is None:
        return 7.0
    name = tz_name.strip().upper().replace(" ", "")
    if name == "Z":
        return 0.0
    m = re.fullmatch(r"(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?", name)
    if m and (name[0] in "+-" or name.startswith(("UTC", "GMT"))):
        off = int(m[2]) + int(m[3] or 0) / 60
        return off if m[1] == "+" else -off
    return TZ_OFFSETS.get(name, 7)


def _mk(year, month, day, hh, mm, ampm, tz_name, raw, time_assumed=False) -> Deadline | None:
    if mm is None and not ampm and not time_assumed:
        return None  # bare hour, no am/pm: not a time (date-only may apply)
    hh, mm = int(hh), int(mm or 0)
    ampm = ampm.lower().replace(".", "") if ampm else None
    if ampm == "noon":
        if hh != 12:
            return None  # "3 noon" is malformed
        ampm = None  # 12 noon = 12:00, timezone still honoured
    if ampm == "midnight":
        if hh != 12:
            return None  # "3 midnight" is malformed
        # "12:00 midnight Dec 19 PT" = end of Dec 19 (24:00), not noon
        # WIB; previously parsed as 12:00 with the TZ dropped entirely.
        hh, mm, ampm = 24, 0, None
    if ampm:
        if not 1 <= hh <= 12:
            return None  # "13:00 PM" is malformed, not 25:00
        if ampm == "pm" and hh != 12:
            hh += 12
        elif ampm == "am" and hh == 12:
            hh = 0
    assumed = tz_name is None
    offset = _tz_offset(tz_name)
    # Generic PT/ET/CT/MT follow US DST (2nd Sun Mar - 1st Sun Nov):
    # a June "11:59 PM PT" deadline is PDT (UTC-7), and treating it as
    # PST put the WIB conversion 1h late — enough to submit late.
    if tz_name and tz_name.strip().upper() in ("PT", "ET", "CT", "MT"):
        def _nth_sunday(y, mth, n):
            first = datetime(y, mth, 1)
            return 1 + (6 - first.weekday()) % 7 + 7 * (n - 1)
        y, mo, dy = int(year), int(month), int(day)
        if (mo, dy) >= (3, _nth_sunday(y, 3, 2)) and \
                (mo, dy) < (11, _nth_sunday(y, 11, 1)):
            offset += 1
    # "24:00" is end-of-day midnight, i.e. 00:00 next day — not invalid,
    # and not 23:59 same day (the date-only fallback would lose a minute
    # and falsely flag the time as assumed).
    extra_day = timedelta(days=1) if (hh == 24 and mm == 0 and not ampm) else timedelta()
    if extra_day:
        hh = 0
    try:
        dt = datetime(int(year), int(month), int(day), hh, mm,
                      tzinfo=timezone(timedelta(hours=offset))) + extra_day
    except ValueError:
        return None
    return Deadline(raw=raw.strip(), dt_wib=dt.astimezone(WIB), tz_assumed=assumed,
                    time_assumed=time_assumed)


def _yr(y) -> int:
    """Two-digit years are common on Indonesian pages: 20/12/26 = 2026."""
    y = int(y)
    return y + 2000 if y < 100 else y


def _slash(m):
    """20/12/2026 day-first (Indonesian); 12/20/2026 can only be US
    month-first (second field > 12), so deduce instead of dropping it."""
    a, b = int(m[1]), int(m[2])
    day, month = (b, a) if a <= 12 < b else (a, b)
    return _mk(_yr(m[3]), month, day, m[4], m[5], m[6], m[7], m[0])


def _parse_positioned(text: str, now: datetime) -> list[tuple[int, int, Deadline]]:
    found: list[tuple[int, int, Deadline]] = []  # (start, end, deadline)
    month_alt = "|".join(sorted(MONTHS, key=len, reverse=True))

    def no_year(m):
        # "5 Jan 23:59 WIB" read in December means next January, not a
        # deadline 11 months past. Roll forward only when far past, so a
        # genuinely missed date a few days ago still reports as passed.
        d = _mk(now.year, MONTHS[m[2].lower()], m[1], m[3], m[4], m[5], m[6], m[0])
        if d and d.dt_wib < now - timedelta(days=182):
            d = _mk(now.year + 1, MONTHS[m[2].lower()], m[1],
                    m[3], m[4], m[5], m[6], m[0]) or d
        return d

    patterns = [
        # Time before date: "11:59 PM PT on Dec 19, 2026" — without this
        # the date-only fallback assumed 23:59 WIB, ~15h early vs PT.
        (rf"\b{TIME_RE}\s*{TZ_RE}?\s+on\s+({month_alt})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b",
         lambda m: _mk(m[7], MONTHS[m[5].lower()], m[6], m[1], m[2], m[3], m[4], m[0])),
        (rf"\b{TIME_RE}\s*{TZ_RE}?\s+on\s+(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({month_alt})\.?\s+(\d{{4}})\b",
         lambda m: _mk(m[7], MONTHS[m[6].lower()], m[5], m[1], m[2], m[3], m[4], m[0])),
        # 20 Des 2026 14:59 WIB  /  19th December 2026, 23:59 PT
        (rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({month_alt})\.?\s+(\d{{4}})[,\s]+{TIME_RE}\s*{TZ_RE}?",
         lambda m: _mk(m[3], MONTHS[m[2].lower()], m[1], m[4], m[5], m[6], m[7], m[0])),
        # Dec 19, 2026 11:59 PM PT  /  December 20 2026 at 2:59pm WIB
        (rf"\b({month_alt})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})[,\s]+{TIME_RE}\s*{TZ_RE}?",
         lambda m: _mk(m[3], MONTHS[m[1].lower()], m[2], m[4], m[5], m[6], m[7], m[0])),
        # 2026-12-20 14:59 WIB  /  2026-12-20T07:59:00Z
        (rf"\b(\d{{4}})-(\d{{1,2}})-(\d{{1,2}})[T\s]+{TIME_RE}\s*{TZ_RE}?",
         lambda m: _mk(m[1], m[2], m[3], m[4], m[5], m[6], m[7], m[0])),
        # 20/12/2026 14:59 WIB  (day-first; US deduced when unambiguous)
        # Indonesian pages also write 20.12.2026 / 20-12-2026.
        (rf"\b(\d{{1,2}})[/.-](\d{{1,2}})[/.-](\d{{4}}|\d{{2}})[,\s]+{TIME_RE}\s*{TZ_RE}?",
         _slash),
        # 20 Des 14:59 WIB  (no year -> current year, rolled if far past)
        (rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({month_alt})\.?(?!\s+\d{{4}})[,\s]+{TIME_RE}\s*{TZ_RE}?",
         no_year),
        # Bare midnight/noon: "Dec 19, 2026 at midnight PT" previously
        # fell to the date-only fallback (23:59 WIB assumed, ~15h off).
        (rf"\b(midnight|noon)\s*{TZ_RE}?\s+on\s+({month_alt})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})(?:\s+{TZ_RE})?\b",
         lambda m: _mk(m[5], MONTHS[m[3].lower()], m[4], 12, 0, m[1], m[2] or m[6], m[0])),
        (rf"\b({month_alt})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})[,\s]+(?:at\s+)?(midnight|noon)\s*{TZ_RE}?",
         lambda m: _mk(m[3], MONTHS[m[1].lower()], m[2], 12, 0, m[4], m[5], m[0])),
        (rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({month_alt})\.?\s+(\d{{4}})[,\s]+(?:at\s+)?(midnight|noon)\s*{TZ_RE}?",
         lambda m: _mk(m[3], MONTHS[m[2].lower()], m[1], 12, 0, m[4], m[5], m[0])),
        # Date only (no time): "Deadline Dec 30, 2026" / "30 Des 2026".
        # Assume end of day 23:59 WIB and flag both assumptions; a real
        # datetime match above claims its span first, so no duplicates.
        (rf"\b({month_alt})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b",
         lambda m: _mk(m[3], MONTHS[m[1].lower()], m[2], 23, 59, None, None, m[0], time_assumed=True)),
        (rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({month_alt})\.?\s+(\d{{4}})\b",
         lambda m: _mk(m[3], MONTHS[m[2].lower()], m[1], 23, 59, None, None, m[0], time_assumed=True)),
        (rf"\b(\d{{4}})-(\d{{1,2}})-(\d{{1,2}})\b",
         lambda m: _mk(m[1], m[2], m[3], 23, 59, None, None, m[0], time_assumed=True)),
        (rf"\b(\d{{1,2}})[/.-](\d{{1,2}})[/.-](\d{{4}}|\d{{2}})\b",
         lambda m: _mk(_yr(m[3]),
                       int(m[1]) if int(m[1]) <= 12 < int(m[2]) else int(m[2]),
                       int(m[2]) if int(m[1]) <= 12 < int(m[2]) else int(m[1]),
                       23, 59, None, None, m[0], time_assumed=True)),
    ]
    taken: list[tuple[int, int]] = []
    for pat, build in patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            if any(m.start() < e and m.end() > s for s, e in taken):
                continue
            d = build(m)
            if d:
                taken.append((m.start(), m.end()))
                found.append((m.start(), m.end(), d))
    return sorted(found)


def parse_deadlines(text: str, now: datetime | None = None) -> list[Deadline]:
    """Find every date+time in the text, converted to WIB."""
    now = now or datetime.now(WIB)
    return [d for _, _, d in _parse_positioned(text, now)]


def _has_word(window: str, words) -> bool:
    # Word boundaries: "weekend" must not count as the keyword "end".
    return any(re.search(rf"\b{re.escape(w)}\b", window) for w in words)


def pick_deadline(text: str, now: datetime | None = None) -> Deadline | None:
    """Prefer a date near a deadline keyword; else the last future date.

    Strong keywords (deadline/submission/...) beat weak ones (closes/
    ends/before); within a tier the latest future date wins, so an
    extended deadline or a later submission date beats an earlier
    registration close. Kickoff/registration/announcement dates are
    deprioritised, and a keyword right after the date counts too
    ("Dec 19 ... is the submission deadline").
    """
    now = now or datetime.now(WIB)
    cands = _parse_positioned(text, now)
    if not cands:
        return None
    low = text.lower()
    strong, weak = [], []
    for idx, (start, end, d) in enumerate(cands):
        # Bound the keyword window by neighbouring dates: in
        # "deadline Dec 20 ... Winners Jan 10" the word "deadline"
        # sits within 60 chars before Jan 10 too, which previously
        # promoted the announcement date over the real deadline.
        lo = max(0, start - 60, cands[idx - 1][1] if idx else 0)
        hi = min(end + 40, cands[idx + 1][0] if idx + 1 < len(cands) else len(low))
        window = low[lo:start] + " " + low[end:hi]
        # "Deadline extended! Originally Dec 15, now Dec 20" picked
        # Dec 15: the old date sat by "deadline", the new one only by
        # "now". Originally = superseded, extended+now = the real one.
        if _has_word(low[lo:start], ("originally",)):
            continue
        if "extended" in low[:start] and _has_word(low[lo:start], ("now",)):
            strong.append(d)
        elif _has_word(window, DEADLINE_STRONG) and not (
                _has_word(low[lo:start], NON_DEADLINE_WORDS)
                and not _has_word(low[lo:start], ("submission", "submit"))):
            # "Registration deadline Dec 25" previously beat the real
            # "Submission deadline Dec 20" (latest strong date won).
            # Only words BEFORE the date demote: "deadline Dec 20.
            # Winners announced Jan 10" must keep Dec 20 strong.
            strong.append(d)
        elif _has_word(window, DEADLINE_WEAK) and not _has_word(window, NON_DEADLINE_WORDS):
            weak.append(d)
    for tier in (strong, weak):
        if tier:
            future = [d for d in tier if d.dt_wib >= now]
            return max(future or tier, key=lambda d: d.dt_wib)
    future = [d for _, _, d in cands if d.dt_wib >= now]
    return (future or [d for _, _, d in cands])[-1]


def _amount(token: str, suffix: str | None) -> float:
    """Parse an amount token, honouring Indonesian dot-thousands.

    "$1.500" / "1.500 USDC" means 1500, not 1.5 — but "$1.5k" and
    "$1.50" are decimals. Dot-thousands only applies to the exact
    \\d{1,3}(.\\d{3})+ shape with no k/m suffix.
    """
    if not suffix and re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", token):
        return float(token.replace(".", "").replace(",", "."))
    try:
        val = float(token.replace(",", ""))
    except ValueError:  # malformed token like "1..5" — not an amount
        return 0.0
    if suffix:
        val *= 1_000 if suffix.lower() in ("k", "thousand") else 1_000_000
    return val


def extract_prize_usd(text: str) -> float | None:
    """Largest $/USD/USDC/USDT amount (pool headline; per-place may be smaller).

    USDC/USDT count 1:1 — Superteam-style bounties quote the prize only
    as "125 USDC", which previously read as no prize at all.
    """
    # Fee/deposit amounts are money OUT, not prize: "Entry fee $50,
    # prize $10" previously reported a $50 prize (and "deposit $100,
    # win $20" a $100 one), inflating the score of a paid bounty.
    text = re.sub(
        r"\b(?:entry fee|registration fee|deposit|buy[- ]in|stake|fee)\b"
        r"\s*(?:is\s*)?[:=]?\s*(?:of\s*)?(?:\$|usd\s*)?[\d][\d.,]*"
        r"\s*(?:thousand|million|k|m)?\b"
        # Amount must sit directly before the fee word: "Prize $500.
        # Entry fee waived..." previously ate the $500 prize (the
        # trailing sentence dot was swallowed by [\d.,]*).
        r"|\$\s?[\d][\d,]*(?:\.\d+)?\s+(?:entry fee|registration fee|deposit|buy[- ]in|fee)\b"
        # "$10,000 in credits and $500 cash" headlined $10k: credits
        # are not cash prize (same money-out/not-cash logic as fees).
        r"|\$\s?[\d][\d.,]*\s*(?:thousand|million|k|m)?\s+(?:in\s+)?"
        r"(?:api\s+|platform\s+)?credits\b"
        r"|\b[\d][\d.,]*\s*(?:thousand|million|k|m)?\s*(?:usd|usdc|usdt)\s+"
        r"(?:in\s+)?(?:api\s+|platform\s+)?credits\b",
        " ", text, flags=re.I)
    amounts = []
    # Suffix in every position: "$1.5m" / "$1.5 million" / "1.5m USD" /
    # "USD 1.5m" all mean 1,500,000 (previously only "$1.5m" worked;
    # the rest read as 1.5 or no prize at all).
    _suf = r"(thousand|million|k|m)?"
    for m in re.finditer(rf"\$\s?([\d][\d.,]*)\s*{_suf}\b", text, re.I):
        token = m[1].rstrip(".,")
        if token:
            amounts.append(_amount(token, m[2]))
    for m in re.finditer(rf"\b(?:USD|USDC|USDT)\s?([\d][\d.,]*)\s*{_suf}\b", text, re.I):
        token = m[1].rstrip(".,")
        if token:
            amounts.append(_amount(token, m[2]))
    # "1,500 USD" / "125 USDC" (amount first) is as common as "USD 1,500".
    for m in re.finditer(rf"\b([\d][\d.,]*)\s*{_suf}\s*(?:USD|USDC|USDT|dollars?)\b", text, re.I):
        token = m[1].rstrip(".,")
        if token:
            amounts.append(_amount(token, m[2]))
    return max(amounts) if amounts else None


# --- eligibility flags -------------------------------------------------------
# (key, label, regex, hard_blocker, score_delta)
FLAG_RULES = [
    ("kyc", "KYC / identity verification mentioned",
     r"\b(kyc|identity verification|id verification|identity check|proof of identity|verify your identity|government[- ]issued id|passport required)\b", False, -25),
    ("deposit", "Deposit / entry fee / paid entry",
     # "Entry is not free" / "not free to enter" is paid entry stated
     # without the words fee/deposit; it previously scored GO.
     r"\b(deposit|entry fee|paid entry|registration fee|participation fee"
     r"|stake required|buy[- ]in|entry (?:is )?not free"
     r"|not free (?:entry|to enter)"
     # "Pay $10 to enter" / "entry costs $10" / "free entry for
     # students, $50 for others" all scored GO before.
     r"|pay\s+(?:\$|usd\s*)?[1-9][\d.,]*\s+to\s+(?:enter|participate|join)"
     r"|(?:entry|participation)\s+costs?\s+(?:\$|usd\s*)?[1-9]"
     r"|free entry for[^.]*\$\s?[1-9][\d.,]*\s+for others"
     # Hidden costs scored GO 90: "stake 10 USDT to enter" (only the
     # exact words "stake required" flagged), "winners pay a $20
     # processing fee", "gas fee required to mint entry NFT", and
     # "X Premium subscription required" — all need capital/a wallet.
     r"|stake\s+(?:\$|usd\s*)?[1-9][\d.,]*\s*(?:usdt|usdc|usd)?\s+to\s+"
     r"(?:enter|participate|join)"
     r"|winners?\s+(?:must\s+)?pay\s+(?:a\s+)?(?:\$|usd\s*)?[1-9][\d.,]*"
     r"\s+(?:processing\s+)?fee"
     r"|(?:processing|gas)\s+fee\s+(?:is\s+)?required"
     r"|gas\s+fee\s+to\s+(?:mint|enter)"
     r"|(?:paid\s+|premium\s+)?subscription\s+(?:is\s+)?required)\b",
     True, -30),
    ("payout_blocker", "Payout needs US bank account / US check address",
     # Scored GO 90: prize exists but cannot be cashed out from
     # Indonesia. Negations ("US bank account is not required") are
     # stripped via _req below.
     r"\b(?:must have|requires?|need)\s+(?:a\s+)?(?:us|u\.s\.)\s+bank\s+account"
     r"|(?:us|u\.s\.)\s+bank\s+account\s+(?:is\s+)?(?:required|only)"
     r"|bank\s+account\s+in\s+the\s+(?:us|u\.s\.|united\s+states)\s+"
     r"(?:is\s+)?required"
     r"|(?:check|cheque)\s+mailed\s+to\s+(?:a\s+)?(?:us|u\.s\.)\s+address"
     r"|paid\s+by\s+(?:check|cheque)\b[^.]*\b(?:us|u\.s\.|united\s+states)\b",
     True, -40),
    ("in_person", "In-person attendance / travel required",
     # Phone-only builder: "must attend final in person in Singapore"
     # and "travel to Berlin for the final is required" scored GO 90.
     # "may attend in person or join online" stays clean (no must).
     r"\b(?:must\s+attend|attendance\s+is\s+required|required\s+to\s+attend)"
     r"[^.]*\bin[- ]person\b"
     r"|\bin[- ]person\s+attendance\s+(?:is\s+)?required\b"
     r"|\b(?:must\s+travel|travel\s+to\s+[a-z]+(?:\s+[a-z]+)?\s+for\s+the\s+"
     r"(?:final|event|hackathon)\s+is\s+required|winners?\s+must\s+travel)\b",
     False, -35),
    ("team_required", "Team required (solo not allowed)",
     # "Teams of 2-4 required, solo entries not allowed" scored GO 90
     # for a solo builder. "Solo entries allowed" stays clean.
     r"\b(?:teams?\s+of\s+\d+\s*[-–]\s*\d+\s+(?:is\s+)?required"
     r"|team\s+(?:entry\s+)?(?:is\s+)?required"
     r"|(?:solo|individual)\s+entr(?:y|ies)\s+(?:is\s+|are\s+)?not\s+"
     r"(?:allowed|permitted|accepted)"
     r"|must\s+enter\s+as\s+a\s+team)\b", False, -35),
    ("student_only", "Students only",
     r"\b(students? only|student[- ]only|enrolled students|university students only|mahasiswa saja|only (?:for )?students|khusus mahasiswa|hanya untuk mahasiswa"
     # "must be a student" scored GO; (?!\s+or\b) keeps "student or
     # professional" open.
     r"|must be (?:a |an )?(?:enrolled )?students?(?!\s+or\b)"
     r"|currently enrolled (?:students?|in (?:a )?university|at (?:a )?university))\b", True, -40),
    ("us_only", "US / country-restricted (Indonesia may be excluded)",
     r"\b(?<!indonesia and )(?<!indonesia, )"
     r"(us[- ]only|u\.?s\.? residents only|united states only"
     r"|only (?:open )?to residents of(?!\s+indonesia\b)"
     r"|residents of (?!indonesia\b)(?:the )?[a-z]+ only"
     # Explicit Indonesia exclusion scored GO 90 before: "open
     # worldwide except Indonesia", "Indonesia is not eligible",
     # "not open to Indonesian residents".
     r"|(?:except|excluding|exclude[sd]?)\s+(?:residents of\s+)?indonesia(?:n)?\b"
     r"|indonesia(?:n)?\s+(?:residents\s+)?(?:is\s+|are\s+)?"
     r"(?:not eligible|ineligible|excluded|cannot (?:enter|participate|join))"
     r"|not\s+(?:open|available|eligible)\s+(?:to|for)\s+"
     r"(?:residents of\s+)?indonesia(?:n)?\b"
     # "Open to US and Canada only" / "Only open to Canada" / "Must
     # reside in the United States" all scored GO 90 before.
     r"|(?<!indonesia and )(?<!indonesia, )"
     r"(?:us|u\.s\.|usa|united states|canada|uk|united kingdom|australia"
     r"|india|philippines|singapore|vietnam|nigeria|kenya|brazil|germany"
     r"|france|japan|south korea)(?:\s+and\s+(?!indonesia\b)[a-z]+)?\s+only\b"
     r"|only open to (?:the\s+)?(?!indonesia\b|everyone\b|all\b)"
     r"(?:us|u\.s\.|usa|united states|canada|uk|united kingdom|australia"
     r"|india|philippines|singapore|vietnam|nigeria|kenya|brazil|germany"
     r"|france|japan|south korea|europe|eu)\b"
     r"|must (?:reside|live|be (?:a )?resident) in (?!indonesia\b)"
     r"(?:the\s+)?[a-z]+)", True, -40),
    ("pc_required", "PC / laptop / desktop app required",
     r"\b(desktop app|windows pc|macos app|laptop required|pc required|desktop required"
     # "A laptop is required" / "requires a computer" scored GO.
     r"|(?:laptop|pc|desktop(?: computer)?|computer) is required"
     r"|requires? (?:a )?(?:laptop|pc|desktop|computer))\b", False, -25),
    ("iphone", "iPhone / iMessage required",
     r"\b(imessage|iphone required|ios device required|apple id required)\b", False, -25),
    ("wallet_sign", "Wallet connect / signing required",
     r"\b(connect (your )?wallet|wallet signature|sign (the )?transaction|wallet connection)\b", False, -10),
    ("free_entry", "Free entry stated",
     r"\b(free entry|free to enter|no entry fee|gratis|no cost to enter|entry is free|free of charge)\b", False, +10),
    ("no_kyc", "No KYC stated",
     r"\b(no kyc|without kyc|tanpa kyc|kyc[- ]free|kyc (?:is )?not required|identity verification (?:is )?not required)\b", False, +8),
    ("online", "Online / remote",
     r"\b(online|remote|virtual|daring)\b", False, +5),
    ("crypto_payout", "Crypto payout mentioned",
     r"\b(usdt|usdc|crypto payout|paid in crypto|solana|ethereum|bitcoin)\b", False, +8),
    ("paypal", "PayPal payout mentioned",
     r"\bpaypal\b", False, +3),
    ("credits_only", "Prize is credits, not cash",
     r"\b(credits only|api credits|platform credits|token factory credits)\b", False, -15),
]


@dataclass
class Report:
    title: str
    deadline_wib: str | None
    deadline_raw: str | None
    tz_assumed_wib: bool
    days_left: float | None
    prize_usd: float | None
    score: int
    verdict: str  # GO / MAYBE / NO-GO
    reasons: list[str] = field(default_factory=list)
    flags: list[dict] = field(default_factory=list)
    checklist: list[dict] = field(default_factory=list)


def analyze(text: str, title: str = "Bounty", now: datetime | None = None) -> Report:
    now = now or datetime.now(WIB)
    score, reasons, flags = 50, [], []
    hard_block = False

    dl = pick_deadline(text, now)
    days_left = None
    if dl:
        raw_days = (dl.dt_wib - now).total_seconds() / 86400
        days_left = round(raw_days, 2)
        # Compare unrounded: a deadline 5 minutes past rounds to -0.0,
        # which is not < 0 and previously scored GO instead of NO-GO.
        if raw_days < 0:
            hard_block = True
            reasons.append(f"Deadline already passed ({dl.iso_wib})")
        elif raw_days < 1:
            score -= 15; reasons.append(f"Less than 1 day left ({days_left}d) — rush risk")
        elif raw_days < 3:
            score += 5; reasons.append(f"{days_left} days left — tight but doable")
        else:
            score += 10; reasons.append(f"{days_left} days left — comfortable runway")
        if dl.time_assumed:
            reasons.append("Date only in text — assumed 23:59 WIB, verify exact time/timezone on official page")
        elif dl.tz_assumed:
            reasons.append("No timezone in text — assumed WIB, verify on official page")
    else:
        score -= 10
        reasons.append("No deadline found in text — verify on official page")

    prize = extract_prize_usd(text)
    if prize is None:
        score -= 5; reasons.append("No $ prize found in text")
    elif prize >= 500:
        score += 20; reasons.append(f"Prize headline ${prize:,.0f} — worth real effort")
    elif prize >= 100:
        score += 12; reasons.append(f"Prize headline ${prize:,.0f}")
    elif prize >= 20:
        score += 6; reasons.append(f"Prize headline ${prize:,.0f} — small but fine")
    elif prize >= 5:
        reasons.append(f"Prize headline ${prize:,.0f} — receh, only if effort is tiny")
    else:
        score -= 10; reasons.append(f"Prize headline ${prize:,.0f} — too small alone")

    # Negated requirements must not trigger penalties: "no deposit
    # required" is good news, not a hard NO-GO. Strip negated phrases
    # for penalty/hard rules; bonus rules (free entry, no KYC) still
    # read the original text. A separate positive mention elsewhere
    # ("deposit required for teams") survives the strip and still flags.
    _req = (r"deposit|entry fee|registration fee|participation fee|kyc|"
            r"identity verification|id verification|identity check|"
            r"proof of identity|"
            r"passport(?: required)?|government[- ]issued id|iphone(?: required)?|"
            r"imessage|desktop app|laptop(?: required)?|pc(?: required)?|"
            # "No stake required" was a hard NO-GO; same for the new
            # hidden-cost / payout phrases when explicitly negated.
            r"stake(?: required)?|processing fee|gas fee|subscription|"
            r"(?:us|u\.s\.) bank account|"
            r"students?[- ]only|us[- ]only|u\.s\. residents only|credits only")
    negated = re.sub(
        # "no deposit or entry fee" / "without deposit or KYC" /
        # "not students only" / "no passport required": one negation
        # covering a coordinated list must strip every item in it.
        rf"\b(no|without|tanpa|not|never)\s+(a\s+|an\s+|the\s+)?({_req})"
        rf"(\s+(or|and|dan|atau)\s+(a\s+|an\s+|the\s+)?({_req}))*"
        r"(\s+(is\s+)?(required|needed|necessary))?\b"
        # "KYC is not required" / "desktop app not required" /
        # "KYC will not be required" / "deposit isn't needed"
        rf"|\b({_req})\s+(is\s+not|isn't|will\s+not\s+be|not)\s+"
        r"(required|needed|necessary)\b"
        r"|\b(deposit|kyc)[- ]free\b"
        # "Entry fee $0" / "$0 entry fee" / "deposit: none" is free
        # entry, not a hard NO-GO. (?!\s+for\b) keeps "$0 for students,
        # $50 for others" flagged via the surviving fee mention... the
        # keyword itself is consumed there, so only strip plain $0.
        r"|\b(entry fee|registration fee|deposit|buy[- ]in)\s*(?:is\s*)?[:=]?\s*"
        r"(?:\$|usd\s*)?0+(?:[.,]0+)?\b(?!\s+for\b)"
        r"|\$\s?0+(?:[.,]0+)?\s+(?:entry fee|registration fee|deposit)\b(?!\s+for\b)"
        r"|\b(?:entry fee|registration fee|deposit)\s*[:=]\s*(?:none|free|gratis|nihil)\b"
        # "Entry fee waived" was a hard NO-GO. But "waived for early
        # birds, otherwise $25" is still paid entry for everyone else.
        r"|\b(?:entry fee|registration fee|deposit)\s+(?:is\s+)?waived\b"
        r"(?![^.]*\b(?:otherwise|else)\b)"
        # "not only students" invites everyone, not a student block
        r"|\bnot only (?:for )?students\b"
        # "do not connect your wallet" is a warning, not a requirement
        r"|\b(do not|don't|never|no need to)\s+"
        r"(connect (your )?wallet|sign (the )?transaction)\b",
        " ", text, flags=re.I)
    # Bonus flags must not fire on their own negation either:
    # "not free entry", "not online", "crypto payout not available".
    bonus_text = re.sub(
        r"\b(not|no|never)\s+(free entry|free to enter|online|remote|virtual|"
        r"crypto payout|paypal)\b"
        r"|\bfree entry\s+(?:is\s+)?(?:not\s+(?:available|offered)|unavailable)\b"
        r"|\b(crypto payout|paypal|usdt|usdc)\s+(is\s+)?not\s+"
        r"(available|accepted|supported)\b",
        " ", text, flags=re.I)
    for key, label, pat, hard, delta in FLAG_RULES:
        haystack = bonus_text if delta > 0 else negated
        if re.search(pat, haystack, re.I):
            flags.append({"key": key, "label": label, "hard_blocker": hard, "delta": delta})
            score += delta
            reasons.append(f"{label} ({delta:+d})")
            if hard:
                hard_block = True

    score = max(0, min(100, score))
    verdict = "NO-GO" if hard_block or score < 45 else ("GO" if score >= 65 else "MAYBE")

    flag_keys = {f["key"] for f in flags}
    checklist = [
        {"item": "Confirm deadline + timezone on the official page", "status": "check"},
        {"item": "Confirm Indonesia is eligible (not country-restricted)",
         "status": "blocker" if "us_only" in flag_keys else "check"},
        {"item": "Confirm free entry — no deposit / entry fee",
         "status": "blocker" if "deposit" in flag_keys else "check"},
        {"item": "KYC: ask permission first, never submit ID silently",
         "status": "blocker" if "kyc" in flag_keys else "check"},
        {"item": "Confirm payout method works from Indonesia (crypto/PayPal/bank) + minimum",
         "status": "blocker" if "payout_blocker" in flag_keys else "check"},
        {"item": "Confirm it can be done phone-only / web-based (no PC, no iPhone)",
         "status": "blocker" if flag_keys & {"pc_required", "iphone",
                                             "in_person", "team_required"}
         else "check"},
        {"item": "Note exact submission format (link, repo, video) and where to submit",
         "status": "check"},
        {"item": "Set a reminder 1 day + 1 hour before deadline (.ics)", "status": "check"},
    ]

    return Report(
        title=title,
        deadline_wib=dl.iso_wib if dl else None,
        deadline_raw=dl.raw if dl else None,
        tz_assumed_wib=bool(dl and dl.tz_assumed),
        days_left=days_left, prize_usd=prize, score=score, verdict=verdict,
        reasons=reasons, flags=flags, checklist=checklist,
    )


def make_ics(report: Report, text: str, now: datetime | None = None) -> str | None:
    """Calendar file with the deadline + 1-day and 1-hour reminders."""
    dl = pick_deadline(text, now)
    if not dl:
        return None
    utc = dl.dt_wib.astimezone(timezone.utc)
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    # Normalise CR first: a bare \r in the title would otherwise break
    # out of the SUMMARY/DESCRIPTION line and inject a fake .ics field.
    esc = lambda s: (s.replace("\r\n", "\n").replace("\r", "\n")
                     .replace("\\", "\\\\").replace(";", "\\;")
                     .replace(",", "\\,").replace("\n", "\\n"))
    desc = esc(f"{report.title} — verdict {report.verdict} ({report.score}/100). "
               f"Deadline {report.deadline_wib}. Verify on the official page before submitting.")
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//BountyFit//EN",
        "BEGIN:VEVENT",
        f"UID:bountyfit-{utc.strftime('%Y%m%dT%H%M%S')}@local",
        f"DTSTAMP:{stamp.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART:{utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTEND:{(utc + timedelta(minutes=30)).strftime('%Y%m%dT%H%M%SZ')}",
        f"SUMMARY:{esc('Deadline: ' + report.title)}",
        f"DESCRIPTION:{desc}",
        "BEGIN:VALARM", "TRIGGER:-P1D", "ACTION:DISPLAY",
        f"DESCRIPTION:{esc('1 day left: ' + report.title)}", "END:VALARM",
        "BEGIN:VALARM", "TRIGGER:-PT1H", "ACTION:DISPLAY",
        f"DESCRIPTION:{esc('1 hour left: ' + report.title)}", "END:VALARM",
        "END:VEVENT", "END:VCALENDAR", "",
    ]
    return "\r\n".join(lines)


def format_report(r: Report) -> str:
    out = [f"🏆 {r.title}", f"Verdict: {r.verdict}  (score {r.score}/100)"]
    if r.deadline_wib:
        out.append(f"Deadline: {r.deadline_wib}"
                   + (f"  ({r.days_left} days left)" if r.days_left is not None else "")
                   + (f'  [from: "{r.deadline_raw}"]' if r.deadline_raw else ""))
    else:
        out.append("Deadline: not found in text — check official page")
    if r.prize_usd is not None:
        out.append(f"Prize headline: ${r.prize_usd:,.0f} (per-place may be smaller)")
    out += ["", "Why:"]
    out += [f"  - {x}" for x in r.reasons]
    out += ["", "Checklist:"]
    icon = {"check": "☐", "blocker": "⛔"}
    out += [f"  {icon.get(c['status'], '☐')} {c['item']}" for c in r.checklist]
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="BountyFit GO/NO-GO checker")
    ap.add_argument("text", nargs="?", help="bounty text (or use --file)")
    ap.add_argument("--file", help="read bounty text from file")
    ap.add_argument("--title", default="Bounty")
    ap.add_argument("--ics", help="also write an .ics calendar file here")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    text = Path(a.file).read_text(encoding="utf-8") if a.file else (a.text or sys.stdin.read())
    if not text.strip():
        ap.error("no bounty text given")
    r = analyze(text, title=a.title)
    print(json.dumps(asdict(r), indent=2, ensure_ascii=False) if a.json else format_report(r))
    if a.ics:
        ics = make_ics(r, text)
        if ics:
            Path(a.ics).write_text(ics, encoding="utf-8", newline="")
            print(f"\n📅 Wrote {a.ics}", file=sys.stderr)
        else:
            print("\n⚠️ No deadline found — .ics not written", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
