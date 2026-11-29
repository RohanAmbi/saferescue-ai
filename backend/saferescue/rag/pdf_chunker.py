"""Section-aware PDF chunking with PyMuPDF.

Pipeline per document:
  1. Read text spans with font size / bold flags (page.get_text("dict")).
  2. Drop running headers/footers (lines repeated on many pages) and bare page numbers.
  3. Detect headings: larger-than-body font, or bold/numbered short lines.
  4. Group paragraphs under the current heading; split long sections into ~target-size chunks
     with a one-paragraph overlap, never crossing a section boundary.
Every chunk keeps doc_id, section heading, and page range, so answers can be cited.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

import pymupdf

NUMBERED_HEADING = re.compile(
    r"^((\d+(\.\d+){0,3}\.?)|([A-Z]\.)|(chapter|section|annex|appendix|part)\s+[\dA-Z]+)\s+\S",
    re.IGNORECASE,
)
PAGE_NUMBER = re.compile(r"^(page\s*)?(\d{1,4}|[ivxlcdm]{1,8})(\s*(of|/)\s*\d{1,4})?$", re.IGNORECASE)
# Sections that carry no operational guidance (found in the INSARAG/NDMA corpus on first build)
SKIP_SECTION = re.compile(
    r"^(table of )?contents$|acknowledg|experts who|contributors|members of|core group|abbreviations|acronyms"
    r"|foreword|preface|^index$|^list of (figures|tables)|^notice$|disclaimer|^references$|bibliography",
    re.IGNORECASE,
)
TOC_LINE = re.compile(r"(\.{4,}|…{2,}|\s\d{1,3}\s*$)")
MARGIN = 0.075  # top/bottom fraction of the page treated as header/footer zone


@dataclass
class Paragraph:
    page: int  # 1-based
    text: str
    size: float
    bold: bool


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    text: str
    section: str
    page_start: int
    page_end: int

    def to_dict(self) -> dict:
        return asdict(self)


def _normalize(text: str) -> str:
    text = text.replace("­", "")  # soft hyphen
    text = re.sub(r"-\n(?=[a-z])", "", text)  # de-hyphenate line breaks
    return re.sub(r"\s+", " ", text).strip()


def extract_paragraphs(pdf_path: Path) -> list[Paragraph]:
    paras: list[Paragraph] = []
    with pymupdf.open(pdf_path) as doc:
        for page_index, page in enumerate(doc):
            h = page.rect.height
            data = page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)
            for block in data.get("blocks", []):
                if block.get("type") != 0:  # 0 = text block
                    continue
                y0, y1 = block["bbox"][1], block["bbox"][3]
                in_margin = y1 < h * MARGIN or y0 > h * (1 - MARGIN)
                if in_margin and sum(len(s["text"]) for ln in block.get("lines", []) for s in ln.get("spans", [])) < 160:
                    continue  # running header/footer by position (chapter-specific ones defeat repetition checks)
                spans = [s for line in block.get("lines", []) for s in line.get("spans", [])]
                if not spans:
                    continue
                text = _normalize("\n".join(
                    "".join(s["text"] for s in line.get("spans", [])) for line in block["lines"]
                ))
                if not text:
                    continue
                chars = sum(len(s["text"].strip()) for s in spans) or 1
                size = sum(s["size"] * len(s["text"].strip()) for s in spans) / chars
                bold_chars = sum(len(s["text"].strip()) for s in spans if s["flags"] & 16)
                paras.append(Paragraph(page_index + 1, text, round(size, 1), bold_chars / chars > 0.6))
    return paras


def _strip_running_text(paras: list[Paragraph]) -> list[Paragraph]:
    pages = {p.page for p in paras}
    if len(pages) < 4:
        return [p for p in paras if not PAGE_NUMBER.match(p.text)]
    key = lambda t: re.sub(r"\d+", "#", t.lower())[:80]  # noqa: E731
    counts = Counter(key(p.text) for p in paras if len(p.text) < 120)
    threshold = max(3, int(0.3 * len(pages)))
    return [
        p for p in paras
        if not PAGE_NUMBER.match(p.text) and not (len(p.text) < 120 and counts[key(p.text)] >= threshold)
    ]


def _body_size(paras: list[Paragraph]) -> float:
    weighted = Counter()
    for p in paras:
        weighted[p.size] += len(p.text)
    return weighted.most_common(1)[0][0] if weighted else 10.0


def _is_heading(p: Paragraph, body: float) -> bool:
    t = p.text
    if len(t) > 120 or len(t.split()) > 16 or not re.search(r"[A-Za-z]{3}", t) or PAGE_NUMBER.match(t):
        return False
    if t.endswith((".", ",", ";")) and not NUMBERED_HEADING.match(t):
        return False
    if p.size >= body * 1.15:
        return True
    if p.bold and (NUMBERED_HEADING.match(t) or t.isupper() or len(t.split()) <= 8):
        return True
    return False


def chunk_pdf(pdf_path: Path, doc_id: str, target_chars: int = 1000, max_chars: int = 1500) -> list[Chunk]:
    paras = _strip_running_text(extract_paragraphs(pdf_path))
    body = _body_size(paras)

    # group into sections
    sections: list[tuple[str, list[Paragraph]]] = []
    current_title, current = "Front matter", []
    for p in paras:
        if _is_heading(p, body):
            if current:
                sections.append((current_title, current))
            current_title, current = p.text[:100], []
        else:
            current.append(p)
    if current:
        sections.append((current_title, current))

    chunks: list[Chunk] = []

    def emit(title: str, group: list[Paragraph]) -> None:
        text = "\n".join(g.text for g in group).strip()
        if len(text) < 80:  # skip fragments (captions, stray lines)
            return
        lines = [ln for ln in text.split("\n") if ln.strip()]
        if text.count("....") >= 3 or (len(lines) >= 4 and sum(bool(TOC_LINE.search(ln)) for ln in lines) / len(lines) > 0.6):
            return  # table-of-contents style listing
        words = re.findall(r"[A-Za-z]+", text)
        if words and sum(w.lower() in {"the", "and", "of", "to", "a", "in", "be", "is", "for", "with"} for w in words) / len(words) < 0.04:
            return  # name/roster lists and tables with almost no prose
        chunks.append(Chunk(
            chunk_id=f"{doc_id}::{len(chunks):05d}",
            doc_id=doc_id,
            text=text,
            section=title,
            page_start=group[0].page,
            page_end=group[-1].page,
        ))

    for title, group in sections:
        if SKIP_SECTION.search(title):
            continue
        buf: list[Paragraph] = []
        size = 0
        for p in group:
            # a single very long paragraph: hard-split by sentences
            pieces = [p] if len(p.text) <= max_chars else [
                Paragraph(p.page, s, p.size, p.bold)
                for s in re.findall(r".{1,%d}(?:[.!?](?=\s)|$)" % (target_chars,), p.text, flags=re.DOTALL)
                if s.strip()
            ]
            for piece in pieces:
                if buf and size + len(piece.text) > target_chars:
                    emit(title, buf)
                    keep = buf[-1]
                    buf = [keep] if len(keep.text) < target_chars // 2 and len(keep.text) + len(piece.text) <= max_chars else []  # overlap
                    size = sum(len(b.text) for b in buf)
                buf.append(piece)
                size += len(piece.text)
        if buf:
            emit(title, buf)
    return chunks
