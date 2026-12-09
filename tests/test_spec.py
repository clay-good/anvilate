"""Tests for the Design Spec IR, tracking the spec-ir spec scenarios."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from anvilate.spec import (
    SCHEMA_VERSION,
    AcceptanceCriteria,
    ChainAnalysis,
    ChainLink,
    CircularLocator,
    Constraints,
    DesignSpec,
    DimensionChain,
    GeometricCharacteristic,
    GeometricTolerance,
    HolePattern,
    InterfaceContract,
    InterfaceFrame,
    LoadCase,
    LoadKind,
    Manufacturing,
    ManufacturingProcess,
    MaterialRef,
    Origin,
    Provenanced,
    SpecValidationError,
    StandardComponentInterface,
    ToleranceDimension,
    UnknownReferenceError,
    UnsupportedSchemaVersion,
    ValidationTier,
    dump_spec_yaml,
    json_schema,
    load_spec_yaml,
    parse_spec,
    validate_dimension_graph,
    validate_references,
)
from anvilate.tolerance import FitTolerance, SymmetricTolerance, ToleranceClass
from anvilate.units import Quantity, UnitSystem


def golden_bracket() -> DesignSpec:
    """The golden-path bracket from the spec-ir scenario, as a typed spec."""
    return DesignSpec(
        name="nema23_bracket",
        description="Aluminum bracket mounting a NEMA 23 stepper to a 4040 extrusion.",
        units=Provenanced.stated(UnitSystem.SI),
        material=MaterialRef(ref="AA-6061-T6"),
        manufacturing=Manufacturing(
            process=ManufacturingProcess.CNC_MILLING,
            tolerance_class="medium",
        ),
        interfaces=[
            StandardComponentInterface(ref="NEMA23", tag="motor_pilot_bore"),
            StandardComponentInterface(ref="EXT-4040", tag="extrusion_mount_face"),
        ],
        load_cases=[
            LoadCase(
                name="cantilevered_motor",
                kind=LoadKind.REMOTE_MASS,
                applied_to="motor_pilot_bore",
                remote_mass=Quantity.parse("1.1 kg"),
            ),
        ],
        constraints=Constraints(
            max_mass=Provenanced.stated(Quantity.parse("150 g")),
            min_safety_factor=Provenanced.stated(2.0),
        ),
        acceptance=AcceptanceCriteria(
            tiers=[ValidationTier.T0_GEOMETRY, ValidationTier.T1_ANALYTICAL],
        ),
    )


# --- Requirement: Complete engineering intent coverage (golden-path bracket) ---


def test_golden_bracket_every_fact_has_a_typed_field():
    spec = golden_bracket()
    assert spec.material.ref == "AA-6061-T6"
    assert spec.manufacturing.process is ManufacturingProcess.CNC_MILLING
    assert {i.ref for i in spec.interfaces} == {"NEMA23", "EXT-4040"}
    assert spec.load_cases[0].remote_mass.has_dimension("[mass]")
    assert spec.constraints.max_mass.value.to("g").magnitude == pytest.approx(150)
    assert spec.constraints.min_safety_factor.value == 2.0
    assert ValidationTier.T1_ANALYTICAL in spec.acceptance.tiers


def test_static_load_case_requires_a_force():
    with pytest.raises(ValidationError, match="needs a force"):
        LoadCase(name="tip_push", kind=LoadKind.STATIC, applied_to="tip")


def test_quasi_static_load_case_requires_force_and_factor():
    # Force present but no factor is still incomplete.
    with pytest.raises(ValidationError, match="quasi_static_factor"):
        LoadCase(
            name="shock",
            kind=LoadKind.QUASI_STATIC,
            applied_to="tip",
            force=Quantity.parse("50 N"),
        )
    # Both present is well-formed.
    ok = LoadCase(
        name="shock",
        kind=LoadKind.QUASI_STATIC,
        applied_to="tip",
        force=Quantity.parse("50 N"),
        quasi_static_factor=2.5,
    )
    assert ok.quasi_static_factor == 2.5


def test_remote_mass_load_case_requires_a_mass():
    with pytest.raises(ValidationError, match="needs a remote_mass"):
        LoadCase(name="motor", kind=LoadKind.REMOTE_MASS, applied_to="bore")


def test_combination_loads_aggregates_classified_cases_for_the_engine():
    from anvilate.loads import LoadNature, asce7_lrfd_basic

    def _case(name, nature, force):
        return LoadCase(
            name=name,
            kind=LoadKind.STATIC,
            applied_to="deck",
            force=Quantity.parse(force),
            nature=nature,
        )

    spec = golden_bracket().model_copy(
        update={
            "load_cases": [
                _case("self_weight", LoadNature.DEAD, "10 kN"),
                _case("dead_equipment", LoadNature.DEAD, "10 kN"),  # summed with the above
                _case("occupancy", LoadNature.LIVE, "50 kN"),
                _case("wind_uplift", LoadNature.WIND, "-40 kN"),
                # An unclassified case is not part of any combination.
                LoadCase(
                    name="handling",
                    kind=LoadKind.STATIC,
                    applied_to="tip",
                    force=Quantity.parse("5 kN"),
                ),
            ]
        }
    )
    loads = spec.combination_loads()
    assert loads[LoadNature.DEAD] == pytest.approx(20_000.0)  # 10 + 10 kN, in N
    assert loads[LoadNature.LIVE] == pytest.approx(50_000.0)
    assert loads[LoadNature.WIND] == pytest.approx(-40_000.0)  # sign carries through
    assert LoadNature.SNOW not in loads  # not declared

    # The mapping feeds the combination engine directly — the whole point.
    governing, _ = asce7_lrfd_basic().governing(loads)
    assert governing.name.startswith("LRFD")


def test_combination_basis_resolves_to_its_generator_and_drives_the_flow():
    from anvilate.loads import LoadNature

    # No basis declared -> no combination set (per-case evaluation, as before).
    assert golden_bracket().combination_set() is None

    def _case(name, nature, force):
        return LoadCase(
            name=name,
            kind=LoadKind.STATIC,
            applied_to="deck",
            force=Quantity.parse(force),
            nature=nature,
        )

    spec = golden_bracket().model_copy(
        update={
            "combination_basis": "asce7_lrfd",
            "load_cases": [
                _case("dead", LoadNature.DEAD, "20 kN"),
                _case("live", LoadNature.LIVE, "50 kN"),
            ],
        }
    )
    combos = spec.combination_set()
    assert combos is not None and combos.basis.startswith("ASCE 7-22 LRFD")
    # The spec-driven flow: its own loads through its own declared combination set.
    governing, demand = combos.governing(spec.combination_loads())
    assert governing.name.startswith("LRFD")
    assert demand > 0
    # ASD resolves to the allowable-stress set.
    asd = spec.model_copy(update={"combination_basis": "asce7_asd"}).combination_set()
    assert asd.basis.startswith("ASCE 7-22 ASD")


def test_every_basis_the_field_accepts_resolves_to_its_own_set():
    """The dispatch is total over the field's Literal, and each member gets its own set.

    `combination_set` was an if-chain whose tail was the ASD seismic set, reached by
    elimination. Every one of the four bases had a test, and a fifth member added to the
    Literal -- ASCE 7 §2.3.6's overstrength combinations are the obvious next one -- would
    have resolved to ASD seismic under its own name while all of them still passed. A
    document screened against the wrong combination set is the wrong-answer shape this
    library spends its length refusing, and it would have carried a citation.

    So the members come from the annotation and each is pinned to the exact basis string of
    the set it resolves to. A new member fails here until it is given a branch and a line.
    """
    import typing

    from anvilate.loads import LoadNature

    expected = {
        "asce7_lrfd": "ASCE 7-22 LRFD (strength)",
        "asce7_asd": "ASCE 7-22 ASD (allowable stress)",
        "asce7_lrfd_seismic": "ASCE 7-22 LRFD (seismic)",
        "asce7_asd_seismic": "ASCE 7-22 ASD (seismic)",
    }
    annotation = DesignSpec.model_fields["combination_basis"].annotation
    declared = {
        member
        for argument in typing.get_args(annotation)
        for member in typing.get_args(argument)
        if isinstance(member, str)
    }
    assert declared == set(expected), sorted(declared)

    base = golden_bracket().model_copy(
        update={
            "seismic_design_acceleration": 0.6,
            "load_cases": [
                LoadCase(
                    name="dead",
                    kind=LoadKind.STATIC,
                    applied_to="deck",
                    force=Quantity.parse("60 kN"),
                    nature=LoadNature.DEAD,
                )
            ],
        }
    )
    for basis, names_itself in sorted(expected.items()):
        resolved = base.model_copy(update={"combination_basis": basis}).combination_set()
        assert resolved is not None, basis
        assert resolved.basis == names_itself, (basis, resolved.basis)
        # And the declared basis always resolves to a set, which is what lets the screening
        # module treat a None here as unreachable.
        assert base.model_copy(update={"combination_basis": basis}).combination_evidence()


def test_a_basis_the_dispatch_has_no_branch_for_says_so():
    """The tail of the dispatch, exercised the only way a caller can reach it.

    Two doors are shut: the field's Literal refuses an unknown basis, and this library's
    `model_copy` re-validates rather than trusting the update, so neither path can carry one
    in. `model_construct` is pydantic's documented way past validation, which makes it the
    one way to ask what the tail does -- and the answer has to be a complaint about the
    library, not a combination set chosen by elimination.
    """
    spec = DesignSpec.model_construct(
        combination_basis="asce7_lrfd_overstrength",
        seismic_design_acceleration=0.6,
        seismic_redundancy_factor=1.0,
    )
    with pytest.raises(RuntimeError, match="has no combination set"):
        spec.combination_set()
    # The shut doors, so this test keeps describing a tail nothing else can reach.
    with pytest.raises(ValueError, match="asce7_lrfd"):
        golden_bracket().model_copy(update={"combination_basis": "asce7_lrfd_overstrength"})


def test_seismic_combination_basis_resolves_with_its_parameters():
    from anvilate.loads import LoadNature

    base = golden_bracket().model_copy(
        update={
            "load_cases": [
                LoadCase(
                    name="dead",
                    kind=LoadKind.STATIC,
                    applied_to="deck",
                    force=Quantity.parse("60 kN"),
                    nature=LoadNature.DEAD,
                ),
                LoadCase(
                    name="quake",
                    kind=LoadKind.STATIC,
                    applied_to="deck",
                    force=Quantity.parse("180 kN"),
                    nature=LoadNature.SEISMIC,
                ),
            ],
        }
    )
    # A seismic basis needs S_DS declared, or it refuses rather than guessing.
    with pytest.raises(ValueError, match="seismic_design_acceleration"):
        base.model_copy(update={"combination_basis": "asce7_lrfd_seismic"}).combination_set()
    # With S_DS and ρ it resolves to the §2.3.6 seismic set and drives the flow.
    spec = base.model_copy(
        update={
            "combination_basis": "asce7_lrfd_seismic",
            "seismic_design_acceleration": 1.0,
            "seismic_redundancy_factor": 1.3,
        }
    )
    combos = spec.combination_set()
    assert combos is not None and "seismic" in combos.basis.lower()
    governing, _ = combos.governing(spec.combination_loads(), minimize=True)
    assert governing.name.startswith("LRFD 7")  # the reduced-dead reversal case

    # The ASD-seismic dispatch was dead: asce7_asd_seismic is tested directly in test_loads, but
    # the SPEC wiring to it never ran, so returning the LRFD set instead left the suite green --
    # a spec asking for allowable-stress combinations would have silently received strength ones.
    asd = base.model_copy(
        update={
            "combination_basis": "asce7_asd_seismic",
            "seismic_design_acceleration": 0.9,
            "seismic_redundancy_factor": 1.3,
        }
    ).combination_set()
    assert asd is not None
    assert asd.basis == "ASCE 7-22 ASD (seismic)"
    # Ten ASD combinations, not the four LRFD ones -- the count alone separates the two sets.
    names = [c.name for c in asd.combinations]
    assert len(names) == 10
    assert all(name.startswith("ASD") for name in names)
    assert "ASD 8 (+E)" in names and "ASD 8 (-E)" in names


def test_load_case_nature_is_optional_and_classifies_by_asce_symbol():
    from anvilate.loads import LoadNature

    # Unclassified by default — a spec that ignores combinations leaves it None.
    plain = LoadCase(
        name="tip_push", kind=LoadKind.STATIC, applied_to="tip", force=Quantity.parse("50 N")
    )
    assert plain.nature is None
    # A case can be tagged with its load nature for combination factoring.
    wind = LoadCase(
        name="gust",
        kind=LoadKind.STATIC,
        applied_to="face",
        force=Quantity.parse("-40 kN"),
        nature=LoadNature.WIND,
    )
    assert wind.nature is LoadNature.WIND
    # It round-trips through the model dump/validate.
    assert LoadCase.model_validate(wind.model_dump()).nature is LoadNature.WIND


# --- Requirement: General tolerances by default, explicit overrides ---


def test_general_tolerance_class_parsed_from_manufacturing():
    assert golden_bracket().general_tolerance_class() is ToleranceClass.MEDIUM
    coarse = golden_bracket().model_copy(
        update={
            "manufacturing": Manufacturing(
                process=ManufacturingProcess.CNC_MILLING, tolerance_class="c"
            )
        }
    )
    assert coarse.general_tolerance_class() is ToleranceClass.COARSE


def test_general_tolerance_class_defaults_to_medium_when_unstated():
    # A spec that says nothing about tolerances is governed by ISO 2768 medium.
    unstated = golden_bracket().model_copy(
        update={"manufacturing": Manufacturing(process=ManufacturingProcess.CNC_MILLING)}
    )
    assert unstated.general_tolerance_class() is ToleranceClass.MEDIUM


def test_effective_tolerance_falls_back_to_general_class():
    # An untoleranced feature is governed by the spec's general class, resolved at
    # its nominal and carrying the ISO 2768 citation. 35 mm under medium => ±0.3 mm.
    band = golden_bracket().effective_tolerance("untoleranced_face", Quantity.parse("35 mm"))
    assert band.upper.to("mm").magnitude == pytest.approx(0.3)
    assert band.lower.to("mm").magnitude == pytest.approx(-0.3)
    assert band.label == "ISO 2768-m"
    assert band.source and "2768" in band.source


def test_effective_tolerance_explicit_overrides_general():
    # A declared dimension wins over the general class for its tag.
    spec = golden_bracket().model_copy(
        update={
            "dimensions": [
                ToleranceDimension(
                    tag="bore",
                    nominal=Quantity.parse("22 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.05 mm")),
                ),
            ]
        }
    )
    band = spec.effective_tolerance("bore", Quantity.parse("22 mm"))
    assert band.upper.to("mm").magnitude == pytest.approx(0.05)
    assert band.lower.to("mm").magnitude == pytest.approx(-0.05)
    assert band.source is None  # a user-declared ± band cites no standard


# --- Requirement: Typed, schema-validated document ---


def test_valid_spec_round_trips_through_yaml():
    spec = golden_bracket()
    text = dump_spec_yaml(spec)
    reloaded = load_spec_yaml(text)
    assert reloaded == spec


def test_unknown_key_rejected_with_path():
    data = dump_and_load_dict(golden_bracket())
    data["manufacturing"]["bogus_field"] = 1
    with pytest.raises(SpecValidationError) as exc:
        parse_spec(data)
    assert any("manufacturing" in e["loc"] for e in exc.value.errors)


def test_units_inconsistency_rejected_with_path():
    data = dump_and_load_dict(golden_bracket())
    # A mass constraint given a length quantity must be rejected.
    data["constraints"]["max_mass"]["value"] = {"magnitude": 10, "unit": "mm"}
    with pytest.raises(SpecValidationError) as exc:
        parse_spec(data)
    assert any("max_mass" in e["loc"] for e in exc.value.errors)


# --- Requirement: References resolve against curated databases ---


def test_known_references_resolve():
    validate_references(golden_bracket())  # does not raise


def test_unknown_material_rejected_with_suggestions():
    from anvilate.refusal import RefusalError

    spec = golden_bracket().model_copy(update={"material": MaterialRef(ref="AA-6061-T7")})
    with pytest.raises(UnknownReferenceError) as exc:
        validate_references(spec)
    assert isinstance(exc.value, RefusalError)
    assert isinstance(exc.value, ValueError), "the public exception hierarchy changed"
    assert "AA-6061-T6" in exc.value.suggestions
    assert len(exc.value.remedies) == 1
    remedy = exc.value.remedies[0]
    assert remedy.action == "replace"
    assert remedy.subject == "the unknown material reference 'AA-6061-T7'"
    assert "live material registry" in remedy.source
    assert "AA-6061-T6" in remedy.source


def test_unknown_component_rejected():
    spec = golden_bracket().model_copy(
        update={"interfaces": [StandardComponentInterface(ref="NEMA99", tag="bore")]}
    )
    with pytest.raises(UnknownReferenceError) as refused:
        validate_references(spec)
    remedy = refused.value.remedies[0]
    assert remedy.subject == "the unknown component reference 'NEMA99'"
    assert "live component registry" in remedy.source


# --- Requirement: Assumption provenance ---


def test_default_requires_rationale():
    ok = Provenanced.default(2.0, rationale="standard screening default; edit to override")
    assert ok.origin is Origin.DEFAULT
    with pytest.raises(ValueError, match="a defaulted value must carry a"):
        Provenanced(value=2.0, origin=Origin.DEFAULT)  # no rationale


def test_a_bare_value_is_refused_by_naming_what_to_write():
    """The likeliest spec-authoring mistake, and the answer it used to get.

    `units: SI` is the natural thing to write in a YAML document, and every provenanced
    field in the IR answered it with pydantic's own
    `Input should be a valid dictionary or instance of Provenanced[UnitSystem]` — a Python
    generic reported to somebody holding a YAML file, on `anvilate check` and on the MCP
    `compile_spec` surface alike. The refusal now names the shape to write, the origins
    that are legal, and the one that needs a rationale besides.
    """
    with pytest.raises(ValidationError, match="It is not filled in for") as refused:
        DesignSpec(
            name="bracket",
            description="A bracket.",
            units="SI",
            material=MaterialRef(ref="ASTM-A36"),
            manufacturing=Manufacturing(process=ManufacturingProcess.SHEET_METAL),
            acceptance=AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL]),
        )
    message = str(refused.value)
    assert "origin: user_stated" in message, message
    assert "'SI'" in message, "the refusal does not quote back the value it was handed"
    for origin in Origin:
        assert origin.value in message, f"{origin.value} is legal and the refusal omits it"
    # And it says so without inventing one: a bare value is not silently user_stated.
    assert "not filled in for you" in message


def test_a_bare_value_is_not_quietly_taken_as_user_stated():
    """The other half. Coercing `SI` to `user_stated` would make the document parse and
    would record an origin nobody claimed — the one thing this wrapper exists to prevent."""
    for candidate in ("SI", 2.0, 0, None, ["SI"], UnitSystem.SI):
        with pytest.raises(ValidationError, match="It is not filled in for"):
            Provenanced[UnitSystem].model_validate(candidate)
    # A mapping and an existing instance both still pass straight through.
    assert Provenanced[float].model_validate({"value": 2.0, "origin": "user_stated"}).value == 2.0
    stated = Provenanced.stated(UnitSystem.SI)
    assert Provenanced[UnitSystem].model_validate(stated) == stated


def test_the_cli_page_shows_a_provenanced_value_the_parser_accepts():
    """`docs/headless-cli.md` prints the wrong form beside the right one. The right one is
    the line a reader copies, so it is loaded and validated rather than read."""
    import re

    import yaml

    page = (Path(__file__).resolve().parent.parent / "docs" / "headless-cli.md").read_text()
    blocks = re.findall(r"```yaml\n(.*?)```", page, re.S)
    # Addressed by its own content, not by being the first YAML block on the page: a block
    # added anywhere above it used to silently become the thing under test, and one was.
    #
    # The two forms are also two blocks now. They were one, with `units:` written twice and
    # the right form second, which worked only because PyYAML keeps the last of two equal
    # keys — the exact behaviour `_StrictSpecLoader` exists to refuse, printed on the page
    # that documents the refusal, in the block a reader is invited to copy.
    shown = [yaml.safe_load(block) for block in blocks if "what the IR asks for" in block]
    assert len(shown) == 1, "the provenanced-value block on headless-cli.md has moved"
    shown = shown[0]
    assert set(shown) == {"units"}, shown
    wrong = [yaml.safe_load(b) for b in blocks if "what you would naturally write" in b]
    assert wrong == [{"units": "SI"}], wrong
    loaded = Provenanced[UnitSystem].model_validate(shown["units"])
    assert loaded.value is UnitSystem.SI
    assert loaded.origin is Origin.USER_STATED
    # And the form the page calls wrong really is refused, so the contrast it draws is real.
    with pytest.raises(ValidationError, match="It is not filled in for"):
        Provenanced[UnitSystem].model_validate("SI")


def test_provenance_survives_serialization():
    spec = golden_bracket().model_copy(
        update={
            "constraints": Constraints(
                min_safety_factor=Provenanced.default(
                    2.0, rationale="standard screening default; edit to override"
                )
            )
        }
    )
    reloaded = load_spec_yaml(dump_spec_yaml(spec))
    sf = reloaded.constraints.min_safety_factor
    assert sf.origin is Origin.DEFAULT
    assert "screening" in sf.rationale


# --- Requirement: Reproducible and diffable ---


def test_single_constraint_change_is_a_minimal_diff():
    a = dump_spec_yaml(golden_bracket())
    changed = golden_bracket()
    changed.constraints.max_mass = Provenanced.stated(Quantity.parse("170 g"))
    b = dump_spec_yaml(changed)
    diff_lines = [line for line in _line_diff(a, b) if line.startswith(("+", "-"))]
    # Only the magnitude line changed (150 -> 170).
    assert any("170" in line for line in diff_lines)
    assert not any("min_safety_factor" in line for line in diff_lines if line.startswith("-"))


# --- Requirement: Schema versioning and migration ---


def test_current_version_stamped():
    assert golden_bracket().anvilate_spec == SCHEMA_VERSION


def test_unsupported_major_version_refused():
    from anvilate.refusal import RefusalError

    data = dump_and_load_dict(golden_bracket())
    data["anvilate_spec"] = "2.0.0"
    with pytest.raises(UnsupportedSchemaVersion) as refused:
        parse_spec(data)
    assert isinstance(refused.value, RefusalError)
    assert isinstance(refused.value, ValueError), "the public exception hierarchy changed"
    assert len(refused.value.remedies) == 1
    remedy = refused.value.remedies[0]
    assert remedy.action == "upgrade or migrate"
    assert remedy.subject == "the Design Spec schema declaration 2.0.0"
    assert "supporting 2.0.0" in remedy.source
    assert SCHEMA_VERSION in remedy.source


def test_an_older_minor_loads_and_still_says_which_version_it_is():
    """The version field is a record of what the document is, not an assertion that it
    is current.

    It used to be overwritten with SCHEMA_VERSION unconditionally after the migration
    walk, so a 1.0.0 document came back claiming 1.3.0 with nothing having transformed
    it — and that claim travelled into the evidence bundle, whose spec section is the
    reproducibility record a reviewer reads against the author's own file. The same line
    would have relabelled a migration chain that stalled halfway as fully migrated.
    """
    data = dump_and_load_dict(golden_bracket())
    data["anvilate_spec"] = "1.0.0"  # same major, no migration registered: loads as-is
    spec = parse_spec(data)
    assert spec.anvilate_spec == "1.0.0"


def test_a_minor_version_later_than_this_release_is_refused():
    """A minor bump is backward compatible, not forward.

    A 1.3.0 reader is promised nothing about a document written to a later minor. Its new
    *fields* would be caught by `extra="forbid"` — but only if the document used them, so
    one that happens not to slipped straight through, and nothing here can tell whether a
    later minor changed the MEANING of a field this build already reads. It used to load
    and be relabelled with this release's version, which left a reviewer no trace at all.
    """
    from anvilate.spec import UnsupportedSchemaVersion

    data = dump_and_load_dict(golden_bracket())
    # Derived from this release, not written down: the literal that used to sit here became
    # the CURRENT version the day the schema moved, and the test then asserted that the
    # version this build ships is refused.
    major, minor, patch = (int(part) for part in SCHEMA_VERSION.split("."))
    data["anvilate_spec"] = f"{major}.{minor + 1}.{patch}"
    with pytest.raises(UnsupportedSchemaVersion, match="later than this release knows"):
        parse_spec(data)

    # Refused for being later, not for being unequal: the current version still loads.
    data["anvilate_spec"] = SCHEMA_VERSION
    assert parse_spec(data).anvilate_spec == SCHEMA_VERSION


@pytest.mark.parametrize(
    ("declared", "reason"),
    [
        (1.18, "must be a quoted version string; got 1.18. Unquoted, YAML reads 1.10 as 1.1"),
        (1, "must be a quoted version string; got 1. Unquoted"),
        (None, "must be a quoted version string; got None, so write it"),
        ("banana", "must be a version of dotted numbers"),
        ("", "must be a version of dotted numbers"),
        ("1.18.0 ", "must be a version of dotted numbers"),
    ],
)
def test_a_version_that_is_not_dotted_numbers_is_refused_in_words(declared, reason):
    """``anvilate_spec: 1.18`` unquoted is a YAML float, and it reached ``version.split``
    as an internal AttributeError; a malformed string reached ``int()`` and was refused
    as "invalid literal for int() with base 10". Coercing the float is not the fix,
    because YAML has already turned 1.10 into 1.1 by the time it arrives."""
    data = dump_and_load_dict(golden_bracket())
    data["anvilate_spec"] = declared
    with pytest.raises(UnsupportedSchemaVersion, match=re.escape(reason)) as refused:
        parse_spec(data)
    assert "int()" not in str(refused.value)
    assert f'anvilate_spec: "{SCHEMA_VERSION}"' in str(refused.value) or isinstance(declared, str)


# --- JSON Schema surface ---


def test_json_schema_generates():
    schema = json_schema()
    assert schema["title"] == "DesignSpec"
    assert "material" in schema["properties"]


# --- Interface contracts publishable ---


def test_interface_contract_publishable():
    spec = golden_bracket().model_copy(
        update={
            "exports": [
                InterfaceContract(
                    name="mount_pattern",
                    mating_plane="extrusion_mount_face",
                    pattern=HolePattern(
                        diameter=Quantity.parse("40 mm"),
                        hole_count=4,
                        hole_size=Quantity.parse("5 mm"),
                    ),
                )
            ]
        }
    )
    reloaded = load_spec_yaml(dump_spec_yaml(spec))
    assert reloaded.exports[0].name == "mount_pattern"


def test_interface_contract_can_publish_a_frame_and_in_plane_hole_centers():
    contract = InterfaceContract(
        name="mount_pattern",
        mating_plane="extrusion_mount_face",
        pattern=HolePattern(
            diameter=Quantity.parse("40 mm"),
            hole_count=2,
            hole_size=Quantity.parse("5 mm"),
            hole_centers=(
                (Quantity.parse("-20 mm"), Quantity.parse("0 mm")),
                (Quantity.parse("20 mm"), Quantity.parse("0 mm")),
            ),
        ),
        frame=InterfaceFrame(
            origin=(Quantity.parse("0 mm"), Quantity.parse("0 mm"), Quantity.parse("10 mm")),
            x_axis=(1, 0, 0),
            y_axis=(0, 1, 0),
            normal=(0, 0, 1),
        ),
    )

    assert contract.pattern.hole_centers is not None
    assert contract.pattern.hole_centers[1][0].to("mm").magnitude == 20


def test_hole_pattern_center_count_and_interface_frame_are_validated():
    with pytest.raises(ValidationError, match="2 holes but 1 in-plane centers"):
        HolePattern(
            diameter=Quantity.parse("40 mm"),
            hole_count=2,
            hole_size=Quantity.parse("5 mm"),
            hole_centers=((Quantity.parse("0 mm"), Quantity.parse("0 mm")),),
        )
    with pytest.raises(ValidationError, match="cross y_axis must equal normal"):
        InterfaceFrame(
            origin=(Quantity.parse("0 mm"),) * 3,
            x_axis=(1, 0, 0),
            y_axis=(0, -1, 0),
            normal=(0, 0, 1),
        )


def test_circular_locator_requires_positive_length_dimensions():
    with pytest.raises(ValidationError, match="circular-locator diameter must be positive"):
        CircularLocator(
            kind="bore",
            diameter=Quantity.parse("0 mm"),
            axial_extent=Quantity.parse("10 mm"),
        )
    with pytest.raises(ValidationError, match="only a counterbore locator"):
        CircularLocator(
            kind="counterbore",
            diameter=Quantity.parse("30 mm"),
            axial_extent=Quantity.parse("3 mm"),
        )
    with pytest.raises(ValidationError, match="smaller than its recess"):
        CircularLocator(
            kind="counterbore",
            diameter=Quantity.parse("30 mm"),
            axial_extent=Quantity.parse("3 mm"),
            through_diameter=Quantity.parse("30 mm"),
        )


def test_hole_pattern_rejects_non_positive_dimensions():
    # A bolt-circle diameter or hole size of zero/negative is not real geometry.
    with pytest.raises(ValidationError, match="hole-pattern hole_size must be positive"):
        HolePattern(
            diameter=Quantity.parse("40 mm"),
            hole_count=4,
            hole_size=Quantity.parse("0 mm"),
        )
    with pytest.raises(ValidationError, match="hole-pattern diameter must be positive"):
        HolePattern(
            diameter=Quantity.parse("-40 mm"),
            hole_count=4,
            hole_size=Quantity.parse("5 mm"),
        )


def test_envelope_rejects_non_positive_extent():
    from anvilate.spec import Envelope

    with pytest.raises(ValidationError, match="envelope z extent must be positive"):
        Envelope(x=Quantity.parse("50 mm"), y=Quantity.parse("50 mm"), z=Quantity.parse("0 mm"))


def test_acceptance_criteria_rejects_duplicate_tiers():
    with pytest.raises(ValidationError, match="tiers must be unique"):
        AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL, ValidationTier.T1_ANALYTICAL])


def test_acceptance_criteria_rejects_non_positive_max_displacement():
    with pytest.raises(ValidationError, match="max_displacement must be positive"):
        AcceptanceCriteria(
            tiers=[ValidationTier.T3_FEA],
            max_displacement=Quantity.parse("0 mm"),
        )


def test_constraints_reject_nonsensical_bounds():
    # A non-positive safety factor, mass budget, or cost cap is not a satisfiable
    # constraint — reject it at construction.
    with pytest.raises(ValidationError, match="min_safety_factor must be positive"):
        Constraints(min_safety_factor=Provenanced.stated(-1.0))
    with pytest.raises(ValidationError, match="max_mass must be positive"):
        Constraints(max_mass=Provenanced.stated(Quantity.parse("0 g")))
    with pytest.raises(ValidationError, match="max_cost must be positive"):
        Constraints(max_cost=Provenanced.stated(0.0))


# --- Requirement: Typed explicit tolerances and fits on the IR ---


def test_spec_carries_typed_toleranced_dimensions():
    # A spec declares explicit per-dimension tolerances as typed fields; each
    # resolves to the common band the drawing and DFM layers read.
    spec = golden_bracket().model_copy(
        update={
            "dimensions": [
                ToleranceDimension(
                    tag="motor_pilot_bore",
                    nominal=Quantity.parse("22 mm"),
                    tolerance=FitTolerance(designation="H7"),
                ),
                ToleranceDimension(
                    tag="mount_face_thickness",
                    nominal=Quantity.parse("6 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.1 mm")),
                ),
            ]
        }
    )
    # The fit resolves through the encoded ISO 286 tables, with its citation.
    bore = spec.dimensions[0].resolve()
    assert bore.label == "H7"
    assert bore.source is not None
    assert bore.lower.to("mm").magnitude == pytest.approx(0.0)
    # The symmetric band resolves to ±0.1 mm.
    face = spec.dimensions[1].resolve()
    assert face.upper.to("mm").magnitude == pytest.approx(0.1)
    assert face.lower.to("mm").magnitude == pytest.approx(-0.1)


def test_check_tolerances_manufacturable_flags_the_unachievable_ones():
    # Scenario: a tolerance tighter than the CNC-milling floor (0.05 mm band) is
    # flagged; a looser one passes. The screen is keyed by dimension tag.
    spec = golden_bracket().model_copy(
        update={
            "dimensions": [
                ToleranceDimension(
                    tag="loose_slot",
                    nominal=Quantity.parse("20 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.1 mm")),
                ),
                ToleranceDimension(
                    tag="press_seat",
                    nominal=Quantity.parse("10 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.01 mm")),
                ),
            ]
        }
    )
    checks = spec.check_tolerances_manufacturable()
    assert set(checks) == {"loose_slot", "press_seat"}
    assert checks["loose_slot"].achievable is True
    assert checks["press_seat"].achievable is False
    # The scorecard failures are the un-achievable tags.
    failures = {tag for tag, c in checks.items() if not c.achievable}
    assert failures == {"press_seat"}


def test_check_tolerances_manufacturable_empty_without_declarations():
    # No explicit tolerances declared → nothing to screen.
    assert golden_bracket().check_tolerances_manufacturable() == {}


def test_suggest_processes_for_tight_tolerances_completes_the_dfm_scenario():
    # Scenario: an unachievable milling tolerance suggests changing the process.
    # A ±0.01 mm (0.02 band) press seat can't be milled but the finishing floors
    # hold it; a ±0.1 mm slot is fine on milling and so raises no suggestion.
    spec = golden_bracket().model_copy(
        update={
            "dimensions": [
                ToleranceDimension(
                    tag="loose_slot",
                    nominal=Quantity.parse("20 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.1 mm")),
                ),
                ToleranceDimension(
                    tag="press_seat",
                    nominal=Quantity.parse("10 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.01 mm")),
                ),
            ]
        }
    )
    suggestions = spec.suggest_processes_for_tight_tolerances()
    # Only the failing tag appears; the achievable one raises no suggestion.
    assert set(suggestions) == {"press_seat"}
    holders = suggestions["press_seat"]
    assert set(holders) == {"reaming", "grinding", "wire_edm"}
    assert "cnc_milling" not in holders  # the already-declared process is excluded


def test_suggest_processes_empty_when_tolerance_needs_relaxing():
    # A ±0.001 mm (0.002 band) tolerance is below every process floor: the empty
    # suggestion list means "relax the tolerance", the scenario's other branch.
    spec = golden_bracket().model_copy(
        update={
            "dimensions": [
                ToleranceDimension(
                    tag="impossible",
                    nominal=Quantity.parse("10 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.001 mm")),
                ),
            ]
        }
    )
    suggestions = spec.suggest_processes_for_tight_tolerances()
    assert suggestions == {"impossible": []}


def test_toleranced_dimensions_round_trip_through_yaml():
    spec = golden_bracket().model_copy(
        update={
            "dimensions": [
                ToleranceDimension(
                    tag="motor_pilot_bore",
                    nominal=Quantity.parse("22 mm"),
                    tolerance=FitTolerance(designation="H7"),
                ),
            ]
        }
    )
    reloaded = load_spec_yaml(dump_spec_yaml(spec))
    assert reloaded == spec
    assert isinstance(reloaded.dimensions[0].tolerance, FitTolerance)


def test_toleranced_dimension_rejects_unknown_key():
    data = dump_and_load_dict(
        golden_bracket().model_copy(
            update={
                "dimensions": [
                    ToleranceDimension(
                        tag="motor_pilot_bore",
                        nominal=Quantity.parse("22 mm"),
                        tolerance=FitTolerance(designation="H7"),
                    ),
                ]
            }
        )
    )
    data["dimensions"][0]["bogus"] = 1
    with pytest.raises(SpecValidationError) as exc:
        parse_spec(data)
    assert any("dimensions" in e["loc"] for e in exc.value.errors)


def test_toleranced_dimension_rejects_non_length_nominal():
    with pytest.raises(Exception, match="length"):
        ToleranceDimension(
            tag="bad",
            nominal=Quantity.parse("22 kg"),
            tolerance=FitTolerance(designation="H7"),
        )


# --- Requirement: One-dimensional tolerance stack-up over a declared chain ---


def _bracket_with_chain() -> DesignSpec:
    # Scenario: a chain from the mount face (+) through the flange thickness (-)
    # to the motor pilot seat (-), required clearance 0.1-0.5 mm.
    return golden_bracket().model_copy(
        update={
            "dimensions": [
                ToleranceDimension(
                    tag="mount_face",
                    nominal=Quantity.parse("20 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.05 mm")),
                ),
                ToleranceDimension(
                    tag="flange_thickness",
                    nominal=Quantity.parse("12 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.03 mm")),
                ),
                ToleranceDimension(
                    tag="pilot_seat",
                    nominal=Quantity.parse("7.7 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.02 mm")),
                ),
            ],
            "chains": [
                DimensionChain(
                    name="motor_seat_gap",
                    links=[
                        ChainLink(dimension="mount_face", direction=1),
                        ChainLink(dimension="flange_thickness", direction=-1),
                        ChainLink(dimension="pilot_seat", direction=-1),
                    ],
                    required_min=Quantity.parse("0.1 mm"),
                    required_max=Quantity.parse("0.5 mm"),
                ),
            ],
        }
    )


def test_declared_chain_builds_and_analyzes():
    spec = _bracket_with_chain()
    chain = spec.chains[0]
    stack = chain.build(spec.dimensions)

    wc = stack.worst_case()
    assert wc.nominal.to("mm").magnitude == pytest.approx(0.3)
    # Worst-case gap [0.20, 0.40] satisfies the required 0.1-0.5 mm clearance.
    assert wc.satisfies(chain.required_min, chain.required_max) is True
    # Ranked widest-share first — the mount face carries the widest tolerance.
    assert wc.contributions[0].name == "mount_face"


def test_declared_chain_rejects_unknown_dimension_tag():
    spec = _bracket_with_chain()
    broken = spec.chains[0].model_copy(
        update={"links": [ChainLink(dimension="does_not_exist", direction=1)]}
    )
    with pytest.raises(KeyError, match="does_not_exist"):
        broken.build(spec.dimensions)


def test_chain_analyze_reports_ranges_and_pass_fail():
    # Scenario: interface gap stack-up — one call yields both ranges, the pass/fail
    # against the chain's own requirement, and the ranked contributions.
    spec = _bracket_with_chain()
    analysis = spec.chains[0].analyze(spec.dimensions)

    assert isinstance(analysis, ChainAnalysis)
    assert analysis.name == "motor_seat_gap"
    # Worst-case gap [0.20, 0.40] and the tighter RSS gap both fit 0.1-0.5 mm.
    assert analysis.worst_case.nominal.to("mm").magnitude == pytest.approx(0.3)
    assert analysis.worst_case.lower.to("mm").magnitude == pytest.approx(0.20)
    assert analysis.worst_case.upper.to("mm").magnitude == pytest.approx(0.40)
    assert analysis.rss.width.to("mm").magnitude < analysis.worst_case.width.to("mm").magnitude
    assert analysis.worst_case_passes is True
    assert analysis.rss_passes is True
    assert analysis.passes is True
    # Ranked widest-share first — the mount face carries the widest tolerance.
    assert analysis.worst_case.contributions[0].name == "mount_face"


def test_chain_analyze_fails_when_worst_case_violates_requirement():
    # Scenario: stack-up failure — tighten the floor past the worst-case lower
    # bound and the chain fails on worst-case while RSS still fits.
    spec = _bracket_with_chain()
    chain = spec.chains[0].model_copy(update={"required_min": Quantity.parse("0.23 mm")})
    analysis = chain.analyze(spec.dimensions)

    assert analysis.worst_case_passes is False
    assert analysis.passes is False
    # RSS lower bound (~0.238) clears 0.23, so the realistic range still fits.
    assert analysis.rss_passes is True


def test_chain_analyze_str_renders_verdict():
    spec = _bracket_with_chain()
    assert "PASS" in str(spec.chains[0].analyze(spec.dimensions))


def test_chain_analyze_rejects_unknown_dimension_tag():
    spec = _bracket_with_chain()
    broken = spec.chains[0].model_copy(
        update={"links": [ChainLink(dimension="does_not_exist", direction=1)]}
    )
    with pytest.raises(KeyError, match="does_not_exist"):
        broken.analyze(spec.dimensions)


def test_chain_predict_yield_scores_against_requirement():
    spec = _bracket_with_chain()
    chain = spec.chains[0]
    # Worst-case gap [0.20, 0.40] sits well inside 0.1-0.5 mm: ~all pass.
    assert chain.predict_yield(spec.dimensions, 20000, seed=4) == pytest.approx(1.0, abs=1e-3)
    # Tighten the floor above the mean gap and only part of the run passes.
    tight = chain.model_copy(update={"required_min": Quantity.parse("0.30 mm")})
    partial = tight.predict_yield(spec.dimensions, 20000, seed=4)
    assert 0.4 < partial < 0.6


def test_chain_predict_yield_rejects_unknown_dimension_tag():
    spec = _bracket_with_chain()
    broken = spec.chains[0].model_copy(
        update={"links": [ChainLink(dimension="does_not_exist", direction=1)]}
    )
    with pytest.raises(KeyError, match="does_not_exist"):
        broken.predict_yield(spec.dimensions, 100, seed=0)


def test_spec_analyze_chains_rolls_up_every_declared_chain():
    spec = _bracket_with_chain()
    analyses = spec.analyze_chains()
    assert [a.name for a in analyses] == ["motor_seat_gap"]
    assert all(isinstance(a, ChainAnalysis) for a in analyses)
    assert analyses[0].passes is True
    # A spec with no chains rolls up to an empty list, not an error.
    assert spec.model_copy(update={"chains": []}).analyze_chains() == []


def test_chain_rejects_inverted_required_band():
    # An inverted clearance band (max below min) is nonsensical and is rejected
    # at construction, naming the chain — no silently-unsatisfiable requirement.
    with pytest.raises(ValidationError, match="required_max"):
        DimensionChain(
            name="bad_gap",
            links=[ChainLink(dimension="mount_face", direction=1)],
            required_min=Quantity.parse("0.5 mm"),
            required_max=Quantity.parse("0.1 mm"),
        )


def test_chain_round_trips_through_yaml():
    spec = _bracket_with_chain()
    reloaded = load_spec_yaml(dump_spec_yaml(spec))
    assert reloaded == spec
    assert reloaded.chains[0].links[1].direction == -1


def test_geometric_tolerance_position_with_datums():
    # Scenario: a position tolerance on the mating hole pattern references datums.
    gt = GeometricTolerance(
        characteristic=GeometricCharacteristic.POSITION,
        tolerance=Quantity.parse("0.1 mm"),
        feature="mounting_holes",
        datums=["A", "B", "C"],
        diametral=True,
    )
    assert gt.datums == ["A", "B", "C"]
    assert "⌀" in str(gt)
    assert "A|B|C" in str(gt)


def test_flatness_rejects_datum_reference():
    # Flatness is a form control and references no datum.
    with pytest.raises(ValidationError, match="form control"):
        GeometricTolerance(
            characteristic=GeometricCharacteristic.FLATNESS,
            tolerance=Quantity.parse("0.05 mm"),
            feature="base_face",
            datums=["A"],
        )


def test_perpendicularity_requires_a_datum():
    with pytest.raises(ValidationError, match="requires at least one datum"):
        GeometricTolerance(
            characteristic=GeometricCharacteristic.PERPENDICULARITY,
            tolerance=Quantity.parse("0.05 mm"),
            feature="side_wall",
        )


def test_cylindricity_is_a_form_control_rejecting_datums():
    # Cylindricity, like flatness, controls form and references no datum.
    gt = GeometricTolerance(
        characteristic=GeometricCharacteristic.CYLINDRICITY,
        tolerance=Quantity.parse("0.02 mm"),
        feature="shaft_journal",
    )
    assert not gt.datums
    with pytest.raises(ValidationError, match="form control"):
        GeometricTolerance(
            characteristic=GeometricCharacteristic.CYLINDRICITY,
            tolerance=Quantity.parse("0.02 mm"),
            feature="shaft_journal",
            datums=["A"],
        )


def test_runout_controls_require_a_datum_axis():
    # Circular and total runout are referenced to a datum axis (a rotating part).
    for characteristic in (
        GeometricCharacteristic.CIRCULAR_RUNOUT,
        GeometricCharacteristic.TOTAL_RUNOUT,
    ):
        ok = GeometricTolerance(
            characteristic=characteristic,
            tolerance=Quantity.parse("0.02 mm"),
            feature="shaft_journal",
            datums=["A"],
        )
        assert ok.datums == ["A"]
        with pytest.raises(ValidationError, match="requires at least one datum"):
            GeometricTolerance(
                characteristic=characteristic,
                tolerance=Quantity.parse("0.02 mm"),
                feature="shaft_journal",
            )


def test_parallelism_and_angularity_require_a_datum():
    # Both are orientation controls: legal with a datum, rejected without one.
    for characteristic in (
        GeometricCharacteristic.PARALLELISM,
        GeometricCharacteristic.ANGULARITY,
    ):
        ok = GeometricTolerance(
            characteristic=characteristic,
            tolerance=Quantity.parse("0.1 mm"),
            feature="top_face",
            datums=["A"],
        )
        assert ok.datums == ["A"]
        with pytest.raises(ValidationError, match="requires at least one datum"):
            GeometricTolerance(
                characteristic=characteristic,
                tolerance=Quantity.parse("0.1 mm"),
                feature="top_face",
            )


def test_geometric_tolerance_rejects_repeated_datum():
    # A datum letter is referenced at most once in a feature control frame.
    with pytest.raises(ValidationError, match="repeats"):
        GeometricTolerance(
            characteristic=GeometricCharacteristic.POSITION,
            tolerance=Quantity.parse("0.1 mm"),
            feature="mounting_holes",
            datums=["A", "B", "A"],
        )


def test_geometric_tolerance_rejects_non_positive_zone():
    with pytest.raises(ValidationError, match="must be positive"):
        GeometricTolerance(
            characteristic=GeometricCharacteristic.FLATNESS,
            tolerance=Quantity.parse("0 mm"),
            feature="base_face",
        )


def test_geometric_tolerances_round_trip_through_yaml():
    spec = _bracket_with_chain().model_copy(
        update={
            "geometric_tolerances": [
                GeometricTolerance(
                    characteristic=GeometricCharacteristic.PERPENDICULARITY,
                    tolerance=Quantity.parse("0.05 mm"),
                    feature="pilot_seat",
                    datums=["A"],
                )
            ]
        }
    )
    reloaded = load_spec_yaml(dump_spec_yaml(spec))
    assert reloaded == spec
    assert reloaded.geometric_tolerances[0].characteristic is (
        GeometricCharacteristic.PERPENDICULARITY
    )


def test_valid_dimension_graph_passes():
    validate_dimension_graph(_bracket_with_chain())  # no raise


def test_dimension_graph_flags_unknown_link_and_duplicates_at_once():
    spec = _bracket_with_chain().model_copy(
        update={
            "dimensions": [
                ToleranceDimension(
                    tag="mount_face",
                    nominal=Quantity.parse("20 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.05 mm")),
                ),
                ToleranceDimension(  # duplicate tag
                    tag="mount_face",
                    nominal=Quantity.parse("21 mm"),
                    tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.05 mm")),
                ),
            ],
            "chains": [
                DimensionChain(
                    name="motor_seat_gap",
                    links=[ChainLink(dimension="ghost", direction=1)],  # unknown tag
                    required_min=Quantity.parse("0.1 mm"),
                    required_max=Quantity.parse("0.5 mm"),
                ),
            ],
        }
    )
    with pytest.raises(SpecValidationError) as exc:
        validate_dimension_graph(spec)
    locs = [e["loc"] for e in exc.value.errors]
    # Both problems are reported in one pass.
    assert "dimensions.1.tag" in locs
    assert "chains.0.links.0.dimension" in locs


def test_chain_requires_at_least_one_link():
    with pytest.raises(Exception, match="List should have at least"):  # noqa: B017 - pydantic min_length ValidationError
        DimensionChain(
            name="empty",
            links=[],
            required_min=Quantity.parse("0.1 mm"),
            required_max=Quantity.parse("0.5 mm"),
        )


# --- Committed example stays loadable ---


def test_example_spec_file_loads_and_resolves():
    path = Path(__file__).resolve().parent.parent / "examples" / "nema23_bracket.spec.yaml"
    spec = load_spec_yaml(path.read_text())
    validate_references(spec)
    assert spec.name == "nema23_bracket"
    # The shipped example is a 1.0.0 document, and it comes back saying so — see
    # test_an_older_minor_loads_and_still_says_which_version_it_is.
    assert spec.anvilate_spec == "1.0.0"


# --- helpers ---


def dump_and_load_dict(spec: DesignSpec) -> dict:
    import yaml

    return yaml.safe_load(dump_spec_yaml(spec))


def _line_diff(a: str, b: str) -> list[str]:
    import difflib

    return list(difflib.unified_diff(a.splitlines(), b.splitlines(), lineterm=""))


def test_combination_loads_applies_the_quasi_static_factor():
    """The factor the schema forces a quasi-static case to declare was never read.

    ``combination_loads`` summed the raw force, so a declared dynamic amplification was
    discarded and the demand came out low by exactly that factor -- turning a genuine
    FAIL into a PASS with no sign that anything had been dropped.
    """
    from anvilate.loads import LoadNature

    spec = golden_bracket().model_copy(
        update={
            "combination_basis": "asce7_lrfd",
            "load_cases": [
                LoadCase(
                    name="shock",
                    kind=LoadKind.QUASI_STATIC,
                    applied_to="tip",
                    force=Quantity.parse("1 kN"),
                    quasi_static_factor=3.0,
                    nature=LoadNature.LIVE,
                ),
                LoadCase(
                    name="self_weight",
                    kind=LoadKind.STATIC,
                    applied_to="tip",
                    force=Quantity.parse("400 N"),
                    nature=LoadNature.DEAD,
                ),
            ],
        }
    )
    loads = spec.combination_loads()
    assert loads[LoadNature.LIVE] == pytest.approx(3000.0)  # 1 kN x 3.0, not 1 kN
    assert loads[LoadNature.DEAD] == pytest.approx(400.0)  # a static case is untouched


def test_unclassified_force_cases_names_what_the_combination_engine_cannot_see():
    """The list `combination_loads()` skips, made visible so somebody has to look at it.

    A combination treats a nature nobody supplied as zero, so a forgotten classification
    is a smaller demand and a comfortable pass. A case with no force is not listed: it has
    nothing to contribute to a factored sum.
    """
    from anvilate.loads import LoadNature

    spec = golden_bracket().model_copy(
        update={
            "load_cases": [
                LoadCase(
                    name="self_weight",
                    kind=LoadKind.STATIC,
                    applied_to="deck",
                    force=Quantity.parse("10 kN"),
                    nature=LoadNature.DEAD,
                ),
                LoadCase(
                    name="lateral_thrust",
                    kind=LoadKind.STATIC,
                    applied_to="deck",
                    force=Quantity.parse("200 kN"),
                ),
                LoadCase(
                    name="motor",
                    kind=LoadKind.REMOTE_MASS,
                    applied_to="bore",
                    remote_mass=Quantity.parse("12 kg"),
                ),
            ]
        }
    )
    assert spec.unclassified_force_cases() == ("lateral_thrust",)
    # And the reason it matters: the aggregated mapping is missing 200 kN of it.
    assert sum(spec.combination_loads().values()) == pytest.approx(10_000.0)


def test_a_fully_classified_spec_has_nothing_unclassified():
    from anvilate.loads import LoadNature

    spec = golden_bracket().model_copy(
        update={
            "load_cases": [
                LoadCase(
                    name="self_weight",
                    kind=LoadKind.STATIC,
                    applied_to="deck",
                    force=Quantity.parse("10 kN"),
                    nature=LoadNature.DEAD,
                )
            ]
        }
    )
    assert spec.unclassified_force_cases() == ()


def test_the_specs_own_combination_evidence_cannot_forget_the_unclassified_cases():
    """The short path is the safe one, which is why it exists.

    Building the evidence from the mapping directly leaves the unclassified list to the
    caller — and a caller who forgets it gets a green record over a demand that never saw
    the missing load.
    """
    from anvilate.loads import LoadNature, combination_evidence
    from anvilate.scorecard import CheckStatus

    spec = golden_bracket().model_copy(
        update={
            "combination_basis": "asce7_lrfd",
            "load_cases": [
                LoadCase(
                    name="self_weight",
                    kind=LoadKind.STATIC,
                    applied_to="deck",
                    force=Quantity.parse("10 kN"),
                    nature=LoadNature.DEAD,
                ),
                LoadCase(
                    name="lateral_thrust",
                    kind=LoadKind.STATIC,
                    applied_to="deck",
                    force=Quantity.parse("200 kN"),
                ),
            ],
        }
    )
    safe = spec.combination_evidence()
    assert safe is not None
    assert safe.status is CheckStatus.NOT_EVALUATED
    assert safe.unclassified == ("lateral_thrust",)

    forgotten = combination_evidence(spec.combination_set(), spec.combination_loads())
    assert forgotten.status is CheckStatus.PASS, "the mistake the short path removes"


def test_a_spec_with_no_combination_basis_has_no_combination_evidence():
    assert golden_bracket().combination_evidence() is None


@pytest.mark.parametrize(
    ("build", "field"),
    [
        (
            lambda: ToleranceDimension(
                tag="bore",
                nominal=Quantity(magnitude=float("nan"), unit="mm"),
                tolerance=SymmetricTolerance(plus_minus=Quantity.parse("0.1 mm")),
            ),
            "nominal",
        ),
        (
            lambda: Constraints(
                max_mass=Provenanced.stated(Quantity(magnitude=float("inf"), unit="kg"))
            ),
            "max_mass",
        ),
        (lambda: Constraints(min_safety_factor=Provenanced.stated(float("inf"))), "safety"),
        (
            lambda: LoadCase(
                name="hook",
                kind=LoadKind.STATIC,
                applied_to="top",
                force=Quantity(magnitude=float("inf"), unit="kN"),
            ),
            "force",
        ),
    ],
)
def test_a_document_cannot_state_an_infinite_or_undefined_number(build, field):
    """A `Quantity` may hold a non-finite magnitude — intermediate arithmetic produces them
    and each consumer guards its own — but a *document* never states one, and nothing checked
    it.

    The two halves of the consequence differ. `max_mass: .inf kg` is a requirement that reads
    as stated and means nothing, and `min_safety_factor > 0` is True for infinity. A dimension
    whose nominal is NaN was worse: it screened to **PASS** on its tolerance band, because the
    achievability check compares the band against the process floor and never looks at the
    size it belongs to.
    """
    with pytest.raises(ValidationError, match="not a number a document can state"):
        build()


_PADEYE_PARAMS = {
    "name": "padeye",
    "material": "ASTM-A36",
    "width": {"magnitude": 120.0, "unit": "mm"},
    "hole_diameter": {"magnitude": 40.0, "unit": "mm"},
    "thickness": {"magnitude": 20.0, "unit": "mm"},
    "load": {"magnitude": 60.0, "unit": "kN"},
}


def _padeye(*, element_params: dict) -> DesignSpec:
    """The README's own spec, with its element parameters swapped."""
    return DesignSpec.model_validate(
        {
            "name": "padeye",
            "description": "A lifting padeye.",
            "units": {"value": "SI", "origin": "user_stated"},
            "material": {"ref": "ASTM-A36"},
            "manufacturing": {"process": "sheet_metal"},
            "acceptance": {"tiers": ["T1_analytical"]},
            "element_type": "lifting_lug",
            "element_params": element_params,
        }
    )


