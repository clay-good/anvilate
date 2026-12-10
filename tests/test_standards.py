"""Tests for the materials database, tracking the standards-data spec scenarios."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

import pytest

from anvilate.standards import (
    Material,
    MaterialPropertyUnavailable,
    MaterialsDatabase,
    PropertyCitation,
    UnknownMaterialError,
    default_materials_db,
)
from anvilate.standards.materials import _load_records


@pytest.fixture(scope="module")
def db() -> MaterialsDatabase:
    return default_materials_db()


def test_seed_covers_golden_path_materials(db: MaterialsDatabase) -> None:
    # The seed must at least cover the identifiers the reference resolver names.
    assert set(db.known_materials()) >= {
        "AA-6061-T6",
        "AA-7075-T6",
        "ASTM-A36",
        "ASTM-A992",
        "SS-304",
    }


def test_titanium_grade5_properties_resolved(db: MaterialsDatabase) -> None:
    # Ti-6Al-4V (Grade 5) is a distinct, mechanically stiff/strong aerospace alloy.
    ti = db.get("Ti-6Al-4V")
    assert ti.category == "titanium"
    assert ti.elastic_modulus.quantity.to("GPa").magnitude == pytest.approx(113.8)
    assert ti.density.quantity.to("g/cm**3").magnitude == pytest.approx(4.43)
    assert ti.yield_strength.quantity.to("MPa").magnitude == pytest.approx(880.0)
    assert ti.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(950.0)
    assert ti.poisson_ratio.value == pytest.approx(0.342)


def test_extrusion_alloy_6063_resolved(db: MaterialsDatabase) -> None:
    # 6063-T6 is the standard extrusion alloy (cf. the seed EXT-4040/EXT-2020).
    al = db.get("AA-6063-T6")
    assert al.category == "aluminum"
    assert al.yield_strength.quantity.to("MPa").magnitude == pytest.approx(214.0)
    assert al.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(241.0)
    assert "T6" in al.yield_strength.citation.condition


def test_aerospace_aluminum_2024_resolved(db: MaterialsDatabase) -> None:
    # 2024-T3 is the classic aerospace structural aluminum (fuselage skins),
    # distinct from the 7075 already in the DB; ASM T3 values.
    al = db.get("AA-2024-T3")
    assert al.category == "aluminum"
    assert al.elastic_modulus.quantity.to("GPa").magnitude == pytest.approx(73.1)
    assert al.yield_strength.quantity.to("MPa").magnitude == pytest.approx(345.0)
    assert al.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(483.0)
    assert "T3" in al.yield_strength.citation.condition


def test_cast_aluminum_a356_resolved(db: MaterialsDatabase) -> None:
    # A356-T6 is the DB's first casting alloy (all others are wrought); common for
    # cast brackets, housings, and wheels. T6 permanent-mold values.
    al = db.get("AA-A356-T6")
    assert al.category == "aluminum"
    assert al.elastic_modulus.quantity.to("GPa").magnitude == pytest.approx(72.4)
    assert al.yield_strength.quantity.to("MPa").magnitude == pytest.approx(205.0)
    assert al.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(283.0)
    assert "permanent mold" in al.yield_strength.citation.condition


def test_structural_extrusion_alloy_6082_resolved(db: MaterialsDatabase) -> None:
    # 6082-T6 is the higher-strength structural extrusion alloy (vs the softer
    # 6063); its strengths are the EN 755-2 extrusion minima (Rp0.2 250, Rm 290).
    al = db.get("AA-6082-T6")
    assert al.category == "aluminum"
    assert al.yield_strength.quantity.to("MPa").magnitude == pytest.approx(250.0)
    assert al.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(290.0)
    assert "EN 755-2" in al.yield_strength.citation.source
    # Distinctly stronger than the soft extrusion alloy it complements.
    assert (
        al.yield_strength.quantity.to("MPa").magnitude
        > db.get("AA-6063-T6").yield_strength.quantity.to("MPa").magnitude
    )


def test_bearing_bronze_resolved_with_copper_alloy_category(db: MaterialsDatabase) -> None:
    # C93200 (SAE 660) is the DB's first copper-family alloy, opening the
    # copper_alloy category; the standard cast bushing bronze (CDA reference).
    bronze = db.get("C93200-SAE660")
    assert bronze.category == "copper_alloy"
    assert bronze.elastic_modulus.quantity.to("GPa").magnitude == pytest.approx(100.0)
    assert bronze.density.quantity.to("g/cm**3").magnitude == pytest.approx(8.93)
    assert bronze.yield_strength.quantity.to("MPa").magnitude == pytest.approx(125.0)
    assert bronze.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(240.0)
    assert "Copper Development Association" in bronze.yield_strength.citation.source


def test_ductile_iron_resolved_with_new_category_and_no_fatigue_estimate(
    db: MaterialsDatabase,
) -> None:
    # ASTM A536 65-45-12 opens the cast_iron category; its strengths are the
    # grade-name minima (45 ksi yield / 65 ksi tensile). Endurance is absent, not
    # a misleading 0.5*Su steel estimate.
    di = db.get("ASTM-A536-65-45-12")
    assert di.category == "cast_iron"
    assert di.yield_strength.quantity.to("MPa").magnitude == pytest.approx(310.0)
    assert di.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(448.0)
    assert "A536" in di.yield_strength.citation.source
    assert di.endurance_limit is None


def test_mild_steel_1018_resolved_with_estimated_endurance(db: MaterialsDatabase) -> None:
    # 1018 CD is the reference general-purpose mild steel; its strengths are the
    # Shigley Table A-20 cold-drawn values, and the endurance limit is a labeled
    # 0.5*Su screening estimate like the other steels.
    steel = db.get("AISI-1018-CD")
    assert steel.category == "carbon_steel"
    assert steel.yield_strength.quantity.to("MPa").magnitude == pytest.approx(370.0)
    assert steel.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(440.0)
    assert "Shigley" in steel.ultimate_strength.citation.source
    se = steel.endurance_limit
    assert se.quantity.to("MPa").magnitude == pytest.approx(220.0)  # 0.5 * 440
    assert se.citation.estimated is True and se.citation.method


def test_medium_carbon_1045_resolved_with_estimated_endurance(db: MaterialsDatabase) -> None:
    # 1045 CD is the common medium-carbon shaft/gear steel, between mild 1018 and
    # alloy 4140; Shigley Table A-20 cold-drawn values (77/91 kpsi) + a labeled
    # 0.5*Su endurance estimate.
    steel = db.get("AISI-1045-CD")
    assert steel.category == "carbon_steel"
    assert steel.yield_strength.quantity.to("MPa").magnitude == pytest.approx(530.0)
    assert steel.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(630.0)
    assert "Table A-20" in steel.ultimate_strength.citation.source
    assert steel.endurance_limit.quantity.to("MPa").magnitude == pytest.approx(315.0)  # 0.5*630
    assert steel.endurance_limit.citation.estimated is True
    # Stronger than the mild 1018 it sits above.
    assert (
        steel.yield_strength.quantity.to("MPa").magnitude
        > db.get("AISI-1018-CD").yield_strength.quantity.to("MPa").magnitude
    )


def test_alloy_steel_4140_resolved_with_new_category(db: MaterialsDatabase) -> None:
    # 4140 is the DB's first heat-treatable alloy steel; annealed strengths are
    # the Shigley Table A-21 values (60.5/95 kpsi) and it opens the alloy_steel
    # category (a free string, no code change).
    steel = db.get("AISI-4140")
    assert steel.category == "alloy_steel"
    assert steel.yield_strength.quantity.to("MPa").magnitude == pytest.approx(417.0)
    assert steel.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(655.0)
    assert "Table A-21" in steel.ultimate_strength.citation.source
    assert steel.endurance_limit.quantity.to("MPa").magnitude == pytest.approx(327.5)


def test_premium_alloy_steel_4340_resolved(db: MaterialsDatabase) -> None:
    # 4340 is the premium high-strength alloy steel (landing gear, high-load
    # shafts), stronger than 4140; Shigley Table A-21 annealed values (68.5/108
    # kpsi) + a labeled 0.5*Su endurance estimate.
    steel = db.get("AISI-4340")
    assert steel.category == "alloy_steel"
    assert steel.yield_strength.quantity.to("MPa").magnitude == pytest.approx(470.0)
    assert steel.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(745.0)
    assert "Table A-21" in steel.ultimate_strength.citation.source
    assert steel.endurance_limit.quantity.to("MPa").magnitude == pytest.approx(372.5)
    # Stronger than the 4140 it sits above.
    assert (
        steel.ultimate_strength.quantity.to("MPa").magnitude
        > db.get("AISI-4140").ultimate_strength.quantity.to("MPa").magnitude
    )


def test_stainless_316_completes_the_austenitic_pair(db: MaterialsDatabase) -> None:
    # 316 is the molybdenum-bearing corrosion-resistant sibling of 304; the two
    # share the ASTM A240 annealed strength minima (30/75 ksi).
    ss = db.get("SS-316")
    assert ss.category == "stainless_steel"
    assert ss.elastic_modulus.quantity.to("GPa").magnitude == pytest.approx(193.0)
    assert ss.density.quantity.to("g/cm**3").magnitude == pytest.approx(8.00)
    assert ss.yield_strength.quantity.to("MPa").magnitude == pytest.approx(205.0)
    assert ss.ultimate_strength.quantity.to("MPa").magnitude == pytest.approx(515.0)
    assert "A240" in ss.yield_strength.citation.source


def test_shear_modulus_derived_from_e_and_nu(db: MaterialsDatabase) -> None:
    # G = E/(2(1+nu)). Steel A36 (200 GPa, 0.26) -> 79.4 GPa;
    # aluminum 6061-T6 (68.9 GPa, 0.33) -> 25.9 GPa.
    a36 = db.get("ASTM-A36")
    expected = a36.elastic_modulus.quantity.to("GPa").magnitude / (
        2 * (1 + a36.poisson_ratio.value)
    )
    assert a36.shear_modulus().to("GPa").magnitude == pytest.approx(expected, rel=1e-9)
    al = db.get("AA-6061-T6")
    assert al.shear_modulus().to("GPa").magnitude == pytest.approx(25.9, rel=1e-2)


def test_bulk_modulus_derived_from_e_and_nu(db: MaterialsDatabase) -> None:
    # K = E/(3(1-2nu)). Steel A992 (200 GPa, 0.30) -> 166.7 GPa.
    a992 = db.get("ASTM-A992")
    expected = a992.elastic_modulus.quantity.to("GPa").magnitude / (
        3 * (1 - 2 * a992.poisson_ratio.value)
    )
    assert a992.bulk_modulus().to("GPa").magnitude == pytest.approx(expected, rel=1e-9)
    assert a992.bulk_modulus().to("GPa").magnitude == pytest.approx(166.7, rel=1e-3)
    # The bulk modulus exceeds the shear modulus for a typical metal (nu < 0.5).
    assert a992.bulk_modulus().to("GPa").magnitude > a992.shear_modulus().to("GPa").magnitude


def test_shear_modulus_feeds_a_torsion_check(db: MaterialsDatabase) -> None:
    # A DB material's derived G drives the shaft twist-angle check directly.
    from anvilate.analysis import shaft_twist_angle
    from anvilate.units import Quantity

    g = db.get("ASTM-A36").shear_modulus()
    theta = shaft_twist_angle(
        torque=Quantity.parse("50 N*m"),
        length=Quantity.parse("1 m"),
        diameter=Quantity.parse("20 mm"),
        shear_modulus=g,
    )
    assert theta.to("degree").magnitude > 0


def test_yield_strength_carries_temper_and_citation(db: MaterialsDatabase) -> None:
    # Scenario: yield strength with temper — the T6 value with its citation.
    prop = db.get("AA-6061-T6").yield_strength
    assert prop.quantity.to("MPa").magnitude == pytest.approx(276.0)
    assert "T6" in prop.citation.condition
    assert prop.citation.source


def test_every_property_is_provenance_tagged(db: MaterialsDatabase) -> None:
    # Scenario: provenance in evidence bundle — each property has a citation with
    # a source and a redistribution-safe license.
    for material_id in db.known_materials():
        citations = db.get(material_id).citations()
        assert citations, material_id
        for name, cite in citations.items():
            assert cite.source, (material_id, name)
            assert cite.license, (material_id, name)
            assert cite.retrieved, (material_id, name)


def test_missing_property_blocks_the_check(db: MaterialsDatabase) -> None:
    # Scenario: missing property blocks the check — require() raises rather than
    # substituting an unsourced value.
    ss304 = db.get("SS-304")
    assert ss304.endurance_limit is None
    with pytest.raises(MaterialPropertyUnavailable):
        ss304.require("endurance_limit")


def test_estimated_property_is_labeled_with_method(db: MaterialsDatabase) -> None:
    # Scenario: derived fatigue parameters are labeled as estimates.
    cite = db.get("ASTM-A36").endurance_limit.citation
    assert cite.estimated is True
    assert cite.method


def test_estimated_property_must_name_method() -> None:
    with pytest.raises(ValueError, match="estimation method"):
        PropertyCitation(
            source="x",
            condition="y",
            license="z",
            retrieved="2026-07-08",
            estimated=True,
        )


def test_unknown_material_suggests_near_miss(db: MaterialsDatabase) -> None:
    with pytest.raises(UnknownMaterialError) as excinfo:
        db.get("AA-6061")
    assert "AA-6061-T6" in excinfo.value.suggestions


def test_wrong_dimension_property_is_rejected() -> None:
    # A modulus given a non-pressure quantity must fail validation, naming the
    # field and the dimension mismatch — the units layer's guarantee, applied to
    # material records.
    record = {
        "id": "BAD-1",
        "name": "bad",
        "category": "test",
        "elastic_modulus": {"quantity": {"magnitude": 5, "unit": "kg"}, "citation": _cite()},
        "poisson_ratio": {"value": 0.3, "citation": _cite()},
        "density": {"quantity": {"magnitude": 7.85, "unit": "g/cm**3"}, "citation": _cite()},
        "yield_strength": {"quantity": {"magnitude": 250, "unit": "MPa"}, "citation": _cite()},
        "ultimate_strength": {"quantity": {"magnitude": 400, "unit": "MPa"}, "citation": _cite()},
    }
    with pytest.raises(
        Exception, match="elastic_modulus expects a"
    ) as exc:  # pydantic wraps the DimensionError
        Material.model_validate(record)
    msg = str(exc.value)
    assert "elastic_modulus" in msg
    assert "pressure" in msg


def test_dataset_license_fills_property_citations() -> None:
    # The dataset states shared license/retrieved once; each property inherits it.
    text = """
dataset:
  name: t
  version: "0"
  license: "TEST-LICENSE"
  retrieved: "2026-01-01"
materials:
  X-1:
    name: X
    category: test
    elastic_modulus:
      quantity: {magnitude: 200, unit: GPa}
      citation: {source: s, condition: c}
    poisson_ratio:
      value: 0.3
      citation: {source: s, condition: c}
    density:
      quantity: {magnitude: 7.85, unit: g/cm**3}
      citation: {source: s, condition: c}
    yield_strength:
      quantity: {magnitude: 250, unit: MPa}
      citation: {source: s, condition: c}
    ultimate_strength:
      quantity: {magnitude: 400, unit: MPa}
      citation: {source: s, condition: c, license: "OVERRIDE"}
"""
    mats = _load_records(text, bundled=True)
    m = mats["X-1"]
    assert m.elastic_modulus.citation.license == "TEST-LICENSE"
    assert m.elastic_modulus.citation.retrieved == "2026-01-01"
    # A property that states its own license keeps it.
    assert m.ultimate_strength.citation.license == "OVERRIDE"


def test_bundled_records_marked_bundled(db: MaterialsDatabase) -> None:
    # Bundled records are distinguishable from user/team extension records.
    assert db.get("AA-6061-T6").bundled is True
    assert db.extension_ids() == []


_EXTENSION_YAML = """
dataset:
  name: acme-internal
  version: "1"
  license: "team-local"
  retrieved: "2026-07-08"
materials:
  ACME-BRACKET-STOCK:
    name: "Acme internal bracket stock"
    category: aluminum
    elastic_modulus:
      quantity: {magnitude: 69, unit: GPa}
      citation: {source: "internal cert", condition: "as-supplied"}
    poisson_ratio:
      value: 0.33
      citation: {source: "internal cert", condition: "as-supplied"}
    density:
      quantity: {magnitude: 2.70, unit: g/cm**3}
      citation: {source: "internal cert", condition: "as-supplied"}
    yield_strength:
      quantity: {magnitude: 300, unit: MPa}
      citation: {source: "internal cert", condition: "as-supplied"}
    ultimate_strength:
      quantity: {magnitude: 330, unit: MPa}
      citation: {source: "internal cert", condition: "as-supplied"}
"""


@pytest.mark.parametrize(
    ("original", "replacement", "reason"),
    [
        # Refused when the file is read now, by the reader a spec uses; the record's own
        # finite check stays beneath it for a record built in Python.
        ("magnitude: 300, unit: MPa", "magnitude: .nan, unit: MPa", "a finite number"),
        ("magnitude: 300, unit: MPa", "magnitude: .inf, unit: MPa", "a finite number"),
        ("value: 0.33", "value: .nan", "a finite number"),
        ("magnitude: 300, unit: MPa", "magnitude: -300, unit: MPa", "yield_strength must be"),
        ("magnitude: 69, unit: GPa", "magnitude: 0, unit: GPa", "elastic_modulus must be"),
        ("value: 0.33", "value: 0.7", "poisson_ratio must lie in (-1, 0.5]"),
        (
            "    ultimate_strength:",
            "    endurance_limit:\n      quantity: {magnitude: -90, unit: MPa}\n"
            '      citation: {source: "internal cert", condition: "R = -1"}\n'
            "    ultimate_strength:",
            "endurance_limit must be positive",
        ),
    ],
)
def test_an_extension_record_that_is_not_a_physical_material_is_refused(
    db: MaterialsDatabase, original: str, replacement: str, reason: str
) -> None:
    """A team's file accepted `.nan`, `.inf`, a negative yield strength and a Poisson ratio
    of 0.7 without a word; the first screen to read an infinite strength failed far from
    the file, as the ValidationError of a model its author never wrote."""
    import yaml

    text = _EXTENSION_YAML.replace(original, replacement, 1)
    assert text != _EXTENSION_YAML
    with pytest.raises((ValueError, yaml.YAMLError), match=re.escape(reason)):
        db.extended(text)


def test_team_local_extension_record_referenced_like_bundled(db: MaterialsDatabase) -> None:
    # Scenario: company part library — a team adds a local record, referenced
    # like any bundled material, but marked as a team-local (non-bundled) record.
    extended = db.extended(_EXTENSION_YAML)
    stock = extended.get("ACME-BRACKET-STOCK")
    assert stock.bundled is False
    assert stock.yield_strength.quantity.to("MPa").magnitude == pytest.approx(300.0)
    assert extended.extension_ids() == ["ACME-BRACKET-STOCK"]
    # The bundled database is left unchanged.
    assert not db.has_material("ACME-BRACKET-STOCK")


def test_extension_overrides_bundled_record(db: MaterialsDatabase) -> None:
    # An extension record supersedes a bundled record of the same ID and is
    # still marked non-bundled, so a report can flag the override.
    override = _EXTENSION_YAML.replace("ACME-BRACKET-STOCK", "AA-6061-T6")
    extended = db.extended(override)
    record = extended.get("AA-6061-T6")
    assert record.bundled is False
    assert record.yield_strength.quantity.to("MPa").magnitude == pytest.approx(300.0)
    assert len(extended) == len(db)  # override, not addition


def test_standards_resolver_backs_spec_reference_validation() -> None:
    # The materials database is the single source of truth for reference
    # validation: a spec referencing a DB material validates, and an unknown
    # one is rejected with a suggestion drawn from the database.
    from anvilate.spec import (
        AcceptanceCriteria,
        DesignSpec,
        Manufacturing,
        ManufacturingProcess,
        MaterialRef,
        Provenanced,
        StandardComponentInterface,
        UnknownReferenceError,
        ValidationTier,
        validate_references,
    )
    from anvilate.standards import default_standards_resolver
    from anvilate.units import UnitSystem

    resolver = default_standards_resolver()

    def _spec(material: str) -> DesignSpec:
        return DesignSpec(
            name="probe",
            description="probe",
            units=Provenanced.stated(UnitSystem.SI),
            material=MaterialRef(ref=material),
            manufacturing=Manufacturing(process=ManufacturingProcess.CNC_MILLING),
            interfaces=[StandardComponentInterface(ref="NEMA23", tag="bore")],
            acceptance=AcceptanceCriteria(tiers=[ValidationTier.T0_GEOMETRY]),
        )

    validate_references(_spec("AA-6061-T6"), resolver)  # resolves against the DB

    with pytest.raises(UnknownReferenceError) as exc:
        validate_references(_spec("AA-6061-T7"), resolver)
    assert "AA-6061-T6" in exc.value.suggestions


def _cite() -> dict:
    return {
        "source": "s",
        "condition": "c",
        "license": "l",
        "retrieved": "2026-07-08",
    }


# --- Components database (NEMA frames) ---


@pytest.fixture(scope="module")
def cdb():
    from anvilate.standards import default_components_db

    return default_components_db()


def test_nema23_mounting_geometry_from_database(cdb) -> None:
    # Scenario: NEMA 23 resolution — the mounting bolt-square and pilot bore come
    # from the database record, each with a citation.
    frame = cdb.get("NEMA23")
    assert frame.bolt_spacing.quantity.to("mm").magnitude == pytest.approx(47.14)
    assert frame.pilot_diameter.quantity.to("mm").magnitude == pytest.approx(38.1)
    assert frame.bolt_spacing.citation.source
    assert frame.bolt_spacing.citation.license


def test_component_citations_expose_the_evidence_trail(cdb) -> None:
    # Mirrors Material.citations(): every recorded dimension carries its source.
    citations = cdb.get("NEMA23").citations()
    assert set(citations) == {
        "faceplate_width",
        "bolt_spacing",
        "pilot_diameter",
        "mounting_hole",
    }
    for name, cite in citations.items():
        assert isinstance(cite, PropertyCitation), name
        assert cite.source and cite.license, name


def test_component_properties_are_length_dimensioned(cdb) -> None:
    for component_id in cdb.known_components():
        frame = cdb.get(component_id)
        for field in ("faceplate_width", "bolt_spacing", "pilot_diameter", "mounting_hole"):
            assert getattr(frame, field).quantity.has_dimension("[length]"), (component_id, field)


def test_component_wrong_dimension_rejected() -> None:
    from anvilate.standards import NemaFrame

    record = {
        "id": "BAD",
        "name": "bad",
        "faceplate_width": {"quantity": {"magnitude": 5, "unit": "kg"}, "citation": _cite()},
        "bolt_spacing": {"quantity": {"magnitude": 31, "unit": "mm"}, "citation": _cite()},
        "pilot_diameter": {"quantity": {"magnitude": 22, "unit": "mm"}, "citation": _cite()},
        "mounting_hole": {"quantity": {"magnitude": 3, "unit": "mm"}, "citation": _cite()},
    }
    with pytest.raises(Exception, match="For further information visit https") as exc:
        NemaFrame.model_validate(record)
    msg = str(exc.value)
    assert "faceplate_width" in msg
    assert "length" in msg


def test_nema34_mounting_geometry_from_database(cdb) -> None:
    # NEMA 34 extends the golden-path frames: its 2.74 in bolt square and
    # 2.875 in pilot boss are unambiguous NEMA standard values.
    frame = cdb.get("NEMA34")
    assert frame.bolt_spacing.quantity.to("mm").magnitude == pytest.approx(69.6)
    assert frame.pilot_diameter.quantity.to("mm").magnitude == pytest.approx(73.025)
    assert frame.mounting_hole.quantity.to("mm").magnitude == pytest.approx(5.0)


def test_coverage_gap_surfaces_rather_than_guessing(cdb) -> None:
    # Scenario: coverage gap surfaces to user — an un-recorded frame is unknown
    # (with a near-miss), never silently estimated.
    from anvilate.standards import UnknownComponentError, default_standards_resolver

    assert not cdb.has_component("NEMA42")
    with pytest.raises(UnknownComponentError) as exc:
        cdb.get("NEMA42")
    assert exc.value.suggestions  # offers the closest recorded frames
    assert not default_standards_resolver().has_component("NEMA42")


def test_bundled_frames_marked_bundled(cdb) -> None:
    # Bundled frames are distinguishable from user/team extension records.
    assert cdb.get("NEMA23").bundled is True
    assert cdb.extension_ids() == []


_COMPONENT_EXTENSION_YAML = """
dataset:
  name: acme-internal-components
  version: "1"
  source: "Acme internal engineering standard"
  license: "team-local"
  retrieved: "2026-07-08"
