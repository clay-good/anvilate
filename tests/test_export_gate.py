"""The export gate: what it refuses, what it stamps, and the ratchet that keeps it there.

``artifact-export`` says export is enabled only when the acceptance checks pass, that a
caller may override, and that an overridden export is watermarked as unvalidated in the
exported file's metadata. Before :mod:`anvilate.export.gate` that sentence was enforced in
no exporter: ``export_plate_dxf`` wrote a cuttable file from a width, a height and a list
of holes, and nothing in the file said whether anything had been checked.

The last two tests here are the ones that keep this from rotting. One reads the source of
every public export entry point and requires an ``authorization`` parameter, so a new
exporter cannot be added ungated. The other holds the MCP tool catalog's declared gates
against what each *published format* really discharges — a mandatory ``authorization`` on
the CAD exporters, an unomittable disclaimer on the evidence bundle — so
``export_artifact``'s "the MCP surface grants no bypass" is a claim that can fail.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import pkgutil
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from anvilate.attestation import Component, ComponentKind, EnvironmentBOM
from anvilate.bundle import BundleSections
from anvilate.export.dxf import (
    Hole,
    export_feature_control_frame_dxf,
    export_gear_blank_dxf,
    export_plate_dxf,
)
from anvilate.export.gate import (
    BLOCKING_KEY,
    NOTICE_KEY,
    SCREENING_NOTICE,
    STATUS_KEY,
    ExportAuthorization,
    ExportRefused,
    authorize_export,
)
from anvilate.export.qif import QIF_NAMESPACE, export_qif_results
from anvilate.gdt import Characteristic, DatumReference, FeatureControlFrame, FeatureType
from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry
from anvilate.units import Quantity
from conftest import parsed_source

_NS = {"q": QIF_NAMESPACE}
_REPO = Path(__file__).resolve().parent.parent
_EXPORT_PACKAGE = _REPO / "src" / "anvilate" / "export"


def _q(text: str) -> Quantity:
    return Quantity.parse(text)


def _passing() -> Scorecard:
    return Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("net tension", computed=4.4, required=1.5),
            ScorecardEntry.from_safety_factor("pin bearing", computed=2.0, required=1.5),
        )
    )


def _failing() -> Scorecard:
    return Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("net tension", computed=1.1, required=1.5),
            ScorecardEntry.from_safety_factor("pin bearing", computed=2.0, required=1.5),
        )
    )


def _unrun() -> Scorecard:
    """A card with nothing failing and one check that could not run."""
    return Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("net tension", computed=4.4, required=1.5),
            ScorecardEntry.from_safety_factor("plate tear-out", computed=None, required=1.5),
        )
    )


# --------------------------------------------------------------------------- the decision


def test_a_passing_card_authorizes_a_validated_export():
    authorization = authorize_export(_passing())
    assert authorization.validated
    assert not authorization.overridden
    assert authorization.blocking == ()
    assert authorization.status == "VALIDATED"


def test_a_failing_card_refuses_and_names_the_check():
    with pytest.raises(ExportRefused) as refusal:
        authorize_export(_failing())
    assert refusal.value.blocking == ("net tension",)
    assert "net tension" in str(refusal.value)
    # The message has to tell the caller the door they are allowed to open, or the only
    # way past a refusal they meant is to go around the gate.
    assert "override=True" in str(refusal.value)
    assert refusal.value.remedies[0].model_dump() == {
        "action": "pass override=True for",
        "subject": "the export blocked by net tension",
        "source": "the export policy and the blocking checks named in this refusal",
    }
    assert "using the export policy" in str(refusal.value.remedies[0])


def test_a_check_that_could_not_run_blocks_as_hard_as_one_that_failed():
    """No-silent-green at the export gate.

    ``Scorecard.failures()`` is empty for this card — nothing failed. Counting only
    failures here would export a part whose tear-out path nobody dimensioned, which is
    exactly the reading the scorecard's own roll-up refuses.
    """
    assert _unrun().failures() == ()
    with pytest.raises(ExportRefused) as refusal:
        authorize_export(_unrun())
    assert refusal.value.blocking == ("plate tear-out",)


def test_no_card_at_all_is_not_a_pass():
    with pytest.raises(ExportRefused) as refusal:
        authorize_export(None)
    assert refusal.value.blocking == ()
    assert "no checks were run at all" in str(refusal.value)


def test_an_empty_card_is_not_a_pass():
    """A scorecard with no entries rolls up to NOT_EVALUATED, and the gate reads it."""
    empty = Scorecard()
    assert empty.status is CheckStatus.NOT_EVALUATED
    with pytest.raises(ExportRefused):
        authorize_export(empty)


def test_an_over_margin_card_still_exports():
    """Over-margin is a warning, not a blocker — the scorecard says so and the gate agrees."""
    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("weld shear", computed=9.1, required=2.0, upper=4.0),
        )
    )
    assert card.status is CheckStatus.OVER_MARGIN
    assert authorize_export(card).validated


def test_the_override_produces_an_unvalidated_authorization_naming_the_blockers():
    authorization = authorize_export(_failing(), override=True)
    assert not authorization.validated
    assert authorization.overridden
    assert authorization.blocking == ("net tension",)
    assert authorization.status == "UNVALIDATED"


def test_an_override_that_overrides_nothing_is_an_error():
    """A no-op override means the caller expected a failing card and did not get one.

    Consuming the argument silently would make ``override=True`` a flag that does nothing
    on the happy path and everything on the unhappy one — a difference no test and no
    reader could see at the call site.
    """
    with pytest.raises(ValueError, match="nothing to override"):
        authorize_export(_passing(), override=True)


# ------------------------------------------------------------------- the watermark itself


def test_every_authorization_carries_the_screening_notice():
    for authorization in (
        authorize_export(_passing()),
        authorize_export(_failing(), override=True),
    ):
        assert authorization.watermark()[0] == SCREENING_NOTICE
        assert dict(authorization.metadata())[NOTICE_KEY] == SCREENING_NOTICE


def test_only_an_overridden_export_carries_the_unvalidated_line():
    clean = authorize_export(_passing())
    dirty = authorize_export(_failing(), override=True)
    assert len(clean.watermark()) == 1
    assert BLOCKING_KEY not in dict(clean.metadata())
    joined = " ".join(dirty.watermark())
    assert "UNVALIDATED EXPORT" in joined
    assert "net tension" in joined
    assert "net tension" in dict(dirty.metadata())[BLOCKING_KEY]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"validated": True, "overridden": True},
        {"validated": True, "blocking": ("net tension",)},
        {"validated": False, "overridden": False},
    ],
)
def test_an_authorization_cannot_disagree_with_itself(kwargs):
    with pytest.raises(ValueError):
        ExportAuthorization(**kwargs)


def test_model_copy_cannot_launder_a_refusal_into_a_pass():
    """``model_copy`` skips ``mode="after"`` validators, so the model overrides it.

    Without the override, one call turns the authorization for a failing part into one
    that reads VALIDATED with the blocking checks still attached — a clean watermark on a
    part that did not pass, which is the single outcome this module exists to prevent.
    """
    overridden = authorize_export(_failing(), override=True)
    with pytest.raises(ValueError, match="a check that blocks is a"):
        overridden.model_copy(update={"validated": True, "overridden": False})


# ------------------------------------------------------------------------- DXF, stamped


def _custom_vars(path):
    ezdxf = pytest.importorskip("ezdxf")
    return dict(ezdxf.readfile(path).header.custom_vars.properties)


def test_a_validated_plate_dxf_says_so_in_its_header(tmp_path):
    pytest.importorskip("ezdxf")
    out = export_plate_dxf(
        width=_q("80 mm"),
        height=_q("120 mm"),
        holes=[Hole(x=_q("40 mm"), y=_q("90 mm"), diameter=_q("25 mm"))],
        path=tmp_path / "lug.dxf",
        authorization=authorize_export(_passing()),
    )
    properties = _custom_vars(out)
    assert properties[STATUS_KEY] == "VALIDATED"
    assert properties[NOTICE_KEY] == SCREENING_NOTICE
    assert BLOCKING_KEY not in properties


def test_an_overridden_plate_dxf_names_the_checks_it_was_exported_past(tmp_path):
    pytest.importorskip("ezdxf")
    out = export_plate_dxf(
        width=_q("80 mm"),
        height=_q("120 mm"),
        holes=[],
        path=tmp_path / "lug.dxf",
        authorization=authorize_export(_failing(), override=True),
    )
    properties = _custom_vars(out)
    assert properties[STATUS_KEY] == "UNVALIDATED"
    assert "net tension" in properties[BLOCKING_KEY]


def test_the_gear_blank_and_the_callout_frame_are_stamped_too(tmp_path):
    """Every DXF entry point, not just the one the requirement's example names."""
    pytest.importorskip("ezdxf")
    blank = export_gear_blank_dxf(
        outside_diameter=_q("104 mm"),
        pitch_diameter=_q("100 mm"),
        root_diameter=_q("95 mm"),
        bore_diameter=_q("30 mm"),
        path=tmp_path / "blank.dxf",
        authorization=authorize_export(_passing()),
    )
    frame = FeatureControlFrame(
        characteristic=Characteristic.POSITION,
        tolerance=_q("0.2 mm"),
        feature_type=FeatureType.FEATURE_OF_SIZE,
        datums=(DatumReference(letter="A"),),
    )
    callout = export_feature_control_frame_dxf(
        frame=frame,
        path=tmp_path / "fcf.dxf",
        authorization=authorize_export(None, override=True),
    )
    assert _custom_vars(blank)[STATUS_KEY] == "VALIDATED"
    assert _custom_vars(callout)[STATUS_KEY] == "UNVALIDATED"
    assert _custom_vars(blank)[NOTICE_KEY] == _custom_vars(callout)[NOTICE_KEY]


