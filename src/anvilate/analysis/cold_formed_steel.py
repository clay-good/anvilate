"""AISI cold-formed steel: the effective width of a thin compression element.

A thin cold-formed element does not carry uniform stress up to yield — it buckles
locally well before, and the middle of the element sheds load to the stiffer edges.
The AISI S100 effective-width method (Winter's formula) captures this by replacing
the full flat width with a reduced *effective* width that carries the edge stress
uniformly. That reduction is the defining calculation of cold-formed design: a wide,
thin flange can be barely half effective, and its section properties must be
recomputed on the effective section, not the gross one.

Anvilate evaluates the Winter formula from the element geometry and the applied
edge stress; the yield strength and modulus are the caller's material inputs. The
plate-buckling coefficient k is caller-supplied (4.0 for a stiffened element, 0.43
for an unstiffened one, or a computed value for an edge- or intermediately-stiffened
element).
"""

from __future__ import annotations

from enum import StrEnum
from math import sqrt

from pydantic import BaseModel, ConfigDict, model_validator

from .._models import Named, Provenance, RevalidatedModel
from ..derivation import Derivation, SymbolValue
from ..refusal import RefusalError, Remedy
from ..scorecard import CheckStatus, Need, ScorecardEntry, ValueSource
from ..units import Quantity, require_finite

_CFS_GEOMETRY_SOURCE = "the cold-formed section drawing or verified profile measurement"
_PREQUALIFIED_SOURCE = "AISI S100 §1.1.1.1, the prequalified geometry limits"
_CFS_MATERIAL_SOURCE = "the mill certificate or approved cold-formed steel properties"
_CFS_BUCKLING_SOURCE = "the finite-strip analysis report, including software, version, and model"
_CFS_CODE_SOURCE = "the governing AISI S100 edition and selected member conditions"
_CFS_YIELD_SOURCE = "the approved gross-section yield calculation"
_CFS_STRENGTH_SOURCE = "the completed DSM strength calculation and buckling evidence"
_CFS_PLATE_SOURCE = "the section drawing, governing stress result, and material certificate"


class _ColdFormedSteelInputError(RefusalError, ValueError):
    """Invalid cold-formed-steel input with a machine-readable repair."""


def _cfs_refusal(message: str, *, subject: str, source: str) -> _ColdFormedSteelInputError:
    return _ColdFormedSteelInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


__all__ = [
    "aisi_plate_slenderness",
    "aisi_effective_width",
    "DSMLimitState",
    "ElasticBuckling",
    "DSMStrength",
    "dsm_compression_strength",
    "dsm_flexural_strength",
    "dsm_scorecard",
    "PREQUALIFIED_LIPPED_CHANNEL",
    "PrequalifiedLimits",
]

# AISI S100 slenderness limit below which an element is fully effective, and the
# coefficient of Winter's slenderness expression.
_AISI_SLENDERNESS_LIMIT = 0.673
_AISI_WINTER_COEFFICIENT = 1.052


def aisi_plate_slenderness(
    *,
    flat_width: Quantity,
    thickness: Quantity,
    stress: Quantity,
    elastic_modulus: Quantity,
    plate_buckling_coefficient: float = 4.0,
) -> float:
    """The AISI S100 plate slenderness λ = (1.052/√k)·(w/t)·√(f/E).

    The dimensionless slenderness that decides whether a compression element is fully
    effective: ``flat_width`` w and ``thickness`` t are the element's flat dimensions,
    ``stress`` f the applied edge (compression) stress, ``elastic_modulus`` E the
    steel's modulus, and ``plate_buckling_coefficient`` k the element's buckling
    coefficient (4.0 stiffened, 0.43 unstiffened). At λ ≤ 0.673 the element is fully
    effective; above it, it sheds load. Returns the dimensionless λ.
    """
    require_finite(elastic_modulus, name="elastic_modulus")
    require_finite(flat_width, name="flat_width")
    require_finite(stress, name="stress")
    require_finite(thickness, name="thickness")
    require_finite(plate_buckling_coefficient, name="plate_buckling_coefficient")
    if not isinstance(flat_width, Quantity):
        raise _cfs_refusal(
            f"flat_width must be a [length] quantity; got {flat_width!r}",
            subject="flat_width",
            source=_CFS_GEOMETRY_SOURCE,
        )
    if not flat_width.has_dimension("[length]"):
        raise _cfs_refusal(
            f"flat_width must be a [length] quantity; got {flat_width}",
            subject="flat_width",
            source=_CFS_GEOMETRY_SOURCE,
        )
    if not isinstance(thickness, Quantity):
        raise _cfs_refusal(
            f"thickness must be a [length] quantity; got {thickness!r}",
            subject="thickness",
            source=_CFS_GEOMETRY_SOURCE,
        )
    if not thickness.has_dimension("[length]"):
        raise _cfs_refusal(
            f"thickness must be a [length] quantity; got {thickness}",
            subject="thickness",
            source=_CFS_GEOMETRY_SOURCE,
        )
    if not isinstance(stress, Quantity):
        raise _cfs_refusal(
            f"stress must be a [pressure] quantity; got {stress!r}",
            subject="stress",
            source=_CFS_PLATE_SOURCE,
        )
    if not stress.has_dimension("[pressure]"):
        raise _cfs_refusal(
            f"stress must be a [pressure] quantity; got {stress}",
            subject="stress",
            source=_CFS_PLATE_SOURCE,
        )
    if not isinstance(elastic_modulus, Quantity):
        raise _cfs_refusal(
            f"elastic_modulus must be a [pressure] quantity; got {elastic_modulus!r}",
            subject="elastic_modulus",
            source=_CFS_MATERIAL_SOURCE,
        )
    if not elastic_modulus.has_dimension("[pressure]"):
        raise _cfs_refusal(
            f"elastic_modulus must be a [pressure] quantity; got {elastic_modulus}",
            subject="elastic_modulus",
            source=_CFS_MATERIAL_SOURCE,
        )
    w = flat_width.to("mm").magnitude
    t = thickness.to("mm").magnitude
    f = stress.to("MPa").magnitude
    e = elastic_modulus.to("MPa").magnitude
    if w <= 0 or t <= 0 or f <= 0 or e <= 0:
        raise _cfs_refusal(
            "flat_width, thickness, stress, and elastic_modulus must be positive",
            subject="flat_width, thickness, stress, and elastic_modulus",
            source=_CFS_PLATE_SOURCE,
        )
    if plate_buckling_coefficient <= 0:
        raise _cfs_refusal(
            f"plate_buckling_coefficient must be positive; got {plate_buckling_coefficient}",
            subject="plate_buckling_coefficient",
            source=_CFS_CODE_SOURCE,
        )
    return (_AISI_WINTER_COEFFICIENT / sqrt(plate_buckling_coefficient)) * (w / t) * sqrt(f / e)


