"""T1 stress-combination utilities (von Mises equivalent stress).

The individual checks in this package report component stresses — a bending
stress from a beam, a shear stress from a shaft. A ductile part yields on the
*combined* state, so those components are rolled into a single von Mises
equivalent stress before comparing to the yield strength:

    plane stress:      σ_vm = √(σx² − σx·σy + σy² + 3·τxy²)
    bending + torsion: σ_vm = √(σ² + 3·τ²)   (the common shaft case)
    triaxial:          σ_vm = √(½·[(σ₁−σ₂)² + (σ₂−σ₃)² + (σ₃−σ₁)²])

The triaxial form takes three principal stresses directly — e.g. the
hoop/radial/longitudinal triad at a thick-wall vessel bore. Inputs and outputs
are dimension-checked :class:`~anvilate.units.Quantity` stresses; a helper
returns the factor of safety against yield.
"""

from __future__ import annotations

from math import acos, atan2, cos, degrees, pi, radians, sin, sqrt

from pydantic import BaseModel, ConfigDict

from ..refusal import RefusalError, Remedy
from ..scorecard import Need, ScorecardEntry, ValueSource
from ..units import Quantity, require_finite

_STRESS_STATE_SOURCE = "the verified load-case stress results"
_STRESS_GEOMETRY_SOURCE = "the component drawing or cited stress-concentration reference"
_STRESS_STRENGTH_SOURCE = "the material certificate or approved allowable-strength basis"


class _StressInputError(RefusalError, ValueError):
    """Invalid stress-analysis input with a machine-readable repair."""


def _stress_refusal(message: str, *, subject: str, source: str) -> _StressInputError:
    return _StressInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


__all__ = [
    "von_mises_plane_stress",
    "von_mises_bending_torsion",
    "von_mises_principal",
    "octahedral_shear_stress",
    "principal_stresses_plane",
    "principal_angle_plane",
    "max_shear_stress_plane",
    "plane_stress_at_angle",
    "principal_stresses_3d",
    "tresca_equivalent_stress",
    "tresca_principal",
    "yield_safety_factor",
    "strength_scorecard",
    "CombinedNormalStress",
    "combine_axial_bending",
    "concentrated_stress",
    "elliptical_hole_stress_concentration",
]


def _require_stress(value: Quantity, name: str) -> float:
    if not isinstance(value, Quantity):
        raise _stress_refusal(
            f"{name} must be a [pressure] quantity; got {value!r}",
            subject=name,
            source=_STRESS_STRENGTH_SOURCE if name == "yield_strength" else _STRESS_STATE_SOURCE,
        )
    if not value.has_dimension("[pressure]"):
        raise _stress_refusal(
            f"{name} must be a [pressure] quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_STRESS_STRENGTH_SOURCE if name == "yield_strength" else _STRESS_STATE_SOURCE,
        )
    # `tresca_principal` takes max() - min() over the three principals, and a NaN in the
    # middle slot was DROPPED by both while a NaN in the first propagated -- the answer
    # depended on argument order, which is itself the proof it was wrong.
    require_finite(value, name=name)
    return value.to("MPa").magnitude


class CombinedNormalStress(BaseModel):
    """The extreme-fibre normal stresses of combined axial + bending loading.

    ``tension_fibre`` is the axial stress plus the bending stress (the most
    tensile fibre); ``compression_fibre`` is the axial minus the bending (the most
    compressive). ``peak_magnitude`` is the larger of the two in magnitude — the
    stress that governs a yield check.
    """

    model_config = ConfigDict(frozen=True)

    tension_fibre: Quantity
    compression_fibre: Quantity

    @property
    def peak_magnitude(self) -> Quantity:
        t = abs(self.tension_fibre.to("MPa").magnitude)
        c = abs(self.compression_fibre.to("MPa").magnitude)
        return Quantity(magnitude=max(t, c), unit="MPa")

    def __str__(self) -> str:
        return (
            f"combined: tension fibre {self.tension_fibre.to('MPa')}, "
            f"compression fibre {self.compression_fibre.to('MPa')}"
        )


