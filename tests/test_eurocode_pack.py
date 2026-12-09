"""The Eurocode beam screen, against the JRC report's IPE 400 and the bundled profiles."""

from __future__ import annotations

from math import sqrt

import pytest
from pydantic import ValidationError

from anvilate.analysis.en1993_classification import (
    PartStress,
    SectionClass,
    rolled_i_section_class,
)
from anvilate.packs.eurocode import (
    EurocodeBeam,
    EurocodeColumn,
    EurocodeHollowSection,
    _plastic_modulus,
    screen_eurocode_beam,
    screen_eurocode_column,
    screen_eurocode_hollow_section,
)
from anvilate.scorecard import CheckStatus
from anvilate.standards.profiles import default_profile_table
from anvilate.units import Quantity

Q = Quantity.parse

_BEAM = {
    "name": "B1",
    "profile": "IPE 400",
    "yield_strength": Q("355 MPa"),
    "design_moment": Q("120 kN*m"),
    "design_shear": Q("150 kN"),
    "shear_area": Q("42.69 cm^2"),
    "critical_moment": Q("164.7 kN*m"),
}


def _screen(**changes):
    card = screen_eurocode_beam(EurocodeBeam(**{**_BEAM, **changes}))
    return card, {entry.name.removeprefix("B1 "): entry for entry in card.entries}


def _resistance(entry) -> float:
    """The design resistance an entry was judged against, in its own unit."""
    return entry.derivation.inputs[0].value.magnitude


# --- The section ------------------------------------------------------------------------


def test_the_plastic_modulus_includes_the_root_fillets():
    """The JRC report prints 1307 cm³ for the IPE 400.

    Without the fillets the IPE 400 comes out at 1238 cm³, 5% low.
    """
    ipe = default_profile_table().get("IPE 400")
    assert round(_plastic_modulus(ipe).to("cm**3").magnitude) == 1307
    for designation in default_profile_table().designations():
        profile = default_profile_table().get(designation)
        shape = _plastic_modulus(profile).magnitude / profile.section().section_modulus.magnitude
        # Shape factor W_pl/W_el: ~1.10-1.15 for the slender sections, up to 1.24 for the
        # stockiest HEM (HEM 100, flanges 20 mm on a 120 mm depth). Below 1.08 would mean the
        # fillets were dropped; above 1.25 would mean they were double-counted.
        assert 1.08 < shape < 1.25, (designation, shape)


def test_no_bundled_profile_is_class_4_up_to_the_steel_limit():
    """The screen has no effective-modulus branch because nothing it accepts needs one."""
    classes = {}
    for grade in (235, 275, 355, 420, 460):
        for designation in default_profile_table().designations():
            p = default_profile_table().get(designation)
            section, _, _ = rolled_i_section_class(
                height=p.depth.quantity,
                width=p.flange_width.quantity,
                web_thickness=p.web_thickness.quantity,
                flange_thickness=p.flange_thickness.quantity,
                root_radius=p.root_radius.quantity,
                yield_strength=Quantity(magnitude=grade, unit="MPa"),
                stress=PartStress.BENDING,
            )
            classes.setdefault((grade, int(section)), []).append(designation)
    assert not [key for key in classes if key[1] == 4]
    assert classes[(355, 3)] == ["HEA 260", "HEA 280", "HEA 300"]


# --- The checks -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("critical", "slenderness", "published"),
    [("164.7 kN*m", "1.679", 129.9), ("1778.8 kN*m", "0.511", 412.9)],
)
def test_the_reports_ipe_400_beam_replays_from_its_designation(critical, slenderness, published):
    """JRC §1.3.4.2. The report rounds χ_LT to two decimals, so M_b,Rd is within 2%."""
    _, entries = _screen(critical_moment=Q(critical))
    entry = entries["lateral-torsional buckling"]
    assert _resistance(entry) == pytest.approx(published, rel=0.02)
    assert f"curve b, slenderness {slenderness}" in entry.detail
    assert entry.safety_factor == pytest.approx(_resistance(entry) / 120.0, rel=1e-12)


def test_every_entry_cites_its_clause_with_the_edition():
    card, _ = _screen()
    assert [entry.name for entry in card.entries] == [
        "B1 section class",
        "B1 shear",
        "B1 bending",
        "B1 lateral-torsional buckling",
    ]
    assert all(entry.reference.startswith("EN 1993-1-1:2005 ") for entry in card.entries)
    assert card.status is CheckStatus.PASS


def test_shear_is_the_declared_area_at_the_von_mises_yield():
    _, entries = _screen()
    assert _resistance(entries["shear"]) == pytest.approx(4269 * 355 / sqrt(3) / 1e3, rel=1e-9)


def test_an_omitted_shear_area_is_derived_from_the_profile():
    """Dropping ``shear_area`` reads A_v = 42.69 cm² off the IPE 400 by §6.2.6(3)."""
    without = {k: v for k, v in _BEAM.items() if k != "shear_area"}
    beam = EurocodeBeam(**without)
    assert beam.shear_area is None
    assert beam._shear_area().to("cm**2").magnitude == pytest.approx(42.69, abs=5e-3)
    derived = screen_eurocode_beam(beam)
    entries = {e.name.removeprefix("B1 "): e for e in derived.entries}
    assert _resistance(entries["shear"]) == pytest.approx(4269 * 355 / sqrt(3) / 1e3, rel=1e-3)