def test_the_padeye_fixture_is_a_document_that_compiles():
    """So the test below is refusing the infinity and not the fixture."""
    assert _padeye(element_params=_PADEYE_PARAMS).element_type == "lifting_lug"


def test_the_finite_rule_reaches_into_the_documents_free_form_parts():
    """The rule's own words are "no field of a *document*", and it saw top-level floats only.

    `element_params` is a free-form mapping and it is where a screened dimension actually
    lives — the twenty-four element models set their own `model_config`, with no shared base
    to hang this on. So a lifting lug 1e400 mm wide compiled: the shell took it as a valid
    spec, and MCP answered `-32603 Internal error`, raised late by the canonical-JSON writer
    with no field named. The path is built as the walk goes, so the message says which value.
    """
    from anvilate._models import _first_unstatable

    base = _PADEYE_PARAMS
    for path, params in (
        ("element_params.width", {**base, "width": {"magnitude": float("inf"), "unit": "mm"}}),
        (
            "element_params.thickness",
            {**base, "thickness": {"magnitude": float("nan"), "unit": "mm"}},
        ),
    ):
        with pytest.raises(ValidationError, match="not a number a document can state") as raised:
            _padeye(element_params=params)
        assert path in str(raised.value), str(raised.value)

    # Nested one layer deeper, and inside a list, because the walk is recursive or it is a
    # rule about the top level of a mapping wearing the same words.
    problem = _first_unstatable("p", {"a": {"b": [1.0, {"c": float("inf")}]}})
    assert problem is not None and problem.startswith("p.a.b[1].c is inf,"), problem
    # And it lets ordinary containers through, including the booleans and strings and enums
    # that share a walk with them.
    assert _first_unstatable("p", {"a": [1.0, "x", True, None, {"b": 2}]}) is None


