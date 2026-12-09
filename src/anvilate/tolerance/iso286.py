"""ISO 286-1 standard tolerance grades (IT grades).

An ISO fit designation splits into two halves: a fundamental deviation letter
that fixes where the tolerance zone sits relative to the basic size (the ``H``
in ``H7``), and an IT grade number that fixes how wide the zone is (the ``7``).
This module resolves the grade half — the standard tolerance, the total width of
the zone — for a nominal size and IT grade from the encoded ISO 286-1 table,
with its citation. Fundamental deviations and full fit resolution (H7/g6 → limit
deviations) build on this table (see openspec/specs/tolerance-management/).
"""

from __future__ import annotations

from math import isnan
from typing import Literal

from pydantic import ConfigDict

from .._models import Provenance, RevalidatedModel, parse_yaml
from ..refusal import RefusalError, Remedy
from ..units import Quantity
from .general import ToleranceRangeError

_DRAWING_SOURCE = "the drawing's nominal size and its ISO 286 tolerance callout"


class _Iso286InputError(RefusalError, ValueError):
    """An ISO 286 fit input that cannot be used without correction."""


def _iso286_refusal(message: str, *, subject: str, source: str) -> _Iso286InputError:
    return _Iso286InputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


__all__ = [
    "StandardTolerance",
    "standard_tolerance",
    "LimitDeviations",
    "zone_limits",
    "Fit",
    "fit",
]


class StandardTolerance(RevalidatedModel):
    """A resolved ISO 286-1 standard tolerance: the zone width and its source."""

    model_config = ConfigDict(frozen=True)

    nominal: Quantity
    grade: int  # the IT grade number, e.g. 7 for IT7
    width: Quantity  # the standard tolerance (total width of the zone), a length
    size_range: str  # the ISO 286-1 range applied, e.g. "over 18 up to 30 mm"
    source: Provenance

    @property
    def designation(self) -> str:
        """The IT-grade designation, e.g. ``IT7``."""
        return f"IT{self.grade}"

    def __str__(self) -> str:
        return f"{self.nominal} IT{self.grade} = {self.width}"


def _parse_grade(grade: int | str) -> int:
    """Parse an IT grade from an int (``7``) or a string (``IT7`` / ``7``)."""
    if isinstance(grade, int):
        return grade
    token = grade.strip().upper()
    if token.startswith("IT"):
        token = token[2:]
    try:
        return int(token)
    except ValueError:
        raise _iso286_refusal(
            f"unrecognized IT grade {grade!r}; expected e.g. 7 or 'IT7'",
            subject="grade",
            source=_DRAWING_SOURCE,
        ) from None


_TABLE: dict | None = None


def _table() -> dict:
    global _TABLE
    if _TABLE is None:
        from importlib.resources import files

        text = (files("anvilate.tolerance") / "data" / "iso286_grades.yaml").read_text(
            encoding="utf-8"
        )
        _TABLE = parse_yaml(text)
    return _TABLE


def _range_label(low: float, up_to: float, first: bool) -> str:
    # The first range starts above 0; the rest are "over X".
    return f"up to {up_to:g} mm" if first else f"over {low:g} up to {up_to:g} mm"


