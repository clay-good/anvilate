"""T1 analytical cantilever snap-fit checks (closed-form, constant section).

A snap-fit is the cheapest fastener there is: a moulded plastic finger that flexes
over a lip during assembly and springs back into an undercut to latch. It is designed
by *strain*, not stress — a plastic tolerates a definite peak fibre strain, and the
whole art is flexing the finger far enough to clear the lip without exceeding it.

For the common constant-section rectangular cantilever of length ``L``, root thickness
``h``, and width ``w``, elementary beam theory ties the tip deflection, the fibre
strain, and the deflecting force together exactly. The finger deflected to its tip by
``Y`` carries a peak root strain ε = 1.5·h·Y/L² (invert it for the deflection a
permissible strain ε allows, Y = ε·L²/(1.5·h)); the force that holds it there is
P = E·w·h²·ε/(6·L); and pushing it over the lead-in ramp at angle α against friction μ
takes a mating force W = P·(μ + tan α)/(1 − μ·tan α). The 1.5 factor is not a fudge —
it falls out of σ = 6·P·L/(w·h²) = E·ε and y = P·L³/(3·E·I) for I = w·h³/12.

So the design screen is: does the undercut the finger must clear demand a strain below
the material's permissible strain (a tapered finger or a longer, thinner one lowers it),
and is the resulting mating force something a hand or a press can supply? The permissible
strain ε is the material allowable the caller supplies (≈1–2 % for unfilled
engineering thermoplastics, lower for glass-filled); the insertion angle is a plain-float
degrees value; every length, modulus, and force is a dimension-checked
:class:`~anvilate.units.Quantity`.

Sources: Bayer, *Snap-Fit Joints for Plastics: A Design Manual* — the permissible deflection of
a cantilever snap arm from the material's permissible strain, the strain a given deflection
produces, and the deflection and mating forces the insertion angle and friction determine.
"""

from __future__ import annotations

from math import radians, tan
from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator

from .._models import Provenance, RevalidatedModel
from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_finite

_FINGER_DRAWING_SOURCE = "the snap-fit finger drawing (length, width, thickness, and angles)"
_MATERIAL_SOURCE = "the resin datasheet's permissible strain and secant modulus"
_FRICTION_SOURCE = "the cited or tested friction coefficient for the mating plastics"
_FORCE_SOURCE = "the computed deflection force or assembly-force requirement"


class _SnapFitInputError(RefusalError, ValueError):
    """A snap-fit input that cannot be used without correction."""


def _snapfit_refusal(message: str, *, subject: str, source: str) -> _SnapFitInputError:
    return _SnapFitInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _snapfit_input_source(name: str) -> str:
    if name in {"elastic_modulus", "permissible_strain"}:
        return _MATERIAL_SOURCE
    if name == "friction_coefficient":
        return _FRICTION_SOURCE
    if name == "deflection_force":
        return _FORCE_SOURCE
    return _FINGER_DRAWING_SOURCE


__all__ = [
    "PermissibleStrainPoint",
    "PermissibleStrainRecord",
    "SnapFitStrainScreen",
    "snap_fit_permissible_deflection",
    "snap_fit_strain",
    "snap_fit_deflection_force",
    "snap_fit_mating_force",
    "snap_fit_strain_screen",
]

#: How near a declared service temperature must be to a record's own temperature to be
#: that temperature, in kelvin. The same tolerance `plastic_retention` uses for a
#: creep-modulus record, and for the same reason: a datasheet prints 23 °C and a document
#: may say 296.15 K, which is the same condition written two ways.
_SAME_TEMPERATURE_K = 0.5

_RECORD_SOURCE = "the resin datasheet's permissible fibre strain at the service temperature"


def _require(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _snapfit_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_snapfit_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _snapfit_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_snapfit_input_source(name),
        )
    # Dimension is the easy half. A NaN magnitude passes every `<= 0` guard downstream
    # (all comparisons with NaN are False) and is then DROPPED by the max()/min() that
    # picks the governing case, so the answer comes back smaller, complete-looking, and
    # green. See units.require_finite.
    require_finite(value, name=name)


def _positive_length(value: Quantity, name: str) -> float:
    _require(value, "[length]", name)
    magnitude = value.to("mm").magnitude
    if magnitude <= 0:
        raise _snapfit_refusal(
            f"{name} must be positive; got {value}",
            subject=name,
            source=_snapfit_input_source(name),
        )
    return magnitude


