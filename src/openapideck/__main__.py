"""Allow running `python -m openapideck` directly."""

from __future__ import annotations

from openapideck.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
