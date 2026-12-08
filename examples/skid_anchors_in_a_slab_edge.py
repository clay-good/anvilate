"""Worked example: the anchor is fine, the concrete is not, and the slab edge decides.

A 600 kg pump skid on four anchors at 400 mm centres, with a 4 kN lateral push arriving
0.8 m above the base. The statics are the easy half: the overturning moment puts
**2.53 kN** of tension into each of the two windward anchors, which any M12 anchor shrugs
off. The question that sizes the job is what the *concrete* gives, and the method for
that is the concrete cone of ETAG 001 Annex C §5.2.2.4.

Set 100 mm deep in cracked C20/25, the cone's initial value is 7.2·√25·100^1.5, which is
**36.0 kN**. Well inside a slab the two windward anchors — 400 mm apart, further than the
300 mm critical spacing — do not share a cone at all, so each is screened alone: 36.0 kN
characteristic, **20.0 kN** design at γ_Mc = 1.8.

Move the skid so those anchors sit 80 mm from a free edge and the same anchorage loses
strength twice over: the cone's area is cut to 230/300 of itself, and ψ_s,N cuts what is
left by **0.86**, so 36.0 kN becomes **23.7 kN** characteristic and **13.2 kN** design.
Two thirds of the cone survives and a third of it was in the edge distance — a dimension
the anchor's datasheet never mentions.

Pull-out is the anchor's failure rather than the concrete's, and Annex C prints no
equation for it: N_Rk,p comes from the anchor's own European Technical Assessment.
Declared here as 30 kN for the sake of the example, it is **16.7 kN** of design
resistance, and **which failure governs swaps with the layout**: pull-out well inside the
slab, where the cone is worth more than it, and the cone at the edge, where it is not. The
safety factor goes from **6.59** to **5.22** on the same skid, the same bolts and the same
concrete.

And the one every equipment anchorage should notice: declare the push as seismic and the
screen returns NOT EVALUATED, naming §1.3. Annex C covers predominantly static load only,
so a number here would be the wrong kind of answer and there is none.

Run it directly (``python examples/skid_anchors_in_a_slab_edge.py``);
:func:`anchor_screens` is also exercised in the test suite.
"""

from __future__ import annotations

from anvilate.analysis import anchor_pattern_demand
from anvilate.analysis.anchorage import AnchorPosition
from anvilate.analysis.concrete_anchorage import (
    DeclaredAnchorResistance,
    TensionLoading,
    concrete_anchor_tension_scorecard,
    concrete_cone_tension_resistance,
    pull_out_tension_resistance,
)
from anvilate.scorecard import Scorecard
from anvilate.units import Quantity

Q = Quantity.parse

SKID_WEIGHT = Q("5.886 kN")  # 600 kg
LATERAL_FORCE = Q("4 kN")
FORCE_HEIGHT = Q("800 mm")
ANCHOR_SPACING = Q("400 mm")
EMBEDMENT = Q("100 mm")
CUBE_STRENGTH = Q("25 MPa")  # C20/25, the lowest class Annex C covers
EDGE_DISTANCE = Q("80 mm")

#: The anchor's own pull-out resistance, which §5.2.2.3 says comes from its ETA.
PULL_OUT = DeclaredAnchorResistance(
    value=30_000.0, anchor="M12 × 100 mechanical anchor", eta="ETA-00/0000 (illustrative)"
)


def _pattern() -> tuple[AnchorPosition, ...]:
    half = ANCHOR_SPACING.to("mm").magnitude / 2
    return tuple(
        AnchorPosition(
            tag=tag,
            x=Quantity(magnitude=x * half, unit="mm"),
            y=Quantity(magnitude=y * half, unit="mm"),
        )
        for tag, x, y in (
            ("front_left", -1, -1),
            ("front_right", -1, 1),
            ("back_left", 1, -1),
            ("back_right", 1, 1),
        )
    )


def anchor_tension() -> Quantity:
    """The tension the governing windward anchor carries, from the skid's statics."""
    demand = anchor_pattern_demand(
        anchors=_pattern(),
        weight=SKID_WEIGHT,
        lateral_force=LATERAL_FORCE,
        height=FORCE_HEIGHT,
    )
    return demand.governing.tension


def anchor_screens() -> Scorecard:
    """The same anchorage screened well inside the slab, at its edge, and under seismic load."""
    tension = anchor_tension()
    common = {"effective_embedment": EMBEDMENT, "cube_strength": CUBE_STRENGTH}
    # The two windward anchors are 400 mm apart, past the 300 mm critical spacing, so each
    # carries its own cone and is screened on its own.
    inside = concrete_cone_tension_resistance(**common)
    at_edge = concrete_cone_tension_resistance(**common, edges_x=(EDGE_DISTANCE, None))
    seismic = concrete_cone_tension_resistance(**common, loading=TensionLoading.SEISMIC)
    pull_out = pull_out_tension_resistance(declared=PULL_OUT)
    return Scorecard(
        entries=(
            concrete_anchor_tension_scorecard(
                "well inside the slab", demand=tension, resistances=(inside, pull_out)
            ),
            concrete_anchor_tension_scorecard(
                "80 mm from a free edge", demand=tension, resistances=(at_edge, pull_out)
            ),
            concrete_anchor_tension_scorecard(
                "the same anchorage, seismic", demand=tension, resistances=(seismic, pull_out)
            ),
        )
    )


def edge_cost() -> dict[str, float]:
    """What the edge takes off the cone, factor by factor."""
    common = {"effective_embedment": EMBEDMENT, "cube_strength": CUBE_STRENGTH}
    inside = concrete_cone_tension_resistance(**common)
    at_edge = concrete_cone_tension_resistance(**common, edges_x=(EDGE_DISTANCE, None))
    pull_out = pull_out_tension_resistance(declared=PULL_OUT)
    factors = dict(at_edge.factors)
    return {
        "tension_kn": anchor_tension().to("kN").magnitude,
        "inside_characteristic_kn": inside.characteristic / 1000.0,
        "inside_design_kn": inside.design / 1000.0,
        "pull_out_design_kn": pull_out.design / 1000.0,
        "edge_characteristic_kn": at_edge.characteristic / 1000.0,
        "edge_design_kn": at_edge.design / 1000.0,
        "area_ratio": factors["A_c,N/A⁰_c,N"],
        "edge_factor": factors["ψ_s,N"],
        "kept": at_edge.characteristic / inside.characteristic,
    }


def main() -> None:
    card = anchor_screens()
    for entry in card.entries:
        print(entry)
    print(card)
    cost = edge_cost()
    print(
        f"\nThe edge costs area {cost['area_ratio']:.3f} and ψ_s,N {cost['edge_factor']:.3f}: "
        f"{cost['inside_characteristic_kn']:.1f} kN becomes "
        f"{cost['edge_characteristic_kn']:.1f} kN, {cost['kept'] * 100:.0f}% of it kept"
    )
    print("  -> the margin was in a dimension the anchor's datasheet does not mention")


if __name__ == "__main__":
    main()
