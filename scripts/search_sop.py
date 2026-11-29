"""Query the SOP index from the command line.

    python scripts/search_sop.py "moving through a corridor with rubble" -k 3
"""

from __future__ import annotations

import argparse
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from saferescue.config import get_settings  # noqa: E402
from saferescue.rag.embedder import BGEEmbedder  # noqa: E402
from saferescue.rag.sop_index import SOPRetriever  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("-k", type=int, default=3)
    a = ap.parse_args()
    s = get_settings()
    r = SOPRetriever(s.index_dir, BGEEmbedder(s.embedding_model))
    for i, p in enumerate(r.search(a.query, k=a.k), 1):
        print(f"\n[{i}] score={p.score:.3f}  {p.source.cite()}")
        print(textwrap.indent(textwrap.fill(" ".join(p.text.split())[:700], 100), "    "))


if __name__ == "__main__":
    main()