def combine_axial_bending(
    *,
    axial_stress: Quantity,
    bending_stress: Quantity,
) -> CombinedNormalStress:
    """Superpose a uniform ``axial_stress`` and a ``bending_stress`` on a section.

    Bending puts one fibre in tension and the opposite in compression; the axial
    stress shifts both. Returns the two extreme-fibre stresses (axial ± |bending|)
    — the governing normal stresses for an eccentrically-loaded member or a
    beam-column. Both inputs must be stresses; a signed ``axial_stress`` (negative
    for compression) carries through.
    """
    a = _require_stress(axial_stress, "axial_stress")
    b = abs(_require_stress(bending_stress, "bending_stress"))
    return CombinedNormalStress(
        tension_fibre=Quantity(magnitude=a + b, unit="MPa"),
        compression_fibre=Quantity(magnitude=a - b, unit="MPa"),
    )


def concentrated_stress(*, nominal_stress: Quantity, kt: float) -> Quantity:
    """The peak local stress σ_max = K_t·σ_nom at a geometric stress raiser.

    A fillet, hole, groove, or notch amplifies the nominal (net-section) stress by
    the geometric stress-concentration factor ``kt`` (read from a Peterson/Roark
    chart for the feature — those charts are not bundled). ``nominal_stress`` must
    be a stress and ``kt`` at least 1 (a raiser never reduces stress). Returns the
    peak stress in MPa.
    """
    require_finite(kt, name="kt")
    sigma = _require_stress(nominal_stress, "nominal_stress")
    if kt < 1:
        raise _stress_refusal(
            f"kt must be at least 1 (a stress raiser); got {kt}",
            subject="kt",
            source=_STRESS_GEOMETRY_SOURCE,
        )
    return Quantity(magnitude=kt * sigma, unit="MPa")


def elliptical_hole_stress_concentration(
    *, semi_axis_across_load: Quantity, semi_axis_along_load: Quantity
) -> float:
    """The Inglis stress-concentration factor K_t = 1 + 2·a/b of an elliptical hole.

    An elliptical hole in a wide plate under uniaxial tension concentrates the
    stress at the ends of the axis across the load. Inglis's exact solution gives
    K_t = 1 + 2·a/b, where ``semi_axis_across_load`` a is the semi-axis
    perpendicular to the load (the one that raises the stress) and
    ``semi_axis_along_load`` b the semi-axis parallel to it. A circular hole (a = b)
    gives the familiar K_t = 3; a hole stretched across the load raises it without
    limit, so a crack-like slit (b → 0) is why sharp flaws are so dangerous. Feed
    the result to :func:`concentrated_stress`. Both semi-axes are positive lengths.
    Returns the dimensionless K_t, which is 3 for a circular hole, above 3 for an
    ellipse stretched across the load, and *below* 3 (down toward 1) for one
    elongated along it — a hole aligned with the load concentrates less, not more.
    """
    require_finite(semi_axis_across_load, name="semi_axis_across_load")
    require_finite(semi_axis_along_load, name="semi_axis_along_load")
    if not isinstance(semi_axis_across_load, Quantity):
        raise _stress_refusal(
            f"semi_axis_across_load must be a [length] quantity; got {semi_axis_across_load!r}",
            subject="semi_axis_across_load",
            source=_STRESS_GEOMETRY_SOURCE,
        )
    if not semi_axis_across_load.has_dimension("[length]"):
        raise _stress_refusal(
            f"semi_axis_across_load must be a [length] quantity; got {semi_axis_across_load}",
            subject="semi_axis_across_load",
            source=_STRESS_GEOMETRY_SOURCE,
        )
    if not isinstance(semi_axis_along_load, Quantity):
        raise _stress_refusal(
            f"semi_axis_along_load must be a [length] quantity; got {semi_axis_along_load!r}",
            subject="semi_axis_along_load",
            source=_STRESS_GEOMETRY_SOURCE,
        )
    if not semi_axis_along_load.has_dimension("[length]"):
        raise _stress_refusal(
            f"semi_axis_along_load must be a [length] quantity; got {semi_axis_along_load}",
            subject="semi_axis_along_load",
            source=_STRESS_GEOMETRY_SOURCE,
        )
    a = semi_axis_across_load.to("mm").magnitude
    b = semi_axis_along_load.to("mm").magnitude
    if a <= 0:
        raise _stress_refusal(
            f"semi_axis_across_load must be positive; got {semi_axis_across_load}",
            subject="semi_axis_across_load",
            source=_STRESS_GEOMETRY_SOURCE,
        )
    if b <= 0:
        raise _stress_refusal(
            f"semi_axis_along_load must be positive; got {semi_axis_along_load}",
            subject="semi_axis_along_load",
            source=_STRESS_GEOMETRY_SOURCE,
        )
    return 1.0 + 2.0 * a / b


