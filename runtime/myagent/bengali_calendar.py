"""Deterministic Bengali (Bangla) calendar conversion (v13.26.9).

The owner's questions kept dying on web search: "আজকে বাংলায় কত তারিখ?"
depends only on the Gregorian date — the Bangladeshi Bengali calendar is
fully algorithmic (Pohela Boishakh = 14 April; fixed month lengths;
Falgun gets a 30th day exactly when the February it spans is a leap
February). Computing it locally means the answer is instant, exact and
offline — no search, no guessing, no "সিস্টেমে আপডেট করা নেই".
"""
from __future__ import annotations

from datetime import date, datetime

#: (English, বাংলা) month names in calendar order.
_MONTHS = [
    ("Boishakh", "বৈশাখ"), ("Joishtho", "জ্যৈষ্ঠ"), ("Asharh", "আষাঢ়"),
    ("Srabon", "শ্রাবণ"), ("Bhadro", "ভাদ্র"), ("Ashwin", "আশ্বিন"),
    ("Kartik", "কার্তিক"), ("Ogrohayon", "অগ্রহায়ণ"), ("Poush", "পৌষ"),
    ("Magh", "মাঘ"), ("Falgun", "ফাল্গুন"), ("Choitro", "চৈত্র"),
]
# Bangladeshi calendar lengths. Poush is 31 (15 Dec–14 Jan; 16 Dec = 2
# Poush, Falgun starts 14 Feb so 21 Feb = 8 Falgun) and Magh 30 — with
# Falgun 29/30 (leap) the year sums to exactly 365/366 against the fixed
# 14 April Pohela Boishakh.
_BASE_LENGTHS = [31, 31, 31, 31, 31, 30, 30, 30, 31, 30, 29, 30]
_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def bengali_date(moment) -> tuple[int, str, str, int]:
    """(day, month English, month বাংলা, Bengali year) for a date/datetime."""
    d = moment.date() if isinstance(moment, datetime) else moment
    if d >= date(d.year, 4, 14):
        by = d.year - 593
        start = date(d.year, 4, 14)
    else:
        by = d.year - 594
        start = date(d.year - 1, 4, 14)
    lengths = list(_BASE_LENGTHS)
    # Falgun of Bengali year `by` spans Feb–Mar of Gregorian year by+594;
    # it has 30 days exactly when that February is a leap February.
    if _is_leap(by + 594):
        lengths[10] = 30
    offset = (d - start).days
    for (en, bn), length in zip(_MONTHS, lengths):
        if offset < length:
            return offset + 1, en, bn, by
        offset -= length
    raise AssertionError("date outside Bengali year")  # unreachable by construction


def bengali_digits(text: str) -> str:
    return text.translate(_BN_DIGITS)


def bengali_date_text(moment) -> str:
    """e.g. '১৩ পৌষ ১৪৩৩ বঙ্গাব্দ (13 Poush 1433)'."""
    day, en, bn, year = bengali_date(moment)
    return (f"{bengali_digits(str(day))} {bn} {bengali_digits(str(year))} "
            f"বঙ্গাব্দ ({day} {en} {year})")
