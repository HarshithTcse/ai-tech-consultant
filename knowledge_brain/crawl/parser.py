"""HTML parsing for Brilliant Directories Solution Center articles.

This module is strictly pure HTML parsing and stays independent of HTTP/network
retrieval.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import re
from typing import Literal
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from knowledge_brain.crawl.sitemap import SitemapEntry, SitemapUrlKind, classify_url

DEFAULT_SUPPORT_BASE_URL = "https://support.brilliantdirectories.com"

_ARTICLE_ID_FROM_URL_RE = re.compile(r"/support/solutions/articles/(\d+)(?:-|/|\\?|$)")
_ARTICLE_ID_FROM_SECTION_RE = re.compile(r"^article-show-(\d+)$")
_WHITESPACE_RE = re.compile(r"\s+")
_IGNORED_BODY_CLASSES = frozenset(
    {
        "the-article-link",
        "copy-link-to-section",
        "article-footer-content",
        "article-vote",
        "holiday-promos-banner",
    }
)
_IGNORED_IMAGE_URL_TOKENS = (
    "brilliant-directories-logo",
    "marketplacebannertest",
    "countdownmail.com",
    "spacer.gif",
)
_BLOCK_CONTAINER_TAGS = frozenset(
    {"h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "div", "blockquote", "pre", "figure", "section", "article"}
)


@dataclass(frozen=True, slots=True)
class BreadcrumbItem:
    """Single breadcrumb link/label in the article navigation hierarchy."""

    label: str
    url: str | None = None
    kind: SitemapUrlKind | None = None


@dataclass(frozen=True, slots=True)
class ArticleHeading:
    """Ordered heading extracted from the article body."""

    level: int
    text: str


@dataclass(frozen=True, slots=True)
class ArticleList:
    """Ordered or unordered list extracted from the article body."""

    ordered: bool
    items: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ArticleContentBlock:
    """Ordered paragraph or list block inside an article section."""

    kind: Literal["paragraph", "list"]
    text: str = ""
    items: tuple[str, ...] = ()
    ordered: bool = False


@dataclass(frozen=True, slots=True)
class ArticleImage:
    """Screenshot or content image extracted from inside the article body."""

    src: str
    alt: str | None = None
    data_id: str | None = None
    article_id: str | None = None
    article_url: str | None = None
    position: int = 0
    section_heading: str | None = None


@dataclass(frozen=True, slots=True)
class ArticleSection:
    """Structured content belonging to an article heading (or intro before first heading)."""

    heading: str | None = None
    heading_level: int | None = None
    paragraphs: tuple[str, ...] = ()
    lists: tuple[ArticleList, ...] = ()
    images: tuple[ArticleImage, ...] = ()
    blocks: tuple[ArticleContentBlock, ...] = ()


@dataclass(frozen=True, slots=True)
class ParsedArticle:
    """Structured representation of a Brilliant Directories support article."""

    article_id: str | None
    title: str | None
    canonical_url: str | None
    category: str | None
    folder: str | None
    breadcrumbs: tuple[BreadcrumbItem, ...] = ()
    main_text: str = ""
    headings: tuple[ArticleHeading, ...] = ()
    paragraphs: tuple[str, ...] = ()
    lists: tuple[ArticleList, ...] = ()
    sections: tuple[ArticleSection, ...] = ()
    images: tuple[ArticleImage, ...] = ()
    lastmod: datetime | None = None


@dataclass
class _MutableSection:
    """Internal accumulator used while walking #article-body in document order."""

    heading: str | None = None
    heading_level: int | None = None
    paragraphs: list[str] = field(default_factory=list)
    lists: list[ArticleList] = field(default_factory=list)
    images: list[ArticleImage] = field(default_factory=list)
    blocks: list[ArticleContentBlock] = field(default_factory=list)

    def has_content(self) -> bool:
        return (
            self.heading is not None
            or bool(self.paragraphs)
            or bool(self.lists)
            or bool(self.images)
        )

    def to_frozen(self) -> ArticleSection:
        return ArticleSection(
            heading=self.heading,
            heading_level=self.heading_level,
            paragraphs=tuple(self.paragraphs),
            lists=tuple(self.lists),
            images=tuple(self.images),
            blocks=tuple(self.blocks),
        )


