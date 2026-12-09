"""EN hot-rolled steel channel dimensions (EN 10365).

A channel's section depth, flange width, web and flange thickness, area and mass
per metre are standardized by EN 10365, so a member schedule designs against them
directly. They are retrieved from this table, not recalled. A channel is singly
symmetric — its section geometry (shear centre, weak axis) is a separate step —
so this is a dimension reference, not a section builder, mirroring the "mount,
not body" rule the bearing and motor-frame tables follow.
"""

from __future__ import annotations

import difflib
from functools import cache
from typing import Annotated

from pydantic import ConfigDict

from .._models import RevalidatedModel, parse_yaml
from ..analysis.section import CrossSection
from ..refusal import RefusalError, Remedy
from .records import PropertyCitation, QuantityProperty, dimensioned

__all__ = [
    "EnChannel",
    "EnChannelTable",
    "UnknownEnChannelError",
    "default_en_channel_table",
]


class _SingleChannelBendingError(RefusalError, ValueError):
    """A single channel asked for the cross-section a symmetric screen would take."""


def _refuse_single_channel_bending(designation: str) -> _SingleChannelBendingError:
    return _SingleChannelBendingError(
        f"{designation} is singly symmetric: its centroid and its shear centre are "
        "different points, so a moment in the plane of the centroid twists it and a "
        "cross-section built from these properties would be screened for bending alone. "
        "The properties table publishes a plastic modulus for paired channels only, for "
        "that reason. Screen the paired doubly symmetric section, or declare the member "
        "with its own properties and carry the torsion",
        remedies=(
            Remedy(
                action="replace",
                # The lever is the section the member declares, which is where a caller
                # reaches this: `element_params.profile` in a Design Spec, the argument
                # `resolve_profile` is given anywhere else.
                subject="element_params.profile",
                source="EN 1993-1-1 for a doubly symmetric section, or the member's own "
                "declared section properties",
            ),
        ),
    )


Length = Annotated[QuantityProperty, dimensioned("[length]", "channel dimension")]
SecondMoment = Annotated[
    QuantityProperty, dimensioned("[length]**4", "channel second moment of area")
]
SectionModulus = Annotated[QuantityProperty, dimensioned("[length]**3", "channel section modulus")]
WarpingConstant = Annotated[
    QuantityProperty, dimensioned("[length]**6", "channel warping constant")
]
Area = Annotated[QuantityProperty, dimensioned("[area]", "channel area")]
LinearMass = Annotated[QuantityProperty, dimensioned("[mass] / [length]", "channel mass")]


def _channel_key(designation: str) -> tuple[str, int]:
    """Sort key: the family (UPE before UPN), then the numeric depth, so the
    table lists each family in ascending size."""
    family = "".join(c for c in designation if c.isalpha())
    digits = "".join(c for c in designation if c.isdigit())
    return (family, int(digits) if digits else 0)