def standard_tolerance(nominal: Quantity, grade: int | str) -> StandardTolerance:
    """Resolve the ISO 286-1 standard tolerance (IT grade width) for ``nominal``.

    ``nominal`` must be a length; ``grade`` is an IT grade as an int (``7``) or a
    string (``"IT7"`` / ``"7"``). Raises :class:`ToleranceRangeError` if the
    nominal is at or below zero, beyond the table's maximum, or if the grade is
    not encoded (only IT5–IT16 are). Raises :class:`ValueError` for a malformed
    grade string.
    """
    if not isinstance(nominal, Quantity):
        raise _iso286_refusal(
            f"nominal must be a [length] quantity; got {nominal!r}",
            subject="nominal",
            source=_DRAWING_SOURCE,
        )
    if not nominal.has_dimension("[length]"):
        raise ToleranceRangeError(
            f"standard tolerance needs a length; got {nominal.dimensionality} ({nominal})",
            action="replace",
            subject=f"the ISO 286 basic size {nominal}",
            source="a positive length quantity governed by ISO 286-1",
        )
    it = _parse_grade(grade)
    doc = _table()
    magnitude = nominal.to("mm").magnitude
    if isnan(magnitude):
        # NaN fails every comparison below, so it fell through the range table and was
        # refused as exceeding the 500 mm maximum, which it does not.
        raise ToleranceRangeError(
            f"basic size must be a number; got {nominal}",
            action="replace",
            subject=f"the ISO 286 basic size {nominal}",
            source=f"a positive basic size governed by {doc['dataset']['source']}",
        )
    if magnitude <= 0:
        raise ToleranceRangeError(
            f"basic size must be greater than 0 mm; got {nominal}",
            action="replace",
            subject=f"the ISO 286 basic size {nominal}",
            source=f"a positive basic size governed by {doc['dataset']['source']}",
        )
    low = 0.0
    for index, row in enumerate(doc["ranges"]):
        up_to = float(row["up_to_mm"])
        if magnitude <= up_to:
            widths = row["it"]
            if it not in widths:
                grades = ", ".join(f"IT{g}" for g in sorted(widths))
                raise ToleranceRangeError(
                    f"IT{it} is not in the encoded ISO 286-1 table (have {grades})",
                    action="select",
                    subject=f"the tolerance grade IT{it} for basic size {nominal}",
                    source=f"an encoded grade in {doc['dataset']['source']}: {grades}",
                )
            return StandardTolerance(
                nominal=nominal,
                grade=it,
                width=Quantity(magnitude=float(widths[it]) / 1000.0, unit="mm"),
                size_range=_range_label(low, up_to, first=index == 0),
                source=doc["dataset"]["source"],
            )
        low = up_to
    raise ToleranceRangeError(
        f"{nominal} exceeds ISO 286-1's {doc['max_nominal_mm']:g} mm maximum "
        "for this table; needs an explicit tolerance",
        action="declare",
        subject=f"an explicit tolerance for the {nominal} basic size",
        source=(
            f"the design requirement or drawing because {doc['dataset']['source']} "
            "does not cover it"
        ),
    )


# --- Limit deviations for a tolerance zone ---
#
# A full ISO 286 zone designation (H7, g6, ...) is a fundamental-deviation letter
# plus an IT grade. The letter fixes the deviation closest to the basic size; the
# grade fixes the zone width. The H hole and h shaft are the basis zones: their
# fundamental deviation is exactly zero by definition. The clearance letters
# d/e/f/g carry a negative shaft deviation `es` (drawn from the encoded table),
# and their uppercase holes mirror it through the ISO 286 general rule EI = -es.
# The js/JS zones straddle the basic size symmetrically (±IT/2). m/n/p carry a
# positive shaft deviation `ei` that lifts the zone above the basic size (the
# transition/interference side); their uppercase holes M/N/P take the ISO 286
# special rule ES = -ei + Δ, where the grade-dependent delta correction
# Δ = IT_n − IT_(n−1) is computed from the encoded IT-grade table. The k shaft
# carries a grade-banded `ei` (nonzero only for IT4–IT7, zero elsewhere), and its
# K hole follows the same delta rule (capped at IT7). The finer-stepped
# interference shafts r and s (and their R/S holes, via the delta rule capped at
# IT7) resolve up to 50 mm, where the coarse diameter steps are exact; the heavier
# interference shaft u (and its U hole) resolves the same way up to 18 mm, where
# its coarse steps are still exact. The grade-dependent letter j and t (and r/s/u
# above their exact bound) land as the table grows.

_BASIS_LETTERS = {"h"}  # zero fundamental deviation; no table lookup needed
_CLEARANCE_LETTERS = {"d", "e", "f", "g"}  # negative shaft `es`, encoded below
_SYMMETRIC_LETTERS = {"js"}  # zone centered on the basic size, ±IT/2
_INTERFERENCE_LETTERS = {"m", "n", "p"}  # positive shaft `ei`; holes via delta rule
_GRADE_DEP_LETTERS = {"k"}  # grade-banded shaft `ei` (nonzero IT4–IT7 only); hole via delta
_FINE_SHAFT_LETTERS = {"r", "s", "u"}  # finer-stepped interference shafts; exact only to a bound
_ENCODED_LETTERS = (
    _BASIS_LETTERS
    | _CLEARANCE_LETTERS
    | _SYMMETRIC_LETTERS
    | _INTERFERENCE_LETTERS
    | _GRADE_DEP_LETTERS
    | _FINE_SHAFT_LETTERS
)

