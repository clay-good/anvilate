"""What a cast-in or post-installed anchor in concrete can take, in tension and shear.

:mod:`anvilate.analysis.anchorage` answers which bolt lifts first and how hard. This
module answers the other half: how much tension the *concrete* will give before a cone of
it pulls out, and how much the anchor will give before it slips out of the hole. The two
together are a screen; either alone is not.

The method is the concrete capacity (CC) method as EOTA publishes it — **ETAG 001,
Annex C, "Design methods for anchorages"** (Edition 1997, amended October 2001, November
2006 and August 2010), design method A, §5.2.2.4 for the cone and §5.2.2.3 for pull-out:

    N⁰_Rk,c = k₁ · √f_ck,cube · h_ef^1.5                                   (5.2a)
    N_Rk,c  = N⁰_Rk,c · (A_c,N / A⁰_c,N) · ψ_s,N · ψ_re,N · ψ_ec,N          (5.2)
    A⁰_c,N  = s_cr,N²,  with s_cr,N = 2·c_cr,N = 3·h_ef                     (5.2b)
    ψ_s,N   = 0.7 + 0.3·c/c_cr,N ≤ 1                                       (5.2c)
    ψ_re,N  = 0.5 + h_ef/200 ≤ 1  (h_ef in mm)                             (5.2d)
    ψ_ec,N  = 1/(1 + 2·e_N/s_cr,N) ≤ 1                                     (5.2e)
    N_Rd    = N_Rk / γ_M                                                    (3.2)

with k₁ = 7.2 in cracked concrete and 10.1 in non-cracked, both for anchors "according to
current experience" (Annex B). The partial factor is γ_Mc = γ_c · γ₂ with γ_c = 1.5 and γ₂
the installation-safety factor of §3.2.2.1 — 1.0, 1.2 or 1.4 in tension by the system's
installation safety class — and §3.2.2.1 says γ_Mp for pull-out may be taken as γ_Mc.

**Why this standard and not ACI 318 Chapter 17.** Chapter 17 is built on the same CCD
model and is the one a US project cites, but its coefficients are paywalled and the freely
readable pages that state them disagree with each other by a factor that looks like a
unit-system mix-up. A coefficient that cannot be cited to the edition it claims is worse
than no screen, so the US route stays out and this one, whose source is published in full
by the body that wrote it, ships. The two are not interchangeable: an anchorage designed
to ACI 318 is not screened by this module, and the scorecard entry says which code
answered.

**What the caller declares and this module does not invent.** s_cr,N, c_cr,N, N_Rk,p and
the partial factors are "given in the relevant ETA" for a real anchor, and the ETA
governs where it differs. The current-experience defaults are used only where nothing is
declared, and a declared ETA value is carried with its own provenance.

Not evaluated, with the reason named, where Annex C's own scope stops:

- concrete outside strength class C20/25 to C50/60 (§1.2);
- loading that is not predominantly static — seismic, impact or fatigue (§1.3);
- an anchor spacing above s_cr,N, where the cones no longer overlap and the group is not
  one anchorage: each anchor is screened on its own instead.

**The shear half**, §5.2.3.3 for pry-out on the far side and §5.2.3.4 for the cone that
breaks out towards a free edge:

    V_Rk,cp  = k · N_Rk,c,  k = 1 for h_ef < 60 mm, k = 2 for h_ef > 60 mm        (5.6)
    V⁰_Rk,c  = k₁ · d_nom^α · h_ef^β · √f_ck,cube · c1^1.5                        (5.7a)
    α        = 0.1 · (l_f/c1)^0.5                                                 (5.7b)
    β        = 0.1 · (d_nom/c1)^0.2                                              (5.7c)
    V_Rk,c   = V⁰_Rk,c · (A_c,V/A⁰_c,V) · ψ_s,V · ψ_h,V · ψ_α,V · ψ_ec,V · ψ_re,V  (5.7)
    A⁰_c,V   = 4.5·c1², a half pyramid 3·c1 wide and 1.5·c1 deep                  (5.7d)
    ψ_s,V    = 0.7 + 0.3·c2/(1.5·c1) ≤ 1                                          (5.7e)
    ψ_h,V    = (1.5·c1/h)^(1/2) ≥ 1                                               (5.7f)
    ψ_α,V    = √(1/((cos α_V)² + (sin α_V/2.5)²)) ≥ 1                             (5.7g)
    ψ_ec,V   = 1/(1 + 2·e_V/(3·c1)) ≤ 1                                           (5.7h)

with k₁ = 1.7 cracked and 2.4 non-cracked, and ψ_re,V = 1.0 / 1.2 / 1.4 by the edge
reinforcement in cracked concrete (§5.2.3.4(g)). **The partial factor is not the tension
one**: §3.2.2.1 gives γ₂ = 1.0 for shear loading whatever the installation safety class,
so γ_Mc in shear is 1.5 flat where in tension it reaches 2.1. Carrying the tension γ_Mc
into a shear check would under-report the resistance by up to 40%.

**Combined tension and shear**, §5.2.4, in the more accurate form (5.9):

    β_N^α + β_V^α ≤ 1,  α = 1.5 for failure modes that are not steel failure      (5.9)

with β_N and β_V "the largest value ... for the different failure modes" — the governing
design resistance in each direction. The conservative (5.8c) sum β_N + β_V ≤ 1.2 is
reported beside it, because that is the form a reviewer will have in hand.

Out of scope, deliberately: splitting (§5.2.2.5 and §5.2.2.6, which turn on ETA minimum
dimensions), steel failure of the anchor itself (§5.2.2.2 and §5.2.3.2, which are bolt
checks — :mod:`anvilate.analysis.anchorage` answers that side), shear with a lever arm
(§5.2.3.2(b)), the narrow-member refinements of §5.2.2.4(f) and §5.2.3.4(i), a group whose
individual shear loads alter direction (§5.2.3.3, where the group check is replaced by the
most unfavourable anchor), and design methods B and C.
"""

from __future__ import annotations

from enum import StrEnum
from math import cos, radians, sin, sqrt
from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from .._models import Named, Provenance, RevalidatedModel
from ..derivation import Derivation, SymbolValue
from ..refusal import RefusalError, Remedy
from ..scorecard import CheckStatus, Need, ScorecardEntry, ValueSource
from ..units import Quantity, render, require_finite

__all__ = [
    "ConcreteCondition",
    "ConcreteAnchorResistance",
    "DeclaredAnchorResistance",
    "EdgeReinforcement",
    "InstallationSafety",
    "AnchorLoading",
    "concrete_anchor_interaction_scorecard",
    "concrete_anchor_scorecard",
    "concrete_cone_tension_resistance",
    "concrete_edge_shear_resistance",
    "critical_spacing",
    "pry_out_shear_resistance",
    "pull_out_tension_resistance",
]

_CLAUSE = "ETAG 001 Annex C §5.2.2.4 (EOTA, 1997 edition with its 2010 amendment)"
_CLAUSE_PULL_OUT = "ETAG 001 Annex C §5.2.2.3 (EOTA, 1997 edition with its 2010 amendment)"
_CLAUSE_PRY_OUT = "ETAG 001 Annex C §5.2.3.3 (EOTA, 1997 edition with its 2010 amendment)"
_CLAUSE_EDGE = "ETAG 001 Annex C §5.2.3.4 (EOTA, 1997 edition with its 2010 amendment)"
_CLAUSE_COMBINED = "ETAG 001 Annex C §5.2.4 (EOTA, 1997 edition with its 2010 amendment)"