def test_the_watermark_survives_the_file_rather_than_the_call(tmp_path):
    """The claim is about the artifact, so it is read back out of the bytes on disk.

    Asserting on the authorization object would pass even if ``_stamp`` were deleted.
    """
    pytest.importorskip("ezdxf")
    out = export_plate_dxf(
        width=_q("50 mm"),
        height=_q("50 mm"),
        holes=[],
        path=tmp_path / "plate.dxf",
        authorization=authorize_export(_failing(), override=True),
    )
    text = Path(out).read_text(encoding="utf-8", errors="replace")
    assert STATUS_KEY in text
    assert "UNVALIDATED" in text
    assert SCREENING_NOTICE in text


# ------------------------------------------------------------------------- QIF, stamped


def _bom() -> EnvironmentBOM:
    return EnvironmentBOM(
        application=Component(name="anvilate", version="0.0.1", kind=ComponentKind.APPLICATION)
    )


def _qif(card: Scorecard, *, override: bool) -> str:
    return export_qif_results(
        BundleSections(scorecard=card),
        part_name="lug-01",
        spec_digest="sha256:abc123",
        bom=_bom(),
        authorization=authorize_export(card, override=override),
    )


def _scope(document: str) -> str:
    scope = ET.fromstring(document).findtext("./q:Header/q:Scope", namespaces=_NS)
    assert scope is not None
    return scope