def test_high_shear_reduces_the_plastic_moment():
    """Eq. 1.54 worked by hand at V_Ed = 700 kN on the IPE 400."""
    _, entries = _screen(design_shear=Q("700 kN"))
    v_pl = 4269 * 355 / sqrt(3) / 1e3
    rho = (2 * 700 / v_pl - 1) ** 2
    web = (400 - 2 * 13.5) * 8.6
    w_pl = _plastic_modulus(default_profile_table().get("IPE 400")).magnitude
    expected = (w_pl - rho * web**2 / (4 * 8.6)) * 355 / 1e6
    assert _resistance(entries["bending"]) == pytest.approx(expected, rel=1e-9)
    assert expected < 0.95 * w_pl * 355 / 1e6
    # Half of V_pl,Rd is the threshold: at 400 kN, below it, nothing is taken off.
    _, low = _screen(design_shear=Q("400 kN"))
    assert _resistance(low["bending"]) == pytest.approx(w_pl * 355 / 1e6, rel=1e-9)


def test_a_failed_shear_check_fails_bending_too():
    card, entries = _screen(design_shear=Q("900 kN"))
    assert entries["shear"].status is CheckStatus.FAIL
    assert entries["bending"].status is CheckStatus.FAIL
    assert card.status is CheckStatus.FAIL


def test_a_class_3_section_bends_on_its_elastic_modulus():
    """HEA 300 in S355. W_pl would report about 10% more moment than it can reach."""
    changes = {"profile": "HEA 300", "shear_area": Q("37.28 cm^2")}
    _, entries = _screen(**changes)
    section = default_profile_table().get("HEA 300").section()
    elastic = section.section_modulus.to("mm**3").magnitude * 355 / 1e6
    assert "is class 3" in entries["section class"].detail
    assert _resistance(entries["bending"]) == pytest.approx(elastic, rel=1e-9)
    # Above half V_pl,Rd the reduction needed is not one this pack carries.
    card, high = _screen(**changes, design_shear=Q("500 kN"))
    assert high["bending"].status is CheckStatus.NOT_EVALUATED
    assert high["bending"].needs[0].declaration == "element_params.design_shear"
    assert card.status is not CheckStatus.PASS


def test_the_section_class_entry_records_the_profile_tables_source_and_version():
    """The card says where the geometry came from and at what bundle version.

    Task 1.4: a resolved profile's dimensions are a fact read from a bundled table, so the
    card that screens on them records that table's source tabulation and its version — not
    only the designation, which says nothing about where its five dimensions were read.
    """
    _, entries = _screen()
    detail = entries["section class"].detail
    table = default_profile_table()
    assert table.source_note() is not None and table.source_note() in detail
    assert "EN 10365" in detail and f"v{table.version}" in detail


def test_a_moment_over_the_resistance_fails():
    card, entries = _screen(design_moment=Q("140 kN*m"))
    assert entries["bending"].status is CheckStatus.PASS
    assert entries["lateral-torsional buckling"].status is CheckStatus.FAIL
    assert card.status is CheckStatus.FAIL


def test_the_published_example_screens_through_the_front_door():
    """`screen_spec` gives each check a stable id from its registered limit state.

    Calling the screen directly never reaches that step. The section class entry once had no
    limit state, so every `eurocode_beam` spec crashed while the tests above passed.
    """
    from anvilate.patterns import describe_part
    from anvilate.screening import screen_spec
    from anvilate.spec import parse_spec

    (part,) = describe_part("eurocode_beam")
    card = screen_spec(parse_spec(dict(part.example)))
    checks = {e.name: e.check_id for e in card.entries if e.name.startswith("B1 ")}
    assert len(checks) == 4 and all(checks.values()), checks


# --- The steel: a grade or a declared yield -------------------------------------------------


def test_a_grade_reads_the_yield_from_table_3_1_and_matches_a_declared_yield():
    """`grade="S355"` reads f_y at the profile's flange thickness, so the verdicts are the same
    as declaring the yield (355 MPa) directly, and the card says where f_y came from."""
    declared = {k: v for k, v in _BEAM.items() if k != "yield_strength"}
    card = screen_eurocode_beam(EurocodeBeam(**declared, grade="S355"))
    entries = {e.name.removeprefix("B1 "): e for e in card.entries}
    assert "read for S355 at the 13.5 mm flange" in entries["section class"].detail
    by_yield, _ = _screen()  # yield_strength = 355 MPa
    assert [(e.name, e.status, e.safety_factor) for e in card.entries] == [
        (e.name, e.status, e.safety_factor) for e in by_yield.entries
    ]


def test_the_steel_is_declared_exactly_once():
    declared = {k: v for k, v in _BEAM.items() if k != "yield_strength"}
    with pytest.raises(
        ValidationError, match="whose f_y is read at the profile's"
    ):  # neither yield_strength nor grade
        EurocodeBeam(**declared)
    with pytest.raises(ValidationError, match="whose f_y is read at the profile's"):  # both
        EurocodeBeam(**_BEAM, grade="S355")
    with pytest.raises(
        ValidationError, match="no record for steel grade"
    ):  # a grade the table does not hold
        EurocodeBeam(**declared, grade="S999")


# --- The declarations -------------------------------------------------------------------


def test_a_beam_with_no_critical_moment_is_not_evaluated_and_does_not_pass():
    card, entries = _screen(critical_moment=None)
    entry = entries["lateral-torsional buckling"]
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert entry.needs[0].declaration == "element_params.critical_moment"
    assert "continuously_restrained" in entry.detail
    assert card.status is not CheckStatus.PASS


