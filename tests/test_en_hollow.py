"""EN 10210/10219 circular hollow sections: the bundled table, resolved from the designation."""

from __future__ import annotations

import pytest

from anvilate.analysis.en1993_classification import (
    PartStress,
    en1993_epsilon,
    rolled_box_section_class,
    tubular_section_class,
)
from anvilate.analysis.en1993_resistance import hollow_section_shear_area, shear_resistance
from anvilate.standards.profiles import (
    EnHollowTable,
    HollowProfile,
    UnknownProfileError,
    canonical_en_hollow_designation,
    default_en_hollow_table,
    resolve_profile,
)
from anvilate.units import Quantity

Q = Quantity.parse

# A mm², I 10⁶ mm⁴, as eurocodeapplied.com's EN 10210/10219 CHS table publishes them: one
# section of every outside diameter, read 2026-12-01. These are the tabulation's own derived
# values, not the dimensions under test — so a mistyped designation (a wrong D or t) throws
# the computed A or I off these. A circular annulus is exact closed form, within 0.25%.
_CHS_PUBLISHED = {
    "CHS 21.3 / 2.3": (137, 0.006286),
    "CHS 26.9 / 2.3": (178, 0.01356),
    "CHS 33.7 / 2.6": (254, 0.03093),
    "CHS 42.4 / 2.6": (325, 0.06464),
    "CHS 48.3 / 2.6": (373, 0.09777),
    "CHS 60.3 / 2.6": (471, 0.1965),
    "CHS 76.1 / 2.6": (600, 0.4059),
    "CHS 88.9 / 3.2": (862, 0.7921),
    "CHS 101.6 / 3.2": (989, 1.199),
    "CHS 114.3 / 3.2": (1117, 1.725),
    "CHS 139.7 / 3.6": (1539, 3.566),
    "CHS 168.3 / 4": (2065, 6.971),
    "CHS 177.8 / 5": (2714, 10.14),
    "CHS 193.7 / 5": (2964, 13.2),
    "CHS 219.1 / 5": (3363, 19.28),
    "CHS 244.5 / 5": (3762, 26.99),
    "CHS 273 / 5": (4210, 37.81),
    "CHS 323.9 / 5": (5009, 63.69),
    "CHS 355.6 / 6.3": (6913, 105.5),
    "CHS 406.4 / 6.3": (7919, 158.5),
    "CHS 457 / 6.3": (8920, 226.5),
    "CHS 508 / 6.3": (9930, 312.5),
    "CHS 610 / 6.3": (11948, 544.4),
    "CHS 711 / 6.3": (13947, 865.9),
    "CHS 762 / 6.3": (14957, 1068.0),
    "CHS 813 / 8": (20232, 1639.0),
    "CHS 914 / 8": (22770, 2337.0),
    "CHS 1016 / 8": (25334, 3218.0),
    "CHS 1067 / 10": (33207, 4638.0),
    "CHS 1168 / 10": (36380, 6098.0),
    "CHS 1219 / 10": (37982, 6940.0),
}
# One SHS of every side dimension (A mm², I 10⁶ mm⁴). The square box's hot-finished corners
# (EN 10210-2 §A.3: outside 1.5t, inside 1.0t) are what make these match — the AISC 2t rule
# would miss them by over 1%.
_SHS_PUBLISHED = {
    "SHS 40 / 2.6": (382, 0.08797),
    "SHS 50 / 2.6": (486, 0.1803),
    "SHS 60 / 2.6": (590, 0.3216),
    "SHS 70 / 3.2": (844, 0.6231),
    "SHS 80 / 3.2": (972, 0.9495),
    "SHS 90 / 3.6": (1230, 1.521),
    "SHS 100 / 3.6": (1374, 2.117),
    "SHS 120 / 4": (1839, 4.103),
    "SHS 140 / 5": (2673, 8.075),
    "SHS 150 / 4": (2319, 8.205),
    "SHS 160 / 5": (3073, 12.25),
    "SHS 180 / 5": (3473, 17.65),
    "SHS 200 / 5": (3873, 24.45),
    "SHS 220 / 6.3": (5343, 40.49),
    "SHS 250 / 5": (4873, 48.61),
    "SHS 260 / 6.3": (6351, 67.88),
    "SHS 300 / 6.3": (7359, 105.5),
    "SHS 350 / 8": (10875, 211.3),
    "SHS 400 / 8": (12475, 318.6),
}
# One RHS of every depth (A mm², I_y 10⁶ mm⁴ — the major axis, which `section()` returns).
_RHS_PUBLISHED = {
    "RHS 50x30 / 2.6": (382, 0.1218),
    "RHS 60x40 / 2.6": (486, 0.2358),
    "RHS 80x40 / 3.2": (716, 0.5718),
    "RHS 90x50 / 3.2": (844, 0.8913),
    "RHS 100x50 / 3.2": (908, 1.159),
    "RHS 120x60 / 3.6": (1230, 2.273),
    "RHS 140x80 / 4": (1679, 4.406),
    "RHS 150x100 / 4": (1919, 6.073),
    "RHS 160x80 / 4": (1839, 6.122),
    "RHS 180x100 / 4": (2159, 9.445),
    "RHS 200x100 / 4": (2319, 12.23),
    "RHS 220x120 / 5": (3273, 21.25),
    "RHS 250x100 / 5": (3373, 26.1),
    "RHS 260x140 / 5": (3873, 35.32),
    "RHS 300x100 / 5": (3873, 41.46),
    "RHS 350x150 / 5": (4873, 76.55),
    "RHS 400x120 / 6.3": (6351, 117.9),
    "RHS 450x250 / 8": (10875, 300.8),
    "RHS 500x200 / 8": (10875, 340.5),
}


