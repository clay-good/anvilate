"""What a cast-in or post-installed anchor in concrete can take in tension.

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

Out of scope, deliberately: shear (concrete edge and pry-out failure, §5.2.3), splitting
(§5.2.2.5 and §5.2.2.6, which turn on ETA minimum dimensions), combined tension and
shear (§5.2.4), steel failure of the anchor itself (§5.2.2.2, which is a bolt check), the
narrow-member refinement of §5.2.2.4(f), and design methods B and C.
"""

from __future__ import annotations

from enum import StrEnum
from math import sqrt

from pydantic import ConfigDict, Field, model_validator

from .._models import Named, Provenance, RevalidatedModel
from ..derivation import Derivation, SymbolValue
from ..refusal import RefusalError, Remedy
from ..scorecard import CheckStatus, Need, ScorecardEntry, ValueSource
from ..units import Quantity, render, require_finite

__all__ = [
    "ConcreteCondition",
    "ConcreteTensionResistance",
    "DeclaredAnchorResistance",
    "InstallationSafety",
    "TensionLoading",
    "concrete_anchor_tension_scorecard",
    "concrete_cone_tension_resistance",
    "critical_spacing",
    "pull_out_tension_resistance",
]

_CLAUSE = "ETAG 001 Annex C §5.2.2.4 (EOTA, 1997 edition with its 2010 amendment)"
_CLAUSE_PULL_OUT = "ETAG 001 Annex C §5.2.2.3 (EOTA, 1997 edition with its 2010 amendment)"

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

# §5.2.2.4(a): the initial value, for anchors according to current experience (Annex B).
_K1_CRACKED = 7.2
_K1_NON_CRACKED = 10.1
# §5.2.2.4(b): "For an anchor according to current experience s_cr,N = 2 c_cr,N = 3 h_ef."
_CRITICAL_SPACING_OVER_EMBEDMENT = 3.0
# §5.2.2.4(d): the shell-spalling factor's embedment scale, in mm.
_SHELL_SPALLING_SCALE = 200.0
# §3.2.2.1: the partial safety factor for concrete.
_GAMMA_CONCRETE = 1.5
# §1.2: normal-weight concrete of at least C20/25 and at most C50/60 to EN 206. The cube
# strength is the second number of the class, so the span is 25 to 60 N/mm².
_MIN_CUBE_STRENGTH = 25.0
_MAX_CUBE_STRENGTH = 60.0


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
        """k₁: 7.2 cracked, 10.1 non-cracked (§5.2.2.4(a))."""
        return _K1_CRACKED if self is ConcreteCondition.CRACKED else _K1_NON_CRACKED


