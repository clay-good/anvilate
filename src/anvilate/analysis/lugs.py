"""T1 lug and bushing static strength under axial, transverse and oblique load.

A lug is the simplest fitting there is and the least forgiving: a hole near the end of a
flat bar, carrying a pin. Four things can fail, and which one governs changes with the
geometry — the material tears out ahead of the pin (shear-bearing), the section through
the hole breaks (net tension), the lug bends sideways under a load that is not along its
axis (transverse), or the bushing yields in bearing. The classical screen is the
semi-empirical method of the Air Force *Stress Analysis Manual* (AFFDL-TR-69-42, §9,
August 1969), whose equations this module implements:

    shear-bearing     F_bru = K·(a/D)·F_tux   (e/D < 1.5)      (9-1a)
                      F_bru = K·F_tux         (e/D ≥ 1.5)      (9-1b)
                      P_bru = F_bru·D·t, or 1.304·F_bry·D·t when F_tux > 1.304·F_tyx
                                                              (9-3a, 9-3b)
    net tension       F_nu = K_n·F_tu                          (9-4)
                      P_nu = F_nu·(w−D)·t, or 1.304·F_ny·(w−D)·t by the same rule
                                                              (9-6a, 9-6b)
    lug allowable     P_u = min(P_bru, P_nu)                   (9-7)
    bushing           P_u = 1.304·F_cy·D_p·t                   (9-8, 9-9)
    transverse        F_bru = K_tru·F_tux, P_tru by the same 1.304 rule
                                                              (9-28, 9-30a, 9-30b)

with a = e − D/2 the distance from the hole to the end of the lug, D the hole diameter,
t the thickness, w the width, e the edge distance to the hole's centre, and F_tux / F_tyx
the material's strengths **across** the grain, which is the direction the pin pushes.

An oblique load is resolved into its axial and transverse components and the two screens
are combined by the interaction rule. AFFDL-TR-69-42 plots that rule (Figure 9-12) rather
than printing it; NASA TM X-73305, the *Astronautic Structures Manual* §B2.3.0 (27 July
1961), prints it, citing Melcon and Hoblit (1953):

    R_a^1.6 + R_tr^1.6 = 1,   factor of safety = 1/(R_a^1.6 + R_tr^1.6)^0.625

for both ultimate and yield loads and for aluminum and steel alloys alike.

**The coefficients are charts, and this module does not pretend otherwise.** K, K_n and
K_tru are read off Figures 9-2, 9-4 and 9-8 — plotted curves, with no tabulation in the
source — so each is declared by the caller as a :class:`LugChartValue`: the value, the
abscissa it was read at, the span of abscissa the curve covers, and the figure it came
from. The screen then does what a reviewer does: it recomputes the lug's own ratio and
refuses a coefficient read somewhere else, and it reports a ratio off the end of the
curve as not evaluated rather than extrapolating.

Not evaluated, with the reason named, for three cases the source itself excludes:

- ``D/t > 5``, where Figure 9-2 no longer applies and Figure 9-3's reduction — a chart —
  would be needed (§9.3.1);
- a geometry ratio outside the span of the curve the coefficient was read from;
- an ultimate elongation below 5%, where every bearing allowable is scaled by the
  ductility factor B of Figure 9-17 — another chart (§9.15).

Out of scope: pin shear and pin bending (the joint, not the lug: AFFDL §9.4), the
effective-edge-distance nomograph of Figure 9-9, single-shear joints, lug tangs, and
press-fit bushing stresses.
"""

from __future__ import annotations

from math import cos, radians, sin

from pydantic import ConfigDict, Field, model_validator

from .._models import Named, Provenance, RevalidatedModel, each_one
from ..derivation import Derivation, SymbolValue
from ..refusal import RefusalError, Remedy
from ..scorecard import CheckStatus, Need, ScorecardEntry, ValueSource
from ..units import Quantity, require_finite

__all__ = [
    "LugAllowable",
    "LugChartValue",
    "LugMode",
    "LugObliqueAllowable",
    "lug_axial_allowable",
    "lug_bushing_allowable",
    "lug_oblique_allowable",
    "lug_oblique_scorecard",
    "lug_scorecard",
    "lug_shape_parameter",
    "lug_transverse_allowable",
]

_CLAUSE = "AFFDL-TR-69-42 §9.3/§9.7 (Stress Analysis Manual, August 1969)"
_CLAUSE_OBLIQUE = "NASA TM X-73305 §B2.3.0 (Astronautic Structures Manual, 1961)"

