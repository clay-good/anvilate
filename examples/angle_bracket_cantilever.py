"""Worked example: a loaded angle bracket, where the cantilever root governs — not the bolts.

A shelf angle bracket carries a load on its upright, and the instinct is to size the bolts.
But the upright is a cantilever: the load bends the plain leg about its root — the top of the
base leg it stands on — and that bending stress is what governs, far ahead of the bearing on
the base bolts. The model-level screen (:func:`screen_angle_bracket`) checks both limit states
(§ Shigley, a rectangular section in bending and a fastener hole in bearing) from one bracket
object, and it is conservative in the two places a hand calc tends to be optimistic: it takes
the moment arm to the *root* (``load_height − thickness``), not to the bracket's underside, and
it counts the plain section only — a stiffening rib earns no credit.

This example screens an **80 mm wide, 15 mm thick bracket carrying a 4 kN load 55 mm up the
upright**, through two 11 mm base bolts, held to a 2.0 factor. The bending stress at the root
is σ = 53.33 MPa, a safety factor of **3.09** — the governing mode. The bearing stress on the
base holes is only σ_b = 12.12 MPa, a safety factor of **18.15**: the fasteners carry roughly
six times the margin of the bent leg, which is why reaching first for a bigger bolt is the
wrong move. Both clear 2.0, so the bracket passes, and it passes on the leg, not the bolts.

Run it directly (``python examples/angle_bracket_cantilever.py``); ``angle_bracket`` is also
exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.parts import AngleBracket, Hole, screen_angle_bracket
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity


def _bracket() -> AngleBracket:
    return AngleBracket(
        name="shelf bracket",
        base_length=Quantity.parse("80 mm"),
        upright_height=Quantity.parse("120 mm"),
        width=Quantity.parse("80 mm"),
        thickness=Quantity.parse("15 mm"),
        load=Quantity.parse("4 kN"),
        load_height=Quantity.parse("55 mm"),
        allowable_bending=Quantity.parse("165 MPa"),
        allowable_bearing=Quantity.parse("220 MPa"),
        base_holes=(
            Hole(
                tag="h1",
                x=Quantity.parse("20 mm"),
                y=Quantity.parse("15 mm"),
                diameter=Quantity.parse("11 mm"),
            ),
            Hole(
                tag="h2",
                x=Quantity.parse("60 mm"),
                y=Quantity.parse("15 mm"),
                diameter=Quantity.parse("11 mm"),
            ),
        ),
    )


def angle_bracket():
    """The angle bracket screened for leg bending and base-bolt bearing."""
    return screen_angle_bracket(_bracket())


def _by_suffix(card, suffix: str):
    for entry in card.entries:
        if entry.name.endswith(suffix):
            return entry
    raise KeyError(suffix)


def angle_bracket_figures() -> dict[str, float]:
    """The numbers this example's prose turns on."""
    card = angle_bracket()
    bending = _by_suffix(card, "leg bending")
    bearing = _by_suffix(card, "bolt bearing")
    return {
        "bending_safety_factor": bending.safety_factor,
        "bending_stress_mpa": bending.derivation.result.value.to("MPa").magnitude,
        "bolt_bearing_safety_factor": bearing.safety_factor,
        "bolt_bearing_stress_mpa": bearing.derivation.result.value.to("MPa").magnitude,
    }


def main() -> None:
    card = angle_bracket()
    figures = angle_bracket_figures()
    print("--- 80 mm x 15 mm angle bracket, 4 kN load 55 mm up the upright")
    for entry in card.entries:
        factor = f"SF {entry.safety_factor:.2f}" if entry.safety_factor else entry.status.value
        print(f"  {entry.name}: {factor}")
    state = "PASS" if card.status is CheckStatus.PASS else card.status.value
    print(f"  overall: {state}")
    print()
    sf = figures["bending_safety_factor"]
    print(f"leg bending stress σ: {figures['bending_stress_mpa']:.2f} MPa")
    print(f"governing mode: leg bending at the root, safety factor {sf:.2f}")


if __name__ == "__main__":
    main()
