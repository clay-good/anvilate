"""T1 analytical flat-plate bending under uniform pressure.

Flat plates — covers, manway blanks, tank lids, access panels — are the plate
counterpart of the beam screening checks, in both plan shapes and both edge
conditions:

* **rectangle, simply supported** — the exact Kirchhoff Navier double series,
  evaluated directly (no coefficient table to bundle or trust; it reproduces
  the classic handbook values, e.g. α = 0.0444, β = 0.2874 for a square at
  ν = 0.3);
* **rectangle, clamped** — no closed form exists, so the standard Roark
  Table 11.4 coefficients (ν = 0.3), whose strip limit is the exact
  fixed-fixed beam and whose interior values were confirmed by an independent
  finite-difference biharmonic solve;
* **circle, simply supported and clamped** — the exact Timoshenko polynomial
  closed forms;
* **annulus (a circle with a free-edged concentric hole), outer edge simply
  supported or clamped** — the exact axisymmetric general solution
  w = q·r⁴/64D + C₁ + C₂·r² + C₃·ln r + C₄·r²·ln r with the constants solved
  from the boundary conditions at runtime (verified against an independent
  finite-difference solve of the plate ODE).

These are screening checks: linear-elastic thin-plate theory, small
deflections (w ≲ t/2), uniform pressure. Every input and output is a
dimension-checked :class:`~anvilate.units.Quantity`.
"""

from __future__ import annotations

from math import log, pi, sin, sqrt

from pydantic import ConfigDict, model_validator

from .._models import RevalidatedModel
from ..derivation import Derivation, DerivationAbsence, SymbolValue, Underived
from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_finite

_GEOMETRY_SOURCE = "the plate drawing (plan dimensions, hole, and thickness)"
_MATERIAL_SOURCE = "the plate material's datasheet or certificate"
_LOAD_SOURCE = "the pressure or force from the plate's load case"
_DESIGN_BASIS_SOURCE = "the project's design basis (allowables and safety factors)"
_DERIVATION_SOURCE = "the cited Roark/Timoshenko case the formulas come from"


class _PlateInputError(RefusalError, ValueError):
    """A flat-plate input that cannot be used without correction."""


def _plate_refusal(message: str, *, subject: str, source: str) -> _PlateInputError:
    return _PlateInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _plate_input_source(name: str) -> str:
    if name in {"bearing_pressure", "force", "patch_length", "patch_width", "pressure"}:
        return _LOAD_SOURCE
    if name in {"elastic_modulus", "poisson_ratio"}:
        return _MATERIAL_SOURCE
    if name in {"allowable_stress", "required_safety_factor"}:
        return _DESIGN_BASIS_SOURCE
    if name in {
        "buckling_coefficient",
        "deflection_formula",
        "deflection_inputs",
        "stress_formula",
        "stress_inputs",
        "underived",
    }:
        return _DERIVATION_SOURCE
    return _GEOMETRY_SOURCE


__all__ = [
    "DEFAULT_POISSON_RATIO",
    "PlateBendingResult",
    "simply_supported_plate_uniform_load",
    "simply_supported_plate_center_patch_load",
    "clamped_plate_uniform_load",
    "simply_supported_circular_plate_uniform_load",
    "clamped_circular_plate_uniform_load",
    "simply_supported_circular_plate_center_load_deflection",
    "clamped_circular_plate_center_load_deflection",
    "simply_supported_annular_plate_uniform_load",
    "clamped_annular_plate_uniform_load",
    "clamped_circular_plate_thickness_for_pressure",
    "base_plate_thickness_for_bearing",
    "plate_buckling_stress",
    "plate_shear_buckling_coefficient",
    "plate_compression_buckling_coefficient",
]

# Odd-harmonic cap for the Navier series. Deflection terms fall off as 1/(mn)·
# 1/(m²+n²)², moments as 1/(mn)·1/(m²+n²) — at 399 the center moment is within
# ~2e-4 of converged, far inside screening tolerance.
_SERIES_MAX_HARMONIC = 399

# Default Poisson's ratio when none is supplied (typical for steel/aluminum).
DEFAULT_POISSON_RATIO = 0.3

# Clamped rectangle coefficients (Roark Table 11.4, all edges fixed, uniform
# load, ν = 0.3): w = α·q·b⁴/(E·t³) at the centre and σ = β·q·b²/t² at the
# midpoint of the long edge, keyed by b/a (short/long side, so 0 is the
# infinite strip). The strip endpoint is exact — a fixed-fixed unit-width beam
# gives M = q·b²/12 (β = 0.5) and w = q·b⁴/(384·D) (α = 12·(1−0.3²)/384 =
# 0.0284). All interior values verified against an independent finite-
# difference biharmonic solve (α to <0.5%; β to ~1% after Richardson
# extrapolation of the O(h) edge-moment error).
_CLAMPED_COEFFICIENTS = (
    # (b/a, alpha, beta)
    (0.0, 0.0284, 0.5000),
    (1 / 2.0, 0.0277, 0.4974),
    (1 / 1.8, 0.0267, 0.4872),
    (1 / 1.6, 0.0251, 0.4680),
    (1 / 1.4, 0.0226, 0.4356),
    (1 / 1.2, 0.0188, 0.3834),
    (1.0, 0.0138, 0.3078),
)


def _require(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _plate_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_plate_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _plate_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_plate_input_source(name),
        )
    # Dimension is the easy half. A NaN magnitude passes every `<= 0` guard downstream
    # (all comparisons with NaN are False) and is then DROPPED by the max()/min() that
    # picks the governing case, so the answer comes back smaller, complete-looking, and
    # green. See units.require_finite.
    require_finite(value, name=name)


def _require_positive(value: Quantity, name: str) -> None:
    """A material property has no sign convention, and zero is not a material.

    A negative modulus or strength is not a softer material: it carries straight through
    the formula and comes back as a negative critical load, a negative margin, or — where
    the property is squared or rooted — the *same* answer as the positive value, with the
    sign silently gone. Keyed on the parameter name so a new call site inherits it,
    following the fix torsion.py and beam.py took for their geometry operands.
    """
    if value.magnitude <= 0:
        raise _plate_refusal(
            f"{name} is a material property and must be positive; got {value}",
            subject=name,
            source=_plate_input_source(name),
        )


# This module's linear (small-deflection) plate theory is scoped to w ≲ t/2; past it a
# real plate stiffens in membrane action and this result overstates both w and sigma.
_SMALL_DEFLECTION_RATIO_LIMIT = 0.5