def aisi_effective_width(
    *,
    flat_width: Quantity,
    thickness: Quantity,
    stress: Quantity,
    elastic_modulus: Quantity,
    plate_buckling_coefficient: float = 4.0,
) -> Quantity:
    """The AISI S100 effective width b of a compression element (Winter's formula).

    Below the slenderness limit (:func:`aisi_plate_slenderness` λ ≤ 0.673) the element
    is fully effective and b = w. Above it, the reduction factor ρ = (1 − 0.22/λ)/λ
    gives the effective width b = ρ·w — the width that, carrying the edge stress
    uniformly, matches the real post-buckling capacity. Recompute the section's area
    and modulus on the effective section. Arguments are as in
    :func:`aisi_plate_slenderness`. Returns the effective width in mm.
    """
    require_finite(elastic_modulus, name="elastic_modulus")
    require_finite(flat_width, name="flat_width")
    require_finite(stress, name="stress")
    require_finite(thickness, name="thickness")
    require_finite(plate_buckling_coefficient, name="plate_buckling_coefficient")
    lam = aisi_plate_slenderness(
        flat_width=flat_width,
        thickness=thickness,
        stress=stress,
        elastic_modulus=elastic_modulus,
        plate_buckling_coefficient=plate_buckling_coefficient,
    )
    w = flat_width.to("mm").magnitude
    if lam <= _AISI_SLENDERNESS_LIMIT:
        return Quantity(magnitude=w, unit="mm")  # fully effective
    rho = (1.0 - 0.22 / lam) / lam
    return Quantity(magnitude=rho * w, unit="mm")


# --- Direct Strength Method (AISI S100 Appendix 1) -------------------------
#
# The effective-width method above reduces each element and rebuilds the section. The
# Direct Strength Method takes the opposite route: it works from the *whole section's*
# elastic buckling loads — local, distortional and global — and maps each to a strength
# with its own empirical curve. It needs no effective section at all, which is why it is
# the method for shapes the effective-width rules do not cover.
#
# The price is that the elastic buckling loads are not closed-form for a real cold-formed
# shape: they come from a finite-strip or finite-element analysis (CUFSM and its kin).
# Anvilate does not compute them and does not guess them. They are caller-supplied,
# provenance-tagged, and a screen without them reports NOT_EVALUATED.

# AISI S100 Appendix 1 curve constants, per limit state.
_DSM_GLOBAL_SLENDERNESS_SPLIT = 1.5  # lambda_c at which the column curve changes branch
_DSM_LOCAL_SLENDERNESS_LIMIT = 0.776  # below this, local buckling does not reduce
_DSM_LOCAL_EXPONENT = 0.4
_DSM_LOCAL_COEFFICIENT = 0.15
_DSM_DIST_COMPRESSION_LIMIT = 0.561
_DSM_DIST_COMPRESSION_EXPONENT = 0.6
_DSM_DIST_COMPRESSION_COEFFICIENT = 0.25
_DSM_DIST_FLEXURE_LIMIT = 0.673
_DSM_DIST_FLEXURE_EXPONENT = 0.5
_DSM_DIST_FLEXURE_COEFFICIENT = 0.22
# The lateral-torsional branch points of the flexural global curve, in M_cre/M_y.
_DSM_FLEXURE_ELASTIC_LIMIT = 0.56
_DSM_FLEXURE_PLASTIC_LIMIT = 2.78