class EnChannel(RevalidatedModel):
    """An EN 10365 channel's standardized dimensions and section size.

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

    # A single channel's published section properties. Where no publication read so far
    # tabulates one, it is absent rather than zero, and the dataset's own comments say
    # which size is missing what. ``shear_centre_offset`` is measured from the CENTRE of
    # the web, not its face, because that is how its publisher defines it -- the one
    # datum in this record that is not the outer face.
    root_radius: Length | None = None
    second_moment_strong: SecondMoment | None = None
    elastic_modulus_strong: SectionModulus | None = None
    shear_area: Area | None = None
    second_moment_weak: SecondMoment | None = None
    elastic_modulus_weak: SectionModulus | None = None
    torsion_constant: SecondMoment | None = None
    warping_constant: WarpingConstant | None = None
    centroid_offset: Length | None = None
    shear_centre_offset: Length | None = None

    def section(self) -> CrossSection:
        """Refused: a channel is not the section a symmetric screen would take it for.

        `RolledProfile.section` hands the structural screens a cross-section bending about
        its strong axis, and a channel cannot answer that call. Its centroid and its shear
        centre are different points, so a moment applied in the plane of the centroid
        twists it -- which is why the properties table's own plastic modulus is published
        for PAIRED channels only. A section object built from these properties would be
        screened for bending alone and the torsion would never appear.

        So the refusal is the answer, and it names what a caller can do instead: screen the
        paired, doubly symmetric section, or declare the member with its own properties and
        carry the torsion itself.
        """
        raise _refuse_single_channel_bending(self.designation)

    def citations(self) -> dict[str, PropertyCitation]:
        """Every value's citation, keyed by property name — the evidence trail,
        mirroring :meth:`anvilate.standards.Bearing.citations`."""
        out: dict[str, PropertyCitation] = {}
        for field in type(self).model_fields:
            value = getattr(self, field)
            if isinstance(value, QuantityProperty):
                out[field] = value.citation
        return out


class UnknownEnChannelError(KeyError):
    """A requested channel designation has no record in the table."""

    def __init__(self, message: str, designation: str, suggestions: list[str]) -> None:
        self.designation = designation
        self.suggestions = suggestions
        super().__init__(message)


class EnChannelTable:
    """EN 10365 UPE and UPN channel dimensions keyed by designation."""

    def __init__(self, channels: dict[str, EnChannel]) -> None:
        self._channels = channels

    def has_channel(self, designation: str) -> bool:
        return designation in self._channels

    def designations(self) -> list[str]:
        return sorted(self._channels, key=_channel_key)

    def get(self, designation: str) -> EnChannel:
        """Return the dimension record for ``designation``.

        Raises :class:`UnknownEnChannelError` (with near-misses) rather than
        estimating dimensions for an unrecorded channel.
        """
        try:
            return self._channels[designation]
        except KeyError:
            suggestions = difflib.get_close_matches(designation, self._channels, n=3)
            hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
            raise UnknownEnChannelError(
                f"no record for EN channel {designation!r}{hint}", designation, suggestions
            ) from None

    def extension_ids(self) -> list[str]:
        """Designations of extension (user/team-local) records."""
        return sorted(d for d, c in self._channels.items() if not c.bundled)

    def extended(self, extension_text: str) -> EnChannelTable:
        """Return a new table with ``extension_text``'s records overlaid, each
        marked non-bundled, mirroring :meth:`anvilate.standards.BearingTable.extended`."""
        overlay = _load_channels(extension_text, bundled=False)
        return EnChannelTable({**self._channels, **overlay})

    def __len__(self) -> int:
        return len(self._channels)


#: The published property fields, with the unit the table prints them in.
#: ``(field, unit, what the publisher calls it)``, and for the one field read from a
#: different publication than the others, which publication that is. A row may override the
#: rest with its own ``properties_source``; this one is not the row's to override, because
#: only one publication read so far prints it.
_THIRD = "third"

_PROPERTIES = (
    (
        "root_radius",
        "mm",
        "radius r, which the source states EN 10365 does not specify and which is "
        "intended solely for the calculation of nominal static properties",
    ),
    ("second_moment_strong", "cm^4", "second moment of area I_y"),
    ("elastic_modulus_strong", "cm^3", "elastic section modulus W_el.y"),
    ("shear_area", "cm^2", "shear area A_vz"),
    ("second_moment_weak", "cm^4", "second moment of area I_z"),
    ("elastic_modulus_weak", "cm^3", "elastic section modulus W_el.z"),
    ("torsion_constant", "cm^4", "torsion constant I_t"),
    ("warping_constant", "cm^6", "warping constant I_w"),
    ("centroid_offset", "mm", "centroid offset from the web face"),
    (
        "shear_centre_offset",
        "mm",
        "distance from the CENTRE of the web to the shear centre, which is the datum its "
        "publisher states for this column and is not the one the centroid offset uses",
        _THIRD,
    ),
)


def _load_channels(text: str, *, bundled: bool = True) -> dict[str, EnChannel]:
    """Parse a channel YAML document. ``bundled`` tags the records' origin (a
    bundled dataset vs a user/team extension)."""
    if bundled:
        doc = parse_yaml(text)
    else:
        from ..spec.validate import strict_yaml

        doc = strict_yaml(text)
    dataset = doc.get("dataset", {})

    def _third(designation: str) -> str:
        """The third publication for ``designation``'s family: it publishes the two
        families in two tables, and a citation naming the other one points a reader at a
        table the value is not in."""
        family = "".join(c for c in designation if c.isalpha())
        return dataset["properties_source_third"][family]

    def _published(value: float, unit: str, kind: str, source: str | None = None) -> dict:
        """A property field's citation: the properties publication, not the dimension one.

        The dimensions are the standard's own tabulation; the properties were read from a
        second publication of it, and a citation that named the first for both would point
        a reader at a table these values are not in. A row may name a third publication of
        its own, for a size the second one does not tabulate.
        """
        return {
            "quantity": {"magnitude": float(value), "unit": unit},
            "citation": {
                "source": source or dataset["properties_source"],
                "condition": f"single-channel {kind}",
                "license": dataset["license"],
                "retrieved": (
                    dataset["properties_retrieved"]
                    if source is None
                    else dataset["properties_retrieved_third"]
                ),
            },
        }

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

    channels: dict[str, EnChannel] = {}
    for designation, row in doc["channels"].items():
        channels[designation] = EnChannel.model_validate(
            {
                "designation": designation,
                "bundled": bundled,
                "height": _prop(row["height"], "mm", "depth h"),
                "flange_width": _prop(row["flange_width"], "mm", "flange width b"),
                "web_thickness": _prop(row["web_thickness"], "mm", "web thickness s"),
                "flange_thickness": _prop(row["flange_thickness"], "mm", "flange thickness t"),
                "area": _prop(row["area"], "cm^2", "area A"),
                "mass": _prop(row["mass"], "kg/m", "mass per metre G"),
                **{
                    entry[0]: _published(
                        row[entry[0]],
                        entry[1],
                        entry[2],
                        source=(
                            _third(designation)
                            if len(entry) > 3 or row.get("properties_from_third")
                            else None
                        ),
                    )
                    for entry in _PROPERTIES
                    if entry[0] in row
                },
            }
        )
    return channels


@cache
def default_en_channel_table() -> EnChannelTable:
    """The bundled EN 10365 UPE and UPN channel dimension table."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "en_channels.yaml").read_text(encoding="utf-8")
    return EnChannelTable(_load_channels(text))