class PlateBendingResult(RevalidatedModel):
    """The result of a closed-form plate bending check.

    ``max_bending_stress`` is the peak surface bending stress (6·M/t² from the
    larger centre bending moment) and ``max_deflection`` the centre deflection
    — both at the plate centre for a simply-supported rectangle under uniform
    pressure. Screening estimates for a thin linear-elastic plate under small
    deflections.

    ``small_deflection_ratio`` is w/t, the centre deflection over the thickness, and it
    is the number that says whether small-deflection theory applied at all: this module
    is scoped to w ≲ t/2, and an ordinary 1 m clamped cover under half a bar reaches
    w/t = 2.06 with nothing in the result to say so. It is reported rather than refused
    because the error runs the CONSERVATIVE way — linear theory ignores the membrane
    stiffening a deflected plate develops, so it overstates both the deflection and the
    stress (1.7x to 5.4x over the range checked). :attr:`is_small_deflection` is the
    predicate. This mirrors ``ThinWallStress.thin_wall_ratio`` in
    :mod:`anvilate.analysis.pressure_vessel`, which already surfaces its own seam
    the same way.
    """

    model_config = ConfigDict(frozen=True)

    max_bending_stress: Quantity
    max_deflection: Quantity
    small_deflection_ratio: float | None = None
    # The closed-form expressions for this case, when it has them, each with the symbols
    # it names and the values this call put into them. The symbols live here rather than
    # with the caller because the case is what knows which ones its own formula uses — a
    # tabulated Roark coefficient is not a quantity any pack could have supplied.
    #
    # A case declares both or neither: every one of them either has a line for the stress
    # and a line for the deflection, or sums a Navier series / scans a radius and has
    # neither. `underived` is the second half of that answer, and the validator below
    # refuses a case that gives no answer at all.
    stress_formula: str | None = None
    stress_inputs: tuple[SymbolValue, ...] = ()
    deflection_formula: str | None = None
    deflection_inputs: tuple[SymbolValue, ...] = ()
    underived: Underived | None = None

    @model_validator(mode="after")
    def _every_case_answers_for_its_work(self) -> PlateBendingResult:
        """Two closed forms with their symbols, or a stated reason there are none."""
        declared = [
            bool(self.stress_formula),
            bool(self.stress_inputs),
            bool(self.deflection_formula),
            bool(self.deflection_inputs),
        ]
        if any(declared) and not all(declared):
            raise _plate_refusal(
                "a plate case states the stress formula, the deflection formula and the "
                f"symbols of both, or none of them; got {declared}",
                subject="stress_formula, stress_inputs, deflection_formula, and deflection_inputs",
                source=_DERIVATION_SOURCE,
            )
        if all(declared) == (self.underived is not None):
            raise _plate_refusal(
                "a plate case states its formulas or states why it has none, never both "
                f"and never neither; got formulas={all(declared)}, "
                f"underived={self.underived!r}",
                subject="stress_formula, deflection_formula, and underived",
                source=_DERIVATION_SOURCE,
            )
        return self

    def stress_derivation(self, citation: str) -> Derivation | None:
        """The peak-stress formula as a worked calculation, under the caller's clause."""
        return self._derivation(
            self.stress_formula,
            self.stress_inputs,
            SymbolValue(
                symbol="σ",
                description="peak surface bending stress",
                value=self.max_bending_stress,
            ),
            citation,
        )

    def deflection_derivation(self, citation: str) -> Derivation | None:
        """The centre-deflection formula as a worked calculation, under the caller's clause.

        The flatness half of a cover screen used to render its limit with nothing behind
        it, on cases whose deflection is as closed a form as the stress beside it.
        """
        return self._derivation(
            self.deflection_formula,
            self.deflection_inputs,
            SymbolValue(symbol="w", description="peak deflection", value=self.max_deflection),
            citation,
        )

    @staticmethod
    def _derivation(
        symbolic: str | None,
        inputs: tuple[SymbolValue, ...],
        result: SymbolValue,
        citation: str,
    ) -> Derivation | None:
        if symbolic is None:
            return None
        return Derivation(symbolic=symbolic, inputs=inputs, result=result, citation=citation)

    @property
    def is_small_deflection(self) -> bool | None:
        """Whether w/t is inside the w ≲ t/2 scope of this module's linear theory.

        ``None`` when the ratio was not recorded — never a bare ``True``, which would be
        the silent green this attribute exists to prevent.
        """
        if self.small_deflection_ratio is None:
            return None
        return self.small_deflection_ratio <= _SMALL_DEFLECTION_RATIO_LIMIT

    def bending_safety_factor(self, yield_strength: Quantity) -> float:
        """The factor of safety against surface yielding: yield / peak stress."""
        _require(yield_strength, "[pressure]", "yield_strength")
        sy = yield_strength.to("MPa").magnitude
        sigma = self.max_bending_stress.to("MPa").magnitude
        return sy / sigma

    def __str__(self) -> str:
        beyond = "" if self.is_small_deflection is not False else " — BEYOND small-deflection"
        ratio = (
            ""
            if self.small_deflection_ratio is None
            else f" (w/t {self.small_deflection_ratio:.2f}{beyond})"
        )
        return (
            f"plate: sigma_max {self.max_bending_stress.to('MPa')}, "
            f"delta_max {self.max_deflection.to('mm')}{ratio}"
        )


