"""The headless CLI, and the exit codes a CI job actually reads.

`headless-automation` requires `anvilate build|check|export|diff` "producing the same
artifacts, scorecards, and exit codes deterministically", and until this module there was
no `anvilate` command at all. One of the four is backed today; the other three are refused
by name with what each is waiting on, because "unknown command: build" tells a script
author they typed it wrong when the truth is that the operation is specified and unbuilt.

The exit code is the interface, so most of this file is about the code rather than the
text, and the load-bearing one is 2: a card that could not be evaluated is not a pass, and
a merge gate must not go green on it.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from anvilate.cli import (
    _ARTIFACTS,
    _COMMAND_EXAMPLES,
    _UNBUILT,
    _UNBUILT_ARTIFACTS,
    EXIT_BAD_REQUEST,
    EXIT_CODES,
    EXIT_FAILED,
    EXIT_INTERNAL_ERROR,
    EXIT_NOT_EVALUATED,
    EXIT_OK,
    EXIT_UNBUILT,
    _spelled,
    run,
)
from anvilate.scorecard import CheckStatus
from cli_output import run_cli

_REPO = Path(__file__).resolve().parent.parent

_SPEC = """
anvilate_spec: "1.1.0"
name: deck_plate
description: A mezzanine deck plate.
units: {value: SI, origin: user_stated}
material: {ref: ASTM-A36}
manufacturing: {process: sheet_metal}
acceptance: {tiers: [T1_analytical]}
"""


# A spec that reaches a pack screen, so a run summary has real verdicts to count.
_LUG_SPEC = """
anvilate_spec: "1.3.0"
name: padeye
description: A lifting lug.
units: {value: SI, origin: user_stated}
material: {ref: ASTM-A36}
manufacturing: {process: sheet_metal}
acceptance: {tiers: [T1_analytical]}
element_type: lifting_lug
element_params:
  name: padeye
  material: ASTM-A36
  width: {magnitude: 120.0, unit: mm}
  hole_diameter: {magnitude: 40.0, unit: mm}
  thickness: {magnitude: 20.0, unit: mm}
  load: {magnitude: 60.0, unit: kN}
constraints:
  min_safety_factor: {value: 2.0, origin: user_stated}
"""

_BASE_PLATE_SPEC = """
anvilate_spec: "1.3.0"
name: bp1
description: A rectangular column base plate.
units: {value: SI, origin: user_stated}
material: {ref: ASTM-A36}
manufacturing: {process: cnc_milling}
acceptance: {tiers: [T1_analytical]}
element_type: base_plate
element_params:
  name: bp1
  width: {magnitude: 300.0, unit: mm}
  depth: {magnitude: 240.0, unit: mm}
  plate_thickness: {magnitude: 25.0, unit: mm}
  cantilever: {magnitude: 50.0, unit: mm}
  plate_material: ASTM-A36
  axial_load: {magnitude: 200.0, unit: kN}
  concrete_strength: {magnitude: 25.0, unit: MPa}
"""


def _hostile_documents():
    """Documents that are valid per the schema and hostile to the screen, from the screening
    tests — one corpus, exercised at both surfaces."""
    from test_screening import _adversarial_specs

    return _adversarial_specs()


def _run(*argv):
    return run_cli(*argv)


def _write_four_hole_step(path: Path, *, locator=None) -> Path:
    from build123d import Align, Box, Cylinder, Location, export_step

    shape = Box(100, 80, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
    for x in (-30, 30):
        for y in (-20, 20):
            shape = shape - Cylinder(5, 10, align=(Align.CENTER, Align.CENTER, Align.MIN)).moved(
                Location((x, y, 0))
            )
    if locator == "bore":
        shape = shape - Cylinder(15, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
    elif locator == "boss":
        shape = shape + Cylinder(15, 5, align=(Align.CENTER, Align.CENTER, Align.MIN)).moved(
            Location((0, 0, 10))
        )
    export_step(shape, path)
    return path


def _write_four_hole_assembly_step(path: Path, *, touching: bool = False) -> Path:
    from build123d import Box, Compound, Location, export_step, import_step

    plate_path = path.with_name("assembly-plate.step")
    plate = import_step(_write_four_hole_step(plate_path))
    location = (0, 0, 20) if touching else (150, 0, 0)
    other = Box(20, 20, 20).moved(Location(location))
    shape = Compound(children=[plate, other]) if touching else plate + other
    export_step(shape, path)
    return path


def _write_cylindrical_mate_step(
    path: Path, *, shaft_radius: float = 4.9, extra_collision: bool = False
) -> Path:
    from build123d import Align, Box, Compound, Cylinder, Location, export_step

    plate = Box(100, 80, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
    plate -= Cylinder(5, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
    pin = Cylinder(shaft_radius, 20, align=(Align.CENTER, Align.CENTER, Align.MIN)).moved(
        Location((0, 0, -5))
    )
    if extra_collision:
        pin += Box(8, 4, 5, align=(Align.MIN, Align.CENTER, Align.MIN)).moved(Location((3, 0, 0)))
    export_step(Compound(children=[plate, pin]), path)
    return path


def _write_planar_gap_step(path: Path) -> Path:
    from build123d import Box, Compound, Location, export_step

    base = Box(100, 80, 10)
    separated = Box(20, 20, 20).moved(Location((40, 30, 16)))
    export_step(Compound(children=[base, separated]), path)
    return path


def _write_interference_step(path: Path, *, center_z: float = 10) -> Path:
    from build123d import Box, Compound, Location, export_step

    base = Box(100, 80, 10)
    intruder = Box(20, 20, 20).moved(Location((0, 0, center_z)))
    export_step(Compound(children=[base, intruder]), path)
    return path


@pytest.fixture
def spec_file(tmp_path):
    path = tmp_path / "deck.yaml"
    path.write_text(_SPEC, encoding="utf-8")
    return path


def test_check_screens_a_spec_and_reports_the_card(spec_file):
    code, out, err = _run("check", str(spec_file))
    assert "deck_plate: NOT_EVALUATED" in out
    # The reason travels with the verdict — the whole point of a not-evaluated tier.
    assert "declares no structural element type" in out
    assert code == EXIT_NOT_EVALUATED
    # stderr carries the blocking checks — see the stderr tests below.
    assert "not_evaluated: T1 analytical" in err


def test_a_card_that_could_not_be_evaluated_does_not_exit_zero(spec_file):
    """No-silent-green, as the thing a CI job actually branches on.

    This is the whole reason the code is not a boolean. A merge gate running
    `anvilate check` must not go green because nothing happened to fail.
    """
    code, _out, _err = _run("check", str(spec_file))
    assert code != EXIT_OK
    assert code != EXIT_FAILED, "a screen that could not run is not a screen that failed"


def test_every_scorecard_status_has_an_exit_code_and_only_pass_is_zero():
    """A fifth status must be a decision somebody makes, not a silent 0.

    The map is total over the enumeration and asserted total here, so adding a status
    without deciding its exit code fails rather than falling through to success.
    """
    assert set(EXIT_CODES) == set(CheckStatus), "a status has no exit code"
    zero = {status for status, code in EXIT_CODES.items() if code == EXIT_OK}
    # Over-margin and a deliberate deferral are the two non-blocking statuses: an
    # over-engineered part is still a part that passed, and a concept screen is what the
    # engineer asked for. Everything else has to be a non-zero decision.
    assert zero == {CheckStatus.PASS, CheckStatus.OVER_MARGIN, CheckStatus.OUT_OF_DEPTH}
    assert EXIT_CODES[CheckStatus.NOT_EVALUATED] != EXIT_CODES[CheckStatus.FAIL], (
        "a card that could not be evaluated and one that failed are different answers"
    )


def test_json_output_is_the_whole_card_not_a_summary(spec_file):
    code, out, _err = _run("check", "--format", "json", str(spec_file))
    payload = json.loads(out)
    # A list whatever the count. A shape that changes with the number of arguments is a
    # shape every caller has to branch on, and the branch is wrong the first time a
    # directory happens to hold exactly one spec.
    # `status` is the run-level verdict the text summary prints; it joined `specs` when the
    # payload stopped dropping the two conclusions the text rendering carries. The keys are
    # asserted exactly rather than by membership, so a third cannot appear unremarked.
    # `profile` is the industry profile the run was screened under, null without one.
    assert sorted(payload) == ["command", "profile", "schema", "schema_version", "specs", "status"]
    assert payload["profile"] is None
    assert len(payload["specs"]) == 1
    entry = payload["specs"][0]
    assert sorted(entry) == [
        "failure_modes",
        "governing",
        "margins",
        "name",
        "needs",
        "path",
        "scorecard",
        "status",
    ]
    assert entry["path"] == str(spec_file) and entry["name"] == "deck_plate"
    assert [e["status"] for e in entry["scorecard"]["entries"]] == ["not_evaluated", "pass"]
    assert code == EXIT_NOT_EVALUATED


def test_the_json_says_everything_the_text_says(tmp_path):
    """Two renderings of one run, compared line by line rather than spot-checked.

    The payload used to carry `entries` and nothing else: not the card's verdict, and not
    the governing check. The verdict is recoverable from the exit code; **`governing` is not
    recoverable at all** without reimplementing `Scorecard.governing()` — the worst check by
    a specific ordering — at every call site that reads this JSON. A layer of verdicts
    dropped from a machine-readable rendering is the same silent green the interchange file
    is gated against.

    Two specs, so the run-level summary line is exercised as well as the per-spec ones —
    and they screen to *different* verdicts on purpose. Two cards that agree cannot tell a
    worst-of from a best-of, and the mutation that swaps them survived while they did.
    """
    first, second = tmp_path / "a.yaml", tmp_path / "b.yaml"
    first.write_text(_SPEC, encoding="utf-8")
    second.write_text(
        _SPEC.replace("deck_plate", "other_plate").replace("ASTM-A36", "NOT-A-REAL-ALLOY"),
        encoding="utf-8",
    )

    _code, text, _err = _run("check", str(first), str(second))
    code, raw, _err = _run("check", "--format", "json", str(first), str(second))
    payload = json.loads(raw)

    # The run-level verdict, which the text prints as its last line.
    # The prefix is the contract a log filter greps for; the counts after it say how much
    # of the run was affected, which `60 specs: FAIL` over 58 passing parts did not.
    summary = text.splitlines()[-1]
    assert summary.startswith(f"2 specs: {payload['status'].upper()}")
    assert summary.endswith("passed") or "failed" in summary or "not evaluated" in summary

    assert len(payload["specs"]) == 2
    for entry in payload["specs"]:
        block = next(b for b in text.split("\n\n") if b.startswith(f"{entry['name']}  ("))
        lines = block.splitlines()
        assert lines[0] == f"{entry['name']}  ({entry['path']}): {entry['status'].upper()}"
        governing = entry["governing"]
        printed = next(line for line in lines if line.startswith("  governing:"))
        assert governing is not None, "the text names a governing check and the JSON has none"
        assert printed.split(":", 1)[1].strip() == (f"{governing['name']} ({governing['status']})")
        # And every check in the text is one the JSON carries, with the same verdict.
        # By what the line IS, not by where it sits: the card's trailing lines (governing,
        # the unevaluated count, the needs report) grow, and a slice off the end silently
        # started counting one of them as a check.
        statuses = {status.value for status in CheckStatus}
        rendered = [
            line
            for line in lines[1:]
            if not line.startswith("       ") and line.split()[0] in statuses
        ]
        assert len(rendered) == len(entry["scorecard"]["entries"])
        for line, check in zip(rendered, entry["scorecard"]["entries"], strict=True):
            assert line.split() == [check["status"], *check["name"].split()]

    verdicts = {entry["status"] for entry in payload["specs"]}
    assert verdicts == {"not_evaluated", "fail"}, verdicts
    assert payload["status"] == "fail", "the run reports the worst card, not the best"
    assert code == EXIT_FAILED


def test_the_export_roll_up_is_in_both_renderings_and_is_the_exit_code(tmp_path):
    """`check` prints its run-level verdict in text and in JSON. `export` printed it in
    neither, and a CI job publishing bundles for a repository got N blocks with the worst
    to be found by scanning them. A verdict only an exit code carries is one nobody reads
    in a log.

    The three are one computation now, so the printed line, the payload and the exit code
    cannot disagree about the same run — which is the failure having three of them invites.
    """
    first, second = tmp_path / "a.yaml", tmp_path / "b.yaml"
    first.write_text(_SPEC, encoding="utf-8")
    second.write_text(
        _SPEC.replace("deck_plate", "other_plate").replace("ASTM-A36", "NOT-A-REAL-ALLOY"),
        encoding="utf-8",
    )

    code, text, _err = _run("export", str(first), str(second))
    json_code, raw, _err = _run("export", "--format", "json", str(first), str(second))
    payload = json.loads(raw)

    assert {bundle["bundle"]["status"] for bundle in payload["bundles"]} == {
        "not_evaluated",
        "fail",
    }, "the two bundles agree, so a worst-of and a best-of are indistinguishable here"
    assert payload["status"] == "fail"
    assert text.splitlines()[-1].startswith("2 bundles: FAIL")
    assert "1 failed" in text.splitlines()[-1], "the roll-up line no longer says how many"
    assert code == json_code == EXIT_FAILED


def test_a_card_with_nothing_to_govern_says_so_in_both_renderings():
    """`governing()` returns None on an ordinary card of passing checks that carry no
    safety factor. The text prints a line saying so rather than omitting it, because a
    missing line and a card with nothing to govern must not look the same — and the JSON
    key is present and null for exactly the same reason."""
    from anvilate.cli import _render
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    card = Scorecard(
        entries=(ScorecardEntry(name="tip deflection", status=CheckStatus.PASS, detail="4.8 mm"),)
    )
    assert card.governing() is None
    assert "governing:     none" in _render("plate", card)


@pytest.mark.parametrize("command", sorted(_UNBUILT))
def test_an_unbuilt_command_is_refused_by_name_with_what_it_waits_on(command):
    code, out, err = _run(command)
    assert code == EXIT_UNBUILT
    assert out == ""
    assert command in err
    assert "openspec/specs/" in err, "the refusal names no place to go and read"
    assert code not in (EXIT_OK, EXIT_FAILED, EXIT_NOT_EVALUATED), (
        "an unbuilt operation must not be reportable as any kind of verdict"
    )


def test_the_unbuilt_list_is_the_specs_own_minimum_minus_what_is_backed():
    """The four commands the requirement names, split into what is backed and what is not.

    `export` was on this list for one commit, refused whole because it "writes a downstream
    artifact from a built part". True of a DXF and of QIF results, false of the evidence
    bundle, which is assembled from a scorecard and which the MCP tool's own format
    enumeration has always listed beside them. A refusal wide enough to cover something that
    works is as misleading as a missing one.
    """
    required = {"build", "check", "export", "diff"}
    # Every named command has a backed path now. Build is intentionally pattern-limited,
    # but a supported base_plate invocation produces the artifact rather than a refusal.
    assert set(_UNBUILT) == required - {"build", "check", "export", "diff"}


def test_a_missing_file_and_an_invalid_document_are_both_bad_requests(tmp_path):
    code, out, err = _run("check", str(tmp_path / "nope.yaml"))
    assert (code, out) == (EXIT_BAD_REQUEST, "")
    assert "No such file" in err

    bad = tmp_path / "bad.yaml"
    bad.write_text("name: x\n", encoding="utf-8")
    code, out, err = _run("check", str(bad))
    assert (code, out) == (EXIT_BAD_REQUEST, "")
    # Every path, not the first: fixing a spec one error per run is the experience this
    # avoids, and the loader already produced them all.
    assert err.count("Field required") >= 4


def test_a_document_that_is_not_a_mapping_at_all_is_a_bad_request(tmp_path):
    path = tmp_path / "list.yaml"
    path.write_text("- just\n- a list\n", encoding="utf-8")
    code, _out, err = _run("check", str(path))
    assert code == EXIT_BAD_REQUEST
    assert err.strip(), "the refusal says nothing"


def test_the_command_runs_as_a_real_process(spec_file):
    """The console script, driven the way a CI job drives it.

    `run()` returning an int is not evidence the installed entry point exits with it — the
    two are joined by one `SystemExit` this test is the only thing to visit.
    """
    completed = subprocess.run(
        [sys.executable, "-m", "anvilate.cli", "check", str(spec_file)],
        capture_output=True,
        text=True,
        cwd=_REPO,
        env={"PYTHONPATH": str(_REPO / "src"), "PATH": "/usr/bin:/bin"},
        timeout=180,
        check=False,
    )
    assert completed.returncode == EXIT_NOT_EVALUATED, completed.stderr
    assert "deck_plate: NOT_EVALUATED" in completed.stdout


def test_every_declared_console_script_resolves_to_a_callable():
    """A module nothing installs as a command is not a CLI, and a command pointing at a
    symbol that has moved is worse — it installs fine and fails the first time it is run.

    The first version of this asserted one substring of `pyproject.toml`, which covers one
    of the two scripts and resolves neither. This is the rule `ToolDefinition.backing`
    follows, pointed at the entry points a user actually receives: import the module, get
    the attribute, require it to be callable.
    """
    import importlib
    import tomllib

    config = tomllib.loads((_REPO / "pyproject.toml").read_text(encoding="utf-8"))
    scripts = config["project"]["scripts"]
    assert set(scripts) == {"anvilate", "anvilate-mcp"}, scripts

    for name, target in scripts.items():
        module_name, separator, attribute = target.partition(":")
        assert separator, f"{name} declares {target!r}, which names no attribute"
        module = importlib.import_module(module_name)
        entry = getattr(module, attribute, None)
        assert callable(entry), f"{name} points at {target}, which is not callable"

    # And the one this file exercises really is the one installed.
    assert scripts["anvilate"] == "anvilate.cli:main"
    from anvilate.cli import main

    assert importlib.import_module("anvilate.cli").main is main


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param([], id="no command"),
        pytest.param(["check"], id="check with no file"),
        pytest.param(["frobnicate"], id="unknown command"),
        pytest.param(["check", "a.yaml", "--format", "xml"], id="bad option value"),
        pytest.param(["check", "a.yaml", "--nonsense"], id="unknown option"),
    ],
)
def test_a_usage_error_can_never_be_read_as_a_verdict(argv):
    """`ArgumentParser.error` exits **2**, hardcoded, and 2 is this CLI's "could not be
    evaluated". So every usage error came back with the code the docs tell a CI job it may
    accept — `anvilate check part.yaml || [ $? -eq 2 ]` read a typo as a screen that ran and
    could not conclude. A silent green produced by the feature that exists to stop them.

    A usage error is a bad request, which is what 3 already means.
    """
    with pytest.raises(SystemExit) as exit_info:
        _run(*argv)
    code = exit_info.value.code
    assert code == EXIT_BAD_REQUEST, argv
    assert code not in (EXIT_OK, EXIT_FAILED, EXIT_NOT_EVALUATED, EXIT_UNBUILT)


def test_help_still_exits_zero():
    """`--help` goes through `exit()` rather than `error()`; asking for help is not a
    failure, and moving the error code must not have moved this one."""
    with pytest.raises(SystemExit) as exit_info:
        _run("--help")
    assert exit_info.value.code == EXIT_OK


# --- export, and the artifact that needs no geometry -------------------------------------


def test_export_renders_the_evidence_bundle_from_a_spec_alone(spec_file):
    code, out, err = _run("export", str(spec_file))
    assert "bundle NOT_EVALUATED" in out
    # The disclaimer is a constant on the rendering, so it cannot be forgotten here.
    assert "not a substitute for detailed analysis" in out
    assert code == EXIT_NOT_EVALUATED
    assert err == ""


def test_export_json_is_the_bundle_document(spec_file):
    code, out, _err = _run("export", "--format", "json", str(spec_file))
    payload = json.loads(out)
    # A list whatever the count, the same shape `check --format json` uses.
    # `status` is the run-level roll-up, which is also the exit code. Keys asserted
    # exactly rather than by membership, so a third cannot appear unremarked.
    assert sorted(payload) == [
        "artifact",
        "bundles",
        "command",
        "schema",
        "schema_version",
        "status",
    ]
    assert len(payload["bundles"]) == 1
    entry = payload["bundles"][0]
    assert entry["path"] == str(spec_file) and entry["name"] == "deck_plate"
    assert entry["bundle"]["status"] == "not_evaluated"
    assert "checks" in entry["bundle"]["covers"]
    assert code == EXIT_NOT_EVALUATED


@pytest.mark.parametrize("artifact", sorted(_UNBUILT_ARTIFACTS))
def test_an_artifact_that_needs_geometry_is_refused_by_name(spec_file, artifact):
    code, out, err = _run("export", "--artifact", artifact, str(spec_file))
    assert code == EXIT_UNBUILT
    assert out == ""
    assert artifact in err and "openspec/specs/" in err


def test_qif_results_are_produced_from_a_spec_file_alone(tmp_path):
    """The finding this path exists because of: `export --artifact qif` was refused, and the
    reason given was that "QIF results carry measured characteristics against a built part".

    `export_qif_results` takes a `BundleSections` and touches no geometry — which is what
    `artifact-export` asks of it, what `docs/quality-interchange.md` is written about, and
    what `examples/lug_scorecard_as_qif.py` has shipped since the module landed. The command
    was refusing a capability the library had.
    """
    from anvilate.export.qif import QIF_NAMESPACE, qif_schema_issues

    path = tmp_path / "lug.yaml"
    path.write_text(_LUG_SPEC, encoding="utf-8")
    code, out, err = _run("export", "--artifact", "qif", str(path))
    assert code == EXIT_OK, err
    assert qif_schema_issues(out) == [], out[:400]

    root = ET.fromstring(out)
    assert root.tag == f"{{{QIF_NAMESPACE}}}QIFDocument"
    # Every check on the card crossed, which is the property the whole mapping exists for.
    characteristics = root.findall(
        f".//{{{QIF_NAMESPACE}}}CharacteristicItems/*",
    )
    from anvilate.screening import screen_spec
    from anvilate.spec import load_spec_yaml

    assert len(characteristics) == len(screen_spec(load_spec_yaml(_LUG_SPEC)).entries)
    # And the watermark rode along: this is a screen, and the document says so on its face.
    scope = root.findtext(f"{{{QIF_NAMESPACE}}}Header/{{{QIF_NAMESPACE}}}Scope")
    assert "not a certified analysis" in scope


def test_the_qif_spec_digest_is_the_documents_and_not_the_files(tmp_path):
    """Two YAML files that differ only in formatting are the same spec revision.

    The digest goes in the header as the traceability `artifact-export` asks for, and the
    MCP surface holds the parsed document rather than the file it came from — so a digest
    over the file's bytes would make the two surfaces disagree about one revision the day
    the tool serves this format.
    """
    plain = tmp_path / "a.yaml"
    plain.write_text(_LUG_SPEC, encoding="utf-8")
    reformatted = tmp_path / "b.yaml"
    reformatted.write_text(_LUG_SPEC.replace(": ", ":  ") + "\n\n", encoding="utf-8")

    digests = []
    for path in (plain, reformatted):
        code, out, _err = _run("export", "--artifact", "qif", str(path))
        assert code == EXIT_OK
        digests.append(re.search(r"spec digest (sha256:[0-9a-f]{64})", out).group(1))
    assert digests[0] == digests[1], digests


def test_a_card_that_does_not_pass_gets_no_qif_and_is_told_what_to_do(spec_file):
    """The export gate applies to QIF and does not apply to the bundle, and the difference
    is the point: the bundle is the evidence a part failed, and a characteristic list is a
    statement about a part somebody may measure.

    `ExportRefused` ends with "Pass override=True", which is a remedy for a caller holding
    the library and none at all for one holding a shell. The refusal has to name what is
    unmet *and* something this caller can do.
    """
    code, out, err = _run("export", "--artifact", "qif", str(spec_file))
    assert out == "", "a refused export printed a document anyway"
    # The card could not be evaluated, so that is the code — the same one the same spec gets
    # from the same command asking for the bundle.
    assert code == EXIT_NOT_EVALUATED
    bundle_code, _bundle_out, _bundle_err = _run(
        "export", "--artifact", "evidence-bundle", str(spec_file)
    )
    assert code == bundle_code
    assert "export is gated on the acceptance checks passing" in err
    assert "T1 analytical" in err, "the refusal does not name what is unmet"
    assert "--artifact evidence-bundle" in err, "the refusal names no remedy at this surface"
    assert "override=True" not in err, "the refusal offers the shell a keyword argument"


def test_the_qif_json_format_carries_the_document_and_its_digest(tmp_path):
    """`--format json` is for the script that wants the whole thing, and for QIF the whole
    thing is an XML document plus a digest naming the bytes it was handed."""
    path = tmp_path / "lug.yaml"
    path.write_text(_LUG_SPEC, encoding="utf-8")
    code, out, _err = _run("export", "--artifact", "qif", "--format", "json", str(path))
    assert code == EXIT_OK
    payload = json.loads(out)
    assert payload["status"] == "pass"
    entry = payload["documents"][0]
    assert entry["format"] == "qif" and entry["name"] == "padeye"
    assert entry["qif"].startswith("<?xml")
    assert entry["sha256"] == hashlib.sha256(entry["qif"].encode("utf-8")).hexdigest()


def test_dxf_builds_the_audited_plate_and_streams_a_validated_cut_profile(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    from io import StringIO

    path = tmp_path / "base-plate.yaml"
    path.write_text(
        _BASE_PLATE_SPEC + "constraints:\n  min_safety_factor: {value: 2.0, origin: user_stated}\n",
        encoding="utf-8",
    )
    code, first, error = _run("export", "--artifact", "dxf", str(path))
    assert code == EXIT_OK and error == ""
    assert first == _run("export", "--artifact", "dxf", str(path))[1]

    doc = ezdxf.read(StringIO(first))
    entities = list(doc.modelspace())
    assert [(entity.dxftype(), entity.dxf.layer) for entity in entities] == [
        ("LWPOLYLINE", "OUTLINE")
    ]
    assert doc.header.custom_vars.get("ANVILATE_EXPORT_STATUS") == "VALIDATED"


def test_dxf_json_carries_the_exact_document_and_digest(tmp_path):
    path = tmp_path / "base-plate.yaml"
    path.write_text(
        _BASE_PLATE_SPEC + "constraints:\n  min_safety_factor: {value: 2.0, origin: user_stated}\n",
        encoding="utf-8",
    )
    code, raw, error = _run("export", "--artifact", "dxf", "--format", "json", str(path))
    assert code == EXIT_OK and error == ""
    entry = json.loads(raw)["documents"][0]
    assert entry["format"] == "dxf" and entry["name"] == "bp1"
    assert entry["sha256"] == hashlib.sha256(entry["dxf"].encode("utf-8")).hexdigest()


def test_a_card_that_does_not_pass_gets_no_dxf(spec_file):
    code, out, error = _run("export", "--artifact", "dxf", str(spec_file))
    assert code == EXIT_NOT_EVALUATED and out == ""
    assert "export is gated" in error and "--artifact evidence-bundle" in error
    assert "override=True" not in error, "the refusal offers the shell a keyword argument"


def test_dxf_names_the_missing_optional_export_runtime(monkeypatch):
    from anvilate import screening
    from anvilate.export import dxf
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    monkeypatch.setattr(
        screening,
        "screen_spec",
        lambda _spec: Scorecard(
            entries=(ScorecardEntry(name="probe", status=CheckStatus.PASS, detail="synthetic"),)
        ),
    )

    def unavailable():
        raise ImportError("DXF export needs ezdxf; install the export extra")

    monkeypatch.setattr(dxf, "_require_ezdxf", unavailable)
    code, output, error = _run(
        "export", "--artifact", "dxf", str(_REPO / "examples" / "base_plate.spec.yaml")
    )
    assert code == EXIT_UNBUILT and output == ""
    assert "install the export extra" in error


def test_every_machine_readable_result_validates_against_the_published_contract(
    spec_file, spec_pair, envelope, tmp_path
):
    """One released schema covers every JSON-producing path, using real command results.

    Merely putting a version field in the payload would name a contract that could drift
    away from what the commands actually write. Validation is the other half: each variant
    is exercised here and unknown top-level or nested fields are rejected by the models that
    generated the checked-in artifact.
    """
    jsonschema = pytest.importorskip("jsonschema")
    from anvilate._cli_output import CLI_OUTPUT_SCHEMA_ID, CLI_OUTPUT_SCHEMA_VERSION

    qif_spec = tmp_path / "lug.yaml"
    qif_spec.write_text(_LUG_SPEC, encoding="utf-8")
    build_spec = tmp_path / "base-plate.yaml"
    build_spec.write_text(
        _BASE_PLATE_SPEC + "constraints:\n  min_safety_factor: {value: 2.0, origin: user_stated}\n",
        encoding="utf-8",
    )
    built_step = tmp_path / "base-plate.step"
    verified_step = tmp_path / "received.step"
    assert (
        _run("build", str(build_spec), "--output", str(verified_step), "--format", "json")[0]
        == EXIT_OK
    )
    mating_step = _write_four_hole_step(tmp_path / "mating.step")
    before, after = spec_pair
    invocations = (
        ("check", "check", "--format", "json", str(spec_file)),
        ("export", "export", "--format", "json", str(spec_file)),
        (
            "export",
            "export",
            "--artifact",
            "qif",
            "--format",
            "json",
            str(qif_spec),
        ),
        (
            "export",
            "export",
            "--artifact",
            "dxf",
            "--format",
            "json",
            str(build_spec),
        ),
        ("verify", *_verify_args(envelope), "--format", "json"),
        ("verify", "verify", str(verified_step), "--format", "json"),
        ("diff", "diff", "--format", "json", str(before), str(after)),
        (
            "build",
            "build",
            str(build_spec),
            "--output",
            str(built_step),
            "--format",
            "json",
        ),
        ("doctor", "doctor", "--format", "json"),
        ("interfaces", "interfaces", str(mating_step), "--format", "json"),
    )
    schema = json.loads(
        (_REPO / "docs/api/schemas/cli-output.schema.json").read_text(encoding="utf-8")
    )
    validator = jsonschema.Draft202012Validator(schema)

    build_payload = None
    for command, *arguments in invocations:
        _code, raw, error = _run(*arguments)
        assert raw, (arguments, error)
        payload = json.loads(raw)
        assert payload["schema"] == CLI_OUTPUT_SCHEMA_ID
        assert payload["schema_version"] == CLI_OUTPUT_SCHEMA_VERSION
        assert payload["command"] == command
        if command == "build":
            build_payload = payload
        assert not list(validator.iter_errors(payload)), arguments
        assert list(validator.iter_errors({**payload, "unexpected": True})), (
            "the published variant accepts an undocumented top-level field",
            arguments,
        )
    assert build_payload["artifact"]["authorization"] == "validated"
    assert "ANVILATE_EXPORT_STATUS=VALIDATED" in built_step.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("arguments", "expected_code", "expected_command"),
    (
        (("check", "--format", "json"), EXIT_BAD_REQUEST, "check"),
        (("check", "absent.yaml", "--format=json"), EXIT_BAD_REQUEST, "check"),
        (("build", "part.yaml", "--format", "json"), EXIT_BAD_REQUEST, "build"),
    ),
)
def test_a_json_refusal_is_data_and_preserves_the_human_diagnostic(
    arguments, expected_code, expected_command
):
    """Parser, input, and unbuilt refusals use one contract without hiding stderr.

    The diagnostic remains on stderr for a human and appears line-for-line in the JSON for
    a script. The exit code remains the established interface: asking for JSON must not turn
    a refusal into a completed verdict.
    """
    jsonschema = pytest.importorskip("jsonschema")
    code, raw, error = _run(*arguments)
    payload = json.loads(raw)

    assert code == payload["exit_code"] == expected_code
    assert payload["command"] == expected_command
    assert payload["outcome"] == "refused"
    assert payload["diagnostics"] == [line for line in error.splitlines() if line]
    # The remedy is about this invocation: it names the command, or the path it was given.
    assert expected_command in payload["remedy"] or any(
        argument in payload["remedy"]
        for argument in arguments
        if "/" in argument or "." in argument
    )

    schema = json.loads(
        (_REPO / "docs/api/schemas/cli-output.schema.json").read_text(encoding="utf-8")
    )
    assert not list(jsonschema.Draft202012Validator(schema).iter_errors(payload))


def test_a_gated_qif_export_is_a_machine_readable_refusal(spec_file):
    """QIF can refuse with a verdict code, not only the generic refusal codes.

    A not-evaluated card exits 2 and a failing card exits 1. Both mean the QIF artifact was
    withheld, so an empty stdout would violate the machine-readable contract even though
    neither code means the request itself was malformed.
    """
    code, raw, error = _run("export", "--artifact", "qif", "--format", "json", str(spec_file))
    payload = json.loads(raw)
    assert code == payload["exit_code"] == EXIT_NOT_EVALUATED
    assert payload["outcome"] == "refused"
    assert "export is gated" in "\n".join(payload["diagnostics"])
    assert payload["diagnostics"] == [line for line in error.splitlines() if line]


@pytest.mark.parametrize("fmt", ("text", "json"))
def test_an_unexpected_command_defect_has_its_own_exit_code(spec_file, monkeypatch, fmt):
    from anvilate import screening

    def broken_screen(_spec):
        raise RuntimeError("solver bridge broke")

    monkeypatch.setattr(screening, "screen_spec", broken_screen)
    code, raw, error = _run("check", str(spec_file), "--format", fmt)
    assert code == EXIT_INTERNAL_ERROR
    assert "internal error: RuntimeError: solver bridge broke" in error
    if fmt == "text":
        assert raw == ""
    else:
        jsonschema = pytest.importorskip("jsonschema")
        payload = json.loads(raw)
        assert payload["outcome"] == "error"
        assert payload["exit_code"] == EXIT_INTERNAL_ERROR
        assert payload["diagnostic"].strip() == error.strip()
        schema = json.loads(
            (_REPO / "docs/api/schemas/cli-output.schema.json").read_text(encoding="utf-8")
        )
        assert not list(jsonschema.Draft202012Validator(schema).iter_errors(payload))


def test_an_interrupt_is_control_flow_not_an_internal_error(spec_file, monkeypatch):
    from anvilate import screening

    def interrupted(_spec):
        raise KeyboardInterrupt

    monkeypatch.setattr(screening, "screen_spec", interrupted)
    # Never swallowed into an internal error (5). Interaction quality 1.4 makes it its own
    # outcome rather than a traceback: cancelled, 130, saying how far it got.
    from anvilate.cli import EXIT_CANCELLED, EXIT_INTERNAL_ERROR

    code, raw, _err = _run("check", str(spec_file), "--format", "json")
    assert code == EXIT_CANCELLED != EXIT_INTERNAL_ERROR
    assert json.loads(raw)["outcome"] == "cancelled"


def test_the_artifact_list_is_the_mcp_tools_own():
    """`export_artifact`'s published input schema names the three formats. The CLI offering
    a fourth, or silently dropping one, is a surface saying something different from the
    contract — and dropping one is how "refused whole" happened in the first place."""
    from anvilate.cli import _MCP_FORMAT_COMMAND
    from anvilate.mcp import tool_catalog

    tool = {tool.name: tool for tool in tool_catalog()}["export_artifact"]
    published = set(tool.input_schema["properties"]["format"]["enum"])
    offered = {name.replace("-", "_") for name in _ARTIFACTS}
    # The tool also writes what `build` and `view` write at the shell; `export` offers the rest.
    through_export = {n for n, c in _MCP_FORMAT_COMMAND.items() if c.startswith("export")}
    assert published == set(_MCP_FORMAT_COMMAND) and offered == through_export, (offered, published)
    assert set(_UNBUILT_ARTIFACTS) < offered, "an unbuilt artifact is not even offered"


def test_the_cli_writes_no_artifact_file_anywhere(spec_file, tmp_path, monkeypatch):
    """The bundle goes to stdout because every artifact-emitting entry point in the package
    takes a mandatory `ExportAuthorization`, and there is no bundle writer behind that gate.

    A file-writing path here would be the first one outside `anvilate.export` — exactly the
    bypass the gate exists to prevent — so this asserts the export command creates nothing.
    """
    monkeypatch.chdir(tmp_path)
    before = set(tmp_path.rglob("*"))
    _run("export", str(spec_file))
    _run("export", "--format", "json", str(spec_file))
    assert set(tmp_path.rglob("*")) == before, "the CLI wrote a file"


def test_export_reports_a_bad_spec_the_same_way_check_does(tmp_path):
    """One loader for both commands, so a missing file cannot be reported two ways."""
    missing = str(tmp_path / "nope.yaml")
    check_code, _out, check_err = _run("check", missing)
    export_code, _out, export_err = _run("export", missing)
    assert check_code == export_code == EXIT_BAD_REQUEST
    assert check_err.startswith("anvilate check: ") and export_err.startswith("anvilate export: ")
    assert check_err.split(": ", 1)[1] == export_err.split(": ", 1)[1]


def test_version_reports_what_is_installed_not_a_module_constant():
    """A script asking a tool its version is asking what it is running.

    `anvilate.__version__` answers what somebody last typed — the same defect as a
    hand-written bill of materials, one file over — so this reads the installed metadata,
    and the gate below is what keeps the two from ever disagreeing.
    """
    from importlib.metadata import version

    with pytest.raises(SystemExit) as exit_info:
        _run("--version")
    assert exit_info.value.code == EXIT_OK
    completed = subprocess.run(
        [sys.executable, "-m", "anvilate.cli", "--version"],
        capture_output=True,
        text=True,
        cwd=_REPO,
        env={"PYTHONPATH": str(_REPO / "src"), "PATH": "/usr/bin:/bin"},
        timeout=180,
        check=False,
    )
    assert completed.stdout.strip() == f"anvilate {version('anvilate')}"


def test_version_ignores_the_module_constant_when_the_two_disagree(monkeypatch):
    """The gate below keeps the two equal, which makes reading either one give the same
    answer today — so swapping the source killed no mutation. The distinction only shows
    where it matters: a version bumped in the source tree and not reinstalled. Then a script
    asking what it is running must be told what it is running.
    """
    from importlib.metadata import version

    import anvilate
    from anvilate.cli import _installed_version

    monkeypatch.setattr(anvilate, "__version__", "9.9.9-typed-by-hand")
    assert _installed_version() == version("anvilate")
    assert _installed_version() != "9.9.9-typed-by-hand"


def test_the_three_places_the_version_is_written_agree():
    """`pyproject.toml`, `anvilate.__version__`, and the installed distribution.

    Nothing joined them. A bump to `pyproject.toml` alone would leave the agent skill
    declaring one version, the CLI reporting a second, and the attestation's application
    entry a third — three literals restating the same fact, none of which can be wrong out
    loud.
    """
    import re
    from importlib.metadata import version

    import anvilate

    pyproject = (_REPO / "pyproject.toml").read_text(encoding="utf-8")
    declared = re.search(r'(?m)^version = "([^"]+)"', pyproject)
    assert declared is not None, "pyproject declares no version"
    assert declared.group(1) == anvilate.__version__, (
        f"pyproject says {declared.group(1)}, anvilate.__version__ says {anvilate.__version__}"
    )
    assert version("anvilate") == anvilate.__version__, (
        f"the installed distribution is {version('anvilate')}, the module says "
        f"{anvilate.__version__} — reinstall, or the two have genuinely drifted"
    )


# --- many specs, and the checks a CI log has to show --------------------------------------


@pytest.fixture
def spec_tree(tmp_path):
    """A directory holding two specs and one YAML file that is not one."""
    tree = tmp_path / "parts"
    (tree / "nested").mkdir(parents=True)
    (tree / "deck.yaml").write_text(_SPEC, encoding="utf-8")
    (tree / "nested" / "beam.yaml").write_text(
        _SPEC.replace("deck_plate", "beam_a"), encoding="utf-8"
    )
    (tree / "ci-config.yaml").write_text("not: a spec\n", encoding="utf-8")
    return tree


def test_check_screens_every_spec_under_a_directory(spec_tree):
    """`headless-automation` asks for revalidating *all specs in a repository* on push."""
    code, out, err = _run("check", str(spec_tree))
    # Name and path, because two parts in a repository can share a name.
    assert "deck_plate  (" in out and "beam_a  (" in out
    assert "2 specs: NOT_EVALUATED" in out
    assert code == EXIT_NOT_EVALUATED
    # Found by searching, carries no `anvilate_spec`: skipped, and *said* to be skipped.
    assert "ci-config.yaml: not a Design Spec, skipped" in err


def test_a_file_named_on_the_command_line_is_taken_at_its_word(spec_tree):
    """The difference from the directory case, and it matters: a document found by
    searching that is not a spec is some other YAML file, while one the caller named is an
    error, because they said it was a spec and it is not."""
    code, out, err = _run("check", str(spec_tree / "ci-config.yaml"))
    assert code == EXIT_BAD_REQUEST
    assert out == "" and "skipped" not in err
    assert err.strip(), "the refusal says nothing"


def test_an_empty_directory_is_a_bad_request_rather_than_a_pass(tmp_path):
    """The silent-green shape this most invites: nothing found, nothing failed, exit 0."""
    empty = tmp_path / "nothing"
    empty.mkdir()
    code, out, err = _run("check", str(empty))
    assert code == EXIT_BAD_REQUEST, "an empty search must not read as everything passing"
    assert out == "" and "no Design Spec found" in err


def test_the_run_reports_the_worst_verdict_it_found(spec_tree, monkeypatch):
    """One failing part fails the run, which is what a merge gate needs."""
    from anvilate import screening
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    real = screening.screen_spec

    def _fail_the_beam(spec):
        if spec.name == "beam_a":
            return Scorecard(
                entries=(
                    ScorecardEntry(
                        name="bending", status=CheckStatus.FAIL, detail="over the limit"
                    ),
                )
            )
        return real(spec)

    monkeypatch.setattr(screening, "screen_spec", _fail_the_beam)
    code, out, err = _run("check", str(spec_tree))
    assert code == EXIT_FAILED, "a failing part must outrank a not-evaluated one"
    assert "2 specs: FAIL" in out
    assert "fail: bending — over the limit" in err


def test_every_blocking_check_is_listed_on_stderr(spec_file):
    """`headless-automation`: "the process exits non-zero with the failing checks listed on
    stderr". A check that could not run is listed too and labelled as such — it blocks
    exactly as hard, and calling it a failure would be a different claim.
    """
    _code, out, err = _run("check", str(spec_file))
    assert "not_evaluated: T1 analytical" in err
    assert "fail:" not in err
    assert str(spec_file) in err, "a CI log needs to know which spec"
    # The card still goes to stdout; stderr is the summary a log shows, not a replacement.
    assert "deck_plate: NOT_EVALUATED" in out


def test_a_passing_card_writes_nothing_to_stderr(spec_file, monkeypatch):
    """The other half. A stderr line for every check would make the requirement useless."""
    from anvilate import screening
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    monkeypatch.setattr(
        screening,
        "screen_spec",
        lambda spec: Scorecard(
            entries=(ScorecardEntry(name="bending", status=CheckStatus.PASS, detail="clear"),)
        ),
    )
    code, out, err = _run("check", str(spec_file))
    assert (code, err) == (EXIT_OK, "")
    assert "PASS" in out


def test_a_run_over_many_specs_says_which_file_each_came_from(spec_tree, tmp_path):
    """Two parts in a repository can share a name — a `bracket.yaml` under two assemblies.

    The first version printed the spec's name alone, so a repo-wide run over two files with
    the same name produced two identical blocks and no way to tell which was which. The
    single-spec case is left alone: the caller named the file.
    """
    same = tmp_path / "same"
    (same / "a").mkdir(parents=True)
    (same / "b").mkdir(parents=True)
    for side in ("a", "b"):
        (same / side / "part.yaml").write_text(_SPEC, encoding="utf-8")

    _code, out, _err = _run("check", str(same))
    assert out.count("deck_plate") == 2
    assert str(same / "a" / "part.yaml") in out
    assert str(same / "b" / "part.yaml") in out

    # One spec keeps the bare name: the caller named the file, so repeating it is noise.
    _code, single, _err = _run("check", str(spec_tree / "deck.yaml"))
    assert single.startswith("deck_plate: ")


def test_every_exit_code_a_verdict_can_produce_has_a_severity():
    """The roll-up over many specs orders codes by `_EXIT_SEVERITY.index`, which raises on a
    code that is not in the list. A fifth status with a new code would reach it."""
    from anvilate.cli import _EXIT_SEVERITY

    assert set(EXIT_CODES.values()) <= set(_EXIT_SEVERITY)
    assert _EXIT_SEVERITY.index(EXIT_FAILED) > _EXIT_SEVERITY.index(EXIT_NOT_EVALUATED)
    assert _EXIT_SEVERITY.index(EXIT_NOT_EVALUATED) > _EXIT_SEVERITY.index(EXIT_OK)


# --- verify, the command the attestation capability names ---------------------------------


@pytest.fixture
def envelope(tmp_path):
    """A signed attestation on disk, with its subjects and its key beside it."""
    import json
    import runpy

    from anvilate.attestation import Attestation, LocalHmacSigner

    namespace = runpy.run_path(str(_REPO / "examples" / "attested_evidence_bundle.py"))
    key = b"a-local-key-for-the-tests"
    signed = Attestation.signed_by(namespace["_bundle"](), LocalHmacSigner(key))
    path = tmp_path / "attestation.json"
    path.write_text(json.dumps(signed.to_envelope()), encoding="utf-8")
    (tmp_path / "key.bin").write_bytes(key)
    (tmp_path / "scorecard.json").write_bytes(namespace["SCORECARD_JSON"])
    (tmp_path / "lug.dxf").write_bytes(namespace["DRAWING_DXF"])
    return path


def _verify_args(envelope, *, key=True, artifacts=("scorecard.json", "lug.dxf")):
    directory = envelope.parent
    argv = ["verify", str(envelope)]
    if key:
        argv += ["--hmac-key-file", str(directory / "key.bin")]
    for name in artifacts:
        argv += ["--artifact", f"{name}={directory / name}"]
    return argv


def test_verify_passes_only_when_the_signature_and_every_subject_were_checked(envelope):
    code, out, err = _run(*_verify_args(envelope))
    assert code == EXIT_OK
    assert out.startswith("PASS")
    assert "symmetric_verified" in out
    assert "unchecked   none" in out
    assert err == ""


def test_a_signature_nobody_checked_is_not_a_pass(envelope):
    """The rule the whole library follows about a check that could not run, at the shell.

    Without a key there is nothing to verify the signature against, and reporting that as
    success would be the single worst thing this command could do.
    """
    code, out, _err = _run(*_verify_args(envelope, key=False))
    assert code == EXIT_NOT_EVALUATED
    assert out.startswith("NOT_EVALUATED")
    assert "not_checked" in out


def test_a_subject_with_no_file_is_reported_unchecked_rather_than_assumed(envelope):
    code, out, _err = _run(*_verify_args(envelope, artifacts=("scorecard.json",)))
    assert code == EXIT_NOT_EVALUATED
    assert "unchecked   lug.dxf" in out
    assert "checked     scorecard.json" in out


def test_a_tampered_subject_fails_and_names_what_did_not_match(envelope):
    (envelope.parent / "lug.dxf").write_bytes(b"not the drawing that was attested")
    code, out, err = _run(*_verify_args(envelope))
    assert code == EXIT_FAILED
    assert out.startswith("FAIL")
    assert "lug.dxf" in err and "digest mismatch" in err


def test_a_symmetric_signature_is_not_reported_as_attestation(envelope):
    """`attested` is True only for an authorship-establishing signature.

    A shared secret proves the envelope was not altered by anyone without the key and
    proves nothing about who made it. A fully checked symmetric envelope therefore reads
    PASS with `attested=False`, and printing that pair without the reason invites exactly
    the wrong conclusion — so the reason is printed.
    """
    _code, out, _err = _run(*_verify_args(envelope))
    assert "attested=False" in out
    assert "not who made it" in out
    assert "anyone holding the key could have" in out


def test_verify_refuses_what_is_not_an_envelope(tmp_path):
    for content, expected in (
        ("not json at all", "not JSON"),
        ('{"payload": "!!!"}', "not a DSSE envelope"),
        # Nested past the reader's limit: RecursionError, not a JSON error, and it left this
        # command as an internal error until the parse was routed through one reader. Closed,
        # so it is well-formed: unclosed, 3.14's reader calls it "Expecting value" instead.
        ("[" * 100_000 + "]" * 100_000, "nests deeper"),
    ):
        path = tmp_path / "bad.json"
        path.write_text(content, encoding="utf-8")
        code, out, err = _run("verify", str(path))
        assert (code, out) == (EXIT_BAD_REQUEST, "")
        assert expected in err

    # Each missing member by name on one line, not pydantic's text: that named the Python
    # class, split over six lines and ended each problem with a documentation URL.
    path.write_text('{"a": 1}', encoding="utf-8")
    _code, _out, err = _run("verify", str(path))
    assert "not a DSSE envelope: payloadType: Field required; payload: Field required" in err
    assert "Attestation" not in err and "errors.pydantic.dev" not in err

    code, _out, err = _run("verify", str(tmp_path / "absent.json"))
    assert code == EXIT_BAD_REQUEST and "No such file" in err


def test_a_malformed_artifact_pair_is_a_bad_request(envelope):
    code, _out, err = _run("verify", str(envelope), "--artifact", "no-equals-sign")
    assert code == EXIT_BAD_REQUEST
    assert "NAME=PATH" in err


def test_verify_json_is_the_report(envelope):
    import json as json_module

    code, out, _err = _run(*_verify_args(envelope), "--format", "json")
    report = json_module.loads(out)
    assert report["signature_state"] == "symmetric_verified"
    assert sorted(report["checked_subjects"]) == ["lug.dxf", "scorecard.json"]
    assert code == EXIT_OK


def test_the_verify_json_carries_what_the_text_headline_says(envelope):
    """Three of the report's conclusions are computed rather than stored, so `model_dump`
    left all three out and the payload carried only the fields behind them.

    **`attested` is the consequential one.** A consumer reading
    `signature_state: symmetric_verified` and nothing else concludes the envelope is
    attested — which is precisely what the text headline exists to correct, because a
    shared secret proves the envelope was not altered and says nothing about who made it.
    The text printed `attested=False` and the paragraph explaining it; the JSON gave a
    machine only the half that invites the wrong conclusion.

    `status` was absent too, and so was the toolchain the requirement asks this command to
    report — which was true of one of its two renderings.
    """
    code, text, _err = _run(*_verify_args(envelope))
    _code, raw, _err = _run(*_verify_args(envelope), "--format", "json")
    payload = json.loads(raw)

    assert text.splitlines()[0] == f"{payload['status'].upper()}  attested={payload['attested']}"
    assert payload["attested"] is False, "a symmetric signature is not attestation"
    assert payload["status"] == "pass" and code == EXIT_OK

    producer = payload["producer"]
    assert f"produced by {producer['name']} {producer['version']}" in text
    listed = ", ".join(f"{c['name']} {c['version']}" for c in payload["toolchain"])
    assert f"toolchain   {listed}" in text
    assert any(component["name"] == "pint" for component in payload["toolchain"])


def test_a_signature_nobody_checked_is_not_a_pass_in_the_json_either(envelope):
    """The rule the whole library follows, on the surface a machine reads. Without a key
    the signature was not checked, and the payload must say `not_evaluated` rather than
    leave a consumer to infer it from `signature_state` alone."""
    code, raw, _err = _run(*_verify_args(envelope, key=False), "--format", "json")
    payload = json.loads(raw)
    assert payload["status"] == "not_evaluated"
    assert payload["attested"] is False
    assert code == EXIT_NOT_EVALUATED


def test_verify_reports_the_toolchain_the_envelope_attests(envelope):
    """`evidence-attestation`'s own scenario: an engineer running the verification command
    "confirms the signature, that artifact digests match, **and reports the toolchain
    versions attested**". The first version showed the first two.

    Read out of the verified statement, not out of the environment: what a verifier wants
    to know is what produced the artifact, not what is installed on the machine reading it.
    """
    import json as json_module

    from anvilate.attestation import Attestation

    statement = Attestation.model_validate(
        json_module.loads(envelope.read_text(encoding="utf-8"))
    ).statement()
    components = statement["predicate"]["bom"]["components"]
    assert components, "the fixture attests no toolchain, so this checked nothing"

    _code, out, _err = _run(*_verify_args(envelope))
    for component in components:
        assert f"{component['name']} {component['version']}" in out
    assert "produced by anvilate" in out


def test_a_toolchain_read_from_the_machine_would_be_the_wrong_answer(envelope, monkeypatch):
    """The distinction that makes the line worth printing.

    A verifier on a different machine, with different versions installed, must still be
    told what produced the artifact. So the versions shown come from the envelope, and a
    changed local environment does not move them.
    """
    import json as json_module
    from importlib import metadata

    monkeypatch.setattr(metadata, "version", lambda name: "99.99.99-local")
    _code, out, _err = _run(*_verify_args(envelope))
    assert "99.99.99-local" not in out
    statement = json_module.loads(envelope.read_text(encoding="utf-8"))
    assert statement, "the envelope is empty"


def test_an_envelope_attesting_no_toolchain_says_so(tmp_path):
    """A bundle attesting no toolchain and one whose toolchain nobody printed must not read
    the same — the vanishing-heading rule, one surface over."""
    import json as json_module
    import runpy

    from anvilate.attestation import Attestation, EnvironmentBOM

    namespace = runpy.run_path(str(_REPO / "examples" / "attested_evidence_bundle.py"))
    bundle = namespace["_bundle"]()
    bare = bundle.model_copy(
        update={
            "predicate": bundle.predicate.model_copy(
                update={
                    "bom": EnvironmentBOM(
                        application=bundle.predicate.bom.application, components=()
                    )
                }
            )
        }
    )
    path = tmp_path / "bare.json"
    path.write_text(json_module.dumps(Attestation.unsigned(bare).to_envelope()), encoding="utf-8")
    _code, out, _err = _run("verify", str(path))
    assert "toolchain   none attested" in out


# --- diff, for the half a spec change alone can answer -------------------------------------


@pytest.fixture
def spec_pair(tmp_path):
    before = tmp_path / "before.yaml"
    after = tmp_path / "after.yaml"
    before.write_text(_SPEC, encoding="utf-8")
    after.write_text(
        _SPEC.replace("A mezzanine deck plate.", "A mezzanine deck plate, revised."),
        encoding="utf-8",
    )
    return before, after


def test_diff_reports_the_spec_change_and_the_verdicts(spec_pair):
    before, after = spec_pair
    code, out, err = _run("diff", str(before), str(after))
    assert "-description: A mezzanine deck plate." in out
    assert "+description: A mezzanine deck plate, revised." in out
    assert "no verdict changed" in out
    assert code == EXIT_OK and err == ""


def test_all_three_sections_render_even_when_empty(spec_pair):
    """The vanishing-heading rule. A diff with no spec change and one nobody diffed must
    not read the same, and the geometry half is *named* rather than omitted — a reader who
    sees no mass delta should be told there is none to be had."""
    before, _after = spec_pair
    _code, out, _err = _run("diff", str(before), str(before))
    for heading in ("SPEC", "CHECKS", "GEOMETRY"):
        assert heading in out
    assert "no change" in out
    assert "no verdict changed" in out
    assert "need two built parts" in out


def test_a_check_that_regressed_fails_the_run_and_is_named(spec_pair, monkeypatch):
    """`headless-automation`'s scenario: a commit changes a shared pattern and a downstream
    part's validation now fails, and CI fails on that part."""
    from anvilate import screening
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    def _screen(spec):
        status = CheckStatus.FAIL if "revised" in spec.description else CheckStatus.PASS
        return Scorecard(
            entries=(ScorecardEntry(name="bending", status=status, detail="the moment"),)
        )

    monkeypatch.setattr(screening, "screen_spec", _screen)
    before, after = spec_pair
    code, out, err = _run("diff", str(before), str(after))
    assert code == EXIT_FAILED
    assert "! bending: pass → fail" in out
    assert "bending: pass → fail" in err


