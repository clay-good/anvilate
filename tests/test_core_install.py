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


#: One invocation per `anvilate` subcommand. Keyed on the parser's own subcommand list by
#: the test below, so a new command cannot quietly skip this gate: it fails until an
#: invocation is added here. `{spec}`, `{combination}`, `{product}` and `{out}` are filled in.
_CLI_INVOCATIONS = {
    "build": ("{spec}", "--output", "{out}/b.step"),
    "check": ("{product}",),
    "combine": ("{combination}", "--output", "{out}/c.step", "--unvalidated"),
    "export": ("{spec}", "--artifact", "step", "--output", "{out}/e.step"),
    "parts": ("{spec}",),
    "view": ("{spec}", "--output", "{out}/v.png"),
    "study": ("{spec}",),
    "doctor": (),
    "diff": ("{spec}", "{spec}"),
    "fetch": ("--list",),
    "interfaces": ("{out}/sound.step",),
    "verify": ("{out}/sound.step",),
    "read": ("{out}/sound.step",),
    "confirm": ("{spec}",),
}

_SPEC = "examples/base_plate.spec.yaml"
_COMBINATION = "examples/combinations/flange_pair.combination.yaml"
_PRODUCT = "examples/products/cart_frame.product.yaml"


def _commands() -> list[str]:
    """The subcommands the parser accepts, from the parser itself."""
    from anvilate.cli import _build_parser

    for action in _build_parser()._actions:
        if getattr(action, "choices", None) and action.dest == "command":
            return sorted(action.choices)
    raise AssertionError("the parser exposes no subcommand list")


def test_every_subcommand_has_an_invocation_in_this_gate():
    """The population. Two commands were fixed by hand and a third, `check` on a product,
    was still answering exit 5 -- because the gate named the two that had been found rather
    than asking the parser what there was to cover."""
    assert set(_commands()) == set(_CLI_INVOCATIONS), (
        "add an invocation for each new subcommand so the core-install gate covers it: "
        f"{set(_commands()) ^ set(_CLI_INVOCATIONS)}"
    )


@pytest.fixture(scope="module")
def sound_step(tmp_path_factory) -> Path:
    """A real STEP file, written with the extra installed, for the readers to be given.

    The three STEP readers take a path, so on a core install they must be handed a file that
    is genuinely readable -- otherwise they would refuse it as missing and the gate would
    prove nothing about the kernel being absent.
    """
    pytest.importorskip("build123d")
    from anvilate.export.gate import authorize_export
    from anvilate.geometry import build_base_plate, write_step
    from anvilate.packs.structural import BasePlate
    from anvilate.units import Quantity

    plate = BasePlate(
        name="core_install",
        width=Quantity.parse("300 mm"),
        depth=Quantity.parse("240 mm"),
        plate_thickness=Quantity.parse("25 mm"),
        plate_material="ASTM-A36",
        cantilever=Quantity.parse("50 mm"),
        axial_load=Quantity.parse("200 kN"),
        concrete_strength=Quantity.parse("25 MPa"),
    )
    folder = tmp_path_factory.mktemp("core_install")
    return write_step(
        build_base_plate(plate),
        folder / "sound.step",
        authorization=authorize_export(None, override=True),
    )


@pytest.mark.parametrize("command", _commands())
def test_no_subcommand_reports_a_core_install_as_a_defect(command, sound_step, tmp_path):
    """`anvilate check` on a product answered `internal error: ModuleNotFoundError` and exit 5.

    Every command is swept, not the ones already known to be wrong. What each command should
    answer differs -- 4 for a capability it needs, 3 for a request it cannot serve, 0 where
    geometry was never required -- so this gate asserts only the one answer none of them may
    give, and that no raw import error reaches the user.
    """
    folder = str(sound_step.parent)
    arguments = [
        a.format(spec=_SPEC, combination=_COMBINATION, product=_PRODUCT, out=folder)
        for a in _CLI_INVOCATIONS[command]
    ]
    body = (
        "import sys\n"
        "from anvilate.cli import main\n"
        f"sys.argv = ['anvilate', {command!r}] + {arguments!r}\n"
        "raise SystemExit(main())\n"
    )
    done = _without_the_extra(body)

    assert done.returncode != _EXIT_INTERNAL_ERROR, (
        f"anvilate {command} reports a supported install as a defect in anvilate: "
        f"{done.stderr[-300:]}"
    )
    assert "ModuleNotFoundError" not in done.stderr, done.stderr[-300:]
    assert "Traceback" not in done.stderr, done.stderr[-300:]


