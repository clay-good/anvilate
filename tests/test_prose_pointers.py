"""Every name the library's prose tells a reader to go to exists.

A refusal saying "Use thick_wall_cylinder instead" and a docstring saying ":func:`x`" are
both pointers, and a pointer that does not resolve is a repair nobody can apply — the
same defect as a path named in prose that is not on disk, one level in. There are 1,600-odd
of them across the package and nothing checked any of them until this sweep, which found
one: a margin docstring sent the reader to `nds_adjusted_value`, where the function is
`nds_adjusted_design_value`.

The resolver is the hard part, and it took four passes. Each pass's failures were its own,
not the library's: methods resolved only as module attributes (69 false hits), then
pydantic fields resolved only for bare names (6 more). What it accepts now is a name that
is a module, a module attribute, an attribute of any class in the package, or a declared
field of any model in it — which is everything a reader of this library could follow.
"""

from __future__ import annotations

import ast
import importlib
import pkgutil
import re

import pytest

import anvilate
from conftest import library_sources

#: A Sphinx role: the pointer the docstrings use.
_ROLE = re.compile(r":(?:func|meth|class|mod|attr|data|const):`~?([A-Za-z_][\w.]*)`")
#: Prose telling the reader to go somewhere, which is what a refusal's remedy does.
_IMPERATIVE = re.compile(
    r"\b(?:[Uu]se|[Ss]ee|[Cc]all|[Pp]refer|[Ii]terate on|[Ss]creen (?:it )?with|"
    r"[Pp]ass it to)\s+`{0,2}([a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)*)`{0,2}"
)
#: Names that resolve as something other than Python: the MCP tools an agent calls. The
#: catalog is the gate on these (`tests/test_mcp.py`), not this sweep.
_TOOL_NAMES = frozenset({"build_part", "run_validation"})


def _text(node: ast.expr) -> str:
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else ""
    if isinstance(node, ast.JoinedStr):
        return " ".join(_text(value) for value in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return f"{_text(node.left)} {_text(node.right)}"
    return ""


def _modules() -> dict[str, object]:
    loaded: dict[str, object] = {"anvilate": anvilate}
    for info in pkgutil.walk_packages(anvilate.__path__, prefix="anvilate."):
        try:
            loaded[info.name] = importlib.import_module(info.name)
        except ImportError:
            continue  # an optional extra this environment does not have
    return loaded


def _walk(obj: object, parts: list[str]) -> bool:
    for part in parts:
        fields = getattr(obj, "model_fields", None)
        if isinstance(fields, dict) and part in fields:
            return True  # a declared field, which `dir` does not show on the class
        obj = getattr(obj, part, None)
        if obj is None:
            return False
    return True


def _resolves(name: str, modules: dict[str, object]) -> bool:
    parts = name.split(".")
    for depth in range(len(parts), 0, -1):
        head = ".".join(parts[:depth])
        for prefix in ("", "anvilate.", "anvilate.analysis.", "anvilate.standards."):
            module = modules.get(prefix + head)
            if module is not None and _walk(module, parts[depth:]):
                return True
    for module in modules.values():
        if _walk(module, parts):
            return True
        for member in vars(module).values():
            if isinstance(member, type) and _walk(member, parts):
                return True
    return False


def _pointers(patterns: tuple[re.Pattern[str], ...] = (_ROLE, _IMPERATIVE)) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path, tree in library_sources():
        chunks: list[tuple[int, str]] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args:
                chunks.append((node.lineno, _text(node.exc.args[0])))
            elif isinstance(
                node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Module
            ):
                documented = ast.get_docstring(node)
                if documented:
                    chunks.append((getattr(node, "lineno", 1), documented))
        for line, body in chunks:
            for pattern in patterns:
                for name in pattern.findall(body):
                    # A single word with no underscore is English, not a symbol.
                    if "_" in name or "." in name:
                        found.setdefault(name, []).append(f"{path.name}:{line}")
    return found


@pytest.fixture(scope="module")
def pointers() -> dict[str, list[str]]:
    return _pointers()


def test_the_sweep_reads_the_prose_of_the_whole_library(pointers) -> None:
    """The floor, and one for each half.

    Both are needed: the roles alone clear 1,500, so a count over the two together says
    nothing about whether the refusals are still being read. The imperative half is the
    one that reads a remedy, and it is where the gate earns its keep.
    """
    assert len(pointers) >= 1_500, f"the sweep found only {len(pointers)} pointers"
    assert {"anvilate.units", "thick_wall_cylinder"} <= set(pointers)
    roles = _pointers((_ROLE,))
    remedies = _pointers((_IMPERATIVE,))
    assert len(roles) >= 1_400, f"the roles matched only {len(roles)}"
    # Fourteen today: a remedy naming a symbol is rarer than a docstring citing one,
    # which is why a joint count cannot stand in for this.
    assert len(remedies) >= 12, f"the remedies matched only {len(remedies)}"
    assert "drag.sphere_drag_coefficient" in remedies


def test_every_name_the_prose_points_at_resolves(pointers) -> None:
    modules = _modules()
    assert len(modules) >= 100, f"only {len(modules)} modules imported"
    dead = {
        name: wheres
        for name, wheres in sorted(pointers.items())
        if name not in _TOOL_NAMES and not _resolves(name, modules)
    }
    assert dead == {}, (
        "these names the prose sends a reader to do not exist. Correct the name, or if it "
        f"is a tool rather than a symbol add it to _TOOL_NAMES: {dead}"
    )


def test_the_resolver_refuses_a_name_that_is_not_there(pointers) -> None:
    """The gate's own check: a near miss of a real symbol must not resolve.

    `nds_adjusted_value` is the one this sweep found — the function is
    `nds_adjusted_design_value` — so it is also the proof that the resolver is not simply
    answering yes.
    """
    modules = _modules()
    assert _resolves("nds_adjusted_design_value", modules)
    assert not _resolves("nds_adjusted_value", modules)
    assert not _resolves("thick_wall_cylinder_stress_at", modules)
    assert _resolves("CamMotion.velocity", modules), "a declared field is a real pointer"
    assert not _resolves("CamMotion.jerk", modules)