def test_a_document_cannot_state_a_string_longer_than_anything_can_render():
    """The third bound on the same walk, and the one nothing carried.

    A number has to be finite and a document has to nest inside 32 levels because a consumer
    at the far end of the call has to be able to answer it. A string has the same far end and
    had no bound at all: `description` set to two megabytes of "A" was accepted at the front
    door — 14.6 seconds there alone — and then travelled into every rendering, the DXF and QIF
    exports and the signed attestation.

    Checked at the boundary in both directions, because a bound asserted only from the far
    side is satisfied by a rule that refuses everything, and into the free-form parts, because
    that is where the finite rule's identical claim was false for a year. A mapping's *keys*
    are strings the document states too.
    """
    from anvilate._models import _MAX_STRING_LENGTH, _first_unstatable

    # The bound is a fact about the data: the longest string any spec here states is 64
    # characters, so a rule that refused real documents would be caught by the suite instead.
    assert _MAX_STRING_LENGTH >= 1_024

    at_the_bound = "A" * _MAX_STRING_LENGTH
    just_past = "A" * (_MAX_STRING_LENGTH + 1)
    assert _first_unstatable("p", at_the_bound) is None
    assert _first_unstatable("p", just_past) is not None

    # Into the containers and onto the keys, on the same walk as the finite rule.
    nested = _first_unstatable("p", {"a": {"b": ["ok", {"c": just_past}]}})
    assert nested is not None and nested.startswith("p.a.b[1].c is 4,097 characters"), nested
    keyed = _first_unstatable("p", {just_past: "ok"})
    assert keyed is not None and keyed.startswith("a key of p is"), keyed

    # And through the real front door, naming the field.
    _padeye(element_params={**_PADEYE_PARAMS, "finish": at_the_bound})
    with pytest.raises(ValidationError, match="does not state a string longer than") as raised:
        _padeye(element_params={**_PADEYE_PARAMS, "finish": just_past})
    assert "element_params.finish" in str(raised.value), str(raised.value)


