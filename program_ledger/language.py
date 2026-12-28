"""Causal-language guard.

Every sentence Program Ledger generates about a change is descriptive. The tool
never claims that a routine edit *caused* an outcome. ``find_causal_claims`` is
used by the evidence builder (fail closed) and by the test-suite on every
user-facing string, including the rendered demo page.
"""
from __future__ import annotations

import re

# Deliberately broad: if a phrase could be read as a causal claim, it is blocked.
_PATTERNS = [
    r"\bprove[sdn]?\b",
    r"\bproof\b",
    r"\bcause[sd]?\b",
    r"\bcausing\b",
    r"\bguarantee[sd]?\b",
    r"\bled to\b",
    r"\bleads? to\b",
    r"\bdue to\b",
    r"\bbecause\b",
    r"\bas a result\b",
    r"\bresults? in\b",
    r"\bresulted in\b",
    r"\bresponsible for\b",
    r"\bthanks to\b",
    r"\bdrove\b",
    r"\bdrives?\b",
    r"\bimpact(s|ed)?\b",
    r"\bwill make you\b",
    r"\bmade (him|her|them|you) (stronger|faster|bigger)\b",
    r"\beffect(s|ed)? of\b",
    r"\bthe reason (is|was)\b",
]

_COMPILED = [re.compile(p, re.IGNORECASE) for p in _PATTERNS]

# Explicit negated disclaimers that contain a blocked word but make no causal claim.
# The guard stays fail-closed for every other use of the word.
_NON_CAUSAL_DISCLAIMERS = [
    re.compile(r"\bdoes not independently prove who captured the snapshot or when\b", re.IGNORECASE),
]


def find_causal_claims(text: str) -> list[str]:
    """Return the offending substrings (empty list when the text is clean)."""
    cleaned = text or ""
    for rx in _NON_CAUSAL_DISCLAIMERS:
        cleaned = rx.sub(" ", cleaned)
    hits: list[str] = []
    for rx in _COMPILED:
        for m in rx.finditer(cleaned):
            hits.append(m.group(0))
    return hits


class CausalLanguageError(ValueError):
    """Raised when generated text contains a causal claim."""


def assert_clean(text: str, where: str = "text") -> None:
    hits = find_causal_claims(text)
    if hits:
        raise CausalLanguageError(f"causal wording in {where}: {sorted(set(hits))}")