def test_a_check_that_was_already_failing_is_not_a_regression(spec_pair, monkeypatch):
    """A part that was failing and still fails has not got worse, and a diff that failed the
    build for it would fail every build until somebody fixed an unrelated part."""
    from anvilate import screening
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    monkeypatch.setattr(
        screening,
        "screen_spec",
        lambda spec: Scorecard(
            entries=(ScorecardEntry(name="bending", status=CheckStatus.FAIL, detail="still"),)
        ),
    )
    before, after = spec_pair
    code, out, err = _run("diff", str(before), str(after))
    assert code == EXIT_OK, "an unchanged failure is not a regression"
    assert err == ""
    assert "no verdict changed" in out


def test_an_improvement_is_reported_and_does_not_fail_the_run(spec_pair, monkeypatch):
    from anvilate import screening
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    def _screen(spec):
        status = CheckStatus.PASS if "revised" in spec.description else CheckStatus.FAIL
        return Scorecard(entries=(ScorecardEntry(name="bending", status=status, detail="d"),))

    monkeypatch.setattr(screening, "screen_spec", _screen)
    before, after = spec_pair
    code, out, err = _run("diff", str(before), str(after))
    assert code == EXIT_OK and err == ""
    assert "! bending: fail → pass" in out


def test_a_check_present_in_only_one_card_is_added_or_removed_not_regressed(spec_pair, monkeypatch):
    """A different set of checks is not a worse set. Reported as added and removed rather
    than silently counted as either."""
    from anvilate import screening
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    def _screen(spec):
        name = "shear" if "revised" in spec.description else "bending"
        return Scorecard(entries=(ScorecardEntry(name=name, status=CheckStatus.FAIL, detail="d"),))

    monkeypatch.setattr(screening, "screen_spec", _screen)
    before, after = spec_pair
    code, out, _err = _run("diff", str(before), str(after))
    assert "+ shear: added (fail)" in out
    assert "- bending: removed (was fail)" in out
    assert code == EXIT_OK, "a different set of checks is not a regression"


def test_a_regression_to_not_evaluated_still_fails_the_run(spec_pair, monkeypatch):
    """No-silent-green in the diff: a check that used to run and now cannot has got worse."""
    from anvilate import screening
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    def _screen(spec):
        status = CheckStatus.NOT_EVALUATED if "revised" in spec.description else CheckStatus.PASS
        return Scorecard(entries=(ScorecardEntry(name="bending", status=status, detail="d"),))

    monkeypatch.setattr(screening, "screen_spec", _screen)
    before, after = spec_pair
    code, _out, err = _run("diff", str(before), str(after))
    assert code == EXIT_NOT_EVALUATED
    assert "pass → not_evaluated" in err


def test_every_required_command_has_a_backed_path():
    """The four-command minimum is executable, while unsupported geometry stays explicit."""
    from anvilate.cli import _DIFF_NEEDS_GEOMETRY

    assert set(_UNBUILT) == set()
    assert "geometry-generation" in _DIFF_NEEDS_GEOMETRY


# --- diff --format json, and the one document both renderings come off ---------------------


def _pair_screening(monkeypatch, was: CheckStatus, now: CheckStatus):
    """Screen `before.yaml` to `was` and `after.yaml` to `now`, one check called `bending`."""
    from anvilate import screening
    from anvilate.scorecard import Scorecard, ScorecardEntry

    def _screen(spec):
        status = now if "revised" in spec.description else was
        return Scorecard(entries=(ScorecardEntry(name="bending", status=status, detail="d"),))

    monkeypatch.setattr(screening, "screen_spec", _screen)


_EVERY_STATUS = (
    CheckStatus.PASS,
    CheckStatus.OVER_MARGIN,
    CheckStatus.NOT_EVALUATED,
    CheckStatus.FAIL,
)


def test_the_json_diff_is_the_only_thing_on_stdout(spec_pair):
    """A caller piping this into a parser gets a document, not a document with a headline
    printed above it — the failure mode `--format json` exists to avoid."""
    before, after = spec_pair
    code, out, err = _run("diff", "--format", "json", str(before), str(after))
    payload = json.loads(out)
    assert code == EXIT_OK and err == ""
    assert payload["before"]["path"] == str(before)
    assert payload["after"]["path"] == str(after)


def test_the_json_diff_carries_every_section_on_every_run(spec_pair):
    """The shape does not change with the content. A payload whose keys come and go is one
    every caller has to branch on, and the branch is wrong the first time a comparison turns
    out to be empty — the rule the text rendering already follows by printing `GEOMETRY` with
    nothing under it."""
    before, after = spec_pair
    sections = {
        "schema",
        "schema_version",
        "command",
        "before",
        "after",
        "spec",
        "verdict",
        "checks",
        "geometry",
        "regression",
    }
    for arguments in ((before, before), (before, after)):
        _code, out, _err = _run("diff", "--format", "json", *[str(p) for p in arguments])
        payload = json.loads(out)
        assert set(payload) == sections, arguments
        assert set(payload["checks"]) == {"moved", "unchanged"}
        assert payload["geometry"] == {
            "compared": False,
            "reason": payload["geometry"]["reason"],
        }


@pytest.mark.parametrize("was", _EVERY_STATUS)
@pytest.mark.parametrize("now", _EVERY_STATUS)
def test_the_text_diff_is_that_same_document_rendered(spec_pair, monkeypatch, was, now):
    """The gate this whole change is built around, over all sixteen verdict pairs.

    The text rendering used to *be* the comparison, so a second renderer for JSON would have
    been a second answer to "what moved". Feeding the published payload back through
    `_render_diff` and getting the text run's own stdout is what proves there is one
    document: a JSON payload computed separately could agree on these sixteen and drift on
    the seventeenth, and this cannot.
    """
    from anvilate.cli import _render_diff

    _pair_screening(monkeypatch, was, now)
    before, after = spec_pair
    _code, text, _err = _run("diff", str(before), str(after))
    _code, out, _err = _run("diff", "--format", "json", str(before), str(after))
    assert _render_diff(json.loads(out)) + "\n" == text


@pytest.mark.parametrize("was", _EVERY_STATUS)
@pytest.mark.parametrize("now", _EVERY_STATUS)
def test_the_exit_code_is_the_regression_the_payload_publishes(spec_pair, monkeypatch, was, now):
    """`regression.status` is this payload's `governing`: the one conclusion a consumer
    cannot rebuild without reimplementing which moves count as worse — including that `fail`
    and `not_evaluated` are incomparable, which no ordering of the four expresses. The exit
    code is computed from it, so the two cannot disagree."""
    _pair_screening(monkeypatch, was, now)
    before, after = spec_pair
    code, out, _err = _run("diff", "--format", "json", str(before), str(after))
    regression = json.loads(out)["regression"]
    assert regression["regressed"] is (regression["status"] is not None)
    expected = (
        EXIT_OK if regression["status"] is None else EXIT_CODES[CheckStatus(regression["status"])]
    )
    assert code == expected


def test_both_directions_between_fail_and_not_evaluated_are_reported_as_worse(
    spec_pair, monkeypatch
):
    """Neither is an improvement: one loses the check, the other reveals a failure."""
    for was, now in (
        (CheckStatus.FAIL, CheckStatus.NOT_EVALUATED),
        (CheckStatus.NOT_EVALUATED, CheckStatus.FAIL),
    ):
        _pair_screening(monkeypatch, was, now)
        before, after = spec_pair
        _code, out, _err = _run("diff", "--format", "json", str(before), str(after))
        payload = json.loads(out)
        assert [entry["worse"] for entry in payload["checks"]["moved"]] == [True], (was, now)
        assert payload["regression"]["regressed"] is True


def test_a_deleted_check_is_not_worse_and_the_card_verdict_is_what_catches_it(
    spec_pair, monkeypatch
):
    """Deleting the failing check is how a failing gate gets silenced. `worse` stays False
    on a removal — a different set of checks is not a worse set — and what reports it instead
    is the card's own roll-up, which cannot be deleted by deleting the checks."""
    from anvilate import screening
    from anvilate.scorecard import Scorecard, ScorecardEntry

    def _screen(spec):
        if "revised" in spec.description:
            return Scorecard(
                entries=(
                    ScorecardEntry(
                        name="T1 analytical", status=CheckStatus.NOT_EVALUATED, detail="d"
                    ),
                )
            )
        return Scorecard(
            entries=(ScorecardEntry(name="bending", status=CheckStatus.FAIL, detail="d"),)
        )

    monkeypatch.setattr(screening, "screen_spec", _screen)
    before, after = spec_pair
    code, out, _err = _run("diff", "--format", "json", str(before), str(after))
    payload = json.loads(out)
    removed = [e for e in payload["checks"]["moved"] if e["change"] == "removed"]
    assert [e["name"] for e in removed] == ["bending"]
    assert removed[0]["worse"] is False
    assert payload["verdict"] == {"before": "fail", "after": "not_evaluated", "worse": True}
    assert code == EXIT_NOT_EVALUATED


def test_build_writes_a_valid_step_and_reports_the_artifact(tmp_path):
    pytest.importorskip("build123d")
    spec = tmp_path / "base-plate.yaml"
    output = tmp_path / "base-plate.step"
    spec.write_text(_BASE_PLATE_SPEC, encoding="utf-8")

    code, text, err = _run("build", str(spec), "--output", str(output), "--unvalidated")

    assert code == EXIT_OK and err == ""
    assert "bp1: BUILT" in text and "base_plate/1" in text
    assert "authorization  UNVALIDATED" in text
    step = output.read_text(encoding="utf-8")
    assert step.startswith("ISO-10303-21;")
    assert "AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF" in step
    assert "ANVILATE_EXPORT_STATUS=UNVALIDATED" in step


def test_build_ap214_fallback_is_explicit_and_keeps_validation_properties(tmp_path):
    pytest.importorskip("build123d")
    from anvilate.geometry import verify_step_integrity

    spec = tmp_path / "base-plate.yaml"
    output = tmp_path / "base-plate.step"
    spec.write_text(_BASE_PLATE_SPEC, encoding="utf-8")

    code, text, err = _run("build", str(spec), "--output", str(output), "--unvalidated", "--ap214")

    step = output.read_text(encoding="utf-8")
    assert code == EXIT_OK and err == "" and "schema        AP214" in text
    assert "AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }" in step
    assert "AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF" not in step
    assert step.count("'geometric validation property'") == 3
    assert verify_step_integrity(output).volume_mm3 == pytest.approx(1_800_000)


def test_verify_step_reports_properties_and_detects_tampering(tmp_path):
    pytest.importorskip("build123d")
    spec = tmp_path / "base-plate.yaml"
    output = tmp_path / "base-plate.step"
    spec.write_text(_BASE_PLATE_SPEC, encoding="utf-8")
    assert _run("build", str(spec), "--output", str(output), "--unvalidated")[0] == EXIT_OK

    code, raw, err = _run("verify", str(output), "--format", "json")
    payload = json.loads(raw)
    assert code == EXIT_OK and err == "" and payload["status"] == "pass"
    assert payload["artifact"] == "step" and payload["properties"] == {
        "centroid_mm": [0, 0, 12.5],
        "surface_area_mm2": 171_000,
        "volume_mm3": 1_800_000,
    }

    step = output.read_text(encoding="utf-8")
    output.write_text(step.replace("1.8E+06", "1.7E+06", 1), encoding="utf-8")
    code, raw, err = _run("verify", str(output), "--format", "json")
    payload = json.loads(raw)
    assert code == EXIT_FAILED and payload["status"] == "fail"
    assert "volume differs by 5.882%" in payload["problems"][0]
    assert payload["problems"][0] in err


