"""Tests for the QIF Results export (ISO 23952 / ANSI QIF 3.0).

Two things are being pinned here. First, the mapping: every check crosses, with its
requirement, its actual, and its status, and a check that could not run crosses as a
characteristic that says so rather than vanishing. Second, the document itself: it is
self-consistent, it is deterministic, and — when the published schema package is pointed
at the suite — it validates.

The round trip is done through QIF's own structure, not through the writer's memory of
what it wrote: the reader walks Characteristics → Items → Measurements by
``CharacteristicItemId``, the way a quality package reading the file would, and
reconstructs the verdicts from there.
"""

from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from anvilate.attestation import Component, ComponentKind, EnvironmentBOM
from anvilate.bundle import BundleSections
from anvilate.characteristics import (
    AccountabilityTable,
    CharacteristicKind,
    CharacteristicRegister,
    NumberedCharacteristic,
    SpecialClass,
)
from anvilate.characteristics import Characteristic as CharacteristicRecord
from anvilate.evidence import SourceRecord
from anvilate.export.gate import authorize_export
from anvilate.export.qif import (
    _QIF_CRITICALITY_ENUM,
    _QIF_DATUM_MODIFIER,
    _QIF_DEFINITION_TYPE,
    _QIF_MATERIAL_MODIFIER,
    _QIF_ORGANIZATIONS,
    _ZONE_SHAPE,
    QIF_NAMESPACE,
    SAFETY_FACTOR_UNIT,
    export_qif_results,
    qif_characteristic_mapping,
    qif_schema_issues,
)
from anvilate.gdt import (
    Characteristic,
    DatumBoundary,
    DatumReference,
    FeatureControlFrame,
    FeatureType,
    FrameModifier,
    MaterialCondition,
)
from anvilate.refusal import RefusalError
from anvilate.scorecard import CheckStatus, Direction, RepairHint, Scorecard, ScorecardEntry
from anvilate.uncertainty import Symmetric
from anvilate.units import Quantity

_NS = {"q": QIF_NAMESPACE}


def _bom() -> EnvironmentBOM:
    return EnvironmentBOM(
        application=Component(name="anvilate", version="0.0.1", kind=ComponentKind.APPLICATION),
        components=(
            Component(name="pint", version="0.24"),
            Component(name="materials-db", version="2026.08", kind=ComponentKind.DATA),
        ),
    )


def _card() -> Scorecard:
    """One of each shape the mapping has to handle."""
    return Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("bearing stress", computed=2.4, required=2.0),
            ScorecardEntry.from_safety_factor(
                "net section",
                computed=1.2,
                required=2.0,
                repair_hint=RepairHint.directional("thickness", direction=Direction.INCREASE),
            ),
            ScorecardEntry.from_safety_factor("weld shear", computed=9.0, required=2.0, upper=4.0),
            ScorecardEntry.from_safety_factor("plate tear-out", computed=None, required=2.0),
            ScorecardEntry(
                name="deflection",
                status=CheckStatus.PASS,
                detail="L/360 met",
                reference="AISC 360-22 L3",
            ),
        )
    )


def _sections(card: Scorecard | None = None) -> BundleSections:
    return BundleSections(
        scorecard=card if card is not None else _card(),
        citations=(
            SourceRecord(
                ref="A36",
                kind="material",
                name="ASTM A36",
                sources=("ASTM A36 specified minimum (specification minimum)",),
            ),
            SourceRecord(
                ref="general_tolerance",
                kind="tolerance",
                name="ISO 2768-m",
                sources=("ISO 2768-1 general tolerances",),
            ),
        ),
    )


def _auth(sections: BundleSections):
    """The authorization this bundle's own card supports.

    These tests are about what a QIF document says, not about the export gate — that is
    `tests/test_export_gate.py`. Deriving the override from the card rather than always
    passing one keeps the gate honest here too: a fixture card that starts passing stops
    being exported under an override.
    """
    card = sections.scorecard
    return authorize_export(card, override=not card.passed)


def _export(sections: BundleSections | None = None) -> str:
    sections = sections if sections is not None else _sections()
    return export_qif_results(
        sections,
        part_name="lug-01",
        spec_digest="sha256:abc123",
        bom=_bom(),
        authorization=_auth(sections),
    )


def _read_characteristics(document: str) -> dict[str, dict[str, object]]:
    """Read a QIF Results document the way a quality package would.

    Walks the characteristic items, follows each to its nominal (for the requirement) and
    from the measurements back by ``CharacteristicItemId`` (for the actual and status),
    keyed by characteristic name. Nothing here knows what the writer intended — only what
    QIF says these elements mean.
    """
    root = ET.fromstring(document)
    nominals = {
        nominal.get("id"): nominal
        for nominal in root.findall("./q:Characteristics/q:CharacteristicNominals/*", _NS)
    }
    by_item: dict[str, dict[str, object]] = {}
    for item in root.findall("./q:Characteristics/q:CharacteristicItems/*", _NS):
        nominal = nominals[item.findtext("q:CharacteristicNominalId", namespaces=_NS)]
        minimum = nominal.findtext("q:MinValue", namespaces=_NS)
        maximum = nominal.findtext("q:MaxValue", namespaces=_NS)
        by_item[item.get("id")] = {
            "name": item.findtext("q:Name", namespaces=_NS),
            "required": None if minimum is None else float(minimum),
            "upper": None if maximum is None else float(maximum),
            "attribute": "Attribute" in nominal.tag,
        }

    found: dict[str, dict[str, object]] = {}
    measurements = root.findall(
        "./q:Results/q:MeasurementResultsSet/q:MeasurementResults"
        "/q:MeasuredCharacteristics/q:CharacteristicMeasurements/*",
        _NS,
    )
    # The reader keys by name, which is what a quality package does — and which is exactly
    # how a lost characteristic becomes invisible to the tests that exist to catch the loss.
    # Refusing a collapse here means every test built on this reader sees one.
    assert len(measurements) == len(by_item), (
        f"{len(by_item)} characteristic items but {len(measurements)} measurements"
    )
    for measurement in measurements:
        record = dict(by_item[measurement.findtext("q:CharacteristicItemId", namespaces=_NS)])
        record["status"] = measurement.findtext(
            "q:Status/q:CharacteristicStatusEnum", namespaces=_NS
        )
        value = measurement.find("q:Value", _NS)
        record["value"] = None if value is None else value.text
        record["unit"] = None if value is None else value.get("unitName")
        record["description"] = measurement.findtext("q:Description", namespaces=_NS)
        found[record["name"]] = record  # type: ignore[index]
    assert len(found) == len(measurements), (
        "two characteristics share a name, so reading by name lost one of them"
    )
    return found


def test_every_check_crosses_as_a_characteristic():
    read = _read_characteristics(_export())
    assert set(read) == {
        "bearing stress",
        "net section",
        "weld shear",
        "plate tear-out",
        "deflection",
    }


def test_requirement_actual_and_status_survive_the_round_trip():
    read = _read_characteristics(_export())
    bearing = read["bearing stress"]
    assert bearing["status"] == "PASS"
    assert bearing["required"] == 2.0
    assert float(bearing["value"]) == pytest.approx(2.4)  # type: ignore[arg-type]
    assert bearing["unit"] == SAFETY_FACTOR_UNIT

    failing = read["net section"]
    assert failing["status"] == "FAIL"
    assert float(failing["value"]) == pytest.approx(1.2)  # type: ignore[arg-type]
    # The repair hint has no QIF slot; it crosses in the description rather than dying.
    assert "increase thickness" in failing["description"]  # type: ignore[operator]


def test_not_evaluated_survives_the_mapping():
    """The no-silent-green property has to be a property of the interchange file too."""
    read = _read_characteristics(_export())
    gap = read["plate tear-out"]
    assert gap["status"] == "NOT_ANALYZED"
    # Present, named, requirement stated — and carrying no actual, because there is none.
    assert gap["required"] == 2.0
    assert gap["value"] is None
    assert "not evaluated" in gap["description"]  # type: ignore[operator]


def test_over_margin_passes_but_says_so():
    """QIF has no 'passed too well'. It maps to PASS with the finding stated."""
    read = _read_characteristics(_export())
    over = read["weld shear"]
    assert over["status"] == "PASS"
    assert over["required"] == 2.0
    assert "over-margin" in over["description"]  # type: ignore[operator]


def test_the_over_engineering_band_is_not_written_as_a_tolerance_limit():
    """In QIF a MaxValue is a conformance limit and a value past it is nonconforming. In
    Anvilate the upper band is an over-engineering flag that never blocks anything. Writing
    one as the other produced a document whose own numbers said out-of-tolerance next to a
    status that said PASS, and a reader recomputing conformance would have rejected a part
    the doctrine calls fine."""
    read = _read_characteristics(_export())
    assert read["weld shear"]["upper"] is None
    # It is not lost — it is stated where it cannot be mistaken for a limit.
    assert "target band" in read["weld shear"]["description"]  # type: ignore[operator]
    assert "not a conformance limit" in read["weld shear"]["description"]  # type: ignore[operator]


