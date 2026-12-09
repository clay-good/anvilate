"""Tests for the machinery pack: TransmissionShaft and its three-check Shigley screen."""

from __future__ import annotations

import math

import pytest

from anvilate.analysis import (
    ROLLER_BEARING_LIFE_EXPONENT,
    agma_module_for_bending_stress,
    gear_pitch_diameter,
    gear_tangential_load,
    shaft_diameter_de_goodman,
    spring_shear_stress,
)
from anvilate.packs.machinery import (
    HelicalCompressionSpring,
    RollingBearing,
    ShaftKey,
    SpurGearMesh,
    TransmissionShaft,
    screen_compression_spring,
    screen_gear_mesh,
    screen_rolling_bearing,
    screen_shaft,
    screen_shaft_key,
)
from anvilate.scorecard import CheckStatus, Direction
from anvilate.units import Quantity


def _q(text: str) -> Quantity:
    return Quantity.parse(text)


def _shaft(**overrides) -> TransmissionShaft:
    fields = {
        "diameter": _q("40 mm"),
        "bending_moment": _q("250 N*m"),
        "torque": _q("400 N*m"),
        "yield_strength": _q("370 MPa"),
        "length": _q("600 mm"),
        "shear_modulus": _q("79.3 GPa"),
        "allowable_twist": _q("0.5 degree"),
        "endurance_limit": _q("200 MPa"),
        "ultimate_strength": _q("690 MPa"),
    }
    fields.update(overrides)
    return TransmissionShaft(**fields)


def _named(card):
    return {entry.name: entry for entry in card.entries}


def test_the_three_checks_disagree_and_twist_governs_this_shaft():
    """The reason the screen is one card: static, fatigue and twist give three answers.

    A 40 mm shaft at these loads is comfortable on yield (5.4) and on fatigue (3.6) and
    fails on windup (0.72). Sized on the static check alone it would have shipped.
    """
    card = screen_shaft(_shaft())
    assert card.status is CheckStatus.FAIL
    names = _named(card)
    assert set(names) == {
        "combined bending and torsion",
        "torsional twist",
        "rotating-shaft fatigue",
    }
    assert names["combined bending and torsion"].status is CheckStatus.PASS
    assert names["rotating-shaft fatigue"].status is CheckStatus.PASS
    assert names["torsional twist"].status is CheckStatus.FAIL
    assert all(e.reference is not None and "Shigley" in e.reference for e in card.entries)

    # Absolute pins, so a moved constant is caught by more than a verdict. σ' =
    # 32·√(250000² + 0.75·400000²)/(π·40³) = 67.99102 MPa against S_y = 370; θ =
    # 32·400000·600/(π·79300·40⁴) rad = 0.6899551°; the fatigue factor is (40/d₁)³.
    assert names["combined bending and torsion"].safety_factor == pytest.approx(
        5.441895001346463, rel=1e-9
    )
    assert names["torsional twist"].safety_factor == pytest.approx(0.7246848416725796, rel=1e-9)
    assert names["rotating-shaft fatigue"].safety_factor == pytest.approx(
        3.586203507897734, rel=1e-9
    )


def test_a_comfortable_shaft_passes_every_check():
    card = screen_shaft(_shaft(diameter=_q("60 mm")))
    assert card.status is CheckStatus.PASS
    assert card.passed


@pytest.mark.parametrize(
    ("check", "shaft"),
    [
        # Each shaft is built to fail ONE of the three, so every lever is reached: a short
        # stubby shaft fails on stress, a long slender one on windup, and a soft-surfaced
        # one on fatigue while yielding is still comfortable.
        ("combined bending and torsion", _shaft(diameter=_q("22 mm"), length=_q("60 mm"))),
        ("torsional twist", _shaft()),
        (
            "rotating-shaft fatigue",
            _shaft(diameter=_q("32 mm"), length=_q("60 mm"), endurance_limit=_q("90 MPa")),
        ),
    ],
)
def test_screen_shaft_names_the_diameter_that_clears_each_failing_check(check, shaft):
    """The lever's value is re-screened, not just asserted — the base plate's lesson.

    A solved hint that lands exactly on the boundary comes back FAIL when the screen
    recomputes the safety factor down a different arithmetic path, so the only assertion
    worth making about a corrective value is that the part rebuilt at it passes.
    """
    entry = _named(screen_shaft(shaft))[check]
    assert entry.status is CheckStatus.FAIL
    hint = entry.repair_hint
    assert hint is not None
    assert hint.parameter == "diameter"
    assert hint.direction is Direction.INCREASE
    assert hint.unit == "mm"
    assert hint.corrective_value is not None

    repaired = _named(
        screen_shaft(
            shaft.model_copy(
                update={"diameter": Quantity(magnitude=hint.corrective_value, unit="mm")}
            )
        )
    )[check]
    assert repaired.status is CheckStatus.PASS
    # And it is the LEAST such diameter: a hair under it fails. Without this the hint could
    # name any large number and still pass the line above.
    under = _named(
        screen_shaft(
            shaft.model_copy(
                update={"diameter": Quantity(magnitude=hint.corrective_value * 0.999, unit="mm")}
            )
        )
    )[check]
    assert under.status is CheckStatus.FAIL


