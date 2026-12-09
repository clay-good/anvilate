"""EN universal beam (UB) dimensions (EN 10365).

A universal beam's section depth, flange width, web and flange thickness, area
and mass per metre are standardized by EN 10365, so a member schedule designs
against them directly. They are retrieved from this table, not recalled.

EN 10365 does not specify the root radius r, so each size's radius is read from a
producer's own datasheet and cited to it. A size that has one builds the
cross-section the structural screens read (:meth:`UniversalBeam.section`); a size
that has none refuses, because a guessed fillet is a guessed section.
"""

from __future__ import annotations

import difflib
from functools import cache
from typing import Annotated

from pydantic import ConfigDict

from .._models import RevalidatedModel, parse_yaml
from ..analysis.section import CrossSection
from ..refusal import RefusalError, Remedy
from .profiles import RolledProfile
from .records import PropertyCitation, QuantityProperty, dimensioned

__all__ = [
    "UniversalBeam",
    "UniversalBeamTable",
    "UnknownUniversalBeamError",
    "default_universal_beam_table",
]


class _NoRootRadiusError(RefusalError, ValueError):
    """A universal section with no tabulated root radius was asked for a cross-section."""


def _uk_rolled_profile(
    *,
    designation: str,
    height: QuantityProperty,
    flange_width: QuantityProperty,
    web_thickness: QuantityProperty,
    flange_thickness: QuantityProperty,
    root_radius: QuantityProperty | None,
    area: QuantityProperty,
) -> RolledProfile:
    """A universal beam, column or pile as the rolled I-profile the screens resolve.

    The dimensions carry their own citations across unchanged, and the standard's tabulated
    area travels with them as ``tabulated_area``, which is what makes the screened area the
    mass-consistent one rather than the one the nominal dimensions give -- see
    :meth:`anvilate.standards.RolledProfile.section` for the 2.2% that rides on it.

    Without a root radius there is no profile to build: a rolled I is not three rectangles,
    and the refusal says so rather than estimating the fillet.
    """
    if root_radius is None:
        # Raised here, not built in a helper, so the refusal-message page can read it.
        raise _NoRootRadiusError(
            f"{designation} has no root radius in the bundled table, and a rolled I-section "
            "is not three rectangles: its four root fillets are several percent of the area "
            "and move both second moments. EN 10365 does not specify r, so it is read from a "
            "producer's datasheet, and no bundled datasheet tabulates this size. Declare the "
            "member's own section properties, or screen a size that has a radius",
            remedies=(
                Remedy(
                    action="replace",
                    # Where a caller reaches this: the section a member declares.
                    subject="element_params.profile",
                    source="a producer's dimensions-and-properties datasheet for this size, "
                    "or a size the bundled table gives a radius for",
                ),
            ),
        )
    return RolledProfile(
        designation=designation,
        depth=height,
        flange_width=flange_width,
        web_thickness=web_thickness,
        flange_thickness=flange_thickness,
        root_radius=root_radius,
        tabulated_area=area,
    )


Length = Annotated[QuantityProperty, dimensioned("[length]", "section dimension")]
Area = Annotated[QuantityProperty, dimensioned("[area]", "section area")]
LinearMass = Annotated[QuantityProperty, dimensioned("[mass] / [length]", "section mass")]


def _ub_key(designation: str) -> tuple[int, ...]:
    """Sort key: the serial depth, flange width and mass in the designation, so
    ``UB 127x76x13`` sorts before ``UB 1016x305x584`` and the family lists in
    ascending size."""
    return tuple(int(n) for n in "".join(c if c.isdigit() else " " for c in designation).split())


class UniversalBeam(RevalidatedModel):
    """An EN 10365 universal beam's standardized dimensions and section size.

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
        """This beam as the rolled I-profile the structural screens resolve, or a refusal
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

        Second moments from this size's dimensions and root radius, area as EN 10365
        tabulates it. Against the producer's own I_y and I_z columns, every size that has a
        radius reproduces both to within 0.03%.
        """
        return self.rolled_profile().section()

    def citations(self) -> dict[str, PropertyCitation]:
        """Every value's citation, keyed by property name — the evidence trail,
        mirroring :meth:`anvilate.standards.UniversalColumn.citations`."""
        out: dict[str, PropertyCitation] = {}
        for field in type(self).model_fields:
            value = getattr(self, field)
            if isinstance(value, QuantityProperty):
                out[field] = value.citation
        return out


class UnknownUniversalBeamError(KeyError):
    """A requested universal-beam designation has no record in the table."""

    def __init__(self, message: str, designation: str, suggestions: list[str]) -> None:
        self.designation = designation
        self.suggestions = suggestions
        super().__init__(message)


class UniversalBeamTable:
    """EN 10365 universal beam (UB) dimensions keyed by designation."""

    def __init__(self, beams: dict[str, UniversalBeam]) -> None:
        self._beams = beams

    def has_beam(self, designation: str) -> bool:
        return designation in self._beams

    def designations(self) -> list[str]:
        return sorted(self._beams, key=_ub_key)

    def get(self, designation: str) -> UniversalBeam:
        """Return the dimension record for ``designation``.

        Raises :class:`UnknownUniversalBeamError` (with near-misses) rather than
        estimating dimensions for an unrecorded beam.
        """
        try:
            return self._beams[designation]
        except KeyError:
            suggestions = difflib.get_close_matches(designation, self._beams, n=3)
            hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
            raise UnknownUniversalBeamError(
                f"no record for universal beam {designation!r}{hint}", designation, suggestions
            ) from None

    def extension_ids(self) -> list[str]:
        """Designations of extension (user/team-local) records."""
        return sorted(d for d, b in self._beams.items() if not b.bundled)

    def extended(self, extension_text: str) -> UniversalBeamTable:
        """Return a new table with ``extension_text``'s records overlaid, each
        marked non-bundled, mirroring :meth:`anvilate.standards.UniversalColumnTable.extended`."""
        overlay = _load_beams(extension_text, bundled=False)
        return UniversalBeamTable({**self._beams, **overlay})

    def __len__(self) -> int:
        return len(self._beams)


def _load_beams(text: str, *, bundled: bool = True) -> dict[str, UniversalBeam]:
    """Parse a universal-beam YAML document. ``bundled`` tags the records' origin."""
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

    beams: dict[str, UniversalBeam] = {}
    for designation, row in doc["beams"].items():
        beams[designation] = UniversalBeam.model_validate(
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
    return beams


@cache
def default_universal_beam_table() -> UniversalBeamTable:
    """The bundled EN 10365 universal beam (UB) dimension table."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "en_universal_beams.yaml").read_text(
        encoding="utf-8"
    )
    return UniversalBeamTable(_load_beams(text))