def test_a_document_cannot_state_a_collection_larger_than_anything_can_act_on():
    """The fourth bound on the same walk, and the last axis a document has.

    Depth, magnitude and string length are all bounded on one argument — something at the far
    end of the call has to be able to answer the document — and breadth was the axis left
    open. 500,000 `load_cases` were accepted, and every one of them then went on to be
    screened, rendered, exported and signed.

    What the bound does not buy is the reading: those load cases are 17.7 MB of YAML, and
    parsing is 22 of the 23 seconds the front door spends, so there is no earlier place to put
    it that would help. It is about what happens after.
    """
    from anvilate._models import _MAX_COLLECTION_ITEMS, _first_unstatable

    at_the_bound = ["x"] * _MAX_COLLECTION_ITEMS
    just_past = ["x"] * (_MAX_COLLECTION_ITEMS + 1)
    assert _first_unstatable("p", at_the_bound) is None
    assert _first_unstatable("p", just_past) is not None

    # Mappings and sequences alike, and inside the free-form parts rather than only at the
    # top — the place the identical claim about numbers was false for a year.
    nested = _first_unstatable("p", {"a": [{"b": just_past}]})
    assert nested is not None and nested.startswith("p.a[0].b holds 1,025 items"), nested
    keyed = _first_unstatable("p", {"a": {str(i): i for i in range(_MAX_COLLECTION_ITEMS + 1)}})
    assert keyed is not None and keyed.startswith("p.a holds 1,025 items"), keyed

    # And through the real front door, naming the field.
    with pytest.raises(ValidationError, match="does not state a collection of more than"):
        _padeye(element_params={**_PADEYE_PARAMS, "holes": just_past})