def test_the_three_levers_do_not_agree_on_one_diameter():
    """One knob, three answers — which is the whole reason a shaft is screened as a card."""
    shaft = _shaft(diameter=_q("20 mm"), length=_q("900 mm"), endurance_limit=_q("110 MPa"))
    values = {
        entry.name: entry.repair_hint.corrective_value
        for entry in screen_shaft(shaft).entries
        if entry.repair_hint is not None
    }
    assert len(values) == 3, values
    assert len({round(v, 6) for v in values.values()}) == 3, values
    # The largest is the shaft. Stated as an ordering rather than three numbers, because
    # the point is that the governing check is not knowable from the loads alone.
    assert max(values, key=values.__getitem__) == "torsional twist"


def test_the_fatigue_factor_is_the_cube_of_the_diameter_ratio():
    """`n_f = (d/d₁)³` is an identity of the DE-Goodman form, so it is checked against it.

    The criterion ships as an inverse only. Turning it into a safety factor relies on the
    whole bracket going as 1/d³, and that claim is worth holding against the inverse itself
    rather than against a number this test copied from the screen.
    """
    shaft = _shaft()
    entry = _named(screen_shaft(shaft))["rotating-shaft fatigue"]
    factor = entry.safety_factor
    assert factor is not None
    solved = shaft_diameter_de_goodman(
        alternating_bending_moment=shaft.bending_moment,
        mean_torque=shaft.torque,
        endurance_limit=shaft.endurance_limit,
        ultimate_strength=shaft.ultimate_strength,
        required_safety_factor=factor,
    )
    assert solved.to("mm").magnitude == pytest.approx(40.0, rel=1e-9)


@pytest.mark.parametrize(
    ("check", "dropped", "missing"),
    [
        ("torsional twist", "length", "length"),
        ("torsional twist", "shear_modulus", "shear_modulus"),
        ("torsional twist", "allowable_twist", "allowable_twist"),
        ("rotating-shaft fatigue", "endurance_limit", "endurance_limit"),
        ("rotating-shaft fatigue", "ultimate_strength", "ultimate_strength"),
    ],
)
def test_a_check_whose_inputs_are_absent_says_so_and_names_them(check, dropped, missing):
    """An undeclared input is NOT_EVALUATED naming the field, never a quiet pass."""
    entry = _named(screen_shaft(_shaft(**{dropped: None})))[check]
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert missing in entry.detail
    assert entry.safety_factor is None


def test_a_shaft_carrying_nothing_is_not_evaluated_rather_than_infinitely_strong():
    card = screen_shaft(_shaft(bending_moment=_q("0 N*m"), torque=_q("0 N*m")))
    for entry in card.entries:
        assert entry.status is CheckStatus.NOT_EVALUATED, entry.name


def test_a_negative_diameter_is_refused_at_the_door():
    with pytest.raises(ValueError, match="must not be negative"):
        _shaft(diameter=_q("-40 mm"))


def test_a_misspelled_field_is_refused_rather_than_ignored():
    """`extra="forbid"`: a shaft declaring `allowable_twist_deg` would otherwise be screened
    with no twist check at all, and the card would still say what it said."""
    with pytest.raises(ValueError, match="Extra inputs are not permitted"):
        _shaft(allowable_twist_deg=0.5)