_CONCRETE_SOURCE = (
    "the concrete the anchor is set in: its strength class to EN 206 and whether the "
    "anchorage zone is cracked"
)
_GEOMETRY_SOURCE = (
    "the anchor layout on the drawing: effective embedment depth, anchor spacings, and "
    "the distance to each free edge of the member"
)
_ETA_SOURCE = (
    "the anchor's European Technical Assessment: its characteristic pull-out resistance, "
    "critical spacing and edge distance, and its installation safety class"
)
_LOAD_SOURCE = "the tension demand on the anchor or group, from the anchorage statics"
_SHEAR_SOURCE = "the shear demand on the anchor or group, from the anchorage statics"
_ANCHOR_SOURCE = (
    "the anchor itself: its nominal diameter at the concrete surface and the length of it "
    "that bears against the concrete in shear"
)

# §5.2.2.4(a): the initial value, for anchors according to current experience (Annex B).
_K1_CRACKED = 7.2
_K1_NON_CRACKED = 10.1
# §5.2.2.4(b): "For an anchor according to current experience s_cr,N = 2 c_cr,N = 3 h_ef."
_CRITICAL_SPACING_OVER_EMBEDMENT = 3.0
# §5.2.2.4(d): the shell-spalling factor's embedment scale, in mm.
_SHELL_SPALLING_SCALE = 200.0
# §3.2.2.1: the partial safety factor for concrete.
_GAMMA_CONCRETE = 1.5
# §3.2.2.1, under "Shear loading (concrete pry-out failure, concrete edge failure)": γ₂ =
# 1.0, so γ_Mc = γ_c · 1.0 in shear whatever the installation safety class. Carrying the
# tension γ_Mc into a shear check would divide by up to 2.1 instead and under-report the
# resistance by 29%.
_GAMMA_MC_SHEAR = _GAMMA_CONCRETE
# §1.2: normal-weight concrete of at least C20/25 and at most C50/60 to EN 206. The cube
# strength is the second number of the class, so the span is 25 to 60 N/mm².
_MIN_CUBE_STRENGTH = 25.0
_MAX_CUBE_STRENGTH = 60.0
# §5.2.3.4(a): the initial value's coefficient, cracked and non-cracked.
_K1_SHEAR_CRACKED = 1.7
_K1_SHEAR_NON_CRACKED = 2.4
# §5.2.3.4(b) and (5.7d): the half pyramid is 1.5·c1 either side of the anchor and 1.5·c1
# deep into the member, so A⁰_c,V = 3·c1 · 1.5·c1 = 4.5·c1².
_EDGE_CONE_REACH_OVER_C1 = 1.5
# §5.2.3.3 (5.6c) and (5.6d): k steps from 1 to 2 across an embedment of 60 mm.
_PRY_OUT_EMBEDMENT_STEP = 60.0
# §5.2.3.4(a): the exponents of (5.7b) and (5.7c) share this coefficient.
_SHEAR_EXPONENT_COEFFICIENT = 0.1
# §5.2.3.4(e): α_V is capped at 90°, above which only the edge-parallel component acts.
_MAX_LOAD_ANGLE = 90.0
# §5.2.3.4(e): the 2.5 that turns the edge-parallel component into a smaller demand.
_ANGLE_PARALLEL_DIVISOR = 2.5
# §5.2.4: (5.9)'s exponent for failure modes that are not steel failure, and (5.8c)'s sum.
_INTERACTION_EXPONENT = 1.5
_INTERACTION_SUM_LIMIT = 1.2


class _AnchorageCapacityInputError(RefusalError, ValueError):
    """An anchor capacity input that cannot be used without correction."""


def _refusal(message: str, *, subject: str, source: str) -> _AnchorageCapacityInputError:
    return _AnchorageCapacityInputError(
        message, remedies=(Remedy(action="replace", subject=subject, source=source),)
    )


class ConcreteCondition(StrEnum):
    """Whether the anchorage zone is cracked, which sets k₁ in ETAG 001 Annex C (5.2a).

    §1.3 of Annex C: "In general for simplification it is assumed that the concrete is
    cracked; otherwise it shall be shown that the concrete is non-cracked." The default
    everywhere in this module is therefore :attr:`CRACKED`.
    """

    CRACKED = "cracked"
    NON_CRACKED = "non-cracked"

    @property
    def initial_coefficient(self) -> float:
        """k₁ in tension: 7.2 cracked, 10.1 non-cracked (§5.2.2.4(a))."""
        return _K1_CRACKED if self is ConcreteCondition.CRACKED else _K1_NON_CRACKED

    @property
    def shear_coefficient(self) -> float:
        """k₁ in shear: 1.7 cracked, 2.4 non-cracked (§5.2.3.4(a)).

        A different k₁ from :attr:`initial_coefficient`, not a different unit of the same
        one — Equation (5.7a) raises its own powers of d_nom, h_ef and c1.
        """
        if self is ConcreteCondition.CRACKED:
            return _K1_SHEAR_CRACKED
        return _K1_SHEAR_NON_CRACKED


class InstallationSafety(StrEnum):
    """The installation safety class behind γ₂ in tension (ETAG 001 Annex C §3.2.2.1).

    γ₂ is "evaluated from the results of the installation safety tests" and reported in
    the ETA; the three values here are the ones Annex C gives for anchors according to
    current experience, under tension loading.

    **In tension only.** §3.2.2.1 prints γ₂ twice — once for tension loading, where it is
    1.0, 1.2 or 1.4, and once for "Shear loading (concrete pry-out failure, concrete edge
    failure)", where it is simply 1.0. So the installation safety class does not reach a
    shear check at all, and the shear screens here take no ``installation`` argument;
    γ_Mc in shear is :data:`_GAMMA_MC_SHEAR`, which is 1.5 flat.
    """

    HIGH = "high"
    NORMAL = "normal"
    LOW = "low but still acceptable"

    @property
    def gamma_2(self) -> float:
        """γ₂: 1.0 high, 1.2 normal, 1.4 low but still acceptable."""
        return {
            InstallationSafety.HIGH: 1.0,
            InstallationSafety.NORMAL: 1.2,
            InstallationSafety.LOW: 1.4,
        }[self]

    @property
    def gamma_mc(self) -> float:
        """γ_Mc = γ_c · γ₂ in tension, with γ_c = 1.5 (§3.2.2.1)."""
        return _GAMMA_CONCRETE * self.gamma_2


class AnchorLoading(StrEnum):
    """What kind of load the tension is, because ETAG 001 Annex C §1.3 covers only one.

    "The design methods apply to anchors subjected to static or quasi-static loadings and
    not to anchors subjected to impact or seismic loadings or loaded in compression." An
    anchorage under one of the other two is reported not evaluated, naming the clause —
    which matters here, because equipment anchorage is very often seismic.
    """

    STATIC = "predominantly static or quasi-static"
    SEISMIC = "seismic"
    IMPACT = "impact"
    FATIGUE = "fatigue"