def von_mises_plane_stress(
    *,
    sigma_x: Quantity,
    sigma_y: Quantity,
    tau_xy: Quantity,
) -> Quantity:
    """The von Mises equivalent stress for a 2D plane-stress state.

    σ_vm = √(σx² − σx·σy + σy² + 3·τxy²). All three components must be stresses
    (pressure). Returns the equivalent stress in MPa.
    """
    sx = _require_stress(sigma_x, "sigma_x")
    sy = _require_stress(sigma_y, "sigma_y")
    txy = _require_stress(tau_xy, "tau_xy")
    vm = sqrt(sx * sx - sx * sy + sy * sy + 3 * txy * txy)
    return Quantity(magnitude=vm, unit="MPa")


def principal_stresses_plane(
    *,
    sigma_x: Quantity,
    sigma_y: Quantity,
    tau_xy: Quantity,
) -> tuple[Quantity, Quantity]:
    """The two in-plane principal stresses of a plane-stress state.

    σ₁,₂ = (σx+σy)/2 ± √(((σx−σy)/2)² + τxy²). Returns ``(σ₁, σ₂)`` with σ₁ ≥ σ₂,
    both in MPa. The out-of-plane principal is zero for plane stress.
    """
    sx = _require_stress(sigma_x, "sigma_x")
    sy = _require_stress(sigma_y, "sigma_y")
    txy = _require_stress(tau_xy, "tau_xy")
    centre = (sx + sy) / 2
    radius = sqrt(((sx - sy) / 2) ** 2 + txy * txy)
    return (
        Quantity(magnitude=centre + radius, unit="MPa"),
        Quantity(magnitude=centre - radius, unit="MPa"),
    )


def principal_angle_plane(
    *,
    sigma_x: Quantity,
    sigma_y: Quantity,
    tau_xy: Quantity,
) -> Quantity:
    """The orientation of the major principal stress in a plane-stress state.

    The principal stresses (:func:`principal_stresses_plane`) act on planes rotated
    from the x-axis by θ_p = ½·atan2(2·τxy, σx − σy) — the angle at which the shear
    stress vanishes and the *major* principal σ₁ acts. This is what turns a
    strain-gauge rosette or a combined-loading state into a physical direction, and it
    locates the plane a brittle crack opens on. ``sigma_x`` σx, ``sigma_y`` σy, and
    ``tau_xy`` τxy are the plane-stress components; the maximum-shear planes lie at
    θ_p ± 45°. The quadrant-aware atan2 returns θ_p in (−90°, 90°] — for pure shear
    it is 45°, for a uniaxial σx it is 0°. Returns the angle in degrees.
    """
    sx = _require_stress(sigma_x, "sigma_x")
    sy = _require_stress(sigma_y, "sigma_y")
    txy = _require_stress(tau_xy, "tau_xy")
    return Quantity(magnitude=0.5 * degrees(atan2(2.0 * txy, sx - sy)), unit="degree")