_CLAUSE_DSM = "AISI S100 Appendix 1 (Direct Strength Method)"


class DSMLimitState(StrEnum):
    """Which of the three DSM buckling modes governs a member's strength.

    The point of reporting it is that the repair differs by mode and the modes respond to
    opposite changes: a local failure is fixed by thicker material or a narrower flat, a
    distortional one by a better lip or an intermediate stiffener, and a global one by
    bracing or a shorter unbraced length. A bare capacity cannot tell them apart.
    """

    LOCAL = "local"
    DISTORTIONAL = "distortional"
    GLOBAL = "global"


class ElasticBuckling(RevalidatedModel):
    """The elastic buckling loads a DSM check runs on, and where they came from.

    ``local``, ``distortional`` and ``global_`` are the elastic critical loads (for a
    compression check) or moments (for a flexural check) of the whole section in each
    mode. They are **not** computed here: for a real cold-formed shape they come from a
    finite-strip analysis (CUFSM and its kin), and inventing them would be the worst kind
    of silent green — a plausible capacity resting on a buckling load nobody ran.

    ``source`` records where they came from, so the report cites the analysis rather than
    presenting the numbers as Anvilate's own. ``distortional`` may be ``None`` for a
    section with no distortional mode (an unlipped angle, a round tube); that is a
    declaration, not a default, and it removes the mode from the governing set rather
    than treating it as infinitely strong by accident.
    """

    model_config = ConfigDict(frozen=True)

    local: Quantity
    global_: Quantity
    source: Provenance
    distortional: Quantity | None = None

    @model_validator(mode="after")
    def _well_formed(self) -> ElasticBuckling:
        for value, name in (
            (self.local, "local"),
            (self.global_, "global_"),
            (self.distortional, "distortional"),
        ):
            if value is None:
                continue
            # The DSM nominal is the minimum of three modes, and `min()` drops a NaN rather
            # than propagating it: a non-finite distortional load left the nominal reported
            # as LOCAL-governed with the distortional mode simply gone from the envelope.
            # With one mode unknown there is no minimum.
            require_finite(value, name=f"{name} elastic buckling value")
            if value.magnitude <= 0:
                raise _cfs_refusal(
                    f"{name} elastic buckling value must be positive; got {value}",
                    subject=f"{name} elastic buckling value",
                    source=_CFS_BUCKLING_SOURCE,
                )
        if not self.source.strip():
            raise _cfs_refusal(
                "source must record where the elastic buckling values came from — the "
                "finite-strip run, the software and version, or the reference",
                subject="source",
                source=_CFS_BUCKLING_SOURCE,
            )
        return self


class DSMStrength(BaseModel):
    """A DSM result: the strength in each mode, and which one governs.

    ``global_strength``, ``local_strength`` and ``distortional_strength`` are the nominal
    strengths the three DSM curves give (``distortional_strength`` is ``None`` when the
    section declares no distortional mode). ``nominal`` is the smallest of them and
    ``governing`` names which — the number and the reason, together, because they call
    for different repairs.
    """

    model_config = ConfigDict(frozen=True)

    global_strength: Quantity
    local_strength: Quantity
    nominal: Quantity
    governing: DSMLimitState
    distortional_strength: Quantity | None = None
    # The governing mode's curve, and only its curve. Three modes are computed and one
    # decides the answer; rendering all three would put two calculations in front of a
    # reviewer that changed nothing, and rendering a fixed one would sometimes render the
    # mode that lost. Each DSM curve is piecewise, so this is the branch that ran too.
    governing_formula: str
    governing_inputs: tuple[SymbolValue, ...]

    def derivation(self, citation: str) -> Derivation:
        """The governing curve as a worked calculation, under the caller's clause."""
        return Derivation(
            symbolic=self.governing_formula,
            inputs=self.governing_inputs,
            result=SymbolValue(
                symbol=self.governing_formula.partition(" =")[0],
                description=f"nominal strength, {self.governing.value} buckling governing",
                value=self.nominal,
            ),
            citation=citation,
        )

    def __str__(self) -> str:
        return f"DSM nominal {self.nominal} governed by {self.governing.value} buckling"