def simply_supported_plate_center_patch_load(
    *,
    pressure: Quantity,
    patch_length: Quantity,
    patch_width: Quantity,
    length: Quantity,
    width: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
    poisson_ratio: float = DEFAULT_POISSON_RATIO,
) -> PlateBendingResult:
    """The simply-supported plate loaded over a centred patch (Navier).

    A thin flat plate of plan ``length`` a × ``width`` b, simply supported on
    all edges, carrying ``pressure`` q₀ over a centred ``patch_length`` u ×
    ``patch_width`` v footprint only — a machine foot, a pedestal, a stacked
    load on a panel. Solved by the same exact Navier series as
    :func:`simply_supported_plate_uniform_load` with the patch Fourier load
    coefficient q_mn = (16·q₀/π²mn)·sin(mπu/2a)·sin(nπv/2b); at u = a, v = b
    the two functions agree term-for-term. Peak stress and deflection are at
    the plate centre. Shrinking the patch at fixed total load drives the
    centre stress up without bound (the point-load moment singularity) —
    declaring the real footprint is what keeps the screen honest.

    Thin-plate screening limits apply (trustworthy while w ≲ t/2). Every
    quantity argument is dimension-checked; the patch must fit inside the
    plate and ν must lie in (0, 0.5).
    """
    require_finite(poisson_ratio, name="poisson_ratio")
    _require(pressure, "[pressure]", "pressure")
    _require(patch_length, "[length]", "patch_length")
    _require(patch_width, "[length]", "patch_width")
    _require(length, "[length]", "length")
    _require(width, "[length]", "width")
    _require(thickness, "[length]", "thickness")
    _require(elastic_modulus, "[pressure]", "elastic_modulus")
    if not 0 < poisson_ratio < 0.5:
        raise _plate_refusal(
            f"poisson_ratio must lie in (0, 0.5); got {poisson_ratio}",
            subject="poisson_ratio",
            source=_MATERIAL_SOURCE,
        )

    q = pressure.to("MPa").magnitude
    a = length.to("mm").magnitude
    b = width.to("mm").magnitude
    u = patch_length.to("mm").magnitude
    v = patch_width.to("mm").magnitude
    t = thickness.to("mm").magnitude
    e = elastic_modulus.to("MPa").magnitude
    if min(q, a, b, t, e) <= 0:
        raise _plate_refusal(
            "pressure, plan dimensions, thickness, and E must be positive",
            subject="pressure, length, width, thickness, and elastic_modulus",
            source=_GEOMETRY_SOURCE,
        )
    if not 0 < u <= a or not 0 < v <= b:
        raise _plate_refusal(
            f"the patch ({patch_length} x {patch_width}) must fit inside the "
            f"plate ({length} x {width})",
            subject="patch_length, patch_width, length, and width",
            source=_GEOMETRY_SOURCE,
        )

    rigidity = e * t**3 / (12 * (1 - poisson_ratio**2))

    w_sum = mx_sum = my_sum = 0.0
    for m in range(1, _SERIES_MAX_HARMONIC + 1, 2):
        s_u = sin(m * pi * u / (2 * a))
        for n in range(1, _SERIES_MAX_HARMONIC + 1, 2):
            # The load-position factor sin(m*pi/2) equals the centre evaluation
            # factor, squaring to +1 for odd harmonics.
            s = s_u * sin(n * pi * v / (2 * b))
            k = m**2 / a**2 + n**2 / b**2
            coef = 16 * s / (pi**2 * m * n)
            w_sum += coef / (pi**4 * k**2)
            mx_sum += coef * (m**2 / a**2 + poisson_ratio * n**2 / b**2) / (pi**2 * k**2)
            my_sum += coef * (poisson_ratio * m**2 / a**2 + n**2 / b**2) / (pi**2 * k**2)

    deflection = q / rigidity * w_sum
    moment = q * max(mx_sum, my_sum)
    stress = 6 * moment / t**2
    return PlateBendingResult(
        max_bending_stress=Quantity(magnitude=stress, unit="MPa"),
        max_deflection=Quantity(magnitude=deflection, unit="mm"),
        small_deflection_ratio=deflection / t,
        underived=Underived(
            kind=DerivationAbsence.NUMERIC_RESULT,
            reason=(
                "the centred-patch solution is a converged double sine series over the odd "
                "harmonics — the deflection and the two centre moments are each a sum whose terms "
                "carry the patch size — so there is no substitutable line, and the inputs table is "
                "the correct rendering rather than a shortfall"
            ),
        ),
    )


def clamped_plate_uniform_load(
    *,
    pressure: Quantity,
    length: Quantity,
    width: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
) -> PlateBendingResult:
    """The rectangular plate with all edges clamped under uniform pressure (Roark).

    A thin flat plate of plan ``length`` × ``width`` and ``thickness`` t with
    all four edges built in — welded all around, or bolted stiffly enough to
    hold the edge slope — under uniform ``pressure`` q. The clamped rectangle
    has no closed-form series, so this uses the standard Roark Table 11.4
    coefficients (ν = 0.3, interpolated linearly in the side ratio): the
    centre deflects w = α·q·b⁴/(E·t³) and the peak stress is the bending at
    the midpoint of the LONG edge, σ = β·q·b²/t², with b the short side —
    clamping cuts the deflection ~3× against the simply-supported plate but
    parks the peak stress on the edge weld. The long-strip end of the table
    is exact (a fixed-fixed beam: β = 0.5, α = 0.0284), and the interior
    values are verified in the test suite against an independent
    finite-difference biharmonic solve. Thin-plate screening limits apply
    (trustworthy while w ≲ t/2); ν is fixed at the table's 0.3. Every
    quantity argument is dimension-checked.
    """
    _require(pressure, "[pressure]", "pressure")
    _require(length, "[length]", "length")
    _require(width, "[length]", "width")
    _require(thickness, "[length]", "thickness")
    _require(elastic_modulus, "[pressure]", "elastic_modulus")

    q = pressure.to("MPa").magnitude
    a = length.to("mm").magnitude
    b = width.to("mm").magnitude
    t = thickness.to("mm").magnitude
    e = elastic_modulus.to("MPa").magnitude
    if min(q, a, b, t, e) <= 0:
        raise _plate_refusal(
            "pressure, plan dimensions, thickness, and E must be positive",
            subject="pressure, length, width, thickness, and elastic_modulus",
            source=_GEOMETRY_SOURCE,
        )
    if b > a:
        a, b = b, a  # b is the short side; the result is orientation-blind
    short_side = Quantity(magnitude=b, unit="mm")

    ratio = b / a
    for (r_lo, alpha_lo, beta_lo), (r_hi, alpha_hi, beta_hi) in zip(
        _CLAMPED_COEFFICIENTS, _CLAMPED_COEFFICIENTS[1:], strict=False
    ):
        if ratio <= r_hi:
            frac = (ratio - r_lo) / (r_hi - r_lo)
            alpha = alpha_lo + frac * (alpha_hi - alpha_lo)
            beta = beta_lo + frac * (beta_hi - beta_lo)
            break

    stress = beta * q * b**2 / t**2
    deflection = alpha * q * b**4 / (e * t**3)
    # α and β are the table's, interpolated in the side ratio, and they are declared as
    # inputs rather than folded into the formula: a reviewer checking this against Roark
    # is looking up exactly those two numbers, and a rendered "0.0284·q·b⁴/(E·t³)" hides
    # which row of the table it came from.
    table = (
        SymbolValue(symbol="q", description="uniform pressure on the plate", value=pressure),
        SymbolValue(symbol="b", description="short side of the plan rectangle", value=short_side),
        SymbolValue(symbol="t", description="plate thickness", value=thickness),
    )
    return PlateBendingResult(
        max_bending_stress=Quantity(magnitude=stress, unit="MPa"),
        max_deflection=Quantity(magnitude=deflection, unit="mm"),
        small_deflection_ratio=deflection / t,
        stress_formula="σ = β·q·b²/t²",
        stress_inputs=(
            SymbolValue(
                symbol="β",
                description=(
                    f"Roark Table 11.4 stress coefficient at b/a = {ratio:.3f}, ν = 0.3, "
                    "interpolated linearly in the side ratio"
                ),
                value=beta,
            ),
            *table,
        ),
        deflection_formula="w = α·q·b⁴/(E·t³)",
        deflection_inputs=(
            SymbolValue(
                symbol="α",
                description=(
                    f"Roark Table 11.4 deflection coefficient at b/a = {ratio:.3f}, ν = 0.3, "
                    "interpolated linearly in the side ratio"
                ),
                value=alpha,
            ),
            *table,
            SymbolValue(
                symbol="E", description="elastic modulus", value=elastic_modulus, unit="GPa"
            ),
        ),
    )