@pytest.mark.parametrize(
    ("command", "expected"),
    (("build", _EXIT_UNBUILT), ("combine", _EXIT_UNBUILT), ("check", _EXIT_UNBUILT)),
)
def test_a_command_that_needs_geometry_names_the_extra(command, expected, tmp_path):
    """The three that cannot do their work at all without it say which extra, and how.

    `check` is here because it was the one the first version of this gate missed: it placed a
    product, which builds its leaves, and answered exit 5.
    """
    arguments = [
        a.format(spec=_SPEC, combination=_COMBINATION, product=_PRODUCT, out=str(tmp_path))
        for a in _CLI_INVOCATIONS[command]
    ]
    body = (
        "import sys\n"
        "from anvilate.cli import main\n"
        f"sys.argv = ['anvilate', {command!r}] + {arguments!r}\n"
        "raise SystemExit(main())\n"
    )
    done = _without_the_extra(body)

    assert done.returncode == expected, done.stderr[-300:]
    assert "anvilate[geometry]" in done.stderr, done.stderr[-300:]


def _tool_names() -> list[str]:
    from anvilate.mcp import tool_catalog

    return sorted(tool.name for tool in tool_catalog())


#: One set of arguments per MCP tool, checked against `tool_catalog()` below.
_TOOL_ARGUMENTS = {
    "compile_spec": "{'document': _spec}",
    "build_part": "{'spec': _spec}",
    "render_viewport": "{'subject': _absent, 'view': 'iso'}",
    "measure_geometry": "{'subject': _absent}",
    "run_validation": "{'spec': _spec}",
    "run_fea_validation": "{'spec': _spec}",
    "read_scorecard": "{'subject': _absent}",
    "export_artifact": "{'subject': _absent, 'artifact': 'step'}",
    "build_combination": "{'combination': _combination}",
    "run_study": "{'spec': _spec}",
    "list_context": "{}",
    "read_cad_file": "{'path': _step}",
    "describe_part": "{'element_type': 'base_plate'}",
}


def test_every_tool_has_arguments_in_this_gate():
    """Keyed on the catalogue, so a fourteenth tool cannot be left out of the sweep."""
    assert set(_tool_names()) == set(_TOOL_ARGUMENTS), (
        f"add arguments for each new tool: {set(_tool_names()) ^ set(_TOOL_ARGUMENTS)}"
    )


@pytest.mark.parametrize("tool", _tool_names())
def test_no_tool_answers_a_core_install_with_an_internal_error(tool, sound_step):
    """`build_combination` answered -32603 "a defect in anvilate". Every tool is swept."""
    body = (
        "import json, yaml\n"
        "import anvilate.mcp as mcp\n"
        f"_spec = yaml.safe_load(open({_SPEC!r}).read())\n"
        f"_combination = yaml.safe_load(open({_COMBINATION!r}).read())\n"
        "_absent = 'sha256:' + '0' * 64\n"
        f"_step = {str(sound_step)!r}\n"
        "try:\n"
        f"    mcp._DISPATCH[{tool!r}]({_TOOL_ARGUMENTS[tool]})\n"
        "    print(json.dumps({'raised': None}))\n"
        "except BaseException as failure:\n"
        "    print(json.dumps({'raised': type(failure).__name__, 'text': str(failure)[:300]}))\n"
    )
    done = _without_the_extra(body)
    assert done.returncode == 0, done.stderr[-400:]
    answer = json.loads(done.stdout.splitlines()[-1])

    assert answer["raised"] not in {"ModuleNotFoundError", "ImportError"}, (
        f"{tool} lets the missing extra out raw, which the server reports as a defect in "
        f"anvilate: {answer}"
    )


@pytest.mark.parametrize("tool", ("build_part", "build_combination"))
def test_an_mcp_tool_needing_geometry_answers_tool_unavailable(tool, sound_step):
    """Both halves of one pair. `build_part` answered TOOL_UNAVAILABLE and its sibling
    `build_combination` answered -32603 "a defect in anvilate"; after the guard was fixed it
    answered INVALID_PARAMS, because `GeometryUnavailable` is a `GeometryError` and the
    document-defect branch had claimed it. The remedy is an install, not an edit."""
    body = (
        "import json, yaml\n"
        "import anvilate.mcp as mcp\n"
        f"_spec = yaml.safe_load(open({_SPEC!r}).read())\n"
        f"_combination = yaml.safe_load(open({_COMBINATION!r}).read())\n"
        "_absent = 'sha256:' + '0' * 64\n"
        f"_step = {str(sound_step)!r}\n"
        "try:\n"
        f"    mcp._DISPATCH[{tool!r}]({_TOOL_ARGUMENTS[tool]})\n"
        "    print(json.dumps({'raised': None}))\n"
        "except BaseException as failure:\n"
        "    print(json.dumps({'raised': type(failure).__name__, 'text': str(failure)[:300]}))\n"
    )
    done = _without_the_extra(body)
    assert done.returncode == 0, done.stderr[-400:]
    answer = json.loads(done.stdout.splitlines()[-1])

    assert answer["raised"] == "_Unavailable", (
        f"{tool} does not report a missing capability as one: {answer}"
    )
    assert "anvilate[geometry]" in answer["text"]