_GEOMETRY_SOURCE = "the lug's drawing: hole diameter, thickness, width and edge distance"
_MATERIAL_SOURCE = (
    "the material allowables for this lug, across the grain (MIL-HDBK-5 or the mill "
    "certificate): F_tux, F_tyx and the ultimate elongation"
)
_CHART_SOURCE = (
    "the figure the coefficient was read from (AFFDL-TR-69-42 Figure 9-2, 9-4 or 9-8): "
    "its value, the abscissa read, and the span the curve covers"
)
_LOAD_SOURCE = "the load case at the pin, resolved at the lug"

# The yield-governed cap of Equations (9-3b) and (9-6b): a material whose ultimate is more
# than 1.304 times its yield is held to 1.304 times the yield allowable, because the lug
# reaches its permanent-set limit first.
_YIELD_CAP = 1.304
# §9.3.1: Figure 9-2 holds for D/t ≤ 5 and "covers most of the cases".
_MAX_DIAMETER_TO_THICKNESS = 5.0
# §9.15: below 5% elongation every bearing allowable carries the ductility factor B.
_MIN_ELONGATION = 0.05
# §9.10.1: "These procedures apply only if α does not exceed 90°."
_MAX_OBLIQUE_ANGLE = 90.0
# The interaction rule of NASA TM X-73305 §B2.3.0, citing Melcon and Hoblit (1953).
_INTERACTION_EXPONENT = 1.6
_FACTOR_EXPONENT = 0.625


class _LugInputError(RefusalError, ValueError):
    """A lug input that cannot be used without correction."""


def _refusal(message: str, *, subject: str, source: str) -> _LugInputError:
    return _LugInputError(
        message, remedies=(Remedy(action="replace", subject=subject, source=source),)
    )


_NEEDS_AN_ALLOWABLE = Need(
    declaration="allowable",
    takes=(
        "the lug allowable from lug_axial_allowable or lug_transverse_allowable, which "
        "needs the coefficient read from AFFDL-TR-69-42 Figure 9-2, 9-4 or 9-8"
    ),
    sources=(ValueSource.USER,),
)
_NEEDS_A_DEMAND_LOAD = Need(
    declaration="demand_load",
    takes="the load the pin puts on this lug in this direction",
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)


class LugChartValue(RevalidatedModel):
    """A lug coefficient read off an AFFDL-TR-69-42 §9 chart, with the point and span read.

    ``value`` is the coefficient itself (K, K_n or K_tru); ``read_at`` is the abscissa it
    was read at — e/D for Figure 9-2, D/w for Figure 9-4, A_av/A_br for Figure 9-8; and
    ``covers`` is the span of abscissa that curve spans, as the figure draws it. The span
    is what makes a ratio off the end of the curve a *not evaluated* rather than a
    straight-faced extrapolation, so it is declared, not assumed.
    """

    model_config = ConfigDict(frozen=True)

    value: float = Field(gt=0, allow_inf_nan=False)
    read_at: float = Field(allow_inf_nan=False)
    covers: tuple[float, float]
    figure: Named
    source: Provenance

    @model_validator(mode="after")
    def _read_inside_its_own_curve(self) -> LugChartValue:
        low, high = self.covers
        require_finite(low, name="covers[0]")
        require_finite(high, name="covers[1]")
        if low >= high:
            raise _refusal(
                f"covers is {self.covers}; a curve's span runs from its low abscissa to "
                "its high one",
                subject="covers",
                source=_CHART_SOURCE,
            )
        if not low <= self.read_at <= high:
            raise _refusal(
                f"the coefficient is read at {self.read_at:g}, which is outside the span "
                f"[{low:g}, {high:g}] the curve covers; a value cannot be read off the "
                "end of a curve",
                subject="read_at",
                source=_CHART_SOURCE,
            )
        return self

    def __str__(self) -> str:
        low, high = self.covers
        return (
            f"{self.value:g} at {self.read_at:g} (curve covers [{low:g}, {high:g}]; "
            f"{self.figure}, {self.source})"
        )


class LugMode(RevalidatedModel):
    """One AFFDL-TR-69-42 §9 failure mode's allowable load in N, and the stress behind it."""

    model_config = ConfigDict(frozen=True)

    name: Named
    load: float = Field(gt=0, allow_inf_nan=False)
    stress: float = Field(gt=0, allow_inf_nan=False)

    def __str__(self) -> str:
        return f"{self.name} {self.load:.4g} N at {self.stress:.4g} MPa"