def test_a_continuously_restrained_beam_has_no_lateral_torsional_entry():
    card, entries = _screen(critical_moment=None, continuously_restrained=True)
    assert "lateral-torsional buckling" not in entries
    assert card.status is CheckStatus.PASS


def test_the_card_says_whose_partial_factors_it_used():
    _, recommended = _screen()
    for check, symbol in (
        ("shear", "gamma_M0"),
        ("bending", "gamma_M0"),
        ("lateral-torsional buckling", "gamma_M1"),
    ):
        assert f"{symbol} = 1, EN 1993-1-1's recommended value" in recommended[check].detail

    _, national = _screen(gamma_m1=1.1, annex_source="Example National Annex NA.2.15")
    overridden = national["lateral-torsional buckling"]
    assert "gamma_M1 = 1.1, user-supplied: Example National Annex NA.2.15" in overridden.detail
    # Only the factor that was overridden moves, and only where it applies.
    assert "recommended value" in national["bending"].detail
    assert _resistance(overridden) == pytest.approx(
        _resistance(recommended["lateral-torsional buckling"]) / 1.1, rel=1e-12
    )
    assert _resistance(national["bending"]) == _resistance(recommended["bending"])

    _, m0 = _screen(gamma_m0=1.1, annex_source="Example National Annex NA.2.15")
    for check in ("shear", "bending"):
        assert _resistance(m0[check]) == pytest.approx(
            _resistance(recommended[check]) / 1.1, rel=1e-12
        )


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"profile": "IPE 401"}, "did you mean IPE 400"),
        ({"yield_strength": Q("460.1 MPa")}, "up to S460"),
        ({"gamma_m0": 1.1}, "annex_source must cite"),
        ({"annex_source": "NA.2.15"}, "would have no effect"),
        ({"gamma_m0": 0.99, "annex_source": "NA.2.15"}, "at least 1"),
        ({"gamma_m1": float("nan"), "annex_source": "NA.2.15"}, "gamma_m1 must be a finite"),
        ({"continuously_restrained": True}, "contradict each other"),
        ({"design_moment": Q("120 kN")}, "design_moment must be"),
        ({"shear_area": Q("42 mm")}, "shear_area must be"),
        ({"design_shear": Q("0 kN")}, "design_shear"),
        ({"critical_moment": Q("-1 kN*m")}, "critical_moment"),
    ],
)
def test_a_declaration_the_screen_cannot_use_is_refused(changes, said):
    with pytest.raises(ValidationError, match=said):
        EurocodeBeam(**{**_BEAM, **changes})


def test_a_yield_strength_at_the_limit_is_accepted():
    _, entries = _screen(yield_strength=Q("460 MPa"))
    assert entries["section class"].status is CheckStatus.PASS


# --- The hollow-section screen --------------------------------------------------------------

# eurocodeapplied's published S235, γ_M0 = 1.0 design resistances: (V_pl,Rd kN, M_c,Rd kN·m).
_CHS_PUBLISHED_S235 = {
    "CHS 219.1 / 16": (881.79, 155.42),
    "CHS 457 / 16": (1914.68, 731.57),
}


def _hollow(**changes):
    base = {
        "name": "H1",
        "profile": "CHS 219.1 / 16",
        "yield_strength": Q("235 MPa"),
        "design_moment": Q("20 kN*m"),
        "design_shear": Q("50 kN"),
    }
    card = screen_eurocode_hollow_section(EurocodeHollowSection(**{**base, **changes}))
    return card, {e.name.removeprefix("H1 "): e for e in card.entries}


def test_a_circular_hollow_section_screens_to_its_published_resistances():
    for designation, (v_pub, m_pub) in _CHS_PUBLISHED_S235.items():
        _, entries = _hollow(profile=designation)
        assert _resistance(entries["shear"]) == pytest.approx(v_pub, rel=5e-3)
        assert _resistance(entries["bending"]) == pytest.approx(m_pub, rel=5e-3)


def test_a_square_and_a_rectangular_hollow_section_screen_on_the_plastic_modulus():
    for designation in ("SHS 200 / 6.3", "RHS 200x100 / 8"):
        card, entries = _hollow(profile=designation, grade="S355", yield_strength=None)
        assert set(entries) == {"section class", "shear", "bending"}
        assert card.status is CheckStatus.PASS
        assert "box" in entries["section class"].detail


def test_a_slender_tube_is_class_4_and_is_not_evaluated():
    """CHS 914 / 8 is class 4 (d/t past 90ε²): an effective section this pack does not carry."""
    card, entries = _hollow(profile="CHS 914 / 8")
    assert set(entries) == {"section class"}
    assert entries["section class"].status is CheckStatus.NOT_EVALUATED


def test_a_closed_section_has_no_lateral_torsional_entry():
    _, entries = _hollow()
    assert not any("lateral" in name for name in entries)


def test_a_shear_over_half_the_resistance_leaves_bending_unevaluated():
    card, entries = _hollow(design_shear=Q("700 kN"))  # between 0.5 V_pl and V_pl
    assert entries["shear"].status is CheckStatus.PASS
    assert entries["bending"].status is CheckStatus.NOT_EVALUATED
    assert entries["bending"].needs


def test_a_shear_over_the_resistance_fails_bending_too():
    card, entries = _hollow(design_shear=Q("1300 kN"))
    assert entries["shear"].status is CheckStatus.FAIL
    assert entries["bending"].status is CheckStatus.FAIL


