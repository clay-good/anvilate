"""A material property has no sign convention, so a negative one is not an input.

A load has a sign and often a meaning for it: a compressive axial force, a reversed torque,
an attractive charge. A *property* does not. A negative modulus is not a softer material —
it carries through the formula and comes back as a negative critical load, a negative
margin, or, where the property is squared or rooted, the **same** answer as the positive
value with the sign silently gone. `critical_crack_length` returned 19.8944 mm for a
fracture toughness of −50 MPa·√m, exactly what it returns for +50.

This sweep builds a succeeding call for every public analysis function — the harness
`test_guard_sweep` uses — and then moves each property-like argument to a negative and to
zero. The answer must be a structured refusal naming that argument. It is positive
evidence: it holds the functions it could reach, and is never wrong about those.
"""

from __future__ import annotations

import inspect
import re
from collections import Counter

from anvilate import analysis
from anvilate.refusal import RefusalError
from anvilate.units import Quantity
from test_guard_sweep import _baseline, _checked_dimensions, _discovered, _succeeding

#: A parameter that names a property of the material, not a load, a size or a state.
_PROPERTY = re.compile(
    r"(?:^|_)(?:elastic_modulus|shear_modulus|youngs_modulus|modulus_of_rupture"
    r"|yield_strength|ultimate_strength|tensile_strength|fracture_toughness"
    r"|reference_viscosity|reference_conductivity)$"
)

#: What a property-shaped name is allowed to be signed for, with the reason. A name that
#: matches `_PROPERTY` and belongs here is a measurement with a direction, not a property.
#: Empty, and kept so the next one has somewhere to go with its reason beside it.
_SIGNED_ON_PURPOSE: dict[tuple[str, str], str] = {}

#: The floor. A harness that stopped reaching functions would hold nothing and say so by
#: passing, so the sweep is held to having reached at least this many property arguments.
_REACHED = 18


def _calls():
    """``(name, function, kwargs, dimensions)`` for every public analysis function reached."""
    dimensions = _checked_dimensions()
    for name in sorted(analysis.__all__):
        function = getattr(analysis, name)
        if not inspect.isfunction(function):
            continue
        dims = dimensions.get(name, {})
        kwargs = _baseline(function, dims) if dims else None
        found = _succeeding(function, kwargs, dims) if kwargs is not None else None
        if found is None:
            found = _discovered(function)
        if found is None:
            continue
        call = found[0] if isinstance(found, tuple) else found
        yield name, function, call


def test_every_material_property_refuses_a_negative_and_a_zero() -> None:
    """The sweep. A property that takes a negative value is a wrong answer waiting."""
    reached: Counter[str] = Counter()
    failures: list[str] = []
    for name, function, call in _calls():
        for argument, value in call.items():
            if not isinstance(value, Quantity) or not _PROPERTY.search(argument):
                continue
            if (name, argument) in _SIGNED_ON_PURPOSE:
                continue
            reached[f"{name}.{argument}"] += 1
            for label, magnitude in (("negative", -abs(value.magnitude) or -1.0), ("zero", 0.0)):
                moved = {**call, argument: Quantity(magnitude=magnitude, unit=value.unit)}
                try:
                    answer = function(**moved)
                except RefusalError as refusal:
                    # A remedy's subject may name several parameters in one string
                    # ("force, diameter, thickness, and elastic_modulus"), which is this
                    # package's own convention, so the argument is looked for as a word
                    # inside it rather than as the whole of it.
                    subjects = {remedy.subject for remedy in getattr(refusal, "remedies", ())}
                    if not any(re.search(rf"\b{argument}\b", s or "") for s in subjects):
                        failures.append(
                            f"{name}: a {label} {argument} is refused, and the remedy names "
                            f"{sorted(subjects)} instead of {argument}"
                        )
                    continue
                except Exception as exc:  # noqa: BLE001 — any other error is also a finding
                    failures.append(f"{name}: a {label} {argument} raised {type(exc).__name__}")
                    continue
                failures.append(f"{name}: a {label} {argument} was accepted and answered {answer}")
    assert len(reached) >= _REACHED, (
        f"the sweep reached only {len(reached)} property arguments, under the {_REACHED} it "
        "held before; the harness has stopped reaching functions and is holding nothing"
    )
    assert not failures, "\n  ".join(
        ["a material property took a value it cannot have:", *failures]
    )
    for (name, argument), reason in _SIGNED_ON_PURPOSE.items():
        assert reason.strip(), f"{name}.{argument} is excused without a reason"


def test_a_reversed_torque_is_a_peak_stress_and_a_signed_twist() -> None:
    """The two halves of one sign, which a single rule for "torque" would have got wrong.

    Every torsion function named for a PEAK shear stress answers with the magnitude: a peak
    of −18.9 MPa is not a stress, and it divides into a negative safety factor that reads as
    a failure while the number behind it is not a stress at all. The twist angle keeps its
    sign, because a reversed torque twists the shaft the other way and that is the answer.
    """
    forward, reverse = Quantity.parse("100 N*m"), Quantity.parse("-100 N*m")
    diameter, length = Quantity.parse("30 mm"), Quantity.parse("500 mm")
    shear_modulus = Quantity.parse("79 GPa")

    for name, extra in (
        ("shaft_torsional_stress", {"diameter": diameter}),
        ("rectangular_bar_torsional_stress", {"width": Quantity.parse("40 mm"),
                                              "thickness": Quantity.parse("20 mm")}),
        ("thin_closed_tube_torsional_stress", {"enclosed_area": Quantity.parse("2000 mm**2"),
                                               "wall_thickness": Quantity.parse("2 mm")}),
    ):  # fmt: skip
        function = getattr(analysis, name)
        peak = function(torque=forward, **extra)
        assert function(torque=reverse, **extra) == peak, f"{name} reports a signed peak stress"
        assert peak.magnitude > 0

    angle = analysis.shaft_twist_angle(
        torque=forward, diameter=diameter, length=length, shear_modulus=shear_modulus
    )
    reversed_angle = analysis.shaft_twist_angle(
        torque=reverse, diameter=diameter, length=length, shear_modulus=shear_modulus
    )
    assert reversed_angle.magnitude == -angle.magnitude != 0, "a twist angle has a direction"

    # And the combined stress was already sign-free, because it squares the torque.
    combined = {"bending_moment": Quantity.parse("50 N*m"), "diameter": diameter}
    assert analysis.shaft_von_mises_stress(torque=forward, **combined) == (
        analysis.shaft_von_mises_stress(torque=reverse, **combined)
    )
