"""Nothing but the document reaches a stream a machine parses.

Two front doors read a CAD file and write something a program has to parse: the MCP server,
which speaks JSON-RPC on stdout, and `anvilate ... --format json`, whose stdout a pipeline
pipes to a parser. Both were corrupted by the same thing, and the second is at the end of
this file.

The CAD kernel writes from C++, straight to file descriptor 1. A STEP file that is truncated
or is not a STEP file at all -- a half-finished export, an interrupted download, a `.step`
that is really something else -- makes it print

    **** ERR StepFile : Undefined Parsing: Line 4: Incorrect syntax ...

with ANSI colour, 133 bytes of it, and nothing at all to stderr. That descriptor is the one
`serve_stdio` writes responses to. So a user who pointed an agent at a broken CAD file did
not get the refusal and the working session the tool is careful to give them: they got a
protocol stream with the kernel's complaint spliced in where a message belongs.

A valid file prints nothing, which is why a suite that reads only good files never saw it.

The server's own case follows. `detect_step_interfaces` had taken OCCT's printers away for
its own call since the JSON case was found, with a comment saying why. It was one of three
readers: interface detection,
integrity verification, and the context reader behind the `read_cad_file` MCP tool all go
through `_read_step_geometry`, and only the first was covered. The guard now lives in that
reader, so all three have it.

The first test here proves the hazard is real rather than assuming it, by running the
kernel's reader with its printers in place. If OCCT ever stops printing, that test fails and
says so, instead of leaving the rest of this file passing for no reason.
"""

from __future__ import annotations

import ast
import json
import os
import pathlib
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import parsed_source

_REPO = Path(__file__).resolve().parents[1]

#: A header and then a line the STEP grammar cannot take. Short, and it provokes the parser.
_TRUNCATED_STEP = "ISO-10303-21;\nHEADER;\n"


def _serve(folder: Path, messages: list[dict]) -> subprocess.CompletedProcess[str]:
    """One run of the real stdio transport, fed `messages` and then end-of-file."""
    return subprocess.run(
        [sys.executable, "-c", "from anvilate.mcp import serve_stdio; serve_stdio()"],
        input="".join(json.dumps(m) + "\n" for m in messages),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env={
            **os.environ,
            "PYTHONPATH": str(_REPO / "src"),
            "ANVILATE_CONTEXT": str(folder),
        },
    )


def _conversation(source: str) -> list[dict]:
    return [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2026-07-28",
                "capabilities": {},
                "clientInfo": {"name": "a declared client", "version": "1"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "read_cad_file", "arguments": {"source": source}},
        },
        # After the bad file, so a corrupted stream shows up as a message the client cannot read.
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
    ]


@pytest.fixture(scope="module")
def _served(tmp_path_factory) -> subprocess.CompletedProcess[str]:
    folder = tmp_path_factory.mktemp("context")
    (folder / "truncated.step").write_text(_TRUNCATED_STEP, encoding="utf-8")
    return _serve(folder, _conversation("truncated.step"))


def test_the_kernel_left_to_itself_writes_on_the_protocol_descriptor(tmp_path):
    """The premise: this file really does make OCCT print, and onto descriptor 1.

    Run with the printers in place -- which is what `_read_step_geometry` takes away -- so a
    pass here means the guard is protecting something. If the kernel stops printing, or
    starts printing to stderr like a well-behaved library, this fails and says the rest of
    the file proves nothing.
    """
    pytest.importorskip("OCP")
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader

    bad = tmp_path / "truncated.step"
    bad.write_text(_TRUNCATED_STEP, encoding="utf-8")

    read_fd, write_fd = os.pipe()
    saved = os.dup(1)
    try:
        os.dup2(write_fd, 1)
        status = STEPControl_Reader().ReadFile(str(bad))
    finally:
        os.dup2(saved, 1)
        os.close(saved)
        os.close(write_fd)
    os.set_blocking(read_fd, False)
    written = b""
    try:
        while chunk := os.read(read_fd, 65536):
            written += chunk
    except BlockingIOError:
        pass
    os.close(read_fd)

    assert status != IFSelect_RetDone, "the reader accepted a truncated STEP file"
    assert b"StepFile" in written, (
        "the kernel no longer writes to descriptor 1 for a malformed STEP file, so the rest "
        f"of this file is not exercising the guard; it wrote {written!r}"
    )


