"""EN 10056-1 equal-leg angle (L) dimensions and section properties.

An equal angle's legs, thickness, radii, area, centroid and three second moments are
published; none of them is recalled or computed here. They are read from a table because a
sharp-cornered model of these sections is not good enough to screen on: against the 192
published rows it reads the geometric second moment up to 4.7% high, which a bending check
would spend as capacity.

What an angle needs beyond a symmetric section is its principal axes. It has no axis of
symmetry but the diagonal, so the axis it buckles about is neither leg, and the bundled
I_v -- the minor principal second moment -- is what :meth:`EnAngle.section` hands a strut
check through ``least_radius_of_gyration``.
"""

from __future__ import annotations

import difflib
from functools import cache
from typing import Annotated

from pydantic import ConfigDict

from .._models import RevalidatedModel, parse_yaml
from ..analysis.section import CrossSection
from ..units import Quantity
from .records import PropertyCitation, QuantityProperty, dimensioned

__all__ = [
    "EnAngle",
    "EnAngleTable",
    "UnknownEnAngleError",
    "default_en_equal_angle_table",
]


Length = Annotated[QuantityProperty, dimensioned("[length]", "angle dimension")]
Area = Annotated[QuantityProperty, dimensioned("[area]", "angle area")]
LinearMass = Annotated[QuantityProperty, dimensioned("[mass] / [length]", "angle mass")]
SecondMoment = Annotated[QuantityProperty, dimensioned("[length] ** 4", "second moment of area")]
SectionModulus = Annotated[QuantityProperty, dimensioned("[length] ** 3", "section modulus")]


def _angle_key(designation: str) -> tuple[float, ...]:
    """Sort key: the leg and then the thickness, so ``L 25x25x3`` sorts before
    ``L 300x300x35`` and the family lists in ascending size."""
    return tuple(float(n) for n in designation.removeprefix("L ").split("x"))