def _normalize_text(raw: str) -> str:
    return _WHITESPACE_RE.sub(" ", raw).strip()


def _has_ignored_class(tag: Tag) -> bool:
    classes = tag.get("class")
    if not classes:
        return False
    if isinstance(classes, str):
        class_set = set(classes.split())
    else:
        class_set = set(classes)
    return bool(class_set & _IGNORED_BODY_CLASSES)


def _is_article_title_heading(tag: Tag) -> bool:
    if tag.name != "h1":
        return False
    classes = tag.get("class") or []
    if isinstance(classes, str):
        classes = classes.split()
    return "post-title" in classes


def _extract_canonical_url(
    soup: BeautifulSoup,
    *,
    source_url: str | None,
    base_url: str,
) -> str | None:
    canonical_link = soup.select_one('link[rel="canonical"][href]')
    if canonical_link:
        href = _normalize_text(str(canonical_link.get("href", "")))
        if href:
            return urljoin(base_url, href)

    og_url = soup.select_one('meta[property="og:url"][content]')
    if og_url:
        content = _normalize_text(str(og_url.get("content", "")))
        if content:
            return urljoin(base_url, content)

    permalink = soup.select_one("#article-body p.the-article-link a[href]")
    if permalink:
        href = _normalize_text(str(permalink.get("href", "")))
        if href:
            return urljoin(base_url, href)

    if source_url:
        return urljoin(base_url, source_url.strip())
    return None


def _extract_article_id_from_url(url: str | None) -> str | None:
    if not url:
        return None
    path = urlparse(url.strip()).path
    match = _ARTICLE_ID_FROM_URL_RE.search(path)
    if match:
        return match.group(1)
    return None


def _extract_article_id(
    soup: BeautifulSoup,
    *,
    canonical_url: str | None,
    source_url: str | None,
) -> str | None:
    for candidate_url in (canonical_url, source_url):
        article_id = _extract_article_id_from_url(candidate_url)
        if article_id:
            return article_id

    section_el = soup.select_one('section[id^="article-show-"]')
    if section_el:
        section_id = str(section_el.get("id", ""))
        match = _ARTICLE_ID_FROM_SECTION_RE.match(section_id)
        if match:
            return match.group(1)

    vote_el = soup.select_one("[data-article-id]")
    if vote_el:
        raw_id = _normalize_text(str(vote_el.get("data-article-id", "")))
        if raw_id:
            return raw_id

    return None


def _extract_title(soup: BeautifulSoup, body_container: Tag | None) -> str | None:
    if body_container is not None:
        post_title = body_container.select_one("h1.post-title")
        if post_title:
            text = _normalize_text(post_title.get_text(" ", strip=True))
            if text:
                return text

    page_post_title = soup.select_one("h1.post-title")
    if page_post_title:
        text = _normalize_text(page_post_title.get_text(" ", strip=True))
        if text:
            return text

    if body_container is not None:
        first_h1 = body_container.find("h1")
        if first_h1:
            text = _normalize_text(first_h1.get_text(" ", strip=True))
            if text:
                return text

    og_title = soup.select_one('meta[property="og:title"][content]')
    if og_title:
        text = _normalize_text(str(og_title.get("content", "")))
        if text:
            return text

    if soup.title and soup.title.string:
        raw_title = _normalize_text(soup.title.string)
        if raw_title:
            return _normalize_text(raw_title.split("|", 1)[0])

    return None


