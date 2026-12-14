"""Offline tests for Stage 3 article HTML parsing."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from knowledge_brain.crawl import (
    ArticleHeading,
    ArticleList,
    ParsedArticle,
    SitemapEntry,
    SitemapUrlKind,
    parse_article_html,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _read_fixture(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


def test_parse_normal_article_with_multiple_screenshots_and_hierarchy() -> None:
    sitemap_entry = SitemapEntry(
        url="https://support.brilliantdirectories.com/support/solutions/articles/5000558401-how-to-import-categories-via-csv-file",
        kind=SitemapUrlKind.ARTICLE,
        lastmod=datetime(2026, 12, 6, 8, 1, 4, tzinfo=timezone.utc),
    )
    article = parse_article_html(
        _read_fixture("article_normal_with_screenshots.html"),
        sitemap_entry=sitemap_entry,
    )

    assert isinstance(article, ParsedArticle)
    assert article.article_id == "5000558401"
    assert article.title == "How To Import Categories Via CSV File"
    assert (
        article.canonical_url
        == "https://support.brilliantdirectories.com/support/solutions/articles/5000558401-how-to-import-categories-via-csv-file"
    )
    assert article.lastmod == datetime(2026, 12, 6, 8, 1, 4, tzinfo=timezone.utc)

    assert article.category == "Section: My Members"
    assert article.folder == "Member Categories"
    assert [item.label for item in article.breadcrumbs] == [
        "Solution home",
        "Section: My Members",
        "Member Categories",
        "How To Import Categories Via CSV File",
    ]
    assert article.breadcrumbs[1].kind == SitemapUrlKind.CATEGORY
    assert article.breadcrumbs[2].kind == SitemapUrlKind.FOLDER
    assert article.breadcrumbs[3].kind == SitemapUrlKind.ARTICLE

    assert article.headings == (
        ArticleHeading(level=2, text="Step 1: Create The Category Structure in a CSV file"),
        ArticleHeading(level=3, text="Formatting Tips"),
        ArticleHeading(level=2, text="Step 2: Import The Category Structure"),
    )

    assert article.paragraphs == (
        "To import a category structure via CSV file, follow the steps below.",
        "This supports up to three tiers of categories.",
        "Upload the completed CSV inside the Admin dashboard.",
    )
    assert article.lists == (
        ArticleList(
            ordered=True,
            items=(
                "Download the Category Structure Import Template.",
                "Open the spreadsheet and expand column widths.",
                "Column A contains Top-Level Categories.",
            ),
        ),
        ArticleList(
            ordered=False,
            items=(
                "Save the file as UTF-8 CSV.",
                "Avoid blank header rows.",
            ),
        ),
    )

    assert len(article.sections) == 4
    assert article.sections[0].heading is None
    assert article.sections[1].heading == "Step 1: Create The Category Structure in a CSV file"
    assert article.sections[2].heading == "Formatting Tips"
    assert article.sections[3].heading == "Step 2: Import The Category Structure"

    # Heading and content order preserved in main_text, without permalink boilerplate
    assert "Link:" not in article.main_text
    assert article.main_text.index("Step 1:") < article.main_text.index("Formatting Tips")
    assert article.main_text.index("Formatting Tips") < article.main_text.index("Step 2:")

    # Multiple screenshots extracted with article relationship preserved
    assert len(article.images) == 3
    img1, img2, img3 = article.images
    assert img1.src == "https://s3.amazonaws.com/cdn.freshdesk.com/data/helpdesk/attachments/production/12074693982/original/template.png"
    assert img1.alt == "Category CSV template example"
    assert img1.data_id == "12074693982"
    assert img1.article_id == "5000558401"
    assert img1.article_url == article.canonical_url
    assert img1.position == 0
    assert img1.section_heading == "Step 1: Create The Category Structure in a CSV file"

    # Second image has missing alt text
    assert img2.alt is None
    assert img2.data_id == "12074694409"
    assert img2.position == 1
    assert img2.section_heading == "Formatting Tips"

    # Third image uses relative path resolved against base URL
    assert img3.src == "https://support.brilliantdirectories.com/support/assets/import-screen.png"
    assert img3.alt == "Import category modal"
    assert img3.data_id == "12074695000"
    assert img3.position == 2
    assert img3.section_heading == "Step 2: Import The Category Structure"


def test_parse_article_without_screenshots() -> None:
    article = parse_article_html(_read_fixture("article_no_screenshots.html"))

    assert article.article_id == "5000558357"
    assert article.title == "Can I Send A Mass Email Campaign Using Brilliant Directories?"
    assert (
        article.canonical_url
        == "https://support.brilliantdirectories.com/support/solutions/articles/5000558357-can-i-send-a-mass-email-campaign-using-brilliant-directories-"
    )
    assert article.category == "Section: Emails"
    assert article.folder == "Email FAQ"
    assert article.images == ()
    assert len(article.paragraphs) == 2


def test_parse_article_missing_breadcrumbs_title_and_image_metadata() -> None:
    article = parse_article_html(
        _read_fixture("article_missing_breadcrumbs_and_title.html")
    )

    assert article.article_id == "12000077777"
    assert article.title is None
    assert (
        article.canonical_url
        == "https://support.brilliantdirectories.com/support/solutions/articles/12000077777-minimal-article"
    )
    assert article.breadcrumbs == ()
    assert article.category is None
    assert article.folder is None
    assert article.paragraphs == ("Body paragraph without title or breadcrumbs.",)
    assert len(article.images) == 1
    assert article.images[0].src == "https://cdn.example.com/screen.png"
    assert article.images[0].alt is None
    assert article.images[0].data_id is None
    assert article.images[0].article_id == "12000077777"


def test_parse_article_with_empty_body_and_missing_body() -> None:
    empty_body = parse_article_html(_read_fixture("article_empty_body.html"))
    assert empty_body.article_id == "12000088888"
    assert empty_body.title == "Empty Body Article"
    assert empty_body.category == "Section: My Members"
    assert empty_body.folder == "Member Categories"
    assert empty_body.main_text == ""
    assert empty_body.headings == ()
    assert empty_body.paragraphs == ()
    assert empty_body.lists == ()
    assert empty_body.images == ()

    blank_html = parse_article_html(
        "   ",
        source_url="https://support.brilliantdirectories.com/support/solutions/articles/12000011111-blank",
    )
    assert blank_html.article_id == "12000011111"
    assert blank_html.title is None
    assert blank_html.main_text == ""
    assert blank_html.images == ()

    no_body_container = parse_article_html("<html><body><p>Outside</p></body></html>")
    assert no_body_container.main_text == ""
    assert no_body_container.images == ()


def test_parse_article_ignores_logo_banners_and_unrelated_images() -> None:
    article = parse_article_html(_read_fixture("article_unrelated_images.html"))

    assert article.article_id == "12000099999"
    assert len(article.images) == 1
    assert (
        article.images[0].src
        == "https://s3.amazonaws.com/cdn.freshdesk.com/data/helpdesk/attachments/production/999001/original/real.png"
    )
    assert article.images[0].alt == "Real UI screenshot"
    assert article.images[0].data_id == "999001"