class LugAllowable(RevalidatedModel):
    """A lug's AFFDL-TR-69-42 §9 allowable in one direction, or why it was not evaluated.

    ``load`` is the governing allowable in N and ``governing`` names the mode that set it;
    ``modes`` carries every mode that was computed, so a reviewer sees how close the
    second one was. ``not_evaluated`` is empty when the screen ran, and otherwise says
    which ratio put the lug outside the method and what the method covers — the screen
    never reports a load it had to extrapolate for.
    """

    model_config = ConfigDict(frozen=True)

    load: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    governing: str = ""
    modes: tuple[LugMode, ...] = ()
    citation: Provenance = _CLAUSE
    not_evaluated: str = ""

    @model_validator(mode="after")
    def _evaluated_or_not(self) -> LugAllowable:
        if self.load is None and not self.not_evaluated.strip():
            raise _refusal(
                "an allowable with no load must say why it was not evaluated; a blank "
                "reason reads as a check that ran",
                subject="not_evaluated",
                source=_CHART_SOURCE,
            )
        if self.load is not None and self.not_evaluated.strip():
            raise _refusal(
                f"an allowable of {self.load:.4g} N also says it was not evaluated "
                f"({self.not_evaluated!r}); it is one or the other",
                subject="not_evaluated",
                source=_CHART_SOURCE,
            )
        if self.load is not None and not self.governing.strip():
            raise _refusal(
                f"an allowable of {self.load:.4g} N names no governing mode; a reader "
                "cannot act on a number without the failure it belongs to",
                subject="governing",
                source=_CHART_SOURCE,
            )
        return self

    def __str__(self) -> str:
        if self.load is None:
            return f"not evaluated — {self.not_evaluated}"
        modes = "; ".join(str(mode) for mode in self.modes)
        return f"{self.load:.4g} N, {self.governing} governing ({modes}; {self.citation})"


class LugObliqueAllowable(RevalidatedModel):
    """An oblique lug by the NASA TM X-73305 §B2.3.0 interaction rule, or why it was not.

    ``axial_ratio`` and ``transverse_ratio`` are R_a and R_tr — the applied components
    over the allowables in those directions; ``interaction`` is R_a^1.6 + R_tr^1.6, which
    reaches 1 at the allowable; and ``factor_of_safety`` is 1/interaction^0.625.
    """

    model_config = ConfigDict(frozen=True)

    angle: float = Field(ge=0, le=_MAX_OBLIQUE_ANGLE, allow_inf_nan=False)
    axial_ratio: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    transverse_ratio: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    interaction: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    factor_of_safety: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    citation: Provenance = _CLAUSE_OBLIQUE
    not_evaluated: str = ""

    @model_validator(mode="after")
    def _evaluated_or_not(self) -> LugObliqueAllowable:
        computed = (self.axial_ratio, self.transverse_ratio, self.interaction)
        if self.factor_of_safety is None:
            if not self.not_evaluated.strip():
                raise _refusal(
                    "an oblique screen with no factor of safety must say why it was not "
                    "evaluated; a blank reason reads as a check that ran",
                    subject="not_evaluated",
                    source=_CHART_SOURCE,
                )
            if any(value is not None for value in computed):
                raise _refusal(
                    "an oblique screen that was not evaluated carries no ratios; one "
                    "direction's allowable is missing, so neither ratio is a number a "
                    "reader can use",
                    subject="not_evaluated",
                    source=_CHART_SOURCE,
                )
            return self
        if self.not_evaluated.strip():
            raise _refusal(
                f"an oblique screen with a factor of safety of {self.factor_of_safety:.4g} "
                f"also says it was not evaluated ({self.not_evaluated!r}); it is one or "
                "the other",
                subject="not_evaluated",
                source=_CHART_SOURCE,
            )
        if any(value is None for value in computed):
            raise _refusal(
                "an oblique screen with a factor of safety carries both ratios and their "
                "interaction; the factor is computed from them",
                subject="interaction",
                source=_CHART_SOURCE,
            )
        return self

    def __str__(self) -> str:
        if self.factor_of_safety is None:
            return f"not evaluated — {self.not_evaluated}"
        return (
            f"at {self.angle:g}°: R_a {self.axial_ratio:.3f}, R_tr "
            f"{self.transverse_ratio:.3f}, interaction {self.interaction:.3f}, safety "
            f"factor {self.factor_of_safety:.3f} ({self.citation})"
        )