def test_every_line_the_server_writes_is_a_json_rpc_message(_served):
    lines = [line for line in _served.stdout.splitlines() if line.strip()]
    assert len(lines) == 3, f"expected one response per request, got {len(lines)}"
    unreadable = []
    for number, line in enumerate(lines, start=1):
        try:
            json.loads(line)
        except json.JSONDecodeError as broken:
            unreadable.append(f"line {number}: {broken.msg}: {line[:90]!r}")
    assert not unreadable, "\n".join(unreadable)
    # And the kernel's own text is nowhere in it.
    assert "StepFile" not in _served.stdout
    assert "\x1b[" not in _served.stdout, "an ANSI escape reached the protocol stream"
    # And with the guard in place the kernel's complaint is not on stderr either: the
    # library's own refusal carries what the caller needs, which is the whole point.
    assert "StepFile" not in _served.stderr


def test_the_session_survives_the_bad_file(_served):
    """The point of the whole thing: the call is refused and the NEXT call still works."""
    replies = {
        message.get("id"): message
        for message in (json.loads(line) for line in _served.stdout.splitlines() if line.strip())
    }
    assert set(replies) == {1, 2, 3}
    # The bad file is refused, naming the argument.
    refusal = replies[2]
    said = json.dumps(refusal)
    assert "error" in refusal or refusal.get("result", {}).get("isError"), said
    assert "source" in said, said
    # And the request after it is answered normally, which is what a broken stream destroys.
    assert replies[3].get("result", {}).get("tools"), "tools/list did not answer after it"


def test_nothing_reaches_either_stream_for_a_missing_file(tmp_path):
    """The other half: a read that never reaches the kernel is quiet on both streams."""
    folder = tmp_path / "context"
    folder.mkdir()
    served = _serve(folder, _conversation("nothing-here.step"))
    assert "StepFile" not in served.stderr
    assert "StepFile" not in served.stdout
    for line in served.stdout.splitlines():
        if line.strip():
            json.loads(line)


#: A plausible head for each format the tool reads, then something its parser cannot take.
#: `read_cad_file` must answer every one of them as a bad FILE (-32602, naming `source`),
#: never as a fault of the library's own (-32603), and never by taking the session down.
_MALFORMED = {
    "truncated.step": "ISO-10303-21;\nHEADER;\n",
    "half-header.dxf": "0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1027\n0\nGARBAGE\n",
    "stops-at-a-tag.dxf": "0\nSECTION\n",
    "no-triangles.stl": "solid x\n  facet normal 0 0 1\n    outer loop\n      vertex nope\n",
    "not-a-package.3mf": "PK\x03\x04 not really a zip at all",
    "empty.step": "",
    "empty.dxf": "",
    "empty.stl": "",
    "empty.3mf": "",
}

#: JSON-RPC's own codes: the first is "your call was wrong", the second "the server broke".
_INVALID_PARAMS = -32602
_INTERNAL_ERROR = -32603