# The finer-stepped interference shafts split into finer diameter steps than the
# encoded table carries above a per-letter bound; below it their deviation is
# constant across each coarse step, so the tabulated value is exact. r/s hold to
# 50 mm; the heavier u holds only to 18 mm (it splits the 18-30 coarse step into
# 18-24/24-30). Both the shaft and its uppercase hole resolve only within the
# letter's bound.
_FINE_SHAFT_MAX_MM = {"r": 50.0, "s": 50.0, "u": 18.0}

# The k shaft carries its tabulated `ei` only for grades IT4 through IT7; for
# every other grade its fundamental deviation is zero.
_K_GRADE_BAND = range(4, 8)

# The ISO 286 special rule ES = -ei + Δ holds for the M and N holes up to IT8 and
# the K/P/R/S/U holes up to IT7. The K hole cap keeps its k-shaft ei inside the k
# grade band (IT4–IT7); the R/S/U holes inherit their shafts' diameter bound
# (r/s <= 50 mm, u <= 18 mm). Below IT6 the correction Δ = IT_n − IT_(n−1) would
# need IT_(n−1) beneath the encoded IT5, so IT6 is the finest hole grade resolved
# here.
_HOLE_MAX_GRADE = {"m": 8, "n": 8, "p": 7, "k": 7, "r": 7, "s": 7, "u": 7}
_HOLE_MIN_GRADE = 6


_DEVIATIONS: dict | None = None


def _deviation_table() -> dict:
    global _DEVIATIONS
    if _DEVIATIONS is None:
        from importlib.resources import files

        text = (files("anvilate.tolerance") / "data" / "iso286_deviations.yaml").read_text(
            encoding="utf-8"
        )
        _DEVIATIONS = parse_yaml(text)
    return _DEVIATIONS


def _fundamental_dev(key: str, letter: str, nominal_mm: float) -> float:
    """The tabulated fundamental deviation (mm) for a shaft letter.

    ``key`` selects the deviation kind: ``"es"`` (clearance letters, <= 0) or
    ``"ei"`` (transition/interference letters, >= 0). ``letter`` is the lowercase
    letter; ``nominal_mm`` is the basic size in mm, already validated in range by
    :func:`standard_tolerance`.
    """
    for row in _deviation_table()["ranges"]:
        if nominal_mm <= float(row["up_to_mm"]):
            return float(row[key][letter]) / 1000.0
    # The caller refuses a nominal past the table's last range, so a row always matches.
    raise AssertionError(
        "nominal beyond deviation table"
    )  # pragma: no cover - a row always matches


def _delta_correction(letter: str, grade: int, nominal: Quantity) -> float:
    """The ISO 286 delta correction Δ = IT_n − IT_(n−1) (mm) for a special-rule hole.

    The uppercase transition/interference holes K/M/N/P/R/S take their fundamental
    deviation from the shaft's ``ei`` by the rule ES = -ei + Δ. That rule holds
    for M/N up to IT8 and K/P/R/S up to IT7; finer than IT6 the correction would
    need IT_(n−1) below the encoded IT5, and coarser than the letter's cap leaves
    the rule's validity — both raise :class:`ToleranceRangeError`.
    """
    cap = _HOLE_MAX_GRADE[letter]
    if grade < _HOLE_MIN_GRADE or grade > cap:
        up = letter.upper()
        raise ToleranceRangeError(
            f"the delta-corrected hole '{up}{grade}' is out of range; the encoded "
            f"ISO 286 special rule covers {up}{_HOLE_MIN_GRADE} through {up}{cap}",
            action="select",
            subject=f"the ISO 286 hole zone {up}{grade}",
            source=(
                f"the {up}{_HOLE_MIN_GRADE} through {up}{cap} special-rule band in "
                f"{_deviation_table()['dataset']['source']}"
            ),
        )
    it_n = standard_tolerance(nominal, grade).width.to("mm").magnitude
    it_prev = standard_tolerance(nominal, grade - 1).width.to("mm").magnitude
    return it_n - it_prev


