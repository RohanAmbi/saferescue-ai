"""PDF chunking + FAISS index tests on a generated PDF (no network)."""

import json

import pymupdf
import pytest

from saferescue.rag.embedder import HashingEmbedder
from saferescue.rag.pdf_chunker import chunk_pdf
from saferescue.rag.sop_index import SOPRetriever, build_index

BODY = ("Rescuers must assess the structure before entry. " * 6).strip()


def make_pdf(path):
    doc = pymupdf.open()
    sections = [
        ("1. Hazard Identification", "Look for cracked load-bearing walls, leaning columns, gas leaks and falling debris. " * 5),
        ("2. Corridor Movement", "Move along damaged corridors close to walls, avoid rubble piles and do not climb unstable debris. " * 5),
        ("3. Marking System", "Mark each searched structure with the worksite ID, date, team and hazards found at the entrance. " * 5),
    ]
    for i, (head, text) in enumerate(sections):
        page = doc.new_page()
        page.insert_text((72, 60), "Field Guide - Running Header", fontsize=8)
        page.insert_text((72, 100), head, fontsize=16, fontname="hebo")
        page.insert_textbox(pymupdf.Rect(72, 120, 520, 700), text + " " + BODY, fontsize=10)
        page.insert_text((300, 800), str(i + 1), fontsize=8)
    # extra pages so running-header detection has enough evidence
    for i in range(2):
        page = doc.new_page()
        page.insert_text((72, 60), "Field Guide - Running Header", fontsize=8)
        page.insert_textbox(pymupdf.Rect(72, 120, 520, 700), "Appendix text about team logistics and communications. " * 8, fontsize=10)
    doc.save(path)


@pytest.fixture
def pdf_dir(tmp_path):
    d = tmp_path / "pdfs"
    d.mkdir()
    make_pdf(d / "guide.pdf")
    (d / "manifest.json").write_text(json.dumps({"documents": [
        {"file": "guide.pdf", "doc_id": "TEST-FG", "title": "Test Field Guide", "version": "2020"}]}))
    return d


def test_chunks_follow_sections_and_keep_pages(pdf_dir):
    chunks = chunk_pdf(pdf_dir / "guide.pdf", "TEST-FG")
    sections = {c.section for c in chunks}
    assert {"1. Hazard Identification", "2. Corridor Movement", "3. Marking System"} <= sections
    assert all("Running Header" not in c.text for c in chunks)
    corridor = next(c for c in chunks if c.section == "2. Corridor Movement")
    assert corridor.page_start == 2


def test_front_matter_toc_and_rosters_are_dropped(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 80), "Contents", fontsize=16, fontname="hebo")
    y = 110
    for i, entry in enumerate(["Introduction", "Hazard Identification", "Corridor Movement", "Marking"]):
        page.insert_text((72, y + 20 * i), f"{i + 1}. {entry} ........................ {i * 5 + 3}", fontsize=10)
    page = doc.new_page()
    page.insert_text((72, 80), "Experts who provided Valuable Feedback", fontsize=16, fontname="hebo")
    page.insert_textbox(pymupdf.Rect(72, 110, 520, 400), "Dr. A. Rao, Director, NIDM. Shri B. Singh, Chief Engineer, CPWD. " * 6, fontsize=10)
    page.insert_text((72, 420), "xviii", fontsize=16, fontname="hebo")
    page = doc.new_page()
    page.insert_text((72, 80), "Hazard Identification", fontsize=16, fontname="hebo")
    page.insert_textbox(pymupdf.Rect(72, 110, 520, 700), "Teams must identify the hazards of the structure before entry and in the work area. " * 8, fontsize=10)
    doc.save(tmp_path / "fm.pdf")
    chunks = chunk_pdf(tmp_path / "fm.pdf", "FM")
    assert [c.section for c in chunks] == ["Hazard Identification"]


def test_chapter_specific_headers_and_footers_dropped_by_position(tmp_path):
    doc = pymupdf.open()
    for ch in range(1, 4):  # each chapter has its own header text, so repetition alone can't catch it
        page = doc.new_page()
        page.insert_text((72, 40), f"FEMA P-2055   {ch}: Chapter Title Number {ch}", fontsize=8)
        page.insert_text((72, 100), f"{ch}.1 Section Heading {ch}", fontsize=16, fontname="hebo")
        page.insert_textbox(pymupdf.Rect(72, 120, 520, 700), "Evaluate the structure for damage and hazards before entry. " * 8, fontsize=10)
        page.insert_text((72, 815), f"{ch}-18   {ch}: Chapter Title Number {ch}   FEMA P-2055", fontsize=8)
    doc.save(tmp_path / "hf.pdf")
    chunks = chunk_pdf(tmp_path / "hf.pdf", "HF")
    assert [c.section for c in chunks] == ["1.1 Section Heading 1", "2.1 Section Heading 2", "3.1 Section Heading 3"]
    assert all("FEMA P-2055" not in c.text and "Chapter Title" not in c.text for c in chunks)


def test_index_build_and_cited_search(pdf_dir, tmp_path):
    emb = HashingEmbedder()
    meta = build_index(pdf_dir, tmp_path / "index", emb)
    assert meta["num_chunks"] >= 3 and meta["documents"][0]["sha256"]
    r = SOPRetriever(tmp_path / "index", emb)
    hits = r.search("how to move through a corridor with rubble", k=2)
    assert hits[0].source.section == "2. Corridor Movement"
    cite = hits[0].source.cite()
    assert "Test Field Guide" in cite and "p.2" in cite


def test_index_can_be_restricted_to_selected_documents(pdf_dir, tmp_path):
    make_pdf(pdf_dir / "other.pdf")
    (pdf_dir / "manifest.json").write_text(json.dumps({"documents": [
        {"file": "guide.pdf", "doc_id": "TEST-FG", "title": "Test Field Guide", "version": "2020"},
        {"file": "other.pdf", "doc_id": "OTHER", "title": "Other Guide", "version": "2019"}]}))
    everything = build_index(pdf_dir, tmp_path / "all", HashingEmbedder())
    assert {d["doc_id"] for d in everything["documents"]} == {"TEST-FG", "OTHER"}
    only_one = build_index(pdf_dir, tmp_path / "one", HashingEmbedder(), doc_ids=["TEST-FG"])
    assert [d["doc_id"] for d in only_one["documents"]] == ["TEST-FG"]
    with pytest.raises(FileNotFoundError, match="NOPE"):
        build_index(pdf_dir, tmp_path / "none", HashingEmbedder(), doc_ids=["NOPE"])


def test_retriever_refuses_mismatched_embedder(pdf_dir, tmp_path):
    build_index(pdf_dir, tmp_path / "index", HashingEmbedder(512))
    with pytest.raises(ValueError, match="rebuild"):
        SOPRetriever(tmp_path / "index", HashingEmbedder(256))