def _circular_plate_inputs(
    pressure: Quantity,
    diameter: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
    poisson_ratio: float,
) -> tuple[float, float, float, float]:
    """Validate and unpack circular-plate arguments -> (q MPa, R mm, t mm, D N·mm)."""
    _require(pressure, "[pressure]", "pressure")
    _require(diameter, "[length]", "diameter")
    _require(thickness, "[length]", "thickness")
    _require(elastic_modulus, "[pressure]", "elastic_modulus")
    if not 0 < poisson_ratio < 0.5:
        raise _plate_refusal(
            f"poisson_ratio must lie in (0, 0.5); got {poisson_ratio}",
            subject="poisson_ratio",
            source=_MATERIAL_SOURCE,
        )
    q = pressure.to("MPa").magnitude
    radius = diameter.to("mm").magnitude / 2
    t = thickness.to("mm").magnitude
    e = elastic_modulus.to("MPa").magnitude
    if min(q, radius, t, e) <= 0:
        raise _plate_refusal(
            "pressure, diameter, thickness, and E must be positive",
            subject="pressure, diameter, thickness, and elastic_modulus",
            source=_GEOMETRY_SOURCE,
        )
    rigidity = e * t**3 / (12 * (1 - poisson_ratio**2))
    return q, radius, t, rigidity


def _circular_plate_symbols(
    pressure: Quantity,
    diameter: Quantity,
    thickness: Quantity,
    poisson_ratio: float,
) -> tuple[SymbolValue, ...]:
    """q, R, t and ν as the circular-plate closed forms name them.

    R rather than the declared diameter: every source writes these results on the radius,
    and a substituted line showing the diameter where the formula says R is a reader's
    error waiting to happen. ν is last so a case whose formula does not use it can drop it.
    """
    return (
        SymbolValue(symbol="q", description="uniform pressure on the plate", value=pressure),
        SymbolValue(
            symbol="R",
            description="plate radius (half the declared diameter)",
            value=Quantity(magnitude=diameter.to("mm").magnitude / 2, unit="mm"),
        ),
        SymbolValue(symbol="t", description="plate thickness", value=thickness),
        SymbolValue(symbol="ν", description="Poisson's ratio", value=poisson_ratio),
    )


def _rigidity_symbol(rigidity: float) -> SymbolValue:
    """The flexural rigidity D, with the definition a reader needs to check it."""
    return SymbolValue(
        symbol="D",
        description="flexural rigidity of the plate, D = E·t³/(12·(1 − ν²))",
        value=Quantity(magnitude=rigidity, unit="MPa*mm**3"),
    )


def simply_supported_circular_plate_uniform_load(
    *,
    pressure: Quantity,
    diameter: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
    poisson_ratio: float = DEFAULT_POISSON_RATIO,
) -> PlateBendingResult:
    """The simply-supported circular plate under uniform pressure (Timoshenko).

    A round cover of ``diameter`` 2R and ``thickness`` t, simply supported at
    its rim, under uniform ``pressure`` q — a round manway blank, a sight-glass
    blank, a drum head. Exact thin-plate closed form: the centre carries the
    peak stress σ = 3·(3 + ν)·q·R²/(8·t²) and deflects
    w = (5 + ν)/(1 + ν)·q·R⁴/(64·D) — exactly (5 + ν)/(1 + ν) ≈ 4.08× the
    clamped plate's, at (3 + ν)/2 ≈ 1.65× its stress. Thin-plate screening
    limits apply (trustworthy while w ≲ t/2). Every quantity argument is
    dimension-checked; ν must lie in (0, 0.5).
    """
    require_finite(poisson_ratio, name="poisson_ratio")
    q, radius, t, rigidity = _circular_plate_inputs(
        pressure, diameter, thickness, elastic_modulus, poisson_ratio
    )
    stress = 3 * (3 + poisson_ratio) * q * radius**2 / (8 * t**2)
    deflection = (5 + poisson_ratio) / (1 + poisson_ratio) * q * radius**4 / (64 * rigidity)
    symbols = _circular_plate_symbols(pressure, diameter, thickness, poisson_ratio)
    return PlateBendingResult(
        max_bending_stress=Quantity(magnitude=stress, unit="MPa"),
        max_deflection=Quantity(magnitude=deflection, unit="mm"),
        small_deflection_ratio=deflection / t,
        stress_formula="σ = 3·(3 + ν)·q·R²/(8·t²)",
        stress_inputs=symbols,
        # Written on D rather than on E·t³ because D = E·t³/(12·(1 − ν²)) is the plate
        # rigidity every source states this result in, and a reader checking Timoshenko is
        # looking for that form. D is declared with its own definition in the gloss.
        deflection_formula="w = (5 + ν)·q·R⁴/((1 + ν)·64·D)",
        deflection_inputs=(*symbols, _rigidity_symbol(rigidity)),
    )


def clamped_circular_plate_uniform_load(
    *,
    pressure: Quantity,
    diameter: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
    poisson_ratio: float = DEFAULT_POISSON_RATIO,
) -> PlateBendingResult:
    """The clamped (built-in edge) circular plate under uniform pressure.

    A round plate of ``diameter`` 2R and ``thickness`` t with its rim fully
    fixed — welded all around, or bolted stiffly enough to hold the edge slope
    — under uniform ``pressure`` q. Exact thin-plate closed form
    w = q·(R² − r²)²/(64·D): the centre deflects w = q·R⁴/(64·D) and the peak
    stress is the RADIAL bending at the clamped rim, σ = 3·q·R²/(4·t²) (the
    centre carries only (1 + ν)/2 of it) — clamping trades deflection for an
    edge stress the weld or bolt circle must carry. Thin-plate screening
    limits apply (trustworthy while w ≲ t/2). Every quantity argument is
    dimension-checked; ν must lie in (0, 0.5).
    """
    require_finite(poisson_ratio, name="poisson_ratio")
    q, radius, t, rigidity = _circular_plate_inputs(
        pressure, diameter, thickness, elastic_modulus, poisson_ratio
    )
    stress = 3 * q * radius**2 / (4 * t**2)
    deflection = q * radius**4 / (64 * rigidity)
    symbols = _circular_plate_symbols(pressure, diameter, thickness, poisson_ratio)
    return PlateBendingResult(
        max_bending_stress=Quantity(magnitude=stress, unit="MPa"),
        max_deflection=Quantity(magnitude=deflection, unit="mm"),
        small_deflection_ratio=deflection / t,
        stress_formula="σ = 3·q·R²/(4·t²)",
        # ν does not appear in the clamped peak stress — it is the rim radial bending —
        # so it is not declared for it. A symbol with no place in the formula would
        # render in the glossary as an input to arithmetic that never used it.
        stress_inputs=symbols[:-1],
        deflection_formula="w = q·R⁴/(64·D)",
        deflection_inputs=(*symbols[:-1], _rigidity_symbol(rigidity)),
    )