def test_interfaces_lists_measured_planes_and_through_hole_patterns(tmp_path):
    step = _write_four_hole_step(tmp_path / "mating.step")

    code, text, err = _run("interfaces", str(step))

    assert code == EXIT_OK and err == ""
    assert "6 planar interface candidates" in text
    assert text.count("4 × ⌀10 mm on ⌀72.111 mm pitch circle") == 2
    assert "confirm one before creating an interface contract" in text


def test_interfaces_json_is_stable_machine_readable_candidate_data(tmp_path):
    step = _write_four_hole_step(tmp_path / "mating.step")

    code, raw, err = _run("interfaces", str(step), "--format", "json")
    payload = json.loads(raw)
    patterned = [face for face in payload["candidates"]["planar_faces"] if face["hole_patterns"]]

    assert code == EXIT_OK and err == ""
    assert payload["command"] == "interfaces"
    assert payload["path"] == str(step)
    assert "accepted" not in payload
    assert "solids" not in payload["candidates"]
    assert "cylindrical_mates" not in payload["candidates"]
    assert "planar_gaps" not in payload["candidates"]
    assert "solid_interferences" not in payload["candidates"]
    assert "interference_scorecard" not in payload["candidates"]
    assert "assembly_scorecard" not in payload
    assert all("solid_id" not in face for face in payload["candidates"]["planar_faces"])
    assert len(patterned) == 2
    assert patterned[0]["hole_patterns"][0]["hole_count"] == 4
    assert patterned[0]["hole_patterns"][0]["pitch_diameter_mm"] == pytest.approx(72.111025509)


def test_interfaces_identifies_and_confirms_the_exact_solid_in_an_assembly(tmp_path):
    step = _write_four_hole_assembly_step(tmp_path / "assembly.step", touching=True)
    code, discovered, err = _run("interfaces", str(step), "--format", "json")
    candidates = json.loads(discovered)["candidates"]
    patterned_face = next(face for face in candidates["planar_faces"] if face["hole_patterns"])
    pattern_id = patterned_face["hole_patterns"][0]["id"]

    assert code == EXIT_OK and err == ""
    assert len(candidates["solids"]) == 2
    assert len(candidates["planar_contacts"]) == 1
    assert candidates["planar_contacts"][0]["overlap_area_mm2"] == pytest.approx(400)
    contact_id = candidates["planar_contacts"][0]["id"]
    assert len({face["solid_id"] for face in candidates["planar_faces"]}) == 2

    code, selected_raw, err = _run(
        "interfaces", str(step), "--solid", patterned_face["solid_id"], "--format", "json"
    )
    selected_faces = json.loads(selected_raw)["candidates"]["planar_faces"]
    selected_solids = json.loads(selected_raw)["candidates"]["solids"]
    assert code == EXIT_OK and err == ""
    assert len(selected_faces) == 6
    assert len(json.loads(selected_raw)["candidates"]["planar_contacts"]) == 1
    assert [solid["id"] for solid in selected_solids] == [patterned_face["solid_id"]]
    assert {face["solid_id"] for face in selected_faces} == {patterned_face["solid_id"]}

    code, accepted_raw, err = _run(
        "interfaces",
        str(step),
        "--solid",
        patterned_face["solid_id"],
        "--accept",
        pattern_id,
        "--name",
        "assembly_mount",
        "--mating-plane",
        "assembly_mount_face",
        "--confirmed-by",
        "R. Engineer",
        "--format",
        "json",
    )
    accepted = json.loads(accepted_raw)["accepted"]

    assert code == EXIT_OK and err == ""
    assert accepted["solid_id"] == patterned_face["solid_id"]

    code, text, err = _run("interfaces", str(step), "--solid", patterned_face["solid_id"])
    assert code == EXIT_OK and err == ""
    assert "  solid solid-" in text
    assert "  volume 76858.4 mm³" in text
    assert "contact-" in text and "overlap 400 mm²" in text

    code, contact_raw, err = _run(
        "interfaces",
        str(step),
        "--accept-contact",
        contact_id,
        "--name",
        "housing_to_plate",
        "--confirmed-by",
        "R. Engineer",
        "--format",
        "json",
    )
    accepted_contact = json.loads(contact_raw)["accepted_contact"]
    assert code == EXIT_OK and err == ""
    assert accepted_contact["contact_candidate_id"] == contact_id
    assert accepted_contact["name"] == "housing_to_plate"
    assert accepted_contact["overlap_area_mm2"] == pytest.approx(400)
    assert accepted_contact["confirmed_by"] == "R. Engineer"
    assert "accepted" not in json.loads(contact_raw)
    assert "6 planar interface candidates" in text