# The dimension behind each unit this module reads a magnitude in, so that a refusal names
# the dimension it wanted and not just the spelling it works in: "a [pressure] quantity" is
# something the caller can act on with any unit of pressure they have.
_DIMENSIONS = {"mm": "[length]", "mm**2": "[length]**2", "MPa": "[pressure]", "N": "[force]"}


def _magnitude(value: Quantity, unit: str, name: str, source: str) -> float:
    dimension = _DIMENSIONS[unit]
    if not isinstance(value, Quantity):
        raise _refusal(f"{name} must be a {dimension} quantity in {unit}; got {value!r}",
                       subject=name, source=source)  # fmt: skip
    try:
        magnitude = value.to(unit).magnitude
    except Exception as error:
        raise _refusal(f"{name} must be a {dimension} quantity in {unit}; got {value}",
                       subject=name, source=source) from error  # fmt: skip
    magnitude = require_finite(magnitude, name=name)
    if magnitude <= 0:
        raise _refusal(f"{name} must be positive; got {value}", subject=name, source=source)
    return magnitude


def _chart(value: LugChartValue, name: str) -> LugChartValue:
    if not isinstance(value, LugChartValue):
        raise _refusal(
            f"{name} must be a LugChartValue — the coefficient, the abscissa it was read "
            f"at, the span the curve covers, and the figure; got {value!r}",
            subject=name,
            source=_CHART_SOURCE,
        )
    return value


def _elongation(value: float) -> float:
    ratio = require_finite(value, name="ultimate_elongation")
    if ratio <= 0:
        raise _refusal(
            f"ultimate_elongation is {ratio}; it is the material's elongation at failure "
            "as a fraction, which is above zero",
            subject="ultimate_elongation",
            source=_MATERIAL_SOURCE,
        )
    if ratio >= 1:
        raise _refusal(
            f"ultimate_elongation is {ratio}; it is a fraction, not a percentage — 5% "
            "elongation is 0.05",
            subject="ultimate_elongation",
            source=_MATERIAL_SOURCE,
        )
    return ratio


def _outside(ratio: float, chart: LugChartValue, *, symbol: str, name: str) -> str:
    """The reason this ratio is not screened, or an empty string when the curve covers it."""
    low, high = chart.covers
    if not low <= ratio <= high:
        return (
            f"{symbol} = {ratio:.4g} is outside the span [{low:g}, {high:g}] that "
            f"{chart.figure} covers, so {name} has no value here"
        )
    return ""


def _read_at_this_lug(ratio: float, chart: LugChartValue, *, symbol: str, name: str) -> None:
    """Refuse a coefficient read at some other lug's ratio."""
    if abs(chart.read_at - ratio) > 1e-6 * max(1.0, abs(ratio)):
        raise _refusal(
            f"{name} was read at {symbol} = {chart.read_at:g} and this lug's {symbol} is "
            f"{ratio:.4g}; read the coefficient off {chart.figure} at this lug's ratio",
            subject=name,
            source=_CHART_SOURCE,
        )


def _bearing_load(
    *,
    coefficient: float,
    ultimate: float,
    yield_stress: float,
    area: float,
    reduction: float,
) -> tuple[float, float]:
    """A bearing-governed allowable (9-3a/9-3b, 9-6a/9-6b) and the stress behind it.

    ``reduction`` is the a/D factor of Equation (9-1a) for a short lug, and 1 otherwise.
    """
    stress_ultimate = coefficient * reduction * ultimate
    if ultimate <= _YIELD_CAP * yield_stress:
        return stress_ultimate * area, stress_ultimate
    stress = _YIELD_CAP * coefficient * reduction * yield_stress
    return stress * area, stress