def test_the_collection_bound_is_clear_of_every_document_this_repository_ships():
    """A bound picked out of the air is a bound that refuses a real spec one day.

    Reported at a quarter of the bound rather than at it, because a rule that fires once the
    bound is reached fires after the first real document has been refused. The widest
    collection any spec here states is eleven keys against a bound of 1,024.
    """
    from pathlib import Path

    import yaml

    from anvilate._models import _MAX_COLLECTION_ITEMS

    examples = Path(__file__).resolve().parent.parent / "examples"
    widest, where = 0, None
    for path in sorted(examples.rglob("*.spec.yaml")):
        stack = [(path.name, yaml.safe_load(path.read_text(encoding="utf-8")))]
        while stack:
            at, node = stack.pop()
            if isinstance(node, dict):
                if len(node) > widest:
                    widest, where = len(node), at
                stack.extend((f"{at}.{k}", v) for k, v in node.items())
            elif isinstance(node, list):
                if len(node) > widest:
                    widest, where = len(node), at
                stack.extend((f"{at}[]", v) for v in node)

    assert widest >= 5, f"the sweep found nothing wider than {widest}; it is reading no specs"
    assert widest * 4 <= _MAX_COLLECTION_ITEMS, (
        f"{where} holds {widest} items against a bound of {_MAX_COLLECTION_ITEMS}; the bound "
        f"is no longer comfortably clear of the documents this repository ships"
    )