frames:
  ACME-MOUNT-1:
    name: "Acme internal motor mount"
    faceplate_width:
      quantity: {magnitude: 60.0, unit: mm}
      citation: {condition: "internal drawing"}
    bolt_spacing:
      quantity: {magnitude: 50.0, unit: mm}
      citation: {condition: "internal drawing"}
    pilot_diameter:
      quantity: {magnitude: 40.0, unit: mm}
      citation: {condition: "internal drawing"}
    mounting_hole:
      quantity: {magnitude: 5.0, unit: mm}
      citation: {condition: "M5 mounting screw"}
"""


def test_team_local_component_extension_referenced_like_bundled(cdb) -> None:
    # Scenario: company part library — a team adds a local component record,
    # referenced like any bundled frame but marked team-local (non-bundled).
    extended = cdb.extended(_COMPONENT_EXTENSION_YAML)
    mount = extended.get("ACME-MOUNT-1")
    assert mount.bundled is False
    assert mount.bolt_spacing.quantity.to("mm").magnitude == pytest.approx(50.0)
    assert extended.extension_ids() == ["ACME-MOUNT-1"]
    # The team-local record's provenance is preserved end to end.
    assert mount.pilot_diameter.citation.license == "team-local"
    # The bundled database is left unchanged.
    assert not cdb.has_component("ACME-MOUNT-1")


def test_component_extension_overrides_bundled_record(cdb) -> None:
    # An extension record of the same ID supersedes the bundled one and is marked
    # non-bundled, so a team can correct a frame without forking the seed.
    override = _COMPONENT_EXTENSION_YAML.replace("ACME-MOUNT-1", "NEMA23")
    extended = cdb.extended(override)
    frame = extended.get("NEMA23")
    assert frame.bundled is False
    assert frame.bolt_spacing.quantity.to("mm").magnitude == pytest.approx(50.0)
    # The bundled database still holds the original standardized value.
    assert cdb.get("NEMA23").bundled is True
    assert cdb.get("NEMA23").bolt_spacing.quantity.to("mm").magnitude == pytest.approx(47.14)


def test_resolver_composes_component_db_and_seed() -> None:
    # The DB-backed frames, the bearing table, and the fastener/extrusion tables
    # are one component set.
    from anvilate.standards import default_standards_resolver

    resolver = default_standards_resolver()
    known = set(resolver.known_components())
    assert {"NEMA17", "NEMA23", "NEMA34", "EXT-4040", "EXT-2020", "ISO4762-M5"} <= known
    assert "6204" in known  # bearings resolve as standard components too
    assert resolver.has_component("NEMA23")  # from the components DB
    assert resolver.has_component("6204")  # from the bearing table
    assert resolver.has_component("EXT-4040")  # from the extrusion table
    assert not resolver.has_component("6211")  # a bearing not in the seed is unknown


# --- Deep-groove ball bearing boundary dimensions (ISO 15) ---


@pytest.fixture(scope="module")
def bearings():
    from anvilate.standards import default_bearing_table

    return default_bearing_table()


def test_bearing_boundary_dimensions_with_citation(bearings) -> None:
    # 608 (the ubiquitous skate bearing) is 8 x 22 x 7 mm; each dimension carries
    # its ISO 15 citation.
    b608 = bearings.get("608")
    assert b608.bore.quantity.to("mm").magnitude == pytest.approx(8.0)
    assert b608.outer_diameter.quantity.to("mm").magnitude == pytest.approx(22.0)
    assert b608.width.quantity.to("mm").magnitude == pytest.approx(7.0)
    assert "ISO 15" in b608.bore.citation.source
    assert b608.bore.citation.license
    # 6204: 20 x 47 x 14 mm, the light-series 20 mm-bore bearing.
    b6204 = bearings.get("6204")
    assert b6204.bore.quantity.to("mm").magnitude == pytest.approx(20.0)
    assert b6204.outer_diameter.quantity.to("mm").magnitude == pytest.approx(47.0)
    assert b6204.width.quantity.to("mm").magnitude == pytest.approx(14.0)


def test_bearing_dimensions_are_length(bearings) -> None:
    for designation in bearings.designations():
        rec = bearings.get(designation)
        for field in ("bore", "outer_diameter", "width"):
            assert getattr(rec, field).quantity.has_dimension("[length]"), (designation, field)


def test_bearing_citations_expose_the_evidence_trail(bearings) -> None:
    citations = bearings.get("6000").citations()
    assert set(citations) == {"bore", "outer_diameter", "width"}
    for name, cite in citations.items():
        assert isinstance(cite, PropertyCitation), name
        assert cite.source and cite.license, name


def test_bearing_ordering_is_numeric(bearings) -> None:
    # 608 sorts before the 6000-series, not lexically after 6304.
    designations = bearings.designations()
    assert designations.index("608") < designations.index("6000")
    assert designations.index("6000") < designations.index("6204")


def test_bearing_series_extends_to_40mm_bore(bearings) -> None:
    # The 60/62/63 series now reach a 30-40 mm bore: 6008 (40x68x15) and the
    # medium 6306 (30x72x19).
    b6008 = bearings.get("6008")
    assert b6008.bore.quantity.to("mm").magnitude == pytest.approx(40.0)
    assert b6008.outer_diameter.quantity.to("mm").magnitude == pytest.approx(68.0)
    b6306 = bearings.get("6306")
    assert b6306.outer_diameter.quantity.to("mm").magnitude == pytest.approx(72.0)
    assert b6306.width.quantity.to("mm").magnitude == pytest.approx(19.0)


def test_bearing_series_reach_50mm_bore(bearings) -> None:
    # All three series now extend to a 50 mm bore: 6010 (50x80x16), the light
    # 6210 (50x90x20), and the medium 6310 (50x110x27).
    b6010 = bearings.get("6010")
    assert b6010.bore.quantity.to("mm").magnitude == pytest.approx(50.0)
    assert b6010.outer_diameter.quantity.to("mm").magnitude == pytest.approx(80.0)
    b6210 = bearings.get("6210")
    assert b6210.outer_diameter.quantity.to("mm").magnitude == pytest.approx(90.0)
    b6310 = bearings.get("6310")
    assert b6310.outer_diameter.quantity.to("mm").magnitude == pytest.approx(110.0)
    assert b6310.width.quantity.to("mm").magnitude == pytest.approx(27.0)


def test_bearing_thin_section_68_series(bearings) -> None:
    # The 68-series thin-section bearings share a bore with the 60-series but have
    # a much smaller OD and width: 6804 is 20x32x7 (vs the 60-series 6004 42x12).
    b6800 = bearings.get("6800")
    assert b6800.bore.quantity.to("mm").magnitude == pytest.approx(10.0)
    assert b6800.outer_diameter.quantity.to("mm").magnitude == pytest.approx(19.0)
    assert b6800.width.quantity.to("mm").magnitude == pytest.approx(5.0)
    b6804 = bearings.get("6804")
    assert b6804.outer_diameter.quantity.to("mm").magnitude == pytest.approx(32.0)
    # Thinner than the extra-light 60-series bearing of the same 20 mm bore.
    assert (
        b6804.outer_diameter.quantity.to("mm").magnitude
        < bearings.get("6004").outer_diameter.quantity.to("mm").magnitude
    )


def test_bearing_unknown_designation_surfaces_gap(bearings) -> None:
    from anvilate.standards import UnknownBearingError

    with pytest.raises(UnknownBearingError) as exc:
        bearings.get("6211")  # not in the seed; a gap, not a guess
    assert exc.value.suggestions


def test_bundled_bearings_marked_bundled(bearings) -> None:
    # Bundled bearings are distinguishable from user/team extension records.
    assert bearings.get("6204").bundled is True
    assert bearings.extension_ids() == []


_BEARING_EXTENSION_YAML = """
dataset:
  name: acme-internal-bearings
  version: "1"
  source: "Acme internal bearing spec"
  license: "team-local"
  retrieved: "2026-07-08"
bearings:
  "ACME-SPINDLE-1": {bore: 22, outer_diameter: 50, width: 14}
