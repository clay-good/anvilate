"""The geotechnical discipline pack: declare a footing, get a bearing scorecard.

The geotechnical pack serves the foundation engineer's shallow-footing check the way
:mod:`anvilate.packs.structural` serves AISC members and :mod:`anvilate.packs.industrial` serves
flat covers. A :class:`ShallowFooting` declares a footing's plan size, embedment, applied load, and
the supporting soil; :func:`screen_shallow_footing` builds the full Terzaghi bearing capacity —
corrected by the Vesić shape and depth factors for the real (rectangular, embedded) footing — and
screens it against the applied bearing pressure with a global factor of safety. "No silent green"
carries through: the entry is ``NOT_EVALUATED`` if the capacity cannot be found, and it cites the
theory it implements. Bearing capacity is a screening estimate from classical soil mechanics, not a
building-code check — the geotechnical engineer of record owns the design.
"""

from __future__ import annotations

from math import cos, radians, sin, tan

from pydantic import ConfigDict, model_validator

from ..analysis import (
    bearing_capacity_factors,
    bearing_depth_factors,
    bearing_shape_factors,
    infinite_slope_factor_of_safety,
    pile_allowable_capacity,
    pile_end_bearing_capacity,
    pile_skin_friction_capacity,
    rankine_lateral_thrust,
    retaining_wall_overturning_factor,
    retaining_wall_sliding_factor,
    terzaghi_bearing_capacity,
)
from ..derivation import Derivation, SymbolValue
from ..refusal import RefusalError, Remedy
from ..scorecard import (
    AppliedFactor,
    CheckStatus,
    Direction,
    Need,
    RepairHint,
    Scorecard,
    ScorecardEntry,
    ValueSource,
)
from ..units import Quantity
from ._guarded import GuardedInputs

_FOOTING_SOURCE = "the foundation drawing (footing width and length, width the shorter side)"
_SOIL_SOURCE = "the geotechnical report's backfill friction angle"


class _GeotechnicalPackInputError(RefusalError, ValueError):
    """A geotechnical element input that cannot be used without correction."""


def _geotechnical_pack_refusal(
    message: str, *, subject: str, source: str
) -> _GeotechnicalPackInputError:
    return _GeotechnicalPackInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


__all__ = [
    "DrivenPile",
    "InfiniteSlope",
    "RetainingWall",
    "ShallowFooting",
    "screen_driven_pile",
    "screen_infinite_slope",
    "screen_retaining_wall",
    "screen_shallow_footing",
]

_BEARING_REFERENCE = "Terzaghi bearing capacity with Vesić shape/depth factors"
_OVERTURNING_REFERENCE = "Rankine active thrust, moment balance about the toe"
_SLIDING_REFERENCE = "Rankine active thrust, base friction resistance"
_SLOPE_REFERENCE = "Infinite-slope limit equilibrium"
_PILE_REFERENCE = "α-method pile capacity (shaft friction + end bearing)"


def _hinted(entry: ScorecardEntry, hint: RepairHint | None) -> ScorecardEntry:
    """Attach ``hint`` to ``entry`` when the entry failed and carries a usable factor.

    A repair hint belongs only on a failure — a passing check has nothing to repair — and a
    solved hint needs the computed safety factor it scales. Anything else is returned
    untouched, so a caller can declare a lever without re-checking the status at each site.
    """
    if hint is None or entry.status is not CheckStatus.FAIL or not entry.safety_factor:
        return entry
    return entry.model_copy(update={"repair_hint": hint})


