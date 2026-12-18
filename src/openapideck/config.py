"""Optional TOML configuration loader for OpenAPIDeck (`[tool.openapideck]`)."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if sys.version_info < (3, 11):
    import tomli as tomllib  # type: ignore[import-not-found]
else:
    import tomllib


@dataclass
class DeckConfig:
    """Workspace configuration loaded from `pyproject.toml` or `.openapideck.toml`."""

    fail_on: str = "high"
    allow_methods: list[str] = field(default_factory=lambda: ["GET"])
    chaos_rate: float = 0.0
    latency_ms: int = 0
    ignore_rules: set[str] = field(default_factory=set)


def load_deck_config(root: Path | None = None) -> DeckConfig:
    """Load `[tool.openapideck]` from `pyproject.toml` or `.openapideck.toml` if present."""
    base = root or Path.cwd()
    raw: dict[str, Any] = {}

    dedicated = base / ".openapideck.toml"
    pyproject = base / "pyproject.toml"
    if dedicated.is_file():
        with dedicated.open("rb") as fh:
            parsed = tomllib.load(fh)
        if isinstance(parsed, dict):
            raw = parsed
    elif pyproject.is_file():
        with pyproject.open("rb") as fh:
            parsed = tomllib.load(fh)
        tool_sec = parsed.get("tool", {}) if isinstance(parsed, dict) else {}
        if isinstance(tool_sec, dict) and isinstance(tool_sec.get("openapideck"), dict):
            raw = tool_sec["openapideck"]

    cfg = DeckConfig()
    if isinstance(raw.get("fail_on"), str):
        cfg.fail_on = raw["fail_on"].lower()
    if isinstance(raw.get("allow_methods"), list):
        cfg.allow_methods = [str(m).upper() for m in raw["allow_methods"]]
    if isinstance(raw.get("chaos_rate"), (int, float)):
        cfg.chaos_rate = max(0.0, min(1.0, float(raw["chaos_rate"])))
    if isinstance(raw.get("latency_ms"), int):
        cfg.latency_ms = max(0, int(raw["latency_ms"]))
    if isinstance(raw.get("ignore_rules"), list):
        cfg.ignore_rules = {str(r).upper() for r in raw["ignore_rules"]}
    return cfg