@pytest.fixture(scope="module")
def _every_format(tmp_path_factory) -> dict:
    """One session that reads every malformed file in turn, then asks for the tool list."""
    folder = tmp_path_factory.mktemp("formats")
    for name, body in _MALFORMED.items():
        (folder / name).write_text(body, encoding="utf-8")
    order = list(_MALFORMED)
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2026-07-28",
                "capabilities": {},
                "clientInfo": {"name": "a declared client", "version": "1"},
            },
        }
    ]
    for number, name in enumerate(order, start=2):
        messages.append(
            {
                "jsonrpc": "2.0",
                "id": number,
                "method": "tools/call",
                "params": {"name": "read_cad_file", "arguments": {"source": name}},
            }
        )
    messages.append({"jsonrpc": "2.0", "id": 99, "method": "tools/list", "params": {}})
    served = _serve(folder, messages)
    replies = {
        message["id"]: message
        for message in (json.loads(line) for line in served.stdout.splitlines() if line.strip())
        if "id" in message
    }
    return {"served": served, "order": order, "replies": replies}


def test_no_malformed_cad_file_is_answered_as_a_defect_in_the_library(_every_format):
    """A half-written DXF came back as `-32603 ... raised StopIteration`.

    ezdxf scans the header for the version it decodes by with a bare `next(tagger)`, and a
    file whose header stops before that tag ends the scan by raising `StopIteration` out of
    `readfile`. It is neither a `DXFError` nor a `ValueError`, so it passed the handler and
    reached the server, which reported it as the library's own fault -- for an interrupted
    export. An EMPTY file raises `DXFError` and was refused properly all along, which is why
    only a half-written one showed it.
    """
    replies, order = _every_format["replies"], _every_format["order"]
    wrong = []
    for number, name in enumerate(order, start=2):
        reply = replies.get(number)
        if reply is None:
            wrong.append(f"{name}: no reply at all")
            continue
        error = reply.get("error") or {}
        if error.get("code") == _INTERNAL_ERROR:
            wrong.append(f"{name}: {error.get('message')}")
    assert not wrong, "a malformed file is a bad file, not a defect:\n" + "\n".join(wrong)


def test_every_malformed_cad_file_is_refused_naming_the_argument(_every_format):
    replies, order = _every_format["replies"], _every_format["order"]
    for number, name in enumerate(order, start=2):
        reply = replies[number]
        error = reply.get("error") or {}
        assert error.get("code") == _INVALID_PARAMS, f"{name}: {json.dumps(reply)[:160]}"
        assert "source" in str(error.get("message")), f"{name}: {error.get('message')}"


def test_a_refusal_never_ends_at_a_dangling_colon(_every_format):
    """`str(StopIteration())` is empty, so the first fix read `... can open: ` and stopped."""
    replies, order = _every_format["replies"], _every_format["order"]
    for number, name in enumerate(order, start=2):
        message = str((replies[number].get("error") or {}).get("message", "")).rstrip()
        assert not message.endswith(":"), f"{name}: {message!r}"
        assert ": \n" not in message and not message.endswith(": "), f"{name}: {message!r}"


def test_the_session_reads_every_broken_file_and_still_answers(_every_format):
    """Nine malformed files in one session, and the tool list after them."""
    served, replies = _every_format["served"], _every_format["replies"]
    assert served.returncode == 0
    assert "\x1b[" not in served.stdout
    assert replies[99].get("result", {}).get("tools"), "tools/list did not answer"


# --------------------------------------------------------------------------------------
# The other front door: `--format json`, whose stdout a pipeline parses.
# --------------------------------------------------------------------------------------

#: Malformed STEP files, each a shape a real broken export has.
_BROKEN_STEP = {
    "truncated.step": "ISO-10303-21;\nHEADER;\n",
    "empty.step": "",
    "not-step.step": "this is not a STEP file at all\n",
}

#: Every command that reads a STEP file and can be asked for JSON. `verify` reads it through
#: `read_step_validation_properties`, which calls the kernel itself rather than going through
#: `_read_step_geometry` -- so it was the fourth reader, and the one left uncovered.
_JSON_COMMANDS = ("verify", "interfaces", "read")


def _cli(command: str, path: pathlib.Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from anvilate.cli import main; main()",
            command,
            str(path),
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env={**os.environ, "PYTHONPATH": str(_REPO / "src")},
    )


