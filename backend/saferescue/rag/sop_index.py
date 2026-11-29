"""Build and query the FAISS index over SOP PDF chunks.

On disk (data/index/):
  sop.faiss        FAISS IndexFlatIP over L2-normalized embeddings (inner product == cosine)
  sop_chunks.jsonl one JSON object per vector row: chunk text + source metadata
  sop_meta.json    embedding model, dimension, build time, per-document sha256 for traceability

IndexFlatIP (exact search) is the right choice at this scale (thousands of chunks); IVF/HNSW only
pay off at ~10^5+ vectors and add recall/tuning trade-offs (ADR-006).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import faiss
import numpy as np

from ..schemas import SOPPassage, SourceRef
from .embedder import Embedder
from .pdf_chunker import chunk_pdf


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_manifest(pdf_dir: Path) -> dict[str, dict]:
    path = pdf_dir / "manifest.json"
    if not path.exists():
        return {}
    return {d["file"]: d for d in json.loads(path.read_text(encoding="utf-8"))["documents"]}


def build_index(pdf_dir: Path, index_dir: Path, embedder: Embedder, doc_ids: list[str] | None = None) -> dict:
    """Index the PDFs in pdf_dir. doc_ids (manifest doc_id values) restricts the corpus; None/empty = all PDFs."""
    manifest = load_manifest(pdf_dir)
    pdfs = sorted(pdf_dir.glob("*.pdf"))
    if doc_ids:
        wanted = set(doc_ids)
        pdfs = [p for p in pdfs if manifest.get(p.name, {}).get("doc_id", p.stem) in wanted]
    if not pdfs:
        raise FileNotFoundError(f"no PDFs in {pdf_dir}" + (f" matching {doc_ids}" if doc_ids else "")
                                + " (run scripts/fetch_sop_pdfs.py first)")

    rows: list[dict] = []
    docs_meta: list[dict] = []
    for pdf in pdfs:
        entry = manifest.get(pdf.name, {})
        doc_id = entry.get("doc_id", pdf.stem)
        chunks = chunk_pdf(pdf, doc_id)
        for c in chunks:
            rows.append({
                **c.to_dict(),
                "title": entry.get("title", pdf.stem),
                "version": str(entry.get("version", entry.get("year", ""))),
                "publisher": entry.get("publisher", ""),
                "file": pdf.name,
            })
        docs_meta.append({
            "file": pdf.name, "doc_id": doc_id, "title": entry.get("title", pdf.stem),
            "chunks": len(chunks), "sha256": _sha256(pdf), "url": entry.get("url", ""),
        })

    vectors = embedder.encode_passages([r["text"] for r in rows])
    index = faiss.IndexFlatIP(embedder.dim)
    index.add(vectors)

    index_dir.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(index_dir / "sop.faiss"))
    with open(index_dir / "sop_chunks.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    meta = {
        "embedding_model": embedder.name,
        "dim": embedder.dim,
        "num_chunks": len(rows),
        "built_at": datetime.now(timezone.utc).isoformat(),
        "documents": docs_meta,
    }
    (index_dir / "sop_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


class SOPRetriever:
    def __init__(self, index_dir: Path, embedder: Embedder):
        meta = json.loads((index_dir / "sop_meta.json").read_text(encoding="utf-8"))
        if meta["embedding_model"] != embedder.name:
            raise ValueError(
                f"index built with {meta['embedding_model']} but query embedder is {embedder.name}; rebuild the index"
            )
        self.meta = meta
        self.embedder = embedder
        self.index = faiss.read_index(str(index_dir / "sop.faiss"))
        with open(index_dir / "sop_chunks.jsonl", encoding="utf-8") as f:
            self.rows = [json.loads(line) for line in f]

    def search(self, query: str, k: int = 3, min_score: float = 0.0) -> list[SOPPassage]:
        q = self.embedder.encode_query(query)
        scores, ids = self.index.search(q, min(len(self.rows), k * 3))
        out: list[SOPPassage] = []
        seen: set[str] = set()
        for score, idx in zip(scores[0], ids[0]):
            if idx < 0 or score < min_score:
                continue
            r = self.rows[idx]
            fingerprint = r["text"][:120]
            if fingerprint in seen:  # overlapping chunks / duplicated boilerplate
                continue
            seen.add(fingerprint)
            out.append(SOPPassage(
                text=r["text"],
                score=float(score),
                source=SourceRef(
                    doc_id=r["doc_id"], title=r["title"], version=r.get("version", ""),
                    page_start=r["page_start"], page_end=r["page_end"], section=r["section"],
                ),
            ))
            if len(out) == k:
                break
        return out


def search_many(retriever: SOPRetriever, queries: list[str], k: int) -> list[SOPPassage]:
    """Run several queries and merge results by best score (used for mission-level SOP context)."""
    best: dict[str, SOPPassage] = {}
    for q in queries:
        for p in retriever.search(q, k=k):
            key = f"{p.source.doc_id}:{p.source.page_start}:{p.text[:60]}"
            if key not in best or p.score > best[key].score:
                best[key] = p
    return sorted(best.values(), key=lambda p: -p.score)[:k]


__all__ = ["build_index", "SOPRetriever", "search_many", "np"]
