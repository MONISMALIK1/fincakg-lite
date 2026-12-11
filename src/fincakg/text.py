"""Text utilities shared by every pipeline step: sentence splitting,
tokenisation and term normalisation."""

from __future__ import annotations

import re

# Paper, Section 4.1: sentences shorter than 70 characters are dropped.
MIN_SENTENCE_CHARS = 70

_TOKEN_RE = re.compile(r"\$?\d[\d,.]*%?|[A-Za-z][A-Za-z.'&-]*[A-Za-z]|[A-Za-z]|[^\sA-Za-z\d]")
_SENT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z$(\"])")


def split_sentences(text: str, min_chars: int = MIN_SENTENCE_CHARS) -> list[str]:
    """Split raw report text into sentences and drop the short ones."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    return [s.strip() for s in _SENT_RE.split(text) if len(s.strip()) >= min_chars]


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text)


def singular(word: str) -> str:
    """Very small English singulariser: enough to map 'bad debts' to 'bad debt'."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("sses", "xes", "ches", "shes")):  # losses, taxes
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def normalize(term: str) -> str:
    """Canonical lookup key for a term: lower case, singular, no punctuation."""
    words = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", term.lower())
    return " ".join(singular(w) for w in words)
