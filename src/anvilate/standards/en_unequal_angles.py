"""EN 10056-1 unequal-leg angle (L) dimensions and section properties.

An unequal angle's two legs, thickness, radii, area, both centroid distances, four second
moments, two elastic moduli, torsion constant and principal axis angle are published; none
of them is recalled or computed here.

The figure that makes the table necessary is the last one. An equal angle's principal axes
are its diagonals, which geometry settles exactly. An unequal angle's are neither a leg nor
the diagonal, and the axis it buckles about is the minor principal one, so the orientation
is part of the answer rather than a detail of it. Against these 35 rows a sharp-cornered
model reads ``tan(alpha)`` up to 3.1% high and the minor principal second moment up to 4.4%
high -- the buckling resistance over-read, on 34 of the 35 -- where it holds the geometric
second moment to 1.1%. The error has moved to exactly the two numbers a strut check spends.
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
    "EnUnequalAngle",
    "EnUnequalAngleTable",
    "UnknownEnUnequalAngleError",
    "default_en_unequal_angle_table",
]


Length = Annotated[QuantityProperty, dimensioned("[length]", "angle dimension")]
Area = Annotated[QuantityProperty, dimensioned("[area]", "angle area")]
LinearMass = Annotated[QuantityProperty, dimensioned("[mass] / [length]", "angle mass")]
SecondMoment = Annotated[QuantityProperty, dimensioned("[length] ** 4", "second moment of area")]
SectionModulus = Annotated[QuantityProperty, dimensioned("[length] ** 3", "section modulus")]


def _angle_key(designation: str) -> tuple[float, ...]:
    """Sort key: the long leg, the short leg, then the thickness."""
    return tuple(float(n) for n in designation.removeprefix("L ").split("x"))


class EnUnequalAngle(RevalidatedModel):
    """One EN 10056-1 unequal-leg angle: its published dimensions and section properties.

    ``depth`` is the long leg h and ``width`` the short leg b, named as the profile classes
    name them; ``thickness`` is t, ``root_radius`` r1 and ``toe_radius`` r2.
    ``centroid_long`` is c_y, the centroid's distance from the back of the short leg along
    the long one, and ``centroid_short`` c_z the other.

    ``second_moment_strong`` and ``second_moment_weak`` are I_y and I_z about the geometric
    axes parallel to the legs; ``major_principal_second_moment`` and
    ``minor_principal_second_moment`` are I_u and I_v. ``principal_axis_tangent`` is
    tan(alpha), the published angle from the y axis to the u axis -- the number an unequal
    angle cannot be screened without. ``elastic_modulus_strong`` and
    ``elastic_modulus_weak`` are W_el.y and W_el.z at the toes, and ``torsion_constant``
    is I_T.

    The published radii of gyration are deliberately absent: 47 of one publisher's 128 i
    columns differ from sqrt(I/A) on that row's own figures by more than their printed
    precision allows, so :meth:`section` computes them from I and A instead.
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
    centroid_long: Length
    centroid_short: Length
    second_moment_strong: SecondMoment
    second_moment_weak: SecondMoment
    major_principal_second_moment: SecondMoment
    minor_principal_second_moment: SecondMoment
    elastic_modulus_strong: SectionModulus
    elastic_modulus_weak: SectionModulus
    principal_axis_tangent: float
    torsion_constant: SecondMoment

    def section(self) -> CrossSection:
        """The cross-section the structural screens take, from the published properties.

        The area, both geometric second moments, the minor principal second moment and the
        principal axis angle are all read from the table. Only the extreme fibre is
        arithmetic, h - c_y, the long leg's toe measured from the published centroid.

        Nothing here is the sharp-cornered model
        :meth:`~anvilate.analysis.section.CrossSection.angle` builds, whose principal axis
        these sections' own publishers put up to 3.1% away.
        """
        long_leg = self.depth.quantity.to("mm").magnitude
        centroid = self.centroid_long.quantity.to("mm").magnitude
        return CrossSection(
            area=self.area.quantity.to("mm**2"),
            second_moment=self.second_moment_strong.quantity.to("mm**4"),
            extreme_fibre=Quantity(magnitude=long_leg - centroid, unit="mm"),
            second_moment_transverse=self.second_moment_weak.quantity.to("mm**4"),
            minor_principal_second_moment=(self.minor_principal_second_moment.quantity.to("mm**4")),
            principal_axis_tangent=self.principal_axis_tangent,
        )

    def citations(self) -> dict[str, PropertyCitation]:
        """Every value's citation, keyed by property name — the evidence trail."""
        return {
            field: value.citation
            for field in type(self).model_fields
            if isinstance(value := getattr(self, field), QuantityProperty)
        }

    def __str__(self) -> str:
        long_leg = self.depth.quantity.to("mm").magnitude
        short_leg = self.width.quantity.to("mm").magnitude
        thickness = self.thickness.quantity.to("mm").magnitude
        return (
            f"{self.designation} (h {long_leg:g}, b {short_leg:g}, t {thickness:g} mm, "
            f"tan a {self.principal_axis_tangent:g})"
        )