def _extract_breadcrumbs(
    soup: BeautifulSoup,
    *,
    base_url: str,
) -> tuple[tuple[BreadcrumbItem, ...], str | None, str | None]:
    container = soup.select_one(".breadcrumb, nav[aria-label='breadcrumb']")
    if container is None:
        return (), None, None

    items: list[BreadcrumbItem] = []
    links = container.find_all("a")
    if links:
        for link in links:
            label = _normalize_text(link.get_text(" ", strip=True))
            if not label:
                continue
            raw_href = _normalize_text(str(link.get("href", "")))
            resolved_url = (
                urljoin(base_url, raw_href)
                if raw_href and not raw_href.startswith("#")
                else None
            )
            kind = classify_url(resolved_url) if resolved_url else None
            items.append(BreadcrumbItem(label=label, url=resolved_url, kind=kind))
    else:
        for child in container.find_all(["li", "span"], recursive=False):
            label = _normalize_text(child.get_text(" ", strip=True))
            if label:
                items.append(BreadcrumbItem(label=label))

    category: str | None = None
    folder: str | None = None

    for item in items:
        if item.kind == SitemapUrlKind.CATEGORY and category is None:
            category = item.label
        elif item.kind == SitemapUrlKind.FOLDER and folder is None:
            folder = item.label

    if category is None or folder is None:
        non_home = [
            item
            for item in items
            if item.label.lower() not in {"solution home", "home"}
            and item.kind != SitemapUrlKind.ARTICLE
        ]
        if category is None and len(non_home) >= 1:
            category = non_home[0].label
        if folder is None and len(non_home) >= 2:
            folder = non_home[1].label

    return tuple(items), category, folder


def _is_valid_article_image_src(src: str) -> bool:
    if not src or src.startswith("data:"):
        return False
    lowered = src.lower()
    return not any(token in lowered for token in _IGNORED_IMAGE_URL_TOKENS)


def _extract_image(
    img_tag: Tag,
    *,
    base_url: str,
    article_id: str | None,
    article_url: str | None,
    position: int,
    section_heading: str | None,
) -> ArticleImage | None:
    raw_src = _normalize_text(str(img_tag.get("src", "")))
    if not raw_src:
        raw_src = _normalize_text(str(img_tag.get("data-src", "")))
    if not raw_src:
        return None

    resolved_src = urljoin(base_url, raw_src)
    if not _is_valid_article_image_src(resolved_src):
        return None

    raw_alt = img_tag.get("alt")
    alt = _normalize_text(str(raw_alt)) if raw_alt is not None else None
    if alt == "":
        alt = None

    raw_data_id = img_tag.get("data-id")
    data_id = _normalize_text(str(raw_data_id)) if raw_data_id is not None else None
    if data_id == "":
        data_id = None

    return ArticleImage(
        src=resolved_src,
        alt=alt,
        data_id=data_id,
        article_id=article_id,
        article_url=article_url,
        position=position,
        section_heading=section_heading,
    )


def _extract_list(list_tag: Tag) -> ArticleList | None:
    ordered = list_tag.name == "ol"
    items: list[str] = []
    for li in list_tag.find_all("li", recursive=False):
        text = _normalize_text(li.get_text(" ", strip=True))
        if text:
            items.append(text)
    if not items:
        return None
    return ArticleList(ordered=ordered, items=tuple(items))


def _contains_block_children(tag: Tag) -> bool:
    return any(
        isinstance(child, Tag) and child.name in _BLOCK_CONTAINER_TAGS
        for child in tag.children
    )


def _format_main_text(sections: tuple[ArticleSection, ...]) -> str:
    chunks: list[str] = []
    for section in sections:
        if section.heading:
            chunks.append(section.heading)
        for block in section.blocks:
            if block.kind == "paragraph" and block.text:
                chunks.append(block.text)
            elif block.kind == "list" and block.items:
                for idx, item in enumerate(block.items, start=1):
                    prefix = f"{idx}." if block.ordered else "-"
                    chunks.append(f"{prefix} {item}")
    return "\n\n".join(chunks)


