"""EN universal column (UC) dimensions (EN 10365).

A universal column's section depth, flange width, web and flange thickness, area
and mass per metre are standardized by EN 10365, so a member schedule designs
against them directly. They are retrieved from this table, not recalled.

EN 10365 does not specify the root radius r, so each size's radius is read from a
producer's own datasheet and cited to it. A size that has one builds the
cross-section the structural screens read (:meth:`UniversalColumn.section`); a size
that has none refuses, because a guessed fillet is a guessed section.
"""

from __future__ import annotations

import difflib
from functools import cache
from typing import Annotated

from pydantic import ConfigDict

from .._models import RevalidatedModel, parse_yaml
from ..analysis.section import CrossSection

# A column is the same rolled I as a beam, so the two families share one profile builder
# and one refusal: see
# :func:`anvilate.standards.en_universal_beams._uk_rolled_profile`.
from .en_universal_beams import _uk_rolled_profile
from .profiles import RolledProfile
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
    metre G, both as the standard tabulates them. ``root_radius`` is the fillet
    radius r, which EN 10365 does not specify and which a producer's datasheet
    does, so it carries that datasheet's citation and is ``None`` for a size no
    bundled datasheet covers.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    designation: str
    bundled: bool = True  # False marks a user- or team-local extension record
    height: Length
    flange_width: Length
    web_thickness: Length
    flange_thickness: Length
    root_radius: Length | None = None
    area: Area
    mass: LinearMass

    def rolled_profile(self) -> RolledProfile:
        """This column as the rolled I-profile the structural screens resolve, or a refusal
        if no bundled datasheet tabulates its root radius."""
        return _uk_rolled_profile(
            designation=self.designation,
            height=self.height,
            flange_width=self.flange_width,
            web_thickness=self.web_thickness,
            flange_thickness=self.flange_thickness,
            root_radius=self.root_radius,
            area=self.area,
        )

    def section(self) -> CrossSection:
        """The cross-section the structural screens read, or a refusal without a radius.

        A universal column is the same rolled I as a universal beam, so this is
        :meth:`anvilate.standards.UniversalBeam.section`: second moments from the
        dimensions and the root radius, area as EN 10365 tabulates it. The widest
        geometry-against-mass gap in either family is UC 254x254x73's, which is why the
        area is the tabulated one.
        """
        return self.rolled_profile().section()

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
                "source": dataset["dimensions_source"],
                "condition": f"EN 10365 {kind}",
                "license": dataset["license"],
                "retrieved": dataset["retrieved"],
            },
        }

    def _radius(value: float) -> dict:
        """The root radius cites the datasheet it was read from, not the standard: EN
        10365 leaves r to the producer, so the standard's citation cannot carry it."""
        return {
            "quantity": {"magnitude": float(value), "unit": "mm"},
            "citation": {
                "source": dataset["root_radius_source"],
                "condition": "root radius r, which this producer tabulates and EN 10365 "
                "does not specify",
                "license": dataset["license"],
                "retrieved": dataset["root_radius_retrieved"],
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
                "root_radius": (_radius(row["root_radius"]) if "root_radius" in row else None),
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