class PrequalifiedLimits(RevalidatedModel):
    """A geometry range over which the DSM curves are calibrated (AISI S100 §1.1.1.1).

    DSM's empirical curves were fitted to tested sections, and the standard lists the
    geometry each was fitted over. A section outside those limits is not forbidden — it is
    outside the calibration, and AISI requires a more conservative resistance factor for
    it. :meth:`check` returns the ratios that fall outside, so a screen can say which
    dimension took the section out rather than reporting an unqualified pass.
    """

    model_config = ConfigDict(frozen=True)

    name: Named
    web_flat_to_thickness_max: float
    flange_flat_to_thickness_max: float
    lip_flat_to_thickness_max: float
    web_to_flange_ratio_max: float
    lip_to_flange_ratio_range: tuple[float, float]

    @model_validator(mode="after")
    def _limits_a_section_can_be_held_to(self) -> PrequalifiedLimits:
        # Every comparison in `check` is `ratio > limit`, which is False against NaN: a NaN
        # limit read every section as inside the calibration.
        for name in ("web_flat_to_thickness_max", "flange_flat_to_thickness_max",
                     "lip_flat_to_thickness_max", "web_to_flange_ratio_max"):  # fmt: skip
            limit = require_finite(getattr(self, name), name=name)
            if limit <= 0:
                raise _cfs_refusal(f"{name} is a positive ratio; got {limit:g}", subject=name,
                                   source=_PREQUALIFIED_SOURCE)  # fmt: skip
        low, high = (require_finite(v, name="lip_to_flange_ratio_range")
                     for v in self.lip_to_flange_ratio_range)  # fmt: skip
        if not 0 <= low < high:
            raise _cfs_refusal(f"lip_to_flange_ratio_range runs from a low bound of zero or "
                               f"more up to a higher one; got ({low:g}, {high:g})",
                               subject="lip_to_flange_ratio_range",
                               source=_PREQUALIFIED_SOURCE)  # fmt: skip
        return self

    def check(
        self,
        *,
        web_flat_to_thickness: float,
        flange_flat_to_thickness: float,
        lip_flat_to_thickness: float,
        web_to_flange: float,
        lip_to_flange: float,
    ) -> tuple[str, ...]:
        """The prequalification limits this geometry falls outside, named. Empty = inside.

        Each ratio is a section's own geometry, so it is finite and zero or more; anything
        else is refused rather than compared, because a NaN compares false with every
        limit and would read as inside.
        """
        ratios = {
            "web_flat_to_thickness": web_flat_to_thickness,
            "flange_flat_to_thickness": flange_flat_to_thickness,
            "lip_flat_to_thickness": lip_flat_to_thickness,
            "web_to_flange": web_to_flange,
            "lip_to_flange": lip_to_flange,
        }
        for name, ratio in ratios.items():
            if require_finite(ratio, name=name) < 0:
                raise _cfs_refusal(f"{name} is a ratio of a section's dimensions, zero or "
                                   f"more; got {ratio:g}", subject=name,
                                   source=_CFS_GEOMETRY_SOURCE)  # fmt: skip
        outside: list[str] = []
        for value, limit, label in (
            (web_flat_to_thickness, self.web_flat_to_thickness_max, "web h/t"),
            (flange_flat_to_thickness, self.flange_flat_to_thickness_max, "flange b/t"),
            (lip_flat_to_thickness, self.lip_flat_to_thickness_max, "lip d/t"),
            (web_to_flange, self.web_to_flange_ratio_max, "web/flange h/b"),
        ):
            if value > limit:
                outside.append(f"{label} = {value:.4g} exceeds {limit:.4g}")
        low, high = self.lip_to_flange_ratio_range
        if not low <= lip_to_flange <= high:
            outside.append(f"lip/flange d/b = {lip_to_flange:.4g} outside [{low:.4g}, {high:.4g}]")
        return tuple(outside)


# AISI S100 §1.1.1.1 prequalified geometry for a lipped channel in compression.
PREQUALIFIED_LIPPED_CHANNEL = PrequalifiedLimits(
    name="lipped channel (AISI S100 §1.1.1.1, compression)",
    web_flat_to_thickness_max=472.0,
    flange_flat_to_thickness_max=159.0,
    lip_flat_to_thickness_max=33.0,
    web_to_flange_ratio_max=10.0,
    lip_to_flange_ratio_range=(0.14, 0.87),
)


def _dsm_global_compression(yield_load: float, elastic_global: float) -> float:
    """AISI S100 Eq. 1.2.1-2/3: the column curve, P_ne, from P_y and P_cre."""
    lambda_c = sqrt(yield_load / elastic_global)
    if lambda_c <= _DSM_GLOBAL_SLENDERNESS_SPLIT:
        return 0.658 ** (lambda_c**2) * yield_load
    return (0.877 / lambda_c**2) * yield_load


def _dsm_reduced(anchor: float, elastic: float, limit: float, coeff: float, expo: float) -> float:
    """The shared DSM reduction shape: below ``limit`` slenderness nothing is lost, above
    it the strength falls as [1 − coeff·(P_cr/P_anchor)^expo]·(P_cr/P_anchor)^expo·P_anchor."""
    slenderness = sqrt(anchor / elastic)
    if slenderness <= limit:
        return anchor
    ratio = (elastic / anchor) ** expo
    return (1.0 - coeff * ratio) * ratio * anchor