"""


def test_team_local_bearing_extension_referenced_like_bundled(bearings) -> None:
    # Scenario: company part library — a team registers a special bearing,
    # referenced like any bundled one but marked team-local (non-bundled).
    extended = bearings.extended(_BEARING_EXTENSION_YAML)
    special = extended.get("ACME-SPINDLE-1")
    assert special.bundled is False
    assert special.bore.quantity.to("mm").magnitude == pytest.approx(22.0)
    assert extended.extension_ids() == ["ACME-SPINDLE-1"]
    # The bundled table is left unchanged.
    assert not bearings.has_bearing("ACME-SPINDLE-1")


def test_bearing_extension_overrides_bundled_record(bearings) -> None:
    # An extension record of the same designation supersedes the bundled one and
    # is marked non-bundled.
    override = _BEARING_EXTENSION_YAML.replace("ACME-SPINDLE-1", "6204")
    extended = bearings.extended(override)
    b = extended.get("6204")
    assert b.bundled is False
    assert b.outer_diameter.quantity.to("mm").magnitude == pytest.approx(50.0)
    # The bundled table still holds the standardized ISO 15 value (47 mm OD).
    assert bearings.get("6204").bundled is True
    assert bearings.get("6204").outer_diameter.quantity.to("mm").magnitude == pytest.approx(47.0)


# --- IEC motor frames (IEC 60072-1) ---


@pytest.fixture(scope="module")
def iec_frames():
    from anvilate.standards import default_iec_frame_table

    return default_iec_frame_table()


def test_iec_frame_mounting_dimensions_with_citation(iec_frames) -> None:
    # IEC 60072-1:2022 Table 1, frame 100L: H 100, A 160, B 140, C 63, K 12.
    f = iec_frames.get("100L")
    assert f.shaft_height.quantity.to("mm").magnitude == pytest.approx(100.0)
    assert f.hole_spacing_width.quantity.to("mm").magnitude == pytest.approx(160.0)
    assert f.hole_spacing_length.quantity.to("mm").magnitude == pytest.approx(140.0)
    assert f.shaft_to_hole.quantity.to("mm").magnitude == pytest.approx(63.0)
    assert f.fixing_hole.quantity.to("mm").magnitude == pytest.approx(12.0)
    assert f.fixing_bolt == "M10"
    assert "IEC 60072-1" in f.shaft_height.citation.source
    assert f.shaft_height.citation.license
    # Frame 160M: H 160, A 254, B 210, C 108, K 14.5, M12.
    g = iec_frames.get("160M")
    assert g.shaft_height.quantity.to("mm").magnitude == pytest.approx(160.0)
    assert g.hole_spacing_width.quantity.to("mm").magnitude == pytest.approx(254.0)
    assert g.fixing_hole.quantity.to("mm").magnitude == pytest.approx(14.5)


def test_iec_frame_shaft_height_matches_the_frame_number(iec_frames) -> None:
    # The frame designation's leading digits ARE the shaft height H, by definition.
    for designation in iec_frames.designations():
        digits = int("".join(c for c in designation if c.isdigit()))
        assert iec_frames.get(designation).shaft_height.quantity.to("mm").magnitude == digits


def test_iec_frame_dimensions_are_length(iec_frames) -> None:
    fields = (
        "shaft_height",
        "hole_spacing_width",
        "hole_spacing_length",
        "shaft_to_hole",
        "fixing_hole",
    )
    for designation in iec_frames.designations():
        rec = iec_frames.get(designation)
        for field in fields:
            assert getattr(rec, field).quantity.has_dimension("[length]"), (designation, field)


def test_iec_frame_ordering_is_by_shaft_height(iec_frames) -> None:
    designations = iec_frames.designations()
    assert designations.index("90L") < designations.index("100L")
    assert designations.index("56M") == 0 and designations[-1].startswith("400")


def test_iec_frame_unknown_designation_surfaces_gap(iec_frames) -> None:
    from anvilate.standards import UnknownIecFrameError

    with pytest.raises(UnknownIecFrameError) as exc:
        iec_frames.get("100X")  # not a standard frame; a gap, not a guess
    assert exc.value.suggestions


def test_iec_frame_citations_expose_the_evidence_trail(iec_frames) -> None:
    citations = iec_frames.get("132M").citations()
    assert set(citations) == {
        "shaft_height",
        "hole_spacing_width",
        "hole_spacing_length",
        "shaft_to_hole",
        "fixing_hole",
    }
    for name, cite in citations.items():
        assert isinstance(cite, PropertyCitation), name
        assert cite.source and cite.license, name


# --- IEC motor flanges (IEC 60072-1 Table 2) ---


@pytest.fixture(scope="module")
def iec_flanges():
    from anvilate.standards import default_iec_flange_table

    return default_iec_flange_table()


def test_iec_flange_mounting_dimensions_with_citation(iec_flanges) -> None:
    # IEC 60072-1:2022 Table 2, flange 215: M 215, N 180, P 250, S 14.5, 4 holes, j6, M12.
    f = iec_flanges.get("215")
    assert f.pitch_circle.quantity.to("mm").magnitude == pytest.approx(215.0)
    assert f.spigot.quantity.to("mm").magnitude == pytest.approx(180.0)
    assert f.outside.quantity.to("mm").magnitude == pytest.approx(250.0)
    assert f.free_hole.quantity.to("mm").magnitude == pytest.approx(14.5)
    assert f.number_of_holes == 4
    assert f.spigot_fit == "j6" and f.tapped_thread == "M12"
    assert "IEC 60072-1" in f.pitch_circle.citation.source
    # The larger flanges take eight holes and the h6 spigot fit.
    g = iec_flanges.get("600")
    assert g.number_of_holes == 8 and g.spigot_fit == "h6"
    assert g.pitch_circle.quantity.to("mm").magnitude == pytest.approx(600.0)


def test_iec_flange_number_is_its_pitch_circle(iec_flanges) -> None:
    # The flange number IS the pitch circle diameter M, by definition.
    for designation in iec_flanges.designations():
        assert iec_flanges.get(designation).pitch_circle.quantity.to("mm").magnitude == int(
            designation
        )


def test_iec_flange_spigot_is_smaller_than_the_pitch_circle(iec_flanges) -> None:
    # The locating spigot N sits inside the bolt circle M, which sits inside the outside P.
    for designation in iec_flanges.designations():
        rec = iec_flanges.get(designation)
        n = rec.spigot.quantity.to("mm").magnitude
        m = rec.pitch_circle.quantity.to("mm").magnitude
        p = rec.outside.quantity.to("mm").magnitude
        assert n < m < p, designation


def test_iec_flange_unknown_designation_surfaces_gap(iec_flanges) -> None:
    from anvilate.standards import UnknownIecFlangeError

    with pytest.raises(UnknownIecFlangeError) as exc:
        iec_flanges.get("216")  # near 215 but not a standard flange; a gap, not a guess
    assert exc.value.suggestions  # 215 is the near miss


# --- EN channels (EN 10365 Tables 11 and 13) ---


@pytest.fixture(scope="module")
def en_channels():
    from anvilate.standards import default_en_channel_table

    return default_en_channel_table()


def test_en_channel_dimensions_with_citation(en_channels) -> None:
    # EN 10365 Table 13, UPN 160: h 160, b 65, s 7.5, t 10.5, A 24.0 cm2, G 18.8 kg/m.
    c = en_channels.get("UPN 160")
    assert c.height.quantity.to("mm").magnitude == pytest.approx(160.0)
    assert c.flange_width.quantity.to("mm").magnitude == pytest.approx(65.0)
    assert c.web_thickness.quantity.to("mm").magnitude == pytest.approx(7.5)
    assert c.flange_thickness.quantity.to("mm").magnitude == pytest.approx(10.5)
    assert c.area.quantity.to("cm^2").magnitude == pytest.approx(24.0)
    assert c.mass.quantity.to("kg/m").magnitude == pytest.approx(18.8)
    assert "EN 10365" in c.height.citation.source
    # Table 11, UPE 200 (parallel flange): h 200, b 80, s 6.0, t 11.0.
    u = en_channels.get("UPE 200")
    assert u.height.quantity.to("mm").magnitude == pytest.approx(200.0)
    assert u.flange_width.quantity.to("mm").magnitude == pytest.approx(80.0)
    assert u.web_thickness.quantity.to("mm").magnitude == pytest.approx(6.0)


def test_en_channel_covers_both_families(en_channels) -> None:
    designations = en_channels.designations()
    assert sum(d.startswith("UPE") for d in designations) == 14
    assert sum(d.startswith("UPN") for d in designations) == 18
    # UPE sorts before UPN, each family in ascending depth.
    assert designations[0] == "UPE 80" and designations[-1] == "UPN 400"


def test_en_channel_area_scales_with_depth(en_channels) -> None:
    # Within a family the area grows monotonically with the section depth.
    for family in ("UPE", "UPN"):
        rows = [en_channels.get(d) for d in en_channels.designations() if d.startswith(family)]
        areas = [r.area.quantity.to("cm^2").magnitude for r in rows]
        assert areas == sorted(areas), family


def test_en_channel_unknown_designation_surfaces_gap(en_channels) -> None:
    from anvilate.standards import UnknownEnChannelError

    with pytest.raises(UnknownEnChannelError) as exc:
        en_channels.get("UPN 170")  # between 160 and 180; a gap, not a guess
    assert exc.value.suggestions


def test_en_channel_citations_expose_the_evidence_trail(en_channels) -> None:
    citations = en_channels.get("UPE 240").citations()
    assert {
        "height",
        "flange_width",
        "web_thickness",
        "flange_thickness",
        "area",
        "mass",
    } <= set(citations)
    for name, cite in citations.items():
        assert isinstance(cite, PropertyCitation), name
        assert cite.source and cite.license, name


#: The published radii of gyration of every channel size the properties tables cover, read
#: with the rest of the row. They are NOT bundled: they are the independent check on what
#: is, since i_y = sqrt(I_y/A), i_z = sqrt(I_z/A) and W_el.z = I_z/(b - y_s) must all come
#: out of the stored values.
_UPE_DERIVED = {
    "UPE 120": (4.86, 1.90),
    "UPE 140": (5.71, 2.07),
    "UPE 160": (6.48, 2.22),
    "UPE 180": (7.34, 2.39),
    "UPE 200": (8.11, 2.54),
    "UPE 220": (8.90, 2.70),
    "UPE 240": (9.67, 2.84),
    "UPE 270": (10.83, 2.99),
    "UPE 300": (11.76, 3.08),
    "UPE 330": (12.74, 3.17),
    "UPE 360": (13.79, 3.29),
    "UPE 400": (15.11, 3.37),
}


_UPN_DERIVED = {
    "UPN 100": (3.91, 1.47),
    "UPN 120": (4.62, 1.59),
    "UPN 140": (5.45, 1.75),
    "UPN 160": (6.21, 1.89),
    "UPN 180": (6.95, 2.02),
    "UPN 200": (7.70, 2.14),
    "UPN 220": (8.48, 2.30),
    "UPN 240": (9.22, 2.42),
    "UPN 260": (9.99, 2.56),
    "UPN 280": (10.9, 2.74),
    "UPN 300": (11.7, 2.90),
    "UPN 320": (12.1, 2.81),
    "UPN 350": (12.9, 2.72),
    "UPN 400": (14.9, 3.04),
}

#: The two rows whose PRINTED derived value disagrees with the row's own I and A, with what
#: settles that it is the printing and not the reading. A second publisher (ArcelorMittal's
#: Orange Book, taper flange channels UPN) prints the same figures, so neither is a
#: transcription slip here.
_PUBLISHED_DISAGREEMENTS = {
    ("UPN 320", "i_y"): (
        "both publishers print i_y = 12,1 cm while sqrt(I_y/A) is 11,97 from their own "
        "I_y = 10870 and A = 75,80 (the Orange Book rounds I_y to 10900, which gives "
        "11,99). I_y is confirmed to 0,06% by W_el.y = I_y/(h/2) and A to 0,2% by i_z, so "
        "the printed i_y is the outlier"
    ),
    ("UPN 400", "W_el.z"): (
        "both publishers print W_el.z = 102 cm^3 while I_z/(b - y_s) is 101,3 from their "
        "own I_z = 846, b = 110 and y_s = 2,65. i_z confirms I_z and A to 0,03%, and y_s "
        "would have to be 2,706 for 102 to come out"
    ),
}


def test_every_published_channel_property_satisfies_its_own_identities(en_channels) -> None:
    """The extraction is checked by arithmetic, not by trust.

    Three identities hold across the table and none of their right-hand sides is stored:
    the two radii of gyration against sqrt(I/A), and the weak-axis modulus against
    I_z/(b - y_s), which is also what fixes the meaning of the centroid offset -- the
    distance from the OUTER FACE OF THE WEB, not from the centroid of anything. A
    transposed digit in any of I_y, I_z, A, b or y_s breaks one of them.
    """
    worst = {"UPE": 0.0, "UPN": 0.0}
    for designation, (iy_cm, iz_cm) in {**_UPE_DERIVED, **_UPN_DERIVED}.items():
        family = designation.split()[0]
        row = en_channels.get(designation)
        area = row.area.quantity.to("cm^2").magnitude
        strong = row.second_moment_strong.quantity.to("cm^4").magnitude
        weak = row.second_moment_weak.quantity.to("cm^4").magnitude
        width = row.flange_width.quantity.to("cm").magnitude
        offset = row.centroid_offset.quantity.to("cm").magnitude
        checks = (
            ((strong / area) ** 0.5, iy_cm, "i_y"),
            ((weak / area) ** 0.5, iz_cm, "i_z"),
            (
                weak / (width - offset),
                row.elastic_modulus_weak.quantity.to("cm^3").magnitude,
                "W_el.z",
            ),  # fmt: skip
        )
        for computed, published, symbol in checks:
            error = abs(computed - published) / published
            if (designation, symbol) in _PUBLISHED_DISAGREEMENTS:
                # Named, with the arithmetic that settles which side is wrong, rather than
                # folded into a band wide enough to hide it.
                assert error < 0.012, (
                    f"{designation}: {symbol} is now {error:.2%} out, and the recorded "
                    f"disagreement was about 1%: {_PUBLISHED_DISAGREEMENTS[designation, symbol]}"
                )
                continue
            worst[family] = max(worst[family], error)
            assert error < 0.005, (
                f"{designation}: {symbol} computes {computed:.4g} against the published "
                f"{published:.4g}, {error:.2%} apart. One of the stored values is not the "
                "one the table printed"
            )
    # The agreement is what establishes the reading, so the gate holds each family's band
    # too: a row that merely landed inside 0.5% would widen it without anyone noticing. The
    # UPN band is the looser one because its figures are printed to three significant
    # figures where the UPE table gives four.
    assert worst["UPE"] < 0.002, f"the UPE identities are now {worst['UPE']:.3%}, was 0.17%"
    assert worst["UPN"] < 0.005, f"the UPN identities are now {worst['UPN']:.3%}, was 0.42%"


def test_a_single_channel_refuses_the_section_a_symmetric_screen_would_take(
    en_channels,
) -> None:
    """A channel twists under a moment in the plane of its centroid.

    The properties are published and the cross-section is refused, which is the whole
    design: a section object built from them would be screened for bending alone and the
    torsion would never appear. The source says the same thing from the other end -- its
    plastic modulus applies only to a PAIRED, doubly symmetric section -- which is why no
    plastic modulus is bundled.
    """
    from anvilate.refusal import RefusalError

    row = en_channels.get("UPE 200")
    assert row.second_moment_strong is not None
    with pytest.raises(RefusalError, match="its centroid and its shear centre") as exc:
        row.section()
    assert "shear centre" in str(exc.value) and "paired" in str(exc.value)
    assert exc.value.remedies[0].subject == "element_params.profile"
    assert not any("plastic" in field for field in type(row).model_fields), (
        "a plastic modulus read from that table is a paired section's, not this one's"
    )


def test_every_channel_size_now_carries_properties(en_channels) -> None:
    """There is no longer a size without them. The second publication covers UPE 120-400
    and UPN 100-400 except UPN 380; the six sizes it misses read theirs from a third, which
    is checked separately because those rows carry six properties rather than nine.

    What each row must NOT have is a zero standing in for a missing value, which is the
    failure this test was written for: a screen reading 0 for A_vz would pass a shear check
    it should refuse.
    """
    covered = {d for d in en_channels.designations() if en_channels.get(d).second_moment_strong}
    assert covered == set(en_channels.designations())
    second = set(_UPE_DERIVED) | set(_UPN_DERIVED)
    assert covered - second == set(_UPN_SMALL) | {"UPE 80", "UPE 100"}
    for designation in covered:
        row = en_channels.get(designation)
        for field in (
            "root_radius",
            "second_moment_strong",
            "elastic_modulus_strong",
            "shear_area",
            "second_moment_weak",
            "elastic_modulus_weak",
            "torsion_constant",
            "warping_constant",
            "centroid_offset",
            "shear_centre_offset",
        ):
            value = getattr(row, field)
            assert value is None or value.quantity.magnitude > 0, (designation, field)


def test_the_property_citations_name_the_publication_they_were_read_from(en_channels) -> None:
    """A property cited to the dimension table would point at a table it is not in."""
    citations = en_channels.get("UPE 300").citations()
    dimensions = citations["height"].source
    properties = citations["second_moment_strong"].source
    assert properties != dimensions
    assert "Thueringen" in properties and "Edition 12" in properties
    assert citations["torsion_constant"].source == properties


def test_the_radius_carries_the_condition_its_own_source_puts_on_it(en_channels) -> None:
    """The radius is the manufacturer's, and the source says what it may be used for.

    Both pages footnote it: flange and web radii "vary from manufacturer to manufacturer
    and are therefore not specified in accordance with EN 10365", and a radius so specified
    is "intended solely for the calculation of nominal values for static properties and
    must not be used for any other purpose". A radius cited to EN 10365 would attribute to
    that standard a value it does not give, and a reader detailing a cope or a weld access
    hole from this field would be using a number its own publisher rules out.
    """
    for designation in ("UPE 200", "UPN 240"):
        radius = en_channels.get(designation).root_radius
        assert radius is not None
        condition = radius.citation.condition
        assert "EN 10365 does not specify" in condition, condition
        assert "nominal static properties" in condition, condition
        dimensions = en_channels.get(designation).height.citation.source
        assert radius.citation.source != dimensions, (
            "the radius is cited to the properties publication, which names the standard "
            "it tabulates, and not to the dimension table, which does not give it"
        )


# --- EN universal beams (EN 10365 Table 7) ---


@pytest.fixture(scope="module")
def universal_beams():
    from anvilate.standards import default_universal_beam_table

    return default_universal_beam_table()


def test_universal_beam_dimensions_with_citation(universal_beams) -> None:
    # EN 10365 Table 7, UB 457x191x67: h 453.4, b 189.9, s 8.5, t 12.7, A 85.5, G 67.1.
    b = universal_beams.get("UB 457x191x67")
    assert b.height.quantity.to("mm").magnitude == pytest.approx(453.4)
    assert b.flange_width.quantity.to("mm").magnitude == pytest.approx(189.9)
    assert b.web_thickness.quantity.to("mm").magnitude == pytest.approx(8.5)
    assert b.flange_thickness.quantity.to("mm").magnitude == pytest.approx(12.7)
    assert b.area.quantity.to("cm^2").magnitude == pytest.approx(85.5)
    assert b.mass.quantity.to("kg/m").magnitude == pytest.approx(67.1)
    assert "EN 10365" in b.height.citation.source


def test_universal_beam_table_spans_the_serial_sizes(universal_beams) -> None:
    designations = universal_beams.designations()
    assert len(designations) == 91
    assert designations[0] == "UB 127x76x13"
    assert designations[-1] == "UB 1016x305x584"


def test_universal_beam_mass_matches_the_section_density(universal_beams) -> None:
    # Mass per metre is the area times steel's density (~0.785 kg/m per cm2).
    for d in universal_beams.designations():
        rec = universal_beams.get(d)
        a = rec.area.quantity.to("cm^2").magnitude
        g = rec.mass.quantity.to("kg/m").magnitude
        assert 0.76 < g / a < 0.80, (d, a, g)


def test_universal_beam_unknown_designation_surfaces_gap(universal_beams) -> None:
    from anvilate.standards import UnknownUniversalBeamError

    with pytest.raises(UnknownUniversalBeamError) as exc:
        universal_beams.get("UB 457x191x68")  # near 67 but not standard; a gap
    assert exc.value.suggestions


# --- EN universal columns (EN 10365 Table 8) ---


@pytest.fixture(scope="module")
def universal_columns():
    from anvilate.standards import default_universal_column_table

    return default_universal_column_table()


def test_universal_column_dimensions_with_citation(universal_columns) -> None:
    # EN 10365 Table 8, UC 254x254x73: h 254.1, b 254.6, s 8.6, t 14.2, A 93.1, G 73.1.
    c = universal_columns.get("UC 254x254x73")
    assert c.height.quantity.to("mm").magnitude == pytest.approx(254.1)
    assert c.flange_width.quantity.to("mm").magnitude == pytest.approx(254.6)
    assert c.web_thickness.quantity.to("mm").magnitude == pytest.approx(8.6)
    assert c.flange_thickness.quantity.to("mm").magnitude == pytest.approx(14.2)
    assert c.area.quantity.to("cm^2").magnitude == pytest.approx(93.1)
    assert c.mass.quantity.to("kg/m").magnitude == pytest.approx(73.1)
    assert "EN 10365" in c.height.citation.source


def test_universal_column_table_spans_the_serial_sizes(universal_columns) -> None:
    designations = universal_columns.designations()
    assert len(designations) == 41
    assert designations[0] == "UC 152x152x23"
    assert designations[-1] == "UC 356x406x1299"


def test_universal_column_mass_matches_the_section_density(universal_columns) -> None:
    # Mass per metre is the area times steel's density: 1 cm2 over 1 m of steel at
    # 7.85 g/cm3 is 0.785 kg/m, so G/A sits near 0.785 for every row.
    for d in universal_columns.designations():
        rec = universal_columns.get(d)
        a = rec.area.quantity.to("cm^2").magnitude
        g = rec.mass.quantity.to("kg/m").magnitude
        assert 0.76 < g / a < 0.80, (d, a, g)


def test_universal_column_unknown_designation_surfaces_gap(universal_columns) -> None:
    from anvilate.standards import UnknownUniversalColumnError

    with pytest.raises(UnknownUniversalColumnError) as exc:
        universal_columns.get("UC 254x254x74")  # near 73 but not standard; a gap
    assert exc.value.suggestions


# --- What the universal sections' root radii make: a cross-section (EN 10365 + a datasheet) ---
#
# The anchor: the second moments a producer's own datasheet prints for every bundled UB and
# UC size whose root radius was read from that datasheet, (I_y, I_z) in cm^4 and as printed,
# so a test can tell a disagreement from the publisher's own rounding. The datasheet is
# British Steel's "Sections: dimensions and properties" of 2026-07-20. Computing the section
# from the bundled dimensions and this radius reproduces both, which is what makes the radius
# -- the one dimension EN 10365 does not specify -- evidence rather than a guess.
_UK_PUBLISHED_I = {
    "UB 127x76x13": ("473", "56"),
    "UB 152x89x16": ("834", "90"),
    "UB 178x102x19": ("1356", "137"),
    "UB 203x102x23": ("2105", "164"),
    "UB 203x133x25": ("2340", "308"),
    "UB 203x133x30": ("2896", "385"),
    "UB 254x102x22": ("2841", "119"),
    "UB 254x102x25": ("3415", "149"),
    "UB 254x102x28": ("4005", "179"),
    "UB 254x146x31": ("4413", "448"),
    "UB 254x146x37": ("5537", "571"),
    "UB 254x146x43": ("6544", "677"),
    "UB 305x102x25": ("4455", "123"),
    "UB 305x102x28": ("5366", "155"),
    "UB 305x102x33": ("6501", "194"),
    "UB 305x127x37": ("7171", "336"),
    "UB 305x127x42": ("8196", "389"),
    "UB 305x127x48": ("9575", "461"),
    "UB 305x165x40": ("8503", "764"),
    "UB 305x165x46": ("9899", "896"),
    "UB 305x165x54": ("11696", "1063"),
    "UB 356x171x45": ("12195", "811"),
    "UB 356x171x51": ("14265", "969"),
    "UB 356x171x57": ("16168", "1109"),
    "UB 356x171x67": ("19592", "1362"),
    "UB 406x140x39": ("12679", "410"),
    "UB 406x140x46": ("15856", "538"),
    "UB 406x178x54": ("18893", "1022"),
    "UB 406x178x60": ("21767", "1203"),
    "UB 406x178x67": ("24502", "1365"),
    "UB 406x178x74": ("27481", "1546"),
    "UB 457x152x52": ("21586", "645"),
    "UB 457x152x60": ("25717", "795"),
    "UB 457x152x67": ("29144", "913"),
    "UB 457x152x74": ("32891", "1047"),
    "UB 457x152x82": ("36806", "1185"),
    "UB 457x191x67": ("29597", "1452"),
    "UB 457x191x74": ("33536", "1672"),
    "UB 457x191x82": ("37268", "1871"),
    "UB 457x191x89": ("41232", "2090"),
    "UB 457x191x98": ("45944", "2348"),
    "UB 533x210x82": ("47539", "2007"),
    "UB 533x210x92": ("55227", "2389"),
    "UB 533x210x101": ("61519", "2692"),
    "UB 533x210x109": ("66822", "2943"),
    "UB 533x210x122": ("76043", "3388"),
    "UB 610x229x101": ("77398", "2917"),
    "UB 610x229x113": ("88936", "3437"),
    "UB 610x229x125": ("100228", "3935"),
    "UB 610x229x140": ("113395", "4509"),
    "UB 610x305x149": ("126738", "9309"),
    "UB 610x305x179": ("153886", "11410"),
    "UB 610x305x238": ("210333", "15839"),
    "UB 686x254x125": ("119448", "4385"),
    "UB 686x254x140": ("137723", "5186"),
    "UB 686x254x152": ("151811", "5786"),
    "UB 686x254x170": ("171782", "6633"),
    "UB 762x267x134": ("152061", "4790"),
    "UB 762x267x147": ("169871", "5457"),
    "UB 762x267x173": ("206651", "6852"),
    "UB 762x267x197": ("241326", "8177"),
    "UB 838x292x176": ("247120", "7800"),
    "UB 838x292x194": ("280274", "9068"),
    "UB 838x292x226": ("340802", "11361"),
    "UB 914x305x201": ("325254", "9423"),
    "UB 914x305x224": ("376414", "11236"),
    "UB 914x305x253": ("436305", "13301"),
    "UB 914x305x271": ("471633", "14518"),
    "UB 914x305x289": ("504187", "15597"),
    "UB 914x305x313": ("548297", "17039"),
    "UB 914x305x345": ("625645", "19515"),
    "UB 914x305x381": ("697408", "21975"),
    "UB 914x419x343": ("625780", "39156"),
    "UB 914x419x388": ("719635", "45438"),
    "UB 1016x305x222": ("407961", "9546"),
    "UB 1016x305x249": ("481192", "11754"),
    "UB 1016x305x272": ("553974", "14004"),
    "UB 1016x305x314": ("644063", "16232"),
    "UB 1016x305x350": ("722965", "18460"),
    "UB 1016x305x393": ("807503", "20496"),
    "UB 1016x305x415": ("853121", "21707"),
    "UB 1016x305x494": ("1027960", "26824"),
    "UB 1016x305x584": ("1246072", "33433"),
    "UC 152x152x23": ("1250", "400"),
    "UC 152x152x30": ("1748", "560"),
    "UC 152x152x37": ("2210", "706"),
    "UC 203x203x46": ("4605", "1549"),
    "UC 203x203x52": ("5296", "1778"),
    "UC 203x203x60": ("6162", "2065"),
    "UC 203x203x71": ("7655", "2538"),
    "UC 203x203x86": ("9486", "3128"),
    "UC 254x254x73": ("11643", "3910"),
    "UC 254x254x89": ("14504", "4860"),
    "UC 254x254x107": ("17747", "5931"),
    "UC 254x254x132": ("22765", "7535"),
    "UC 254x254x167": ("30234", "9875"),
    "UC 305x305x97": ("22504", "7310"),
    "UC 305x305x118": ("27927", "9061"),
    "UC 305x305x137": ("33070", "10702"),
    "UC 305x305x158": ("39002", "12572"),
    "UC 305x305x198": ("51159", "16303"),
    "UC 305x305x240": ("64458", "20319"),
    "UC 305x305x283": ("79127", "24641"),
    "UC 356x368x129": ("40591", "14613"),
    "UC 356x368x153": ("48935", "17556"),
    "UC 356x368x177": ("57464", "20532"),
    "UC 356x368x202": ("66607", "23692"),
    "UC 356x406x235": ("79431", "30997"),
    "UC 356x406x287": ("100221", "38682"),
    "UC 356x406x340": ("122889", "46859"),
    "UC 356x406x393": ("146964", "55374"),
    "UC 356x406x467": ("183349", "67842"),
    "UC 356x406x509": ("204886", "75411"),
    "UC 356x406x551": ("227284", "82681"),
    "UC 356x406x592": ("250519", "90184"),
    "UC 356x406x634": ("275191", "98138"),
}

# The seven comparisons that fall outside the datasheet's own printing, and why. On the two
# deepest UB families the standard's depth and the datasheet's differ: 951.0 mm against
# 950.7 on UB 914x305x381, 970.0 against 970.3 on UB 1016x305x222, and 0.1 mm on the rest of
# the UB 1016x305 range. The section computed from the bundled depth is therefore not quite
# the section the datasheet tabulated, and the gap is bounded here rather than widening the
# band for all 232 comparisons.
_UK_DEPTH_GAPS = {
    ("UB 914x305x381", "I_y"): 1e-4,
    ("UB 914x305x381", "I_z"): 3e-3,
    ("UB 1016x305x222", "I_y"): 1e-3,
    ("UB 1016x305x249", "I_y"): 3e-4,
    ("UB 1016x305x272", "I_y"): 3e-4,
    ("UB 1016x305x314", "I_y"): 3e-4,
    ("UB 1016x305x393", "I_y"): 3e-4,
}

# The sizes with no bundled radius: EN 10365 lists them, the datasheet does not.
_NO_RADIUS = (
    "UB 356x127x33",
    "UB 356x127x39",
    "UB 914x305x425",
    "UB 914x305x474",
    "UB 914x305x521",
    "UB 914x305x576",
    "UB 914x305x238",
    "UB 1016x305x438",
    "UC 356x406x677",
    "UC 356x406x744",
    "UC 356x406x818",
    "UC 356x406x900",
    "UC 356x406x990",
    "UC 356x406x1086",
    "UC 356x406x1202",
    "UC 356x406x1299",
)


def _uk_records(universal_beams, universal_columns):
    """Every bundled UB and UC record, the two families read the same way."""
    for table in (universal_beams, universal_columns):
        for designation in table.designations():
            yield designation, table.get(designation)


def _printed_band(text: str) -> float:
    """What the last digit the datasheet printed could be hiding: half of it, and a little
    over, so a figure rounded at exactly half agrees."""
    places = len(text.split(".")[1]) if "." in text else 0
    return 0.6 * 10.0**-places


def test_every_universal_section_with_a_radius_reproduces_the_published_second_moments(
    universal_beams, universal_columns
) -> None:
    """The bundled dimensions plus the datasheet's radius give the datasheet's own I_y and
    I_z, to the last digit it prints -- 225 of the 232 comparisons, with the other seven
    named and bounded above. A mistyped radius moves I_z by more than the printing hides.
    """
    checked = 0
    for designation, record in _uk_records(universal_beams, universal_columns):
        if record.root_radius is None:
            continue
        section = record.section()
        strong, weak = _UK_PUBLISHED_I[designation]
        for axis, computed, printed in (
            ("I_y", section.second_moment.to("cm^4").magnitude, strong),
            ("I_z", section.second_moment_transverse.to("cm^4").magnitude, weak),
        ):
            published = float(printed)
            gap = _UK_DEPTH_GAPS.get((designation, axis))
            if gap is None:
                assert abs(computed - published) <= _printed_band(printed), (
                    designation,
                    axis,
                    computed,
                    printed,
                )
            else:
                assert abs(computed - published) / published <= gap, (designation, axis)
            checked += 1
    assert checked == 232


def test_the_published_band_is_tight_enough_to_catch_a_wrong_radius(
    universal_beams, universal_columns
) -> None:
    """The gate above is worth only as much as its band, so here is what the band rejects:
    no bundled radius could be half a millimetre small -- less than the step between two
    tabulated radii -- without the strong-axis comparison failing, on any of the 116 sizes.

    Only I_y is asked. The fillets sit beside the web, where they add almost nothing to I_z:
    on UB 457x191x82 half a millimetre moves I_z by 0.15 cm^4 against a figure printed to
    the nearest 1, so the weak axis cannot see a radius error at all.
    """
    from anvilate.analysis.section import CrossSection
    from anvilate.units import Quantity

    checked = 0
    for designation, record in _uk_records(universal_beams, universal_columns):
        if record.root_radius is None:
            continue
        radius = record.root_radius.quantity.to("mm").magnitude
        wrong = CrossSection.rolled_i_section(
            depth=record.height.quantity,
            flange_width=record.flange_width.quantity,
            flange_thickness=record.flange_thickness.quantity,
            web_thickness=record.web_thickness.quantity,
            root_radius=Quantity(magnitude=radius - 0.5, unit="mm"),
        )
        printed = _UK_PUBLISHED_I[designation][0]
        computed = wrong.second_moment.to("cm^4").magnitude
        assert abs(computed - float(printed)) > _printed_band(printed), (designation, printed)
        checked += 1
    assert checked == 116


def test_the_published_second_moments_cover_the_bundled_radii_both_ways(
    universal_beams, universal_columns
) -> None:
    """Every size with a radius has a published row to be held to, and every published row
    belongs to a size that has one: a row that stops matching a designation would otherwise
    drop out of the gate in silence."""
    with_radius = {
        designation
        for designation, record in _uk_records(universal_beams, universal_columns)
        if record.root_radius is not None
    }
    assert with_radius == set(_UK_PUBLISHED_I)
    assert len(with_radius) == 116
    without = {
        designation
        for designation, record in _uk_records(universal_beams, universal_columns)
        if record.root_radius is None
    }
    assert without == set(_NO_RADIUS)
    assert set(_UK_DEPTH_GAPS) <= {(d, axis) for d in with_radius for axis in ("I_y", "I_z")}


def test_a_universal_section_without_a_radius_refuses_rather_than_guessing_the_fillet(
    universal_beams, universal_columns
) -> None:
    """A rolled I is not three rectangles, so a section with no radius is refused, not
    estimated: on an IPE 200 the four fillets are 4% of the area. The refusal names the
    lever a caller can move."""
    from anvilate.refusal import RefusalError

    for designation in _NO_RADIUS:
        table = universal_beams if designation.startswith("UB ") else universal_columns
        record = table.get(designation)
        assert record.root_radius is None
        with pytest.raises(RefusalError, match="has no root radius in the") as exc:
            record.section()
        assert "no root root" not in str(exc.value)
        assert "root radius" in str(exc.value)
        assert [r.subject for r in exc.value.remedies] == ["element_params.profile"]


def test_the_universal_section_area_is_the_tabulated_one_not_the_geometric_one(
    universal_columns,
) -> None:
    """UC 254x254x73's nominal dimensions and four fillets come out 2.2% heavier than the
    area EN 10365 tabulates, and there the geometry disagrees with the mass: the tabulated
    area times steel's density is the tabulated mass per metre, the geometric area is 2.2%
    above it. An area 2% high is a compression capacity 2% high, so the section carries the
    mass-consistent one. This pins that choice, which a reader would otherwise call a bug.
    """
    from anvilate.analysis.section import CrossSection

    record = universal_columns.get("UC 254x254x73")
    tabulated = record.area.quantity.to("cm^2").magnitude
    assert tabulated == pytest.approx(93.1)
    geometric = CrossSection.rolled_i_section(
        depth=record.height.quantity,
        flange_width=record.flange_width.quantity,
        flange_thickness=record.flange_thickness.quantity,
        web_thickness=record.web_thickness.quantity,
        root_radius=record.root_radius.quantity,
    ).area.to("cm^2")
    assert geometric.magnitude / tabulated == pytest.approx(1.022, abs=0.001)
    section = record.section()
    assert section.area.to("cm^2").magnitude == pytest.approx(tabulated)
    # Mass per metre is the tabulated area times steel's density, not the geometric area's.
    mass = record.mass.quantity.to("kg/m").magnitude
    assert tabulated * 7.85 / 10 == pytest.approx(mass, rel=2e-3)
    assert geometric.magnitude * 7.85 / 10 / mass == pytest.approx(1.022, abs=0.001)
    # tau_max = k*V/A is V over the web area, so the form factor is formed from the same A.
    web = (
        record.height.quantity.to("mm").magnitude * record.web_thickness.quantity.to("mm").magnitude
    )
    assert section.shear_form_factor == pytest.approx(tabulated * 100 / web)


def test_the_root_radius_cites_the_datasheet_and_not_the_standard(
    universal_beams, universal_columns
) -> None:
    """EN 10365 does not specify r, so the standard's citation cannot carry it. Every
    radius cites the producer's datasheet it was read from, and says so, while every other
    dimension still cites the standard."""
    for designation, record in _uk_records(universal_beams, universal_columns):
        citations = record.citations()
        assert "EN 10365" in citations["height"].source, designation
        if record.root_radius is None:
            assert "root_radius" not in citations, designation
            continue
        radius = citations["root_radius"]
        assert "British Steel" in radius.source, designation
        assert "2026-07-20" in radius.source, designation
        assert radius.source != citations["height"].source, designation
        assert "EN 10365 does not specify" in radius.condition, designation


# --- Parallel dowel pins (ISO 2338) ---


@pytest.fixture(scope="module")
def dowels():
    from anvilate.standards import default_dowel_pin_table

    return default_dowel_pin_table()


def test_dowel_pin_dimensions_with_citation(dowels) -> None:
    # A 6 mm ISO 2338 pin: diameter 6 mm at class m6, 1.2 mm chamfer, stocked
    # 12-60 mm; each dimension carries its ISO 2338 citation.
    p6 = dowels.get("ISO2338-6")
    assert p6.nominal_diameter.quantity.to("mm").magnitude == pytest.approx(6.0)
    assert p6.tolerance_class == "m6"
    assert p6.chamfer.quantity.to("mm").magnitude == pytest.approx(1.2)
    assert p6.length_min.quantity.to("mm").magnitude == pytest.approx(12.0)
    assert p6.length_max.quantity.to("mm").magnitude == pytest.approx(60.0)
    assert "ISO 2338" in p6.nominal_diameter.citation.source
    assert p6.nominal_diameter.citation.license


def test_dowel_pin_dimensions_are_length(dowels) -> None:
    for designation in dowels.designations():
        rec = dowels.get(designation)
        for field in ("nominal_diameter", "chamfer", "length_min", "length_max"):
            assert getattr(rec, field).quantity.has_dimension("[length]"), (designation, field)


def test_dowel_pin_citations_expose_the_evidence_trail(dowels) -> None:
    citations = dowels.get("ISO2338-3").citations()
    assert set(citations) == {"nominal_diameter", "chamfer", "length_min", "length_max"}
    for name, cite in citations.items():
        assert isinstance(cite, PropertyCitation), name
        assert cite.source and cite.license, name


def test_dowel_pin_ordering_is_numeric(dowels) -> None:
    # ISO2338-2 sorts before ISO2338-10 by nominal diameter, not lexically.
    designations = dowels.designations()
    assert designations.index("ISO2338-2") < designations.index("ISO2338-10")
    assert designations.index("ISO2338-10") < designations.index("ISO2338-20")


def test_dowel_pin_length_range_is_ordered(dowels) -> None:
    for designation in dowels.designations():
        rec = dowels.get(designation)
        lo = rec.length_min.quantity.to("mm").magnitude
        hi = rec.length_max.quantity.to("mm").magnitude
        assert lo < hi, designation


def test_dowel_pin_unknown_designation_surfaces_gap(dowels) -> None:
    from anvilate.standards import UnknownDowelPinError

    with pytest.raises(UnknownDowelPinError) as exc:
        dowels.get("ISO2338-7")  # not a standard size; a gap, not a guess
    assert exc.value.suggestions


def test_dowel_pins_resolve_as_standard_components() -> None:
    # Dowel pins join the one component set the resolver answers over.
    from anvilate.standards import default_standards_resolver

    resolver = default_standards_resolver()
    assert resolver.has_component("ISO2338-6")
    assert "ISO2338-6" in set(resolver.known_components())
    assert not resolver.has_component("ISO2338-7")


# --- Socket-head cap screws (ISO 4762) ---


@pytest.fixture(scope="module")
def cap_screws():
    from anvilate.standards import default_cap_screw_table

    return default_cap_screw_table()


def test_cap_screw_head_geometry_with_citation(cap_screws) -> None:
    # An M5 socket-head cap screw: head 8.5 mm dia x 5 mm high, 4 mm hex key; each
    # dimension carries its ISO 4762 citation.
    m5 = cap_screws.get("ISO4762-M5")
    assert m5.head_diameter.quantity.to("mm").magnitude == pytest.approx(8.5)
    assert m5.head_height.quantity.to("mm").magnitude == pytest.approx(5.0)
    assert m5.socket.quantity.to("mm").magnitude == pytest.approx(4.0)
    assert "ISO 4762" in m5.head_diameter.citation.source
    assert m5.head_diameter.citation.license


def test_cap_screw_dimensions_are_length(cap_screws) -> None:
    for designation in cap_screws.designations():
        rec = cap_screws.get(designation)
        for field in ("head_diameter", "head_height", "socket"):
            assert getattr(rec, field).quantity.has_dimension("[length]"), (designation, field)


def test_cap_screw_citations_expose_the_evidence_trail(cap_screws) -> None:
    citations = cap_screws.get("ISO4762-M6").citations()
    assert set(citations) == {"head_diameter", "head_height", "socket"}
    for name, cite in citations.items():
        assert isinstance(cite, PropertyCitation), name
        assert cite.source and cite.license, name


def test_cap_screw_ordering_is_numeric(cap_screws) -> None:
    # M4 sorts before M10 by nominal thread diameter, not lexically.
    designations = cap_screws.designations()
    assert designations.index("ISO4762-M4") < designations.index("ISO4762-M10")
    assert designations.index("ISO4762-M10") < designations.index("ISO4762-M20")


def test_cap_screw_head_clears_its_thread(cap_screws) -> None:
    # A head must be wider than its thread so a counterbore is a real feature: the
    # M6 head (10 mm) is well over the 6 mm nominal.
    m6 = cap_screws.get("ISO4762-M6")
    assert m6.head_diameter.quantity.to("mm").magnitude > 6.0


def test_cap_screw_unknown_designation_surfaces_gap(cap_screws) -> None:
    from anvilate.standards import UnknownCapScrewError

    with pytest.raises(UnknownCapScrewError) as exc:
        cap_screws.get("ISO4762-M7")  # not a standard socket-head size
    assert exc.value.suggestions


def test_cap_screws_resolve_as_standard_components() -> None:
    # Cap screws now resolve from the table, retiring the old ISO4762-M5 seed stub.
    from anvilate.standards import default_standards_resolver

    resolver = default_standards_resolver()
    assert resolver.has_component("ISO4762-M5")
    assert "ISO4762-M8" in set(resolver.known_components())
    assert not resolver.has_component("ISO4762-M7")


# --- Plain washers (ISO 7089) ---


@pytest.fixture(scope="module")
def washers():
    from anvilate.standards import default_washer_table

    return default_washer_table()


def test_washer_dimensions_with_citation(washers) -> None:
    # An M6 plain washer: 6.4 mm bore, 12 mm outer, 1.6 mm thick; each dimension
    # carries its ISO 7089 citation.
    w6 = washers.get("ISO7089-M6")
    assert w6.inner_diameter.quantity.to("mm").magnitude == pytest.approx(6.4)
    assert w6.outer_diameter.quantity.to("mm").magnitude == pytest.approx(12.0)
    assert w6.thickness.quantity.to("mm").magnitude == pytest.approx(1.6)
    assert "ISO 7089" in w6.inner_diameter.citation.source
    assert w6.inner_diameter.citation.license


def test_washer_dimensions_are_length(washers) -> None:
    for designation in washers.designations():
        rec = washers.get(designation)
        for field in ("inner_diameter", "outer_diameter", "thickness"):
            assert getattr(rec, field).quantity.has_dimension("[length]"), (designation, field)


def test_washer_citations_expose_the_evidence_trail(washers) -> None:
    citations = washers.get("ISO7089-M5").citations()
    assert set(citations) == {"inner_diameter", "outer_diameter", "thickness"}
    for name, cite in citations.items():
        assert isinstance(cite, PropertyCitation), name
        assert cite.source and cite.license, name


def test_washer_ordering_is_numeric(washers) -> None:
    # M4 sorts before M10 by nominal thread size, not lexically.
    designations = washers.designations()
    assert designations.index("ISO7089-M4") < designations.index("ISO7089-M10")
    assert designations.index("ISO7089-M10") < designations.index("ISO7089-M20")


def test_washer_bore_clears_and_face_exceeds_its_thread(washers) -> None:
    # The bore must clear the nominal thread and the outer face must exceed it, so
    # the washer is a real bearing surface: M8 bore 8.4 > 8, outer 16 > 8.4.
    w8 = washers.get("ISO7089-M8")
    bore = w8.inner_diameter.quantity.to("mm").magnitude
    outer = w8.outer_diameter.quantity.to("mm").magnitude
    assert bore > 8.0
    assert outer > bore


def test_washer_unknown_designation_surfaces_gap(washers) -> None:
    from anvilate.standards import UnknownWasherError

    with pytest.raises(UnknownWasherError) as exc:
        washers.get("ISO7089-M7")  # not a standard washer size
    assert exc.value.suggestions


def test_washers_resolve_as_standard_components() -> None:
    from anvilate.standards import default_standards_resolver

    resolver = default_standards_resolver()
    assert resolver.has_component("ISO7089-M6")
    assert "ISO7089-M8" in set(resolver.known_components())
    assert not resolver.has_component("ISO7089-M7")


# --- Hexagon nuts (ISO 4032) ---


@pytest.fixture(scope="module")
def hex_nuts():
    from anvilate.standards import default_hex_nut_table

    return default_hex_nut_table()


def test_hex_nut_dimensions_with_citation(hex_nuts) -> None:
    # An M6 hex nut: 10 mm across flats, 5.2 mm high; each dimension carries its
    # ISO 4032 citation.
    n6 = hex_nuts.get("ISO4032-M6")
    assert n6.width_across_flats.quantity.to("mm").magnitude == pytest.approx(10.0)
    assert n6.height.quantity.to("mm").magnitude == pytest.approx(5.2)
    assert "ISO 4032" in n6.width_across_flats.citation.source
    assert n6.width_across_flats.citation.license


def test_hex_nut_dimensions_are_length(hex_nuts) -> None:
    for designation in hex_nuts.designations():
        rec = hex_nuts.get(designation)
        for field in ("width_across_flats", "height"):
            assert getattr(rec, field).quantity.has_dimension("[length]"), (designation, field)


def test_hex_nut_citations_expose_the_evidence_trail(hex_nuts) -> None:
    citations = hex_nuts.get("ISO4032-M8").citations()
    assert set(citations) == {"width_across_flats", "height"}
    for name, cite in citations.items():
        assert isinstance(cite, PropertyCitation), name
        assert cite.source and cite.license, name


def test_hex_nut_ordering_is_numeric(hex_nuts) -> None:
    designations = hex_nuts.designations()
    assert designations.index("ISO4032-M4") < designations.index("ISO4032-M10")
    assert designations.index("ISO4032-M10") < designations.index("ISO4032-M20")


def test_hex_nut_uses_iso4032_width_not_din934(hex_nuts) -> None:
    # ISO 4032 narrowed the M10 and M12 widths across flats from the old DIN 934
    # sizes (17, 19) to 16 and 18 — the retrieved values must be the ISO ones.
    assert hex_nuts.get("ISO4032-M10").width_across_flats.quantity.to(
        "mm"
    ).magnitude == pytest.approx(16.0)
    assert hex_nuts.get("ISO4032-M12").width_across_flats.quantity.to(
        "mm"
    ).magnitude == pytest.approx(18.0)


def test_hex_nut_unknown_designation_surfaces_gap(hex_nuts) -> None:
    from anvilate.standards import UnknownHexNutError

    with pytest.raises(UnknownHexNutError) as exc:
        hex_nuts.get("ISO4032-M7")  # not a standard nut size
    assert exc.value.suggestions


def test_hex_nuts_resolve_as_standard_components() -> None:
    from anvilate.standards import default_standards_resolver

    resolver = default_standards_resolver()
    assert resolver.has_component("ISO4032-M6")
    assert "ISO4032-M8" in set(resolver.known_components())
    assert not resolver.has_component("ISO4032-M7")


# --- Hexagon-head bolts (ISO 4014 / 4017) ---


@pytest.fixture(scope="module")
def hex_bolts():
    from anvilate.standards import default_hex_bolt_table

    return default_hex_bolt_table()


def test_hex_bolt_head_geometry_with_citation(hex_bolts) -> None:
    # An M8 hex bolt head: 13 mm across flats, 5.3 mm high; each dimension carries
    # its ISO 4014/4017 citation.
    b8 = hex_bolts.get("ISO4014-M8")
    assert b8.width_across_flats.quantity.to("mm").magnitude == pytest.approx(13.0)
    assert b8.head_height.quantity.to("mm").magnitude == pytest.approx(5.3)
    assert "ISO 4014" in b8.width_across_flats.citation.source
    assert b8.width_across_flats.citation.license


def test_hex_bolt_dimensions_are_length(hex_bolts) -> None:
    for designation in hex_bolts.designations():
        rec = hex_bolts.get(designation)
        for field in ("width_across_flats", "head_height"):
            assert getattr(rec, field).quantity.has_dimension("[length]"), (designation, field)


def test_hex_bolt_citations_expose_the_evidence_trail(hex_bolts) -> None:
    citations = hex_bolts.get("ISO4014-M6").citations()
    assert set(citations) == {"width_across_flats", "head_height"}
    for name, cite in citations.items():
        assert isinstance(cite, PropertyCitation), name
        assert cite.source and cite.license, name


def test_hex_bolt_ordering_is_numeric(hex_bolts) -> None:
    designations = hex_bolts.designations()
    assert designations.index("ISO4014-M4") < designations.index("ISO4014-M10")
    assert designations.index("ISO4014-M10") < designations.index("ISO4014-M20")


def test_hex_bolt_head_shares_wrench_size_with_nut(hex_bolts) -> None:
    # ISO 4014 bolt heads and ISO 4032 nuts take the same wrench: M10 is 16 mm
    # across flats for both, so a joint's toolset is consistent.
    from anvilate.standards import default_hex_nut_table

    bolt_s = hex_bolts.get("ISO4014-M10").width_across_flats.quantity.to("mm").magnitude
    nut_s = (
        default_hex_nut_table().get("ISO4032-M10").width_across_flats.quantity.to("mm").magnitude
    )
    assert bolt_s == pytest.approx(nut_s)


def test_hex_bolt_unknown_designation_surfaces_gap(hex_bolts) -> None:
    from anvilate.standards import UnknownHexBoltError

    with pytest.raises(UnknownHexBoltError) as exc:
        hex_bolts.get("ISO4014-M7")  # not a standard bolt size
    assert exc.value.suggestions


def test_hex_bolts_resolve_as_standard_components() -> None:
    from anvilate.standards import default_standards_resolver

    resolver = default_standards_resolver()
    assert resolver.has_component("ISO4014-M8")
    assert "ISO4014-M6" in set(resolver.known_components())
    assert not resolver.has_component("ISO4014-M7")


# --- T-slot extrusion profiles ---


@pytest.fixture(scope="module")
def extrusions():
    from anvilate.standards import default_extrusion_table

    return default_extrusion_table()


def test_extrusion_profile_dimensions_with_citation(extrusions) -> None:
    # A 40x40 profile: 40 mm module, 10 mm T-slot; each dimension carries its
    # (vendor-convention) citation.
    p40 = extrusions.get("EXT-4040")
    assert p40.profile_width.quantity.to("mm").magnitude == pytest.approx(40.0)
    assert p40.slot_width.quantity.to("mm").magnitude == pytest.approx(10.0)
    assert p40.profile_width.citation.source
    assert p40.profile_width.citation.license


def test_extrusion_dimensions_are_length(extrusions) -> None:
    for designation in extrusions.designations():
        rec = extrusions.get(designation)
        for field in ("profile_width", "slot_width"):
            assert getattr(rec, field).quantity.has_dimension("[length]"), (designation, field)


def test_extrusion_series_ordering_is_numeric(extrusions) -> None:
    # 20 series sorts before 40 series by module width, not lexically.
    designations = extrusions.designations()
    assert designations.index("EXT-2020") < designations.index("EXT-3030")
    assert designations.index("EXT-3030") < designations.index("EXT-4545")


def test_extrusion_slot_fits_within_its_module(extrusions) -> None:
    # The T-slot is a mouth in the face, so it must be narrower than the module.
    for designation in extrusions.designations():
        rec = extrusions.get(designation)
        width = rec.profile_width.quantity.to("mm").magnitude
        slot = rec.slot_width.quantity.to("mm").magnitude
        assert 0 < slot < width, designation


def test_extrusion_provenance_flags_vendor_convention(extrusions) -> None:
    # T-slot cross-sections are not an ISO standard; the citation must name the
    # vendor convention so a report never presents the slot as a universal fact.
    cite = extrusions.get("EXT-2020").slot_width.citation
    assert "vendor" in cite.condition.lower()


def test_extrusion_unknown_designation_surfaces_gap(extrusions) -> None:
    from anvilate.standards import UnknownExtrusionError

    with pytest.raises(UnknownExtrusionError) as exc:
        extrusions.get("EXT-8080")  # not in the bundled convention
    assert exc.value.suggestions


def test_extrusions_resolve_as_standard_components() -> None:
    # Extrusions now resolve from the table, retiring the old EXT-* seed stubs.
    from anvilate.standards import default_standards_resolver

    resolver = default_standards_resolver()
    assert resolver.has_component("EXT-3030")
    assert "EXT-4545" in set(resolver.known_components())
    assert not resolver.has_component("EXT-8080")


# --- Metric clearance holes (ISO 273) ---


@pytest.fixture(scope="module")
def clearance():
    from anvilate.standards import default_clearance_table

    return default_clearance_table()


def test_clearance_hole_lookup_returns_diameter_and_citation(clearance) -> None:
    # Scenario: clearance hole lookup — an M5 screw at normal fit returns the
    # standard clearance diameter with its source citation.
    from anvilate.standards import Fit

    normal = clearance.get("M5", Fit.NORMAL)
    assert normal.quantity.to("mm").magnitude == pytest.approx(5.5)
    assert "ISO 273" in normal.citation.source
    assert normal.citation.license
    # Fit changes the diameter; normal is the default.
    assert clearance.get("M5", Fit.CLOSE).quantity.to("mm").magnitude == pytest.approx(5.3)
    assert clearance.get("M5").quantity == normal.quantity


def test_clearance_holes_are_length_dimensioned(clearance) -> None:
    for size in clearance.sizes():
        assert clearance.get(size).quantity.has_dimension("[length]"), size


def test_clearance_hole_ordering_is_numeric(clearance) -> None:
    # M2.5 sorts between M2 and M3, not lexically after M2.
    assert clearance.sizes()[:3] == ["M2", "M2.5", "M3"]


def test_clearance_hole_unknown_size_surfaces_gap(clearance) -> None:
    from anvilate.standards import UnknownThreadSizeError

    with pytest.raises(UnknownThreadSizeError):
        clearance.get("M7")  # not a preferred size; no record rather than a guess


# --- Metric thread pitch and tap drill (ISO 261 / 724) ---


@pytest.fixture(scope="module")
def threads():
    from anvilate.standards import default_thread_table

    return default_thread_table()


def test_thread_pitch_and_tap_drill_lookup(threads) -> None:
    m5 = threads.get("M5")
    assert m5.pitch.quantity.to("mm").magnitude == pytest.approx(0.8)
    assert m5.tap_drill.quantity.to("mm").magnitude == pytest.approx(4.2)
    assert "ISO 261" in m5.pitch.citation.source
    assert m5.tap_drill.citation.license


def test_thread_dimensions_are_length(threads) -> None:
    for size in threads.sizes():
        rec = threads.get(size)
        assert rec.pitch.quantity.has_dimension("[length]"), size
        assert rec.tap_drill.quantity.has_dimension("[length]"), size


def test_thread_unknown_size_surfaces_gap(threads) -> None:
    from anvilate.standards import UnknownThreadSizeError

    with pytest.raises(UnknownThreadSizeError):
        threads.get("M7")


def test_fine_pitch_thread_resolved_distinct_from_coarse(threads) -> None:
    # A fine M8x1 is a distinct record from coarse M8; its 75% tap drill is the
    # major diameter minus the finer pitch (8 - 1 = 7.0 mm vs 6.8 for coarse).
    coarse = threads.get("M8")
    fine = threads.get("M8x1")
    assert coarse.pitch.quantity.to("mm").magnitude == pytest.approx(1.25)
    assert fine.pitch.quantity.to("mm").magnitude == pytest.approx(1.0)
    assert fine.tap_drill.quantity.to("mm").magnitude == pytest.approx(7.0)
    assert "fine" in fine.pitch.citation.condition
    assert "coarse" in coarse.pitch.citation.condition


def test_fine_pitch_sorts_by_diameter_then_designation(threads) -> None:
    # Fine threads sort by nominal diameter (M8x1 near M8), not lexically, and
    # ties on diameter break on the designation string.
    sizes = threads.sizes()
    assert sizes.index("M8x1") == sizes.index("M8") + 1
    assert sizes.index("M10x1") < sizes.index("M10x1.25")
    assert sizes.index("M10x1.25") < sizes.index("M12")


def test_larger_preferred_sizes_resolved(clearance, threads) -> None:
    # M14/M16/M20 extend the ISO 273/261 coverage past M12.
    from anvilate.standards import Fit

    assert clearance.get("M16", Fit.NORMAL).quantity.to("mm").magnitude == pytest.approx(17.5)
    assert clearance.get("M20", Fit.COARSE).quantity.to("mm").magnitude == pytest.approx(24.0)
    assert clearance.get("M14", Fit.CLOSE).quantity.to("mm").magnitude == pytest.approx(15.0)
    m20 = threads.get("M20")
    assert m20.pitch.quantity.to("mm").magnitude == pytest.approx(2.5)
    assert m20.tap_drill.quantity.to("mm").magnitude == pytest.approx(17.5)
    assert threads.get("M16").pitch.quantity.to("mm").magnitude == pytest.approx(2.0)


def test_m22_and_m24_sizes_resolved(clearance, threads) -> None:
    # M22/M24 extend the ISO 273/261 coverage past M20.
    from anvilate.standards import Fit

    assert clearance.get("M22", Fit.NORMAL).quantity.to("mm").magnitude == pytest.approx(24.0)
    assert clearance.get("M24", Fit.CLOSE).quantity.to("mm").magnitude == pytest.approx(25.0)
    assert clearance.get("M24", Fit.COARSE).quantity.to("mm").magnitude == pytest.approx(28.0)
    m24 = threads.get("M24")
    assert m24.pitch.quantity.to("mm").magnitude == pytest.approx(3.0)
    assert m24.tap_drill.quantity.to("mm").magnitude == pytest.approx(21.0)
    assert threads.get("M22").pitch.quantity.to("mm").magnitude == pytest.approx(2.5)


def test_m27_and_m30_sizes_resolved(clearance, threads) -> None:
    # M27/M30 extend fastener coverage to M30 (heavy machinery / structural).
    from anvilate.standards import Fit

    assert clearance.get("M30", Fit.NORMAL).quantity.to("mm").magnitude == pytest.approx(33.0)
    assert clearance.get("M27", Fit.COARSE).quantity.to("mm").magnitude == pytest.approx(32.0)
    m30 = threads.get("M30")
    assert m30.pitch.quantity.to("mm").magnitude == pytest.approx(3.5)
    assert m30.tap_drill.quantity.to("mm").magnitude == pytest.approx(26.5)  # 30 - 3.5
    assert threads.get("M27").tap_drill.quantity.to("mm").magnitude == pytest.approx(24.0)


# --- ASME B36.10M pipe schedules ------------------------------------------


def test_pipe_schedule_table_is_internally_consistent():
    """A transcribed dimension table's own arithmetic is the cheapest guard on it."""
    from anvilate.standards import default_pipe_schedule_table

    table = default_pipe_schedule_table()
    assert len(table) == 108
    assert table.nominal_sizes()[:4] == ["1/2", "3/4", "1", "1-1/4"]
    assert table.nominal_sizes()[-3:] == ["18", "20", "24"]

    # Every schedule of a given NPS shares one outside diameter — that is the point of
    # the schedule system, and a transcription slip would break it.
    for nps in table.nominal_sizes():
        diameters = {
            table.get(nps, schedule).outside_diameter.quantity.to("mm").magnitude
            for schedule in table.schedules(nps)
        }
        assert len(diameters) == 1, (nps, diameters)

    for designation in table.designations():
        nps, schedule = designation.removeprefix("NPS ").split(" SCH ")
        pipe = table.get(nps, schedule)
        od = pipe.outside_diameter.quantity.to("mm").magnitude
        wall = pipe.wall_thickness.quantity.to("mm").magnitude
        # A wall over half the outside diameter would close the bore.
        assert 0 < wall < od / 2, designation
        assert pipe.inside_diameter.to("mm").magnitude == pytest.approx(od - 2 * wall)
        assert pipe.flow_area.to("mm**2").magnitude > 0
        assert pipe.citations()["wall_thickness"].source.startswith("ASME B36.10M")

    # Wall thickness rises monotonically with schedule at every size.
    for nps in table.nominal_sizes():
        walls = [
            table.get(nps, schedule).wall_thickness.quantity.to("mm").magnitude
            for schedule in ("10", "40", "80", "160")
        ]
        assert walls == sorted(walls), (nps, walls)
        # And the outside diameter rises with nominal size.
    diameters = [
        table.get(nps, "40").outside_diameter.quantity.to("mm").magnitude
        for nps in table.nominal_sizes()
    ]
    assert diameters == sorted(diameters)