def test_a_verdict_only_check_becomes_an_attribute_characteristic():
    """No numeric requirement means no invented nominal — QIF's attribute gauge instead."""
    read = _read_characteristics(_export())
    verdict = read["deflection"]
    assert verdict["attribute"] is True
    assert verdict["required"] is None
    assert verdict["value"] == "pass"


def test_attribute_nominal_declares_its_pass_and_fail_values():
    root = ET.fromstring(_export())
    nominal = root.find(
        "./q:Characteristics/q:CharacteristicNominals/q:UserDefinedAttributeCharacteristicNominal",
        _NS,
    )
    assert nominal is not None
    assert nominal.findtext("q:PassValues/q:StringValue", namespaces=_NS) == "pass"
    assert nominal.findtext("q:FailValues/q:StringValue", namespaces=_NS) == "fail"


def test_traceability_names_the_spec_revision_and_the_toolchain():
    root = ET.fromstring(_export())
    description = root.findtext("./q:Header/q:Description", namespaces=_NS)
    assert "lug-01" in description
    assert "sha256:abc123" in description
    software = {
        entry.findtext("q:ApplicationName", namespaces=_NS): entry.findtext(
            "q:Version", namespaces=_NS
        )
        for entry in root.findall("./q:SoftwareDefinitions/q:Software", _NS)
    }
    assert software == {"anvilate": "0.0.1", "pint": "0.24", "materials-db": "2026.08"}


def test_the_scope_line_refuses_to_read_as_a_certified_inspection():
    root = ET.fromstring(_export())
    scope = root.findtext("./q:Header/q:Scope", namespaces=_NS)
    assert "not a certified analysis" in scope
    assert "NOT_ANALYZED" in scope


def test_citations_become_standards_with_the_right_organization():
    root = ET.fromstring(_export())
    standards = root.findall("./q:StandardsDefinitions/q:Standard", _NS)
    designators = [s.findtext("q:Designator", namespaces=_NS) for s in standards]
    assert designators == ["ISO 23952", "ASTM A36", "ISO 2768-m"]
    # ISO is one of the bodies QIF enumerates; ASTM is not, so it takes the "other" branch.
    assert (
        standards[0].findtext("q:Organization/q:StandardsOrganizationEnum", namespaces=_NS) == "ISO"
    )
    # The "other" branch names the body, not the citation. Asserting only that the element
    # is present is what let this ship reading
    # "ASTM A36 specified minimum (specification minimum)" as an organization name.
    assert (
        standards[1].findtext("q:Organization/q:OtherStandardsOrganization", namespaces=_NS)
        == "ASTM"
    )


def test_no_standard_states_its_whole_citation_as_the_issuing_organization():
    """`Organization` and `Title` are different questions, and the schema documents the
    first as "e.g. ASME, ISO as enumerations, or 'Acme Widget' as a string". A publisher
    named with the citation sentence puts every lookup in its own group for any consumer
    that sorts a bundle's standards by who issued them."""
    for standard in ET.fromstring(_export()).findall("./q:StandardsDefinitions/q:Standard", _NS):
        organization = standard.findtext(
            "q:Organization/q:OtherStandardsOrganization", namespaces=_NS
        )
        if organization is None:
            continue
        assert organization != standard.findtext("q:Title", namespaces=_NS)
        assert " " not in organization.split("—")[0].strip()


def test_a_lowercase_word_that_spells_a_body_is_not_read_as_that_body():
    """The detection used to case-fold the leading word before matching it against QIF's
    enumeration, so a citation describing a *din rail* was published, on the face of the
    document, by DIN. The token has to be written as an acronym to be one."""
    sections = BundleSections(
        scorecard=_card(),
        citations=(
            SourceRecord(
                ref="rail",
                kind="component",
                name="din rail mount",
                sources=("din rail mounting, 35 mm top hat",),
            ),
        ),
    )
    organization = ET.fromstring(_export(sections)).findall(
        "./q:StandardsDefinitions/q:Standard", _NS
    )[1][0]
    assert organization.findtext("q:StandardsOrganizationEnum", namespaces=_NS) is None
    assert "din" not in (
        organization.findtext("q:OtherStandardsOrganization", namespaces=_NS) or ""
    )


def test_a_citation_naming_no_issuing_body_says_so_rather_than_inventing_one():
    """A bundled table and a handbook table name no publisher. QIF requires `Organization`,
    so the document has to say something; what it must not do is present the citation text
    as a publisher, which reads as a claim about provenance nobody made."""
    sections = BundleSections(
        scorecard=_card(),
        citations=(
            SourceRecord(
                ref="AA-6061-T6",
                kind="material",
                name="Aluminium 6061-T6",
                sources=("Aluminum Design Manual 2020, Table A.3.4",),
            ),
        ),
    )
    standard = ET.fromstring(_export(sections)).findall("./q:StandardsDefinitions/q:Standard", _NS)[
        1
    ]
    assert (
        standard.findtext("q:Organization/q:OtherStandardsOrganization", namespaces=_NS)
        == "not stated — the citation names no issuing body"
    )
    # The citation itself is not lost — it is in the element that is for it.
    assert standard.findtext("q:Title", namespaces=_NS).startswith("Aluminum Design Manual")


def test_the_designator_names_the_body_when_the_source_string_does_not():
    """A record's sources can be a bare "bundled table" while its name is the standard.
    Reading only the source threw away a body the record was carrying in plain sight."""
    sections = BundleSections(
        scorecard=_card(),
        citations=(
            SourceRecord(
                ref="lug", kind="component", name="ASME BTH-1", sources=("bundled table",)
            ),
        ),
    )
    standard = ET.fromstring(_export(sections)).findall("./q:StandardsDefinitions/q:Standard", _NS)[
        1
    ]
    assert standard.findtext("q:Organization/q:StandardsOrganizationEnum", namespaces=_NS) == "ASME"


def test_the_document_status_rolls_up_at_the_bundles_precedence():
    root = ET.fromstring(_export())
    status = root.findtext(
        "./q:Results/q:MeasurementResultsSet/q:MeasurementResults"
        "/q:InspectionStatus/q:InspectionStatusEnum",
        namespaces=_NS,
    )
    # The card has a failing check, so the document says FAIL — not the majority verdict.
    assert status == "FAIL"


def test_a_card_that_only_has_gaps_reports_not_calculated():
    """The InspectionStatus enumeration spells this differently from the characteristic
    one (NOT_CALCULATED, not NOT_ANALYZED); mapping one from the other by string would
    have emitted an invalid document."""
    card = Scorecard(
        entries=(ScorecardEntry.from_safety_factor("shear", computed=None, required=2.0),)
    )
    root = ET.fromstring(_export(_sections(card)))
    assert (
        root.findtext(
            "./q:Results/q:MeasurementResultsSet/q:MeasurementResults"
            "/q:InspectionStatus/q:InspectionStatusEnum",
            namespaces=_NS,
        )
        == "NOT_CALCULATED"
    )


def test_the_callout_layer_crosses_too():
    """A layer of verdicts dropped from the interchange file is a silent green."""
    from anvilate.callouts import CalloutSet, HeatTreatment

    sections = BundleSections(
        scorecard=_card(),
        callouts=CalloutSet(
            callouts=(
                HeatTreatment(specification="AMS 2759/1", condition="QT", hardness="38-42 HRC"),
            )
        ),
    )
    read = _read_characteristics(
        export_qif_results(
            sections,
            part_name="lug-01",
            spec_digest="sha256:abc123",
            bom=_bom(),
            authorization=_auth(sections),
        )
    )
    layers = {record["description"].split(":", 1)[0] for record in read.values()}  # type: ignore[union-attr]
    assert layers == {"analysis", "callouts"}
    assert len(read) > len(_card().entries)


def test_the_export_is_deterministic():
    """Two exports of the same evidence are byte-identical — the property the content
    address depends on, and the one a random document UUID would have destroyed."""
    assert _export() == _export()


def test_a_different_spec_digest_is_a_different_document():
    other = export_qif_results(
        _sections(),
        part_name="lug-01",
        spec_digest="sha256:def456",
        bom=_bom(),
        authorization=_auth(_sections()),
    )
    assert other != _export()


def test_the_emitted_document_is_self_consistent():
    assert qif_schema_issues(_export()) == []


def test_the_self_check_catches_a_broken_reference():
    broken = _export().replace("<CharacteristicItemId>", "<CharacteristicItemId>9", 1)
    issues = qif_schema_issues(broken)
    assert any("references id" in issue for issue in issues)


