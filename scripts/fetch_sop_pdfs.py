"""Download the SOP PDFs listed in data/sop_pdfs/manifest.json.

    python scripts/fetch_sop_pdfs.py

Skips files that already exist. Entries marked manual_download (fema.gov blocks scripted clients)
are printed with instructions instead of fetched. Every download is checked to really be a PDF.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PDF_DIR = ROOT / "data" / "sop_pdfs"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SafeRescue-SOP-fetch/0.1"


def main() -> int:
    manifest = json.loads((PDF_DIR / "manifest.json").read_text(encoding="utf-8"))
    manual, failed = [], []
    for d in manifest["documents"]:
        dest = PDF_DIR / d["file"]
        if dest.exists():
            print(f"[skip] {d['file']} (exists)")
            continue
        if d.get("manual_download"):
            manual.append(d)
            continue
        print(f"[get ] {d['file']} <- {d['url']}")
        try:
            req = urllib.request.Request(d["url"], headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            if not data.startswith(b"%PDF"):
                raise ValueError("response is not a PDF")
            dest.write_bytes(data)
            print(f"       {len(data)/1e6:.1f} MB")
        except Exception as e:  # noqa: BLE001
            failed.append((d, e))
            print(f"       FAILED: {e}")

    if manual:
        print("\nDownload these in a browser (these servers block scripts) and save into data/sop_pdfs/ as:")
        for d in manual:
            print(f"  {d['file']}\n      {d['url']}")
    if failed:
        print(f"\n{len(failed)} download(s) failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
