"""The library with the geometry extra absent, which is a supported install.

`dependencies` in `pyproject.toml` is pint, pydantic and pyyaml. `geometry` is an extra, and
the comment above it says the core "stays dependency-light". So an install without
build123d is not a broken one, and every surface owes such a caller the same answer: the
capability is missing, here is the command that installs it.

`geometry._kernel()` is that answer. It imports the extra inside a `try` and raises
`GeometryUnavailable` carrying the install remedy -- and it is marked
`# pragma: no cover - exercised without the geometry extra`, which is why nothing here saw
that twenty of the twenty-one builders that call it imported build123d on the line ABOVE,
so the raw `ModuleNotFoundError` went out first and the guard never spoke. `anvilate combine`
answered `internal error: ModuleNotFoundError: build123d` and exit 5, the code reserved for a
bug in this library, for an install the project documents as supported.

The behaviour tests run in a subprocess with the extra blocked at `sys.meta_path`, because
the import is cached process-wide and this suite is run with it installed.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import parsed_source

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

#: Blocks the geometry extra the way its absence presents: `ModuleNotFoundError` on import.
_BLOCKER = """
import sys
class _NoGeometry:
    def find_spec(self, name, path=None, target=None):
        for blocked in ("build123d", "OCP"):
            if name == blocked or name.startswith(blocked + "."):
                raise ModuleNotFoundError("No module named %r" % name)
        return None
sys.meta_path.insert(0, _NoGeometry())
"""

_GEOMETRY_PACKAGES = ("build123d", "OCP")
#: The exit code a missing capability gets, and the one reserved for a defect in the library.
_EXIT_UNBUILT, _EXIT_INTERNAL_ERROR = 4, 5
_TOOL_UNAVAILABLE, _INTERNAL_ERROR = -32000, -32603


def _imports_the_extra(node: ast.AST) -> bool:
    module = None
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
    elif isinstance(node, ast.Import):
        module = node.names[0].name
    if not module:
        return False
    return any(module == p or module.startswith(p + ".") for p in _GEOMETRY_PACKAGES)


def _guard_line(function: ast.AST) -> int | None:
    """Where this function calls `_kernel()`, by either spelling, or None."""
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name == "_kernel":
                return node.lineno
    return None


def _guard_order(tree: ast.AST) -> list[tuple[str, int, int]]:
    """Every function that imports the extra and guards it, as (name, import, guard)."""
    rows = []
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        imports = [n.lineno for n in ast.walk(function) if _imports_the_extra(n)]
        guard = _guard_line(function)
        if imports and guard is not None:
            rows.append((function.name, min(imports), guard))
    return rows


def test_every_guarded_builder_calls_the_guard_before_importing_the_extra():
    """`_kernel()` below the import is dead code: the import raises first.

    Keyed on the order of the two lines rather than on their presence, because every one of
    the twenty was calling the guard -- just one line too late.
    """
    late = []
    for path in sorted(SRC.glob("anvilate/**/*.py")):
        for name, first_import, guard in _guard_order(parsed_source(path)):
            if first_import < guard:
                late.append(f"{path.name}:{guard} {name} imports at {first_import}")
    assert not late, (
        "the geometry extra is imported above the guard that reports it missing, so a core "
        "install gets ModuleNotFoundError instead of the install remedy: " + "; ".join(late)
    )


def test_the_order_gate_can_see_a_guard_that_comes_too_late():
    """The meta-test, against both orders of the same two lines."""
    late = ast.parse(
        "def build():\n    from build123d import Box\n\n    geometry._kernel()\n    return Box\n"
    )
    early = ast.parse(
        "def build():\n    geometry._kernel()\n\n    from build123d import Box\n    return Box\n"
    )
    assert [(n, i < g) for n, i, g in _guard_order(late)] == [("build", True)]
    assert [(n, i < g) for n, i, g in _guard_order(early)] == [("build", False)]
    # And a function with no guard at all is not reported by this gate, which is about order.
    assert _guard_order(ast.parse("def b():\n    from build123d import Box\n")) == []


def _without_the_extra(body: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", _BLOCKER + body],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin", "ANVILATE_CONTEXT": "/tmp"},
        timeout=300,
    )


def test_the_blocker_really_hides_the_extra():
    """The premise. With the extra installed, as it is here, the test would pass vacuously."""
    done = _without_the_extra("import build123d")
    assert done.returncode != 0
    assert "ModuleNotFoundError" in done.stderr


@pytest.mark.parametrize(
    ("command", "arguments"),
    (
        ("build", ("examples/base_plate.spec.yaml",)),
        ("combine", ("examples/combinations/flange_pair.combination.yaml", "--unvalidated")),
    ),
)
def test_a_cli_command_needing_geometry_names_the_extra_and_is_not_an_internal_error(
    command, arguments, tmp_path
):
    """`combine` answered `internal error: ModuleNotFoundError: build123d` and exit 5."""
    body = (
        "import sys\n"
        "from anvilate.cli import main\n"
        f"sys.argv = ['anvilate', {command!r}, {', '.join(repr(a) for a in arguments)},"
        f" '--output', {str(tmp_path / 'out.step')!r}]\n"
        "raise SystemExit(main())\n"
    )
    done = _without_the_extra(body)

    assert done.returncode != _EXIT_INTERNAL_ERROR, (
        f"a supported install is reported as a defect in anvilate: {done.stderr[-300:]}"
    )
    assert done.returncode == _EXIT_UNBUILT, done.stderr[-300:]
    assert "ModuleNotFoundError" not in done.stderr
    assert "anvilate[geometry]" in done.stderr, done.stderr[-300:]


@pytest.mark.parametrize("tool", ("build_part", "build_combination"))
def test_an_mcp_tool_needing_geometry_answers_tool_unavailable(tool):
    """Both halves of one pair. `build_part` answered TOOL_UNAVAILABLE and its sibling
    `build_combination` answered -32603 "a defect in anvilate"; after the guard was fixed it
    answered INVALID_PARAMS, because `GeometryUnavailable` is a `GeometryError` and the
    document-defect branch had claimed it. The remedy is an install, not an edit."""
    document = {
        "build_part": "{'spec': yaml.safe_load(open('examples/base_plate.spec.yaml').read())}",
        "build_combination": (
            "{'combination': yaml.safe_load("
            "open('examples/combinations/flange_pair.combination.yaml').read())}"
        ),
    }[tool]
    body = (
        "import json, yaml\n"
        "import anvilate.mcp as mcp\n"
        "try:\n"
        f"    mcp._DISPATCH[{tool!r}]({document})\n"
        "    print(json.dumps({'raised': None}))\n"
        "except BaseException as failure:\n"
        "    print(json.dumps({'raised': type(failure).__name__, 'text': str(failure)}))\n"
    )
    done = _without_the_extra(body)
    assert done.returncode == 0, done.stderr[-400:]
    answer = json.loads(done.stdout.splitlines()[-1])

    assert answer["raised"] == "_Unavailable", (
        f"{tool} does not report a missing capability as one: {answer}"
    )
    assert "anvilate[geometry]" in answer["text"]
