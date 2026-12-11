"""
Reading and writing Rupiah amounts.

Receipts write the same number many ways: "45,500", "45.500", "Rp 45.500",
"45 500", "45,500.00", "@12.000", "(2,000)", "-2,045". Indonesian receipts
use "." for thousands and "," for decimals, English-style ones the reverse,
and both appear in the same dataset.
"""

import re

_THOUSANDS_GROUP = re.compile(r"^\d{1,3}([.,\s]\d{3})+$")


def parse_amount(text) -> int | None:
    """Parse a written amount into whole Rupiah. None if there is no number."""
    if text is None:
        return None
    if isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return round(text)

    s = str(text).strip()
    negative = s.startswith("-") or s.endswith("-") or (s.startswith("(") and s.endswith(")"))
    # keep only digits and separators
    s = re.sub(r"[^\d.,\s]", "", s)
    s = re.sub(r"\s+", " ", s).strip(" .,")   # "Rp. 35.000" leaves a leading "."
    if not re.search(r"\d", s):
        return None

    # A trailing ".73" / ",00" (one or two digits) is cents: round it away.
    cents = 0
    m = re.match(r"^(.*\d)[.,](\d{1,2})$", s)
    if m and not _THOUSANDS_GROUP.match(s):
        s, cents = m.group(1), int(m.group(2).ljust(2, "0"))

    if _THOUSANDS_GROUP.match(s):
        digits = re.sub(r"[.,\s]", "", s)
    else:
        # Ambiguous leftovers like "1.5" or "12 345 6": take the digits before
        # the first separator that isn't followed by exactly three digits.
        digits = re.sub(r"[.,\s]", "", s) if re.fullmatch(r"\d+", s.replace(" ", "")) else re.split(r"[.,]", s)[0]
        digits = digits.replace(" ", "")
    if not digits:
        return None
    value = int(digits) + (1 if cents >= 50 else 0)
    return -value if negative else value


def parse_quantity(text) -> float | None:
    """Quantities: "1", "1X", "1.00", "2 x", ".5". Decimal point or comma both mean decimals."""
    if text is None or isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return float(text)
    s = re.sub(r"[^\d.,]", "", str(text)).replace(",", ".")
    if not s or s == ".":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def format_rupiah(value: int | None) -> str:
    """45500 -> "Rp 45.500" (Indonesian style)."""
    if value is None:
        return ""
    sign = "-" if value < 0 else ""
    return f"{sign}Rp {abs(value):,}".replace(",", ".")