class EdgeReinforcement(StrEnum):
    """What reinforcement runs along the edge, which sets ψ_re,V (§5.2.3.4(g)).

    The bonus is for cracked concrete only: Annex C's first line reads "anchorage in
    non-cracked concrete **and** anchorage in cracked concrete without edge reinforcement
    or stirrups", both at 1.0. A non-cracked anchorage therefore gets 1.0 whatever is in
    the edge, and already carries the larger k₁ of 2.4.
    """

    NONE = "none"
    STRAIGHT_BARS = "straight edge reinforcement above Ø12 mm"
    BARS_AND_STIRRUPS = "edge reinforcement with stirrups closer than 100 mm"

    def psi_re_v(self, condition: ConcreteCondition) -> float:
        """ψ_re,V: 1.0, or 1.2 / 1.4 for the two reinforced cases in cracked concrete."""
        if condition is not ConcreteCondition.CRACKED:
            return 1.0
        return {
            EdgeReinforcement.NONE: 1.0,
            EdgeReinforcement.STRAIGHT_BARS: 1.2,
            EdgeReinforcement.BARS_AND_STIRRUPS: 1.4,
        }[self]


def critical_spacing(effective_embedment: Quantity) -> Quantity:
    """s_cr,N = 3·h_ef, where two cones stop overlapping (ETAG 001 Annex C §5.2.2.4(b)).

    The critical edge distance is half of it. Both are ETA values for a real anchor; this
    is the current-experience default, and is what the module uses when nothing is
    declared.
    """
    h_ef = _magnitude(effective_embedment, "mm", "effective_embedment", _GEOMETRY_SOURCE)
    return Quantity(magnitude=_CRITICAL_SPACING_OVER_EMBEDMENT * h_ef, unit="mm")


class DeclaredAnchorResistance(RevalidatedModel):
    """A characteristic resistance read out of an anchor's ETA, with where it came from.

    ETAG 001 Annex C §5.2.2.3 gives no equation for pull-out: "The characteristic
    resistance in case of failure by pull-out, N_Rk,p, is given in the relevant ETA."
    So the value is an input,
    and it is declared the way every other unprintable number in this library is — with
    the document it was read from, so a reviewer can go and check it.
    """

    model_config = ConfigDict(frozen=True)

    value: float = Field(gt=0, allow_inf_nan=False)
    unit: Named = "N"
    anchor: Named
    eta: Named
    source: Provenance = _CLAUSE_PULL_OUT

    @property
    def quantity(self) -> Quantity:
        """The declared resistance as a quantity, in the unit it was declared in."""
        return Quantity(magnitude=self.value, unit=self.unit)

    def __str__(self) -> str:
        return f"{render(self.quantity, pretty=True)} for {self.anchor} ({self.eta}; {self.source})"


class ConcreteAnchorResistance(RevalidatedModel):
    """One concrete failure's resistance, in tension or in shear, or why it was not evaluated.

    ``characteristic`` is N_Rk or V_Rk in N and ``design`` is that over γ_M; ``factors``
    carries every multiplier of ETAG 001 Annex C Equation (5.2) or (5.7) under its own
    symbol, because the reduction a layout costs is what a reviewer of an anchorage reads
    first — a group close to an edge
    can lose more than half its cone to ψ_s,N and the area ratio together.

    ``direction`` says which of the two a value belongs to. The two are screened
    separately, as §5.2.2.1 and §5.2.3.1 each require, and are brought together only by
    :func:`concrete_anchor_interaction_scorecard`; a scorecard handed a mix of the two
    refuses, because the smallest design value across a mixed list is not the governing
    failure of either direction.
    """

    model_config = ConfigDict(frozen=True)

    mode: Named
    direction: Literal["tension", "shear"] = "tension"
    characteristic: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    design: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    partial_factor: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    factors: tuple[tuple[Named, float], ...] = ()
    anchors_loaded: int = Field(default=1, gt=0)
    citation: Provenance = _CLAUSE
    not_evaluated: str = ""

    @property
    def symbol(self) -> str:
        """``N`` or ``V``: the letter Annex C gives this direction's actions and resistances."""
        return "N" if self.direction == "tension" else "V"

    @model_validator(mode="after")
    def _evaluated_or_not(self) -> ConcreteAnchorResistance:
        if self.characteristic is None:
            if not self.not_evaluated.strip():
                raise _refusal(
                    "a resistance with no value must say why it was not evaluated; a "
                    "blank reason reads as a check that ran",
                    subject="not_evaluated",
                    source=_GEOMETRY_SOURCE,
                )
            if self.design is not None:
                raise _refusal(
                    f"there is no characteristic resistance but a design resistance of "
                    f"{self.design:.4g} N; a design value divides a characteristic one",
                    subject="design",
                    source=_GEOMETRY_SOURCE,
                )
            return self
        if self.not_evaluated.strip():
            raise _refusal(
                f"a resistance of {self.characteristic:.4g} N also says it was not "
                f"evaluated ({self.not_evaluated!r}); it is one or the other",
                subject="not_evaluated",
                source=_GEOMETRY_SOURCE,
            )
        if self.design is None or self.partial_factor is None:
            raise _refusal(
                f"a characteristic resistance of {self.characteristic:.4g} N carries the "
                "partial factor it was divided by and the design value that came out; "
                "Equation (3.2) is what a demand is screened against",
                subject="design",
                source=_ETA_SOURCE,
            )
        return self

    @property
    def summary(self) -> str:
        """The one line a scorecard puts beside its siblings: the mode and its design value."""
        if self.design is None:
            return f"{self.mode}: not evaluated"
        return f"{self.mode} {self._design_value}"

    @property
    def _design_value(self) -> str:
        return render(Quantity(magnitude=self.design or 0.0, unit="N"), pretty=True)

    def __str__(self) -> str:
        if self.characteristic is None:
            return f"{self.mode}: not evaluated — {self.not_evaluated}"
        factors = ", ".join(f"{symbol} {value:.3f}" for symbol, value in self.factors)
        over = f" over {self.anchors_loaded} anchors" if self.anchors_loaded > 1 else ""
        characteristic = render(Quantity(magnitude=self.characteristic, unit="N"), pretty=True)
        return (
            f"{self.mode}: {self._design_value} design{over} ({characteristic} "
            f"characteristic / γ_M {self.partial_factor:.2f}"
            f"{'; ' + factors if factors else ''}; {self.citation})"
        )


_DIMENSIONS = {"mm": "[length]", "MPa": "[pressure]", "N": "[force]"}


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


def _optional_magnitude(value: Quantity | None, unit: str, name: str, source: str) -> float | None:
    return None if value is None else _magnitude(value, unit, name, source)


def _demand(value: Quantity, name: str, source: str) -> float:
    """A demand in N, which may be zero, where :func:`_magnitude` refuses a zero.

    An anchorage with no load on it in one direction is an ordinary case — a bracket that
    only hangs, a skid that only slides — and the screen for that direction then has
    nothing to judge rather than a bad input. So zero comes back as zero and the entry
    reports itself not evaluated with the reason; a negative demand is still a refusal,
    since Annex C §1.3 does not cover an anchor loaded in compression.
    """
    if not isinstance(value, Quantity):
        raise _refusal(
            f"{name} must be a [force] quantity in N; got {value!r}", subject=name, source=source
        )
    try:
        magnitude = value.to("N").magnitude
    except Exception as error:
        raise _refusal(
            f"{name} must be a [force] quantity in N; got {value}", subject=name, source=source
        ) from error
    magnitude = require_finite(magnitude, name=name)
    if magnitude < 0:
        raise _refusal(
            f"{name} is {magnitude:.4g} N; a negative demand is a compression on the "
            "anchor, and ETAG 001 Annex C §1.3 does not cover an anchor loaded in "
            "compression — the concrete takes that in bearing, not the anchor",
            subject=name,
            source=source,
        )
    return magnitude