def test_a_grade_reads_the_hollow_yield_at_the_wall_thickness():
    card, entries = _hollow(profile="CHS 219.1 / 16", grade="S355", yield_strength=None)
    assert "read for S355 at the 16 mm wall" in entries["section class"].detail


def test_the_hollow_steel_is_declared_exactly_once():
    with pytest.raises(ValidationError, match="declare the steel exactly once"):
        EurocodeHollowSection(
            name="H1",
            profile="CHS 219.1 / 16",
            design_moment=Q("20 kN*m"),
            design_shear=Q("50 kN"),
        )


def test_an_unknown_hollow_profile_is_refused():
    with pytest.raises(ValidationError, match="not a bundled EN 10210 hollow section"):
        EurocodeHollowSection(
            name="H1",
            profile="CHS 999 / 9",
            yield_strength=Q("235 MPa"),
            design_moment=Q("20 kN*m"),
            design_shear=Q("50 kN"),
        )


def test_the_published_hollow_example_screens_through_the_front_door():
    from anvilate.patterns import describe_part
    from anvilate.screening import screen_spec
    from anvilate.spec import parse_spec

    (part,) = describe_part("eurocode_hollow_section")
    card = screen_spec(parse_spec(dict(part.example)))
    checks = {e.name: e.check_id for e in card.entries if e.name.startswith("H1 ")}
    assert len(checks) == 3 and all(checks.values()), checks


# --- The column screen (compression + flexural buckling) ------------------------------------


def _column(**changes):
    base = {
        "name": "C1",
        "profile": "HEB 340",
        "yield_strength": Q("355 MPa"),
        "design_axial": Q("1000 kN"),
        "buckling_length_major": Q("4.315 m"),
        "buckling_length_minor": Q("4.315 m"),
    }
    card = screen_eurocode_column(EurocodeColumn(**{**base, **changes}))
    return card, {e.name.removeprefix("C1 "): e for e in card.entries}


def test_a_column_reproduces_the_jrc_report_minor_axis_buckling():
    """JRC report worked HEB 340: curve c, slenderness 0.75, chi 0.69 about z-z.

    The buckling resistance is chi times the cross-section compression resistance, so their
    ratio is chi, which the report prints as 0.69."""
    _, entries = _column()
    chi_z = _resistance(entries["minor-axis (z-z) buckling"]) / _resistance(entries["compression"])
    assert chi_z == pytest.approx(0.69, abs=5e-3)
    assert "curve c" in entries["minor-axis (z-z) buckling"].detail
    # The cross-section squash load N_c,Rd = A·f_y: HEB 340 is 170.9 cm2 at 355 MPa = 6067 kN.
    assert _resistance(entries["compression"]) == pytest.approx(170.9e2 * 355 / 1e3, rel=1e-3)


def test_the_major_axis_buckles_less_than_the_minor():
    """The strong axis is stiffer and takes a straighter curve, so it is never the governing
    buckling check at equal lengths."""
    _, entries = _column()
    assert _resistance(entries["major-axis (y-y) buckling"]) > _resistance(
        entries["minor-axis (z-z) buckling"]
    )
    assert "curve b" in entries["major-axis (y-y) buckling"].detail


def test_a_longer_column_fails_buckling():
    card, entries = _column(design_axial=Q("4500 kN"), buckling_length_minor=Q("8 m"))
    assert entries["minor-axis (z-z) buckling"].status is CheckStatus.FAIL
    assert card.status is CheckStatus.FAIL


def test_a_column_grade_reads_the_yield_at_the_flange():
    card, entries = _column(grade="S355", yield_strength=None)
    assert "read for S355 at the 21.5 mm flange" in entries["section class"].detail


def test_the_column_steel_is_declared_exactly_once():
    with pytest.raises(ValidationError, match="declare the steel exactly once"):
        EurocodeColumn(
            name="C1",
            profile="HEB 340",
            design_axial=Q("1000 kN"),
            buckling_length_major=Q("4 m"),
            buckling_length_minor=Q("4 m"),
        )


def test_a_column_annex_override_needs_a_source():
    with pytest.raises(ValidationError, match="annex_source must cite"):
        EurocodeColumn(
            name="C1",
            profile="HEB 340",
            yield_strength=Q("355 MPa"),
            design_axial=Q("1000 kN"),
            buckling_length_major=Q("4 m"),
            buckling_length_minor=Q("4 m"),
            gamma_m1=1.1,
        )


def test_an_unknown_column_profile_is_refused():
    with pytest.raises(ValidationError, match="not a bundled IPE, HEA, HEB, HEM, UB or UC"):
        EurocodeColumn(
            name="C1",
            profile="HEB 999",
            yield_strength=Q("355 MPa"),
            design_axial=Q("1000 kN"),
            buckling_length_major=Q("4 m"),
            buckling_length_minor=Q("4 m"),
        )


def test_the_published_column_example_screens_through_the_front_door():
    from anvilate.patterns import describe_part
    from anvilate.screening import screen_spec
    from anvilate.spec import parse_spec

    (part,) = describe_part("eurocode_column")
    card = screen_spec(parse_spec(dict(part.example)))
    checks = {e.name: e.check_id for e in card.entries if e.name.startswith("C1 ")}
    assert len(checks) == 4 and all(checks.values()), checks


# --- The column as a beam-column (axial + major-axis bending, §6.3.3) ------------------------


