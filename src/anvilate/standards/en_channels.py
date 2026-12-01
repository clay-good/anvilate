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
from .records import PropertyCitation, QuantityProperty, dimensioned

__all__ = [
    "EnChannel",
    "EnChannelTable",
    "UnknownEnChannelError",
    "default_en_channel_table",
]


Length = Annotated[QuantityProperty, dimensioned("[length]", "channel dimension")]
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


def _load_channels(text: str, *, bundled: bool = True) -> dict[str, EnChannel]:
    """Parse a channel YAML document. ``bundled`` tags the records' origin (a
    bundled dataset vs a user/team extension)."""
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
            }
        )
    return channels


@cache
def default_en_channel_table() -> EnChannelTable:
    """The bundled EN 10365 UPE and UPN channel dimension table."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "en_channels.yaml").read_text(encoding="utf-8")
    return EnChannelTable(_load_channels(text))