def _angle_degrees(value: Quantity | None, name: str) -> float:
    """α_V in degrees, measured from the perpendicular to the free edge (Figure 4.7b)."""
    if value is None:
        return 0.0
    if not isinstance(value, Quantity):
        raise _refusal(
            f"{name} must be an angle quantity in degrees; got {value!r}",
            subject=name,
            source=_SHEAR_SOURCE,
        )
    try:
        degrees = value.to("deg").magnitude
    except Exception as error:
        raise _refusal(
            f"{name} must be an angle quantity in degrees; got {value}",
            subject=name,
            source=_SHEAR_SOURCE,
        ) from error
    degrees = require_finite(degrees, name=name)
    if degrees < 0:
        raise _refusal(
            f"{name} is {degrees:g}°; α_V is measured from the direction perpendicular to "
            "the free edge and is not signed — mirror the layout rather than the angle",
            subject=name,
            source=_SHEAR_SOURCE,
        )
    return degrees


def _spacings(values: tuple[Quantity, ...] | None, name: str) -> tuple[float, ...]:
    if values is None:
        return ()
    if isinstance(values, Quantity):
        raise _refusal(
            f"{name} must be a tuple of spacings, one per gap between anchor rows in "
            f"that direction; got a single {name[:-1]}",
            subject=name,
            source=_GEOMETRY_SOURCE,
        )
    return tuple(
        _magnitude(value, "mm", f"{name}[{index}]", _GEOMETRY_SOURCE)
        for index, value in enumerate(values)
    )


def _extent(
    spacings: tuple[float, ...],
    edges: tuple[float | None, float | None],
    critical_edge: float,
) -> float:
    """One side of A_c,N: the cone's reach each way, cut short by a free edge.

    An anchor projects c_cr,N of cone either side of itself unless a free edge is nearer,
    in which case the concrete simply stops there (Figure 5.2). The anchors between the
    two outermost ones add their spacings and nothing else, which is what makes a group's
    area less than the sum of its anchors'.
    """
    near, far = edges
    reach_near = critical_edge if near is None else min(near, critical_edge)
    reach_far = critical_edge if far is None else min(far, critical_edge)
    return reach_near + sum(spacings) + reach_far


def concrete_cone_tension_resistance(
    *,
    effective_embedment: Quantity,
    cube_strength: Quantity,
    condition: ConcreteCondition = ConcreteCondition.CRACKED,
    installation: InstallationSafety = InstallationSafety.NORMAL,
    loading: AnchorLoading = AnchorLoading.STATIC,
    spacings_x: tuple[Quantity, ...] | None = None,
    spacings_y: tuple[Quantity, ...] | None = None,
    edges_x: tuple[Quantity | None, Quantity | None] = (None, None),
    edges_y: tuple[Quantity | None, Quantity | None] = (None, None),
    eccentricity: Quantity | None = None,
    reinforcement_spacing: Quantity | None = None,
    reinforcement_diameter: Quantity | None = None,
    critical_spacing_declared: Quantity | None = None,
) -> ConcreteAnchorResistance:
    """The concrete cone resistance in tension, ETAG 001 Annex C Equation (5.2).

    The anchorage is a rectangular arrangement: ``spacings_x`` and ``spacings_y`` are the
    gaps between adjacent anchor rows in the two in-plane directions — empty for a single
    anchor, one spacing for two rows — and ``edges_x`` / ``edges_y`` are the distances to
    the free edges of the member on each side, ``None`` where the member runs on past
    c_cr,N. ``eccentricity`` is e_N, the eccentricity of the resultant tension on the
    tensioned anchors; left out, ψ_ec,N is 1 and the resistance is the group's, which is
    only the whole answer when every tensioned anchor carries the same load.

    The shell-spalling factor ψ_re,N applies unless the declared reinforcement earns the
    exemption of §5.2.2.4(d) — spacing above 150 mm at any diameter, or a diameter under
    10 mm at a spacing above 100 mm. Nothing declared means the reduction applies, which
    is the conservative reading.
    """
    h_ef = _magnitude(effective_embedment, "mm", "effective_embedment", _GEOMETRY_SOURCE)
    f_ck_cube = _magnitude(cube_strength, "MPa", "cube_strength", _CONCRETE_SOURCE)
    for name, value, kind in (
        ("condition", condition, ConcreteCondition),
        ("installation", installation, InstallationSafety),
        ("loading", loading, AnchorLoading),
    ):
        if not isinstance(value, kind):
            raise _refusal(
                f"{name} must be one of {sorted(member.value for member in kind)}; got {value!r}",
                subject=name,
                source=_ETA_SOURCE if name == "installation" else _CONCRETE_SOURCE,
            )
    gaps_x = _spacings(spacings_x, "spacings_x")
    gaps_y = _spacings(spacings_y, "spacings_y")
    s_cr = (
        _CRITICAL_SPACING_OVER_EMBEDMENT * h_ef
        if critical_spacing_declared is None
        else _magnitude(critical_spacing_declared, "mm", "critical_spacing_declared", _ETA_SOURCE)
    )
    c_cr = 0.5 * s_cr
    gamma_mc = installation.gamma_mc
    anchors = (len(gaps_x) + 1) * (len(gaps_y) + 1)

    if loading is not AnchorLoading.STATIC:
        return ConcreteAnchorResistance(
            mode="concrete cone",
            anchors_loaded=anchors,
            not_evaluated=(
                f"the load is {loading.value}, and ETAG 001 Annex C §1.3 applies to "
                "anchors under predominantly static or quasi-static load only; a "
                "seismic, impact or fatigue anchorage needs the provisions written for it"
            ),
        )
    if not _MIN_CUBE_STRENGTH <= f_ck_cube <= _MAX_CUBE_STRENGTH:
        return ConcreteAnchorResistance(
            mode="concrete cone",
            anchors_loaded=anchors,
            not_evaluated=(
                f"f_ck,cube is {f_ck_cube:g} N/mm² and ETAG 001 Annex C §1.2 covers "
                f"normal-weight concrete from C20/25 to C50/60, a cube strength of "
                f"{_MIN_CUBE_STRENGTH:g} to {_MAX_CUBE_STRENGTH:g} N/mm²"
            ),
        )
    for axis, gaps in (("x", gaps_x), ("y", gaps_y)):
        wide = [gap for gap in gaps if gap > s_cr]
        if wide:
            return ConcreteAnchorResistance(
                mode="concrete cone",
                anchors_loaded=anchors,
                not_evaluated=(
                    f"an anchor spacing in {axis} is {max(wide):g} mm, above s_cr,N = "
                    f"{s_cr:g} mm; cones that far apart do not overlap, so this is not "
                    "one anchorage — screen each anchor on its own"
                ),
            )

    initial = condition.initial_coefficient * sqrt(f_ck_cube) * h_ef**1.5
    area_reference = s_cr * s_cr
    area = _extent(gaps_x, _edge_pair(edges_x, "edges_x"), c_cr) * _extent(
        gaps_y, _edge_pair(edges_y, "edges_y"), c_cr
    )
    area_ratio = area / area_reference
    nearest = _nearest_edge(edges_x, edges_y)
    psi_s = 1.0 if nearest is None else min(1.0, 0.7 + 0.3 * nearest / c_cr)
    psi_re = _shell_spalling(h_ef, reinforcement_spacing, reinforcement_diameter)
    psi_ec = _eccentricity_factor(eccentricity, s_cr)
    characteristic = initial * area_ratio * psi_s * psi_re * psi_ec
    return ConcreteAnchorResistance(
        mode="concrete cone",
        characteristic=characteristic,
        design=characteristic / gamma_mc,
        partial_factor=gamma_mc,
        anchors_loaded=anchors,
        factors=(
            ("N⁰_Rk,c [N]", initial),
            ("A_c,N/A⁰_c,N", area_ratio),
            ("ψ_s,N", psi_s),
            ("ψ_re,N", psi_re),
            ("ψ_ec,N", psi_ec),
        ),
    )