def snap_fit_permissible_deflection(
    *, permissible_strain: float, length: Quantity, thickness: Quantity
) -> Quantity:
    """The deflection Y = ε·L²/(1.5·h) a constant-section snap finger can flex to.

    The largest undercut a cantilever snap can clear without over-straining: for a
    permissible fibre strain ``permissible_strain`` ε (the material allowable, e.g.
    0.02 for an unfilled thermoplastic), a finger of ``length`` L and root
    ``thickness`` h flexes to Y = ε·L²/(1.5·h). A longer or thinner finger clears a
    deeper undercut at the same strain. ε must be positive. Returns Y in mm.
    """
    require_finite(permissible_strain, name="permissible_strain")
    if permissible_strain <= 0:
        raise _snapfit_refusal(
            f"permissible_strain must be positive; got {permissible_strain}",
            subject="permissible_strain",
            source=_MATERIAL_SOURCE,
        )
    ell = _positive_length(length, "length")
    h = _positive_length(thickness, "thickness")
    return Quantity(magnitude=permissible_strain * ell**2 / (1.5 * h), unit="mm")


def snap_fit_strain(*, deflection: Quantity, length: Quantity, thickness: Quantity) -> float:
    """The peak root strain ε = 1.5·h·Y/L² of a constant-section snap finger.

    The inverse of :func:`snap_fit_permissible_deflection`: the fibre strain a required
    tip ``deflection`` Y imposes at the root of a finger of ``length`` L and root
    ``thickness`` h. Compare it against the material's permissible strain to screen the
    latch. Returns the dimensionless strain.
    """
    y = _positive_length(deflection, "deflection")
    ell = _positive_length(length, "length")
    h = _positive_length(thickness, "thickness")
    return 1.5 * h * y / ell**2


def snap_fit_deflection_force(
    *,
    permissible_strain: float,
    width: Quantity,
    thickness: Quantity,
    length: Quantity,
    elastic_modulus: Quantity,
) -> Quantity:
    """The force P = E·w·h²·ε/(6·L) to flex a snap finger to its permissible strain.

    The transverse force at the finger tip that develops the permissible fibre strain
    ``permissible_strain`` ε at the root: P = E·w·h²·ε/(6·L) for ``width`` w,
    ``thickness`` h, ``length`` L, and flexural ``elastic_modulus`` E. This is the
    finger's spring force — what holds the latch closed and, via the ramp, sets the
    mating force. ε must be positive. Returns the force in N.
    """
    require_finite(permissible_strain, name="permissible_strain")
    if permissible_strain <= 0:
        raise _snapfit_refusal(
            f"permissible_strain must be positive; got {permissible_strain}",
            subject="permissible_strain",
            source=_MATERIAL_SOURCE,
        )
    _require(elastic_modulus, "[pressure]", "elastic_modulus")
    w = _positive_length(width, "width")
    h = _positive_length(thickness, "thickness")
    ell = _positive_length(length, "length")
    e = elastic_modulus.to("MPa").magnitude
    if e <= 0:
        raise _snapfit_refusal(
            f"elastic_modulus must be positive; got {elastic_modulus}",
            subject="elastic_modulus",
            source=_MATERIAL_SOURCE,
        )
    force = e * w * h**2 * permissible_strain / (6.0 * ell)
    return Quantity(magnitude=force, unit="N")