class UnknownEnUnequalAngleError(KeyError):
    """A requested unequal-angle designation has no record in the table."""

    def __init__(self, message: str, designation: str, suggestions: list[str]) -> None:
        self.designation = designation
        self.suggestions = suggestions
        super().__init__(message)


class EnUnequalAngleTable:
    """EN 10056-1 unequal-leg angle (L) properties keyed by designation."""

    def __init__(self, angles: dict[str, EnUnequalAngle]) -> None:
        self._angles = angles

    def has_angle(self, designation: str) -> bool:
        return designation in self._angles

    def designations(self) -> list[str]:
        return sorted(self._angles, key=_angle_key)

    def get(self, designation: str) -> EnUnequalAngle:
        """Return the record for ``designation``.

        Raises :class:`UnknownEnUnequalAngleError` (with near-misses) rather than
        interpolating between two rolled thicknesses or two leg pairings.
        """
        try:
            return self._angles[designation]
        except KeyError:
            suggestions = difflib.get_close_matches(designation, self._angles, n=3)
            hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
            raise UnknownEnUnequalAngleError(
                f"no record for unequal angle {designation!r}{hint}", designation, suggestions
            ) from None

    def extension_ids(self) -> list[str]:
        """Designations of extension (user/team-local) records."""
        return sorted(d for d, a in self._angles.items() if not a.bundled)

    def extended(self, extension_text: str) -> EnUnequalAngleTable:
        """Return a new table with ``extension_text``'s records overlaid, each marked
        non-bundled."""
        return EnUnequalAngleTable({**self._angles, **_load_angles(extension_text, bundled=False)})

    def __len__(self) -> int:
        return len(self._angles)


_PROPERTIES = (
    # field, unit, what the publisher calls it
    ("thickness", "mm", "leg thickness t"),
    ("root_radius", "mm", "root radius r1"),
    ("toe_radius", "mm", "toe radius r2"),
    ("mass", "kg/m", "mass per metre G"),
    ("area", "cm^2", "area A"),
    ("centroid_long", "cm", "distance c_y from the back of the short leg to the centroid"),
    ("centroid_short", "cm", "distance c_z from the back of the long leg to the centroid"),
    ("second_moment_strong", "cm^4", "second moment of area I_y"),
    ("second_moment_weak", "cm^4", "second moment of area I_z"),
    ("major_principal_second_moment", "cm^4", "second moment of area I_u, major principal axis"),
    ("minor_principal_second_moment", "cm^4", "second moment of area I_v, minor principal axis"),
    ("elastic_modulus_strong", "cm^3", "elastic modulus W_el.y at the long leg's toe"),
    ("elastic_modulus_weak", "cm^3", "elastic modulus W_el.z at the short leg's toe"),
    ("torsion_constant", "cm^4", "torsion constant I_T"),
)


def _load_angles(text: str, *, bundled: bool = True) -> dict[str, EnUnequalAngle]:
    """Parse an unequal-angle YAML document. ``bundled`` tags the records' origin."""
    if bundled:
        doc = parse_yaml(text)
    else:
        from ..spec.validate import strict_yaml

        doc = strict_yaml(text)
    dataset = doc.get("dataset", {})

    angles: dict[str, EnUnequalAngle] = {}
    for designation, row in doc["angles"].items():
        # A row may name the publisher it was read from: three sizes are rolled by a
        # producer the file's own publisher does not tabulate.
        source = row.get("source", dataset["source"])

        def _prop(value: float, unit: str, kind: str, source: str = source) -> dict:
            return {
                "quantity": {"magnitude": float(value), "unit": unit},
                "citation": {
                    "source": source,
                    "condition": f"EN 10056-1 unequal-leg angle {kind}",
                    "license": dataset["license"],
                    "retrieved": dataset["retrieved"],
                },
            }

        long_leg, short_leg, _thickness = designation.removeprefix("L ").split("x")
        fields = {field: _prop(row[field], unit, kind) for field, unit, kind in _PROPERTIES}
        angles[designation] = EnUnequalAngle.model_validate(
            {
                "designation": designation,
                "bundled": bundled,
                # The legs are the designation's own figures, which every publisher of these
                # sections writes into the name.
                "depth": _prop(float(long_leg), "mm", "long leg h"),
                "width": _prop(float(short_leg), "mm", "short leg b"),
                # Dimensionless, so it is not a QuantityProperty and carries no citation of
                # its own; the row's other citations name the table it was read from.
                "principal_axis_tangent": float(row["principal_axis_tangent"]),
                **fields,
            }
        )
    return angles


@cache
def default_en_unequal_angle_table() -> EnUnequalAngleTable:
    """The bundled EN 10056-1 unequal-leg angle (L) table."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "en_unequal_angles.yaml").read_text(
        encoding="utf-8"
    )
    return EnUnequalAngleTable(_load_angles(text))