def _number(value: float) -> str:
    """A curve constant as the standard prints it: 0.15, not 0.15000000000000002."""
    return f"{value:g}"


def _reduction_work(
    *,
    result_symbol: str,
    anchor_symbol: str,
    anchor_description: str,
    anchor: float,
    elastic_symbol: str,
    elastic_description: str,
    elastic: float,
    limit: float,
    coeff: float,
    expo: float,
    unit: str,
) -> tuple[str, tuple[SymbolValue, ...]]:
    """The shared DSM reduction curve written out, for whichever branch ran.

    Below the slenderness limit the mode takes nothing off, and the honest line says so —
    the strength IS the anchor. Rendering the reduced expression there would show a
    reviewer arithmetic the check did not perform, and the coefficient would not be the
    one in front of them.

    That branch is, as it happens, never the one a report shows: this is only called for
    the mode that GOVERNS, an unreduced local curve returns P_ne exactly and ties with the
    global mode, and an unreduced distortional curve returns the anchor P_y, which is at
    least P_ne for every λ_c. It is written anyway rather than assumed away — the
    alternative is a helper that silently renders the wrong branch if the tie-break or the
    curve constants ever move — and `tests/test_dsm_formulas.py` sweeps for its
    reachability rather than restating the argument.
    """
    slenderness = sqrt(anchor / elastic)
    anchor_value = SymbolValue(
        symbol=anchor_symbol,
        description=anchor_description,
        value=Quantity(magnitude=anchor, unit=unit),
    )
    if slenderness <= limit:
        return (
            f"{result_symbol} = {anchor_symbol}",
            (
                SymbolValue(
                    symbol=anchor_symbol,
                    description=(
                        f"{anchor_description} — slenderness λ = {slenderness:.3g} is at or "
                        f"below the {_number(limit)} limit, so this mode takes nothing off"
                    ),
                    value=anchor_value.value,
                ),
            ),
        )
    ratio = f"({elastic_symbol}/{anchor_symbol})^{_number(expo)}"
    return (
        f"{result_symbol} = (1 − {_number(coeff)}·{ratio})·{ratio}·{anchor_symbol}",
        (
            SymbolValue(
                symbol=elastic_symbol,
                description=elastic_description,
                value=Quantity(magnitude=elastic, unit=unit),
            ),
            anchor_value,
        ),
    )


def _global_compression_work(
    yield_load: float, elastic_global: float
) -> tuple[str, tuple[SymbolValue, ...]]:
    """The column curve for whichever of its two branches ran, with λ_c declared.

    λ_c is an input rather than a number folded into the coefficient: it is what decides
    the branch, and a reviewer checking this against AISI reads the slenderness first.
    """
    lambda_c = sqrt(yield_load / elastic_global)
    slenderness = SymbolValue(
        symbol="λ_c",
        description="column slenderness √(P_y/P_cre)",
        value=lambda_c,
    )
    squash = SymbolValue(
        symbol="P_y",
        description="squash load, A_g·F_y on the gross section",
        value=Quantity(magnitude=yield_load, unit="kN"),
    )
    if lambda_c <= _DSM_GLOBAL_SLENDERNESS_SPLIT:
        return "P_ne = 0.658^(λ_c²)·P_y", (slenderness, squash)
    return "P_ne = (0.877/λ_c²)·P_y", (slenderness, squash)


def _global_flexure_work(
    yield_moment: float, elastic_global: float
) -> tuple[str, tuple[SymbolValue, ...]]:
    """The lateral-torsional curve for whichever of its three branches ran.

    Written in M_cre/M_y rather than through a slenderness, which is how AISI writes it,
    and the branch points are stated in the gloss so a reviewer can see which of the three
    the member fell in without recomputing the ratio.
    """
    ratio = elastic_global / yield_moment
    yield_symbol = SymbolValue(
        symbol="M_y",
        description=f"yield moment S_f·F_y — M_cre/M_y = {ratio:.3g} here",
        value=Quantity(magnitude=yield_moment, unit="kN*m"),
    )
    elastic_symbol = SymbolValue(
        symbol="M_cre",
        description="elastic lateral-torsional buckling moment, from the finite-strip analysis",
        value=Quantity(magnitude=elastic_global, unit="kN*m"),
    )
    if elastic_global < _DSM_FLEXURE_ELASTIC_LIMIT * yield_moment:
        return "M_ne = M_cre", (elastic_symbol,)
    if elastic_global > _DSM_FLEXURE_PLASTIC_LIMIT * yield_moment:
        return "M_ne = M_y", (yield_symbol,)
    return (
        "M_ne = (10/9)·M_y·(1 − 10·M_y/(36·M_cre))",
        (yield_symbol, elastic_symbol),
    )


def _governing(candidates: dict[DSMLimitState, float]) -> tuple[DSMLimitState, float]:
    state = min(candidates, key=lambda k: candidates[k])
    return state, candidates[state]