def _mesh(**overrides) -> SpurGearMesh:
    fields = {
        "pinion_teeth": 18,
        "gear_teeth": 54,
        "module": _q("2 mm"),
        "face_width": _q("40 mm"),
        "pressure_angle": 20.0,
        "pinion_torque": _q("180 N*m"),
        "bending_geometry_factor": 0.34,
        "contact_geometry_factor": 0.115,
        "allowable_bending_stress": _q("250 MPa"),
        "allowable_contact_stress": _q("1100 MPa"),
        "pinion_modulus": _q("207 GPa"),
        "gear_modulus": _q("207 GPa"),
        "overload_factor": 1.25,
        "dynamic_factor": 1.3,
        "load_distribution_factor": 1.2,
    }
    fields.update(overrides)
    return SpurGearMesh(**fields)


def test_the_gear_mesh_card_pins_all_four_checks():
    """Absolute pins, each derived here from the published form rather than read back.

    W_t = 2·T/(m·N₁) = 10,000 N; σ = W_t·1.95/(b·m·Y_J); C_p = √(1/(π·2·(1−0.3²)/E)) =
    190.27 √MPa and σ_c = C_p·√(W_t·1.95/(d₁·b·I)); the contact ratio is the base-circle
    form ‹√(r_a1²−r_b1²) + √(r_a2²−r_b2²) − C·sinφ›/(π·m·cosφ).
    """
    names = _named(screen_gear_mesh(_mesh()))
    assert set(names) == {"tooth-root bending", "surface pitting", "contact ratio", "undercut"}
    assert names["tooth-root bending"].safety_factor == pytest.approx(
        0.34871794871794876, rel=1e-12
    )
    assert names["surface pitting"].safety_factor == pytest.approx(0.5327592554581533, rel=1e-12)
    assert names["contact ratio"].safety_factor == pytest.approx(1.3739625044981367, rel=1e-12)
    # 18 teeth is exactly the 20° undercut limit, so the check sits on its own boundary.
    assert names["undercut"].safety_factor == pytest.approx(1.0, rel=1e-12)
    assert names["undercut"].status is CheckStatus.PASS


@pytest.mark.parametrize(
    ("check", "mesh"),
    [
        ("tooth-root bending", _mesh()),
        ("surface pitting", _mesh()),
        ("contact ratio", _mesh(minimum_contact_ratio=1.9)),
        ("undercut", _mesh(pinion_teeth=12)),
    ],
)
def test_screen_gear_mesh_names_a_parameter_that_clears_each_failing_check(check, mesh):
    entry = _named(screen_gear_mesh(mesh))[check]
    assert entry.status is CheckStatus.FAIL
    hint = entry.repair_hint
    assert hint is not None
    if hint.corrective_value is None:
        # A directional hint claims a sign, and the sign is checked by moving that way.
        assert hint.parameter == "pressure_angle"
        assert hint.direction is Direction.DECREASE
        moved = _named(screen_gear_mesh(mesh.model_copy(update={"pressure_angle": 14.5})))[check]
        assert moved.safety_factor > entry.safety_factor
        return
    field = {"module": Quantity(magnitude=hint.corrective_value, unit="mm")}
    if hint.parameter == "pinion_teeth":
        # A count is dimensionless and carries no unit: a word like "teeth" is not one the
        # unit registry can parse, and a consumer converting the value would raise on a
        # number that is otherwise correct.
        assert hint.unit is None
        field = {"pinion_teeth": int(hint.corrective_value)}
    else:
        assert hint.unit == "mm"
    repaired = _named(screen_gear_mesh(mesh.model_copy(update=field)))[check]
    assert repaired.status is CheckStatus.PASS
    # And it is the LEAST such value: one step under it still fails.
    if hint.parameter == "pinion_teeth":
        under = {"pinion_teeth": int(hint.corrective_value) - 1}
    else:
        under = {"module": Quantity(magnitude=hint.corrective_value * 0.999, unit="mm")}
    assert _named(screen_gear_mesh(mesh.model_copy(update=under)))[check].status is CheckStatus.FAIL


