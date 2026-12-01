"""EN universal column (UC) dimensions (EN 10365).

A universal column's section depth, flange width, web and flange thickness, area
and mass per metre are standardized by EN 10365, so a member schedule designs
against them directly. They are retrieved from this table, not recalled. Root
radii and second moments are set or derived elsewhere, so this is a dimension
reference, not a section builder, mirroring the "mount, not body" rule the
bearing and channel tables follow.
"""

from __future__ import annotations

import difflib
from functools import cache
from typing import Annotated

from pydantic import ConfigDict

from .._models import RevalidatedModel, parse_yaml
from .records import PropertyCitation, QuantityProperty, dimensioned

__all__ = [
    "UniversalColumn",
    "UniversalColumnTable",
    "UnknownUniversalColumnError",
    "default_universal_column_table",
]


Length = Annotated[QuantityProperty, dimensioned("[length]", "section dimension")]
Area = Annotated[QuantityProperty, dimensioned("[area]", "section area")]
LinearMass = Annotated[QuantityProperty, dimensioned("[mass] / [length]", "section mass")]


def _uc_key(designation: str) -> tuple[int, ...]:
    """Sort key: the serial depth, flange width and mass in the designation, so
    ``UC 152x152x23`` sorts before ``UC 203x203x46`` and the family lists in
    ascending size."""
    return tuple(int(n) for n in "".join(c if c.isdigit() else " " for c in designation).split())


class UniversalColumn(RevalidatedModel):
    """An EN 10365 universal column's standardized dimensions and section size.

    ``height`` is the section depth h, ``flange_width`` the flange width b,
    ``web_thickness`` the web thickness s and ``flange_thickness`` the flange
    thickness t; ``area`` is the cross-sectional area A and ``mass`` the mass per
    metre G, both as the standard tabulates them.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    designation: str
    bundled: bool = True  # False marks a user- or team-local extension record
    height: Length
    flange_width: Length
    web_thickness: Length
    flange_thickness: Length
    area: Area
    mass: LinearMass

    def citations(self) -> dict[str, PropertyCitation]:
        """Every value's citation, keyed by property name — the evidence trail,
        mirroring :meth:`anvilate.standards.EnChannel.citations`."""
        out: dict[str, PropertyCitation] = {}
        for field in type(self).model_fields:
            value = getattr(self, field)
            if isinstance(value, QuantityProperty):
                out[field] = value.citation
        return out


class UnknownUniversalColumnError(KeyError):
    """A requested universal-column designation has no record in the table."""

    def __init__(self, message: str, designation: str, suggestions: list[str]) -> None:
        self.designation = designation
        self.suggestions = suggestions
        super().__init__(message)


class UniversalColumnTable:
    """EN 10365 universal column (UC) dimensions keyed by designation."""

    def __init__(self, columns: dict[str, UniversalColumn]) -> None:
        self._columns = columns

    def has_column(self, designation: str) -> bool:
        return designation in self._columns

    def designations(self) -> list[str]:
        return sorted(self._columns, key=_uc_key)

    def get(self, designation: str) -> UniversalColumn:
        """Return the dimension record for ``designation``.

        Raises :class:`UnknownUniversalColumnError` (with near-misses) rather than
        estimating dimensions for an unrecorded column.
        """
        try:
            return self._columns[designation]
        except KeyError:
            suggestions = difflib.get_close_matches(designation, self._columns, n=3)
            hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
            raise UnknownUniversalColumnError(
                f"no record for universal column {designation!r}{hint}", designation, suggestions
            ) from None

    def extension_ids(self) -> list[str]:
        """Designations of extension (user/team-local) records."""
        return sorted(d for d, c in self._columns.items() if not c.bundled)

    def extended(self, extension_text: str) -> UniversalColumnTable:
        """Return a new table with ``extension_text``'s records overlaid, each
        marked non-bundled, mirroring :meth:`anvilate.standards.EnChannelTable.extended`."""
        overlay = _load_columns(extension_text, bundled=False)
        return UniversalColumnTable({**self._columns, **overlay})

    def __len__(self) -> int:
        return len(self._columns)


def _load_columns(text: str, *, bundled: bool = True) -> dict[str, UniversalColumn]:
    """Parse a universal-column YAML document. ``bundled`` tags the records' origin."""
    if bundled:
        doc = parse_yaml(text)
    else:
        from ..spec.validate import strict_yaml

        doc = strict_yaml(text)
    dataset = doc.get("dataset", {})

    def _prop(value: float, unit: str, kind: str) -> dict:
        return {
            "quantity": {"magnitude": float(value), "unit": unit},
            "citation": {
                "source": dataset["source"],
                "condition": f"EN 10365 {kind}",
                "license": dataset["license"],
                "retrieved": dataset["retrieved"],
            },
        }

    columns: dict[str, UniversalColumn] = {}
    for designation, row in doc["columns"].items():
        columns[designation] = UniversalColumn.model_validate(
            {
                "designation": designation,
                "bundled": bundled,
                "height": _prop(row["height"], "mm", "depth h"),
                "flange_width": _prop(row["flange_width"], "mm", "flange width b"),
                "web_thickness": _prop(row["web_thickness"], "mm", "web thickness s"),
                "flange_thickness": _prop(row["flange_thickness"], "mm", "flange thickness t"),
                "area": _prop(row["area"], "cm^2", "area A"),
                "mass": _prop(row["mass"], "kg/m", "mass per metre G"),
            }
        )
    return columns


@cache
def default_universal_column_table() -> UniversalColumnTable:
    """The bundled EN 10365 universal column (UC) dimension table."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "en_universal_columns.yaml").read_text(
        encoding="utf-8"
    )
    return UniversalColumnTable(_load_columns(text))