def test_interfaces_refuses_unknown_and_cross_solid_selection(tmp_path):
    step = _write_four_hole_assembly_step(tmp_path / "assembly.step")
    _code, discovered, _err = _run("interfaces", str(step), "--format", "json")
    faces = json.loads(discovered)["candidates"]["planar_faces"]
    patterned_face = next(face for face in faces if face["hole_patterns"])
    other_solid = next(
        face["solid_id"] for face in faces if face["solid_id"] != patterned_face["solid_id"]
    )
    pattern_id = patterned_face["hole_patterns"][0]["id"]

    code, out, err = _run("interfaces", str(step), "--solid", "solid-absent")
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "solid candidate 'solid-absent' was not found; available:" in err
    assert patterned_face["solid_id"] in err and other_solid in err

    code, out, err = _run(
        "interfaces",
        str(step),
        "--solid",
        other_solid,
        "--accept",
        pattern_id,
        "--name",
        "assembly_mount",
        "--mating-plane",
        "assembly_mount_face",
        "--confirmed-by",
        "R. Engineer",
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert f"pattern candidate {pattern_id!r} was not found" in err


def test_interfaces_checks_a_confirmed_planar_contact_against_a_cited_minimum_area(tmp_path):
    step = _write_four_hole_assembly_step(tmp_path / "contact-area.step", touching=True)
    _code, discovered, _err = _run("interfaces", str(step), "--format", "json")
    contact_id = json.loads(discovered)["candidates"]["planar_contacts"][0]["id"]

    base_args = (
        "interfaces",
        str(step),
        "--accept-contact",
        contact_id,
        "--name",
        "housing_to_plate",
        "--confirmed-by",
        "R. Engineer",
    )
    code, raw, err = _run(
        *base_args,
        "--min-contact-area",
        "300 mm^2",
        "--requirement",
        "Drawing A-101, note 8",
        "--format",
        "json",
    )
    payload = json.loads(raw)
    check = payload["contact_check"]
    assert code == EXIT_OK and err == ""
    assert check["status"] == "pass"
    assert check["minimum_overlap_area_mm2"] == pytest.approx(300)
    assert check["margin_above_minimum_mm2"] == pytest.approx(100)
    assert check["reference"] == "Drawing A-101, note 8"
    assert payload["assembly_scorecard"]["status"] == "pass"
    assert payload["assembly_scorecard"]["entries"][-1]["name"] == (
        "planar contact area housing_to_plate"
    )
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(
        (_REPO / "docs/api/schemas/cli-output.schema.json").read_text(encoding="utf-8")
    )
    assert not list(jsonschema.Draft202012Validator(schema).iter_errors(payload))

    code, text, err = _run(
        *base_args,
        "--min-contact-area",
        "300 mm^2",
        "--requirement",
        "Drawing A-101, note 8",
    )
    assert code == EXIT_OK and err == ""
    assert "contact-area requirement: PASS  measured 400 mm²  minimum 300 mm²" in text

    code, failed_raw, err = _run(
        *base_args,
        "--min-contact-area",
        "500 mm^2",
        "--requirement",
        "Drawing A-101, note 8",
        "--format",
        "json",
    )
    failed = json.loads(failed_raw)
    assert code == EXIT_FAILED and err == ""
    assert failed["contact_check"]["status"] == "fail"
    assert failed["assembly_scorecard"]["status"] == "fail"
    assert failed["assembly_scorecard"]["entries"][-1]["status"] == "fail"

    code, out, err = _run(*base_args, "--min-contact-area", "300 mm^2")
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "a contact-area check requires" in err and "missing --requirement" in err

    code, out, err = _run(
        *base_args,
        "--min-contact-area",
        "3 mm",
        "--requirement",
        "Drawing A-101, note 8",
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "minimum contact area must be an area" in err


def test_an_unquoted_schema_version_is_a_bad_request_not_an_internal_error(tmp_path):
    """``anvilate_spec: 1.18`` is the ordinary way to forget the quotes, and it exited 5."""
    text = (_REPO / "examples" / "timber_joist.spec.yaml").read_text(encoding="utf-8")
    path = tmp_path / "joist.spec.yaml"
    path.write_text(re.sub(r'^anvilate_spec: ".*"$', "anvilate_spec: 1.18", text, flags=re.M))

    code, out, err = _run("check", str(path))

    assert code == EXIT_BAD_REQUEST and out == ""
    assert "anvilate_spec must be a quoted version string" in err
    assert "internal error" not in err


def test_a_sweep_reports_every_refused_spec_not_the_first(tmp_path):
    """A repository sweep stopped at the first broken spec it met, alphabetically, so a
    branch with three broken parts took three runs to learn about them; `diff` did the same
    with its two. Each is now named in one run, and a refused run still prints no result."""
    good = (_REPO / "examples" / "padeye.spec.yaml").read_text(encoding="utf-8")
    joist = (_REPO / "examples" / "timber_joist.spec.yaml").read_text(encoding="utf-8")
    (tmp_path / "a_unparsable.spec.yaml").write_text(
        'anvilate_spec: "1.18.0"\nname: [unclosed\n', encoding="utf-8"
    )
    (tmp_path / "b_unquoted.spec.yaml").write_text(
        re.sub(r"^anvilate_spec: .*$", "anvilate_spec: 1.18", joist, flags=re.M), encoding="utf-8"
    )
    (tmp_path / "c_banana.spec.yaml").write_text(
        re.sub(r"^anvilate_spec: .*$", 'anvilate_spec: "banana"', joist, flags=re.M),
        encoding="utf-8",
    )
    (tmp_path / "d_good.spec.yaml").write_text(good, encoding="utf-8")

    for command in ("check", "export"):
        code, out, err = _run(command, str(tmp_path))
        assert code == EXIT_BAD_REQUEST and out == "", command
        for name in ("a_unparsable", "b_unquoted", "c_banana"):
            assert f"{name}.spec.yaml" in err, (command, name, err)
        assert "d_good" not in err

    code, out, err = _run(
        "diff", str(tmp_path / "b_unquoted.spec.yaml"), str(tmp_path / "c_banana.spec.yaml")
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "b_unquoted.spec.yaml" in err and "c_banana.spec.yaml" in err


def test_terminal_controls_in_a_document_are_shown_not_obeyed(tmp_path):
    """A spec's name went to the terminal verbatim: ESC [2J cleared the screen of whoever
    ran `check` on it, OSC 0 retitled their window, and U+202E reversed the line after it.
    The QIF writer already replaced them; the text streams now show them as escapes."""
    text = (_REPO / "examples" / "padeye.spec.yaml").read_text(encoding="utf-8")
    hostile = "pad\x1b[2J\x1b]0;title\x07\reye\u202e"
    path = tmp_path / "padeye.spec.yaml"
    path.write_text(
        re.sub(r"^name: .*$", lambda _: f"name: {json.dumps(hostile)}", text, count=1, flags=re.M),
        encoding="utf-8",
    )

    code, out, _err = _run("check", str(path))

    assert code == EXIT_OK
    assert out.startswith("pad\\x1b[2J\\x1b]0;title\\x07\\x0deye\\u202e: PASS")
    assert not re.search("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e]", out)
    # Tab and newline are layout, not controls, and the card still uses both.
    assert "\n" in out


def test_interfaces_accepts_any_candidate_with_one_flag_and_states_any_limit_with_one(tmp_path):
    """A candidate's id says what it is, so one `--accept` takes them all, and one `--limit`
    states any limit. Each answers exactly as the flag it replaces does."""
    pytest.importorskip("build123d")

    def found(step, kind):
        _code, raw, _err = _run("interfaces", str(step), "--format", "json")
        return json.loads(raw)["candidates"][kind][0]["id"]

    contact_step = _write_four_hole_assembly_step(tmp_path / "c.step", touching=True)
    mate_step = _write_cylindrical_mate_step(tmp_path / "m.step")
    gap_step = _write_planar_gap_step(tmp_path / "g.step")
    who = ("--name", "n", "--confirmed-by", "R", "--format", "json")
    for step, kind, older, limits in (
        (contact_step, "planar_contacts", "--accept-contact", {"min-contact-area": "1 mm^2"}),
        (mate_step, "cylindrical_mates", "--accept-mate", {"min-engagement": "1 mm"}),
        (gap_step, "planar_gaps", "--accept-gap", {"min-gap": "0.5 mm", "max-gap": "1.5 mm"}),
    ):
        candidate = found(step, kind)
        clause = ("--requirement", "note 7")
        as_flags = [part for name, value in limits.items() for part in (f"--{name}", value)]
        as_limits = [
            part for name, value in limits.items() for part in ("--limit", f"{name}={value}")
        ]
        old = _run("interfaces", str(step), older, candidate, *who, *as_flags, *clause)
        new = _run("interfaces", str(step), "--accept", candidate, *who, *as_limits, *clause)
        assert old[0] == EXIT_OK and old[2] == "", old[2]
        assert new == old
        # Saying it both ways is refused, not settled by whichever was read last.
        code, _out, err = _run(
            "interfaces", str(step), "--accept", candidate, older, candidate, *who
        )
        assert code == EXIT_BAD_REQUEST and "both name a candidate to accept" in err
        name, value = next(iter(limits.items()))
        code, _out, err = _run(
            "interfaces", str(step), "--accept", candidate, *who,
            "--limit", f"{name}={value}", f"--{name}", value,
        )  # fmt: skip
        assert code == EXIT_BAD_REQUEST and f"{name} is stated twice" in err
    fit = ("--fit", "H7/g6")
    mate = found(mate_step, "cylindrical_mates")
    old = _run(
        "interfaces", str(mate_step), "--accept-mate", mate, *who, *fit, "--basic-size", "10 mm"
    )
    new = _run(
        "interfaces", str(mate_step), "--accept", mate, *who, *fit, "--limit", "basic-size=10 mm"
    )
    assert new == old and "fit_check" in new[1]
    for wrong in ("min-gap", "min-gap=", "gap=1 mm", "min_gap=1 mm"):
        code, _out, err = _run("interfaces", str(gap_step), "--limit", wrong)
        assert code == EXIT_BAD_REQUEST and "--limit takes NAME=QUANTITY" in err, wrong
        assert repr(wrong) in err


def test_interfaces_refuses_non_finite_limits_in_words(tmp_path):
    """`nan`, `inf`, or `1e400` (which overflows to inf) parses as a quantity, and each check
    let it through to its result model, whose finite field refused it as a pydantic dump
    naming `minimum_overlap_area_mm2` and linking errors.pydantic.dev. ISO 286 refused a NaN
    basic size as exceeding its 500 mm maximum."""
    pytest.importorskip("build123d")

    def accepted(step, kind, flag):
        _code, raw, _err = _run("interfaces", str(step), "--format", "json")
        found = json.loads(raw)["candidates"][kind][0]["id"]
        return ("interfaces", str(step), flag, found, "--name", "n", "--confirmed-by", "R")

    contact = accepted(
        _write_four_hole_assembly_step(tmp_path / "c.step", touching=True),
        "planar_contacts",
        "--accept-contact",
    )
    mate = accepted(
        _write_cylindrical_mate_step(tmp_path / "m.step"), "cylindrical_mates", "--accept-mate"
    )
    gap = accepted(_write_planar_gap_step(tmp_path / "g.step"), "planar_gaps", "--accept-gap")
    cases = [
        (contact + ("--min-contact-area", "1e400 mm^2"), "minimum contact area must be finite"),
        (contact + ("--min-contact-area", "nan mm^2"), "minimum contact area must be finite"),
        (mate + ("--min-engagement", "inf mm"), "minimum axial engagement must be finite"),
        (gap + ("--min-gap", "nan mm", "--max-gap", "5 mm"), "gap limits must be finite"),
        (gap + ("--min-gap", "1 mm", "--max-gap", "inf mm"), "gap limits must be finite"),
        (mate + ("--fit", "H7/g6", "--basic-size", "nan mm"), "basic size must be a number"),
    ]
    for argv, reason in cases:
        if "--fit" not in argv:
            argv = argv + ("--requirement", "Drawing A-101")
        code, out, err = _run(*argv)
        assert code == EXIT_BAD_REQUEST and out == "", argv
        assert reason in err, (argv, err)
        assert "pydantic" not in err and "validation error" not in err, (argv, err)


def test_interfaces_reports_and_filters_coaxial_cylindrical_mates(tmp_path):
    step = _write_cylindrical_mate_step(tmp_path / "shaft-in-bore.step")

    code, raw, err = _run("interfaces", str(step), "--format", "json")
    candidates = json.loads(raw)["candidates"]
    mate = candidates["cylindrical_mates"][0]

    assert code == EXIT_OK and err == ""
    assert len(candidates["cylindrical_mates"]) == 1
    assert mate["bore_diameter_mm"] == pytest.approx(10)
    assert mate["shaft_diameter_mm"] == pytest.approx(9.8)
    assert mate["diametral_clearance_mm"] == pytest.approx(0.2)
    assert mate["axial_engagement_mm"] == pytest.approx(10)

    code, selected_raw, err = _run(
        "interfaces", str(step), "--solid", mate["shaft_solid_id"], "--format", "json"
    )
    assert code == EXIT_OK and err == ""
    assert json.loads(selected_raw)["candidates"]["cylindrical_mates"] == [mate]

    code, text, err = _run("interfaces", str(step))
    assert code == EXIT_OK and err == ""
    assert "cylindrical-mate-" in text
    assert "clearance 0.2 mm  engagement 10 mm" in text

    code, accepted_raw, err = _run(
        "interfaces",
        str(step),
        "--accept-mate",
        mate["id"],
        "--name",
        "bearing_journal",
        "--confirmed-by",
        "R. Engineer",
        "--fit",
        "H7/g6",
        "--basic-size",
        "10 mm",
        "--format",
        "json",
    )
    accepted_payload = json.loads(accepted_raw)
    accepted = accepted_payload["accepted_mate"]
    assert code == EXIT_FAILED and err == ""
    assert accepted["source_sha256"] == candidates["source_sha256"]
    assert accepted["mate_candidate_id"] == mate["id"]
    assert accepted["bore_surface_id"] == mate["bore_surface_id"]
    assert accepted["shaft_surface_id"] == mate["shaft_surface_id"]
    assert accepted["diametral_clearance_mm"] == pytest.approx(0.2)
    assert accepted["confirmed_by"] == "R. Engineer"
    assert "accepted" not in accepted_payload and "accepted_contact" not in accepted_payload
    fit_check = accepted_payload["fit_check"]
    assert fit_check["status"] == "fail"
    assert fit_check["fit_designation"] == "H7/g6"
    assert fit_check["hole"]["within_zone"] is True
    assert fit_check["shaft"]["within_zone"] is False
    assert fit_check["minimum_design_clearance_mm"] == pytest.approx(0.005)
    assert fit_check["maximum_design_clearance_mm"] == pytest.approx(0.029)
    assert "ISO 286-1" in fit_check["reference"]
    assembly_card = accepted_payload["assembly_scorecard"]
    assert assembly_card["status"] == "fail"
    assert [entry["status"] for entry in assembly_card["entries"]] == ["pass", "pass", "fail"]
    assert assembly_card["entries"][-1]["name"] == "cylindrical mate shaft within g6"
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(
        (_REPO / "docs/api/schemas/cli-output.schema.json").read_text(encoding="utf-8")
    )
    assert not list(jsonschema.Draft202012Validator(schema).iter_errors(accepted_payload))

    code, accepted_text, err = _run(
        "interfaces",
        str(step),
        "--accept-mate",
        mate["id"],
        "--name",
        "bearing_journal",
        "--confirmed-by",
        "R. Engineer",
        "--fit",
        "H7/g6",
        "--basic-size",
        "10 mm",
    )
    assert code == EXIT_FAILED and err == ""
    assert f"accepted cylindrical mate: bearing_journal ({mate['id']})" in accepted_text
    assert "ISO 286 H7/g6: FAIL  hole PASS  shaft FAIL" in accepted_text
    assert "assembly scorecard: FAIL  governing cylindrical mate shaft within g6" in accepted_text

    passing_step = _write_cylindrical_mate_step(
        tmp_path / "passing-shaft-in-bore.step", shaft_radius=4.995
    )
    _code, passing_raw, _err = _run("interfaces", str(passing_step), "--format", "json")
    passing_mate_id = json.loads(passing_raw)["candidates"]["cylindrical_mates"][0]["id"]
    code, passing_check_raw, err = _run(
        "interfaces",
        str(passing_step),
        "--accept-mate",
        passing_mate_id,
        "--name",
        "bearing_journal",
        "--confirmed-by",
        "R. Engineer",
        "--fit",
        "H7/g6",
        "--basic-size",
        "10 mm",
        "--format",
        "json",
    )
    assert code == EXIT_OK and err == ""
    assert json.loads(passing_check_raw)["fit_check"]["status"] == "pass"

    interference_step = _write_cylindrical_mate_step(
        tmp_path / "passing-interference-fit.step", shaft_radius=5.01
    )
    code, interference_raw, err = _run("interfaces", str(interference_step), "--format", "json")
    interference_payload = json.loads(interference_raw)
    interference_mate = interference_payload["candidates"]["cylindrical_mates"][0]
    assert code == EXIT_FAILED and err == ""
    assert interference_payload["candidates"]["interference_scorecard"]["status"] == "fail"

    code, allowed_raw, err = _run(
        "interfaces",
        str(interference_step),
        "--accept-mate",
        interference_mate["id"],
        "--name",
        "press_fit",
        "--confirmed-by",
        "R. Engineer",
        "--fit",
        "H7/p6",
        "--basic-size",
        "10 mm",
        "--format",
        "json",
    )
    allowed_payload = json.loads(allowed_raw)
    assert code == EXIT_OK and err == ""
    assert allowed_payload["fit_check"]["status"] == "pass"
    assert allowed_payload["assembly_scorecard"]["status"] == "pass"
    allowed_entry = allowed_payload["assembly_scorecard"]["entries"][0]
    assert allowed_entry["name"] == "declared cylindrical interference press_fit"
    assert "fully explained" in allowed_entry["detail"]
    code, allowed_text, err = _run(
        "interfaces",
        str(interference_step),
        "--accept-mate",
        interference_mate["id"],
        "--name",
        "press_fit",
        "--confirmed-by",
        "R. Engineer",
        "--fit",
        "H7/p6",
        "--basic-size",
        "10 mm",
    )
    assert code == EXIT_OK and err == ""
    assert "assembly interference: PASS after declared fit allowance" in allowed_text

    excess_step = _write_cylindrical_mate_step(
        tmp_path / "interference-fit-with-extra-collision.step",
        shaft_radius=5.01,
        extra_collision=True,
    )
    _code, excess_raw, _err = _run("interfaces", str(excess_step), "--format", "json")
    excess_mate = json.loads(excess_raw)["candidates"]["cylindrical_mates"][0]
    code, excess_check_raw, err = _run(
        "interfaces",
        str(excess_step),
        "--accept-mate",
        excess_mate["id"],
        "--name",
        "press_fit",
        "--confirmed-by",
        "R. Engineer",
        "--fit",
        "H7/p6",
        "--basic-size",
        "10 mm",
        "--format",
        "json",
    )
    excess_payload = json.loads(excess_check_raw)
    assert code == EXIT_FAILED and err == ""
    assert excess_payload["fit_check"]["status"] == "pass"
    assert excess_payload["assembly_scorecard"]["status"] == "fail"
    assert excess_payload["assembly_scorecard"]["entries"][0]["name"].startswith(
        "solid interference"
    )


def test_interfaces_checks_cylindrical_engagement_alongside_the_iso_fit(tmp_path):
    step = _write_cylindrical_mate_step(tmp_path / "engagement.step", shaft_radius=4.995)
    _code, discovered, _err = _run("interfaces", str(step), "--format", "json")
    mate_id = json.loads(discovered)["candidates"]["cylindrical_mates"][0]["id"]
    base_args = (
        "interfaces",
        str(step),
        "--accept-mate",
        mate_id,
        "--name",
        "bearing_journal",
        "--confirmed-by",
        "R. Engineer",
        "--fit",
        "H7/g6",
        "--basic-size",
        "10 mm",
    )

    code, raw, err = _run(
        *base_args,
        "--min-engagement",
        "8 mm",
        "--requirement",
        "Drawing S-201, detail B",
        "--format",
        "json",
    )
    payload = json.loads(raw)
    check = payload["engagement_check"]
    assert code == EXIT_OK and err == ""
    assert payload["fit_check"]["status"] == "pass"
    assert check["status"] == "pass"
    assert check["minimum_axial_engagement_mm"] == pytest.approx(8)
    assert check["margin_above_minimum_mm"] == pytest.approx(2)
    assert check["reference"] == "Drawing S-201, detail B"
    assert payload["assembly_scorecard"]["status"] == "pass"
    assert payload["assembly_scorecard"]["entries"][1]["name"] == (
        "cylindrical mate engagement bearing_journal"
    )
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(
        (_REPO / "docs/api/schemas/cli-output.schema.json").read_text(encoding="utf-8")
    )
    assert not list(jsonschema.Draft202012Validator(schema).iter_errors(payload))

    code, text, err = _run(
        *base_args,
        "--min-engagement",
        "8 mm",
        "--requirement",
        "Drawing S-201, detail B",
    )
    assert code == EXIT_OK and err == ""
    assert "engagement requirement: PASS  measured 10 mm  minimum 8 mm" in text

    code, failed_raw, err = _run(
        *base_args,
        "--min-engagement",
        "12 mm",
        "--requirement",
        "Drawing S-201, detail B",
        "--format",
        "json",
    )
    failed = json.loads(failed_raw)
    assert code == EXIT_FAILED and err == ""
    assert failed["fit_check"]["status"] == "pass"
    assert failed["engagement_check"]["status"] == "fail"
    assert failed["assembly_scorecard"]["status"] == "fail"
    assert failed["assembly_scorecard"]["entries"][1]["status"] == "fail"

    code, out, err = _run(*base_args, "--min-engagement", "8 mm")
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "an engagement check requires" in err and "missing --requirement" in err

    code, out, err = _run(
        *base_args,
        "--min-engagement",
        "8 mm^2",
        "--requirement",
        "Drawing S-201, detail B",
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "minimum axial engagement must be a length" in err


def test_interfaces_reports_and_filters_projected_planar_gaps(tmp_path):
    step = _write_planar_gap_step(tmp_path / "planar-gap.step")

    code, raw, err = _run("interfaces", str(step), "--format", "json")
    candidates = json.loads(raw)["candidates"]
    gap = candidates["planar_gaps"][0]

    assert code == EXIT_OK and err == ""
    assert len(candidates["planar_gaps"]) == 1
    assert gap["separation_mm"] == pytest.approx(1)
    assert gap["overlap_area_mm2"] == pytest.approx(400)
    assert sum(component**2 for component in gap["direction"]) == pytest.approx(1)

    code, selected_raw, err = _run(
        "interfaces", str(step), "--solid", gap["first_solid_id"], "--format", "json"
    )
    assert code == EXIT_OK and err == ""
    assert json.loads(selected_raw)["candidates"]["planar_gaps"] == [gap]

    code, text, err = _run("interfaces", str(step))
    assert code == EXIT_OK and err == ""
    assert "planar-gap-" in text
    assert "gap 1 mm  projected overlap 400 mm²" in text

    code, accepted_raw, err = _run(
        "interfaces",
        str(step),
        "--accept-gap",
        gap["id"],
        "--name",
        "seal_gap",
        "--confirmed-by",
        "R. Engineer",
        "--min-gap",
        "0.5 mm",
        "--max-gap",
        "1.5 mm",
        "--requirement",
        "Drawing A-101, note 7",
        "--format",
        "json",
    )
    accepted_payload = json.loads(accepted_raw)
    accepted = accepted_payload["accepted_gap"]
    assert code == EXIT_OK and err == ""
    assert accepted["source_sha256"] == candidates["source_sha256"]
    assert accepted["gap_candidate_id"] == gap["id"]
    assert accepted["first_face_candidate_id"] == gap["first_face_candidate_id"]
    assert accepted["separation_mm"] == pytest.approx(1)
    assert accepted["direction"] == gap["direction"]
    assert accepted["confirmed_by"] == "R. Engineer"
    gap_check = accepted_payload["gap_check"]
    assert gap_check["status"] == "pass"
    assert gap_check["minimum_gap_mm"] == pytest.approx(0.5)
    assert gap_check["maximum_gap_mm"] == pytest.approx(1.5)
    assert gap_check["margin_above_minimum_mm"] == pytest.approx(0.5)
    assert gap_check["margin_below_maximum_mm"] == pytest.approx(0.5)
    assert gap_check["reference"] == "Drawing A-101, note 7"
    assembly_card = accepted_payload["assembly_scorecard"]
    assert assembly_card["status"] == "pass"
    assert [entry["status"] for entry in assembly_card["entries"]] == ["pass", "pass"]
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(
        (_REPO / "docs/api/schemas/cli-output.schema.json").read_text(encoding="utf-8")
    )
    assert not list(jsonschema.Draft202012Validator(schema).iter_errors(accepted_payload))

    code, accepted_text, err = _run(
        "interfaces",
        str(step),
        "--accept-gap",
        gap["id"],
        "--name",
        "seal_gap",
        "--confirmed-by",
        "R. Engineer",
        "--min-gap",
        "0.5 mm",
        "--max-gap",
        "1.5 mm",
        "--requirement",
        "Drawing A-101, note 7",
    )
    assert code == EXIT_OK and err == ""
    assert f"accepted planar gap: seal_gap ({gap['id']})" in accepted_text
    assert "gap requirement: PASS  measured 1 mm  allowed 0.5–1.5 mm" in accepted_text
    assert "assembly scorecard: PASS  governing none" in accepted_text

    code, failed_raw, err = _run(
        "interfaces",
        str(step),
        "--accept-gap",
        gap["id"],
        "--name",
        "seal_gap",
        "--confirmed-by",
        "R. Engineer",
        "--min-gap",
        "0.25 mm",
        "--max-gap",
        "0.75 mm",
        "--requirement",
        "Drawing A-101, note 7",
        "--format",
        "json",
    )
    assert code == EXIT_FAILED and err == ""
    failed_payload = json.loads(failed_raw)
    assert failed_payload["gap_check"]["status"] == "fail"
    assert failed_payload["assembly_scorecard"]["status"] == "fail"
    assert failed_payload["assembly_scorecard"]["entries"][-1]["name"] == "planar gap seal_gap"

    code, out, err = _run(
        "interfaces",
        str(step),
        "--accept-gap",
        gap["id"],
        "--name",
        "seal_gap",
        "--confirmed-by",
        "R. Engineer",
        "--min-gap",
        "2 mm",
        "--max-gap",
        "1 mm",
        "--requirement",
        "Drawing A-101, note 7",
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "minimum gap must not exceed maximum gap" in err


def test_interfaces_scores_positive_solid_interference(tmp_path):
    step = _write_interference_step(tmp_path / "interference.step")

    code, raw, err = _run("interfaces", str(step), "--format", "json")
    candidates = json.loads(raw)["candidates"]
    interference = candidates["solid_interferences"][0]

    assert code == EXIT_FAILED and err == ""
    assert len(candidates["solid_interferences"]) == 1
    assert interference["overlap_volume_mm3"] == pytest.approx(2_000)
    assert interference["center_mm"] == pytest.approx([0, 0, 2.5])
    assert candidates["interference_scorecard"]["status"] == "fail"
    assert candidates["interference_scorecard"]["entries"][0]["status"] == "fail"
    assert json.loads(raw)["assembly_scorecard"]["status"] == "fail"
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(
        (_REPO / "docs/api/schemas/cli-output.schema.json").read_text(encoding="utf-8")
    )
    assert not list(jsonschema.Draft202012Validator(schema).iter_errors(json.loads(raw)))

    code, selected_raw, err = _run(
        "interfaces",
        str(step),
        "--solid",
        interference["first_solid_id"],
        "--format",
        "json",
    )
    assert code == EXIT_FAILED and err == ""
    assert json.loads(selected_raw)["candidates"]["solid_interferences"] == [interference]

    code, text, err = _run("interfaces", str(step))
    assert code == EXIT_FAILED and err == ""
    assert "assembly interference: FAIL" in text
    assert "assembly scorecard: FAIL  governing solid interference" in text
    assert "overlap 2000 mm³  center (0, 0, 2.5) mm" in text

    touching = _write_interference_step(tmp_path / "touching.step", center_z=15)
    code, touching_raw, err = _run("interfaces", str(touching), "--format", "json")
    touching_candidates = json.loads(touching_raw)["candidates"]
    assert code == EXIT_OK and err == ""
    assert not touching_candidates["solid_interferences"]
    assert touching_candidates["interference_scorecard"]["status"] == "pass"
    assert json.loads(touching_raw)["assembly_scorecard"]["status"] == "pass"


def test_interfaces_refuses_a_solid_filter_for_single_solid_input(tmp_path):
    step = _write_four_hole_step(tmp_path / "mating.step")

    code, out, err = _run("interfaces", str(step), "--solid", "solid-any")

    assert code == EXIT_BAD_REQUEST and out == ""
    assert "contains one solid and exposes no solid ID; omit --solid" in err


def test_interfaces_emits_a_confirmed_contract_only_with_an_exact_candidate_and_person(tmp_path):
    step = _write_four_hole_step(tmp_path / "mating.step")
    _code, discovered, _err = _run("interfaces", str(step), "--format", "json")
    candidates = json.loads(discovered)["candidates"]
    pattern = next(
        pattern
        for face in candidates["planar_faces"]
        if face["normal"] == [0, 0, 1]
        for pattern in face["hole_patterns"]
    )

    code, raw, err = _run(
        "interfaces",
        str(step),
        "--accept",
        pattern["id"],
        "--name",
        "motor_mount",
        "--mating-plane",
        "motor_mount_face",
        "--confirmed-by",
        "R. Engineer",
        "--format",
        "json",
    )
    payload = json.loads(raw)
    accepted = payload["accepted"]

    assert code == EXIT_OK and err == ""
    assert accepted["source_sha256"] == candidates["source_sha256"]
    assert accepted["pattern_candidate_id"] == pattern["id"]
    assert accepted["confirmed_by"] == "R. Engineer"
    assert "solid_id" not in accepted
    contract = accepted["contract"]
    assert contract["name"] == "motor_mount"
    assert contract["mating_plane"] == "motor_mount_face"
    assert contract["pattern"]["diameter"] == {
        "magnitude": pytest.approx(72.111025509),
        "unit": "mm",
    }
    assert contract["pattern"]["hole_count"] == 4
    assert contract["pattern"]["hole_size"] == {"magnitude": pytest.approx(10), "unit": "mm"}
    assert contract["pattern"]["hole_centers"] == [
        [{"magnitude": -30, "unit": "mm"}, {"magnitude": -20, "unit": "mm"}],
        [{"magnitude": -30, "unit": "mm"}, {"magnitude": 20, "unit": "mm"}],
        [{"magnitude": 30, "unit": "mm"}, {"magnitude": -20, "unit": "mm"}],
        [{"magnitude": 30, "unit": "mm"}, {"magnitude": 20, "unit": "mm"}],
    ]
    assert contract["frame"]["x_axis"] == [1, 0, 0]
    assert contract["frame"]["y_axis"] == [0, 1, 0]
    assert contract["frame"]["normal"] == [0, 0, 1]
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(
        (_REPO / "docs/api/schemas/cli-output.schema.json").read_text(encoding="utf-8")
    )
    assert not list(jsonschema.Draft202012Validator(schema).iter_errors(payload))


def test_interfaces_refuses_partial_acceptance_without_reading_it_as_confirmation(tmp_path):
    step = _write_four_hole_step(tmp_path / "mating.step")

    code, out, err = _run(
        "interfaces",
        str(step),
        "--accept",
        "pattern-any",
        "--name",
        "motor_mount",
        "--mating-plane",
        "motor_mount_face",
    )

    assert code == EXIT_BAD_REQUEST and out == ""
    assert "missing --confirmed-by" in err

    code, out, err = _run(
        "interfaces",
        str(step),
        "--accept-contact",
        "contact-any",
        "--name",
        "housing_to_plate",
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "accepting a contact requires" in err and "missing --confirmed-by" in err

    code, out, err = _run(
        "interfaces",
        str(step),
        "--accept-mate",
        "cylindrical-mate-any",
        "--name",
        "bearing_journal",
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "accepting a cylindrical mate requires" in err and "missing --confirmed-by" in err

    code, out, err = _run(
        "interfaces",
        str(step),
        "--accept-gap",
        "planar-gap-any",
        "--name",
        "seal_gap",
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "accepting a planar gap requires" in err and "missing --confirmed-by" in err

    code, out, err = _run(
        "interfaces",
        str(step),
        "--min-gap",
        "0.5 mm",
        "--max-gap",
        "1.5 mm",
        "--requirement",
        "Drawing A-101, note 7",
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "gap limits and --requirement require --accept-gap" in err

    code, out, err = _run(
        "interfaces",
        str(step),
        "--fit",
        "H7/g6",
        "--basic-size",
        "10 mm",
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "--fit and --basic-size require --accept-mate" in err

    code, out, err = _run(
        "interfaces",
        str(step),
        "--accept-mate",
        "cylindrical-mate-any",
        "--name",
        "bearing_journal",
        "--confirmed-by",
        "R. Engineer",
        "--fit",
        "H7/g6",
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "a fit check requires --fit and --basic-size; missing --basic-size" in err

    code, out, err = _run(
        "interfaces",
        str(step),
        "--accept",
        "pattern-any",
        "--accept-contact",
        "contact-any",
    )
    assert code == EXIT_BAD_REQUEST and out == ""
    assert (
        "--accept, --accept-contact, --accept-mate, and --accept-gap are mutually exclusive" in err
    )


def test_interfaces_requires_and_carries_an_exact_locating_feature(tmp_path):
    step = _write_four_hole_step(tmp_path / "motor-face.step", locator="bore")
    _code, discovered, _err = _run("interfaces", str(step), "--format", "json")
    faces = json.loads(discovered)["candidates"]["planar_faces"]
    face = next(face for face in faces if face["hole_patterns"] and face["locating_features"])

    code, raw, err = _run(
        "interfaces",
        str(step),
        "--accept",
        face["hole_patterns"][0]["id"],
        "--locator",
        face["locating_features"][0]["id"],
        "--name",
        "motor_mount",
        "--mating-plane",
        "motor_mount_face",
        "--confirmed-by",
        "R. Engineer",
        "--format",
        "json",
    )

    locator = json.loads(raw)["accepted"]["contract"]["locator"]
    assert code == EXIT_OK and err == ""
    assert locator == {
        "kind": "bore",
        "diameter": {"magnitude": pytest.approx(30), "unit": "mm"},
        "axial_extent": {"magnitude": pytest.approx(10), "unit": "mm"},
        "through_diameter": None,
    }


def test_interfaces_refuses_a_non_step_file_as_a_bad_request(tmp_path):
    path = tmp_path / "not-step.step"
    path.write_text("not a STEP exchange file", encoding="utf-8")

    code, out, err = _run("interfaces", str(path))

    assert code == EXIT_BAD_REQUEST and out == ""
    assert "could not import STEP file" in err


def test_build_withholds_step_until_the_card_passes_or_override_is_explicit(tmp_path):
    spec = tmp_path / "base-plate.yaml"
    output = tmp_path / "base-plate.step"
    spec.write_text(_BASE_PLATE_SPEC, encoding="utf-8")

    code, text, error = _run("build", str(spec), "--output", str(output))

    assert code == EXIT_NOT_EVALUATED and text == "" and not output.exists()
    assert "export is gated" in error and "--unvalidated" in error
    assert "override=True" not in error, "the refusal offers the shell a keyword argument"


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0, reason="permissions do not bind root"
)
@pytest.mark.parametrize("suffix", [".step", ".3mf"])
def test_build_into_an_unwritable_directory_names_the_file_asked_for(tmp_path, suffix):
    """The OS error named the hidden staging file beside the target, a path nobody typed."""
    pytest.importorskip("build123d")
    spec = Path(__file__).resolve().parents[1] / "examples/transmission_shaft.spec.yaml"
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o555)
    output = locked / f"shaft{suffix}"
    try:
        code, out, err = _run("build", str(spec), "--output", str(output))
    finally:
        locked.chmod(0o755)
    assert code == EXIT_BAD_REQUEST and out == ""
    assert f"could not write {output} (Permission denied)" in err
    assert ".partial" not in err


def test_build_refuses_unvalidated_on_a_passing_card_in_its_own_flag(tmp_path):
    """The library refuses ``override=True`` on a passing card, and says so in those words.
    A shell user typed ``--unvalidated``, and is told about the flag they typed."""
    pytest.importorskip("build123d")
    spec = Path(__file__).resolve().parents[1] / "examples/transmission_shaft.spec.yaml"
    output = tmp_path / "shaft.step"

    code, text, error = _run("build", str(spec), "--output", str(output), "--unvalidated")

    assert code == EXIT_BAD_REQUEST and text == "" and not output.exists()
    assert "--unvalidated was given for a part whose acceptance checks pass" in error
    assert "Remove --unvalidated" in error
    assert "override=True" not in error, "the refusal offers the shell a keyword argument"


def test_build_json_carries_geometry_identity_and_digest(tmp_path):
    pytest.importorskip("build123d")
    spec = tmp_path / "base-plate.yaml"
    output = tmp_path / "base-plate.step"
    spec.write_text(_BASE_PLATE_SPEC, encoding="utf-8")

    code, raw, err = _run(
        "build", str(spec), "--output", str(output), "--format", "json", "--unvalidated"
    )
    payload = json.loads(raw)

    assert code == EXIT_OK and err == ""
    assert payload["artifact"]["pattern"] == "base_plate/1"
    assert payload["artifact"]["volume_mm3"] == pytest.approx(1_800_000)
    assert payload["artifact"]["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert payload["artifact"]["authorization"] == "unvalidated"
    assert payload["artifact"]["face_tags"] == [
        "bottom",
        "east",
        "north",
        "south",
        "top",
        "west",
    ]


def test_export_writes_the_step_and_the_3mf_that_build_writes(tmp_path):
    """One command writes a part's files. `build` is the same writer, kept one release."""
    pytest.importorskip("build123d")
    import jsonschema

    spec = tmp_path / "base-plate.yaml"
    spec.write_text(_BASE_PLATE_SPEC, encoding="utf-8")
    schema = json.loads(
        (_REPO / "docs/api/schemas/cli-output.schema.json").read_text(encoding="utf-8")
    )
    for artifact, suffix in (("step", ".step"), ("step", ".stp"), ("3mf", ".3mf")):
        exported, built = tmp_path / f"exported{suffix}", tmp_path / f"built{suffix}"
        code, raw, err = _run(
            "export", str(spec), "--artifact", artifact, "--output", str(exported),
            "--format", "json", "--unvalidated",
        )  # fmt: skip
        payload = json.loads(raw)
        assert code == EXIT_OK and err == ""
        jsonschema.Draft202012Validator(schema).validate(payload)
        assert payload["command"] == "export" and payload["artifact"] == artifact
        _code, raw, _err = _run(
            "build", str(spec), "--output", str(built), "--format", "json", "--unvalidated"
        )
        assert payload["built"] == {**json.loads(raw)["artifact"], "path": str(exported)}
        assert exported.read_bytes() == built.read_bytes()
    # The card gates it exactly as it gates `build`, and says so under its own name.
    gated = tmp_path / "gated.step"
    code, _raw, err = _run("export", str(spec), "--artifact", "step", "--output", str(gated))
    assert code != EXIT_OK and not gated.exists()
    assert err.startswith("anvilate export: ") and "--unvalidated" in err


def test_export_refuses_a_geometry_request_it_cannot_carry_out_as_asked(tmp_path):
    spec = tmp_path / "base-plate.yaml"
    spec.write_text(_BASE_PLATE_SPEC, encoding="utf-8")
    step = str(tmp_path / "part.step")
    for arguments, reason in (
        (("--artifact", "step"), "writes a file; name it with --output"),
        (("--artifact", "3mf", "--output", step), "ending in .3mf, and --output is part.step"),
        (("--artifact", "step", "--output", str(tmp_path / "part.3mf")), "ending in .step or"),
        (("--artifact", "dxf", "--force"), "--force is for --artifact step, 3mf or ifc"),
        (
            ("--artifact", "qif", "--unvalidated", "--ap214"),
            "--unvalidated, --ap214 are for --artifact step, 3mf or ifc",
        ),
        (("--output", step), "--output is for --artifact step, 3mf or ifc"),
    ):
        code, out, err = _run("export", str(spec), *arguments)
        assert code == EXIT_BAD_REQUEST and out == "", arguments
        assert reason in err, (arguments, err)
    code, _out, err = _run("export", str(spec), str(spec), "--artifact", "step", "--output", step)
    assert code == EXIT_BAD_REQUEST and "one spec document" in err
    code, _out, err = _run("export", str(tmp_path), "--artifact", "step", "--output", step)
    assert code == EXIT_BAD_REQUEST and "one spec document" in err
    assert not list(tmp_path.glob("part.*"))


def test_build_writes_the_circular_cover_plate_example_with_its_bore(tmp_path):
    pytest.importorskip("build123d")
    spec = Path(__file__).resolve().parents[1] / "examples/cover_plate.spec.yaml"
    output = tmp_path / "cover.step"

    # The sample states a safety factor and passes, so it builds validated; `--unvalidated`
    # on a passing card is refused.
    code, raw, err = _run("build", str(spec), "--output", str(output), "--format", "json")
    payload = json.loads(raw)

    assert code == EXIT_OK and err == ""
    assert payload["artifact"]["authorization"] == "validated"
    assert payload["artifact"]["pattern"] == "cover_plate/1"
    assert payload["artifact"]["dimensions_mm"] == {
        "diameter": 300,
        "hole_diameter": 80,
        "thickness": 8,
    }
    assert payload["artifact"]["face_tags"] == ["bore", "bottom", "perimeter", "top"]
    assert output.read_text(encoding="utf-8").startswith("ISO-10303-21;")


def test_build_writes_a_validated_transmission_shaft_with_import_properties(tmp_path):
    pytest.importorskip("build123d")
    from anvilate.geometry import verify_step_integrity

    spec = Path(__file__).resolve().parents[1] / "examples/transmission_shaft.spec.yaml"
    output = tmp_path / "shaft.step"

    code, raw, err = _run("build", str(spec), "--output", str(output), "--format", "json")
    payload = json.loads(raw)

    assert code == EXIT_OK and err == ""
    assert payload["artifact"]["pattern"] == "transmission_shaft/1"
    assert payload["artifact"]["authorization"] == "validated"
    assert payload["artifact"]["dimensions_mm"] == {"diameter": 55, "length": 600}
    assert payload["artifact"]["face_tags"] == [
        "drive_end",
        "driven_end",
        "outside_surface",
    ]
    properties = verify_step_integrity(output)
    assert properties.volume_mm3 == pytest.approx(3.141592653589793 * 27.5**2 * 600)


@pytest.mark.parametrize(
    "example",
    ["base_plate", "cover_plate", "transmission_shaft", "timber_joist"],
)
def test_every_drawn_example_builds_to_json_the_schema_accepts(tmp_path, example):
    """Each drawn example through `build --format json`; `_run` holds the document to the
    published schema. The joist's pattern was the one the schema did not list."""
    pytest.importorskip("build123d")
    from anvilate.geometry import _drawn_element_types

    _DRAWN_ELEMENT_TYPES = _drawn_element_types()

    spec = _REPO / "examples" / f"{example}.spec.yaml"
    code, raw, err = _run(
        "build", str(spec), "--output", str(tmp_path / "part.step"), "--format", "json"
    )

    assert code == EXIT_OK, err
    assert json.loads(raw)["artifact"]["pattern"].split("/")[0] in _DRAWN_ELEMENT_TYPES


@pytest.mark.parametrize("example", ["transmission_shaft", "timber_joist"])
def test_dxf_of_a_part_with_no_cut_profile_is_unbuilt_not_an_internal_error(example):
    """A shaft or a beam has no flat profile to cut. The exporter refused them with an error
    no surface handled, so the CLI said "internal error" and exited 5."""
    pytest.importorskip("build123d")
    pytest.importorskip("ezdxf")

    spec = _REPO / "examples" / f"{example}.spec.yaml"
    code, out, err = _run("export", str(spec), "--artifact", "dxf")

    assert code == EXIT_UNBUILT and out == "", err
    assert "internal error" not in err
    assert "has none. Plates, flanges, lugs and a sheet-metal bracket's flat pattern export" in err


_GUSSET_SPEC = """
anvilate_spec: "1.3.0"
name: gusset
description: A gusset plate, which declares areas and no outline.
units: {value: SI, origin: user_stated}
material: {ref: ASTM-A36}
manufacturing: {process: sheet_metal}
acceptance: {tiers: [T1_analytical]}
element_type: gusset_plate
element_params:
  name: gusset
  material: ASTM-A36
  net_shear_area: {magnitude: 3000.0, unit: "mm ** 2"}
  net_tension_area: {magnitude: 1200.0, unit: "mm ** 2"}
  load: {magnitude: 400.0, unit: kN}
"""


def test_build_refuses_an_unsupported_pattern_by_name(tmp_path):
    # A weld is screened and not drawn. The gusset plate this used was, until it took an
    # outline; the element is refused by its type before its parameters are read.
    spec = tmp_path / "weld.yaml"
    spec.write_text(_GUSSET_SPEC.replace("gusset_plate", "welded_connection"), encoding="utf-8")

    code, out, err = _run("build", str(spec), "--output", str(tmp_path / "weld.step"))

    assert code == EXIT_UNBUILT and out == ""
    assert "welded_connection" in err and "supported: angle_bracket, base_plate" in err
    assert "starting from the STEP export of the closest part" in err


def test_build_asks_for_the_one_dimension_a_drawing_needs_and_a_screen_did_not(tmp_path):
    """A lug screens without saying how high its hole stands. It is not drawn without it,
    and the refusal names the field instead of calling the element unsupported."""
    spec = tmp_path / "lug.yaml"
    spec.write_text(_LUG_SPEC, encoding="utf-8")

    code, out, err = _run("build", str(spec), "--output", str(tmp_path / "lug.step"))

    assert code == EXIT_BAD_REQUEST and out == ""
    assert "add element_params.hole_height" in err and not (tmp_path / "lug.step").exists()


def test_build_does_not_replace_an_artifact_without_force(tmp_path):
    spec = tmp_path / "base-plate.yaml"
    output = tmp_path / "base-plate.step"
    spec.write_text(_BASE_PLATE_SPEC, encoding="utf-8")
    output.write_text("keep me", encoding="utf-8")

    code, out, err = _run("build", str(spec), "--output", str(output))

    assert code == EXIT_BAD_REQUEST and out == ""
    assert "--force" in err
    assert output.read_text(encoding="utf-8") == "keep me"


def test_a_built_command_still_reports_a_usage_error_as_one():
    """The other half: swallowing arguments for the unbuilt command must not have taught
    the built ones to swallow theirs. A missing spec is still a bad request, not a verdict.
    """
    for command, arguments in (
        ("build", []),
        ("check", []),
        ("diff", ["only-one.yaml"]),
        ("verify", []),
    ):
        # `ArgumentParser.error` raises rather than returning; `main` is what turns it into
        # an exit code, so the code is read off the SystemExit here as it is above.
        with pytest.raises(SystemExit) as refused:
            _run(command, *arguments)
        assert refused.value.code == EXIT_BAD_REQUEST, command


def test_asking_build_for_help_is_not_a_failure():
    """`--help` exits 0 for the built geometry command."""
    with pytest.raises(SystemExit) as asked:
        _run("build", "--help")
    assert asked.value.code == EXIT_OK


def test_the_diff_is_of_the_spec_not_of_the_file(tmp_path):
    """Two files that differ textually and compile to the same spec are *no change*.

    That is the whole reason to diff the typed IR rather than the bytes: a reordered
    mapping, a comment, a requoted string are edits to a file and not to a design, and a
    review comment that reports them buries the change that matters. `git diff` is the tool
    for the other question.
    """
    before = tmp_path / "before.yaml"
    after = tmp_path / "after.yaml"
    before.write_text(_SPEC, encoding="utf-8")
    lines = [line for line in _SPEC.splitlines() if line.strip()]
    after.write_text(
        "# a comment the parser drops\n" + "\n".join(reversed(lines)) + "\n", encoding="utf-8"
    )
    assert before.read_text() != after.read_text(), "the two files are identical"

    code, out, err = _run("diff", str(before), str(after))
    assert code == EXIT_OK and err == ""
    assert "no change" in out
    assert "no verdict changed" in out


def test_export_bundles_every_spec_under_a_directory(spec_tree):
    """`headless-automation` asks CI to publish evidence bundles for a repository, and a
    command taking one file at a time makes that a shell loop in a script nothing
    type-checks. `export` takes the same paths `check` does, and says so the same way."""
    code, out, err = _run("export", str(spec_tree))
    assert out.count("bundle NOT_EVALUATED") == 2
    assert str(spec_tree / "deck.yaml") in out
    assert str(spec_tree / "nested" / "beam.yaml") in out
    assert "ci-config.yaml: not a Design Spec, skipped" in err
    assert "anvilate export:" in err, "the skip line names the command that skipped it"
    assert code == EXIT_NOT_EVALUATED


def test_export_json_over_a_tree_is_one_entry_per_spec(spec_tree):
    _code, out, _err = _run("export", "--format", "json", str(spec_tree))
    bundles = json.loads(out)["bundles"]
    assert sorted(entry["name"] for entry in bundles) == ["beam_a", "deck_plate"]
    assert all(
        "scorecard" in entry["bundle"]["covers"] or entry["bundle"]["covers"] for entry in bundles
    )


def test_a_single_exported_bundle_carries_no_path_header(spec_file):
    """The same rule `check` follows: one named spec keeps the bare rendering, because the
    caller supplied the path and repeating it is noise."""
    _code, out, _err = _run("export", str(spec_file))
    assert not out.startswith("# ")
    assert out.startswith("bundle ")


def test_export_over_an_empty_directory_is_a_bad_request(tmp_path):
    empty = tmp_path / "nothing"
    empty.mkdir()
    code, out, err = _run("export", str(empty))
    assert code == EXIT_BAD_REQUEST and out == ""
    assert "anvilate export: no Design Spec found" in err


def test_export_reports_the_worst_bundle_status_over_a_tree(spec_tree, monkeypatch):
    from anvilate import screening
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    def _screen(spec):
        status = CheckStatus.FAIL if spec.name == "beam_a" else CheckStatus.PASS
        return Scorecard(entries=(ScorecardEntry(name="bending", status=status, detail="d"),))

    monkeypatch.setattr(screening, "screen_spec", _screen)
    code, _out, _err = _run("export", str(spec_tree))
    assert code == EXIT_FAILED, "one failing bundle fails the run"


# --- the help text is output too, and it can be wrong -------------------------------------


def _help(*argv) -> str:
    """`--help` goes through argparse's own printing, which writes to the real stdout
    rather than to the streams `run` is handed — so it is redirected rather than passed."""
    import contextlib

    captured = io.StringIO()
    with contextlib.redirect_stdout(captured), pytest.raises(SystemExit):
        run([*argv, "--help"])
    # Whitespace-normalised: argparse rewraps to the terminal width, so a phrase this file
    # asserts can be split across lines by nothing more than a longer command name.
    return " ".join(captured.getvalue().split())


def test_the_program_help_states_no_rule_a_command_breaks():
    """The first thing a user reads, contradicted by a command in the same output.

    It used to say "Exit code 0 only when every check passed" — `check`'s rule stated as
    the program's, and false for `diff`, whose 0 means nothing got worse and which returns
    it on a run where every check fails.
    """
    text = _help()
    assert "only when every check passed" not in text
    # It states the codes, which *are* shared, and defers what counts as failure.
    for code in ("0", "1", "2", "3", "4", "5"):
        assert code in text
    assert "differs per command" in text
    assert "never a pass" in text, "code 2 must not be described as a kind of success"


def test_every_command_help_has_a_parser_accepted_example():
    """A new command cannot land without showing its user a valid invocation."""
    import argparse
    import shlex

    from anvilate.cli import _build_parser

    parser = _build_parser()
    commands = next(
        dict(action.choices)
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    assert set(_COMMAND_EXAMPLES) == set(commands)
    for command, example in _COMMAND_EXAMPLES.items():
        assert example.startswith(f"anvilate {command} ")
        assert example in _help(command)
        assert parser.parse_args(shlex.split(example)[1:]).command == command


def _no_solver(monkeypatch, tmp_path):
    monkeypatch.delenv("ANVILATE_CCX", raising=False)
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))


def test_doctor_reports_every_required_runtime_area_and_a_fix_for_each_failure(
    tmp_path, monkeypatch
):
    _no_solver(monkeypatch, tmp_path)
    code, raw, error = _run("doctor", "--format", "json")
    payload = json.loads(raw)
    by_name = {check["name"]: check for check in payload["checks"]}
    assert set(by_name) == {
        "FEA solver",
        "geometry kernel",
        "MCP server",
        "viewport prerequisites",
        "database integrity",
        "DXF reader and writer",
        "IFC writer",
        "PDF reader",
        "volume mesher",
    }
    # A healthy install is reported healthy. The solver is the user's to install, so its
    # absence is optional, with the command that installs it, and does not fail the report.
    assert payload["status"] == "pass" and code == EXIT_OK and error == ""
    assert by_name["FEA solver"]["status"] == "optional"
    assert "conda install -c conda-forge calculix=2.24" in by_name["FEA solver"]["remedy"]
    assert not [check for check in by_name.values() if check["status"] == "fail"]
    _code, text, _error = _run("doctor")
    assert text.startswith("doctor: PASS\n  optional     FEA solver: CalculiX not found")
    assert "note: Install it with `conda install" in text and "fix:" not in text
    assert by_name["geometry kernel"]["status"] == "pass"
    assert "build123d" in by_name["geometry kernel"]["detail"]
    assert by_name["viewport prerequisites"]["status"] == "pass"
    assert "SVG" in by_name["viewport prerequisites"]["detail"]
    assert by_name["database integrity"]["status"] == "pass"
    assert "material" in by_name["database integrity"]["detail"]


def test_doctor_fails_database_integrity_on_a_cached_dataset_that_no_longer_verifies(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path))
    _code, raw, _error = _run("doctor", "--format", "json")
    (check,) = [c for c in json.loads(raw)["checks"] if c["name"] == "database integrity"]
    assert check["status"] == "pass" and "aisc-shapes not fetched" in check["detail"]

    (tmp_path / "aisc-shapes-database-v16.0.xlsx").write_bytes(b"edited after download")
    _code, raw, _error = _run("doctor", "--format", "json")
    (check,) = [c for c in json.loads(raw)["checks"] if c["name"] == "database integrity"]
    assert check["status"] == "fail" and "aisc-shapes unreadable" in check["detail"]
    assert "anvilate fetch aisc-shapes --consent" in check["remedy"]


def test_doctor_checks_the_mcp_server_and_opens_no_connection(monkeypatch):
    """Anvilate's model is the user's own agent over MCP, so the server is the runtime doctor
    checks: the catalog builds and every tool schema carries what it references. It opens no
    connection doing so (SECURITY.md)."""
    import socket

    def refuse(*_args, **_kwargs):
        raise AssertionError("doctor opened a connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    _code, raw, _error = _run("doctor", "--format", "json")
    checks = {c["name"]: c for c in json.loads(raw)["checks"]}
    assert "local model runtime" not in checks
    assert checks["MCP server"]["status"] == "pass"
    assert "every schema they reference is embedded" in checks["MCP server"]["detail"]
    (fea,) = [c for c in json.loads(raw)["checks"] if c["name"] == "FEA solver"]
    assert fea["status"] in {"pass", "optional"}


def test_doctor_admits_the_solver_run_fea_validation_would_use_and_fails_a_refused_one(
    tmp_path, monkeypatch
):
    """The solver check is `find_solver` itself: an admitted 2.24 passes with its path and
    digest; a configured solver of another version fails the report, naming the fix,
    because the T3 run would refuse it the same way."""
    import os

    _no_solver(monkeypatch, tmp_path)
    for name, said in (("good", "2.24"), ("old", "2.19")):
        program = tmp_path / name / "ccx"
        program.parent.mkdir()
        program.write_text(f'#!/bin/sh\necho " This is Version {said}"\nexit 201\n')
        os.chmod(program, 0o755)
    monkeypatch.setenv("ANVILATE_CCX", str(tmp_path / "good" / "ccx"))
    code, raw, _error = _run("doctor", "--format", "json")
    (fea,) = [c for c in json.loads(raw)["checks"] if c["name"] == "FEA solver"]
    assert fea["status"] == "pass" and code == EXIT_OK
    assert (
        fea["detail"].startswith("CalculiX 2.24 at ") and "named by ANVILATE_CCX" in fea["detail"]
    )
    monkeypatch.setenv("ANVILATE_CCX", str(tmp_path / "old" / "ccx"))
    code, raw, _error = _run("doctor", "--format", "json")
    payload = json.loads(raw)
    (fea,) = [c for c in payload["checks"] if c["name"] == "FEA solver"]
    assert fea["status"] == "fail" and payload["status"] == "fail" and code != EXIT_OK
    assert "is CalculiX 2.19" in fea["detail"] and "ANVILATE_CCX" in fea["remedy"]


def _fake_recipe(payload: bytes):
    from anvilate.fetch import DatasetRecipe

    return DatasetRecipe(
        name="fake-shapes.xlsx",
        url="https://publisher.example/fake-shapes.xlsx",
        sha256=hashlib.sha256(payload).hexdigest(),
        license="LicenseRef-Fake",
        source="A fake section table",
    )


def test_fetch_lists_every_dataset_and_its_cache_state(tmp_path, monkeypatch):
    from pydantic import TypeAdapter

    from anvilate._cli_output import CliOutput

    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path))
    code, raw, err = _run("fetch", "--format", "json")
    assert code == EXIT_OK and err == ""
    payload = json.loads(raw)
    TypeAdapter(CliOutput).validate_python(payload)
    assert payload["cache"] == str(tmp_path)
    states = {row["dataset"]: row["state"] for row in payload["datasets"]}
    assert states == {"aisc-shapes": "not_fetched", "muse-index": "not_fetched"}
    code, text, _ = _run("fetch")
    assert code == EXIT_OK and "aisc-shapes: not fetched" in text and "LicenseRef-AISC" in text


def test_fetch_without_consent_downloads_nothing_and_names_the_command(tmp_path, monkeypatch):
    import anvilate.fetch

    def no_network(url):
        raise AssertionError(f"fetched {url} without consent")

    monkeypatch.setattr(anvilate.fetch, "_https_get", no_network)
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path))
    code, raw, err = _run("fetch", "aisc-shapes", "--format", "json")
    assert code == EXIT_BAD_REQUEST
    assert "cloud.aisc.org" in err and "never shipped" in err
    assert json.loads(raw)["remedy"] == "Run `anvilate fetch aisc-shapes --consent` to agree."
    assert list(tmp_path.iterdir()) == []


def test_fetch_with_consent_verifies_caches_and_is_offline_after(tmp_path, monkeypatch):
    from pydantic import TypeAdapter

    import anvilate.cli
    import anvilate.fetch
    from anvilate._cli_output import CliOutput

    calls = []

    def transport(url):
        calls.append(url)
        return b"section table bytes"

    monkeypatch.setattr(anvilate.fetch, "_https_get", transport)
    monkeypatch.setattr(
        anvilate.cli, "_dataset_recipe", lambda _name: _fake_recipe(b"section table bytes")
    )
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path))

    code, raw, err = _run("fetch", "aisc-shapes", "--consent", "--format", "json")
    assert code == EXIT_OK and err == ""
    payload = json.loads(raw)
    TypeAdapter(CliOutput).validate_python(payload)
    assert payload["fetched"] is True and calls == ["https://publisher.example/fake-shapes.xlsx"]
    assert Path(payload["path"]).read_bytes() == b"section table bytes"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", payload["provenance"]["retrieved"])
    assert "not redistributable" in payload["attribution"]

    code, text, _ = _run("fetch", "aisc-shapes", "--consent")
    assert code == EXIT_OK and "already cached" in text and len(calls) == 1


def test_fetch_refuses_a_payload_that_is_not_the_published_one(tmp_path, monkeypatch):
    import anvilate.cli
    import anvilate.fetch

    monkeypatch.setattr(anvilate.fetch, "_https_get", lambda _url: b"a different file")
    monkeypatch.setattr(anvilate.cli, "_dataset_recipe", lambda _name: _fake_recipe(b"expected"))
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path))
    code, _raw, err = _run("fetch", "aisc-shapes", "--consent")
    assert code == EXIT_FAILED and "anvilate fetch: aisc-shapes:" in err
    assert list(tmp_path.glob("fake-shapes*")) == []


def test_fetch_consent_without_a_dataset_is_refused_not_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path))
    code, _out, err = _run("fetch", "--consent")
    assert code == EXIT_BAD_REQUEST and "aisc-shapes" in err and "none was named" in err


def test_fetch_lists_a_cache_it_cannot_vouch_for_as_unreadable(tmp_path, monkeypatch):
    """A payload with no provenance sidecar is not "cached": nothing can say what it is."""
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path))
    (tmp_path / "aisc-shapes-database-v16.0.xlsx").write_bytes(b"not the workbook")
    code, raw, _err = _run("fetch", "--format", "json")
    assert code == EXIT_OK
    (row,) = [r for r in json.loads(raw)["datasets"] if r["dataset"] == "aisc-shapes"]
    assert row["state"] == "unreadable" and "provenance" in row["problem"]
    code, text, _err = _run("fetch")
    assert "aisc-shapes: unreadable" in text and "problem:" in text


def test_fetch_names_the_cache_when_the_cache_is_what_failed(tmp_path, monkeypatch):
    """A cache root that is a file failed after the download and was reported as one."""
    import anvilate.cli
    import anvilate.fetch

    not_a_directory = tmp_path / "cache"
    not_a_directory.write_text("", encoding="utf-8")
    monkeypatch.setattr(anvilate.fetch, "_https_get", lambda _url: b"bytes")
    monkeypatch.setattr(anvilate.cli, "_dataset_recipe", lambda _name: _fake_recipe(b"bytes"))
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(not_a_directory))
    code, _out, err = _run("fetch", "aisc-shapes", "--consent")
    assert code == EXIT_FAILED
    assert f"into the cache at {not_a_directory}" in err and "ANVILATE_DATA_HOME" in err
    assert "could not download" not in err

    def unreachable(url):
        raise OSError(f"no route to {url}")

    monkeypatch.setattr(anvilate.fetch, "_https_get", unreachable)
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path / "fresh"))
    code, _out, err = _run("fetch", "aisc-shapes", "--consent")
    assert code == EXIT_FAILED and "could not download aisc-shapes" in err