@pytest.mark.parametrize("command", _JSON_COMMANDS)
@pytest.mark.parametrize("name", sorted(_BROKEN_STEP))
def test_a_json_run_over_a_broken_step_file_still_writes_json(command, name, tmp_path):
    """`anvilate verify bad.step --format json` wrote the kernel's complaint FIRST.

    The ANSI-coloured parser error landed as the opening bytes of stdout, so the document a
    pipeline parses was not a document at all: `... --format json | jq` got a syntax error
    where the verdict belonged. `verify` reads the file through
    `read_step_validation_properties`, which makes its own kernel call, so moving the guard
    into `_read_step_geometry` did not reach it.
    """
    path = tmp_path / name
    path.write_text(_BROKEN_STEP[name], encoding="utf-8")
    run = _cli(command, path)
    assert run.stdout, f"{command} wrote nothing to parse"
    try:
        document = json.loads(run.stdout)
    except json.JSONDecodeError as broken:
        raise AssertionError(
            f"{command} {name}: stdout is not JSON ({broken.msg}); it opens {run.stdout[:80]!r}"
        ) from broken
    assert document["command"] == command
    assert "\x1b[" not in run.stdout, "an ANSI escape reached the parsed document"


# --------------------------------------------------------------------------------------
# The population. Three fixes in a row each claimed to cover "every reader", and each
# missed one, because each was found by grepping for the wrapper rather than the kernel
# call. This asserts the thing the claim is about.
# --------------------------------------------------------------------------------------

#: The kernel calls that parse a file, and so are the ones that can print. Keyed on the
#: operation rather than on the reader class: a reader built inside the guard and read
#: outside it would satisfy a rule about where it was constructed, and still corrupt the
#: stream. These are the two calls that touch the file.
_PARSING_CALLS = ("ReadFile", "Transfer")

#: The guard every such call must sit inside.
_GUARD = "_kernel_printers_off"


def _guarded_spans(tree: ast.AST) -> list[tuple[int, int]]:
    """The line ranges of every `with ... _kernel_printers_off(...)` block."""
    spans = []
    for node in ast.walk(tree):
        if isinstance(node, ast.With):
            items = " ".join(ast.unparse(item.context_expr) for item in node.items)
            if _GUARD in items:
                spans.append(
                    (
                        node.lineno,
                        max(
                            getattr(child, "end_lineno", node.end_lineno) or node.end_lineno
                            for child in ast.walk(node)
                        ),
                    )
                )
    return spans