def test_the_qif_scope_carries_the_screening_notice_either_way():
    assert SCREENING_NOTICE in _scope(_qif(_passing(), override=False))
    assert SCREENING_NOTICE in _scope(_qif(_failing(), override=True))


def test_only_the_overridden_qif_scope_says_unvalidated():
    clean = _scope(_qif(_passing(), override=False))
    dirty = _scope(_qif(_failing(), override=True))
    assert "UNVALIDATED EXPORT" not in clean
    assert "UNVALIDATED EXPORT" in dirty
    assert "net tension" in dirty
    # The clause the older document carried is still there — this replaced the sentence,
    # it did not drop it.
    assert "NOT_ANALYZED" in clean


def test_qif_refuses_an_authorization_obtained_from_another_card():
    """The one exporter that can see the card it is exporting checks that it matches.

    ``authorize_export`` is handed a scorecard, and nothing ties the authorization it
    returns to the bundle a caller later passes. For DXF there is nothing to compare
    against; for QIF the card is in the bundle, so a VALIDATED authorization over a
    failing bundle is caught here rather than shipped.
    """
    borrowed = authorize_export(_passing())
    with pytest.raises(ValueError, match="not from another one"):
        export_qif_results(
            BundleSections(scorecard=_failing()),
            part_name="lug-01",
            spec_digest="sha256:abc123",
            bom=_bom(),
            authorization=borrowed,
        )


# ---------------------------------------------------------------------------- the ratchet

# Public functions in `anvilate.export` that write or emit an artifact. Each must take an
# `authorization`. Listing the exemptions rather than the members is deliberate: the scan
# below finds the members itself, so a new exporter is in scope the moment it is written.
_NOT_AN_ARTIFACT_WRITER = {
    # Reads a document rather than emitting one.
    "qif_schema_issues",
    # Maps one declaration to a QIF characteristic definition; returns a value, writes
    # nothing.
    "qif_characteristic_mapping",
}