class ShallowFooting(GuardedInputs):
    """A rectangular shallow spread footing on c-φ soil, and what its bearing screen needs.

    ``width`` B (the shorter plan side) and ``length`` L set the footing plan; ``embedment_depth``
    D_f is its founding depth below grade (which supplies the surcharge q = γ·D_f and the depth
    factors). ``applied_load`` is the total vertical service load it carries. The soil is described
    by its ``friction_angle`` φ (degrees), ``cohesion`` c, and ``unit_weight`` γ. A validator keeps
    the width from exceeding the length.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)
    signed_fields = ("applied_load",)

    width: Quantity
    length: Quantity
    embedment_depth: Quantity
    applied_load: Quantity
    friction_angle: float
    cohesion: Quantity
    unit_weight: Quantity

    @model_validator(mode="after")
    def _check_geometry(self) -> ShallowFooting:
        b = self.width.to("m").magnitude
        lo = self.length.to("m").magnitude
        if b <= 0 or lo <= 0:
            raise _geotechnical_pack_refusal(
                "width and length must be positive",
                subject="width and length",
                source=_FOOTING_SOURCE,
            )
        if b > lo:
            raise _geotechnical_pack_refusal(
                "width must be the shorter side (B <= L)",
                subject="width and length",
                source=_FOOTING_SOURCE,
            )
        return self


# What a check here could not run without, for the report in `anvilate.needs`.
_NEEDS_AN_APPLIED_LOAD = Need(
    declaration="element_params.applied_load",
    takes="the axial load the foundation carries",
    dimension="[force]",
    units=("kN", "kip"),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)


def screen_shallow_footing(
    footing: ShallowFooting,
    *,
    required_safety_factor: float = 3.0,
) -> Scorecard:
    """Screen a :class:`ShallowFooting` for bearing capacity and return its scorecard.

    Builds the shape/depth-corrected Terzaghi ultimate bearing pressure q_ult, computes the applied
    contact pressure q = P/(B·L), and screens their ratio against ``required_safety_factor`` (3 is
    the usual value for shallow foundations). Returns a :class:`~anvilate.scorecard.Scorecard` with
    one bearing-capacity entry — ``PASS``/``FAIL`` with no silent green — citing the theory.
    """
    b = footing.width.to("m").magnitude
    lo = footing.length.to("m").magnitude
    load = footing.applied_load.to("kN").magnitude
    gamma = footing.unit_weight.to("kN/m**3").magnitude
    depth = footing.embedment_depth.to("m").magnitude

    factors = bearing_capacity_factors(friction_angle=footing.friction_angle)
    shape = bearing_shape_factors(
        footing_width=footing.width,
        footing_length=footing.length,
        friction_angle=footing.friction_angle,
        bearing_factor_nq=factors["N_q"],
        bearing_factor_nc=factors["N_c"],
    )
    depth_factors = bearing_depth_factors(
        footing_width=footing.width,
        embedment_depth=footing.embedment_depth,
        friction_angle=footing.friction_angle,
    )
    surcharge = Quantity(magnitude=gamma * depth, unit="kPa")  # q = γ·D_f
    q_ult = (
        terzaghi_bearing_capacity(
            cohesion=footing.cohesion,
            surcharge=surcharge,
            unit_weight=footing.unit_weight,
            width=footing.width,
            bearing_factor_c=factors["N_c"] * shape["s_c"] * depth_factors["d_c"],
            bearing_factor_q=factors["N_q"] * shape["s_q"] * depth_factors["d_q"],
            bearing_factor_gamma=factors["N_gamma"] * shape["s_gamma"] * depth_factors["d_gamma"],
        )
        .to("kPa")
        .magnitude
    )

    applied_pressure = load / (b * lo)  # kN/m^2 = kPa
    safety_factor = q_ult / applied_pressure if applied_pressure > 0 else None
    # The three bearing factors are carried in already corrected, because that product is
    # what the capacity was computed from: rendering the raw N alongside a q_ult built from
    # N·s·d would show a formula that does not reach its own result.
    derivation = Derivation(
        symbolic="q_ult = c · N_c + q · N_q + 0.5 · γ · B · N_γ",
        inputs=(
            SymbolValue(
                symbol="c", description="soil cohesion", value=footing.cohesion, unit="kPa"
            ),
            SymbolValue(
                symbol="N_c",
                description="cohesion bearing factor with Vesić shape and depth corrections "
                "(N_c · s_c · d_c)",
                value=factors["N_c"] * shape["s_c"] * depth_factors["d_c"],
            ),
            SymbolValue(
                symbol="q",
                description="overburden surcharge at founding level, γ · D_f",
                value=surcharge,
                unit="kPa",
            ),
            SymbolValue(
                symbol="N_q",
                description="surcharge bearing factor with Vesić corrections (N_q · s_q · d_q)",
                value=factors["N_q"] * shape["s_q"] * depth_factors["d_q"],
            ),
            SymbolValue(symbol="γ", description="soil unit weight", value=footing.unit_weight),
            SymbolValue(symbol="B", description="footing width", value=footing.width, unit="m"),
            SymbolValue(
                symbol="N_γ",
                description="self-weight bearing factor with Vesić corrections (N_γ · s_γ · d_γ)",
                value=factors["N_gamma"] * shape["s_gamma"] * depth_factors["d_gamma"],
            ),
        ),
        result=SymbolValue(
            symbol="q_ult",
            description="ultimate bearing pressure",
            value=Quantity(magnitude=q_ult, unit="kPa"),
            unit="kPa",
        ),
        citation=_BEARING_REFERENCE,
    )
    entry = ScorecardEntry.from_safety_factor(
        "bearing capacity",
        computed=safety_factor,
        required=required_safety_factor,
        unavailable=(
            "the footing's applied_load is zero, so there is no bearing pressure to screen; "
            "declare the column load it carries as `applied_load`"
            if footing.applied_load.magnitude == 0
            else f"the footing's applied_load is a net uplift ({footing.applied_load}), which "
            "lifts it off the soil, so bearing does not act; uplift is resisted by the "
            "footing's weight and the soil above it, which this screen does not compute"
        ),
        needs=(_NEEDS_AN_APPLIED_LOAD,) if footing.applied_load.magnitude == 0 else (),
    )
    entry = entry.model_copy(update={"reference": _BEARING_REFERENCE, "derivation": derivation})
    # Monotonicity declaration, not an inverse: widening the footing drops the contact
    # pressure ∝ 1/B *and* raises q_ult through the 0.5·γ·B·N_gamma term, while the depth
    # factors (which fall with B) never overtake either. Swept over 5,346 points spanning
    # φ 0-40°, c 0-100 kPa, D_f/B ≤ 1 and L 2-20 m, the factor never once decreased — but
    # B enters q_ult through the shape and depth factors too, so there is no closed-form
    # width to solve for. A direction is what is honest here.
    entry = _hinted(
        entry,
        RepairHint.directional(
            "width",
            direction=Direction.INCREASE,
            provenance="bearing monotonicity in B (q ∝ 1/B, q_ult rises with B)",
        ),
    )
    return Scorecard(entries=(entry,))


class RetainingWall(GuardedInputs):
    """A gravity/cantilever retaining wall and what its external-stability screen needs.

    The backfill is described by its ``retained_height`` H, ``backfill_unit_weight`` γ, and
    ``backfill_friction_angle`` φ, which set the Rankine active thrust (acting at H/3 above the
    base). The stabilizing side is given as a single resultant: the ``vertical_load`` V (the wall
    plus the soil on its heel, per unit length of wall) and its ``load_arm`` a to the toe, with the
    ``base_friction_coefficient`` μ between the base and the soil. Loads are per unit wall length.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)
    # A surcharge on a retaining wall bears down; the overturning and sliding checks refuse
    # a non-positive vertical_load, so declaring it signed moved that refusal out of this
    # model and into a screen that had already accepted the wall.
    signed_fields = ()
    positive_fields = ("retained_height", "backfill_unit_weight")

    retained_height: Quantity
    backfill_unit_weight: Quantity
    backfill_friction_angle: float
    vertical_load: Quantity
    load_arm: Quantity
    base_friction_coefficient: float

    @model_validator(mode="after")
    def _a_friction_angle(self) -> RetainingWall:
        if not 0 <= self.backfill_friction_angle < 90:
            raise _geotechnical_pack_refusal(
                "backfill_friction_angle must lie in [0, 90) degrees; got "
                f"{self.backfill_friction_angle}",
                subject="backfill_friction_angle",
                source=_SOIL_SOURCE,
            )
        return self


