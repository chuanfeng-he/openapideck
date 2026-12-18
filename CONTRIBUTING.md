# Contributing to `openapideck`

Contributions are welcome! To keep `openapideck` fast, portable, and dependency-free, please follow these engineering standards.

## Development Setup

```bash
git clone https://github.com/chuanfeng-he/openapideck.git
cd openapideck
python -m pip install -e ".[dev]"
```

## Required Quality Gates

Before opening a Pull Request, ensure all checks pass locally:

```bash
ruff check src tests
mypy --strict --python-version 3.10 -p openapideck
pytest -v
```

## Design Principles

1. **Zero External Runtime Dependencies**: Everything inside `src/openapideck/` must use the Python 3.10+ standard library (`tomli` is used only on Python `<3.11`).
2. **Cross-Platform Socket Hygiene**: Ephemeral HTTP test servers (`running_mock_server`, `running_studio_server`) must always shut down and close sockets cleanly across Linux, macOS, and Windows.
3. **Privacy & Fixture Hygiene**: Use RFC 2606 (`example.com`) and RFC 5737 documentation domains/addresses in fixtures and tests. Never include personal emails, local usernames, or workstation paths.
