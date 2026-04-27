from typing import Dict, List, Tuple


def build_topics(documents: List[str], top_n: int = 10) -> Tuple[List[Dict], str]:
    """Try BERTopic first, fall back to NMF."""
    use_bertopic = False
    try:
        import os
        use_bertopic = os.getenv("USE_BERTOPIC", "0") == "1"
    except Exception:
        use_bertopic = False

    try:
        if not use_bertopic:
            raise RuntimeError("BERTopic disabled by default for lightweight local runs")
        from bertopic import BERTopic

        model = BERTopic(min_topic_size=2, calculate_probabilities=False, verbose=False)
        labels, _ = model.fit_transform(documents)
        info = model.get_topic_info()
        topics = []
        for _, row in info.head(top_n).iterrows():
            topic_id = int(row["Topic"])
            if topic_id == -1:
                continue
            words = [w for w, _ in model.get_topic(topic_id)[:8]]
            topics.append({
                "topic_id": topic_id,
                "name": " / ".join(words[:3]) if words else f"Topic {topic_id}",
                "top_terms": words,
                "size": int(row.get("Count", 0)),
            })
        return topics, "bertopic"
    except Exception:
        pass

    from sklearn.decomposition import NMF
    from sklearn.feature_extraction.text import TfidfVectorizer

    n_comp = max(1, min(top_n, len(documents)))
    vec = TfidfVectorizer(max_features=3000, ngram_range=(1, 2), min_df=1)
    X = vec.fit_transform(documents)
    if X.shape[1] == 0:
        return [{"topic_id": 0, "name": "No topic data", "top_terms": [], "size": 0}], "nmf"
    n_comp = max(1, min(n_comp, X.shape[0], X.shape[1]))
    nmf = NMF(n_components=n_comp, random_state=42, init="nndsvda", max_iter=400)
    W = nmf.fit_transform(X)
    H = nmf.components_
    terms = vec.get_feature_names_out()

    topics = []
    for i, comp in enumerate(H):
        idx = comp.argsort()[::-1][:8]
        words = [terms[j] for j in idx]
        topics.append({
            "topic_id": i,
            "name": " / ".join(words[:3]),
            "top_terms": words,
            "size": int((W.argmax(axis=1) == i).sum()),
        })
    return topics, "nmf"