# How a function in this package puts an artifact into the world. Two entries were enough
# while the package held one CAD writer and one document writer, and that is exactly as far
# as the gate reached: a public `export_plate_svg` doing `Path(path).write_text(...)` with
# no authorization parameter passed the whole suite, both ratchets below included. The next
# exporters on the roadmap — a 3MF writer (a zip) and a STEP writer (text) — are written
# with these idioms and not with `saveas`.
_ARTIFACT_WRITES = (
    "saveas(",  # ezdxf
    "ET.tostring(",  # an XML document returned as a string
    "tostring(",  # the same, imported directly
    "to_string(",  # IfcOpenShell's STEP physical file, returned as a string
    ".write_text(",
    ".write_bytes(",
    ".writestr(",  # zipfile — 3MF and any other package format
    "json.dump",  # dump and dumps both
    "ZipFile(",
    "open(",  # the last resort, and the one a helper reaches for first
    "_document_bytes(",  # the deterministic in-memory DXF serializer
)


def _export_modules() -> list:
    """Every module in ``anvilate.export``, discovered rather than listed.

    Naming three of the package's four modules is how a scan comes to have a smaller scope
    than the sentence above it claims. Walking the package means a module added tomorrow is
    in scope the day it lands, which is the only day anybody would think to add it here.
    """
    package = importlib.import_module("anvilate.export")
    modules = [
        importlib.import_module(f"anvilate.export.{info.name}")
        for info in pkgutil.iter_modules(package.__path__)
    ]
    on_disk = {path.stem for path in _EXPORT_PACKAGE.glob("*.py")} - {"__init__"}
    assert {module.__name__.rsplit(".", 1)[-1] for module in modules} == on_disk
    return modules


def _export_entry_points() -> dict[str, object]:
    """Every public callable the export package exposes, by module-qualified name."""
    found: dict[str, object] = {}
    for module in _export_modules():
        for name in getattr(module, "__all__", ()):
            value = getattr(module, name)
            if inspect.isfunction(value):
                found[f"{module.__name__.rsplit('.', 1)[-1]}.{name}"] = value
    return found


def _writes_a_file_or_document(function) -> bool:
    """Whether the function's source, or a private helper of its module it calls, contains a
    write or a serialize of an artifact.

    Source reading rather than a hand-kept list: the question is whether *this* function
    emits something, and the answer is in its body. Its body alone missed a writer that hands
    the write to a private helper (the 3MF writers share one packager), so a refactor that
    moves the write out of the public function would have taken it off the gate's list.
    """
    import re

    source = inspect.getsource(function)
    if _emits(source):
        return True
    module = inspect.getmodule(function)
    for name in set(re.findall(r"\b(_[a-z]\w*)\(", source)):
        helper = getattr(module, name, None)
        if inspect.isfunction(helper) and _emits(inspect.getsource(helper)):
            return True
    return False


def _emits(source: str) -> bool:
    return any(idiom in source for idiom in _ARTIFACT_WRITES)


def test_every_export_entry_point_that_emits_an_artifact_takes_an_authorization():
    entry_points = _export_entry_points()
    # Attack the gate first: a scan that found nothing would pass this test silently, and
    # so would one whose `_writes_a_file_or_document` stopped matching anything.
    assert len(entry_points) >= 8, f"the scan found only {len(entry_points)} entry points"
    emitters = {
        name: fn
        for name, fn in entry_points.items()
        if name.rsplit(".", 1)[-1] not in _NOT_AN_ARTIFACT_WRITER and _writes_a_file_or_document(fn)
    }
    assert len(emitters) == 8, f"expected the eight artifact writers, found {sorted(emitters)}"
    for name, function in sorted(emitters.items()):
        parameters = inspect.signature(function).parameters
        assert "authorization" in parameters, (
            f"{name} emits an artifact and takes no authorization; every export is gated "
            f"on the acceptance checks and every artifact carries the watermark"
        )
        assert parameters["authorization"].default is inspect.Parameter.empty, (
            f"{name} takes an optional authorization. An optional gate is one the caller "
            f"can omit, and the calls that omit it are the ungated ones"
        )


def test_geometry_step_writer_cannot_bypass_the_export_gate():
    """STEP lives in the geometry module, so the export-package census cannot see it."""
    from anvilate.geometry import write_step

    parameter = inspect.signature(write_step).parameters["authorization"]
    assert parameter.default is inspect.Parameter.empty


def test_geometry_3mf_writer_cannot_bypass_the_export_gate():
    """3MF from a built solid lives beside STEP, outside the export-package census."""
    from anvilate.geometry import render_3mf

    parameter = inspect.signature(render_3mf).parameters["authorization"]
    assert parameter.default is inspect.Parameter.empty


