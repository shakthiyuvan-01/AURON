"""Compares the name someone asked for with the name of the conversation that opened."""
from __future__ import annotations

import re
import unicodedata

EXACT, PARTIAL, DIFFERENT = "exact", "partial", "different"
_ACCENTED = ("LATIN", "GREEK", "CYRILLIC")
_NUMBER = re.compile(r"^\+?[\d\s\-().\u00a0\u2010-\u2015]{7,}$")
_SAME_NUMBER_FROM = 9                       # digits that must agree when only one has the country code


def words(text: str) -> tuple[str, ...]:
    """The words of a name, without case, accents, emoji or invisible direction marks.

    Accents go only where a letter without one is a common way to type it (José, Şule).
    The vowel signs of Hindi, Tamil or Thai are marks too, but they make other names.
    """
    out, base = [], ""
    for char in unicodedata.normalize("NFKD", str(text or "").casefold()):
        kind = unicodedata.category(char)
        if kind[0] == "M":
            if base and not unicodedata.name(base, "").startswith(_ACCENTED):
                out.append(char)
        elif kind[0] in "LN":
            base = char
            out.append("i" if char == "ı" else char)
        elif kind != "Cf":                  # direction marks and joiners split nothing
            base = ""
            out.append(" ")
    return tuple(unicodedata.normalize("NFC", "".join(out)).split())


def digits(text: str) -> str:
    """The digits of a phone number, or "" when the text is not one."""
    text = "".join(c for c in str(text or "") if unicodedata.category(c) != "Cf").strip()
    return re.sub(r"\D", "", text) if _NUMBER.match(text) else ""


def same_number(one: str, other: str) -> bool:
    a, b = sorted((digits(one).lstrip("0"), digits(other).lstrip("0")), key=len)
    return bool(a) and (a == b or (len(a) >= _SAME_NUMBER_FROM and b.endswith(a)))


def compare(asked: str, shown: str) -> str:
    """EXACT, PARTIAL ("Yusuf" and "Yusuf Demir") or DIFFERENT."""
    if str(asked or "").strip() and str(asked).strip() == str(shown or "").strip():
        return EXACT                        # also a name of nothing but emoji
    if digits(asked):
        return EXACT if same_number(asked, shown) else DIFFERENT
    want, have = words(asked), words(shown)
    if not want or not have:
        return DIFFERENT
    if want == have or "".join(want) == "".join(have):
        return EXACT
    return PARTIAL if set(want) <= set(have) else DIFFERENT


def begins_with(shown: str, asked: str) -> bool:
    """"Yusuf Demir" begins with "Yusuf". "Ahmed's Mum" does not begin with "Mum"."""
    want = words(asked)
    return bool(want) and words(shown)[:len(want)] == want