def _beam_column(**changes):
    base = {
        "name": "BC",
        "profile": "HEB 340",
        "yield_strength": Q("355 MPa"),
        "design_axial": Q("1000 kN"),
        "design_major_moment": Q("200 kN*m"),
        "buckling_length_major": Q("6 m"),
        "buckling_length_minor": Q("4 m"),
        "critical_moment": Q("800 kN*m"),
        "c_my": 0.6,
        "c_mlt": 0.8,
    }
    card = screen_eurocode_column(EurocodeColumn(**{**base, **changes}))
    return card, {e.name.removeprefix("BC "): e for e in card.entries}


def test_a_beam_column_screens_to_the_6_3_3_interaction():
    card, entries = _beam_column()
    assert set(entries) == {
        "section class",
        "beam-column Eq 6.61 (major (y-y))",
        "beam-column Eq 6.62 (minor (z-z))",
    }
    assert card.status is CheckStatus.PASS
    # The minor axis is weaker, so Eq 6.62 governs (lower safety factor).
    assert (
        entries["beam-column Eq 6.62 (minor (z-z))"].safety_factor
        < entries["beam-column Eq 6.61 (major (y-y))"].safety_factor
    )


def test_the_beam_column_utilisations_are_the_analysis_functions_wired_up():
    """The screen must pass the right pieces to §6.3.3's functions. Rebuild the chain here
    from the profile and assert the screen's utilisations match beam_column_utilisations."""
    from anvilate.analysis.en1993_buckling import (
        buckling_reduction_factor,
        lateral_torsional_curve,
        lateral_torsional_slenderness,
        reference_slenderness,
        rolled_i_flexural_buckling_curve,
    )
    from anvilate.analysis.en1993_interaction import (
        InteractionMethod,
        TorsionalSusceptibility,
        axial_utilisation,
        beam_column_utilisations,
        interaction_factor_kyy,
        interaction_factor_kzy,
    )
    from anvilate.packs.eurocode import _STEEL_E, _plastic_modulus

    profile = default_profile_table().get("HEB 340")
    section = profile.section()
    fy = Q("355 MPa")
    h, b, tf = (
        profile.depth.quantity,
        profile.flange_width.quantity,
        profile.flange_thickness.quantity,
    )
    lam1 = reference_slenderness(elastic_modulus=_STEEL_E, yield_strength=fy)

    def chi(length, radius, minor):
        slen = (length.to("mm").magnitude / radius.to("mm").magnitude) / lam1
        curve = rolled_i_flexural_buckling_curve(
            height=h, width=b, flange_thickness=tf, minor_axis=minor, yield_strength=fy
        )
        return slen, buckling_reduction_factor(slenderness=slen, curve=curve)

    slen_y, chi_y = chi(Q("6 m"), section.radius_of_gyration, False)
    slen_z, chi_z = chi(Q("4 m"), section.radius_of_gyration_transverse, True)
    modulus = _plastic_modulus(profile)  # HEB 340 is class 1
    n_rk = Q(f"{section.area.to('mm^2').magnitude * 355} N")
    m_y_rk = Q(f"{modulus.to('mm^3').magnitude * 355} N*mm")
    chi_lt = buckling_reduction_factor(
        slenderness=lateral_torsional_slenderness(
            section_modulus=modulus, yield_strength=fy, critical_moment=Q("800 kN*m")
        ),
        curve=lateral_torsional_curve(height=h, width=b, rolled=True),
    )

    def n(reduction):
        return axial_utilisation(
            axial_force=Q("1000 kN"),
            reduction=reduction,
            characteristic_axial_resistance=n_rk,
            partial_factor_m1=1.0,
        )

    n_y, n_z = n(chi_y), n(chi_z)
    k_yy = interaction_factor_kyy(
        moment_factor=0.6,
        slenderness=slen_y,
        axial_term=n_y,
        section_class=SectionClass.CLASS_1,
        method=InteractionMethod.METHOD_2,
    )
    k_zy = interaction_factor_kzy(
        moment_factor_lt=0.8,
        slenderness=slen_z,
        axial_term=n_z,
        section_class=SectionClass.CLASS_1,
        susceptibility=TorsionalSusceptibility.SUSCEPTIBLE,
        method=InteractionMethod.METHOD_2,
    )
    about_y, about_z = beam_column_utilisations(
        axial_term_y=n_y, axial_term_z=n_z, major_moment=Q("200 kN*m"),
        characteristic_major_moment=m_y_rk, lateral_torsional_reduction=chi_lt,
        partial_factor_m1=1.0, factor_kyy=k_yy, factor_kzy=k_zy)  # fmt: skip

    _, entries = _beam_column()
    assert entries["beam-column Eq 6.61 (major (y-y))"].safety_factor == pytest.approx(
        1.0 / about_y, rel=1e-9
    )
    assert entries["beam-column Eq 6.62 (minor (z-z))"].safety_factor == pytest.approx(
        1.0 / about_z, rel=1e-9
    )


def test_a_minor_moment_screens_the_member_biaxially():
    """design_minor_moment adds the M_z term to both entries, named in their detail."""
    card, entries = _beam_column(design_minor_moment=Q("40 kN*m"), c_mz=0.6)
    assert set(entries) == {
        "section class",
        "beam-column Eq 6.61 (major (y-y))",
        "beam-column Eq 6.62 (minor (z-z))",
    }
    assert "k_yz" in entries["beam-column Eq 6.61 (major (y-y))"].detail
    assert "k_zz" in entries["beam-column Eq 6.62 (minor (z-z))"].detail
    assert "M_z,Rk" in entries["beam-column Eq 6.61 (major (y-y))"].detail