def _mm2(q) -> float:
    return q.to("mm**2").magnitude


def _mm4_e6(q) -> float:
    return q.to("mm**4").magnitude / 1e6


def test_a_section_of_every_size_reproduces_its_published_properties():
    table = default_en_hollow_table()
    assert len(table) == 662  # 245 CHS + 159 SHS + 258 RHS
    for published in (_CHS_PUBLISHED, _SHS_PUBLISHED, _RHS_PUBLISHED):
        for designation, (area, inertia) in published.items():
            section = table.get(designation).section()
            assert _mm2(section.area) == pytest.approx(area, rel=3e-3), designation
            assert _mm4_e6(section.second_moment) == pytest.approx(inertia, rel=2e-3), designation


def test_every_bundled_section_is_a_positive_doubly_symmetric_section():
    """All three are doubly symmetric. CHS (no breadth) and SHS (breadth = depth) have equal
    strong and weak inertia; RHS has a deeper major axis, so its breadth is below its depth
    and its major second moment is the larger."""
    table = default_en_hollow_table()
    for designation in table.designations():
        profile = table.get(designation)
        section = profile.section()
        assert _mm2(section.area) > 0, designation
        strong = _mm4_e6(section.second_moment)
        weak = _mm4_e6(section.second_moment_transverse)
        if designation.startswith("CHS"):
            assert profile.breadth is None, designation
            assert strong == pytest.approx(weak, rel=1e-9), designation
        elif designation.startswith("SHS"):
            assert profile.breadth.quantity == profile.depth.quantity, designation
            assert strong == pytest.approx(weak, rel=1e-9), designation
        else:  # RHS
            assert profile.breadth.quantity.magnitude < profile.depth.quantity.magnitude, (
                designation
            )
            assert strong >= weak > 0, designation