def test_the_self_check_catches_a_miscounted_list():
    broken = _export().replace('<SoftwareDefinitions n="3">', '<SoftwareDefinitions n="7">', 1)
    issues = qif_schema_issues(broken)
    assert any("declares n=7" in issue for issue in issues)


def test_the_self_check_catches_an_understated_idmax():
    broken = _export().replace('idMax="', 'idMax="0" oldIdMax="', 1)
    issues = qif_schema_issues(broken)
    assert any("idMax is 0" in issue for issue in issues)


@pytest.mark.parametrize(
    ("label", "doctype"),
    [
        ("an external entity reference", '<!DOCTYPE q [<!ENTITY x SYSTEM "file:///etc/passwd">]>'),
        (
            "an entity expansion bomb",
            "<!DOCTYPE q [\n"
            ' <!ENTITY a "aaaaaaaaaa">\n'
            ' <!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">\n'
            ' <!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">\n'
            ' <!ENTITY d "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;">\n'
            ' <!ENTITY e "&d;&d;&d;&d;&d;&d;&d;&d;&d;&d;">\n'
            ' <!ENTITY f "&e;&e;&e;&e;&e;&e;&e;&e;&e;&e;">\n'
            ' <!ENTITY g "&f;&f;&f;&f;&f;&f;&f;&f;&f;&f;">\n'
            "]>",
        ),
    ],
)
def test_a_hostile_document_is_a_complaint_rather_than_a_read_or_a_hang(label, doctype):
    """`qif_schema_issues` reads somebody else's QIF, so it reads hostile input.

    The same two payloads `parse_dcc` is held against, because this is the library's other
    door for a document that arrived from outside. Neither may succeed: an external entity
    would make the checker read a file off the host, and seven nested entities expand to a
    hundred million characters from under a kilobyte, which is a hang rather than an error.

    Both come back as an *issue* rather than an exception, because that is this function's
    contract — a self-check that throws on the malformed input it exists to detect moves
    the failure to its caller.
    """
    from anvilate.export.qif import QIF_NAMESPACE

    # The entity has to be REFERENCED, not merely declared: a DOCTYPE nothing uses is
    # inert, and the first version of this test asserted against a document that parsed
    # perfectly well and reported no issues at all.
    document = (
        f"<?xml version='1.0'?>\n{doctype}\n"
        f'<QIFDocument xmlns="{QIF_NAMESPACE}"><Version><ThisInstanceQPId>&g;'
        "</ThisInstanceQPId></Version></QIFDocument>"
    ).replace("&g;", "&x;" if "SYSTEM" in doctype else "&g;")
    issues = qif_schema_issues(document)
    assert any("not well-formed XML" in issue for issue in issues), issues


@pytest.mark.parametrize(
    ("part_name", "spec_digest"),
    [("", "sha256:abc"), ("   ", "sha256:abc"), ("lug", ""), ("lug", "  ")],
)
def test_the_export_refuses_to_be_anonymous(part_name, spec_digest):
    # With no `match=`, any ValueError satisfied all four cases — including one raised for
    # a completely different reason.
    expected = "part it is about" if not part_name.strip() else "digest of the spec revision"
    with pytest.raises(ValueError, match=expected):
        export_qif_results(
            _sections(),
            part_name=part_name,
            spec_digest=spec_digest,
            bom=_bom(),
            authorization=_auth(_sections()),
        )


def test_no_value_is_written_in_exponent_notation():
    """``xs:decimal`` has no exponent form, so a very small or very large safety factor
    written through ``repr`` would be an invalid document that only shows up on the
    reader's side."""
    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("tiny", computed=1.5e-7, required=1e-8),
            ScorecardEntry.from_safety_factor("huge", computed=4.2e6, required=2.0),
        )
    )
    document = _export(_sections(card))
    assert "e-" not in document.lower().split("<characteristics")[1]
    read = _read_characteristics(document)
    assert float(read["huge"]["value"]) == pytest.approx(4.2e6)  # type: ignore[arg-type]


def test_a_non_finite_actual_leaves_the_value_out_rather_than_lying():
    """An infinite safety factor (zero demand) has no ``xs:decimal`` spelling. The
    characteristic still exists and still carries its status; it simply reports no
    number, which is true."""
    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("no demand", computed=float("inf"), required=2.0),
        )
    )
    read = _read_characteristics(_export(_sections(card)))
    assert read["no demand"]["status"] == "PASS"
    assert read["no demand"]["value"] is None


@pytest.mark.parametrize("required", [0.0, -1.0, float("nan")])
def test_an_unusable_requirement_falls_back_to_a_verdict_not_a_fake_limit(required):
    """A requirement that cannot be a QIF limit must not become one anyway. The check
    crosses as an attribute characteristic — a verdict with no fabricated nominal."""
    card = Scorecard(
        entries=(
            ScorecardEntry(
                name="odd",
                status=CheckStatus.PASS,
                detail="constructed directly",
                safety_factor=3.0,
                required_safety_factor=required,
            ),
        )
    )
    read = _read_characteristics(_export(_sections(card)))
    assert read["odd"]["attribute"] is True
    assert read["odd"]["required"] is None


def test_an_upper_band_at_or_below_the_minimum_is_dropped_not_emitted():
    """QIF's nominal has no room for a max below its min, and emitting one produces a
    document that reads as a requirement no part can meet."""
    card = Scorecard(
        entries=(
            ScorecardEntry(
                name="inverted band",
                status=CheckStatus.PASS,
                detail="constructed directly",
                safety_factor=3.0,
                required_safety_factor=2.0,
                upper_safety_factor=1.0,
            ),
        )
    )
    read = _read_characteristics(_export(_sections(card)))
    assert read["inverted band"]["required"] == 2.0
    assert read["inverted band"]["upper"] is None


def test_the_document_validates_against_the_published_schemas():
    """The real conformance check, opt-in because the schemas are a separate download.

    Point ``ANVILATE_QIF_XSD`` at the ``xsd`` directory of the QIF 3.0 schema package
    (free, https://qifstandards.org/download/) with ``lxml`` installed and this validates
    an emitted document against ``QIFApplications/QIFDocument.xsd``. Skipped otherwise —
    an unrunnable check is reported as not run, never as a pass.
    """
    etree = pytest.importorskip("lxml.etree")
    location = os.environ.get("ANVILATE_QIF_XSD")
    if not location:
        pytest.skip("set ANVILATE_QIF_XSD to the QIF 3.0 schema package's xsd directory")
    schema_file = Path(location) / "QIFApplications" / "QIFDocument.xsd"
    if not schema_file.exists():
        pytest.skip(f"no QIFDocument.xsd under {location}")
    schema = etree.XMLSchema(etree.parse(str(schema_file)))
    document = etree.fromstring(_export().encode("utf-8"))
    assert schema.validate(document), "\n".join(str(e) for e in schema.error_log)


# --- what a five-agent audit found the day this module shipped --------------------------
#
# Every test below is a defect that was live in the first commit of this module. Two of them
# emitted a schema-valid document that a conformant reader would have read as passing.


def test_two_checks_with_one_name_stay_two_characteristics():
    """`screen_structure` merges every member into one card, so two beams both contribute
    "B1 bending" — and a reader keying by characteristic name, which is what quality
    software joins on, kept whichever came last. An overstressed member read as passing."""
    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("bending", computed=1.17, required=1.5),
            ScorecardEntry.from_safety_factor("bending", computed=46.9, required=1.5),
        )
    )
    read = _read_characteristics(_export(_sections(card)))
    assert len(read) == 2
    assert set(read) == {"bending", "bending #2"}
    assert read["bending"]["status"] == "FAIL"
    assert read["bending #2"]["status"] == "PASS"


def test_an_unnamed_check_still_gets_a_key():
    """`_unique_names` takes strings, not entries, so its blank-name placeholder is tested
    where it lives.

    It used to be exercised by building a `ScorecardEntry` with a blank name, which a
    scorecard can no longer carry — the name is a `Named` field now. The placeholder stays
    because this helper's contract is about strings a caller hands it, and a key that does
    not exist is worse for the software joining on it than a placeholder that does."""
    from anvilate.export.qif import _unique_names

    assert _unique_names(["   ", "bending", "   "]) == [
        "unnamed check",
        "bending",
        "unnamed check #2",
    ]


def test_a_failing_factor_is_not_rounded_up_onto_its_own_limit():
    """Nine-decimal formatting rounded 1.9999999996 to "2.0" — exactly its own MinValue —
    so a reader recomputing conformance from the limits called a FAIL conforming."""
    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("interaction", computed=1.9999999996, required=2.0),
        )
    )
    read = _read_characteristics(_export(_sections(card)))
    assert read["interaction"]["status"] == "FAIL"
    assert float(read["interaction"]["value"]) < read["interaction"]["required"]  # type: ignore[arg-type,operator]