def _circular_plate_point_inputs(
    force: Quantity,
    diameter: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
    poisson_ratio: float,
) -> tuple[float, float, float]:
    """Validate a centrally-point-loaded circular plate -> (P N, R mm, D N·mm)."""
    _require(force, "[force]", "force")
    _require(diameter, "[length]", "diameter")
    _require(thickness, "[length]", "thickness")
    _require(elastic_modulus, "[pressure]", "elastic_modulus")
    if not 0 < poisson_ratio < 0.5:
        raise _plate_refusal(
            f"poisson_ratio must lie in (0, 0.5); got {poisson_ratio}",
            subject="poisson_ratio",
            source=_MATERIAL_SOURCE,
        )
    p = force.to("N").magnitude
    radius = diameter.to("mm").magnitude / 2
    t = thickness.to("mm").magnitude
    e = elastic_modulus.to("MPa").magnitude
    if min(p, radius, t, e) <= 0:
        raise _plate_refusal(
            "force, diameter, thickness, and E must be positive",
            subject="force, diameter, thickness, and elastic_modulus",
            source=_GEOMETRY_SOURCE,
        )
    rigidity = e * t**3 / (12 * (1 - poisson_ratio**2))
    return p, radius, rigidity


def simply_supported_circular_plate_center_load_deflection(
    *,
    force: Quantity,
    diameter: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
    poisson_ratio: float = DEFAULT_POISSON_RATIO,
) -> Quantity:
    """The centre deflection of a simply-supported circular plate under a central
    point load (Roark / Timoshenko).

    A round plate of ``diameter`` 2R and ``thickness`` t, simply supported at its
    rim, carrying a concentrated ``force`` P at its centre — a strut bearing on a
    cover, a jack pad. The centre deflects

        w = P·R²·(3 + ν) / (16·π·D·(1 + ν)),

    with the flexural rigidity D = E·t³/(12(1 − ν²)). Only the deflection is
    returned: under a mathematically concentrated load the centre *bending stress*
    is logarithmically singular, so a usable stress needs the load spread over a
    finite radius (Roark), which this screen does not model. Thin-plate limits apply
    (trustworthy while w ≲ t/2). Every quantity is dimension-checked; ν ∈ (0, 0.5).
    Returns the centre deflection in millimetres.
    """
    require_finite(poisson_ratio, name="poisson_ratio")
    p, radius, rigidity = _circular_plate_point_inputs(
        force, diameter, thickness, elastic_modulus, poisson_ratio
    )
    deflection = p * radius**2 * (3 + poisson_ratio) / (16 * pi * rigidity * (1 + poisson_ratio))
    return Quantity(magnitude=deflection, unit="mm")


def clamped_circular_plate_center_load_deflection(
    *,
    force: Quantity,
    diameter: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
    poisson_ratio: float = DEFAULT_POISSON_RATIO,
) -> Quantity:
    """The centre deflection of a clamped circular plate under a central point load
    (Roark / Timoshenko).

    The clamped-rim counterpart of
    :func:`simply_supported_circular_plate_center_load_deflection`: with the edge
    fully fixed the same concentrated ``force`` P at the centre deflects only

        w = P·R² / (16·π·D),

    exactly (1 + ν)/(3 + ν) of the simply-supported value (≈ 0.39× at ν = 0.3) —
    clamping stiffens the plate against a point load just as it does against
    pressure. As with the simply-supported case only the deflection is returned (the
    centre stress is singular for a true point load; the finite radial bending lives
    at the clamped edge and needs a load radius to pin the centre). Thin-plate limits
    apply. Every quantity is dimension-checked; ν ∈ (0, 0.5). Returns the centre
    deflection in millimetres.
    """
    require_finite(poisson_ratio, name="poisson_ratio")
    p, radius, rigidity = _circular_plate_point_inputs(
        force, diameter, thickness, elastic_modulus, poisson_ratio
    )
    deflection = p * radius**2 / (16 * pi * rigidity)
    return Quantity(magnitude=deflection, unit="mm")


def clamped_circular_plate_thickness_for_pressure(
    *,
    pressure: Quantity,
    diameter: Quantity,
    allowable_stress: Quantity,
    required_safety_factor: float = 1.0,
) -> Quantity:
    """The least thickness of a clamped circular cover to hold ``pressure`` within
    an allowable bending stress.

    The inverse of :func:`clamped_circular_plate_uniform_load`'s governing rim
    stress σ = 3·q·R²/(4·t²): demanding it stay within σ_allow/n gives
    t_min = R·√(3·n·q/(4·σ_allow)) — the sizing step for a round pressure cover or
    blind flange with a stiffly held (welded/bolted) rim. ``pressure`` q is the
    uniform pressure, ``diameter`` 2R the plate diameter, ``allowable_stress``
    σ_allow the material's allowable bending stress, and ``required_safety_factor``
    n the margin on it (default 1.0). Returns the minimum thickness in mm; a
    strength (stress) size — re-check the deflection separately if stiffness
    governs. The pressure/diameter/stress are dimension-checked and
    ``required_safety_factor`` /
    ``allowable_stress`` must be positive.
    """
    require_finite(required_safety_factor, name="required_safety_factor")
    _require(pressure, "[pressure]", "pressure")
    _require(diameter, "[length]", "diameter")
    _require(allowable_stress, "[pressure]", "allowable_stress")
    if required_safety_factor <= 0:
        raise _plate_refusal(
            f"required_safety_factor must be positive; got {required_safety_factor}",
            subject="required_safety_factor",
            source=_DESIGN_BASIS_SOURCE,
        )
    q = pressure.to("MPa").magnitude
    radius = diameter.to("mm").magnitude / 2
    sigma = allowable_stress.to("MPa").magnitude
    if radius <= 0:
        raise _plate_refusal(
            f"diameter must be positive; got {diameter}",
            subject="diameter",
            source=_GEOMETRY_SOURCE,
        )
    # A thickness sized for a negative pressure is the square root of a negative number;
    # the plate resists the pressure's magnitude, so the design input is stated as one.
    if q < 0:
        raise _plate_refusal(
            f"pressure must be non-negative (state the design pressure's magnitude); "
            f"got {pressure}",
            subject="pressure",
            source=_LOAD_SOURCE,
        )
    if sigma <= 0:
        raise _plate_refusal(
            f"allowable_stress must be positive; got {allowable_stress}",
            subject="allowable_stress",
            source=_DESIGN_BASIS_SOURCE,
        )
    t_min = radius * sqrt(3 * required_safety_factor * q / (4 * sigma))
    return Quantity(magnitude=t_min, unit="mm")


