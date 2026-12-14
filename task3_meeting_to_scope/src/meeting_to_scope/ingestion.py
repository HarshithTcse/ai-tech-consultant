"""Transcript ingestion (PDF, TXT, Markdown) and deterministic chunking for Task 3."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
import re
from typing import Sequence

from pydantic import BaseModel, Field, model_validator
from pypdf import PdfReader
from pypdf.errors import PdfReadError


class TranscriptIngestionError(Exception):
    """Base error raised when a transcript cannot be ingested or chunked."""


class TranscriptFileNotFoundError(TranscriptIngestionError, FileNotFoundError):
    """Raised when the specified transcript file does not exist."""


class UnsupportedTranscriptFormatError(TranscriptIngestionError):
    """Raised when the transcript file extension is not supported."""


class EmptyTranscriptError(TranscriptIngestionError):
    """Raised when a transcript file contains no extractable text."""


class UnreadableTranscriptError(TranscriptIngestionError):
    """Raised when a transcript file is corrupted, encrypted, or binary/unreadable."""


class TranscriptFormat(str, Enum):
    PDF = "pdf"
    TXT = "txt"
    MARKDOWN = "markdown"


class TranscriptPage(BaseModel):
    """Single logical page extracted from a transcript."""

    page_number: int = Field(ge=1)
    text: str
    headings: list[str] = Field(default_factory=list)


class TranscriptDocument(BaseModel):
    """Normalized representation of an ingested meeting transcript."""

    source_file: str = Field(min_length=1)
    file_format: TranscriptFormat
    meeting_number: int | None = Field(default=None, ge=1)
    title: str = Field(min_length=1)
    pages: list[TranscriptPage] = Field(min_length=1)
    raw_text: str = Field(min_length=1)
    headings: list[str] = Field(default_factory=list)


class TranscriptChunk(BaseModel):
    """Deterministic transcript chunk with full meeting and page provenance."""

    chunk_id: str = Field(min_length=1)
    chunk_index: int = Field(ge=0)
    total_chunks: int = Field(ge=1)
    source_file: str = Field(min_length=1)
    meeting_number: int | None = Field(default=None, ge=1)
    meeting_title: str = Field(min_length=1)
    section_heading: str | None = None
    page_start: int = Field(ge=1)
    page_end: int = Field(ge=1)
    page_numbers: list[int] = Field(min_length=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    text: str = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_ranges(self) -> "TranscriptChunk":
        if self.page_end < self.page_start:
            raise ValueError("page_end cannot be less than page_start")
        if self.char_end < self.char_start:
            raise ValueError("char_end cannot be less than char_start")
        return self

    def format_source_ref(self) -> str:
        """Return a human-readable citation string such as 'Meeting 1, p. 3-4'."""
        meeting_part = (
            f"Meeting {self.meeting_number}"
            if self.meeting_number is not None
            else Path(self.source_file).name
        )
        if self.page_start == self.page_end:
            return f"{meeting_part}, p. {self.page_start}"
        return f"{meeting_part}, pp. {self.page_start}-{self.page_end}"


_SUPPORTED_EXTENSIONS: dict[str, TranscriptFormat] = {
    ".pdf": TranscriptFormat.PDF,
    ".txt": TranscriptFormat.TXT,
    ".md": TranscriptFormat.MARKDOWN,
    ".markdown": TranscriptFormat.MARKDOWN,
}

_MD_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")
_NUMBERED_SECTION_RE = re.compile(r"^\s*(\d{1,2})\.\s+([A-Z][A-Za-z0-9 &/\-,()]{3,80})\s*$")
_QA_BOUNDARY_RE = re.compile(
    r"^\s*(?:\d{1,3}\.\s+|(?:Q\d*|Question\s*\d*|A\d*|Answer|Consultant|Client|Speaker\s*\d*)\s*[:\-])",
    re.IGNORECASE,
)
_MEETING_NUM_RE = re.compile(r"\bmeeting[_\s\-]*(\d+)\b", re.IGNORECASE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _detect_format(path: Path) -> TranscriptFormat:
    suffix = path.suffix.lower()
    fmt = _SUPPORTED_EXTENSIONS.get(suffix)
    if fmt is None:
        supported = ", ".join(sorted(_SUPPORTED_EXTENSIONS))
        raise UnsupportedTranscriptFormatError(
            f"Unsupported transcript format '{suffix or '<none>'}' for '{path.name}'. "
            f"Supported extensions: {supported}"
        )
    return fmt


def _is_heading_line(line: str, file_format: TranscriptFormat) -> str | None:
    stripped = line.strip()
    if not stripped:
        return None
    md_match = _MD_HEADING_RE.match(stripped)
    if md_match:
        return md_match.group(2).strip()
    if file_format != TranscriptFormat.MARKDOWN:
        # Match numbered section titles like "1. Introduction and Business Background"
        # while avoiding numbered questions ending with '?'.
        num_match = _NUMBERED_SECTION_RE.match(stripped)
        if num_match and not stripped.endswith("?"):
            return stripped
        # Match standalone uppercase titles (e.g. "REQUIREMENTS DISCOVERY — TASK 3")
        if (
            4 <= len(stripped) <= 90
            and any(ch.isalpha() for ch in stripped)
            and stripped == stripped.upper()
            and not stripped.endswith("?")
        ):
            return stripped
    return None


def _extract_headings(text: str, file_format: TranscriptFormat) -> list[str]:
    seen: set[str] = set()
    headings: list[str] = []
    for line in text.splitlines():
        heading = _is_heading_line(line, file_format)
        if heading and heading not in seen:
            seen.add(heading)
            headings.append(heading)
    return headings


def _infer_meeting_number(path: Path, text: str) -> int | None:
    for candidate in (path.stem, text[:600]):
        match = _MEETING_NUM_RE.search(candidate)
        if match:
            num = int(match.group(1))
            if num >= 1:
                return num
    return None


def _infer_title(path: Path, headings: Sequence[str], raw_text: str) -> str:
    for h in headings:
        if len(h) >= 4:
            return h
    for line in raw_text.splitlines():
        cleaned = line.strip()
        if cleaned:
            return cleaned[:120]
    return path.stem or path.name


def _read_text_file(path: Path) -> str:
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        raise UnreadableTranscriptError(f"Failed to read '{path}': {exc}") from exc

    if b"\x00" in raw_bytes:
        raise UnreadableTranscriptError(
            f"File '{path.name}' appears to contain binary data (null bytes) and is not a readable text transcript."
        )

    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue

    raise UnreadableTranscriptError(
        f"File '{path.name}' could not be decoded as UTF-8 or CP1252 text."
    )


def _read_pdf_pages(path: Path) -> list[TranscriptPage]:
    try:
        reader = PdfReader(str(path))
    except PdfReadError as exc:
        raise UnreadableTranscriptError(f"Corrupted or invalid PDF '{path.name}': {exc}") from exc
    except OSError as exc:
        raise UnreadableTranscriptError(f"Failed to open PDF '{path.name}': {exc}") from exc
    except Exception as exc:  # pragma: no cover - defensive guard for pypdf internals
        raise UnreadableTranscriptError(f"Unexpected error reading PDF '{path.name}': {exc}") from exc

    if getattr(reader, "is_encrypted", False):
        try:
            decrypted = reader.decrypt("")
        except Exception as exc:
            raise UnreadableTranscriptError(f"PDF '{path.name}' is encrypted and unreadable: {exc}") from exc
        if not decrypted:
            raise UnreadableTranscriptError(f"PDF '{path.name}' is encrypted and requires a password.")

    pages: list[TranscriptPage] = []
    for idx, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            raise UnreadableTranscriptError(
                f"Failed to extract text from '{path.name}' page {idx}: {exc}"
            ) from exc
        normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
        headings = _extract_headings(normalized, TranscriptFormat.PDF)
        pages.append(TranscriptPage(page_number=idx, text=normalized, headings=headings))

    if not any(p.text for p in pages):
        raise EmptyTranscriptError(
            f"PDF '{path.name}' contains {len(pages)} page(s) with no extractable text."
        )
    return pages


def ingest_transcript(
    file_path: Path | str,
    *,
    meeting_number: int | None = None,
    title: str | None = None,
) -> TranscriptDocument:
    """Ingest a PDF, TXT, or Markdown transcript while preserving headings and page numbers."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise TranscriptFileNotFoundError(f"Transcript file not found: {path}")

    file_format = _detect_format(path)

    if file_format == TranscriptFormat.PDF:
        pages = _read_pdf_pages(path)
    else:
        content = _read_text_file(path).replace("\r\n", "\n").replace("\r", "\n").strip()
        if not content:
            raise EmptyTranscriptError(f"Transcript file '{path.name}' is empty.")
        headings = _extract_headings(content, file_format)
        pages = [TranscriptPage(page_number=1, text=content, headings=headings)]

    raw_text = "\n\n".join(p.text for p in pages if p.text).strip()
    if not raw_text:
        raise EmptyTranscriptError(f"Transcript file '{path.name}' contains no readable text.")

    all_headings: list[str] = []
    seen_headings: set[str] = set()
    for page in pages:
        for heading in page.headings:
            if heading not in seen_headings:
                seen_headings.add(heading)
                all_headings.append(heading)

    resolved_meeting_number = (
        meeting_number if meeting_number is not None else _infer_meeting_number(path, raw_text)
    )
    resolved_title = title.strip() if title and title.strip() else _infer_title(path, all_headings, raw_text)

    return TranscriptDocument(
        source_file=str(path),
        file_format=file_format,
        meeting_number=resolved_meeting_number,
        title=resolved_title,
        pages=pages,
        raw_text=raw_text,
        headings=all_headings,
    )