def test_a_bigger_minor_moment_uses_more_of_the_member():
    """A larger M_z lowers the safety factor on both inequalities — it enters each."""
    _, small = _beam_column(design_minor_moment=Q("20 kN*m"), c_mz=0.6)
    _, large = _beam_column(design_minor_moment=Q("80 kN*m"), c_mz=0.6)
    for equation in ("6.61 (major (y-y))", "6.62 (minor (z-z))"):
        name = f"beam-column Eq {equation}"
        assert large[name].safety_factor < small[name].safety_factor


def test_the_biaxial_utilisations_are_the_analysis_functions_wired_up():
    """Rebuild the biaxial chain — including k_zz, k_yz and M_z,Rk — and match the screen."""
    from anvilate.analysis.en1993_buckling import (
        buckling_reduction_factor,
        lateral_torsional_curve,
        lateral_torsional_slenderness,
        reference_slenderness,
        rolled_i_flexural_buckling_curve,
    )
    from anvilate.analysis.en1993_interaction import (
        InteractionMethod,
        TorsionalSusceptibility,
        axial_utilisation,
        beam_column_utilisations,
        interaction_factor_kyy,
        interaction_factor_kyz,
        interaction_factor_kzy,
        interaction_factor_kzz,
    )
    from anvilate.packs.eurocode import _STEEL_E, _plastic_modulus, _plastic_modulus_minor

    profile = default_profile_table().get("HEB 340")
    section = profile.section()
    fy = Q("355 MPa")
    h, b, tf = (
        profile.depth.quantity,
        profile.flange_width.quantity,
        profile.flange_thickness.quantity,
    )
    lam1 = reference_slenderness(elastic_modulus=_STEEL_E, yield_strength=fy)

    def chi(length, radius, minor):
        slen = (length.to("mm").magnitude / radius.to("mm").magnitude) / lam1
        curve = rolled_i_flexural_buckling_curve(
            height=h, width=b, flange_thickness=tf, minor_axis=minor, yield_strength=fy
        )
        return slen, buckling_reduction_factor(slenderness=slen, curve=curve)

    slen_y, chi_y = chi(Q("6 m"), section.radius_of_gyration, False)
    slen_z, chi_z = chi(Q("4 m"), section.radius_of_gyration_transverse, True)
    modulus = _plastic_modulus(profile)
    n_rk = Q(f"{section.area.to('mm^2').magnitude * 355} N")
    m_y_rk = Q(f"{modulus.to('mm^3').magnitude * 355} N*mm")
    m_z_rk = Q(f"{_plastic_modulus_minor(profile).to('mm^3').magnitude * 355} N*mm")
    chi_lt = buckling_reduction_factor(
        slenderness=lateral_torsional_slenderness(
            section_modulus=modulus, yield_strength=fy, critical_moment=Q("800 kN*m")
        ),
        curve=lateral_torsional_curve(height=h, width=b, rolled=True),
    )

    def n(reduction):
        return axial_utilisation(
            axial_force=Q("1000 kN"),
            reduction=reduction,
            characteristic_axial_resistance=n_rk,
            partial_factor_m1=1.0,
        )

    n_y, n_z = n(chi_y), n(chi_z)
    m2, cls = InteractionMethod.METHOD_2, SectionClass.CLASS_1
    k_yy = interaction_factor_kyy(
        moment_factor=0.6, slenderness=slen_y, axial_term=n_y, section_class=cls, method=m2
    )
    k_zy = interaction_factor_kzy(
        moment_factor_lt=0.8, slenderness=slen_z, axial_term=n_z, section_class=cls,
        susceptibility=TorsionalSusceptibility.SUSCEPTIBLE, method=m2,
    )  # fmt: skip
    k_zz = interaction_factor_kzz(
        moment_factor=0.6, slenderness=slen_z, axial_term=n_z, section_class=cls, method=m2
    )
    k_yz = interaction_factor_kyz(factor_kzz=k_zz, section_class=cls, method=m2)
    about_y, about_z = beam_column_utilisations(
        axial_term_y=n_y, axial_term_z=n_z, major_moment=Q("200 kN*m"),
        characteristic_major_moment=m_y_rk, lateral_torsional_reduction=chi_lt,
        partial_factor_m1=1.0, factor_kyy=k_yy, factor_kzy=k_zy,
        minor_moment=Q("40 kN*m"), characteristic_minor_moment=m_z_rk,
        factor_kyz=k_yz, factor_kzz=k_zz)  # fmt: skip

    _, entries = _beam_column(design_minor_moment=Q("40 kN*m"), c_mz=0.6)
    assert entries["beam-column Eq 6.61 (major (y-y))"].safety_factor == pytest.approx(
        1.0 / about_y, rel=1e-9
    )
    assert entries["beam-column Eq 6.62 (minor (z-z))"].safety_factor == pytest.approx(
        1.0 / about_z, rel=1e-9
    )