def dsm_compression_strength(
    *, yield_load: Quantity, elastic_buckling: ElasticBuckling
) -> DSMStrength:
    """The DSM nominal compressive strength of a cold-formed member (AISI S100 §1.2.1).

    Three curves, three modes, and the smallest governs:

    * **Global** — λ_c = √(P_y/P_cre); P_ne = 0.658^(λ_c²)·P_y up to λ_c = 1.5, then
      (0.877/λ_c²)·P_y. The familiar column curve.
    * **Local** — λ_l = √(P_ne/P_crl); no reduction below λ_l = 0.776, then
      [1 − 0.15·(P_crl/P_ne)^0.4]·(P_crl/P_ne)^0.4·P_ne. Note it is anchored on **P_ne**,
      not P_y: local buckling interacts with the global mode, so a long column's local
      strength is measured against the load global buckling already left it.
    * **Distortional** — λ_d = √(P_y/P_crd); no reduction below λ_d = 0.561, then
      [1 − 0.25·(P_crd/P_y)^0.6]·(P_crd/P_y)^0.6·P_y. Anchored on **P_y**, because the
      distortional mode does *not* interact with the global one.

    ``yield_load`` P_y = A_g·F_y, and ``elastic_buckling`` carries P_crl, P_crd and P_cre
    with their provenance. Returns a :class:`DSMStrength` naming the governing mode, since
    local, distortional and global failures call for different repairs.
    """
    if not isinstance(yield_load, Quantity):
        raise _cfs_refusal(
            f"yield_load must be a [force] quantity; got {yield_load!r}",
            subject="yield_load",
            source=_CFS_YIELD_SOURCE,
        )
    if not yield_load.has_dimension("[force]"):
        raise _cfs_refusal(
            f"yield_load must be a [force] quantity; got {yield_load}",
            subject="yield_load",
            source=_CFS_YIELD_SOURCE,
        )
    for value, name in (
        (elastic_buckling.local, "local"),
        (elastic_buckling.global_, "global_"),
        (elastic_buckling.distortional, "distortional"),
    ):
        if value is not None and not value.has_dimension("[force]"):
            raise _cfs_refusal(
                f"a compression check needs {name} as a [force] quantity; got {value}. "
                f"(A moment belongs to dsm_flexural_strength.)",
                subject=f"{name} elastic buckling load",
                source=_CFS_BUCKLING_SOURCE,
            )
    py = yield_load.to("kN").magnitude
    if py <= 0:
        raise _cfs_refusal(
            f"yield_load must be positive; got {yield_load}",
            subject="yield_load",
            source=_CFS_YIELD_SOURCE,
        )
    p_ne = _dsm_global_compression(py, elastic_buckling.global_.to("kN").magnitude)
    p_nl = _dsm_reduced(
        p_ne,
        elastic_buckling.local.to("kN").magnitude,
        _DSM_LOCAL_SLENDERNESS_LIMIT,
        _DSM_LOCAL_COEFFICIENT,
        _DSM_LOCAL_EXPONENT,
    )
    candidates = {DSMLimitState.GLOBAL: p_ne, DSMLimitState.LOCAL: p_nl}
    p_nd = None
    if elastic_buckling.distortional is not None:
        p_nd = _dsm_reduced(
            py,
            elastic_buckling.distortional.to("kN").magnitude,
            _DSM_DIST_COMPRESSION_LIMIT,
            _DSM_DIST_COMPRESSION_COEFFICIENT,
            _DSM_DIST_COMPRESSION_EXPONENT,
        )
        candidates[DSMLimitState.DISTORTIONAL] = p_nd
    state, nominal = _governing(candidates)
    p_cre = elastic_buckling.global_.to("kN").magnitude
    if state is DSMLimitState.GLOBAL:
        formula, inputs = _global_compression_work(py, p_cre)
    elif state is DSMLimitState.LOCAL:
        formula, inputs = _reduction_work(
            result_symbol="P_nl",
            anchor_symbol="P_ne",
            anchor_description=(
                "global (flexural-torsional) strength, which the local curve is anchored "
                "on because the two modes interact"
            ),
            anchor=p_ne,
            elastic_symbol="P_crl",
            elastic_description="elastic local buckling load, from the finite-strip analysis",
            elastic=elastic_buckling.local.to("kN").magnitude,
            limit=_DSM_LOCAL_SLENDERNESS_LIMIT,
            coeff=_DSM_LOCAL_COEFFICIENT,
            expo=_DSM_LOCAL_EXPONENT,
            unit="kN",
        )
    else:
        formula, inputs = _reduction_work(
            result_symbol="P_nd",
            anchor_symbol="P_y",
            anchor_description=(
                "squash load, which the distortional curve is anchored on because that mode "
                "does not interact with the global one"
            ),
            anchor=py,
            elastic_symbol="P_crd",
            elastic_description=(
                "elastic distortional buckling load, from the finite-strip analysis"
            ),
            elastic=elastic_buckling.distortional.to("kN").magnitude,
            limit=_DSM_DIST_COMPRESSION_LIMIT,
            coeff=_DSM_DIST_COMPRESSION_COEFFICIENT,
            expo=_DSM_DIST_COMPRESSION_EXPONENT,
            unit="kN",
        )
    return DSMStrength(
        global_strength=Quantity(magnitude=p_ne, unit="kN"),
        local_strength=Quantity(magnitude=p_nl, unit="kN"),
        distortional_strength=None if p_nd is None else Quantity(magnitude=p_nd, unit="kN"),
        nominal=Quantity(magnitude=nominal, unit="kN"),
        governing=state,
        governing_formula=formula,
        governing_inputs=inputs,
    )