def _edge_pair(
    edges: tuple[Quantity | None, Quantity | None], name: str
) -> tuple[float | None, float | None]:
    if isinstance(edges, Quantity) or len(edges) != 2:
        raise _refusal(
            f"{name} must be the two edge distances on that axis, either of them None "
            f"where the member runs on past the critical edge distance; got {edges!r}",
            subject=name,
            source=_GEOMETRY_SOURCE,
        )
    near, far = edges
    return (
        _optional_magnitude(near, "mm", f"{name}[0]", _GEOMETRY_SOURCE),
        _optional_magnitude(far, "mm", f"{name}[1]", _GEOMETRY_SOURCE),
    )


def _nearest_edge(
    edges_x: tuple[Quantity | None, Quantity | None],
    edges_y: tuple[Quantity | None, Quantity | None],
) -> float | None:
    """The smallest declared edge distance, which is the c of Equation (5.2c).

    §5.2.2.4(c) is explicit about which one: "For anchorages with several edge distances
    (e.g. anchorage in a corner of the concrete member or in a narrow member), the
    smallest edge distance, c, shall be inserted in Equation (5.2c)."
    """
    declared = [
        _magnitude(edge, "mm", "edge distance", _GEOMETRY_SOURCE)
        for edge in (*edges_x, *edges_y)
        if edge is not None
    ]
    return min(declared) if declared else None


def _shell_spalling(h_ef: float, spacing: Quantity | None, diameter: Quantity | None) -> float:
    """ψ_re,N of Equation (5.2d), and the §5.2.2.4(d) exemption that waives it."""
    bar_spacing = _optional_magnitude(spacing, "mm", "reinforcement_spacing", _GEOMETRY_SOURCE)
    bar_diameter = _optional_magnitude(diameter, "mm", "reinforcement_diameter", _GEOMETRY_SOURCE)
    if bar_spacing is not None:
        widely_spaced = bar_spacing > 150.0
        small_and_spaced = bar_diameter is not None and bar_diameter < 10.0 and bar_spacing > 100.0
        if widely_spaced or small_and_spaced:
            return 1.0
    return min(1.0, 0.5 + h_ef / _SHELL_SPALLING_SCALE)


def _eccentricity_factor(eccentricity: Quantity | None, s_cr: float) -> float:
    """ψ_ec,N of Equation (5.2e), 1 where the tension is shared evenly."""
    if eccentricity is None:
        return 1.0
    e_n = _magnitude(eccentricity, "mm", "eccentricity", _GEOMETRY_SOURCE)
    return min(1.0, 1.0 / (1.0 + 2.0 * e_n / s_cr))


def pull_out_tension_resistance(
    *,
    declared: DeclaredAnchorResistance,
    installation: InstallationSafety = InstallationSafety.NORMAL,
    anchors_in_tension: int = 1,
) -> ConcreteAnchorResistance:
    """The design pull-out resistance N_Rk,p/γ_Mp, from the ETA's own characteristic value.

    ETAG 001 Annex C §5.2.2.3 prints no equation, so this divides the declared value by γ_Mp, which
    §3.2.2.1 says "the value for γ_Mc may be taken" for. Pull-out is a per-anchor failure,
    so ``anchors_in_tension`` multiplies it up to the group the demand is stated for.
    """
    if not isinstance(declared, DeclaredAnchorResistance):
        raise _refusal(
            "declared must be a DeclaredAnchorResistance — the ETA's characteristic "
            f"pull-out resistance with the document it was read from; got {declared!r}",
            subject="declared",
            source=_ETA_SOURCE,
        )
    if not isinstance(installation, InstallationSafety):
        raise _refusal(
            f"installation must be one of "
            f"{sorted(member.value for member in InstallationSafety)}; got {installation!r}",
            subject="installation",
            source=_ETA_SOURCE,
        )
    if not isinstance(anchors_in_tension, int) or isinstance(anchors_in_tension, bool):
        raise _refusal(
            f"anchors_in_tension must be a whole number of anchors; got {anchors_in_tension!r}",
            subject="anchors_in_tension",
            source=_GEOMETRY_SOURCE,
        )
    if anchors_in_tension < 1:
        raise _refusal(
            f"anchors_in_tension is {anchors_in_tension}; an anchorage in tension has at "
            "least one anchor in it",
            subject="anchors_in_tension",
            source=_GEOMETRY_SOURCE,
        )
    characteristic = (
        _magnitude(
            Quantity(magnitude=declared.value, unit=declared.unit),
            "N",
            "declared.value",
            _ETA_SOURCE,
        )
        * anchors_in_tension
    )
    gamma = installation.gamma_mc
    return ConcreteAnchorResistance(
        mode="pull-out",
        characteristic=characteristic,
        design=characteristic / gamma,
        partial_factor=gamma,
        anchors_loaded=anchors_in_tension,
        factors=(("N_Rk,p per anchor [N]", characteristic / anchors_in_tension),),
        citation=declared.source,
    )


def pry_out_shear_resistance(
    *,
    cone: ConcreteAnchorResistance,
    effective_embedment: Quantity,
    factor_k: float | None = None,
) -> ConcreteAnchorResistance:
    """V_Rk,cp = k · N_Rk,c, the cone that levers out behind the anchor (§5.2.3.3).

    An anchor pushed sideways does not only break the concrete out towards the near edge;
    short and stiff, it rotates and prises a cone out of the *far* side, opposite the
    load (Figure 5.4). Annex C reads that failure straight off the tension cone: the same
    N_Rk,c, multiplied by k.

    ``cone`` is therefore the tension cone resistance from
    :func:`concrete_cone_tension_resistance`, computed — as §5.2.3.3 says — for the single
    anchor or for all the anchors of the group that are loaded in shear, which is not
    always the same set as the anchors in tension. Its *characteristic* value is what is
    multiplied; the tension partial factor it carries is not, because γ₂ is 1.0 in shear
    (§3.2.2.1), so the design value here divides by 1.5 whatever the installation class.

    ``factor_k`` is "to be taken from the relevant ETA". Left out, the current-experience
    values of (5.6c) and (5.6d) are used — k = 1 below 60 mm of embedment and k = 2 above
    it. Annex C writes those two with strict inequalities and prints nothing for an
    embedment of exactly 60 mm, so that one depth comes back not evaluated naming the
    gap: picking either side of it would be inventing a coefficient, and k = 2 is a factor
    of two on the resistance.
    """
    if not isinstance(cone, ConcreteAnchorResistance):
        raise _refusal(
            "cone must be the tension cone resistance from concrete_cone_tension_"
            f"resistance, whose N_Rk,c (5.6) multiplies; got {cone!r}",
            subject="cone",
            source=_GEOMETRY_SOURCE,
        )
    if cone.direction != "tension":
        raise _refusal(
            f"cone is a {cone.direction} resistance for {cone.mode}; Equation (5.6) reads "
            "pry-out off the tension cone N_Rk,c, so it takes the tension one",
            subject="cone",
            source=_GEOMETRY_SOURCE,
        )
    h_ef = _magnitude(effective_embedment, "mm", "effective_embedment", _GEOMETRY_SOURCE)
    if factor_k is not None:
        require_finite(factor_k, name="factor_k")
        if factor_k <= 0:
            raise _refusal(
                f"factor_k is {factor_k:g}; k is the ETA's pry-out factor on N_Rk,c and is "
                "positive — Annex C's own current-experience values are 1 and 2",
                subject="factor_k",
                source=_ETA_SOURCE,
            )
    if cone.characteristic is None:
        return ConcreteAnchorResistance(
            mode="concrete pry-out",
            direction="shear",
            anchors_loaded=cone.anchors_loaded,
            citation=_CLAUSE_PRY_OUT,
            not_evaluated=(
                "Equation (5.6) is k times the tension cone resistance, and that was not "
                f"evaluated: {cone.not_evaluated}"
            ),
        )
    if factor_k is None and h_ef == _PRY_OUT_EMBEDMENT_STEP:
        return ConcreteAnchorResistance(
            mode="concrete pry-out",
            direction="shear",
            anchors_loaded=cone.anchors_loaded,
            citation=_CLAUSE_PRY_OUT,
            not_evaluated=(
                f"h_ef is exactly {_PRY_OUT_EMBEDMENT_STEP:g} mm, and ETAG 001 Annex C "
                "gives k = 1 for h_ef < 60 mm (5.6c) and k = 2 for h_ef > 60 mm (5.6d) "
                "and nothing at 60 mm itself; k is a factor of two on the resistance, so "
                "declare the ETA's own k rather than let this screen pick a side"
            ),
        )
    k = factor_k if factor_k is not None else (1.0 if h_ef < _PRY_OUT_EMBEDMENT_STEP else 2.0)
    characteristic = k * cone.characteristic
    gamma = _GAMMA_MC_SHEAR
    return ConcreteAnchorResistance(
        mode="concrete pry-out",
        direction="shear",
        characteristic=characteristic,
        design=characteristic / gamma,
        partial_factor=gamma,
        anchors_loaded=cone.anchors_loaded,
        citation=_CLAUSE_PRY_OUT,
        factors=(("k", k), ("N_Rk,c [N]", cone.characteristic)),
    )


