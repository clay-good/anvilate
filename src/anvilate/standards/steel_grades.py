"""Nominal steel strengths by grade and thickness, as EN 1993-1-1 Table 3.1 gives them.

A resistance to EN 1993-1-1 is ``…·f_y/γ_M0``, and ``f_y`` is not a property of the grade alone:
it falls with the element's thickness (a 60 mm S355 flange yields at 335 MPa, not 355). This
module turns a grade designation and a thickness into the nominal ``f_y`` and ``f_u`` that
Table 3.1 states, so a caller reads them from the standard rather than typing them by hand.

:func:`default_steel_grade_table` is the bundled table (``data/en_steel_grades.yaml``). The
hot-rolled structural grades S235-S460 are carried; see the data file for what is not.
"""

from __future__ import annotations

import difflib
import re
from functools import cache
from math import isfinite

from pydantic import ConfigDict, model_validator

from .._models import Named, Provenance, RevalidatedModel, parse_yaml
from ..refusal import RefusalError, Remedy
from ..units import Quantity

__all__ = [
    "StrengthBand",
    "SteelGrade",
    "SteelGradeTable",
    "UnknownSteelGradeError",
    "canonical_grade",
    "default_steel_grade_table",
]

_GRADE_SOURCE = "EN 1993-1-1 Table 3.1: a hot-rolled grade S235-S460, with its delivery condition"
_THICKNESS_SOURCE = "the element's nominal thickness; Table 3.1 covers up to 80 mm"


class _SteelGradeInputError(RefusalError, ValueError):
    """A steel-grade query that cannot be answered without correction."""


def _refuse(message: str, *, subject: str, source: str) -> _SteelGradeInputError:
    return _SteelGradeInputError(
        message, remedies=(Remedy(action="replace", subject=subject, source=source),)
    )


# A grade as people write it: ``S355``, ``S355 N`` or ``S355 NL`` (the low-temperature
# sub-grade shares the strengths of ``N``), in any spacing or case.
_GRADE = re.compile(r"\s{0,8}S\s{0,8}(\d{3})\s{0,8}(NL|ML|N|M)?\s{0,8}", re.IGNORECASE)


def canonical_grade(text: str) -> str | None:
    """``S355`` or ``S355 N`` for any spacing, case or sub-grade of an EN hot-rolled grade,
    or ``None`` for something else. ``s355nl`` is ``S355 N`` and ``S460 ML`` is ``S460 M``
    (the L sub-grades differ only in toughness, not in the nominal strengths Table 3.1 gives)."""
    match = _GRADE.fullmatch(text)
    if match is None:
        return None
    base = f"S{match.group(1)}"
    delivery = match.group(2)
    if delivery is None:
        return base
    return f"{base} {'N' if delivery.upper() in ('N', 'NL') else 'M'}"


class StrengthBand(RevalidatedModel):
    """One thickness band of a grade: elements up to ``max_thickness`` take these strengths."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_thickness: Quantity
    yield_strength: Quantity
    ultimate_strength: Quantity

    @model_validator(mode="after")
    def _a_physical_band(self) -> StrengthBand:
        for name, quantity, unit in (
            ("max_thickness", self.max_thickness, "mm"),
            ("yield_strength", self.yield_strength, "MPa"),
            ("ultimate_strength", self.ultimate_strength, "MPa"),
        ):
            magnitude = quantity.to(unit).magnitude
            if not (isfinite(magnitude) and magnitude > 0):
                raise _refuse(
                    f"{name} must be a positive, finite quantity; got {quantity}",
                    subject=name,
                    source=_GRADE_SOURCE,
                )
        if self.ultimate_strength.to("MPa").magnitude < self.yield_strength.to("MPa").magnitude:
            raise _refuse(
                f"ultimate_strength {self.ultimate_strength} is below yield_strength "
                f"{self.yield_strength}; a steel does not fail before it yields",
                subject="ultimate_strength",
                source=_GRADE_SOURCE,
            )
        return self

    def __str__(self) -> str:
        return (
            f"t ≤ {self.max_thickness}: f_y = {self.yield_strength}, f_u = {self.ultimate_strength}"
        )


class SteelGrade(RevalidatedModel):
    """One hot-rolled structural steel grade, with its strengths by thickness band."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    designation: Named
    standard: Provenance
    #: Bands in increasing thickness order; the first whose ``max_thickness`` a thickness does
    #: not exceed gives its strengths.
    bands: tuple[StrengthBand, ...]

    @model_validator(mode="after")
    def _bands_are_ordered(self) -> SteelGrade:
        if not self.bands:
            raise _refuse(
                f"grade {self.designation} lists no thickness bands",
                subject="bands",
                source=_GRADE_SOURCE,
            )
        thicknesses = [band.max_thickness.to("mm").magnitude for band in self.bands]
        if thicknesses != sorted(set(thicknesses)) or len(set(thicknesses)) != len(thicknesses):
            raise _refuse(
                f"grade {self.designation}'s bands must be in strictly increasing thickness "
                f"order; got {thicknesses} mm. `strength()` returns the first band a thickness "
                "falls in, so an out-of-order list would hand back the wrong strengths",
                subject="bands",
                source=_GRADE_SOURCE,
            )
        return self

    def strength(self, thickness: Quantity) -> tuple[Quantity, Quantity]:
        """The nominal ``(f_y, f_u)`` for an element of ``thickness``.

        Refuses a thickness beyond the thickest band (Table 3.1 stops at 80 mm; a thicker
        element is referred to its product standard), and a non-positive one.
        """
        t_mm = thickness.to("mm").magnitude
        if not t_mm > 0:
            raise _refuse(
                f"thickness {thickness} must be positive",
                subject="thickness",
                source=_THICKNESS_SOURCE,
            )
        for band in self.bands:
            if t_mm <= band.max_thickness.to("mm").magnitude + 1e-9:
                return band.yield_strength, band.ultimate_strength
        thickest = self.bands[-1].max_thickness
        raise _refuse(
            f"thickness {thickness} exceeds {thickest}, the thickest band Table 3.1 gives for "
            f"{self.designation}; read {self.standard} directly for a thicker element",
            subject="thickness",
            source=_THICKNESS_SOURCE,
        )

    def __str__(self) -> str:
        return f"{self.designation} ({self.standard}): {'; '.join(str(b) for b in self.bands)}"