def test_a_tiny_requirement_is_not_written_as_a_limit_everything_meets():
    """A positive requirement of 1e-12 came out as `MinValue 0.0` — a limit every value on
    earth satisfies, which is the precise thing both `_numeric_requirement` and
    `from_safety_factor` refuse at the front door."""
    card = Scorecard(
        entries=(ScorecardEntry.from_safety_factor("tiny", computed=2e-12, required=1e-12),)
    )
    read = _read_characteristics(_export(_sections(card)))
    # Scaled, because approx's default abs=1e-12 would swamp a rel= at this magnitude and
    # the assertion would degenerate to "the answer is small" — which is the bug.
    assert read["tiny"]["required"] * 1e12 == pytest.approx(1.0)  # type: ignore[operator]
    assert read["tiny"]["required"] > 0.0  # type: ignore[operator]
    assert float(read["tiny"]["value"]) * 1e12 == pytest.approx(2.0)  # type: ignore[arg-type]


def test_a_failing_verdict_only_check_reads_back_as_fail():
    """The attribute characteristic's FAIL value was never exercised: every attribute entry
    in the fixture passed, so `_PASS_VALUE if entry.passed else _FAIL_VALUE` could have been
    written without its else half and nothing would have gone red."""
    card = Scorecard(
        entries=(
            ScorecardEntry(name="tip deflection", status=CheckStatus.FAIL, detail="L/240 only"),
        )
    )
    read = _read_characteristics(_export(_sections(card)))
    assert read["tip deflection"]["attribute"] is True
    assert read["tip deflection"]["status"] == "FAIL"
    assert read["tip deflection"]["value"] == "fail"


def test_a_control_character_does_not_produce_a_document_nobody_can_open():
    """A check name carrying a character XML cannot represent produced a document no parser
    would accept — and `qif_schema_issues` raised on it rather than reporting it, so the
    failure surfaced at the reader instead of at the writer."""
    card = Scorecard(
        entries=(ScorecardEntry(name="bolt\x0bshear", status=CheckStatus.PASS, detail="ok"),)
    )
    document = _export(_sections(card))
    assert qif_schema_issues(document) == []
    assert len(_read_characteristics(document)) == 1


def test_the_self_check_reports_an_unparseable_document_instead_of_raising():
    issues = qif_schema_issues("<QIFDocument><unclosed>")
    assert issues and "not well-formed" in issues[0]


def test_the_self_check_catches_an_overstated_idmax():
    """The one-sided version passed a document claiming 999 ids while carrying 27."""
    broken = _export().replace('idMax="', 'idMax="999" oldIdMax="', 1)
    assert any("idMax is 999" in issue for issue in qif_schema_issues(broken))


def test_the_self_check_catches_a_reference_pointing_at_the_wrong_kind_of_thing():
    """Checking only that a reference resolves to *some* id let a CharacteristicItemId point
    at a Software entry and pass clean, silently orphaning a verdict."""
    document = _export()
    root = ET.fromstring(document)
    software_id = root.find("./q:SoftwareDefinitions/q:Software", _NS).get("id")
    original = root.find(
        "./q:Results/q:MeasurementResultsSet/q:MeasurementResults"
        "/q:MeasuredCharacteristics/q:CharacteristicMeasurements/*/q:CharacteristicItemId",
        _NS,
    ).text
    broken = document.replace(
        f"<CharacteristicItemId>{original}</CharacteristicItemId>",
        f"<CharacteristicItemId>{software_id}</CharacteristicItemId>",
        1,
    )
    assert any("is a Software and not a" in issue for issue in qif_schema_issues(broken))


def test_the_qpid_moves_when_anything_in_the_document_moves():
    """Seeding the identifier on the part name, the spec digest and the bundle's one-line
    summary looked equivalent to seeding it on the content and was not: two bundles
    differing in every safety factor, every citation and every BOM entry produced
    byte-different documents under one identifier — and the QPId is the key a QIF archive
    stores them under."""
    other_bom = EnvironmentBOM(
        application=Component(name="anvilate", version="9.9.9", kind=ComponentKind.APPLICATION)
    )
    variants = [
        _export(),
        export_qif_results(
            _sections(),
            part_name="lug-01",
            spec_digest="sha256:abc123",
            bom=other_bom,
            authorization=_auth(_sections()),
        ),
        _export(
            BundleSections(
                scorecard=Scorecard(
                    entries=(
                        ScorecardEntry.from_safety_factor(
                            "bearing stress", computed=2.5, required=2.0
                        ),
                    )
                )
            )
        ),
    ]
    identifiers = [
        ET.fromstring(document).findtext("q:QPId", namespaces=_NS) for document in variants
    ]
    assert len(set(identifiers)) == len(identifiers)
    # And it is still deterministic: the same evidence keeps the same identifier.
    assert identifiers[0] == ET.fromstring(_export()).findtext("q:QPId", namespaces=_NS)


def test_a_failed_physical_test_is_in_the_characteristic_list():
    """The worst document this exporter could produce: a lifter whose proof test cracked it
    at 108% exported one PASS characteristic and a document-level FAIL, with the words
    "cracked" and "proof load" nowhere in the file. A reader recomputing the roll-up from
    the characteristics got PASS."""
    from anvilate.verification import (
        VerificationArchetype,
        VerificationItem,
        VerificationMethod,
        VerificationOutcome,
        VerificationPlan,
    )

    archetype = VerificationArchetype(
        key="proof-load",
        method=VerificationMethod.TEST,
        title="Proof load test",
        clause_token="ASME BTH-1",
        acceptance_template="no permanent deformation at 125% of rated load",
        citation="ASME B30.20",
    )
    plan = VerificationPlan(
        items=(
            VerificationItem(
                name="proof load to 125%",
                archetype=archetype,
                driving_checks=("pin bearing",),
                acceptance="no permanent deformation",
                outcome=VerificationOutcome(
                    passed=False,
                    measured="lug cracked at 108% of rated load",
                    instrument="load frame LF-2",
                    performed_by="A. Technician",
                    performed_on=date(2026, 5, 4),
                ),
            ),
        ),
        analysis_only=(),
        unresolved=(("plate tear-out", "no dimension for the tear-out path"),),
    )
    sections = BundleSections(
        scorecard=Scorecard(
            entries=(ScorecardEntry.from_safety_factor("pin bearing", computed=2.7, required=2.0),)
        ),
        verification=plan,
    )
    read = _read_characteristics(_export(sections))
    assert "proof load to 125%" in read
    assert read["proof load to 125%"]["status"] == "FAIL"
    assert "cracked at 108%" in read["proof load to 125%"]["description"]  # type: ignore[operator]
    # And the coverage it could not resolve crosses as a gap rather than as an absence.
    assert read["verification coverage: plate tear-out"]["status"] == "NOT_ANALYZED"
    # A reader recomputing the roll-up from the characteristics now reaches the same verdict
    # the document states.
    assert any(record["status"] == "FAIL" for record in read.values())


def test_a_performed_test_crosses_with_the_record_that_makes_it_traceable():
    """`VerificationOutcome` requires all four of value, date, performer and instrument,
    for one stated reason: an untraceable record is closer to a claim than to evidence.

    The crossing carried the measured value alone. So the QIF document a quality department
    receives said a proof test measured 125.4 kN and did not say who performed it, when, or
    on what instrument — the three fields the model refuses to be constructed without,
    dropped at exactly the boundary where the record stops being ours and becomes somebody
    else's evidence. The model's requirement and the document's content were arguing.
    """
    from anvilate.verification import (
        VerificationArchetype,
        VerificationItem,
        VerificationMethod,
        VerificationOutcome,
        VerificationPlan,
    )

    plan = VerificationPlan(
        items=(
            VerificationItem(
                name="proof load to 125%",
                archetype=VerificationArchetype(
                    key="proof-load",
                    method=VerificationMethod.TEST,
                    title="Proof load test",
                    clause_token="ASME BTH-1",
                    acceptance_template="no permanent deformation at 125% of rated load",
                    citation="ASME B30.20",
                ),
                driving_checks=("pin bearing",),
                acceptance="no permanent deformation",
                outcome=VerificationOutcome(
                    passed=True,
                    measured="125.4 kN held 10 min; no permanent set at the bail",
                    instrument="Load cell LC-4471, cal. due 2027-02-11",
                    performed_by="M. Okonkwo, lifting test bay",
                    performed_on=date(2026, 8, 18),
                ),
            ),
        ),
        analysis_only=(),
        unresolved=(),
    )
    sections = BundleSections(
        scorecard=Scorecard(
            entries=(ScorecardEntry.from_safety_factor("pin bearing", computed=2.7, required=2.0),)
        ),
        verification=plan,
    )
    description = _read_characteristics(_export(sections))["proof load to 125%"]["description"]
    assert isinstance(description, str)
    for field, expected in (
        ("the measured value", "125.4 kN held 10 min"),
        ("who performed it", "M. Okonkwo, lifting test bay"),
        ("when it was performed", "2026-08-18"),
        ("the instrument", "Load cell LC-4471"),
    ):
        assert expected in description, (
            f"the characteristic does not record {field}, so the document carries a verdict "
            f"about a physical test that nobody can trace: {description!r}"
        )