def concrete_edge_shear_resistance(
    *,
    edge_distance: Quantity,
    nominal_diameter: Quantity,
    load_bearing_length: Quantity,
    effective_embedment: Quantity,
    cube_strength: Quantity,
    condition: ConcreteCondition = ConcreteCondition.CRACKED,
    loading: AnchorLoading = AnchorLoading.STATIC,
    spacings: tuple[Quantity, ...] | None = None,
    edges_parallel: tuple[Quantity | None, Quantity | None] = (None, None),
    member_thickness: Quantity | None = None,
    load_angle: Quantity | None = None,
    eccentricity: Quantity | None = None,
    reinforcement: EdgeReinforcement = EdgeReinforcement.NONE,
) -> ConcreteAnchorResistance:
    """The concrete edge resistance in shear, ETAG 001 Annex C Equation (5.7).

    This is the failure a reviewer of a skid or a bracket at a slab edge looks for first:
    the anchor pushes a half-pyramid of concrete out through the free face, 3·c1 wide and
    1.5·c1 deep, and c1 — the distance from the anchor to that face, measured in the
    direction the load pushes — is raised to the power 1.5. Halving c1 costs about 65% of
    the resistance, which is why moving an anchor inboard is the lever that pays here.

    ``spacings`` are the gaps between adjacent anchors *parallel to the edge*, and
    ``edges_parallel`` the distances c2 to the two member edges parallel to the load, each
    ``None`` where the member runs on past 1.5·c1. ``member_thickness`` is h; declared, it
    cuts the cone's depth and then ψ_h,V (5.7f) gives part of that back, because a thin
    member does not lose resistance in proportion to what the area ratio takes off it.

    ``load_angle`` is α_V, between the shear and the perpendicular to the edge: at 0 the
    load drives straight at the face, and ψ_α,V (5.7g) raises the resistance as the load
    turns to run along it instead. Above 90° Annex C stops computing and reasons about
    the load instead — only the component parallel to the edge acts, and the component
    directed away from the edge "may be neglected" — so this screen reports not evaluated
    rather than silently resolve a demand it was not given.

    §5.2.3.4 opens with a waiver: edge failure "need not be verified for groups with not
    more than 4 anchors when the edge distance in all directions is c > 10 h_ef and c >
    60 d". This screen computes the resistance anyway, which is conservative and strictly
    more use than a waiver — a reviewer gets a number to compare the other failures
    against instead of a sentence saying not to look.
    """
    c1 = _magnitude(edge_distance, "mm", "edge_distance", _GEOMETRY_SOURCE)
    d_nom = _magnitude(nominal_diameter, "mm", "nominal_diameter", _ANCHOR_SOURCE)
    l_f = _magnitude(load_bearing_length, "mm", "load_bearing_length", _ANCHOR_SOURCE)
    h_ef = _magnitude(effective_embedment, "mm", "effective_embedment", _GEOMETRY_SOURCE)
    f_ck_cube = _magnitude(cube_strength, "MPa", "cube_strength", _CONCRETE_SOURCE)
    for name, value, kind, source in (
        ("condition", condition, ConcreteCondition, _CONCRETE_SOURCE),
        ("loading", loading, AnchorLoading, _CONCRETE_SOURCE),
        ("reinforcement", reinforcement, EdgeReinforcement, _GEOMETRY_SOURCE),
    ):
        if not isinstance(value, kind):
            raise _refusal(
                f"{name} must be one of {sorted(member.value for member in kind)}; got {value!r}",
                subject=name,
                source=source,
            )
    gaps = _spacings(spacings, "spacings")
    parallel = _edge_pair(edges_parallel, "edges_parallel")
    thickness = _optional_magnitude(member_thickness, "mm", "member_thickness", _GEOMETRY_SOURCE)
    alpha_v = _angle_degrees(load_angle, "load_angle")
    anchors = len(gaps) + 1
    reach = _EDGE_CONE_REACH_OVER_C1 * c1

    if loading is not AnchorLoading.STATIC:
        return ConcreteAnchorResistance(
            mode="concrete edge",
            direction="shear",
            anchors_loaded=anchors,
            citation=_CLAUSE_EDGE,
            not_evaluated=(
                f"the load is {loading.value}, and ETAG 001 Annex C §1.3 applies to "
                "anchors under predominantly static or quasi-static load only; a "
                "seismic, impact or fatigue anchorage needs the provisions written for it"
            ),
        )
    if not _MIN_CUBE_STRENGTH <= f_ck_cube <= _MAX_CUBE_STRENGTH:
        return ConcreteAnchorResistance(
            mode="concrete edge",
            direction="shear",
            anchors_loaded=anchors,
            citation=_CLAUSE_EDGE,
            not_evaluated=(
                f"f_ck,cube is {f_ck_cube:g} N/mm² and ETAG 001 Annex C §1.2 covers "
                f"normal-weight concrete from C20/25 to C50/60, a cube strength of "
                f"{_MIN_CUBE_STRENGTH:g} to {_MAX_CUBE_STRENGTH:g} N/mm²"
            ),
        )
    if alpha_v > _MAX_LOAD_ANGLE:
        return ConcreteAnchorResistance(
            mode="concrete edge",
            direction="shear",
            anchors_loaded=anchors,
            citation=_CLAUSE_EDGE,
            not_evaluated=(
                f"α_V is {alpha_v:g}° and ETAG 001 Annex C §5.2.3.4(e) caps the angle "
                f"inserted in (5.7g) at {_MAX_LOAD_ANGLE:g}°; past it only the component "
                "of the shear parallel to the edge acts and the component directed away "
                "from the edge may be neglected, which resolves the demand rather than "
                "the resistance — pass the edge-parallel component at α_V = 90° instead"
            ),
        )
    wide = [gap for gap in gaps if gap > 2.0 * reach]
    if wide:
        return ConcreteAnchorResistance(
            mode="concrete edge",
            direction="shear",
            anchors_loaded=anchors,
            citation=_CLAUSE_EDGE,
            not_evaluated=(
                f"an anchor spacing parallel to the edge is {max(wide):g} mm, above the "
                f"3·c1 = {2.0 * reach:g} mm at which ETAG 001 Annex C §5.2.3.4(b) says "
                "the cones stop overlapping; those anchors do not break out one cone, so "
                "screen each on its own"
            ),
        )

    alpha = _SHEAR_EXPONENT_COEFFICIENT * (l_f / c1) ** 0.5
    beta = _SHEAR_EXPONENT_COEFFICIENT * (d_nom / c1) ** 0.2
    initial = condition.shear_coefficient * d_nom**alpha * h_ef**beta * sqrt(f_ck_cube) * c1**1.5
    near, far = parallel
    width = (
        (reach if near is None else min(near, reach))
        + sum(gaps)
        + (reach if far is None else min(far, reach))
    )
    depth = reach if thickness is None else min(thickness, reach)
    area_ratio = (width * depth) / (2.0 * reach * reach)
    declared_parallel = [edge for edge in parallel if edge is not None]
    psi_s = 1.0 if not declared_parallel else min(1.0, 0.7 + 0.3 * min(declared_parallel) / reach)
    psi_h = 1.0 if thickness is None else max(1.0, (reach / thickness) ** 0.5)
    radians_v = radians(alpha_v)
    psi_alpha = max(
        1.0,
        sqrt(1.0 / (cos(radians_v) ** 2 + (sin(radians_v) / _ANGLE_PARALLEL_DIVISOR) ** 2)),
    )
    psi_ec = _eccentricity_factor(eccentricity, 2.0 * reach)
    psi_re = reinforcement.psi_re_v(condition)
    characteristic = initial * area_ratio * psi_s * psi_h * psi_alpha * psi_ec * psi_re
    gamma = _GAMMA_MC_SHEAR
    return ConcreteAnchorResistance(
        mode="concrete edge",
        direction="shear",
        characteristic=characteristic,
        design=characteristic / gamma,
        partial_factor=gamma,
        anchors_loaded=anchors,
        citation=_CLAUSE_EDGE,
        factors=(
            ("V⁰_Rk,c [N]", initial),
            ("α", alpha),
            ("β", beta),
            ("A_c,V/A⁰_c,V", area_ratio),
            ("ψ_s,V", psi_s),
            ("ψ_h,V", psi_h),
            ("ψ_α,V", psi_alpha),
            ("ψ_ec,V", psi_ec),
            ("ψ_re,V", psi_re),
        ),
    )