def test_every_dataset_recipe_in_the_package_can_be_fetched_from_the_shell():
    """A recipe with no `anvilate fetch` name is data a user can only consent to in Python."""
    import ast

    from anvilate.cli import _DATASETS, _dataset_recipe
    from conftest import parsed_source

    package = Path(__file__).resolve().parents[1] / "src" / "anvilate"
    declared = set()
    for path in package.rglob("*.py"):
        module = "anvilate." + ".".join(path.relative_to(package).with_suffix("").parts)
        for node in parsed_source(path).body:
            if (
                isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Call)
                and getattr(node.value.func, "id", None) == "DatasetRecipe"
            ):
                declared |= {(module, target.id) for target in node.targets}
    assert len(declared) >= 2
    assert declared == set(_DATASETS.values())
    for name in _DATASETS:
        assert _dataset_recipe(name).sha256


def test_an_unfetched_aisc_shape_names_a_command_the_user_can_run(tmp_path, monkeypatch):
    import anvilate.fetch
    from anvilate.standards.profiles import AiscProfileDataRequired, resolve_profile

    def no_network(url):
        raise AssertionError(f"the test reached the network for {url}")

    monkeypatch.setattr(anvilate.fetch, "_https_get", no_network)
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path))
    with pytest.raises(AiscProfileDataRequired) as refused:
        resolve_profile("W12x26")
    command = re.search(r"`(anvilate fetch [^`]+)`", str(refused.value)).group(1)
    assert command == "anvilate fetch aisc-shapes --consent"
    # The consent is the user's to give, so the test parses the command and withholds it.
    code, _out, err = _run(*command.split()[1:-1])
    assert code == EXIT_BAD_REQUEST and "aisc-shapes is not cached" in err


@pytest.mark.parametrize("command", ["build", "check", "diff", "verify", "export", "interfaces"])
def test_every_backed_command_explains_its_own_exit_code(command):
    """The program help defers to these, so they have to say something."""
    text = _help(command)
    assert "xit" in text, f"{command} --help says nothing about its exit code"
    assert "0" in text


def test_diff_help_says_its_zero_is_not_the_same_zero():
    """The specific confusion this exists to prevent: a reader assuming `diff` exiting 0
    means the part passes."""
    text = _help("diff")
    assert "got WORSE" in text or "got worse" in text
    assert "already failing" in text


def test_the_program_help_names_the_backed_geometry_command():
    text = _help()
    assert "build an audited Design Spec geometry pattern as STEP" in text


def test_the_card_names_the_governing_check(spec_file):
    """The line a reviewer reads first, and the card did not carry it.

    `Scorecard.governing()` has always known which check is closest to (or furthest past)
    its limit — blocking status first, then utilization — and the calculation report prints
    it. The shell printed the entries in the order they were produced and left the reader
    to rank them.
    """
    _code, out, _err = _run("check", str(spec_file))
    assert "governing:" in out
    assert "T1 analytical (not_evaluated)" in out


def test_the_governing_line_is_the_scorecards_own_answer(spec_file, monkeypatch):
    """Not the first entry, and not the worst-looking one: whatever `governing()` returns.

    Blocking status outranks utilization, so a not-evaluated check governs over a passing
    one at 99% — asserted here through the shell, because a rendering that picked the first
    failing entry would agree with the library on most cards and differ on exactly the ones
    the ordering exists for.
    """
    from anvilate import screening
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    tight = ScorecardEntry.from_safety_factor("tight", computed=1.0001, required=1.0)
    blocked = ScorecardEntry(
        name="unrunnable", status=CheckStatus.NOT_EVALUATED, detail="no element type"
    )
    card = Scorecard(entries=(tight, blocked))
    monkeypatch.setattr(screening, "screen_spec", lambda spec: card)

    _code, out, _err = _run("check", str(spec_file))
    assert card.governing() is not None and card.governing().name == "unrunnable"
    assert "governing:     unrunnable (not_evaluated)" in out
    assert "governing:     tight" not in out


def test_a_card_with_nothing_to_govern_says_so(spec_file, monkeypatch):
    """`governing()` is None when nothing blocks and no check carries a safety factor — an
    ordinary card of passing deflection checks, not an error. A missing line and a card with
    nothing to govern must not look the same."""
    from anvilate import screening
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    passing = Scorecard(
        entries=(ScorecardEntry(name="deflection", status=CheckStatus.PASS, detail="clear"),)
    )
    assert passing.governing() is None
    monkeypatch.setattr(screening, "screen_spec", lambda spec: passing)

    code, out, _err = _run("check", str(spec_file))
    assert code == EXIT_OK
    assert "governing:     none" in out
    assert "nothing blocks" in out


def test_every_command_line_the_docs_print_is_one_this_cli_accepts():
    """A shell block is the part of a docs page a reader runs first.

    Nothing held them against the parser, so a renamed command or a dropped flag would ship
    as instructions — and the pages carry 47 invocations, which is the kind of surface that
    drifts a flag at a time. Held by parsing the parser rather than by a list here: a flag
    added to `check` needs no edit, and one removed fails on the page that still tells a
    reader to pass it.

    **The line is parsed, not read token by token.** This walked the words and compared
    each `--flag` against the subcommand's options, which is most of the check and not all
    of it: `anvilate export part.yaml --artifact bogus` and `anvilate check -q part.yaml`
    both passed it, one naming a choice no `--artifact` takes and the other a short option
    nothing publishes. `parse_args` is the same decision the reader's shell will get.
    Nothing here executes a line; argparse only reads it.

    Only ```bash blocks are read. A ```text block prints Anvilate's *output*, which quotes
    command lines back — including the refusals, whose whole point is that they name a flag
    combination the parser accepted and the library then declined.
    """
    import contextlib
    import io
    import re
    import shlex
    from pathlib import Path

    from anvilate.cli import _build_parser

    parser = _build_parser()
    repo = Path(__file__).resolve().parent.parent
    pages = [repo / "README.md", *sorted((repo / "docs").rglob("*.md"))]
    invocations = []
    for page in pages:
        for number, block in enumerate(
            re.findall(r"^```bash\n(.*?)^```", page.read_text(), re.M | re.S)
        ):
            for line in block.splitlines():
                line = re.sub(r"\s+#.*$", "", line.strip().removeprefix("$ ")).rstrip("\\").strip()
                if not line.startswith("anvilate ") or any(c in line for c in "|><$`"):
                    continue  # a pipeline or a substitution is the shell's to read first
                invocations.append((f"{page.name} block {number + 1}", line))

    assert len(invocations) >= 40, f"only {len(invocations)} documented command lines found"
    problems = []
    for where, line in invocations:
        held = io.StringIO()
        try:
            with contextlib.redirect_stderr(held), contextlib.redirect_stdout(held):
                parser.parse_args(shlex.split(line)[1:])
        except SystemExit:
            said = held.getvalue().strip().splitlines()[-1:]
            problems.append(f"{where}: `{line}` → {said}")
        except ValueError as unbalanced:  # a quote the page never closes
            problems.append(f"{where}: `{line}` → {unbalanced}")
    assert not problems, "documented command lines the CLI would refuse:\n  " + "\n  ".join(
        problems
    )


def test_the_card_prints_the_repair_hint_under_a_failing_check():
    """The most actionable thing a failing entry carries, and the shell dropped it.

    Where a design inverse exists the hint is the value that lands exactly on the required
    margin. The calculation report printed it; `anvilate check` printed the failure and left
    the reader to solve the inverse themselves.
    """
    from anvilate.cli import _render
    from anvilate.scorecard import Direction, RepairHint, Scorecard, ScorecardEntry

    hint = RepairHint(
        parameter="thickness", direction=Direction.INCREASE, corrective_value=12.0, unit="mm"
    )
    failing = ScorecardEntry.from_safety_factor(
        "pin bearing", computed=1.0, required=2.0, repair_hint=hint
    )
    passing = ScorecardEntry.from_safety_factor("net tension", computed=2.0, required=2.0)
    rendered = _render("padeye", Scorecard(entries=(failing, passing)))

    assert "→ increase thickness to 12 mm" in rendered
    # One arrow, not two: a passing check carries no hint and must not grow a line.
    assert rendered.count("→") == 1
    # And it sits under its own entry rather than at the end of the card.
    lines = rendered.splitlines()
    assert lines.index("                 → increase thickness to 12 mm") < lines.index(
        "  pass           net tension"
    )


def test_the_card_prints_the_clause_each_check_cites():
    """The clause is what separates this from a spreadsheet, and the shell dropped it.

    `ScorecardEntry.__str__` has always appended `[reference]`; this renderer builds its own
    lines and printed the detail alone, so every cited check read at the shell as an uncited
    one. A check with no clause — a material resolving, a tier gap — grows no line.
    """
    from anvilate.cli import _render
    from anvilate.scorecard import Scorecard, ScorecardEntry

    cited = ScorecardEntry.from_safety_factor("pin bearing", computed=3.0, required=2.0).model_copy(
        update={"reference": "ASME BTH-1 §3-3"}
    )
    uncited = ScorecardEntry.from_safety_factor("net tension", computed=2.5, required=2.0)
    rendered = _render("padeye", Scorecard(entries=(cited, uncited)))

    assert "[ASME BTH-1 §3-3]" in rendered
    assert rendered.count("[ASME BTH-1 §3-3]") == 1, "one clause, on the check that cites it"
    lines = rendered.splitlines()
    assert lines.index("                 [ASME BTH-1 §3-3]") < lines.index(
        "  pass           net tension"
    )


@pytest.mark.parametrize("label", sorted(_hostile_documents()))
def test_the_command_answers_a_hostile_document_rather_than_raising(label, tmp_path):
    """The same corpus as `tests/test_screening.py`, driven through the command.

    The distinction earns itself: that corpus builds a `DesignSpec` in Python and calls
    `screen_spec`, and it missed a crash the command hit on the first try — an alloy the
    database does not carry, named inside `element_params` where a real document names it.
    A screen is not the surface a user runs; this is.
    """
    from anvilate.spec import dump_spec_yaml

    path = tmp_path / "part.yaml"
    path.write_text(dump_spec_yaml(_hostile_documents()[label]), encoding="utf-8")
    code, out, err = _run("check", str(path))
    assert code in (EXIT_FAILED, EXIT_NOT_EVALUATED), f"{label}: exited {code}"
    assert out.strip(), f"{label}: printed no card"
    assert "Traceback" not in out and "Traceback" not in err


def test_diff_reports_the_cards_own_verdict_moving(tmp_path):
    """The regression no per-check comparison can see.

    A revision that renames the element deletes every check *by name* and adds a
    not-evaluated gap in their place. Nothing "moved for the worse" under a name-by-name
    rule, so `diff` exited 0 while the part went from screened to unscreened — and a merge
    gate reading that exit code was told nothing had got worse.

    A different set of checks is still not a worse set; that decision stands. A different
    verdict is a worse verdict, and `Scorecard.status` is defined for exactly this
    comparison.
    """
    from anvilate.spec import dump_spec_yaml
    from test_screening import _lug_spec

    before = tmp_path / "before.yaml"
    after = tmp_path / "after.yaml"
    before.write_text(dump_spec_yaml(_lug_spec()), encoding="utf-8")
    after.write_text(dump_spec_yaml(_lug_spec(element_type="lifting_lugg")), encoding="utf-8")

    code, out, err = _run("diff", str(before), str(after))
    assert "VERDICT  pass → not_evaluated" in out
    assert "the card: pass → not_evaluated" in err
    assert code == EXIT_NOT_EVALUATED

    # And a revision that changes nothing about the verdict still exits 0, or every edit
    # would fail a merge gate.
    same = tmp_path / "same.yaml"
    same.write_text(
        dump_spec_yaml(_lug_spec(description="A lifting padeye, revised.")), encoding="utf-8"
    )
    code, out, _err = _run("diff", str(before), str(same))
    assert code == EXIT_OK
    assert "VERDICT  pass → pass" in out


_MALFORMED_ENVELOPES = {
    "not json at all": "{not json",
    "json that is not an object": "[1, 2, 3]",
    "an object with no envelope fields": "{}",
    "a payload that is not base64": json.dumps(
        {"payload": "!!!", "payloadType": "application/vnd.in-toto+json", "signatures": []}
    ),
    "a payload that is base64 over non-JSON": json.dumps(
        {
            "payload": "Z2FyYmFnZQ==",
            "payloadType": "application/vnd.in-toto+json",
            "signatures": [],
        }
    ),
    "signatures of the wrong type": json.dumps(
        {"payload": "e30=", "payloadType": "x", "signatures": {}}
    ),
    "a null payload": json.dumps({"payload": None, "payloadType": "x", "signatures": []}),
    # The envelope is well-formed and the payload decodes and parses — and is not a
    # statement. Everything above this line is a malformed *envelope*; the corpus stopped
    # there while the premise it is named for is "an envelope arrives from somewhere else",
    # which does not stop at the outer object. `verify_attestation` had already been
    # hardened for a payload of `[1,2,3]` and says so in its own comment, and the shell
    # crashed rendering that report.
    **{
        f"a payload that is a JSON {label}": json.dumps(
            {
                "payload": base64.b64encode(body).decode(),
                "payloadType": "application/vnd.in-toto+json",
                "signatures": [],
            }
        )
        for label, body in {
            "list": b"[1, 2, 3]",
            "string": b'"a statement"',
            "number": b"42",
            "null": b"null",
        }.items()
    },
    "a statement whose subjects are bare strings": json.dumps(
        {
            "payload": base64.b64encode(
                json.dumps(
                    {
                        "_type": "https://in-toto.io/Statement/v1",
                        "subject": ["padeye.dxf", "padeye.step"],
                        "predicateType": "urn:example:some-other-predicate:v1",
                        "predicate": {},
                    }
                ).encode()
            ).decode(),
            "payloadType": "application/vnd.in-toto+json",
            "signatures": [],
        }
    ),
    "a statement whose predicate is a list": json.dumps(
        {
            "payload": base64.b64encode(
                json.dumps(
                    {
                        "_type": "https://in-toto.io/Statement/v1",
                        "subject": [],
                        "predicateType": "urn:example:some-other-predicate:v1",
                        "predicate": [],
                    }
                ).encode()
            ).decode(),
            "payloadType": "application/vnd.in-toto+json",
            "signatures": [],
        }
    ),
}


@pytest.mark.parametrize("label", sorted(_MALFORMED_ENVELOPES))
@pytest.mark.parametrize("fmt", ["text", "json"])
def test_verify_refuses_a_malformed_envelope_rather_than_raising(label, fmt, tmp_path):
    """An envelope arrives from somewhere else. It is untrusted input, and a traceback is
    the one answer this command must not give to it.

    Six of the first seven were already clean refusals. The seventh — a payload that is valid
    base64 over bytes that are not JSON — produced the *right* report, saying the payload is
    not readable JSON, and then raised `JSONDecodeError` on the way to printing it: both
    renderings re-parse the payload to read the attested toolchain, and neither asked whether
    it parsed.

    **The corpus then stopped at the envelope, and the premise it is named for does not.**
    Every case above the divider is a malformed outer object; a payload that decodes, parses,
    and is a JSON *list* is a well-formed envelope carrying something that is not a statement.
    `verify_attestation` was hardened for that one and names it in its own comment, so the
    library reported it correctly — and the shell called `.get` on the list while rendering
    that report and answered with an AttributeError traceback. The guard it had covered the
    exception `statement()` raises and not the value it returns.
    """
    path = tmp_path / "envelope.json"
    path.write_text(_MALFORMED_ENVELOPES[label], encoding="utf-8")
    code, out, err = _run("verify", "--format", fmt, str(path))
    assert code in (EXIT_BAD_REQUEST, EXIT_FAILED, EXIT_NOT_EVALUATED), f"{label}: exit {code}"
    assert (out + err).strip(), f"{label}: said nothing"
    assert "Traceback" not in out and "Traceback" not in err


