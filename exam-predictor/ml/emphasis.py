import re
from collections import defaultdict
from typing import Dict, Iterable, List

SIGNAL_PATTERNS = [
    r"this was a question",
    r"on the final",
    r"important",
    r"pay attention",
    r"remember",
    r"likely",
    r"we will ask",
    r"good question",
    r"one of the types of questions",
]


def split_sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def emphasis_terms(sentences: Iterable[str], token_fn, window_boost: float = 2.0) -> Dict[str, float]:
    boosts = defaultdict(lambda: 1.0)
    for s in sentences:
        ls = s.lower()
        if any(re.search(p, ls) for p in SIGNAL_PATTERNS):
            for tok in token_fn(s):
                boosts[tok] = max(boosts[tok], window_boost)
    return dict(boosts)