def base_plate_thickness_for_bearing(
    *,
    bearing_pressure: Quantity,
    cantilever_length: Quantity,
    allowable_stress: Quantity,
    required_safety_factor: float = 1.0,
) -> Quantity:
    """The least thickness of a column base plate to hold its bearing pressure in bending.

    A base plate spreads a column's load onto the concrete below, and the plate bends as
    a cantilever of length l from the column face out to the plate edge, carrying the
    uniform bearing pressure f_p. That cantilever raises an extreme-fibre stress
    σ = 3·f_p·l²/t² (moment f_p·l²/2 over the section modulus t²/6); the sizing inverse
    demands it stay within σ_allow/n, giving t_min = l·√(3·n·f_p/σ_allow). ``bearing_pressure``
    f_p is the pressure under the plate (the column load over the plate area, or the
    concrete-bearing result), ``cantilever_length`` l the governing overhang (the larger of
    the AISC Design Guide 1 dimensions m, n, and λn'), ``allowable_stress`` σ_allow the
    plate's yield, and ``required_safety_factor`` n the margin on it. This is the sizing
    complement to the plate-bending stress the structural pack screens. Returns the
    minimum thickness in mm.
    """
    require_finite(required_safety_factor, name="required_safety_factor")
    _require(bearing_pressure, "[pressure]", "bearing_pressure")
    _require(cantilever_length, "[length]", "cantilever_length")
    _require(allowable_stress, "[pressure]", "allowable_stress")
    if required_safety_factor <= 0:
        raise _plate_refusal(
            f"required_safety_factor must be positive; got {required_safety_factor}",
            subject="required_safety_factor",
            source=_DESIGN_BASIS_SOURCE,
        )
    f_p = bearing_pressure.to("MPa").magnitude
    length = cantilever_length.to("mm").magnitude
    sigma = allowable_stress.to("MPa").magnitude
    if f_p <= 0:
        raise _plate_refusal(
            f"bearing_pressure must be positive; got {bearing_pressure}",
            subject="bearing_pressure",
            source=_LOAD_SOURCE,
        )
    if length <= 0:
        raise _plate_refusal(
            f"cantilever_length must be positive; got {cantilever_length}",
            subject="cantilever_length",
            source=_GEOMETRY_SOURCE,
        )
    if sigma <= 0:
        raise _plate_refusal(
            f"allowable_stress must be positive; got {allowable_stress}",
            subject="allowable_stress",
            source=_DESIGN_BASIS_SOURCE,
        )
    t_min = length * sqrt(3 * required_safety_factor * f_p / sigma)
    return Quantity(magnitude=t_min, unit="mm")


def _annular_plate_uniform_load(
    *,
    pressure: Quantity,
    diameter: Quantity,
    hole_diameter: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
    poisson_ratio: float,
    clamped: bool,
) -> PlateBendingResult:
    """The exact axisymmetric annular-plate solution, outer edge SS or clamped.

    General solution w = q·r⁴/64D + C₁ + C₂·r² + C₃·ln(r/a) + C₄·r²·ln(r/a).
    Vertical equilibrium at the free inner edge (the Kirchhoff shear of the
    C₄ term is −4D·C₄/r) pins C₄ = −q·b²/8D; Mr(b) = 0 and the outer-edge
    condition give C₂ and C₃ as a 2×2 solve; w(a) = 0 gives C₁. Peak stress
    and deflection are then scanned over the radius.
    """
    q, a, t, rigidity = _circular_plate_inputs(
        pressure, diameter, thickness, elastic_modulus, poisson_ratio
    )
    _require(hole_diameter, "[length]", "hole_diameter")
    b = hole_diameter.to("mm").magnitude / 2
    if not 0 < b < a:
        raise _plate_refusal(
            f"the hole ({hole_diameter}) must be smaller than the plate ({diameter})",
            subject="hole_diameter and diameter",
            source=_GEOMETRY_SOURCE,
        )
    nu = poisson_ratio
    c4 = -q * b**2 / (8 * rigidity)

    # Mr ∝ w'' + ν·w'/r = P(r) + 2(1+ν)·C₂ + (ν−1)/r²·C₃, with P the
    # particular-plus-C₄ part.
    def p_term(r: float) -> float:
        ln = log(r / a)
        return q * r**2 * (3 + nu) / (16 * rigidity) + c4 * (2 * (1 + nu) * ln + 3 + nu)

    # Rows (coef_C2, coef_C3, rhs): the free inner edge, then the outer edge.
    a11, a12, r1 = 2 * (1 + nu), (nu - 1) / b**2, -p_term(b)
    if clamped:
        # w'(a) = 0: q·a³/16D + 2·C₂·a + C₃/a + C₄·a = 0
        a21, a22, r2 = 2 * a, 1 / a, -(q * a**3 / (16 * rigidity) + c4 * a)
    else:
        a21, a22, r2 = 2 * (1 + nu), (nu - 1) / a**2, -p_term(a)
    det = a11 * a22 - a12 * a21
    c2 = (r1 * a22 - a12 * r2) / det
    c3 = (a11 * r2 - r1 * a21) / det
    c1 = -(q * a**4 / (64 * rigidity) + c2 * a**2)  # w(a) = 0; ln(a/a) = 0

    deflection = 0.0
    moment = 0.0
    steps = 1000
    for i in range(steps + 1):
        r = b + (a - b) * i / steps
        ln = log(r / a)
        w = q * r**4 / (64 * rigidity) + c1 + c2 * r**2 + c3 * ln + c4 * r**2 * ln
        wp = q * r**3 / (16 * rigidity) + 2 * c2 * r + c3 / r + c4 * (2 * r * ln + r)
        wpp = 3 * q * r**2 / (16 * rigidity) + 2 * c2 - c3 / r**2 + c4 * (2 * ln + 3)
        m_r = -rigidity * (wpp + nu * wp / r)
        m_t = -rigidity * (nu * wpp + wp / r)
        deflection = max(deflection, abs(w))
        moment = max(moment, abs(m_r), abs(m_t))

    stress = 6 * moment / t**2
    return PlateBendingResult(
        max_bending_stress=Quantity(magnitude=stress, unit="MPa"),
        max_deflection=Quantity(magnitude=deflection, unit="mm"),
        small_deflection_ratio=deflection / t,
        underived=Underived(
            kind=DerivationAbsence.NUMERIC_RESULT,
            reason=(
                "the annular plate's general solution is closed, but its peak deflection and peak "
                "moment are found by scanning the radius between the hole and the rim, after a 2x2 "
                "solve for the boundary constants. Neither peak sits at a position a formula could "
                "name, so the inputs table is the correct rendering rather than a shortfall"
            ),
        ),
    )