def dsm_flexural_strength(
    *, yield_moment: Quantity, elastic_buckling: ElasticBuckling
) -> DSMStrength:
    """The DSM nominal flexural strength of a cold-formed member (AISI S100 §1.2.2).

    The same three-mode structure as :func:`dsm_compression_strength`, with the global
    curve replaced by the lateral-torsional one, which is written in M_cre/M_y directly
    rather than through a slenderness:

    * **Global** — M_ne = M_cre below M_cre = 0.56·M_y (fully elastic LTB); M_ne = M_y
      above M_cre = 2.78·M_y (LTB does not govern); and between them the inelastic
      transition M_ne = (10/9)·M_y·(1 − 10·M_y/(36·M_cre)).
    * **Local** — anchored on M_ne, limit 0.776, the same 0.15/0.4 curve as compression.
    * **Distortional** — anchored on M_y, limit 0.673, with its own 0.22/0.5 curve. Note
      the constants differ from the compression distortional curve; they are separate
      fits, not one curve reused.

    ``yield_moment`` M_y = S_f·F_y on the gross section, and ``elastic_buckling`` carries
    M_crl, M_crd and M_cre. Returns a :class:`DSMStrength` naming the governing mode.
    """
    if not isinstance(yield_moment, Quantity):
        raise _cfs_refusal(
            f"yield_moment must be a [force] * [length] quantity; got {yield_moment!r}",
            subject="yield_moment",
            source=_CFS_YIELD_SOURCE,
        )
    if not yield_moment.has_dimension("[force] * [length]"):
        raise _cfs_refusal(
            f"yield_moment must be a moment quantity; got {yield_moment}",
            subject="yield_moment",
            source=_CFS_YIELD_SOURCE,
        )
    for value, name in (
        (elastic_buckling.local, "local"),
        (elastic_buckling.global_, "global_"),
        (elastic_buckling.distortional, "distortional"),
    ):
        if value is not None and not value.has_dimension("[force] * [length]"):
            raise _cfs_refusal(
                f"a flexural check needs {name} as a moment quantity; got {value}. "
                f"(A force belongs to dsm_compression_strength.)",
                subject=f"{name} elastic buckling moment",
                source=_CFS_BUCKLING_SOURCE,
            )
    my = yield_moment.to("kN*m").magnitude
    if my <= 0:
        raise _cfs_refusal(
            f"yield_moment must be positive; got {yield_moment}",
            subject="yield_moment",
            source=_CFS_YIELD_SOURCE,
        )
    m_cre = elastic_buckling.global_.to("kN*m").magnitude
    if m_cre < _DSM_FLEXURE_ELASTIC_LIMIT * my:
        m_ne = m_cre
    elif m_cre > _DSM_FLEXURE_PLASTIC_LIMIT * my:
        m_ne = my
    else:
        m_ne = (10.0 / 9.0) * my * (1.0 - 10.0 * my / (36.0 * m_cre))
    m_nl = _dsm_reduced(
        m_ne,
        elastic_buckling.local.to("kN*m").magnitude,
        _DSM_LOCAL_SLENDERNESS_LIMIT,
        _DSM_LOCAL_COEFFICIENT,
        _DSM_LOCAL_EXPONENT,
    )
    candidates = {DSMLimitState.GLOBAL: m_ne, DSMLimitState.LOCAL: m_nl}
    m_nd = None
    if elastic_buckling.distortional is not None:
        m_nd = _dsm_reduced(
            my,
            elastic_buckling.distortional.to("kN*m").magnitude,
            _DSM_DIST_FLEXURE_LIMIT,
            _DSM_DIST_FLEXURE_COEFFICIENT,
            _DSM_DIST_FLEXURE_EXPONENT,
        )
        candidates[DSMLimitState.DISTORTIONAL] = m_nd
    state, nominal = _governing(candidates)
    if state is DSMLimitState.GLOBAL:
        formula, inputs = _global_flexure_work(my, m_cre)
    elif state is DSMLimitState.LOCAL:
        formula, inputs = _reduction_work(
            result_symbol="M_nl",
            anchor_symbol="M_ne",
            anchor_description=(
                "lateral-torsional strength, which the local curve is anchored on because "
                "the two modes interact"
            ),
            anchor=m_ne,
            elastic_symbol="M_crl",
            elastic_description="elastic local buckling moment, from the finite-strip analysis",
            elastic=elastic_buckling.local.to("kN*m").magnitude,
            limit=_DSM_LOCAL_SLENDERNESS_LIMIT,
            coeff=_DSM_LOCAL_COEFFICIENT,
            expo=_DSM_LOCAL_EXPONENT,
            unit="kN*m",
        )
    else:
        formula, inputs = _reduction_work(
            result_symbol="M_nd",
            anchor_symbol="M_y",
            anchor_description=(
                "yield moment, which the distortional curve is anchored on because that mode "
                "does not interact with the lateral-torsional one"
            ),
            anchor=my,
            elastic_symbol="M_crd",
            elastic_description=(
                "elastic distortional buckling moment, from the finite-strip analysis"
            ),
            elastic=elastic_buckling.distortional.to("kN*m").magnitude,
            limit=_DSM_DIST_FLEXURE_LIMIT,
            coeff=_DSM_DIST_FLEXURE_COEFFICIENT,
            expo=_DSM_DIST_FLEXURE_EXPONENT,
            unit="kN*m",
        )
    return DSMStrength(
        global_strength=Quantity(magnitude=m_ne, unit="kN*m"),
        local_strength=Quantity(magnitude=m_nl, unit="kN*m"),
        distortional_strength=None if m_nd is None else Quantity(magnitude=m_nd, unit="kN*m"),
        nominal=Quantity(magnitude=nominal, unit="kN*m"),
        governing=state,
        governing_formula=formula,
        governing_inputs=inputs,
    )