def test_a_document_that_nests_past_what_anything_can_serialise_is_refused_here():
    """The same shape as the infinite width, one probe later: accepted at the front door and
    failed at the far end of the call.

    A 400-deep `element_params` compiled, and `canonical_json` then answered
    `-32603 Internal error: compile_spec raised ValueError: Circular reference detected` —
    an internal error for a client's own input, naming a circular reference that does not
    exist, because that is what Python's JSON encoder says when it runs out of depth. It is
    refused at validation now, naming the field rather than the thirty-two `[0]`s it got to.
    """
    from anvilate._models import _MAX_DOCUMENT_DEPTH

    def _nested(levels: int, *, wrap) -> dict:
        deep: object = 1
        for _ in range(levels):
            deep = wrap(deep)
        return {**_PADEYE_PARAMS, "deep": deep}

    # Both containers the walk descends into. Lists alone leave the mapping arm of it
    # untested, and a mapping is the shape a JSON client actually sends.
    for wrap in (lambda inner: [inner], lambda inner: {"a": inner}):
        # One under the bound is a document; one over it is not. Measured against the
        # constant rather than a literal, so raising the bound moves both sides together.
        _padeye(element_params=_nested(_MAX_DOCUMENT_DEPTH - 3, wrap=wrap))
        with pytest.raises(ValidationError, match="nests more than") as raised:
            _padeye(element_params=_nested(_MAX_DOCUMENT_DEPTH + 2, wrap=wrap))
        assert "element_params" in str(raised.value)
        assert "[0][0][0]" not in str(raised.value), "the path is not what a reader acts on"
        assert ".a.a.a" not in str(raised.value)


def test_the_depth_bound_is_far_above_the_documents_this_repository_ships():
    """A bound picked out of the air is one that refuses a real spec. The deepest Design Spec
    here is five levels against a bound of thirty-two."""
    from collections.abc import Mapping as _Mapping

    from anvilate._models import _MAX_DOCUMENT_DEPTH

    def _depth(value: object, level: int = 0) -> int:
        if isinstance(value, _Mapping):
            return max((_depth(v, level + 1) for v in value.values()), default=level)
        if isinstance(value, (list, tuple)):
            return max((_depth(v, level + 1) for v in value), default=level)
        return level

    root = Path(__file__).resolve().parent.parent
    # A combination is several specs and the mates between them, and a product a tree of
    # them; neither is one of these.
    specs = sorted(
        path
        for path in (root / "examples").rglob("*.yaml")
        if not path.name.endswith((".combination.yaml", ".product.yaml"))
    )
    assert len(specs) >= 2, f"only {len(specs)} shipped specs were measured"
    deepest = max(_depth(load_spec_yaml(s.read_text()).model_dump(mode="json")) for s in specs)
    assert deepest * 4 < _MAX_DOCUMENT_DEPTH, (
        f"the deepest shipped spec is {deepest} levels against a bound of "
        f"{_MAX_DOCUMENT_DEPTH}; the bound is no longer comfortably clear of the data"
    )


def test_the_finite_rule_leaves_an_ordinary_document_alone():
    """The guard walks every field of every spec model, so the thing to hold is that it lets
    a real one through."""
    spec = golden_bracket()
    assert spec.constraints.max_mass.value.to("g").magnitude == pytest.approx(150.0)
    assert spec.constraints.min_safety_factor.value > 0


def test_every_way_a_document_fails_to_parse_is_a_spec_validation_error():
    """Measured, not guessed — which is what turned up the one the first guard missed.

    Over 21 malformed documents `yaml.safe_load` answers with a `YAMLError` twenty times
    and, for `a: 2026-13-45`, with a plain `ValueError: month must be in 1..12` out of
    PyYAML's date constructor. YAML resolves any `YYYY-MM-DD`-shaped scalar to a date
    whatever field it is in, so one typo'd month anywhere in a document reached the CLI as

        anvilate check: month must be in 1..12

    naming no file, no line and no field. The guard catches any failure of the one call it
    wraps now, so every unreadable document gets the same sentence with whatever position
    PyYAML could give.
    """
    from anvilate.spec import SpecValidationError

    # Documents PyYAML genuinely cannot read, one per failure class it uses: a tab
    # (ScannerError), an unclosed flow sequence and a bare `:` (ParserError), an unbalanced
    # quote (ScannerError), an undefined alias and two documents in one stream
    # (ComposerError), a NUL (ReaderError), an unsupported directive (ParserError), and the
    # malformed date that is a plain ValueError. `? a\n: b` and `a: 0b12` are deliberately
    # NOT here: both parse, and they belong to schema validation rather than to this guard.
    documents = [
        "\ta: 1",
        "a: [1",
        'a: "x',
        "a: *nope",
        "\x00",
        "{",
        ":",
        "a: 2026-13-45",
        "%YAML 9.9\n---\na: 1",
        "---\n---\na: 1",
    ]
    for document in documents:
        with pytest.raises(SpecValidationError) as raised:
            load_spec_yaml(document)
        problem = raised.value.errors[0]
        assert "not valid YAML" in problem["msg"], (document, problem)
        assert problem["msg"].rstrip().endswith(tuple("abcdefghijklmnopqrstuvwxyz.)0123456789'")), (
            f"{document!r} produced a reason that trails off: {problem['msg']!r}"
        )

    # The date one specifically: it carries the reason, and it is not a YAMLError.
    with pytest.raises(SpecValidationError, match="month must be in 1..12"):
        load_spec_yaml("a: 2026-13-45")


def test_a_document_that_is_not_valid_yaml_is_a_spec_validation_error():
    """The library boundary, not just the CLI.

    `load_spec_yaml` is the function that parses YAML, so it is where a YAML syntax error
    becomes a spec error. It used to let `yaml.YAMLError` through — which descends from
    `Exception`, not `ValueError` — so every caller's guard missed it and any tool built on
    this function answered a mistyped document with a stack trace.
    """
    import yaml

    from anvilate.spec import SpecValidationError

    with pytest.raises(SpecValidationError) as raised:
        load_spec_yaml("name: x\nacceptance:\n\ttiers: [T1_analytical]\n")

    # A ValueError, so the ordinary guard catches it...
    assert isinstance(raised.value, ValueError)
    assert not isinstance(raised.value, yaml.YAMLError)
    # ...carrying the position, which is the only part a person can act on.
    assert len(raised.value.errors) == 1
    problem = raised.value.errors[0]
    assert re.fullmatch(r"line \d+, column \d+", problem["loc"]), problem
    assert "not valid YAML" in problem["msg"]
    assert "cannot start any token" in problem["msg"]
    # The original is kept as the cause rather than swallowed.
    assert isinstance(raised.value.__cause__, yaml.YAMLError)


# --- A key declared twice, which PyYAML answers by taking the last one and saying nothing --