def snap_fit_mating_force(
    *, deflection_force: Quantity, insertion_angle: float, friction_coefficient: float
) -> Quantity:
    """The assembly push W = P·(μ + tan α)/(1 − μ·tan α) to snap a finger home.

    Pushing the finger over its lead-in ramp resolves the spring force
    ``deflection_force`` P through the ramp angle and friction: W = P·(μ + tan α)/
    (1 − μ·tan α) for an ``insertion_angle`` α (degrees, the lead-in taper) and
    ``friction_coefficient`` μ. A shallow ramp (small α) assembles easily; as μ·tan α
    approaches 1 the finger locks and cannot be pushed in. α must be in (0, 90) with
    μ·tan α < 1, and μ non-negative. Returns the mating force in N.
    """
    require_finite(insertion_angle, name="insertion_angle")
    require_finite(friction_coefficient, name="friction_coefficient")
    _require(deflection_force, "[force]", "deflection_force")
    if not 0 < insertion_angle < 90:
        raise _snapfit_refusal(
            f"insertion_angle must be in (0, 90) degrees; got {insertion_angle}",
            subject="insertion_angle",
            source=_FINGER_DRAWING_SOURCE,
        )
    if friction_coefficient < 0:
        raise _snapfit_refusal(
            f"friction_coefficient must be non-negative; got {friction_coefficient}",
            subject="friction_coefficient",
            source=_FRICTION_SOURCE,
        )
    p = deflection_force.to("N").magnitude
    if p <= 0:
        raise _snapfit_refusal(
            f"deflection_force must be positive; got {deflection_force}",
            subject="deflection_force",
            source=_FORCE_SOURCE,
        )
    tan_a = tan(radians(insertion_angle))
    denominator = 1.0 - friction_coefficient * tan_a
    if denominator <= 0:
        raise _snapfit_refusal(
            "friction_coefficient*tan(insertion_angle) >= 1: the finger self-locks and "
            "cannot be pushed in; lower the insertion_angle or friction",
            subject="friction_coefficient and insertion_angle",
            source=_FINGER_DRAWING_SOURCE,
        )
    return Quantity(magnitude=p * (friction_coefficient + tan_a) / denominator, unit="N")


class PermissibleStrainPoint(BaseModel):
    """A resin's permissible fibre strain at one temperature, as its datasheet states it.

    Bayer's design manual makes this strain the design variable for a snap-fit, so the
    record is keyed on it rather than on a stress.

    One temperature, one strain. A polymer's allowable strain is not a material constant:
    it falls as the resin warms towards its glass transition, and for a glass-filled grade
    it can halve over the span a datasheet prints.
    """

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    temperature: Quantity
    strain: float


class PermissibleStrainRecord(RevalidatedModel):
    """A resin's permissible fibre strain by temperature, and where it was read (Bayer).

    The datasheet's own table, one ``PermissibleStrainPoint`` per temperature it prints.
    Nothing is interpolated between them and nothing is extrapolated past them: a screen
    asked at a temperature this record does not carry is not evaluated and says which
    temperatures it does carry.

    Why not interpolate, when the creep-modulus record interpolates in time? Because the
    curve is not smooth in the variable that matters. Between two printed temperatures a
    resin can pass its glass transition, where the allowable strain drops by a step, and a
    straight line through the two end points reports a value the material never has. Time
    under load has no such transition, so interpolating it in log time is a reading of the
    curve rather than a guess at one.
    """

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    points: tuple[PermissibleStrainPoint, ...]
    source: Provenance

    @model_validator(mode="after")
    def _a_record(self) -> PermissibleStrainRecord:
        if not self.points:
            raise _snapfit_refusal(
                "a permissible-strain record holds at least one temperature and the strain "
                "allowed there; an empty record would make every screen not evaluated and "
                "read as though the datasheet had been consulted",
                subject="points",
                source=_RECORD_SOURCE,
            )
        kelvin = []
        for point in self.points:
            strain = require_finite(point.strain, name="strain")
            # Elementary beam theory, which 1.5·h·Y/L² is, is a small-strain expression.
            # A "permissible strain" of 1.0 is 100% elongation, where no part of this
            # module's arithmetic is a reading of the material.
            if not 0 < strain < 1:
                raise _snapfit_refusal(
                    f"permissible strain {strain} at {point.temperature} is not a fibre "
                    "strain for a flexing finger; it is a fraction in (0, 1), such as 0.02 "
                    "for an unfilled engineering thermoplastic",
                    # `points`, not `strain`: this record's own fields are `points` and
                    # `source`, and a reader told to correct `strain` has nothing of that
                    # name to correct -- the value lives at `points[i].strain`.
                    subject="points",
                    source=_RECORD_SOURCE,
                )
            kelvin.append(_positive_temperature(point.temperature))
        for index, value in enumerate(kelvin):
            for other in kelvin[index + 1 :]:
                if abs(value - other) <= _SAME_TEMPERATURE_K:
                    raise _snapfit_refusal(
                        f"the record states two permissible strains at {value - 273.15:g} °C; "
                        "one temperature has one allowable, and nothing here chooses between "
                        "two",
                        subject="points",
                        source=_RECORD_SOURCE,
                    )
        return self

    def at(self, temperature: Quantity) -> PermissibleStrainPoint | None:
        """The point this record states at ``temperature``, or None if it states none."""
        wanted = _positive_temperature(temperature)
        for point in self.points:
            if abs(_positive_temperature(point.temperature) - wanted) <= _SAME_TEMPERATURE_K:
                return point
        return None

    @property
    def temperatures(self) -> str:
        """The temperatures this record carries, for a message that says what is missing."""
        return ", ".join(
            sorted(f"{point.temperature.to('degC').magnitude:g} °C" for point in self.points)
        )