class _Segment(BaseModel):
    text: str
    page_number: int
    section_heading: str | None
    is_boundary: bool
    char_start: int
    char_end: int


def _split_oversized_text(text: str, max_len: int) -> list[str]:
    """Split text cleanly at sentence or word boundaries without dropping characters."""
    if len(text) <= max_len:
        return [text]

    sentences = _SENTENCE_SPLIT_RE.split(text)
    pieces: list[str] = []
    current = ""
    for sentence in sentences:
        if len(sentence) > max_len:
            if current:
                pieces.append(current)
                current = ""
            # Fallback to word boundaries for an unusually long sentence.
            words = sentence.split(" ")
            word_buf = ""
            for word in words:
                if len(word) > max_len:
                    if word_buf:
                        pieces.append(word_buf)
                        word_buf = ""
                    for i in range(0, len(word), max_len):
                        pieces.append(word[i : i + max_len])
                elif not word_buf:
                    word_buf = word
                elif len(word_buf) + 1 + len(word) <= max_len:
                    word_buf = f"{word_buf} {word}"
                else:
                    pieces.append(word_buf)
                    word_buf = word
            if word_buf:
                pieces.append(word_buf)
        elif not current:
            current = sentence
        elif len(current) + 1 + len(sentence) <= max_len:
            current = f"{current} {sentence}"
        else:
            pieces.append(current)
            current = sentence

    if current:
        pieces.append(current)
    return pieces


