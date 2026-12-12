"""Every name a docs code block imports from anvilate exists, and so does every keyword it passes.

A ```python block on a docs page is the first code most readers run, and nothing ran most of
them: `test_docs_screening_blocks` holds that a page with a worked card is *named* by a test,
and a handful of pages are recomputed by their own. The rest can import a function that was
renamed, or call one with a keyword it no longer takes, and stay green until a reader pastes
the block.

Executing every block is not possible: many are fragments over a `built` or a `card` the
page set up in prose. Resolving their names is possible, and it is the check that catches a
rename. Measured when this was written (2026-12-12): 159 blocks, 335 imports and 375 calls,
none of them stale. This keeps it that way.

What it does not prove: that a block runs, or that its printed output is what the code gives.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import re
from pathlib import Path
from typing import Any

_REPO = Path(__file__).resolve().parent.parent
_BLOCK = re.compile(r"```(?:python|py)\n(.*?)```", re.S)


def _pages() -> list[Path]:
    return sorted((_REPO / "docs").rglob("*.md")) + [_REPO / "README.md"]


def _resolve(module: str, name: str) -> Any:
    owner = importlib.import_module(module)
    if hasattr(owner, name):
        return getattr(owner, name)
    return importlib.import_module(f"{module}.{name}")


def _accepts(target: Any, keyword: str) -> bool:
    """Whether ``target`` takes ``keyword``; ``True`` when its signature cannot say."""
    fields = getattr(target, "model_fields", None)
    if inspect.isclass(target) and fields is not None:
        # A pydantic model's signature can be empty when it defines `__init__` itself; its
        # fields and their aliases are what a keyword lands on.
        return keyword in fields or any(f.alias == keyword for f in fields.values())
    try:
        parameters = inspect.signature(target).parameters
    except (TypeError, ValueError):
        return True
    if any(p.kind is p.VAR_KEYWORD for p in parameters.values()):
        return True
    return keyword in parameters


def _stale_names(source: str) -> tuple[list[str], int, int]:
    """The stale imports and keywords in one block, with the imports and calls it checked."""
    tree = ast.parse(source)
    stale: list[str] = []
    imported: dict[str, Any] = {}
    imports = calls = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("anvilate"):
            for alias in node.names:
                imports += 1
                try:
                    imported[alias.asname or alias.name] = _resolve(node.module, alias.name)
                except ImportError:
                    stale.append(f"from {node.module} import {alias.name}")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("anvilate"):
                    imports += 1
                    try:
                        importlib.import_module(alias.name)
                    except ImportError:
                        stale.append(f"import {alias.name}")
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        target = None
        if isinstance(node.func, ast.Name):
            target = imported.get(node.func.id)
        elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            owner = imported.get(node.func.value.id)
            if inspect.isclass(owner):
                target = getattr(owner, node.func.attr, None)
                if target is None:
                    stale.append(f"{node.func.value.id}.{node.func.attr}")
                    continue
        if target is None or not callable(target):
            continue
        calls += 1
        stale += [
            f"{ast.unparse(node.func)}({keyword.arg}=...)"
            for keyword in node.keywords
            if keyword.arg is not None and not _accepts(target, keyword.arg)
        ]
    return stale, imports, calls


def test_every_name_a_docs_block_uses_from_anvilate_exists():
    stale: dict[str, list[str]] = {}
    blocks = imports = calls = 0
    for page in _pages():
        for block in _BLOCK.finditer(page.read_text(encoding="utf-8")):
            blocks += 1
            found, i, c = _stale_names(block.group(1))
            imports, calls = imports + i, calls + c
            if found:
                stale.setdefault(str(page.relative_to(_REPO)), []).extend(found)
    assert not stale, f"docs blocks name what anvilate no longer has: {stale}"
    # Floors, because a fence pattern that stopped matching would find nothing and agree.
    assert blocks >= 150 and imports >= 300 and calls >= 300, (blocks, imports, calls)


def test_the_check_finds_a_stale_name_when_one_is_there():
    """Planted defects, one of each kind, each found; and their live spellings, passed."""
    planted = (
        "from anvilate.dfm import screen_dfm, screen_everything\n"
        "from anvilate.dfm import DfmProcess, default_profile\n"
        "screen_dfm(None, None, tool_axis=(0, 0, 1))\n"
        "DfmProcess.from_spec('cnc')\n"
    )
    stale, _, _ = _stale_names(planted)
    assert "from anvilate.dfm import screen_everything" in stale
    assert "screen_dfm(tool_axis=...)" in stale
    assert "DfmProcess.from_spec" in stale
    live, imports, calls = _stale_names(
        "from anvilate.dfm import DfmProcess, default_profile, screen_dfm\n"
        "screen_dfm(None, None, tool_direction=(0, 0, 1))\n"
        "default_profile(DfmProcess.CNC_MILLING)\n"
    )
    assert live == [] and imports == 3 and calls == 2
