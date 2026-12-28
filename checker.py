"""Personalized plagiarism fingerprints and pair comparison."""
from __future__ import annotations

import re

TOKEN_RE = re.compile(r"[a-z0-9]+")
WINDOW = 3
MIN_WORD_LENGTH = 4
FLAG_LIMIT = 300


def fingerprints(text: str) -> set[tuple[str, str, str]]:
    """Normalize text, drop words shorter than four characters, and keep unique 3-grams."""
    words = [word for word in TOKEN_RE.findall(text.lower()) if len(word) >= MIN_WORD_LENGTH]
    return {tuple(words[i : i + WINDOW]) for i in range(len(words) - WINDOW + 1)}


def score(a: set, b: set) -> int:
    """Return floor(2000 * shared fingerprints / (A + B))."""
    denominator = len(a) + len(b)
    if denominator == 0:
        return 0
    return (2000 * len(a.intersection(b))) // denominator


def compare(prints: list[set], first: int, last: int) -> dict:
    """Compare rows [first, last) against every later row; return a mergeable summary."""
    n = len(prints)
    lo, hi = max(0, first), min(last, n - 1)
    compared = flagged = 0
    best: list[tuple[int, int, int]] = []
    for i in range(lo, hi):
        left = prints[i]
        for j in range(i + 1, n):
            value = score(left, prints[j])
            compared += 1
            if value >= FLAG_LIMIT:
                flagged += 1
            best.append((i, j, value))
        if best:
            best = sorted(best, key=lambda row: (-row[2], row[0], row[1]))[:5]
    return {"compared": compared, "flagged": flagged, "top": [list(row) for row in best]}


def combine(parts: list[dict]) -> dict:
    """Combine disjoint comparison summaries without retaining every pair score."""
    compared = sum(int(part["compared"]) for part in parts)
    flagged = sum(int(part["flagged"]) for part in parts)
    rows = [tuple(row) for part in parts for row in part["top"]]
    rows.sort(key=lambda row: (-row[2], row[0], row[1]))
    return {"compared": compared, "flagged": flagged, "top": [list(row) for row in rows[:5]]}