class LimitDeviations(RevalidatedModel):
    """Resolved limit deviations for an ISO 286 tolerance zone.

    ``upper`` and ``lower`` are the signed deviations from the basic size (ES/EI
    for a hole, es/ei for a shaft). The permitted feature size runs from
    ``nominal + lower`` to ``nominal + upper``.
    """

    model_config = ConfigDict(frozen=True)

    nominal: Quantity
    designation: str  # the zone, e.g. "H7" or "h6"
    hole: bool  # True for a hole (uppercase letter), False for a shaft
    grade: int
    upper: Quantity  # ES (hole) / es (shaft), signed, a length
    lower: Quantity  # EI (hole) / ei (shaft), signed, a length
    size_range: str
    source: Provenance

    @property
    def width(self) -> Quantity:
        """The total width of the tolerance zone (``upper - lower``)."""
        return Quantity(
            magnitude=self.upper.to("mm").magnitude - self.lower.to("mm").magnitude,
            unit="mm",
        )

    @property
    def min_size(self) -> Quantity:
        """The smallest permitted feature size (``nominal + lower``)."""
        return Quantity(
            magnitude=self.nominal.to("mm").magnitude + self.lower.to("mm").magnitude,
            unit="mm",
        )

    @property
    def max_size(self) -> Quantity:
        """The largest permitted feature size (``nominal + upper``)."""
        return Quantity(
            magnitude=self.nominal.to("mm").magnitude + self.upper.to("mm").magnitude,
            unit="mm",
        )

    def __str__(self) -> str:
        u = self.upper.to("mm").magnitude
        low = self.lower.to("mm").magnitude
        return f"{self.nominal} {self.designation} ({u:+.3f} / {low:+.3f} mm)"


def _parse_designation(designation: str) -> tuple[str, str]:
    """Split a zone designation into its letter(s) and grade, e.g. ``H7`` →
    ``("H", "7")``. Raises :class:`ValueError` if either part is missing."""
    token = designation.strip()
    cut = 0
    while cut < len(token) and token[cut].isalpha():
        cut += 1
    letter, grade = token[:cut], token[cut:]
    if not letter or not grade:
        raise _iso286_refusal(
            f"malformed ISO 286 zone {designation!r}; expected a letter and grade, e.g. 'H7'",
            subject="designation",
            source=_DRAWING_SOURCE,
        )
    return letter, grade


