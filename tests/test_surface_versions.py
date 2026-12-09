"""The three published surfaces that are not a document schema, and their own versions.

The tool catalog, the `doctor` result and the command table are contracts a client reads,
and until now each was carried by a version that moves for other reasons: the catalog's
sat inside the schema references its tools point at, and the doctor result's was the
shared CLI-output version that nineteen other commands also move. A client asking "did
what I parse change?" could not get an answer out of either.

Each now declares its own version, publishes it where its reader will see it, and records
a digest of itself in `tests/surface_versions.json` — so the surface cannot move while the
version stands still (`trim-agent-tool-set` 3.1).
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

from anvilate.contracts import (
    COMMAND_TABLE_VERSION,
    DOCTOR_RESULT_VERSION,
    TOOL_CATALOG_VERSION,
    command_table_digest,
    doctor_result_digest,
    tool_catalog_digest,
)

_LOCK = pathlib.Path(__file__).with_name("surface_versions.json")
_REPO = pathlib.Path(__file__).resolve().parents[1]

_SURFACES = (
    ("tool-catalog", TOOL_CATALOG_VERSION, tool_catalog_digest),
    ("doctor-result", DOCTOR_RESULT_VERSION, doctor_result_digest),
    ("command-table", COMMAND_TABLE_VERSION, command_table_digest),
)


def _recorded() -> dict[str, dict[str, str]]:
    return json.loads(_LOCK.read_text(encoding="utf-8"))


@pytest.mark.parametrize(("surface", "version", "digest"), _SURFACES)
def test_a_surface_cannot_move_while_its_version_stands_still(surface, version, digest) -> None:
    recorded = _recorded()
    assert surface in recorded, f"{surface} is not recorded in {_LOCK.name}"
    assert version in recorded[surface], (
        f"{surface} declares version {version!r}, which {_LOCK.name} does not record. "
        f"Add {version!r}: {digest()!r} to it."
    )
    assert recorded[surface][version] == digest(), (
        f"the {surface} surface has changed under version {version!r}. Raise its version "
        f"in contracts.py and add the new digest {digest()!r} to {_LOCK.name}, keeping the "
        "earlier entries. A client that pinned the old version reads the old shape."
    )


@pytest.mark.parametrize(("surface", "version", "_digest"), _SURFACES)
def test_the_declared_version_is_the_newest_one_recorded(surface, version, _digest) -> None:
    """A bump cannot go backwards onto a shape that was already published."""
    versions = sorted(_recorded()[surface], key=lambda text: [int(p) for p in text.split(".")])
    assert versions[-1] == version, (
        f"{surface} declares {version!r} while {_LOCK.name} records a later {versions[-1]!r}"
    )


def test_nothing_else_is_recorded_than_the_surfaces_that_declare_a_version() -> None:
    assert set(_recorded()) == {surface for surface, _v, _d in _SURFACES}


def test_the_tool_catalog_publishes_its_version_where_a_client_will_see_it() -> None:
    """In `tools/list`'s `_meta`, which is where the protocol puts implementation detail."""
    from anvilate.mcp import handle_request

    reply = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    assert reply is not None
    result = reply["result"]
    assert result["_meta"]["dev.anvilate/catalogVersion"] == TOOL_CATALOG_VERSION
    # The tools themselves still arrive, and the version is not one of them.
    assert len(result["tools"]) >= 10
    assert all("catalogVersion" not in tool for tool in result["tools"])


def test_the_doctor_result_states_its_own_version_beside_the_envelopes() -> None:
    """Both, and they are different things: one moves with this report, one with the CLI."""
    from typing import get_args

    from anvilate._cli_output import CLI_OUTPUT_SCHEMA_VERSION, DoctorOutput, DoctorResultVersion

    assert get_args(DoctorResultVersion) == (DOCTOR_RESULT_VERSION,)
    assert "result_version" in DoctorOutput.model_fields
    completed = subprocess.run(
        [sys.executable, "-m", "anvilate.cli", "doctor", "--format", "json"],
        capture_output=True,
        text=True,
        cwd=_REPO,
        env={"PYTHONPATH": str(_REPO / "src"), "PATH": "/usr/bin:/bin"},
        check=False,
    )
    reported = json.loads(completed.stdout)
    assert reported["result_version"] == DOCTOR_RESULT_VERSION
    assert reported["schema_version"] == CLI_OUTPUT_SCHEMA_VERSION
    assert reported["result_version"] != reported["schema_version"]
    DoctorOutput.model_validate(reported)


def test_the_headless_cli_page_states_the_command_table_version() -> None:
    page = (_REPO / "docs" / "headless-cli.md").read_text(encoding="utf-8")
    assert f"Command table version {COMMAND_TABLE_VERSION}" in page, (
        "the page that carries the command table does not state which version of it this is"
    )