def test_the_header_discloses_the_layers_that_are_not_characteristics():
    """The scope claim rested on one un-asserted f-string interpolation: dropping the
    bundle summary from the header left the document mentioning the uncovered layers
    nowhere, and the whole suite stayed green."""
    description = ET.fromstring(_export()).findtext("./q:Header/q:Description", namespaces=_NS)
    summary = _sections().summary()
    assert summary in description
    assert "not covered" in description


# --- survivors a mutation pass left standing ---------------------------------------------
#
# Each of these is a line the suite executed and never asserted. They are ordered by how bad
# the undetected drift would be, and every one was demonstrated by mutating the source and
# watching the whole suite stay green.


def test_an_over_margin_bundle_exports_a_passing_document_status():
    """`_INSPECTION_STATUS[OVER_MARGIN] = "PASS"` is an explicit design position stated in
    the module docstring, and nothing tested it at the document level: flipping it to FAIL
    made quality software reject a conforming part, silently."""
    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("weld shear", computed=9.0, required=2.0, upper=4.0),
        )
    )
    sections = _sections(card)
    assert sections.status is CheckStatus.OVER_MARGIN
    status = ET.fromstring(_export(sections)).findtext(
        "./q:Results/q:MeasurementResultsSet/q:MeasurementResults"
        "/q:InspectionStatus/q:InspectionStatusEnum",
        namespaces=_NS,
    )
    assert status == "PASS"


def test_the_numeric_nominal_declares_its_values_as_limits():
    """`DefinedAsLimit` is the difference between "MinValue 2.0 is a lower limit" and
    "MinValue 2.0 is a deviation from a target of 2.0", i.e. an acceptance band of 0 to 4.
    Every numeric characteristic in the file changes meaning and no test saw it."""
    nominal = ET.fromstring(_export()).find(
        "./q:Characteristics/q:CharacteristicNominals/q:UserDefinedUnitCharacteristicNominal",
        _NS,
    )
    assert nominal.findtext("q:DefinedAsLimit", namespaces=_NS) == "true"


def test_the_numeric_nominals_children_are_in_the_schemas_own_order():
    """The nominal's content model is a sequence with a choice in it; a member written out
    of order is a document that does not validate, and `qif_schema_issues` checks ids,
    counts and references — not sequence order."""
    nominal = ET.fromstring(_export()).find(
        "./q:Characteristics/q:CharacteristicNominals/q:UserDefinedUnitCharacteristicNominal",
        _NS,
    )
    assert [child.tag.rsplit("}", 1)[-1] for child in nominal] == [
        "CharacteristicDefinitionId",
        "Name",
        "TargetValue",
        "MinValue",
        "DefinedAsLimit",
    ]


def test_the_target_value_is_the_required_minimum_not_the_band_top():
    """The code comment states the failure verbatim: stating the upper band as the target
    would report every compliant part as under-target."""
    nominal = ET.fromstring(_export()).find(
        "./q:Characteristics/q:CharacteristicNominals/q:UserDefinedUnitCharacteristicNominal",
        _NS,
    )
    target = nominal.findtext("q:TargetValue", namespaces=_NS)
    assert float(target) == pytest.approx(2.0)
    assert target == nominal.findtext("q:MinValue", namespaces=_NS)


def test_the_document_identifier_is_a_well_formed_uuid_that_claims_what_it_is():
    """The docstring makes an explicit correctness claim — version 8, RFC 9562's custom
    form, and not version 5, which would say the value came from the SHA-1 namespace scheme
    it did not come from. One assertion pins both nibbles and well-formedness."""
    from uuid import UUID

    identifier = UUID(ET.fromstring(_export()).findtext("q:QPId", namespaces=_NS))
    assert identifier.version == 8
    assert identifier.variant is not None
    assert str(identifier) == ET.fromstring(_export()).findtext("q:QPId", namespaces=_NS)


def test_a_not_evaluated_check_carrying_a_number_still_exports_no_value():
    """A NOT_EVALUATED entry *can* carry a finite safety factor — a NaN upper band produces
    exactly that. Without the `entry.evaluated` half of the gate, the characteristic
    exported as NOT_ANALYZED with a Value in it, and a reader consuming values rather than
    statuses picked up a number from a check that never ran."""
    entry = ScorecardEntry.from_safety_factor(
        "interaction", computed=2.0, required=1.5, upper=float("nan")
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert entry.safety_factor == pytest.approx(2.0)
    read = _read_characteristics(_export(_sections(Scorecard(entries=(entry,)))))
    assert read["interaction"]["status"] == "NOT_ANALYZED"
    assert read["interaction"]["value"] is None


def test_the_self_check_catches_a_duplicated_id():
    """The uniqueness check is the one structural gate on the emitted document that does not
    need the XSD package, and deleting its body left the suite green."""
    document = _export()
    broken = document.replace('<Standard id="2">', '<Standard id="1">', 1)
    assert any("reuses a QIF id" in issue for issue in qif_schema_issues(broken))


def test_a_hyphenated_citation_still_finds_its_standards_body():
    """ "ISO-286" is how the designator is commonly written, and the split-on-hyphen half of
    the detection had no fixture: without it, every hyphenated ISO citation falls out of the
    enumeration and a QIF consumer filtering by standards body stops seeing them."""
    sections = BundleSections(
        scorecard=_card(),
        citations=(
            SourceRecord(
                ref="fit", kind="tolerance", name="ISO-286 H7/h6", sources=("ISO-286-2 fits",)
            ),
        ),
    )
    standards = ET.fromstring(_export(sections)).findall("./q:StandardsDefinitions/q:Standard", _NS)
    assert (
        standards[1].findtext("q:Organization/q:StandardsOrganizationEnum", namespaces=_NS) == "ISO"
    )


def test_a_verdict_only_characteristic_says_what_it_was_measured_against():
    """`WhatToMeasure` is required by the schema and carries the clause reference — the only
    place a verdict-only characteristic says what it was judged against. Dropping the line
    entirely also left the suite green while the document stopped validating."""
    definition = ET.fromstring(_export()).find(
        "./q:Characteristics/q:CharacteristicDefinitions"
        "/q:UserDefinedAttributeCharacteristicDefinition",
        _NS,
    )
    assert definition.findtext("q:WhatToMeasure", namespaces=_NS) == "AISC 360-22 L3"


def test_a_small_value_keeps_its_digits_rather_than_flattening_to_zero():
    """A badly failing check is exactly the one whose number matters, and fixed-point
    formatting flattened it. One assertion pins both the notation and the precision."""
    from anvilate.export.qif import _decimal

    assert _decimal(1.234567e-05) == "0.00001234567"
    assert _decimal(4.2e6) == "4200000.0"
    assert "e" not in _decimal(1e-30).lower()


def test_the_declared_unit_is_the_one_every_value_references():
    """The declaration side of the unit was loose while the reference side was pinned: the
    `FileUnits` entry could be renamed and every `unitName=` would point at a unit the
    document does not define."""
    root = ET.fromstring(_export())
    declared = root.findtext(
        "./q:FileUnits/q:UserDefinedUnits/q:UserDefinedUnit/q:UnitName", namespaces=_NS
    )
    assert declared == SAFETY_FACTOR_UNIT
    referenced = {
        element.get("unitName") for element in root.iter() if element.get("unitName") is not None
    }
    assert referenced == {declared}, (
        f"values reference {referenced} but FileUnits declares only {declared!r}"
    )


# --- what a second audit wave found in the first wave's fixes ---------------------------


def test_disambiguating_a_name_does_not_create_the_collision_it_prevents():
    """The suffix was generated by counting and never checked against what had actually been
    emitted. A card carrying "bending", "bending" and "bending #2" — which is what a
    re-import of a previous Anvilate export looks like — produced "bending #2" twice, and one
    of the two was the FAIL."""
    from anvilate.export.qif import _unique_names

    for names in (
        ["bending", "bending", "bending #2"],
        ["b", "b #2", "b", "b"],
        ["x", "x", "x", "x #2", "x #3"],
        ["", "", "unnamed check"],
    ):
        unique = _unique_names(names)
        assert len(set(unique)) == len(unique), f"{names} -> {unique}"
        assert len(unique) == len(names)

    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("bending", computed=2.4, required=1.5),
            ScorecardEntry.from_safety_factor("bending", computed=0.5, required=1.5),
            ScorecardEntry.from_safety_factor("bending #2", computed=3.0, required=1.5),
        )
    )
    read = _read_characteristics(_export(_sections(card)))
    assert len(read) == 3
    assert sum(1 for record in read.values() if record["status"] == "FAIL") == 1