def simply_supported_annular_plate_uniform_load(
    *,
    pressure: Quantity,
    diameter: Quantity,
    hole_diameter: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
    poisson_ratio: float = DEFAULT_POISSON_RATIO,
) -> PlateBendingResult:
    """The simply-supported annular plate (free-edged centre hole) under pressure.

    A round cover of ``diameter`` 2a with a concentric free-edged hole of
    ``hole_diameter`` 2b — a blind with a sight port, a seal gland, a spacer
    ring — simply supported at its rim, carrying uniform ``pressure`` q over
    the annulus. Solved exactly at runtime from the axisymmetric general
    solution (verified against an independent finite-difference solve). The
    peak stress is the TANGENTIAL bending at the hole edge — cutting the hole
    concentrates hoop bending there (1.77× the solid plate's centre stress at
    b/a = 0.2), and shrinking the hole does not shed it: the deflection
    recovers the solid plate's but the hole-edge stress concentration
    persists, which is why the hole must be declared. Thin-plate screening
    limits apply (trustworthy while w ≲ t/2). Every quantity argument is
    dimension-checked; ν must lie in (0, 0.5).
    """
    require_finite(poisson_ratio, name="poisson_ratio")
    return _annular_plate_uniform_load(
        pressure=pressure,
        diameter=diameter,
        hole_diameter=hole_diameter,
        thickness=thickness,
        elastic_modulus=elastic_modulus,
        poisson_ratio=poisson_ratio,
        clamped=False,
    )


def clamped_annular_plate_uniform_load(
    *,
    pressure: Quantity,
    diameter: Quantity,
    hole_diameter: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
    poisson_ratio: float = DEFAULT_POISSON_RATIO,
) -> PlateBendingResult:
    """The clamped-rim annular plate (free-edged centre hole) under pressure.

    A round plate of ``diameter`` 2a with a concentric free-edged hole of
    ``hole_diameter`` 2b, its outer rim built in — welded all around, or
    bolted stiffly enough to hold the edge slope — under uniform ``pressure``
    q over the annulus. Solved exactly at runtime from the axisymmetric
    general solution (verified against an independent finite-difference
    solve). Unlike the simply-supported annulus, the governing stress stays
    the RADIAL bending at the clamped rim (the weld or bolt circle carries
    it); the hole mainly costs deflection. Thin-plate screening limits apply
    (trustworthy while w ≲ t/2). Every quantity argument is
    dimension-checked; ν must lie in (0, 0.5).
    """
    require_finite(poisson_ratio, name="poisson_ratio")
    return _annular_plate_uniform_load(
        pressure=pressure,
        diameter=diameter,
        hole_diameter=hole_diameter,
        thickness=thickness,
        elastic_modulus=elastic_modulus,
        poisson_ratio=poisson_ratio,
        clamped=True,
    )


def simply_supported_plate_uniform_load(
    *,
    pressure: Quantity,
    length: Quantity,
    width: Quantity,
    thickness: Quantity,
    elastic_modulus: Quantity,
    poisson_ratio: float = DEFAULT_POISSON_RATIO,
) -> PlateBendingResult:
    """The simply-supported rectangular plate under uniform pressure (Navier).

    A thin flat plate of plan ``length`` a × ``width`` b and ``thickness`` t,
    simply supported on all four edges, carrying a uniform ``pressure`` q — a
    bolted cover, a tank lid, an access panel. Solved by the exact Navier
    series on the plate rigidity D = E·t³/(12·(1 − ν²)): the centre deflection
    w = (16q/π⁶D)·ΣΣ 1/(mn·(m²/a² + n²/b²)²) and centre bending moments
    Mx, My (per unit width), the larger of which sets the peak surface stress
    σ = 6·M/t². For a square at ν = 0.3 this reproduces the handbook
    coefficients w = 0.0444·q·b⁴/(E·t³) and σ = 0.2874·q·b²/t².

    Thin-plate screening limits apply: the result is trustworthy while the
    deflection stays below about half the thickness (beyond that membrane
    action stiffens the real plate and this check is conservative). Every
    quantity argument is dimension-checked; ν must lie in (0, 0.5).
    """
    require_finite(poisson_ratio, name="poisson_ratio")
    _require(pressure, "[pressure]", "pressure")
    _require(length, "[length]", "length")
    _require(width, "[length]", "width")
    _require(thickness, "[length]", "thickness")
    _require(elastic_modulus, "[pressure]", "elastic_modulus")
    if not 0 < poisson_ratio < 0.5:
        raise _plate_refusal(
            f"poisson_ratio must lie in (0, 0.5); got {poisson_ratio}",
            subject="poisson_ratio",
            source=_MATERIAL_SOURCE,
        )

    q = pressure.to("MPa").magnitude
    a = length.to("mm").magnitude
    b = width.to("mm").magnitude
    t = thickness.to("mm").magnitude
    e = elastic_modulus.to("MPa").magnitude
    if min(q, a, b, t, e) <= 0:
        raise _plate_refusal(
            "pressure, plan dimensions, thickness, and E must be positive",
            subject="pressure, length, width, thickness, and elastic_modulus",
            source=_GEOMETRY_SOURCE,
        )

    rigidity = e * t**3 / (12 * (1 - poisson_ratio**2))

    w_sum = mx_sum = my_sum = 0.0
    for m in range(1, _SERIES_MAX_HARMONIC + 1, 2):
        sign_m = 1.0 if (m - 1) % 4 == 0 else -1.0  # sin(m*pi/2) for odd m
        for n in range(1, _SERIES_MAX_HARMONIC + 1, 2):
            sign = sign_m * (1.0 if (n - 1) % 4 == 0 else -1.0)
            k = m**2 / a**2 + n**2 / b**2
            denom = m * n * k**2
            w_sum += sign / denom
            mx_sum += sign * (m**2 / a**2 + poisson_ratio * n**2 / b**2) / denom
            my_sum += sign * (poisson_ratio * m**2 / a**2 + n**2 / b**2) / denom

    deflection = 16 * q / (pi**6 * rigidity) * w_sum
    moment = 16 * q / pi**4 * max(mx_sum, my_sum)  # per unit width
    stress = 6 * moment / t**2
    return PlateBendingResult(
        max_bending_stress=Quantity(magnitude=stress, unit="MPa"),
        max_deflection=Quantity(magnitude=deflection, unit="mm"),
        small_deflection_ratio=deflection / t,
        underived=Underived(
            kind=DerivationAbsence.NUMERIC_RESULT,
            reason=(
                "the Navier solution is a converged double sine series over the odd harmonics, not "
                "an expression: the deflection and the two centre moments are each a sum, and the "
                "peak stress takes the larger moment. A one-line form would be a fitted "
                "coefficient rather than what was computed, so the inputs table is the correct "
                "rendering"
            ),
        ),
    )


