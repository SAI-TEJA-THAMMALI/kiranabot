"""Conservative, deterministic classification of amendment operations."""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Tuple


OPERATION_PATTERNS: Dict[str, re.Pattern[str]] = {
    "REPEAL": re.compile(
        r"\b(?:repealed|stand\s+repealed|is\s+hereby\s+repealed)\b",
        re.IGNORECASE,
    ),
    "SUBSTITUTE": re.compile(
        r"\b(?:substitut(?:e|ed|ing)|in\s+place\s+of\s+the\s+existing\s+provision)",
        re.IGNORECASE,
    ),
    "OMIT": re.compile(
        r"\b(?:omit(?:ted|ting)?|shall\s+be\s+omitted)\b",
        re.IGNORECASE,
    ),
    "INSERT": re.compile(
        r"\b(?:insert(?:ed|ing)?|added\s+vide|shall\s+be\s+inserted)\b",
        re.IGNORECASE,
    ),
    "AMEND": re.compile(
        r"\b(?:amended\s+vide|shall\s+be\s+(?:added|inserted)\s+(?:after|before)"
        r"|words\s+[^\n]*shall\s+be\s+replaced|shall\s+be\s+replaced)\b",
        re.IGNORECASE,
    ),
}


def _normalized_operations(text: str) -> List[str]:
    found: List[str] = []
    for operation in ("REPEAL", "SUBSTITUTE", "OMIT", "INSERT", "AMEND"):
        if OPERATION_PATTERNS[operation].search(text):
            found.append(operation)
    # These are more specific amendment forms; do not count a generic word
    # match in the same phrase as a second, separate operation.
    if "AMEND" in found:
        found = [operation for operation in found if operation != "INSERT"]
    return found


def classify_amendment(text: str) -> Tuple[str, List[str]]:
    """Return ``(operation, possible_operations)`` conservatively.

    Multiple strong operation cues produce ``UNKNOWN`` and list the possible
    operations for review; they are never silently resolved to one operation.
    """
    possible = _normalized_operations(text or "")
    if len(possible) > 1:
        return "UNKNOWN", possible
    if len(possible) == 1:
        return possible[0], possible
    return "UNKNOWN", []
