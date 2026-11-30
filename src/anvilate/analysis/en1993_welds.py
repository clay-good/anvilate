"""T1 Eurocode 3 fillet welds: EN 1993-1-8 §4.5.3, by the declared method.

EN 1993-1-8 gives **two** ways to check a fillet weld, and they disagree about one loaded
across its length. :class:`FilletWeldMethod` is a required argument with no default, so a
utilisation always belongs to a method somebody named.

**The directional method** (§4.5.3.2) resolves the force onto the throat and checks two
inequalities. Both must hold:

    √(σ⊥² + 3·(τ⊥² + τ∥²)) ≤ f_u/(β_w·γ_M2)
    σ⊥                      ≤ 0,9·f_u/γ_M2

σ∥, the normal stress *along* the weld axis, is in neither.

**The simplified method** (§4.5.3.3) ignores direction. The resultant force per unit length
is held to F_w,Rd = f_vw,d·a, with f_vw,d = f_u/(√3·β_w·γ_M2). The resultant of the three
throat stresses is that force divided by a, so both methods read the same three components.

A weld loaded along its length gets the same answer from both. One loaded square across it
is √3/√2 = 1,22 times stronger by the directional method.

**The 0,9 is sourced, and it matters away from the ordinary joint.** On an equal-leg fillet
loaded square to its axis, σ⊥ = τ⊥ and the first inequality governs at every grade. The
second governs once the shear on the throat is small beside σ⊥: at S235, below about half of
f_u/γ_M2. The first inequality alone would allow σ⊥ up to f_u/(β_w·γ_M2), which at S235 is
1,25·f_u/γ_M2.

f_u is the **weaker part joined**'s nominal ultimate strength, and β_w belongs to its grade
(Table 4.1). Grades above S460 are in EN 1993-1-12, which uses the filler metal's strength
instead; they are not carried here.

**A compressive σ⊥ is checked by its magnitude.** The printed second inequality is one-sided
and a negative σ⊥ would always meet it. Taking the magnitude can only raise the utilisation.

**What is deliberately not here**: the minimum throat, the minimum and effective lengths, and
the long-lap reduction β_Lw. None of them has been read from a source, so the ``length``
given to :func:`fillet_weld_throat_components` must already be the weld's effective length,
and a passing utilisation says nothing about those rules.

**Source, read rather than recalled.** EN 1993-1-8 is copyrighted and is not bundled.

- Both methods, by clause number, are read from A.M. Gresnigt,
  [*Design rules for fillet welds in Eurocode 3 and AISC*](https://repository.tudelft.nl/file/File_30d99fd2-af2e-43c9-bf1f-e8eeb97e0a55)
  (Eurosteel 2014, Naples), Eqs. (1) to (6) and Table 1, with the equations read as images.
- Table 4.1's β_w, including S275's, and the first inequality are read from the European
  Commission JRC report
  [*Eurocodes: Background and Applications — Design of Steel Buildings*](https://orbi.uliege.be/bitstream/2268/194798/1/Eurocodes%20Background&applications%20design%20of%20steel%20buildings.pdf),
  chapter 2 (F. Wald), Table 2.8 and Eq. (2.14).

**Two places where the sources do not agree**, each recorded rather than smoothed over:

1. The JRC report prints the second inequality **without** the 0,9. Gresnigt prints it with
   the 0,9, and so does Dlubal's
   [knowledge-base article 001469](https://www.dlubal.com/en/support-and-learning/support/knowledge-base/001469),
   which cites EN 1993-1-8:2005 + AC:2009. This module uses 0,9, which is also the smaller
   limit. No source read works a number through this inequality.
2. Gresnigt's Table 1 prints the full-strength throat for S420 as 0,75·t. The f_y and
   f_w.u.end in the same column give 0,714·t. Every other cell for grades up to S460 follows
   from its column, so that one is not anchored on.

**The edition** is EN 1993-1-8:2005. γ_M2 is a nationally determined parameter and, like
every partial factor in this pack, an argument with no default.
"""

from __future__ import annotations

from enum import StrEnum
from math import hypot, isfinite, sqrt

from ..refusal import RefusalError, Remedy
from ..units import Quantity

__all__ = [
    "FilletWeldMethod",
    "WeldedSteelGrade",
    "weld_correlation_factor",
    "fillet_weld_design_shear_strength",
    "fillet_weld_throat_components",
    "fillet_weld_utilisations",
]