def test_the_shipped_module_inverse_is_not_the_bending_hint():
    """The reason the hint is solved here rather than delegated.

    `agma_module_for_bending_stress` inverts at a FIXED tangential load. This screen's given
    is the pinion torque, so W_t = 2·T/(m·N₁) falls as the module grows and the module
    enters the stress twice — σ ∝ 1/m², not 1/m. Delegating would name a module a long way
    past the margin, and a hint that is not the least value is a hint a caller cannot use.
    """
    mesh = _mesh()
    hint = _named(screen_gear_mesh(mesh))["tooth-root bending"].repair_hint
    assert hint is not None and hint.corrective_value is not None
    delegated = (
        agma_module_for_bending_stress(
            tangential_load=gear_tangential_load(
                torque=mesh.pinion_torque,
                pitch_diameter=gear_pitch_diameter(module=mesh.module, teeth=mesh.pinion_teeth),
            ),
            face_width=mesh.face_width,
            geometry_factor=mesh.bending_geometry_factor,
            allowable_stress=mesh.allowable_bending_stress,
            overload_factor=mesh.overload_factor,
            dynamic_factor=mesh.dynamic_factor,
            load_distribution_factor=mesh.load_distribution_factor,
        )
        .to("mm")
        .magnitude
    )
    assert delegated > hint.corrective_value * 1.5, (delegated, hint.corrective_value)


def test_the_module_cannot_move_the_contact_ratio_at_all():
    """Which is why its lever is the pressure angle, and why a bigger gear is not the fix.

    Every length in the contact-ratio expression is a multiple of the module, so it divides
    out. A reader who has just been told to increase the module for two of the four checks
    needs this said explicitly.
    """
    ratios = [
        _named(screen_gear_mesh(_mesh(module=_q(f"{size} mm"))))["contact ratio"].safety_factor
        for size in (1.5, 2.0, 6.0, 12.0)
    ]
    # Float noise in the last place only: an eight-fold change in size moves nothing a
    # reader could see, which is the claim.
    assert all(r == pytest.approx(ratios[0], rel=1e-12) for r in ratios), ratios


def test_the_contact_ratio_falls_with_pressure_angle_over_the_declared_range():
    """The sweep behind the directional hint, because a direction is a claim about a domain.

    Every practical mesh, every half-degree from 14.5° to 30°: the contact ratio is strictly
    decreasing. A directional hint that was right only near one point would be a hint that
    sends a caller the wrong way somewhere else.
    """
    for pinion in (12, 18, 25, 40, 60):
        for wheel in (pinion, pinion + 10, 100):
            previous = None
            for step in range(32):
                angle = 14.5 + 0.5 * step
                mesh = _mesh(pinion_teeth=pinion, gear_teeth=wheel, pressure_angle=angle)
                ratio = _named(screen_gear_mesh(mesh))["contact ratio"].safety_factor
                if previous is not None:
                    assert ratio < previous, (pinion, wheel, angle)
                previous = ratio


def test_the_four_gear_checks_are_moved_by_three_different_parameters():
    mesh = _mesh(module=_q("1.5 mm"), pinion_teeth=12, minimum_contact_ratio=1.9)
    card = screen_gear_mesh(mesh)
    assert all(e.status is CheckStatus.FAIL for e in card.entries)
    assert {e.repair_hint.parameter for e in card.entries if e.repair_hint is not None} == {
        "module",
        "pressure_angle",
        "pinion_teeth",
    }


def test_a_geometric_threshold_takes_no_design_margin_on_top():
    """The contact ratio and the undercut limit are judged against their own thresholds.

    Screening them at the stress checks' 1.2 would be demanding a contact ratio of 1.44 and
    22 teeth where the standard asks for 1.2 and 18 — a different threshold, arrived at by
    accident.
    """
    mesh = _mesh()
    strict = screen_gear_mesh(mesh, required_safety_factor=3.0)
    relaxed = screen_gear_mesh(mesh, required_safety_factor=1.0)
    for name in ("contact ratio", "undercut"):
        assert _named(strict)[name].status is _named(relaxed)[name].status
        assert _named(strict)[name].safety_factor == _named(relaxed)[name].safety_factor


def _key(**overrides) -> ShaftKey:
    fields = {
        "shaft_diameter": _q("40 mm"),
        "key_width": _q("12 mm"),
        "key_height": _q("8 mm"),
        "key_length": _q("40 mm"),
        "torque": _q("400 N*m"),
        "allowable_shear": _q("100 MPa"),
        "allowable_bearing": _q("180 MPa"),
    }
    fields.update(overrides)
    return ShaftKey(**fields)