#: The catalogued failure mode each resistance answers, keyed on the ``mode`` the four
#: resistance functions set. A total map, held both ways by
#: `test_every_resistance_this_module_builds_names_a_catalogued_failure_mode`: a mode
#: string with no entry here would raise at the one place that has to decide, and an entry
#: no function produces would be a mode this module claims to screen and does not.
_CATALOGUED_MODES = {
    "concrete cone": "a cone of concrete breaking out around an anchor in tension",
    "pull-out": "an anchor pulling out of the hole it is set in",
    "concrete pry-out": "a cone of concrete prised out behind an anchor in shear",
    "concrete edge": "concrete breaking out through the free edge an anchor is pushed at",
}


def _addressed(resistances: tuple[ConcreteAnchorResistance, ...]) -> tuple[str, ...]:
    """The catalogued modes a card over these resistances speaks for, in their order."""
    return tuple(dict.fromkeys(_CATALOGUED_MODES[item.mode] for item in resistances))


_NEEDS_A_RESISTANCE = Need(
    declaration="resistances",
    takes=(
        "the concrete resistances for one load direction — from "
        "concrete_cone_tension_resistance and pull_out_tension_resistance in tension, or "
        "pry_out_shear_resistance and concrete_edge_shear_resistance in shear"
    ),
    sources=(ValueSource.USER,),
)
_NEEDS_A_DEMAND = Need(
    declaration="demand",
    takes=(
        "the load this anchorage carries in the direction being screened, from "
        "anchor_pattern_demand or frame_anchor_demand, over the same anchors the "
        "resistance is stated for"
    ),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)
_NEEDS_BOTH_DIRECTIONS = Need(
    declaration="tension and shear",
    takes=(
        "both directions' resistances and both demands; Equation (5.9) is an interaction "
        "and has no answer from one of them"
    ),
    sources=(ValueSource.USER,),
)


def _checked_resistances(
    resistances: tuple[ConcreteAnchorResistance, ...], name: str
) -> tuple[str, tuple[ConcreteAnchorResistance, ...]]:
    """Validate a list of resistances and return the one direction they all belong to."""
    if not isinstance(resistances, (tuple, list)) or not resistances:
        raise _refusal(
            f"{name} must be a non-empty tuple of ConcreteAnchorResistance, one per "
            f"concrete failure screened; got {resistances!r}",
            subject=name,
            source=_ETA_SOURCE,
        )
    for index, resistance in enumerate(resistances):
        if not isinstance(resistance, ConcreteAnchorResistance):
            raise _refusal(
                f"{name}[{index}] must be a ConcreteAnchorResistance from one of this "
                "module's four resistance functions; "
                f"got {resistance!r}",
                subject=name,
                source=_ETA_SOURCE,
            )
    directions = {resistance.direction for resistance in resistances}
    if len(directions) > 1:
        modes = ", ".join(f"{item.mode} ({item.direction})" for item in resistances)
        raise _refusal(
            f"{name} mixes load directions — {modes}. ETAG 001 Annex C §5.2.2.1 and "
            "§5.2.3.1 screen tension and shear separately, and the smallest design value "
            "across a mixed list is the governing failure of neither; screen each "
            "direction, then combine them with concrete_anchor_interaction_scorecard",
            subject=name,
            source=_ETA_SOURCE,
        )
    return directions.pop(), tuple(resistances)


def _governing(
    resistances: tuple[ConcreteAnchorResistance, ...],
) -> ConcreteAnchorResistance | None:
    """The smallest design resistance, or ``None`` while any candidate has no number."""
    if any(item.characteristic is None for item in resistances):
        return None
    return min(resistances, key=lambda item: item.design or 0.0)