def zone_limits(designation: str, nominal: Quantity) -> LimitDeviations:
    """Resolve the limit deviations for an ISO 286 tolerance zone at ``nominal``.

    ``designation`` is a fundamental-deviation letter plus an IT grade, e.g.
    ``"H7"`` (hole), ``"h6"`` (shaft), ``"g6"``, ``"js6"``, or ``"p6"``. The H/h
    basis zones, the clearance letters d/e/f/g, and js/JS resolve in both cases;
    the transition/interference letters m/n/p resolve on the shaft side at any
    grade, and on the hole side (M/N/P) via the ISO 286 delta rule for M/N up to
    IT8 and P up to IT7. The k transition shaft resolves at any grade (its
    grade-banded deviation collapsing to zero outside IT4–IT7), and its K hole
    resolves via the delta rule up to IT7. The r/s interference zones resolve up
    to 50 mm nominal, and the heavier u zone up to 18 mm — the shaft at any grade,
    the R/S/U hole via the delta rule up to IT7. Any other letter raises
    :class:`ToleranceRangeError`, as does a delta-corrected hole outside its grade
    band or an r/s/u zone above its exact bound. Raises
    :class:`ValueError` for a malformed
    designation, and :class:`ToleranceRangeError` for an out-of-range nominal or
    ungraded IT grade (via :func:`standard_tolerance`).
    """
    letter, grade = _parse_designation(designation)
    base = letter.lower()
    if base not in _ENCODED_LETTERS:
        encoded = ", ".join(sorted(_ENCODED_LETTERS))
        raise ToleranceRangeError(
            f"fundamental deviation for zone '{letter}' is not yet encoded; "
            f"the encoded letters are {encoded} (each with its uppercase hole form)",
            action="select",
            subject=f"the ISO 286 zone {letter!r}",
            source=f"an encoded zone in {_deviation_table()['dataset']['source']}: {encoded}",
        )
    grade_tol = standard_tolerance(nominal, grade)
    hole = letter.isupper()
    it = grade_tol.width.to("mm").magnitude
    nominal_mm = nominal.to("mm").magnitude
    if base in _SYMMETRIC_LETTERS:
        # js/JS: the zone straddles the basic size, es = +IT/2, ei = -IT/2.
        upper_mm, lower_mm = it / 2.0, -it / 2.0
    elif base in _INTERFERENCE_LETTERS:
        ei = _fundamental_dev("ei", base, nominal_mm)
        if hole:
            # Hole (ISO 286 special rule): ES = -ei + Δ, and EI = ES - IT.
            delta = _delta_correction(base, grade_tol.grade, nominal)
            es = -ei + delta
            upper_mm, lower_mm = es, es - it
        else:
            # Shaft: ei is the lower deviation, es = ei + IT.
            upper_mm, lower_mm = ei + it, ei
    elif base in _GRADE_DEP_LETTERS:
        # k shaft: ei is tabulated only for grades IT4–IT7, else zero.
        ei = _fundamental_dev("ei", base, nominal_mm) if grade_tol.grade in _K_GRADE_BAND else 0.0
        if hole:
            # Hole (ISO 286 special rule): ES = -ei + Δ, EI = ES - IT. Capped at IT7
            # (see _HOLE_MAX_GRADE), so the k shaft's ei is always in its nonzero band.
            delta = _delta_correction(base, grade_tol.grade, nominal)
            es = -ei + delta
            upper_mm, lower_mm = es, es - it
        else:
            # Shaft: ei is the lower deviation, es = ei + IT.
            upper_mm, lower_mm = ei + it, ei
    elif base in _FINE_SHAFT_LETTERS:
        max_mm = _FINE_SHAFT_MAX_MM[base]
        if nominal_mm > max_mm:
            raise ToleranceRangeError(
                f"the {base} zone is encoded only up to {max_mm:g} mm, "
                f"where the coarse diameter steps are exact; {nominal} needs the "
                "finer-stepped table",
                action="supply",
                subject=f"the finer-stepped ISO 286 {letter}{grade_tol.grade} zone at {nominal}",
                source=f"an ISO 286 table extending {_deviation_table()['dataset']['source']}",
            )
        ei = _fundamental_dev("ei", base, nominal_mm)
        if hole:
            # Hole (ISO 286 special rule): ES = -ei + Δ, EI = ES - IT. Capped at IT7.
            delta = _delta_correction(base, grade_tol.grade, nominal)
            es = -ei + delta
            upper_mm, lower_mm = es, es - it
        else:
            # Shaft: ei is the lower deviation, es = ei + IT.
            upper_mm, lower_mm = ei + it, ei
    else:
        es = 0.0 if base in _BASIS_LETTERS else _fundamental_dev("es", base, nominal_mm)
        # Shaft: es is the upper deviation, ei = es - IT. Hole (general rule): the
        # fundamental deviation EI = -es, and ES = EI + IT.
        upper_mm, lower_mm = (-es + it, -es) if hole else (es, es - it)
    # Adding 0.0 collapses the -0.0 that -es yields when es == 0 (the H/h basis),
    # so a zero deviation renders "+0.000", not "-0.000".
    upper = Quantity(magnitude=upper_mm + 0.0, unit="mm")
    lower = Quantity(magnitude=lower_mm + 0.0, unit="mm")
    return LimitDeviations(
        nominal=nominal,
        designation=f"{letter}{grade_tol.grade}",
        hole=hole,
        grade=grade_tol.grade,
        upper=upper,
        lower=lower,
        size_range=grade_tol.size_range,
        source=grade_tol.source,
    )