def test_the_key_is_governed_by_bearing_and_pins_both_stresses():
    """τ = 2·T/(d·w·L) = 41.667 MPa and σ_b = 4·T/(d·h·L) = 125 MPa, derived here.

    The key is the part of a drive that is meant to fail first, and it is the part a shaft's
    own card says nothing about: this shaft passes two of its three limits at 40 mm and its
    key is over bearing at a required 2.0.
    """
    names = _named(screen_shaft_key(_key()))
    assert set(names) == {"key shear", "key side bearing"}
    assert names["key shear"].safety_factor == pytest.approx(100.0 / (41.6 + 2 / 30), rel=1e-9)
    assert names["key side bearing"].safety_factor == pytest.approx(180.0 / 125.0, rel=1e-12)
    assert names["key shear"].status is CheckStatus.PASS
    assert names["key side bearing"].status is CheckStatus.FAIL


@pytest.mark.parametrize(
    ("check", "key"),
    [
        # A flat key is governed by shear, a square one in a soft hub by bearing, so both
        # levers are reached rather than only the one this joint happens to hit.
        ("key shear", _key(key_width=_q("4 mm"), key_height=_q("20 mm"))),
        ("key side bearing", _key()),
    ],
)
def test_screen_shaft_key_names_the_length_each_limit_state_needs(check, key):
    entry = _named(screen_shaft_key(key))[check]
    assert entry.status is CheckStatus.FAIL
    hint = entry.repair_hint
    assert hint is not None and hint.parameter == "key_length"
    assert hint.corrective_value is not None
    repaired = key.model_copy(
        update={"key_length": Quantity(magnitude=hint.corrective_value, unit="mm")}
    )
    assert _named(screen_shaft_key(repaired))[check].status is CheckStatus.PASS
    under = key.model_copy(
        update={"key_length": Quantity(magnitude=hint.corrective_value * 0.999, unit="mm")}
    )
    assert _named(screen_shaft_key(under))[check].status is CheckStatus.FAIL


def test_the_two_key_limit_states_name_two_different_lengths():
    """Shear acts across the width and bearing on half the height, so the proportions decide.

    A key whose two lengths agreed would be a key where one of the two checks is redundant,
    and the shape of this screen is the claim that neither is.
    """
    key = _key(key_length=_q("10 mm"))
    lengths = {
        entry.name: entry.repair_hint.corrective_value
        for entry in screen_shaft_key(key).entries
        if entry.repair_hint is not None
    }
    assert len(lengths) == 2
    assert lengths["key shear"] != pytest.approx(lengths["key side bearing"], rel=1e-6)
    # The ratio is 2·w·τ_allow/(h·σ_b) = 2·12·100/(8·180) = 1.667: the proportions AND the
    # two allowables, which is why neither check can be inferred from the other.
    assert lengths["key side bearing"] == pytest.approx(
        lengths["key shear"] * 2.0 * 12.0 * 100.0 / (8.0 * 180.0), rel=1e-9
    )


def _bearing(**overrides) -> RollingBearing:
    fields = {
        "dynamic_load_rating": _q("35.1 kN"),
        "static_load_rating": _q("19.3 kN"),
        "radial_load": _q("4.2 kN"),
        "axial_load": _q("1.1 kN"),
        "radial_factor": 0.56,
        "axial_factor": 1.45,
        "speed": _q("1450 rpm"),
        "required_life_hours": _q("20000 hour"),
        "required_static_factor": 1.5,
    }
    fields.update(overrides)
    return RollingBearing(**fields)


def test_the_bearing_life_and_static_checks_are_pinned_to_their_own_arithmetic():
    """P = 0.56·4.2 + 1.45·1.1 = 3.947 kN; L₁₀ₕ = (C/P)³·10⁶/(60·n), derived here.

    The static check reads P₀ = max(F_r, X₀·F_r + Y₀·F_a) = 4.2 kN — the radial load alone
    governs, which is the ISO 76 rule and not the same combination the life check uses.
    """
    names = _named(screen_rolling_bearing(_bearing()))
    assert set(names) == {"bearing rating life", "bearing static capacity"}
    equivalent = 0.56 * 4.2 + 1.45 * 1.1
    hours = (35.1 / equivalent) ** 3 * 1.0e6 / (60.0 * 1450.0)
    assert names["bearing rating life"].safety_factor == pytest.approx(hours / 20000.0, rel=1e-9)
    assert names["bearing static capacity"].safety_factor == pytest.approx(
        (19.3 / 4.2) / 1.5, rel=1e-9
    )
    assert names["bearing rating life"].status is CheckStatus.FAIL
    assert names["bearing static capacity"].status is CheckStatus.PASS