def test_an_exempt_entry_point_is_one_that_really_emits_nothing():
    """The exemption list cannot be used to excuse a writer.

    A name on ``_NOT_AN_ARTIFACT_WRITER`` that starts emitting an artifact fails here, so
    the list is a statement about behavior rather than a way to quiet the test above.
    """
    entry_points = _export_entry_points()
    for name in _NOT_AN_ARTIFACT_WRITER:
        matches = [fn for key, fn in entry_points.items() if key.rsplit(".", 1)[-1] == name]
        assert matches, f"{name} is exempt and no longer exists; strike it off"
        for function in matches:
            assert not _writes_a_file_or_document(function), (
                f"{name} is exempt from the export gate and emits an artifact"
            )


def test_the_mcp_tool_that_emits_artifacts_discharges_its_gates_format_by_format(
    tmp_path, monkeypatch
):
    """``export_artifact`` declares the validation and watermark gates. This is the parity.

    The MCP surface "grants no bypass" is a sentence in the headless-automation spec and a
    ``_meta`` field in the published tool definition. It becomes a fact here.

    ``backing`` used to be the whole answer: resolve the one named symbol and require a
    mandatory ``authorization`` on it. That stopped being the right question when
    `export-over-mcp` landed. The tool serves *one* of its three published formats now, and
    it is the one whose gate is discharged by a different mechanism — so a single symbol
    cannot answer for all three, and a test that kept asking it would either fail on a
    correct surface or be relaxed into asking nothing.

    Asked per format, which is what the surface actually publishes:

    * ``step``, ``3mf``, ``dxf``, ``ifc`` and ``qif`` are CAD artifacts, and ``artifact-export``
      gates those on the acceptance checks passing. Each is written to the server's output
      folder only after ``authorize_export`` accepts the card, and their exporters take a
      mandatory ``authorization``, so none can be wired without one.
    * ``evidence_bundle`` is the evidence, including the evidence that a part did **not**
      pass, so it is served whatever the verdict. Its watermark is ``SCREENING_DISCLAIMER``
      and it is not a field a caller can omit — there is no argument to ``to_json_dict``
      that leaves it out — and the bundle the server really returns is checked for it here
      rather than the model being taken at its word.
    * ``review_package`` is that same evidence, written with the dossier for one content
      digest; it carries the same bundle, so the same disclaimer, and it records no review.
    """
    from anvilate.bundle import SCREENING_DISCLAIMER
    from anvilate.mcp import Gate, handle_request, tool_catalog

    emitting = [tool for tool in tool_catalog() if Gate.WATERMARK in tool.gates]
    assert [tool.name for tool in emitting] == ["export_artifact"]
    tool = emitting[0]
    assert Gate.VALIDATION in tool.gates
    assert tool.backing is not None, (
        f"{tool.name} declares the watermark gate and names no implementation, so the "
        f"claim is untestable"
    )

    published = set(tool.input_schema["properties"]["format"]["enum"])
    from anvilate.mcp import _FROM_BUILT_PART

    gated_cad = (published & set(_FROM_BUILT_PART)) | (published & {"qif"})
    assert gated_cad == {"step", "3mf", "dxf", "ifc", "qif"}, published
    assert published - gated_cad == {"evidence_bundle", "part_sheet", "review_package"}

    # The CAD half over *this* surface: refused here, and each exporter takes the
    # authorization as a required keyword, so neither can be wired here without one. QIF is
    # served at the shell now, and `_qif` in `anvilate.cli` calls `authorize_export` and
    # lets `ExportRefused` end the command — the gate is discharged there by taking it,
    # which is what this assertion is about wherever the exporter is called from.
    for symbol_path in (
        "anvilate.export.dxf:export_plate_dxf",
        "anvilate.export.dxf:render_geometry_dxf",
        "anvilate.export.ifc:render_ifc",
        "anvilate.export.qif:export_qif_results",
        "anvilate.geometry:write_step",
        "anvilate.geometry:render_3mf",
    ):
        module_path, _, symbol = symbol_path.partition(":")
        module = __import__(module_path, fromlist=[symbol])
        parameters = inspect.signature(getattr(module, symbol)).parameters
        assert "authorization" in parameters, symbol_path
        assert parameters["authorization"].default is inspect.Parameter.empty, symbol_path

    # The half that is served: the watermark rides on the document, and here it is.
    def call(name: str, arguments: dict) -> dict:
        return handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )

    spec = {
        "anvilate_spec": "1.1.0",
        "name": "gated_plate",
        "description": "A plate exported over MCP.",
        "units": {"value": "SI", "origin": "user_stated"},
        "material": {"ref": "ASTM-A36"},
        "manufacturing": {"process": "sheet_metal"},
        "acceptance": {"tiers": ["T1_analytical"]},
    }
    handle = call("run_validation", {"spec": spec})["result"]["structuredContent"]["subject"]
    # With somewhere to write, so the refusal below is the gate's and not "no output folder".
    monkeypatch.setenv("ANVILATE_OUT", str(tmp_path / "out"))
    refused = call("export_artifact", {"subject": handle, "format": "qif"})["error"]
    assert refused["code"] == -32000 and "export is gated" in refused["message"]
    try:
        import build123d  # noqa: F401
    except ImportError:
        build123d = None
    if build123d is not None:
        # A plate that draws and does not pass: ten times the load its bearing check allows.
        import yaml

        examples = Path(__file__).resolve().parents[1] / "examples"
        failing = yaml.safe_load((examples / "base_plate.spec.yaml").read_text(encoding="utf-8"))
        failing["element_params"]["axial_load"]["magnitude"] *= 100
        built = call("build_part", {"spec": failing})["result"]["structuredContent"]["subject"]
        for artifact in sorted(gated_cad - {"qif"}):
            error = call("export_artifact", {"subject": built, "format": artifact})["error"]
            assert error["code"] == -32000 and "export is gated" in error["message"], artifact
    assert not (tmp_path / "out").exists() or list((tmp_path / "out").iterdir()) == []
    bundle = call("export_artifact", {"subject": handle, "format": "evidence_bundle"})["result"][
        "structuredContent"
    ]["bundle"]
    assert bundle["disclaimer"] == SCREENING_DISCLAIMER
    # And it did not pass — which is exactly the case the watermark exists for, and exactly
    # the case a surface that refused failing cards would never produce a document in.
    assert bundle["status"] != "pass"