def test_the_self_check_does_not_cry_wolf_about_free_text_that_ends_in_id():
    """Sweeping every element whose name ends in "Id" reported a schema-valid document as
    broken: `EmployeeId` is `xs:token` free text and lives in a MeasurementResults
    traceability block — inside the document class this exporter emits. A self-check that
    complains about the thing it is meant to certify gets switched off."""
    document = _export()
    root = ET.fromstring(document)
    results = root.find("./q:Results/q:MeasurementResultsSet/q:MeasurementResults", _NS)
    traceability = ET.SubElement(results, f"{{{QIF_NAMESPACE}}}InspectionTraceability")
    operator = ET.SubElement(traceability, f"{{{QIF_NAMESPACE}}}InspectionOperator")
    employee = ET.SubElement(operator, f"{{{QIF_NAMESPACE}}}EmployeeId")
    employee.text = "E-4471"
    with_traceability = ET.tostring(root, encoding="unicode")
    assert qif_schema_issues(with_traceability) == []


def test_a_verification_plan_that_carries_nothing_still_crosses_as_a_gap():
    """An empty plan produced no per-item entries at all, so the bundle's status went
    NOT_EVALUATED while the characteristic list held nothing but passes — a reader
    recomputing the roll-up from the characteristics got PASS, which is the same denial of a
    gap the per-item crossing was added to fix."""
    from anvilate.verification import VerificationPlan

    sections = BundleSections(
        scorecard=Scorecard(
            entries=(ScorecardEntry.from_safety_factor("pin bearing", computed=2.7, required=2.0),)
        ),
        verification=VerificationPlan(items=(), analysis_only=(), unresolved=()),
    )
    assert sections.status is CheckStatus.NOT_EVALUATED
    read = _read_characteristics(_export(sections))
    assert read["verification plan"]["status"] == "NOT_ANALYZED"
    # And a reader recomputing from the characteristics reaches the document's own verdict.
    assert any(record["status"] == "NOT_ANALYZED" for record in read.values())


@pytest.mark.parametrize("character", ["\x00", "\x08", "\x0b", "\x0c", "\x0e", "\x1f", "\x7f"])
def test_every_character_xml_cannot_carry_is_replaced(character):
    r"""One test pinned exactly one character. Dropping `\x0e-\x1f` from the pattern left the
    whole range free, and a check named "bolt\x1fshear" emitted a document no parser will
    open — which is the failure the replacement exists to prevent, for six of its seven
    characters."""
    card = Scorecard(
        entries=(
            ScorecardEntry(name=f"bolt{character}shear", status=CheckStatus.PASS, detail="ok"),
        )
    )
    document = _export(_sections(card))
    assert qif_schema_issues(document) == []
    read = _read_characteristics(document)
    # Replaced, not deleted. Dropping the character silently joins the words into a
    # different key, and a characteristic name is what quality software joins on.
    assert "bolt�shear" in read


@pytest.mark.parametrize("character", ["\t", "\n", "\r"])
def test_the_whitespace_xml_does_carry_is_left_alone(character):
    from anvilate.export.qif import _legal

    assert _legal(f"a{character}b") == f"a{character}b"


def test_two_records_citing_one_standard_produce_one_standard_entry():
    """The QIF standards list is meant to be a set of standards, not a set of lookups — a
    materials handbook behind both the plate and the bolt is one citation. Without the
    collapse the same standard is written several times under different ids."""
    shared = "ASTM A36 specified minimum (specification minimum)"
    sections = BundleSections(
        scorecard=_card(),
        citations=(
            SourceRecord(ref="plate", kind="material", name="ASTM A36", sources=(shared,)),
            SourceRecord(ref="bolt", kind="material", name="ASTM A36", sources=(shared,)),
        ),
    )
    standards = ET.fromstring(_export(sections)).findall("./q:StandardsDefinitions/q:Standard", _NS)
    # QIF itself, plus the one citation the two records share.
    assert len(standards) == 2
    assert qif_schema_issues(_export(sections)) == []


def test_a_fragile_check_carries_its_warning_across():
    """A nominal pass that the declared input scatter fails materially often crossed as a
    plain PASS with the caveat silently dropped, and the document then says PASS with nothing
    qualifying it."""
    from anvilate.uncertainty import sample_margin

    scatter = sample_margin(
        lambda values: values["load"],
        {"load": Symmetric(nominal=1.6, half_width=0.5, sigma_level=1.0)},
        required=1.5,
        seed=7,
    )
    assert scatter.is_fragile()
    entry = ScorecardEntry.from_safety_factor("bearing", computed=1.6, required=1.5).model_copy(
        update={"uncertainty": scatter}
    )
    read = _read_characteristics(_export(_sections(Scorecard(entries=(entry,)))))
    assert "fragile under the declared input scatter" in read["bearing"]["description"]


# --- semantic GD&T as QIF characteristic definitions -------------------------------------


def _frame(**overrides):
    base = {
        "characteristic": Characteristic.POSITION,
        "tolerance": Quantity.parse("0.2 mm"),
        "feature_type": FeatureType.FEATURE_OF_SIZE,
        "datums": (DatumReference(letter="A"),),
    }
    base.update(overrides)
    return FeatureControlFrame(**base)


def test_a_position_frame_maps_to_qifs_own_vocabulary():
    mapping = qif_characteristic_mapping(
        _frame(
            material_condition=MaterialCondition.MMC,
            modifiers=(FrameModifier.DIAMETER,),
            datums=(
                DatumReference(letter="A"),
                DatumReference(letter="B", boundary=DatumBoundary.MMB, is_feature_of_size=True),
                DatumReference(letter="C"),
            ),
        )
    )
    assert mapping.definition_type == "PositionCharacteristicDefinitionType"
    assert mapping.tolerance_mm == 0.2
    # MAXIMUM, not MMC. The drawing abbreviation is not the schema token.
    assert mapping.material_modifier == "MAXIMUM"
    assert mapping.zone_shape == "DiametricalZone"
    assert [d.letter for d in mapping.datums] == ["A", "B", "C"]
    assert [d.material_modifier for d in mapping.datums] == ["REGARDLESS", "MAXIMUM", "REGARDLESS"]


def test_the_datum_order_survives_the_mapping():
    # A|B|C constrains a part differently from B|A|C, so a mapping that returns a set or
    # sorts the letters has changed the inspection instruction.
    mapping = qif_characteristic_mapping(
        _frame(
            datums=(
                DatumReference(letter="B"),
                DatumReference(letter="A"),
                DatumReference(letter="C"),
            )
        )
    )
    assert [d.letter for d in mapping.datums] == ["B", "A", "C"]


def test_the_orientation_characteristics_use_a_different_non_diametral_zone_name():
    # PlanarZone for orientation, NonDiametricalZone for position. Reusing one name for
    # both is the mistake a from-memory mapping makes, and it does not validate.
    surface = {"feature_type": FeatureType.SURFACE, "datums": (DatumReference(letter="A"),)}
    perpendicularity = qif_characteristic_mapping(
        FeatureControlFrame(
            characteristic=Characteristic.PERPENDICULARITY,
            tolerance=Quantity.parse("0.05 mm"),
            **surface,
        )
    )
    assert perpendicularity.zone_shape == "PlanarZone"
    assert qif_characteristic_mapping(_frame()).zone_shape == "NonDiametricalZone"


def test_a_modifier_the_target_type_cannot_hold_is_refused_not_dropped():
    """The silent-green shape in a format conversion.

    A Ⓜ that vanishes on the way out crosses as a tighter requirement than the drawing
    granted, and the receiving inspection program has no way to know it was ever there.
    """
    circularity = FeatureControlFrame(
        characteristic=Characteristic.CIRCULARITY,
        tolerance=Quantity.parse("0.02 mm"),
        feature_type=FeatureType.FEATURE_OF_SIZE,
        material_condition=MaterialCondition.MMC,
    )
    with pytest.raises(ValueError, match="no MaterialCondition element"):
        qif_characteristic_mapping(circularity)


def test_a_tangent_plane_outside_the_orientation_family_is_refused():
    with pytest.raises(ValueError, match="no TangentPlane element"):
        qif_characteristic_mapping(_frame(modifiers=(FrameModifier.TANGENT_PLANE,)))


def test_what_the_frame_cannot_supply_is_named_rather_than_invented():
    """QIF's DatumType requires a DatumDefinitionId anchored to a feature, and a feature
    control frame knows only the letter. A datum reference frame invented by the exporter
    is an inspection instruction nobody authored."""
    mapping = qif_characteristic_mapping(
        _frame(material_condition=MaterialCondition.MMC, modifiers=(FrameModifier.PROJECTED,))
    )
    joined = "\n".join(mapping.unresolved)
    assert "DatumReferenceFrameId" in joined
    assert "DatumDefinitionId and ReferencedComponent for datum A" in joined
    assert "SizeCharacteristicDefinitionId" in joined
    assert "ProjectedToleranceZoneValue" in joined