@pytest.mark.parametrize(
    ("check", "parameter", "unit"),
    [
        ("bearing rating life", "dynamic_load_rating", _bearing()),
        ("bearing static capacity", "static_load_rating", _bearing(static_load_rating=_q("5 kN"))),
    ],
)
def test_screen_rolling_bearing_names_the_catalogue_rating_that_clears_each_check(
    check, parameter, unit
):
    """A bearing is selected, not machined, so the lever is the rating a table is indexed by."""
    entry = _named(screen_rolling_bearing(unit))[check]
    assert entry.status is CheckStatus.FAIL
    hint = entry.repair_hint
    assert hint is not None and hint.parameter == parameter
    assert hint.corrective_value is not None and hint.unit == "kN"
    repaired = unit.model_copy(
        update={parameter: Quantity(magnitude=hint.corrective_value, unit="kN")}
    )
    assert _named(screen_rolling_bearing(repaired))[check].status is CheckStatus.PASS
    under = unit.model_copy(
        update={parameter: Quantity(magnitude=hint.corrective_value * 0.999, unit="kN")}
    )
    assert _named(screen_rolling_bearing(under))[check].status is CheckStatus.FAIL


def test_the_life_exponent_is_worth_stating_because_it_moves_the_answer():
    """3 for a ball bearing, 10/3 for a roller: the exponent the whole calculation turns on.

    It is a field rather than something the screen guesses, and this pins that the guess
    would have mattered — the same bearing rated as a roller reaches a different life.
    """
    ball = _named(screen_rolling_bearing(_bearing()))["bearing rating life"].safety_factor
    roller = _named(screen_rolling_bearing(_bearing(life_exponent=ROLLER_BEARING_LIFE_EXPONENT)))[
        "bearing rating life"
    ].safety_factor
    assert roller > ball * 1.5, (ball, roller)


def test_a_static_factor_is_not_stacked_on_the_life_checks_margin():
    """s₀ is already a safety factor; screening it at the life margin asks for a second one."""
    unit = _bearing()
    strict = _named(screen_rolling_bearing(unit, required_safety_factor=3.0))
    relaxed = _named(screen_rolling_bearing(unit, required_safety_factor=1.0))
    assert (
        strict["bearing static capacity"].safety_factor
        == relaxed["bearing static capacity"].safety_factor
    )
    assert strict["bearing rating life"].safety_factor == pytest.approx(
        relaxed["bearing rating life"].safety_factor
    )


def _coil(**overrides) -> HelicalCompressionSpring:
    fields = {
        "wire_diameter": _q("3 mm"),
        "mean_coil_diameter": _q("24 mm"),
        "active_coils": 10.0,
        "total_coils": 12.0,
        "free_length": _q("120 mm"),
        "operating_force": _q("120 N"),
        "shear_modulus": _q("79.3 GPa"),
        "elastic_modulus": _q("207 GPa"),
        "allowable_shear_stress": _q("700 MPa"),
    }
    fields.update(overrides)
    return HelicalCompressionSpring(**fields)


def test_the_spring_card_pins_its_stress_and_its_travel():
    """Derived here from the published forms, not read back off the screen.

    C = D/d = 8, K_W = (4C−1)/(4C−4) + 0.615/C = 1.18402, τ = K_W·8·F·D/(π·d³); the rate is
    k = G·d⁴/(8·D³·N_a) and the solid length N_t·d.
    """
    names = _named(screen_compression_spring(_coil()))
    assert set(names) == {"coil shear stress", "solid-height clearance", "lateral buckling"}
    index = 24.0 / 3.0
    wahl = (4 * index - 1) / (4 * index - 4) + 0.615 / index
    tau = wahl * 8 * 120.0 * 24.0 / (math.pi * 3.0**3)
    assert names["coil shear stress"].safety_factor == pytest.approx(700.0 / tau, rel=1e-9)

    rate = 79300.0 * 3.0**4 / (8 * 24.0**3 * 10.0)
    travel = 120.0 / rate
    assert names["solid-height clearance"].safety_factor == pytest.approx(
        (120.0 - 12.0 * 3.0) / travel, rel=1e-9
    )
    # This coil is short enough to be absolutely stable, which is a pass with a reason and
    # no number: there is no critical deflection to be a multiple of.
    assert names["lateral buckling"].status is CheckStatus.PASS
    assert names["lateral buckling"].safety_factor is None
    assert "absolutely stable" in names["lateral buckling"].detail