def max_shear_stress_plane(
    *,
    sigma_x: Quantity,
    sigma_y: Quantity,
    tau_xy: Quantity,
) -> Quantity:
    """The maximum shear stress τ_max of a plane-stress state.

    τ_max = (σ_max − σ_min)/2 over the three principal stresses (the two in-plane
    principals and the zero out-of-plane one) — the basis of the Tresca criterion.
    Returns the shear stress in MPa.
    """
    s1, s2 = principal_stresses_plane(sigma_x=sigma_x, sigma_y=sigma_y, tau_xy=tau_xy)
    principals = (s1.to("MPa").magnitude, s2.to("MPa").magnitude, 0.0)
    return Quantity(magnitude=(max(principals) - min(principals)) / 2, unit="MPa")


def principal_stresses_3d(
    *,
    sigma_x: Quantity,
    sigma_y: Quantity,
    sigma_z: Quantity,
    tau_xy: Quantity,
    tau_yz: Quantity,
    tau_zx: Quantity,
) -> tuple[Quantity, Quantity, Quantity]:
    """The three principal stresses of a general (triaxial) stress state.

    The eigenvalues of the symmetric stress tensor — the three mutually perpendicular
    normal stresses on the planes where all shear vanishes — for a full 3D state, where
    the plane-stress :func:`principal_stresses_plane` is not enough (a shaft with axial
    plus bending plus torsion plus contact, a thick-wall bore, a weld under combined load).
    Computed by the numerically stable trigonometric (Smith) solution of the stress cubic
    σ³ − I₁σ² + I₂σ − I₃ = 0. ``sigma_x``, ``sigma_y``, ``sigma_z`` are the normal
    components and ``tau_xy``, ``tau_yz``, ``tau_zx`` the shears. Feed the result to
    :func:`von_mises_principal` or :func:`tresca_principal` for a yield screen. Returns
    ``(σ₁, σ₂, σ₃)`` ordered σ₁ ≥ σ₂ ≥ σ₃, all in MPa.
    """
    sx = _require_stress(sigma_x, "sigma_x")
    sy = _require_stress(sigma_y, "sigma_y")
    sz = _require_stress(sigma_z, "sigma_z")
    txy = _require_stress(tau_xy, "tau_xy")
    tyz = _require_stress(tau_yz, "tau_yz")
    tzx = _require_stress(tau_zx, "tau_zx")
    p1 = txy * txy + tyz * tyz + tzx * tzx
    if p1 == 0.0:
        ordered = sorted((sx, sy, sz), reverse=True)
        return tuple(Quantity(magnitude=v, unit="MPa") for v in ordered)
    q = (sx + sy + sz) / 3.0
    p2 = (sx - q) ** 2 + (sy - q) ** 2 + (sz - q) ** 2 + 2.0 * p1
    p = sqrt(p2 / 6.0)
    a, b, c = (sx - q) / p, (sy - q) / p, (sz - q) / p
    d, e, f = txy / p, tyz / p, tzx / p
    det_b = a * b * c + 2.0 * d * e * f - a * e * e - b * f * f - c * d * d
    r = max(-1.0, min(1.0, det_b / 2.0))
    phi = acos(r) / 3.0
    s1 = q + 2.0 * p * cos(phi)
    s3 = q + 2.0 * p * cos(phi + 2.0 * pi / 3.0)
    s2 = 3.0 * q - s1 - s3
    return (
        Quantity(magnitude=s1, unit="MPa"),
        Quantity(magnitude=s2, unit="MPa"),
        Quantity(magnitude=s3, unit="MPa"),
    )