def test_the_audited_builder_executes_no_caller_code_and_claims_no_sandbox():
    """The primitive registry removes the capability that would require a sandbox."""
    from anvilate.mcp import Gate, tool_catalog

    sandboxed = [tool for tool in tool_catalog() if Gate.SANDBOX in tool.gates]
    build = next(tool for tool in tool_catalog() if tool.name == "build_part")
    assert sandboxed == []
    assert build.executes_caller_code is False
    assert build.backing == "anvilate.geometry:build_spec"
    assert not any(
        "sandbox" in path.read_text()
        for path in (_REPO / "src" / "anvilate" / "export").glob("*.py")
    )


def _functions_that_emit() -> list[tuple[str, ast.FunctionDef, set[str]]]:
    """Every function in the export package whose body writes an artifact.

    Lines are sliced out of a file read once. ``ast.get_source_segment`` re-scans the whole
    file per call, which is quadratic in a 1,000-line module and was most of this file's
    runtime before the idiom list grew.
    """
    out: list[tuple[str, ast.FunctionDef, set[str]]] = []
    for path in sorted(_EXPORT_PACKAGE.glob("*.py")):
        lines = path.read_text().splitlines()
        for node in ast.walk(parsed_source(path)):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            body = "\n".join(lines[node.lineno - 1 : node.end_lineno])
            if not _emits(body):
                continue
            names = {argument.arg for argument in node.args.args + node.args.kwonlyargs}
            out.append((f"{path.name}:{node.name}", node, names))
    return out


def test_no_exporter_module_writes_a_file_outside_a_gated_entry_point():
    """A private helper that writes a file would be an export the ratchet cannot see.

    The scan above only reads public ``__all__`` members. This one reads the whole module
    tree and requires every artifact write to sit inside a function that takes an
    authorization, so the gate cannot be walked around by moving the write one frame down.

    It used to look for ``saveas`` alone, which is one library's spelling of one format's
    write. Every other way of putting bytes on disk — ``write_text``, ``write_bytes``, a
    zip member, a bare ``open`` — went straight past it, and past the ``__all__`` scan too.
    """
    emitters = _functions_that_emit()
    # Attack the gate: a detector that matched nothing would pass this test in silence.
    assert len(emitters) >= 4, f"the sweep found only {len(emitters)} writers"
    for label, _node, names in emitters:
        assert "authorization" in names, f"{label} writes a file and takes no authorization"