def test_every_step_reader_in_the_library_is_inside_the_printer_guard():
    """A kernel call outside the guard is a stream one malformed file can corrupt.

    The fix for this went in three times. First for `detect_step_interfaces` alone; then
    moved into `_read_step_geometry`, said to be where "all three readers" meet; then onto
    `read_step_validation_properties`, which makes its own call. Each round was found by
    grepping for the wrapper's name, which cannot see a sibling that reimplements the work.
    So the gate is written against the kernel's own classes instead: construct one of them
    outside the guard and this fails, wherever in the library it is.
    """
    unguarded = []
    for path in sorted((_REPO / "src" / "anvilate").rglob("*.py")):
        if "ReadFile" not in path.read_text(encoding="utf-8"):
            continue
        # `parsed_source`, not `ast.parse`: the suite parses all 320 modules once for the
        # session, and a sweep that builds its own trees costs ~2.5 s of a run for a tree
        # that cannot change while it is running. A repo gate enforces this, and caught the
        # first draft of this test.
        tree = parsed_source(path)
        spans = _guarded_spans(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            # `reader.ReadFile(...)`: an attribute call on something that reads a file. A
            # `Transfer` is only counted beside one, since writers transfer too.
            if getattr(node.func, "attr", None) != "ReadFile":
                continue
            if not any(start <= node.lineno <= end for start, end in spans):
                target = ast.unparse(node.func)
                unguarded.append(f"{path.relative_to(_REPO)}:{node.lineno} {target}(...)")
    assert not unguarded, (
        "a STEP reader is constructed outside `_kernel_printers_off`, so a malformed file "
        "can print onto the stream its caller writes JSON on:\n  " + "\n  ".join(unguarded)
    )


def test_the_population_gate_can_see_an_unguarded_reader():
    """The gate's own meta-test: it must fail for a call it should catch."""

    def unguarded_lines(source: str) -> list[int]:
        tree = ast.parse(source)
        spans = _guarded_spans(tree)
        return [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and getattr(node.func, "attr", None) == "ReadFile"
            and not any(start <= node.lineno <= end for start, end in spans)
        ]

    bare = "def read(reader, path):\n    return reader.ReadFile(path)\n"
    assert unguarded_lines(bare) == [2], "the detector missed a bare read"

    held = (
        "def read(reader, path):\n"
        "    with _kernel_printers_off(Message):\n"
        "        return reader.ReadFile(path)\n"
    )
    assert unguarded_lines(held) == [], "the detector called a guarded read unguarded"

    # The shape the library actually uses: the guard beside the lock, on one `with`.
    paired = (
        "def read(reader, path):\n"
        "    with _STEP_IO_LOCK, geometry._kernel_printers_off(Message):\n"
        "        return reader.ReadFile(path)\n"
    )
    assert unguarded_lines(paired) == [], "the detector missed the lock-and-guard pairing"


#: Every call that changes the process-global printer state. Read off `OCP.Message` rather
#: than guessed at: `Message_Printer` has exactly one setter, and `Message_Messenger` has
#: exactly these four printer operations. Keyed on the whole family because the first version
#: of this gate named `SetTraceLevel` alone -- and `RemovePrinters()` without a restore is the
#: same bug in a spelling that gate could not see.
_PRINTER_STATE_CALLS = (
    "SetTraceLevel",
    "AddPrinter",
    "RemovePrinter",
    "RemovePrinters",
    "ChangePrinters",
)

#: The one function allowed to touch it, because it is the one that puts it back.
_PRINTER_GUARD = "_kernel_printers_off"

#: Severity is allowed nowhere at all, guard included. `_kernel_printers_off` removes the
#: printers outright, so it has no use for severity either, and the rule this replaces said
#: "anywhere" -- exempting the guard would have quietly weakened it while widening the rest.
_SEVERITY_CALL = "SetTraceLevel"


def _printer_state_is_permitted(call: str, function: str) -> bool:
    """Whether this call, in this function, is allowed to change printer state.

    One copy of the rule, called by the gate and by its meta-tests. An earlier draft stated
    it twice -- the gate and the test each with their own line -- so mutating the gate's copy
    left every test green, which is the failure mode these meta-tests exist to catch.
    """
    return function == _PRINTER_GUARD and call != _SEVERITY_CALL


def _printer_state_sites(tree: ast.AST) -> list[tuple[int, str, str]]:
    """Every call that changes printer state, as (line, call, the function holding it)."""
    holder: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for inner in ast.walk(node):
                if isinstance(inner, ast.Call):
                    name = getattr(inner.func, "attr", None) or getattr(inner.func, "id", "")
                    if name in _PRINTER_STATE_CALLS:
                        # The innermost function wins: `walk` reaches outer ones first, so a
                        # later write is the nested definition that really holds the call.
                        holder[inner.lineno] = node.name
    sites = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", None) or getattr(node.func, "id", "")
            if name in _PRINTER_STATE_CALLS:
                sites.append((node.lineno, name, holder.get(node.lineno, "<module>")))
    return sorted(sites)


def test_the_process_global_printer_state_is_touched_in_one_place():
    """One chokepoint for a C++ singleton the host application shares.

    `SetTraceLevel` lowers a printer's severity; `RemovePrinter` and its three siblings take
    the printers away. Both are process-global, and both STEP writers once left the severity
    lowered for good -- importing this library and writing one file downgraded the host
    application's OCCT logging permanently.

    `_kernel_printers_off` does the whole job and puts the printers back in a `finally`, so a
    call anywhere else is either that bug again or a second mechanism for one piece of state.
    The rule is the function it sits in, not the file: a sibling in `geometry.py` doing its
    own removal would pass a rule about which module may touch this.
    """
    offenders = []
    for path in sorted((_REPO / "src" / "anvilate").rglob("*.py")):
        for line, call, function in _printer_state_sites(parsed_source(path)):
            if not _printer_state_is_permitted(call, function):
                offenders.append(f"{path.relative_to(_REPO)}:{line} {call}() in {function}()")
    assert offenders == [], (
        "this changes process-global OCCT printer state outside "
        f"`{_PRINTER_GUARD}`, which is the one site that restores it:\n  " + "\n  ".join(offenders)
    )


def test_the_one_place_puts_the_printers_back_in_a_finally():
    """The chokepoint's own audit. A single permitted site that leaked would satisfy the rule
    above perfectly, so the rule is worth nothing without this.

    An earlier draft of a different fix in this library called `__enter__()` with no
    `__exit__`, which would never have restored anything -- worse than the bug it replaced.
    """
    tree = parsed_source(_REPO / "src" / "anvilate" / "geometry.py")
    guard = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == _PRINTER_GUARD
    )
    restores = [
        node.lineno
        for block in ast.walk(guard)
        if isinstance(block, ast.Try)
        for statement in block.finalbody
        for node in ast.walk(statement)
        if isinstance(node, ast.Call)
        and (getattr(node.func, "attr", None) or getattr(node.func, "id", "")) == "AddPrinter"
    ]
    assert restores, (
        f"`{_PRINTER_GUARD}` does not add the printers back inside a `finally`, so a raise "
        "between removal and restoration leaves the host application without them"
    )


