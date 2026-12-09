"""T1 analytical curved-beam (Winkler) bending — crane hooks, clamps, links.

Bend a beam that is *already curved* — a crane hook's shank, a C-clamp frame, a
chain link — and plane sections still rotate, but the fibres between them are
shorter on the inside of the curve than the outside. Equal fibre strains
therefore make *unequal* stresses, and the stress distribution across the depth
is hyperbolic, not linear: the neutral axis shifts inward from the centroid
toward the centre of curvature, and the inner fibre works hardest. Winkler's
theory puts the neutral axis at

    r_n = A / ∫(dA/r)        (for a rectangle: r_n = h / ln(r_o/r_i))

a distance e = r_c − r_n inside the centroid radius r_c, and the bending stress
at radius r is

    σ(r) = M·(r_n − r) / (A·e·r)

so the extreme-fibre stresses are σ_i = M·c_i/(A·e·r_i) at the bore and
σ_o = −M·c_o/(A·e·r_o) at the back (c_i = r_n − r_i, c_o = r_o − r_n). A
positive moment here *decreases* the curvature (opens the hook — the sense a
load hanging in a hook's saddle produces) and puts the inner fibre in tension.
As the curvature flattens (r_c ≫ h) both fibres recover the straight-beam
±6M/(b·h²); a sharply curved bore can work 1.5–2× harder than the straight
formula admits, which is why hooks crack on the inside.

For a hook carrying a load P, add the direct stress P/A (the moment about the
centroid is P·r_c) — the worked example composes exactly that.

This module encodes the rectangular, trapezoidal, and circular sections — the
general r_n = A/∫(dA/r) integral differs per shape:

    rectangle:  r_n = h / ln(r_o/r_i)
    trapezoid:  r_n = A / [ ((b_i·r_o − b_o·r_i)/h)·ln(r_o/r_i) − (b_i − b_o) ]
    circle:     r_n = (r_c + √(r_c² − c²)) / 2        (c = section radius)

A T-, I-, box-, or stepped section is a *stack* of concentric rectangular
strips, and its integral is just the sum of the rectangular ones —
∫(dA/r) = Σ b_k·ln(r_o,k/r_i,k) — which the composite section handles directly.

Inputs are dimension-checked :class:`~anvilate.units.Quantity` values.

Sources: Roark's *Formulas for Stress and Strain* for the Winkler-Bach
curved-beam stress and neutral-axis-shift relations.
"""

from __future__ import annotations

from collections.abc import Sequence
from math import log, pi, sqrt

from pydantic import BaseModel, ConfigDict

from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_finite

_GEOMETRY_SOURCE = "the part drawing's section dimensions and radii of curvature"
_LOAD_SOURCE = "the bending moment or ring load from the load case"
_MATERIAL_SOURCE = "the material certificate's elastic modulus"


class _CurvedBeamInputError(RefusalError, ValueError):
    """A curved-beam input that cannot be used without correction."""


def _curved_beam_refusal(message: str, *, subject: str, source: str) -> _CurvedBeamInputError:
    return _CurvedBeamInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _curved_beam_input_source(name: str) -> str:
    if name in {"load", "moment"}:
        return _LOAD_SOURCE
    if name == "elastic_modulus":
        return _MATERIAL_SOURCE
    return _GEOMETRY_SOURCE


__all__ = [
    "CurvedBeamStress",
    "rectangular_curved_beam_stress",
    "trapezoidal_curved_beam_stress",
    "circular_curved_beam_stress",
    "composite_curved_beam_stress",
    "thin_ring_diametral_deflection",
    "thin_ring_max_moment",
    "thin_ring_buckling_pressure",
]


def _require(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _curved_beam_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_curved_beam_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _curved_beam_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_curved_beam_input_source(name),
        )
    # Dimension is the easy half. A NaN magnitude passes every `<= 0` guard downstream
    # (all comparisons with NaN are False) and is then DROPPED by the max()/min() that
    # picks the governing case, so the answer comes back smaller, complete-looking, and
    # green. See units.require_finite.
    require_finite(value, name=name)