class UnknownSteelGradeError(LookupError):
    """A grade the table does not hold, with the grades it nearly named."""

    def __init__(self, designation: str, suggestions: list[str]) -> None:
        self.designation = designation
        self.suggestions = suggestions
        hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else "."
        super().__init__(
            f"no record for steel grade {designation!r}{hint} This table holds the EN 1993-1-1 "
            "Table 3.1 hot-rolled structural grades S235-S460 (EN 10025-2/-3/-4)"
        )


class SteelGradeTable:
    """EN 1993-1-1 Table 3.1 steel grades keyed by designation (``S355``, ``S460 N``)."""

    def __init__(
        self,
        grades: dict[str, SteelGrade],
        *,
        name: str | None = None,
        source: str | None = None,
        version: str | None = None,
        retrieved: str | None = None,
    ) -> None:
        self._grades = grades
        self.dataset_name = name
        self.source = source
        self.version = version
        self.retrieved = retrieved

    def source_note(self) -> str | None:
        """The grade table's source and version, for a card's evidence trail."""
        if self.source is None or self.version is None:
            return None
        named = f"{self.dataset_name} " if self.dataset_name else ""
        retrieved = f", retrieved {self.retrieved}" if self.retrieved else ""
        return f"{self.source} [{named}v{self.version}{retrieved}]"

    def designations(self) -> list[str]:
        return sorted(self._grades)

    def get(self, designation: str) -> SteelGrade:
        """The grade ``designation`` names, in any spacing, case or sub-grade.

        Raises :class:`UnknownSteelGradeError`, with the grades it nearly named, for one the
        table does not hold.
        """
        key = canonical_grade(designation)
        if key is not None and key in self._grades:
            return self._grades[key]
        probe = key or designation.strip()[:16].upper()
        raise UnknownSteelGradeError(
            designation, difflib.get_close_matches(probe, self._grades, n=3, cutoff=0.4)
        )

    def __len__(self) -> int:
        return len(self._grades)


def _load_grades(text: str) -> tuple[dict[str, SteelGrade], dict]:
    doc = parse_yaml(text)
    dataset = doc["dataset"]
    grades: dict[str, SteelGrade] = {}
    for designation, record in doc["grades"].items():
        if canonical_grade(designation) != designation:
            raise ValueError(f"grade key {designation!r} is not in canonical form")
        bands = tuple(
            StrengthBand(
                max_thickness=Quantity(magnitude=float(t), unit="mm"),
                yield_strength=Quantity(magnitude=float(fy), unit="MPa"),
                ultimate_strength=Quantity(magnitude=float(fu), unit="MPa"),
            )
            for t, fy, fu in record["bands"]
        )
        grades[designation] = SteelGrade(
            designation=designation, standard=record["standard"], bands=bands
        )
    return grades, dataset


@cache
def default_steel_grade_table() -> SteelGradeTable:
    """The bundled EN 1993-1-1 Table 3.1 steel grade table, with its source and version."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "en_steel_grades.yaml").read_text(
        encoding="utf-8"
    )
    grades, dataset = _load_grades(text)
    return SteelGradeTable(
        grades,
        name=dataset["name"],
        source=dataset["source"],
        version=dataset["version"],
        retrieved=dataset["retrieved"],
    )
