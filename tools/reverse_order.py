"""A pytest plugin that reverses the collected order, for measuring order-independence.

This project does not depend on `pytest-randomly`, and CI runs a plain `pytest -q`, so the
suite's order is fixed. That matters because the library keeps a lot of process-global state
to be fast -- 42 `lru_cache`d callables, 24 of them bundled standards tables holding their
rows in mutable dicts -- and a fixed order is where order-dependence hides.

Reversing every item at once is the cheapest probe that covers both questions: which file
runs first, and which test runs first inside a file. Running each file alone (see
`docs/contributing-analysis.md`) answers only the first.

    PYTHONPATH=$PWD/src:$PWD/tools \\
      .venv/bin/python -m pytest -q -p reverse_order

It prints the number of items it reversed, so a run that silently collected nothing cannot
be read as a pass. Nothing imports this during an ordinary run: it is opted into with `-p`.
"""

from __future__ import annotations

from typing import Any


def pytest_collection_modifyitems(session: Any, config: Any, items: list[Any]) -> None:  # noqa: ARG001
    """Reverse the whole run: files, and the tests within each file."""
    items.reverse()
    print(f"\n[reverse_order] {len(items)} items reversed\n")