# --- Fits: a hole zone mated with a shaft zone ---


class Fit(RevalidatedModel):
    """A resolved ISO 286 fit: a hole zone mated with a shaft zone.

    Clearance is measured as hole size minus shaft size, so a positive value is
    a gap and a negative value is interference. ``min_clearance`` pairs the
    smallest hole with the largest shaft; ``max_clearance`` the largest hole with
    the smallest shaft.
    """

    model_config = ConfigDict(frozen=True)

    nominal: Quantity
    designation: str  # e.g. "H7/h6"
    hole: LimitDeviations
    shaft: LimitDeviations
    min_clearance: Quantity  # signed; negative => interference
    max_clearance: Quantity  # signed
    kind: Literal["clearance", "transition", "interference"]
    source: Provenance

    def satisfies_clearance(self, min_required: Quantity, max_required: Quantity) -> bool:
        """Whether the fit's whole clearance range falls within a required band.

        Passes only when the worst cases both fit: the tightest clearance
        (``min_clearance``) is at least ``min_required`` and the loosest
        (``max_clearance``) is at most ``max_required``. Both bounds must be
        lengths, else :class:`ToleranceRangeError`.
        """
        for bound in (min_required, max_required):
            if not bound.has_dimension("[length]"):
                raise ToleranceRangeError(
                    f"clearance requirement must be a length; got {bound.dimensionality} ({bound})",
                    action="replace",
                    subject=f"the clearance requirement {bound} for fit {self.designation}",
                    source="a length bound from the fit's design requirement",
                )
        lo = self.min_clearance.to("mm").magnitude
        hi = self.max_clearance.to("mm").magnitude
        return min_required.to("mm").magnitude <= lo and hi <= max_required.to("mm").magnitude

    def __str__(self) -> str:
        lo = self.min_clearance.to("mm").magnitude
        hi = self.max_clearance.to("mm").magnitude
        return f"{self.nominal} {self.designation} {self.kind} ({lo:+.3f} to {hi:+.3f} mm)"


def _clearance(hole_dev: Quantity, shaft_dev: Quantity) -> Quantity:
    return Quantity(
        magnitude=hole_dev.to("mm").magnitude - shaft_dev.to("mm").magnitude,
        unit="mm",
    )


def fit(designation: str, nominal: Quantity) -> Fit:
    """Resolve an ISO 286 fit ``"H7/h6"`` at ``nominal`` into its clearance range.

    ``designation`` is a hole zone and a shaft zone separated by ``/``. Both
    zones must resolve (see :func:`zone_limits`; only H/h basis zones are encoded
    so far). Raises :class:`ValueError` if the designation is malformed or the
    hole/shaft roles are swapped, and propagates :class:`ToleranceRangeError`
    from the zone lookups.
    """
    parts = [p for p in designation.split("/") if p.strip()]
    if len(parts) != 2:
        raise _iso286_refusal(
            f"malformed fit {designation!r}; expected a hole and shaft zone, e.g. 'H7/h6'",
            subject="designation",
            source=_DRAWING_SOURCE,
        )
    hole = zone_limits(parts[0].strip(), nominal)
    shaft = zone_limits(parts[1].strip(), nominal)
    if not hole.hole or shaft.hole:
        raise _iso286_refusal(
            f"fit {designation!r} must be hole/shaft (uppercase then lowercase), e.g. 'H7/h6'",
            subject="designation",
            source=_DRAWING_SOURCE,
        )
    min_clearance = _clearance(hole.lower, shaft.upper)
    max_clearance = _clearance(hole.upper, shaft.lower)
    if min_clearance.magnitude >= 0:
        kind: Literal["clearance", "transition", "interference"] = "clearance"
    elif max_clearance.magnitude <= 0:
        kind = "interference"
    else:
        kind = "transition"
    return Fit(
        nominal=nominal,
        designation=f"{hole.designation}/{shaft.designation}",
        hole=hole,
        shaft=shaft,
        min_clearance=min_clearance,
        max_clearance=max_clearance,
        kind=kind,
        source=hole.source,
    )