def test_a_minor_moment_needs_its_factor_and_a_major_moment():
    """c_mz is required with design_minor_moment, and a minor moment needs a major one."""
    base = {
        "name": "C", "profile": "HEB 340", "yield_strength": Q("355 MPa"),
        "design_axial": Q("1000 kN"), "buckling_length_major": Q("6 m"),
        "buckling_length_minor": Q("4 m"),
        "design_major_moment": Q("200 kN*m"), "critical_moment": Q("800 kN*m"),
        "c_my": 0.6, "c_mlt": 0.8,
    }  # fmt: skip
    with pytest.raises(ValidationError, match="c_mz must be given"):
        EurocodeColumn(**base, design_minor_moment=Q("40 kN*m"))
    with pytest.raises(ValidationError, match="no design_minor_moment"):
        EurocodeColumn(**base, c_mz=0.6)
    major_only = ("design_major_moment", "critical_moment", "c_my", "c_mlt")
    strut = {k: v for k, v in base.items() if k not in major_only}
    with pytest.raises(ValidationError, match="no design_major_moment"):
        EurocodeColumn(**strut, design_minor_moment=Q("40 kN*m"), c_mz=0.6)


def test_a_bigger_moment_uses_more_of_the_member():
    _, small = _beam_column(design_major_moment=Q("100 kN*m"))
    _, large = _beam_column(design_major_moment=Q("300 kN*m"))
    assert (
        large["beam-column Eq 6.61 (major (y-y))"].safety_factor
        < small["beam-column Eq 6.61 (major (y-y))"].safety_factor
    )


def test_a_slender_web_beam_column_is_classified_under_its_combined_stress():
    """IPE 360 is class 4 in pure compression (slender web), but a beam-column's web carries
    bending-and-compression, which relieves it — here to class 1, so the member screens.

    SCI's and the JRC's worked IPE beam-columns rest on exactly this: the pure-compression
    class 4 would wrongly stop a member that is class 1 or 2 with a moment on it.
    """
    card, entries = _beam_column(
        profile="IPE 360", design_axial=Q("280 kN"),
        design_major_moment=Q("220 kN*m"), critical_moment=Q("600 kN*m"),
    )  # fmt: skip
    assert set(entries) == {
        "section class",
        "beam-column Eq 6.61 (major (y-y))",
        "beam-column Eq 6.62 (minor (z-z))",
    }
    assert entries["section class"].status is CheckStatus.PASS
    assert "class 1" in entries["section class"].detail
    assert "bending and compression" in entries["section class"].detail
    # The same section as a pure strut still sees uniform compression and is class 4.
    strut = EurocodeColumn(
        name="S",
        profile="IPE 360",
        yield_strength=Q("355 MPa"),
        design_axial=Q("280 kN"),
        buckling_length_major=Q("5 m"),
        buckling_length_minor=Q("3 m"),
    )
    strut_entries = {e.name.removeprefix("S "): e for e in screen_eurocode_column(strut).entries}
    assert strut_entries["section class"].status is CheckStatus.NOT_EVALUATED


def test_a_class_3_beam_column_screens_on_the_elastic_modulus():
    """A heavier axial load leaves IPE 360's combined-stress web class 3. §6.3.3's interaction
    factors now carry class 3 (Annex B's elastic column), so the member screens: M_y,Rk is
    taken on the elastic modulus W_el, and both inequalities are evaluated rather than the
    section class alone being reported."""
    card, entries = _beam_column(
        profile="IPE 360", design_axial=Q("1000 kN"),
        design_major_moment=Q("200 kN*m"), critical_moment=Q("600 kN*m"),
    )  # fmt: skip
    assert set(entries) == {
        "section class",
        "beam-column Eq 6.61 (major (y-y))",
        "beam-column Eq 6.62 (minor (z-z))",
    }
    assert entries["section class"].status is CheckStatus.PASS
    assert "class 3" in entries["section class"].detail
    assert "W_el" in entries["beam-column Eq 6.61 (major (y-y))"].detail


def test_a_stocky_beam_column_is_not_evaluated_rather_than_crashing():
    """k_zy has no printed expression below λ̄_z = 0.4 (Table B.2 branches there). A short
    beam-column reaches that slenderness, so the screen reports its interaction not evaluated
    instead of raising the interaction module's refusal out of the screen."""
    card, entries = _beam_column(
        profile="HEB 340", design_axial=Q("1000 kN"), design_major_moment=Q("100 kN*m"),
        buckling_length_major=Q("1.5 m"), buckling_length_minor=Q("1.5 m"),
        critical_moment=Q("2000 kN*m"), c_my=0.9, c_mlt=0.9,
    )  # fmt: skip
    assert entries["section class"].status is CheckStatus.PASS
    eq_62 = entries["beam-column Eq 6.62 (minor (z-z))"]
    assert eq_62.status is CheckStatus.NOT_EVALUATED
    assert "0.4" in eq_62.detail
    assert entries["beam-column Eq 6.61 (major (y-y))"].status is CheckStatus.NOT_EVALUATED


def test_an_overloaded_beam_column_is_not_evaluated_rather_than_crashing():
    """When the axial load is far past the member's minor-axis buckling resistance, Table B.2's
    k_zy comes out negative, which beam_column_utilisations refuses. The screen reports both
    inequalities not evaluated (the member fails §6.3.1, which §6.3.3 presupposes) rather than
    raising that refusal out of the screen."""
    card, entries = _beam_column(
        profile="IPE 200", design_axial=Q("1000 kN"), design_major_moment=Q("20 kN*m"),
        buckling_length_major=Q("12 m"), buckling_length_minor=Q("12 m"),
        critical_moment=Q("300 kN*m"), c_my=0.9, c_mlt=0.9,
    )  # fmt: skip
    assert entries["section class"].status is CheckStatus.PASS
    eq_62 = entries["beam-column Eq 6.62 (minor (z-z))"]
    assert eq_62.status is CheckStatus.NOT_EVALUATED
    assert "k_zy" in eq_62.detail
    assert entries["beam-column Eq 6.61 (major (y-y))"].status is CheckStatus.NOT_EVALUATED