def lug_shape_parameter(
    *,
    areas: tuple[Quantity, Quantity, Quantity, Quantity],
    bearing_area: Quantity,
) -> float:
    """A transversely loaded lug's shape parameter A_av/A_br (AFFDL-TR-69-42 §9.7.1).

    ``areas`` are A₁ to A₄, the four sections of the lug around the hole in the order the
    source numbers them — A₁ the most critical, A₃ the least area on any radial section —
    and the weighted average that enters Figure 9-8 weights the first three times over:

        A_av = 6/(3/A₁ + 1/A₂ + 1/A₃ + 1/A₄)

    ``bearing_area`` is A_br = D·t. The ratio is dimensionless, so the two may be in any
    area units.
    """
    sections = each_one(areas, Quantity, named="areas")
    if len(sections) != 4:
        raise _refusal(
            f"areas must be the four sections A₁ to A₄ of AFFDL-TR-69-42 Figure 9-7; got "
            f"{len(sections)}",
            subject="areas",
            source=_GEOMETRY_SOURCE,
        )
    values = [
        _magnitude(area, "mm**2", f"areas[{index}]", _GEOMETRY_SOURCE)
        for index, area in enumerate(sections)
    ]
    bearing = _magnitude(bearing_area, "mm**2", "bearing_area", _GEOMETRY_SOURCE)
    average = 6.0 / (3.0 / values[0] + 1.0 / values[1] + 1.0 / values[2] + 1.0 / values[3])
    return average / bearing


def lug_axial_allowable(
    *,
    diameter: Quantity,
    thickness: Quantity,
    width: Quantity,
    edge_distance: Quantity,
    cross_grain_ultimate: Quantity,
    cross_grain_yield: Quantity,
    ultimate_tensile: Quantity,
    tensile_yield: Quantity,
    ultimate_elongation: float,
    bearing: LugChartValue,
    net_tension: LugChartValue,
) -> LugAllowable:
    """An axially loaded lug's allowable load by AFFDL-TR-69-42 §9.3.

    Both failures ahead of and through the hole are computed and the smaller governs
    (Equation 9-7): shear-bearing from ``bearing`` (K, read off Figure 9-2 at e/D) and net
    tension from ``net_tension`` (K_n, read off Figure 9-4 at D/w). ``edge_distance`` is e,
    to the centre of the hole; a lug with e/D below 1.5 carries the a/D reduction of
    Equation (9-1a), with a = e − D/2.

    The cross-grain allowables are the ones the pin pushes against and the plain ones are
    for the net section, as the source distinguishes them. A lug the method does not cover
    — D/t above 5, an elongation below 5%, or a ratio off the end of either curve — comes
    back not evaluated, naming what put it there.
    """
    d = _magnitude(diameter, "mm", "diameter", _GEOMETRY_SOURCE)
    t = _magnitude(thickness, "mm", "thickness", _GEOMETRY_SOURCE)
    w = _magnitude(width, "mm", "width", _GEOMETRY_SOURCE)
    e = _magnitude(edge_distance, "mm", "edge_distance", _GEOMETRY_SOURCE)
    ftux = _magnitude(cross_grain_ultimate, "MPa", "cross_grain_ultimate", _MATERIAL_SOURCE)
    ftyx = _magnitude(cross_grain_yield, "MPa", "cross_grain_yield", _MATERIAL_SOURCE)
    ftu = _magnitude(ultimate_tensile, "MPa", "ultimate_tensile", _MATERIAL_SOURCE)
    fty = _magnitude(tensile_yield, "MPa", "tensile_yield", _MATERIAL_SOURCE)
    elongation = _elongation(ultimate_elongation)
    k = _chart(bearing, "bearing")
    kn = _chart(net_tension, "net_tension")
    if w <= d:
        raise _refusal(
            f"width {w:.4g} mm is not above the hole diameter {d:.4g} mm; there is no net "
            "section to tear",
            subject="width",
            source=_GEOMETRY_SOURCE,
        )
    if e <= d / 2:
        raise _refusal(
            f"edge_distance {e:.4g} mm is not beyond the hole's own radius {d / 2:.4g} mm; "
            "e is measured to the centre of the hole, not to its edge",
            subject="edge_distance",
            source=_GEOMETRY_SOURCE,
        )
    edge_ratio = e / d
    width_ratio = d / w
    if elongation < _MIN_ELONGATION:
        return LugAllowable(
            not_evaluated=(
                f"the ultimate elongation is {elongation:.3g}, below the "
                f"{_MIN_ELONGATION:g} the method's bearing allowables assume; every one "
                "of them carries the ductility factor B of AFFDL-TR-69-42 Figure 9-17 "
                "(§9.15), which is a chart and is not implemented here"
            )
        )
    if d / t > _MAX_DIAMETER_TO_THICKNESS:
        return LugAllowable(
            not_evaluated=(
                f"D/t = {d / t:.4g} is above the {_MAX_DIAMETER_TO_THICKNESS:g} that "
                "AFFDL-TR-69-42 Figure 9-2 holds for; a thinner lug than that loses "
                "bearing strength by Figure 9-3 (§9.3.1), which is a chart and is not "
                "implemented here"
            )
        )
    for ratio, chart, symbol, name in (
        (edge_ratio, k, "e/D", "the shear-bearing coefficient K"),
        (width_ratio, kn, "D/w", "the net-tension coefficient K_n"),
    ):
        reason = _outside(ratio, chart, symbol=symbol, name=name)
        if reason:
            return LugAllowable(not_evaluated=reason)
    _read_at_this_lug(edge_ratio, k, symbol="e/D", name="bearing")
    _read_at_this_lug(width_ratio, kn, symbol="D/w", name="net_tension")
    reduction = (e - d / 2) / d if edge_ratio < 1.5 else 1.0
    shear_bearing, bearing_stress = _bearing_load(
        coefficient=k.value,
        ultimate=ftux,
        yield_stress=ftyx,
        area=d * t,
        reduction=reduction,
    )
    tension, tension_stress = _bearing_load(
        coefficient=kn.value,
        ultimate=ftu,
        yield_stress=fty,
        area=(w - d) * t,
        reduction=1.0,
    )
    modes = (
        LugMode(name="shear-bearing", load=shear_bearing, stress=bearing_stress),
        LugMode(name="net-section tension", load=tension, stress=tension_stress),
    )
    governing = min(modes, key=lambda mode: mode.load)
    return LugAllowable(load=governing.load, governing=governing.name, modes=modes)


