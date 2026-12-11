"""The four published surfaces that are not a document schema, and their own versions.

The tool catalog, the `doctor` result, the command table and the third-party
discipline-module contract are contracts a reader outside this repository depends on, and
each was carried by the wrong version or by none. The catalog's sat inside the schema
references its tools point at; the doctor result's was the shared CLI-output version that
nineteen other commands also move. A client asking "did what I parse change?" could not get
an answer out of either. The module contract had no version at all -- `ModuleManifest`,
`ModuleRegistry` and `load_modules` were in the published surface file and gated, so a
change to them could not pass *unnoticed*, but there was no number an outside module author
could declare compatibility against the way an MCP client declares it against the catalog.
That was the gap issue #14 asked about, and `MODULE_CONTRACT_VERSION` is the answer.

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

from anvilate._cli_output import CLI_OUTPUT_SCHEMA_VERSION as CLI_ENVELOPE
from anvilate.contracts import (
    COMMAND_TABLE_VERSION,
    DOCTOR_RESULT_VERSION,
    MODULE_CONTRACT_VERSION,
    TOOL_CATALOG_VERSION,
    command_table_digest,
    doctor_result_digest,
    module_contract_digest,
    tool_catalog_digest,
)

_LOCK = pathlib.Path(__file__).with_name("surface_versions.json")
_REPO = pathlib.Path(__file__).resolve().parents[1]

_SURFACES = (
    ("tool-catalog", TOOL_CATALOG_VERSION, tool_catalog_digest),
    ("doctor-result", DOCTOR_RESULT_VERSION, doctor_result_digest),
    ("command-table", COMMAND_TABLE_VERSION, command_table_digest),
    ("module-contract", MODULE_CONTRACT_VERSION, module_contract_digest),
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


def test_the_discipline_modules_page_states_the_module_contract_version() -> None:
    """Where a module author meets it, which is the page they are reading to write one."""
    page = (_REPO / "docs" / "discipline-modules.md").read_text(encoding="utf-8")
    assert f"Module contract version {MODULE_CONTRACT_VERSION}" in page, (
        "the page that documents the third-party module contract does not state which "
        "version of it this is, so an author has nothing to pin"
    )


def test_the_declared_reply_keys_are_the_ones_the_confined_child_writes() -> None:
    """The one half of the module contract that cannot share a definition.

    `_sandbox_child.py` runs as `python -I <file>` and imports nothing from this library, on
    purpose: the confined process must not drag anvilate in. So `thirdparty.REPLY_KEYS`,
    which the published digest reads, is necessarily a second copy of what that file writes
    -- and a second copy is exactly what the rest of this contract is assembled to avoid.
    This is what holds the two together: the child's own source is parsed, every JSON object
    it hands back is collected, and the declared tuple has to be precisely that set. A key
    added to the child fails here; a declared key the child never writes fails here too.
    """
    import ast

    from anvilate import thirdparty

    child = (_REPO / "src" / "anvilate" / "_sandbox_child.py").read_text(encoding="utf-8")
    replies = [
        node.args[0]
        for node in ast.walk(ast.parse(child))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "dumps"
        and node.args
        and isinstance(node.args[0], ast.Dict)
    ]
    assert len(replies) >= 3, (
        f"found {len(replies)} JSON replies in the child; it writes one on success and two "
        "on failure, so this walk has stopped seeing them and the comparison below is "
        "against nothing"
    )
    written = {
        key.value
        for reply in replies
        for key in reply.keys
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    }
    assert written == set(thirdparty.REPLY_KEYS), (
        f"the child answers with {sorted(written)}; thirdparty.REPLY_KEYS declares "
        f"{sorted(thirdparty.REPLY_KEYS)}, and the published module contract digest reads "
        "the declaration. Move them together, and raise MODULE_CONTRACT_VERSION"
    )


def _no_required_safety_factor(_tag, _params, _required):
    return {"op": "screen", "tag": "t", "params": {}}


class _Member:
    def __init__(self, value: str) -> None:
        self.value = value


def _one_more_status() -> tuple[_Member, ...]:
    """Stands in for `CheckStatus` with one extra member, snapshot now rather than on use.

    Read lazily instead, this re-imported the name the test had already replaced with it and
    iterated itself to a RecursionError -- a bug in the stand-in that looked like a failure
    of the gate. The real members are taken once, here, while `CheckStatus` is still itself.
    """
    from anvilate.scorecard import CheckStatus

    return (*(_Member(status.value) for status in CheckStatus), _Member("probably_fine"))


_MUTATIONS = (
    # One entry per input the digest is assembled from: the four the page names, with
    # "what you may answer" spread across three of them. A part that does not move the
    # digest is a part the published version does not actually cover, which would make this
    # surface's promise narrower than the page says it is.
    (
        "the manifest schema",
        "anvilate.modules.ModuleManifest.model_json_schema",
        classmethod(lambda cls, **_: {"type": "object", "properties": {}}),
    ),
    ("the screen request", "anvilate.thirdparty.module_screen_request", _no_required_safety_factor),
    ("the reply keys", "anvilate.thirdparty.REPLY_KEYS", ("ok", "result")),
    ("the entry fields", "anvilate.thirdparty.ENTRY_FIELDS", frozenset({"name", "status"})),
    ("the status vocabulary", "anvilate.scorecard.CheckStatus", _one_more_status()),
    ("the confinement budget", "anvilate.thirdparty._TIMEOUT_SECONDS", 10),
)


@pytest.mark.parametrize(("part", "target", "replacement"), _MUTATIONS)
def test_every_part_of_the_module_contract_moves_its_digest(
    part, target, replacement, monkeypatch
) -> None:
    """Attack each input in turn, because a digest that ignores a part publishes a lie.

    The doctor surface learned the inverse of this the hard way -- its digest moved for
    something that was not its own -- and the cure there was an exclusion proved by making
    the excluded thing move. This is the same proof run the other way: every part named in
    `module_contract_digest`'s docstring as covered has to be a part a change to which
    actually reaches the number an author pinned.
    """
    before = module_contract_digest()
    monkeypatch.setattr(target, replacement)
    assert module_contract_digest() != before, (
        f"{part} changed and the module contract digest did not, so an author who pinned "
        f"{MODULE_CONTRACT_VERSION} would read a different contract under the same number"
    )


def test_the_doctor_digest_ignores_the_cli_envelopes_own_version(monkeypatch) -> None:
    """The coupling this surface was given its own version to escape.

    The digest reads the wire model's schema, which carries `schema` and `schema_version` —
    the CLI output contract's identity, moved by nineteen other commands. Left in, the
    doctor report's digest moved when a field was added to `study`, and the gate reported
    the doctor report as changed. Proving the exclusion needs the envelope version to
    MOVE while the digest stands still, so the model's schema is served with a different
    one and the digest is taken again.
    """
    from anvilate._cli_output import DoctorOutput

    real = DoctorOutput.model_json_schema(mode="serialization")
    assert {"schema", "schema_version"} <= set(real["properties"]), (
        "the envelope fields are gone from the model, so the exclusion describes nothing"
    )
    before = doctor_result_digest()

    bumped = json.loads(json.dumps(real).replace(CLI_ENVELOPE, "9.99.0"))
    assert bumped != real
    monkeypatch.setattr(DoctorOutput, "model_json_schema", classmethod(lambda cls, **_: bumped))
    assert doctor_result_digest() == before, (
        "the CLI envelope's version reaches the doctor surface's digest, so nineteen other "
        "commands can move it"
    )

    # And a change to the report's OWN shape still moves it.
    renamed = json.loads(json.dumps(real).replace('"checks"', '"entries"'))
    monkeypatch.setattr(DoctorOutput, "model_json_schema", classmethod(lambda cls, **_: renamed))
    assert doctor_result_digest() != before
