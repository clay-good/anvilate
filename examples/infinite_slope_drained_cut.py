"""Worked example: a drained infinite-slope stability screen, end to end.

The infinite-slope model is the standard first check on a long, planar hillside or cut
face: it balances the shear strength available on a failure plane parallel to the slope
against the shear the slope's own weight drives along that plane. The model-level screen
(:func:`screen_infinite_slope`) takes the soil and geometry as one object, floors the
effective normal stress at zero when pore pressure would otherwise make it negative, and
returns a scorecard with a pass/fail against the required factor of safety — the call an
agent makes, rather than the bare ``infinite_slope_factor_of_safety`` primitive.

This example screens a **drained cut in a c-φ soil**: cohesion c = 20 kPa, drained friction
angle φ = 30°, unit weight γ = 19 kN/m³, a failure plane at depth z = 2.5 m, and a slope
angle β = 35°, with no water table. The arithmetic is worth seeing because the screen
reproduces it exactly. The weight resolves onto the plane as an effective normal stress
σ' = γ·z·cos²β = 31.87 kPa and a driving shear stress τ_d = γ·z·sinβ·cosβ = 22.32 kPa. The
strength available is c + σ'·tanφ, so the factor of safety is (20 + 31.87·tan30°) / 22.32 =
**1.72**, which clears the 1.5 minimum. The slope is stable, with a modest margin.

Run it directly (``python examples/infinite_slope_drained_cut.py``); ``infinite_slope`` is
also exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.geotechnical import InfiniteSlope, screen_infinite_slope
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity


def _slope() -> InfiniteSlope:
    return InfiniteSlope(
        cohesion=Quantity.parse("20 kPa"),
        friction_angle=30.0,
        unit_weight=Quantity.parse("19 kN/m**3"),
        depth=Quantity.parse("2.5 m"),
        slope_angle=35.0,
    )


def infinite_slope():
    """The drained cut screened for stability on a slope-parallel failure plane."""
    return screen_infinite_slope(_slope())


def _input_magnitude(entry, symbol: str) -> float:
    for item in entry.derivation.inputs:
        if item.symbol == symbol:
            return item.value.to(item.unit).magnitude
    raise KeyError(symbol)


def infinite_slope_figures() -> dict[str, float]:
    """The numbers this example's prose turns on."""
    entry = infinite_slope().entries[0]
    return {
        "slope_safety_factor": entry.safety_factor,
        "effective_normal_stress_kpa": _input_magnitude(entry, "σ'"),
        "driving_shear_stress_kpa": _input_magnitude(entry, "τ_d"),
    }


def main() -> None:
    card = infinite_slope()
    figures = infinite_slope_figures()
    print("--- drained cut: c = 20 kPa, φ = 30°, γ = 19 kN/m³, z = 2.5 m, β = 35°")
    for entry in card.entries:
        factor = f"SF {entry.safety_factor:.2f}" if entry.safety_factor else entry.status.value
        print(f"  {entry.name}: {factor}")
    state = "PASS" if card.status is CheckStatus.PASS else card.status.value
    print(f"  overall: {state}")
    print()
    print(f"effective normal stress on the plane: {figures['effective_normal_stress_kpa']:.1f} kPa")
    print(f"driving shear stress on the plane:    {figures['driving_shear_stress_kpa']:.1f} kPa")
    print(f"factor of safety: {figures['slope_safety_factor']:.2f}")


if __name__ == "__main__":
    main()