_DUPLICATE_SPEC = """
anvilate_spec: "1.3.0"
name: padeye
description: A lifting padeye.
units: {value: SI, origin: user_stated}
material: {ref: ASTM-A36}
manufacturing: {process: sheet_metal}
constraints: {min_safety_factor: {value: 10.0, origin: user_stated}}
constraints: {min_safety_factor: {value: 2.0, origin: user_stated}}
acceptance: {tiers: [T1_analytical]}
"""


def test_a_key_declared_twice_is_refused_and_both_lines_are_named():
    """The declaration that was silently discarded.

    PyYAML keeps the last of two equal keys and reports nothing, so this document screened
    against `min_safety_factor: 2.0` and **passed** — with the 10.0 the engineer wrote
    absent from the card, from the stderr lines and from the evidence bundle. Nothing in the
    run mentioned that a second `constraints` had replaced the first.

    Both marks are asserted because one of them is not enough to act on: the line the key is
    repeated on is where the reader looks, and the line it was first declared on is what
    they have to compare it against. In a long spec those are nowhere near each other.
    """
    with pytest.raises(SpecValidationError) as raised:
        load_spec_yaml(_DUPLICATE_SPEC)

    problem = raised.value.errors[0]
    assert re.fullmatch(r"line 9, column 1", problem["loc"]), problem
    assert "'constraints'" in problem["msg"]
    assert "line 8, column 1" in problem["msg"], "the first declaration is not named"
    assert "silently discards" in problem["msg"]


def test_the_document_that_used_to_pass_against_the_wrong_number_is_the_one_refused():
    """Not a hypothetical: the same text, minus one of the two declarations, still loads —
    so what is refused is the duplication itself and not something else about the document."""
    for keep in ("10.0", "2.0"):
        text = "\n".join(
            line
            for line in _DUPLICATE_SPEC.splitlines()
            if "min_safety_factor" not in line or keep in line
        )
        spec = load_spec_yaml(text)
        assert spec.constraints.min_safety_factor.value == float(keep)


def test_a_duplicate_is_refused_wherever_it_is_nested_or_however_it_is_written():
    """A nested mapping and a flow mapping are the same failure and are caught the same way.

    The block form at the top level is the one somebody produces by pasting; the nested and
    inline forms are the ones a generator produces, and a rule that only saw the first would
    pass every document a tool wrote.
    """
    documents = {
        "nested": "a:\n  b: 1\n  b: 2\n",
        "flow": "a: {b: 1, b: 2}\n",
        "nested flow": "a:\n  b: {c: 1, c: 2}\n",
        "deep": "a:\n  b:\n    c:\n      d: 1\n      d: 2\n",
        "in a sequence": "a:\n  - b: 1\n    b: 2\n",
    }
    for label, document in documents.items():
        with pytest.raises(SpecValidationError) as raised:
            load_spec_yaml(document)
        assert "silently discards" in raised.value.errors[0]["msg"], label


def test_the_refusal_does_not_fire_on_the_same_key_in_two_different_mappings():
    """The rule is one mapping, not one document. Every element in a list of dimensions has
    a `tag`, and a gate that read those as duplicates would refuse every real spec."""
    document = "a:\n  - tag: x\n  - tag: y\nb:\n  tag: z\n"
    with pytest.raises(SpecValidationError) as raised:
        load_spec_yaml(document)
    # It fails validation as a spec, which is a different complaint entirely.
    assert "silently discards" not in str(raised.value)


def test_a_merge_key_still_shares_defaults_and_a_local_override_wins():
    """The regression the duplicate-key refusal caused, and the reason it is checked before
    the flatten rather than after.

    `SafeConstructor.construct_mapping` calls `flatten_mapping` first, which moves a `<<:`
    merge's keys into this node — so a key the document overrides locally appears twice by
    construction, and a check that ran after the flatten would refuse the one YAML feature a
    directory of specs uses to share defaults. The first cut of the refusal also *constructed*
    each key node to compare it, and `<<:` carries the merge tag, which has no constructor of
    its own: every spec using a merge key was refused as unreadable.
    """
    base = (Path(__file__).resolve().parent.parent / "examples" / "padeye.spec.yaml").read_text()

    merged = base.replace(
        "element_params:\n  name: padeye\n  material: ASTM-A36\n",
        "element_params:\n  <<: {name: padeye, material: ASTM-A36}\n",
    )
    assert "<<:" in merged
    spec = load_spec_yaml(merged)
    assert spec.element_params["name"] == "padeye"
    assert spec.element_params["material"] == "ASTM-A36"

    overridden = base.replace(
        "element_params:\n  name: padeye\n",
        "element_params:\n  <<: {name: merged}\n  name: padeye\n",
    )
    assert load_spec_yaml(overridden).element_params["name"] == "padeye", (
        "a local key overriding a merged one is YAML's own rule, not a duplicate"
    )


def test_a_number_that_is_not_read_in_base_ten_is_refused():
    """`020` is **16** and `1:20` is **80** to the YAML 1.1 resolver PyYAML implements.

    A thickness typed with a leading zero — out of a padded column, a CAD export, or somebody
    lining a table up — was silently a different thickness, and every check downstream was
    correct arithmetic on the wrong number. Nothing in the run named the digits the author
    wrote. `.inf` and `.nan` are refused too, for the other reason: they are read exactly as
    written, and nothing downstream has a defined answer for a dimension that is not finite.
    """
    misread = {"020": 16, "1:20": 80, "0x20": 32, "0b101": 5, "1:20.5": 80.5}
    for text, read_as in misread.items():
        with pytest.raises(SpecValidationError) as raised:
            load_spec_yaml(f"a: {text}\n")
        message = raised.value.errors[0]["msg"]
        assert f"{text!r} is read as {read_as!r}" in message, message
        assert "does not mean what its digits say" in message

    # `.inf` and `1.0e+400` are the same value and only one of them looks like one. The
    # check was on the spelling, so it caught the first: an overflow to infinity agrees with
    # its own base-ten reading and fell straight through the comparison. A width of
    # `1.0e+400` mm compiled.
    for text in (".inf", ".nan", "-.inf", "1.0e+400", "-1.0e+400", "1.0e+400000"):
        with pytest.raises(SpecValidationError) as raised:
            load_spec_yaml(f"a: {text}\n")
        assert "has to be a finite number" in raised.value.errors[0]["msg"], text
        assert re.fullmatch(r"line \d+, column \d+", raised.value.errors[0]["loc"]), text


def test_the_numbers_a_spec_is_actually_written_with_are_untouched():
    """The other half, and the one that decides whether the rule is usable. A gate that
    refused any of these would be found by the first person to write a decimal."""
    import yaml

    from anvilate.spec.validate import _StrictSpecLoader

    accepted = {
        "20": 20,
        "0": 0,
        "-3": -3,
        "+7": 7,
        "20.5": 20.5,
        "-0.5": -0.5,
        ".5": 0.5,
        "20.": 20.0,
        "0.020": 0.02,
        "1.5E-3": 0.0015,
        # Underscores group digits the same way in YAML and in Python, so `20_0` is 200 to
        # both and means what it looks like. It is in this list rather than the one above
        # for exactly that reason.
        "20_0": 200,
        "1_000": 1000,
    }
    for text, value in accepted.items():
        assert yaml.load(f"a: {text}\n", Loader=_StrictSpecLoader)["a"] == value, text


def test_no_yaml_document_this_package_ships_is_misread_by_the_strict_loader():
    """The other seventeen loaders, which have the same two defects and no gate on either.

    A bundled table with a designation written twice loses a row silently, and one with a
    padded `020` in it carries 16 — the same mechanisms, one layer down, where nobody would
    ever see the wrong entry. They are clean today; this is what keeps them that way. The
    floor is asserted because a sweep that finds nothing to check passes just as quietly as
    one that checks everything.
    """
    import yaml

    from anvilate.spec.validate import _StrictSpecLoader

    root = Path(__file__).resolve().parent.parent
    shipped = sorted((root / "src" / "anvilate").rglob("*.yaml"))
    assert len(shipped) >= 17, f"only {len(shipped)} bundled YAML files were swept"
    for path in shipped:
        yaml.load(path.read_text(encoding="utf-8"), Loader=_StrictSpecLoader)

    examples = sorted((root / "examples").rglob("*.yaml"))
    assert len(examples) >= 2, f"only {len(examples)} example specs were swept"
    for path in examples:
        text = path.read_text(encoding="utf-8")
        if path.name.endswith(".combination.yaml"):
            # A combination holds a spec for each part; each is read by the same loader.
            for part in yaml.load(text, Loader=_StrictSpecLoader)["parts"]:
                load_spec_yaml(yaml.safe_dump(part["spec"]))
        elif path.name.endswith(".product.yaml"):
            # A product holds a spec for each catalog item; each is read by the same loader.
            for definition in yaml.load(text, Loader=_StrictSpecLoader)["definitions"]:
                if "spec" in definition:
                    load_spec_yaml(yaml.safe_dump(definition["spec"]))
        else:
            load_spec_yaml(text)


def test_the_versionless_default_is_only_safe_while_nothing_migrates():
    """A tripwire on a latent misreading, armed by the repository's own front-page example.

    `migrate_to_current` reads a document declaring no `anvilate_spec` as the current
    version. That is deliberate — the directory sweep's recognition rule is "ask the loader",
    `examples/padeye.spec.yaml` is the versionless spec it is built on, and requiring the
    field refuses seventeen documents this repository ships or builds — and it is safe only
    because there is nothing to migrate.

    Register the first migration and a versionless document silently skips it: the walk
    starts from the version it was *assumed* to have, which is the one it ends at. It comes
    out screened under a schema nobody chose for it, and the evidence bundle records that
    schema as the reproducibility fact a reviewer reads. The README's own example is
    versionless, so every document copied from it inherits this.

    So this fails when a migration is registered rather than when a document is misread. The
    fix at that point is to decide what an undeclared version means — the earliest supported
    version is the honest reading, not the latest — not to delete this test.
    """
    from anvilate.spec.version import _MIGRATIONS, SCHEMA_VERSION, migrate_to_current

    # Today's behaviour, pinned so the tripwire cannot be read as forbidding it.
    document = {"name": "x"}
    assert migrate_to_current(document)["anvilate_spec"] == SCHEMA_VERSION

    assert not _MIGRATIONS, (
        f"a schema migration is registered ({sorted(_MIGRATIONS)}), and a document that "
        f"declares no anvilate_spec is still read as {SCHEMA_VERSION} — so it starts the "
        f"walk at the end of it and skips every migration silently. Decide what an "
        f"undeclared version means before shipping this: the earliest version this release "
        f"supports is the honest reading of a document that does not say."
    )