def lug_transverse_allowable(
    *,
    diameter: Quantity,
    thickness: Quantity,
    cross_grain_ultimate: Quantity,
    cross_grain_yield: Quantity,
    ultimate_elongation: float,
    shape_parameter: float,
    transverse: LugChartValue,
) -> LugAllowable:
    """A transversely loaded lug's allowable load by AFFDL-TR-69-42 §9.7.1.

    ``transverse`` is K_tru, read off Figure 9-8 at the ``shape_parameter`` A_av/A_br that
    :func:`lug_shape_parameter` computes — the lug's shape, not just its hole, because a
    transversely loaded lug fails by bending the material beside the hole. The allowable
    is K_tru·F_tux·D·t under the same 1.304 yield cap as the axial screen (Equations 9-28,
    9-30a and 9-30b), and the same two exclusions apply.
    """
    d = _magnitude(diameter, "mm", "diameter", _GEOMETRY_SOURCE)
    t = _magnitude(thickness, "mm", "thickness", _GEOMETRY_SOURCE)
    ftux = _magnitude(cross_grain_ultimate, "MPa", "cross_grain_ultimate", _MATERIAL_SOURCE)
    ftyx = _magnitude(cross_grain_yield, "MPa", "cross_grain_yield", _MATERIAL_SOURCE)
    elongation = _elongation(ultimate_elongation)
    ktru = _chart(transverse, "transverse")
    shape = require_finite(shape_parameter, name="shape_parameter")
    if shape <= 0:
        raise _refusal(
            f"shape_parameter is {shape}; it is A_av/A_br, a positive ratio of areas",
            subject="shape_parameter",
            source=_GEOMETRY_SOURCE,
        )
    if elongation < _MIN_ELONGATION:
        return LugAllowable(
            not_evaluated=(
                f"the ultimate elongation is {elongation:.3g}, below the "
                f"{_MIN_ELONGATION:g} the method's bearing allowables assume; the "
                "transverse allowable carries the ductility factor B of AFFDL-TR-69-42 "
                "Figure 9-17 (§9.15.5), which is a chart and is not implemented here"
            )
        )
    reason = _outside(shape, ktru, symbol="A_av/A_br", name="the transverse coefficient K_tru")
    if reason:
        return LugAllowable(not_evaluated=reason)
    _read_at_this_lug(shape, ktru, symbol="A_av/A_br", name="transverse")
    load, stress = _bearing_load(
        coefficient=ktru.value,
        ultimate=ftux,
        yield_stress=ftyx,
        area=d * t,
        reduction=1.0,
    )
    return LugAllowable(
        load=load,
        governing="transverse bearing",
        modes=(LugMode(name="transverse bearing", load=load, stress=stress),),
    )