def test_std_and_xs_are_not_aliases_for_schedule_40_and_80():
    """They coincide in small bore and diverge in large — the error a screen would make."""
    from anvilate.standards import default_pipe_schedule_table

    table = default_pipe_schedule_table()

    def wall(nps: str, schedule: str) -> float:
        return table.get(nps, schedule).wall_thickness.quantity.to("mm").magnitude

    # STD tracks Schedule 40 through NPS 10, then holds while 40 keeps thickening.
    for nps in ("1/2", "2", "4", "10"):
        assert wall(nps, "STD") == wall(nps, "40"), nps
    assert wall("24", "STD") == pytest.approx(9.53)
    assert wall("24", "40") == pytest.approx(17.48)
    # XS tracks Schedule 80 through NPS 8.
    for nps in ("1/2", "2", "8"):
        assert wall(nps, "XS") == wall(nps, "80"), nps
    assert wall("24", "XS") == pytest.approx(12.70)
    assert wall("24", "80") == pytest.approx(30.96)


def test_pipe_table_anchors_the_sizes_the_piping_example_already_uses():
    from anvilate.standards import UnknownPipeError, default_pipe_schedule_table
    from anvilate.units import Quantity

    table = default_pipe_schedule_table()
    nps4 = table.get("4", "40")
    assert nps4.outside_diameter.quantity.to("mm").magnitude == pytest.approx(114.3)
    assert nps4.wall_thickness.quantity.to("mm").magnitude == pytest.approx(6.02)
    assert table.get("4", "10").wall_thickness.quantity.to("mm").magnitude == pytest.approx(3.05)

    # The wall a pressure check may rely on: nominal less mill tolerance and corrosion.
    available = nps4.available_wall(corrosion_allowance=Quantity.parse("1.5 mm"))
    assert available.to("mm").magnitude == pytest.approx(6.02 * 0.875 - 1.5, rel=1e-9)
    # A wall wholly consumed by its allowances is zero, never negative — a negative
    # thickness flows straight into a pressure rating as a plausible number.
    assert (
        table.get("4", "10")
        .available_wall(corrosion_allowance=Quantity.parse("6 mm"))
        .to("mm")
        .magnitude
        == 0.0
    )
    with pytest.raises(ValueError, match="must not be negative"):
        nps4.available_wall(corrosion_allowance=Quantity.parse("-1 mm"))

    # An untabled combination is refused, not interpolated: a wall between two rows is
    # not a pipe anybody can buy.
    with pytest.raises(UnknownPipeError, match="no record for pipe"):
        table.get("5", "40")
    with pytest.raises(UnknownPipeError):
        table.get("4", "120")
    assert table.has_pipe("4", "40") and not table.has_pipe("4", "120")


# --- standards effectivity ---------------------------------------------------


def _basis(**over):
    from anvilate.standards import DesignBasis

    kwargs = {"pins": {"AISC 360": "16", "ACI 318": "19"}}
    kwargs.update(over)
    return DesignBasis(**kwargs)


def _waiver(**over):
    from datetime import date

    from anvilate.standards import MixedEditionWaiver

    kwargs = {
        "standard": "AISC 360",
        "editions": ("16", "22"),
        "accepted_by": "the engineer of record",
        "rationale": "the existing frame was designed to -16; new members follow -22",
        "accepted_on": date(2026, 8, 17),
    }
    kwargs.update(over)
    return MixedEditionWaiver(**kwargs)


