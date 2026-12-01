"""Deterministic legal name, DBA, street address, and ZIP normalization helpers."""

from __future__ import annotations

import hashlib
import re

_DBA_SPLIT_RE = re.compile(r"\b(?:D\s*/?\s*B\s*/?\s*A|DOING\s+BUSINESS\s+AS)\b", re.IGNORECASE)
_PUNCT_RE = re.compile(r"[^A-Z0-9\s]")
_WHITESPACE_RE = re.compile(r"\s+")

_LEGAL_SUFFIXES = (
    "LIMITED LIABILITY COMPANY",
    "LIMITED PARTNERSHIP",
    "PROFESSIONAL LIMITED LIABILITY COMPANY",
    "INCORPORATED",
    "CORPORATION",
    "LIMITED",
    "COMPANY",
    "HOLDINGS",
    "ENTERPRISES",
    "PARTNERS",
    "GROUP",
    "OF TEXAS",
    "TEXAS",
    "PLLC",
    "L L C",
    "LLC",
    "L P",
    "LP",
    "LLP",
    "INC",
    "CORP",
    "LTD",
    "PC",
    "PA",
    "CO",
    "TX",
)

_TRADE_STOPWORDS = {
    "PLUMBING",
    "HEATING",
    "AIR",
    "CONDITIONING",
    "HVAC",
    "MECHANICAL",
    "SERVICES",
    "SERVICE",
    "CONTRACTORS",
    "CONTRACTOR",
    "CONTRACTING",
    "SOLUTIONS",
    "SYSTEMS",
    "REPAIR",
    "COOLING",
    "AC",
    "A C",
    "AND",
    "THE",
    "OF",
    "INC",
    "LLC",
    "CORP",
    "CO",
}

_STREET_TOKEN_MAP = {
    "STREET": "ST",
    "STR": "ST",
    "ROAD": "RD",
    "AVENUE": "AVE",
    "AVE.": "AVE",
    "BOULEVARD": "BLVD",
    "DRIVE": "DR",
    "LANE": "LN",
    "COURT": "CT",
    "CIRCLE": "CIR",
    "PARKWAY": "PKWY",
    "HIGHWAY": "HWY",
    "FREEWAY": "FWY",
    "EXPRESSWAY": "EXPY",
    "PLACE": "PL",
    "TERRACE": "TER",
    "TRAIL": "TRL",
    "SQUARE": "SQ",
    "SUITE": "STE",
    "UNIT": "STE",
    "APT": "STE",
    "APARTMENT": "STE",
    "BUILDING": "BLDG",
    "FLOOR": "FL",
    "NORTH": "N",
    "SOUTH": "S",
    "EAST": "E",
    "WEST": "W",
    "NORTHEAST": "NE",
    "NORTHWEST": "NW",
    "SOUTHEAST": "SE",
    "SOUTHWEST": "SW",
    "FARM TO MARKET": "FM",
    "RANCH ROAD": "RR",
}

_PO_BOX_RE = re.compile(r"\bP\s*O\s*BOX\s+(\d+)\b")
_LEADING_NUM_RE = re.compile(r"^(\d+[A-Z]?)\b")


def split_dba(raw_name: str | None) -> tuple[str, str | None]:
    """Split a raw business name into (legal_part, dba_part) if a DBA marker is present."""
    if not raw_name:
        return "", None
    text = raw_name.strip()
    parts = _DBA_SPLIT_RE.split(text, maxsplit=1)
    if len(parts) == 2:
        legal = parts[0].strip(" -/,.")
        dba = parts[1].strip(" -/,.")
        return (legal or text), (dba or None)
    return text, None


def _strip_legal_suffixes(text: str) -> str:
    """Recursively strip trailing corporate/state designators."""
    tokens = text.split()
    changed = True
    while tokens and changed:
        changed = False
        joined = " ".join(tokens)
        for suffix in _LEGAL_SUFFIXES:
            suffix_tokens = suffix.split()
            if len(tokens) > len(suffix_tokens) and tokens[-len(suffix_tokens) :] == suffix_tokens:
                tokens = tokens[: -len(suffix_tokens)]
                changed = True
                break
            if joined == suffix:
                break
    return " ".join(tokens)


def normalize_legal_name(raw_name: str | None) -> str:
    """Normalize a legal business name for deterministic matching."""
    if not raw_name:
        return ""
    legal_part, _ = split_dba(raw_name)
    text = legal_part.upper().replace("'", "").replace("\u2019", "").replace("&", " AND ")
    text = _PUNCT_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return _strip_legal_suffixes(text)


def normalize_dba_name(raw_name: str | None) -> str | None:
    """Extract and normalize the DBA component of a name, if present."""
    if not raw_name:
        return None
    _, dba = split_dba(raw_name)
    if not dba:
        return None
    text = dba.upper().replace("'", "").replace("\u2019", "").replace("&", " AND ")
    text = _PUNCT_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    cleaned = _strip_legal_suffixes(text)
    return cleaned or None


def normalize_core_name(norm_name: str | None) -> str:
    """Strip common HVAC/Plumbing trade words to expose the distinctive brand stem."""
    if not norm_name:
        return ""
    tokens = [t for t in norm_name.split() if t not in _TRADE_STOPWORDS]
    return " ".join(tokens) if tokens else norm_name


def normalize_address(raw_address: str | None) -> tuple[str, str | None]:
    """Normalize a US street address and extract the street number (or PO Box key)."""
    if not raw_address:
        return "", None
    text = raw_address.upper()
    text = _PUNCT_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if not text:
        return "", None

    # Standardize multi-word highway terms first
    text = text.replace("FARM TO MARKET", "FM").replace("RANCH ROAD", "RR")
    po_match = _PO_BOX_RE.search(text)
    if po_match:
        po_num = po_match.group(1)
        return f"PO BOX {po_num}", f"POBOX:{po_num}"

    tokens = [_STREET_TOKEN_MAP.get(tok, tok) for tok in text.split()]
    normalized = " ".join(tokens)
    num_match = _LEADING_NUM_RE.match(normalized)
    street_num = num_match.group(1) if num_match else None
    return normalized, street_num


def normalize_zip5(raw_zip: str | int | None) -> str | None:
    """Return 5-digit ZIP prefix or None."""
    if raw_zip is None:
        return None
    digits = re.sub(r"\D", "", str(raw_zip).strip())
    if len(digits) < 5:
        return None
    return digits[:5]


def normalize_city(raw_city: str | None) -> str:
    """Normalize city name for blocking."""
    if not raw_city:
        return ""
    text = _PUNCT_RE.sub(" ", raw_city.upper())
    return _WHITESPACE_RE.sub(" ", text).strip()


def compute_entity_id(state: str, norm_name: str, zip5: str | None) -> str:
    """Generate a deterministic canonical entity ID."""
    seed = f"{state.upper().strip()}|{norm_name.strip()}|{(zip5 or '').strip()}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
    return f"ent_{digest}"