def lug_bushing_allowable(
    *,
    pin_diameter: Quantity,
    thickness: Quantity,
    compressive_yield: Quantity,
) -> LugAllowable:
    """A bushing's allowable bearing load, 1.304·F_cy·D_p·t (AFFDL-TR-69-42 §9.3.4).

    The bushing's allowable bearing *yield* stress is its compressive yield stress and
    nothing more, "unless higher values are substantiated by tests" (§9.3.4), so the
    ultimate allowable is the 1.304 multiple of it (Equations 9-8 and 9-9). This assumes
    the bushing runs the full thickness of the lug, as the source does.
    """
    dp = _magnitude(pin_diameter, "mm", "pin_diameter", _GEOMETRY_SOURCE)
    t = _magnitude(thickness, "mm", "thickness", _GEOMETRY_SOURCE)
    fcy = _magnitude(compressive_yield, "MPa", "compressive_yield", _MATERIAL_SOURCE)
    stress = _YIELD_CAP * fcy
    load = stress * dp * t
    return LugAllowable(
        load=load,
        governing="bushing bearing",
        modes=(LugMode(name="bushing bearing", load=load, stress=stress),),
    )


def lug_oblique_allowable(
    *,
    applied_load: Quantity,
    angle: Quantity,
    axial: LugAllowable,
    transverse: LugAllowable,
) -> LugObliqueAllowable:
    """An obliquely loaded lug by the R_a^1.6 + R_tr^1.6 = 1 interaction rule.

    The load is resolved into P·cos α along the lug's axis and P·sin α across it
    (AFFDL-TR-69-42 §9.10.1), each is divided by its own allowable, and the factor of
    safety is 1/(R_a^1.6 + R_tr^1.6)^0.625 — the rule as NASA TM X-73305 §B2.3.0 prints
    it, citing Melcon and Hoblit (1953), for both ultimate and yield loads. ``angle`` is
    α from the lug's axis and may not exceed 90°, which is the method's own limit.

    Either direction not evaluated makes the interaction not evaluated: a ratio against a
    missing allowable is not a number a reader can use.
    """
    load = _magnitude(applied_load, "N", "applied_load", _LOAD_SOURCE)
    if not isinstance(angle, Quantity):
        raise _refusal(f"angle must be a quantity in degrees; got {angle!r}", subject="angle",
                       source=_LOAD_SOURCE)  # fmt: skip
    try:
        degrees = angle.to("degree").magnitude
    except Exception as error:
        raise _refusal(f"angle is {angle}, which is not an angle", subject="angle",
                       source=_LOAD_SOURCE) from error  # fmt: skip
    degrees = require_finite(degrees, name="angle")
    if degrees < 0 or degrees > _MAX_OBLIQUE_ANGLE:
        raise _refusal(
            f"angle is {degrees:g}°; AFFDL-TR-69-42 §9.10.1 applies only where the load is "
            f"between the lug's axis and {_MAX_OBLIQUE_ANGLE:g}° across it",
            subject="angle",
            source=_LOAD_SOURCE,
        )
    for allowable, name in ((axial, "axial"), (transverse, "transverse")):
        if not isinstance(allowable, LugAllowable):
            raise _refusal(
                f"{name} must be a LugAllowable from lug_{name}_allowable; got {allowable!r}",
                subject=name,
                source=_CHART_SOURCE,
            )
    if axial.load is None or transverse.load is None:
        missing = "axial" if axial.load is None else "transverse"
        reason = (axial if axial.load is None else transverse).not_evaluated
        return LugObliqueAllowable(
            angle=degrees,
            not_evaluated=(
                f"the {missing} allowable was not evaluated, so neither interaction ratio "
                f"is a number: {reason}"
            ),
        )
    axial_ratio = load * cos(radians(degrees)) / axial.load
    transverse_ratio = load * sin(radians(degrees)) / transverse.load
    interaction = axial_ratio**_INTERACTION_EXPONENT + transverse_ratio**_INTERACTION_EXPONENT
    return LugObliqueAllowable(
        angle=degrees,
        axial_ratio=axial_ratio,
        transverse_ratio=transverse_ratio,
        interaction=interaction,
        factor_of_safety=1.0 / interaction**_FACTOR_EXPONENT,
    )