def test_one_bundle_spanning_two_editions_fails_until_someone_signs_for_it():
    """Mixing is allowed. Mixing silently is not.

    A structure designed to one code and retrofitted under another is ordinary practice,
    so the answer is not to forbid it — it is to refuse to let the bundle read as though
    every number came from one book when it did not.
    """
    from anvilate.scorecard import CheckStatus
    from anvilate.standards import design_basis_scorecard

    split = ["AISC 360-16 §D2", "AISC 360-22 §E3", "ACI 318-19 §22.8.3"]
    failed = design_basis_scorecard("bundle", basis=_basis(), references=split)
    assert failed.status is CheckStatus.FAIL
    assert "AISC 360 appears at editions 16, 22" in failed.detail

    waived = design_basis_scorecard("bundle", basis=_basis(waivers=(_waiver(),)), references=split)
    assert waived.status is CheckStatus.PASS
    assert "the engineer of record" in waived.detail

    # A waiver for the wrong standard does not cover it, and neither does one that
    # names only one of the two editions in play.
    for wrong in (_waiver(standard="ACI 318"), _waiver(editions=("16", "14"))):
        still_failed = design_basis_scorecard(
            "bundle", basis=_basis(waivers=(wrong,)), references=split
        )
        assert still_failed.status is CheckStatus.FAIL


@pytest.mark.parametrize(
    ("split", "standard"),
    [
        (["ANSI/AISC 360-16 §D2", "AISC 360-22 §E3"], "AISC 360"),
        (["ASCE/SEI 7-16 §2.3", "ASCE 7-22 §2.3"], "ASCE 7"),
    ],
)
def test_one_standard_under_its_publishers_two_names_is_still_one_standard(split, standard):
    """`ANSI/AISC 360-16` beside `AISC 360-22` read as two standards at one edition each,
    and the bundle passed as though it came from one book.

    The publishers use both names for one document. AISC's own comparison, which
    data/edition_differences.yaml was read off, is "of ANSI/AISC 360-22 to ANSI/AISC
    360-16", and its rows are AISC 360. ASCE writes "the 2022 edition of ASCE 7, which
    supersedes ASCE/SEI 7-16". Each citation is still shown as it was written.
    """
    from anvilate.scorecard import CheckStatus
    from anvilate.standards import DesignBasis, design_basis_scorecard

    failed = design_basis_scorecard("bundle", basis=DesignBasis(), references=split)
    assert failed.status is CheckStatus.FAIL, failed.detail
    assert f"{standard} appears at editions 16, 22" in failed.detail

    # A waiver and a pin written under either name answer the citation under the other.
    other_name = {"AISC 360": "ANSI/AISC 360", "ASCE 7": "ASCE/SEI 7"}[standard]
    waived = DesignBasis(waivers=(_waiver(standard=other_name),))
    assert design_basis_scorecard("bundle", basis=waived, references=split).status is (
        CheckStatus.PASS
    )
    read = design_basis_scorecard(
        "bundle", basis=DesignBasis(pins={other_name: "22"}), references=split[1:]
    )
    assert read.status is CheckStatus.PASS, read.detail


def test_only_the_two_names_the_publishers_give_are_folded():
    """A prefix with no publisher's word behind it stays its own designation."""
    from anvilate.standards import parse_citation
    from anvilate.standards.effectivity import standard_identity

    assert standard_identity("ANSI/AISC 360") == "AISC 360"
    assert standard_identity("ASCE/SEI 7") == "ASCE 7"
    for kept in ("ANSI/ASME B30.20", "AISC360", "AISC-360", "ASCE 41", "ANSI/AISC"):
        assert standard_identity(kept) == kept
    # The citation keeps the text it was written with.
    assert str(parse_citation("ANSI/AISC 360-16 §D2")) == "ANSI/AISC 360-16 §D2"


def test_a_waiver_with_nobody_s_name_on_it_is_a_suppressed_warning():
    """The two required fields are the two that make it an accepted risk rather than a
    silenced one."""
    import pytest

    with pytest.raises(ValueError, match="may not be blank"):
        _waiver(accepted_by="   ")
    with pytest.raises(ValueError, match="may not be blank"):
        _waiver(rationale="")
    with pytest.raises(ValueError, match="at least two editions"):
        _waiver(editions=("16", "16"))


def test_a_recorded_waiver_carries_its_reason_and_its_date_into_the_entry():
    """The entry named who accepted the mixing and not why, nor when.

    `MixedEditionWaiver` requires `accepted_by` **and** `rationale`, and says why in its own
    docstring: a waiver with nobody's name on it and no reason is a suppressed warning, not
    an accepted risk. The rendering carried the name alone — half of what the model says
    distinguishes the two — so a reviewer reading "AISC 360 16/22 by A. Engineer" could not
    tell a deliberately assessed retrofit from a mistake somebody signed, and could not tell
    whether the acceptance predates the edition it waives.
    """
    from anvilate.standards import design_basis_scorecard

    waiver = _waiver()
    basis = _basis(waivers=(waiver,))
    detail = design_basis_scorecard(
        "bundle", basis=basis, references=["AISC 360-16 §D2", "AISC 360-22 §E3"]
    ).detail
    assert waiver.accepted_by in detail, "the entry does not say who accepted the mixing"
    assert waiver.rationale in detail, "the entry does not say why the mixing was accepted"
    assert waiver.accepted_on.isoformat() in detail, "the entry does not say when"


def test_an_editionless_reference_is_not_evaluated_rather_than_passed():
    """A clause with no edition cannot be checked against a basis, and reporting only the
    ones that happen to carry editions would describe a bundle nobody assembled."""
    from anvilate.scorecard import CheckStatus
    from anvilate.standards import EditionAgreement, design_basis_scorecard, parse_citation

    mixed = ["AISC 360-16 §D2", "ASME BTH-1 §3-3"]
    entry = design_basis_scorecard("bundle", basis=_basis(), references=mixed)
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "1 of 2 references name no edition" in entry.detail
    assert "BTH-1" in entry.detail

    # Agreement against the basis, with the four states distinguished.
    basis = _basis()
    assert basis.agreement(parse_citation("AISC 360-16 §D2")) is EditionAgreement.MATCHES
    assert basis.agreement(parse_citation("AISC 360-22 §E3")) is EditionAgreement.DIFFERS
    assert basis.agreement(parse_citation("ASCE 7-22 §2.3")) is EditionAgreement.NOT_PINNED
    assert basis.agreement(parse_citation("AISC §E3")) is EditionAgreement.NOT_RECORDED


def test_a_pinned_edition_the_library_did_not_write_against_is_reported_not_failed():
    """A project may deliberately assess an existing structure under its original code.

    That is a real and correct thing to do, so it is reported rather than blocked — and
    reporting it is the point, because the alternative is a bundle that looks like it was
    checked against the project's own basis when it was not.
    """
    from anvilate.scorecard import CheckStatus
    from anvilate.standards import WRITTEN_AGAINST, design_basis_scorecard

    # The library's checks are written against AISC 360-16; this project pins -22.
    assert WRITTEN_AGAINST["AISC 360"] == "16"
    entry = design_basis_scorecard(
        "bundle",
        basis=_basis(pins={"AISC 360": "22"}),
        references=["AISC 360-16 §D2", "AISC 360-16 §H1.1"],
    )
    assert entry.status is CheckStatus.PASS
    assert "cited at an edition other than the pinned one" in entry.detail
    assert "AISC 360-16 against the pinned 22" in entry.detail


def test_a_pin_no_citation_matches_is_still_answered_by_the_library():
    """WRITTEN_AGAINST is the other half of the question, and it was wired to nothing.

    A steel project that designs to ASCE 7-16 pins it. This library's load combinations
    are written to ASCE 7-22. If the bundle in hand happens to carry no ASCE citation,
    the old card said PASS and mentioned neither edition — the pin was accepted and read
    by nothing, which is the silent green the whole library exists to refuse. The fact
    that answers it is a fact about the repository, not about this bundle's references.
    """
    from anvilate.scorecard import CheckStatus
    from anvilate.standards import WRITTEN_AGAINST, DesignBasis, design_basis_scorecard

    assert WRITTEN_AGAINST["ASCE 7"] == "22"
    steel_only = ["AISC 360-16 §F2.1", "AISC 360-16 §H1.1"]

    entry = design_basis_scorecard(
        "bundle",
        basis=DesignBasis(pins={"AISC 360": "16", "ASCE 7": "16"}),
        references=steel_only,
    )
    assert entry.status is CheckStatus.PASS
    assert "ASCE 7-16 is pinned while this library's checks are written against ASCE 7-22" in (
        entry.detail
    )

    # A pin that agrees with the library is answered too, and has nothing to report.
    agrees = design_basis_scorecard(
        "bundle",
        basis=DesignBasis(pins={"AISC 360": "16", "ASCE 7": "22"}),
        references=steel_only,
    )
    assert agrees.status is CheckStatus.PASS
    assert "ASCE 7" not in agrees.detail

    # And a pin the bundle DOES cite is reported once, off the citation, not twice.
    cited = design_basis_scorecard(
        "bundle",
        basis=DesignBasis(pins={"AISC 360": "22"}),
        references=steel_only,
    )
    assert cited.detail.count("AISC 360") == 1
    assert "written against" not in cited.detail