def _extract_segments(document: TranscriptDocument, max_segment_size: int) -> list[_Segment]:
    segments: list[_Segment] = []
    active_heading: str | None = document.headings[0] if document.headings else None
    global_cursor = 0

    non_empty_pages = [p for p in document.pages if p.text]
    for page_idx, page in enumerate(non_empty_pages):
        if page_idx > 0:
            global_cursor += 2  # Account for "\n\n" between non-empty pages in raw_text.

        lines = page.text.splitlines()
        block_lines: list[str] = []
        block_is_boundary = False
        block_heading = active_heading
        block_offset = global_cursor
        page_cursor = 0

        def flush_block() -> None:
            nonlocal block_lines, block_is_boundary, block_heading
            if not block_lines:
                return
            block_text = "\n".join(block_lines).strip()
            if block_text:
                split_parts = _split_oversized_text(block_text, max_segment_size)
                local_offset = block_offset
                for part_idx, part in enumerate(split_parts):
                    part_len = len(part)
                    segments.append(
                        _Segment(
                            text=part,
                            page_number=page.page_number,
                            section_heading=block_heading,
                            is_boundary=block_is_boundary and part_idx == 0,
                            char_start=local_offset,
                            char_end=local_offset + part_len,
                        )
                    )
                    local_offset += part_len + 1
            block_lines = []
            block_is_boundary = False

        for line in lines:
            line_len = len(line)
            stripped = line.strip()
            heading = _is_heading_line(line, document.file_format)

            if not stripped:
                flush_block()
                page_cursor += line_len + 1
                block_offset = global_cursor + page_cursor
                continue

            if heading is not None:
                flush_block()
                active_heading = heading
                block_heading = active_heading
                block_is_boundary = True
                block_offset = global_cursor + page_cursor
                block_lines.append(line)
            elif _QA_BOUNDARY_RE.match(stripped) and block_lines:
                flush_block()
                block_heading = active_heading
                block_is_boundary = True
                block_offset = global_cursor + page_cursor
                block_lines.append(line)
            else:
                if not block_lines:
                    block_heading = active_heading
                    block_offset = global_cursor + page_cursor
                block_lines.append(line)

            page_cursor += line_len + 1

        flush_block()
        global_cursor += len(page.text)

    return segments