def plane_stress_at_angle(
    *,
    sigma_x: Quantity,
    sigma_y: Quantity,
    tau_xy: Quantity,
    angle: float,
) -> tuple[Quantity, Quantity]:
    """The normal and shear stress on a plane inclined at ``angle`` (stress transformation).

    Mohr's circle for an arbitrary plane, not just the principal one: rotating the
    reference axes by θ resolves a plane-stress state onto a plane whose normal is at θ
    from the x-axis. σ_n(θ) = (σx+σy)/2 + (σx−σy)/2·cos2θ + τxy·sin2θ and
    τ_n(θ) = −(σx−σy)/2·sin2θ + τxy·cos2θ. ``sigma_x`` σx, ``sigma_y`` σy, and ``tau_xy``
    τxy are the plane-stress components, and ``angle`` θ the plane-normal orientation **in
    degrees** from the x-axis. This is what gives the stress across a weld throat, a bonded
    lap at an angle, a ply direction, or a geological fault plane — the components a failure
    check on that specific plane needs. At θ = 0 it returns (σx, τxy); the principal planes
    (:func:`principal_angle_plane`) are where τ_n vanishes. Returns ``(normal_stress,
    shear_stress)`` in MPa.
    """
    require_finite(angle, name="angle")
    sx = _require_stress(sigma_x, "sigma_x")
    sy = _require_stress(sigma_y, "sigma_y")
    txy = _require_stress(tau_xy, "tau_xy")
    two_theta = 2.0 * radians(angle)
    average = (sx + sy) / 2.0
    half_diff = (sx - sy) / 2.0
    normal = average + half_diff * cos(two_theta) + txy * sin(two_theta)
    shear = -half_diff * sin(two_theta) + txy * cos(two_theta)
    return (
        Quantity(magnitude=normal, unit="MPa"),
        Quantity(magnitude=shear, unit="MPa"),
    )


def tresca_equivalent_stress(
    *,
    sigma_x: Quantity,
    sigma_y: Quantity,
    tau_xy: Quantity,
) -> Quantity:
    """The Tresca (maximum-shear) equivalent stress of a plane-stress state.

    σ_tresca = σ_max − σ_min over the three principal stresses (out-of-plane = 0),
    i.e. twice :func:`max_shear_stress_plane`. The Tresca criterion is the more
    conservative alternative to von Mises (σ_tresca ≥ σ_vm always), required by
    some pressure-vessel and structural codes. Returns the equivalent stress in MPa.
    """
    tau_max = max_shear_stress_plane(sigma_x=sigma_x, sigma_y=sigma_y, tau_xy=tau_xy)
    return Quantity(magnitude=2 * tau_max.to("MPa").magnitude, unit="MPa")


def von_mises_principal(
    *,
    sigma_1: Quantity,
    sigma_2: Quantity,
    sigma_3: Quantity,
) -> Quantity:
    """The von Mises equivalent stress of a general triaxial principal state.

    σ_vm = √(½·[(σ₁−σ₂)² + (σ₂−σ₃)² + (σ₃−σ₁)²]) for the three principal stresses,
    which need not be ordered. Unlike :func:`von_mises_plane_stress` this takes a
    fully three-dimensional state, so it accepts the hoop/radial/longitudinal
    triad from a thick-wall :func:`~anvilate.analysis.thick_wall_cylinder` bore
    directly. All three must be stresses. Returns the equivalent stress in MPa.
    """
    s1 = _require_stress(sigma_1, "sigma_1")
    s2 = _require_stress(sigma_2, "sigma_2")
    s3 = _require_stress(sigma_3, "sigma_3")
    vm = sqrt(((s1 - s2) ** 2 + (s2 - s3) ** 2 + (s3 - s1) ** 2) / 2)
    return Quantity(magnitude=vm, unit="MPa")