def concrete_anchor_scorecard(
    name: str,
    *,
    demand: Quantity,
    resistances: tuple[ConcreteAnchorResistance, ...],
    required: float = 1.0,
) -> ScorecardEntry:
    """Screen one direction's demand against every ETAG 001 Annex C concrete failure in it.

    Hand it the tension resistances with the tension demand, or the shear resistances with
    the shear demand; a mixed list is refused. The smallest design resistance governs, as
    Annex C §3.1 requires of each failure mode in turn,
    and the detail names all of them so a reader sees how close the second was. A single
    resistance that was not evaluated makes the whole entry ``NOT_EVALUATED``: the
    governing failure cannot be known while one candidate has no number, and a screen that
    quietly dropped the unevaluated one would report the wrong mode as governing.
    """
    require_finite(required, name="required")
    direction, checked = _checked_resistances(resistances, "resistances")
    source = _LOAD_SOURCE if direction == "tension" else _SHEAR_SOURCE
    unevaluated = [item for item in checked if item.characteristic is None]
    if unevaluated:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail="not evaluated — "
            + "; ".join(f"{item.mode}: {item.not_evaluated}" for item in unevaluated),
            reference=unevaluated[0].citation,
            needs=(_NEEDS_A_RESISTANCE,),
            addresses=_addressed(checked),
        )
    governing = min(checked, key=lambda item: item.design or 0.0)
    symbol = governing.symbol
    load = _demand(demand, "demand", source)
    if load == 0.0:
        return ScorecardEntry.from_safety_factor(
            name,
            computed=None,
            required=required,
            unavailable=(
                f"the {direction} demand is zero, so there is no {direction} to screen; "
                f"pass the {direction} this anchorage carries, or leave this failure out"
            ),
            needs=(_NEEDS_A_DEMAND,),
        )
    entry = ScorecardEntry.from_safety_factor(
        name,
        computed=(governing.design or 0.0) / load,
        required=required,
        needs=(_NEEDS_A_DEMAND,),
    )
    modes = ", ".join(item.summary for item in checked)
    return entry.model_copy(
        update={
            "detail": (
                f"{governing.mode} governs: "
                f"{render(Quantity(magnitude=governing.design, unit='N'), pretty=True)} "
                f"design resistance against a {direction} demand of "
                f"{render(Quantity(magnitude=load, unit='N'), pretty=True)} ({modes})"
            ),
            "reference": governing.citation,
            "addresses": _addressed(checked),
            "derivation": Derivation(
                symbolic=f"FS = {symbol}_Rd / {symbol}_Sd",
                inputs=(
                    SymbolValue(
                        symbol=f"{symbol}_Rd",
                        description=f"design resistance, {governing.mode} governing",
                        value=governing.design,
                        unit="N",
                    ),
                    SymbolValue(
                        symbol=f"{symbol}_Sd",
                        description=f"{direction} demand on the anchorage",
                        value=load,
                        unit="N",
                    ),
                ),
                result=SymbolValue(
                    symbol="FS",
                    description=f"safety factor on the governing concrete {direction} failure",
                    value=(governing.design or 0.0) / load,
                ),
                citation=governing.citation,
            ),
        }
    )


def concrete_anchor_interaction_scorecard(
    name: str,
    *,
    tension: tuple[ConcreteAnchorResistance, ...],
    shear: tuple[ConcreteAnchorResistance, ...],
    tension_demand: Quantity,
    shear_demand: Quantity,
    required: float = 1.0,
) -> ScorecardEntry:
    """Screen combined tension and shear, ETAG 001 Annex C Equation (5.9).

    An anchorage that passes both directions on their own can still fail on the two
    together, and §5.2.4 is the clause that says so. It is written twice: (5.8a) to (5.8c)
    as β_N ≤ 1, β_V ≤ 1 and β_N + β_V ≤ 1.2, which Annex C itself calls conservative, and
    then (5.9) as β_N^α + β_V^α ≤ 1 for "more accurate results". The exponent is 2.0 only
    where both design resistances are governed by *steel* failure; every concrete failure
    this module screens takes α = 1.5, which is what is used here. The detail reports the
    (5.8c) sum beside it, since that is the form most reviewers will have in hand.

    β_N and β_V are each taken against the governing — smallest — design resistance in
    that direction, which is what §5.2.4 means by "the largest value of β_N and β_V for
    the different failure modes". The safety factor is the multiple of *both* demands at
    once that brings (5.9) to equality, so it is read the same way as every other factor
    on the card: 1.6 means the anchorage takes 60% more of the load it is actually under,
    proportions kept.
    """
    require_finite(required, name="required")
    tension_direction, tension_checked = _checked_resistances(tension, "tension")
    shear_direction, shear_checked = _checked_resistances(shear, "shear")
    for label, got, wanted in (
        ("tension", tension_direction, "tension"),
        ("shear", shear_direction, "shear"),
    ):
        if got != wanted:
            raise _refusal(
                f"{label} holds {got} resistances; Equation (5.9) needs each direction's "
                "own failures, so pass the tension ones as tension and the shear ones as "
                "shear",
                subject=label,
                source=_ETA_SOURCE,
            )
    governing_tension = _governing(tension_checked)
    governing_shear = _governing(shear_checked)
    if governing_tension is None or governing_shear is None:
        missing = [
            item for item in (*tension_checked, *shear_checked) if item.characteristic is None
        ]
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail="not evaluated — "
            + "; ".join(f"{item.mode}: {item.not_evaluated}" for item in missing),
            reference=_CLAUSE_COMBINED,
            needs=(_NEEDS_BOTH_DIRECTIONS,),
            addresses=_addressed((*tension_checked, *shear_checked)),
        )
    tension_load = _demand(tension_demand, "tension_demand", _LOAD_SOURCE)
    shear_load = _demand(shear_demand, "shear_demand", _SHEAR_SOURCE)
    beta_n = tension_load / (governing_tension.design or 1.0)
    beta_v = shear_load / (governing_shear.design or 1.0)
    interaction = beta_n**_INTERACTION_EXPONENT + beta_v**_INTERACTION_EXPONENT
    if interaction == 0.0:
        return ScorecardEntry.from_safety_factor(
            name,
            computed=None,
            required=required,
            unavailable=(
                "both the tension and the shear demand are zero, so there is no oblique "
                "load to resolve; Equation (5.9) needs at least one of them"
            ),
            needs=(_NEEDS_BOTH_DIRECTIONS,),
        )
    computed = interaction ** (-1.0 / _INTERACTION_EXPONENT)
    entry = ScorecardEntry.from_safety_factor(
        name, computed=computed, required=required, needs=(_NEEDS_BOTH_DIRECTIONS,)
    )
    return entry.model_copy(
        update={
            "detail": (
                f"β_N {beta_n:.3f} against {governing_tension.summary}, β_V {beta_v:.3f} "
                f"against {governing_shear.summary}; (5.9) sum "
                f"{interaction:.3f} of 1 at α {_INTERACTION_EXPONENT:g}, and the "
                f"conservative (5.8c) sum β_N + β_V is {beta_n + beta_v:.3f} of "
                f"{_INTERACTION_SUM_LIMIT:g}"
            ),
            "reference": _CLAUSE_COMBINED,
            # Both directions' governing failures: the interaction is the one check that
            # speaks for the pair of them, and a reader of the coverage report should find
            # it under each.
            "addresses": _addressed((governing_tension, governing_shear)),
            "derivation": Derivation(
                symbolic="FS = (β_N^α + β_V^α)^(-1/α)",
                inputs=(
                    SymbolValue(
                        symbol="β_N",
                        description="tension demand over the governing tension resistance",
                        value=beta_n,
                    ),
                    SymbolValue(
                        symbol="β_V",
                        description="shear demand over the governing shear resistance",
                        value=beta_v,
                    ),
                    SymbolValue(
                        symbol="α",
                        description="interaction exponent, 1.5 for failure modes other than steel",
                        value=_INTERACTION_EXPONENT,
                    ),
                ),
                result=SymbolValue(
                    symbol="FS",
                    description="multiple of both demands at once that brings (5.9) to equality",
                    value=computed,
                ),
                citation=_CLAUSE_COMBINED,
            ),
        }
    )