def _tail_overlap_segment(seg: _Segment, max_overlap: int) -> _Segment | None:
    """Build a trailing sentence/word overlap segment when the full segment exceeds chunk_overlap."""
    if max_overlap <= 0:
        return None
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(seg.text) if s.strip()]
    tail_parts: list[str] = []
    acc = 0
    for sentence in reversed(sentences):
        added = len(sentence) + (1 if tail_parts else 0)
        if acc + added > max_overlap:
            break
        tail_parts.insert(0, sentence)
        acc += added
    tail_text = " ".join(tail_parts).strip()
    if not tail_text:
        # Single sentence longer than max_overlap: take trailing complete words.
        words = seg.text.split(" ")
        word_parts: list[str] = []
        w_acc = 0
        for word in reversed(words):
            added = len(word) + (1 if word_parts else 0)
            if w_acc + added > max_overlap:
                break
            word_parts.insert(0, word)
            w_acc += added
        tail_text = " ".join(word_parts).strip()
    if not tail_text:
        return None
    start_offset = max(seg.char_start, seg.char_end - len(tail_text))
    return _Segment(
        text=tail_text,
        page_number=seg.page_number,
        section_heading=seg.section_heading,
        is_boundary=False,
        char_start=start_offset,
        char_end=seg.char_end,
    )


def chunk_transcript(
    document: TranscriptDocument,
    *,
    chunk_size: int = 3500,
    chunk_overlap: int = 350,
) -> list[TranscriptChunk]:
    """Deterministically chunk a TranscriptDocument on headings, paragraphs, and Q&A boundaries."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0")
    if chunk_overlap < 0:
        raise ValueError("chunk_overlap must be >= 0")
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")

    segments = _extract_segments(document, max_segment_size=chunk_size)
    if not segments:
        raise EmptyTranscriptError(f"Transcript '{document.source_file}' yielded no segments.")

    raw_chunks: list[list[_Segment]] = []
    pending_overlap: list[_Segment] = []
    idx = 0
    total = len(segments)

    while idx < total:
        selected: list[_Segment] = list(pending_overlap)
        pending_overlap = []
        current_len = sum(len(s.text) for s in selected) + max(0, len(selected) - 1) * 2
        cursor = idx
        primary_added = 0

        while cursor < total:
            seg = segments[cursor]
            added_len = len(seg.text) if not selected else 2 + len(seg.text)
            if primary_added > 0 and current_len + added_len > chunk_size:
                break
            # Prefer starting a fresh chunk at major heading boundaries once chunk is >= 50% full.
            if (
                primary_added > 0
                and seg.is_boundary
                and current_len >= chunk_size // 2
            ):
                break
            # If pending overlap would overflow with the next primary segment, drop overlap first.
            if primary_added == 0 and selected and current_len + added_len > chunk_size:
                selected = []
                current_len = 0
                added_len = len(seg.text)
            selected.append(seg)
            current_len += added_len
            cursor += 1
            primary_added += 1

        raw_chunks.append(selected)

        if cursor >= total:
            break

        # Build overlap from the tail of the current chunk while guaranteeing forward progress.
        if chunk_overlap == 0:
            idx = cursor
        else:
            overlap_chars = 0
            overlap_count = 0
            if len(selected) > 1:
                for seg in reversed(selected[1:]):
                    seg_len = len(seg.text) + (2 if overlap_count > 0 else 0)
                    if overlap_chars + seg_len > chunk_overlap:
                        break
                    overlap_chars += seg_len
                    overlap_count += 1
            if overlap_count > 0 and overlap_count < primary_added:
                idx = cursor - overlap_count
            else:
                tail_seg = _tail_overlap_segment(selected[-1], chunk_overlap)
                if tail_seg is not None:
                    pending_overlap = [tail_seg]
                idx = cursor

    total_chunks = len(raw_chunks)
    meeting_tag = f"m{document.meeting_number}" if document.meeting_number is not None else Path(document.source_file).stem
    result: list[TranscriptChunk] = []

    for chunk_idx, chunk_segs in enumerate(raw_chunks):
        page_numbers = sorted({s.page_number for s in chunk_segs})
        section_heading = next((s.section_heading for s in chunk_segs if s.section_heading), None)
        text = "\n\n".join(s.text for s in chunk_segs)
        result.append(
            TranscriptChunk(
                chunk_id=f"{meeting_tag}-chunk-{chunk_idx + 1:03d}",
                chunk_index=chunk_idx,
                total_chunks=total_chunks,
                source_file=document.source_file,
                meeting_number=document.meeting_number,
                meeting_title=document.title,
                section_heading=section_heading,
                page_start=page_numbers[0],
                page_end=page_numbers[-1],
                page_numbers=page_numbers,
                char_start=chunk_segs[0].char_start,
                char_end=chunk_segs[-1].char_end,
                text=text,
            )
        )

    return result
