"""Nothing but JSON-RPC reaches the stream the server speaks JSON-RPC on.

The CAD kernel writes from C++, straight to file descriptor 1. A STEP file that is truncated
or is not a STEP file at all -- a half-finished export, an interrupted download, a `.step`
that is really something else -- makes it print

    **** ERR StepFile : Undefined Parsing: Line 4: Incorrect syntax ...

with ANSI colour, 133 bytes of it, and nothing at all to stderr. That descriptor is the one
`serve_stdio` writes responses to. So a user who pointed an agent at a broken CAD file did
not get the refusal and the working session the tool is careful to give them: they got a
protocol stream with the kernel's complaint spliced in where a message belongs.

A valid file prints nothing, which is why a suite that reads only good files never saw it.

`detect_step_interfaces` had taken OCCT's printers away for its own call since the JSON case
was found, with a comment saying why. It was one of three readers: interface detection,
integrity verification, and the context reader behind the `read_cad_file` MCP tool all go
through `_read_step_geometry`, and only the first was covered. The guard now lives in that
reader, so all three have it.

The first test here proves the hazard is real rather than assuming it, by running the
kernel's reader with its printers in place. If OCCT ever stops printing, that test fails and
says so, instead of leaving the rest of this file passing for no reason.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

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