def screen_retaining_wall(
    wall: RetainingWall,
    *,
    overturning_safety_factor: float = 2.0,
    sliding_safety_factor: float = 1.5,
) -> Scorecard:
    """Screen a :class:`RetainingWall` for external stability and return its scorecard.

    Computes the Rankine active thrust from the backfill, then screens the two classic
    external-stability limit states — overturning about the toe (against
    ``overturning_safety_factor``, usually 2.0) and sliding on the base (against
    ``sliding_safety_factor``, usually 1.5). Returns a :class:`~anvilate.scorecard.Scorecard` with a
    cited PASS/FAIL entry for each, no silent green.
    """
    thrust = rankine_lateral_thrust(
        unit_weight=wall.backfill_unit_weight,
        height=wall.retained_height,
        friction_angle=wall.backfill_friction_angle,
    )
    thrust_height = Quantity(
        magnitude=wall.retained_height.to("m").magnitude / 3.0, unit="m"
    )  # H/3 for the triangular pressure
    fs_overturning = retaining_wall_overturning_factor(
        lateral_thrust=thrust,
        thrust_height=thrust_height,
        vertical_load=wall.vertical_load,
        load_arm=wall.load_arm,
    )
    fs_sliding = retaining_wall_sliding_factor(
        lateral_thrust=thrust,
        vertical_load=wall.vertical_load,
        base_friction_coefficient=wall.base_friction_coefficient,
    )
    # P_a is carried in rather than expanded to ½·K_a·γ·H²: K_a is tan²(45° − φ/2), and a
    # symbolic form naming a function the substituter cannot evaluate renders as a formula
    # with a bare `tan` where a number belongs. The gloss carries what it is instead.
    thrust_symbol = SymbolValue(
        symbol="P_a",
        description="Rankine active thrust on the stem, ½ · K_a · γ · H²",
        value=thrust,
        unit="kN/m",
    )
    load_symbol = SymbolValue(
        symbol="V",
        description="stabilizing vertical load per metre of wall",
        value=wall.vertical_load,
        unit="kN/m",
    )
    overturning = ScorecardEntry.from_safety_factor(
        "overturning", computed=fs_overturning, required=overturning_safety_factor
    ).model_copy(
        update={
            "reference": _OVERTURNING_REFERENCE,
            "derivation": Derivation(
                symbolic="FS_ot = V · a / (P_a · y)",
                inputs=(
                    load_symbol,
                    SymbolValue(
                        symbol="a",
                        description="lever arm of the vertical load about the toe",
                        value=wall.load_arm,
                        unit="m",
                    ),
                    thrust_symbol,
                    SymbolValue(
                        symbol="y",
                        description="height of the thrust above the base, H/3 for the "
                        "triangular pressure distribution",
                        value=thrust_height,
                        unit="m",
                    ),
                ),
                result=SymbolValue(
                    symbol="FS_ot",
                    description="restoring moment over overturning moment about the toe",
                    value=fs_overturning,
                ),
                citation=_OVERTURNING_REFERENCE,
            ),
        }
    )
    sliding = ScorecardEntry.from_safety_factor(
        "sliding", computed=fs_sliding, required=sliding_safety_factor
    ).model_copy(
        update={
            "reference": _SLIDING_REFERENCE,
            "derivation": Derivation(
                symbolic="FS_sl = μ · V / P_a",
                inputs=(
                    SymbolValue(
                        symbol="μ",
                        description="friction coefficient between the base and the soil",
                        value=wall.base_friction_coefficient,
                    ),
                    load_symbol,
                    thrust_symbol,
                ),
                result=SymbolValue(
                    symbol="FS_sl",
                    description="base friction resistance over driving thrust",
                    value=fs_sliding,
                ),
                citation=_SLIDING_REFERENCE,
            ),
        }
    )
    # Both external-stability factors are linear in the stabilizing weight — FS_ot = V·a/(P·y)
    # and FS_sl = μ·V/P — so the weight that reaches the required margin is V·required/FS,
    # exactly, for either. Weight is also the shared lever an engineer actually pulls (a
    # thicker stem, a wider base, soil on the heel), which is why it is named over the arm:
    # widening the base raises both V and a, while the arm alone is not something you set.
    v_per_m = wall.vertical_load.to("kN/m").magnitude
    overturning = _hinted(
        overturning,
        RepairHint.solved(
            "vertical_load",
            direction=Direction.INCREASE,
            value=v_per_m * overturning_safety_factor / (fs_overturning or 1.0),
            unit="kN/m",
            provenance="overturning moment balance (FS ∝ V)",
        ),
    )
    sliding = _hinted(
        sliding,
        RepairHint.solved(
            "vertical_load",
            direction=Direction.INCREASE,
            value=v_per_m * sliding_safety_factor / (fs_sliding or 1.0),
            unit="kN/m",
            provenance="base friction resistance (FS ∝ V)",
        ),
    )
    return Scorecard(entries=(overturning, sliding))


