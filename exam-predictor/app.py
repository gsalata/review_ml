from __future__ import annotations

import csv
import io
import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.utils import secure_filename

from ml.emphasis import emphasis_terms, split_sentences
from ml.preprocessor import tokenize
from ml.scorer import SlideTokenMeta, compute_scores
from ml.topic_model import build_topics

app = Flask(__name__, static_folder="static", static_url_path="/static")
ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
SLIDES_DIR = DATA_DIR / "slides"
UPLOADS_DIR = DATA_DIR / "uploads"
TRANSCRIPT_FILE = DATA_DIR / "transcript.txt"


@dataclass
class FileRecord:
    filename: str
    path: str
    inferred_week: int
    slide_count: int
    parse_status: str
    error: str = ""


STATE: Dict = {
    "meta": {},
    "terms": [],
    "topics": [],
    "gaps": {},
    "quickhits": [],
    "last_run": None,
    "config": {"recency_multiplier": 1.5, "emphasis_boost": 2.0, "top_n": 10},
}


PLACEHOLDER_TRANSCRIPT_MARKERS = [
    "full transcript content provided by the user in chat",
    "preserved the provided transcript context",
    "\n...\n",
]


def _candidate_search_roots() -> List[Path]:
    """Return directories to scan for slides.

    Priority:
    1) EXAM_PREDICTOR_SLIDES_DIR (if provided)
    2) current working directory
    3) common local 'All slides' directories in user home
    """
    roots: List[Path] = [UPLOADS_DIR]
    env_dir = os.getenv("EXAM_PREDICTOR_SLIDES_DIR", "").strip()
    if env_dir:
        roots.append(Path(env_dir).expanduser())

    roots.append(Path.cwd())

    home = Path.home()
    roots.extend(
        [
            home / "Derivatives" / "All slides",
            home / "Downloads",
            home / "Documents",
        ]
    )

    unique: List[Path] = []
    seen = set()
    for r in roots:
        rr = r.resolve() if r.exists() else r
        if str(rr) not in seen:
            seen.add(str(rr))
            unique.append(r)
    return unique


def infer_week(path: Path, index_fallback: int) -> int:
    name = path.stem.lower()
    pats = [r"week\s*[_-]?(\d+)", r"lecture\s*[_-]?(\d+)", r"chapter\s*[_-]?(\d+)", r"ch\s*[_-]?(\d+)"]
    for p in pats:
        m = re.search(p, name)
        if m:
            return int(m.group(1))
    try:
        return int(datetime.fromtimestamp(path.stat().st_mtime).strftime("%W"))
    except Exception:
        return index_fallback + 1


def extract_pptx(path: Path):
    from pptx import Presentation

    prs = Presentation(str(path))
    out = []
    for i, slide in enumerate(prs.slides):
        texts = [s.text for s in slide.shapes if getattr(s, "has_text_frame", False) and getattr(s, "text", "").strip()]
        out.append(f"[Slide {i+1}] " + " | ".join(texts))
    return "\n".join(out), len(prs.slides)


def extract_pdf(path: Path):
    import fitz

    doc = fitz.open(str(path))
    pages = [f"[Page {i+1}] {page.get_text()}" for i, page in enumerate(doc)]
    return "\n".join(pages), len(doc)


def discover_files() -> List[Path]:
    found = []
    for base in _candidate_search_roots():
        if not base.exists() or not base.is_dir():
            continue
        for p in base.rglob("*"):
            if not p.is_file():
                continue
            if p.suffix.lower() not in {".pptx", ".ppt", ".pdf"}:
                continue
            # Exclude common macOS placeholder/powerpoint temp file names.
            n = p.name.lower()
            if n in {"default.pptx", "default.ppt", "~$default.pptx", "~$default.ppt"}:
                continue
            if n.startswith("~$"):
                continue
            found.append(p)

    deduped = {str(p.resolve()): p for p in found}
    return sorted(deduped.values(), key=lambda x: x.name.lower())