class SnapFitStrainScreen(BaseModel):
    """The strain a snap finger's deflection imposes, against the allowable at temperature.

    A snap-fit is designed by strain (Bayer), so this is the screen's whole verdict: the
    strain the geometry demands, and the strain the resin permits where the datasheet says
    so.

    ``strain`` is the peak root strain the deflection demands and is always computed — it is
    geometry, and no material declaration is needed for it. ``permissible`` and
    ``utilisation`` are None with ``reason`` when the record carries no allowable at the
    service temperature: the finger's strain is reported, and no verdict is, because a
    verdict would need a number the datasheet does not state at that condition.
    """

    model_config = ConfigDict(frozen=True)

    strain: float
    temperature_c: float
    evaluated: bool
    permissible: float | None = None
    utilisation: float | None = None
    source: Provenance | None = None
    reason: str | None = None

    @property
    def within_allowable(self) -> bool | None:
        """Whether the finger stays inside the allowable; None when not evaluated."""
        return None if self.utilisation is None else self.utilisation <= 1.0

    def __str__(self) -> str:
        if not self.evaluated:
            return (
                f"snap-fit strain {self.strain:.3%} at {self.temperature_c:g} °C — allowable "
                f"not evaluated: {self.reason}"
            )
        verdict = "within" if self.within_allowable else "over"
        return (
            f"snap-fit strain {self.strain:.3%} against {self.permissible:.3%} permissible at "
            f"{self.temperature_c:g} °C: {self.utilisation:.0%} of the allowable, {verdict} "
            f"it ({self.source})"
        )


def _positive_temperature(value: Any) -> float:
    """``value`` in kelvin, refusing anything that is not an absolute temperature."""
    _require(value, "[temperature]", "temperature")
    kelvin = float(value.to("K").magnitude)
    require_finite(kelvin, name="temperature")
    if kelvin <= 0:
        raise _snapfit_refusal(
            f"temperature {value} is not an absolute temperature; a service temperature is "
            "above absolute zero, and a record is keyed on the condition, not on a difference",
            subject="temperature",
            source=_RECORD_SOURCE,
        )
    return kelvin


def snap_fit_strain_screen(
    *,
    deflection: Quantity,
    length: Quantity,
    thickness: Quantity,
    temperature: Quantity,
    record: PermissibleStrainRecord,
) -> SnapFitStrainScreen:
    """A snap finger screened at ``temperature`` against the allowable the record states (Bayer).

    The strain is :func:`snap_fit_strain`'s, which is geometry alone. The allowable comes
    from ``record`` at ``temperature`` (within half a kelvin) and from nowhere else: a
    record that states its strain only at 23 °C gives no verdict at 85 °C, and the result
    says which temperatures it does state. Never interpolated, never extrapolated —
    between two printed temperatures a resin can pass its glass transition, and a straight
    line through the end points reports a value the material never has.
    """
    if not isinstance(record, PermissibleStrainRecord):
        raise _snapfit_refusal(
            f"record must be a PermissibleStrainRecord; got {record!r}",
            subject="record",
            source=_RECORD_SOURCE,
        )
    strain = snap_fit_strain(deflection=deflection, length=length, thickness=thickness)
    kelvin = _positive_temperature(temperature)
    celsius = kelvin - 273.15
    point = record.at(temperature)
    if point is None:
        return SnapFitStrainScreen(
            strain=strain,
            temperature_c=celsius,
            evaluated=False,
            source=record.source,
            reason=(
                f"the record states no permissible strain at {celsius:g} °C (it states one at "
                f"{record.temperatures}); declare one there, as no temperature is "
                "interpolated or extrapolated"
            ),
        )
    permissible = float(point.strain)
    return SnapFitStrainScreen(
        strain=strain,
        temperature_c=celsius,
        evaluated=True,
        permissible=permissible,
        utilisation=strain / permissible,
        source=record.source,
    )
