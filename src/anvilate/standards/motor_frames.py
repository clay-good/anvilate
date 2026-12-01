"""IEC foot-mounted motor frame dimensions (IEC 60072-1).

A foot-mounted machine's mounting footprint — shaft height, the spacing of its
foot fixing holes, the shaft-shoulder-to-hole offset, and the hole diameter — is
standardized by IEC 60072-1, so a baseplate and a coupling centreline design
against them directly. They are retrieved from this table, not recalled. Shaft-
end dimensions and output ratings vary by pole count and design, so they are
deliberately omitted here (the same "mount, not body" rule the bearing and NEMA
frame tables follow); a mating part sizes to the boundary, not the catalogue.
"""

from __future__ import annotations

import difflib
from functools import cache
from typing import Annotated

from pydantic import ConfigDict

from .._models import Named, RevalidatedModel, parse_yaml
from .records import PropertyCitation, QuantityProperty, dimensioned

__all__ = [
    "IecFrame",
    "IecFrameTable",
    "UnknownIecFrameError",
    "default_iec_frame_table",
]


Length = Annotated[QuantityProperty, dimensioned("[length]", "frame dimension")]


def _frame_key(designation: str) -> tuple[int, str]:
    """Sort key: the numeric shaft height in the designation, then the full
    string, so ``90S`` sorts before ``100L`` and a length letter breaks ties."""
    digits = "".join(c for c in designation if c.isdigit())
    return (int(digits) if digits else 0, designation)


class IecFrame(RevalidatedModel):
    """An IEC 60072-1 foot-mounted frame's standardized mounting dimensions.

    ``shaft_height`` is H, the centre-line-to-foot distance; ``hole_spacing_width``
    (A) and ``hole_spacing_length`` (B) are the distances between foot fixing-hole
    centre-lines across the width and along the length; ``shaft_to_hole`` (C) is
    the offset from the drive-end shaft shoulder to the nearest foot hole; and
    ``fixing_hole`` (K) is the hole diameter. ``fixing_bolt`` is the recommended
    foot screw.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    designation: str
    bundled: bool = True  # False marks a user- or team-local extension record
    shaft_height: Length
    hole_spacing_width: Length
    hole_spacing_length: Length
    shaft_to_hole: Length
    fixing_hole: Length
    fixing_bolt: Named

    def citations(self) -> dict[str, PropertyCitation]:
        """Every dimension's citation, keyed by property name — the evidence
        trail, mirroring :meth:`anvilate.standards.Bearing.citations`."""
        out: dict[str, PropertyCitation] = {}
        for field in type(self).model_fields:
            value = getattr(self, field)
            if isinstance(value, QuantityProperty):
                out[field] = value.citation
        return out


class UnknownIecFrameError(KeyError):
    """A requested IEC frame designation has no record in the table."""

    def __init__(self, designation: str, suggestions: list[str]) -> None:
        self.designation = designation
        self.suggestions = suggestions
        hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
        super().__init__(f"no record for IEC frame {designation!r}{hint}")


class IecFrameTable:
    """IEC 60072-1 foot-mounting dimensions keyed by frame designation."""

    def __init__(self, frames: dict[str, IecFrame]) -> None:
        self._frames = frames

    def has_frame(self, designation: str) -> bool:
        return designation in self._frames

    def designations(self) -> list[str]:
        return sorted(self._frames, key=_frame_key)

    def get(self, designation: str) -> IecFrame:
        """Return the mounting-dimension record for ``designation``.

        Raises :class:`UnknownIecFrameError` (with near-misses) rather than
        estimating dimensions for an unrecorded frame.
        """
        try:
            return self._frames[designation]
        except KeyError:
            raise UnknownIecFrameError(
                designation, difflib.get_close_matches(designation, self._frames, n=3)
            ) from None

    def extension_ids(self) -> list[str]:
        """Designations of extension (user/team-local) records — distinguishable
        in reports, mirroring :meth:`anvilate.standards.BearingTable.extension_ids`."""
        return sorted(d for d, f in self._frames.items() if not f.bundled)

    def extended(self, extension_text: str) -> IecFrameTable:
        """Return a new table with ``extension_text``'s records overlaid.

        Extension records are marked non-bundled and override any bundled record
        of the same designation, so a team can register a special frame without
        forking the bundled table. The bundled table is left unchanged — mirrors
        :meth:`anvilate.standards.BearingTable.extended`.
        """
        overlay = _load_frames(extension_text, bundled=False)
        return IecFrameTable({**self._frames, **overlay})

    def __len__(self) -> int:
        return len(self._frames)


def _load_frames(text: str, *, bundled: bool = True) -> dict[str, IecFrame]:
    """Parse an IEC frame YAML document. ``bundled`` tags the records' origin (a
    bundled dataset vs a user/team extension), so reports can distinguish
    company-local records."""
    if bundled:
        doc = parse_yaml(text)
    else:
        # A team's file is written by hand, so it is read as a spec is: a key declared twice
        # and a number not in base ten (`0300` is octal 192) are refused, not resolved.
        from ..spec.validate import strict_yaml

        doc = strict_yaml(text)
    dataset = doc.get("dataset", {})

    def _prop(value_mm: float, kind: str) -> dict:
        return {
            "quantity": {"magnitude": float(value_mm), "unit": "mm"},
            "citation": {
                "source": dataset["source"],
                "condition": f"IEC 60072-1 {kind}",
                "license": dataset["license"],
                "retrieved": dataset["retrieved"],
            },
        }

    frames: dict[str, IecFrame] = {}
    for designation, row in doc["frames"].items():
        frames[designation] = IecFrame.model_validate(
            {
                "designation": designation,
                "bundled": bundled,
                "shaft_height": _prop(row["shaft_height"], "shaft height H"),
                "hole_spacing_width": _prop(row["a"], "foot hole spacing A"),
                "hole_spacing_length": _prop(row["b"], "foot hole spacing B"),
                "shaft_to_hole": _prop(row["c"], "shaft shoulder to hole C"),
                "fixing_hole": _prop(row["fixing_hole"], "fixing hole K"),
                "fixing_bolt": row["fixing_bolt"],
            }
        )
    return frames


@cache
def default_iec_frame_table() -> IecFrameTable:
    """The bundled IEC 60072-1 foot-mounting dimension table."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "iec_frames.yaml").read_text(encoding="utf-8")
    return IecFrameTable(_load_frames(text))
