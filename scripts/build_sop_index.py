"""Build the FAISS SOP index:  PDFs -> PyMuPDF -> section-aware chunks -> BGE embeddings -> FAISS.

    python scripts/build_sop_index.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from saferescue.config import get_settings  # noqa: E402
from saferescue.rag.embedder import BGEEmbedder  # noqa: E402
from saferescue.rag.sop_index import build_index  # noqa: E402


def main() -> None:
    s = get_settings()
    t0 = time.time()
    emb = BGEEmbedder(s.embedding_model)
    meta = build_index(s.sop_pdf_dir, s.index_dir, emb, doc_ids=s.sop_doc_ids)
    print(f"Indexed {meta['num_chunks']} chunks from {len(meta['documents'])} PDFs with {meta['embedding_model']} "
          f"(dim {meta['dim']}) in {time.time()-t0:.0f}s -> {s.index_dir}")
    for d in meta["documents"]:
        print(f"  {d['doc_id']:<14} {d['chunks']:>5} chunks  {d['title']}")


if __name__ == "__main__":
    main()
