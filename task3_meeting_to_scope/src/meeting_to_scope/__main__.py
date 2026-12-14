"""Allow running Task 3 CLI via `python -m meeting_to_scope`."""

from __future__ import annotations

import sys

from meeting_to_scope.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