def octahedral_shear_stress(
    *,
    sigma_1: Quantity,
    sigma_2: Quantity,
    sigma_3: Quantity,
) -> Quantity:
    """The octahedral shear stress τ_oct = ⅓·√[(σ₁−σ₂)² + (σ₂−σ₃)² + (σ₃−σ₁)²].

    The shear stress on the octahedral plane (equally inclined to the three
    principal directions), and the physical quantity the distortion-energy yield
    theory is built on: yielding begins when τ_oct reaches √2/3·S_y. It relates to
    the von Mises stress by τ_oct = (√2/3)·σ_vm, so it carries the same information
    as :func:`von_mises_principal` in the shear form some plasticity and
    rock/soil-mechanics workflows use directly. ``sigma_1``, ``sigma_2``, ``sigma_3``
    are the three principal stresses (unordered). Returns the octahedral shear stress
    in MPa.
    """
    s1 = _require_stress(sigma_1, "sigma_1")
    s2 = _require_stress(sigma_2, "sigma_2")
    s3 = _require_stress(sigma_3, "sigma_3")
    tau = sqrt((s1 - s2) ** 2 + (s2 - s3) ** 2 + (s3 - s1) ** 2) / 3.0
    return Quantity(magnitude=tau, unit="MPa")


def tresca_principal(
    *,
    sigma_1: Quantity,
    sigma_2: Quantity,
    sigma_3: Quantity,
) -> Quantity:
    """The Tresca (maximum-shear) equivalent stress of a general triaxial state.

    σ_tresca = σ_max − σ_min over the three principal stresses (unordered) — the
    three-dimensional counterpart of :func:`tresca_equivalent_stress`, and always
    at least the von Mises value. Feeds the same thick-wall bore triad. All three
    must be stresses. Returns the equivalent stress in MPa.
    """
    principals = (
        _require_stress(sigma_1, "sigma_1"),
        _require_stress(sigma_2, "sigma_2"),
        _require_stress(sigma_3, "sigma_3"),
    )
    return Quantity(magnitude=max(principals) - min(principals), unit="MPa")


def von_mises_bending_torsion(
    *,
    bending_stress: Quantity,
    shear_stress: Quantity,
) -> Quantity:
    """The von Mises equivalent stress for the common bending-plus-torsion case.

    σ_vm = √(σ² + 3·τ²), the plane-stress form with a single normal stress
    ``bending_stress`` (σ) and a single shear ``shear_stress`` (τ) — e.g. a shaft
    carrying both a bending moment and a torque. Returns the equivalent stress in
    MPa.
    """
    sigma = _require_stress(bending_stress, "bending_stress")
    tau = _require_stress(shear_stress, "shear_stress")
    vm = sqrt(sigma * sigma + 3 * tau * tau)
    return Quantity(magnitude=vm, unit="MPa")


def yield_safety_factor(equivalent_stress: Quantity, yield_strength: Quantity) -> float:
    """The factor of safety against yielding: yield strength / equivalent stress.

    Both arguments must be stresses. A value below 1 means the part yields.
    """
    sigma = _require_stress(equivalent_stress, "equivalent_stress")
    sy = _require_stress(yield_strength, "yield_strength")
    if sy <= 0:
        # A strength has no sign convention, and a negative one divides into a negative
        # factor: a reading of "0.8" and a reading of "-0.8" are both below 1, so the
        # verdict looks right while the number behind it is not a strength.
        raise _stress_refusal(
            f"yield_strength is a material property and must be positive; got {yield_strength}",
            subject="yield_strength",
            source=_STRESS_STRENGTH_SOURCE,
        )
    if sigma < 0:
        # A von Mises or Tresca stress is a magnitude, never below zero. A negative one is a
        # signed normal stress passed in its place, and it divides into a negative factor
        # that still reads as "below 1, yields" while measuring nothing.
        raise _stress_refusal(
            f"equivalent_stress is an equivalent (von Mises or Tresca) stress and cannot be "
            f"negative; got {equivalent_stress}. A signed normal stress goes through "
            "von_mises_plane_stress or tresca_equivalent_stress first",
            subject="equivalent_stress",
            source=_STRESS_STATE_SOURCE,
        )
    if sigma == 0:
        raise _stress_refusal(
            "equivalent_stress is zero: there is no safety factor to report, because "
            "there is nothing to divide. A load case that does not stress the member in "
            "this direction is NOT_EVALUATED, not infinitely safe — strength_scorecard "
            "in this module returns exactly that.",
            subject="equivalent_stress",
            source=_STRESS_STATE_SOURCE,
        )
    return sy / sigma


