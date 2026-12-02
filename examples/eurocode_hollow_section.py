"""Worked example: a Eurocode hollow-section screen, checked against published resistances.

A structural hollow section — a circular tube (CHS) or a square or rectangular box (SHS/RHS)
— is screened to EN 1993-1-1 for cross-section bending and shear, with no lateral-torsional
buckling because a closed section does not need it. The screen classifies the section, then
takes the bending resistance on the right section modulus for that class (W_pl for class 1 and
2, W_el for class 3) and the plastic shear resistance on the shear area A_v from §6.2.6(3).

The point of this example is that the numbers are not the library's own invention. Screen a
**CHS 219.1 / 16 in S235** and the resistances it computes — a plastic shear resistance of
**881.79 kN** and a cross-section bending resistance of **155.42 kN·m** — reproduce
eurocodeapplied.com's published S235, γ_M0 = 1.0 design resistances for that section exactly.
The section comes out class 1 (circular, d/t = 13.7), so it bends on its full plastic modulus
W_pl = 661.4 cm³.

A box is the same screen on a different geometry. An **SHS 200 / 6.3 in S355** classifies as a
class 2 box (its flange is class 2, its web class 1) and so also bends on the plastic modulus,
for a cross-section bending resistance of **124.37 kN·m**. Both sections pass; the example
reports each card's safety factors against the design moment and shear it is screened under.

Run it directly (``python examples/eurocode_hollow_section.py``); ``eurocode_hollow_section``
is also exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.eurocode import EurocodeHollowSection, screen_eurocode_hollow_section
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity

Q = Quantity.parse

#: The design effects each section is screened under (M_Ed, V_Ed).
_CHS_MOMENT, _CHS_SHEAR = Q("100 kN*m"), Q("200 kN")
_SHS_MOMENT, _SHS_SHEAR = Q("80 kN*m"), Q("150 kN")


def circular_hollow_section():
    """A CHS 219.1 / 16 in S235 — class 1, bending on W_pl, no LTB."""
    return screen_eurocode_hollow_section(
        EurocodeHollowSection(
            name="H1",
            profile="CHS 219.1 / 16",
            yield_strength=Q("235 MPa"),
            design_moment=_CHS_MOMENT,
            design_shear=_CHS_SHEAR,
        )
    )


def square_hollow_section():
    """An SHS 200 / 6.3 in S355 — a class 2 box, also bending on W_pl."""
    return screen_eurocode_hollow_section(
        EurocodeHollowSection(
            name="H1",
            profile="SHS 200 / 6.3",
            grade="S355",
            design_moment=_SHS_MOMENT,
            design_shear=_SHS_SHEAR,
        )
    )


def _resistance(card, name: str, demand: Quantity) -> float:
    """The resistance behind a PASS entry: demand times its safety factor, in the demand's unit."""
    entry = next(e for e in card.entries if e.name.endswith(name))
    return demand.magnitude * entry.safety_factor


def eurocode_hollow_section() -> dict[str, float]:
    """The resistances this example's prose turns on, each checked against a published value."""
    chs, shs = circular_hollow_section(), square_hollow_section()
    return {
        "chs_shear_resistance_kn": _resistance(chs, "shear", _CHS_SHEAR),
        "chs_bending_resistance_knm": _resistance(chs, "bending", _CHS_MOMENT),
        "shs_bending_resistance_knm": _resistance(shs, "bending", _SHS_MOMENT),
    }


def main() -> None:
    for label, card, moment, shear in (
        ("CHS 219.1 / 16, S235", circular_hollow_section(), _CHS_MOMENT, _CHS_SHEAR),
        ("SHS 200 / 6.3, S355", square_hollow_section(), _SHS_MOMENT, _SHS_SHEAR),
    ):
        m_ed = moment.to("kN*m").magnitude
        v_ed = shear.to("kN").magnitude
        print(f"--- {label}  (M_Ed = {m_ed:.0f} kN·m, V_Ed = {v_ed:.0f} kN)")
        section = next(e for e in card.entries if e.name.endswith("section class"))
        print(f"  {section.detail.split(', so it')[0]}")
        for entry in card.entries:
            if entry.safety_factor is not None:
                print(f"  {entry.name}: SF {entry.safety_factor:.2f}")
        state = "PASS" if card.status is CheckStatus.PASS else card.status.value
        print(f"  overall: {state}")
        print()
    figures = eurocode_hollow_section()
    print("Resistances (reproduce eurocodeapplied's published S235 values for the CHS):")
    print(f"  CHS V_pl,Rd = {figures['chs_shear_resistance_kn']:.2f} kN  (published 881.79)")
    print(f"  CHS M_c,Rd  = {figures['chs_bending_resistance_knm']:.2f} kN·m  (published 155.42)")
    print(f"  SHS M_c,Rd  = {figures['shs_bending_resistance_knm']:.2f} kN·m")


if __name__ == "__main__":
    main()
