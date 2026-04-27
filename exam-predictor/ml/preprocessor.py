import re
from collections import Counter
from typing import Iterable, List

import nltk

FILLER_WORDS = {
    "um", "uh", "like", "you", "know", "sort", "kind", "right", "okay", "ok",
    "yeah", "just", "really", "actually", "gonna", "wanna", "gotta",
}


def ensure_nltk():
    for pkg in ("punkt", "stopwords", "wordnet", "omw-1.4"):
        try:
            nltk.data.find(pkg if "/" in pkg else f"corpora/{pkg}")
        except LookupError:
            try:
                nltk.download(pkg, quiet=True)
            except Exception:
                pass


ensure_nltk()
_STOPWORDS = set(nltk.corpus.stopwords.words("english")) if hasattr(nltk.corpus, "stopwords") else set()
_LEM = nltk.WordNetLemmatizer()


def normalize_text(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def tokenize(text: str) -> List[str]:
    clean = normalize_text(text)
    tokens = [t for t in clean.split() if t and t not in _STOPWORDS and t not in FILLER_WORDS and len(t) > 2]
    return [_LEM.lemmatize(t) for t in tokens]


def term_freq(tokens: Iterable[str]) -> Counter:
    return Counter(tokens)