def test_a_pin_nothing_can_read_is_not_evaluated_and_names_the_near_misses():
    """A designation no citation carries and this library does not declare screens against
    nothing, and the commonest cause is a spelling that cannot match. Refusing it names
    what is available, the way every other retrieval refusal here does."""
    from anvilate.scorecard import CheckStatus
    from anvilate.standards import DesignBasis, design_basis_scorecard

    entry = design_basis_scorecard(
        "bundle",
        basis=DesignBasis(pins={"AISC-360": "16"}),
        references=["AISC 360-16 §F2.1"],
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "screened against nothing" in entry.detail
    assert "'AISC-360'" in entry.detail
    # The near misses: the designations this bundle cites plus the ones the library declares.
    assert "AISC 360" in entry.detail
    assert "Aluminum Design Manual" in entry.detail

    # A pin naming a standard the bundle cites is read, and does not reach this branch.
    read = design_basis_scorecard(
        "bundle",
        basis=DesignBasis(pins={"AISC 360": "16"}),
        references=["AISC 360-16 §F2.1"],
    )
    assert read.status is CheckStatus.PASS


def test_the_library_declares_the_editions_it_was_actually_written_against():
    """WRITTEN_AGAINST is a fact about this repository, and the source has to agree.

    It is not a claim about which edition is current or adopted anywhere — that is the
    user's to declare, because adoption is a legal question that varies by jurisdiction
    and being confidently wrong about it is the worst failure mode available here.
    """
    from anvilate.standards import WRITTEN_AGAINST, parse_citation

    references = _evidence_reference_strings()
    seen: dict[str, set[str]] = {}
    for text in references:
        citation = parse_citation(text)
        if citation is not None:
            seen.setdefault(citation.standard, set()).add(citation.edition)

    for standard, editions in seen.items():
        if standard not in WRITTEN_AGAINST:
            continue
        assert editions == {WRITTEN_AGAINST[standard]}, (
            f"the source cites {standard} at {sorted(editions)} but WRITTEN_AGAINST "
            f"declares {WRITTEN_AGAINST[standard]!r}; one of the two is wrong"
        )
    assert "AISC 360" in seen, "the sample stopped containing any AISC citation"


def _evidence_reference_strings() -> set[str]:
    """The reference strings the packs put into entries and derivations."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_contract import _evidence_references

    return _evidence_references()


# --- the allowable basis: a distinction that used to live only in prose --------------------


def test_every_bundled_strength_declares_its_allowable_basis():
    """The gate. An unclassified strength cannot satisfy any basis requirement, so a
    record added without one silently fails every check that demands a minimum — which
    reads as a data problem long after it is one."""
    from anvilate.standards.materials import default_materials_db

    database = default_materials_db()
    unclassified = []
    for material_id in sorted(database.known_materials()):
        record = database.get(material_id)
        for name in ("yield_strength", "ultimate_strength"):
            citation = getattr(record, name).citation
            if citation.basis is None:
                unclassified.append(f"{material_id}.{name}")
    assert not unclassified, (
        "bundled strength values with no declared allowable basis — the distinction "
        f"between a handbook mean and a specified minimum: {unclassified}"
    )


def test_the_basis_matches_what_each_record_cites():
    """Classified from each record's own source, not assigned in bulk.

    Two records citing the same book get different answers: Shigley's Table A-20 is
    titled "Deterministic ASTM *Minimum* Tensile and Yield Strengths" and Table A-21 is
    "*Mean* Mechanical Properties of Some Heat-Treated Steels".
    """
    from anvilate.standards.materials import default_materials_db
    from anvilate.standards.records import AllowableBasis

    database = default_materials_db()
    expected = {
        "ASTM-A36": AllowableBasis.SPECIFICATION_MINIMUM,  # "specified minimum", in the source
        "ASTM-A992": AllowableBasis.SPECIFICATION_MINIMUM,
        "AISI-1018-CD": AllowableBasis.SPECIFICATION_MINIMUM,  # Shigley Table A-20, minima
        "AISI-4140": AllowableBasis.TYPICAL,  # Shigley Table A-21, means
        "AA-6061-T6": AllowableBasis.TYPICAL,  # ASM handbook typicals
        "AA-6082-T6": AllowableBasis.SPECIFICATION_MINIMUM,  # EN 755-2 Rp0.2 minimum
    }
    for material_id, basis in expected.items():
        assert database.get(material_id).yield_strength.citation.basis is basis, material_id


def test_a_basis_requirement_is_met_by_anything_at_or_above_it():
    from anvilate.standards.records import AllowableBasis, PropertyCitation

    def _cite(basis):
        return PropertyCitation(
            source="s", condition="c", license="l", retrieved="2026-01-01", basis=basis
        )

    assert _cite(AllowableBasis.A_BASIS).meets_basis(AllowableBasis.B_BASIS)
    assert _cite(AllowableBasis.B_BASIS).meets_basis(AllowableBasis.SPECIFICATION_MINIMUM)
    assert not _cite(AllowableBasis.TYPICAL).meets_basis(AllowableBasis.SPECIFICATION_MINIMUM)
    assert _cite(AllowableBasis.TYPICAL).meets_basis(AllowableBasis.TYPICAL)
    # Unclassified is not typical: it satisfies nothing, including the weakest claim.
    assert not _cite(None).meets_basis(AllowableBasis.TYPICAL)


def test_require_basis_refuses_a_typical_value_where_a_minimum_is_demanded():
    from anvilate.refusal import RefusalError
    from anvilate.standards.materials import default_materials_db
    from anvilate.standards.records import AllowableBasis, InsufficientBasis, require_basis

    database = default_materials_db()
    minimum = AllowableBasis.SPECIFICATION_MINIMUM
    allowed = require_basis(
        database.get("ASTM-A36").yield_strength,
        minimum,
        material_id="ASTM-A36",
        name="yield strength",
    )
    assert allowed.to("MPa").magnitude == pytest.approx(250.0)
    with pytest.raises(
        InsufficientBasis, match="requires at least specification minimum"
    ) as refused:
        require_basis(
            database.get("AISI-4140").yield_strength,
            minimum,
            material_id="AISI-4140",
            name="yield strength",
        )
    assert isinstance(refused.value, RefusalError)
    assert isinstance(refused.value, ValueError), "the public exception hierarchy changed"
    remedy = refused.value.remedies[0]
    assert remedy.action == "supply or explicitly relax"
    assert remedy.subject == "the AISI-4140 yield strength basis required by this check"
    assert "specification minimum property record" in remedy.source
    assert "explicit caller decision" in remedy.source


def test_the_provenance_roll_up_states_the_basis_alongside_the_source():
    from anvilate.evidence import _distinct_sources
    from anvilate.standards.materials import default_materials_db

    record = default_materials_db().get("AISI-4140")
    sources = _distinct_sources({"yield_strength": record.yield_strength.citation})
    assert any("(typical)" in s for s in sources)
    minimum = default_materials_db().get("ASTM-A36")
    assert any(
        "(specification minimum)" in s
        for s in _distinct_sources({"yield_strength": minimum.yield_strength.citation})
    )


# --- The license gate over every bundled dataset ---------------------------------------
#
# Anvilate is MIT, and a bundled table travels with the package: whatever its data is
# under, a redistributor inherits. The allow-list is therefore licenses that permit
# redistribution inside an MIT package without adding a copyleft or a share-alike term.
# CC0-1.0 is what everything here is (values only, source standards not redistributed);
# the rest are listed because the open-data changes will bring them, and a gate written
# for exactly today's one entry is a gate nobody can add a dataset through.
_REDISTRIBUTABLE_LICENSES = frozenset(
    {"CC0-1.0", "CC-BY-4.0", "ODC-By-1.0", "MIT", "Apache-2.0", "Unlicense"}
)

_PACKAGE_ROOT = Path(__file__).resolve().parent.parent / "src" / "anvilate"

# Files that ship inside the package and are not datasets, each with the reason it is not
# one. Everything else that is not Python must carry a licensed dataset block. Listing the
# exemptions rather than the datasets is the direction that survives: a gate naming the two
# directories datasets happen to live in today cannot see the third.
_NOT_A_DATASET = {
    "packs/element_examples.json": (
        "one example parameter set per element, written by this project for its own "
        "models and returned by describe_part; invented values, not third-party data"
    ),
    "skills/anvilate/SKILL.md": (
        "the agent skill — instructions this project wrote about its own library, "
        "under the project's own licence, not third-party data"
    ),
    "py.typed": (
        "the PEP 561 marker — an empty file whose presence tells a consumer's type checker "
        "that this package's inline annotations are meant to be read, carrying no content "
        "and no third-party data at all"
    ),
}


def _shipped_non_python_files() -> list[str]:
    """Every non-Python file the wheel carries, package-relative.

    `[tool.hatch.build.targets.wheel] packages = ["src/anvilate"]` ships the directory, so
    this is what gets distributed. `__pycache__` is a build artifact of the checkout and is
    not in the wheel.
    """
    return sorted(
        str(path.relative_to(_PACKAGE_ROOT))
        for path in _PACKAGE_ROOT.rglob("*")
        if path.is_file() and path.suffix != ".py" and "__pycache__" not in path.parts
    )


def _bundled_datasets() -> list[tuple[str, dict]]:
    """Every YAML dataset anywhere in the package, not only under two known directories."""
    import yaml

    return [
        (name, yaml.safe_load((_PACKAGE_ROOT / name).read_text()))
        for name in _shipped_non_python_files()
        if name.endswith(".yaml")
    ]


def _citation_sources(node: object) -> list[object]:
    """Every ``citation.source`` anywhere in a loaded document."""
    if isinstance(node, dict):
        found = []
        citation = node.get("citation")
        if isinstance(citation, dict):
            found.append(citation.get("source"))
        for value in node.values():
            found += _citation_sources(value)
        return found
    if isinstance(node, list):
        return [source for item in node for source in _citation_sources(item)]
    return []


def test_the_dataset_table_is_the_datasets_own_metadata():
    """`docs/citations.md` lists every bundled dataset; every cell is read back here.

    The page already stated a count and a licence, both gated. A count is the weakest true
    thing a page can say about seventeen files: it survives a version bump, a changed
    licence, and a dataset swapped for another one. So the page carries the table, and the
    table is compared row for row against the `dataset` blocks it describes — in both
    directions, because a row for a file that no longer ships is exactly as wrong as a
    shipped file with no row.
    """
    page = (Path(__file__).resolve().parent.parent / "docs" / "citations.md").read_text()
    rows = {}
    for line in page.splitlines():
        if not line.startswith("| `") or "/data/" not in line:
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        rows[cells[0].strip("`")] = cells[1:]
    assert rows, "the dataset table in docs/citations.md has moved or lost its rows"

    expected = {}
    for name, document in _bundled_datasets():
        dataset = document["dataset"]
        source = dataset.get("source") or (
            "per-record citations — every property cites its own publication"
        )
        expected[name] = [
            str(source),
            str(dataset["version"]),
            str(dataset["license"]).split()[0],
            str(dataset["retrieved"]),
        ]

    assert set(rows) == set(expected), (
        "the table and the shipped datasets disagree about which files exist: "
        f"only on the page {sorted(set(rows) - set(expected))}, "
        f"only in the package {sorted(set(expected) - set(rows))}"
    )
    for name, cells in expected.items():
        assert rows[name] == cells, (
            f"the row for {name} says {rows[name]} and its dataset block says {cells}"
        )


def test_every_bundled_dataset_records_a_redistributable_license():
    """A bundled table travels with the package, so its license is a shipping condition.

    Every dataset states an SPDX identifier this project can redistribute under, the date
    it was retrieved, and where it came from — at the dataset level, or on every record
    for a table (the materials database) whose values each cite a different source.
    """
    datasets = _bundled_datasets()
    assert len(datasets) >= 17, f"the sweep found only {len(datasets)} datasets"

    for name, document in datasets:
        dataset = document.get("dataset")
        assert isinstance(dataset, dict), f"{name} ships no dataset block"
        for field in ("name", "version", "license", "retrieved"):
            assert dataset.get(field), f"{name} declares no dataset {field}"

        spdx = str(dataset["license"]).split()[0]
        assert spdx in _REDISTRIBUTABLE_LICENSES, (
            f"{name} is under {spdx!r}, which is not on the redistributable list "
            f"{sorted(_REDISTRIBUTABLE_LICENSES)}"
        )
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(dataset["retrieved"])), (
            f"{name} records {dataset['retrieved']!r} as its retrieval date, not an ISO date"
        )

        if not dataset.get("source"):
            # No dataset-level source: then every record has to carry its own, which is
            # what the materials table does — each property cites a different publication.
            sources = _citation_sources(document)
            assert sources, f"{name} names no source at either the dataset or the record level"
            assert all(sources), f"{name} has a record citation with an empty source"

    # docs/citations.md counts them and states what they are all under; both are claims
    # about this sweep's result, so they are checked against it rather than reviewed.
    page = " ".join(
        (Path(__file__).resolve().parent.parent / "docs" / "citations.md").read_text().split()
    )
    claim = re.search(r"Each of the ([\w-]+) bundled datasets", page)
    assert claim is not None, "the bundled-dataset paragraph in docs/citations.md has moved"
    counted = {
        "one": 1,
        "seventeen": 17,
        "eighteen": 18,
        "nineteen": 19,
        "twenty": 20,
        "twenty-one": 21,
        "twenty-six": 26,
        "twenty-seven": 27,
        "twenty-eight": 28,
        "twenty-nine": 29,
        "thirty": 30,
        "thirty-one": 31,
        "thirty-two": 32,
        "thirty-three": 33,
        "thirty-four": 34,
        "thirty-five": 35,
        "thirty-six": 36,
        "thirty-seven": 37,
    }
    assert counted[claim.group(1)] == len(datasets)
    # One sentence per licence, "<Count> is/are <SPDX>", each stating how many carry it.
    licences = Counter(str(d["dataset"]["license"]).split()[0] for _n, d in datasets)
    sentence = r"\b([A-Z][a-z]+(?:-[a-z]+)?) (?:is|are) ([A-Z][\w.-]+-[\w.]+)\b"
    stated = {
        spdx: counted[word.lower()]
        for word, spdx in re.findall(sentence, page)
        if word.lower() in counted
    }
    assert stated == dict(licences), (stated, dict(licences))


def test_the_license_gate_sees_what_it_claims_to(tmp_path, monkeypatch):
    """The gate's own adversary: each way a dataset can fail it, tried.

    A gate over data nobody has broken yet is a gate nobody has run. These are the four
    mutations that matter — an absent license, a copyleft one, a missing retrieval date
    and one that is not a date — plus a source declared nowhere.
    """
    import yaml

    good = {
        "dataset": {
            "name": "anvilate-test-seed",
            "version": "0.1.0",
            "source": "a published table",
            "license": "CC0-1.0 (values only)",
            "retrieved": "2026-08-27",
        },
        "rows": {"1": 2.0},
    }

    # The page states the count and the licence breakdown, so the candidate stands in for one
    # shipped CC0-1.0 dataset and the rest are the real ones.
    shipped = _bundled_datasets()
    stand_in = next(
        index
        for index, (_name, document) in enumerate(shipped)
        if str(document["dataset"]["license"]).startswith("CC0-1.0")
    )

    def _run(document: dict) -> None:
        path = tmp_path / "candidate.yaml"
        path.write_text(yaml.safe_dump(document))
        candidate = ("candidate.yaml", yaml.safe_load(path.read_text()))
        monkeypatch.setattr(
            f"{__name__}._bundled_datasets",
            lambda: [*shipped[:stand_in], candidate, *shipped[stand_in + 1 :]],
        )
        test_every_bundled_dataset_records_a_redistributable_license()

    _run(good)  # the shape the gate is written for

    for mutation in (
        {"license": None},
        {"license": "GPL-3.0-or-later (a copyleft table)"},
        {"license": "CC-BY-SA-4.0 (share-alike)"},
        {"retrieved": None},
        {"retrieved": "August 2026"},
        {"name": None},
        {"version": None},
    ):
        broken = {"dataset": {**good["dataset"], **mutation}, "rows": good["rows"]}
        with pytest.raises(AssertionError):
            _run(broken)

    # A dataset with no source at all, and one whose records carry theirs.
    sourceless = {"dataset": {k: v for k, v in good["dataset"].items() if k != "source"}}
    with pytest.raises(AssertionError):
        _run({**sourceless, "rows": good["rows"]})
    _run({**sourceless, "rows": {"1": {"citation": {"source": "a published table"}}}})
    with pytest.raises(AssertionError):
        _run({**sourceless, "rows": {"1": {"citation": {"source": ""}}}})


def test_nothing_ships_inside_the_package_that_is_not_code_a_dataset_or_a_named_exemption():
    """`standards-data`: a release "contains no non-redistributable dataset content — only
    the fetch recipes and checksums".

    The licence gate above used to sweep `standards/data` and `tolerance/data` — the two
    directories every dataset happens to live in today. A `.csv` beside a module, a `.json`
    payload, or the allowables pack `expand-open-design-data` will add under `analysis/data`
    would ship with no licence record and nothing would notice, because the gate was looking
    at where the files are rather than at what the wheel contains.

    So the sweep is inverted: everything that is not Python must be a dataset with a
    redistributable licence, or an exemption with a written reason.
    """
    shipped = _shipped_non_python_files()
    assert shipped, "the sweep found no shipped files at all, so it is checking nothing"
    licensed = {name for name, _document in _bundled_datasets()}
    unaccounted = [name for name in shipped if name not in licensed and name not in _NOT_A_DATASET]
    assert not unaccounted, (
        f"these ship inside the package with no licence record: {unaccounted}. Either give "
        f"each a dataset block with a redistributable SPDX identifier, or add it to "
        f"_NOT_A_DATASET with the reason it is not third-party data"
    )
    for name, reason in _NOT_A_DATASET.items():
        assert name in shipped, f"{name} is exempt and no longer ships; strike it off"
        assert len(reason.split()) >= 6, f"{name} is exempt for no stated reason"


def test_the_shipped_file_sweep_would_see_a_new_data_file(tmp_path, monkeypatch):
    """The adversary. A sweep that returns a fixed list passes the test above forever."""
    import anvilate

    package = Path(anvilate.__file__).resolve().parent
    intruder = package / "analysis" / "smuggled_allowables.csv"
    intruder.write_text("a,b\n1,2\n", encoding="utf-8")
    try:
        assert "analysis/smuggled_allowables.csv" in _shipped_non_python_files()
    finally:
        intruder.unlink()
    assert "analysis/smuggled_allowables.csv" not in _shipped_non_python_files()


# --- the data has to survive packaging, not just exist in the tree --------------------------


def test_every_bundled_dataset_lives_where_the_wheel_will_carry_it():
    """The licence gate reads the source tree. Nothing read what gets *shipped*.

    Every test in this suite runs against `src/`, so a dataset that stopped being packaged
    would keep passing here and fail for the first person who `pip install`ed it — the
    materials database would raise on a lookup that works for every contributor. The
    mechanism that ships it is one line of `pyproject.toml`, and this asserts that line
    still means what it means.

    **A structural check, not a build.** Building a wheel fetches the backend, and this
    suite runs with the socket layer closed. The fresh-install verification is a manual
    procedure, written down in `docs/contributing-analysis.md`; what runs here is the part
    that can.
    """
    import tomllib

    repo = _PACKAGE_ROOT.parents[1]
    config = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))
    wheel = config["tool"]["hatch"]["build"]["targets"]["wheel"]

    packages = wheel.get("packages")
    assert packages == ["src/anvilate"], (
        f"the wheel ships {packages}; this gate understands one whole-package entry and "
        "would not notice data dropped from any other arrangement"
    )
    shipped_root = repo / packages[0]

    # Hatchling ships that directory whole. Anything narrowing it can drop a data file
    # silently, so a narrowing key is a failure here rather than something to interpret.
    for key in ("exclude", "only-include", "artifacts", "force-include", "sources"):
        assert key not in wheel, (
            f"the wheel target declares {key!r}; this gate cannot tell whether the bundled "
            "datasets survive it, and a dataset dropped from a wheel fails for a user and "
            "for nobody else"
        )

    shipped = _shipped_non_python_files()
    assert shipped, "the sweep found no shipped files"
    for name in shipped:
        assert (shipped_root / name).is_file(), f"{name} is not under {packages[0]}"

    # The two gates reinforce each other: every licensed dataset is a file the wheel takes.
    licensed = {name for name, _document in _bundled_datasets()}
    assert licensed <= set(shipped)
    assert len(licensed) >= 17, licensed


# --- A clause number is not an edition --------------------------------------------------


@pytest.mark.parametrize(
    ("text", "standard", "edition"),
    [
        # The designation ends in a digit, so the two-digit suffix is the edition.
        ("AISC 360-16 §J3.6", "AISC 360", "16"),
        ("ACI 318-19 §22.8.3", "ACI 318", "19"),
        ("AISI S100-16 Appendix 1", "AISI S100", "16"),
        ("ASCE 7-22 §2.3", "ASCE 7", "22"),
        # A hyphen-joined four-digit year. These used to parse as *no edition at all*,
        # because the four-digit branch demanded a space or a colon in front of the year —
        # so a code naming its edition in the ordinary way was recorded as naming none, and
        # any bundle citing it degraded to NOT_EVALUATED.
        ("ASME B31.3-2022 §304.1.2", "ASME B31.3", "2022"),
        ("ASME B36.10M-2018", "ASME B36.10M", "2018"),
        ("AWS D1.1-2020 §2.4", "AWS D1.1", "2020"),
        # The space and colon spellings still work.
        ("Aluminum Design Manual 2020 Part I §B.4", "Aluminum Design Manual", "2020"),
        ("ISO 286-2:2010", "ISO 286-2", "2010"),
        ("EN 1993-1-1:2005 §6.2", "EN 1993-1-1", "2005"),
    ],
)
def test_a_citation_that_names_an_edition_parses_to_that_edition(text, standard, edition):
    from anvilate.standards import parse_citation

    citation = parse_citation(text)
    assert citation is not None, f"{text!r} names an edition and parsed to none"
    assert (citation.standard, citation.edition) == (standard, edition)


@pytest.mark.parametrize(
    "text",
    [
        # ASME Section VIII numbers its clauses UG-37, UG-99, UW-12. The designation in
        # front of the hyphen ends in a *letter*, which is what separates a clause prefix
        # from a standard number. This library cites two of these itself.
        "ASME VIII Div 1 UG-37 (reinforcement of openings)",
        "ASME VIII Div 1 UG-99(b)",
        "ASME VIII Div 1 UW-12",
        "ASME VIII Div 1 UCS-56",
        # A part number, not an edition — the Eurocode case, which was already guarded.
        "EN 1993-1-9 §8",
        # And the third spelling of the same trap: `29 CFR 1926` is OSHA's construction
        # part, not the 1926 edition of the Code of Federal Regulations. This library
        # cites it beside a B30.20 proof test, so a bundle carrying 29 CFR 1926 and
        # 29 CFR 1910 would have read as one regulation at two editions.
        "ASME B30.20 (proof test) with OSHA 29 CFR 1926.251(a)(4)",
        "OSHA 29 CFR 1910.184",
        # One digit is not an edition suffix.
        "ASME BTH-1 §3-3",
        # No number at all.
        "AISC Design Guide 1",
    ],
)
def test_a_clause_number_is_not_read_as_an_edition(text):
    from anvilate.standards import parse_citation

    citation = parse_citation(text)
    assert citation is None, (
        f"{text!r} names no edition, and reading one out of it is worse than reading none: "
        f"got {citation}"
    )


def test_two_clauses_of_one_code_are_not_a_mixed_edition():
    """The end-to-end consequence, which is what makes this a defect and not a nit.

    `design_basis_scorecard` FAILs a bundle whose citations put one standard at two
    editions — a real and serious finding, since such a bundle reads as though every number
    came from one book. With `UG-37` and `UG-99(b)` parsing as editions 37 and 99, a
    perfectly ordinary pressure-vessel bundle — a UG-37 reinforcement check and the UG-99
    hydrostatic test, both of which this library emits — failed with

        ASME VIII Div 1 UG appears at editions 37, 99 with no recorded waiver

    A gate that cries wolf on the ordinary case is a gate that gets turned off.
    """
    from anvilate.scorecard import CheckStatus
    from anvilate.standards import DesignBasis, design_basis_scorecard

    entry = design_basis_scorecard(
        "design basis",
        basis=DesignBasis(),
        references=[
            "ASME VIII Div 1 UG-37 (reinforcement of openings)",
            "ASME VIII Div 1 UG-99(b)",
        ],
    )
    assert entry.status is not CheckStatus.FAIL, entry.detail
    # NOT_EVALUATED, not PASS: the two references genuinely name no edition, and the whole
    # rule is that an unversioned clause cannot be checked against a basis.
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "name no edition" in entry.detail
    # And a real split is still caught, so the fix did not disarm the check.
    split = design_basis_scorecard(
        "design basis",
        basis=DesignBasis(),
        references=["AISC 360-16 §J3.6", "AISC 360-22 §J3.6"],
    )
    assert split.status is CheckStatus.FAIL
    assert "16, 22" in split.detail


def test_no_standard_this_library_cites_appears_at_two_editions():
    """The library-scale form of the same property, over its own emitted citations.

    Every `reference=` string and clause constant in the package, grouped by the standard
    it parses to. A standard at two editions here is either a real mixed-edition citation
    in the library — which is a finding — or a parser reading a clause number as an
    edition, which is the defect above. Either way somebody has to look.
    """
    import re
    from collections import defaultdict
    from pathlib import Path

    from anvilate.standards import parse_citation

    pattern = re.compile(
        r'reference\s*=\s*"([^"]{4,90})"'
        r'|citation\s*=\s*"([^"]{4,90})"'
        r'|^_[A-Z_]*CLAUSE[A-Z_]*\s*=\s*"([^"]{4,90})"',
        re.M,
    )
    references = set()
    for path in (Path(__file__).resolve().parent.parent / "src" / "anvilate").rglob("*.py"):
        for groups in pattern.findall(path.read_text(encoding="utf-8")):
            references.add(next(g for g in groups if g))
    assert len(references) > 20, (
        f"only {len(references)} citation strings found; the scan stopped matching the "
        "way this library writes them, and a gate over nothing reports green"
    )

    editions = defaultdict(set)
    for text in references:
        citation = parse_citation(text)
        if citation is not None:
            editions[citation.standard].add(citation.edition)
    split = {name: sorted(eds) for name, eds in editions.items() if len(eds) > 1}
    assert not split, (
        f"standards this library cites at more than one edition: {split}. Either the "
        "citations really are mixed, or a clause number is being read as an edition"
    )


def test_a_parsed_citation_renders_back_as_the_text_it_came_from():
    """The renderer guessed the separator from the edition's *length*, and it cannot be.

    All three conventions are in daily use — `AISC 360-16`, `Aluminum Design Manual 2020`,
    `ISO 286-2:2010` — and which one a standard uses is a fact about that standard, not
    about the shape of its edition. Two digits meant a hyphen and everything else a space,
    which was right only while a four-digit edition could reach the renderer in one
    spelling. Once `ASME B31.3-2022` parsed at all, it rendered as `ASME B31.3 2022`.

    The round trip is the assertion, over the library's own citation strings, because a
    hand-written expectation here is a second place for the convention to be wrong.
    """
    import re
    from pathlib import Path

    from anvilate.standards import parse_citation

    pattern = re.compile(
        r'reference\s*=\s*"([^"]{4,90})"'
        r'|citation\s*=\s*"([^"]{4,90})"'
        r'|^_[A-Z_]*CLAUSE[A-Z_]*\s*=\s*"([^"]{4,90})"',
        re.M,
    )
    references = set()
    for path in (Path(__file__).resolve().parent.parent / "src" / "anvilate").rglob("*.py"):
        for groups in pattern.findall(path.read_text(encoding="utf-8")):
            references.add(next(g for g in groups if g))

    round_tripped = [
        text for text in sorted(references) if (c := parse_citation(text)) and str(c) == text
    ]
    drifted = [
        f"{text!r} renders as {str(parse_citation(text))!r}"
        for text in sorted(references)
        if (c := parse_citation(text)) and str(c) != text
    ]
    assert not drifted, "citations that do not render back as themselves:\n  " + "\n  ".join(
        drifted
    )
    assert len(round_tripped) > 10, (
        f"only {len(round_tripped)} citations round-tripped; if the parser stopped parsing "
        "them this assertion would pass on an empty set"
    )


@pytest.mark.parametrize(
    "text",
    [
        "AISC 360-16 §J4.1",
        "ASME B31.3-2022 §304.1.2",
        "AWS D1.1-2020",
        "ASME B36.10M-2018",
        "Aluminum Design Manual 2020 Part I",
        "ISO 286-2:2010",
        "EN 1993-1-1:2005 §6.2",
    ],
)
def test_each_separator_convention_survives_the_round_trip(text):
    """One case per convention, so a fix for one cannot quietly break another."""
    from anvilate.standards import parse_citation

    citation = parse_citation(text)
    assert citation is not None, f"{text!r} names an edition"
    assert str(citation) == text


def test_the_bundled_tables_are_read_once_and_shared():
    """Every bundled table was re-read and re-parsed on every call.

    A screen asks for the materials database each time it runs, so screening a structure of
    2,000 members parsed `materials.yaml` 2,000 times: 93% of that run's time was YAML, and
    the whole screen was 13x slower than the arithmetic in it. `anvilate.screening` already
    caches the *resolver* it builds from these tables, with a comment saying rebuilding the
    databases per document is work nobody asked for — the same insight, one layer above the
    tables that needed it.

    The tables are immutable through their public API, which is what makes sharing them safe,
    and the test below holds the one operation that could betray that.
    """
    from anvilate.standards import (
        default_bearing_table,
        default_components_db,
        default_hex_bolt_table,
        default_materials_db,
    )

    for factory in (
        default_materials_db,
        default_components_db,
        default_bearing_table,
        default_hex_bolt_table,
    ):
        assert factory() is factory(), f"{factory.__name__} rebuilds its table per call"


# Every bundled loader, discovered rather than listed: a new table added without `@cache`
# is exactly the regression the list above could not see. The one exclusion is named with
# its cause.
_NOT_A_CACHED_TABLE = {
    "default_standards_resolver": (
        "assembles the cached tables into a resolver per call, and screening caches the "
        "resolver it builds, so the tables underneath are what is shared"
    ),
}


def _bundled_loaders():  # type: ignore[no-untyped-def]
    import inspect

    import anvilate.standards as standards

    return {
        name: getattr(standards, name)
        for name in dir(standards)
        if name.startswith("default_")
        and callable(getattr(standards, name))
        and not inspect.signature(getattr(standards, name)).parameters
    }


def test_every_bundled_loader_is_cached_and_a_repeat_screen_hits_the_cache():
    """Present is not hit: a cache nothing reads through saves nothing.

    The identity check above holds four hand-picked factories. This holds every loader the
    package exports, and then runs a real screen twice: the second run has to be served from
    the cache — hits up, misses flat — or the cache is decoration.
    """
    from anvilate.packs.structural import BoltedConnection, screen_bolted_connection
    from anvilate.units import Quantity

    loaders = _bundled_loaders()
    assert len(loaders) >= 13, f"found only {sorted(loaders)}"
    stray = sorted(set(_NOT_A_CACHED_TABLE) - set(loaders))
    assert not stray, f"exclusions for loaders that no longer exist: {stray}"
    uncached = sorted(
        name
        for name, loader in loaders.items()
        if name not in _NOT_A_CACHED_TABLE and not hasattr(loader, "cache_info")
    )
    assert not uncached, f"bundled loaders that rebuild their table per call: {uncached}"

    connection = BoltedConnection(
        name="joint",
        bolt_diameter=Quantity.parse("12 mm"),
        plate_thickness=Quantity.parse("10 mm"),
        load=Quantity.parse("8 kN"),
        bolt_material="AISI-1045-CD",
        plate_material="ASTM-A36",
    )
    materials = loaders["default_materials_db"]
    screen_bolted_connection(connection, required_safety_factor=2.0)
    before = materials.cache_info()
    screen_bolted_connection(connection, required_safety_factor=2.0)
    after = materials.cache_info()
    assert after.misses == before.misses, "a repeat screen re-read the materials table"
    assert after.hits > before.hits, "a repeat screen never asked the cache at all"


def _shared_table_accessors() -> list[tuple[str, str, object, object]]:
    """Every public zero-arg accessor of a cached bundled table, with what it returned.

    One list for both tests below: one asserts the accessors hand out nothing shared, the
    other asserts this population is not empty. Built once because calling 40-odd loaders is
    the expensive part.

    Pydantic's own BaseModel methods are skipped -- `.dict()`, `.schema()`, `.copy()` and
    friends are deprecated and raise warnings, and they are not this library's accessors.
    """
    import inspect

    from pydantic import BaseModel

    inherited = set(dir(BaseModel))
    out = []
    for name, loader in sorted(_bundled_loaders().items()):
        if not hasattr(loader, "cache_info"):
            continue
        try:
            table = loader()
        except Exception:  # pragma: no cover - a loader that needs data it does not have
            continue
        for attr in sorted(dir(table)):
            if attr.startswith("_") or attr in inherited:
                continue
            accessor = getattr(table, attr, None)
            if not callable(accessor):
                continue
            try:
                if inspect.signature(accessor).parameters:
                    continue
            except (TypeError, ValueError):  # pragma: no cover - a C-level callable
                continue
            try:
                value = accessor()
            except Exception:  # pragma: no cover - an accessor that needs more than nothing
                continue
            if isinstance(value, (list, dict, set)) and value:
                out.append((name, attr, loader, value))
    return out


def test_no_cached_table_hands_out_the_container_it_keeps():
    """A cached table is one object for the whole process, so a handed-out list is shared.

    `default_pipe_schedule_table()` holds its 108 rows in a plain mutable dict and is wrapped
    in `lru_cache`: every caller gets the SAME table. If an accessor returned that dict, or
    the list it keeps, one caller's `.append(...)` would be every later screening's starting
    state -- a corrupted standards table, process-wide, with nothing to show where it came
    from. Twenty-four of these tables hold a mutable container internally.

    Two ways to fail, both checked: the accessor returns the internal container itself (an
    identity check), or it returns something whose mutation survives into the next call.

    The caches are cleared afterwards whatever happens. The probe mutates what it is handed,
    so a gate that found a leak and left it there would hand the poisoned table to every
    test that ran after it.
    """
    probes = _shared_table_accessors()
    loaders = {loader for _, _, loader, _ in probes}
    try:
        shared = []
        for name, attr, loader, value in probes:
            internal = {id(v) for v in vars(loader()).values() if isinstance(v, (list, dict, set))}
            if id(value) in internal:
                shared.append(f"{name}.{attr}() returns the container the table keeps")
                continue
            before = len(value)
            if isinstance(value, list):
                value.append(value[0])
            elif isinstance(value, dict):
                value["anvilate probe"] = next(iter(value.values()))
            else:
                value.add("anvilate probe")
            after = len(getattr(loader(), attr)())
            if after != before:
                shared.append(f"{name}.{attr}() kept a caller's edit ({before} -> {after} rows)")
        assert not shared, "cached tables that share mutable state with their callers:\n" + (
            "\n".join(f"  {line}" for line in shared)
        )
    finally:
        for loader in loaders:
            loader.cache_clear()


def test_the_shared_table_sweep_reaches_the_tables_it_claims_to():
    """The population, asserted apart from the claim about it.

    The sweep above passes identically when every accessor is safe and when it found nothing
    to probe -- and it found nothing the first time I ran it, because it looked for pydantic
    `model_fields` and these tables are not pydantic models at all. The floor is the separate
    assertion that catches that.
    """
    probes = _shared_table_accessors()
    try:
        # Measured 2026-12-10: 27 accessors over 24 tables, all 24 holding a mutable
        # container. The floors sit a little under, so removing a bundled table is not a
        # failure, while a sweep that goes blind -- which drops to nearly nothing, as the
        # pydantic-only first draft did -- is.
        assert len(probes) >= 24, f"the sweep reached only {len(probes)} accessor(s)"
        tables = {name for name, _, _, _ in probes}
        assert len(tables) >= 20, f"only {len(tables)} cached table(s) reached: {sorted(tables)}"
        holders = {
            name
            for name, _, loader, _ in probes
            if any(isinstance(v, (list, dict, set)) for v in vars(loader()).values())
        }
        assert len(holders) >= 20, (
            f"only {len(holders)} table(s) hold a mutable container internally, so the "
            f"identity half of the gate above has almost nothing to check: {sorted(holders)}"
        )
    finally:
        for _, _, loader, _ in probes:
            loader.cache_clear()


def _typo_probe(name: str, table):  # type: ignore[no-untyped-def]
    """A real key with one character added, and the call that looks it up."""
    if name == "default_pipe_schedule_table":
        size, schedule = table.nominal_sizes()[0], table.schedules()[0]
        return size, lambda: table.get(f"{size}x", schedule)
    for listing in ("designations", "sizes", "known_materials", "known_components"):
        if hasattr(table, listing):
            key = sorted(getattr(table, listing)())[0]
            return key, lambda key=key: table.get(f"{key}x")
    raise AssertionError(f"{name} lists no keys a probe could misspell")


def test_every_bundled_table_answers_a_typo_with_the_entry_it_nearly_named():
    """An unknown name is answered from the real registry, not with a bare refusal."""
    tables = {
        name: loader()
        for name, loader in _bundled_loaders().items()
        if name not in _NOT_A_CACHED_TABLE
    }
    assert len(tables) >= 12, f"found only {sorted(tables)}"
    for name, table in tables.items():
        real, lookup = _typo_probe(name, table)
        with pytest.raises(LookupError) as refused:
            lookup()
        message = str(refused.value)
        assert "did you mean" in message and real in message, f"{name}: {message}"


def test_extending_a_shared_database_leaves_the_shared_one_alone():
    """The risk the cache introduces, held directly: `extended` must build a new database
    rather than reach into the one every other caller now holds."""
    from anvilate.standards import default_materials_db

    extended = default_materials_db().extended(_EXTENSION_YAML)
    assert extended.has_material("ACME-BRACKET-STOCK")
    assert extended is not default_materials_db()
    assert not default_materials_db().has_material("ACME-BRACKET-STOCK")


def _unbounded_repeats(pattern: str) -> list[str]:
    """Every repetition in ``pattern`` with no upper bound, from the parsed pattern itself.

    `re._parser` is what `re.compile` runs, so this reads the same tree the engine will.
    Walking it rather than the pattern *text* is the whole point: a substring check finds a
    bounded repetition somewhere and concludes the pattern is bounded everywhere.
    """
    import re._parser as parser
    from re._constants import MAXREPEAT

    found: list[str] = []

    def walk(sequence) -> None:
        for op, av in sequence:
            name = str(op)
            if name in ("MAX_REPEAT", "MIN_REPEAT"):
                low, high, sub = av
                if high == MAXREPEAT:
                    found.append(f"{name} {{{low},}}")
                walk(sub)
            elif name == "SUBPATTERN":
                walk(av[3])
            elif name == "BRANCH":
                for branch in av[1]:
                    walk(branch)
            elif name in ("ASSERT", "ASSERT_NOT"):
                walk(av[1])
            elif name == "ATOMIC_GROUP":
                walk(av)

    walk(parser.parse(pattern))
    return found


def test_nothing_in_the_citation_pattern_repeats_without_a_bound():
    """The designation was an unbounded lazy repetition, so the scan was quadratic.

    `design_basis_scorecard` is handed `entry.reference` for every entry of a scorecard, and
    a scorecard comes back from the subject store and out of an attestation envelope. The
    time quadrupled every time the length doubled: a reference of a few thousand characters
    took a tenth of a second, and a long paste did not finish at all.

    **This replaces a wall-clock ratio, and the ratio is why.** It timed 4k against 16k and
    required under 8x, which is a fact about the machine as much as about the pattern: the
    16k run does four times the work, so it is four times as exposed to being descheduled,
    and `min` over several runs does not help when every run is contended. It failed three
    times in a row on a loaded machine and passed on a quiet one, at commits either side of
    the fix. What is asserted instead is the property, and it is deterministic.

    The structural half that was here checked a *substring* of the pattern text — that
    `{0,62}?` appears in it somewhere. That is satisfied by a pattern with a bounded
    repetition in one place and an unbounded one in another, which is exactly the defect,
    and `test_the_pattern_gate_sees_an_unbounded_repeat_it_is_not_looking_at` builds one.

    `_EUROCODE` is deliberately not held to this. Its `(?:-\\d+)*` is unbounded and cannot
    backtrack, because every iteration has to begin with a literal `-`: "EN 1993" followed by
    four thousand "-1"s and then a character that cannot continue takes 0.3 ms. A rule that
    refused it would be a rule about the shape of a quantifier rather than about the work.
    """
    from anvilate.standards.effectivity import _CITATION

    assert _unbounded_repeats(_CITATION.pattern) == [], (
        "the citation pattern repeats without an upper bound, which is what made the scan "
        "quadratic in a subject this library does not control"
    )


def test_the_designations_bound_is_the_one_the_engine_will_use():
    """The bound the engine will use is the constant, and not a literal beside it.

    What this catches is the join coming apart: the pattern is an f-string, and a hand-edit
    that writes `{0,900}?` into it leaves `_LONGEST_DESIGNATION` documented, ratcheted and
    read by nothing. Checked against the *parsed* pattern, since the pattern text is the
    string the constant was interpolated into.

    What it cannot catch is the constant itself being widened — it is keyed on the constant,
    so it agrees with whatever the constant says. That is
    `test_the_designation_ratchet_fires_on_a_designation_that_is_getting_long`'s job, and it
    reads the citations the library actually builds.
    """
    import re._parser as parser

    from anvilate.standards.effectivity import _CITATION, _LONGEST_DESIGNATION

    designation = None
    for op, av in parser.parse(_CITATION.pattern):
        if str(op) == "SUBPATTERN":
            for inner_op, inner_av in av[3]:
                if str(inner_op) == "MIN_REPEAT":
                    designation = inner_av[:2]
                    break
            break
    assert designation == (0, _LONGEST_DESIGNATION), designation


def test_the_pattern_gate_sees_an_unbounded_repeat_it_is_not_looking_at():
    """The adversary for the two above: the gate this replaced could not fail.

    Leave the designation's `{0,62}?` exactly where it is — so the old substring check still
    finds what it looks for — and make a *different* part of the pattern unbounded. The old
    assertion passes on it; the walk does not.
    """
    import re

    from anvilate.standards.effectivity import _CITATION, _LONGEST_DESIGNATION

    mutated = _CITATION.pattern.replace(r"[\s:](?P<long>", r"[\s:]*(?P<long>")
    assert mutated != _CITATION.pattern
    # What the old gate asserted, on the mutated pattern: both halves still hold.
    assert re.search(r"\{0,\d+\}\?", mutated)
    assert f"{{0,{_LONGEST_DESIGNATION}}}?" in mutated
    # And the pattern is unbounded all the same.
    assert _unbounded_repeats(mutated) == ["MAX_REPEAT {0,}"]


def test_the_subject_the_citation_scan_reads_is_bounded_too():
    """A linear scan of an unbounded string is still unbounded work.

    The pattern's bound is half the answer; the other half is that `entry.reference` — the
    only value that reaches `parse_citation` in this library — cannot be arbitrarily long.
    It is a `cited` field, and `cited` refuses past `_LONGEST_CITED` for this reason among
    others. Asserted here rather than only where the bound lives, because this is the caller
    that made the length matter.
    """
    import pydantic

    from anvilate._models import _LONGEST_CITED
    from anvilate.scorecard import CheckStatus, ScorecardEntry
    from anvilate.standards.effectivity import parse_citation

    def entry(reference: str) -> ScorecardEntry:
        return ScorecardEntry(name="n", status=CheckStatus.PASS, detail="d", reference=reference)

    assert entry("A" * _LONGEST_CITED).reference
    with pytest.raises(pydantic.ValidationError, match="nothing longer than"):
        entry("A" * (_LONGEST_CITED + 1))

    # And the scan really is the consumer of that field.
    assert parse_citation("A" * _LONGEST_CITED) is None


def test_the_designation_ratchet_fires_on_a_designation_that_is_getting_long():
    """The session rule reports before the bound is reached, so prove the detector.

    A rule that fires only once the bound is already exceeded fires after the first real
    standard has been silently mis-parsed. This one reports at *half* the bound, and half a
    bound is exactly the sort of arithmetic that is written once and never exercised: today's
    longest designation is 22 characters against 62, so the ratchet is silent on real data
    and would stay silent if it were checking nothing at all.
    """
    from anvilate.standards.effectivity import _LONGEST_DESIGNATION, parse_citation
    from conftest import _designations_at_or_past_the_bound

    ordinary = "ASME BTH-1-2020 §3-3.2"
    assert parse_citation(ordinary) is not None
    assert _designations_at_or_past_the_bound({ordinary}) == set()

    # A designation exactly at half the bound, and one just under it.
    at_half = "A" * (_LONGEST_DESIGNATION // 2 - 1) + "1-2020"
    just_under = "A" * (_LONGEST_DESIGNATION // 2 - 3) + "1-2020"
    assert parse_citation(at_half) is not None and parse_citation(just_under) is not None
    assert _designations_at_or_past_the_bound({at_half}), at_half
    assert _designations_at_or_past_the_bound({just_under}) == set(), just_under

    # And a citation it cannot parse at all is not reported as an over-long designation.
    assert _designations_at_or_past_the_bound({"a" * 200}) == set()


def test_a_design_basis_reference_list_given_as_one_string_is_refused():
    """`references="ASCE 7-22"` reported **9 of 9 references** — one per character.

    A string is iterable, over its own characters, so passing a single reference the obvious
    way produced a considered-looking `NOT_EVALUATED` verdict computed from letters, on the
    layer that decides whether a bundle's citations are consistent. A mapping is the same
    shape one step along: iterating it yields its keys, so `{"ASCE 7": "2022"}` was read as
    one reference called `ASCE 7`.

    Both are refused by the one helper that answers this mistake everywhere,
    `_models.each_one`, which was written for a *model* passed where its sequence goes and
    had the same two holes.
    """
    from anvilate.scorecard import CheckStatus
    from anvilate.standards.effectivity import DesignBasis, design_basis_scorecard

    basis = DesignBasis(pins={"ASCE 7": "2022"})

    # The control, at the same call: a list of one reference is a list of one reference.
    entry = design_basis_scorecard("design basis", basis=basis, references=["ASCE 7-22 §2.3.1"])
    assert entry.status is CheckStatus.PASS
    assert "1 references" in entry.detail

    with pytest.raises(ValueError, match="a string is not one") as as_string:
        design_basis_scorecard("design basis", basis=basis, references="ASCE 7-22")
    assert "9 of them" in str(as_string.value), "the refusal does not say what would be read"

    with pytest.raises(ValueError, match="a mapping is not one"):
        design_basis_scorecard("design basis", basis=basis, references={"ASCE 7": "2022"})

    with pytest.raises(ValueError, match="is a sequence of str"):
        design_basis_scorecard("design basis", basis=basis, references=[1, 2])


def test_an_extension_nested_past_the_reader_is_a_value_error():
    """A materials extension is the user's own YAML, and one nested a hundred thousand deep
    raised RecursionError out of the loader rather than the refusal a bad extension gets."""
    from anvilate.standards import default_materials_db

    with pytest.raises(ValueError, match="nests deeper"):
        default_materials_db().extended("a: " + "[" * 100_000)


def _zero_argument_cached_functions():  # type: ignore[no-untyped-def]
    """Every ``@cache``/``@lru_cache`` function in the package that takes no arguments,
    found from the source rather than listed: these hand every caller the same object."""
    import ast
    import importlib

    from conftest import library_sources

    src = Path(__file__).resolve().parent.parent / "src"
    found = {}
    for path, tree in library_sources():
        module = ".".join(path.relative_to(src).with_suffix("").parts).removesuffix(".__init__")
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef) or node.args.args or node.args.kwonlyargs:
                continue
            names = {
                ast.unparse(d.func if isinstance(d, ast.Call) else d) for d in node.decorator_list
            }
            if names & {"cache", "lru_cache", "functools.cache", "functools.lru_cache"}:
                found[f"{module}.{node.name}"] = getattr(importlib.import_module(module), node.name)
    return found


def _mutable_paths(value, path="result", seen=None):  # type: ignore[no-untyped-def]
    """Where a caller holding ``value`` could change it in place: a dict, list, set or
    bytearray anywhere inside, or a pydantic model that is not frozen."""
    import pydantic

    seen = set() if seen is None else seen
    if id(value) in seen or isinstance(value, (str, bytes, int, float, type)):
        return []
    seen.add(id(value))
    if isinstance(value, (dict, list, set, bytearray)):
        return [f"{path}: {type(value).__name__}"]
    found = []
    if isinstance(value, pydantic.BaseModel):
        if not type(value).model_config.get("frozen"):
            found.append(f"{path}: unfrozen {type(value).__name__}")
        for name in type(value).model_fields:
            found += _mutable_paths(getattr(value, name), f"{path}.{name}", seen)
    elif isinstance(value, Mapping):
        for key, item in value.items():
            found += _mutable_paths(item, f"{path}[{key!r}]", seen)
    elif isinstance(value, (tuple, frozenset)):
        for index, item in enumerate(value):
            found += _mutable_paths(item, f"{path}[{index}]", seen)
    return found


def test_a_cached_result_cannot_be_changed_by_the_caller_holding_it():
    """A cached loader gives every caller the same object, so one caller's ``pop`` would
    be every later caller's answer: `element_registry()` returned a plain dict, and
    popping a tag from it unregistered that element for the rest of the process."""
    cached = _zero_argument_cached_functions()
    assert "anvilate.screening.element_registry" in cached
    assert "anvilate.standards.materials.default_materials_db" in cached
    assert len(cached) >= 15, f"found only {sorted(cached)}"
    changeable = {name: paths for name, f in cached.items() if (paths := _mutable_paths(f()))}
    assert not changeable, f"cached results a caller can change in place: {changeable}"


def test_the_mutability_walk_finds_a_dict_inside_a_frozen_model():
    """The adversary: the walk must reach past a frozen model and a read-only mapping."""
    from types import MappingProxyType

    import pydantic

    class Holder(pydantic.BaseModel):
        model_config = pydantic.ConfigDict(frozen=True)
        rows: tuple[object, ...]

    assert _mutable_paths(MappingProxyType({"a": Holder(rows=({"x": 1},))})) == [
        "result['a'].rows[0]: dict"
    ]
    assert _mutable_paths(MappingProxyType({"a": Holder(rows=(1,))})) == []


def test_a_team_extension_is_read_as_strictly_as_a_spec(db, cdb, bearings) -> None:
    """A team's file is written by hand and went through the plain reader: `magnitude: 0300`
    loaded a 192 MPa yield strength, `bore: 022` an 18 mm bore, and a key declared twice kept
    whichever came second. A spec refuses all three; an extension now does too."""
    import yaml

    octal_yield = _EXTENSION_YAML.replace("magnitude: 300, unit: MPa", "magnitude: 0300, unit: MPa")
    twice = _COMPONENT_EXTENSION_YAML.replace(
        "      quantity: {magnitude: 50.0, unit: mm}\n",
        "      quantity: {magnitude: 50.0, unit: mm}\n      quantity: {magnitude: 5.0, unit: mm}\n",
    )
    octal_bore = _BEARING_EXTENSION_YAML.replace("bore: 22", "bore: 022")
    for extend, text, reason in (
        (db.extended, octal_yield, "'0300' is read as 192"),
        (cdb.extended, twice, "the key 'quantity' was already declared"),
        (bearings.extended, octal_bore, "'022' is read as 18"),
    ):
        with pytest.raises(yaml.MarkedYAMLError, match=re.escape(reason)):
            extend(text)


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_a_property_record_built_in_python_refuses_a_value_that_is_not_a_number(bad) -> None:
    """The reader refuses `.nan` in a file; a record built directly never meets the reader."""
    from pydantic import ValidationError

    from anvilate.standards.records import PropertyCitation, QuantityProperty, ScalarProperty
    from anvilate.units import Quantity

    citation = PropertyCitation(
        source="lab report 7", condition="RT", license="team-local", retrieved="2026-10-07"
    )
    with pytest.raises(ValidationError, match="quantity must be a finite number"):
        QuantityProperty(quantity=Quantity(magnitude=bad, unit="MPa"), citation=citation)
    with pytest.raises(ValidationError, match="value must be a finite number"):
        ScalarProperty(value=bad, citation=citation)


# --- EN 10056-1 equal-leg angles (a published table, and the model it corrects) ---


@pytest.fixture(scope="module")
def equal_angles():
    from anvilate.standards.en_equal_angles import default_en_equal_angle_table

    return default_en_equal_angle_table()


#: How far a row may miss its own identities: the publisher rounds to three significant
#: figures, so a rounding can move an identity by a few parts in a thousand. The closing
#: block of the identity test proves this band is not wide enough to hide a wrong figure.
_ANGLE_IDENTITY_BAND = 0.01

#: The two rows whose printed mass disagrees with their own printed area, and by how much.
#: In both the area is the figure confirmed by I_y/i_y^2, so the mass is the odd one: it is
#: kept as printed rather than recomputed, and named here instead of widening the band.
_ANGLE_MASS_DISAGREEMENTS = {
    "L 110x110x14": 0.024,  # 23.3 kg/m printed; 29.0 cm2 at 7.85 t/m3 is 22.8
    "L 100x100x18": 0.015,  # 26.2 kg/m printed; 32.9 cm2 is 25.8
}


def test_every_equal_angle_satisfies_its_own_identities(equal_angles) -> None:
    """Three identities the publisher's own table does not state, holding each row to
    itself: the trace of the inertia tensor is the same on the geometric axes as on the
    principal ones (I_u + I_v = 2*I_y for equal legs), the elastic modulus is I_y over the
    toe's distance from the centroid, and the mass is the area times steel's density.

    These are what caught the one row whose second moment contradicted the rest of it.
    """
    checked = 0
    for designation in equal_angles.designations():
        angle = equal_angles.get(designation)
        leg = angle.depth.quantity.to("mm").magnitude
        strong = angle.second_moment_strong.quantity.to("cm^4").magnitude
        major = angle.major_principal_second_moment.quantity.to("cm^4").magnitude
        minor = angle.minor_principal_second_moment.quantity.to("cm^4").magnitude
        area = angle.area.quantity.to("cm^2").magnitude
        centroid = angle.centroid_offset.quantity.to("cm").magnitude
        modulus = angle.elastic_modulus_strong.quantity.to("cm^3").magnitude
        mass = angle.mass.quantity.to("kg/m").magnitude

        assert (major + minor) / (2 * strong) == pytest.approx(1, abs=_ANGLE_IDENTITY_BAND), (
            designation
        )
        assert minor < strong < major, designation
        assert strong / (leg / 10 - centroid) / modulus == pytest.approx(
            1, abs=_ANGLE_IDENTITY_BAND
        )
        band = _ANGLE_MASS_DISAGREEMENTS.get(designation, _ANGLE_IDENTITY_BAND)
        assert area * 0.785 / mass == pytest.approx(1, abs=band), designation
        checked += 1
    assert checked == 192
    # The band is not vacuous. A figure 5% out -- less than the one bad cell this found was
    # -- fails the trace identity on an ordinary row.
    angle = equal_angles.get("L 100x100x10")
    strong = angle.second_moment_strong.quantity.to("cm^4").magnitude
    major = angle.major_principal_second_moment.quantity.to("cm^4").magnitude * 1.05
    minor = angle.minor_principal_second_moment.quantity.to("cm^4").magnitude
    assert abs((major + minor) / (2 * strong) - 1) > _ANGLE_IDENTITY_BAND
    # Every named disagreement is a row that needs its band: with the ordinary 1% it fails.
    for designation, band in _ANGLE_MASS_DISAGREEMENTS.items():
        angle = equal_angles.get(designation)
        ratio = (
            angle.area.quantity.to("cm^2").magnitude
            * 0.785
            / angle.mass.quantity.to("kg/m").magnitude
        )
        assert _ANGLE_IDENTITY_BAND < abs(ratio - 1) <= band, designation


def test_the_row_that_contradicted_itself_is_read_from_the_second_publisher(
    equal_angles,
) -> None:
    """L 200x200x16's first publisher prints I_y = 2,430 cm^4, which its own row denies:
    i_y 6.16 cm gives 2,345, W_el.y 162 cm^3 gives 2,346, and (I_u + I_v)/2 is 2,350. The
    second publisher prints 2,342 in a row that is self-consistent throughout, so that row
    is read from the second publisher and cites it -- one publisher per row, named where it
    is not the file's.
    """
    odd = equal_angles.get("L 200x200x16")
    assert odd.second_moment_strong.quantity.to("cm^4").magnitude == pytest.approx(2342)
    citations = odd.citations()
    assert all("British Steel" in c.source for c in citations.values())
    assert "2026-07-21" in citations["second_moment_strong"].source
    # The value the first publisher printed would fail this row's own trace identity.
    major = odd.major_principal_second_moment.quantity.to("cm^4").magnitude
    minor = odd.minor_principal_second_moment.quantity.to("cm^4").magnitude
    assert abs((major + minor) / (2 * 2430) - 1) > 0.03
    assert abs((major + minor) / (2 * 2342) - 1) < 0.01
    # Every other row is the file's own publisher.
    others = [
        designation
        for designation in equal_angles.designations()
        if designation != "L 200x200x16"
        and "ArcelorMittal" not in equal_angles.get(designation).citations()["area"].source
    ]
    assert others == []


def test_an_equal_angles_section_is_the_published_one_not_the_sharp_cornered_model(
    equal_angles,
) -> None:
    """The section a screen reads carries the published area, second moment and minor
    principal second moment; only the extreme fibre is arithmetic, the toe's distance from
    the published centroid. The principal axis tangent is 1 because equal legs make the
    diagonals the principal axes, which is the one property geometry settles here."""
    angle = equal_angles.get("L 100x100x10")
    section = angle.section()
    assert section.area.to("cm^2").magnitude == pytest.approx(19.2)
    assert section.second_moment.to("cm^4").magnitude == pytest.approx(177)
    assert section.second_moment_transverse == section.second_moment  # equal legs
    assert section.minor_principal_second_moment.to("cm^4").magnitude == pytest.approx(73)
    assert section.extreme_fibre.to("mm").magnitude == pytest.approx(100 - 28.2)
    assert section.principal_axis_tangent == 1.0
    # i_v = sqrt(I_v/A), the axis a single angle buckles about: 1.95 cm as published.
    assert section.least_radius_of_gyration.to("cm").magnitude == pytest.approx(1.95, abs=0.01)


def test_the_sharp_cornered_angle_model_reads_high_on_every_published_metric_angle(
    equal_angles,
) -> None:
    """What the published table is for. ``CrossSection.angle`` builds two sharp rectangles,
    which has no root fillet and no toe radius, and against these 192 rows it reads the
    geometric second moment between 0.5% and 4.7% HIGH -- high on every one of them, so the
    error is a capacity a bending check would spend, not scatter. Its area runs 1.9% low to
    0.8% high, its minor principal moment 0.7% low to 2.5% high, and the axis orientation
    it gets exactly: tan(alpha) is 1 for every equal angle.

    The model is anchored on AISC's 137 imperial L rows, where the second moments land
    within 2.4%; these metric sections are thinner relative to their legs, which is where
    the fillets matter most, and this is the bound over that population.
    """
    from anvilate.analysis.section import CrossSection

    worst_strong, worst_area, worst_minor = 0.0, 0.0, 0.0
    for designation in equal_angles.designations():
        angle = equal_angles.get(designation)
        model = CrossSection.angle(
            depth=angle.depth.quantity,
            width=angle.width.quantity,
            thickness=angle.thickness.quantity,
        )
        published = angle.section()
        strong = model.second_moment.magnitude / published.second_moment.magnitude - 1
        assert strong > 0, designation  # never low: the sharp corner always over-predicts
        worst_strong = max(worst_strong, strong)
        worst_area = max(worst_area, abs(model.area.magnitude / published.area.magnitude - 1))
        worst_minor = max(
            worst_minor,
            abs(
                model.minor_principal_second_moment.magnitude
                / published.minor_principal_second_moment.magnitude
                - 1
            ),
        )
        assert model.principal_axis_tangent == pytest.approx(1.0, abs=1e-9), designation
    assert 0.040 < worst_strong < 0.048, worst_strong
    assert 0.015 < worst_area < 0.020, worst_area
    assert 0.020 < worst_minor < 0.027, worst_minor


def test_an_equal_angle_thickness_the_table_does_not_roll_refuses(equal_angles) -> None:
    """Between two rolled thicknesses there is no section, so the table refuses and names
    the neighbours rather than interpolating."""
    from anvilate.standards.en_equal_angles import UnknownEnAngleError

    with pytest.raises(UnknownEnAngleError) as exc:
        equal_angles.get("L 100x100x17")
    assert exc.value.suggestions
    assert "no record for equal angle" in str(exc.value)


def test_an_equal_angle_renders_the_two_figures_that_tell_one_from_another(
    equal_angles,
) -> None:
    """A rendering is read by someone deciding what they are looking at, so it has to carry
    what distinguishes these records: the leg and the thickness. Two angles of the same leg
    and two of the same thickness must not render alike."""
    assert str(equal_angles.get("L 100x100x10")) == "L 100x100x10 (h 100, t 10 mm)"
    assert str(equal_angles.get("L 45x45x4.5")) == "L 45x45x4.5 (h 45, t 4.5 mm)"
    same_leg = {str(equal_angles.get(f"L 100x100x{t:g}")) for t in (8, 10, 12)}
    assert len(same_leg) == 3
    same_thickness = {str(equal_angles.get(f"L {leg}x{leg}x10")) for leg in (90, 100, 110)}
    assert len(same_thickness) == 3


# --- EN 10056-1 unequal-leg angles (the axis nobody can derive) ---


@pytest.fixture(scope="module")
def unequal_angles():
    from anvilate.standards.en_unequal_angles import default_en_unequal_angle_table

    return default_en_unequal_angle_table()


def test_the_sharp_angle_model_reads_high_within_the_band_the_page_states(
    equal_angles,
) -> None:
    """ "0.5% to 4.7% high -- high on every one of them", over all 192 rows.

    The page's reason for bundling the table rather than deriving it, and the strongest
    quantitative claim on it. Nothing held it: only one row, `L 90x90x9`, was asserted, and
    only for the DIRECTION. The band and the universal were prose.

    Three assertions, because the interval and the universal are different claims and a wide
    interval can be true without saying anything:

    * every row reads high, which is what makes the sharp model unsafe here rather than
      merely imprecise -- a second moment read high is capacity a bending check would spend;
    * the stated band contains the measured one, 0.5337% to 4.6994%;
    * the stated band is not loose by more than half a point at either end, so the page
      cannot be made right by widening it.
    """
    import re

    from anvilate.analysis.section import CrossSection
    from anvilate.standards import resolve_profile

    page = (Path(__file__).resolve().parents[1] / "docs" / "eurocode-steel.md").read_text(
        encoding="utf-8"
    )
    band = re.search(r"it reads the geometric second moment \*\*([\d.]+)% to ([\d.]+)% high", page)
    assert band is not None, "the page no longer states the sharp model's error band"
    stated_low, stated_high = float(band.group(1)), float(band.group(2))

    errors = {}
    for designation in equal_angles.designations():
        profile = resolve_profile(designation)
        published = profile.section().second_moment.to("cm**4").magnitude
        sharp = CrossSection.angle(
            depth=profile.depth.quantity,
            width=profile.width.quantity,
            thickness=profile.thickness.quantity,
        )
        errors[designation] = (
            (sharp.second_moment.to("cm**4").magnitude - published) / published * 100.0
        )

    assert len(errors) == 192
    low_side = sorted(d for d, e in errors.items() if e <= 0.0)
    assert not low_side, f"the page says high on every one; these are not: {low_side[:5]}"

    measured_low, measured_high = min(errors.values()), max(errors.values())
    assert stated_low <= measured_low, (
        f"the page's floor {stated_low}% is above the smallest error {measured_low:.4f}%"
    )
    assert measured_high <= stated_high, (
        f"the page's ceiling {stated_high}% is below the largest error {measured_high:.4f}%"
    )
    # A tenth of a point at each end: the page states the measured band to one decimal, so
    # that is the whole slack there is. The first draft of this allowed half a point, which
    # let a floor of 0.1% through against a measured 0.53% -- a claim an order of magnitude
    # weaker than the one the page makes, and still "true".
    assert measured_low - stated_low <= 0.1 and stated_high - measured_high <= 0.1, (
        f"the stated band {stated_low}-{stated_high}% is loose around the measured "
        f"{measured_low:.4f}-{measured_high:.4f}%, so it would hold for a weaker model"
    )


def test_the_eurocode_page_counts_the_angle_rows_it_describes(equal_angles, unequal_angles) -> None:
    """Both angle counts the page states, against the tables.

    Neither was held by anything: mutating each left the suite green. They were right when
    this was written, which is the only reason this lands as a gate rather than a fix -- the
    page that said "Six of the 29 element classes" was right once too, and all three of its
    numbers were stale by the time anyone looked.

    The unequal count is stated as a split by publisher, so it is checked that way: the
    three British Steel sizes are the ones the page names, and a row moving between the two
    publishers would leave the total untouched.
    """
    import re

    page = (Path(__file__).resolve().parents[1] / "docs" / "eurocode-steel.md").read_text(
        encoding="utf-8"
    )

    equal_claim = re.search(r"against\s+these (\d+) rows", page, re.S)
    assert equal_claim is not None, "the page no longer states the equal-angle row count"
    assert int(equal_claim.group(1)) == len(list(equal_angles.designations()))

    split_claim = re.search(r"(\d+) rows from the Orange Book, and three sizes", page)
    assert split_claim is not None, "the page no longer states the unequal-angle split"
    publishers: dict[str, int] = {}
    for designation in unequal_angles.designations():
        citation = unequal_angles.get(designation).citations()["minor_principal_second_moment"]
        key = "orange" if "Orange Book" in citation.source else "british"
        publishers[key] = publishers.get(key, 0) + 1
    assert publishers["orange"] == int(split_claim.group(1))
    assert publishers["british"] == 3, (
        f"the page names three British Steel sizes; the table cites {publishers['british']}"
    )
    assert sum(publishers.values()) == len(list(unequal_angles.designations()))


#: The three sizes the file's own publisher does not tabulate, read from the producer that
#: rolls them and citing it in their own rows.
_UA_SECOND_PUBLISHER = ("L 200x150x12", "L 200x150x15", "L 200x150x18")

#: The three sizes both publishers tabulate, where the two tables are compared cell by cell.
_UA_BOTH_PUBLISHERS = ("L 200x100x10", "L 200x100x12", "L 200x100x15")


def test_every_unequal_angle_satisfies_its_own_identities(unequal_angles) -> None:
    """Four identities hold each row to itself, and two of them are the only check there is
    on the published principal axis angle: rotating the principal moments back through
    alpha has to reproduce both geometric second moments.

        I_u + I_v = I_y + I_z                 the inertia tensor's trace does not rotate
        I_y = I_u cos^2(a) + I_v sin^2(a)
        I_z = I_u sin^2(a) + I_v cos^2(a)
        W_el.y = I_y/(h - c_y), W_el.z = I_z/(b - c_z), and mass = A * 7.85 t/m^3

    Nothing in either publisher's table states them, which is what makes them a check
    rather than a restatement.
    """
    checked = 0
    for designation in unequal_angles.designations():
        angle = unequal_angles.get(designation)
        long_leg, short_leg, _t = (float(n) for n in designation.removeprefix("L ").split("x"))
        strong = angle.second_moment_strong.quantity.to("cm^4").magnitude
        weak = angle.second_moment_weak.quantity.to("cm^4").magnitude
        major = angle.major_principal_second_moment.quantity.to("cm^4").magnitude
        minor = angle.minor_principal_second_moment.quantity.to("cm^4").magnitude
        alpha = math.atan(angle.principal_axis_tangent)
        cos, sin = math.cos(alpha), math.sin(alpha)

        assert (major + minor) / (strong + weak) == pytest.approx(1, abs=_ANGLE_IDENTITY_BAND), (
            designation
        )
        assert (major * cos**2 + minor * sin**2) / strong == pytest.approx(
            1, abs=_ANGLE_IDENTITY_BAND
        ), designation
        assert (major * sin**2 + minor * cos**2) / weak == pytest.approx(
            1, abs=_ANGLE_IDENTITY_BAND
        ), designation
        assert minor < weak < strong < major, designation

        for leg, centroid, moment, modulus in (
            (
                long_leg,
                angle.centroid_long.quantity.to("cm").magnitude,
                strong,
                angle.elastic_modulus_strong.quantity.to("cm^3").magnitude,
            ),
            (
                short_leg,
                angle.centroid_short.quantity.to("cm").magnitude,
                weak,
                angle.elastic_modulus_weak.quantity.to("cm^3").magnitude,
            ),
        ):
            assert moment / (leg / 10 - centroid) / modulus == pytest.approx(
                1, abs=_ANGLE_IDENTITY_BAND
            ), designation
        area = angle.area.quantity.to("cm^2").magnitude
        assert area * 0.785 / angle.mass.quantity.to("kg/m").magnitude == pytest.approx(
            1, abs=_ANGLE_IDENTITY_BAND
        ), designation
        checked += 1
    assert checked == 35

    # The rotation identities are not vacuous, and only one of the two does the work. A
    # tan(alpha) 5% out moves the WEAK-axis rotation by at least 2.5% on every one of the 35
    # rows, so the band catches it everywhere; on the strong axis the same error moves one
    # row by 0.014%, far inside the band, because near alpha = 8 degrees I_y is at a
    # stationary point of the rotation. It is I_z that pins the published angle. The trace
    # identity cannot see a wrong alpha at all -- there is no alpha in it.
    # Both sensitivities are pinned from BELOW and ABOVE, so this cannot be weakened into a
    # claim that is merely true: a one-sided ">" here survived being replaced by "> 0".
    least_weak, least_strong = 1.0, 1.0
    for designation in unequal_angles.designations():
        angle = unequal_angles.get(designation)
        strong = angle.second_moment_strong.quantity.to("cm^4").magnitude
        weak = angle.second_moment_weak.quantity.to("cm^4").magnitude
        major = angle.major_principal_second_moment.quantity.to("cm^4").magnitude
        minor = angle.minor_principal_second_moment.quantity.to("cm^4").magnitude
        alpha = math.atan(angle.principal_axis_tangent * 1.05)
        cos, sin = math.cos(alpha), math.sin(alpha)
        least_weak = min(least_weak, abs((major * sin**2 + minor * cos**2) / weak - 1))
        least_strong = min(least_strong, abs((major * cos**2 + minor * sin**2) / strong - 1))
    # The weak-axis identity catches a 5% error in alpha on every row, by 2.5% at least.
    assert 0.024 < least_weak < 0.030, least_weak
    assert least_weak > 2 * _ANGLE_IDENTITY_BAND
    # The strong-axis one is blind to it on at least one row, by two orders of magnitude.
    assert 0.0001 < least_strong < 0.0005, least_strong
    assert least_strong < _ANGLE_IDENTITY_BAND / 10


def test_the_page_states_the_two_sensitivities_the_test_above_measures(
    unequal_angles,
) -> None:
    """The page's "at least 2.5%" and "as little as 0.014%", against the same computation.

    The sensitivities themselves are already pinned above, from below and above, and that
    gate was already attacked once -- its comment records a one-sided ">" surviving being
    replaced by "> 0". What nothing held was the PAGE's restatement of them, which is a
    separate claim: the numbers in the test and the numbers a reader sees could drift apart.

    Worth a comment on what is measured, because it is easy to compute the wrong thing here.
    This is the identity RESIDUAL -- the rotation at a wrong alpha against the PUBLISHED
    value -- not how far the rotation moves from its own true-alpha value. Those differ,
    because the published figure is rounded and the two errors partly cancel: the movement
    on the blind row is 0.21%, fifteen times the residual, and reading the page against the
    movement makes its 0.014% look wrong by an order of magnitude.
    """
    import re

    page = (Path(__file__).resolve().parents[1] / "docs" / "eurocode-steel.md").read_text(
        encoding="utf-8"
    )
    claim = re.search(
        r"moves the\s+\*\*weak-axis\*\* rotation by at least ([\d.]+)% on every row, and the "
        r"strong-axis one by as little\s+as ([\d.]+)%",
        page,
    )
    assert claim is not None, "the page no longer states the two rotation sensitivities"
    stated_weak, stated_strong = float(claim.group(1)), float(claim.group(2))

    least_weak, least_strong = 1.0, 1.0
    for designation in unequal_angles.designations():
        angle = unequal_angles.get(designation)
        strong = angle.second_moment_strong.quantity.to("cm^4").magnitude
        weak = angle.second_moment_weak.quantity.to("cm^4").magnitude
        major = angle.major_principal_second_moment.quantity.to("cm^4").magnitude
        minor = angle.minor_principal_second_moment.quantity.to("cm^4").magnitude
        alpha = math.atan(angle.principal_axis_tangent * 1.05)
        cos, sin = math.cos(alpha), math.sin(alpha)
        least_weak = min(least_weak, abs((major * sin**2 + minor * cos**2) / weak - 1))
        least_strong = min(least_strong, abs((major * cos**2 + minor * sin**2) / strong - 1))

    # "at least X% on every row": a floor, so the measured least may not fall below it, and
    # the page may not understate it by so much that a weaker model would satisfy it too.
    assert least_weak * 100 >= stated_weak, (
        f"the page claims at least {stated_weak}% on every row; one row moves "
        f"{least_weak * 100:.4f}%"
    )
    assert least_weak * 100 - stated_weak <= 0.1, (
        f"the page's {stated_weak}% is loose against the measured {least_weak * 100:.4f}%"
    )
    # "as little as Y%": the blind row, stated to two significant figures.
    assert round(least_strong * 100, 3) == pytest.approx(stated_strong, abs=0.0005), (
        f"the page says the strong axis moves as little as {stated_strong}%; the least is "
        f"{least_strong * 100:.4f}%"
    )


def test_the_unequal_sizes_one_publisher_omits_name_the_other(unequal_angles) -> None:
    """Three rolled sizes are absent from the file's own publisher and present in another's
    datasheet, so those three rows carry that publisher's citation and the rest carry the
    file's. Over the three sizes both tabulate, the two tables agree, so neither is
    correcting the other here -- unlike the equal-angle table, where one cell had to move.
    """
    for designation in _UA_SECOND_PUBLISHER:
        citations = unequal_angles.get(designation).citations()
        assert citations, designation
        assert all("British Steel" in c.source for c in citations.values()), designation
    others = [
        designation
        for designation in unequal_angles.designations()
        if designation not in _UA_SECOND_PUBLISHER
        and "ArcelorMittal" not in unequal_angles.get(designation).citations()["area"].source
    ]
    assert others == []
    # Every size both publishers tabulate is in the table, read from the first of them.
    for designation in _UA_BOTH_PUBLISHERS:
        source = unequal_angles.get(designation).citations()["area"].source
        assert "ArcelorMittal" in source, designation


def test_an_unequal_angles_section_carries_the_published_principal_axis(
    unequal_angles,
) -> None:
    """The section a screen reads carries the published area, both geometric second moments,
    the minor principal second moment and the published tan(alpha). Only the extreme fibre
    is arithmetic: h - c_y, the long leg's toe from the published centroid."""
    angle = unequal_angles.get("L 200x100x12")
    section = angle.section()
    assert section.area.to("cm^2").magnitude == pytest.approx(34.8)
    assert section.second_moment.to("cm^4").magnitude == pytest.approx(1440)
    assert section.second_moment_transverse.to("cm^4").magnitude == pytest.approx(247)
    assert section.minor_principal_second_moment.to("cm^4").magnitude == pytest.approx(159)
    assert section.principal_axis_tangent == pytest.approx(0.262)
    assert section.extreme_fibre.to("mm").magnitude == pytest.approx(200 - 70.3)
    # i_v = sqrt(I_v/A): 2.14 cm as published, computed rather than read.
    assert section.least_radius_of_gyration.to("cm").magnitude == pytest.approx(2.14, abs=0.01)


def test_the_sharp_cornered_model_misses_an_unequal_angles_principal_axis(
    unequal_angles,
) -> None:
    """Why tan(alpha) is bundled. For an equal angle the principal axes are the diagonals
    and the sharp-cornered model gets the orientation exactly; for an unequal one it has to
    be derived from the legs, and against these 35 rows the model reads tan(alpha) 0.5% to
    3.1% high and the minor principal second moment up to 4.4% high -- high on 34 of the 35,
    which is buckling resistance over-read. On the same rows it holds the geometric second
    moment to 1.1% and the area to 1.3%, so the error is not in the magnitudes a sharp
    rectangle gets right; it is in the axis.
    """
    from anvilate.analysis.section import CrossSection

    worst_tangent, worst_minor, worst_strong, high = 0.0, 0.0, 0.0, 0
    for designation in unequal_angles.designations():
        angle = unequal_angles.get(designation)
        model = CrossSection.angle(
            depth=angle.depth.quantity,
            width=angle.width.quantity,
            thickness=angle.thickness.quantity,
        )
        published = angle.section()
        tangent = model.principal_axis_tangent / published.principal_axis_tangent - 1
        assert tangent > 0, designation  # never low: the sharp corner always over-rotates
        worst_tangent = max(worst_tangent, tangent)
        minor = (
            model.minor_principal_second_moment.magnitude
            / published.minor_principal_second_moment.magnitude
            - 1
        )
        high += minor > 0
        worst_minor = max(worst_minor, abs(minor))
        worst_strong = max(
            worst_strong,
            abs(model.second_moment.magnitude / published.second_moment.magnitude - 1),
        )
    assert 0.028 < worst_tangent < 0.035, worst_tangent
    assert 0.040 < worst_minor < 0.048, worst_minor
    assert 0.008 < worst_strong < 0.014, worst_strong
    assert high == 34


def test_the_unequal_angle_radii_of_gyration_are_computed_not_read(unequal_angles) -> None:
    """The one thing these tables print that the dataset leaves out. 47 of one publisher's
    128 radius-of-gyration cells differ from sqrt(I/A) -- on that row's own I and A, which
    the identities above confirm -- by more than their printed precision allows; the worst
    is i_z for L 110x70x10, printed 2.00 against 1.951. The pattern is a two-significant-
    figure value padded to two decimals. So no i is bundled: the section computes it.
    """
    record = unequal_angles.get("L 110x70x10")
    assert not any("radius of gyration" in c.condition for c in record.citations().values())
    assert "radius_of_gyration" not in str(type(record).model_fields.keys())
    weak = record.second_moment_weak.quantity.to("cm^4").magnitude
    area = record.area.quantity.to("cm^2").magnitude
    assert math.sqrt(weak / area) == pytest.approx(1.951, abs=0.002)
    assert abs(math.sqrt(weak / area) / 2.00 - 1) > 0.02  # what the table prints


def test_an_unequal_angle_leg_pairing_nobody_rolls_refuses(unequal_angles) -> None:
    """A thickness between two rolled ones, or a pairing neither publisher rolls, has no
    section, so the table refuses and names the neighbours."""
    from anvilate.standards.en_unequal_angles import UnknownEnUnequalAngleError

    with pytest.raises(UnknownEnUnequalAngleError) as exc:
        unequal_angles.get("L 200x100x13")
    assert exc.value.suggestions
    with pytest.raises(UnknownEnUnequalAngleError):
        unequal_angles.get("L 250x150x20")
    assert "no record for unequal angle" in str(exc.value)


def test_an_unequal_angle_renders_both_legs_and_its_axis(unequal_angles) -> None:
    """A rendering has to carry what distinguishes these records, and for an unequal angle
    that includes the principal axis: two sections of the same legs and thickness would
    differ by nothing a reader can see otherwise."""
    assert (
        str(unequal_angles.get("L 200x100x12"))
        == "L 200x100x12 (h 200, b 100, t 12 mm, tan a 0.262)"
    )
    rendered = {str(unequal_angles.get(d)) for d in unequal_angles.designations()}
    assert len(rendered) == 35
    assert all("tan a" in text for text in rendered)


# --- The three small UPN channels, and the column that is not a centroid ---

#: What the third publication prints for the fifteen UPN sizes the second one also
#: tabulates: its "Distance e0" (mm) and its W_el.z (cm^3). These are the only two property
#: columns of the twenty-two that disagree with the bundled table, and they are kept here so
#: the disagreement is pinned rather than remembered.
_UPN_THIRD_PUBLICATION = {
    "UPN 100": (16.8, 8),
    "UPN 120": (17.8, 11),
    "UPN 140": (19.7, 15),
    "UPN 160": (21, 18),
    "UPN 180": (22.3, 22),
    "UPN 200": (23.6, 27),
    "UPN 220": (25.1, 34),
    "UPN 240": (26.4, 40),
    "UPN 260": (28, 48),
    "UPN 280": (29.9, 57),
    "UPN 300": (32.1, 68),
    "UPN 320": (29.2, 81),
    "UPN 350": (27.5, 75),
    "UPN 380": (28.8, 79),
    "UPN 400": (31.6, 102),
}

#: The sizes whose properties come from the third publication: three below the second
#: publication's range, and UPN 380, the size inside it that its publisher does not roll.
_UPN_SMALL = ("UPN 50", "UPN 65", "UPN 80", "UPN 380", "UPE 80", "UPE 100")


def test_the_sizes_the_second_publisher_misses_read_from_a_third() -> None:
    """Six sizes: UPN 50, 65 and 80 below the second publication's range, UPE 80 and
    UPE 100 below its UPE range, and UPN 380, the size inside it that its publisher does
    not roll. Each reads its properties from a third publication and cites the table of its
    own FAMILY, since that publication prints UPE and UPN separately."""
    from anvilate.standards import default_en_channel_table

    table = default_en_channel_table()
    for designation in _UPN_SMALL:
        channel = table.get(designation)
        citations = channel.citations()
        family = "UPE" if designation.startswith("UPE") else "UPN"
        for field in (
            "root_radius",
            "second_moment_strong",
            "elastic_modulus_strong",
            "second_moment_weak",
            "torsion_constant",
            "warping_constant",
        ):
            assert getattr(channel, field) is not None, (designation, field)
            assert "Orange Book" in citations[field].source, (designation, field)
            assert f"channels - {family}," in citations[field].source, (designation, field)
            assert citations[field].retrieved == "2026-12-09", (designation, field)
        # Its siblings carry nine properties; these carry six, and the two left out were
        # left out on purpose -- see the next two tests.
        assert channel.elastic_modulus_weak is None, designation
        assert channel.centroid_offset is None, designation
        assert channel.shear_area is None, designation
    # The sizes above them are untouched, and still cite the second publication.
    hundred = table.get("UPN 100")
    assert "Stahlwerk" in hundred.citations()["second_moment_strong"].source
    assert hundred.centroid_offset is not None
    assert hundred.elastic_modulus_weak is not None


def test_the_third_publishers_distance_column_is_not_the_centroid_offset() -> None:
    """Why no centroid offset is read from that publication. Its "Distance e0" runs 8% to
    19% ABOVE the centroid offset the second one prints, growing with the section -- far too
    much for rounding -- and a rectangles-and-flanges calculation of the centroid lands on
    the second one. It is some other distance, most likely the shear centre's, and a column
    whose definition the source does not state and the arithmetic does not confirm is not
    mapped to a field that means something specific.
    """
    from anvilate.standards import default_en_channel_table

    table = default_en_channel_table()
    ratios = []
    for designation, (distance, _modulus) in _UPN_THIRD_PUBLICATION.items():
        bundled = table.get(designation).centroid_offset
        if bundled is None:  # UPN 380: the second publication does not tabulate it, so
            continue  # there is nothing of its to compare the distance column against
        ratios.append(distance / bundled.quantity.to("mm").magnitude - 1)
    # Measured in the direction the claim is made: the third publication's column OVER the
    # bundled offset. Read the other way round the same spread prints as 8% to 16%, which
    # is a different pair of numbers for the same fact.
    assert 0.08 < min(ratios) < 0.09, min(ratios)
    assert 0.19 < max(ratios) < 0.20, max(ratios)
    assert all(ratio > 0 for ratio in ratios)  # always above, never scattered either side

    # The arithmetic that settles which of the two is the centroid. Web and flanges as
    # rectangles, measured from the outer face of the web: a UPN's flanges taper, so this
    # over-estimates slightly, and it lands within 6% of the bundled offset and nowhere
    # near the other column.
    channel = table.get("UPN 400")
    height = channel.height.quantity.to("mm").magnitude
    width = channel.flange_width.quantity.to("mm").magnitude
    web = channel.web_thickness.quantity.to("mm").magnitude
    flange = channel.flange_thickness.quantity.to("mm").magnitude
    web_area, flange_area = height * web, 2 * (width - web) * flange
    computed = (web_area * web / 2 + flange_area * (web + (width - web) / 2)) / (
        web_area + flange_area
    )
    bundled = channel.centroid_offset.quantity.to("mm").magnitude
    assert computed == pytest.approx(28.0, abs=0.1)
    assert abs(computed / bundled - 1) < 0.06
    assert abs(computed / _UPN_THIRD_PUBLICATION["UPN 400"][0] - 1) > 0.10


def test_the_third_publishers_weak_modulus_is_rounded_past_its_own_claim() -> None:
    """Why no W_el.z is read from that publication either. It prints the column to whole
    cm^3, which for the small sizes is one or two significant figures, and its own I_z and
    flange geometry deny the printed figure by up to 6%. Over the fifteen shared sizes the
    disagreement is always less than one printed digit -- the signature of rounding rather
    than of a different quantity, which is exactly why it cannot be read as a value.
    """
    from anvilate.standards import default_en_channel_table

    table = default_en_channel_table()
    worst = 0.0
    for designation, (_distance, modulus) in _UPN_THIRD_PUBLICATION.items():
        bundled = table.get(designation).elastic_modulus_weak
        if bundled is None:  # UPN 380, whose W_el.z no second publication prints
            continue
        printed = bundled.quantity.to("cm^3").magnitude
        assert abs(modulus - printed) < 1.0, designation  # under one printed digit
        worst = max(worst, abs(modulus / printed - 1))
    assert 0.05 < worst < 0.07, worst
    # And on the small sizes the rounding is coarser still: I_z over the flange's own
    # extreme fibre puts UPN 80's W_el.z near 6.5, where the column prints 6.
    small = table.get("UPN 80")
    weak = small.second_moment_weak.quantity.to("cm^4").magnitude
    width = small.flange_width.quantity.to("mm").magnitude / 10
    assert weak / width == pytest.approx(4.31, abs=0.01)  # a lower bound on W_el.z
    assert weak / (width - 1.52) == pytest.approx(6.51, abs=0.02)  # at the published e0


def test_every_channel_carries_the_shear_centre_its_publisher_defines(en_channels) -> None:
    """The column the centroid test refuses, read as what it is.

    Its publisher's footnote says: the distance from the CENTRE of the web to the shear
    centre. That is a different datum from the centroid offset beside it, which is measured
    from the web's outer face, so the two are not comparable without moving one -- and the
    field name and its citation both say which is which.

    A channel's shear centre lies on the far side of the web from the flanges, so it must
    be further from the flange tips than the centroid is, and that ordering holds for every
    size here. A thin-walled calculation -- flange midline squared times web height squared
    times flange thickness, over four times I_y -- confirms the magnitude: it agrees to
    0.4% on the deep sections and over-reads by 14% on the smallest, which is the direction
    a formula that ignores the root fillets must err in, and the size at which it matters.
    """
    checked, ratios = 0, []
    for designation in en_channels.designations():
        channel = en_channels.get(designation)
        shear = channel.shear_centre_offset
        assert shear is not None, designation
        citation = channel.citations()["shear_centre_offset"]
        assert "CENTRE of the web" in citation.condition, designation
        assert "Orange Book" in citation.source, designation

        web = channel.web_thickness.quantity.to("mm").magnitude
        from_face = shear.quantity.to("mm").magnitude + web / 2
        if channel.centroid_offset is not None:
            centroid = channel.centroid_offset.quantity.to("mm").magnitude
            assert from_face > centroid, designation  # the shear centre is the outer one

        width = channel.flange_width.quantity.to("mm").magnitude
        flange = channel.flange_thickness.quantity.to("mm").magnitude
        strong = channel.second_moment_strong.quantity.to("mm^4").magnitude
        height = channel.height.quantity.to("mm").magnitude
        thin_walled = (width - web / 2) ** 2 * (height - flange) ** 2 * flange / (4 * strong)
        ratio = thin_walled / shear.quantity.to("mm").magnitude
        assert 0.99 < ratio < 1.15, (designation, ratio)
        ratios.append(ratio)
        checked += 1
    assert checked == 32
    # Pinned from both ends, so neither the agreement nor the over-read can drift unseen.
    assert 0.99 < min(ratios) < 1.01, min(ratios)
    assert 1.13 < max(ratios) < 1.15, max(ratios)


def test_the_two_channel_distances_are_not_measured_from_the_same_place(en_channels) -> None:
    """The trap in carrying both: one is from the web's outer face and the other from its
    centre, so a reader who treats them as one datum is wrong by half a web thickness --
    7 mm on a UPN 400, which is 26% of its centroid offset. Each citation states its own
    datum, and this pins that they differ."""
    channel = en_channels.get("UPN 400")
    citations = channel.citations()
    assert "from the web face" in citations["centroid_offset"].condition
    assert "from the CENTRE of the web" in citations["shear_centre_offset"].condition
    web = channel.web_thickness.quantity.to("mm").magnitude
    assert web / 2 / channel.centroid_offset.quantity.to("mm").magnitude > 0.25
