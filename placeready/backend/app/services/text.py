"""Small text utilities used by the heuristic (offline) engine."""

from __future__ import annotations

import re

STOPWORDS = frozenset(
    """a an the and or but if then so of to in on for with without by from at as is are was were be been being it its
    this that these those you your we our they their i me my he she his her them do does did doing have has had
    can could should would will shall may might must not no yes than too very just also into over under about
    such each other more most some any all both few own same only out up down off again further once here there
    when where why how what which who whom whose while during before after above below between through until
    using use used uses get gets got make makes made like eg e.g ie i.e etc""".split()
)

_SUFFIXES = ("ations", "ation", "ings", "ing", "ities", "ity", "ies", "ied", "ers", "er", "ed", "es", "ly", "s")


def stem(word: str) -> str:
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            base = word[: -len(suffix)]
            return base + "y" if suffix in ("ies", "ied") else base
    return word


def content_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9+#]+(?:[.-][a-z0-9]+)*", text.lower())
    return {stem(w) for w in words if w not in STOPWORDS and len(w) > 1}


def coverage(point: str, answer_tokens: set[str]) -> float:
    tokens = content_tokens(point)
    if not tokens:
        return 0.0
    return len(tokens & answer_tokens) / len(tokens)


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if s.strip()]


def truncate(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