# What the DSM screen was waiting on, for the report in `anvilate.needs`.
_NEEDS_A_DSM_STRENGTH = Need(
    declaration="strength",
    takes=(
        "the DSM strength from dsm_compression_strength or dsm_flexural_strength, fed a "
        "finite-strip elastic buckling analysis (from_pycufsm reads one)"
    ),
    sources=(ValueSource.USER,),
)


def dsm_scorecard(
    name: str,
    *,
    demand: Quantity,
    strength: DSMStrength | None,
    required: float = 1.0,
    outside_prequalified: tuple[str, ...] = (),
) -> ScorecardEntry:
    """Screen a demand against a DSM nominal strength → a :class:`ScorecardEntry`.

    The safety factor is the nominal strength over the ``demand``, judged against
    ``required``. The detail names the governing buckling mode, because that is what says
    which way to move the section — thicker material for a local failure, a better lip for
    a distortional one, bracing for a global one.

    ``strength`` of ``None`` — no elastic buckling analysis supplied — is
    ``NOT_EVALUATED``, never a silent pass: DSM cannot be run without those numbers, and
    Anvilate will not invent them.

    ``outside_prequalified`` is whatever :meth:`PrequalifiedLimits.check` returned. A
    section outside the calibrated geometry is **not** failed — AISI permits it with a
    more conservative resistance factor — but it cannot be reported as a plain pass
    either, so it is surfaced in the detail and the entry is downgraded to
    ``NOT_EVALUATED`` when it would otherwise have passed.
    """
    require_finite(required, name="required")
    if strength is not None and not isinstance(strength, DSMStrength):
        raise _cfs_refusal(
            f"strength must be a DSMStrength; got {strength!r}",
            subject="strength",
            source=_CFS_STRENGTH_SOURCE,
        )
    if strength is None:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                "not evaluated — no elastic buckling analysis supplied. DSM runs on the "
                "section's local, distortional and global elastic buckling values, which "
                "come from a finite-strip analysis, not from this library."
            ),
            needs=(_NEEDS_A_DSM_STRENGTH,),
            reference=_CLAUSE_DSM,
        )
    demand_value = abs(demand.to(strength.nominal.unit).magnitude)
    computed = None if demand_value == 0 else strength.nominal.magnitude / demand_value
    entry = ScorecardEntry.from_safety_factor(name, computed=computed, required=required)
    detail = (
        f"{strength.governing.value} buckling governs: nominal {strength.nominal.magnitude:.3g} "
        f"{strength.nominal.unit} against a demand of {demand_value:.3g} {strength.nominal.unit}"
    )
    if outside_prequalified:
        detail = (
            f"outside the AISI S100 §1.1.1.1 prequalified geometry "
            f"({'; '.join(outside_prequalified)}) — the DSM curves are not calibrated here "
            f"and a more conservative resistance factor is required. {detail}"
        )
        if entry.status is CheckStatus.PASS:
            return entry.model_copy(
                update={
                    "status": CheckStatus.NOT_EVALUATED,
                    "detail": detail,
                    "reference": _CLAUSE_DSM,
                    "safety_factor": None,
                }
            )
    return entry.model_copy(
        update={
            "detail": detail,
            "reference": _CLAUSE_DSM,
            "derivation": strength.derivation(_CLAUSE_DSM),
        }
    )