class CurvedBeamStress(BaseModel):
    """Winkler bending of a curved beam: the shifted neutral axis and both
    extreme-fibre stresses.

    ``neutral_radius`` r_n is where the bending stress crosses zero;
    ``eccentricity`` e = r_c − r_n is its inward shift from the centroid.
    ``inner_stress`` (at the bore, r_i) and ``outer_stress`` (at the back, r_o)
    are signed: a positive (curvature-opening) moment makes the inner fibre
    tensile and the outer compressive, and |inner| > |outer| — the curved bore
    always works harder.
    """

    model_config = ConfigDict(frozen=True)

    neutral_radius: Quantity
    eccentricity: Quantity
    inner_stress: Quantity
    outer_stress: Quantity


def rectangular_curved_beam_stress(
    *,
    moment: Quantity,
    inner_radius: Quantity,
    outer_radius: Quantity,
    width: Quantity,
) -> CurvedBeamStress:
    """The Winkler bending stresses of a rectangular-section curved beam.

    ``inner_radius`` r_i and ``outer_radius`` r_o locate the section's bore and
    back from the centre of curvature (depth h = r_o − r_i, ``width`` b), and
    ``moment`` M is taken positive when it opens the curve (a hook's working
    sense), putting the bore in tension. The neutral axis sits at
    r_n = h/ln(r_o/r_i), inside the centroid by e = r_c − r_n, and the fibre
    stresses are σ_i = M·(r_n − r_i)/(A·e·r_i), σ_o = M·(r_n − r_o)/(A·e·r_o).
    r_i must be positive (a curved beam has a hole side) and r_o > r_i. Returns
    a :class:`CurvedBeamStress`; stresses in MPa.
    """
    _require(moment, "[force] * [length]", "moment")
    _require(inner_radius, "[length]", "inner_radius")
    _require(outer_radius, "[length]", "outer_radius")
    _require(width, "[length]", "width")
    ri = inner_radius.to("mm").magnitude
    ro = outer_radius.to("mm").magnitude
    b = width.to("mm").magnitude
    if ri <= 0:
        raise _curved_beam_refusal(
            f"inner_radius must be positive; got {inner_radius}",
            subject="inner_radius",
            source=_GEOMETRY_SOURCE,
        )
    if ro <= ri:
        raise _curved_beam_refusal(
            f"outer_radius ({outer_radius}) must exceed inner_radius ({inner_radius})",
            subject="inner_radius and outer_radius",
            source=_GEOMETRY_SOURCE,
        )
    if b <= 0:
        raise _curved_beam_refusal(
            f"width must be positive; got {width}", subject="width", source=_GEOMETRY_SOURCE
        )
    m = moment.to("N*mm").magnitude
    h = ro - ri
    rc = (ri + ro) / 2.0
    rn = h / log(ro / ri)
    return _winkler_stresses(m=m, area=b * h, rn=rn, rc=rc, ri=ri, ro=ro)


def _check_radii(
    inner_radius: Quantity,
    outer_radius: Quantity,
    subject: str = "inner_radius and outer_radius",
) -> tuple[float, float]:
    _require(inner_radius, "[length]", "inner_radius")
    _require(outer_radius, "[length]", "outer_radius")
    ri = inner_radius.to("mm").magnitude
    ro = outer_radius.to("mm").magnitude
    if ri <= 0:
        raise _curved_beam_refusal(
            f"inner_radius must be positive; got {inner_radius}",
            subject=subject,
            source=_GEOMETRY_SOURCE,
        )
    if ro <= ri:
        raise _curved_beam_refusal(
            f"outer_radius ({outer_radius}) must exceed inner_radius ({inner_radius})",
            subject=subject,
            source=_GEOMETRY_SOURCE,
        )
    return ri, ro


def _winkler_stresses(
    *, m: float, area: float, rn: float, rc: float, ri: float, ro: float
) -> CurvedBeamStress:
    e = rc - rn
    inner = m * (rn - ri) / (area * e * ri)
    outer = m * (rn - ro) / (area * e * ro)
    return CurvedBeamStress(
        neutral_radius=Quantity(magnitude=rn, unit="mm"),
        eccentricity=Quantity(magnitude=e, unit="mm"),
        inner_stress=Quantity(magnitude=inner, unit="MPa"),
        outer_stress=Quantity(magnitude=outer, unit="MPa"),
    )


