"""T1 analytical spur-gear tooth bending (Lewis equation) and train kinematics.

A spur-gear tooth is a short cantilever loaded at its tip by the transmitted
tangential force W_t. The Lewis equation treats it as a beam of parabolic
uniform strength and gives the root bending stress

    σ = W_t / (F · m · Y)

where F is the face width, m the module (pitch diameter ÷ number of teeth), and Y
the Lewis form factor — a dimensionless number that captures the tooth's shape and
grows with the number of teeth (about 0.29 at 15 teeth, 0.34 at 20, 0.41 at 40 for
a 20° full-depth tooth). Y is read from a table for the tooth count and pressure
angle, so it is supplied as an argument, the same way a material allowable is.

The transmitted tangential load itself comes from the torque, W_t = 2·T/d over the
pitch diameter d. This is the classic static Lewis screen (Shigley); a real gear
also applies a velocity factor for dynamic load and the AGMA geometry/stress-cycle
factors on top. Inputs are dimension-checked
:class:`~anvilate.units.Quantity` values; Y is a positive dimensionless float.

The kinematics half covers gear *trains*: the signed train value
e = ±∏(driver teeth)/∏(driven teeth) of a simple or compound train, and the
planetary (epicyclic) sun/carrier/ring speed relation via the Willis equation
N_r·ω_r + N_s·ω_s = (N_r + N_s)·ω_c, together with the whole-tooth planet size
N_p = (N_r − N_s)/2 and the equal-spacing assembly condition
(N_s + N_r) divisible by the planet count (Shigley ch. 13).
"""

from __future__ import annotations

import difflib
from collections.abc import Sequence
from math import acos, atan2, cos, degrees, pi, prod, radians, sin, sqrt, tan

from pydantic import BaseModel, ConfigDict

from ..units import Quantity, require_count, require_finite
from ..units.rotation import angular_speed_rad_per_s, revolutions_per_minute, revolutions_per_second
from ._counting import whole_count_ceil
from ._power_transmission import _drive_refusal
from .contact import hertz_cylinder_contact

# Barth velocity-factor constants Kv = (A + f(V))/A, by tooth manufacturing quality:
# cut/milled uses V, hobbed/shaped and precision ground/shaved use sqrt(V) (V m/s).
_BARTH_FACTORS = {
    "cut": (6.1, False),
    "hobbed": (3.56, True),
    "precision": (5.56, True),
}

_GEAR_GEOMETRY_SOURCE = "the gearset drawing or selected gear catalogue"
_GEAR_LOAD_SOURCE = "the gearbox operating torque or load case"
_GEAR_SPEED_SOURCE = "the shaft-speed declaration"
_GEAR_RATING_SOURCE = "the AGMA/ISO rating basis and material property records"
_GEAR_TRAIN_SOURCE = "the gearbox kinematic layout or gear-train drawing"


def _gear_input_source(name: str) -> str:
    if name in {"torque", "input_torque", "tangential_load"}:
        return _GEAR_LOAD_SOURCE
    if "speed" in name or "frequency" in name:
        return _GEAR_SPEED_SOURCE
    if name in {"allowable_stress", "modulus_pinion", "modulus_gear"}:
        return _GEAR_RATING_SOURCE
    return _GEAR_GEOMETRY_SOURCE


__all__ = [
    "helical_face_contact_ratio",
    "gear_tangential_load",
    "gear_radial_load",
    "gear_normal_load",
    "bevel_pitch_cone_angle",
    "bevel_gear_radial_load",
    "bevel_gear_axial_load",
    "helical_gear_axial_thrust",
    "helical_gear_radial_load",
    "helical_virtual_teeth",
    "pitch_line_velocity",
    "barth_velocity_factor",
    "lewis_bending_stress",
    "lewis_module_for_bending_stress",
    "agma_bending_stress",
    "agma_module_for_bending_stress",
    "agma_contact_stress",
    "gear_contact_stress",
    "spur_gear_contact_ratio",
    "minimum_teeth_to_avoid_undercut",
    "involute_function",
    "involute_angle",
    "base_tangent_length",
    "gear_tooth_thickness_at_radius",
    "gear_pitch_diameter",
    "gear_outside_diameter",
    "gear_root_diameter",
    "gear_center_distance",
    "gear_module_for_center_distance",
    "operating_pressure_angle",
    "profile_shift_sum_for_center_distance",
    "gear_train_value",
    "gear_train_efficiency",
    "reverted_train_is_coaxial",
    "planetary_planet_teeth",
    "planetary_can_assemble",
    "planetary_speed",
    "PlanetaryTorques",
    "planetary_torques",
    "gear_mesh_frequency",
    "gear_tooth_repeat_frequency",
]


def _require(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _drive_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_gear_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _drive_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_gear_input_source(name),
        )
    # Dimension is the easy half. A NaN magnitude passes every `<= 0` guard downstream
    # (all comparisons with NaN are False) and is then DROPPED by the max()/min() that
    # picks the governing case, so the answer comes back smaller, complete-looking, and
    # green. See units.require_finite.
    require_finite(value, name=name)