_METHOD_SOURCE = "the design basis, which states the fillet weld method"
_GRADE_SOURCE = "the steel grade of the weaker part joined, from its material certificate"
_GEOMETRY_SOURCE = "the weld's throat and effective length on the drawing"
_LOAD_SOURCE = "the design force the weld transmits, from the structural analysis"
_ANNEX_SOURCE = "the National Annex, or EN 1993-1-8's recommended value where it defers"

#: The second directional inequality's coefficient; see the module docstring on its sources.
_NORMAL_STRESS_SHARE = 0.9


class _En1993WeldInputError(RefusalError, ValueError):
    """An EN 1993-1-8 weld input that cannot be used without correction."""


def _refuse(message: str, *, subject: str, source: str) -> _En1993WeldInputError:
    return _En1993WeldInputError(
        message, remedies=(Remedy(action="replace", subject=subject, source=source),)
    )


class FilletWeldMethod(StrEnum):
    """EN 1993-1-8 §4.5.3's two methods. They disagree, so the design declares one."""

    DIRECTIONAL = "directional"
    SIMPLIFIED = "simplified"


class WeldedSteelGrade(StrEnum):
    """The grades EN 1993-1-8 Table 4.1 gives a correlation factor for."""

    S235 = "S235"
    S275 = "S275"
    S355 = "S355"
    S420 = "S420"
    S460 = "S460"


#: EN 1993-1-8 Table 4.1, β_w by the grade of the weaker part joined.
_CORRELATION_FACTORS: dict[str, float] = {
    "S235": 0.80,
    "S275": 0.85,
    "S355": 0.90,
    "S420": 1.00,
    "S460": 1.00,
}


def _quantity(value: object, name: str, dimension: str, unit: str, *, source: str) -> float:
    if not isinstance(value, Quantity) or not value.has_dimension(dimension):
        raise _refuse(
            f"{name} must be a {dimension} quantity; got {value!r}", subject=name, source=source
        )
    magnitude = value.to(unit).magnitude
    if not isfinite(magnitude):
        raise _refuse(f"{name} must be finite; got {value}", subject=name, source=source)
    return magnitude


def _positive(value: object, name: str, dimension: str, unit: str, *, source: str) -> float:
    magnitude = _quantity(value, name, dimension, unit, source=source)
    if magnitude <= 0:
        raise _refuse(f"{name} must be positive; got {value}", subject=name, source=source)
    return magnitude