def plate_buckling_stress(
    *,
    buckling_coefficient: float,
    elastic_modulus: Quantity,
    thickness: Quantity,
    width: Quantity,
    poisson_ratio: float = DEFAULT_POISSON_RATIO,
) -> Quantity:
    """The elastic critical buckling stress of a flat plate in in-plane compression.

    A thin plate or beam web loaded edgewise buckles out of plane long before it
    squashes, at σ_cr = k·π²·E/(12·(1−ν²))·(t/b)². ``buckling_coefficient`` k rolls
    up the edge support and aspect ratio (k ≈ 4.0 for a long simply-supported plate,
    6.97 clamped on the unloaded edges, 0.425 with one edge free — read from a
    table, so supplied as an argument); ``elastic_modulus`` E is the material's,
    ``thickness`` t the plate thickness, ``width`` b the loaded-edge width (the
    dimension across the buckle), and ``poisson_ratio`` ν. The stress goes as
    (t/b)², so a slender plate buckles far below yield — the reason webs and thin
    covers need stiffeners. k, E, t, b must be positive and ν in (0, 0.5). Returns
    the critical stress in MPa.
    """
    require_finite(buckling_coefficient, name="buckling_coefficient")
    require_finite(poisson_ratio, name="poisson_ratio")
    _require(elastic_modulus, "[pressure]", "elastic_modulus")
    _require_positive(elastic_modulus, "elastic_modulus")
    _require(thickness, "[length]", "thickness")
    _require(width, "[length]", "width")
    if buckling_coefficient <= 0:
        raise _plate_refusal(
            f"buckling_coefficient must be positive; got {buckling_coefficient}",
            subject="buckling_coefficient",
            source=_DERIVATION_SOURCE,
        )
    if not 0 < poisson_ratio < 0.5:
        raise _plate_refusal(
            f"poisson_ratio must lie in (0, 0.5); got {poisson_ratio}",
            subject="poisson_ratio",
            source=_MATERIAL_SOURCE,
        )
    e = elastic_modulus.to("MPa").magnitude
    t = thickness.to("mm").magnitude
    b = width.to("mm").magnitude
    if t <= 0 or b <= 0:
        raise _plate_refusal(
            "thickness and width must be positive",
            subject="thickness and width",
            source=_GEOMETRY_SOURCE,
        )
    sigma = buckling_coefficient * pi**2 * e / (12.0 * (1.0 - poisson_ratio**2)) * (t / b) ** 2
    return Quantity(magnitude=sigma, unit="MPa")


def plate_shear_buckling_coefficient(*, aspect_ratio: float) -> float:
    """The shear-buckling coefficient k_s of a simply-supported rectangular plate.

    A plate loaded in edge *shear* (a beam web under shear, say) buckles in a
    diagonal pattern at a critical stress k_s·π²·E/(12(1−ν²))·(t/b)² — the same form
    as :func:`plate_buckling_stress`, but with the shear coefficient in place of the
    compression one. For a simply-supported plate that coefficient has a closed form
    in the panel aspect ratio a/b (long side over short side, ≥ 1):

        k_s = 5.34 + 4·(b/a)²   (a ≥ b)

    so a very long panel tends to k_s = 5.34 and a square one to 9.34 — closer web
    stiffeners (smaller a/b) raise the buckling stress. Pass the result as the
    ``buckling_coefficient`` to :func:`plate_buckling_stress`. ``aspect_ratio`` a/b
    must be at least 1 (orient the panel so the loaded pair is the longer). Returns
    the dimensionless k_s.
    """
    require_finite(aspect_ratio, name="aspect_ratio")
    if aspect_ratio < 1:
        raise _plate_refusal(
            f"aspect_ratio (long side / short side) must be at least 1; got {aspect_ratio}",
            subject="aspect_ratio",
            source=_GEOMETRY_SOURCE,
        )
    return 5.34 + 4.0 / aspect_ratio**2


def plate_compression_buckling_coefficient(*, aspect_ratio: float) -> float:
    """The compression-buckling coefficient k of a simply-supported plate.

    A rectangular plate simply supported on all edges and pushed edgewise buckles
    into m half-waves along its loaded length; the critical coefficient is the value
    of (m·b/a + a/(m·b))² for the integer m that minimises it — the plate picks the
    wave count that buckles soonest. For a loaded length a and unloaded width b
    (``aspect_ratio`` γ = a/b), k = min over m of (m/γ + γ/m)². The minimum touches
    4 whenever γ is an integer (the plate buckles into γ square-ish cells) and rises
    only slightly between, so a long plate sits essentially at k = 4. Pass the result
    as the ``buckling_coefficient`` to :func:`plate_buckling_stress`. ``aspect_ratio``
    must be positive. Returns the dimensionless k (≥ 4).
    """
    require_finite(aspect_ratio, name="aspect_ratio")
    if aspect_ratio <= 0:
        raise _plate_refusal(
            f"aspect_ratio must be positive; got {aspect_ratio}",
            subject="aspect_ratio",
            source=_GEOMETRY_SOURCE,
        )
    gamma = aspect_ratio
    # k(m) = (m/gamma + gamma/m)^2 is minimised near m = gamma; scan the integers
    # bracketing it (one below, one above) and take the least.
    lower = max(1, int(gamma))
    best = min((m / gamma + gamma / m) ** 2 for m in (lower, lower + 1))
    return best