def gear_tangential_load(*, torque: Quantity, pitch_diameter: Quantity) -> Quantity:
    """The tangential (transmitted) load W_t = 2·T/d on a gear tooth.

    A gear carrying ``torque`` T on a pitch circle of diameter ``pitch_diameter`` d
    transmits the tangential force W_t = 2·T/d at the pitch line — the load the
    Lewis screen bends the tooth with, and the radial/separating load derives from
    it via the pressure angle. ``torque`` must be a torque and ``pitch_diameter`` a
    positive length. Returns the force in newtons.
    """
    _require(torque, "[force] * [length]", "torque")
    _require(pitch_diameter, "[length]", "pitch_diameter")
    if pitch_diameter.to("mm").magnitude <= 0:
        raise _drive_refusal(
            f"pitch_diameter must be positive; got {pitch_diameter}",
            subject="pitch_diameter",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    if torque.magnitude == 0:
        raise _drive_refusal(
            "torque is zero: a gear transmitting no torque has no tangential load to "
            "screen. That is nothing to evaluate, not a mesh at zero margin.",
            subject="torque",
            source=_GEAR_LOAD_SOURCE,
        )
    # A reversing or back-driving mesh torque is real, and its magnitude is the load the
    # tooth carries. Left signed, this producer handed a negative W_t to three consumers
    # in this module and got three different answers out: a COMPLEX contact stress from
    # agma_contact_stress, a bare math domain error from gear_contact_stress, and a
    # quietly negative bending stress from lewis_bending_stress.
    torque = Quantity(magnitude=abs(torque.magnitude), unit=torque.unit)
    force = 2.0 * torque.pint / pitch_diameter.pint
    return Quantity(magnitude=float(force.to("N").magnitude), unit="N")


def _check_pressure_angle(pressure_angle: float, name: str = "pressure_angle") -> float:
    if not 0 < pressure_angle < 90:
        raise _drive_refusal(
            f"{name} (degrees) must lie in (0, 90); got {pressure_angle}",
            subject=name,
            source=_GEAR_GEOMETRY_SOURCE,
        )
    return radians(pressure_angle)


def gear_radial_load(*, tangential_load: Quantity, pressure_angle: float) -> Quantity:
    """The radial (separating) load W_r = W_t·tan(φ) on a spur-gear mesh.

    The pressure angle tilts the tooth contact force off the tangent, producing a
    radial component that pushes the gears apart and bends their shafts.
    ``tangential_load`` W_t is the transmitted force (from
    :func:`gear_tangential_load`) and ``pressure_angle`` φ the gear pressure angle
    **in degrees** (20° is the modern standard; 14.5° and 25° also occur — the units
    layer does not carry angles, so φ is a plain degree value). φ must lie in
    (0, 90). Returns the radial load in newtons — add it to the other shaft loads
    when sizing the bearings.
    """
    require_finite(pressure_angle, name="pressure_angle")
    _require(tangential_load, "[force]", "tangential_load")
    phi = _check_pressure_angle(pressure_angle)
    return Quantity(magnitude=tangential_load.to("N").magnitude * tan(phi), unit="N")


def gear_normal_load(*, tangential_load: Quantity, pressure_angle: float) -> Quantity:
    """The total normal tooth load W_n = W_t/cos(φ) on a spur-gear mesh.

    The full force pressed along the line of action between the teeth — the
    resultant of the tangential and radial components. ``tangential_load`` W_t and
    ``pressure_angle`` φ (degrees, in (0, 90)) are as in :func:`gear_radial_load`.
    Returns the normal load in newtons; it always exceeds W_t.
    """
    require_finite(pressure_angle, name="pressure_angle")
    _require(tangential_load, "[force]", "tangential_load")
    phi = _check_pressure_angle(pressure_angle)
    return Quantity(magnitude=tangential_load.to("N").magnitude / cos(phi), unit="N")


def bevel_pitch_cone_angle(*, pinion_teeth: int, gear_teeth: int) -> float:
    """The pinion's pitch-cone angle γ = atan(N_p/N_g) of a 90° bevel pair.

    A straight bevel gear's teeth lie on a cone; for the usual right-angle shaft
    intersection the pinion's pitch cone half-angle is γ_p = atan(N_p/N_g) and
    the gear's is its complement (they sum to 90°). This is the angle the tooth
    separating load resolves about into radial and axial (thrust) components.
    ``pinion_teeth`` N_p and ``gear_teeth`` N_g are positive whole tooth counts.
    Returns γ in **degrees** — feed it to :func:`bevel_gear_radial_load` and
    :func:`bevel_gear_axial_load`.
    """
    p = _check_tooth_count(pinion_teeth, "pinion_teeth")
    g = _check_tooth_count(gear_teeth, "gear_teeth")
    return degrees(atan2(p, g))


def _check_cone_angle(pitch_cone_angle: float) -> float:
    if not 0 <= pitch_cone_angle < 90:
        raise _drive_refusal(
            f"pitch_cone_angle (degrees) must lie in [0, 90); got {pitch_cone_angle}",
            subject="pitch_cone_angle",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    return radians(pitch_cone_angle)


def bevel_gear_radial_load(
    *, tangential_load: Quantity, pressure_angle: float, pitch_cone_angle: float
) -> Quantity:
    """The radial (separating) load W_r = W_t·tan(φ)·cos(γ) on a bevel-gear tooth.

    On a bevel gear the tooth separating force W_t·tan(φ) splits between a radial
    component (toward the pitch-cone axis, bending the shaft) and an axial thrust
    along it, in proportion to the pitch-cone angle γ. The radial part is
    W_r = W_t·tan(φ)·cos(γ). ``tangential_load`` W_t is the transmitted force at
    the mean radius, ``pressure_angle`` φ the pressure angle (degrees, (0, 90)),
    and ``pitch_cone_angle`` γ (degrees, [0, 90), from
    :func:`bevel_pitch_cone_angle`). At γ = 0 the cone flattens to a spur gear
    and W_r → W_t·tan(φ). The pinion's radial load is the gear's thrust and vice
    versa. Returns the radial load in newtons.
    """
    require_finite(pressure_angle, name="pressure_angle")
    require_finite(pitch_cone_angle, name="pitch_cone_angle")
    _require(tangential_load, "[force]", "tangential_load")
    phi = _check_pressure_angle(pressure_angle)
    gamma = _check_cone_angle(pitch_cone_angle)
    return Quantity(magnitude=tangential_load.to("N").magnitude * tan(phi) * cos(gamma), unit="N")


def bevel_gear_axial_load(
    *, tangential_load: Quantity, pressure_angle: float, pitch_cone_angle: float
) -> Quantity:
    """The axial thrust load W_a = W_t·tan(φ)·sin(γ) on a bevel-gear tooth.

    The other half of the bevel-tooth separating force: the thrust that pushes
    the gear off its cone along the shaft axis, which the mounting bearings must
    take. ``tangential_load`` W_t, ``pressure_angle`` φ, and ``pitch_cone_angle``
    γ are as in :func:`bevel_gear_radial_load`. At γ = 0 (a spur gear) the thrust
    vanishes; W_r and W_a together always resolve to the same W_t·tan(φ)
    separating force (W_r² + W_a² = (W_t·tan φ)²). Returns the thrust in newtons.
    ``pressure_angle`` and ``pitch_cone_angle`` are in degrees.
    """
    require_finite(pressure_angle, name="pressure_angle")
    require_finite(pitch_cone_angle, name="pitch_cone_angle")
    _require(tangential_load, "[force]", "tangential_load")
    phi = _check_pressure_angle(pressure_angle)
    gamma = _check_cone_angle(pitch_cone_angle)
    return Quantity(magnitude=tangential_load.to("N").magnitude * tan(phi) * sin(gamma), unit="N")


def _check_helix_angle(helix_angle: float) -> float:
    if not 0 <= helix_angle < 90:
        raise _drive_refusal(
            f"helix_angle (degrees) must lie in [0, 90); got {helix_angle}",
            subject="helix_angle",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    return radians(helix_angle)


def helical_gear_axial_thrust(*, tangential_load: Quantity, helix_angle: float) -> Quantity:
    """The axial thrust W_a = W_t·tan(ψ) a helical gear generates.

    A helical gear's slanted teeth push the transmitted force off to one side along
    the shaft axis, producing an axial thrust the mounting must react with a thrust
    bearing — the price of the helical tooth's smoother, quieter mesh. The thrust is
    W_a = W_t·tan(ψ) for a tangential (transmitted) load ``tangential_load`` W_t and
    ``helix_angle`` ψ (degrees, in [0, 90)). A spur gear (ψ = 0) makes no thrust,
    and a steep helix makes a lot — which is why steep single-helical gears give way
    to thrust-cancelling double-helical (herringbone) pairs. Returns the axial
    thrust in newtons.
    """
    require_finite(helix_angle, name="helix_angle")
    _require(tangential_load, "[force]", "tangential_load")
    psi = _check_helix_angle(helix_angle)
    return Quantity(magnitude=tangential_load.to("N").magnitude * tan(psi), unit="N")


def helical_gear_radial_load(
    *, tangential_load: Quantity, normal_pressure_angle: float, helix_angle: float
) -> Quantity:
    """The radial (separating) load W_r = W_t·tan(φ_n)/cos(ψ) of a helical mesh.

    The helical tooth's separating load derives from the *normal* pressure angle φ_n
    (measured in the plane perpendicular to the tooth) through the transverse
    pressure angle: tan(φ_t) = tan(φ_n)/cos(ψ), so W_r = W_t·tan(φ_t) =
    W_t·tan(φ_n)/cos(ψ). ``tangential_load`` W_t, ``normal_pressure_angle`` φ_n
    (degrees, in (0, 90)), and ``helix_angle`` ψ (degrees, in [0, 90)) describe the
    mesh. At ψ = 0 this reduces to the spur-gear radial load W_t·tan(φ_n). Returns
    the radial load in newtons.
    """
    require_finite(normal_pressure_angle, name="normal_pressure_angle")
    require_finite(helix_angle, name="helix_angle")
    _require(tangential_load, "[force]", "tangential_load")
    phi_n = _check_pressure_angle(normal_pressure_angle, "normal_pressure_angle")
    psi = _check_helix_angle(helix_angle)
    return Quantity(magnitude=tangential_load.to("N").magnitude * tan(phi_n) / cos(psi), unit="N")


def helical_virtual_teeth(*, actual_teeth: int, helix_angle: float) -> float:
    """The virtual (formative) tooth number N_v = N/cos³(ψ) of a helical gear.

    A helical tooth is cut in the plane normal to the helix, where its profile is
    that of a spur gear with *more* teeth than the helical gear actually has — the
    virtual tooth number N_v = N/cos³(ψ). It is the count you look the Lewis form
    factor up at when screening a helical tooth with
    :func:`lewis_bending_stress`, so a helical gear runs stronger in bending than
    its real tooth count suggests. ``actual_teeth`` N is the real tooth count (a
    positive whole number) and ``helix_angle`` ψ the helix angle (degrees, in
    [0, 90)); at ψ = 0 the virtual count equals the actual. Returns the virtual
    tooth number as a float (interpolate the form-factor table at it).
    """
    require_finite(helix_angle, name="helix_angle")
    n = _check_tooth_count(actual_teeth, "actual_teeth")
    psi = _check_helix_angle(helix_angle)
    return n / cos(psi) ** 3


def pitch_line_velocity(*, pitch_diameter: Quantity, rotational_speed: Quantity) -> Quantity:
    """The pitch-line velocity V = π·d·n of a gear.

    The linear speed of the teeth at the pitch circle, which sets the dynamic load
    a gear tooth feels. ``pitch_diameter`` d is the pitch diameter and
    ``rotational_speed`` n the gear speed (rpm or rad/s — a rotational frequency).
    Both must be positive. Returns the velocity in m/s, ready for
    :func:`barth_velocity_factor`.
    """
    _require(pitch_diameter, "[length]", "pitch_diameter")
    if not isinstance(rotational_speed, Quantity):
        raise _drive_refusal(
            f"rotational_speed must be a [frequency] quantity; got {rotational_speed!r}",
            subject="rotational_speed",
            source=_GEAR_SPEED_SOURCE,
        )
    if not rotational_speed.has_dimension("[frequency]"):
        raise _drive_refusal(
            f"rotational_speed must be a [frequency] quantity; got "
            f"{rotational_speed.dimensionality} ({rotational_speed})",
            subject="rotational_speed",
            source=_GEAR_SPEED_SOURCE,
        )
    d = pitch_diameter.to("m").magnitude
    # V = omega * r = pi * d * n
    omega = angular_speed_rad_per_s(rotational_speed, name="rotational_speed")
    if d <= 0:
        raise _drive_refusal(
            f"pitch_diameter must be positive; got {pitch_diameter}",
            subject="pitch_diameter",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    if omega <= 0:
        raise _drive_refusal(
            f"rotational_speed must be positive; got {rotational_speed}",
            subject="rotational_speed",
            source=_GEAR_SPEED_SOURCE,
        )
    return Quantity(magnitude=omega * d / 2.0, unit="m/s")


def barth_velocity_factor(*, pitch_line_velocity: Quantity, quality: str = "cut") -> float:
    """The Barth dynamic velocity factor K_v that amplifies a gear's tooth load.

    A gear tooth at speed carries more than the static transmitted load because of
    meshing impact; the Barth factor K_v = (A + f(V))/A estimates the increase, with
    the constant A and whether it uses V or √V set by the tooth ``quality``:
    ``"cut"`` (commercial cut/milled, A = 6.1, linear V), ``"hobbed"`` (A = 3.56,
    √V), or ``"precision"`` (shaved/ground, A = 5.56, √V) — finer teeth amplify
    less. ``pitch_line_velocity`` V is from :func:`pitch_line_velocity` (a velocity).
    Multiply the transmitted load by K_v before the :func:`lewis_bending_stress`
    screen. Returns the dimensionless K_v (≥ 1).
    """
    require_finite(pitch_line_velocity, name="pitch_line_velocity")
    if not isinstance(pitch_line_velocity, Quantity):
        raise _drive_refusal(
            f"pitch_line_velocity must be a [velocity] quantity; got {pitch_line_velocity!r}",
            subject="pitch_line_velocity",
            source=_GEAR_SPEED_SOURCE,
        )
    if not pitch_line_velocity.has_dimension("[velocity]"):
        raise _drive_refusal(
            f"pitch_line_velocity must be a [velocity] quantity; got "
            f"{pitch_line_velocity.dimensionality} ({pitch_line_velocity})",
            subject="pitch_line_velocity",
            source=_GEAR_SPEED_SOURCE,
        )
    if quality not in _BARTH_FACTORS:
        near = (
            difflib.get_close_matches(quality, sorted(_BARTH_FACTORS), n=2)
            if isinstance(quality, str)
            else []
        )
        raise _drive_refusal(
            f"quality must be one of {sorted(_BARTH_FACTORS)}; got {quality!r}"
            + (f"; closest: {', '.join(near)}" if near else ""),
            subject="quality",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    v = pitch_line_velocity.to("m/s").magnitude
    if v < 0:
        raise _drive_refusal(
            f"pitch_line_velocity must be non-negative; got {pitch_line_velocity}",
            subject="pitch_line_velocity",
            source=_GEAR_SPEED_SOURCE,
        )
    a, use_sqrt = _BARTH_FACTORS[quality]
    return (a + (sqrt(v) if use_sqrt else v)) / a


def _require_rated_load(tangential_load: Quantity) -> None:
    """A tooth is rated on the magnitude of the load it carries, not on which way it turns.

    `agma_contact_stress` already refuses a negative tangential load in this module, because
    sigma_c grows with the square root of it. The bending forms have no square root and so said
    nothing: a reversed drive returned a NEGATIVE root stress, which clears any allowable it is
    screened against, and the two sizing inverses returned a negative module — a tooth size no
    cutter can make. Reversing the drive loads the other flank of the same tooth, so the rating
    is the same; it is the sign that is not an input here.
    """
    if tangential_load.to("N").magnitude < 0:
        raise _drive_refusal(
            f"tangential_load must be non-negative (state its magnitude); got {tangential_load}",
            subject="tangential_load",
            source=_GEAR_RATING_SOURCE,
        )


def lewis_bending_stress(
    *,
    tangential_load: Quantity,
    module: Quantity,
    face_width: Quantity,
    form_factor: float,
) -> Quantity:
    """The Lewis tooth-root bending stress σ = W_t/(F·m·Y).

    ``tangential_load`` W_t is the transmitted tangential force (from
    :func:`gear_tangential_load`), ``module`` m the gear module (pitch diameter ÷
    tooth count), ``face_width`` F the tooth width along the axis, and
    ``form_factor`` Y the Lewis form factor for the tooth count and pressure angle
    (from a table). Screen the result against the material's allowable bending
    stress. The load is a force, the module and face width positive lengths, and Y a
    positive dimensionless number. Returns the bending stress in MPa.
    """
    require_finite(form_factor, name="form_factor")
    _require(tangential_load, "[force]", "tangential_load")
    _require_rated_load(tangential_load)
    _require(module, "[length]", "module")
    _require(face_width, "[length]", "face_width")
    if module.to("mm").magnitude <= 0:
        raise _drive_refusal(
            f"module must be positive; got {module}",
            subject="module",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    if face_width.to("mm").magnitude <= 0:
        raise _drive_refusal(
            f"face_width must be positive; got {face_width}",
            subject="face_width",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    if form_factor <= 0:
        raise _drive_refusal(
            f"form_factor (Lewis Y) must be positive; got {form_factor}",
            subject="form_factor",
            source=_GEAR_RATING_SOURCE,
        )
    stress = tangential_load.pint / (face_width.pint * module.pint * form_factor)
    return Quantity(magnitude=float(stress.to("MPa").magnitude), unit="MPa")


def lewis_module_for_bending_stress(
    *,
    tangential_load: Quantity,
    face_width: Quantity,
    form_factor: float,
    allowable_stress: Quantity,
) -> Quantity:
    """The minimum gear module m = W_t/(F·Y·σ_allow) for an allowable tooth-root stress.

    The sizing inverse of :func:`lewis_bending_stress`: the smallest module whose
    tooth-root bending stress stays at or below the ``allowable_stress`` σ_allow, for a
    ``tangential_load`` W_t, ``face_width`` F, and Lewis ``form_factor`` Y. A larger
    module (coarser, stronger teeth) is conservative; a smaller one over-stresses the
    root. All must be positive. Returns the required module in mm.
    """
    require_finite(form_factor, name="form_factor")
    _require(tangential_load, "[force]", "tangential_load")
    _require_rated_load(tangential_load)
    _require(face_width, "[length]", "face_width")
    _require(allowable_stress, "[pressure]", "allowable_stress")
    if face_width.to("mm").magnitude <= 0:
        raise _drive_refusal(
            f"face_width must be positive; got {face_width}",
            subject="face_width",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    if form_factor <= 0:
        raise _drive_refusal(
            f"form_factor (Lewis Y) must be positive; got {form_factor}",
            subject="form_factor",
            source=_GEAR_RATING_SOURCE,
        )
    if allowable_stress.to("MPa").magnitude <= 0:
        raise _drive_refusal(
            f"allowable_stress must be positive; got {allowable_stress}",
            subject="allowable_stress",
            source=_GEAR_RATING_SOURCE,
        )
    module = tangential_load.pint / (face_width.pint * form_factor * allowable_stress.pint)
    return Quantity(magnitude=float(module.to("mm").magnitude), unit="mm")


def agma_bending_stress(
    *,
    tangential_load: Quantity,
    module: Quantity,
    face_width: Quantity,
    geometry_factor: float,
    overload_factor: float = 1.0,
    dynamic_factor: float = 1.0,
    size_factor: float = 1.0,
    load_distribution_factor: float = 1.0,
    rim_thickness_factor: float = 1.0,
) -> Quantity:
    """The AGMA 2001 / ISO 6336 tooth-root bending stress with the derating factors.

    Real gear design refines the Lewis stress (:func:`lewis_bending_stress`) with a set of
    factors that account for how the tooth is actually loaded:
    σ = (W_t/(b·m_t))·K_o·K_v·K_s·(K_H·K_B/Y_J). ``tangential_load`` W_t and ``module`` m_t
    and ``face_width`` b are the Lewis inputs; ``geometry_factor`` Y_J is the AGMA geometry
    (J) factor, which rolls the Lewis form factor together with stress concentration and
    load sharing. The derating factors — ``overload_factor`` K_o (driven/driver machine
    roughness), ``dynamic_factor`` K_v (mesh speed and quality, e.g. from
    :func:`barth_velocity_factor`), ``size_factor`` K_s, ``load_distribution_factor`` K_H
    (misalignment across the face), and ``rim_thickness_factor`` K_B (thin-rimmed gears) —
    each default to 1.0 and are supplied by the caller from the AGMA charts, like any
    allowable. Screen the result against the material's allowable bending stress. Returns
    the bending stress in MPa.
    """
    require_finite(geometry_factor, name="geometry_factor")
    require_finite(overload_factor, name="overload_factor")
    require_finite(dynamic_factor, name="dynamic_factor")
    require_finite(size_factor, name="size_factor")
    require_finite(load_distribution_factor, name="load_distribution_factor")
    require_finite(rim_thickness_factor, name="rim_thickness_factor")
    _require(tangential_load, "[force]", "tangential_load")
    _require_rated_load(tangential_load)
    _require(module, "[length]", "module")
    _require(face_width, "[length]", "face_width")
    if module.to("mm").magnitude <= 0:
        raise _drive_refusal(
            f"module must be positive; got {module}",
            subject="module",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    if face_width.to("mm").magnitude <= 0:
        raise _drive_refusal(
            f"face_width must be positive; got {face_width}",
            subject="face_width",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    if geometry_factor <= 0:
        raise _drive_refusal(
            f"geometry_factor (AGMA Y_J) must be positive; got {geometry_factor}",
            subject="geometry_factor",
            source=_GEAR_RATING_SOURCE,
        )
    factors = {
        "overload_factor": overload_factor,
        "dynamic_factor": dynamic_factor,
        "size_factor": size_factor,
        "load_distribution_factor": load_distribution_factor,
        "rim_thickness_factor": rim_thickness_factor,
    }
    for name, value in factors.items():
        if value <= 0:
            raise _drive_refusal(
                f"{name} must be positive; got {value}",
                subject=name,
                source=_GEAR_RATING_SOURCE,
            )
    derating = (
        overload_factor
        * dynamic_factor
        * size_factor
        * load_distribution_factor
        * rim_thickness_factor
        / geometry_factor
    )
    stress = tangential_load.pint / (face_width.pint * module.pint) * derating
    return Quantity(magnitude=float(stress.to("MPa").magnitude), unit="MPa")


def agma_module_for_bending_stress(
    *,
    tangential_load: Quantity,
    face_width: Quantity,
    geometry_factor: float,
    allowable_stress: Quantity,
    overload_factor: float = 1.0,
    dynamic_factor: float = 1.0,
    size_factor: float = 1.0,
    load_distribution_factor: float = 1.0,
    rim_thickness_factor: float = 1.0,
) -> Quantity:
    """The minimum module m_t so the AGMA bending stress meets an allowable.

    The sizing inverse of :func:`agma_bending_stress`: solving its
    σ = (W_t/(b·m_t))·K_o·K_v·K_s·(K_H·K_B/Y_J) for the module gives
    m_t = W_t·K_o·K_v·K_s·K_H·K_B/(b·Y_J·σ_allow) — the coarsest tooth (smallest module)
    whose root bending stays at or below ``allowable_stress``, the module a gear designer
    picks from once the load and derating factors are known. ``tangential_load`` W_t,
    ``face_width`` b, ``geometry_factor`` Y_J, and the ``overload_factor`` K_o,
    ``dynamic_factor`` K_v, ``size_factor`` K_s, ``load_distribution_factor`` K_H, and
    ``rim_thickness_factor`` K_B as in the forward stress. A larger module (coarser,
    stronger teeth) is conservative. Returns the required module in mm.
    """
    require_finite(geometry_factor, name="geometry_factor")
    require_finite(overload_factor, name="overload_factor")
    require_finite(dynamic_factor, name="dynamic_factor")
    require_finite(size_factor, name="size_factor")
    require_finite(load_distribution_factor, name="load_distribution_factor")
    require_finite(rim_thickness_factor, name="rim_thickness_factor")
    _require(tangential_load, "[force]", "tangential_load")
    _require_rated_load(tangential_load)
    _require(face_width, "[length]", "face_width")
    _require(allowable_stress, "[pressure]", "allowable_stress")
    if face_width.to("mm").magnitude <= 0:
        raise _drive_refusal(
            f"face_width must be positive; got {face_width}",
            subject="face_width",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    if geometry_factor <= 0:
        raise _drive_refusal(
            f"geometry_factor (AGMA Y_J) must be positive; got {geometry_factor}",
            subject="geometry_factor",
            source=_GEAR_RATING_SOURCE,
        )
    if allowable_stress.to("MPa").magnitude <= 0:
        raise _drive_refusal(
            f"allowable_stress must be positive; got {allowable_stress}",
            subject="allowable_stress",
            source=_GEAR_RATING_SOURCE,
        )
    factors = {
        "overload_factor": overload_factor,
        "dynamic_factor": dynamic_factor,
        "size_factor": size_factor,
        "load_distribution_factor": load_distribution_factor,
        "rim_thickness_factor": rim_thickness_factor,
    }
    for name, value in factors.items():
        if value <= 0:
            raise _drive_refusal(
                f"{name} must be positive; got {value}",
                subject=name,
                source=_GEAR_RATING_SOURCE,
            )
    derating = (
        overload_factor
        * dynamic_factor
        * size_factor
        * load_distribution_factor
        * rim_thickness_factor
        / geometry_factor
    )
    module = tangential_load.pint / (face_width.pint * allowable_stress.pint) * derating
    return Quantity(magnitude=float(module.to("mm").magnitude), unit="mm")


def gear_contact_stress(
    *,
    tangential_load: Quantity,
    pinion_pitch_diameter: Quantity,
    gear_pitch_diameter: Quantity,
    pressure_angle: float,
    face_width: Quantity,
    modulus_pinion: Quantity,
    modulus_gear: Quantity,
    poisson_pinion: float = 0.3,
    poisson_gear: float = 0.3,
) -> Quantity:
    """The Hertzian (Buckingham) surface contact stress at a spur-gear pitch point.

    Gears also fail by surface pitting, a rolling-contact-fatigue problem set by the
    peak Hertz pressure where the tooth flanks touch. At the pitch point the involute
    flanks curve like two cylinders of diameter d·sin(φ), pressed by the normal load
    W_t/cos(φ) over the ``face_width``. This derives that geometry and delegates to
    the verified line-contact solver
    (:func:`~anvilate.analysis.hertz_cylinder_contact`).
    ``tangential_load`` W_t, ``pinion_pitch_diameter`` d₁ and
    ``gear_pitch_diameter`` d₂, ``pressure_angle`` φ (degrees), ``face_width``, and
    each body's elastic ``modulus``/``poisson`` describe the mesh. Screen the result
    against the material's allowable contact (surface-fatigue) stress. Returns the
    peak contact stress in MPa.
    """
    require_finite(pressure_angle, name="pressure_angle")
    require_finite(poisson_pinion, name="poisson_pinion")
    require_finite(poisson_gear, name="poisson_gear")
    _require(tangential_load, "[force]", "tangential_load")
    _require(pinion_pitch_diameter, "[length]", "pinion_pitch_diameter")
    _require(gear_pitch_diameter, "[length]", "gear_pitch_diameter")
    phi = _check_pressure_angle(pressure_angle)
    d1 = pinion_pitch_diameter.to("mm").magnitude
    d2 = gear_pitch_diameter.to("mm").magnitude
    if d1 <= 0 or d2 <= 0:
        raise _drive_refusal(
            "pinion_pitch_diameter and gear_pitch_diameter must be positive",
            subject="pinion_pitch_diameter and gear_pitch_diameter",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    normal_load = tangential_load.to("N").magnitude / cos(phi)
    result = hertz_cylinder_contact(
        force=Quantity(magnitude=normal_load, unit="N"),
        length=face_width,
        diameter1=Quantity(magnitude=d1 * sin(phi), unit="mm"),
        modulus1=modulus_pinion,
        poisson1=poisson_pinion,
        modulus2=modulus_gear,
        poisson2=poisson_gear,
        diameter2=Quantity(magnitude=d2 * sin(phi), unit="mm"),
    )
    return result.max_contact_pressure


def agma_contact_stress(
    *,
    tangential_load: Quantity,
    pinion_pitch_diameter: Quantity,
    face_width: Quantity,
    geometry_factor: float,
    modulus_pinion: Quantity,
    modulus_gear: Quantity,
    poisson_pinion: float = 0.3,
    poisson_gear: float = 0.3,
    overload_factor: float = 1.0,
    dynamic_factor: float = 1.0,
    size_factor: float = 1.0,
    load_distribution_factor: float = 1.0,
    surface_condition_factor: float = 1.0,
) -> Quantity:
    """The AGMA 2001 / ISO 6336 pitting-resistance (contact) stress with derating factors.

    The pitting companion to :func:`agma_bending_stress`: gears must survive surface
    fatigue as well as tooth-root bending, and AGMA rates it as
    σ_c = C_p·√(W_t·K_o·K_v·K_s·K_H·C_f/(d_w1·b·I)). The elastic coefficient C_p =
    √(1/(π·((1−ν₁²)/E₁ + (1−ν₂²)/E₂))) is built from each body's ``modulus`` and
    ``poisson`` (≈187 √MPa for steel on steel). ``tangential_load`` W_t,
    ``pinion_pitch_diameter`` d_w1, ``face_width`` b, and ``geometry_factor`` I (the AGMA
    pitting geometry factor, supplied from the charts) set the mesh; the same
    ``overload_factor`` K_o, ``dynamic_factor`` K_v, ``size_factor`` K_s, and
    ``load_distribution_factor`` K_H as in bending, plus a ``surface_condition_factor`` C_f,
    each default to 1.0. Unlike bending, the factors enter under the square root. Screen
    against the material's allowable contact stress. Returns the contact stress in MPa.
    """
    require_finite(geometry_factor, name="geometry_factor")
    require_finite(poisson_pinion, name="poisson_pinion")
    require_finite(poisson_gear, name="poisson_gear")
    require_finite(overload_factor, name="overload_factor")
    require_finite(dynamic_factor, name="dynamic_factor")
    require_finite(size_factor, name="size_factor")
    require_finite(load_distribution_factor, name="load_distribution_factor")
    require_finite(surface_condition_factor, name="surface_condition_factor")
    _require(tangential_load, "[force]", "tangential_load")
    _require(pinion_pitch_diameter, "[length]", "pinion_pitch_diameter")
    _require(face_width, "[length]", "face_width")
    _require(modulus_pinion, "[pressure]", "modulus_pinion")
    _require(modulus_gear, "[pressure]", "modulus_gear")
    if geometry_factor <= 0:
        raise _drive_refusal(
            f"geometry_factor (AGMA I) must be positive; got {geometry_factor}",
            subject="geometry_factor",
            source=_GEAR_RATING_SOURCE,
        )
    wt = tangential_load.to("N").magnitude
    dw1 = pinion_pitch_diameter.to("mm").magnitude
    b = face_width.to("mm").magnitude
    e1 = modulus_pinion.to("MPa").magnitude
    e2 = modulus_gear.to("MPa").magnitude
    if dw1 <= 0 or b <= 0 or e1 <= 0 or e2 <= 0:
        raise _drive_refusal(
            "pinion_pitch_diameter, face_width, and both moduli must be positive",
            subject="pinion_pitch_diameter, face_width, modulus_pinion, and modulus_gear",
            source=_GEAR_RATING_SOURCE,
        )
    # σ_c grows with √W_t, so a negative tangential load is the square root of a negative
    # number; the contact stress is rated on the load's magnitude.
    if wt < 0:
        raise _drive_refusal(
            f"tangential_load must be non-negative (state its magnitude); got {tangential_load}",
            subject="tangential_load",
            source=_GEAR_LOAD_SOURCE,
        )
    for nu, name in ((poisson_pinion, "poisson_pinion"), (poisson_gear, "poisson_gear")):
        if not 0 <= nu < 0.5:
            raise _drive_refusal(
                f"{name} must be in [0, 0.5); got {nu}",
                subject=name,
                source=_GEAR_RATING_SOURCE,
            )
    factors = {
        "overload_factor": overload_factor,
        "dynamic_factor": dynamic_factor,
        "size_factor": size_factor,
        "load_distribution_factor": load_distribution_factor,
        "surface_condition_factor": surface_condition_factor,
    }
    for name, value in factors.items():
        if value <= 0:
            raise _drive_refusal(
                f"{name} must be positive; got {value}",
                subject=name,
                source=_GEAR_RATING_SOURCE,
            )
    elastic_coefficient = (
        1.0 / (pi * ((1.0 - poisson_pinion**2) / e1 + (1.0 - poisson_gear**2) / e2))
    ) ** 0.5
    derated_load = (
        wt
        * overload_factor
        * dynamic_factor
        * size_factor
        * load_distribution_factor
        * surface_condition_factor
        / (dw1 * b * geometry_factor)
    )
    stress = elastic_coefficient * derated_load**0.5
    return Quantity(magnitude=stress, unit="MPa")


def _check_tooth_count(count: int, name: str) -> int:
    # Before the coercion, not after: `int(inf)` raises `OverflowError`, so the refusal
    # below — which is the right answer and says so in words — was unreachable for exactly
    # the input it describes, and the caller got an exception their contract does not name.
    require_finite(count, name=name)
    whole = int(count)
    if whole != count or whole <= 0:
        raise _drive_refusal(
            f"{name} must be a positive whole number of teeth; got {count}",
            subject=name,
            source=_GEAR_GEOMETRY_SOURCE,
        )
    return whole


def spur_gear_contact_ratio(
    *,
    module: Quantity,
    pinion_teeth: int,
    gear_teeth: int,
    pressure_angle: float,
    addendum: Quantity | None = None,
) -> float:
    """The contact ratio m_c of a standard spur-gear pair on standard centres.

    The contact ratio is the average number of tooth pairs sharing the load — the
    length of the line of action divided by the base pitch. It must exceed 1 for
    continuous meshing (one pair must engage before the last disengages) and good
    design keeps it above ~1.2; a higher ratio spreads the load and runs quieter.
    For teeth of ``module`` m, counts ``pinion_teeth`` N₁ and ``gear_teeth`` N₂, and
    ``pressure_angle`` φ (degrees), on standard centres C = m·(N₁+N₂)/2 with pitch
    radii r = m·N/2, base radii r_b = r·cos φ, and outer radii r_a = r + a (the
    ``addendum`` a, defaulting to the standard full-depth a = m), the length of
    action and base pitch give

        m_c = [√(r_a1² − r_b1²) + √(r_a2² − r_b2²) − C·sin φ] / (π·m·cos φ).

    A larger pressure angle shortens the line of action and lowers the ratio.
    ``module`` and ``addendum`` are positive lengths; the tooth counts are positive
    whole numbers; φ lies in (0, 90). Returns the dimensionless contact ratio.
    """
    require_finite(pressure_angle, name="pressure_angle")
    _require(module, "[length]", "module")
    n1 = _check_tooth_count(pinion_teeth, "pinion_teeth")
    n2 = _check_tooth_count(gear_teeth, "gear_teeth")
    phi = _check_pressure_angle(pressure_angle)
    m = module.to("mm").magnitude
    if m <= 0:
        raise _drive_refusal(
            f"module must be positive; got {module}",
            subject="module",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    a = m if addendum is None else addendum.to("mm").magnitude
    if addendum is not None:
        _require(addendum, "[length]", "addendum")
        if a <= 0:
            raise _drive_refusal(
                f"addendum must be positive; got {addendum}",
                subject="addendum",
                source=_GEAR_GEOMETRY_SOURCE,
            )
    r1 = m * n1 / 2.0
    r2 = m * n2 / 2.0
    rb1 = r1 * cos(phi)
    rb2 = r2 * cos(phi)
    ra1 = r1 + a
    ra2 = r2 + a
    center = r1 + r2
    length_of_action = sqrt(ra1**2 - rb1**2) + sqrt(ra2**2 - rb2**2) - center * sin(phi)
    base_pitch = pi * m * cos(phi)
    return length_of_action / base_pitch


def minimum_teeth_to_avoid_undercut(
    *, pressure_angle: float, addendum_coefficient: float = 1.0
) -> int:
    """The fewest pinion teeth that avoid undercut against a rack, N_min = ⌈2·k/sin²φ⌉.

    A pinion with too few teeth is *undercut*: the generating cutter gouges the
    tooth flank below the base circle, thinning the root and weakening the tooth.
    The limit for a gear meshing a rack (the worst case) is N_min = 2·k/sin²φ, so a
    standard full-depth 20° pinion needs 18 teeth, a 14.5° one 32, and a stub or
    25° tooth fewer. ``pressure_angle`` φ (degrees, in (0, 90)) and the
    ``addendum_coefficient`` k (1.0 for full-depth teeth, ~0.8 for stub teeth)
    describe the tooth form. The exact 2·k/sin²φ is rounded *up* to the next whole
    tooth. Returns the minimum whole tooth count.
    """
    require_finite(pressure_angle, name="pressure_angle")
    phi = _check_pressure_angle(pressure_angle)
    require_finite(addendum_coefficient, name="addendum_coefficient")
    if addendum_coefficient <= 0:
        raise _drive_refusal(
            f"addendum_coefficient must be positive; got {addendum_coefficient}",
            subject="addendum_coefficient",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    exact = 2.0 * addendum_coefficient / sin(phi) ** 2
    return whole_count_ceil(exact)


def involute_function(*, pressure_angle: float) -> float:
    """The involute function inv(φ) = tan(φ) − φ of a pressure angle.

    The involute function is the angular difference, in radians, between the point
    where an involute tooth flank crosses a given circle and where it leaves the base
    circle — the geometric building block of gear-tooth thickness and span
    measurement. ``pressure_angle`` φ is given in degrees (0 < φ < 90) and φ inside
    tan and the subtraction is taken in radians; for the common 20° pressure angle
    inv(φ) ≈ 0.014904. Returns the dimensionless involute-function value.
    """
    require_finite(pressure_angle, name="pressure_angle")
    phi = _check_pressure_angle(pressure_angle)
    return tan(phi) - phi


def involute_angle(*, involute_value: float) -> float:
    """The inverse involute: the pressure angle φ whose inv(φ) = tan(φ) − φ equals a
    given value.

    The involute function has no closed-form inverse, but it is smooth and strictly
    increasing, so a few Newton steps recover φ to machine precision (from the
    small-angle seed φ ≈ (3·inv)^(1/3)). This is the step measurement-over-pins and
    profile-shift geometry need — converting an involute-function value back into the
    angle at which the flank sits. ``involute_value`` is inv(φ) and must be
    non-negative (0 gives φ = 0). Returns φ in degrees.
    """
    # The residual check at the end exists to stop the solver returning garbage, and it was
    # itself NaN-blind: `abs(residual) > 1e-9 * max(1.0, involute_value)` is False when the
    # residual is NaN, and `max(1.0, nan)` is 1.0. A NaN input returned 89.99999 degrees —
    # literally the bracket's upper bound — as a pressure angle.
    require_finite(involute_value, name="involute_value")
    if involute_value < 0:
        raise _drive_refusal(
            f"involute_value must be non-negative; got {involute_value}",
            subject="involute_value",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    if involute_value == 0:
        return 0.0
    # Newton alone is not safe here: tan(phi) has a pole at pi/2, so a step can throw the iterate
    # past it and the loop then converges happily onto a branch that is not a pressure angle at
    # all. inv(phi) = 4.0 used to return 6.04e34 degrees. Bracketing keeps every iterate inside
    # (0, pi/2), and the residual is checked at the end rather than trusting a small step.
    low, high = 0.0, 0.5 * pi - 1.0e-12
    phi = (3.0 * involute_value) ** (1.0 / 3.0)  # small-angle initial guess
    if not low < phi < high:
        phi = 0.5 * (low + high)
    for _ in range(200):
        residual = tan(phi) - phi - involute_value
        if residual > 0.0:
            high = phi
        else:
            low = phi
        slope = tan(phi) ** 2  # d/dφ (tan φ − φ) = sec²φ − 1 = tan²φ
        step = residual / slope if slope > 0.0 else 0.0
        candidate = phi - step
        # Fall back to bisection whenever Newton would leave the bracket.
        phi = candidate if low < candidate < high else 0.5 * (low + high)
        if abs(step) < 1e-15 and abs(tan(phi) - phi - involute_value) < 1e-14:
            break
    if abs(tan(phi) - phi - involute_value) > 1e-9 * max(1.0, involute_value):
        raise _drive_refusal(
            f"could not invert the involute function for involute_value={involute_value}; the "
            f"root does not lie in (0, 90) degrees",
            subject="involute_value",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    return degrees(phi)


def base_tangent_length(
    *,
    module: Quantity,
    teeth: int,
    teeth_spanned: int,
    pressure_angle: float,
) -> Quantity:
    """The base tangent length (span measurement) over ``teeth_spanned`` teeth of a
    standard spur gear.

    A gear's tooth thickness is checked in the shop with a span micrometer laid
    across k teeth, its jaws tangent to the base circle. That span is (k − 1) base
    pitches plus one base-circle tooth thickness, which reduces to

        W_k = m·cos(φ)·[(k − 0.5)·π + z·inv(φ)],

    with ``module`` m, ``teeth`` z the gear's tooth count, ``teeth_spanned`` k the
    number of teeth the jaws bridge, ``pressure_angle`` φ (degrees), and the involute
    function inv(φ) = tan(φ) − φ (:func:`involute_function`). k is chosen so the jaws
    contact near the pitch line (roughly k ≈ z·φ/180° + 0.5); it must be at least 1
    and below z. The module must be a positive length and the tooth counts positive
    whole numbers. Returns the span W_k in millimetres.
    """
    require_finite(pressure_angle, name="pressure_angle")
    _require(module, "[length]", "module")
    z = _check_tooth_count(teeth, "teeth")
    k = _check_tooth_count(teeth_spanned, "teeth_spanned")
    if k >= z:
        raise _drive_refusal(
            f"teeth_spanned ({teeth_spanned}) must be below teeth ({teeth})",
            subject="teeth_spanned",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    m = module.to("mm").magnitude
    if m <= 0:
        raise _drive_refusal(
            f"module must be positive; got {module}",
            subject="module",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    phi = _check_pressure_angle(pressure_angle)
    inv = tan(phi) - phi
    w_k = m * cos(phi) * ((k - 0.5) * pi + z * inv)
    return Quantity(magnitude=w_k, unit="mm")


def gear_tooth_thickness_at_radius(
    *,
    module: Quantity,
    teeth: int,
    pressure_angle: float,
    radius: Quantity,
) -> Quantity:
    """The arc tooth thickness of a standard spur gear at a given radius.

    An involute tooth tapers from root to tip; its arc thickness at any radius r
    follows from the involute geometry as

        s_r = 2·r·[π/(2·z) + inv(φ) − inv(φ_r)],   cos(φ_r) = r_b / r,

    where ``module`` m and ``teeth`` z fix the base radius r_b = (m·z/2)·cos(φ),
    ``pressure_angle`` φ is the nominal pressure angle (degrees), inv is the
    :func:`involute_function`, and φ_r is the pressure angle at radius r. At the pitch
    radius r = m·z/2 this returns the reference thickness π·m/2; at the tip it gives
    the *top-land* thickness — check it stays above ~0.3·m so the tooth is not pointed
    (which happens on small-tooth or heavily-profile-shifted pinions). ``radius`` r
    must be a length at least the base radius (there is no tooth flank inside the base
    circle). Returns the arc tooth thickness in millimetres.
    """
    require_finite(pressure_angle, name="pressure_angle")
    _require(module, "[length]", "module")
    _require(radius, "[length]", "radius")
    z = _check_tooth_count(teeth, "teeth")
    m = module.to("mm").magnitude
    r = radius.to("mm").magnitude
    if m <= 0:
        raise _drive_refusal(
            f"module must be positive; got {module}",
            subject="module",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    phi = _check_pressure_angle(pressure_angle)
    r_b = (m * z / 2.0) * cos(phi)
    if r < r_b:
        raise _drive_refusal(
            f"radius ({radius}) must be at least the base radius ({r_b:.4f} mm); "
            "there is no involute flank inside the base circle",
            subject="radius",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    phi_r = acos(r_b / r)
    thickness = 2.0 * r * (pi / (2.0 * z) + (tan(phi) - phi) - (tan(phi_r) - phi_r))
    # Past the pointed radius the involutes have crossed and the formula returns a negative
    # arc length — which is not a thin tooth, it is no tooth. The docstring delegated the
    # "keep it above about 0.3*m" check to the caller, and a long addendum on a small pinion
    # (the standard anti-undercut measure) reaches it from this module's own
    # `gear_outside_diameter`: z=9 with h_a* = 1.4 gave -0.28 mm. Refusing here means the
    # caller's own `> 0.3*m` comparison is never handed a number that would pass it by
    # being nonsense.
    if thickness <= 0:
        raise _drive_refusal(
            f"radius ({radius}) is at or past the pointed radius of this tooth: the "
            f"involutes meet before it and the arc thickness comes out {thickness:.4f} mm. "
            "Reduce the addendum or use more teeth",
            subject="radius, module, teeth, and pressure_angle",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    return Quantity(magnitude=thickness, unit="mm")


def gear_pitch_diameter(*, module: Quantity, teeth: int) -> Quantity:
    """The pitch diameter d = m·N of a spur gear.

    The diameter of the reference (pitch) circle where meshing gears roll without sliding,
    the geometry every other gear dimension and the transmitted-load radius refer to:
    ``module`` m times the tooth count ``teeth`` N. m must be a positive length and N a
    positive whole number. Returns the pitch diameter in mm.
    """
    _require(module, "[length]", "module")
    m = module.to("mm").magnitude
    if m <= 0:
        raise _drive_refusal(
            f"module must be positive; got {module}",
            subject="module",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    n = _check_tooth_count(teeth, "teeth")
    return Quantity(magnitude=m * n, unit="mm")


def gear_outside_diameter(
    *, module: Quantity, teeth: int, addendum_coefficient: float = 1.0
) -> Quantity:
    """The outside (tip) diameter D_o = m·(N + 2·k) of a spur gear.

    The diameter of the blank the teeth are cut into: the pitch diameter plus two addenda,
    D_o = m·N + 2·k·m for ``module`` m, tooth count ``teeth`` N, and
    ``addendum_coefficient`` k (1.0 for full-depth teeth, ~0.8 for stub teeth). Returns the
    outside diameter in mm.
    """
    require_finite(addendum_coefficient, name="addendum_coefficient")
    if addendum_coefficient <= 0:
        raise _drive_refusal(
            f"addendum_coefficient must be positive; got {addendum_coefficient}",
            subject="addendum_coefficient",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    d = gear_pitch_diameter(module=module, teeth=teeth).to("mm").magnitude
    m = module.to("mm").magnitude
    return Quantity(magnitude=d + 2.0 * addendum_coefficient * m, unit="mm")


def gear_root_diameter(
    *, module: Quantity, teeth: int, dedendum_coefficient: float = 1.25
) -> Quantity:
    """The root (fillet) diameter D_r = m·(N − 2·b) of a spur gear.

    The diameter at the bottom of the tooth spaces: the pitch diameter less two dedenda,
    D_r = m·N − 2·b·m for ``module`` m, tooth count ``teeth`` N, and ``dedendum_coefficient``
    b (1.25 for standard full-depth teeth, giving the 0.25·m clearance below the mating
    addendum). Returns the root diameter in mm.
    """
    require_finite(dedendum_coefficient, name="dedendum_coefficient")
    if dedendum_coefficient <= 0:
        raise _drive_refusal(
            f"dedendum_coefficient must be positive; got {dedendum_coefficient}",
            subject="dedendum_coefficient",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    d = gear_pitch_diameter(module=module, teeth=teeth).to("mm").magnitude
    m = module.to("mm").magnitude
    root = d - 2.0 * dedendum_coefficient * m
    # N - 2b at or below zero: the two dedenda meet at the centre and there is no root
    # circle. One standard tooth came back as a root diameter of minus 1.5 modules.
    if root <= 0:
        raise _drive_refusal(
            f"teeth must be at least {int(2.0 * dedendum_coefficient) + 1} for "
            f"dedendum_coefficient {dedendum_coefficient}: a gear of {teeth} teeth has no root "
            f"circle, N - 2b = {teeth - 2.0 * dedendum_coefficient:g} modules, so the two "
            f"dedenda meet at the centre",
            subject="teeth",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    return Quantity(magnitude=root, unit="mm")


def gear_center_distance(*, module: Quantity, pinion_teeth: int, gear_teeth: int) -> Quantity:
    """The standard (reference) centre distance a = m·(N₁ + N₂)/2 of a spur-gear pair.

    Where to place the two shafts: for standard (unshifted) gears meshing at their reference
    pitch circles, the centre distance is half the sum of the pitch diameters, a = m·(N₁ +
    N₂)/2 for the ``module`` m and the two tooth counts ``pinion_teeth`` N₁ and ``gear_teeth``
    N₂. This is the baseline a profile shift (:func:`operating_pressure_angle`) then stretches
    or compresses to fit a non-standard housing. Both counts must be positive whole numbers.
    Returns the centre distance in mm.
    """
    _require(module, "[length]", "module")
    m = module.to("mm").magnitude
    if m <= 0:
        raise _drive_refusal(
            f"module must be positive; got {module}",
            subject="module",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    n1 = _check_tooth_count(pinion_teeth, "pinion_teeth")
    n2 = _check_tooth_count(gear_teeth, "gear_teeth")
    return Quantity(magnitude=m * (n1 + n2) / 2.0, unit="mm")


def gear_module_for_center_distance(
    *, center_distance: Quantity, pinion_teeth: int, gear_teeth: int
) -> Quantity:
    """The module m = 2·a/(N₁ + N₂) a fixed centre distance and tooth counts require.

    The inverse of :func:`gear_center_distance`: when the ``center_distance`` a is set by the
    housing and the ratio fixes the tooth counts ``pinion_teeth`` N₁ and ``gear_teeth`` N₂,
    the module that makes standard gears mesh at exactly that centre is m = 2·a/(N₁ + N₂). A
    non-integer or non-standard result is the signal to shift the profile or adjust a tooth
    count rather than force an odd module. All must be positive. Returns the module in mm.
    """
    _require(center_distance, "[length]", "center_distance")
    a = center_distance.to("mm").magnitude
    if a <= 0:
        raise _drive_refusal(
            f"center_distance must be positive; got {center_distance}",
            subject="center_distance",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    n1 = _check_tooth_count(pinion_teeth, "pinion_teeth")
    n2 = _check_tooth_count(gear_teeth, "gear_teeth")
    return Quantity(magnitude=2.0 * a / (n1 + n2), unit="mm")


def _operating_pressure_angle_rad(
    module: Quantity,
    pinion_teeth: int,
    gear_teeth: int,
    pressure_angle: float,
    operating_center_distance: Quantity,
) -> float:
    """Validate a gear pair and return its operating pressure angle in radians."""
    _require(module, "[length]", "module")
    _require(operating_center_distance, "[length]", "operating_center_distance")
    z1 = _check_tooth_count(pinion_teeth, "pinion_teeth")
    z2 = _check_tooth_count(gear_teeth, "gear_teeth")
    m = module.to("mm").magnitude
    a_w = operating_center_distance.to("mm").magnitude
    if m <= 0:
        raise _drive_refusal(
            f"module must be positive; got {module}",
            subject="module",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    if a_w <= 0:
        raise _drive_refusal(
            f"operating_center_distance must be positive; got {operating_center_distance}",
            subject="operating_center_distance",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    phi = _check_pressure_angle(pressure_angle)
    a = m * (z1 + z2) / 2.0  # standard (reference) centre distance
    ratio = a * cos(phi) / a_w
    if ratio >= 1.0:
        raise _drive_refusal(
            f"operating_center_distance ({operating_center_distance}) is below the base "
            f"centre a*cos(phi) = {a * cos(phi):.4f} mm; the teeth cannot mesh",
            subject="operating_center_distance",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    return acos(ratio)


def operating_pressure_angle(
    *,
    module: Quantity,
    pinion_teeth: int,
    gear_teeth: int,
    pressure_angle: float,
    operating_center_distance: Quantity,
) -> float:
    """The operating (working) pressure angle of a spur pair on a non-standard centre.

    A gear pair run at a centre distance other than the standard a = m·(z₁+z₂)/2 — to
    take up backlash, or because the gears are profile-shifted — meshes at a different,
    *operating* pressure angle. The base circles are fixed, so r_b = r·cos(φ) =
    r_w·cos(φ_w) gives the exact relation

        cos(φ_w) = a·cos(φ) / a_w,

    with ``module`` m, tooth counts ``pinion_teeth`` z₁ and ``gear_teeth`` z₂,
    reference ``pressure_angle`` φ (degrees), and ``operating_center_distance`` a_w.
    Spreading the centres apart (a_w > a) raises φ_w. a_w must exceed a·cos(φ) or the
    base circles overlap and the teeth cannot mesh. Returns the operating pressure
    angle φ_w in degrees.
    """
    require_finite(pressure_angle, name="pressure_angle")
    return degrees(
        _operating_pressure_angle_rad(
            module, pinion_teeth, gear_teeth, pressure_angle, operating_center_distance
        )
    )


def profile_shift_sum_for_center_distance(
    *,
    module: Quantity,
    pinion_teeth: int,
    gear_teeth: int,
    pressure_angle: float,
    operating_center_distance: Quantity,
) -> float:
    """The total profile-shift coefficient a spur pair needs for a given centre distance.

    Running a pair at an enlarged centre distance a_w requires the two gears to be
    profile-shifted (corrected) so their teeth still mesh without excessive backlash.
    The required *sum* of the shift coefficients follows from the operating pressure
    angle (:func:`operating_pressure_angle`) through the involute meshing equation

        inv(φ_w) = inv(φ) + 2·(x₁ + x₂)·tan(φ)/(z₁ + z₂),

    solved for x₁ + x₂ = (inv φ_w − inv φ)·(z₁ + z₂)/(2·tan φ). The arguments are as
    in :func:`operating_pressure_angle`; how the sum is split between the two gears is
    a separate design choice. A standard-centre pair (a_w = a) returns 0. Returns the
    dimensionless total profile-shift coefficient x₁ + x₂.
    ``pressure_angle`` is in degrees.
    """
    require_finite(pressure_angle, name="pressure_angle")
    z1 = _check_tooth_count(pinion_teeth, "pinion_teeth")
    z2 = _check_tooth_count(gear_teeth, "gear_teeth")
    phi = _check_pressure_angle(pressure_angle)
    phi_w = _operating_pressure_angle_rad(
        module, pinion_teeth, gear_teeth, pressure_angle, operating_center_distance
    )
    inv_phi = tan(phi) - phi
    inv_phi_w = tan(phi_w) - phi_w
    return (inv_phi_w - inv_phi) * (z1 + z2) / (2.0 * tan(phi))


def gear_train_value(
    *,
    driver_teeth: Sequence[int],
    driven_teeth: Sequence[int],
    internal_meshes: int = 0,
) -> float:
    """The signed train value e = ω_out/ω_in of a simple or compound gear train.

    Each mesh in the train pairs one driving gear with one driven gear, and the
    overall speed ratio is e = ±∏(driver teeth)/∏(driven teeth): a small gear
    driving a big one slows the shaft down by their tooth ratio, and stages
    multiply. The sign carries direction — every *external* mesh reverses
    rotation, so e is negative for an odd number of external meshes. An idler
    appears in both lists (it is driven by one gear and drives the next): it
    cancels out of the magnitude but still contributes its reversal, which is
    exactly what an idler is for. ``driver_teeth`` and ``driven_teeth`` list the
    tooth counts mesh by mesh (equal length, positive whole numbers);
    ``internal_meshes`` counts how many of the meshes are internal (ring-gear)
    engagements, which do *not* reverse. Returns the dimensionless signed e —
    multiply the input speed by it to get the output speed, and divide an ideal
    (loss-free) torque by |e| to get the output torque.
    """
    internal_meshes = require_count(internal_meshes, name="internal_meshes")
    if not isinstance(driver_teeth, Sequence):
        raise _drive_refusal(
            f"driver_teeth must be a sequence, not a single value; got {driver_teeth!r}",
            subject="driver_teeth",
            source=_GEAR_TRAIN_SOURCE,
        )
    if not isinstance(driven_teeth, Sequence):
        raise _drive_refusal(
            f"driven_teeth must be a sequence, not a single value; got {driven_teeth!r}",
            subject="driven_teeth",
            source=_GEAR_TRAIN_SOURCE,
        )
    if len(driver_teeth) == 0 or len(driver_teeth) != len(driven_teeth):
        raise _drive_refusal(
            f"driver_teeth and driven_teeth must be non-empty and equal length "
            f"(one entry per mesh); got {len(driver_teeth)} drivers and "
            f"{len(driven_teeth)} driven",
            subject="driver_teeth and driven_teeth",
            source=_GEAR_TRAIN_SOURCE,
        )
    drivers = [_check_tooth_count(n, "driver_teeth entry") for n in driver_teeth]
    driven = [_check_tooth_count(n, "driven_teeth entry") for n in driven_teeth]
    mesh_count = len(driven)
    if not 0 <= internal_meshes <= mesh_count:
        raise _drive_refusal(
            f"internal_meshes must lie in [0, {mesh_count}] for a {mesh_count}-mesh "
            f"train; got {internal_meshes}",
            subject="internal_meshes",
            source=_GEAR_TRAIN_SOURCE,
        )
    sign = -1.0 if (mesh_count - internal_meshes) % 2 else 1.0
    return sign * prod(drivers) / prod(driven)


def gear_train_efficiency(*, mesh_efficiencies: Sequence[float]) -> float:
    """The overall efficiency of a gear train, η = ∏ ηᵢ over its meshes.

    Power drops a little at every mesh, and the losses compound: a train's overall
    efficiency is the product of its individual mesh efficiencies, so a four-stage
    train of 98%-efficient meshes keeps only 0.98⁴ ≈ 92%. ``mesh_efficiencies`` is
    the per-mesh efficiency of each gear engagement in the train, each a fraction in
    (0, 1] (a spur mesh runs ~0.98–0.99; a worm mesh far less — pair this with
    :func:`~anvilate.analysis.worm_gear_efficiency`). Multiply an ideal output torque
    by the result to get the real one. The sequence must be non-empty. Returns the
    dimensionless overall efficiency.
    """
    if not isinstance(mesh_efficiencies, Sequence):
        raise _drive_refusal(
            f"mesh_efficiencies must be a sequence, not a single value; got {mesh_efficiencies!r}",
            subject="mesh_efficiencies",
            source=_GEAR_RATING_SOURCE,
        )
    effs = list(mesh_efficiencies)
    if len(effs) == 0:
        raise _drive_refusal(
            "mesh_efficiencies must contain at least one mesh",
            subject="mesh_efficiencies",
            source=_GEAR_RATING_SOURCE,
        )
    for eff in effs:
        if not 0.0 < eff <= 1.0:
            raise _drive_refusal(
                f"each mesh efficiency must lie in (0, 1]; got {eff}",
                subject="mesh_efficiencies",
                source=_GEAR_RATING_SOURCE,
            )
    return prod(effs)


def reverted_train_is_coaxial(
    *,
    first_pinion_teeth: int,
    first_gear_teeth: int,
    second_pinion_teeth: int,
    second_gear_teeth: int,
) -> bool:
    """Whether a two-stage compound train's input and output shafts line up.

    A *reverted* train folds a two-stage reduction back onto one axis — the
    input and output shafts are collinear, as in a clock or a concentric
    gearbox. That only works when both stages span the same centre distance, and
    with a shared module the centre distance is set by the tooth counts, so the
    reverted condition is N_p1 + N_g1 = N_p2 + N_g2: the first stage's pinion +
    gear must total the second stage's. Pick the ratios freely and this is the
    constraint that decides whether they can share a shaft. All four counts are
    positive whole numbers (``first_pinion_teeth``/``first_gear_teeth`` mesh on
    stage one, ``second_pinion_teeth``/``second_gear_teeth`` on stage two).
    Returns True when the train reverts.
    """
    p1 = _check_tooth_count(first_pinion_teeth, "first_pinion_teeth")
    g1 = _check_tooth_count(first_gear_teeth, "first_gear_teeth")
    p2 = _check_tooth_count(second_pinion_teeth, "second_pinion_teeth")
    g2 = _check_tooth_count(second_gear_teeth, "second_gear_teeth")
    return p1 + g1 == p2 + g2


def planetary_planet_teeth(*, sun_teeth: int, ring_teeth: int) -> int:
    """The planet tooth count N_p = (N_r − N_s)/2 forced by planetary geometry.

    In an epicyclic train the planet must span the radial gap between the sun
    and the ring, so its pitch diameter — and with a shared module, its tooth
    count — is fixed at N_p = (N_r − N_s)/2. If N_r − N_s is odd there is no
    whole-tooth planet: that sun/ring pair simply cannot be cut, however good
    its ratio looks, and this raises rather than returning half a tooth.
    ``sun_teeth`` N_s and ``ring_teeth`` N_r are positive whole tooth counts
    with N_r > N_s. Returns the whole planet tooth count.
    """
    sun = _check_tooth_count(sun_teeth, "sun_teeth")
    ring = _check_tooth_count(ring_teeth, "ring_teeth")
    if ring <= sun:
        raise _drive_refusal(
            f"ring_teeth must exceed sun_teeth (the ring encloses the sun); "
            f"got ring {ring} vs sun {sun}",
            subject="sun_teeth and ring_teeth",
            source=_GEAR_TRAIN_SOURCE,
        )
    if (ring - sun) % 2:
        raise _drive_refusal(
            f"no whole-tooth planet fits: ring_teeth - sun_teeth = {ring - sun} is odd, "
            f"so N_p = (N_r - N_s)/2 is not a whole number",
            subject="sun_teeth and ring_teeth",
            source=_GEAR_TRAIN_SOURCE,
        )
    return (ring - sun) // 2


def planetary_can_assemble(*, sun_teeth: int, ring_teeth: int, planet_count: int) -> bool:
    """Whether equally spaced planets can actually be assembled into the train.

    Planets are spaced equally to cancel the radial mesh loads, but the teeth
    only line up at every planet position when (N_s + N_r) is divisible by the
    planet count — otherwise the second planet arrives at its slot half a tooth
    out of phase and will not drop in. ``sun_teeth``, ``ring_teeth``, and
    ``planet_count`` are positive whole numbers with N_r > N_s. Returns True
    when the train assembles.
    """
    sun = _check_tooth_count(sun_teeth, "sun_teeth")
    ring = _check_tooth_count(ring_teeth, "ring_teeth")
    count = _check_tooth_count(planet_count, "planet_count")
    if ring <= sun:
        raise _drive_refusal(
            f"ring_teeth must exceed sun_teeth (the ring encloses the sun); "
            f"got ring {ring} vs sun {sun}",
            subject="sun_teeth and ring_teeth",
            source=_GEAR_TRAIN_SOURCE,
        )
    return (sun + ring) % count == 0


def _check_speed(value: Quantity, name: str) -> float:
    require_finite(value, name=name)
    if not isinstance(value, Quantity):
        raise _drive_refusal(
            f"{name} must be a [frequency] quantity; got {value!r}",
            subject=name,
            source=_GEAR_SPEED_SOURCE,
        )
    if not value.has_dimension("[frequency]"):
        raise _drive_refusal(
            f"{name} must be a rotational-speed ([frequency]) quantity; got "
            f"{value.dimensionality} ({value})",
            subject=name,
            source=_GEAR_SPEED_SOURCE,
        )
    return revolutions_per_minute(value, name=name)


def planetary_speed(
    *,
    sun_teeth: int,
    ring_teeth: int,
    sun_speed: Quantity | None = None,
    carrier_speed: Quantity | None = None,
    ring_speed: Quantity | None = None,
) -> Quantity:
    """Solve the Willis equation for the missing planetary-train member speed.

    An epicyclic train's three coaxial members — sun, planet carrier, and ring —
    obey one linear relation (the Willis equation, from the train value
    −N_s/N_r seen by an observer riding the carrier):

        N_r·ω_r + N_s·ω_s = (N_r + N_s)·ω_c

    Fix any member and the other two are geared together; drive two and the
    third follows. Pass exactly two of ``sun_speed``, ``carrier_speed``, and
    ``ring_speed`` as *signed* rotational speeds (rpm or rad/s; opposite
    directions get opposite signs, and a held member is simply 0 rpm) and leave
    the unknown as ``None``. The classic reducer — ring held, sun driven —
    returns the carrier speed ω_c = ω_s·N_s/(N_s + N_r), an
    (1 + N_r/N_s):1 reduction with no direction reversal. ``sun_teeth`` and
    ``ring_teeth`` are positive whole tooth counts with N_r > N_s. Returns the
    solved speed in rpm, signed.
    """
    sun = _check_tooth_count(sun_teeth, "sun_teeth")
    ring = _check_tooth_count(ring_teeth, "ring_teeth")
    if ring <= sun:
        raise _drive_refusal(
            f"ring_teeth must exceed sun_teeth (the ring encloses the sun); "
            f"got ring {ring} vs sun {sun}",
            subject="sun_teeth and ring_teeth",
            source=_GEAR_TRAIN_SOURCE,
        )
    speeds = {"sun_speed": sun_speed, "carrier_speed": carrier_speed, "ring_speed": ring_speed}
    unknowns = [name for name, value in speeds.items() if value is None]
    if len(unknowns) != 1:
        raise _drive_refusal(
            f"exactly one of sun_speed, carrier_speed, ring_speed must be None (the "
            f"unknown to solve for); got {len(unknowns)} unknowns",
            subject="sun_speed, carrier_speed, and ring_speed",
            source=_GEAR_TRAIN_SOURCE,
        )
    (unknown,) = unknowns
    if unknown == "carrier_speed":
        ws = _check_speed(sun_speed, "sun_speed")
        wr = _check_speed(ring_speed, "ring_speed")
        solved = (ring * wr + sun * ws) / (ring + sun)
    elif unknown == "sun_speed":
        wc = _check_speed(carrier_speed, "carrier_speed")
        wr = _check_speed(ring_speed, "ring_speed")
        solved = ((ring + sun) * wc - ring * wr) / sun
    else:
        wc = _check_speed(carrier_speed, "carrier_speed")
        ws = _check_speed(sun_speed, "sun_speed")
        solved = ((ring + sun) * wc - sun * ws) / ring
    return Quantity(magnitude=solved, unit="rpm")


class PlanetaryTorques(BaseModel):
    """The three reaction torques on an ideal (loss-free) planetary train.

    ``sun_torque``, ``ring_torque``, and ``carrier_torque`` are the external
    torques applied to each coaxial member, signed so their sum is zero (they
    balance the case). The carrier — the summing member — always carries the
    largest magnitude and the opposite sign to the sun and ring.
    """

    model_config = ConfigDict(frozen=True)

    sun_torque: Quantity
    ring_torque: Quantity
    carrier_torque: Quantity


def planetary_torques(
    *,
    sun_teeth: int,
    ring_teeth: int,
    input_member: str,
    input_torque: Quantity,
) -> PlanetaryTorques:
    """The ideal planetary torque split fixed by the tooth counts alone.

    In a loss-free epicyclic train the external torques share out purely by
    geometry, independent of which member is held or how fast anything turns:

        T_s : T_r : T_c = N_s : N_r : −(N_s + N_r)

    The sun and ring torques scale with their tooth counts and the carrier — the
    summing member — takes their sum with the opposite sign, so the three add to
    zero. Fixing the torque on any one member fixes the other two: name the
    driven member in ``input_member`` (``"sun"``, ``"ring"``, or ``"carrier"``)
    and pass its ``input_torque`` (a signed torque). This is the ideal split —
    a real train loses a few percent per mesh, and the carrier torque is the one
    a real efficiency discounts. ``sun_teeth`` and ``ring_teeth`` are positive
    whole tooth counts with N_r > N_s. Returns a :class:`PlanetaryTorques` with
    all three torques in N·m.
    """
    sun = _check_tooth_count(sun_teeth, "sun_teeth")
    ring = _check_tooth_count(ring_teeth, "ring_teeth")
    if ring <= sun:
        raise _drive_refusal(
            f"ring_teeth must exceed sun_teeth (the ring encloses the sun); "
            f"got ring {ring} vs sun {sun}",
            subject="sun_teeth and ring_teeth",
            source=_GEAR_TRAIN_SOURCE,
        )
    _require(input_torque, "[force] * [length]", "input_torque")
    ratios = {"sun": float(sun), "ring": float(ring), "carrier": -float(sun + ring)}
    if input_member not in ratios:
        near = (
            difflib.get_close_matches(input_member, sorted(ratios), n=2)
            if isinstance(input_member, str)
            else []
        )
        raise _drive_refusal(
            f"input_member must be one of {sorted(ratios)}; got {input_member!r}"
            + (f"; closest: {', '.join(near)}" if near else ""),
            subject="input_member",
            source=_GEAR_TRAIN_SOURCE,
        )
    scale = input_torque.to("N*m").magnitude / ratios[input_member]
    return PlanetaryTorques(
        sun_torque=Quantity(magnitude=scale * ratios["sun"], unit="N*m"),
        ring_torque=Quantity(magnitude=scale * ratios["ring"], unit="N*m"),
        carrier_torque=Quantity(magnitude=scale * ratios["carrier"], unit="N*m"),
    )


def gear_mesh_frequency(*, tooth_count: int, rotational_frequency: Quantity) -> Quantity:
    """The gear mesh frequency, GMF = N·f_r.

    The rate at which teeth engage: GMF = ``tooth_count`` N · ``rotational_frequency`` f_r (the
    shaft speed of that gear). It is the same for both gears in a mesh — N_pinion·f_pinion =
    N_gear·f_gear — so either side gives it. The GMF and its harmonics dominate a gearbox vibration
    spectrum, and sidebands spaced at shaft speed around them flag eccentricity or a local tooth
    fault. Pass the shaft speed as a revolution count (rpm or rev/s). Returns the frequency in Hz.
    """
    n = _check_tooth_count(tooth_count, "tooth_count")
    _require(rotational_frequency, "[frequency]", "rotational_frequency")
    fr = revolutions_per_second(rotational_frequency, name="rotational_frequency")
    if fr < 0:
        raise _drive_refusal(
            "rotational_frequency must be non-negative",
            subject="rotational_frequency",
            source=_GEAR_SPEED_SOURCE,
        )
    return Quantity(magnitude=n * fr, unit="Hz")


def gear_tooth_repeat_frequency(
    *,
    pinion_teeth: int,
    gear_teeth: int,
    pinion_rotational_frequency: Quantity,
) -> Quantity:
    """The tooth-repeat (hunting) frequency, TRF = GMF/lcm(N_p, N_g).

    The rate at which a *specific* pinion tooth returns to mesh with a *specific* gear tooth: TRF =
    GMF / lcm(``pinion_teeth`` N_p, ``gear_teeth`` N_g), with GMF = N_p times the
    ``pinion_rotational_frequency``. A tooth pair repeats every lcm(N_p, N_g) meshes, so coprime
    tooth counts (a hunting-tooth design) give the lowest TRF and spread wear over every tooth
    combination — a long tooth-repeat period is
    deliberate. A rise in the TRF component points to a matched pair of tooth faults, one on each
    gear. Returns the frequency in Hz.
    """
    from math import gcd

    n_p = _check_tooth_count(pinion_teeth, "pinion_teeth")
    n_g = _check_tooth_count(gear_teeth, "gear_teeth")
    _require(pinion_rotational_frequency, "[frequency]", "pinion_rotational_frequency")
    fr = revolutions_per_second(pinion_rotational_frequency, name="pinion_rotational_frequency")
    if fr < 0:
        raise _drive_refusal(
            "pinion_rotational_frequency must be non-negative",
            subject="pinion_rotational_frequency",
            source=_GEAR_SPEED_SOURCE,
        )
    gmf = n_p * fr
    lcm = n_p * n_g // gcd(n_p, n_g)
    return Quantity(magnitude=gmf / lcm, unit="Hz")


def helical_face_contact_ratio(
    *, face_width: Quantity, normal_module: Quantity, helix_angle: float
) -> float:
    """The helical face (overlap) contact ratio, m_F = F·sin(ψ)/(π·m_n).

    The number of axial pitches spanned by the face width — the overlap a helix buys and a spur
    gear cannot have. The module computes the spur transverse contact ratio
    (:func:`spur_gear_contact_ratio`), the axial thrust a helix costs
    (:func:`helical_gear_axial_thrust`), and the virtual tooth count
    (:func:`helical_virtual_teeth`), but not the quantity that is the whole reason to cut the
    helix in the first place.

    From the ``face_width`` F, the ``normal_module`` m_n, and the ``helix_angle`` ψ in degrees,
    m_F = F/p_x with the axial pitch p_x = π·m_n/sin(ψ). A 3 mm normal module at 20° with a 40 mm
    face gives m_F = 1.45, so at least one extra tooth pair is always engaging somewhere along the
    face and the mesh stiffness never steps — that is the quiet running.

    The design rule is m_F ≥ 1.0, preferably 1.15 or more to cover manufacturing scatter. A face
    width picked from bending stress alone can easily land below it, at which point the gear pays
    the axial thrust of a helix without buying the smoothness. m_F → 0 as ψ → 0, which is exactly
    the spur case. Add it to the transverse contact ratio for the total. Returns the face contact
    ratio as a plain float.
    """
    require_finite(helix_angle, name="helix_angle")
    _require(face_width, "[length]", "face_width")
    _require(normal_module, "[length]", "normal_module")
    psi = _check_helix_angle(helix_angle)
    f = face_width.to("mm").magnitude
    mn = normal_module.to("mm").magnitude
    if f <= 0:
        raise _drive_refusal(
            "face_width must be positive",
            subject="face_width",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    if mn <= 0:
        raise _drive_refusal(
            "normal_module must be positive",
            subject="normal_module",
            source=_GEAR_GEOMETRY_SOURCE,
        )
    return f * sin(psi) / (pi * mn)