def lug_scorecard(
    name: str,
    *,
    demand_load: Quantity,
    allowable: LugAllowable,
    required: float = 1.0,
) -> ScorecardEntry:
    """Screen a load on a lug against one of its AFFDL-TR-69-42 §9 allowables.

    The safety factor is the allowable over ``demand_load``. An allowable that was not
    evaluated is ``NOT_EVALUATED`` carrying its own reason, never a pass, and the detail
    names every mode that was computed so the reader sees what the margin rests on.
    """
    require_finite(required, name="required")
    if not isinstance(allowable, LugAllowable):
        raise _refusal(
            f"allowable must be a LugAllowable from lug_axial_allowable, "
            f"lug_transverse_allowable or lug_bushing_allowable; got {allowable!r}",
            subject="allowable",
            source=_CHART_SOURCE,
        )
    if allowable.load is None:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail=f"not evaluated — {allowable.not_evaluated}",
            reference=allowable.citation,
            needs=(_NEEDS_AN_ALLOWABLE,),
        )
    demand = _magnitude(demand_load, "N", "demand_load", _LOAD_SOURCE)
    entry = ScorecardEntry.from_safety_factor(
        name,
        computed=allowable.load / demand,
        required=required,
        unavailable=(
            "the demand_load is zero, so there is no load to screen; pass the "
            "`demand_load` this lug carries in this direction"
        ),
        needs=(_NEEDS_A_DEMAND_LOAD,),
    )
    modes = "; ".join(str(mode) for mode in allowable.modes)
    return entry.model_copy(
        update={
            "detail": (
                f"{allowable.governing} governs: {allowable.load:.4g} N allowed against a "
                f"demand of {demand:.4g} N ({modes})"
            ),
            "reference": allowable.citation,
            "derivation": Derivation(
                symbolic="FS = P_u / P",
                inputs=(
                    SymbolValue(
                        symbol="P_u",
                        description=f"allowable load, {allowable.governing} governing",
                        value=allowable.load,
                        unit="N",
                    ),
                    SymbolValue(symbol="P", description="applied load", value=demand, unit="N"),
                ),
                result=SymbolValue(
                    symbol="FS",
                    description="safety factor on the governing lug failure",
                    value=allowable.load / demand,
                ),
                citation=allowable.citation,
            ),
        }
    )


def lug_oblique_scorecard(
    name: str,
    *,
    oblique: LugObliqueAllowable,
    required: float = 1.0,
) -> ScorecardEntry:
    """Screen an oblique lug on the NASA TM X-73305 §B2.3.0 interaction factor of safety.

    The factor is the interaction rule's own, 1/(R_a^1.6 + R_tr^1.6)^0.625, so the detail
    reports both ratios beside it — which component is spending the lug's strength is the
    thing a reviewer of an oblique fitting looks at first.
    """
    require_finite(required, name="required")
    if not isinstance(oblique, LugObliqueAllowable):
        raise _refusal(
            f"oblique must be a LugObliqueAllowable from lug_oblique_allowable; got {oblique!r}",
            subject="oblique",
            source=_CHART_SOURCE,
        )
    if oblique.factor_of_safety is None:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail=f"not evaluated — {oblique.not_evaluated}",
            reference=oblique.citation,
            needs=(_NEEDS_AN_ALLOWABLE,),
        )
    entry = ScorecardEntry.from_safety_factor(
        name,
        computed=oblique.factor_of_safety,
        required=required,
        unavailable=(
            "the interaction could not be formed; pass an `oblique` from "
            "lug_oblique_allowable with both allowables evaluated"
        ),
        needs=(_NEEDS_AN_ALLOWABLE,),
    )
    return entry.model_copy(
        update={
            "detail": (
                f"at {oblique.angle:g}° from the lug's axis: R_a {oblique.axial_ratio:.3f}, "
                f"R_tr {oblique.transverse_ratio:.3f}, interaction "
                f"{oblique.interaction:.3f} against 1"
            ),
            "reference": oblique.citation,
            "derivation": Derivation(
                symbolic="FS = 1 / (R_a^1.6 + R_tr^1.6)^0.625",
                inputs=(
                    SymbolValue(
                        symbol="R_a",
                        description="axial component over the axial allowable",
                        value=oblique.axial_ratio,
                    ),
                    SymbolValue(
                        symbol="R_tr",
                        description="transverse component over the transverse allowable",
                        value=oblique.transverse_ratio,
                    ),
                ),
                result=SymbolValue(
                    symbol="FS",
                    description="safety factor from the oblique interaction rule",
                    value=oblique.factor_of_safety,
                ),
                citation=oblique.citation,
            ),
        }
    )
