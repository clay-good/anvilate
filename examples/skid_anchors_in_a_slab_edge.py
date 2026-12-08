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

**The same push is also a shear**, and at the edge it is pointed at it. Spread over four
anchors the 4 kN gives each one **1.00 kN** of shear, and the failure that answers it is
the half-pyramid of §5.2.3.4 breaking out through the free face: 1.7·12^α·100^β·√25·80^1.5
with α = 0.112 and β = 0.068, which is **11.0 kN** characteristic and **7.34 kN** design at
γ_Mc = 1.5 — a smaller partial factor than the tension one, because §3.2.2.1 sets γ₂ = 1.0
for shear whatever the installation class. Pry-out, the cone levered out of the far side,
is twice the tension cone and never close: **48.0 kN** of design resistance well inside
the slab.

**And then the two directions together.** Each passes on its own — 5.22 on tension, 7.34
on shear — and §5.2.4's interaction, β_N^1.5 + β_V^1.5 ≤ 1, puts the real factor at
**3.81**. Well inside the slab the same combination costs almost nothing: 6.59 becomes
**6.38**. The interaction is not a correction applied evenly; it bites exactly where one
dimension is already short, and neither single-direction factor says so.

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
    AnchorLoading,
    DeclaredAnchorResistance,
    concrete_anchor_interaction_scorecard,
    concrete_anchor_scorecard,
    concrete_cone_tension_resistance,
    concrete_edge_shear_resistance,
    pry_out_shear_resistance,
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
ANCHOR_DIAMETER = Q("12 mm")
#: l_f, the length of the anchor bearing against the concrete in shear. For a bolt of
#: uniform section Annex C's symbol list gives l_f = h_ef.
BEARING_LENGTH = EMBEDMENT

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


def anchor_shear() -> Quantity:
    """The shear the governing anchor carries: the lateral push, spread over four."""
    demand = anchor_pattern_demand(
        anchors=_pattern(),
        weight=SKID_WEIGHT,
        lateral_force=LATERAL_FORCE,
        height=FORCE_HEIGHT,
    )
    return demand.governing.shear


def _resistances() -> dict[str, object]:
    """Every concrete failure this anchorage can suffer, inside the slab and at its edge."""
    common = {"effective_embedment": EMBEDMENT, "cube_strength": CUBE_STRENGTH}
    inside = concrete_cone_tension_resistance(**common)
    at_edge = concrete_cone_tension_resistance(**common, edges_x=(EDGE_DISTANCE, None))
    return {
        "inside": inside,
        "at_edge": at_edge,
        "seismic": concrete_cone_tension_resistance(**common, loading=AnchorLoading.SEISMIC),
        "pull_out": pull_out_tension_resistance(declared=PULL_OUT),
        # Pry-out reads off the tension cone of the anchors loaded in shear, so the one
        # at the edge carries the edge's own reduction into the shear check too.
        "pry_inside": pry_out_shear_resistance(cone=inside, effective_embedment=EMBEDMENT),
        "pry_at_edge": pry_out_shear_resistance(cone=at_edge, effective_embedment=EMBEDMENT),
        # With no free edge in reach there is no edge cone to break out, so well inside the
        # slab pry-out is the whole shear answer.
        "edge_shear": concrete_edge_shear_resistance(
            edge_distance=EDGE_DISTANCE,
            nominal_diameter=ANCHOR_DIAMETER,
            load_bearing_length=BEARING_LENGTH,
            **common,
        ),
    }


def anchor_screens() -> Scorecard:
    """The same anchorage screened well inside the slab, at its edge, and under seismic load."""
    tension = anchor_tension()
    shear = anchor_shear()
    # The two windward anchors are 400 mm apart, past the 300 mm critical spacing, so each
    # carries its own cone and is screened on its own.
    parts = _resistances()
    inside_shear = (parts["pry_inside"],)
    edge_shear = (parts["pry_at_edge"], parts["edge_shear"])
    return Scorecard(
        entries=(
            concrete_anchor_scorecard(
                "tension, well inside the slab",
                demand=tension,
                resistances=(parts["inside"], parts["pull_out"]),
            ),
            concrete_anchor_scorecard(
                "tension, 80 mm from a free edge",
                demand=tension,
                resistances=(parts["at_edge"], parts["pull_out"]),
            ),
            concrete_anchor_scorecard(
                "shear, well inside the slab", demand=shear, resistances=inside_shear
            ),
            concrete_anchor_scorecard(
                "shear, 80 mm from a free edge", demand=shear, resistances=edge_shear
            ),
            concrete_anchor_interaction_scorecard(
                "tension and shear together, well inside the slab",
                tension=(parts["inside"], parts["pull_out"]),
                shear=inside_shear,
                tension_demand=tension,
                shear_demand=shear,
            ),
            concrete_anchor_interaction_scorecard(
                "tension and shear together, 80 mm from a free edge",
                tension=(parts["at_edge"], parts["pull_out"]),
                shear=edge_shear,
                tension_demand=tension,
                shear_demand=shear,
            ),
            concrete_anchor_scorecard(
                "the same anchorage, seismic",
                demand=tension,
                resistances=(parts["seismic"], parts["pull_out"]),
            ),
        )
    )


def edge_cost() -> dict[str, float]:
    """What the edge takes off the cone, factor by factor, in both directions."""
    parts = _resistances()
    inside, at_edge = parts["inside"], parts["at_edge"]
    factors = dict(at_edge.factors)
    shear_factors = dict(parts["edge_shear"].factors)
    card = {entry.name: entry for entry in anchor_screens().entries}
    return {
        "tension_kn": anchor_tension().to("kN").magnitude,
        "shear_kn": anchor_shear().to("kN").magnitude,
        "inside_characteristic_kn": inside.characteristic / 1000.0,
        "inside_design_kn": inside.design / 1000.0,
        "pull_out_design_kn": parts["pull_out"].design / 1000.0,
        "edge_characteristic_kn": at_edge.characteristic / 1000.0,
        "edge_design_kn": at_edge.design / 1000.0,
        "area_ratio": factors["A_c,N/A⁰_c,N"],
        "edge_factor": factors["ψ_s,N"],
        "kept": at_edge.characteristic / inside.characteristic,
        "shear_alpha": shear_factors["α"],
        "shear_beta": shear_factors["β"],
        "edge_shear_characteristic_kn": parts["edge_shear"].characteristic / 1000.0,
        "edge_shear_design_kn": parts["edge_shear"].design / 1000.0,
        "pry_out_inside_design_kn": parts["pry_inside"].design / 1000.0,
        "oblique_factor_inside": card[
            "tension and shear together, well inside the slab"
        ].safety_factor,
        "oblique_factor_at_edge": card[
            "tension and shear together, 80 mm from a free edge"
        ].safety_factor,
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
    print(
        f"The same edge takes shear from {cost['pry_out_inside_design_kn']:.1f} kN of pry-out "
        f"to {cost['edge_shear_design_kn']:.2f} kN of edge failure, and the two directions "
        f"together bring {cost['oblique_factor_inside']:.2f} down to "
        f"{cost['oblique_factor_at_edge']:.2f}"
    )
    print("  -> the margin was in a dimension the anchor's datasheet does not mention")


if __name__ == "__main__":
    main()
