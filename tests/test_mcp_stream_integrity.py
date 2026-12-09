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