def test_the_two_length_checks_pull_the_free_length_opposite_ways():
    """The reason a spring is screened as one card.

    A long slender coil buckles and asks to be shortened; the same coil at a working force
    runs out of travel before solid and asks to be lengthened. Both hints are on one card,
    and a caller who acted on either alone would make the other worse.
    """
    coil = _coil(
        wire_diameter=_q("1.6 mm"),
        mean_coil_diameter=_q("12 mm"),
        active_coils=38.0,
        total_coils=40.0,
        free_length=_q("150 mm"),
        operating_force=_q("90 N"),
        allowable_shear_stress=_q("900 MPa"),
    )
    entries = _named(screen_compression_spring(coil))
    assert all(entry.status is CheckStatus.FAIL for entry in entries.values())
    clearance = entries["solid-height clearance"].repair_hint
    buckling = entries["lateral buckling"].repair_hint
    assert clearance is not None and buckling is not None
    assert clearance.parameter == buckling.parameter == "free_length"
    assert clearance.direction is Direction.INCREASE
    assert buckling.direction is Direction.DECREASE


def test_the_clearance_lever_is_the_least_free_length_that_clears_it():
    coil = _coil(free_length=_q("45 mm"))
    entry = _named(screen_compression_spring(coil))["solid-height clearance"]
    assert entry.status is CheckStatus.FAIL
    hint = entry.repair_hint
    assert hint is not None and hint.parameter == "free_length" and hint.unit == "mm"
    repaired = coil.model_copy(
        update={"free_length": Quantity(magnitude=hint.corrective_value, unit="mm")}
    )
    assert (
        _named(screen_compression_spring(repaired))["solid-height clearance"].status
        is CheckStatus.PASS
    )
    under = coil.model_copy(
        update={"free_length": Quantity(magnitude=hint.corrective_value * 0.999, unit="mm")}
    )
    assert (
        _named(screen_compression_spring(under))["solid-height clearance"].status
        is CheckStatus.FAIL
    )


def test_thicker_wire_always_helps_the_coil_stress_over_the_practical_index_band():
    """The sweep behind the directional hint, and the reason it is not solved.

    τ goes as 1/d³ at a fixed coil diameter, which would invert — but the Wahl factor is a
    function of C = D/d and RISES as the wire thickens, so the closed solve is not the
    answer this screen would give back. The claim the hint makes is that the d³ still wins,
    and it is checked across every spring index from 4 to 12.

    Swept over the analysis function rather than the screen, deliberately: 700 synthetic
    springs put through a scorecard would land 700 arbitrary substituted lines in the
    session-wide render-truth corpus, where a force of 500 N printed as 0.112 kip loses
    enough precision to look like a mismatch. The screen's own monotonicity is checked below
    on the sizes a spring is actually made in.
    """
    for mean in (10.0, 24.0, 60.0, 150.0):
        for force in (50.0, 500.0, 2000.0):
            previous = None
            for step in range(60):
                wire = mean / 12.0 + (mean / 4.0 - mean / 12.0) * step / 60.0
                stress = (
                    spring_shear_stress(
                        force=Quantity(magnitude=force, unit="N"),
                        mean_coil_diameter=Quantity(magnitude=mean, unit="mm"),
                        wire_diameter=Quantity(magnitude=wire, unit="mm"),
                    )
                    .to("MPa")
                    .magnitude
                )
                if previous is not None:
                    assert stress < previous, (mean, force, wire)
                previous = stress


def test_the_screens_own_stress_margin_rises_with_the_wire():
    """The same claim where the caller meets it: on the card, at stock wire sizes."""
    previous = None
    for wire in ("2 mm", "2.5 mm", "3 mm", "3.5 mm", "4 mm", "5 mm"):
        factor = _named(screen_compression_spring(_coil(wire_diameter=_q(wire))))[
            "coil shear stress"
        ].safety_factor
        if previous is not None:
            assert factor > previous, wire
        previous = factor


