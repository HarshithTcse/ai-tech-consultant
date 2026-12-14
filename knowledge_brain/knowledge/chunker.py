"""Structure-aware chunking of SQLite articles and linked screenshot analyses."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import re
from typing import Any

from knowledge_brain.db.models import Article, ArticleImageRecord, ImageProcessingStatus

_WHITESPACE_RE = re.compile(r"\s+")


class ChunkKind(str, Enum):
    """Source type of an indexed knowledge chunk."""

    TEXT = "text"
    IMAGE = "image"


@dataclass(frozen=True, slots=True)
class KnowledgeChunk:
    """Single deterministic, citation-bearing chunk ready for embedding and Chroma."""

    chroma_id: str
    article_db_id: int
    article_id: str | None
    article_url: str
    canonical_url: str | None
    title: str | None
    category: str | None
    folder: str | None
    breadcrumbs: tuple[str, ...]
    section_heading: str | None
    chunk_index: int
    chunk_kind: ChunkKind
    text: str
    raw_text: str
    chunk_hash: str
    chunker_version: str
    image_analysis_id: int | None = None
    image_src: str | None = None
    image_alt: str | None = None

    def to_chroma_metadata(self) -> dict[str, str | int | float | bool]:
        """Serialize flat scalar metadata accepted by ChromaDB."""
        meta: dict[str, str | int | float | bool] = {
            "article_db_id": self.article_db_id,
            "article_url": self.article_url,
            "chunk_index": self.chunk_index,
            "chunk_kind": self.chunk_kind.value,
            "chunk_hash": self.chunk_hash,
            "chunker_version": self.chunker_version,
        }
        if self.article_id is not None:
            meta["article_id"] = self.article_id
        if self.canonical_url is not None:
            meta["canonical_url"] = self.canonical_url
        if self.title is not None:
            meta["title"] = self.title
        if self.category is not None:
            meta["category"] = self.category
        if self.folder is not None:
            meta["folder"] = self.folder
        if self.breadcrumbs:
            meta["breadcrumbs_text"] = " > ".join(self.breadcrumbs)
        if self.section_heading is not None:
            meta["section_heading"] = self.section_heading
        if self.image_analysis_id is not None:
            meta["image_analysis_id"] = self.image_analysis_id
        if self.image_src is not None:
            meta["image_src"] = self.image_src
        if self.image_alt is not None:
            meta["image_alt"] = self.image_alt
        return meta


def _normalize_space(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _build_citation_header(
    *,
    title: str | None,
    category: str | None,
    folder: str | None,
    section_heading: str | None,
) -> str:
    lines: list[str] = []
    if title:
        lines.append(f"Article: {title}")
    hierarchy = [part for part in (category, folder) if part]
    if hierarchy:
        lines.append(f"Topic: {' > '.join(hierarchy)}")
    if section_heading:
        lines.append(f"Section: {section_heading}")
    return "\n".join(lines)


def _split_oversized_unit(
    unit: str,
    *,
    max_chars: int,
    overlap_chars: int,
) -> list[str]:
    if len(unit) <= max_chars:
        return [unit]

    words = unit.split(" ")
    pieces: list[str] = []
    current_words: list[str] = []
    current_len = 0

    for word in words:
        if len(word) > max_chars:
            if current_words:
                pieces.append(" ".join(current_words))
                current_words = []
                current_len = 0
            step = max(1, max_chars - overlap_chars)
            for start in range(0, len(word), step):
                pieces.append(word[start : start + max_chars])
            continue

        added_len = len(word) if not current_words else len(word) + 1
        if current_words and current_len + added_len > max_chars:
            flushed = " ".join(current_words)
            pieces.append(flushed)
            if overlap_chars > 0:
                tail_words: list[str] = []
                tail_len = 0
                for prev_word in reversed(current_words):
                    extra = len(prev_word) if not tail_words else len(prev_word) + 1
                    if tail_len + extra > overlap_chars:
                        break
                    tail_words.append(prev_word)
                    tail_len += extra
                current_words = list(reversed(tail_words))
                current_len = tail_len
            else:
                current_words = []
                current_len = 0

        if current_words and current_len + 1 + len(word) > max_chars:
            current_words = []
            current_len = 0

        current_words.append(word)
        current_len += len(word) if len(current_words) == 1 else len(word) + 1

    if current_words:
        pieces.append(" ".join(current_words))

    return pieces


def _tail_overlap(text: str, overlap_chars: int) -> str:
    if overlap_chars <= 0 or not text:
        return ""
    if len(text) <= overlap_chars:
        return text
    candidate = text[-overlap_chars:]
    first_space = candidate.find(" ")
    if 0 <= first_space < len(candidate) - 1:
        trimmed = candidate[first_space + 1 :].strip()
        if trimmed:
            return trimmed
    return candidate.strip()


def split_units_with_overlap(
    units: list[str],
    *,
    max_chunk_chars: int,
    chunk_overlap_chars: int,
) -> list[str]:
    """Pack text units into bounded chunks while preserving trailing overlap."""
    if max_chunk_chars < 1:
        raise ValueError("max_chunk_chars must be positive")
    if chunk_overlap_chars < 0 or chunk_overlap_chars >= max_chunk_chars:
        raise ValueError("chunk_overlap_chars must be >= 0 and < max_chunk_chars")

    normalized_units: list[str] = []
    for unit in units:
        cleaned = unit.strip()
        if not cleaned:
            continue
        normalized_units.extend(
            _split_oversized_unit(
                cleaned,
                max_chars=max_chunk_chars,
                overlap_chars=chunk_overlap_chars,
            )
        )

    if not normalized_units:
        return []

    chunks: list[str] = []
    current_parts: list[str] = []
    current_len = 0

    for unit in normalized_units:
        separator_len = 2 if current_parts else 0
        if current_parts and current_len + separator_len + len(unit) > max_chunk_chars:
            flushed = "\n\n".join(current_parts)
            chunks.append(flushed)
            overlap = _tail_overlap(flushed, chunk_overlap_chars)
            if overlap and len(overlap) + 2 + len(unit) <= max_chunk_chars:
                current_parts = [overlap, unit]
                current_len = len(overlap) + 2 + len(unit)
            else:
                current_parts = [unit]
                current_len = len(unit)
        else:
            current_parts.append(unit)
            current_len += separator_len + len(unit)

    if current_parts:
        chunks.append("\n\n".join(current_parts))

    return chunks


def _extract_section_units(section: dict[str, Any]) -> list[str]:
    units: list[str] = []
    blocks = section.get("blocks") or []
    if blocks:
        for block in blocks:
            kind = block.get("kind")
            if kind == "paragraph":
                text = _normalize_space(str(block.get("text", "")))
                if text:
                    units.append(text)
            elif kind == "list":
                items = [
                    _normalize_space(str(item))
                    for item in (block.get("items") or [])
                    if _normalize_space(str(item))
                ]
                if items:
                    ordered = bool(block.get("ordered", False))
                    lines = [
                        f"{idx}. {item}" if ordered else f"- {item}"
                        for idx, item in enumerate(items, start=1)
                    ]
                    units.append("\n".join(lines))
        return units

    for para in section.get("paragraphs") or []:
        text = _normalize_space(str(para))
        if text:
            units.append(text)
    for lst in section.get("lists") or []:
        items = [
            _normalize_space(str(item))
            for item in (lst.get("items") or [])
            if _normalize_space(str(item))
        ]
        if items:
            ordered = bool(lst.get("ordered", False))
            lines = [
                f"{idx}. {item}" if ordered else f"- {item}"
                for idx, item in enumerate(items, start=1)
            ]
            units.append("\n".join(lines))
    return units


def _format_image_body(image_record: ArticleImageRecord) -> str:
    analysis = image_record.analysis
    if analysis is None:
        return ""

    parts: list[str] = []
    if image_record.alt:
        parts.append(f"Screenshot alt text: {image_record.alt}")
    if analysis.description:
        parts.append(f"Screenshot description: {analysis.description}")
    if analysis.extracted_instructions_json:
        steps = "\n".join(
            f"{idx}. {step}"
            for idx, step in enumerate(analysis.extracted_instructions_json, start=1)
            if str(step).strip()
        )
        if steps:
            parts.append(f"Screenshot steps:\n{steps}")
    if analysis.ui_elements_json:
        elements = ", ".join(
            str(el).strip()
            for el in analysis.ui_elements_json
            if str(el).strip()
        )
        if elements:
            parts.append(f"Visible UI elements: {elements}")
    if analysis.visible_text:
        parts.append(f"Visible text: {analysis.visible_text}")

    return "\n\n".join(parts)


def compute_article_index_signature(
    article: Article,
    *,
    embedding_model: str,
    chunker_version: str,
    max_chunk_chars: int,
    chunk_overlap_chars: int,
) -> str:
    """Compute a stable signature covering article content, image analyses, and config."""
    completed_images: list[dict[str, Any]] = []
    for img in sorted(article.images, key=lambda rec: (rec.position, rec.id)):
        if (
            img.status == ImageProcessingStatus.COMPLETED.value
            and img.analysis is not None
        ):
            completed_images.append(
                {
                    "image_record_id": img.id,
                    "src": img.src,
                    "alt": img.alt,
                    "section_heading": img.section_heading,
                    "image_sha256": img.image_sha256,
                    "analysis_id": img.analysis.id,
                    "analysis_model": img.analysis.model_name,
                    "prompt_version": img.analysis.prompt_version,
                }
            )

    payload = {
        "article_content_hash": article.content_hash,
        "embedding_model": embedding_model,
        "chunker_version": chunker_version,
        "max_chunk_chars": max_chunk_chars,
        "chunk_overlap_chars": chunk_overlap_chars,
        "completed_images": completed_images,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def chunk_article(
    article: Article,
    *,
    max_chunk_chars: int = 1200,
    chunk_overlap_chars: int = 180,
    chunker_version: str = "v1",
) -> list[KnowledgeChunk]:
    """Convert an Article and its completed ImageAnalysis records into KnowledgeChunks."""
    if article.id is None:
        raise ValueError("Article must be persisted (article.id is required) before chunking")

    breadcrumbs = tuple(
        str(item.get("label", "")).strip()
        for item in (article.breadcrumbs_json or [])
        if str(item.get("label", "")).strip()
    )

    chunks: list[KnowledgeChunk] = []
    chunk_counter = 0

    sections: list[dict[str, Any]] = list(article.sections_json or [])
    if not sections and article.main_text and article.main_text.strip():
        sections = [
            {
                "heading": None,
                "blocks": [{"kind": "paragraph", "text": article.main_text.strip()}],
            }
        ]

    for section in sections:
        section_heading_raw = section.get("heading")
        section_heading = (
            _normalize_space(str(section_heading_raw))
            if section_heading_raw is not None and str(section_heading_raw).strip()
            else None
        )
        units = _extract_section_units(section)
        if not units:
            continue

        header = _build_citation_header(
            title=article.title,
            category=article.category,
            folder=article.folder,
            section_heading=section_heading,
        )
        header_budget = len(header) + 2 if header else 0
        body_max_chars = max(120, max_chunk_chars - header_budget)
        body_overlap = min(chunk_overlap_chars, max(0, body_max_chars - 1))

        body_pieces = split_units_with_overlap(
            units,
            max_chunk_chars=body_max_chars,
            chunk_overlap_chars=body_overlap,
        )

        for body in body_pieces:
            full_text = f"{header}\n\n{body}" if header else body
            chroma_id = (
                f"art:{article.id}:v:{chunker_version}:{ChunkKind.TEXT.value}:{chunk_counter:04d}"
            )
            chunks.append(
                KnowledgeChunk(
                    chroma_id=chroma_id,
                    article_db_id=article.id,
                    article_id=article.article_id,
                    article_url=article.url,
                    canonical_url=article.canonical_url,
                    title=article.title,
                    category=article.category,
                    folder=article.folder,
                    breadcrumbs=breadcrumbs,
                    section_heading=section_heading,
                    chunk_index=chunk_counter,
                    chunk_kind=ChunkKind.TEXT,
                    text=full_text,
                    raw_text=body,
                    chunk_hash=_sha256_text(full_text),
                    chunker_version=chunker_version,
                )
            )
            chunk_counter += 1

    # Emit chunks for completed screenshot analyses linked to this article
    for img in sorted(article.images, key=lambda rec: (rec.position, rec.id)):
        if (
            img.status != ImageProcessingStatus.COMPLETED.value
            or img.analysis is None
        ):
            continue
        image_body = _format_image_body(img)
        if not image_body:
            continue

        header = _build_citation_header(
            title=article.title,
            category=article.category,
            folder=article.folder,
            section_heading=img.section_heading,
        )
        header_budget = len(header) + 2 if header else 0
        body_max_chars = max(120, max_chunk_chars - header_budget)
        body_overlap = min(chunk_overlap_chars, max(0, body_max_chars - 1))

        for body in split_units_with_overlap(
            [image_body],
            max_chunk_chars=body_max_chars,
            chunk_overlap_chars=body_overlap,
        ):
            full_text = f"{header}\n\n{body}" if header else body
            chroma_id = (
                f"art:{article.id}:v:{chunker_version}:{ChunkKind.IMAGE.value}:{chunk_counter:04d}"
            )
            chunks.append(
                KnowledgeChunk(
                    chroma_id=chroma_id,
                    article_db_id=article.id,
                    article_id=article.article_id,
                    article_url=article.url,
                    canonical_url=article.canonical_url,
                    title=article.title,
                    category=article.category,
                    folder=article.folder,
                    breadcrumbs=breadcrumbs,
                    section_heading=img.section_heading,
                    chunk_index=chunk_counter,
                    chunk_kind=ChunkKind.IMAGE,
                    text=full_text,
                    raw_text=body,
                    chunk_hash=_sha256_text(full_text),
                    chunker_version=chunker_version,
                    image_analysis_id=img.analysis.id,
                    image_src=img.src,
                    image_alt=img.alt,
                )
            )
            chunk_counter += 1

    return chunks