def test_the_write_detector_sees_a_write_that_is_not_the_one_it_was_written_for():
    """The gate above is only as wide as `_ARTIFACT_WRITES`, so that list is the thing to
    attack. Each idiom is a way an exporter has actually been written or will be: `saveas`
    is ezdxf's, `write_text` is what a STEP writer uses, `writestr` is what a 3MF writer
    uses. A list that no longer matches the code it describes is a gate that passes."""
    for source in (
        "    doc.saveas(out_path)",
        "    return ET.tostring(root, encoding='unicode')",
        "    Path(path).write_text(body)",
        "    out.write_bytes(payload)",
        "    archive.writestr('3D/3dmodel.model', xml)",
        "    json.dumps(document)",
        "    with ZipFile(path, 'w') as archive:",
        "    with open(path, 'w') as handle:",
    ):
        assert _emits(source), source
    # And it is not a detector that says yes to everything.
    for source in ("    return width * height", "    raise ValueError('no')"):
        assert not _emits(source), source


# ------------------------------------------------------- the other half of the watermark


def test_an_export_record_needs_the_artifact_it_is_about():
    from anvilate.export.gate import ExportRecord

    with pytest.raises(ValueError, match="needs the artifact"):
        ExportRecord(artifact="   ", authorization=authorize_export(_passing()))


def test_a_bundle_that_says_nothing_about_exports_says_so():
    """Empty is "this bundle does not say", not "nothing was exported".

    The bundle's own rule is that an absent layer is not a layer that passed, and
    ``missing()`` is where it says which. An export section that simply vanished when no
    artifact was recorded would read, to anyone holding the bundle, as a part nothing was
    emitted for.
    """
    sections = BundleSections(scorecard=_passing())
    assert "export" not in sections.covers()
    assert "export" in sections.missing()


def test_an_unvalidated_artifact_drags_a_passing_bundle_down():
    """The fact the bundle adds: a file exists in the world with no verdict behind it.

    Every check on this card passed. The artifact was authorized from no card at all — the
    callout-drawing case — so the bundle cannot say the part's artifacts are validated, and
    ``NOT_EVALUATED`` is what this library calls a verdict that was never established.
    """
    from anvilate.export.gate import ExportRecord

    sections = BundleSections(
        scorecard=_passing(),
        exports=(
            ExportRecord(
                artifact="callout.dxf", authorization=authorize_export(None, override=True)
            ),
        ),
    )
    assert _passing().status is CheckStatus.PASS
    assert sections.status is CheckStatus.NOT_EVALUATED
    assert "callout.dxf" in sections.render()
    assert "UNVALIDATED" in sections.render()


def test_a_validated_artifact_leaves_the_roll_up_where_it_was():
    from anvilate.export.gate import ExportRecord

    sections = BundleSections(
        scorecard=_passing(),
        exports=(ExportRecord(artifact="padeye.dxf", authorization=authorize_export(_passing())),),
    )
    assert sections.status is CheckStatus.PASS
    assert "export" in sections.covers()


def test_the_disclosure_reaches_the_attestation_predicate():
    """A watermark only somebody's terminal saw is not a watermark.

    ``to_json_dict`` is the body of the content-addressed predicate, so this is what makes
    the disclosure travel with the sealed bundle rather than with the run that produced it.
    """
    from anvilate.export.gate import ExportRecord

    sections = BundleSections(
        scorecard=_passing(),
        exports=(
            ExportRecord(
                artifact="callout.dxf", authorization=authorize_export(None, override=True)
            ),
        ),
    )
    body = sections.to_json_dict()
    assert body["status"] == "not_evaluated"
    assert body["exports"] == [
        {
            "artifact": "callout.dxf",
            "authorization": {"validated": False, "overridden": True, "blocking": []},
        }
    ]


# ------------------------------------------------------ the screening label on the bundle


def test_the_bundle_carries_the_disclaimer_with_no_way_to_omit_it():
    """``artifact-export``: every evidence bundle carries the screening disclaimer.

    It is a constant on the rendering rather than a field, because "non-dismissable" in a
    library can only mean that no call renders a bundle without it. The identity check is
    what keeps the bundle's copy from drifting from the report's.
    """
    from anvilate.bundle import BundleSections
    from anvilate.report.document import SCREENING_DISCLAIMER

    sections = BundleSections(scorecard=_passing())
    assert SCREENING_DISCLAIMER in sections.render()
    assert sections.to_json_dict()["disclaimer"] == SCREENING_DISCLAIMER
    assert "disclaimer" not in BundleSections.model_fields


