"""Worked example: a Eurocode beam that names its steel grade, not a raw yield.

Every EN 1993-1-1 resistance is a strength times a modulus over a partial factor, and the
strength is the catch: the nominal yield f_y is not a property of the grade alone, it falls
with the element's thickness. So a beam here declares its *grade* and the screen reads f_y
from EN 1993-1-1 Table 3.1 at the profile's own flange thickness, rather than making the
engineer look it up and type a number.

The thickness matters. **S355** is 355 MPa up to 40 mm, but **335** MPa for an element over
40 mm — a 60 mm flange has lost 20 MPa before any load is applied. This example reads both
off the grade table, then screens an IPE 400 (a 13.5 mm flange, so the full 355) two ways:
by naming ``grade="S355"`` and by declaring ``yield_strength=355 MPa``. The two scorecards
are identical, factor for factor — the grade is a convenience, not a different calculation —
with the cross-section bending check at a safety factor of **3.87** and the governing
lateral-torsional buckling at **1.10**. The card from the grade route also says where f_y
came from: ``read for S355 at the 13.5 mm flange``.

Run it directly (``python examples/eurocode_beam_grade.py``); ``eurocode_beam_grade`` is
also exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.eurocode import EurocodeBeam, screen_eurocode_beam
from anvilate.scorecard import CheckStatus
from anvilate.standards import default_steel_grade_table
from anvilate.units import Quantity

Q = Quantity.parse

#: The design effects the IPE 400 is screened under (M_Ed, V_Ed, V_pl shear area, M_cr).
_EFFECTS = {
    "design_moment": Q("120 kN*m"),
    "design_shear": Q("150 kN"),
    "shear_area": Q("42.69 cm^2"),
    "critical_moment": Q("164.7 kN*m"),
}


def s355_yield_by_thickness() -> dict[str, float]:
    """S355's nominal f_y in MPa for a thin element and for one over 40 mm."""
    grade = default_steel_grade_table().get("S355")
    return {
        "thin_mpa": grade.strength(Q("20 mm"))[0].to("MPa").magnitude,
        "thick_60mm_mpa": grade.strength(Q("60 mm"))[0].to("MPa").magnitude,
    }


def _factors(card) -> dict[str, float | None]:
    return {e.name.removeprefix("B1 "): e.safety_factor for e in card.entries}


def by_grade_matches_by_yield() -> dict[str, object]:
    """Screen the beam by grade and by a declared yield; the two must agree."""
    by_grade = screen_eurocode_beam(
        EurocodeBeam(name="B1", profile="IPE 400", grade="S355", **_EFFECTS)
    )
    by_yield = screen_eurocode_beam(
        EurocodeBeam(name="B1", profile="IPE 400", yield_strength=Q("355 MPa"), **_EFFECTS)
    )
    section_class = next(e for e in by_grade.entries if e.name.endswith("section class"))
    return {
        "card": by_grade,
        "match": _factors(by_grade) == _factors(by_yield),
        "grade_note_on_card": "read for S355 at the 13.5 mm flange" in section_class.detail,
    }


def eurocode_beam_grade() -> dict[str, float]:
    """The figures this example's prose turns on."""
    thickness = s355_yield_by_thickness()
    screened = by_grade_matches_by_yield()
    factors = _factors(screened["card"])
    return {
        "s355_thin_mpa": thickness["thin_mpa"],
        "s355_thick_60mm_mpa": thickness["thick_60mm_mpa"],
        "bending_safety_factor": factors["bending"],
        "ltb_safety_factor": factors["lateral-torsional buckling"],
    }


def main() -> None:
    print("--- S355's nominal yield falls with thickness (EN 1993-1-1 Table 3.1)")
    thickness = s355_yield_by_thickness()
    print(f"  element <= 40 mm: f_y = {thickness['thin_mpa']:.0f} MPa")
    print(f"  element = 60 mm:  f_y = {thickness['thick_60mm_mpa']:.0f} MPa  (20 MPa lower)")
    print()
    print("--- an IPE 400 screened by grade and by a declared yield")
    screened = by_grade_matches_by_yield()
    card = screened["card"]
    for entry in card.entries:
        factor = f"SF {entry.safety_factor:.2f}" if entry.safety_factor else entry.status.value
        print(f"  {entry.name}: {factor}")
    print(f"  the two scorecards agree factor for factor: {screened['match']}")
    print(f"  the card says where f_y came from: {screened['grade_note_on_card']}")
    print(f"  overall: {'PASS' if card.status is CheckStatus.PASS else card.status.value}")
    print()
    for name, value in eurocode_beam_grade().items():
        print(f"{name}: {value:.4g}")


if __name__ == "__main__":
    main()