class InfiniteSlope(GuardedInputs):
    """A long, uniform (infinite) slope and what its stability screen needs.

    The failure plane runs parallel to the surface at ``depth`` z. The soil is described by its
    ``cohesion`` c, ``friction_angle`` φ (degrees), and ``unit_weight`` γ, and the ground by its
    ``slope_angle`` β (degrees). An optional ``pore_pressure`` u on the failure plane represents
    seepage after rain — the case that most often triggers failure; omit it for the dry slope.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    cohesion: Quantity
    friction_angle: float
    unit_weight: Quantity
    depth: Quantity
    slope_angle: float
    pore_pressure: Quantity | None = None


def screen_infinite_slope(
    slope: InfiniteSlope,
    *,
    required_safety_factor: float = 1.5,
) -> Scorecard:
    """Screen an :class:`InfiniteSlope` for sliding stability and return its scorecard.

    Computes the infinite-slope factor of safety (including any pore pressure) and screens it
    against ``required_safety_factor`` (1.5 is common for a permanent slope). Returns a
    :class:`~anvilate.scorecard.Scorecard` with a cited PASS/FAIL stability entry, no silent green.
    """
    factor_of_safety = infinite_slope_factor_of_safety(
        cohesion=slope.cohesion,
        friction_angle=slope.friction_angle,
        unit_weight=slope.unit_weight,
        depth=slope.depth,
        slope_angle=slope.slope_angle,
        pore_pressure=slope.pore_pressure,
    )
    # σ' and τ_d are carried in already evaluated. The effective normal stress is floored at
    # zero — a pore pressure above the total normal stress floats the grains apart, it does
    # not make the stress negative — and a symbolic form cannot express that floor, so
    # expanding it here would render a formula that disagrees with the number beside it.
    beta = radians(slope.slope_angle)
    gamma_z = slope.unit_weight.to("kN/m**3").magnitude * slope.depth.to("m").magnitude
    pore = 0.0 if slope.pore_pressure is None else slope.pore_pressure.to("kPa").magnitude
    normal = max(gamma_z * cos(beta) ** 2 - pore, 0.0)
    driving = gamma_z * sin(beta) * cos(beta)
    derivation = Derivation(
        symbolic="FS = (c + σ' · tanφ) / τ_d",
        inputs=(
            SymbolValue(symbol="c", description="soil cohesion", value=slope.cohesion, unit="kPa"),
            SymbolValue(
                symbol="σ'",
                description="effective normal stress on the failure plane, "
                "γ · z · cos²β − u, floored at zero",
                value=Quantity(magnitude=normal, unit="kPa"),
                unit="kPa",
            ),
            SymbolValue(
                symbol="tanφ",
                description=f"tangent of the drained friction angle φ = {slope.friction_angle:g}°",
                value=tan(radians(slope.friction_angle)),
            ),
            SymbolValue(
                symbol="τ_d",
                description="driving shear stress on the failure plane, γ · z · sinβ · cosβ",
                value=Quantity(magnitude=driving, unit="kPa"),
                unit="kPa",
            ),
        ),
        result=SymbolValue(
            symbol="FS",
            description="resisting shear strength over driving shear stress",
            value=factor_of_safety,
        ),
        citation=_SLOPE_REFERENCE,
    )
    entry = ScorecardEntry.from_safety_factor(
        "slope stability", computed=factor_of_safety, required=required_safety_factor
    ).model_copy(update={"reference": _SLOPE_REFERENCE, "derivation": derivation})
    return Scorecard(entries=(_hinted(entry, _slope_repair_hint(slope, required_safety_factor)),))


# The infinite-slope FS divides by γ·z·sin β·cos β = γ·z·sin(2β)/2, which PEAKS at β = 45°.
# Below it the denominator grows while the numerator shrinks, so FS falls with every degree
# of steepening; above it both shrink and FS turns back upward — a sweep finds the reversal
# at 45.5°. "Flatten the slope" is therefore only true below 45°, and this is where it stops.
_SLOPE_ANGLE_MONOTONIC_LIMIT = 45.0


def _slope_repair_hint(slope: InfiniteSlope, required: float) -> RepairHint | None:
    """The lever that improves an infinite slope's factor of safety, or ``None``.

    Drainage first: the pore pressure enters the numerator as −u·tan φ and nowhere else, so
    FS is linear and strictly decreasing in u — the pressure that reaches the required margin
    is exact, and relieving it is the repair a real slope gets. That solve is only offered
    when it lands at a non-negative pressure (you cannot drain past dry) and when tan φ > 0
    (a purely cohesive slope does not care about u at all).

    Otherwise fall back to flattening the slope, declared as a direction only, and only below
    :data:`_SLOPE_ANGLE_MONOTONIC_LIMIT` where the declaration is actually true. A slope
    steeper than that gets no hint: its geometry lever is not monotonic and the honest answer
    is silence.
    """
    tan_phi = tan(radians(slope.friction_angle))
    if slope.pore_pressure is not None and tan_phi > 0:
        u = slope.pore_pressure.to("kPa").magnitude
        gamma = slope.unit_weight.to("kN/m**3").magnitude
        z = slope.depth.to("m").magnitude
        beta = radians(slope.slope_angle)
        driving = gamma * z * sin(beta) * cos(beta)
        cohesion = slope.cohesion.to("kPa").magnitude
        # FS = [c + (γ·z·cos²β − u)·tan φ] / driving, solved for the u that gives `required`.
        target_u = (cohesion + gamma * z * cos(beta) ** 2 * tan_phi - required * driving) / tan_phi
        if 0.0 <= target_u < u:
            return RepairHint.solved(
                "pore_pressure",
                direction=Direction.DECREASE,
                value=target_u,
                unit="kPa",
                provenance="infinite-slope pore-pressure inverse (FS linear in u)",
            )
    if slope.slope_angle < _SLOPE_ANGLE_MONOTONIC_LIMIT:
        return RepairHint.directional(
            "slope_angle",
            direction=Direction.DECREASE,
            provenance="infinite-slope monotonicity in β, valid below 45°",
        )
    return None


class DrivenPile(GuardedInputs):
    """A single α-method pile in clay, its load, and what its capacity screen needs.

    ``diameter`` D and ``length`` L set the pile geometry. The clay is given by its
    ``undrained_shear_strength`` c_u and the ``adhesion_factor`` α (~1.0 soft down to ~0.5 stiff)
    that sets the shaft friction. ``applied_load`` is the working axial load, and
    ``factor_of_safety`` is the global factor applied to the ultimate capacity (typically 2.5–3).
    """

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)
    signed_fields = ("applied_load",)

    diameter: Quantity
    length: Quantity
    undrained_shear_strength: Quantity
    adhesion_factor: float
    applied_load: Quantity
    factor_of_safety: float = 2.5


def screen_driven_pile(pile: DrivenPile) -> Scorecard:
    """Screen a :class:`DrivenPile` for axial capacity and return its scorecard.

    Builds the α-method shaft friction and end bearing, divides their sum by the pile's
    ``factor_of_safety`` for the allowable capacity, and screens it against the ``applied_load``.
    Returns a :class:`~anvilate.scorecard.Scorecard` with a cited PASS/FAIL capacity entry — the
    allowable already carries the factor of safety, so the check is against a demand ratio of 1.0.
    """
    shaft = pile_skin_friction_capacity(
        adhesion_factor=pile.adhesion_factor,
        undrained_shear_strength=pile.undrained_shear_strength,
        diameter=pile.diameter,
        length=pile.length,
    )
    tip = pile_end_bearing_capacity(
        undrained_shear_strength=pile.undrained_shear_strength, diameter=pile.diameter
    )
    allowable = (
        pile_allowable_capacity(
            skin_friction=shaft, end_bearing=tip, factor_of_safety=pile.factor_of_safety
        )
        .to("kN")
        .magnitude
    )
    load = pile.applied_load.to("kN").magnitude
    demand_ratio = allowable / load if load > 0 else None
    derivation = Derivation(
        symbolic="Q_a = (Q_s + Q_b) / FS",
        inputs=(
            SymbolValue(
                symbol="Q_s",
                description="α-method shaft friction, α · s_u · π · D · L",
                value=shaft,
                unit="kN",
            ),
            SymbolValue(
                symbol="Q_b",
                description="end bearing, N_c · s_u · A_b with N_c = 9",
                value=tip,
                unit="kN",
            ),
            SymbolValue(
                symbol="FS",
                description="factor of safety applied to the ultimate capacity",
                value=pile.factor_of_safety,
            ),
        ),
        result=SymbolValue(
            symbol="Q_a",
            description="allowable axial capacity",
            value=Quantity(magnitude=allowable, unit="kN"),
            unit="kN",
        ),
        citation=_PILE_REFERENCE,
    )
    entry = ScorecardEntry.from_safety_factor(
        "pile capacity",
        computed=demand_ratio,
        required=1.0,
        unavailable=(
            "the pile's applied_load is zero, so there is no demand to screen; declare the axial "
            "load it carries as `applied_load`"
            if pile.applied_load.magnitude == 0
            else f"the pile's applied_load is a net tension ({pile.applied_load}); an uplift "
            "pile resists by shaft friction alone, without the end bearing this capacity "
            "includes, which this screen does not compute"
        ),
        needs=(_NEEDS_AN_APPLIED_LOAD,) if pile.applied_load.magnitude == 0 else (),
    ).model_copy(
        update={
            "reference": _PILE_REFERENCE,
            "derivation": derivation,
            # The whole margin sits inside Q_a, so the verdict reads "1.0 required"; the
            # factor is recorded for the ledger. A value of 1 or below moves nothing.
            "applied_factors": (
                (
                    AppliedFactor(
                        label="factor of safety",
                        value=pile.factor_of_safety,
                        origin=(
                            "element: factor_of_safety (declared)"
                            if "factor_of_safety" in pile.model_fields_set
                            else "element: factor_of_safety (the screen's default)"
                        ),
                    ),
                )
                if pile.factor_of_safety > 1.0
                else ()
            ),
        }
    )
    # Shaft friction is linear in the embedded length and end bearing does not depend on it,
    # so the length that reaches a demand ratio of 1.0 is exact: the shaft has to supply
    # (FS·load − tip), and it does so in proportion to L. Driving deeper is also the repair
    # the site actually makes — the diameter is set by the rig and the clay is what it is.
    shaft_kn = shaft.to("kN").magnitude
    needed_shaft = pile.factor_of_safety * load - tip.to("kN").magnitude
    if needed_shaft > 0:
        entry = _hinted(
            entry,
            RepairHint.solved(
                "length",
                direction=Direction.INCREASE,
                value=pile.length.to("m").magnitude * needed_shaft / shaft_kn,
                unit="m",
                provenance="α-method shaft friction inverse (Q_s ∝ L, end bearing fixed)",
            ),
        )
    return Scorecard(entries=(entry,))
