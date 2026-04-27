from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Dict, List

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer


@dataclass
class SlideTokenMeta:
    filename: str
    slide_no: int
    week_no: int


def compute_scores(
    transcript_tokens: List[str],
    slide_docs: List[str],
    slide_token_maps: List[Dict[str, List[SlideTokenMeta]]],
    emphasis_boosts: Dict[str, float],
    week_numbers: List[int],
    recency_multiplier: float = 1.5,
):
    tf = Counter(transcript_tokens)
    vec = TfidfVectorizer(token_pattern=r"(?u)\b\w+\b")
    if not slide_docs or not any((d or "").strip() for d in slide_docs):
        return []
    X = vec.fit_transform(slide_docs)
    terms = vec.get_feature_names_out()
    if len(terms) == 0:
        return []
    slide_tfidf = np.asarray(X.mean(axis=0)).ravel()

    max_week = max(week_numbers) if week_numbers else 0
    last_three = {w for w in week_numbers if w >= max_week - 2}

    rows = []
    term_to_rows = {}
    for t, tfidf in zip(terms, slide_tfidf):
        t_freq = tf.get(t, 0)
        if t_freq == 0 and tfidf < np.percentile(slide_tfidf, 80):
            continue

        metas = []
        for m in slide_token_maps:
            metas.extend(m.get(t, []))
        recency_w = recency_multiplier if any(meta.week_no in last_three for meta in metas) else 1.0
        emph = emphasis_boosts.get(t, 1.0)
        overlap = float(t_freq) * float(tfidf)
        final = overlap * recency_w * emph
        refs = sorted({f"{meta.filename}:slide{meta.slide_no}" for meta in metas})[:8]
        row = {
            "term": t,
            "overlap_score": round(overlap, 6),
            "final_score": round(final, 6),
            "transcript_freq": int(t_freq),
            "slide_tfidf": round(float(tfidf), 6),
            "emphasis_boost": float(emph),
            "recency_weight": float(recency_w),
            "slide_refs": refs,
        }
        rows.append(row)
        term_to_rows[t] = row

    rows.sort(key=lambda r: r["final_score"], reverse=True)

    # simplistic graph-like co-occurrence bonus
    co = defaultdict(int)
    for doc in slide_docs:
        toks = doc.split()
        for i in range(len(toks) - 1):
            pair = tuple(sorted((toks[i], toks[i + 1])))
            co[pair] += 1
    for row in rows[:200]:
        term = row["term"]
        bonus = sum(v for (a, b), v in co.items() if term in (a, b))
        row["cooccurrence_bonus"] = min(1.0, bonus / 100.0)
        row["final_score"] = round(row["final_score"] * (1 + row["cooccurrence_bonus"]), 6)

    rows.sort(key=lambda r: r["final_score"], reverse=True)
    return rows