def trapezoidal_curved_beam_stress(
    *,
    moment: Quantity,
    inner_radius: Quantity,
    outer_radius: Quantity,
    inner_width: Quantity,
    outer_width: Quantity,
) -> CurvedBeamStress:
    """The Winkler bending stresses of a trapezoidal-section curved beam.

    The trapezoid is *the* hook section: crane hooks widen the bore side
    (``inner_width`` b_i at r_i) and taper the back (``outer_width`` b_o at
    r_o) precisely because the inner fibre works hardest. The section's
    r_n = A/∫(dA/r) integral is

        ∫(dA/r) = ((b_i·r_o − b_o·r_i)/h)·ln(r_o/r_i) − (b_i − b_o)

    with A = h·(b_i + b_o)/2 and the centroid at
    r_c = r_i + h·(b_i + 2·b_o)/(3·(b_i + b_o)). ``moment`` M is positive when
    it opens the curve, putting the bore in tension. Either width (not both)
    may be zero — the triangular degenerate; b_i = b_o recovers the rectangle.
    r_i must be positive and r_o > r_i. Returns a :class:`CurvedBeamStress`;
    stresses in MPa.
    """
    _require(moment, "[force] * [length]", "moment")
    _require(inner_width, "[length]", "inner_width")
    _require(outer_width, "[length]", "outer_width")
    ri, ro = _check_radii(inner_radius, outer_radius)
    bi = inner_width.to("mm").magnitude
    bo = outer_width.to("mm").magnitude
    if bi < 0 or bo < 0 or bi + bo == 0:
        raise _curved_beam_refusal(
            f"inner_width and outer_width must be non-negative with a positive sum "
            f"(at most one may be zero); got {inner_width} and {outer_width}",
            subject="inner_width and outer_width",
            source=_GEOMETRY_SOURCE,
        )
    m = moment.to("N*mm").magnitude
    h = ro - ri
    area = h * (bi + bo) / 2.0
    rc = ri + h * (bi + 2.0 * bo) / (3.0 * (bi + bo))
    integral = ((bi * ro - bo * ri) / h) * log(ro / ri) - (bi - bo)
    rn = area / integral
    return _winkler_stresses(m=m, area=area, rn=rn, rc=rc, ri=ri, ro=ro)


def circular_curved_beam_stress(
    *,
    moment: Quantity,
    inner_radius: Quantity,
    outer_radius: Quantity,
) -> CurvedBeamStress:
    """The Winkler bending stresses of a circular-section curved beam.

    The round bar bent into a curve — a chain link, an eye bolt's ring, a
    proving ring. ``inner_radius`` r_i and ``outer_radius`` r_o locate the bore
    and back, so the section diameter is d = r_o − r_i (radius c = d/2) and the
    centroid sits at r_c = (r_i + r_o)/2. The circle's r_n = A/∫(dA/r)
    integral closes to

        r_n = (r_c + √(r_c² − c²)) / 2

    ``moment`` M is positive when it opens the curve, putting the bore in
    tension. r_i must be positive and r_o > r_i. Returns a
    :class:`CurvedBeamStress`; stresses in MPa.
    """
    _require(moment, "[force] * [length]", "moment")
    ri, ro = _check_radii(inner_radius, outer_radius)
    m = moment.to("N*mm").magnitude
    c = (ro - ri) / 2.0
    rc = (ri + ro) / 2.0
    rn = (rc + sqrt(rc**2 - c**2)) / 2.0
    return _winkler_stresses(m=m, area=pi * c**2, rn=rn, rc=rc, ri=ri, ro=ro)


