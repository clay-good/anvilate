"""Worked example: a lug pulled along its axis, across it, and at 30 degrees between.

The lug is the one worked in the Air Force *Stress Analysis Manual* (AFFDL-TR-69-42
§9.6): a 2024-T351 plate female lug, 1.00 in hole, 0.50 in thick, 2.50 in wide, with the
hole 1.25 in from the end. Across the grain the plate is good for 64 ksi ultimate and
40 ksi yield at 12% elongation.

Pulled along its axis it is good for 28,558 lbf, and the material tears out ahead of the
pin before the section through the hole breaks — 28,558 lbf against 28,949 lbf, which is
the order the manual gets (it prints 28,600 and 57,898 for the pair of lugs). Both
coefficients are read off charts, so each is declared with the figure and the abscissa it
was read at: K = 1.46 at e/D = 1.25 from
Figure 9-2 and K_n = 0.74 at D/w = 0.40 from Figure 9-4, the same two values §9.6 reads.
The screen recomputes e/D and D/w from the drawing and refuses a coefficient read at any
other lug's ratio.

Pulled across its axis the same lug is much weaker, 17,734 lbf, because the material
beside the hole bends rather than bearing. At 30 degrees the load splits between the two
and the interaction rule R_a^1.6 + R_tr^1.6 = 1 decides: a 20,000 lbf pull leaves a
safety factor of 1.108. The axial component is the bigger of the two ratios, 0.607
against 0.564, but the transverse pound is the expensive one — 10,000 lbf across the lug
spends 0.564 of it where 17,321 lbf along it spends 0.607.

The last part shows the screen declining to answer. Thin the same lug to 0.15 in and
D/t goes past 5, where Figure 9-2 no longer holds and the strength reduction comes from
another chart. The result is NOT_EVALUATED naming the ratio and the limit — not a number
read off the end of a curve.

Run it directly (``python examples/lug_axial_transverse_oblique.py``);
:func:`lug_screens` is also exercised in the test suite.
"""

from __future__ import annotations

from math import cos, radians, sin

from anvilate.analysis import (
    LugChartValue,
    lug_axial_allowable,
    lug_oblique_allowable,
    lug_oblique_scorecard,
    lug_scorecard,
    lug_transverse_allowable,
)
from anvilate.units import Quantity

MANUAL = "AFFDL-TR-69-42 §9.6, the worked female lug"
_LBF = 4.4482216152605

HOLE = Quantity(magnitude=1.00, unit="inch")
WIDTH = Quantity(magnitude=2.50, unit="inch")
EDGE = Quantity(magnitude=1.25, unit="inch")
THICK = Quantity(magnitude=0.50, unit="inch")
THIN = Quantity(magnitude=0.15, unit="inch")
CROSS_GRAIN_ULTIMATE = Quantity(magnitude=64_000.0, unit="psi")
CROSS_GRAIN_YIELD = Quantity(magnitude=40_000.0, unit="psi")
ELONGATION = 0.12
APPLIED = Quantity(magnitude=20_000.0, unit="lbf")
ANGLE = Quantity(magnitude=30.0, unit="degree")

BEARING = LugChartValue(
    value=1.46, read_at=1.25, covers=(0.5, 4.0),
    figure="AFFDL-TR-69-42 Figure 9-2, the allowable uniform axial load coefficient",
    source=MANUAL,
)  # fmt: skip
NET_TENSION = LugChartValue(
    value=0.74, read_at=0.40, covers=(0.0, 1.0),
    figure="AFFDL-TR-69-42 Figure 9-4, the net tension stress coefficient",
    source=MANUAL,
)  # fmt: skip
# Figure 9-8 is not worked in §9.6, so this one is an engineer's reading stated for the
# illustration rather than a value quoted from the manual — which is what the source
# field is for.
TRANSVERSE = LugChartValue(
    value=0.68, read_at=0.90, covers=(0.0, 1.4),
    figure="AFFDL-TR-69-42 Figure 9-8, the transverse ultimate load coefficient",
    source="read off Figure 9-8 at A_av/A_br = 0.90 for this lug's shape",
)  # fmt: skip


def _axial(thickness: Quantity):
    return lug_axial_allowable(
        diameter=HOLE, thickness=thickness, width=WIDTH, edge_distance=EDGE,
        cross_grain_ultimate=CROSS_GRAIN_ULTIMATE, cross_grain_yield=CROSS_GRAIN_YIELD,
        ultimate_tensile=CROSS_GRAIN_ULTIMATE, tensile_yield=CROSS_GRAIN_YIELD,
        ultimate_elongation=ELONGATION, bearing=BEARING, net_tension=NET_TENSION,
    )  # fmt: skip


def _transverse():
    return lug_transverse_allowable(
        diameter=HOLE, thickness=THICK, cross_grain_ultimate=CROSS_GRAIN_ULTIMATE,
        cross_grain_yield=CROSS_GRAIN_YIELD, ultimate_elongation=ELONGATION,
        shape_parameter=0.90, transverse=TRANSVERSE,
    )  # fmt: skip


def lug_screens() -> dict[str, float]:
    """Return the lug's allowables in lbf, the oblique safety factor, and the thin D/t."""
    axial = _axial(THICK)
    transverse = _transverse()
    oblique = lug_oblique_allowable(
        applied_load=APPLIED, angle=ANGLE, axial=axial, transverse=transverse
    )
    bearing, tension = axial.modes
    return {
        "axial_lbf": axial.load / _LBF,
        "bearing_lbf": bearing.load / _LBF,
        "tension_lbf": tension.load / _LBF,
        "transverse_lbf": transverse.load / _LBF,
        # §9.6 reports the net-section strength of the pair of female lugs, not one.
        "manual_pair_tension_lbf": 2 * tension.load / _LBF,
        "applied_lbf": APPLIED.to("N").magnitude / _LBF,
        "axial_component_lbf": APPLIED.to("N").magnitude / _LBF * cos(radians(30.0)),
        "transverse_component_lbf": APPLIED.to("N").magnitude / _LBF * sin(radians(30.0)),
        "axial_ratio": oblique.axial_ratio,
        "transverse_ratio": oblique.transverse_ratio,
        "interaction": oblique.interaction,
        "safety_factor": oblique.factor_of_safety,
        "thin_diameter_to_thickness": (HOLE.to("mm").magnitude / THIN.to("mm").magnitude),
    }


def main() -> None:
    axial = _axial(THICK)
    transverse = _transverse()
    oblique = lug_oblique_allowable(
        applied_load=APPLIED, angle=ANGLE, axial=axial, transverse=transverse
    )
    d = lug_screens()
    print(f"axial allowable {d['axial_lbf']:.1f} lbf ({axial.governing} governs)")
    print(f"  shear-bearing {d['bearing_lbf']:.1f} lbf, net tension {d['tension_lbf']:.1f} lbf")
    print(f"transverse allowable {d['transverse_lbf']:.1f} lbf")
    print(lug_scorecard("lug, axial pull", demand_load=APPLIED, allowable=axial))
    print(lug_oblique_scorecard("lug, pull at 30 degrees", oblique=oblique))
    thin = lug_oblique_allowable(
        applied_load=APPLIED, angle=ANGLE, axial=_axial(THIN), transverse=transverse
    )
    print(lug_oblique_scorecard("thin lug, pull at 30 degrees", oblique=thin))


if __name__ == "__main__":
    main()
