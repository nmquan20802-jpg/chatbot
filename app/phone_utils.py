"""Vietnamese phone number and VND currency extraction utilities."""

import re
from typing import List, Optional, Tuple

# Matches Vietnamese mobile & landline formats including spaces, dots, dashes, +84/84 prefix
_VN_PHONE_CANDIDATE_RE = re.compile(
    r"(?<!\d)(?:\+?84[\s.\-]?|0)(?:3|5|7|8|9)(?:[\s.\-]?\d){8}(?!\d)"
)

# Common VND price patterns in Vietnamese chat:
# 1tr2, 1.2tr, 1,5 triệu, 950k, 950 nghìn, 1.250.000đ, 1,250,000 vnd, 850000
_PRICE_TR_SHORT_RE = re.compile(
    r"(?<!\d)(\d{1,3})\s*(?:tr|triệu|trieu|củ|cu)\s*(\d{1,3})?(?!\d)",
    re.IGNORECASE,
)
_PRICE_TR_DECIMAL_RE = re.compile(
    r"(?<!\d)(\d{1,3}[.,]\d{1,2})\s*(?:tr|triệu|trieu|củ|cu)(?!\d)",
    re.IGNORECASE,
)
_PRICE_K_RE = re.compile(
    r"(?<!\d)(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:k|ngàn|ngan|nghìn|nghin|cành|canh|lít|lit)(?!\w)",
    re.IGNORECASE,
)
_PRICE_FULL_RE = re.compile(
    r"(?<!\d)(\d{1,3}(?:[.,]\d{3})+|\d{5,9})\s*(?:đ|d|đồng|dong|vnd|vnđ)?(?!\d)",
    re.IGNORECASE,
)


def normalize_vn_phone(raw: str) -> Optional[str]:
    """Normalize a Vietnamese phone string to 10-digit 0xxxxxxxxx format."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("84") and len(digits) == 11:
        digits = "0" + digits[2:]
    if len(digits) == 10 and digits[0] == "0" and digits[1] in {"3", "5", "7", "8", "9"}:
        return digits
    return None


def extract_vn_phones(text: str) -> List[str]:
    """Extract unique normalized Vietnamese mobile phone numbers from text."""
    if not text:
        return []
    found: List[str] = []
    seen = set()
    for match in _VN_PHONE_CANDIDATE_RE.finditer(text):
        norm = normalize_vn_phone(match.group(0))
        if norm and norm not in seen:
            seen.add(norm)
            found.append(norm)
    return found


def extract_vnd_prices(text: str) -> List[Tuple[int, str]]:
    """Extract likely VND price amounts from Vietnamese chat text.

    Returns list of (amount_vnd, raw_match). Filters out phone numbers and tiny numbers.
    """
    if not text:
        return []
    # Remove phone numbers first so 0912345678 isn't parsed as a price
    cleaned = _VN_PHONE_CANDIDATE_RE.sub(" ", text)
    results: List[Tuple[int, str]] = []
    used_spans: List[Tuple[int, int]] = []

    def overlaps(s: int, e: int) -> bool:
        return any(not (e <= us or s >= ue) for us, ue in used_spans)

    # 1. Decimal million: 1.5tr, 2,2 triệu
    for m in _PRICE_TR_DECIMAL_RE.finditer(cleaned):
        if overlaps(m.start(), m.end()):
            continue
        val = float(m.group(1).replace(",", "."))
        amount = int(round(val * 1_000_000))
        if 10_000 <= amount <= 5_000_000_000:
            results.append((amount, m.group(0).strip()))
            used_spans.append((m.start(), m.end()))

    # 2. Short million: 1tr2 -> 1_200_000, 1tr250 -> 1_250_000, 2tr -> 2_000_000
    for m in _PRICE_TR_SHORT_RE.finditer(cleaned):
        if overlaps(m.start(), m.end()):
            continue
        whole = int(m.group(1))
        frac_str = m.group(2)
        if frac_str:
            if len(frac_str) == 1:
                frac = int(frac_str) * 100_000
            elif len(frac_str) == 2:
                frac = int(frac_str) * 10_000
            else:
                frac = int(frac_str) * 1_000
        else:
            frac = 0
        amount = whole * 1_000_000 + frac
        if 10_000 <= amount <= 5_000_000_000:
            results.append((amount, m.group(0).strip()))
            used_spans.append((m.start(), m.end()))

    # 3. Thousands: 950k, 1200k, 5 lít
    for m in _PRICE_K_RE.finditer(cleaned):
        if overlaps(m.start(), m.end()):
            continue
        raw_token = m.group(0).strip()
        num = float(m.group(1).replace(",", "."))
        if any(unit in raw_token.lower() for unit in ("lít", "lit")):
            amount = int(round(num * 100_000))
        else:
            amount = int(round(num * 1_000))
        if 10_000 <= amount <= 500_000_000:
            results.append((amount, raw_token))
            used_spans.append((m.start(), m.end()))

    # 4. Full formatted numbers: 1.250.000đ, 950.000, 1200000
    for m in _PRICE_FULL_RE.finditer(cleaned):
        if overlaps(m.start(), m.end()):
            continue
        raw_num = m.group(1).replace(".", "").replace(",", "")
        if raw_num.startswith("0"):
            continue
        try:
            amount = int(raw_num)
        except ValueError:
            continue
        # Only treat plain numbers as prices if they look like real VND amounts (>= 10,000 and ends in 000 or has currency suffix)
        has_currency = m.group(0).strip() != m.group(1)
        if 10_000 <= amount <= 5_000_000_000 and (has_currency or amount % 1000 == 0):
            results.append((amount, m.group(0).strip()))
            used_spans.append((m.start(), m.end()))

    return results


def format_vnd(amount: Optional[int]) -> str:
    if amount is None:
        return "Chưa chốt"
    return f"{int(amount):,}".replace(",", ".") + "đ"