def composite_curved_beam_stress(
    *,
    moment: Quantity,
    strips: Sequence[tuple[Quantity, Quantity, Quantity]],
) -> CurvedBeamStress:
    """The Winkler bending stresses of a T-, I-, box-, or stepped curved beam.

    Any section built from concentric rectangular strips — a T-section hook, an
    I-section frame, a stepped link — stacks additively in the Winkler integral:
    with each strip k of width b_k spanning r_i,k to r_o,k,

        A = Σ b_k·(r_o,k − r_i,k),   ∫(dA/r) = Σ b_k·ln(r_o,k/r_i,k),
        r_n = A / ∫(dA/r),   r_c = Σ (b_k·A_k·r_c,k) / A

    and the fibre stresses follow the same σ(r) = M·(r_n − r)/(A·e·r). ``strips``
    is a sequence of ``(width, inner_radius, outer_radius)`` triples ordered from
    the bore outward and radially *contiguous* (each strip's outer radius is the
    next strip's inner radius — no gaps or overlaps). ``moment`` M is positive
    when it opens the curve, putting the bore (the innermost strip's inner fibre)
    in tension; because σ(r) is monotonic in r, the extreme stresses are always
    at the overall bore and back. Returns a :class:`CurvedBeamStress`; stresses
    in MPa.
    """
    _require(moment, "[force] * [length]", "moment")
    if len(strips) == 0:
        raise _curved_beam_refusal(
            "strips must contain at least one (width, r_i, r_o) triple",
            subject="strips",
            source=_GEOMETRY_SOURCE,
        )
    area = 0.0
    integral = 0.0
    first_moment = 0.0  # Σ A_k·r_c,k, for the centroid
    prev_ro: float | None = None
    ri_overall = 0.0
    ro_overall = 0.0
    for index, strip in enumerate(strips):
        if not isinstance(strip, Sequence) or len(strip) != 3:
            raise _curved_beam_refusal(
                f"strips[{index}] must be a (width, inner radius, outer radius) triple; "
                f"got {strip!r}",
                subject="strips",
                source=_GEOMETRY_SOURCE,
            )
        width, inner_radius, outer_radius = strip
        _require(width, "[length]", f"strips[{index}] width")
        # These radii came out of `strips[index]`, which is what the caller can fix.
        ri, ro = _check_radii(inner_radius, outer_radius, "strips")
        b = width.to("mm").magnitude
        if b <= 0:
            raise _curved_beam_refusal(
                f"strips[{index}] width must be positive; got {width}",
                subject="strips",
                source=_GEOMETRY_SOURCE,
            )
        if prev_ro is not None and abs(ri - prev_ro) > 1e-9:
            raise _curved_beam_refusal(
                f"strips must be radially contiguous: strips[{index}] inner radius "
                f"{inner_radius} does not meet the previous strip's outer radius "
                f"({prev_ro:g} mm)",
                subject="strips",
                source=_GEOMETRY_SOURCE,
            )
        if prev_ro is None:
            ri_overall = ri
        prev_ro = ro
        ro_overall = ro
        strip_area = b * (ro - ri)
        area += strip_area
        integral += b * log(ro / ri)
        first_moment += strip_area * (ri + ro) / 2.0
    m = moment.to("N*mm").magnitude
    rn = area / integral
    rc = first_moment / area
    return _winkler_stresses(m=m, area=area, rn=rn, rc=rc, ri=ri_overall, ro=ro_overall)