def test_a_class_3_beam_column_with_a_minor_moment_is_not_evaluated():
    """k_zz and k_yz are carried for class 1 and 2 only, so a class 3 member with a minor-axis
    moment is reported not evaluated rather than raising from the interaction module."""
    card, entries = _beam_column(
        profile="IPE 360", design_axial=Q("1000 kN"),
        design_major_moment=Q("200 kN*m"), design_minor_moment=Q("10 kN*m"),
        critical_moment=Q("600 kN*m"), c_mz=0.6,
    )  # fmt: skip
    assert set(entries) == {"section class"}
    assert entries["section class"].status is CheckStatus.NOT_EVALUATED
    assert "class 3" in entries["section class"].detail
    assert "minor-axis" in entries["section class"].detail


def test_the_bending_inputs_are_declared_together_or_not_at_all():
    strut = {
        "name": "C1",
        "profile": "HEB 340",
        "yield_strength": Q("355 MPa"),
        "design_axial": Q("1000 kN"),
        "buckling_length_major": Q("4 m"),
        "buckling_length_minor": Q("4 m"),
    }
    with pytest.raises(ValidationError, match="must be given too"):
        EurocodeColumn(**strut, design_major_moment=Q("100 kN*m"))  # missing critical_moment/c_m
    with pytest.raises(ValidationError, match="no design_major_moment"):
        EurocodeColumn(**strut, critical_moment=Q("800 kN*m"))  # bending input, no moment
    with pytest.raises(ValidationError, match="c_my is an equivalent"):
        EurocodeColumn(**strut, design_major_moment=Q("100 kN*m"),
                       critical_moment=Q("800 kN*m"), c_my=1.5, c_mlt=0.8)  # fmt: skip


def test_the_published_beam_column_screens_through_the_front_door():
    """The §6.3.3 entries reach their limit states — add a moment to the bundled column
    example and screen it through screen_spec, which crashes if a check has no limit state."""
    import copy

    from anvilate.patterns import describe_part
    from anvilate.screening import screen_spec
    from anvilate.spec import parse_spec

    (part,) = describe_part("eurocode_column")
    spec = copy.deepcopy(dict(part.example))
    spec["element_params"].update(
        {
            "design_major_moment": {"magnitude": 200, "unit": "kN * m"},
            "critical_moment": {"magnitude": 800, "unit": "kN * m"},
            "c_my": 0.6,
            "c_mlt": 0.8,
        }
    )
    card = screen_spec(parse_spec(spec))
    checks = {e.name: e.check_id for e in card.entries if e.name.startswith("C1 ")}
    assert len(checks) == 3 and all(checks.values()), checks
    assert any("Eq 6.61" in name for name in checks)


def test_a_british_universal_beam_screens_like_any_other_rolled_i():
    """EN 10365 holds the British universal sections beside the continental ones and EN
    1993-1-1 screens them the same way, so a UB on a card is screened rather than refused.
    The shear resistance is read off the tabulated area, so this is also where the 2.2%
    the tabulated area protects would show up as capacity."""
    card = screen_eurocode_beam(
        EurocodeBeam(
            name="B1",
            profile="UB 457x191x82",
            grade="S355",
            design_moment=Q("300 kN*m"),
            design_shear=Q("250 kN"),
        )
    )
    checks = {entry.name.split(maxsplit=1)[1]: entry for entry in card.entries}
    assert checks["section class"].status is CheckStatus.PASS
    assert checks["bending"].status is CheckStatus.PASS
    assert checks["shear"].status is CheckStatus.PASS
    # The resistance says the section is the published one: S355 reads 355 MPa at a 16 mm
    # flange, and M_Rd / f_y is 1,841.6 cm3 against the datasheet's own W_pl.y of 1,842.
    resistance = checks["bending"].derivation.inputs[0]
    assert resistance.symbol == "M_Rd"
    plastic_modulus = resistance.value.to("N*mm").magnitude / 355.0
    assert plastic_modulus / 1e3 == pytest.approx(1842, rel=1e-3)


def test_a_british_universal_column_screens_like_any_other_rolled_i():
    card = screen_eurocode_column(
        EurocodeColumn(
            name="C1",
            profile="UC 254x254x73",
            grade="S275",
            design_axial=Q("900 kN"),
            buckling_length_major=Q("4 m"),
            buckling_length_minor=Q("4 m"),
        )
    )
    statuses = {entry.name.split(maxsplit=1)[1]: entry.status for entry in card.entries}
    assert statuses["section class"] is CheckStatus.PASS
    assert statuses["compression"] is CheckStatus.PASS
    assert statuses["major-axis (y-y) buckling"] is CheckStatus.PASS
    assert statuses["minor-axis (z-z) buckling"] is CheckStatus.PASS


def test_a_universal_size_with_no_tabulated_radius_is_refused_on_a_card():
    """The gap reaches the card as a refusal naming the lever, not as a section built on a
    guessed fillet."""
    with pytest.raises(ValidationError, match="root radius"):
        EurocodeBeam(
            name="B1",
            profile="UB 356x127x33",
            grade="S355",
            design_moment=Q("100 kN*m"),
            design_shear=Q("100 kN"),
        )