def test_a_bundle_with_no_assumptions_says_none_declared():
    """The other half of the same scenario, and the reason it is not just a field.

    A bundle whose author declared no modelling assumptions and one whose author forgot
    the section rendered identically — as nothing — which is the shape this library refuses
    everywhere else.
    """
    from anvilate.bundle import BundleSections

    bare = BundleSections(scorecard=_passing())
    assert bare.assumptions_block() == ("assumptions: none declared",)
    assert "none declared" in bare.render()

    stated = BundleSections(
        scorecard=_passing(), assumptions=("pin is a close fit", "no impact factor applied")
    )
    assert "no impact factor applied" in stated.render()
    assert "none declared" not in stated.render()
    assert stated.to_json_dict()["assumptions"] == [
        "pin is a close fit",
        "no impact factor applied",
    ]


def test_a_blank_assumption_is_refused():
    from anvilate.bundle import BundleSections

    with pytest.raises(ValueError, match="blank modelling assumption"):
        BundleSections(scorecard=_passing(), assumptions=("   ",))


def test_the_report_never_drops_an_empty_heading():
    """The same defect one layer down, in the document a reviewer actually reads."""
    from anvilate.report.document import CalculationReport, ReportSection
    from anvilate.spec import Provenanced

    report = CalculationReport(
        title="Lifting lug screening",
        sections=tuple(ReportSection(entry=entry) for entry in _passing().entries),
    )
    for rendered in (report.to_html(), report.to_text()):
        assert "Assumptions" in rendered
        assert "Standards relied upon" in rendered
        assert "none declared" in rendered

    # Rebuilt rather than `model_copy`d: `model_copy` runs no field validation either, so an
    # update carrying bare strings would put a type the model refuses into the assumptions
    # tuple and the renderer would fail on it rather than on the thing under test.
    stated = CalculationReport(
        title=report.title,
        sections=report.sections,
        assumptions=(Provenanced.stated("pin is a close fit"),),
    )
    assert "pin is a close fit" in stated.to_html()
    # The standards heading is still there and still says it is empty — one empty list
    # filling in for the other is exactly what an omitted heading used to allow.
    assert "none declared" in stated.to_html()


# --------------------------------------------------------------- the gate's negative space


def test_the_spec_is_exportable_while_the_part_is_red():
    """``artifact-export``: the source and the spec export regardless of validation state.

    They are the editable model, not a claimed-valid artifact, so gating them would lock an
    engineer out of their own inputs at exactly the moment the checks are failing. This is
    the requirement's own scenario, and it is pinned here rather than left implicit —
    because the obvious next move after building an export gate is to apply it to
    everything that writes a file.
    """
    from anvilate.spec.validate import dump_spec_yaml

    assert "authorization" not in inspect.signature(dump_spec_yaml).parameters
    assert not any(
        "authorization" in inspect.signature(fn).parameters
        for name, fn in _export_entry_points().items()
        if not _writes_a_file_or_document(fn)
    ), "a function that emits nothing has acquired a gate it has no artifact to watermark"


def test_the_page_names_the_tags_a_receiving_script_reads():
    """`docs/export-gating.md` says where the watermark lives and, until now, not what to
    read once you are there.

    The watermark's whole purpose is that somebody downstream can tell a validated file from
    an overridden one. That is a programmatic question — a QA script reading a DXF header —
    and the answer is three tag names the page did not contain. Held against the code so the
    table cannot drift into naming a tag no exporter writes.
    """
    import pathlib

    from anvilate.export.gate import BLOCKING_KEY, NOTICE_KEY, STATUS_KEY, ExportAuthorization

    page = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "export-gating.md").read_text(
        encoding="utf-8"
    )

    validated = dict(ExportAuthorization(validated=True).metadata())
    override = ExportAuthorization(validated=False, overridden=True, blocking=("tip deflection",))
    overridden = dict(override.metadata())

    # Every tag an export can carry is named on the page...
    for key in (STATUS_KEY, NOTICE_KEY, BLOCKING_KEY):
        assert f"`{key}`" in page, f"the page does not name {key}, which an export writes"
    # ...and the page names no tag the code does not write.
    written = set(validated) | set(overridden)
    named = {
        line.split("`")[1] for line in page.splitlines() if line.startswith("| `ANVILATE_EXPORT_")
    }
    assert named == written, (
        f"the page's tag table and the exported metadata have parted company — only on the "
        f"page {sorted(named - written)}, only in the file {sorted(written - named)}"
    )

    # The claim the page makes about BLOCKING being absent rather than empty.
    assert BLOCKING_KEY not in validated, "a validated export now carries the blocking tag"
    assert BLOCKING_KEY in overridden
    assert validated[STATUS_KEY] == "VALIDATED"
    assert overridden[STATUS_KEY] == "UNVALIDATED"
    for value in ("VALIDATED", "UNVALIDATED"):
        assert f"`{value}`" in page, f"the page no longer states the {value} status value"