def test_a_buckling_lever_only_appears_once_the_coil_can_buckle():
    """An absolutely stable coil carries no hint, because there is nothing to move."""
    stable = _named(screen_compression_spring(_coil()))["lateral buckling"]
    assert stable.repair_hint is None
    slender = _named(
        screen_compression_spring(
            _coil(active_coils=20.0, total_coils=22.0, free_length=_q("200 mm"))
        )
    )["lateral buckling"]
    assert slender.status is CheckStatus.FAIL
    assert slender.repair_hint is not None
    assert slender.repair_hint.direction is Direction.DECREASE
    # And moving that way is what improves it.
    shorter = _named(
        screen_compression_spring(
            _coil(active_coils=20.0, total_coils=22.0, free_length=_q("170 mm"))
        )
    )["lateral buckling"]
    assert shorter.safety_factor > slender.safety_factor


def test_a_shaft_check_with_nothing_to_run_on_names_the_fields_it_lacks():
    # Only what is missing is asked for: a shaft with its modulus stated asks for its length
    # and twist limit, and the fatigue check asks for its endurance limit alone.
    card = screen_shaft(_shaft(length=None, allowable_twist=None, endurance_limit=None))
    found = _named(card)
    twist = [need.declaration for need in found["torsional twist"].needs]
    fatigue = [need.declaration for need in found["rotating-shaft fatigue"].needs]
    assert twist == ["element_params.length", "element_params.allowable_twist"]
    assert fatigue == ["element_params.endurance_limit"]


def test_a_shaft_carrying_nothing_asks_every_check_for_the_same_loads():
    # Static, twist and fatigue each stop for a missing load, and the needs report should hear
    # one gap from all three rather than three different ones, or none from the fatigue check.
    from anvilate.needs import needs_report

    card = screen_shaft(_shaft(bending_moment=_q("0 N*m"), torque=_q("0 N*m")))
    unblocks = {item.need.declaration: set(item.unblocks) for item in needs_report(card).items}
    assert unblocks == {
        "element_params.bending_moment": {"combined bending and torsion", "rotating-shaft fatigue"},
        "element_params.torque": {
            "combined bending and torsion",
            "torsional twist",
            "rotating-shaft fatigue",
        },
    }


def test_the_module_hints_name_the_module_the_standard_lists() -> None:
    """3.71 mm clears the check and no hob cuts it.

    The solved value stays the hint's value -- it is the least module that clears, and the
    screen cannot know the gear is one ISO 54 covers, since the standard excepts the
    automotive field and a special module is a thing a shop cuts. What the provenance adds
    is the next module the standard lists, so the reader is not left to look it up.
    """
    from anvilate.standards.gear_modules import gear_modules

    listed = {m.module.magnitude for m in gear_modules() if m.series == "I" and not m.avoid}
    entries = _named(screen_gear_mesh(_mesh()))
    for check in ("tooth-root bending", "surface pitting"):
        hint = entries[check].repair_hint
        assert hint is not None and hint.corrective_value is not None
        clause = hint.provenance.split("ISO 54:1996 series I lists ")
        assert len(clause) == 2, hint.provenance
        named = float(clause[1].removesuffix(" mm next"))
        assert named in listed, f"{named} is not a series I module"
        assert named >= hint.corrective_value, (
            f"{named} mm is under the {hint.corrective_value} mm the check needs"
        )
        # The least listed one: every coarser module would also clear, and naming one of
        # those is how a reported figure stops being the one to act on.
        assert not [m for m in listed if hint.corrective_value <= m < named]


def test_a_module_past_the_table_is_not_clamped_to_its_last_row() -> None:
    """ISO 54 stops at 50 mm, and a hint that said 50 for a mesh needing 60 would be wrong.

    The clause is dropped instead: the solved value still stands on its own.
    """
    from anvilate.packs.machinery import _listed_module

    assert _listed_module(49.0) == "; ISO 54:1996 series I lists 50 mm next"
    assert _listed_module(60.0) == ""
    # And it is series I, where the two series differ: 3.2 mm reaches 3.5 in series II and
    # the standard asks for preference to series I. Both series answer 4.505 mm with 5, so
    # the gear-mesh hints alone cannot tell which series the clause was read from.
    assert _listed_module(3.2) == "; ISO 54:1996 series I lists 4 mm next"