@pytest.mark.parametrize(
    ("written", "canonical"),
    [
        ("CHS 273 / 5", "CHS 273 / 5"),
        ("CHS 273/5", "CHS 273 / 5"),
        ("chs273x5", "CHS 273 / 5"),
        ("  CHS  273 X 5 ", "CHS 273 / 5"),
        ("CHS 21.3 / 2.3", "CHS 21.3 / 2.3"),
        ("CHS 193.7×14.2", "CHS 193.7 / 14.2"),
        ("SHS 100 / 5", "SHS 100 / 5"),
        ("shs100x5", "SHS 100 / 5"),
        ("  SHS 200 X 10 ", "SHS 200 / 10"),
        ("RHS 200x100 / 8", "RHS 200x100 / 8"),
        ("rhs200x100x8", "RHS 200x100 / 8"),
        ("RHS 100x200 / 8", "RHS 200x100 / 8"),  # swapped sides normalise to depth >= breadth
    ],
)
def test_a_designation_resolves_however_it_is_written(written, canonical):
    assert canonical_en_hollow_designation(written) == canonical
    assert default_en_hollow_table().get(written).designation == canonical
    assert resolve_profile(written).designation == canonical


@pytest.mark.parametrize(
    "written",
    [
        "CHS 273 / 7",
        "CHS 200 / 5",
        "CHS 1500 / 10",
        "SHS 100 / 7",
        "SHS 45 / 3",
        "RHS 200x100 / 7",
        "RHS 999x111 / 8",
        "HSS6X4X1/4",
    ],
)
def test_a_tube_the_table_does_not_hold_is_refused(written):
    """A wall or size the standard does not roll is refused, never snapped to a neighbour."""
    with pytest.raises(UnknownProfileError):
        default_en_hollow_table().get(written)


def test_a_non_hollow_string_is_not_an_en_hollow_section():
    for text in ["IPE 200", "HEB 300", "W12x26", "", "CHS", "CHS 10", "SHS", "RHS 200 / 100 / 8"]:
        assert canonical_en_hollow_designation(text) is None


def test_the_table_carries_its_source_and_version():
    table = default_en_hollow_table()
    note = table.source_note()
    assert note is not None
    assert "EN 10210-2:2019" in note
    assert f"v{table.version}" in note and table.retrieved in note
    assert EnHollowTable({}).source_note() is None


def test_resolve_returns_a_hollow_profile():
    assert isinstance(resolve_profile("CHS 323.9 / 10"), HollowProfile)
    assert isinstance(resolve_profile("SHS 200 / 10"), HollowProfile)


# The shear area A_v in mm², as eurocodeapplied's EN 10210 tables publish it (EN 1993-1-1
# §6.2.6(3)): a round tube's 2A/π, and a box's A·h/(b+h) for the depth-direction shear that
# goes with major-axis bending. The published values are rounded, so the band is 0.5%.
_PUBLISHED_SHEAR_AREA = {
    "CHS 21.3 / 2.3": 87,
    "CHS 76.1 / 4": 577,
    "CHS 457 / 16": 14112,
    "CHS 1219 / 12.5": 30162,
    "SHS 40 / 2.6": 191,
    "SHS 200 / 12.5": 4604,
    "SHS 350 / 25": 15915,
    "RHS 50x30 / 2.6": 239,
    "RHS 100x60 / 5": 921,
    "RHS 160x80 / 12.5": 3472,
    "RHS 450x250 / 16": 13565,
}


def test_the_shear_area_reproduces_the_published_en_1993_1_1_value():
    """`hollow_section_shear_area` is EN 1993-1-1 §6.2.6(3): 2A/π for a tube, A·h/(b+h) for a
    box. It reproduces the A_v the EN 10210 tables publish, where an I-section's cannot be
    derived at all (its root fillets), which is why `shear_resistance` takes that one as given."""
    table = default_en_hollow_table()
    for designation, published in _PUBLISHED_SHEAR_AREA.items():
        profile = table.get(designation)
        av = hollow_section_shear_area(
            area=profile.section().area,
            depth=profile.depth.quantity,
            breadth=profile.breadth.quantity if profile.breadth is not None else None,
        )
        assert av.to("mm**2").magnitude == pytest.approx(published, rel=5e-3), designation