class InstallationSafety(StrEnum):
    """The installation safety class behind γ₂ in tension (ETAG 001 Annex C §3.2.2.1).

    γ₂ is "evaluated from the results of the installation safety tests" and reported in
    the ETA; the three values here are the ones Annex C gives for anchors according to
    current experience, under tension loading.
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
        """γ_Mc = γ_c · γ₂, with γ_c = 1.5 (§3.2.2.1)."""
        return _GAMMA_CONCRETE * self.gamma_2


class TensionLoading(StrEnum):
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


class ConcreteTensionResistance(RevalidatedModel):
    """One concrete tension failure's resistance, or why it was not evaluated.

    ``characteristic`` is N_Rk in N and ``design`` is N_Rk/γ_M; ``factors`` carries every
    multiplier of ETAG 001 Annex C Equation (5.2) under its own symbol, because the
    reduction a layout costs is what a reviewer of an anchorage reads first — a group
    close to an edge
    can lose more than half its cone to ψ_s,N and the area ratio together.
    """

    model_config = ConfigDict(frozen=True)

    mode: Named
    characteristic: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    design: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    partial_factor: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    factors: tuple[tuple[Named, float], ...] = ()
    anchors_in_tension: int = Field(default=1, gt=0)
    citation: Provenance = _CLAUSE
    not_evaluated: str = ""

    @model_validator(mode="after")
    def _evaluated_or_not(self) -> ConcreteTensionResistance:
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
        over = f" over {self.anchors_in_tension} anchors" if self.anchors_in_tension > 1 else ""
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
    loading: TensionLoading = TensionLoading.STATIC,
    spacings_x: tuple[Quantity, ...] | None = None,
    spacings_y: tuple[Quantity, ...] | None = None,
    edges_x: tuple[Quantity | None, Quantity | None] = (None, None),
    edges_y: tuple[Quantity | None, Quantity | None] = (None, None),
    eccentricity: Quantity | None = None,
    reinforcement_spacing: Quantity | None = None,
    reinforcement_diameter: Quantity | None = None,
    critical_spacing_declared: Quantity | None = None,
) -> ConcreteTensionResistance:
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
        ("loading", loading, TensionLoading),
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

    if loading is not TensionLoading.STATIC:
        return ConcreteTensionResistance(
            mode="concrete cone",
            anchors_in_tension=anchors,
            not_evaluated=(
                f"the load is {loading.value}, and ETAG 001 Annex C §1.3 applies to "
                "anchors under predominantly static or quasi-static load only; a "
                "seismic, impact or fatigue anchorage needs the provisions written for it"
            ),
        )
    if not _MIN_CUBE_STRENGTH <= f_ck_cube <= _MAX_CUBE_STRENGTH:
        return ConcreteTensionResistance(
            mode="concrete cone",
            anchors_in_tension=anchors,
            not_evaluated=(
                f"f_ck,cube is {f_ck_cube:g} N/mm² and ETAG 001 Annex C §1.2 covers "
                f"normal-weight concrete from C20/25 to C50/60, a cube strength of "
                f"{_MIN_CUBE_STRENGTH:g} to {_MAX_CUBE_STRENGTH:g} N/mm²"
            ),
        )
    for axis, gaps in (("x", gaps_x), ("y", gaps_y)):
        wide = [gap for gap in gaps if gap > s_cr]
        if wide:
            return ConcreteTensionResistance(
                mode="concrete cone",
                anchors_in_tension=anchors,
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
    return ConcreteTensionResistance(
        mode="concrete cone",
        characteristic=characteristic,
        design=characteristic / gamma_mc,
        partial_factor=gamma_mc,
        anchors_in_tension=anchors,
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
) -> ConcreteTensionResistance:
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
    return ConcreteTensionResistance(
        mode="pull-out",
        characteristic=characteristic,
        design=characteristic / gamma,
        partial_factor=gamma,
        anchors_in_tension=anchors_in_tension,
        factors=(("N_Rk,p per anchor [N]", characteristic / anchors_in_tension),),
        citation=declared.source,
    )


_NEEDS_A_RESISTANCE = Need(
    declaration="resistances",
    takes=(
        "the concrete tension resistances from concrete_cone_tension_resistance and "
        "pull_out_tension_resistance, the second needing the anchor's ETA value"
    ),
    sources=(ValueSource.USER,),
)
_NEEDS_A_DEMAND = Need(
    declaration="demand",
    takes=(
        "the tension this anchorage carries, from anchor_pattern_demand or "
        "frame_anchor_demand, over the same anchors the resistance is stated for"
    ),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)


def concrete_anchor_tension_scorecard(
    name: str,
    *,
    demand: Quantity,
    resistances: tuple[ConcreteTensionResistance, ...],
    required: float = 1.0,
) -> ScorecardEntry:
    """Screen a tension demand against every ETAG 001 Annex C concrete tension failure.

    The smallest design resistance governs, as Annex C §3.1 requires of each failure mode in turn,
    and the detail names all of them so a reader sees how close the second was. A single
    resistance that was not evaluated makes the whole entry ``NOT_EVALUATED``: the
    governing failure cannot be known while one candidate has no number, and a screen that
    quietly dropped the unevaluated one would report the wrong mode as governing.
    """
    require_finite(required, name="required")
    if not isinstance(resistances, (tuple, list)) or not resistances:
        raise _refusal(
            "resistances must be a non-empty tuple of ConcreteTensionResistance, one per "
            f"concrete failure screened; got {resistances!r}",
            subject="resistances",
            source=_ETA_SOURCE,
        )
    for index, resistance in enumerate(resistances):
        if not isinstance(resistance, ConcreteTensionResistance):
            raise _refusal(
                f"resistances[{index}] must be a ConcreteTensionResistance from "
                f"concrete_cone_tension_resistance or pull_out_tension_resistance; "
                f"got {resistance!r}",
                subject="resistances",
                source=_ETA_SOURCE,
            )
    unevaluated = [item for item in resistances if item.characteristic is None]
    if unevaluated:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail="not evaluated — "
            + "; ".join(f"{item.mode}: {item.not_evaluated}" for item in unevaluated),
            reference=unevaluated[0].citation,
            needs=(_NEEDS_A_RESISTANCE,),
        )
    governing = min(resistances, key=lambda item: item.design or 0.0)
    load = _magnitude(demand, "N", "demand", _LOAD_SOURCE)
    entry = ScorecardEntry.from_safety_factor(
        name,
        computed=(governing.design or 0.0) / load,
        required=required,
        unavailable=(
            "the demand is zero, so there is no tension to screen; pass the tension this "
            "anchorage carries"
        ),
        needs=(_NEEDS_A_DEMAND,),
    )
    modes = ", ".join(item.summary for item in resistances)
    return entry.model_copy(
        update={
            "detail": (
                f"{governing.mode} governs: "
                f"{render(Quantity(magnitude=governing.design, unit='N'), pretty=True)} "
                f"design resistance against a demand of "
                f"{render(Quantity(magnitude=load, unit='N'), pretty=True)} ({modes})"
            ),
            "reference": governing.citation,
            "derivation": Derivation(
                symbolic="FS = N_Rd / N_Sd",
                inputs=(
                    SymbolValue(
                        symbol="N_Rd",
                        description=f"design resistance, {governing.mode} governing",
                        value=governing.design,
                        unit="N",
                    ),
                    SymbolValue(
                        symbol="N_Sd",
                        description="tension demand on the anchorage",
                        value=load,
                        unit="N",
                    ),
                ),
                result=SymbolValue(
                    symbol="FS",
                    description="safety factor on the governing concrete tension failure",
                    value=(governing.design or 0.0) / load,
                ),
                citation=governing.citation,
            ),
        }
    )
