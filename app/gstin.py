"""GSTIN format and check-digit validation (the published mod-36 algorithm used by the GST system).

A GSTIN is 15 characters: 2-digit state code, 10-character PAN, entity number, 'Z', and a check character.
"""

from __future__ import annotations

import re

CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
PATTERN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
FIND = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")

STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka", "30": "Goa",
    "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman and Nicobar Islands",
    "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}


def check_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        product = CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return CHARS[(36 - total % 36) % 36]


def validate(gstin: str) -> tuple[bool, str]:
    """(valid, reason). The reason is written for the person reviewing the document."""
    g = (gstin or "").strip().upper().replace(" ", "")
    if not g:
        return False, "missing"
    if len(g) != 15 or not PATTERN.match(g):
        return False, "not in GSTIN format (2 digits, 10-character PAN, entity number, Z, check character)"
    if g[:2] not in STATES:
        return False, f"state code {g[:2]} does not exist"
    expected = check_char(g[:14])
    if g[14] != expected:
        return False, f"check character is {g[14]} but should be {expected}, so a character was probably misread or mistyped"
    return True, f"valid, registered in {STATES[g[:2]]}"


def state_of(gstin: str) -> str | None:
    g = (gstin or "").strip().upper()
    return g[:2] if len(g) >= 2 and g[:2] in STATES else None