def test_a_non_finite_depth_is_refused_even_for_a_round_section():
    """A round section's A_v = 2·A/π does not read `depth`, so a NaN depth would reach a
    definite answer unless the outside dimension is validated before the branch."""
    import math

    with pytest.raises(ValueError, match="depth"):
        hollow_section_shear_area(
            area=Quantity(magnitude=100.0, unit="cm^2"),
            depth=Quantity(magnitude=math.nan, unit="mm"),
        )


# A round hollow section's EN 1993-1-1 resistance, as eurocodeapplied publishes it for S235
# and γ_M0 = 1.0: (W_pl 10³ mm³, V_pl,Rd kN, M_pl,Rd kNm, section class). The slender tubes
# are class 3 and 4 — the point of carrying the classification, not only the resistance.
_CHS_RESISTANCE_S235 = {
    "CHS 21.3 / 2.3": (0.8344, 11.86, 0.2, 1),
    "CHS 76.1 / 4": (20.81, 78.26, 4.89, 1),
    "CHS 139.7 / 8": (138.9, 285.9, 32.65, 1),
    "CHS 219.1 / 16": (661.4, 881.79, 155.42, 1),
    "CHS 323.9 / 17.5": (1645, 1455, 386.51, 1),
    "CHS 457 / 16": (3113, 1914.68, 731.57, 1),
    "CHS 711 / 8": (3954, 1526.1, 929.15, 3),
    "CHS 914 / 8": (6567, 1966.78, 1543.21, 4),
    "CHS 1219 / 12.5": (18200, 4092.37, 4276.1, 4),
}


def test_a_round_hollow_section_screens_to_en_1993_1_1():
    """A CHS composes end to end: its class (`tubular_section_class`), plastic modulus
    (exact for a tube), plastic shear and plastic bending reproduce the design resistances
    eurocodeapplied publishes for S235, γ_M0 = 1.0. The slender tubes come back class 3 and 4
    (EN 1993-1-6's shell range), so a plastic bending resistance is checked only where the
    class allows it. The band is 0.5% — eurocodeapplied rounds, and the smallest tube's
    M_pl,Rd is printed to one decimal."""
    table = default_en_hollow_table()
    eps = en1993_epsilon(yield_strength=Q("235 MPa"))
    for designation, (wpl3, v_rd, m_rd, section_class) in _CHS_RESISTANCE_S235.items():
        profile = table.get(designation)
        section = profile.section()
        ratio = (
            profile.depth.quantity.to("mm").magnitude
            / profile.wall_thickness.quantity.to("mm").magnitude
        )
        assert int(tubular_section_class(diameter_ratio=ratio, epsilon=eps)) == section_class, (
            designation
        )
        assert section.plastic_modulus.to("mm**3").magnitude == pytest.approx(
            wpl3 * 1e3, rel=5e-3
        ), designation
        shear = shear_resistance(
            shear_area=hollow_section_shear_area(area=section.area, depth=profile.depth.quantity),
            yield_strength=Q("235 MPa"),
            partial_factor_m0=1.0,
        )
        assert shear.to("kN").magnitude == pytest.approx(v_rd, rel=5e-3), designation
        if section_class <= 2:  # a plastic bending resistance applies
            m_pl = section.plastic_modulus.to("mm**3").magnitude * 235 / 1e6
            # abs=0.05 for the smallest tube, whose M_pl,Rd is printed to one decimal (0.2).
            assert m_pl == pytest.approx(m_rd, rel=5e-3, abs=0.05), designation


# A box's plastic modulus W_pl in 10³ mm³, as eurocodeapplied publishes it. The EN 10210
# rounded corners (r_o = 1.5·t, r_i = 1.0·t) are what make these match: with the AISC
# `r_o − wall` inner rule the modulus came out 1-2% low.
_BOX_PLASTIC_MODULUS = {
    "SHS 40 / 2.6": 5.312,
    "SHS 90 / 5": 52.99,
    "SHS 120 / 16": 243.5,
    "SHS 150 / 16": 410.7,
    "SHS 220 / 10": 649.8,
    "SHS 260 / 8": 753.2,
    "SHS 350 / 10": 1715,
}


