"""Worked example: the fillet weld method is declared, and the two methods disagree.

EN 1993-1-8 gives two checks for a fillet weld. The directional method resolves the force
onto the throat, and the simplified method ignores which way the force runs.

**The same weld, loaded two ways.** A 5 mm throat, 100 mm long, on S355 resists **130.9 kN**
along its length by either method. Turn the load square across the weld and the simplified
method still gives **130.9 kN**, while the directional method gives **160.3 kN**. That is
**1.22** times as much, so a resistance quoted without its method is ambiguous.

**A stronger steel can give a weaker weld.** The correlation factor rises with the grade and
divides the resistance. The S420 weld resists **120.1 kN** along its length, less than the
same weld on S355.

**The second directional inequality is a separate check.** Put S235 at a throat normal
stress of 288 MPa, with no shear. The combined inequality reads **0.80** and passes. The
limit on the normal stress alone reads **1.11** and fails, so checking only the first
inequality would accept this weld.

Run it directly (``python examples/eurocode_fillet_weld.py``);
:func:`eurocode_fillet_weld` is also exercised in the test suite.
"""

from __future__ import annotations

from anvilate.analysis.en1993_welds import (
    FilletWeldMethod,
    WeldedSteelGrade,
    fillet_weld_throat_components,
    fillet_weld_utilisations,
    weld_correlation_factor,
)
from anvilate.units import Quantity

Q = Quantity.parse
_M2 = 1.25
_ULTIMATE = {WeldedSteelGrade.S355: Q("510 MPa"), WeldedSteelGrade.S420: Q("520 MPa")}


def weld_resistance_kn(
    method: FilletWeldMethod, grade: WeldedSteelGrade, *, transverse: bool
) -> float:
    """What a 5 mm x 100 mm weld resists: every check is linear, so scale a 1 kN load."""
    load, none = Q("1 kN"), Q("0 kN")
    normal, across, along = fillet_weld_throat_components(
        transverse_force=load if transverse else none,
        parallel_force=none if transverse else load,
        length=Q("100 mm"),
        throat=Q("5 mm"),
    )
    used = fillet_weld_utilisations(
        method=method,
        normal_perpendicular=normal,
        shear_perpendicular=across,
        shear_parallel=along,
        ultimate_strength=_ULTIMATE[grade],
        correlation_factor=weld_correlation_factor(grade=grade),
        partial_factor_m2=_M2,
    )
    return 1.0 / max(used.values())


def normal_stress_alone() -> dict[str, float]:
    """S235 at 288 MPa normal to the throat: only the second inequality catches it."""
    return fillet_weld_utilisations(
        method=FilletWeldMethod.DIRECTIONAL,
        normal_perpendicular=Q("288 MPa"),
        shear_perpendicular=Q("0 MPa"),
        shear_parallel=Q("0 MPa"),
        ultimate_strength=Q("360 MPa"),
        correlation_factor=weld_correlation_factor(grade=WeldedSteelGrade.S235),
        partial_factor_m2=_M2,
    )


def eurocode_fillet_weld() -> dict[str, float]:
    """Every figure this example narrates."""
    s355, s420 = WeldedSteelGrade.S355, WeldedSteelGrade.S420
    directional, simplified = FilletWeldMethod.DIRECTIONAL, FilletWeldMethod.SIMPLIFIED
    across = weld_resistance_kn(directional, s355, transverse=True)
    across_simplified = weld_resistance_kn(simplified, s355, transverse=True)
    alone = normal_stress_alone()
    return {
        "along_directional_kn": weld_resistance_kn(directional, s355, transverse=False),
        "along_simplified_kn": weld_resistance_kn(simplified, s355, transverse=False),
        "across_directional_kn": across,
        "across_simplified_kn": across_simplified,
        "directional_gain": across / across_simplified,
        "s420_along_kn": weld_resistance_kn(directional, s420, transverse=False),
        "normal_alone_combined": alone["combined"],
        "normal_alone_normal": alone["normal"],
    }


def main() -> None:
    for name, value in eurocode_fillet_weld().items():
        print(f"{name}: {value:.4g}")


if __name__ == "__main__":
    main()