def test_the_command_table_lists_the_parsers_own_commands_and_flags():
    """The page is a reference, and a reference with a stale table is worse than none.

    A reader had to walk five sections to learn that `check` takes `--format` and `export`
    takes `--artifact`. The table that saves them is held against the parser in both
    directions: a command missing from it, and a flag it claims that does not exist.
    """
    import argparse
    import re
    from pathlib import Path

    from anvilate.cli import _build_parser

    page = (Path(__file__).resolve().parent.parent / "docs" / "headless-cli.md").read_text()
    start = page.index("| Command | Takes | Flags | 0 means |")
    rows = {}
    for line in page[start:].splitlines()[2:]:
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip("|").split("|")]
        rows[cells[0].strip("`")] = set(re.findall(r"`(--[\w-]+)`", cells[2]))

    parser = _build_parser()
    commands = next(
        dict(action.choices)
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    assert set(rows) == set(commands), (
        f"the table lists {sorted(rows)}; the parser has {sorted(commands)}"
    )
    for name, sub in commands.items():
        flags = {
            option
            for action in sub._actions
            for option in action.option_strings
            if option.startswith("--") and option != "--help"
        }
        assert rows[name] == flags, (
            f"{name}: the table says {sorted(rows[name])}, it takes {sorted(flags)}"
        )


def test_the_module_says_how_many_of_its_commands_are_backed():
    """A count in prose, on the module that owns the commands.

    It said "two of the four are backed" while four of five were: `diff` and `verify` had
    landed since somebody wrote it, and nothing compared the sentence to the parser. The
    same words are in `pyproject.toml` beside the console script, which is the first place a
    packager reads.
    """
    import argparse
    import re
    import tomllib

    import anvilate.cli as cli

    parser = cli._build_parser()
    commands = next(
        dict(action.choices)
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    backed = sorted(set(commands) - set(cli._UNBUILT))
    words = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
        "thirteen": 13, "fourteen": 14,
    }  # fmt: skip

    claimed = re.search(r"\*\*(\w+) of the (\w+) are backed today\*\*", cli.__doc__)
    assert claimed is not None, "the module no longer says how many commands are backed"
    # The sentence counts the non-attestation commands; `verify` comes from the
    # attestation capability and is the seventh the next clause names.
    assert words[claimed.group(2).lower()] == len(commands) - 1
    assert words[claimed.group(1).lower()] == len([name for name in backed if name != "verify"])

    packaging = tomllib.loads((_REPO / "pyproject.toml").read_text(encoding="utf-8"))
    assert set(packaging["project"]["scripts"]) == {"anvilate", "anvilate-mcp"}
    comment = (_REPO / "pyproject.toml").read_text(encoding="utf-8")
    stale = re.search(r"# The headless CLI\. (\w+) of its (\w+) commands are backed", comment)
    assert stale is not None, "the pyproject comment no longer states the split"
    assert words[stale.group(1).lower()] == len(backed)
    assert words[stale.group(2).lower()] == len(commands)


def test_show_work_prints_the_worked_calculation_the_json_already_carried():
    """The shell could not show the formula the library had already computed.

    `--format json` has always carried the whole derivation; the text rendering printed a
    safety factor and left a reader at the terminal to open Python to see where it came
    from. This is the same gap the clause, the repair hint and the governing check were
    each found in, and the same fix: print what the calculation report prints, through the
    report's own renderer, so the two cannot drift.
    """
    padeye = Path(__file__).resolve().parent.parent / "examples" / "padeye.spec.yaml"
    plain_code, plain, _err = _run("check", str(padeye))
    worked_code, worked, _err = _run("check", "--show-work", str(padeye))
    assert plain_code == worked_code == EXIT_OK

    # The default is unchanged: a flag that quietly reformats the ordinary output is a
    # flag that broke every script reading it.
    assert "σ_t = P / ((W − d) · t)" not in plain
    for line in plain.splitlines():
        assert line in worked, f"--show-work dropped a line the plain rendering had: {line!r}"

    # The three lines and the glossary, for a check that has them.
    assert "σ_t = P / ((W − d) · t)" in worked
    assert "σ_t = 60.0 kN / ((120.00 mm − 40.00 mm) · 20.00 mm)" in worked
    assert "where:" in worked
    assert "P = 60.0 kN  (magnitude of the lifted load)" in worked

    # And a check with no derivation says so, rather than being left out — a check missing
    # from the listing reads as one whose formula was not worth showing. It used to read
    # `[derivation not rendered]`, which says a formula exists and is being withheld; a
    # resolution check has no formula at all, and the line says both which of the two it is
    # and why.
    assert "material resolution" in worked
    assert "[no formula to render — a lookup, not a calculation: " in worked
    assert "the identifier is looked for in the databases this screen resolves through]" in worked


def test_the_shell_and_the_report_render_one_derivation_through_one_renderer():
    """Two renderings of a derivation are two things to keep in step.

    The shell's block is the report's, indented. Held by comparing the stripped lines, so
    a change to either surface that is not a change to both fails here.
    """
    from anvilate.packs.structural import LiftingLug, screen_lifting_lug
    from anvilate.report import ReportSection
    from anvilate.units import Quantity

    lug = LiftingLug(
        name="padeye",
        width=Quantity.parse("80 mm"),
        hole_diameter=Quantity.parse("25 mm"),
        thickness=Quantity.parse("12 mm"),
        load=Quantity.parse("50 kN"),
        material="ASTM-A36",
    )
    card = screen_lifting_lug(lug, required_safety_factor=2.0)
    from anvilate.cli import _render

    shell = [line.strip() for line in _render("padeye", card, show_work=True).splitlines()]
    for entry in card.entries:
        for line in ReportSection(entry=entry).worked_lines():
            assert line.strip() in shell, line

    # And the flag is what turns it on.
    plain = _render("padeye", card)
    assert "where:" not in plain


def test_check_prints_the_work_in_the_units_the_spec_declares(tmp_path, capsys):
    """A Design Spec states the unit system its reader works in, and `check` ignored it.

    A document saying `units: US` had every worked calculation and every comparison printed
    back to it in millimetres and megapascals — the tool disregarding the one line of the
    document that says what the reader works in, on the surface most people meet first.

    Both directions, because a fix that converted everything would be the same defect with
    the systems swapped.
    """
    source = (Path(__file__).resolve().parent.parent / "examples" / "padeye.spec.yaml").read_text()
    assert "units: {value: SI" in source, "the fixture spec no longer declares SI"

    us = tmp_path / "padeye_us.spec.yaml"
    us.write_text(source.replace("units: {value: SI", "units: {value: US"), encoding="utf-8")
    assert run(["check", str(us), "--show-work"]) == EXIT_OK
    printed = capsys.readouterr().out
    assert "kip" in printed and "ksi" in printed, printed
    assert " mm" not in printed and "MPa" not in printed, printed

    si = tmp_path / "padeye_si.spec.yaml"
    si.write_text(source, encoding="utf-8")
    assert run(["check", str(si), "--show-work"]) == EXIT_OK
    printed = capsys.readouterr().out
    assert " mm" in printed and "MPa" in printed, printed
    assert "kip" not in printed and "ksi" not in printed, printed


def test_a_yaml_syntax_error_is_a_bad_request_with_a_line_number(tmp_path):
    """A tab in the indentation used to be a traceback through `yaml/scanner.py`.

    `yaml.YAMLError` descends from `Exception` and not from `ValueError`, so it fell through
    `_load`'s `(ValueError, TypeError, KeyError)` guard — and `anvilate check` answered one of
    the commonest things to get wrong in a YAML file with a stack trace and exit 1, the code
    that means a part FAILED. Five malformed shapes did it: a tab in the indentation, a tab
    after a colon, a stray tab mid-block, an unclosed bracket and an unbalanced quote.

    The same knowledge was already in this file 140 lines away — the directory scan catches
    `yaml.YAMLError` explicitly — which is what makes this a gap rather than an oversight
    about the exception hierarchy.
    """
    for label, text in (
        ("a tab in the indentation", "name: x\nacceptance:\n\ttiers: [T1_analytical]\n"),
        ("a tab after a colon", "name:\tx\ndescription: d\n"),
        ("an unclosed bracket", "name: x\nacceptance: {tiers: [T1_analytical\n"),
        ("an unbalanced quote", 'name: "x\ndescription: d\n'),
    ):
        path = tmp_path / "spec.yaml"
        path.write_text(text, encoding="utf-8")
        code, out, err = _run("check", str(path))
        assert code == EXIT_BAD_REQUEST, f"{label} answered {code}, not a bad request"
        assert out == ""
        assert "Traceback" not in err, f"{label} still answers with a stack trace"
        assert "not valid YAML" in err, f"{label}: {err!r}"
        # The line number is the whole point: "fix your YAML" without one is not help.
        assert re.search(r"line \d+, column \d+", err), f"{label} names no position: {err!r}"


def test_a_malformed_spec_in_a_searched_directory_is_not_quietly_skipped(tmp_path):
    """A repository sweep must not pass over a part nobody screened.

    `anvilate check specs/` is a merge gate. A file that will not parse cannot be told from
    "some other YAML file" by its keys — parsing is what reveals them — so a broken spec used
    to be reported as `not a Design Spec, skipped` and the run carried on to exit 0. The raw
    text still tells them apart: one that *says* `anvilate_spec` and will not parse is
    somebody's broken spec.
    """
    (tmp_path / "good.yaml").write_text(_SPEC, encoding="utf-8")
    stray = tmp_path / "notes.yaml"
    stray.write_text("unrelated: [\n", encoding="utf-8")  # malformed, and claims nothing

    # A stray malformed file is still just a stray file: skipped, reported, run continues.
    code, out, err = _run("check", str(tmp_path))
    assert code == EXIT_CODES[CheckStatus.NOT_EVALUATED], err
    assert "notes.yaml: not a Design Spec, skipped" in err
    assert "deck_plate" in out

    broken = tmp_path / "broken.yaml"
    broken.write_text('anvilate_spec: "1.3.0"\nname: b\nacceptance:\n\ttiers: [T1_analytical]\n')
    code, out, err = _run("check", str(tmp_path))
    assert code == EXIT_BAD_REQUEST, "a broken spec in the sweep did not stop the run"
    assert "broken.yaml: names anvilate_spec and is not valid YAML" in err
    # The sweep now goes on past it, so the stray file after it is still reported as one;
    # what must not happen is the broken spec itself being described that way.
    assert not [
        line for line in err.splitlines() if "broken.yaml" in line and "not a Design Spec" in line
    ], "the broken spec is still being described as some other YAML file"
    assert "notes.yaml: not a Design Spec, skipped" in err
    assert out == "", "a refused sweep printed a card"


def test_a_key_declared_twice_stops_the_run_rather_than_screening_the_last_one(tmp_path):
    """The silent green this refusal exists to close, at the shell and in a sweep.

    A spec declaring `constraints` twice used to be screened against whichever copy was
    lower in the file, and **exit 0**: the first declaration was in no card, no stderr line
    and no bundle. The run has to stop on it, because the document does not say what its
    author wrote and no verdict computed from it means anything.
    """
    duplicated = _SPEC + "description: A mezzanine deck plate, actually.\n"
    spec = tmp_path / "deck.yaml"
    spec.write_text(duplicated, encoding="utf-8")

    code, out, err = _run("check", str(spec))
    assert code == EXIT_BAD_REQUEST, out
    assert "'description'" in err and "silently discards" in err

    # And in the sweep, where the alternative is worse: the file parses, so it is recognised
    # as a spec and refused by name rather than skipped as "some other YAML file".
    (tmp_path / "good.yaml").write_text(_SPEC, encoding="utf-8")
    code, _out, err = _run("check", str(tmp_path))
    assert code == EXIT_BAD_REQUEST
    assert "not a Design Spec, skipped" not in err


def test_every_documented_invocation_names_a_real_command_and_real_flags():
    """The examples, not just the reference table beside them.

    `test_the_flag_table_is_the_parsers_own` holds the *table* against the parser in both
    directions, which is the right check for a reference. It says nothing about the dozen
    `anvilate …` lines in the prose and the README — a block reading `--formt json` would
    pass it, and a copied command that argparse rejects is worse than a stale table, because
    the reader copied it in good faith.

    Every documented invocation is parsed here, with its placeholder paths swapped for a
    real spec so argparse gets as far as the flags.
    """
    import argparse
    import contextlib
    import io
    import re
    from pathlib import Path

    from anvilate.cli import _build_parser

    root = Path(__file__).resolve().parent.parent
    pages = sorted((root / "docs").rglob("*.md")) + [root / "README.md"]
    invocations: list[tuple[str, str]] = []
    for page in pages:
        for block in re.findall(r"```(?:bash|sh|console)\n(.*?)```", page.read_text(), re.S):
            for raw in block.splitlines():
                line = raw.split("#")[0].split("||")[0].strip().rstrip("\\").strip()
                if line.startswith("anvilate ") and not line.startswith("anvilate-mcp"):
                    invocations.append((page.name, line))
    assert len(invocations) >= 8, f"only {len(invocations)} documented invocations were found"

    parser = _build_parser()
    subcommands = next(
        dict(action.choices)
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    broken: list[str] = []
    for page_name, line in invocations:
        words = line.split()[1:]
        command = words[0] if words else ""
        if command not in subcommands:
            broken.append(f"{page_name}: {line!r} — {command!r} is not a command")
            continue
        # Placeholders stand in for paths the page does not ship; argparse only has to get
        # far enough to accept or reject the *flags*, so any real file will do. Only tokens
        # that LOOK like a path are swapped: substituting every non-flag word turned
        # `--format json` into `--format <a path>`, and the gate reported the page as broken
        # over a mangling of its own making.
        looks_like_a_path = re.compile(r"\.(?:ya?ml|json)$|/$")
        argv = [
            "examples/padeye.spec.yaml" if looks_like_a_path.search(word) else word
            for word in words
        ]
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                parser.parse_args(argv)
        except SystemExit:
            broken.append(f"{page_name}: {line!r} — the parser rejects it")

    assert not broken, (
        "these documented commands do not parse, so a reader who copies one is told it is a "
        "bad request:\n  " + "\n  ".join(broken)
    )


def test_the_run_summary_says_how_much_of_the_run_was_affected(tmp_path):
    """`Scorecard.__str__` argues this one level down and the run summary had the same gap.

    Its docstring: "a reader who sees `scorecard FAIL (2 checks)` knows something failed and
    not which check to fix". `60 specs: FAIL` over a run where 58 passed is the same
    sentence one level up — a reviewer scanning a CI log cannot tell two broken parts from
    sixty, and "60 specs" reads as sixty parts that failed.

    The `N specs: WORST` prefix is unchanged, because `docs/headless-cli.md` documents it and
    a log filter greps for it. The counts come after.
    """
    good = _LUG_SPEC
    for index in range(4):
        (tmp_path / f"p{index}.yaml").write_text(good.replace("padeye", f"p{index}"))
    # One part thinned until it fails.
    (tmp_path / "bad.yaml").write_text(
        good.replace("padeye", "bad").replace(
            "thickness: {magnitude: 20.0, unit: mm}", "thickness: {magnitude: 5.0, unit: mm}"
        )
    )

    code, out, _err = _run("check", str(tmp_path))
    summary = out.strip().splitlines()[-1]
    assert code == EXIT_FAILED
    assert summary.startswith("5 specs: FAIL"), summary
    assert "1 failed" in summary and "4 passed" in summary, summary

    # An all-passing run stays short: no zero counts to read past.
    (tmp_path / "bad.yaml").unlink()
    code, out, _err = _run("check", str(tmp_path))
    clean = out.strip().splitlines()[-1]
    assert code == EXIT_OK
    assert clean == "4 specs: PASS — 4 passed", clean
    assert "failed" not in clean and "not evaluated" not in clean


def test_a_file_that_is_not_utf8_is_a_bad_request_at_every_door(tmp_path):
    """The bytes-to-text boundary, one layer above the YAML syntax error above.

    `load_spec_yaml` catches everything `yaml.safe_load` can raise, and the guard around the
    *read* catches `OSError`. `UnicodeDecodeError` is neither: it descends from `ValueError`
    and is raised by `path.read_text` before any parser sees a character, so it fell through
    both and `anvilate check` answered a non-UTF-8 file with a stack trace through
    `<frozen codecs>` and exit 1 — the code that means a part FAILED. Four doors did it:
    `check` on a file, `check` on a directory, `diff` on either side, and `verify`.

    The commonest way to arrive at one is not a hostile file. It is a spec saved as "Unicode"
    from Notepad, which writes UTF-16 with a byte-order mark, so the refusal names the
    encoding that wrote it and what to re-save it as.
    """
    spec = tmp_path / "good.yaml"
    spec.write_text(_SPEC, encoding="utf-8")

    binary = tmp_path / "binary.yaml"
    binary.write_bytes(b"\x00\xff\xfe not text \x80\x81")
    utf16 = tmp_path / "utf16.yaml"
    utf16.write_bytes(_SPEC.encode("utf-16"))

    for label, argv, named in (
        ("check, binary", ("check", str(binary)), binary),
        ("check, utf-16", ("check", str(utf16)), utf16),
        ("diff, second argument", ("diff", str(spec), str(binary)), binary),
        ("diff, first argument", ("diff", str(binary), str(spec)), binary),
        ("verify", ("verify", str(utf16)), utf16),
    ):
        code, out, err = _run(*argv)
        assert code == EXIT_BAD_REQUEST, f"{label} answered {code}, not a bad request"
        assert out == ""
        assert "Traceback" not in err, f"{label} still answers with a stack trace"
        assert "UTF-8" in err, f"{label} does not say what encoding it wanted: {err!r}"
        # The file, not just the complaint: a sweep names several and "not UTF-8" alone
        # would not say which one.
        assert named.name in err, f"{label} names no file: {err!r}"

    # A byte-order mark is a fact about the file, and saying which encoding wrote it is the
    # difference between a remedy and a riddle.
    _code, _out, err = _run("check", str(utf16))
    assert "UTF-16 (little-endian)" in err, err
    assert "Re-save it as UTF-8" in err, err
    # Without one there is nothing to name, so the offending byte and its offset are.
    _code, _out, err = _run("check", str(binary))
    assert "0xff" in err and "offset 1" in err, err


def test_a_non_utf8_spec_in_a_searched_directory_is_not_quietly_skipped(tmp_path):
    """The same merge-gate hole as the malformed-YAML one, through a different exception.

    The sweep decides "somebody's broken spec" from "a stray file" on whether the raw text
    says `anvilate_spec` — and a file that will not decode has no text to search. Falling
    back to the empty string reports a UTF-16 spec as `not a Design Spec, skipped` and the
    run exits 0 over a part nobody screened. Decoding with `errors="replace"` would not
    answer it either: UTF-16 interleaves a NUL after every ASCII byte, so the token comes
    back as `a?n?v?...`. The claim is looked for in the bytes instead.
    """
    (tmp_path / "good.yaml").write_text(_SPEC, encoding="utf-8")

    # A stray binary file claims nothing: skipped, reported, and the run carries on.
    stray = tmp_path / "thumbnail.yaml"
    stray.write_bytes(b"\x89PNG\r\n\x1a\n\xff\xd8not a document")
    code, out, err = _run("check", str(tmp_path))
    assert code == EXIT_CODES[CheckStatus.NOT_EVALUATED], err
    assert "thumbnail.yaml: not a Design Spec, skipped" in err
    assert "deck_plate" in out
    assert "Traceback" not in err

    # One that says so in UTF-16 is somebody's spec, and stops the run by name.
    (tmp_path / "windows.yaml").write_bytes(_SPEC.encode("utf-16"))
    code, out, err = _run("check", str(tmp_path))
    assert code == EXIT_BAD_REQUEST, "a UTF-16 spec in the sweep did not stop the run"
    assert "windows.yaml: names anvilate_spec and is not valid UTF-8 text" in err
    assert "not a Design Spec, skipped" not in err.split("windows.yaml")[-1], (
        "the UTF-16 spec is still being described as some other YAML file"
    )


def test_every_spec_document_this_repository_ships_is_found_by_a_directory_sweep(tmp_path):
    """Two surfaces disagreed about what a Design Spec is, and one of them is the merge gate.

    A file the caller *names* is a spec if `DesignSpec` validates it, and `anvilate_spec` is
    optional there deliberately: `spec-screening` calls it "a record, not an assertion", so a
    document declaring no version is a current one. The sweep recognised a spec by that key
    alone — so a spec written without it screened when named and came back
    `not a Design Spec, skipped` when found.

    `examples/padeye.spec.yaml` is one, and it is the document the README tells a reader to
    run. `anvilate check examples/` reported it skipped and went on. Worse than the skip is
    what it did to the roll-up: over a directory of a passing spec, a failing spec and an
    unevaluated one, all three written this way, the sweep found one and the run exited 2 —
    a merge gate blocking on 1 would have let a failed part through, and the failure never
    appeared in the output at all.

    So this is held over the repository's own specs, which is where the counterexample was.
    """
    shipped = sorted((_REPO / "examples").rglob("*.spec.yaml"))
    assert shipped, "no shipped spec documents found; this gate has stopped matching"

    code, out, err = _run("check", str(_REPO / "examples"))
    assert "not a Design Spec, skipped" not in err, err
    # The sweep's own count, which is the one thing that says every one of them was screened
    # rather than merely not complained about.
    assert f"{len(shipped)} specs:" in out, (
        f"the sweep screened fewer than the {len(shipped)} specs this repository ships: {out}"
    )
    # And the sweep's roll-up is never better than the worst verdict those specs reach alone.
    from anvilate.cli import _EXIT_SEVERITY

    worst = max(
        (_run("check", str(spec))[0] for spec in shipped),
        key=_EXIT_SEVERITY.index,
    )
    assert code == worst, f"the sweep answered {code}; the specs it swept are worst {worst}"


def test_a_spec_that_declares_no_version_is_screened_by_a_sweep_and_a_stray_file_is_not(
    tmp_path,
):
    """The recognition rule in both directions, on documents built for it.

    The sweep asks the loader now, so the risk moves from missing a spec to claiming a file
    that is not one. `DesignSpec` forbids unknown keys and requires five, so a CI config and a
    lockfile fail it — and a *broken* spec that declares no version is still indistinguishable
    from a stray file, which is the residual the docs state rather than paper over.
    """
    versionless = (_REPO / "examples" / "padeye.spec.yaml").read_text(encoding="utf-8")
    assert "anvilate_spec" not in versionless, (
        "the counterexample now declares a version; pick another versionless spec or this "
        "test no longer exercises the rule it was written for"
    )
    (tmp_path / "part.yaml").write_text(versionless, encoding="utf-8")
    (tmp_path / "ci-config.yaml").write_text(
        "name: ci\non: {push: {branches: [main]}}\n", encoding="utf-8"
    )
    (tmp_path / "lock.yaml").write_text("packages:\n  - name: pyyaml\n", encoding="utf-8")

    code, out, err = _run("check", str(tmp_path))
    assert code == EXIT_OK, err
    assert "padeye" in out
    assert "part.yaml: not a Design Spec, skipped" not in err
    for stray in ("ci-config.yaml", "lock.yaml"):
        assert f"{stray}: not a Design Spec, skipped" in err, f"{stray} was taken for a spec"

    # And a directory of a passing, a failing and an unevaluated spec rolls up to the worst,
    # which is what the sweep could not see when it found only the one declaring a version.
    (tmp_path / "over.yaml").write_text(
        versionless.replace("magnitude: 60.0, unit: kN", "magnitude: 600.0, unit: kN").replace(
            "name: padeye", "name: overloaded", 1
        ),
        encoding="utf-8",
    )
    code, out, err = _run("check", str(tmp_path))
    assert code == EXIT_FAILED, f"a failing spec in the sweep answered {code}: {err}"
    assert "2 specs: FAIL" in out, out


def test_a_file_the_sweep_cannot_read_stops_the_run_rather_than_reading_as_a_stray(tmp_path):
    """The third arm of the same silent green, and the one left behind twice.

    A candidate the sweep cannot open used to become `text = ""` and be reported
    `not a Design Spec, skipped` — so `anvilate check specs/` exited 0 over a part nobody
    screened, and it did so for a spec that *declares* `anvilate_spec`, because the byte probe
    that rescues an undecodable file cannot read an unreadable one either. Two ordinary ways
    to arrive here: a file mode nobody meant to set, and a symlink whose target was deleted.

    The sweep does not know what the file is, so it must not say it is something else. The
    caller asked for every part under the directory, and the answer would not be about all of
    them.
    """
    (tmp_path / "ok.yaml").write_text(_SPEC, encoding="utf-8")

    unreadable = tmp_path / "declared.yaml"
    unreadable.write_text(_SPEC, encoding="utf-8")
    assert "anvilate_spec" in _SPEC, "the point is a file that claims to be a spec"
    unreadable.chmod(0o000)
    try:
        code, out, err = _run("check", str(tmp_path))
    finally:
        unreadable.chmod(0o644)
    assert code == EXIT_BAD_REQUEST, f"an unreadable spec in the sweep answered {code}"
    assert "declared.yaml: could not be read" in err, err
    assert "not a Design Spec" not in err, "an unreadable file is not some other YAML file"
    assert "Permission denied" in err, "the refusal does not say what went wrong"

    # A symlink whose target is gone reads the same way, and is how a spec goes missing.
    (tmp_path / "declared.yaml").unlink()
    (tmp_path / "dangling.yaml").symlink_to("deleted.yaml")
    code, _out, err = _run("check", str(tmp_path))
    assert code == EXIT_BAD_REQUEST, f"a broken symlink in the sweep answered {code}"
    assert "dangling.yaml: could not be read" in err, err
    assert "No such file or directory" in err, err


def test_a_directory_the_sweep_cannot_enter_is_named_rather_than_yielding_nothing(tmp_path):
    """`rglob` swallows the error, so this one was not even a misdescription — it was silence.

    A specs subdirectory the sweep had no permission to read yielded no candidates and no line
    anywhere in the output, and the run went green over every part in it. From the outside a
    directory that is empty and one that cannot be opened are indistinguishable in the result,
    which is what made this invisible. The sweep does its own walk now so that `onerror` has
    somewhere to report to.
    """
    (tmp_path / "ok.yaml").write_text(_SPEC, encoding="utf-8")
    private = tmp_path / "private"
    private.mkdir()
    (private / "hidden.yaml").write_text(_SPEC, encoding="utf-8")
    private.chmod(0o000)
    try:
        code, out, err = _run("check", str(tmp_path))
    finally:
        private.chmod(0o755)
    assert code == EXIT_BAD_REQUEST, f"an unsearchable directory answered {code}"
    assert "private: could not be searched" in err, err
    assert "hidden.yaml" not in out, "the hidden spec cannot have been screened"
    # Readable again, the part inside is found — the refusal was about access, not about it.
    code, out, _err = _run("check", str(tmp_path))
    assert code != EXIT_BAD_REQUEST
    assert "2 specs:" in out, out


def test_a_self_referential_symlink_in_a_swept_directory_terminates(tmp_path):
    """`latest -> .` is an ordinary thing to find in a versioned directory, and the walk must
    not follow it forever. `rglob` did not follow directory symlinks and neither does this."""
    (tmp_path / "part.yaml").write_text(_SPEC, encoding="utf-8")
    (tmp_path / "latest").symlink_to(tmp_path)
    code, out, err = _run("check", str(tmp_path))
    assert code != EXIT_BAD_REQUEST, err
    # One part, counted once: the same file reached twice is not two parts.
    assert out.startswith("deck_plate: "), out


def test_deleting_a_failing_check_is_not_an_improvement(tmp_path):
    """`anvilate diff` exited 0 — "nothing regressed" — over a change that deleted two
    FAILING checks and left the tier unevaluated.

    The card comparison used `_BLOCKING_ORDER`, which sorts FAIL above NOT_EVALUATED because a
    failure is the thing to look at first. Read as an ordering of badness that makes
    `fail → not_evaluated` an *improvement*. The diff's own rendering printed
    `- padeye net tension: removed (was fail)` three lines above the exit code that
    contradicted it.

    Two ordinary edits do it, and both are what somebody reaches for when a check is in the
    way: delete the `element_type` so no pack screen is selected, or delete the `constraints`
    the checks are judged against. Deleting the thing being checked is *the* way to silence a
    failing gate, so it is the one change a merge gate must never call an improvement.
    """
    padeye = (_REPO / "examples" / "padeye.spec.yaml").read_text(encoding="utf-8")
    failing = padeye.replace("magnitude: 60.0, unit: kN", "magnitude: 600.0, unit: kN")
    before = tmp_path / "before.yaml"
    before.write_text(failing, encoding="utf-8")
    assert _run("check", str(before))[0] == EXIT_FAILED, "the 'before' spec must fail"

    silenced = {
        "the element deleted": re.sub(
            r"element_type: lifting_lug\nelement_params:\n(?:  .*\n)+", "", failing
        ),
        "the constraint deleted": re.sub(r"constraints:.*\n", "", failing),
    }
    for label, text in silenced.items():
        after = tmp_path / "after.yaml"
        after.write_text(text, encoding="utf-8")
        assert _run("check", str(after))[0] == EXIT_NOT_EVALUATED, label

        code, out, err = _run("diff", str(before), str(after))
        assert code == EXIT_NOT_EVALUATED, (
            f"{label}: diff answered {code}; a part that stopped being screened has not "
            f"improved on one that failed"
        )
        assert "the card: fail → not_evaluated" in err, f"{label}: {err!r}"
        # The rendering already said the checks went away; the exit code now agrees with it.
        assert "removed (was fail)" in out, out

    # The genuine improvement still reads as one, so this is not "every change is a regression".
    fixed = tmp_path / "fixed.yaml"
    fixed.write_text(padeye, encoding="utf-8")
    assert _run("diff", str(before), str(fixed))[0] == EXIT_OK, "fail → pass must be exit 0"


def test_no_transition_into_not_evaluated_is_ever_an_improvement():
    """Every ordered pair of statuses, stated as properties rather than as a second copy of
    the rungs — a table of expected answers derived from the code under test pins nothing.

    The last assertion is the scope of the change: exactly one pair moved, and naming it is
    what says this widened the rule by the one case it was written for rather than making
    every edit a regression.
    """
    from anvilate.cli import _BLOCKING_ORDER, _moved_for_the_worse

    statuses = list(CheckStatus)
    assert set(statuses) == set(_BLOCKING_ORDER), (
        "a status outside the blocking order would compare by an index that raises"
    )

    for status in statuses:
        assert not _moved_for_the_worse(status, status), f"{status} did not move at all"

    # Antisymmetric everywhere except one pair, and that exception is the design statement:
    # FAIL and NOT_EVALUATED are not two points on one axis of badness. Going from "it fails"
    # to "we do not know" loses the check; going the other way reveals a failure. Neither is
    # an improvement, so both directions are reported, and a single ordering cannot say that —
    # which is exactly how the blocking order came to be read as one.
    # The pairs where both directions are a regression: one side loses a check that ran or
    # reveals a failure, and neither side is an improvement on the other. Every one of them
    # has a status the check did not run in on at least one side.
    incomparable = {
        frozenset({CheckStatus.FAIL, CheckStatus.NOT_EVALUATED}),
        frozenset({CheckStatus.FAIL, CheckStatus.OUT_OF_DEPTH}),
        frozenset({CheckStatus.OVER_MARGIN, CheckStatus.OUT_OF_DEPTH}),
        frozenset({CheckStatus.WARNING, CheckStatus.OUT_OF_DEPTH}),
        frozenset({CheckStatus.NOT_EVALUATED, CheckStatus.OUT_OF_DEPTH}),
    }
    for was in statuses:
        for now in statuses:
            if was is now:
                continue
            both = _moved_for_the_worse(was, now) and _moved_for_the_worse(now, was)
            assert both == (frozenset({was, now}) in incomparable), (
                f"{was.value} → {now.value}: worse in both directions is only right for the "
                f"pair that is genuinely incomparable"
            )

    # The rule this exists for: losing the check is never an improvement — in either of the
    # two ways a check stops running.
    for stopped in (CheckStatus.NOT_EVALUATED, CheckStatus.OUT_OF_DEPTH):
        for was in statuses:
            if was is stopped:
                continue
            assert _moved_for_the_worse(was, stopped), (
                f"{was.value} → {stopped.value} read as no regression; a check that does not "
                f"run is not a check that passed, deliberately or otherwise"
            )
    for was in statuses:
        if was is CheckStatus.NOT_EVALUATED:
            continue
        assert _moved_for_the_worse(was, CheckStatus.NOT_EVALUATED), (
            f"{was} → not_evaluated read as no regression; a screen that could not run is "
            f"not a screen that passed, and it has not improved on one that failed"
        )

    def by_blocking_order(was, now):
        return _BLOCKING_ORDER.index(now) > _BLOCKING_ORDER.index(was)

    moved = {
        (was.value, now.value)
        for was in statuses
        for now in statuses
        if _moved_for_the_worse(was, now) != by_blocking_order(was, now)
    }
    assert moved == {
        ("fail", "not_evaluated"),
        ("fail", "out_of_depth"),
        ("over_margin", "out_of_depth"),
        ("not_evaluated", "out_of_depth"),
        # A warning deferred deletes a check that ran and flagged something.
        ("warning", "out_of_depth"),
    }, (
        f"this rule differs from the blocking order on {sorted(moved)}; it is meant to differ "
        f"on exactly the transition that deleted a failing check"
    )


def test_a_check_that_keeps_its_name_and_stops_being_evaluated_is_a_regression():
    """The per-check half of the same rule, constructed rather than screened.

    `_regressions` and the card comparison both read `_moved_for_the_worse`, and only the card
    comparison is reachable from a spec today: the two ways to silence a failing check delete
    it by name, and a check that goes `fail → not_evaluated` while *keeping* its name needs a
    screen that can report both under one name, which no pack does yet.

    That makes the per-check line unpinned by the end-to-end case above rather than correct by
    construction — restoring the blocking order there passes every other test in this file. So
    it is exercised directly. A pack that gains such a screen inherits the right answer, and if
    somebody reverts the line this fails.
    """
    from anvilate.cli import _regressions
    from anvilate.scorecard import Scorecard, ScorecardEntry

    def card(*pairs):
        return Scorecard(
            entries=tuple(
                ScorecardEntry(name=name, status=status, detail="d") for name, status in pairs
            )
        )

    before = card(
        ("bolt shear", CheckStatus.FAIL),
        ("weld throat", CheckStatus.PASS),
        ("bearing", CheckStatus.FAIL),
    )
    after = card(
        ("bolt shear", CheckStatus.NOT_EVALUATED),  # the check was silenced, not fixed
        ("weld throat", CheckStatus.PASS),  # unchanged
        ("bearing", CheckStatus.PASS),  # genuinely fixed
    )
    moved = _regressions(before, after)
    assert [name for name, _was, _now in moved] == ["bolt shear"], moved
    assert moved[0][1:] == (CheckStatus.FAIL, CheckStatus.NOT_EVALUATED)

    # And the reverse is reported too, because the two are incomparable rather than ordered.
    # ("bearing" comes along for the ride: pass → fail is a regression by any reading.)
    moved_back = {name: (was, now) for name, was, now in _regressions(after, before)}
    assert moved_back["bolt shear"] == (CheckStatus.NOT_EVALUATED, CheckStatus.FAIL)
    assert set(moved_back) == {"bolt shear", "bearing"}, moved_back


def test_a_directory_given_to_a_command_that_takes_a_file_says_which_command_takes_one(
    tmp_path,
):
    """`[Errno 21] Is a directory: 'specs'` is true and useless.

    It names the path and says nothing to act on — least of all the thing that would explain
    the mistake, which is that `check` and `export` *do* search a directory and `diff` and
    `verify` do not. Somebody hands a directory to `diff` because they learned it works for
    `check`, so the refusal names the asymmetry.
    """
    directory = tmp_path / "specs"
    directory.mkdir()
    spec = tmp_path / "part.yaml"
    spec.write_text(_SPEC, encoding="utf-8")
    (directory / "part.yaml").write_text(_SPEC, encoding="utf-8")

    for label, argv in (
        ("diff, first argument", ("diff", str(directory), str(spec))),
        ("diff, second argument", ("diff", str(spec), str(directory))),
        ("verify", ("verify", str(directory))),
    ):
        code, out, err = _run(*argv)
        assert code == EXIT_BAD_REQUEST, label
        assert out == ""
        assert "is a directory" in err, f"{label}: {err!r}"
        assert "Errno" not in err, f"{label} still leaks an errno: {err!r}"
        # The way out, which is the half an errno cannot carry.
        for searching in ("anvilate check", "anvilate export"):
            assert searching in err, f"{label} does not name {searching}: {err!r}"

    # And the commands it names really do take one, or the advice sends the reader in circles.
    for command in ("check", "export"):
        code, out, err = _run(command, str(directory))
        assert code != EXIT_BAD_REQUEST, f"{command} was named as taking a directory: {err}"
        assert "deck_plate" in out, out


def test_an_empty_search_is_still_a_bad_request(tmp_path):
    """The sweep does its own walk now, and "nothing found, nothing failed, exit 0" is the
    silent green the directory form exists to avoid — so the empty case is checked where the
    walk was replaced rather than assumed to have survived it."""
    (tmp_path / "deeper").mkdir()
    code, out, err = _run("check", str(tmp_path))
    assert code == EXIT_BAD_REQUEST, "an empty search read as a pass"
    assert "no Design Spec found" in err


def test_a_validation_refusal_reads_as_a_sentence_and_not_as_a_pydantic_error():
    """Every refusal this library composes with care reached the shell wearing two warts.

    `anvilate check: : Value error, description is 5,000 characters`. The doubled colon is an
    **empty location** — a rule that holds for the whole document has no field to name, and
    every document-level rule lands there: the finite-number rule, the depth bound, the
    string bound and the collection bound. The `Value error,` is pydantic's label on a
    message the library wrote itself. Neither is something a reader wrote or needs.

    A field-level refusal still names its field, because that is the part a reader acts on.
    """
    import tempfile

    import yaml

    from anvilate.cli import EXIT_BAD_REQUEST, run

    base = yaml.safe_load((_REPO / "examples" / "nema23_bracket.spec.yaml").read_text())
    load_case = base["load_cases"][0]
    cases = {
        # A document-level rule: no field to name, so no location and no leading colon.
        "description is 5,000 characters": ({**base, "description": "A" * 5_000}, ""),
        "load_cases holds 1,100 items": (
            {**base, "load_cases": [{**load_case, "name": f"c{i}"} for i in range(1_100)]},
            "",
        ),
        # A field-level rule keeps its path.
        "this field is 5,000 characters": ({**base, "name": "A" * 5_000}, "name: "),
    }
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "s.spec.yaml"
        for sentence, (document, prefix) in cases.items():
            path.write_text(yaml.safe_dump(document), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            assert run(["check", str(path)], stdout=out, stderr=err) == EXIT_BAD_REQUEST
            line = err.getvalue().strip().splitlines()[0]
            assert line.startswith(f"anvilate check: {prefix}{sentence}"), line
            assert "Value error" not in line, line
            assert ": :" not in line, line


def test_every_surface_that_prints_a_validation_failure_uses_the_one_renderer():
    """Four places rebuilt the same line by hand, which is why all four wore both warts.

    The census is over the source, because the shape that reintroduces them is textual: a
    line that reaches for a validation error's `loc` and its `msg` together is a line
    composing a refusal, and it has to compose it through the one function.

    The floor is the point. The first version of this test looked for `{e['loc']}` — the
    exact spelling of the code it had just replaced — and so, once the replacement was in,
    it swept nothing and passed. A census asserts how many things it found.
    """
    import re

    # A *subscript* of `loc`, which is a line reading an error, rather than the `"loc":` of
    # a line building one — `spec/validate.py` composes its own error dicts and is not a
    # renderer.
    pattern = re.compile(r"""\[["\']loc["\']\]""")
    # A line that also *writes* a `loc` key is building an error rather than rendering one:
    # `SpecValidationError._from_pydantic` carries the path and the sentence forward as data
    # for the surfaces below to render. Keyed on that shape rather than on a line number,
    # which the next edit above it would invalidate.
    builds_one = re.compile(r"""\{\s*["\']loc["\']\s*:""")

    sites, offenders = [], []
    for path in sorted((_REPO / "src" / "anvilate").rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not pattern.search(line) or "msg" not in line:
                continue
            at = f"{path.relative_to(_REPO)}:{number}"
            where = f"{at}: {line.strip()}"
            sites.append(where)
            if "_refusal_line" not in line and not builds_one.search(line):
                offenders.append(where)
    assert len(sites) >= 4, f"the census found only {len(sites)} refusal sites: {sites}"
    assert not offenders, (
        "these build a refusal line by hand rather than through "
        "`anvilate._models._refusal_line`, so they print pydantic's label and a doubled "
        "colon for a document-level rule:\n  " + "\n  ".join(offenders)
    )


def test_the_human_rendering_shows_everything_the_verdict_is_computed_from():
    """A non-pass with nothing on the page saying why is the worst answer a report can give.

    `VerificationReport.status` reads four fields: the signature state, the unchecked
    subjects, the signatures under keys this run did not hold, and the predicate keys this
    verifier does not read. The text rendering showed the first two, so a signed bundle
    stating one unread key printed `NOT_EVALUATED` with every subject checked, nothing
    unchecked and no problem on stderr.

    The property is the one the `__str__` sweep uses: move one field and the rendering has to
    move with it. Written over the model's *own* field list rather than a list here, so a
    sixth field cannot land unrendered — and the two computed ones are covered by the
    baseline, which prints the verdict and `attested` on its first line.
    """
    from anvilate.attestation import SignatureState, VerificationReport
    from anvilate.cli import _render_verification

    baseline = VerificationReport(
        bundle_digest="a" * 64,
        signature_state=SignatureState.SYMMETRIC_VERIFIED,
        predicate_type="urn:anvilate:attestation:screening:v1",
        checked_subjects=("scorecard.json",),
    )
    rendered = _render_verification(baseline, {})
    moved = {
        "bundle_digest": "b" * 64,
        "signature_state": SignatureState.INVALID,
        "predicate_type": "https://example.invalid/other/v1",
        "checked_subjects": ("scorecard.json", "lug.dxf"),
        "unchecked_subjects": ("lug.dxf",),
        "unverified_signatures": ("some-other-keyid",),
        "unread_predicate_keys": ("waivers",),
        "problems": ("something did not match",),
    }
    assert set(moved) == set(VerificationReport.model_fields), (
        "VerificationReport's fields and the ones moved here have diverged: "
        f"unmoved {sorted(set(VerificationReport.model_fields) - set(moved))}"
    )
    for field, value in moved.items():
        other = _render_verification(baseline.model_copy(update={field: value}), {})
        assert other != rendered, f"moving {field} left the rendering identical"

    # And the two that were missing say what they are, not just that something changed.
    with_unread = _render_verification(
        baseline.model_copy(update={"unread_predicate_keys": ("waivers",)}), {}
    )
    assert "unread" in with_unread and "waivers" in with_unread, with_unread
    with_unverified = _render_verification(
        baseline.model_copy(update={"unverified_signatures": ("some-other-keyid",)}), {}
    )
    assert "unverified" in with_unverified, with_unverified
    assert "some-other-keyid" in with_unverified, with_unverified

    # Absent renders too: a run that read everything and one nobody looked at must differ.
    assert "unread      none" in rendered, rendered


#: Leaves of the diff payload that the text rendering does not show, and why each is not a
#: hole. Every other leaf has to move the text when it moves.
_DIFF_LEAVES_THE_TEXT_DOES_NOT_SHOW = {
    "spec.changed": "the count of changed lines; the lines themselves are printed above it",
    "checks.moved[].change": (
        "the classification of the move. `added` and `removed` do change the line; `worse` "
        "and `better` render as `before → after` on the same line, which is the same "
        "information in the form a reader acts on"
    ),
    "geometry.compared": (
        "false for every comparison this build can make, and `reason` says why. The line "
        "exists so the section is never absent"
    ),
    "regression.status": (
        "the exit code is this rendering's carrier for it — see "
        "test_the_exit_code_is_the_regression_the_payload_publishes"
    ),
    "regression.regressed[]": "the checks section lists the same moves, by name",
    "checks.moved[].before": (
        "renders for every kind whose STATUS moved, which is what it is for. On a `margin` "
        "entry it is equal to `after` by construction — the verdict is what held — so the "
        "line prints the status once rather than `pass → pass`"
    ),
    "checks.moved[].margin.worse": (
        "the direction the margin moved, which its own two figures show: a reader reads "
        "`3.33 → 2.00` faster than a word for it. The flag is in the payload because a "
        "merge gate reading the JSON should not have to compare two floats to learn it"
    ),
}


def test_every_leaf_of_the_diff_payload_reaches_the_text_or_is_recorded_as_not_reaching_it():
    """`_render_diff` is a rendering that no `__str__` sweep can see.

    The property is the one that closed the rendering debt: move one value and the rendering
    has to move with it. It was applied to `__str__` bodies, so the renderings that live as
    module functions were never held to it — and `_render_verification` turned out to be
    showing two of the four fields its own verdict is computed from.

    Here it found the header. Two revisions of one spec is what `diff` is *for*, and a spec
    keeps its name across a revision, so the ordinary case read
    `nema23_bracket → nema23_bracket` while the payload had carried both paths all along.

    A leaf that genuinely does not need to render says so above, with the reason and, where
    there is one, the test that carries it instead.
    """
    import copy

    from anvilate.cli import _render_diff

    payload = {
        "before": {"name": "bracket", "path": "v1.spec.yaml"},
        "after": {"name": "bracket", "path": "v2.spec.yaml"},
        "spec": {"lines": ["-    value: 2.0", "+    value: 3.0"], "changed": 1},
        "verdict": {"before": "pass", "after": "fail"},
        "checks": {
            "moved": [
                {
                    "name": "tensile",
                    "change": "worse",
                    "before": "pass",
                    "after": "fail",
                    "detail": "safety factor 1.9 < 2.0",
                    "margin": {"before": 2.4, "after": 1.9, "worse": True},
                },
                # The kind whose verdict held and whose margin moved. Without one of these
                # the sweep never reaches the branch that renders it, and every leaf under
                # it reads as exempt for the wrong reason.
                {
                    "name": "bearing",
                    "change": "margin",
                    "before": "pass",
                    "after": "pass",
                    "detail": "safety factor 2.00 vs required minimum 2.00",
                    "margin": {"before": 3.33, "after": 2.0, "worse": True},
                },
            ],
            "unchanged": 3,
        },
        "geometry": {"compared": False, "reason": "needs two built parts"},
        "regression": {"status": "regressed", "regressed": ["tensile"]},
    }
    baseline = _render_diff(copy.deepcopy(payload))

    def leaves(node, where=""):
        if isinstance(node, dict):
            for key, value in node.items():
                yield from leaves(value, f"{where}.{key}".lstrip("."))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                yield from leaves(value, f"{where}[{index}]")
        else:
            yield where, node

    def replace(document, path, value):
        node = document
        parts = path.replace("[", ".[").split(".")
        for part in parts[:-1]:
            node = node[int(part[1:-1])] if part.startswith("[") else node[part]
        if parts[-1].startswith("["):
            node[int(parts[-1][1:-1])] = value
        else:
            node[parts[-1]] = value

    swept, silent = 0, []
    for path, value in leaves(payload):
        swept += 1
        moved = copy.deepcopy(payload)
        replace(moved, path, "MOVED" if isinstance(value, str) else not value)
        if _render_diff(moved) == baseline:
            silent.append(re.sub(r"\[\d+\]", "[]", path))
    # A floor, because a sweep that walked nothing would report no holes.
    assert swept >= 15, f"the sweep saw only {swept} leaves"
    assert sorted(set(silent)) == sorted(_DIFF_LEAVES_THE_TEXT_DOES_NOT_SHOW), (
        "these leaves do not reach the text rendering and are not recorded as exempt: "
        f"{sorted(set(silent) - set(_DIFF_LEAVES_THE_TEXT_DOES_NOT_SHOW))}; and these are "
        "recorded as exempt but now render: "
        f"{sorted(set(_DIFF_LEAVES_THE_TEXT_DOES_NOT_SHOW) - set(silent))}"
    )


def test_diff_reports_a_margin_that_moved_under_a_verdict_that_did_not(tmp_path):
    """A revision that consumed two thirds of a margin was reported as "3 unchanged".

    `diff` exists to tell an engineer what a revision did. Cutting the padeye's plate from
    20 mm to 12 mm takes its pin bearing from 3.33 to **exactly** its required 2.00 and its
    net tension from 6.67 to 4.00 — and the command answered `no verdict changed` over
    `(3 unchanged)`. Both statements were true about the verdicts and false about the checks.

    The exit code is deliberately untouched. It is a verdict contract a merge gate reads, and
    a margin that moved inside its band has not regressed; making this exit non-zero would
    fail every ordinary revision. It is reported, not graded.
    """
    padeye = Path(__file__).resolve().parent.parent / "examples" / "padeye.spec.yaml"
    before = tmp_path / "before.spec.yaml"
    after = tmp_path / "after.spec.yaml"
    before.write_text(padeye.read_text(encoding="utf-8"), encoding="utf-8")
    after.write_text(
        padeye.read_text(encoding="utf-8").replace("magnitude: 20.0", "magnitude: 12.0"),
        encoding="utf-8",
    )

    code, text, _err = _run("diff", str(before), str(after))
    assert code == EXIT_OK, "a margin that moved inside its band is not a regression"
    assert "3.33 → 2.00" in text and "6.67 → 4.00" in text
    assert "(1 unchanged)" in text, "a check whose margin moved is not an unchanged check"
    assert "no verdict changed" not in text

    json_code, payload, _err = _run("diff", "--format", "json", str(before), str(after))
    assert json_code == EXIT_OK
    document = json.loads(payload)
    by_name = {entry["name"]: entry for entry in document["checks"]["moved"]}
    bearing = by_name["padeye pin bearing"]
    assert bearing["change"] == "margin"
    assert bearing["margin"]["before"] == pytest.approx(10 / 3)
    assert bearing["margin"]["after"] == pytest.approx(2.0)
    assert bearing["margin"]["worse"] is True
    # Not graded: the machine-readable regression contract is unmoved.
    assert bearing["worse"] is False
    assert document["regression"] == {"regressed": False, "status": None}
    assert document["checks"]["unchanged"] == 1

    # Every branch carries the key, which is this document's stated shape rule.
    assert all("margin" in entry for entry in document["checks"]["moved"])


def test_diff_says_nothing_moved_when_nothing_moved(tmp_path):
    """The control the sentence above needs: a revision with no effect still reports none.

    A margin comparison made on raw floats reports a move nobody can see in the figures the
    tool prints. This one is made at the two decimals a safety factor is shown to.
    """
    padeye = Path(__file__).resolve().parent.parent / "examples" / "padeye.spec.yaml"
    before = tmp_path / "before.spec.yaml"
    after = tmp_path / "after.spec.yaml"
    text = padeye.read_text(encoding="utf-8")
    before.write_text(text, encoding="utf-8")
    after.write_text(text.replace("A lifting padeye", "A lifting pad eye"), encoding="utf-8")

    code, rendered, _err = _run("diff", str(before), str(after))
    assert code == EXIT_OK
    assert "no verdict changed and no margin moved" in rendered
    assert "(3 unchanged)" in rendered

    # And the rule itself, at the only place it is testable: two figures that differ in the
    # raw float and not in the two decimals the tool prints. A spec edit cannot produce that
    # pair, so comparing raw floats passes every end-to-end case above while reporting
    # `2.00 → 2.00` to a reader the first time a recomputation jitters a last bit.
    from anvilate.cli import _margin_move
    from anvilate.scorecard import CheckStatus, ScorecardEntry

    def entry(factor: float) -> ScorecardEntry:
        return ScorecardEntry(
            name="bearing", status=CheckStatus.PASS, detail="d", safety_factor=factor
        )

    assert _margin_move(entry(2.0), entry(2.0000001)) is None, "a move nobody can see is not one"
    assert _margin_move(entry(2.0), entry(2.01)) is not None, "a move a reader can see is one"
    # A check that gained or lost its factor entirely moved, and there is no figure for the
    # side that has none.
    gained = _margin_move(entry(2.0), ScorecardEntry(name="b", status=CheckStatus.PASS, detail="d"))
    assert gained is not None and gained["after"] is None and gained["worse"] is True


_MARGINS = """  margins:
    - {label: BTH-1 design factor, kind: code_required, value: 2.0, quantity: padeye tension,
       action: lowers_capacity, origin: "spec: constraints.min_safety_factor",
       authority: "ASME BTH-1-2020 §1-5"}
    - {label: sling angle allowance, kind: contingency_or_growth, value: 1.15,
       quantity: padeye tension, action: raises_demand, origin: "spec: loads",
       authority: "company practice LP-7"}
    - {label: dynamic allowance, kind: contingency_or_growth, value: 1.1,
       quantity: padeye tension, action: raises_demand, origin: "rigging plan RP-3",
       authority: "company practice LP-7"}
"""


def test_check_prints_the_declared_margin_ledger_beside_the_card(tmp_path):
    spec_file = tmp_path / "padeye.yaml"
    spec_file.write_text(_LUG_SPEC + _MARGINS)
    code, out, _err = _run("check", str(spec_file))
    assert code == 0
    # The three declared factors, and the required factor each of the two checks applied.
    assert "margin ledger: 5 entries" in out
    assert "2 x 1.15 x 1.1 = 2.53" in out
    assert "code-required x2, elected x1.265" in out
    assert "possible double count on padeye tension" in out
    assert "padeye net tension at code minimum: 6.67 against x1, passes" in out
    # The ledger informs and never decides: the same card, with or without it.
    plain = tmp_path / "plain.yaml"
    plain.write_text(_LUG_SPEC)
    plain_code, plain_out, _ = _run("check", str(plain))
    assert plain_code == code
    assert "margin ledger" not in plain_out
    assert out.startswith(plain_out.rstrip("\n"))


def test_check_json_carries_the_margin_summary_and_the_applied_factors(tmp_path):
    from anvilate._cli_output import CheckOutput

    declared = tmp_path / "declared.yaml"
    declared.write_text(_LUG_SPEC + _MARGINS)
    plain = tmp_path / "plain.yaml"
    plain.write_text(_LUG_SPEC)
    _code, raw, _err = _run("check", "--format", "json", str(declared), str(plain))
    document = json.loads(raw)
    CheckOutput.model_validate(document)
    by_path = {spec["path"]: spec["margins"] for spec in document["specs"]}
    summary = by_path[str(declared)]
    assert [entry["label"] for entry in summary["entries"]] == [
        "BTH-1 design factor",
        "sling angle allowance",
        "dynamic allowance",
        "required safety factor on padeye net tension",
        "required safety factor on padeye pin bearing",
    ]
    stack = next(s for s in summary["stacks"] if s["quantity"] == "padeye tension")
    assert stack["cumulative"] == pytest.approx(2.0 * 1.15 * 1.1, rel=1e-12)
    assert stack["physics_limited"] == pytest.approx(2.0, rel=1e-12)
    assert stack["dominant"] == ["BTH-1 design factor"]
    (double,) = summary["double_counts"]
    assert double["origins"] == ["rigging plan RP-3", "spec: loads"]
    # A document that declares no margins still carries the factors its checks applied: the
    # conservatism is there whether or not anyone wrote it down.
    plain_summary = by_path[str(plain)]
    assert [entry["label"] for entry in plain_summary["entries"]] == [
        "required safety factor on padeye net tension",
        "required safety factor on padeye pin bearing",
    ]
    assert plain_summary["double_counts"] == []


_BARE_SPEC = """
anvilate_spec: "1.3.0"
name: bare
description: A part with almost nothing declared.
units: {value: SI, origin: user_stated}
material: {ref: ASTM-A36}
manufacturing: {process: cnc_milling}
acceptance: {tiers: [T1_analytical, T2_dfm]}
"""


def test_check_prints_the_needs_report_and_the_unevaluated_count(tmp_path):
    spec_file = tmp_path / "bare.yaml"
    spec_file.write_text(_BARE_SPEC)
    code, out, _err = _run("check", str(spec_file))
    assert code != 0  # a card nobody could screen is not a pass
    assert "  not evaluated: 2" in out
    assert "needs 3:" in out
    assert "leverage and not importance" in out
    assert "element_type:" in out and "unblocks 1: T1 analytical" in out
    # The card comes first and the next step after it, in one output.
    assert out.index("bare: NOT_EVALUATED") < out.index("needs 3:")


def test_check_states_a_zero_unevaluated_count_rather_than_staying_silent(tmp_path):
    spec_file = tmp_path / "padeye.yaml"
    spec_file.write_text(_LUG_SPEC)
    _code, out, _err = _run("check", str(spec_file))
    # A complete card says so positively: silence and completeness must not look the same.
    assert "  not evaluated: 0" in out
    assert "needs" not in out


def test_check_json_carries_the_needs_summary(tmp_path):
    from anvilate._cli_output import CheckOutput
    from anvilate.needs import LEVERAGE_IS_NOT_IMPORTANCE

    bare = tmp_path / "bare.yaml"
    bare.write_text(_BARE_SPEC)
    complete = tmp_path / "padeye.yaml"
    complete.write_text(_LUG_SPEC)
    _code, raw, _err = _run("check", "--format", "json", str(bare), str(complete))
    document = json.loads(raw)
    CheckOutput.model_validate(document)
    by_path = {spec["path"]: spec["needs"] for spec in document["specs"]}
    needs = by_path[str(bare)]
    assert needs["not_evaluated"] == 2
    assert needs["ordering"] == LEVERAGE_IS_NOT_IMPORTANCE
    assert [item["declaration"] for item in needs["items"]] == [
        "element_type",
        "element_params",
        "dimensions",
    ]
    assert needs["items"][0]["sources"] == ["user_statement"]
    assert needs["items"][0]["unblocks"] == ["T1 analytical"]
    # Present and empty on a complete card, not absent: the key is the answer either way.
    assert by_path[str(complete)]["items"] == []
    assert by_path[str(complete)]["not_evaluated"] == 0


_BOLTED_SPEC = """
anvilate_spec: "1.3.0"
name: flange_joint
description: A bolted flange joint.
units: {value: SI, origin: user_stated}
material: {ref: ASTM-A36}
manufacturing: {process: sheet_metal}
acceptance: {tiers: [T1_analytical]}
constraints: {min_safety_factor: {value: 2.0, origin: user_stated}}
element_type: bolted_connection
element_params:
  name: flange
  bolt_designation: M12
  bolt_grade: "8.8"
  bolt_count: 4
  shear_load: {magnitude: 20.0, unit: kN}
  plate_thickness: {magnitude: 10.0, unit: mm}
  plate_material: ASTM-A36
"""


def test_check_states_what_nobody_looked_at_beside_the_verdict(tmp_path):
    spec_file = tmp_path / "flange.yaml"
    spec_file.write_text(_BOLTED_SPEC)
    _code, out, _err = _run("check", str(spec_file))
    assert "failure modes: 0 of 1 applicable addressed by a check that ran" in out
    assert "bolt self-loosening: no check; left to transverse vibration (Junker) test" in out
    assert "catalogue is a floor" in out
    # A card the catalogue does not reach carries no paragraph about it.
    plain = tmp_path / "padeye.yaml"
    plain.write_text(_LUG_SPEC)
    _plain_code, plain_out, _ = _run("check", str(plain))
    assert "failure modes" not in plain_out


def test_check_json_carries_the_failure_mode_coverage(tmp_path):
    from anvilate._cli_output import CheckOutput

    spec_file = tmp_path / "flange.yaml"
    spec_file.write_text(_BOLTED_SPEC)
    _code, raw, _err = _run("check", "--format", "json", str(spec_file))
    document = json.loads(raw)
    CheckOutput.model_validate(document)
    modes = document["specs"][0]["failure_modes"]
    assert modes["applicable"] == 1 and modes["catalog_size"] >= 5
    (mode,) = modes["modes"]
    assert mode["id"] == "bolt self-loosening"
    assert mode["state"] == "left_to_a_test"
    assert mode["stage"] == "qualification"
    assert mode["citation"].startswith("Junker")
    assert len(modes["caveats"]) == 2


def _console(arguments: list[str], encoding: str) -> subprocess.CompletedProcess[bytes]:
    """The installed console script's own entry point, on a stream of ``encoding``."""
    source = str(Path(__file__).resolve().parents[1] / "src")
    return subprocess.run(
        [
            sys.executable,
            "-c",
            f"import sys; sys.argv = ['anvilate', *{arguments!r}]; "
            "from anvilate.cli import main; main()",
        ],
        capture_output=True,
        env={**os.environ, "PYTHONPATH": source, "PYTHONIOENCODING": encoding},
        timeout=300,
    )


def test_an_ascii_only_terminal_gets_a_readable_card_not_an_internal_error() -> None:
    """A dumb terminal or `LANG=C` log crashed `check` with exit 5 and printed nothing."""
    spec = str(Path(__file__).resolve().parents[1] / "examples" / "padeye.spec.yaml")
    result = _console(["check", spec], "ascii")
    assert result.returncode == 0, result.stderr
    text = result.stdout.decode("ascii")
    assert "ASME BTH-1 Sec.3-3" in text


def test_an_ascii_only_stream_gets_json_that_decodes_to_the_same_document() -> None:
    spec = str(Path(__file__).resolve().parents[1] / "examples" / "padeye.spec.yaml")
    ascii_run = _console(["check", "--format", "json", spec], "ascii")
    utf8_run = _console(["check", "--format", "json", spec], "utf-8")
    assert ascii_run.returncode == utf8_run.returncode == 0
    ascii_run.stdout.decode("ascii")  # nothing unencodable reached the stream
    assert json.loads(ascii_run.stdout) == json.loads(utf8_run.stdout)


def test_no_command_output_depends_on_colour() -> None:
    """Interaction-quality 7.4: with colour disabled nothing is lost, because there is none.

    The terminal output carries no ANSI escape at all, so a verdict is always its word — the
    report's HTML colours are held to repeating a word by tests/test_report.py.
    """
    import re

    spec = str(Path(__file__).resolve().parents[1] / "examples" / "padeye.spec.yaml")
    escape = re.compile(r"\x1b\[")
    for arguments in (("check", spec), ("check", "--format", "json", spec), ("doctor",)):
        _code, out, err = _run(*arguments)
        assert not escape.search(out) and not escape.search(err), arguments
    _code, out, _ = _run("check", spec)
    assert re.search(r"\b(PASS|FAIL|NOT_EVALUATED|OVER_MARGIN)\b", out)


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def _two_specs(tmp_path: Path) -> Path:
    source = (Path(__file__).resolve().parents[1] / "examples" / "padeye.spec.yaml").read_text()
    for name in ("a.yaml", "b.yaml"):
        (tmp_path / name).write_text(source)
    return tmp_path


def test_a_long_check_reports_progress_on_stderr_and_leaves_stdout_the_result(tmp_path):
    """Interaction-quality 3.4, 7.1: progress for a person watching, stdout still pipes."""
    directory = str(_two_specs(tmp_path))
    watched_out, watched_err = io.StringIO(), _Terminal()
    code = run(["check", directory], stdout=watched_out, stderr=watched_err)
    piped_out, piped_err = io.StringIO(), io.StringIO()
    piped_code = run(["check", directory], stdout=piped_out, stderr=piped_err)
    assert code == piped_code
    assert watched_out.getvalue() == piped_out.getvalue(), "progress leaked into stdout"
    assert "[1/2] screening" in watched_err.getvalue()
    assert "[2/2] screening" in watched_err.getvalue()
    assert "screening" not in piped_err.getvalue(), "progress printed into a pipe"


class _RecordingTerminal(_Terminal):
    """A terminal that keeps every write, so the stream can be read as it arrived."""

    def __init__(self) -> None:
        super().__init__()
        self.writes: list[str] = []

    def write(self, text: str) -> int:
        self.writes.append(text)
        return super().write(text)


_LIVE_STREAMS = Path(__file__).resolve().parent / "live_streams"


def test_the_live_check_stream_never_moves_what_it_already_printed(tmp_path):
    """Presentation-craft 2.1 and 2.2, for the surface that fills while a person watches.

    A sweep's progress is the one CLI output that arrives over time, so it is held to the
    layout rules over a reference corpus: twelve specs, so the count gains a digit.

    - Append-only: no write carries a carriage return, a backspace, an escape sequence or
      any other control but the newline, so nothing already on screen can be overwritten,
      cleared or shifted. Results go to stdout once every spec has resolved, so no card is
      displaced by a later one.
    - Fixed column: every activity starts in the same column, the count padded to the
      width of the total (`[ 9/12]`, `[10/12]`).
    - Acknowledged: the stream, with its timing estimate masked, is the committed copy in
      tests/live_streams/. A change to it fails until accepted with
      `ANVILATE_ACCEPT_RENDERINGS=1`, as the report renderings are.
    """
    source = (Path(__file__).resolve().parents[1] / "examples" / "padeye.spec.yaml").read_text()
    for index in range(1, 13):
        (tmp_path / f"part-{index:02d}.yaml").write_text(source)
    err = _RecordingTerminal()
    out = io.StringIO()
    run(["check", str(tmp_path)], stdout=out, stderr=err)

    stream = "".join(err.writes)
    controls = sorted({repr(c) for c in stream if (ord(c) < 32 and c != "\n") or c == "\x7f"})
    assert controls == [], f"the live stream can move settled content with {controls}"
    lines = stream.splitlines()
    assert len(lines) == 12
    columns = {line.index("] ") for line in lines}
    assert columns == {len("[12/12]") - 1}, lines

    masked = re.sub(
        r" \((?:about \d+ s|under 1 s) left, estimated from \d+ finished specs?\)",
        " (<estimate>)",
        stream,
    )
    masked = masked.replace(str(tmp_path), "<corpus>")
    golden = _LIVE_STREAMS / "check_sweep.txt"
    if os.environ.get("ANVILATE_ACCEPT_RENDERINGS") == "1":
        golden.parent.mkdir(exist_ok=True)
        golden.write_text(masked, encoding="utf-8")
    assert golden.exists(), "no committed copy; accept one with ANVILATE_ACCEPT_RENDERINGS=1"
    assert masked == golden.read_text(encoding="utf-8"), (
        "the live check stream changed. If meant, acknowledge it with "
        "`ANVILATE_ACCEPT_RENDERINGS=1 pytest tests/test_cli.py -k live_check_stream` and "
        "commit tests/live_streams/"
    )


def test_the_completion_script_is_read_off_the_parser_and_completes_in_bash(tmp_path):
    """Interaction-quality 5.3: every command and each command's options, from the parser."""
    import shutil

    from anvilate.cli import _build_parser, completion_script

    parser = _build_parser()
    script = completion_script(parser, "bash")
    (subparsers,) = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    for name, sub in subparsers.choices.items():
        assert f"    {name}) options=" in script, name
        for action in sub._actions:
            for option in action.option_strings:
                assert option in script, (name, option)
    if shutil.which("bash") is None:  # pragma: no cover - every CI image has bash
        pytest.skip("no bash to run the script in")
    path = tmp_path / "anvilate.bash"
    path.write_text(script)
    probe = (
        f"source {path}; "
        'COMP_WORDS=(anvilate ch); COMP_CWORD=1; _anvilate; echo "${COMPREPLY[@]}"; '
        'COMP_WORDS=(anvilate check --fo); COMP_CWORD=2; _anvilate; echo "${COMPREPLY[@]}"'
    )
    result = subprocess.run(["bash", "-c", probe], capture_output=True, text=True, check=True)
    assert result.stdout.split("\n")[:2] == ["check", "--format"]


def test_the_completion_flag_prints_the_script_before_any_command_is_required():
    zsh = _console(["--completion", "zsh"], "utf-8")
    assert zsh.returncode == 0
    assert zsh.stdout.decode().startswith("autoload -U +X bashcompinit && bashcompinit")
    assert b"complete -o filenames -F _anvilate anvilate" in zsh.stdout


def test_a_terminal_gets_lines_wrapped_to_its_width_and_nothing_else_does() -> None:
    """Interaction-quality 3.1: width awareness, for a person reading on a terminal only."""
    from anvilate.cli import _for_the_terminal, _Wrapped

    target = io.StringIO()
    wrapped = _Wrapped(target, 40)
    long_line = (
        "  [PASS] pin bearing: safety factor 2.70 vs required minimum 2.00 [ASME BTH-1 §3-3.3]"
    )
    wrapped.write(long_line + "\nshort line\n")
    wrapped.flush()
    lines = target.getvalue().splitlines()
    assert lines[-1] == "short line"
    body = lines[:-1]
    assert len(body) > 1 and all(len(line) <= 40 for line in body)
    assert body[0].startswith("  [PASS]") and all(rest.startswith("      ") for rest in body[1:])
    assert " ".join(" ".join(body).split()) == " ".join(long_line.split())
    # A pipe, a file and JSON are left as the command wrote them.
    buffer = io.StringIO()
    assert _for_the_terminal(buffer, json_requested=False) is buffer
    terminal = _Terminal()
    assert _for_the_terminal(terminal, json_requested=True) is terminal
    assert isinstance(_for_the_terminal(terminal, json_requested=False), _Wrapped)


def test_a_cancelled_run_is_its_own_outcome_and_says_how_far_it_got(tmp_path, monkeypatch):
    """Interaction quality 1.4: cancelled is not a pass, a failure or an error."""
    import anvilate.screening as screening
    from anvilate.cli import EXIT_CANCELLED, EXIT_CODES, EXIT_INTERNAL_ERROR

    first, second = tmp_path / "a.yaml", tmp_path / "b.yaml"
    first.write_text(_SPEC, encoding="utf-8")
    second.write_text(_SPEC.replace("deck_plate", "other_plate"), encoding="utf-8")
    real = screening.screen_spec
    calls = []

    def interrupted(spec, *args, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(spec.name)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real(spec, *args, **kwargs)

    monkeypatch.setattr(screening, "screen_spec", interrupted)
    code, out, err = _run("check", str(first), str(second))
    assert code == EXIT_CANCELLED
    assert code not in set(EXIT_CODES.values()) | {EXIT_INTERNAL_ERROR}
    assert "cancelled — 1 of 2 specs screened" in err
    assert "nothing was reported as a verdict" in err
    assert out == ""  # no card, no summary line: nothing presented as a result
    calls.clear()
    code, raw, _err = _run("check", "--format", "json", str(first), str(second))
    payload = json.loads(raw)
    assert code == EXIT_CANCELLED
    assert payload["outcome"] == "cancelled" and payload["exit_code"] == 130
    assert payload["completed"] == "1 of 2 specs screened"


def test_every_command_that_sweeps_specs_reports_progress_through_one_helper():
    """Interaction quality 1.2: a loop over the resolved specs calls `_progress`.

    Read from the source, with a floor, so a new sweep that stays silent fails here.
    """
    import ast
    import inspect

    import anvilate.cli as cli

    tree = ast.parse(inspect.getsource(cli))
    sweeping, silent = 0, []
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        loops = [
            loop
            for loop in ast.walk(node)
            if isinstance(loop, ast.For)
            and {"paths", "loaded"} & {n.id for n in ast.walk(loop.iter) if isinstance(n, ast.Name)}
            # Discovery and loading are fast passes over the paths, and `diff` screens exactly
            # the two files it was named; the sweep is the screening of a resolved set.
            and node.name not in {"_resolve", "_candidates", "_load_all", "_diff"}
        ]
        for loop in loops:
            sweeping += 1
            called = {
                c.func.id
                for c in ast.walk(loop)
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
            }
            if "_progress" not in called:
                silent.append(node.name)
    assert sweeping >= 2, f"found only {sweeping} sweeps over specs"
    assert not silent, f"these sweep specs without reporting progress: {silent}"
    assert cli.RESPONSIVENESS_THRESHOLD_SECONDS > 0


def test_progress_names_the_activity_on_a_terminal_and_stays_off_a_pipe(tmp_path, monkeypatch):
    import anvilate.cli as cli

    first, second = tmp_path / "a.yaml", tmp_path / "b.yaml"
    first.write_text(_SPEC, encoding="utf-8")
    second.write_text(_SPEC.replace("deck_plate", "other_plate"), encoding="utf-8")
    _code, _out, piped = _run("export", str(first), str(second))
    assert "assembling the bundle" not in piped
    monkeypatch.setattr(cli, "_is_terminal", lambda _stream: True)
    _code, _out, watched = _run("export", str(first), str(second))
    assert f"[1/2] assembling the bundle for {first}" in watched
    assert f"[2/2] assembling the bundle for {second}" in watched


def test_an_estimate_comes_only_from_finished_work_and_says_so():
    """Interaction quality 1.3: no number before anything finished, and every one labelled."""
    from anvilate.cli import _estimate

    assert _estimate([], 5) == ""
    assert _estimate([2.0, 4.0], 0) == ""
    assert _estimate([2.0, 4.0], 3) == " (about 9 s left, estimated from 2 finished specs)"
    assert _estimate([0.2], 2) == " (under 1 s left, estimated from 1 finished spec)"


def test_a_progress_count_keeps_its_width_as_it_updates():
    """presentation-craft 1.3: the count is padded to the total's width, so the activity
    beside it stays in one column when the count gains a digit."""
    import io

    from anvilate.cli import _progress

    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    err = Terminal()
    for done in (1, 9, 10, 12):
        _progress(err, "screening", done=done, total=12)
    lines = err.getvalue().splitlines()
    assert lines == [
        "[ 1/12] screening",
        "[ 9/12] screening",
        "[10/12] screening",
        "[12/12] screening",
    ]
    assert len({line.index("screening") for line in lines}) == 1


def test_build_writes_3mf_when_the_output_says_so(tmp_path):
    """The suffix picks the format. The file is read back by lib3mf, the reference reader,
    and the JSON result validates against the published contract with `format: 3mf`."""
    pytest.importorskip("build123d")
    lib3mf = pytest.importorskip("lib3mf")
    from pydantic import TypeAdapter

    from anvilate._cli_output import CliOutput

    spec = tmp_path / "base-plate.yaml"
    output = tmp_path / "base-plate.3mf"
    spec.write_text(_BASE_PLATE_SPEC, encoding="utf-8")

    code, raw, err = _run(
        "build", str(spec), "--output", str(output), "--format", "json", "--unvalidated"
    )
    assert code == EXIT_OK and err == ""
    payload = json.loads(raw)
    TypeAdapter(CliOutput).validate_python(payload)
    assert payload["artifact"]["format"] == "3mf"
    assert payload["artifact"]["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert not list(tmp_path.glob(".*.partial")), "a staging file was left beside the output"

    model = lib3mf.get_wrapper().CreateModel()
    reader = model.QueryReader("3mf")
    reader.SetStrictModeActive(True)
    reader.ReadFromBuffer(bytearray(output.read_bytes()))
    assert reader.GetWarningCount() == 0

    code, text, _err = _run(
        "build", str(spec), "--output", str(tmp_path / "again.3mf"), "--unvalidated"
    )
    assert code == EXIT_OK
    assert "  3MF           " in text and "ISO/IEC 25422:2025" in text


def test_build_refuses_a_step_schema_for_a_3mf_output_and_an_unknown_suffix(tmp_path):
    spec = tmp_path / "base-plate.yaml"
    spec.write_text(_BASE_PLATE_SPEC, encoding="utf-8")
    code, _out, err = _run("build", str(spec), "--output", str(tmp_path / "p.3mf"), "--ap214")
    assert code == EXIT_BAD_REQUEST and "--ap214 chooses a STEP schema" in err
    code, _out, err = _run("build", str(spec), "--output", str(tmp_path / "p.stl"))
    assert code == EXIT_BAD_REQUEST and ".step, .stp or .3mf" in err


def test_build_carries_the_documents_tolerances_and_a_tightened_one_moves_the_file(tmp_path):
    """semantic-gdt-layer 2.2 at the front door: the document's geometric_tolerances are
    written as AP242 semantic PMI, and tightening one in the document changes the value an
    independent read of the built file recovers."""
    pytest.importorskip("build123d")
    from test_geometry import _read_semantic_pmi

    tolerances = """
geometric_tolerances:
  - {characteristic: flatness, tolerance: {magnitude: FLAT, unit: mm}, feature: top}
  - {characteristic: perpendicularity, tolerance: {magnitude: 0.1, unit: mm}, feature: north,
     datums: [bottom]}
"""
    recovered = []
    for flatness in ("0.05", "0.02"):
        spec = tmp_path / f"plate-{flatness}.yaml"
        output = tmp_path / f"plate-{flatness}.step"
        spec.write_text(_BASE_PLATE_SPEC + tolerances.replace("FLAT", flatness), encoding="utf-8")
        code, text, err = _run("build", str(spec), "--output", str(output), "--unvalidated")
        assert code == EXIT_OK, err
        assert "  semantic PMI  2 geometric tolerance(s)" in text
        recovered.append(_read_semantic_pmi(output))
    assert recovered[0] == [("Flatness", 0.05, False, []), ("Perpendicularity", 0.1, False, ["A"])]
    assert recovered[1][0] == ("Flatness", 0.02, False, [])

    spec = tmp_path / "plate-0.05.yaml"
    code, _text, err = _run(
        "build", str(spec), "--output", str(tmp_path / "legacy.step"), "--unvalidated", "--ap214"
    )
    assert code == EXIT_BAD_REQUEST and "AP242 construct" in err


def test_a_json_refusal_carries_the_spec_s_own_remedies_not_a_generic_sentence(tmp_path):
    """interaction-quality 2.1: the structured `remedy` a script reads is the refusal's own."""
    import json

    spec = tmp_path / "part.yaml"
    spec.write_text("name: x\nunits: {value: SI, origin: user_stated}\nmaterial: {rf: A}\n")
    code, out, _err = _run("check", str(spec), "--format", "json")
    assert code == 3
    remedy = json.loads(out)["remedy"]
    assert remedy.startswith("Add `description` to the document, for example ")
    assert "Remove `material.rf`, which `material` does not have (did you mean `ref`?)." in remedy
    assert "Correct the check arguments" not in remedy
    # A missing file gets its own remedy, and the stated remedies of one invocation do not
    # leak into the next.
    code, out, _err = _run("check", str(tmp_path / "missing.yaml"), "--format", "json")
    remedy = json.loads(out)["remedy"]
    assert remedy.startswith("Check the path") and "description" not in remedy


def test_a_bare_provenanced_value_is_told_the_line_to_write(tmp_path):
    """`min_safety_factor: 1.5` is the first thing a person writes, and its JSON refusal
    carried the generic sentence although the diagnostic knew the fix. The remedy's line,
    pasted back in, validates."""
    import json
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    # The sample states its own constraints; these cases write theirs in its place.
    base = re.sub(
        r"^constraints: .*\n",
        "",
        (root / "examples" / "base_plate.spec.yaml").read_text(),
        flags=re.M,
    )
    spec = tmp_path / "part.yaml"
    spec.write_text(base + "constraints: {min_safety_factor: 1.5}\n")
    code, out, _err = _run("check", str(spec), "--format", "json")
    assert code == 3
    remedy = json.loads(out)["remedy"]
    assert remedy == (
        "Write `constraints.min_safety_factor` as `{value: 1.5, origin: user_stated}` if you "
        "chose it, or give the origin it came from."
    )
    line = re.search(r"as `(\{.*?\})`", remedy).group(1)
    spec.write_text(base + f"constraints: {{min_safety_factor: {line}}}\n")
    code, out, _err = _run("check", str(spec), "--format", "json")
    assert code != 3, out
    # A string value is quoted, so the line is YAML that reads back as the same string.
    spec.write_text(base.replace("units: {value: SI, origin: user_stated}", "units: SI"))
    code, out, _err = _run("check", str(spec), "--format", "json")
    assert "Write `units` as `{value: 'SI', origin: user_stated}`" in json.loads(out)["remedy"]


def test_a_refusal_in_a_multi_file_run_names_its_file(tmp_path):
    """`anvilate check specs/` refused one of two documents with a remedy to write
    `user_stated`, and nothing said which spec it meant; `diff` did the same for its
    `after`. With more than one file in play, each refusal and remedy names its path."""
    import json
    from pathlib import Path

    base = (
        Path(__file__).resolve().parent.parent / "examples" / "base_plate.spec.yaml"
    ).read_text()
    good = tmp_path / "good.yaml"
    good.write_text(base)
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        re.sub(r"^constraints: .*\n", "", base, flags=re.M)
        + "constraints: {min_safety_factor: {value: 1.5, origin: user}}\n"
    )
    code, out, _err = _run("check", str(tmp_path), "--format", "json")
    assert code == 3
    refusal = json.loads(out)
    assert any(
        line.startswith(f"anvilate check: {bad}: constraints.") for line in refusal["diagnostics"]
    )
    assert refusal["remedy"].startswith(f"In {bad}, write `constraints.min_safety_factor.origin`")
    code, out, _err = _run("diff", str(good), str(bad), "--format", "json")
    assert json.loads(out)["remedy"].startswith(f"In {bad}, write ")
    # One file needs no path: the remedy stays the sentence it was.
    code, out, _err = _run("check", str(bad), "--format", "json")
    assert json.loads(out)["remedy"].startswith("Write `constraints.min_safety_factor.origin`")


def test_an_ordinary_mistake_at_the_shell_gets_its_own_remedy(tmp_path):
    """interaction-quality 2.1 at the CLI: each of these got the generic "correct the
    arguments or input document named in diagnostics", although most diagnostics already
    said what to do. The floor is the list; a new ordinary mistake joins it."""
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    (tmp_path / "empty").mkdir()
    (tmp_path / "utf16.yaml").write_bytes(b"\xff\xfen\x00a\x00m\x00e\x00")
    (tmp_path / "broken.yaml").write_text("x: [\n", encoding="utf-8")
    spec = str(root / "examples" / "base_plate.spec.yaml")
    cases = [
        (("check", str(tmp_path / "missing.yaml")), "Check the path"),
        (("check", spec.replace(".yaml", ".yml")), "did you mean"),
        (("check", str(tmp_path / "empty")), "Point anvilate check at a Design Spec"),
        (("check", str(tmp_path / "utf16.yaml")), "Re-save it as UTF-8"),
        (("check", str(tmp_path / "broken.yaml")), "Fix the YAML at line 2, column 1"),
        (("check",), "Pass spec"),
        (("check", spec, "--units", "parsecs"), "Remove --units parsecs"),
        (("chek", spec), "Use 'check' rather than 'chek'"),
        # A card that does not pass, which the base plate sample now does.
        (
            ("export", str(root / "examples" / "nema23_bracket.spec.yaml"), "--artifact", "qif"),
            "export `--artifact evidence-bundle`",
        ),
    ]
    for arguments, expected in cases:
        _code, out, _err = _run(*arguments, "--format", "json")
        remedy = json.loads(out)["remedy"]
        assert expected in remedy, (arguments, remedy)
        assert not remedy.startswith(("Correct the", "Resolve the")), (arguments, remedy)
        assert ";" not in remedy


@pytest.mark.parametrize("output_format", ["text", "json"])
def test_a_reader_that_stops_early_is_a_broken_pipe_not_a_verdict(output_format):
    """`anvilate check ... | head` closes stdout mid-write. That printed a traceback and
    exited 1 — "a check failed" — in JSON, and "internal error" in text. It exits 141, the
    shell's 128 + SIGPIPE, saying nothing more on stderr than the run already had to.

    The reader is gone before the process starts: reading a few bytes and then closing was a
    race the writer sometimes won outright, since a pipe's buffer can grow past the output."""
    from anvilate.cli import EXIT_BROKEN_PIPE

    specs = [str(path) for path in sorted((_REPO / "examples").glob("*.spec.yaml"))]
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "anvilate.cli", "check", *specs, "--show-work"]
            + ["--format", output_format],
            stdout=write_end,
            stderr=subprocess.PIPE,
            cwd=_REPO,
            env={**os.environ, "PYTHONPATH": str(_REPO / "src")},
            timeout=300,
            check=False,
        )
    finally:
        os.close(write_end)
    stderr = completed.stderr.decode()
    assert completed.returncode == EXIT_BROKEN_PIPE == 141, stderr
    assert "Traceback" not in stderr and "internal error" not in stderr, stderr


def test_the_exit_code_table_is_every_exit_code_the_cli_defines():
    """The table in docs/headless-cli.md is the interface a CI job reads, held against the
    `EXIT_*` constants in both directions: a code the CLI can return that the page does not
    explain, and a row for a code the CLI no longer has."""
    import anvilate.cli as cli

    page = (_REPO / "docs" / "headless-cli.md").read_text(encoding="utf-8")
    start = page.index("| Code | Meaning |")
    documented = set()
    for line in page[start:].splitlines()[2:]:
        if not line.startswith("|"):
            break
        documented.add(int(line.strip("|").split("|")[0]))
    defined = {
        value
        for name, value in vars(cli).items()
        if name.startswith("EXIT_") and isinstance(value, int)
    }
    assert len(defined) >= 9, defined
    assert documented == defined, (
        f"documented but not defined: {sorted(documented - defined)}; "
        f"defined but not documented: {sorted(defined - documented)}"
    )


# --- view: the part sheet ------------------------------------------------------------


def _example(tmp_path: Path, name: str) -> Path:
    source = Path(__file__).resolve().parents[1] / "examples" / f"{name}.spec.yaml"
    target = tmp_path / f"{name}.yaml"
    target.write_text(source.read_text())
    return target


def test_view_writes_one_self_contained_sheet_with_the_part_drawn(tmp_path, monkeypatch):
    """The part and its verdict on one page, from a file and not a server."""
    import webbrowser

    pytest.importorskip("build123d")
    monkeypatch.setattr(webbrowser, "open", lambda *_: pytest.fail("a pipe opened a browser"))
    spec = _example(tmp_path, "base_plate")
    code, out, err = _run("view", str(spec))
    assert code == 0, err
    sheet = (tmp_path / "base_plate.html").read_text()
    assert out.strip().endswith(f"wrote {tmp_path / 'base_plate.html'}")
    assert sheet.count('src="data:image/svg+xml;base64,') == 4
    assert [c for c in ("iso", "front", "top", "right") if f"<figcaption>{c}<" in sheet] == [
        "iso",
        "front",
        "top",
        "right",
    ]
    assert "As built: depth 240 mm, plate thickness 25 mm, width 300 mm" in sheet
    # The verdict comes before the drawings, where a one-page reader looks first.
    verdict = sheet.index('<section class="verdict pass">')
    assert "checks pass; governing check:" in sheet[verdict : sheet.index("</section>", verdict)]
    assert verdict < sheet.index("<h2>Views")
    assert "<script" not in sheet and not re.search(r"(?:src|href)=\"(?!data:)", sheet)


def test_view_says_why_a_part_with_no_geometry_pattern_is_not_drawn(tmp_path):
    spec = _example(tmp_path, "padeye")
    code, _, err = _run("view", str(spec), "--no-open")
    assert code == 0, err
    sheet = (tmp_path / "padeye.html").read_text()
    assert "data:image/svg" not in sheet
    assert "Not drawn: " in sheet and "lifting_lug" in sheet
    assert "padeye pin bearing" in sheet  # the checks are on it anyway


def test_view_refuses_to_overwrite_or_to_write_something_that_is_not_html(tmp_path):
    spec = _example(tmp_path, "padeye")
    (tmp_path / "padeye.html").write_text("someone's page")
    code, _, err = _run("view", str(spec))
    assert code == 3 and "pass --force" in err
    assert (tmp_path / "padeye.html").read_text() == "someone's page"
    assert _run("view", str(spec), "--force")[0] == 0
    code, _, err = _run("view", str(spec), "--output", str(tmp_path / "sheet.pdf"))
    assert code == 3 and "name it .html" in err
    # A spec saved under an .html name is its own default output; --force must not
    # replace the document with the sheet drawn from it.
    disguised = tmp_path / "part.html"
    disguised.write_text(spec.read_text())
    code, _, err = _run("view", str(disguised), "--force")
    assert code == 3 and "is the spec itself" in err
    assert disguised.read_text() == spec.read_text()


def test_view_opens_the_sheet_only_for_a_person_at_a_terminal(tmp_path, monkeypatch):
    import webbrowser

    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    spec = _example(tmp_path, "padeye")
    assert run(["view", str(spec)], stdout=_Terminal(), stderr=io.StringIO()) == 0
    assert opened == [(tmp_path / "padeye.html").resolve().as_uri()]
    opened.clear()
    run(["view", str(spec), "--force", "--no-open"], stdout=_Terminal(), stderr=io.StringIO())
    assert opened == []


def test_view_escapes_a_spec_name_that_is_markup(tmp_path):
    """The sheet's title and heading are the spec's name, which the user wrote."""
    spec = _example(tmp_path, "padeye")
    spec.write_text(spec.read_text().replace("name: padeye", 'name: "</title><script>x</script>"'))
    assert _run("view", str(spec), "--no-open")[0] == 0
    sheet = (tmp_path / "padeye.html").read_text()
    assert "<script" not in sheet
    assert "&lt;/title&gt;&lt;script&gt;x&lt;/script&gt; — part sheet" in sheet


def test_check_under_a_profile_puts_its_required_checks_on_the_card(tmp_path):
    """Industry profiles 3.2/3.3: the header first, every rule the profile changed, and the
    checks it requires for the item class on the card even though nothing triggered them."""
    from anvilate._cli_output import CheckOutput
    from anvilate.industry import SCREENING_NOT_CERTIFICATION

    lug = tmp_path / "padeye.yaml"
    lug.write_text(_LUG_SPEC)
    plain_code, _plain, _ = _run("check", str(lug))
    code, text, _err = _run("check", str(lug), "--profile", "spaceflight",
                            "--item-class", "flight box")  # fmt: skip
    assert text.startswith("screened under Spaceflight hardware 1.0.0")
    assert SCREENING_NOT_CERTIFICATION in text
    assert "required check for flight box: random vibration: SF-VIB-1" in text
    assert "random vibration" in text and "outgassing" in text
    assert plain_code == 0 and code == 2  # the required checks have not run
    _code, raw, _ = _run("check", "--format", "json", str(lug), "--profile", "spaceflight",
                         "--item-class", "flight box")  # fmt: skip
    document = json.loads(raw)
    CheckOutput.model_validate(document)
    assert document["profile"]["urn"] == "urn:anvilate:profile:spaceflight"
    names = [e["name"] for e in document["specs"][0]["scorecard"]["entries"]]
    assert names[-2:] == ["random vibration", "outgassing"]
    _code, raw, _ = _run("check", "--format", "json", str(lug))
    assert json.loads(raw)["profile"] is None


def test_check_layers_a_company_profile_file_and_names_the_relaxation(tmp_path):
    lug = tmp_path / "padeye.yaml"
    lug.write_text(_LUG_SPEC)
    company = tmp_path / "acme.yaml"
    company.write_text(
        "urn: urn:acme:profile:acme-aero\nname: ACME aero\nversion: '2'\n"
        "extends: urn:anvilate:profile:transport-aircraft\n"
        "factors:\n  - {id: ACME-F-1, name: ultimate, value: 1.4, source: ACME ES-12 §4}\n"
    )
    code, text, _err = _run("check", str(lug), "--profile", str(company))
    assert text.startswith("screened under ACME aero 2")
    assert "RELAXED ultimate: 1.4 (ACME ES-12 §4) below 1.5 (14 CFR 25.303" in text


@pytest.mark.parametrize(("argv", "said"), [
    (("--item-class", "flight box"), "--item-class needs --profile"),
    (("--profile", "submarine"), "no shipped profile"),
    (("--profile", "spaceflight", "--item-class", "chassis part"), "not a class"),
])  # fmt: skip
def test_check_refuses_a_profile_it_cannot_apply(tmp_path, argv, said):
    lug = tmp_path / "padeye.yaml"
    lug.write_text(_LUG_SPEC)
    code, _out, err = _run("check", str(lug), *argv)
    assert code == 3 and said in err


def test_doctor_reports_a_missing_optional_capability_and_still_passes(monkeypatch):
    """Guided design journey 3.2/3.3: an extra that is not installed is optional, named with
    the one command that installs it, and does not fail the report; the remedy is the same
    sentence the tool that needs it refuses with."""
    import builtins

    from anvilate.capabilities import install_remedy

    real_import = builtins.__import__

    def without_geometry(name, *args, **kwargs):
        if name == "build123d" or name.startswith("build123d."):
            raise ImportError("No module named 'build123d'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_geometry)
    monkeypatch.setattr("anvilate.capabilities.installed", lambda extra: extra != "ifc")
    code, raw, _error = _run("doctor", "--format", "json")
    payload = json.loads(raw)
    by_name = {check["name"]: check for check in payload["checks"]}
    assert code == EXIT_OK and payload["status"] == "pass"
    kernel = by_name["geometry kernel"]
    assert kernel["status"] == "optional" and "core screens without it" in kernel["detail"]
    assert kernel["remedy"].rstrip(".").lower() == install_remedy("geometry").lower()
    assert by_name["IFC writer"]["status"] == "optional"
    assert "anvilate[ifc]" in by_name["IFC writer"]["remedy"]
    assert by_name["DXF reader and writer"]["status"] == "pass"


def test_check_reads_the_item_class_the_spec_declares(tmp_path):
    """Industry profiles 1.2: a part declares the class it is screened as, so the profile
    needs no flag; a class the profile does not declare is refused, naming the file."""
    lug = tmp_path / "padeye.yaml"
    lug.write_text(_LUG_SPEC + "\nitem_class: flight box\n")
    code, text, _err = _run("check", str(lug), "--profile", "spaceflight")
    assert code == 2 and "random vibration" in text.split("\n\n", 1)[1]
    lug.write_text(_LUG_SPEC + "\nitem_class: chassis part\n")
    code, _text, err = _run("check", str(lug), "--profile", "spaceflight")
    assert code == 3 and "declares item_class 'chassis part'" in err
    plain_code, _out, _ = _run("check", str(lug))  # without a profile the class is inert
    assert plain_code == 0


def test_export_writes_a_review_package_and_a_draft_short_of_every_verdict(tmp_path):
    """Guided design journey 2.1/2.2 at the shell: the same package the MCP export writes."""
    from anvilate._cli_output import ReviewPackageOutput

    lug = tmp_path / "padeye.yaml"
    lug.write_text(_LUG_SPEC)
    folder = tmp_path / "review"
    code, raw, _err = _run("export", str(lug), "--artifact", "review-package", "--output",
                           str(folder), "--format", "json")  # fmt: skip
    assert code == 0
    payload = ReviewPackageOutput.model_validate(json.loads(raw))
    (package,) = payload.packages
    assert not package.draft and package.journey.stage == "review_ready"
    assert sorted(p.name for p in folder.iterdir()) == [
        "padeye.review.bundle.json",
        "padeye.review.dossier.txt",
        "padeye.review.manifest.json",
    ]
    code, _out, err = _run("export", str(lug), "--artifact", "review-package", "--output",
                           str(folder))  # fmt: skip
    assert code == 3 and "--force" in err  # a written package is not overwritten silently
    bare = tmp_path / "bare.yaml"
    bare.write_text(_BARE_SPEC)
    code, _out, err = _run("export", str(bare), "--artifact", "review-package", "--output",
                           str(folder))  # fmt: skip
    assert code == 3 and "ask for a draft" in err
    code, text, _err = _run("export", str(bare), "--artifact", "review-package", "--output",
                            str(folder), "--draft")  # fmt: skip
    assert code == 0 and text.startswith("wrote a draft review package")
    assert any(".draft." in p.name for p in folder.iterdir())
    code, _out, err = _run("export", str(lug), "--draft")
    assert code == 3 and "--draft marks a review package" in err


def _study_files(tmp_path, *, low=8, high=30, **extra):
    lug = tmp_path / "padeye.yaml"
    lug.write_text(_LUG_SPEC)
    import yaml

    document = {"anvilate_study": 1, "spec": "padeye.yaml", "name": "lighter lug",
                "objective": "element_params.thickness", "seed": 7, "evaluations": 40,
                "population": 8,
                "variables": [{"name": "element_params.thickness", "low": low, "high": high}],
                **extra}  # fmt: skip
    study = tmp_path / "lug.study.yaml"
    study.write_text(yaml.safe_dump(document))
    return lug, study


def test_study_searches_the_spec_and_proposes_an_edit_without_making_it(tmp_path):
    """Design optimization 2.3, at the shell: the candidates are screened by `check`'s own
    checks, the result is the best found under the budget, and the spec is not changed."""
    from anvilate._cli_output import StudyOutput

    lug, study = _study_files(tmp_path)
    before = lug.read_text()
    code, raw, _err = _run("study", str(study), "--format", "json", "--output",
                           str(tmp_path / "out"))  # fmt: skip
    assert code == 0 and lug.read_text() == before
    payload = StudyOutput.model_validate(json.loads(raw))
    assert payload.best is not None and payload.evaluations == 40
    (change,) = payload.changes
    assert change.path == "element_params.thickness" and change.to < change.from_
    assert "optimal" not in payload.label.lower()
    record = json.loads((tmp_path / "out" / "lighter-lug.study-record.json").read_text())
    assert len(record["points"]) >= 40
    code, text, _ = _run("study", str(study))
    assert "proposes element_params.thickness: 20 ->" in text


def test_a_sweep_from_the_shell_says_it_covered_its_grid(tmp_path):
    """The claim reaches all three surfaces: the printed label, the summary, and this JSON.

    `confirmed` is a field here, so `exhaustive` is too: a document whose reader has to
    parse one claim out of a prose label while the other sits in a field beside it is a
    claim half its consumers cannot act on.
    """
    from anvilate._cli_output import StudyOutput

    _lug, study = _study_files(tmp_path, low=8, high=30, strategy="sweep", evaluations=40,
                              variables=[{"name": "element_params.thickness", "low": 8,
                                          "high": 30, "step": 2}])  # fmt: skip
    code, raw, _err = _run("study", str(study), "--format", "json")
    assert code == 0
    payload = StudyOutput.model_validate(json.loads(raw))
    assert payload.exhaustive is True and payload.evaluations == 12
    assert "the whole declared grid was evaluated" in payload.label
    code, text, _err = _run("study", str(study))
    assert code == 0 and "the whole declared grid was evaluated" in text


def test_study_with_no_feasible_design_exits_one(tmp_path):
    _lug, study = _study_files(tmp_path, low=1, high=2)
    code, text, _err = _run("study", str(study))
    assert code == 1 and "no feasible design found in 40 evaluations" in text


@pytest.mark.parametrize(("extra", "said"), [
    ({"objective": "element_params.width"}, "names none of the variables"),
    ({"variables": [{"name": "element_params.flange", "low": 1, "high": 2}],
      "objective": "element_params.flange"}, "holds no value"),
    ({"spec": "missing.yaml"}, "No such file"),
    ({"colour": "red"}, "does not know"),
])  # fmt: skip
def test_study_refuses_a_document_it_cannot_run(tmp_path, extra, said):
    _lug, study = _study_files(tmp_path, **extra)
    code, _out, err = _run("study", str(study))
    assert code == 3 and said in err


_REPO = Path(__file__).resolve().parents[1]

#: An `anvilate <word>` in the source that is not a command and is not meant to be one.
#: Five entries, each because the sentence around it is English or a deliberate example.
_NOT_A_COMMAND = {
    "anvilate": "`complete -o filenames -F _anvilate anvilate`, the completion script's own line",
    "at": "'without importing anvilate at all'",
    "contract": "'is not a published anvilate contract'",
    "frobnicate": "the docstring's own example of a command that does not exist",
    "rather": "'the anvilate rather than the ...' -- English, not a call",
    "review": "the review manifest's own `package` field: what the document IS, named in "
    "English, not a command to run",
}


def _cli_parser() -> argparse.ArgumentParser:
    from anvilate.cli import _build_parser

    return _build_parser()


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    (action,) = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    return dict(action.choices)


def test_every_command_the_library_names_in_a_message_exists_with_the_flags_it_uses():
    """What the library tells a user to type has to be typeable.

    Shape only: the subcommand, and each `--flag` against that subcommand's own options.
    Not the positionals -- half of these are prose naming a command (``run `anvilate
    check` on it``) and leaving the file to the reader -- and not a `{placeholder}`, which
    is filled in before anyone sees it.

    It found `anvilate --format json`, written in the contract for every `--format json`
    result: `--format` belongs to the subcommands, so the one line in the library that
    named the flag without one named a call that cannot be made.
    """
    parser = _cli_parser()
    subcommands = _subcommands(parser)
    top = {option for action in parser._actions for option in action.option_strings}
    quoted = re.compile(r"`(anvilate [^`]+)`")
    word = re.compile(r"anvilate (-{1,2}[a-z][\w-]*|[a-z][a-z-]*)\b")
    wrong, seen = [], set()
    for path in sorted((_REPO / "src" / "anvilate").rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            where = f"{path.relative_to(_REPO)}:{number}"
            for first in word.findall(line):
                if first in subcommands or first in top:
                    continue
                if first in _NOT_A_COMMAND:
                    seen.add(first)
                    continue
                wrong.append(f"{where}: `anvilate {first}` names no command or option")
            for command in quoted.findall(line):
                if any(character in command for character in "|><$"):
                    continue  # a shell line, not one call: `anvilate check p.yaml || [ $? -eq 2 ]`
                words = command.split()[1:]
                if not words or words[0].startswith(("{", "<")):
                    continue
                name = words[0]
                if name not in subcommands:
                    continue  # the first word is held above; a placeholder is nobody's call
                options = {o for a in subcommands[name]._actions for o in a.option_strings}
                for used in words[1:]:
                    bare = used.split("=")[0]
                    if not bare.startswith("-") or "{" in bare:
                        continue
                    if bare not in options:
                        wrong.append(f"{where}: `{command}` -> {name} has no {bare}")
    assert not wrong, "\n".join(wrong)
    assert seen == set(_NOT_A_COMMAND), (
        "these are listed as English rather than commands, and the source no longer says "
        f"them: {sorted(set(_NOT_A_COMMAND) - seen)}"
    )


def test_the_cli_pages_flag_table_names_every_flag_each_command_takes_and_no_other():
    """`docs/headless-cli.md` opens with a row per command and its flags.

    It is right today and nothing held it, which is the whole of the risk: a flag added to
    `check` or dropped from `export` leaves a table that still reads plausibly. Both
    directions, because "every flag listed is real" is half a gate — the half that passes
    while the page quietly omits the flag a reader came for.

    `--help` is left out of the rows deliberately; every command takes it.
    """
    import argparse
    import re
    from pathlib import Path

    from anvilate.cli import _build_parser

    parser = _build_parser()
    (action,) = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    commands = dict(action.choices)
    page = (Path(__file__).resolve().parent.parent / "docs" / "headless-cli.md").read_text()
    rows = {
        name: flags
        for name, _takes, flags, _means in re.findall(
            r"^\| `([a-z]+)` \| (.*?) \| (.*?) \| (.*?) \|$", page, re.M
        )
    }
    assert set(rows) == set(commands), (
        f"the table and the parser name different commands: {sorted(set(rows) ^ set(commands))}"
    )
    wrong = []
    for name, flags in rows.items():
        listed = set(re.findall(r"`(--[\w-]+)`", flags))
        real = {
            option
            for a in commands[name]._actions
            for option in a.option_strings
            if option.startswith("--") and option != "--help"
        }
        if listed - real:
            wrong.append(f"{name}: the table names {sorted(listed - real)}, which it does not take")
        if real - listed:
            wrong.append(f"{name}: {sorted(real - listed)} is taken and not in the table")
    assert not wrong, "\n".join(wrong)


def test_a_study_a_person_interrupts_reports_the_best_it_reached(tmp_path, monkeypatch):
    """Design optimization 2.3: the Ctrl-C half.

    A search that let the interrupt out of the evaluator would lose every point it had
    evaluated, which for a long study is the whole run. The first signal is a request to
    stop, the run ends with the best design it reached, and three things say it did not
    finish: the exit code, the `interrupted` field and the label.
    """
    import signal

    from anvilate._cli_output import StudyOutput

    _lug, study = _study_files(tmp_path)
    delivered = {"count": 0}
    installed: list[object] = []
    real = signal.signal

    def deliver(number, handler):
        """Stand in for the terminal: raise SIGINT once, as soon as `study` is listening."""
        previous = real(number, handler)
        if number == signal.SIGINT:
            installed.append(handler)
        if number == signal.SIGINT and callable(handler) and not delivered["count"]:
            delivered["count"] += 1
            handler(number, None)
            # What the handler itself did, before the search resumed and long before the
            # command returned and restored anything in a `finally`.
            delivered["restored"] = installed[1:]
        return previous

    monkeypatch.setattr(signal, "signal", deliver)
    code, raw, err = _run("study", str(study), "--format", "json")
    assert delivered["count"] == 1, "the command never installed an interrupt handler"
    # The handler puts the previous one back as soon as it has set the flag -- inside the
    # handler, not in the command's own `finally` -- so a SECOND Ctrl-C from someone who
    # means it now interrupts rather than being swallowed while the search winds down.
    assert delivered.get("restored"), (
        "the interrupt handler stayed installed after firing: a second Ctrl-C would be "
        "swallowed too, for as long as the current batch takes"
    )
    assert delivered["restored"][0] is not installed[0]
    assert code == 130
    payload = StudyOutput.model_validate(json.loads(raw))
    assert payload.interrupted is True
    assert "stopped because the caller asked it to" in payload.label
    # The work is reported, not thrown away: fewer evaluations than the budget of 40, and
    # the best design found among them.
    assert 0 < payload.evaluations < 40
    assert payload.best is not None
    assert "cancelled" not in err.lower(), (
        "an interrupted study is a result, not the cancelled document: it has a best design"
    )


def test_a_study_nobody_interrupts_says_so_in_the_same_field(tmp_path):
    """The field is not decoration: the ordinary run sets it False and exits 0."""
    from anvilate._cli_output import StudyOutput

    _lug, study = _study_files(tmp_path)
    code, raw, _err = _run("study", str(study), "--format", "json")
    payload = StudyOutput.model_validate(json.loads(raw))
    assert code == 0 and payload.interrupted is False
    assert "stopped because the caller asked it to" not in payload.label


def _ascii_stream() -> io.TextIOWrapper:
    """A stream that can encode nothing but ASCII, with the library's handler installed."""
    return io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="anvilate-ascii")


def test_every_character_the_library_renders_has_an_ascii_spelling():
    """The fallback table, held against the characters the library actually prints.

    `_ASCII_SPELLINGS` is a hand-written table, and its own comment says what it is for:
    "Spellings a reader understands, not `?`". Nothing held it against the text this package
    emits, and it had grown out of step with it. The population here is the library's own
    rendered output -- the committed renderings under `docs/api`, which the audit tools
    generate from the package -- and not a scan of source literals, most of which live in
    docstrings that never reach a stream.

    What that population caught, before this gate existed: `MPa⁰⋅⁵` is a unit this library
    prints and every character of it was unmapped, so `LANG=C` got `MPa??5`. ACI's `f′c`
    printed as `f?c`. The Eurocode factor `χ_LT` printed as `?_LT`. And a GD&T refusal that
    reads "drop the Ø" printed as "drop the ?", which is a refusal that cannot name the
    character it is asking the caller to remove.
    """
    renderings = sorted((_REPO / "docs" / "api").glob("*.txt"))
    assert len(renderings) >= 25, f"the rendering corpus has shrunk to {len(renderings)}"

    emitted = {
        char for path in renderings for char in path.read_text(encoding="utf-8") if ord(char) > 127
    }

    # The renderings are not the whole surface: `θ` reaches a card from a screen and appears
    # in no rendering at all, so a corpus of files alone would have missed the character that
    # sent me looking here. Both streams, because a refusal is printed on stderr.
    specs = sorted((_REPO / "examples").glob("*.yaml"))
    assert specs, "no example specs: this gate has lost half its population"
    for spec in specs:
        for argv in (("check", str(spec)), ("check", "--format", "json", str(spec))):
            _code, out, err = _run(*argv)
            emitted |= {char for char in out + err if ord(char) > 127}

    assert len(emitted) >= 20, (
        f"only {len(emitted)} non-ASCII characters found in the renderings and the example "
        "runs, so this gate is no longer reading the output it claims to"
    )

    stream = _ascii_stream()
    stream.write("".join(sorted(emitted)))
    stream.flush()
    spelled = stream.buffer.getvalue().decode("ascii")
    assert "?" not in spelled, (
        "these characters appear in the library's rendered output and have no ASCII "
        "spelling, so a reader on an ASCII stream gets `?`: "
        + ", ".join(
            f"{char!r} (U+{ord(char):04X})" for char in sorted(emitted) if "?" in _spelled(char)
        )
    )


def test_an_exponent_and_an_index_are_spelled_as_one_run():
    """Per-character spelling would turn a unit into a product.

    `MPa⁰⋅⁵` is `MPa^0.5`. Spelled one character at a time it is `MPa^0*5`, which reads as a
    multiplication, and the doctrine here is that a misleading rendering is worse than a
    missing one. The dot operator is the character that forces the distinction: inside an
    exponent it is a decimal point, and on its own in `a⋅b` it is the product it looks like.
    """
    stream = _ascii_stream()
    for line in ("MPa⁰⋅⁵", "a⋅b", "mm⁴", "x⁻¹", "σ₀₂", "Iₓₓ", "0.85·f′c", "⌀0.05", "θ=30°"):
        stream.write(line + "\n")
    stream.flush()
    assert stream.buffer.getvalue().decode("ascii").splitlines() == [
        "MPa^0.5",
        "a*b",
        "mm^4",
        "x^-1",
        "sigma_02",
        "I_xx",
        "0.85*f'c",
        "dia0.05",
        "theta=30 deg",
    ]


def test_an_accented_name_keeps_its_letters_without_a_table_entry():
    """A citation's author is written with the letter they use, and there are too many to list.

    NFKD strips the mark and leaves the letter. It is the last layer rather than the first
    because it would otherwise decompose `²` to `2`, losing the exponent, and `½` through a
    FRACTION SLASH to `12`.
    """
    stream = _ascii_stream()
    stream.write("Lamé Ćurković Timoshenko Müller ½ ²\n")
    stream.flush()
    assert stream.buffer.getvalue().decode("ascii").strip() == (
        "Lame Curkovic Timoshenko Muller 1/2 ^2"
    )


def test_every_character_the_package_writes_has_an_ascii_spelling():
    """The twin of `test_every_character_the_package_writes_has_a_real_glyph`.

    That gate holds the PDF report: every character the package can write must draw as a
    real glyph rather than the visible box. This one holds the text streams, over the same
    population -- the package's string constants and its shipped data -- so a character that
    can reach a page can also reach a terminal without becoming `?`.

    The population is shared on purpose, and it is not the one a first draft used. Scanning
    the source for non-ASCII found 133 unmapped characters, nearly all of them in comments,
    which nothing prints; `_package_characters` reads string constants and so counts what the
    package can actually emit. Two characters of mine were caught by its PDF twin for the
    opposite reason: `⇒` and `∕` live only in comments, and putting them in the table made
    them constants, claiming the package prints what it does not.

    `test_every_character_the_library_renders_has_an_ascii_spelling` is still worth keeping
    beside this: it reads real output, which catches what the package's own constants cannot
    -- `µ` arrives from pint, and `θ` from a screen's card.
    """
    from test_report_pdf import _package_characters

    characters = _package_characters()
    assert len(characters) >= 140, (
        f"the character census has fallen to {len(characters)}, so this gate and its PDF twin "
        "are reading a population that has lost most of its subject"
    )
    unspelled = sorted(char for char in characters if "?" in _spelled(char))
    # U+FFFD already means "a character that could not be carried", so `?` is its spelling.
    assert unspelled == ["�"], (
        "these characters can reach a page or a stream and have no ASCII spelling: "
        + ", ".join(f"{char!r} (U+{ord(char):04X})" for char in unspelled if char != "�")
    )


def test_the_spelling_of_any_character_is_ascii_and_never_raises():
    """The handler runs on a caller's own text, which this project does not choose.

    A part name, a material name and a note are free text in a Design Spec, so the stream
    this library degrades is carrying words nobody here picked. Two properties hold over the
    whole Basic Multilingual Plane and a few astral characters: the spelling is always pure
    ASCII, and it never raises. The second matters more than it looks -- this code runs while
    the CLI is reporting a verdict, so an exception here would lose a completed run.

    `?` is the documented last resort and is what a character with no spelling gets. The
    point is that it is reached by returning, not by throwing.
    """
    checked = 0
    for code in (*range(0x20, 0x11000), 0x1D400, 0x1F600, 0xE0001, 0x10FFFF):
        char = chr(code)
        if unicodedata.category(char) == "Cs":
            continue  # a lone surrogate cannot be encoded by any codec, so none reaches here
        spelling = _spelled(char)
        assert all(ord(c) < 128 for c in spelling), (
            f"U+{code:04X} spells as {spelling!r}, which is not ASCII"
        )
        checked += 1
    assert checked > 60_000, f"the sweep only reached {checked} characters"


def test_a_part_named_in_another_script_still_reports(tmp_path):
    """A spec named in Japanese, on a stream that can carry none of it.

    The characters have no ASCII spelling and are not supposed to: what matters is that the
    run completes and the verdict arrives. This is the ordinary case rather than a hostile
    one -- a part name outside Latin-1 is a Tuesday, not an attack -- and the failure it
    guards against is a `UnicodeEncodeError` raised while printing a scorecard that had
    already been computed.
    """
    source = (_REPO / "examples" / "base_plate.spec.yaml").read_text(encoding="utf-8")
    spec = tmp_path / "jp.spec.yaml"
    spec.write_text(
        re.sub(r"(?m)^name:.*$", "name: 基板ブラケット — Lamé", source, count=1), encoding="utf-8"
    )

    completed = subprocess.run(
        [sys.executable, "-m", "anvilate.cli", "check", str(spec)],
        capture_output=True,
        cwd=_REPO,
        env={
            "PYTHONPATH": str(_REPO / "src"),
            "PATH": "/usr/bin:/bin",
            # What a container with no locale configured gives the process.
            "LC_ALL": "C",
            "LANG": "C",
            "PYTHONUTF8": "0",
            "PYTHONCOERCECLOCALE": "0",
        },
        timeout=180,
        check=False,
    )
    out = completed.stdout.decode("ascii")  # raises if a single byte escaped the handler
    assert completed.returncode == EXIT_OK, completed.stderr.decode("ascii", "replace")
    assert "PASS" in out
    assert "-- Lame:" in out, out.splitlines()[:2]


def test_the_json_document_is_lossless_on_a_stream_that_cannot_carry_it(tmp_path):
    """The text path degrades and the JSON path does not, which is the right way round.

    A reader of the text output is a person, better served by `Sec.J8` than by an exception.
    A reader of the JSON is an agent, and a part name it gets back altered is a wrong answer
    rather than a degraded one. So the same spec that prints `??????? -- Lame` as text
    returns `基板ブラケット — Lamé` exactly when asked for JSON, on the same ASCII-only
    stream, with pure ASCII on the wire.

    Two independent things hold it, which is why this gate is on the OUTCOME rather than on
    a mechanism. `json.dumps` defaults `ensure_ascii` to true, so the document is already all
    `\\u` escapes before any stream handler sees it; and `anvilate-json` would escape a
    document that arrived unescaped. Measured, by breaking each: with `ensure_ascii=False` at
    the one call site this path uses (`cli.py`'s `payload` dump) the test still passes, and it
    fails only when the handler is taken off the stream as well.

    So neither mechanism is pinned here. The astral-character test below is what pins the
    handler, since with `ensure_ascii` in place nothing in production reaches it.
    """
    name = "基板ブラケット — Lamé"
    source = (_REPO / "examples" / "base_plate.spec.yaml").read_text(encoding="utf-8")
    spec = tmp_path / "jp.spec.yaml"
    spec.write_text(re.sub(r"(?m)^name:.*$", f"name: {name}", source, count=1), encoding="utf-8")

    completed = subprocess.run(
        [sys.executable, "-m", "anvilate.cli", "check", "--format", "json", str(spec)],
        capture_output=True,
        cwd=_REPO,
        env={
            "PYTHONPATH": str(_REPO / "src"),
            "PATH": "/usr/bin:/bin",
            "LC_ALL": "C",
            "LANG": "C",
            "PYTHONUTF8": "0",
            "PYTHONCOERCECLOCALE": "0",
        },
        timeout=180,
        check=False,
    )
    assert completed.returncode == EXIT_OK, completed.stderr.decode("ascii", "replace")
    assert all(byte < 128 for byte in completed.stdout), "the wire bytes are not ASCII"

    document = json.loads(completed.stdout.decode("ascii"))
    # Re-serialised without escapes, so the assertion is about the characters the agent gets
    # back and not about how they were spelled on the way.
    assert name in json.dumps(document, ensure_ascii=False), (
        "the name did not survive the round trip, so the document was changed rather than escaped"
    )


def test_the_json_handler_carries_an_astral_character_as_a_surrogate_pair():
    """`_surrogates` is correct and nothing in production can reach it.

    The CLI builds its document with `json.dumps`, whose `ensure_ascii` defaults to true, so
    every non-ASCII character is already a `\\u` escape before the stream sees it and the
    `anvilate-json` handler never fires. It is depth rather than dead weight -- one
    `ensure_ascii=False` anywhere upstream and it is the only thing standing between an agent
    and a `UnicodeEncodeError` -- but depth nothing exercises is a branch nobody has run.

    A character above the BMP is the half worth pinning: JSON has no single `\\u` for it, so
    it has to go out as the surrogate pair a parser reassembles.
    """
    stream = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="anvilate-json")
    payload = {"name": "基板 — Lamé", "emoji": "😀", "math": "𝐀"}
    stream.write(json.dumps(payload, ensure_ascii=False))
    stream.flush()

    wire = stream.buffer.getvalue().decode("ascii")
    assert "\\ud83d\\ude00" in wire, wire  # U+1F600 as its surrogate pair
    assert "\\ud835\\udc00" in wire, wire  # U+1D400
    assert "\\u57fa" in wire, wire  # a BMP character stays one escape
    assert json.loads(wire) == payload
