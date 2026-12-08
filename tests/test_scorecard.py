"""Tests for the scorecard entry vocabulary and the No-silent-green rule."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from anvilate.derivation import Derivation, DerivationAbsence, SymbolValue, Underived
from anvilate.scorecard import (
    CheckStatus,
    Direction,
    GoverningChange,
    RepairHint,
    Scorecard,
    ScorecardEntry,
)
from anvilate.units import Quantity


def test_safety_factor_pass_and_fail():
    ok = ScorecardEntry.from_safety_factor("bending", computed=2.0, required=1.5)
    assert ok.status is CheckStatus.PASS
    assert ok.passed and ok.evaluated
    assert "2.00" in ok.detail

    bad = ScorecardEntry.from_safety_factor("bending", computed=1.2, required=1.5)
    assert bad.status is CheckStatus.FAIL
    assert not bad.passed
    assert bad.evaluated  # it ran; it just failed


def test_utilization_pins_its_documented_one_point_zero_threshold():
    # utilization is public and its docstring says "1.0 sits exactly at the limit, above 1.0 is a
    # failure" -- but it was consumed only as a max() ordering key and rendered into strings whose
    # NAMES are asserted. A common scale changes no ordering and no name, so the 1.0 threshold
    # that is the property's entire meaning was pinned nowhere.
    comfortable = ScorecardEntry.from_safety_factor("bearing", computed=1.8, required=1.5)
    assert comfortable.utilization == pytest.approx(0.8333333333333334, rel=1e-12)
    assert comfortable.utilization < 1.0

    at_limit = ScorecardEntry.from_safety_factor("axial", computed=1.5, required=1.5)
    assert at_limit.utilization == pytest.approx(1.0, rel=1e-12)
    assert at_limit.passed

    over = ScorecardEntry.from_safety_factor("shear", computed=1.0, required=1.5)
    assert over.utilization == pytest.approx(1.5, rel=1e-12)
    assert over.utilization > 1.0
    assert not over.passed

    # A zero safety factor is infinite utilization, not a division error.
    assert ScorecardEntry.from_safety_factor("x", computed=0.0, required=1.5).utilization == float(
        "inf"
    )
    # A check that never ran has no utilization -- it must not read as a comfortable 0.
    assert ScorecardEntry.from_safety_factor("y", computed=None, required=1.5).utilization is None


def test_boundary_equal_to_required_passes():
    entry = ScorecardEntry.from_safety_factor("axial", computed=1.5, required=1.5)
    assert entry.status is CheckStatus.PASS


def test_missing_safety_factor_is_not_evaluated_not_a_silent_pass():
    # No silent green: an unavailable safety factor is NOT_EVALUATED, never PASS.
    entry = ScorecardEntry.from_safety_factor("fatigue", computed=None, required=2.0)
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert not entry.passed
    assert not entry.evaluated
    assert "not evaluated" in entry.detail


def test_entry_is_frozen_and_renders():
    entry = ScorecardEntry.from_safety_factor("torsion", computed=3.1, required=2.0)
    assert str(entry).startswith("[PASS] torsion:")
    assert entry.reference is None  # no clause by default


def test_entry_renders_its_code_reference():
    entry = ScorecardEntry.from_safety_factor("flexure", computed=2.0, required=1.5).model_copy(
        update={"reference": "AISC 360-16 Ch. F"}
    )
    assert entry.reference == "AISC 360-16 Ch. F"
    assert str(entry).endswith("[AISC 360-16 Ch. F]")


def _entry(name: str, status: CheckStatus) -> ScorecardEntry:
    return ScorecardEntry(name=name, status=status, detail="d")


def test_scorecard_passes_only_when_all_checks_pass():
    card = Scorecard(entries=(_entry("a", CheckStatus.PASS), _entry("b", CheckStatus.PASS)))
    assert card.status is CheckStatus.PASS
    assert card.passed
    assert card.failures() == ()
    assert card.not_evaluated() == ()


def test_scorecard_fails_if_any_check_fails():
    card = Scorecard(
        entries=(
            _entry("a", CheckStatus.PASS),
            _entry("b", CheckStatus.FAIL),
            _entry("c", CheckStatus.NOT_EVALUATED),
        )
    )
    # A failure dominates even when another check is unevaluated.
    assert card.status is CheckStatus.FAIL
    assert not card.passed
    assert [e.name for e in card.failures()] == ["b"]
    assert [e.name for e in card.not_evaluated()] == ["c"]


def test_scorecard_not_evaluated_blocks_a_pass_no_silent_green():
    # All non-failing but one unevaluated: not a pass.
    card = Scorecard(
        entries=(_entry("a", CheckStatus.PASS), _entry("b", CheckStatus.NOT_EVALUATED))
    )
    assert card.status is CheckStatus.NOT_EVALUATED
    assert not card.passed


def test_empty_scorecard_is_not_a_silent_pass():
    card = Scorecard()
    assert card.status is CheckStatus.NOT_EVALUATED
    assert not card.passed


# -- two-sided acceptance bands ------------------------------------------------


def test_over_margin_is_a_pass_with_a_warning_not_a_failure():
    # Target band 2.0-3.0, computed 8.7: passes the minimum but runs over the top.
    entry = ScorecardEntry.from_safety_factor("bracket", computed=8.7, required=2.0, upper=3.0)
    assert entry.status is CheckStatus.OVER_MARGIN
    assert entry.passed  # met the minimum — over-margin is not a failure
    assert entry.over_margin
    assert entry.evaluated
    assert "2.00" in entry.detail and "3.00" in entry.detail  # the band is stated
    assert "5.70" in entry.detail  # the excess is quantified (8.7 - 3.0)


def test_band_is_opt_in_high_margin_without_a_band_is_silent():
    # No upper declared: a high margin passes clean, no warning noise.
    entry = ScorecardEntry.from_safety_factor("bracket", computed=8.7, required=2.0)
    assert entry.status is CheckStatus.PASS
    assert not entry.over_margin


def test_within_band_upper_bound_is_a_clean_pass():
    at_top = ScorecardEntry.from_safety_factor("bracket", computed=3.0, required=2.0, upper=3.0)
    assert at_top.status is CheckStatus.PASS  # exactly at the top is still in band


def test_below_required_fails_even_with_a_band():
    entry = ScorecardEntry.from_safety_factor("bracket", computed=1.4, required=2.0, upper=3.0)
    assert entry.status is CheckStatus.FAIL


def test_scorecard_rolls_up_over_margin_without_blocking():
    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("a", computed=2.5, required=2.0),
            ScorecardEntry.from_safety_factor("b", computed=8.7, required=2.0, upper=3.0),
        )
    )
    assert card.status is CheckStatus.OVER_MARGIN
    assert card.passed  # over-margin never blocks export
    assert [e.name for e in card.over_margin()] == ["b"]


def test_a_failure_dominates_an_over_margin():
    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("a", computed=1.2, required=2.0),
            ScorecardEntry.from_safety_factor("b", computed=8.7, required=2.0, upper=3.0),
        )
    )
    assert card.status is CheckStatus.FAIL
    assert not card.passed


# -- typed repair hints --------------------------------------------------------


def test_repair_hint_only_rides_on_a_failing_check():
    hint = RepairHint.solved("D", direction=Direction.INCREASE, value=600.0, unit="mm")
    failed = ScorecardEntry.from_safety_factor(
        "sheave bending", computed=0.9, required=1.5, repair_hint=hint
    )
    assert failed.status is CheckStatus.FAIL
    assert failed.repair_hint is hint
    # A hint has no place on a passing check even if one is offered.
    passing = ScorecardEntry.from_safety_factor(
        "sheave bending", computed=2.0, required=1.5, repair_hint=hint
    )
    assert passing.repair_hint is None


def test_repair_hint_renders_direction_parameter_and_value():
    solved = RepairHint.solved("D", direction=Direction.INCREASE, value=612.5, unit="mm")
    # 612.6, not 612.5, for a solve of 612.5: `solved` stores the value a part in 10^12
    # past the boundary and the line is written on the side the direction needs, so the
    # last significant figure moves up rather than back onto the solve. See
    # `scorecard.written_value` — applying the nearest four figures left 118 of the
    # corpus's 315 printed repairs still failing.
    assert str(solved) == "increase D to 612.6 mm"
    # A directional hint names the parameter and way, and omits an invented value.
    directional = RepairHint.directional("t", direction=Direction.INCREASE)
    assert directional.corrective_value is None
    assert str(directional) == "increase t"


def test_scorecard_collects_repair_hints_from_its_failures():
    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("a", computed=2.0, required=1.5),
            ScorecardEntry.from_safety_factor(
                "b",
                computed=0.8,
                required=1.5,
                repair_hint=RepairHint.directional("t", direction=Direction.INCREASE),
            ),
        )
    )
    hints = card.repair_hints()
    assert [h.parameter for h in hints] == ["t"]


def test_a_hint_spells_its_unit_the_way_a_document_does():
    """Every hint that shipped before the plate levers carried a single-symbol unit — "mm",
    "kN", "K/W" — which reads the same either way. The first compound one printed
    "increase gross_shear_area to 4000 mm**2", machine syntax in the document a reviewer
    signs, and the rendering-debt ratchet could not see it: it proves a `__str__` is
    CALLED, not that it is called with the input that breaks it."""
    assert (
        str(RepairHint.solved("A_gv", direction=Direction.INCREASE, value=4000.0, unit="mm**2"))
        == "increase A_gv to 4001 mm²"
    )
    assert (
        str(RepairHint.solved("J", direction=Direction.INCREASE, value=1.5e5, unit="mm ** 4"))
        == "increase J to 1.501e+05 mm⁴"
    )
    assert (
        str(RepairHint.solved("T", direction=Direction.INCREASE, value=250.0, unit="m * N"))
        == "increase T to 250.1 N·m"
    )
    # Every value above is a round number and every line steps the last figure: `solved`
    # stores the value a part in 10^12 past the boundary, so the nearest four figures are
    # below the solve and `written_value` moves up. A figure over-specified by one unit in
    # its last significant figure is a conservative error; the figure that lands back on
    # the solve is the one 118 of the corpus's 315 printed repairs failed on.
    #
    # A simple unit is unchanged, and so is the four-significant-figure value: a hint is a
    # target to round up from, not a measurement at conventional precision.
    assert (
        str(RepairHint.solved("t", direction=Direction.INCREASE, value=17.32050807, unit="mm"))
        == "increase t to 17.33 mm"
    )
    assert str(RepairHint.solved("n", direction=Direction.INCREASE, value=4.0)) == (
        # A unitless value steps too: 4.0 is stored as 4.000000000004. Only a `whole`
        # hint, whose value is integral by construction, keeps its round figure.
        "increase n to 4.001"
    )


def test_a_solved_hint_is_placed_clear_of_the_margin_not_on_it():
    """A check passes on `computed >= required`, and a screen re-run at a corrective value
    recomputes its safety factor down a different arithmetic path than the solve came up.
    Land exactly on the boundary and which side you finish on is float noise — which is
    how the base-plate hint came to name a plate that failed. `solved` places the value one
    part in 10^12 into the passing side, in whichever direction improves the margin."""
    increase = RepairHint.solved("t", direction=Direction.INCREASE, value=17.0, unit="mm")
    decrease = RepairHint.solved("u", direction=Direction.DECREASE, value=17.0, unit="kPa")
    assert increase.corrective_value > 17.0
    assert decrease.corrective_value < 17.0
    assert increase.corrective_value == pytest.approx(17.0, rel=1e-9)
    assert decrease.corrective_value == pytest.approx(17.0, rel=1e-9)

    # The step is taken on the ABSOLUTE value, so a negative corrective value moves the
    # same way a positive one does. Scaling by (1 + eps) would push it the wrong way.
    below_zero = RepairHint.solved("z", direction=Direction.INCREASE, value=-4.0)
    assert below_zero.corrective_value > -4.0

    # An exact zero has no scale to step by, and is left alone rather than made negative:
    # a drainage hint of "to 0 kPa" must not come back as -0.000000000001 kPa.
    zero = RepairHint.solved("u", direction=Direction.DECREASE, value=0.0)
    assert zero.corrective_value == 0.0

    # A directional hint has no value to place.
    assert RepairHint.directional("t", direction=Direction.INCREASE).corrective_value is None

    # A COUNT is not nudged. Its inverse rounds up to the least whole number that meets the
    # margin, which already clears the boundary, and 19.000000000019 luminaires is not an
    # answer — which is exactly what the lighting hint published before this existed.
    counted = RepairHint.solved("n", direction=Direction.INCREASE, value=19.0, whole=True)
    assert counted.corrective_value == 19.0
    assert RepairHint.solved("n", direction=Direction.INCREASE, value=19.0).corrective_value > 19.0
    # And `whole` is a claim the caller has to have earned.
    with pytest.raises(ValueError, match="must be integral"):
        RepairHint.solved("n", direction=Direction.INCREASE, value=19.4, whole=True)


def test_repair_hint_corrective_value_round_trips_through_the_inverse():
    # The hint's value must actually satisfy the forward check at the required
    # margin — a real design inverse, solved once, not searched.
    from anvilate.analysis.wire_rope import (
        minimum_sheave_diameter_for_bending_stress,
        wire_rope_bending_stress,
    )
    from anvilate.units import Quantity

    rope_modulus = Quantity(magnitude=83.0, unit="GPa")
    wire_diameter = Quantity(magnitude=1.2, unit="mm")
    allowable = Quantity(magnitude=300.0, unit="MPa")
    required_sf = 1.5

    def safety_factor(sheave: Quantity) -> float:
        stress = wire_rope_bending_stress(
            wire_diameter=wire_diameter,
            sheave_diameter=sheave,
            rope_modulus=rope_modulus,
        )
        return allowable.to("MPa").magnitude / stress.to("MPa").magnitude

    # An undersized sheave: bending stress too high, safety factor below 1.5.
    sf_small = safety_factor(Quantity(magnitude=250.0, unit="mm"))
    assert sf_small < required_sf

    # The inverse solves for the sheave diameter that just meets allowable/SF.
    derated = Quantity(magnitude=allowable.magnitude / required_sf, unit="MPa")
    d_fix = minimum_sheave_diameter_for_bending_stress(
        wire_diameter=wire_diameter,
        rope_modulus=rope_modulus,
        allowable_bending_stress=derated,
    )
    hint = RepairHint.solved(
        "sheave_diameter",
        direction=Direction.INCREASE,
        value=d_fix.to("mm").magnitude,
        unit="mm",
        provenance="minimum_sheave_diameter_for_bending_stress",
    )
    entry = ScorecardEntry.from_safety_factor(
        "sheave bending", computed=sf_small, required=required_sf, repair_hint=hint
    )
    assert entry.status is CheckStatus.FAIL

    # Applying the corrective value satisfies the check at exactly the margin.
    sf_fixed = safety_factor(Quantity(magnitude=hint.corrective_value, unit="mm"))
    assert sf_fixed >= required_sf
    assert abs(sf_fixed - required_sf) < 1e-6


# -- governing check identification and change ---------------------------------


def _sf(name: str, computed: float, required: float) -> ScorecardEntry:
    return ScorecardEntry.from_safety_factor(name, computed=computed, required=required)


def test_governing_is_the_tightest_utilization():
    card = Scorecard(
        entries=(
            _sf("bending", 3.0, 1.5),  # util 0.50
            _sf("bearing", 1.8, 1.5),  # util 0.83 — tightest
            _sf("shear", 4.0, 1.5),  # util 0.375
        )
    )
    assert card.governing().name == "bearing"


def test_governing_shift_names_previous_and_new():
    before = Scorecard(entries=(_sf("bending", 1.6, 1.5), _sf("bearing", 3.0, 1.5)))
    # A thicker flange relaxes bending; bearing now governs.
    after = Scorecard(entries=(_sf("bending", 3.2, 1.5), _sf("bearing", 1.7, 1.5)))
    shift = after.governing_shift(before)
    assert isinstance(shift, GoverningChange)
    assert shift.previous == "bending"
    assert shift.current == "bearing"
    assert "bending" in str(shift) and "bearing" in str(shift)


def test_governing_shift_is_none_when_the_same_check_still_governs():
    before = Scorecard(entries=(_sf("bending", 1.6, 1.5), _sf("bearing", 3.0, 1.5)))
    after = Scorecard(entries=(_sf("bending", 1.55, 1.5), _sf("bearing", 3.1, 1.5)))
    assert after.governing_shift(before) is None


def test_governing_shift_is_none_without_a_safety_factor_check():
    before = Scorecard(entries=(_entry("note", CheckStatus.PASS),))
    after = Scorecard(entries=(_sf("bending", 1.6, 1.5),))
    assert after.governing_shift(before) is None


def test_a_nan_requirement_is_not_evaluated_rather_than_a_pass():
    # The isnan guard covered `computed` only. A NaN *requirement* makes both `computed <
    # required` and `computed > upper` False, so control fell to the PASS else-branch: a
    # check judged against an unknown minimum reported green.
    nan = float("nan")
    entry = ScorecardEntry.from_safety_factor("bending", computed=2.0, required=nan)
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert not entry.passed
    assert "NaN" in entry.detail
    # The computed number survives on the entry — it was the requirement that was unknown.
    assert entry.safety_factor == 2.0

    # Same trap on the upper band: a NaN upper silently disabled the OVER_MARGIN check.
    banded = ScorecardEntry.from_safety_factor("bending", computed=9.0, required=1.5, upper=nan)
    assert banded.status is CheckStatus.NOT_EVALUATED
    assert "upper" in banded.detail

    # An in-range call still answers normally — the guard did not swallow the good path.
    assert (
        ScorecardEntry.from_safety_factor("bending", computed=2.0, required=1.5).status
        is CheckStatus.PASS
    )
    assert (
        ScorecardEntry.from_safety_factor("bending", computed=9.0, required=1.5, upper=4.0).status
        is CheckStatus.OVER_MARGIN
    )


def test_a_failing_check_outranks_a_check_that_could_not_run():
    # The blocking precedence is FAIL > NOT_EVALUATED > PASS. Only the second half was
    # pinned; swapping the FAIL and NOT_EVALUATED ranks left the whole suite green, and
    # under that swap a card holding both points the reviewer at the gap instead of at the
    # thing that blocks.
    card = Scorecard(
        entries=(
            _entry("could not run", CheckStatus.NOT_EVALUATED),
            _entry("bolt shear", CheckStatus.FAIL),
        )
    )
    assert card.governing().name == "bolt shear"
    assert card.governing().status is CheckStatus.FAIL
    # And both still outrank a passing check carrying a real utilization.
    with_pass = Scorecard(
        entries=(_sf("bending", 1.51, 1.5), _entry("could not run", CheckStatus.NOT_EVALUATED))
    )
    assert with_pass.governing().name == "could not run"


def test_the_governing_ranking_is_total_and_agrees_with_the_cards_own_roll_up():
    """The gate that would have caught the missing over-margin rung.

    `governing()` ranks by status, and the ranking's whole justification is that it mirrors
    the precedence `Scorecard.status` rolls up with. That was asserted in a docstring and
    by nothing else — the ranking had three branches for four statuses and the suite was
    green. So the ordering is derived here from the roll-up itself rather than restated: for
    every ordered pair, a card holding both must roll up to the higher-ranked one, and the
    higher-ranked one must be what governs.

    Total, too. An if-chain ending in a bare `return 0` answers a status nobody has thought
    about with the passing rung; a fifth member of the enumeration must be a KeyError here.
    """
    import itertools

    from anvilate.scorecard import _STATUS_RANK

    assert set(_STATUS_RANK) == set(CheckStatus), (
        "every status needs a rung; a missing one silently ranks as passing"
    )
    assert len(set(_STATUS_RANK.values())) == len(CheckStatus), "the rungs must be distinct"

    for low, high in itertools.permutations(CheckStatus, 2):
        if _STATUS_RANK[low] >= _STATUS_RANK[high]:
            continue
        card = Scorecard(entries=(_entry("lower", low), _entry("higher", high)))
        assert card.status is high, (
            f"{high.value} outranks {low.value} in the governing ranking, so a card "
            f"holding both must roll up to {high.value}, not {card.status.value}"
        )
        assert card.governing().name == "higher"


def test_an_over_margin_card_does_not_name_a_passing_check_as_governing():
    """The rung that was missing, and the one that mattered.

    `Scorecard.status` rolls up FAIL > NOT_EVALUATED > OVER_MARGIN > PASS. The ranking
    behind `governing()` had three rungs, not four, so an over-margin check sat on the
    passing rung and was separated from real passes by utilization alone — and an
    over-margin check has a LOW utilization by definition, because that is what being
    over-engineered means. It therefore lost to every ordinary passing check, every time.

    Reachable from an ordinary document: a spec declaring `constraints.max_safety_factor`
    has the band applied to every entry, and `anvilate check` printed

        padeye: OVER_MARGIN
          over_margin  padeye net tension ... over-engineered
          pass         padeye pin bearing
          governing:   padeye pin bearing (pass)

    — a card naming, as the check to look at, the one check that is not why it says what
    it says.
    """
    over = ScorecardEntry.from_safety_factor("net tension", computed=6.67, required=2.0, upper=4.0)
    card = Scorecard(entries=(over, _sf("pin bearing", 2.4, 2.0)))
    assert card.status is CheckStatus.OVER_MARGIN
    assert card.governing().name == "net tension"
    assert card.governing().status is CheckStatus.OVER_MARGIN

    # And the rung sits BELOW the two blocking ones, not above them.
    for blocking in (CheckStatus.FAIL, CheckStatus.NOT_EVALUATED):
        outranked = Scorecard(entries=(over, _entry("blocked", blocking)))
        assert outranked.governing().name == "blocked"


def test_the_most_over_engineered_check_governs_an_over_margin_card():
    """Within the over-margin rung the tie-break inverts, because the limit being passed
    is the top of the band: furthest past it is the LOWEST utilization, not the highest.

    Taking the plain maximum would name the *least* over-engineered of the over-margin
    checks — the one with the least to give back.
    """
    mild = ScorecardEntry.from_safety_factor("mild", computed=4.5, required=2.0, upper=4.0)
    gross = ScorecardEntry.from_safety_factor("gross", computed=40.0, required=2.0, upper=4.0)
    assert gross.utilization < mild.utilization
    for entries in ((mild, gross), (gross, mild)):  # order must not decide it
        assert Scorecard(entries=entries).governing().name == "gross"


def test_governing_shift_reports_a_move_off_a_check_carrying_no_safety_factor():
    # governing() is deliberately widened so a blocking check with no safety factor can
    # govern; governing_shift fed that same None into a `float` field and raised a
    # ValidationError on exactly the revision it exists to describe.
    before = Scorecard(
        entries=(_entry("floor deflection", CheckStatus.FAIL), _sf("bending", 2.0, 1.5))
    )
    after = Scorecard(
        entries=(_entry("floor deflection", CheckStatus.PASS), _sf("bending", 1.6, 1.5))
    )
    shift = after.governing_shift(before)
    assert isinstance(shift, GoverningChange)
    assert shift.previous == "floor deflection"
    assert shift.previous_utilization is None
    assert shift.current == "bending"
    assert shift.current_utilization == pytest.approx(1.5 / 1.6, rel=1e-9)
    # It renders without crashing, and says the absence out loud rather than printing 0.00.
    assert "util —" in str(shift)
    assert "util 0.94" in str(shift)

    # Symmetric case: the move is ONTO the factorless blocking check.
    back = before.governing_shift(after)
    assert back.current_utilization is None
    assert "util —" in str(back)


# -- uncertainty annotation and fragility --------------------------------------


def _margin(shortfall: float):
    from anvilate.uncertainty import MarginUncertainty, Sensitivity

    return MarginUncertainty(
        samples=10000,
        seed=1,
        required=1.5,
        mean=1.7,
        std=0.3,
        shortfall_probability=shortfall,
        lower=1.3,
        upper=2.2,
        coverage=0.9,
        sensitivities=(Sensitivity(name="load", variance_share=1.0),),
    )


def test_fragile_flags_a_nominal_pass_with_a_material_shortfall():
    # A deterministic PASS whose attached distribution fails 20% of the time.
    entry = ScorecardEntry.from_safety_factor("bracket", computed=1.7, required=1.5).model_copy(
        update={"uncertainty": _margin(0.20)}
    )
    assert entry.status is CheckStatus.PASS  # deterministic verdict is unchanged
    assert entry.is_fragile()  # but flagged fragile under scatter
    assert not entry.is_fragile(threshold=0.5)  # threshold is configurable


def test_check_without_a_distribution_is_never_fragile():
    # No-op: a check with no attached distribution is never flagged.
    entry = ScorecardEntry.from_safety_factor("bracket", computed=1.7, required=1.5)
    assert entry.uncertainty is None
    assert not entry.is_fragile()


def test_scorecard_collects_fragile_checks_without_changing_status():
    card = Scorecard(
        entries=(
            _sf("solid", 3.0, 1.5),
            ScorecardEntry.from_safety_factor("fragile", computed=1.7, required=1.5).model_copy(
                update={"uncertainty": _margin(0.20)}
            ),
        )
    )
    # The deterministic roll-up still passes; fragility is a separate warning.
    assert card.status is CheckStatus.PASS
    assert card.passed
    assert [e.name for e in card.fragile()] == ["fragile"]


def test_a_nan_safety_factor_is_not_evaluated_rather_than_a_pass() -> None:
    """NaN compares False against everything, so it fell through to the PASS branch.

    ``from_safety_factor`` is the single funnel every screen in the library puts its
    float through, so one NaN upstream became a clean green anywhere -- and it did not
    even show up in ``not_evaluated()``, so nothing flagged the gap.
    """
    entry = ScorecardEntry.from_safety_factor("x", computed=float("nan"), required=2.0)
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert not entry.passed
    card = Scorecard(entries=(entry,))
    assert card.status is CheckStatus.NOT_EVALUATED
    assert [e.name for e in card.not_evaluated()] == ["x"]


def test_a_negative_safety_factor_governs_instead_of_ranking_below_every_pass() -> None:
    """utilization = required/computed went NEGATIVE for a negative safety factor.

    That ranked the worst check below every passing one, so ``governing()`` named a
    PASSING check as governing in a report whose overall status was FAIL -- pointing the
    reviewer at the wrong row. A zero factor was already treated as infinitely utilized;
    a negative one is strictly worse.
    """
    overstressed = ScorecardEntry.from_safety_factor("overstressed", computed=-0.5, required=2.0)
    fine = ScorecardEntry.from_safety_factor("fine", computed=3.0, required=2.0)
    assert overstressed.utilization == float("inf")
    assert Scorecard(entries=(overstressed, fine)).governing().name == "overstressed"
    # A zero factor keeps the behavior it already had, and ordinary ranking is untouched.
    assert ScorecardEntry.from_safety_factor("z", computed=0.0, required=2.0).utilization == float(
        "inf"
    )
    tight = ScorecardEntry.from_safety_factor("tight", computed=1.6, required=2.0)
    assert Scorecard(entries=(fine, tight)).governing().name == "tight"


def test_a_failing_check_without_a_safety_factor_still_governs() -> None:
    """governing() ranked only entries carrying a safety factor, and dropped the rest.

    A deflection or serviceability check is built as a bare entry with no safety factor,
    so its utilization is None and it fell out of the ranking entirely. A card could then
    FAIL on a beam 5x over its deflection limit and name a *passing* strength check as
    governing -- the same misdirection as the negative-safety-factor door above, through
    the wider of the two openings.
    """
    over = ScorecardEntry(
        name="deflection",
        status=CheckStatus.FAIL,
        detail="50.000 mm vs limit 10.000 mm",
    )
    fine = ScorecardEntry.from_safety_factor("bending", computed=3.0, required=1.5)
    card = Scorecard(entries=(over, fine))
    assert card.status is CheckStatus.FAIL
    assert over.utilization is None
    assert card.governing().name == "deflection"

    # A check that could not run outranks a pass for the same reason, and a card with
    # nothing blocking still ranks purely by utilization.
    unrun = ScorecardEntry(name="weld", status=CheckStatus.NOT_EVALUATED, detail="no throat given")
    assert Scorecard(entries=(unrun, fine)).governing().name == "weld"
    tight = ScorecardEntry.from_safety_factor("tight", computed=1.6, required=1.5)
    assert Scorecard(entries=(fine, tight)).governing().name == "tight"
    # Among failures, the one furthest past its limit still wins.
    worst = ScorecardEntry.from_safety_factor("worst", computed=0.2, required=1.5)
    assert Scorecard(entries=(over, worst)).governing().name == "worst"
    # Nothing blocking and no safety factor anywhere is still None.
    clean = ScorecardEntry(name="note", status=CheckStatus.PASS, detail="informational")
    assert Scorecard(entries=(clean,)).governing() is None


def test_an_unavailable_factor_keeps_both_the_requirement_and_the_band():
    """The ``computed is None`` branch used to drop both numbers, so a gap in an exported
    scorecard could not say what it would have been judged against. A test that pinned only
    the lower bound left the band half of the same regression free to come back: a
    not-evaluated banded check would export its minimum and silently lose its target."""
    entry = ScorecardEntry.from_safety_factor(
        "plate tear-out", computed=None, required=2.0, upper=4.0
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert entry.required_safety_factor == pytest.approx(2.0)
    assert entry.upper_safety_factor == pytest.approx(4.0)
    # And it is still not a pass, and still carries no factor of its own.
    assert entry.passed is False
    assert entry.safety_factor is None


# --- The one-line rendering, which had no test at all ----------------------------------


def test_the_card_prints_the_two_facts_it_asks_a_reader_to_report():
    """`print(card)` is the lazy path, and it dropped half the answer.

    The rule for using a scorecard is "report `status` and `governing()`, not an impression
    of how the calculation went". The one-liner gave the first and not the second, so a
    reader doing the obvious thing learned that something failed and not which check to fix
    — the whole of what the card was assembled to tell them. Nothing asserted this string
    before, which is how it stayed half an answer.
    """
    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("net tension", computed=3.3, required=2.0),
            ScorecardEntry.from_safety_factor("pin bearing", computed=1.5, required=2.0),
        )
    )
    assert str(card) == "scorecard FAIL (2 checks); governing: pin bearing"


def test_a_passing_card_names_its_tightest_check_too():
    """On a pass the governing entry is the tightest one, which is the next question."""
    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("net tension", computed=3.3, required=2.0),
            ScorecardEntry.from_safety_factor("pin bearing", computed=2.1, required=2.0),
        )
    )
    assert str(card) == "scorecard PASS (2 checks); governing: pin bearing"


def test_a_check_that_could_not_run_is_counted_in_the_one_liner():
    """ "2 checks" over a card where one of them did not run is a true sentence that reads
    as a part screened twice."""
    card = Scorecard(
        entries=(
            ScorecardEntry(name="T0 geometry", status=CheckStatus.NOT_EVALUATED, detail="none"),
            ScorecardEntry.from_safety_factor("pin bearing", computed=2.1, required=2.0),
        )
    )
    rendered = str(card)
    assert rendered == "scorecard NOT_EVALUATED (2 checks, 1 not evaluated); governing: T0 geometry"


def test_an_empty_card_names_no_governing_check_rather_than_inventing_one():
    assert str(Scorecard()) == "scorecard NOT_EVALUATED (0 checks)"


def test_a_serialised_scorecard_carries_its_verdict():
    """The document a consumer receives used to be the checks and nothing else.

    `Scorecard.status` was a plain property, so `model_dump` dropped it — and the dump is
    what the attested `scorecard.json` artifact is, what the `scorecard` inside a signed
    predicate is, and what `anvilate check --format json` prints. A quality system, a
    verifier, and a CI job all got `{"entries": [...]}` and were left to rebuild the roll-up.

    **The roll-up is not a maximum**, which is what makes that dangerous rather than
    inconvenient. An *empty* card is NOT_EVALUATED; the obvious reimplementation — the worst
    status among the entries — has nothing to take a worst of and reports a pass over no
    checks. That is the silent green this library exists to refuse, produced by reading its
    own output.
    """
    import json

    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    card = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor("bending", computed=2.4, required=2.0),
            ScorecardEntry.from_safety_factor("bearing", computed=None, required=2.0),
        )
    )
    dumped = card.model_dump(mode="json")
    assert dumped["status"] == card.status.value == CheckStatus.NOT_EVALUATED.value
    assert json.loads(card.model_dump_json())["status"] == card.status.value

    # The case a consumer's own roll-up gets wrong, stated as a test rather than as prose.
    empty = Scorecard()
    assert empty.model_dump(mode="json") == {"entries": [], "status": "not_evaluated"}

    # Dump-only: a card read back from its own document is the same card, and `status` is
    # not something a caller can assert into a document that disagrees with its checks.
    assert Scorecard.model_validate(dumped) == card
    assert (
        Scorecard.model_validate({**dumped, "status": "pass"}).status is CheckStatus.NOT_EVALUATED
    )


def test_the_published_scorecard_contract_requires_the_verdict():
    """A schema that only describes `entries` describes a document with no verdict in it.

    Held against the released artifact rather than the live model: a client resolves the
    versioned URL, and that file is what it gets.
    """
    import json as json_module
    from pathlib import Path

    from anvilate.contracts import SCORECARD_SCHEMA_VERSION

    released = (
        Path(__file__).resolve().parent.parent
        / "docs"
        / "api"
        / "schemas"
        / "released"
        / f"scorecard-{SCORECARD_SCHEMA_VERSION}.json"
    )
    schema = json_module.loads(released.read_text(encoding="utf-8"))
    assert "status" in schema["properties"], "the published contract describes no verdict"
    assert "status" in schema.get("required", []), (
        "a verdict a document may omit is one a consumer has to cope with missing"
    )
    # And 1.0.0 stays what it was: a client pinned to it must not receive different content.
    old = released.with_name("scorecard-1.0.0.json")
    if old.exists():
        assert "status" not in json_module.loads(old.read_text())["properties"]


def test_a_failing_detail_never_prints_two_equal_numbers():
    """A FAIL whose own figures show no shortfall.

    At two fixed decimal places, a safety factor of 1.999 against a required 2.0 rendered as
    ``safety factor 2.00 vs required minimum 2.00`` — a blocking verdict contradicted by the
    numbers inside it, on the near-miss an engineer most needs to read correctly. The
    over-margin branch beside it had been widened for exactly this and the failing branch had
    not, so the fix written for one contradiction never reached the other.

    Swept across the boundary rather than spot-checked, because the defect only appears where
    the two figures are within half a printed place of each other.
    """
    import re

    from anvilate.scorecard import CheckStatus, ScorecardEntry

    printed = re.compile(r"safety factor (-?[\d.]+) vs required minimum (-?[\d.]+)")
    checked = 0
    for required in (1.0, 1.5, 1.67, 2.0, 2.5, 3.0):
        for delta in (-0.5, -1e-2, -1e-3, -1e-4, -1e-5, -1e-9, 0.0, 1e-9, 1e-3, 0.5):
            entry = ScorecardEntry.from_safety_factor(
                "bending", computed=required + delta, required=required
            )
            match = printed.search(entry.detail)
            if match is None:  # the over-margin branch writes a different sentence
                continue
            checked += 1
            shown, minimum = (float(group) for group in match.groups())
            failed = entry.status is CheckStatus.FAIL
            assert failed == (shown < minimum), (
                f"the card says {entry.status.value} and the line reads {entry.detail!r}, "
                "which is the opposite"
            )
    assert checked > 40, f"only {checked} details were rendered; the sweep found too few"

    # And the ordinary case keeps conventional precision: widening every line to nine places
    # to fix the near-miss would be a different rendering defect.
    ordinary = ScorecardEntry.from_safety_factor("bending", computed=1.5, required=2.0)
    assert ordinary.detail == "safety factor 1.50 vs required minimum 2.00"


def test_every_verdict_the_examples_print_agrees_with_its_own_numbers():
    """The same property over the rendered corpus rather than the renderer.

    490 examples print 217 lines that state a verdict beside the two numbers behind it. A
    line whose status and figures disagree is the failure this library exists to make
    impossible, at the surface a reader actually reads — and nothing had ever compared the
    two halves of one.
    """
    import io
    import re
    import runpy
    from contextlib import redirect_stdout
    from pathlib import Path

    shapes = (
        (True, re.compile(r"safety factor (-?[\d.]+) vs required minimum (-?[\d.]+)")),
        (True, re.compile(r"fundamental (-?[\d.]+) \S+ vs required minimum (-?[\d.]+)")),
        (False, re.compile(r"deflection (-?[\d.]+) \S+ vs limit (-?[\d.]+)")),
    )
    status = re.compile(r"\[(PASS|FAIL|OVER_MARGIN|NOT_EVALUATED)\]")

    examples = Path(__file__).resolve().parent.parent / "examples"
    checked, wrong = 0, []
    for path in sorted(examples.glob("*.py")):
        buffer = io.StringIO()
        try:
            with redirect_stdout(buffer):
                namespace = runpy.run_path(str(path))
                main = namespace.get("main")
                if callable(main):
                    main()
        except Exception:  # noqa: BLE001 - test_examples.py owns whether they run at all
            continue
        for line in buffer.getvalue().splitlines():
            verdict = status.search(line)
            if verdict is None:
                continue
            for at_least, pattern in shapes:
                found = pattern.search(line)
                if found is None:
                    continue
                left, right = (float(group) for group in found.groups())
                holds = left >= right if at_least else left <= right
                checked += 1
                if (verdict.group(1) in ("PASS", "OVER_MARGIN")) != holds:
                    wrong.append(f"{path.name}: {line.strip()}")

    assert checked > 150, f"only {checked} rendered verdicts were found across the examples"
    assert not wrong, "printed verdicts contradicted by their own figures:\n  " + "\n  ".join(
        wrong[:20]
    )


def test_no_scorecard_detail_that_argues_from_a_comparison_rounds_past_it():
    """The same defect, swept across every detail in the library that renders a comparison.

    Three had it. `from_safety_factor`'s failing branch, `deflection_scorecard` — one of the
    two checks the README's own quickstart shows — and the junction-rise screen, which
    printed at *one* fixed place and so hid a shortfall anywhere inside 0.05 K.

    Each is swept across its own boundary, because a corpus never lands in the band: 217
    verdict lines across 490 examples are all consistent, and all three of these were wrong.
    """
    import re

    from anvilate.analysis import deflection_scorecard, junction_temperature_scorecard
    from anvilate.scorecard import CheckStatus, ScorecardEntry
    from anvilate.units import Quantity

    def _pair(detail: str) -> tuple[float, float]:
        """The two figures a detail states, in the order it states them."""
        found = re.findall(r"(-?\d+(?:\.\d+)?)", detail)
        assert len(found) >= 2, detail
        return float(found[0]), float(found[1])

    deltas = (-0.5, -1e-2, -1e-3, -1e-4, -5e-5, -1e-9, 1e-9, 5e-5, 1e-3, 0.5)
    checked = 0

    for required in (1.0, 1.5, 2.0):
        for delta in deltas:
            entry = ScorecardEntry.from_safety_factor(
                "bending", computed=required + delta, required=required
            )
            if "vs required minimum" not in entry.detail:
                continue
            shown, minimum = _pair(entry.detail)
            checked += 1
            assert (entry.status is not CheckStatus.FAIL) == (shown >= minimum), entry.detail

    for limit in (4.0, 15.0):
        for delta in deltas:
            entry = deflection_scorecard(
                "tip",
                deflection=Quantity(magnitude=limit + delta, unit="mm"),
                limit=Quantity(magnitude=limit, unit="mm"),
            )
            shown, allowed = _pair(entry.detail)
            checked += 1
            assert (entry.status is not CheckStatus.FAIL) == (shown <= allowed), entry.detail

    for allowable in (40.0, 85.0):
        for delta in deltas:
            entry = junction_temperature_scorecard(
                name="die",
                power=Quantity(magnitude=(allowable + delta) / 10.0, unit="W"),
                thermal_resistance=Quantity(magnitude=10.0, unit="K/W"),
                allowable_temperature_rise=Quantity(magnitude=allowable, unit="K"),
                required=1.0,
            )
            shown, allowed = _pair(entry.detail)
            checked += 1
            assert (entry.status is not CheckStatus.FAIL) == (shown <= allowed), entry.detail

    assert checked > 50, f"only {checked} details were rendered; the sweep found too few"

    # And an ordinary margin still reads at conventional precision, or the repair for the
    # near-miss is a different rendering defect applied to every line.
    assert (
        deflection_scorecard(
            "tip",
            deflection=Quantity(magnitude=4.8, unit="mm"),
            limit=Quantity(magnitude=15.0, unit="mm"),
        ).detail
        == "deflection 4.800 mm vs limit 15.000 mm"
    )


def test_an_entry_can_be_re_judged_against_a_band_it_was_not_built_with():
    """A document declares the band once and the packs take it one screen at a time — one of
    the twenty-four did when the field shipped.

    So the band is applied to the entry, which every screen produces. What has to hold is that
    re-judging goes through the same funnel as building: the over-margin sentence, the
    precision that keeps the figures apart, and the NaN traps all live in
    `from_safety_factor`, and a second copy of them here would be a second place to drift.
    """
    cited = ScorecardEntry.from_safety_factor("bending", computed=9.0, required=2.0).model_copy(
        update={"reference": "AISC 360-22 F2"}
    )

    over = cited.with_upper_band(4.0)
    assert over.status is CheckStatus.OVER_MARGIN
    assert (
        over.detail == "safety factor 9.00 exceeds target band 2.00–4.00 by 5.00 — over-engineered"
    )
    assert over.upper_safety_factor == 4.0
    # The things the funnel does not take are carried across rather than lost.
    assert over.reference == "AISC 360-22 F2"

    # A check inside the band keeps the words its screen chose, and only gains the band.
    inside = ScorecardEntry.from_safety_factor("shear", computed=3.0, required=2.0).model_copy(
        update={"detail": "shear governs at the coped end"}
    )
    banded = inside.with_upper_band(4.0)
    assert banded.status is CheckStatus.PASS
    assert banded.detail == "shear governs at the coped end"
    assert banded.upper_safety_factor == 4.0

    # An entry that is not a safety-factor check is returned unchanged.
    material = ScorecardEntry(name="material resolution", status=CheckStatus.PASS, detail="ok")
    assert material.with_upper_band(4.0) is material

    # And a screen that built the band in itself gets the same verdict either way.
    built_in = ScorecardEntry.from_safety_factor("bending", computed=9.0, required=2.0, upper=4.0)
    assert built_in.status is over.status and built_in.detail == over.detail


# --- a check that has no formula says so itself -------------------------------------------
#
# The registry that recorded this was keyed by citation, and a clause cited by a computing
# check and by an exempt one is one line there. The declaration is on the entry now, so the
# two can differ; these pin what the entry will and will not let a check claim.


def test_a_reason_that_says_nothing_is_refused():
    """A blank reason is the silence the declaration replaces, dressed as a declaration."""
    for blank in ("", "   ", "\n"):
        with pytest.raises(ValidationError, match="needs a stated reason"):
            Underived(kind=DerivationAbsence.LOOKUP, reason=blank)


def test_an_entry_may_not_both_show_its_work_and_say_it_has_none():
    derivation = Derivation(
        symbolic="n = R / S",
        inputs=(
            SymbolValue(symbol="R", description="capacity", value=Quantity.parse("100 kN")),
            SymbolValue(symbol="S", description="demand", value=Quantity.parse("50 kN")),
        ),
        result=SymbolValue(symbol="n", description="margin", value=2.0),
        citation="ASME BTH-1 §3-1.4 (Service Class)",
    )
    declared = Underived(kind=DerivationAbsence.LOOKUP, reason="an exemption, not a margin")
    with pytest.raises(ValidationError, match="both a derivation and a reason it has none"):
        ScorecardEntry(
            name="fatigue",
            status=CheckStatus.PASS,
            detail="",
            derivation=derivation,
            underived=declared,
        )

    # And on the path the library actually uses. Every pack finishes an entry by copying a
    # citation and a derivation onto it, and `model_copy` runs no validator of its own — so
    # without `RevalidatedModel` beneath the entry this rule would be enforced everywhere
    # except where entries are really built.
    stated = ScorecardEntry(name="fatigue", status=CheckStatus.PASS, detail="", underived=declared)
    with pytest.raises(ValidationError, match="both a derivation and a reason it has none"):
        stated.model_copy(update={"derivation": derivation})


def test_a_computed_safety_factor_may_not_declare_itself_a_lookup():
    """The anti-relabelling rule, mechanical rather than a matter of wording — and it
    applies to LOOKUP alone, which is the half that is provable from the data.

    A lookup claims there is no arithmetic between its two numbers, and a computed safety
    factor sitting between them disproves that on its face.

    The wider version of this rule was wrong, and the case that showed it is real: the
    BS 7910 load-line margin is the scale at which a ray crosses the Option 1 curve, found
    by bisection because the curve bends. It is a safety factor with no quotient anywhere
    in it, and the wide rule refused it the one declaration that describes it. NUMERIC_RESULT
    therefore has no mechanical test — only its stated reason can say the value was solved
    rather than evaluated — and a check whose factor really is capacity over demand is
    still refused, because it owes that line.
    """
    entry = ScorecardEntry.from_safety_factor("fatigue", computed=2.0, required=1.0)
    with pytest.raises(ValidationError, match="no arithmetic between its two numbers"):
        entry.model_copy(
            update={
                "underived": Underived(
                    kind=DerivationAbsence.LOOKUP, reason="the standard exempts it"
                )
            }
        )
    solved = entry.model_copy(
        update={
            "underived": Underived(
                kind=DerivationAbsence.NUMERIC_RESULT,
                reason="the margin is where a ray crosses a bent curve, solved by bisection",
            )
        }
    )
    assert solved.underived.kind is DerivationAbsence.NUMERIC_RESULT


def test_a_stated_reason_survives_being_re_judged_against_a_band():
    """`with_upper_band` rebuilds through `from_safety_factor`, which knows none of this.

    Whatever the funnel does not take has to be carried across explicitly, and a dropped
    declaration turns a check that says why it has no work into one that silently has none.
    Only a non-safety-factor entry can hold one, so the band leaves it alone — which is
    exactly the case a `is self` shortcut would pass without carrying anything.
    """
    declared = Underived(
        kind=DerivationAbsence.NUMERIC_RESULT,
        reason="the peak is a root of the elastic curve, solved rather than evaluated",
    )
    entry = ScorecardEntry(
        name="tip deflection",
        status=CheckStatus.PASS,
        detail="deflection 3.000 mm vs limit 5.000 mm",
        reference="AISC 360-16 §L3",
        underived=declared,
    )
    assert entry.with_upper_band(4.0).underived == declared

    # The carrying path proper: an entry that IS a safety-factor check is rebuilt, and the
    # rebuild has to bring the fields the funnel does not know about.
    rebuilt = ScorecardEntry.from_safety_factor("bending", computed=9.0, required=2.0).model_copy(
        update={"reference": "AISC 360-16 §F2"}
    )
    assert rebuilt.with_upper_band(4.0).reference == "AISC 360-16 §F2"


def test_the_report_prints_the_stated_reason_beside_the_fallback_label():
    """A reason nothing renders is a field, not an answer — and neither is a kind.

    `derivation not rendered` alone tells a reviewer that work is missing and not whether
    anyone owes it — an exemption and an unwritten closed form print the same three words.
    Appending the reason was the first half of the answer and it left the sentence OPENING
    with those three words either way, so a reader skimming a column of labels still read
    "work is missing" over a check that is finished. `kind` is the field that decides, it
    reached the JSON, and no rendering had ever shown it.
    """
    from anvilate.report import ReportSection

    exempt = ReportSection(
        entry=ScorecardEntry(
            name="fatigue",
            status=CheckStatus.PASS,
            detail="Service Class 0 carries no fatigue analysis requirement",
            underived=Underived(
                kind=DerivationAbsence.LOOKUP, reason="the standard's own exemption"
            ),
        )
    )
    assert exempt.fallback_label == (
        "no formula to render — a lookup, not a calculation: the standard's own exemption"
    )

    # The other member, because a label keyed on a kind that renders one of two is a label
    # that was never asked about the second.
    solved = exempt.model_copy(
        update={
            "entry": exempt.entry.model_copy(
                update={
                    "underived": Underived(
                        kind=DerivationAbsence.NUMERIC_RESULT, reason="the root of an equation"
                    )
                }
            )
        }
    )
    assert solved.fallback_label == (
        "no formula to render — a numeric result, solved rather than evaluated: "
        "the root of an equation"
    )
    assert solved.fallback_label != exempt.fallback_label, "the kind moved and the label did not"

    silent = ReportSection(entry=ScorecardEntry(name="fatigue", status=CheckStatus.PASS, detail=""))
    assert silent.fallback_label == "derivation not rendered"


def test_a_scorecard_read_from_outside_is_bounded_on_every_axis_a_document_has():
    """A scorecard is a front door, and until now it was the unbounded one.

    Three routes reach `Scorecard.model_validate` with content this library did not write:
    `anvilate verify` reads the scorecard out of a signed attestation predicate, and two MCP
    tools read one back out of a subject store. Every bound the Design Spec's front door
    grew — a wall of text, a collection nothing can render, nesting past what any serialiser
    survives — applied to a spec and to nothing else, and a scorecard travels into exactly
    the same renderings, exports and signatures. A 2 MB `detail` was accepted, and 200,000
    entries in 2.2 seconds.

    The finite-number rule is deliberately NOT among them, and that is not an oversight: a
    check with zero demand reports an infinite safety factor, this library records one in a
    derivation on purpose, and `tests/test_report.py` pins a calc record carrying one
    reloading. An infinite requirement is not a requirement; an infinite result is an answer.
    """
    from anvilate._models import _MAX_COLLECTION_ITEMS, _MAX_STRING_LENGTH

    def entry(**over: object) -> dict[str, object]:
        return {"name": "safety factor", "status": "pass", "detail": "2.03 vs 1.50", **over}

    # A control AT each bound, not a tiny one: a control that passes a bound mutated down to
    # ten proves nothing about the bound the library actually states.
    Scorecard.model_validate({"entries": [entry(detail="A" * _MAX_STRING_LENGTH)]})
    Scorecard.model_validate({"entries": [entry()] * _MAX_COLLECTION_ITEMS})

    with pytest.raises(ValidationError, match="does not state a string longer") as wall:
        Scorecard.model_validate({"entries": [entry(detail="A" * (_MAX_STRING_LENGTH + 1))]})
    assert "detail" in str(wall.value), "the refusal does not name the field to look at"

    with pytest.raises(ValidationError, match="does not state a collection of more"):
        Scorecard.model_validate({"entries": [entry()] * (_MAX_COLLECTION_ITEMS + 1)})

    # An infinite *result* still travels, which is the whole of the distinction above.
    assert Scorecard.model_validate({"entries": [entry(safety_factor=float("inf"))]}).passed


def test_the_bound_reaches_the_models_a_scorecard_only_holds():
    """Bounding the card and the entry and stopping there is the version that does nothing.

    The walk trusts a sub-model to have checked itself, so a `Derivation`, a `SymbolValue` or
    a `MarginUncertainty` that nothing had opted in was skipped in silence — and the longest
    text a scorecard carries is a derivation's, not an entry's. `tests/test_contract.py`
    holds the whole reachable graph to this; these are the two the exemption would have been
    easiest to leave open.
    """
    from anvilate._models import _MAX_STRING_LENGTH

    wall = "A" * (_MAX_STRING_LENGTH + 1)
    with pytest.raises(ValidationError, match="does not state a string longer"):
        SymbolValue(symbol="F", description=wall, value=1.0)
    with pytest.raises(ValidationError, match="does not state a string longer"):
        Underived(kind=DerivationAbsence.LOOKUP, reason=wall)


def test_the_string_bound_is_clear_of_every_scorecard_this_repository_screens():
    """A bound picked out of the air is a bound that refuses a real card one day.

    Measured over the cards the shipped example specs actually produce, walked to the leaves
    so a derivation's symbolic line and an uncertainty's citation are in the sample too.
    Reported at a quarter of the bound, because a rule that fires once the bound is reached
    fires after the first real scorecard has been refused.
    """
    from pathlib import Path

    from anvilate._models import _MAX_COLLECTION_ITEMS, _MAX_STRING_LENGTH
    from anvilate.screening import screen_spec
    from anvilate.spec import load_spec_yaml

    examples = sorted((Path(__file__).resolve().parent.parent / "examples").rglob("*.spec.yaml"))
    assert len(examples) >= 2, f"only {len(examples)} shipped specs were measured"

    longest, widest, where = 0, 0, None
    for path in examples:
        card = screen_spec(load_spec_yaml(path.read_text(encoding="utf-8")))
        stack: list[tuple[str, object]] = [(path.name, card.model_dump(mode="json"))]
        while stack:
            at, node = stack.pop()
            if isinstance(node, dict):
                widest, where = max((widest, where), (len(node), at))
                stack.extend((f"{at}.{k}", v) for k, v in node.items())
            elif isinstance(node, list):
                widest, where = max((widest, where), (len(node), at))
                stack.extend((f"{at}[]", v) for v in node)
            elif isinstance(node, str):
                longest, where = max((longest, where), (len(node), at))

    assert longest >= 20, f"the sweep found nothing longer than {longest}; it read no cards"
    assert widest >= 2, f"the sweep found nothing wider than {widest}; it read no cards"
    assert longest * 4 <= _MAX_STRING_LENGTH, (
        f"{where} states {longest} characters against a bound of {_MAX_STRING_LENGTH}; the "
        f"bound is no longer comfortably clear of the cards this repository screens"
    )
    assert widest * 4 <= _MAX_COLLECTION_ITEMS, (
        f"{where} holds {widest} items against a bound of {_MAX_COLLECTION_ITEMS}; the bound "
        f"is no longer comfortably clear of the cards this repository screens"
    )


def test_a_comparison_sentence_never_contradicts_its_own_verdict() -> None:
    """The sign is dropped where `passes()` drops it, and nowhere else.

    An AT_LEAST comparison of a signed quantity — a clearance left after thermal growth —
    printed `clearance left 0.041 mm vs minimum 0.000 mm` beside the FAIL it was rendered
    with, because the sentence took an absolute value the verdict did not.
    """
    import re

    from anvilate.scorecard import Comparison, LimitSense
    from anvilate.units import Quantity

    interference = Comparison(
        measured=Quantity(magnitude=-0.041, unit="mm"),
        limit=Quantity(magnitude=0.0, unit="mm"),
        sense=LimitSense.AT_LEAST,
        measured_label="clearance left",
        limit_label="minimum",
    )
    assert not interference.passes()
    assert interference.sentence().startswith("clearance left -0.041 mm")

    # AT_MOST is a limit on a magnitude, and both halves still read it that way: a
    # deflection of -5 mm is 5 mm of deflection, and it passes a 6 mm limit.
    deflection = Comparison(
        measured=Quantity(magnitude=-5.0, unit="mm"),
        limit=Quantity(magnitude=6.0, unit="mm"),
        sense=LimitSense.AT_MOST,
        measured_label="deflection",
        limit_label="limit",
    )
    assert deflection.passes()
    assert deflection.sentence().startswith("deflection 5.000 mm")

    # And the property both halves share: whichever figure the sentence prints, the
    # comparison it states agrees with the verdict.
    for comparison in (interference, deflection):
        measured, limit = (
            float(part) for part in re.findall(r"-?\d+\.\d+", comparison.sentence())[:2]
        )
        at_most = comparison.sense is LimitSense.AT_MOST
        stated = measured <= limit if at_most else measured >= limit
        assert stated is comparison.passes()


# --- interaction-quality 2.1: a gap says why, and what would let the check run -----------


def test_a_gap_carries_the_reason_it_was_given() -> None:
    entry = ScorecardEntry.from_safety_factor(
        "pile capacity", computed=None, required=2.0, unavailable="the applied_load is zero"
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert entry.detail == "not evaluated — the applied_load is zero"
    assert entry.required_safety_factor == 2.0


def test_a_zero_demand_on_a_pack_screen_names_the_declaration_to_supply() -> None:
    from anvilate.packs.geotechnical import DrivenPile, screen_driven_pile
    from anvilate.units import Quantity

    pile = DrivenPile(
        diameter=Quantity(magnitude=0.4, unit="m"),
        length=Quantity(magnitude=12.0, unit="m"),
        undrained_shear_strength=Quantity(magnitude=50.0, unit="kPa"),
        adhesion_factor=0.8,
        applied_load=Quantity(magnitude=0.0, unit="kN"),
    )
    (entry,) = screen_driven_pile(pile).entries
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "`applied_load`" in entry.detail


def test_a_site_that_rewrites_its_detail_keeps_the_reason_ahead_of_its_figures() -> None:
    from anvilate.analysis.thermal import junction_temperature_scorecard
    from anvilate.units import Quantity

    entry = junction_temperature_scorecard(
        "driver",
        power=Quantity(magnitude=0.0, unit="W"),
        thermal_resistance=Quantity(magnitude=2.0, unit="K/W"),
        allowable_temperature_rise=Quantity(magnitude=60.0, unit="K"),
        required=1.5,
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert entry.detail.startswith("not evaluated — the temperature rise is zero")
    assert "junction rise 0.0 K" in entry.detail


def test_a_hint_says_which_figure_to_write_in_the_payload_itself():
    """`corrective_value` is not a number that belongs in a document.

    It is the solve plus the margin nudge — `RepairHint.solved(value=36.0)` stores
    36.000000000036 — so a consumer reading the payload has two ways to go wrong with it:
    write it as it stands, or round it itself, which is rounding to the nearest four
    significant figures and lands below the solve half the time. `applied_value` is the
    figure every rendering writes, said once, in the field.

    It has to SERIALISE. The MCP surface is the reader here: an agent holding the JSON
    never calls `__str__`, and a conclusion it can only reach by calling Python does not
    reach it at all.
    """
    hint = RepairHint.solved("thickness", direction=Direction.INCREASE, value=36.0, unit="mm")
    assert hint.corrective_value == pytest.approx(36.0, rel=1e-9)
    assert hint.corrective_value != 36.0  # the nudge is in there
    assert hint.applied_value == 36.01
    payload = hint.model_dump(mode="json")
    assert payload["applied_value"] == 36.01, (
        "applied_value does not reach the payload, so the agent-facing surface is back to "
        "offering corrective_value and nothing else"
    )

    # The line and the field are one answer, not two: the line formats the field.
    assert str(hint) == f"increase thickness to {hint.applied_value:g} mm"

    # A hint with no value has no figure to write, and says so rather than inventing one.
    bare = RepairHint.directional("thickness", direction=Direction.INCREASE)
    assert bare.applied_value is None
    assert bare.model_dump(mode="json")["applied_value"] is None

    # Decreases go the other way, and a whole count is already the figure to write.
    down = RepairHint.solved("span", direction=Direction.DECREASE, value=5.5, unit="m")
    assert down.applied_value == 5.499
    count = RepairHint.solved(
        "luminaire_count", direction=Direction.INCREASE, value=57.0, whole=True
    )
    assert count.applied_value == 57.0