def _number(value: object, name: str, *, source: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _refuse(f"{name} must be a number; got {value!r}", subject=name, source=source)
    if not isfinite(value):
        raise _refuse(f"{name} must be finite; got {value}", subject=name, source=source)
    return float(value)


def _strength_inputs(
    ultimate_strength: object, correlation_factor: object, partial_factor_m2: object
) -> tuple[float, float, float]:
    """(f_u in MPa, β_w, γ_M2), each refused by name when it cannot be used."""
    ultimate = _positive(
        ultimate_strength, "ultimate_strength", "[pressure]", "MPa", source=_GRADE_SOURCE
    )
    beta = _number(correlation_factor, "correlation_factor", source=_GRADE_SOURCE)
    low, high = min(_CORRELATION_FACTORS.values()), max(_CORRELATION_FACTORS.values())
    if not low <= beta <= high:
        raise _refuse(
            f"correlation_factor must lie in [{low}, {high}], the range of EN 1993-1-8 "
            f"Table 4.1; got {beta}",
            subject="correlation_factor",
            source=_GRADE_SOURCE,
        )
    gamma = _number(partial_factor_m2, "partial_factor_m2", source=_ANNEX_SOURCE)
    if gamma < 1.0:
        raise _refuse(
            f"partial_factor_m2 must be at least 1; got {gamma}. A factor below 1 raises a "
            "resistance above its characteristic value",
            subject="partial_factor_m2",
            source=_ANNEX_SOURCE,
        )
    return ultimate, beta, gamma


def weld_correlation_factor(*, grade: WeldedSteelGrade) -> float:
    """β_w from EN 1993-1-8 Table 4.1, for the weaker part joined.

    It rises from 0,80 at S235 to 1,00 at S420 and S460, and it divides. A stronger steel can
    therefore give a weaker weld: f_u/β_w is 566,7 N/mm² at S355 (f_u = 510) and 520 N/mm² at
    S420.
    """
    if not isinstance(grade, WeldedSteelGrade):
        raise _refuse(
            f"grade must be a WeldedSteelGrade; got {grade!r}. EN 1993-1-8 Table 4.1 covers "
            + ", ".join(member.value for member in WeldedSteelGrade),
            subject="grade",
            source=_GRADE_SOURCE,
        )
    return _CORRELATION_FACTORS[grade.value]


def fillet_weld_design_shear_strength(
    *, ultimate_strength: Quantity, correlation_factor: float, partial_factor_m2: float
) -> Quantity:
    """f_vw,d = f_u/(√3·β_w·γ_M2) (EN 1993-1-8 §4.5.3.3), the simplified method's strength.

    Multiplied by the throat a, it is the resistance F_w,Rd per unit length of weld.
    """
    ultimate, beta, gamma = _strength_inputs(
        ultimate_strength, correlation_factor, partial_factor_m2
    )
    return Quantity(magnitude=ultimate / (sqrt(3.0) * beta * gamma), unit="MPa")


def fillet_weld_throat_components(
    *,
    transverse_force: Quantity,
    parallel_force: Quantity,
    length: Quantity,
    throat: Quantity,
) -> tuple[Quantity, Quantity, Quantity]:
    """(σ⊥, τ⊥, τ∥) on the throat of an equal-leg fillet (EN 1993-1-8 §4.5.3.2).

    ``transverse_force`` acts square to the weld axis and **along one leg**. The throat lies
    at 45° to that leg, so the force splits equally: σ⊥ = τ⊥ = F/(√2·a·l). A transverse force
    at any other angle, or an unequal-leg weld, splits differently and must be resolved by
    the caller. ``parallel_force`` acts along the weld axis, giving τ∥ = F/(a·l).

    Both forces are what **one** weld carries, so a pair of welds shares its load before this
    is called. ``length`` is the effective length, which this module does not derive.
    """
    transverse = _quantity(
        transverse_force, "transverse_force", "[force]", "N", source=_LOAD_SOURCE
    )
    parallel = _quantity(parallel_force, "parallel_force", "[force]", "N", source=_LOAD_SOURCE)
    if transverse == 0 and parallel == 0:
        raise _refuse(
            "transverse_force and parallel_force are both zero, so the weld carries nothing "
            "to resolve",
            subject="transverse_force",
            source=_LOAD_SOURCE,
        )
    area = _positive(length, "length", "[length]", "mm", source=_GEOMETRY_SOURCE) * _positive(
        throat, "throat", "[length]", "mm", source=_GEOMETRY_SOURCE
    )
    across = transverse / (sqrt(2.0) * area)
    return (
        Quantity(magnitude=across, unit="MPa"),
        Quantity(magnitude=across, unit="MPa"),
        Quantity(magnitude=parallel / area, unit="MPa"),
    )


def fillet_weld_utilisations(
    *,
    method: FilletWeldMethod,
    normal_perpendicular: Quantity,
    shear_perpendicular: Quantity,
    shear_parallel: Quantity,
    ultimate_strength: Quantity,
    correlation_factor: float,
    partial_factor_m2: float,
) -> dict[str, float]:
    """Each check of the declared method, as demand over limit (EN 1993-1-8 §4.5.3).

    The weld passes when **every** value is at most 1. The directional method returns
    ``combined`` and ``normal``, its two inequalities. The simplified method returns
    ``resultant``, the only check it has.

    The three stresses act on the throat: σ⊥, τ⊥ and τ∥, from
    :func:`fillet_weld_throat_components` or the caller's own resolution. Their signs do not
    change the result.
    """
    if not isinstance(method, FilletWeldMethod):
        raise _refuse(
            f"method must be a FilletWeldMethod; got {method!r}. EN 1993-1-8 gives two, the "
            "directional method of 4.5.3.2 and the simplified method of 4.5.3.3, and they "
            "disagree, so the design declares one",
            subject="method",
            source=_METHOD_SOURCE,
        )
    sigma = abs(
        _quantity(
            normal_perpendicular, "normal_perpendicular", "[pressure]", "MPa", source=_LOAD_SOURCE
        )
    )
    tau_across = _quantity(
        shear_perpendicular, "shear_perpendicular", "[pressure]", "MPa", source=_LOAD_SOURCE
    )
    tau_along = _quantity(
        shear_parallel, "shear_parallel", "[pressure]", "MPa", source=_LOAD_SOURCE
    )
    ultimate, beta, gamma = _strength_inputs(
        ultimate_strength, correlation_factor, partial_factor_m2
    )
    if method is FilletWeldMethod.SIMPLIFIED:
        resultant = hypot(sigma, tau_across, tau_along)
        return {"resultant": resultant * sqrt(3.0) * beta * gamma / ultimate}
    combined = hypot(sigma, sqrt(3.0) * tau_across, sqrt(3.0) * tau_along)
    return {
        "combined": combined * beta * gamma / ultimate,
        "normal": sigma * gamma / (_NORMAL_STRESS_SHARE * ultimate),
    }