class EnAngle(RevalidatedModel):
    """One EN 10056-1 equal-leg angle: its published dimensions and section properties.

    ``depth`` and ``width`` are the two legs, equal by definition and named as the profile
    classes name them; ``thickness`` is the leg thickness t, and ``root_radius`` r1 and
    ``toe_radius`` r2 the two radii the publisher tabulates. ``area`` is A, ``mass`` the
    mass per metre G, and ``centroid_offset`` the distance c from the back of a leg to the
    centre of gravity.

    ``second_moment_strong`` is I_y, which for equal legs is also I_z;
    ``major_principal_second_moment`` and ``minor_principal_second_moment`` are I_u and
    I_v, about the principal axes that lie across the legs. ``elastic_modulus_strong`` is
    W_el.y at the toe and ``torsion_constant`` is I_T.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    designation: str
    bundled: bool = True  # False marks a user- or team-local extension record
    depth: Length
    width: Length
    thickness: Length
    root_radius: Length
    toe_radius: Length
    mass: LinearMass
    area: Area
    centroid_offset: Length
    second_moment_strong: SecondMoment
    major_principal_second_moment: SecondMoment
    minor_principal_second_moment: SecondMoment
    elastic_modulus_strong: SectionModulus
    torsion_constant: SecondMoment

    def section(self) -> CrossSection:
        """The cross-section the structural screens take, from the published properties.

        Every number comes from the table: the area, the second moment about the geometric
        y axis (equal to the z one), and the minor principal second moment the angle
        buckles about. Only the extreme fibre is arithmetic, h - c, the toe's distance from
        the centroid, since c is published and h is the leg.

        The principal axis tangent is 1: for equal legs the principal axes are the
        diagonals, at 45 degrees to both legs, which is the one property of an equal angle
        that geometry settles without a table.

        Nothing here is the sharp-cornered model
        :meth:`~anvilate.analysis.section.CrossSection.angle` builds, which reads these
        sections' geometric second moment up to 4.7% high.
        """
        leg = self.depth.quantity.to("mm").magnitude
        centroid = self.centroid_offset.quantity.to("mm").magnitude
        return CrossSection(
            area=self.area.quantity.to("mm**2"),
            second_moment=self.second_moment_strong.quantity.to("mm**4"),
            extreme_fibre=Quantity(magnitude=leg - centroid, unit="mm"),
            second_moment_transverse=self.second_moment_strong.quantity.to("mm**4"),
            minor_principal_second_moment=(self.minor_principal_second_moment.quantity.to("mm**4")),
            principal_axis_tangent=1.0,
        )

    def citations(self) -> dict[str, PropertyCitation]:
        """Every value's citation, keyed by property name — the evidence trail,
        mirroring :meth:`anvilate.standards.EnChannel.citations`."""
        return {
            field: value.citation
            for field in type(self).model_fields
            if isinstance(value := getattr(self, field), QuantityProperty)
        }

    def __str__(self) -> str:
        leg = self.depth.quantity.to("mm").magnitude
        thickness = self.thickness.quantity.to("mm").magnitude
        return f"{self.designation} (h {leg:g}, t {thickness:g} mm)"


class UnknownEnAngleError(KeyError):
    """A requested equal-angle designation has no record in the table."""

    def __init__(self, message: str, designation: str, suggestions: list[str]) -> None:
        self.designation = designation
        self.suggestions = suggestions
        super().__init__(message)


class EnAngleTable:
    """EN 10056-1 equal-leg angle (L) properties keyed by designation."""

    def __init__(self, angles: dict[str, EnAngle]) -> None:
        self._angles = angles

    def has_angle(self, designation: str) -> bool:
        return designation in self._angles

    def designations(self) -> list[str]:
        return sorted(self._angles, key=_angle_key)

    def get(self, designation: str) -> EnAngle:
        """Return the record for ``designation``.

        Raises :class:`UnknownEnAngleError` (with near-misses) rather than interpolating
        between two rolled thicknesses.
        """
        try:
            return self._angles[designation]
        except KeyError:
            suggestions = difflib.get_close_matches(designation, self._angles, n=3)
            hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
            raise UnknownEnAngleError(
                f"no record for equal angle {designation!r}{hint}", designation, suggestions
            ) from None

    def extension_ids(self) -> list[str]:
        """Designations of extension (user/team-local) records."""
        return sorted(d for d, a in self._angles.items() if not a.bundled)

    def extended(self, extension_text: str) -> EnAngleTable:
        """Return a new table with ``extension_text``'s records overlaid, each marked
        non-bundled, mirroring :meth:`anvilate.standards.EnChannelTable.extended`."""
        return EnAngleTable({**self._angles, **_load_angles(extension_text, bundled=False)})

    def __len__(self) -> int:
        return len(self._angles)


_PROPERTIES = (
    # field, unit, what the publisher calls it
    ("thickness", "mm", "leg thickness t"),
    ("root_radius", "mm", "root radius r1"),
    ("toe_radius", "mm", "toe radius r2"),
    ("mass", "kg/m", "mass per metre G"),
    ("area", "cm^2", "area A"),
    ("centroid_offset", "cm", "distance c from the back of a leg to the centre of gravity"),
    ("second_moment_strong", "cm^4", "second moment of area I_y, which equals I_z"),
    ("major_principal_second_moment", "cm^4", "second moment of area I_u, major principal axis"),
    ("minor_principal_second_moment", "cm^4", "second moment of area I_v, minor principal axis"),
    ("elastic_modulus_strong", "cm^3", "elastic modulus W_el.y at the toe"),
    ("torsion_constant", "cm^4", "torsion constant I_T"),
)


def _load_angles(text: str, *, bundled: bool = True) -> dict[str, EnAngle]:
    """Parse an equal-angle YAML document. ``bundled`` tags the records' origin."""
    if bundled:
        doc = parse_yaml(text)
    else:
        from ..spec.validate import strict_yaml

        doc = strict_yaml(text)
    dataset = doc.get("dataset", {})

    angles: dict[str, EnAngle] = {}
    for designation, row in doc["angles"].items():
        # A row may name the publisher it was read from, which is not always the file's:
        # one row's second moment contradicted the rest of its own row, so that row comes
        # from the second publisher instead and says so here.
        source = row.get("source", dataset["source"])

        def _prop(value: float, unit: str, kind: str, source: str = source) -> dict:
            return {
                "quantity": {"magnitude": float(value), "unit": unit},
                "citation": {
                    "source": source,
                    "condition": f"EN 10056-1 equal-leg angle {kind}",
                    "license": dataset["license"],
                    "retrieved": dataset["retrieved"],
                },
            }

        leg = float(designation.removeprefix("L ").split("x")[0])
        fields = {field: _prop(row[field], unit, kind) for field, unit, kind in _PROPERTIES}
        angles[designation] = EnAngle.model_validate(
            {
                "designation": designation,
                "bundled": bundled,
                # Equal legs: the designation's own figure, which the publisher gives once.
                "depth": _prop(leg, "mm", "leg h"),
                "width": _prop(leg, "mm", "leg h, equal to the other"),
                **fields,
            }
        )
    return angles


@cache
def default_en_equal_angle_table() -> EnAngleTable:
    """The bundled EN 10056-1 equal-leg angle (L) table."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "en_equal_angles.yaml").read_text(
        encoding="utf-8"
    )
    return EnAngleTable(_load_angles(text))