def parse_article_html(
    html: str | bytes,
    *,
    source_url: str | None = None,
    sitemap_entry: SitemapEntry | None = None,
    base_url: str = DEFAULT_SUPPORT_BASE_URL,
) -> ParsedArticle:
    """Parse a Brilliant Directories article HTML page into structured data."""
    effective_source_url = source_url or (sitemap_entry.url if sitemap_entry else None)
    lastmod = sitemap_entry.lastmod if sitemap_entry else None

    if isinstance(html, bytes):
        html_text = html.decode("utf-8-sig", errors="replace")
    else:
        html_text = html.lstrip("\ufeff")

    if not html_text.strip():
        return ParsedArticle(
            article_id=_extract_article_id_from_url(effective_source_url),
            title=None,
            canonical_url=effective_source_url,
            category=None,
            folder=None,
            lastmod=lastmod,
        )

    soup = BeautifulSoup(html_text, "lxml")
    body_container = soup.select_one("#article-body")
    if body_container is None:
        body_container = soup.select_one("article.article-body")

    canonical_url = _extract_canonical_url(
        soup,
        source_url=effective_source_url,
        base_url=base_url,
    )
    article_id = _extract_article_id(
        soup,
        canonical_url=canonical_url,
        source_url=effective_source_url,
    )
    title = _extract_title(soup, body_container)
    breadcrumbs, category, folder = _extract_breadcrumbs(soup, base_url=base_url)

    if body_container is None:
        return ParsedArticle(
            article_id=article_id,
            title=title,
            canonical_url=canonical_url,
            category=category,
            folder=folder,
            breadcrumbs=breadcrumbs,
            lastmod=lastmod,
        )

    sections: list[_MutableSection] = []
    current_section = _MutableSection()
    headings: list[ArticleHeading] = []
    paragraphs: list[str] = []
    lists: list[ArticleList] = []
    images: list[ArticleImage] = []

    def _record_images_in_tag(tag: Tag) -> None:
        img_tags = [tag] if tag.name == "img" else tag.find_all("img")
        for img_tag in img_tags:
            if any(
                isinstance(parent, Tag) and _has_ignored_class(parent)
                for parent in img_tag.parents
            ):
                continue
            image = _extract_image(
                img_tag,
                base_url=base_url,
                article_id=article_id,
                article_url=canonical_url,
                position=len(images),
                section_heading=current_section.heading,
            )
            if image is not None:
                images.append(image)
                current_section.images.append(image)

    def _walk(node: Tag) -> None:
        nonlocal current_section
        for child in node.children:
            if not isinstance(child, Tag):
                continue
            if child.name in {"script", "style", "noscript", "svg"}:
                continue
            if _has_ignored_class(child):
                continue
            if _is_article_title_heading(child):
                continue

            if child.name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                heading_text = _normalize_text(child.get_text(" ", strip=True))
                _record_images_in_tag(child)
                if heading_text:
                    if current_section.has_content():
                        sections.append(current_section)
                    level = int(child.name[1])
                    headings.append(ArticleHeading(level=level, text=heading_text))
                    current_section = _MutableSection(
                        heading=heading_text,
                        heading_level=level,
                    )
                continue

            if child.name in {"p", "pre"}:
                _record_images_in_tag(child)
                para_text = _normalize_text(child.get_text(" ", strip=True))
                if para_text:
                    paragraphs.append(para_text)
                    current_section.paragraphs.append(para_text)
                    current_section.blocks.append(
                        ArticleContentBlock(kind="paragraph", text=para_text)
                    )
                continue

            if child.name in {"ul", "ol"}:
                _record_images_in_tag(child)
                article_list = _extract_list(child)
                if article_list is not None:
                    lists.append(article_list)
                    current_section.lists.append(article_list)
                    current_section.blocks.append(
                        ArticleContentBlock(
                            kind="list",
                            items=article_list.items,
                            ordered=article_list.ordered,
                        )
                    )
                continue

            if child.name == "img":
                _record_images_in_tag(child)
                continue

            if _contains_block_children(child):
                _walk(child)
            else:
                _record_images_in_tag(child)
                block_text = _normalize_text(child.get_text(" ", strip=True))
                if block_text:
                    paragraphs.append(block_text)
                    current_section.paragraphs.append(block_text)
                    current_section.blocks.append(
                        ArticleContentBlock(kind="paragraph", text=block_text)
                    )

    _walk(body_container)
    if current_section.has_content():
        sections.append(current_section)

    frozen_sections = tuple(sec.to_frozen() for sec in sections)
    main_text = _format_main_text(frozen_sections)

    return ParsedArticle(
        article_id=article_id,
        title=title,
        canonical_url=canonical_url,
        category=category,
        folder=folder,
        breadcrumbs=breadcrumbs,
        main_text=main_text,
        headings=tuple(headings),
        paragraphs=tuple(paragraphs),
        lists=tuple(lists),
        sections=frozen_sections,
        images=tuple(images),
        lastmod=lastmod,
    )