def test_a_frame_that_needs_nothing_more_says_so():
    # The other half: a check that always reports something missing is not a check.
    flatness = FeatureControlFrame(
        characteristic=Characteristic.FLATNESS,
        tolerance=Quantity.parse("0.1 mm"),
        feature_type=FeatureType.SURFACE,
    )
    assert qif_characteristic_mapping(flatness).unresolved == ()


def test_every_characteristic_maps():
    # All fourteen, so a characteristic added to the model without a QIF counterpart fails
    # here with a KeyError rather than shipping as a gap.
    for characteristic in Characteristic:
        assert characteristic in _QIF_DEFINITION_TYPE


def test_every_qif_name_this_module_emits_exists_in_the_published_schema():
    """The anchor. Every type, enumeration token and element name checked against the XSD.

    Point ``ANVILATE_QIF_XSD`` at the ``xsd`` directory of the QIF 3.0 schema package.
    Skipped otherwise — an unrunnable check is reported as not run, never as a pass.
    """
    location = os.environ.get("ANVILATE_QIF_XSD")
    if not location:
        pytest.skip("set ANVILATE_QIF_XSD to the QIF 3.0 schema package's xsd directory")
    library = Path(location) / "QIFLibrary"
    if not library.exists():
        pytest.skip(f"no QIFLibrary under {location}")
    published = "".join(
        path.read_text(encoding="utf-8", errors="replace") for path in library.glob("*.xsd")
    )
    assert published, "the schema directory read as empty, so every comparison below is vacuous"

    for definition_type in _QIF_DEFINITION_TYPE.values():
        assert f'name="{definition_type}"' in published, definition_type
    for token in {*_QIF_MATERIAL_MODIFIER.values(), *_QIF_DATUM_MODIFIER.values()}:
        assert f'<xs:enumeration value="{token}"/>' in published, token
    for diametral, planar in _ZONE_SHAPE.values():
        assert f'name="{diametral}"' in published
        assert f'name="{planar}"' in published
    for element in ("MaterialCondition", "ZoneShape", "TangentPlane", "FreeState"):
        assert f'name="{element}"' in published, element

    # The special-mark vocabulary, held to the schema the same way. The criticality map is
    # checked in both directions: a level we claim that the schema does not enumerate would
    # write an invalid document, and a special class we have stopped mapping to an enum
    # member would be silently going out through `OtherLevel` as free text.
    for element in (
        "CharacteristicDesignator",
        "Designator",
        "Criticality",
        "LevelEnum",
        "OtherLevel",
    ):
        assert f'name="{element}"' in published, element
    for level in _QIF_CRITICALITY_ENUM.values():
        assert f'<xs:enumeration value="{level}"/>' in published, level
    unmapped = set(SpecialClass) - set(_QIF_CRITICALITY_ENUM)
    assert unmapped == {SpecialClass.SIGNIFICANT}, (
        "the criticality map has moved. A class added to it must name an enumeration "
        "member the schema actually has; a class removed from it starts crossing as "
        f"OtherLevel free text. Unmapped now: {sorted(c.value for c in unmapped)}"
    )

    # The standards bodies, both directions. One direction alone is half a gate: a name we
    # emit that the schema dropped writes an invalid document, and a body the schema added
    # that we do not know sends a perfectly ordinary ASME citation down the "other" branch
    # as a free string, where nothing filtering by issuing body will find it.
    block = re.search(
        r'<xs:simpleType name="StandardsOrganizationEnumType">.*?</xs:simpleType>',
        published,
        re.DOTALL,
    )
    assert block is not None, "the standards-organization enumeration has moved in the schema"
    assert set(re.findall(r'<xs:enumeration value="([^"]+)"/>', block.group())) == set(
        _QIF_ORGANIZATIONS
    )


def test_the_pages_count_of_enumerated_bodies_is_the_modules_own():
    """`docs/quality-interchange.md` argues from the size of QIF's enumeration and names
    three bodies outside it. Both halves expire the moment the list moves, and a number in
    prose has nothing holding it."""
    page = " ".join(
        (Path(__file__).resolve().parent.parent / "docs")
        .joinpath("quality-interchange.md")
        .read_text()
        .split()
    )
    claim = re.search(
        r"QIF enumerates (\w+) bodies; a citation issued by one outside "
        r"that list \(([^)]+)\)",
        page,
    )
    assert claim is not None, "the standards-organization paragraph on the quality page has moved"
    spelled = {"nineteen": 19, "twenty": 20, "eighteen": 18}
    assert spelled[claim.group(1)] == len(_QIF_ORGANIZATIONS)
    outside = [body.strip() for body in claim.group(2).split(",")]
    assert len(outside) == 3
    assert not set(outside) & _QIF_ORGANIZATIONS


def test_a_count_that_is_not_a_count_is_a_complaint_and_not_a_crash():
    """`qif_schema_issues` promises in its own docstring that it never throws.

    "A document this cannot parse is reported as a complaint, not raised. A self-check that
    throws on the malformed input it exists to detect moves the failure to the reader." It
    then ran `int()` on two attributes that come out of the document — `idMax` and every
    `n` — so `idMax="many"`, `idMax=""`, `idMax="2.5"` and `n="lots"` each raised
    `ValueError` at whoever called it. A count that is not a count is precisely the
    structural problem the function exists to name.

    The page documents this as the check you run on a file, so the caller is not always the
    exporter that wrote it.
    """
    from anvilate.export.qif import QIF_NAMESPACE, qif_schema_issues

    def document(body: str = "", **attrs: str) -> str:
        rendered = "".join(f' {k}="{v}"' for k, v in attrs.items())
        return f'<QIFDocument xmlns="{QIF_NAMESPACE}"{rendered}>{body}</QIFDocument>'

    for spelling in ("many", "", "2.5", "-3", " 4"):
        issues = qif_schema_issues(document(idMax=spelling))
        assert any("not a whole number of ids" in issue for issue in issues), (
            f"idMax={spelling!r} produced {issues}"
        )

    counted = qif_schema_issues(document('<Features n="lots"><F/></Features>'))
    assert any("not a count" in issue for issue in counted), counted

    # The checks the malformed values used to hide still work on well-formed ones.
    assert qif_schema_issues(document('<Features n="1"><F/></Features>')) == []
    wrong = qif_schema_issues(document('<Features n="4"><F/></Features>'))
    assert any("declares n=4 but carries 1 children" in issue for issue in wrong), wrong
    assert qif_schema_issues(document()) == []


# --- marks carried out of the accountability table and into the document ----------------
#
# A special mark that reaches the first-article table and stops there is a mark the
# inspection program never sees. QIF's own vocabulary for it is
# `CharacteristicDesignator`, which carries the balloon number and an optional
# `Criticality` (Characteristics.xsd, `CharacteristicDesignatorType`).


def _marked_table() -> AccountabilityTable:
    """Two marked characteristics and one unmarked, numbered, naming checks on `_card`."""
    rows = (
        NumberedCharacteristic(
            number=3,
            characteristic=CharacteristicRecord(
                id="dimension:pin_hole",
                kind=CharacteristicKind.DIMENSION,
                where="pin_hole",
                description="pin hole diameter",
                nominal="12 mm",
                tolerance="+0.05/-0",
                special=SpecialClass.CRITICAL,
                symbol="◆",
                reason="customer drawing note 4: load path to the hook",
                check="bearing stress",
            ),
        ),
        NumberedCharacteristic(
            number=4,
            characteristic=CharacteristicRecord(
                id="dimension:plate_width",
                kind=CharacteristicKind.DIMENSION,
                where="plate",
                description="plate width at the net section",
                special=SpecialClass.SIGNIFICANT,
                symbol="SC",
                reason="customer scheme: significant characteristic",
                check="net section",
            ),
        ),
        NumberedCharacteristic(
            number=5,
            characteristic=CharacteristicRecord(
                id="dimension:thickness",
                kind=CharacteristicKind.DIMENSION,
                where="plate",
                description="plate thickness",
            ),
        ),
    )
    return AccountabilityTable(
        rows=rows,
        numbering=CharacteristicRegister(part="lug-01", revision="B"),
    )


def _designators(document: str) -> dict[str, dict[str, str]]:
    """Each characteristic item's designator, by the item's name, as QIF states it."""
    root = ET.fromstring(document)
    found: dict[str, dict[str, str]] = {}
    for item in root.findall(".//q:CharacteristicItems/*", _NS):
        designator = item.find("q:CharacteristicDesignator", _NS)
        if designator is None:
            continue
        name = item.findtext("q:Name", default="", namespaces=_NS)
        read = {"Designator": designator.findtext("q:Designator", default="", namespaces=_NS)}
        criticality = designator.find("q:Criticality", _NS)
        if criticality is not None:
            for child in criticality:
                read[child.tag.removeprefix(f"{{{QIF_NAMESPACE}}}")] = child.text or ""
        found[name] = read
    return found