# A box's section class in major-axis bending at S235, as eurocodeapplied publishes it. The
# stocky sections are class 1; the thin large ones walk through class 2, 3 and 4 as the
# flange slenderness grows. The flat width c = b − 2t − 2·r_i is what reproduces them — the
# radius-free b − 3t calls the boundary SHS 260/6.3 class 3 (one class pessimistic).
_SHS_CLASS_S235 = {
    "SHS 140 / 25": 1,
    "SHS 150 / 5": 1,
    "SHS 150 / 4": 2,
    "SHS 200 / 5": 2,
    "SHS 250 / 8": 1,
    "SHS 250 / 6.3": 2,
    "SHS 260 / 6.3": 2,
    "SHS 250 / 5": 4,
    "SHS 300 / 10": 1,
    "SHS 300 / 8": 2,
    "SHS 300 / 6.3": 4,
    "SHS 350 / 10": 1,
    "SHS 350 / 8": 3,
    "SHS 400 / 12.5": 1,
    "SHS 400 / 10": 2,
    "SHS 400 / 8": 4,
}


def test_a_box_section_class_reproduces_the_published_value():
    """`rolled_box_section_class` walks a box from class 1 to class 4 as its flange slenderness
    grows, matching every published EN 10210 class at S235 — the flat width c = b − 2t − 2·r_i
    is read from the section's own inner corner radius, the same one its properties use."""
    table = default_en_hollow_table()
    for designation, published in _SHS_CLASS_S235.items():
        profile = table.get(designation)
        section_class, flange, _web = rolled_box_section_class(
            depth=profile.depth.quantity,
            breadth=profile.breadth.quantity,
            wall_thickness=profile.wall_thickness.quantity,
            inner_corner_radius=profile.section().inner_corner_radius,
            yield_strength=Q("235 MPa"),
            stress=PartStress.BENDING,
        )
        assert int(section_class) == published, designation
        # a square box's flange (uniform compression) is the stricter wall, so it governs
        assert section_class == flange, designation


def test_a_box_plastic_modulus_matches_the_published_value_with_its_en_corners():
    """`CrossSection.plastic_modulus` for a square or rectangular box reproduces the W_pl the
    EN 10210 tables publish, now that it reads the stored inner corner radius (1.0·t) rather
    than deriving r_o − wall (0.5·t), which left it 1-2% low."""
    table = default_en_hollow_table()
    for designation, published in _BOX_PLASTIC_MODULUS.items():
        wpl = table.get(designation).section().plastic_modulus
        assert wpl.to("mm**3").magnitude == pytest.approx(published * 1e3, rel=2e-3), designation


def test_a_square_takes_half_its_area_and_feeds_the_shear_resistance():
    """A square box's A_v is A/2 (h = b), and it flows into the §6.2.6 plastic shear."""
    shs = default_en_hollow_table().get("SHS 200 / 10")
    av = hollow_section_shear_area(
        area=shs.section().area, depth=shs.depth.quantity, breadth=shs.breadth.quantity
    )
    assert av.to("mm**2").magnitude == pytest.approx(shs.section().area.to("mm**2").magnitude / 2)
    # V_pl,Rd = A_v·(f_y/√3)/γ_M0 with the shared shear function.
    vrd = shear_resistance(shear_area=av, yield_strength=Q("355 MPa"), partial_factor_m0=1.0)
    assert vrd.to("kN").magnitude == pytest.approx(
        av.to("mm**2").magnitude * 355 / 3**0.5 / 1e3, rel=1e-9
    )
    assert isinstance(resolve_profile("RHS 300x200 / 10"), HollowProfile)
