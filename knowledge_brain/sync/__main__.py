"""CLI entrypoint to run Knowledge Brain synchronization safely."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys

from knowledge_brain.config import get_settings
from knowledge_brain.logging_config import setup_logging
from knowledge_brain.sync.runner import run_knowledge_sync


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m knowledge_brain.sync",
        description="Politely crawl Brilliant Directories docs, analyze screenshots, and index chunks into ChromaDB.",
    )
    parser.add_argument(
        "--max-articles",
        type=int,
        default=None,
        help="Maximum pending/eligible articles to crawl and index (default: uses settings limit).",
    )
    parser.add_argument(
        "--max-images",
        type=int,
        default=None,
        help="Maximum pending screenshots to analyze with Claude Vision.",
    )
    parser.add_argument(
        "--skip-images",
        action="store_true",
        help="Skip downloading/analyzing article screenshots during this sync run.",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Re-queue previously failed crawl/image items.",
    )
    parser.add_argument(
        "--sitemap-url",
        type=str,
        default=None,
        help="Optional override for the sitemap XML URL.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    setup_logging(settings.log_level)

    try:
        summary = run_knowledge_sync(
            settings=settings,
            sitemap_url=args.sitemap_url,
            max_articles=args.max_articles
            if args.max_articles is not None
            else settings.index_max_articles,
            max_images=args.max_images,
            skip_images=args.skip_images,
            retry_failed=args.retry_failed,
        )
    except Exception as exc:
        print(
            json.dumps(
                {
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "message": str(exc),
                },
                indent=2,
            ),
            file=sys.stderr,
        )
        return 1

    print(json.dumps({"status": "ok", "summary": asdict(summary)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