def test_a_critical_mark_crosses_as_the_criticality_enum_of_the_same_name():
    """`critical` is the one tier whose name QIF spells the same, so it uses the enum.

    `CriticalityLevelEnumType` is MINOR, MAJOR, CRITICAL, KEY, UNDEFINED, and the schema
    defines none of them beyond the name — so CRITICAL is the only one that can be claimed
    as an equivalent without asserting something the document never said.
    """
    sections = _sections()
    document = export_qif_results(
        sections,
        part_name="lug-01",
        spec_digest="sha256:abc123",
        bom=_bom(),
        authorization=_auth(sections),
        characteristics=_marked_table(),
    )
    read = _designators(document)
    assert read["bearing stress"] == {"Designator": "3", "LevelEnum": "CRITICAL"}


def test_a_significant_mark_crosses_as_other_level_rather_than_a_borrowed_tier():
    """QIF has MAJOR and KEY and neither of them means "significant characteristic".

    Each is some other scheme's second tier, and a receiving program may set its sampling
    plan from the value — so the declared class and the customer's own symbol go through
    QIF's `OtherLevel` ("the criticality level in natural language") instead of being
    coerced onto an enum member that would read as an equivalence nobody stated.
    """
    sections = _sections()
    document = export_qif_results(
        sections,
        part_name="lug-01",
        spec_digest="sha256:abc123",
        bom=_bom(),
        authorization=_auth(sections),
        characteristics=_marked_table(),
    )
    read = _designators(document)
    assert read["net section"] == {"Designator": "4", "OtherLevel": "significant (SC)"}
    assert "LevelEnum" not in read["net section"]


def test_an_unmarked_row_that_names_a_check_still_gets_no_designator():
    """Which half of the filter does the work, which the test below cannot tell.

    `_designators` skips a row `if characteristic.special is None or not
    characteristic.check`. Row 5 below is unmarked AND names no check, so either half
    excludes it and the test that follows passes with either one deleted. A row that is
    unmarked but *does* name a present check separates them: without the `special is None`
    half it would acquire a CharacteristicDesignator, and `_designator_element` would write
    its number and return before any Criticality -- a QIF reader would see characteristic 6
    designated on a part where the accountability table says it is not a special
    characteristic at all. The claim excusing that early return from coverage is that only
    marked characteristics are ever mapped, and this is the half of it nothing held.
    """
    rows = (
        *_marked_table().rows,
        NumberedCharacteristic(
            number=6,
            characteristic=CharacteristicRecord(
                id="dimension:deflection_span",
                kind=CharacteristicKind.DIMENSION,
                where="plate",
                description="span used for deflection",
                check="deflection",
            ),
        ),
    )
    table = AccountabilityTable(
        rows=rows, numbering=CharacteristicRegister(part="lug-01", revision="B")
    )
    assert table.rows[-1].characteristic.special is None
    assert table.rows[-1].characteristic.check == "deflection"

    sections = _sections()
    document = export_qif_results(
        sections,
        part_name="lug-01",
        spec_digest="sha256:abc123",
        bom=_bom(),
        authorization=_auth(sections),
        characteristics=table,
    )
    read = _designators(document)
    assert "deflection" not in read, "an unmarked row acquired a designator by naming a check"
    assert set(read) == {"bearing stress", "net section"}
    # The check itself is still exported, with its verdict: it is the designator that is
    # absent, not the characteristic.
    assert _read_characteristics(document)["deflection"]["status"] == "PASS"


def test_an_unmarked_characteristic_gets_no_designator():
    """Only a mark supplies a check name, so only a marked characteristic is matched.

    The unmarked row 5 names no check and must not acquire a criticality, and the checks
    no row names must stay exactly as they were.
    """
    sections = _sections()
    document = export_qif_results(
        sections,
        part_name="lug-01",
        spec_digest="sha256:abc123",
        bom=_bom(),
        authorization=_auth(sections),
        characteristics=_marked_table(),
    )
    read = _designators(document)
    assert set(read) == {"bearing stress", "net section"}
    assert "plate thickness" not in read
    # And the rest of the document is untouched: the verdicts still round-trip.
    verdicts = _read_characteristics(document)
    assert verdicts["bearing stress"]["value"] == "2.4"
    assert verdicts["deflection"]["status"] == "PASS"


def test_a_mark_naming_a_check_the_bundle_does_not_have_is_refused():
    """Carrying none of the marks silently is worse than not writing the file.

    The failure this guards is the one that cannot be seen from the output: a mark whose
    check name no longer matches any entry — a check renamed, a card from another
    revision — would leave a document that looks complete and tells nobody a
    characteristic was ever marked special.
    """
    table = _marked_table()
    moved = table.rows[0].characteristic.model_copy(update={"check": "bearing stresss"})
    broken = table.model_copy(
        update={"rows": (table.rows[0].model_copy(update={"characteristic": moved}),)}
    )
    sections = _sections()
    with pytest.raises(RefusalError, match="does not contain"):
        export_qif_results(
            sections,
            part_name="lug-01",
            spec_digest="sha256:abc123",
            bom=_bom(),
            authorization=_auth(sections),
            characteristics=_marked_table().model_copy(
                update={"rows": broken.rows + table.rows[1:]}
            ),
        )


def test_a_document_carrying_designators_is_still_self_consistent():
    """The designator carries no ids, so nothing it adds can break the reference checks."""
    sections = _sections()
    document = export_qif_results(
        sections,
        part_name="lug-01",
        spec_digest="sha256:abc123",
        bom=_bom(),
        authorization=_auth(sections),
        characteristics=_marked_table(),
    )
    assert qif_schema_issues(document) == []


def test_a_document_carrying_designators_validates_against_the_published_schemas():
    """The element order and the enum value, against the real XSD rather than my reading.

    `CharacteristicDesignator` follows `Name` and precedes `CharacteristicNominalId` in
    `CharacteristicItemBaseType`'s sequence; an XSD sequence is ordered, so getting this
    wrong produces a document that reads fine and does not validate. Opt-in exactly like
    `test_the_document_validates_against_the_published_schemas` above.
    """
    etree = pytest.importorskip("lxml.etree")
    location = os.environ.get("ANVILATE_QIF_XSD")
    if not location:
        pytest.skip("set ANVILATE_QIF_XSD to the QIF 3.0 schema package's xsd directory")
    schema_file = Path(location) / "QIFApplications" / "QIFDocument.xsd"
    if not schema_file.exists():
        pytest.skip(f"no QIFDocument.xsd under {location}")
    schema = etree.XMLSchema(etree.parse(str(schema_file)))
    sections = _sections()
    document = export_qif_results(
        sections,
        part_name="lug-01",
        spec_digest="sha256:abc123",
        bom=_bom(),
        authorization=_auth(sections),
        characteristics=_marked_table(),
    )
    parsed = etree.fromstring(document.encode("utf-8"))
    assert schema.validate(parsed), "\n".join(str(e) for e in schema.error_log)


def test_one_number_reaches_the_table_the_balloon_and_the_document():
    """The point of the whole feature, checked across all three consumers at once.

    Each surface was pinned on its own above, which is exactly the shape of gap this repo
    has been caught by before: every consumer correct against its own fixture and no test
    that they agree. A renumbering, or a balloon built from a row index rather than the
    characteristic's number, passes every other test in this file and in test_fcf.py.
    """
    pytest.importorskip("ezdxf")
    from anvilate.characteristics import ACCOUNTABILITY_COLUMNS
    from anvilate.export.fcf import balloon_drawing

    table = _marked_table()
    critical = next(row for row in table.rows if row.characteristic.check == "bearing stress")

    # 1. the accountability table
    csv_rows = table.to_csv().splitlines()
    # By the column's own name: an `else 0` fallback would have passed here whatever the
    # table's shape, which is the assertion that cannot fail.
    number_column = ACCOUNTABILITY_COLUMNS.index("number")
    assert csv_rows[0].split(",")[number_column] == "number"
    row = next(line for line in csv_rows[1:] if "pin hole diameter" in line)
    assert row.split(",")[number_column] == str(critical.number)

    # 2. the balloon on the drawing
    balloon = balloon_drawing(critical)
    assert [label.text for label in balloon.labels][0] == str(critical.number)

    # 3. the QIF document
    sections = _sections()
    document = export_qif_results(
        sections,
        part_name="lug-01",
        spec_digest="sha256:abc123",
        bom=_bom(),
        authorization=_auth(sections),
        characteristics=table,
    )
    assert _designators(document)["bearing stress"]["Designator"] == str(critical.number)
