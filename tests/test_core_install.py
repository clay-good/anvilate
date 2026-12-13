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
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conftest import parsed_source

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

#: Blocks an extra the way its absence presents: `ModuleNotFoundError` on import. Takes the
#: modules to block, so one instrument serves the geometry, export and ifc extras.
_BLOCKER = """
import sys
class _NoGeometry:
    def find_spec(self, name, path=None, target=None):
        for blocked in {modules!r}:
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


def _without_the_extra(
    body: str,
    modules: tuple[str, ...] = ("build123d", "OCP"),
    context: str = "/tmp",
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", _BLOCKER.format(modules=modules) + body],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin", "ANVILATE_CONTEXT": context},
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
    "parts": ("base_plate",),
    "view": ("{spec}", "--output", "{out}/v.html"),
    "study": ("{study}",),
    "doctor": (),
    "diff": ("{spec}", "{spec}"),
    "fetch": (),
    "interfaces": ("{step}",),
    "verify": ("{step}",),
    "read": ("{dxf}",),
}

#: `confirm` cannot be swept: it refuses anywhere but an interactive terminal, because a
#: confirmation is a person's. Named here with the reason rather than left out, so the
#: coverage test below still accounts for every subcommand the parser has.
_NOT_SWEPT = {"confirm": "runs only at an interactive terminal"}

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
    assert set(_commands()) == set(_CLI_INVOCATIONS) | set(_NOT_SWEPT), (
        "add an invocation for each new subcommand so the core-install gate covers it, or "
        "name it in _NOT_SWEPT with the reason: "
        f"{set(_commands()) ^ (set(_CLI_INVOCATIONS) | set(_NOT_SWEPT))}"
    )


def _invocation(
    command: str, *, folder: str, step: str, dxf: str, study: str, out: str
) -> list[str]:
    """The arguments for one command. `out` is per-test and `folder` is the shared context.

    Separated because they were one directory at first, so the second test to write `b.step`
    was refused for "output already exists" -- the gate failing on its own leftovers rather
    than on anything the library did.
    """
    return [
        argument.format(
            spec=_SPEC,
            combination=_COMBINATION,
            product=_PRODUCT,
            out=out,
            step=step,
            dxf=dxf,
            study=study,
        )
        for argument in _CLI_INVOCATIONS[command]
    ]


@pytest.mark.parametrize("command", sorted(_CLI_INVOCATIONS))
def test_each_invocation_is_a_real_one_when_the_extra_is_installed(command, swept_inputs, tmp_path):
    """The premise, and the reason the sweep below means anything.

    An invocation that is a BAD REQUEST with the extra present is a mistake in this file, not
    a fact about the library -- the command refuses the arguments and never reaches the work
    the core-install sweep is about. Four of the fourteen were exactly that: `study` with no
    study document, `fetch --list` where no such flag exists, `read` on a path outside the
    context folder, and `view` asked for a `.png` when the sheet is HTML.

    Checked with the extra INSTALLED, where exit 3 can only mean the arguments were wrong.
    """
    folder, step, dxf, study = swept_inputs
    arguments = _invocation(
        command, folder=folder, step=step, dxf=dxf, study=study, out=str(tmp_path)
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c",
         "import sys\nfrom anvilate.cli import main\n"
         f"sys.argv = ['anvilate', {command!r}] + {arguments!r}\n"
         "raise SystemExit(main())"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin", "ANVILATE_CONTEXT": folder},
        timeout=600,
    )  # fmt: skip

    assert done.returncode != 3, (
        f"the gate's own invocation of `anvilate {command}` is a bad request even with the "
        f"extra installed, so the core-install sweep never reaches its work: "
        f"{done.stderr[-300:]}"
    )


@pytest.fixture(scope="module")
def swept_inputs(tmp_path_factory, sound_step) -> tuple[str, str, str, str]:
    """A folder that is the context root, holding everything the swept commands are given."""
    folder = tmp_path_factory.mktemp("swept")
    shutil.copy(ROOT / "examples/context/plate.dxf", folder / "plate.dxf")
    shutil.copy(ROOT / _SPEC, folder / "base_plate.spec.yaml")
    shutil.copy(sound_step, folder / "sound.step")
    study = folder / "plate.study.yaml"
    study.write_text(
        yaml.safe_dump(
            {
                "anvilate_study": 1,
                "spec": "base_plate.spec.yaml",
                "name": "thinner plate",
                "objective": "element_params.plate_thickness",
                "seed": 7,
                "evaluations": 6,
                "variables": [{"name": "element_params.plate_thickness", "low": 10, "high": 30}],
            }
        ),
        encoding="utf-8",
    )
    return (
        str(folder),
        str(folder / "sound.step"),
        str(folder / "plate.dxf"),
        str(study),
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


@pytest.mark.parametrize("command", sorted(_CLI_INVOCATIONS))
def test_no_subcommand_reports_a_core_install_as_a_defect(command, swept_inputs, tmp_path):
    """`anvilate check` on a product answered `internal error: ModuleNotFoundError` and exit 5.

    Every command is swept, not the ones already known to be wrong. What each command should
    answer differs -- 4 for a capability it needs, 3 for a request it cannot serve, 0 where
    geometry was never required -- so this gate asserts only the one answer none of them may
    give, and that no raw import error reaches the user.

    The invocations are the ones the test above proves are real with the extra installed.
    """
    folder, step, dxf, study = swept_inputs
    arguments = _invocation(
        command, folder=folder, step=step, dxf=dxf, study=study, out=str(tmp_path)
    )
    body = (
        "import sys\n"
        "from anvilate.cli import main\n"
        f"sys.argv = ['anvilate', {command!r}] + {arguments!r}\n"
        "raise SystemExit(main())\n"
    )
    done = _without_the_extra(body, context=folder)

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
def test_a_command_that_needs_geometry_names_the_extra(command, expected, swept_inputs, tmp_path):
    """The three that cannot do their work at all without it say which extra, and how.

    `check` is here because it was the one the first version of this gate missed: it placed a
    product, which builds its leaves, and answered exit 5.
    """
    folder, step, dxf, study = swept_inputs
    arguments = _invocation(
        command, folder=folder, step=step, dxf=dxf, study=study, out=str(tmp_path)
    )
    body = (
        "import sys\n"
        "from anvilate.cli import main\n"
        f"sys.argv = ['anvilate', {command!r}] + {arguments!r}\n"
        "raise SystemExit(main())\n"
    )
    done = _without_the_extra(body, context=folder)

    assert done.returncode == expected, done.stderr[-300:]
    assert "anvilate[geometry]" in done.stderr, done.stderr[-300:]


def _tool_names() -> list[str]:
    from anvilate.mcp import tool_catalog

    return sorted(tool.name for tool in tool_catalog())


#: Refusals that mean the call never got as far as the tool's own work. A sweep in which
#: these appear proves nothing about the tool, which is how the first version of this gate
#: came to exercise six of thirteen while reading like thirteen.
_NEVER_REACHED = (
    "is not in the subject store",
    "not a file inside a context folder",
    "was asked for",  # the store's kind mismatch: "names a 'built-geometry', and a ..."
)

_INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2026-07-28",
        "capabilities": {},
        "clientInfo": {"name": "core-install-gate", "version": "1"},
    },
}


def _serve(messages, *, env, block: bool):
    """Drive the real server over stdio, with the geometry extra present or blocked.

    The real server, not `_DISPATCH`: `run_fea_validation` is served by `_TASK_DISPATCH`, so
    indexing `_DISPATCH` by every catalogue name raises `KeyError` and a sweep that only
    checks the exception type passes having called nothing at all.
    """
    code = ("from anvilate.mcp import serve_stdio; serve_stdio()",)
    body = (_BLOCKER.format(modules=("build123d", "OCP")) if block else "") + code[0]
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", body],
        input="".join(json.dumps(m) + "\n" for m in messages),
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        timeout=900,
    )
    replies = {}
    for line in done.stdout.splitlines():
        if line.strip():
            message = json.loads(line)
            replies[message.get("id")] = message
    return replies, done


def _argument_for(name: str, schema: dict, *, handle: str, documents: dict):
    """One schema-valid value for a required argument, from the schema and nothing else.

    Written against the schema because the hand table it replaces had `artifact` where
    `export_artifact` requires `format`, and `path` where `read_cad_file` requires `source`.
    Both tools refused the arguments and never ran.
    """
    if schema.get("enum"):
        return schema["enum"][0]
    if (schema.get("pattern") or "").startswith("^sha256:"):
        return handle
    kind = schema.get("type")
    if kind == "object":
        return documents.get(name, documents["spec"])
    if kind == "string":
        return {"folder": ".", "source": "plate.dxf", "query": "mass"}.get(name, "x")
    return {"integer": 1, "number": 1.0, "boolean": True, "array": []}.get(kind, "x")


@pytest.fixture(scope="module")
def served_subjects(tmp_path_factory):
    """A store holding one subject of every kind the tools take, and a context folder.

    Published while the extra IS present, which is the only way it can be published, and
    read back with it blocked -- the arrangement `store.py` describes when it speaks of "an
    operator pointing several instances at one directory".
    """
    pytest.importorskip("build123d")
    home = tmp_path_factory.mktemp("served")
    context, store = home / "context", home / "store"
    context.mkdir()
    shutil.copy(ROOT / "examples/context/plate.dxf", context / "plate.dxf")
    env = {
        "PYTHONPATH": str(SRC),
        "PATH": "/usr/bin:/bin",
        "ANVILATE_CONTEXT": str(context),
        "ANVILATE_SUBJECT_STORE": str(store),
    }
    spec = yaml.safe_load((ROOT / _SPEC).read_text(encoding="utf-8"))
    publish = [
        _INIT,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "build_part", "arguments": {"spec": spec}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "run_validation", "arguments": {"spec": spec}}},
    ]  # fmt: skip
    replies, done = _serve(publish, env=env, block=False)
    for which in (2, 3):
        assert "error" not in replies.get(which, {}), (
            f"the fixture could not publish a subject: {replies.get(which)}"
        )
    handles = sorted(set(re.findall(r"sha256:[0-9a-f]{64}", json.dumps(replies))))
    assert handles, f"no subject handle came back from the publishing run: {done.stdout[:300]}"
    return env, handles


def _call_every_tool(env, handles, *, block: bool):
    """Each tool, with its schema's required arguments, against each published handle.

    Every handle, because the store refuses a handle of the wrong kind and three tools want a
    screening where `build_part` publishes built geometry. Trying each is how the gate avoids
    a second hand-written table saying which tool wants which.
    """
    from anvilate.mcp import tool_catalog

    spec = yaml.safe_load((ROOT / _SPEC).read_text(encoding="utf-8"))
    documents = {
        "spec": spec,
        "document": spec,
        "combination": yaml.safe_load((ROOT / _COMBINATION).read_text(encoding="utf-8")),
        "study": {"kind": "sweep"},
    }
    messages, index = [_INIT], {}
    identifier = 2
    for tool in tool_catalog():
        schema = getattr(tool, "input_schema", None) or {}
        properties = schema.get("properties") or {}
        for handle in handles:
            arguments = {
                key: _argument_for(key, properties.get(key, {}), handle=handle,
                                   documents=documents)
                for key in schema.get("required", [])
            }  # fmt: skip
            index[identifier] = (tool.name, handle)
            messages.append({"jsonrpc": "2.0", "id": identifier, "method": "tools/call",
                             "params": {"name": tool.name, "arguments": arguments}})  # fmt: skip
            identifier += 1
            if not any(
                (properties.get(key, {}).get("pattern") or "").startswith("^sha256:")
                for key in schema.get("required", [])
            ):
                break  # it takes no subject, so one call is the whole story
    replies, done = _serve(messages, env=env, block=block)
    answers = {}
    for identifier, (name, handle) in index.items():
        reply = replies.get(identifier)
        answers.setdefault(name, []).append((handle, reply))
    return answers, done


def test_every_tool_is_actually_reached_on_a_core_install(served_subjects):
    """The anti-vacuity half, and the reason this gate was rewritten.

    The first version read like a thirteen-tool sweep and exercised six. It indexed
    `_DISPATCH` by every catalogue name, so `run_fea_validation` -- served by the Tasks
    transport -- raised `KeyError` and passed the check having called nothing; it used
    `artifact` and `path` where the schemas require `format` and `source`, so two tools
    refused the arguments; and it passed a handle that was in no store, so five more refused
    before doing anything.

    So this test does not check an answer. It checks that each tool got far enough to give
    one, and the test below checks what the answer was.
    """
    env, handles = served_subjects
    answers, done = _call_every_tool(env, handles, block=True)

    assert set(answers) == set(_tool_names()), (
        f"the sweep did not call every tool in the catalogue: {set(_tool_names()) ^ set(answers)}"
    )
    unreached = {}
    for name, attempts in answers.items():
        texts = []
        for _handle, reply in attempts:
            assert reply is not None, f"{name} got no reply at all: {done.stderr[-300:]}"
            texts.append(str((reply.get("error") or {}).get("message", "")))
        if all(any(mark in text for mark in _NEVER_REACHED) for text in texts):
            unreached[name] = texts[0][:160]
    assert not unreached, (
        "these tools refused before reaching their own work, so the sweep says nothing "
        f"about them: {unreached}"
    )


def test_no_tool_reports_a_core_install_as_a_defect(served_subjects):
    """What the answers were. `build_combination` answered -32603 "a defect in anvilate"."""
    env, handles = served_subjects
    answers, _done = _call_every_tool(env, handles, block=True)

    internal = {}
    for name, attempts in answers.items():
        for _handle, reply in attempts:
            error = reply.get("error") or {}
            if error.get("code") == _INTERNAL_ERROR:
                internal[name] = str(error.get("message"))[:160]
    assert not internal, f"a supported install is reported as a defect in anvilate: {internal}"


@pytest.mark.parametrize("tool", ("build_part", "build_combination", "render_viewport"))
def test_a_tool_that_needs_geometry_answers_tool_unavailable(tool, served_subjects):
    """TOOL_UNAVAILABLE, not INVALID_PARAMS: the remedy is an install, not an edit.

    `render_viewport` is here because the rewrite is what made it testable -- with a handle
    in no store it refused the subject and never asked for geometry at all.
    """
    env, handles = served_subjects
    answers, _done = _call_every_tool(env, handles, block=True)

    codes = {(reply.get("error") or {}).get("code") for _handle, reply in answers[tool]}
    assert _TOOL_UNAVAILABLE in codes, f"{tool} answered {codes} for a missing extra"


# --- one exit code for "install something", whichever extra is absent -------------------

#: Each optional extra, the module whose absence defines it, and a command that needs it.
#: `geometry` appears three times on purpose: `interfaces` and `verify` always answered 4 and
#: `read` answered 3 for the same STEP file, which is how the disagreement was found.
_CAPABILITY_PROBES = (
    ("geometry", "build123d", "interfaces", ("{step}",)),
    ("geometry", "build123d", "verify", ("{step}",)),
    ("geometry", "build123d", "read", ("{step}",)),
    ("export", "ezdxf", "read", ("examples/context/plate.dxf",)),
    ("ifc", "ifcopenshell", "export", ("{spec}", "--artifact", "ifc", "--output", "{out}/o.ifc")),
)


def test_the_probes_cover_every_extra_that_has_a_surface():
    """Keyed on `pyproject.toml`, so a new extra is not silently left unprobed.

    `dev` is the toolchain, and `pdf` and `mesh` have no surface: `extract_requirements_from_pdf`
    and `mesh_solid` are exported but no command or tool calls them, so nothing can reach
    their refusals. They are named here rather than omitted, so adding a surface for either
    -- or a new extra -- fails this test until a probe is written.
    """
    import tomllib

    manifest = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    declared = set(manifest["project"]["optional-dependencies"])
    probed = {extra for extra, _module, _command, _arguments in _CAPABILITY_PROBES}
    assert declared, "no optional extras were read out of pyproject.toml"
    assert declared - probed == {"dev", "pdf", "mesh"}, (
        f"an extra has no core-install probe: {declared - probed - {'dev', 'pdf', 'mesh'}}"
    )


@pytest.mark.parametrize(
    ("extra", "module", "command", "arguments"),
    _CAPABILITY_PROBES,
    ids=[f"{e}-{c}" for e, _m, c, _a in _CAPABILITY_PROBES],
)
def test_a_missing_extra_is_unbuilt_and_never_a_bad_request(
    extra, module, command, arguments, sound_step, tmp_path
):
    """Exit 4 and the install command, whichever extra is absent.

    These three surfaces disagreed. On one sound STEP file with the kernel absent,
    `interfaces` and `verify` answered 4 while `read` answered 3 -- "your request is wrong"
    about a file that was fine. `export --artifact ifc` without IfcOpenShell and `read` on a
    DXF without ezdxf answered 3 the same way. Every message was already right; only the code
    a script branches on was wrong, which is the half a human reading the terminal never sees.
    """
    filled = [a.format(spec=_SPEC, step=str(sound_step), out=str(tmp_path)) for a in arguments]
    body = (
        "import sys\n"
        "from anvilate.cli import main\n"
        f"sys.argv = ['anvilate', {command!r}] + {filled!r}\n"
        "raise SystemExit(main())\n"
    )
    done = _without_the_extra(body, modules=(module,))

    assert done.returncode == _EXIT_UNBUILT, (
        f"anvilate {command} answers {done.returncode} for a missing {extra} extra, where a "
        f"missing capability is 4: {done.stderr[-300:]}"
    )
    assert f"anvilate[{extra}]" in done.stderr, done.stderr[-300:]


def test_the_capability_refusals_keep_their_own_modules_type():
    """The marker is mixed in beside each module's refusal, never in place of it.

    Every `except ContextError` / `except GeometryError` in the library and in the MCP server
    has to keep catching these, or making the CLI answer 4 would turn an MCP refusal into
    -32603. This is the test that the two bases are both still there.
    """
    from anvilate.context import ContextCapabilityUnavailable, ContextError
    from anvilate.geometry import GeometryError, GeometryUnavailable
    from anvilate.refusal import CapabilityUnavailable

    assert issubclass(GeometryUnavailable, CapabilityUnavailable)
    assert issubclass(GeometryUnavailable, GeometryError)
    assert issubclass(ContextCapabilityUnavailable, CapabilityUnavailable)
    assert issubclass(ContextCapabilityUnavailable, ContextError)
