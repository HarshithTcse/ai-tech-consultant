"""Tests for Stage 2 sitemap parsing, classification, and HTTP retrieval."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import httpx2
import pytest

from knowledge_brain.crawl import (
    SitemapFetchError,
    SitemapParseError,
    SitemapUrlKind,
    classify_url,
    fetch_and_parse_sitemap,
    fetch_sitemap_xml,
    parse_lastmod,
    parse_sitemap_xml,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _read_fixture(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


def test_parse_valid_sitemap_classifies_urls_and_normalizes_timestamps() -> None:
    result = parse_sitemap_xml(_read_fixture("sitemap_valid.xml"))

    assert result.total_urls == 8
    assert result.duplicate_count == 0
    assert result.missing_timestamp_count == 0
    assert result.invalid_timestamp_count == 0
    assert result.skipped_empty_loc_count == 0

    assert result.counts_by_kind() == {
        SitemapUrlKind.ARTICLE: 2,
        SitemapUrlKind.FOLDER: 1,
        SitemapUrlKind.CATEGORY: 2,
        SitemapUrlKind.UNKNOWN: 3,
    }

    by_url = {entry.url: entry for entry in result.entries}

    article = by_url[
        "https://support.brilliantdirectories.com/support/solutions/articles/5000558357-can-i-send-a-mass-email-campaign-using-brilliant-directories-"
    ]
    assert article.kind == SitemapUrlKind.ARTICLE
    assert article.lastmod == datetime(2026, 12, 6, 8, 1, 4, tzinfo=timezone.utc)

    date_only_article = by_url[
        "https://support.brilliantdirectories.com/support/solutions/articles/12000099123-getting-started-with-member-categories"
    ]
    assert date_only_article.kind == SitemapUrlKind.ARTICLE
    assert date_only_article.lastmod == datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)

    folder = by_url[
        "https://support.brilliantdirectories.com/support/solutions/folders/5000264973"
    ]
    assert folder.kind == SitemapUrlKind.FOLDER
    assert folder.lastmod == datetime(2026, 12, 6, 8, 1, 4, tzinfo=timezone.utc)

    category_numeric = by_url[
        "https://support.brilliantdirectories.com/support/solutions/12000001358"
    ]
    assert category_numeric.kind == SitemapUrlKind.CATEGORY

    category_named = by_url[
        "https://support.brilliantdirectories.com/support/solutions/categories/12000001516"
    ]
    assert category_named.kind == SitemapUrlKind.CATEGORY
    assert category_named.lastmod == datetime(2026, 12, 5, 14, 30, 0, tzinfo=timezone.utc)

    assert (
        by_url["https://support.brilliantdirectories.com/support/home"].kind
        == SitemapUrlKind.UNKNOWN
    )
    assert (
        by_url["https://support.brilliantdirectories.com/support/solutions"].kind
        == SitemapUrlKind.UNKNOWN
    )
    assert (
        by_url[
            "https://support.brilliantdirectories.com/support/discussions/topics/12345"
        ].kind
        == SitemapUrlKind.UNKNOWN
    )


def test_parse_sitemap_handles_prefixed_and_missing_namespaces() -> None:
    prefixed = parse_sitemap_xml(_read_fixture("sitemap_prefixed_ns.xml"))
    assert len(prefixed.entries) == 3
    assert prefixed.counts_by_kind() == {
        SitemapUrlKind.ARTICLE: 1,
        SitemapUrlKind.FOLDER: 1,
        SitemapUrlKind.CATEGORY: 1,
        SitemapUrlKind.UNKNOWN: 0,
    }

    no_ns = parse_sitemap_xml(_read_fixture("sitemap_no_ns.xml"))
    assert len(no_ns.entries) == 1
    assert no_ns.entries[0].kind == SitemapUrlKind.ARTICLE


def test_parse_sitemap_handles_duplicates_missing_and_invalid_timestamps() -> None:
    result = parse_sitemap_xml(_read_fixture("sitemap_edge_cases.xml"))

    assert result.total_urls == 9
    assert result.duplicate_count == 3
    assert result.missing_timestamp_count == 2
    assert result.invalid_timestamp_count == 2
    assert result.skipped_empty_loc_count == 2
    assert len(result.entries) == 6

    by_url = {entry.url: entry for entry in result.entries}

    assert by_url[
        "https://support.brilliantdirectories.com/support/solutions/articles/1001-dup-newer-wins"
    ].lastmod == datetime(2026, 12, 5, 12, 0, 0, tzinfo=timezone.utc)

    assert by_url[
        "https://support.brilliantdirectories.com/support/solutions/articles/1002-dup-older-ignored"
    ].lastmod == datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)

    assert by_url[
        "https://support.brilliantdirectories.com/support/solutions/folders/2001"
    ].lastmod == datetime(2026, 12, 4, 9, 0, 0, tzinfo=timezone.utc)

    missing = by_url[
        "https://support.brilliantdirectories.com/support/solutions/articles/1003-missing-lastmod"
    ]
    assert missing.lastmod is None
    assert missing.raw_lastmod is None

    invalid = by_url[
        "https://support.brilliantdirectories.com/support/solutions/articles/1004-invalid-lastmod"
    ]
    assert invalid.lastmod is None
    assert invalid.raw_lastmod == "not-a-timestamp"

    invalid_slash = by_url[
        "https://support.brilliantdirectories.com/support/solutions/12000009999"
    ]
    assert invalid_slash.kind == SitemapUrlKind.CATEGORY
    assert invalid_slash.lastmod is None
    assert invalid_slash.raw_lastmod == "2026/12/06"


def test_parse_sitemap_handles_empty_urlset_and_rejects_malformed_or_empty_xml() -> None:
    empty_urlset = parse_sitemap_xml(_read_fixture("sitemap_empty_urlset.xml"))
    assert empty_urlset.entries == ()
    assert empty_urlset.total_urls == 0

    with pytest.raises(SitemapParseError, match="empty"):
        parse_sitemap_xml(_read_fixture("sitemap_empty_file.xml"))

    with pytest.raises(SitemapParseError, match="Malformed"):
        parse_sitemap_xml(_read_fixture("sitemap_malformed.xml"))

    with pytest.raises(SitemapParseError, match="urlset"):
        parse_sitemap_xml(_read_fixture("sitemap_wrong_root.xml"))

    with pytest.raises(SitemapParseError, match="UTF-8"):
        parse_sitemap_xml(b"\xff\xfe\x00")


def test_parse_sitemap_accepts_utf8_bom_bytes() -> None:
    payload = _read_fixture("sitemap_no_ns.xml").encode("utf-8-sig")
    result = parse_sitemap_xml(payload)
    assert len(result.entries) == 1


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://support.brilliantdirectories.com/support/solutions/articles/5000558357-slug",
            SitemapUrlKind.ARTICLE,
        ),
        (
            "https://support.brilliantdirectories.com/support/solutions/folders/5000264973",
            SitemapUrlKind.FOLDER,
        ),
        (
            "https://support.brilliantdirectories.com/support/solutions/12000001358",
            SitemapUrlKind.CATEGORY,
        ),
        (
            "https://support.brilliantdirectories.com/support/solutions/categories/12000001358",
            SitemapUrlKind.CATEGORY,
        ),
        (
            "https://support.brilliantdirectories.com/support/solutions/articles",
            SitemapUrlKind.UNKNOWN,
        ),
        (
            "https://support.brilliantdirectories.com/support/home",
            SitemapUrlKind.UNKNOWN,
        ),
        ("not-a-url", SitemapUrlKind.UNKNOWN),
    ],
)
def test_classify_url_cases(url: str, expected: SitemapUrlKind) -> None:
    assert classify_url(url) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("invalid", None),
        ("2026-13-01", None),
        ("20261206", None),
        ("2026-12-06", datetime(2026, 12, 6, 0, 0, tzinfo=timezone.utc)),
        (
            "2026-12-06T08:01:04Z",
            datetime(2026, 12, 6, 8, 1, 4, tzinfo=timezone.utc),
        ),
        (
            "2026-12-06T08:01:04",
            datetime(2026, 12, 6, 8, 1, 4, tzinfo=timezone.utc),
        ),
    ],
)
def test_parse_lastmod_cases(raw: str | None, expected: datetime | None) -> None:
    assert parse_lastmod(raw) == expected


def test_fetch_sitemap_xml_and_parse_using_mock_transport() -> None:
    fixture_xml = _read_fixture("sitemap_valid.xml")
    captured_user_agent: str | None = None

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal captured_user_agent
        captured_user_agent = request.headers.get("User-Agent")
        return httpx2.Response(
            200,
            text=fixture_xml,
            headers={"Content-Type": "application/xml; charset=utf-8"},
        )

    transport = httpx2.MockTransport(handler)
    with httpx2.Client(transport=transport) as client:
        xml_text = fetch_sitemap_xml(
            "https://support.brilliantdirectories.com/support/sitemap.xml",
            client=client,
        )
        assert xml_text == fixture_xml
        assert captured_user_agent is not None
        assert "KnowledgeBrain" in captured_user_agent

        parsed = fetch_and_parse_sitemap(
            "https://support.brilliantdirectories.com/support/sitemap.xml",
            client=client,
        )
        assert len(parsed.entries) == 8


def test_fetch_sitemap_xml_raises_on_http_error() -> None:
    transport = httpx2.MockTransport(
        lambda _request: httpx2.Response(503, text="Service Unavailable")
    )
    with httpx2.Client(transport=transport) as client:
        with pytest.raises(SitemapFetchError, match="Failed to fetch sitemap"):
            fetch_sitemap_xml(
                "https://support.brilliantdirectories.com/support/sitemap.xml",
                client=client,
            )
