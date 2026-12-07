"""Worked example: the hand of the helix decides whether the shaft passes.

A 16 kW, 1,500 rpm single-stage helical reducer, 20 teeth on 60 mm into 60 on 180 mm at a
25 degree helix, each shaft on two bearings 240 mm apart with its gear at 80 mm. The mesh
loads are the same whichever way the teeth lean: 3,395 N tangential, 1,236 N radial and a
1,583 N thrust along the shaft. What is not the same is the shaft's bending.

A helical gear's thrust acts out at the pitch radius, so it hands the shaft a couple of
W_a·r at the gear's station. The couple steps the bending-moment diagram there and shifts
both bearing reactions by W_a·r over the span, one up and one down -- and which one goes up
is set by the hand. On this layout the pinion shaft peaks at 187.9 N·m with a right-hand
pinion and 198.7 N·m with a left-hand one, against 192.7 N·m for the same gearbox cut
straight. Screened at 28 mm and a required factor of 2.0, the right-hand build passes
fatigue at 2.02 and the left-hand one fails at 1.92.

Two things worth taking from that. The helix is not simply a surcharge on the shaft: the
right-hand build is *better* than the spur equivalent, not worse. And the hand is not a
cosmetic choice to be left to the gear shop, because on a shaft this close to its limit it
decides the verdict.

Run it directly (``python examples/helical_shaft_thrust_couple.py``).
"""

from __future__ import annotations

from anvilate.drivetrain import (
    DriveInput,
    DriveShaft,
    DriveTrain,
    Gear,
    Mesh,
    ShaftStation,
    ShaftSupport,
    derive_flow,
    solve_shaft_statics,
)
from anvilate.packs.machinery import TransmissionShaft, screen_shaft
from anvilate.scorecard import Scorecard
from anvilate.units import Quantity

#: The mesh, read off the gear drawings rather than chosen here.
HELIX_ANGLE = Quantity.parse("25 degree")
PRESSURE_ANGLE = Quantity.parse("20 degree")
#: The shaft the two builds share: one diameter, one material, one span.
DIAMETER = Quantity.parse("28 mm")
REQUIRED_FACTOR = 2.0

_OPPOSITE = {"right": "left", "left": "right"}


def reducer(hand: str | None) -> DriveTrain:
    """The reducer with a ``hand``-handed pinion, or cut straight when ``hand`` is None.

    The two gears of a mesh are cut to one helix angle with opposite hands -- the teeth have
    to lie along each other at the contact line -- so naming the pinion's hand names the
    wheel's. A spur build declares no helix angle, no hand and no locating bearing: there is
    no thrust for one to take.
    """
    helix = {} if hand is None else {"helix_angle": HELIX_ANGLE, "hand": hand}
    mate = {} if hand is None else {"helix_angle": HELIX_ANGLE, "hand": _OPPOSITE[hand]}
    shafts = tuple(
        DriveShaft(
            name=name,
            carries=(gear,),
            supports=(
                # The locating bearing takes the whole thrust; the other floats.
                ShaftSupport(name=near, at=Quantity.parse("0 mm"), locating=hand is not None),
                ShaftSupport(name=far, at=Quantity.parse("240 mm")),
            ),
            stations=(ShaftStation(item=gear, at=Quantity.parse("80 mm")),),
        )
        for name, gear, near, far in (
            ("pinion shaft", "pinion", "A", "B"),
            ("wheel shaft", "wheel", "C", "D"),
        )
    )
    return DriveTrain(
        shafts=shafts,
        gears=(
            Gear(item="pinion", teeth=20, pitch_diameter=Quantity.parse("60 mm"), **helix),
            Gear(item="wheel", teeth=60, pitch_diameter=Quantity.parse("180 mm"), **mate),
        ),
        meshes=(
            Mesh(
                name="stage",
                driver="pinion",
                driven="wheel",
                efficiency=0.98,
                source="the gearbox data sheet's declared single-stage efficiency",
                pressure_angle=PRESSURE_ANGLE,
            ),
        ),  # fmt: skip
        input=DriveInput(
            shaft="pinion shaft", speed=Quantity.parse("1500 rpm"), power=Quantity.parse("16 kW")
        ),  # fmt: skip
    )


def peak_bending(hand: str | None) -> Quantity:
    """The largest bending moment on the pinion shaft of that build."""
    train = reducer(hand)
    statics = solve_shaft_statics(train, derive_flow(train), "pinion shaft")
    assert statics.peak is not None  # a stationed gear always gives one
    return statics.peak.magnitude


def mesh_loads() -> dict[str, Quantity]:
    """The three mesh loads, which the hand does not change."""
    state = derive_flow(reducer("right")).meshes[0]
    assert state.tangential_load is not None  # both diameters are declared
    assert state.radial_load is not None  # the mesh declares its angle
    assert state.axial_load is not None  # the gears declare their helix
    return {
        "tangential": state.tangential_load,
        "radial": state.radial_load,
        "axial": state.axial_load,
    }


def thrust_reaction(hand: str) -> Quantity:
    """What the locating bearing of the pinion shaft carries along the axis.

    Equal and opposite for the two hands, which is the whole point of declaring one.
    """
    train = reducer(hand)
    return solve_shaft_statics(train, derive_flow(train), "pinion shaft").reaction("A").axial


def screen_pinion_shaft(hand: str | None) -> Scorecard:
    """Screen the one shaft under the bending that build gives it."""
    train = reducer(hand)
    flow = derive_flow(train)
    shaft = TransmissionShaft(
        diameter=DIAMETER,
        bending_moment=peak_bending(hand),
        torque=flow.shaft("pinion shaft").torque,
        yield_strength=Quantity.parse("370 MPa"),
        endurance_limit=Quantity.parse("200 MPa"),
        ultimate_strength=Quantity.parse("690 MPa"),
        length=Quantity.parse("240 mm"),
        shear_modulus=Quantity.parse("79.3 GPa"),
        allowable_twist=Quantity.parse("0.75 degree"),
    )
    return screen_shaft(shaft, required_safety_factor=REQUIRED_FACTOR)


def main() -> None:
    loads = mesh_loads()
    print("Mesh loads, the same for either hand:")
    for name, value in loads.items():
        print(f"  {name:<11} {value.to('N').magnitude:,.0f} N")
    print("\nThrust taken by the locating bearing A:")
    for hand in ("right", "left"):
        print(f"  {hand:<5} {thrust_reaction(hand).to('N').magnitude:+,.0f} N")
    print("\nPeak bending on the pinion shaft, and its card:")
    for label, hand in (("right-hand", "right"), ("spur", None), ("left-hand", "left")):
        card = screen_pinion_shaft(hand)
        fatigue = next(e for e in card.entries if e.name == "rotating-shaft fatigue")
        print(f"  {label:<11} {peak_bending(hand).to('N*m').magnitude:7.1f} N·m  "
              f"{card.status.name:<6} fatigue {fatigue.safety_factor:.2f}")  # fmt: skip
    print(
        "\nThe hand decides it: the right-hand build passes, and it is the *milder* of the"
        "\ntwo -- milder than the same gearbox cut straight. A helix is not a surcharge."
    )


if __name__ == "__main__":
    main()