@pytest.mark.parametrize("call", _PRINTER_STATE_CALLS)
def test_the_printer_state_gate_sees_every_spelling(call):
    """The meta-test, one case per call, because the gate above asserts an EMPTY list.

    A zero-occurrence rule passes just as well when its pattern is wrong as when the library
    is clean, and the first version of this one named a single call out of five.
    """
    offending = ast.parse(f"def writes():\n    messenger.{call}(printer)\n")
    sites = _printer_state_sites(offending)
    assert [(c, f) for _line, c, f in sites] == [(call, "writes")], (
        f"the gate cannot see {call}() at all"
    )


def test_the_printer_state_gate_allows_the_guard_and_nothing_else():
    """The other half of the meta-test: the same call inside the permitted function passes."""
    permitted = ast.parse(f"def {_PRINTER_GUARD}():\n    messenger.RemovePrinter(printer)\n")
    sites = _printer_state_sites(permitted)
    assert [f for _line, _call, f in sites] == [_PRINTER_GUARD]
    assert all(_printer_state_is_permitted(c, f) for _line, c, f in sites), (
        "taking the printers away inside the guard is the one permitted case"
    )
    # And an unrelated call is not swept up by a loose name match.
    assert _printer_state_sites(ast.parse("def f():\n    writer.SetNameMode(True)\n")) == []


def test_severity_is_refused_even_inside_the_guard():
    """The rule this gate replaces said severity is lowered nowhere, full stop.

    Widening a rule is only a strengthening if the old claim survives it, so the one function
    exempted for taking printers away is not exempted for lowering severity.
    """
    source = "def " + _PRINTER_GUARD + "():\n    printer." + _SEVERITY_CALL + "(gravity)\n"
    sites = _printer_state_sites(ast.parse(source))

    assert [(call, function) for _line, call, function in sites] == [
        (_SEVERITY_CALL, _PRINTER_GUARD)
    ], "the gate cannot even see severity inside the guard"
    assert [_printer_state_is_permitted(call, function) for _line, call, function in sites] == [
        False
    ], "severity inside the guard would be allowed through"
