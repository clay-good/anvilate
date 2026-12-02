"""Worked example: a class-3 beam-column screens on the elastic section modulus.

EN 1993-1-1 §6.3.3 screens a member under combined axial force and bending with two
interaction equations, one about each axis. Each one weighs the axial demand against the
flexural-buckling resistance and the moment against the bending resistance, and that bending
resistance M_Rk is the yield times a *section modulus*. Which modulus is the catch: a class 1
or 2 section reaches its plastic modulus W_pl, but a class 3 section is held to the elastic
modulus W_el — first yield at the extreme fibre, with no plastic reserve to spend.

The class is not a property of the profile alone. Under combined compression and bending the
web carries a stress gradient, and the share of it in compression is what decides the web's
class, so raising the axial load on one section can push it from class 1 to class 3. This
example screens the same **IPE 360 in S355** twice to show it. At 300 kN axial with a
70 kN·m major-axis moment the web is class 1: the two interaction equations run on W_pl and
the member clears them with room to spare — the governing minor-axis equation at a safety
factor of 2.00, the major-axis at 2.45. Raise the axial force to 950 kN and the web turns
class 3: the same checks now run on W_el, and the margins fall to 1.05 (minor) and 1.40
(major). Both screen cleanly; the class-3 member is simply nearer its limit because it may
not count any plastic reserve.

Run it directly (``python examples/eurocode_beam_column.py``); ``eurocode_beam_column`` is
also exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.eurocode import EurocodeColumn, screen_eurocode_column
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity

Q = Quantity.parse

#: The IPE 360 / S355 beam-column, everything but the axial force it is screened under.
_DESIGN = {
    "profile": "IPE 360",
    "yield_strength": Q("355 MPa"),
    "design_major_moment": Q("70 kN*m"),
    "buckling_length_major": Q("5 m"),
    "buckling_length_minor": Q("3 m"),
    "critical_moment": Q("400 kN*m"),
    "c_my": 0.9,
    "c_mlt": 0.9,
}


def _screen(name: str, axial):
    return screen_eurocode_column(EurocodeColumn(name=name, design_axial=axial, **_DESIGN))


def class_one_two_beam_column():
    """At 300 kN the web is class 1, so the interaction runs on the plastic modulus."""
    return _screen("C1", Q("300 kN"))


def class_three_beam_column():
    """At 950 kN the same section's web is class 3, so the interaction runs on W_el."""
    return _screen("C3", Q("950 kN"))


def _modulus_of(card) -> str:
    major = next(e for e in card.entries if "6.61" in e.name)
    return "W_el" if "W_el" in major.detail else "W_pl"


def _governing(card) -> float:
    return min(e.safety_factor for e in card.entries if e.safety_factor is not None)


def eurocode_beam_column() -> dict[str, float]:
    """The safety factors this example's prose turns on."""
    low, high = class_one_two_beam_column(), class_three_beam_column()

    def factor(card, axis: str) -> float:
        return next(e.safety_factor for e in card.entries if axis in e.name)

    return {
        "class1_major_sf": factor(low, "(major"),
        "class1_minor_sf": factor(low, "(minor"),
        "class3_major_sf": factor(high, "(major"),
        "class3_minor_sf": factor(high, "(minor"),
    }


def main() -> None:
    low, high = class_one_two_beam_column(), class_three_beam_column()
    for label, card in (("300 kN axial (web class 1)", low), ("950 kN axial (web class 3)", high)):
        print(f"--- IPE 360 / S355, {label}")
        section = next(e for e in card.entries if e.name.endswith("section class"))
        print(f"  {section.detail.split(';')[0]}")
        print(f"  bending resistance on {_modulus_of(card)}")
        for entry in card.entries:
            if entry.safety_factor is not None:
                print(f"  {entry.name}: SF {entry.safety_factor:.2f}")
        state = "PASS" if card.status is CheckStatus.PASS else card.status.value
        print(f"  governing SF {_governing(card):.2f}  overall: {state}")
        print()
    print("The class-3 member screens on W_el, with no plastic reserve to spend:")
    for name, value in eurocode_beam_column().items():
        print(f"  {name}: {value:.4g}")


if __name__ == "__main__":
    main()