def run_pipeline():
    files = discover_files()
    records: List[FileRecord] = []
    slide_docs = []
    slide_token_maps = []
    week_numbers = []
    total_pages = 0

    SLIDES_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

    for idx, path in enumerate(files):
        week = infer_week(path, idx)
        week_numbers.append(week)
        try:
            if path.suffix.lower() == ".ppt":
                records.append(FileRecord(path.name, str(path), week, 0, "failed", ".ppt not supported; please upload .pptx or .pdf"))
                continue
            if path.suffix.lower() in {".pptx"}:
                text, count = extract_pptx(path)
            else:
                text, count = extract_pdf(path)

            if count <= 0 or not text.strip():
                records.append(FileRecord(path.name, str(path), week, 0, "failed", "empty or unreadable content"))
                continue

            total_pages += count
            out_path = SLIDES_DIR / f"{path.name}.txt"
            header = f"# SOURCE: {path.name}\n# INFERRED_WEEK: {week}\n# SLIDE_COUNT: {count}\n\n"
            out_path.write_text(header + text, encoding="utf-8")

            records.append(FileRecord(path.name, str(path), week, count, "parsed"))

            for line in text.splitlines():
                m = re.match(r"\[(Slide|Page)\s+(\d+)\]\s*(.*)", line)
                if not m:
                    continue
                slide_no = int(m.group(2))
                body = m.group(3)
                toks = tokenize(body)
                slide_docs.append(" ".join(toks))
                tok_map = {}
                for t in toks:
                    tok_map.setdefault(t, []).append(SlideTokenMeta(path.name, slide_no, week))
                slide_token_maps.append(tok_map)
        except Exception as e:
            records.append(FileRecord(path.name, str(path), week, 0, "failed", str(e)))

    transcript = TRANSCRIPT_FILE.read_text(encoding="utf-8") if TRANSCRIPT_FILE.exists() else ""
    # Guard against placeholder transcript text accidentally committed.
    lt = transcript.lower()
    if any(marker in lt for marker in PLACEHOLDER_TRANSCRIPT_MARKERS):
        transcript = ""
    transcript_tokens = tokenize(transcript)
    boosts = emphasis_terms(split_sentences(transcript), tokenize, window_boost=STATE["config"]["emphasis_boost"])

    terms = compute_scores(
        transcript_tokens,
        slide_docs if slide_docs else [""],
        slide_token_maps,
        boosts,
        week_numbers if week_numbers else [0],
        recency_multiplier=STATE["config"]["recency_multiplier"],
    )

    topic_docs = [" ".join(tokenize(x)) for x in split_sentences(transcript) if x.strip()]
    if not transcript.strip():
        topics, model_used = ([{"topic_id": 0, "name": "No transcript loaded", "top_terms": [], "size": 0}], "none")
    else:
        topics, model_used = build_topics(topic_docs if topic_docs else ["empty"], top_n=STATE["config"]["top_n"])

    for t in topics:
        mention = sum(1 for row in terms[:500] if any(tt in row["term"] for tt in t["top_terms"]))
        score = sum(row["final_score"] for row in terms[:500] if row["term"] in set(t["top_terms"]))
        t["transcript_mentions"] = mention
        t["final_score"] = round(score, 4)
        t["study_bullets"] = [f"Review {w}" for w in t["top_terms"][:4]]
        t["verbatim_phrases"] = [s for s in split_sentences(transcript) if any(k in s.lower() for k in ["final", "question", "important"])][:2]

    high_slide_low_transcript = [r for r in terms if r["slide_tfidf"] > 0 and r["transcript_freq"] == 0][:25]
    transcript_heavy = [r for r in terms if r["transcript_freq"] > 3][:25]

    quickhits = []
    for r in terms[:200]:
        effort = max(1, len(r["term"]))
        ratio = r["final_score"] / effort
        quickhits.append({**r, "score_effort": round(ratio, 6), "studied": False})
    quickhits = sorted(quickhits, key=lambda x: x["score_effort"], reverse=True)[:30]

    STATE.update(
        {
            "meta": {
                "files": [asdict(r) for r in records],
                "total_files": len(files),
                "total_slide_pages": total_pages,
                "parse_failures": [asdict(r) for r in records if r.parse_status == "failed"],
                "model_used": model_used,
                "search_roots": [str(p) for p in _candidate_search_roots()],
            },
            "terms": terms,
            "topics": sorted(topics, key=lambda x: x.get("final_score", 0), reverse=True),
            "gaps": {
                "slide_heavy_topics": high_slide_low_transcript,
                "transcript_heavy_topics": transcript_heavy,
            },
            "quickhits": quickhits,
            "last_run": datetime.now(timezone.utc).isoformat(),
        }
    )


@app.route("/")
def root():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/topics")
def api_topics():
    return jsonify({"last_run": STATE["last_run"], "topics": STATE["topics"]})


@app.get("/api/terms")
def api_terms():
    return jsonify({"last_run": STATE["last_run"], "terms": STATE["terms"]})


@app.get("/api/gaps")
def api_gaps():
    return jsonify({"last_run": STATE["last_run"], **STATE["gaps"]})


@app.get("/api/quickhits")
def api_quickhits():
    return jsonify({"last_run": STATE["last_run"], "quickhits": STATE["quickhits"]})


@app.get("/api/meta")
def api_meta():
    return jsonify({"last_run": STATE["last_run"], **STATE["meta"]})


@app.post("/api/rerun")
def api_rerun():
    payload = request.get_json(force=True, silent=True) or {}
    STATE["config"].update(
        {
            "recency_multiplier": float(payload.get("recency_multiplier", STATE["config"]["recency_multiplier"])),
            "emphasis_boost": float(payload.get("emphasis_boost", STATE["config"]["emphasis_boost"])),
            "top_n": int(payload.get("top_n", STATE["config"]["top_n"])),
        }
    )
    run_pipeline()
    return jsonify({"ok": True, "config": STATE["config"], "last_run": STATE["last_run"]})


@app.post("/api/upload")
def api_upload():
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    files = request.files.getlist("files")
    saved = []
    skipped = []
    allowed = {".pptx", ".pdf"}
    for f in files:
        if not f or not f.filename:
            continue
        name = secure_filename(f.filename)
        suffix = Path(name).suffix.lower()
        if suffix not in allowed:
            skipped.append({"filename": f.filename, "reason": "only .pptx and .pdf are supported"})
            continue
        out = UPLOADS_DIR / name
        f.save(str(out))
        saved.append(str(out))

    run_pipeline()
    return jsonify(
        {
            "ok": True,
            "saved_count": len(saved),
            "saved_files": saved,
            "skipped": skipped,
            "meta": STATE["meta"],
            "last_run": STATE["last_run"],
        }
    )


if __name__ == "__main__":
    run_pipeline()
    top5 = STATE["topics"][:5]
    print("Startup summary")
    print(json.dumps({
        "files_discovered": STATE["meta"].get("total_files", 0),
        "search_roots": STATE["meta"].get("search_roots", []),
        "file_names": [f.get("filename") for f in STATE["meta"].get("files", [])[:20]],
        "terms_analyzed": len(STATE["terms"]),
        "top_topics": [{"name": t["name"], "score": t.get("final_score", 0)} for t in top5],
        "warnings": [f["filename"] + ": " + f.get("error", "") for f in STATE["meta"].get("parse_failures", [])],
    }, indent=2))
    print("Ready — open http://localhost:5000 in your browser")
    app.run(host="0.0.0.0", port=5000, debug=False)