def test_the_bounds_reach_the_models_a_spec_only_holds():
    """The spec's own front door had eight models under it that nothing bounded.

    The walk returns `None` for a sub-model on the premise that the sub-model ran the same
    rule on itself, and for four years' worth of this file that premise was written down and
    never checked. `Provenanced` is the sharpest of them: the walk unwraps `.value` to reach
    the quantity a constraint states, which reads as covering the wrapper and covers only its
    payload — so `min_safety_factor.rationale` at two megabytes compiled, and travelled into
    every rendering, both exports and the signed attestation exactly as `description` once
    did. `FitTolerance.designation`, `SymmetricTolerance`, `LimitTolerance`, `StackResult`
    and `Contribution` were the others.

    The census that finds them is in tests/test_contract.py, over the annotation graph rather
    than over any one file; these are the two a reader would want to see fail.
    """
    from anvilate._models import _MAX_STRING_LENGTH
    from anvilate.spec.provenance import Origin, Provenanced
    from anvilate.tolerance.explicit import FitTolerance

    wall = "A" * (_MAX_STRING_LENGTH + 1)
    with pytest.raises(ValidationError, match="does not state a string longer"):
        Provenanced[float](value=2.0, origin=Origin.DEFAULT, rationale=wall)
    with pytest.raises(ValidationError, match="does not state a string longer"):
        FitTolerance(designation=wall)

    # And through the front door a user actually reaches, rather than only the model. The
    # rationale a shipped spec states is the defaulted one, which is what made this reachable
    # from an ordinary document rather than only from a hand-built model.
    shipped = Path(__file__).resolve().parent.parent / "examples" / "nema23_bracket.spec.yaml"
    original = shipped.read_text(encoding="utf-8")
    defaulted = "standard screening default; edit to override"
    assert defaulted in original, "the spec no longer states the rationale this probe widens"
    with pytest.raises(SpecValidationError, match="does not state a string longer") as refused:
        load_spec_yaml(original.replace(defaulted, "A" * (_MAX_STRING_LENGTH + 1)))
    assert "min_safety_factor" in str(refused.value), "the refusal names no field to look at"


def test_the_dict_entry_point_refuses_a_document_that_is_not_a_mapping():
    """`load_spec_yaml` refused a top-level list with a sentence; `parse_spec` did not.

    The guard sat in `load_spec_yaml` **one line above its call to `parse_spec`**, so the two
    public ways into the same validation disagreed about the commonest wrong file there is.
    `parse_spec(json.load(handle))` — the way a caller loads a JSON spec — answered `'list'
    object has no attribute 'get'`, and `anvilate.cli` catches `ValueError`, `TypeError` and
    `KeyError`, not `AttributeError`.

    The type is pinned as well as the sentence. `migrate_to_current` guards its own shape
    now too and would fire one line later with a plain `ValueError`, which is why removing
    this one does not show up as a traceback anywhere — it shows up as a caller's
    `except SpecValidationError` no longer catching a bad spec.
    """
    for document in ([], "name: bracket", None, 3):
        with pytest.raises(SpecValidationError, match="spec must be a mapping"):
            parse_spec(document)

    # The YAML path, which had this all along, still gives the same answer through it.
    for text in ("- a\n- b\n", "just a string\n", "null\n"):
        with pytest.raises(SpecValidationError, match="spec must be a mapping"):
            load_spec_yaml(text)


# --- a validation failure says what to do about itself (interaction-quality 2.1) ----------


def test_the_example_lines_for_required_fields_are_a_valid_document_and_every_required_field():
    """The advice a missing field gets is a line of YAML. Joined, those lines must load."""
    from anvilate.spec import DesignSpec
    from anvilate.spec.validate import _REQUIRED_FIELD_EXAMPLES

    required = {name for name, field in DesignSpec.model_fields.items() if field.is_required()}
    assert set(_REQUIRED_FIELD_EXAMPLES) == required
    spec = load_spec_yaml("\n".join(_REQUIRED_FIELD_EXAMPLES.values()))
    assert spec.name == "bracket-01"


def _refusal(document: str):  # type: ignore[no-untyped-def]
    from anvilate.spec import SpecValidationError

    with pytest.raises(SpecValidationError) as caught:
        load_spec_yaml(document)
    return caught.value


def test_a_missing_field_is_told_how_to_add_it_and_an_unknown_one_its_nearest_name():
    from anvilate.refusal import RefusalError, Remedy
    from anvilate.spec.validate import _REQUIRED_FIELD_EXAMPLES

    lines = dict(_REQUIRED_FIELD_EXAMPLES)
    del lines["manufacturing"]
    lines["material"] = "material: {rf: AA-6061-T6}"
    lines["version"] = 'version: "1.18.0"'
    failure = _refusal("\n".join(lines.values()))
    assert isinstance(failure, RefusalError)
    assert isinstance(failure, ValueError), "the public exception hierarchy changed"
    assert failure.remedies and all(isinstance(item, Remedy) for item in failure.remedies)
    assert any(item.subject == "the Design Spec field `manufacturing`" for item in failure.remedies)
    assert all("Design Spec schema" in item.source for item in failure.remedies)
    remedies = " | ".join(failure.remedy_texts)
    assert "add `manufacturing` to the document, for example " in remedies
    assert "`manufacturing: {process: cnc_milling}`" in remedies
    assert "remove `material.rf`, which `material` does not have (did you mean `ref`?)" in remedies
    assert "add `material.ref` to the document" in remedies
    assert "a document states its schema version as `anvilate_spec: " in remedies
    # The message carries the remedy too, so the library and MCP readers get it as well.
    assert "did you mean `ref`?" in str(failure)
    # MCP joins a refusal's issues with "; ", so a remedy must not carry one.
    assert not [remedy for remedy in failure.remedy_texts if ";" in remedy]


def test_a_failure_with_no_remedy_to_state_states_none():
    failure = _refusal("\n".join([*_required_lines(), "name: [1, 2]"]))
    at_name = [error for error in failure.errors if error["loc"] == "name"]
    assert at_name, failure.errors
    assert all(error.get("remedy") is None for error in at_name)
    assert failure.remedy_texts == ()
    assert any(remedy.subject == "the Design Spec field `name`" for remedy in failure.remedies)


def _required_lines() -> list[str]:
    from anvilate.spec.validate import _REQUIRED_FIELD_EXAMPLES

    return [line for key, line in _REQUIRED_FIELD_EXAMPLES.items() if key != "name"]


@pytest.mark.parametrize(("document", "found"), [("", "empty"), ("- a\n- b\n", "a list")])
def test_a_document_that_is_not_a_mapping_says_what_it_is_and_what_to_write(document, found):
    failure = _refusal(document)
    assert f"spec must be a mapping, and this document is {found}" in str(failure)
    assert "<root>" not in str(failure)
    assert failure.remedy_texts == (
        "write a mapping of fields, starting with the required ones: `name`, `description`, "
        "`units`, `material`, `manufacturing`, `acceptance`",
    )


@pytest.mark.parametrize(
    ("line", "written", "remedy"),
    [
        ("material: ASTM-A36", "ASTM-A36", "write `material` as `{ref: ASTM-A36}`"),
        (
            "acceptance: {tiers: T1_analytical}",
            "T1_analytical",
            "write `acceptance.tiers` as a list, `[T1_analytical]`",
        ),
        (
            "units: {value: si, origin: user_stated}",
            "si",
            "write `units.value` as `SI` rather than 'si'",
        ),
        (
            "manufacturing: {process: CNC milling}",
            "CNC milling",
            "write `manufacturing.process` as `cnc_milling` rather than 'CNC milling'",
        ),
        (
            "acceptance: {tiers: [T1]}",
            "T1",
            "write `acceptance.tiers.0` as `T1_analytical` rather than 'T1'",
        ),
    ],
)
def test_an_ordinary_mistake_is_told_a_value_that_validates(line, written, remedy):
    """Five first attempts at a document, each of which got the generic "correct the input"
    sentence, and one of which was told about `MaterialRef`, a Python class. Each remedy's
    value, pasted back where the mistake was, validates."""
    key = line.split(":", 1)[0]
    others = [kept for kept in _required_lines() if not kept.startswith(f"{key}:")]
    failure = _refusal("\n".join([*others, "name: bracket-01", line]))
    assert failure.remedy_texts == (remedy,)
    value = re.search(r" as (?:a list, )?`([^`]*)`", remedy).group(1)
    head, tail = line.rsplit(written, 1)
    load_spec_yaml("\n".join([*others, "name: bracket-01", head + value + tail]))


@pytest.mark.parametrize(
    ("line", "written"),
    [
        ("manufacturing: {process: 3d_printing}", "3d_printing"),  # was `grinding`
        ("manufacturing: {process: edm}", "edm"),  # was `fdm`
        ("manufacturing: {process: slm}", "slm"),  # was `sls`, a polymer process
        ("manufacturing: {process: sand_casting}", "sand_casting"),  # was `die_casting`
        ("manufacturing: {process: stamping}", "stamping"),  # was `reaming`
        # Was `user_stated`: a guess filed as something the user said.
        ("units: {value: SI, origin: estimated}", "estimated"),
    ],
)
def test_an_enum_value_that_is_not_certainly_one_option_is_given_the_choices(line, written):
    """A remedy is an instruction an agent writes back. For a value that is not one option
    spelt differently, the only honest instruction is to choose, so it lists them all."""
    key = line.split(":", 1)[0]
    others = [kept for kept in _required_lines() if not kept.startswith(f"{key}:")]
    failure = _refusal("\n".join([*others, "name: bracket-01", line]))
    (remedy,) = failure.remedy_texts
    assert remedy.endswith(f"describes it; {written!r} is none of them"), remedy
    assert "rather than" not in remedy


def _example_specs():  # type: ignore[no-untyped-def]
    from anvilate.spec import load_spec_yaml

    examples = Path(__file__).resolve().parent.parent / "examples"
    return {
        path.name: load_spec_yaml(path.read_text(encoding="utf-8"))
        for path in sorted(examples.glob("*.spec.yaml"))
    }


def test_a_spec_survives_pickling_so_a_sweep_can_fan_out_over_processes():
    """`multiprocessing` pickles what it hands a worker, and every `DesignSpec` refused:
    `Provenanced[UnitSystem]` is parametrized inside a class body, where pydantic does not
    register it anywhere pickle can look it up by name."""
    import pickle

    specs = _example_specs()
    assert len(specs) >= 6, f"found only {sorted(specs)}"
    for name, spec in specs.items():
        assert pickle.loads(pickle.dumps(spec)) == spec, name


def test_every_provenanced_parametrization_pickles_as_itself():
    """The registration must not hand pickle a different class under the same name:
    `Provenanced[Mass]` and a future `Provenanced[Length]` both display as
    ``Provenanced[Annotated[Quantity, AfterValidator]]``."""
    import pickle

    from anvilate.spec.ir import Length, Mass
    from anvilate.spec.provenance import Provenanced
    from anvilate.units import Quantity

    one, other = Provenanced[Mass], Provenanced[Length]
    assert one.__qualname__ != other.__qualname__
    for cls in (one, other):
        assert pickle.loads(pickle.dumps(cls)) is cls
    value = other.stated(Quantity.parse("3 mm"))
    assert type(pickle.loads(pickle.dumps(value))) is other


def test_a_pickled_spec_loads_in_a_freshly_spawned_process():
    """A spawned worker imports nothing until it unpickles: the classes must be findable
    from a cold interpreter, not only from the one that built them."""
    import pickle
    import subprocess
    import sys

    spec = next(iter(_example_specs().values()))
    code = "import pickle, sys; spec = pickle.load(sys.stdin.buffer); print(spec.units.value)"
    done = subprocess.run(
        [sys.executable, "-c", code],
        input=pickle.dumps(spec),
        capture_output=True,
        check=False,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent / "src")},
    )
    assert done.returncode == 0, done.stderr.decode()
    assert done.stdout.decode().strip() == str(spec.units.value)


def test_a_spec_nested_past_the_reader_says_so():
    """The spec loader is its own SafeLoader, and it inherited no stated depth: a document
    nested a few hundred deep came back as "maximum recursion depth exceeded" inside the
    validation error. It inherits the bounded loader now, so the reason names the limit."""
    from anvilate._models import MAX_YAML_DEPTH
    from anvilate.spec import SpecValidationError, load_spec_yaml

    deep = MAX_YAML_DEPTH + 1
    with pytest.raises(SpecValidationError, match="nests deeper") as refused:
        load_spec_yaml("name: x\nnotes: " + "[" * deep + "]" * deep + "\n")
    assert "recursion" not in str(refused.value)
