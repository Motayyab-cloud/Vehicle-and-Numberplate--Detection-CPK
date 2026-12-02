"""Plate text keys used for storage and search.

  plate_norm  - A-Z0-9 only, upper case            ("bka-492" -> "BKA492")
  plate_fuzzy - plate_norm with common OCR confusions folded together
                (O/Q/D -> 0, I/L -> 1, Z -> 2, S -> 5, G -> 6, B -> 8), so a search for
                "8KA492" finds a plate read as "BKA 492" and vice versa.
"""
from __future__ import annotations

import re

# Common OCR confusions on Pakistani plates (model.md correction table).
_CONFUSE = str.maketrans({"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1",
                          "Z": "2", "S": "5", "B": "8", "G": "6"})


def normalize_plate(text: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def fuzzy_key(text: str | None) -> str:
    return normalize_plate(text).translate(_CONFUSE)
