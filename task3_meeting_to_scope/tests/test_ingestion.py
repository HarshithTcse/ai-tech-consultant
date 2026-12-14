"""Unit tests for Task 3 Stage 2 transcript ingestion and deterministic chunking."""

from __future__ import annotations

from pathlib import Path
import sys

import pytest
from pypdf import PdfWriter

_TASK3_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = str(_TASK3_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from meeting_to_scope.ingestion import (
    EmptyTranscriptError,
    TranscriptFileNotFoundError,
    TranscriptFormat,
    UnreadableTranscriptError,
    UnsupportedTranscriptFormatError,
    chunk_transcript,
    ingest_transcript,
)


def test_ingest_txt_and_markdown_preserves_titles_and_headings(tmp_path: Path) -> None:
    txt_file = tmp_path / "meeting_02_followup.txt"
    txt_file.write_text(
        "MEETING 2 NOTES\n\n"
        "1. Membership Grace Period\n"
        "Q1: Should unpaid profiles stay visible?\n"
        "Client: Yes, keep them visible during the grace period.\n\n"
        "2. Office Payments\n"
        "Client: Members can pay cash or cheque at the office.\n",
        encoding="utf-8",
    )

    doc_txt = ingest_transcript(txt_file)
    assert doc_txt.file_format == TranscriptFormat.TXT
    assert doc_txt.meeting_number == 2
    assert doc_txt.title == "MEETING 2 NOTES"
    assert len(doc_txt.pages) == 1
    assert doc_txt.pages[0].page_number == 1
    assert "1. Membership Grace Period" in doc_txt.headings
    assert "2. Office Payments" in doc_txt.headings

    md_file = tmp_path / "notes.md"
    md_file.write_text(
        "# Client Discovery Meeting 3\n\n"
        "## Public Directory Search\n"
        "Visitors can filter by area and business category.\n\n"
        "## Notifications\n"
        "WhatsApp reminders are planned for Phase 2.\n",
        encoding="utf-8",
    )

    doc_md = ingest_transcript(md_file, meeting_number=3)
    assert doc_md.file_format == TranscriptFormat.MARKDOWN
    assert doc_md.meeting_number == 3
    assert doc_md.title == "Client Discovery Meeting 3"
    assert doc_md.headings == [
        "Client Discovery Meeting 3",
        "Public Directory Search",
        "Notifications",
    ]


def test_ingest_real_meeting_pdf_preserves_pages_and_headings() -> None:
    pdf_path = _TASK3_ROOT / "Meeting 1 Discovery Questions and Client Responses.pdf"
    assert pdf_path.exists(), f"Expected real Meeting 1 PDF at {pdf_path}"

    doc = ingest_transcript(pdf_path, meeting_number=1)
    assert doc.file_format == TranscriptFormat.PDF
    assert doc.meeting_number == 1
    assert len(doc.pages) == 14
    assert doc.pages[0].page_number == 1
    assert doc.pages[-1].page_number == 14
    assert "500 businesses" in doc.raw_text
    assert any("Introduction and Business Background" in h for h in doc.headings)


def test_ingest_rejects_missing_unsupported_empty_and_invalid_files(tmp_path: Path) -> None:
    with pytest.raises(TranscriptFileNotFoundError):
        ingest_transcript(tmp_path / "does_not_exist.txt")

    csv_file = tmp_path / "members.csv"
    csv_file.write_text("name,email\nAcme,a@example.com\n", encoding="utf-8")
    with pytest.raises(UnsupportedTranscriptFormatError):
        ingest_transcript(csv_file)

    empty_txt = tmp_path / "empty.txt"
    empty_txt.write_text("   \n\t\n", encoding="utf-8")
    with pytest.raises(EmptyTranscriptError):
        ingest_transcript(empty_txt)

    binary_txt = tmp_path / "binary.txt"
    binary_txt.write_bytes(b"hello\x00world")
    with pytest.raises(UnreadableTranscriptError):
        ingest_transcript(binary_txt)

    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4 corrupted-not-a-valid-xref")
    with pytest.raises(UnreadableTranscriptError):
        ingest_transcript(bad_pdf)

    blank_pdf = tmp_path / "blank.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with blank_pdf.open("wb") as handle:
        writer.write(handle)
    with pytest.raises(EmptyTranscriptError):
        ingest_transcript(blank_pdf)


def test_deterministic_chunking_overlap_and_page_provenance(tmp_path: Path) -> None:
    md_file = tmp_path / "meeting_01_long.md"
    sections = []
    for idx in range(1, 7):
        sections.append(
            f"## Section {idx}: Topic {idx}\n"
            f"Q{idx}: What should happen for feature {idx}?\n"
            f"Client: Feature {idx} must let approved members update their listing details. "
            f"Please keep the workflow straightforward for our two office staff.\n"
        )
    md_file.write_text("# Meeting 1 Transcript\n\n" + "\n".join(sections), encoding="utf-8")
    doc = ingest_transcript(md_file, meeting_number=1)

    chunks_a = chunk_transcript(doc, chunk_size=360, chunk_overlap=120)
    chunks_b = chunk_transcript(doc, chunk_size=360, chunk_overlap=120)

    assert len(chunks_a) >= 3
    # Determinism check
    assert [c.model_dump() for c in chunks_a] == [c.model_dump() for c in chunks_b]

    # Overlap check: trailing sentence or line from chunk i overlaps start of chunk i+1
    for prev_chunk, next_chunk in zip(chunks_a, chunks_a[1:]):
        assert prev_chunk.meeting_number == 1
        assert next_chunk.meeting_number == 1
        assert prev_chunk.total_chunks == len(chunks_a)
        assert prev_chunk.page_start == 1
        assert prev_chunk.format_source_ref().startswith("Meeting 1, p.")
        prev_tail_sentence = prev_chunk.text.splitlines()[-1].split(". ")[-1]
        assert prev_tail_sentence in next_chunk.text

    # Every section number is preserved across chunks (no silent discarding)
    combined = "\n".join(c.text for c in chunks_a)
    for idx in range(1, 7):
        assert f"feature {idx}" in combined


def test_chunk_pdf_tracks_exact_page_ranges_and_rejects_bad_params(tmp_path: Path) -> None:
    pdf_path = _TASK3_ROOT / "Meeting 3 Scope Validation and Final Approval.pdf"
    doc = ingest_transcript(pdf_path, meeting_number=3)
    chunks = chunk_transcript(doc, chunk_size=2200, chunk_overlap=200)

    assert len(chunks) >= 2
    assert chunks[0].page_start == 1
    assert any(c.page_end > 1 for c in chunks)
    assert all(c.page_numbers == sorted(set(c.page_numbers)) for c in chunks)

    with pytest.raises(ValueError):
        chunk_transcript(doc, chunk_size=0, chunk_overlap=0)
    with pytest.raises(ValueError):
        chunk_transcript(doc, chunk_size=500, chunk_overlap=500)
    with pytest.raises(ValueError):
        chunk_transcript(doc, chunk_size=500, chunk_overlap=-1)