# What a check here could not run without, for the report in `anvilate.needs`.
_NEEDS_AN_ALLOWABLE = Need(
    declaration="allowable",
    takes="the allowable strength, from the material record or a cited table",
    dimension="[pressure]",
    units=("MPa", "ksi"),
    sources=(ValueSource.DATABASE, ValueSource.STANDARD, ValueSource.MEASUREMENT),
)
_NEEDS_A_STRESS = Need(
    declaration="stress",
    takes="the stress the load produces",
    dimension="[pressure]",
    units=("MPa", "ksi"),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)


def strength_scorecard(
    name: str,
    *,
    stress: Quantity,
    allowable: Quantity | None,
    required: float,
    upper: float | None = None,
    unavailable_detail: str | None = None,
) -> ScorecardEntry:
    """Screen a computed ``stress`` against a material ``allowable`` strength.

    Builds a :class:`~anvilate.scorecard.ScorecardEntry`: the safety factor is
    ``allowable``/|``stress``| (stress magnitude, so tension and compression are
    treated alike), judged against the ``required`` minimum. When ``allowable`` is
    ``None`` — a material property that is not in the database, such as an
    unlisted endurance limit — the entry is ``NOT_EVALUATED`` rather than a silent
    pass, honouring the No-silent-green rule. A zero ``stress`` is ``NOT_EVALUATED``
    for the same reason: there was no demand to check, which is not the same as a
    demand that was checked and cleared. ``stress`` (and ``allowable`` when
    given) must be stresses.

    ``upper`` opts into a two-sided band: a safety factor above it is
    ``OVER_MARGIN`` — a pass flagged as over-engineered, never blocking. Omit it
    and high margins pass silently.

    ``unavailable_detail`` replaces the generic "safety factor unavailable" line when the
    caller knows *why* there is no allowable. "Not evaluated" is only better than a silent
    pass if it says what is missing: a check refused because the material carries a typical
    strength where its clause demands a specification minimum is a data decision somebody can
    act on, and "safety factor unavailable" is not.
    """
    require_finite(required, name="required")
    if upper is not None:
        require_finite(upper, name="upper")
    sigma = abs(_require_stress(stress, "stress"))
    if allowable is None:
        computed = None
    else:
        strength = _require_stress(allowable, "allowable")
        # A zero applied stress is not a check that passed — it is a check with nothing to
        # evaluate. Dividing by it gave an infinite safety factor, i.e. the strongest
        # possible PASS, and with an `upper` band it read 'exceeds target band by inf —
        # over-engineered'. `None` -> NOT_EVALUATED, matching loads.combination_scorecard.
        computed = None if sigma == 0 else strength / sigma
    if allowable is None:
        reason = (
            f"no allowable strength was given for {name}; pass `allowable` from the material "
            "record or a cited table"
        )
    else:
        reason = (
            f"the stress on {name} is zero, so there is no demand to screen; declare the load "
            "that stresses it"
        )
    entry = ScorecardEntry.from_safety_factor(
        name,
        computed=computed,
        required=required,
        upper=upper,
        unavailable=reason,
        needs=(_NEEDS_AN_ALLOWABLE,) if allowable is None else (_NEEDS_A_STRESS,),
    )
    # The caller's own reason is about the allowable, so it replaces only that one: a zero
    # stress beside a known allowable is a missing demand, whatever the allowable's story.
    if allowable is None and unavailable_detail is not None:
        return entry.model_copy(update={"detail": unavailable_detail})
    return entry