def thin_ring_diametral_deflection(
    *,
    load: Quantity,
    radius: Quantity,
    elastic_modulus: Quantity,
    second_moment: Quantity,
) -> Quantity:
    """The diametral stretch δ = (π/4 − 2/π)·P·R³/(E·I) of a thin circular ring.

    A thin circular ring pulled apart by two equal, opposite radial loads P along a
    diameter — a proving ring, a snap ring, a piston-ring gauge — stretches along the
    load line by δ = (π/4 − 2/π)·P·R³/(E·I) (Castigliano; Roark). ``load`` P is one of
    the pair, ``radius`` R the ring centreline radius, ``elastic_modulus`` E and
    ``second_moment`` I the ring cross-section's bending properties (I about the
    axis perpendicular to the ring plane). The ring narrows across the perpendicular
    diameter by the slightly smaller (2/π − 1/2)·P·R³/(E·I). Valid while R is large
    against the section depth (thin ring). Returns the diametral deflection in mm.
    """
    _require(load, "[force]", "load")
    _require(radius, "[length]", "radius")
    _require(elastic_modulus, "[pressure]", "elastic_modulus")
    _require(second_moment, "[length]**4", "second_moment")
    p = load.to("N").magnitude
    r = radius.to("mm").magnitude
    e = elastic_modulus.to("MPa").magnitude  # N/mm^2
    i = second_moment.to("mm**4").magnitude
    if r <= 0:
        raise _curved_beam_refusal(
            f"radius must be positive; got {radius}", subject="radius", source=_GEOMETRY_SOURCE
        )
    if e <= 0 or i <= 0:
        raise _curved_beam_refusal(
            "elastic_modulus and second_moment must be positive",
            subject="elastic_modulus and second_moment",
            source=_MATERIAL_SOURCE,
        )
    coefficient = pi / 4.0 - 2.0 / pi
    return Quantity(magnitude=coefficient * p * r**3 / (e * i), unit="mm")


def thin_ring_max_moment(*, load: Quantity, radius: Quantity) -> Quantity:
    """The peak bending moment M = P·R/π in a diametrally loaded thin ring.

    The bending moment in a thin circular ring pulled apart by two opposite radial
    loads P peaks *at the load points*, where M = P·R/π ≈ 0.318·P·R; at 90° from them
    it reverses sign and falls to P·R·(1/2 − 1/π) ≈ 0.182·P·R. (The two extrema sum
    to P·R/2, which is why they are easy to swap.) ``load`` P is one of the load pair
    and ``radius`` R the ring centreline radius. Combine it with the section modulus
    for the fibre stress. The same moment distribution integrates to the
    (π/4 − 2/π)·P·R³/(E·I) of :func:`thin_ring_diametral_deflection`. Returns the
    maximum bending moment in N·mm.
    """
    _require(load, "[force]", "load")
    _require(radius, "[length]", "radius")
    p = load.to("N").magnitude
    r = radius.to("mm").magnitude
    if r <= 0:
        raise _curved_beam_refusal(
            f"radius must be positive; got {radius}", subject="radius", source=_GEOMETRY_SOURCE
        )
    return Quantity(magnitude=p * r / pi, unit="N*mm")


def thin_ring_buckling_pressure(
    *,
    elastic_modulus: Quantity,
    second_moment: Quantity,
    radius: Quantity,
) -> Quantity:
    """The external pressure that buckles a thin circular ring, q_cr = 3·E·I/R³.

    A thin circular ring or a long unstiffened pipe under uniform external radial
    pressure does not squash uniformly — past a critical load it snaps out of round
    into an oval (the n = 2 mode). Timoshenko's elastic-stability result gives the
    critical radial load per unit length of centreline as

        q_cr = 3·E·I / R³,

    with ``elastic_modulus`` E, ``second_moment`` I of the ring section (about the
    axis normal to the ring plane), and ``radius`` R the centreline radius. For a
    pipe wall of thickness t taking I = t³/12 per unit length this recovers the long
    tube's collapse pressure E·t³/(4·R³·(1 − ν²)) up to the plane-strain (1 − ν²)
    factor. E, I, and R must be positive. Returns the critical pressure as a load per
    unit length (N/mm).
    """
    _require(elastic_modulus, "[pressure]", "elastic_modulus")
    _require(second_moment, "[length]**4", "second_moment")
    _require(radius, "[length]", "radius")
    e = elastic_modulus.to("MPa").magnitude  # N/mm^2
    i = second_moment.to("mm**4").magnitude
    r = radius.to("mm").magnitude
    if e <= 0 or i <= 0:
        raise _curved_beam_refusal(
            "elastic_modulus and second_moment must be positive",
            subject="elastic_modulus and second_moment",
            source=_MATERIAL_SOURCE,
        )
    if r <= 0:
        raise _curved_beam_refusal(
            f"radius must be positive; got {radius}", subject="radius", source=_GEOMETRY_SOURCE
        )
    return Quantity(magnitude=3.0 * e * i / r**3, unit="N/mm")
