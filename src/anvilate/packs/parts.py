"""Everyday parts: the plates, brackets, spacers and shafts an engineer asks for most.

These are the parts a catalog sells by the page and a designer redraws every week: a
mounting plate, an angle bracket, a flange, a spacer, a stepped shaft, a sheet-metal bracket,
an enclosure and its lid. Each is a typed element a document can declare, with unit-checked
fields, and each has an audited geometry pattern in :mod:`anvilate.patterns`, so an agent
asked for one returns a picture and a STEP file.

**Drawn is not checked.** Most of these have no discipline screen yet, and each says so: its
screen returns one *not evaluated* entry stating that the part was drawn and not checked, so
a drawn part never reads as a validated one and its exports carry the unvalidated mark. Where
a load-bearing check exists for the same job (a lifting lug, a bolted connection, a shaft
key, a transmission shaft), declare that element as well, or instead. A clevis is the
exception: given the load on its pin and the allowables, its pin and ears are screened.

Holes are declared once, in one vocabulary, and built by :mod:`anvilate.features`:
:class:`Hole`, :class:`HolePattern` and :class:`Slot`, positioned from the centre of the
face they are cut into.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from itertools import pairwise
from types import MappingProxyType
from typing import Any, ClassVar, Literal

from pydantic import ConfigDict, Field, model_validator

from .._models import Named
from ..analysis.sheetmetal import bend_allowance, minimum_bend_radius
from ..analysis.stress import strength_scorecard
from ..derivation import Derivation, SymbolValue
from ..scorecard import CheckStatus, Need, Scorecard, ScorecardEntry, ValueSource
from ..units import Quantity
from ._guarded import GuardedInputs, _guarded_pack_refusal

__all__ = [
    "AngleBracket",
    "Bushing",
    "Clevis",
    "Enclosure",
    "EnclosureLid",
    "FlatPattern",
    "Hole",
    "HolePattern",
    "Keyway",
    "MountingPlate",
    "PlateFlange",
    "Pulley",
    "ShaftCollar",
    "ShaftStep",
    "SheetMetalBracket",
    "Slot",
    "Spacer",
    "Standoff",
    "SteppedShaft",
    "TSlotExtrusion",
    "Tube",
    "flat_pattern",
    "screen_angle_bracket",
    "screen_bushing",
    "screen_clevis",
    "screen_enclosure",
    "screen_enclosure_lid",
    "screen_mounting_plate",
    "screen_plate_flange",
    "screen_pulley",
    "screen_shaft_collar",
    "screen_sheet_metal_bracket",
    "screen_spacer",
    "screen_standoff",
    "screen_stepped_shaft",
    "screen_t_slot_extrusion",
    "screen_tube",
]


_DECLARED = "the drawing or sketch the part's dimensions were taken from"


def _refuse(message: str, *, subject: str) -> ValueError:
    return _guarded_pack_refusal(message, subject=subject, source=_DECLARED)


class _Part(GuardedInputs):
    """Shared rules: nothing extra, nothing mutable, and every length is a length."""

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    #: Fields that may be anything but a length (a count, a factor, a designation).
    not_lengths: ClassVar[tuple[str, ...]] = ()

    #: The largest value a plain number may take, by field. Declared here rather than as a
    #: field constraint so that the refusal names the field the document wrote.
    at_most: ClassVar[Mapping[str, float]] = MappingProxyType({})

    @model_validator(mode="after")
    def _every_quantity_is_a_length(self) -> _Part:
        for name, limit in type(self).at_most.items():
            value = getattr(self, name)
            if value is not None and value > limit:
                raise _refuse(f"{name} must be at most {limit:g}; got {value:g}", subject=name)
        for name in type(self).model_fields:
            value = getattr(self, name)
            if isinstance(value, Quantity) and name not in type(self).not_lengths:
                if not value.has_dimension("[length]"):
                    raise _refuse(
                        f"{name} must be a length; got {value} ({value.dimensionality})",
                        subject=name,
                    )
        return self


class Hole(_Part):
    """One hole, positioned from the centre of the face it is cut into.

    ``kind`` is ``through`` (the default), ``counterbore`` (give ``counterbore_diameter``
    and ``counterbore_depth``) or ``countersink`` (give ``head_diameter``). ``thread`` marks
    a tapped hole by its designation, such as ``M6x1``; the thread is data, never geometry.
    """

    signed_fields = ("x", "y")
    positive_fields = ("diameter", "counterbore_diameter", "counterbore_depth", "head_diameter")

    tag: Named
    x: Quantity
    y: Quantity
    diameter: Quantity
    kind: Literal["through", "counterbore", "countersink"] = "through"
    counterbore_diameter: Quantity | None = None
    counterbore_depth: Quantity | None = None
    head_diameter: Quantity | None = None
    thread: str | None = None

    @model_validator(mode="after")
    def _the_kind_has_its_dimensions(self) -> Hole:
        needs = {
            "counterbore": ("counterbore_diameter", "counterbore_depth"),
            "countersink": ("head_diameter",),
        }.get(self.kind, ())
        missing = [name for name in needs if getattr(self, name) is None]
        if missing:
            raise _refuse(f"a {self.kind} hole needs {missing}", subject=missing[0])
        return self


class HolePattern(_Part):
    """Several equal through holes: a ``rectangular`` grid or a ``bolt_circle``.

    A grid states ``count_x``, ``count_y`` and the pitches; a bolt circle states ``count``
    and ``circle_diameter``. Both are centred on the face unless ``centre_x`` and
    ``centre_y`` say otherwise.
    """

    signed_fields = ("centre_x", "centre_y")
    positive_fields = (
        "diameter",
        "pitch_x",
        "pitch_y",
        "circle_diameter",
        "count_x",
        "count_y",
        "count",
    )
    at_most = MappingProxyType({"count_x": 40, "count_y": 40, "count": 72})

    tag: Named
    kind: Literal["rectangular", "bolt_circle"]
    diameter: Quantity
    count_x: int | None = None
    count_y: int | None = None
    pitch_x: Quantity | None = None
    pitch_y: Quantity | None = None
    count: int | None = None
    circle_diameter: Quantity | None = None
    start_angle_deg: float = 0.0
    centre_x: Quantity | None = None
    centre_y: Quantity | None = None
    thread: str | None = None

    @model_validator(mode="after")
    def _the_kind_has_its_dimensions(self) -> HolePattern:
        if self.kind == "bolt_circle":
            missing = [n for n in ("count", "circle_diameter") if getattr(self, n) is None]
        else:
            missing = [n for n in ("count_x", "count_y") if getattr(self, n) is None]
            if (self.count_x or 1) > 1 and self.pitch_x is None:
                missing.append("pitch_x")
            if (self.count_y or 1) > 1 and self.pitch_y is None:
                missing.append("pitch_y")
        if missing:
            raise _refuse(f"a {self.kind} hole pattern needs {missing}", subject=missing[0])
        return self


class Slot(_Part):
    """A round-ended through slot: ``length`` overall, ``width`` across, turned by ``angle_deg``."""

    signed_fields = ("x", "y")
    positive_fields = ("length", "width")

    tag: Named
    x: Quantity
    y: Quantity
    length: Quantity
    width: Quantity
    angle_deg: float = 0.0


class MountingPlate(_Part):
    """A flat rectangular plate with holes and slots: ``width`` along x, ``length`` along y."""

    positive_fields = ("width", "length", "thickness", "corner_radius")

    name: Named
    width: Quantity
    length: Quantity
    thickness: Quantity
    corner_radius: Quantity | None = None
    holes: tuple[Hole, ...] = ()
    hole_patterns: tuple[HolePattern, ...] = ()
    slots: tuple[Slot, ...] = ()
    material: str | None = None


class AngleBracket(_Part):
    """An L bracket: a base leg lying flat and an upright leg, of one ``width`` and ``thickness``.

    ``base_length`` and ``upright_height`` are measured on the outside of the angle. Holes
    are declared per leg, positioned from the centre of that leg's clear inside face: the
    part of the leg beyond the other leg's thickness. ``rib_thickness`` and ``rib_leg``
    add a triangular stiffening rib in the middle of the inside corner, running ``rib_leg``
    along each leg.

    ``load`` is a force on the upright, square to it, acting ``load_height`` above the
    bracket's underside. With it the bracket is screened: the upright in bending where it
    meets the base, against ``allowable_bending``, and the base's round holes in bearing
    as they carry the same force in shear, against ``allowable_bearing``. The allowables
    are the caller's. Without a load the bracket is drawn and not checked.
    """

    not_lengths = ("load", "allowable_bending", "allowable_bearing")

    positive_fields = (
        "base_length",
        "upright_height",
        "width",
        "thickness",
        "rib_thickness",
        "rib_leg",
        "load_height",
        *not_lengths,
    )

    name: Named
    base_length: Quantity
    upright_height: Quantity
    width: Quantity
    thickness: Quantity
    rib_thickness: Quantity | None = None
    rib_leg: Quantity | None = None
    base_holes: tuple[Hole, ...] = ()
    base_patterns: tuple[HolePattern, ...] = ()
    base_slots: tuple[Slot, ...] = ()
    upright_holes: tuple[Hole, ...] = ()
    upright_patterns: tuple[HolePattern, ...] = ()
    upright_slots: tuple[Slot, ...] = ()
    material: str | None = None
    load: Quantity | None = None
    load_height: Quantity | None = None
    allowable_bending: Quantity | None = None
    allowable_bearing: Quantity | None = None

    @model_validator(mode="after")
    def _a_rib_has_both_dimensions(self) -> AngleBracket:
        if (self.rib_thickness is None) != (self.rib_leg is None):
            raise _refuse("a stiffening rib states rib_thickness and rib_leg", subject="rib_leg")
        for name in type(self).not_lengths:
            value = getattr(self, name)
            wanted = "[force]" if name == "load" else "[pressure]"
            if value is not None and not value.has_dimension(wanted):
                kind = "a force" if name == "load" else "a stress"
                raise _refuse(
                    f"{name} must be {kind}; got {value} ({value.dimensionality})", subject=name
                )
        if (self.load is None) != (self.load_height is None):
            missing = "load_height" if self.load is not None else "load"
            raise _refuse(
                "a loaded bracket states its load and the load_height it acts at",
                subject=missing,
            )
        if self.load_height is not None and (
            self.load_height.has_dimension("[length]")
            and self.upright_height.has_dimension("[length]")
            and self.load_height.to("mm").magnitude > self.upright_height.to("mm").magnitude
        ):
            raise _refuse(
                f"load_height ({self.load_height}) is above the top of the upright "
                f"({self.upright_height})",
                subject="load_height",
            )
        return self


class PlateFlange(_Part):
    """A flat ring flange: a disc with a central bore and a circle of bolt holes."""

    positive_fields = (
        "outer_diameter",
        "bore_diameter",
        "thickness",
        "bolt_circle_diameter",
        "bolt_hole_diameter",
        "bolt_count",
    )
    at_most = MappingProxyType({"bolt_count": 72})

    name: Named
    outer_diameter: Quantity
    bore_diameter: Quantity
    thickness: Quantity
    bolt_circle_diameter: Quantity
    bolt_count: int
    bolt_hole_diameter: Quantity
    material: str | None = None


class Spacer(_Part):
    """A plain round spacer: outside diameter, bore and length."""

    positive_fields = ("outer_diameter", "inner_diameter", "length")

    name: Named
    outer_diameter: Quantity
    inner_diameter: Quantity
    length: Quantity
    material: str | None = None


class Bushing(_Part):
    """A sleeve bushing, optionally flanged at one end."""

    positive_fields = (
        "outer_diameter",
        "inner_diameter",
        "length",
        "flange_diameter",
        "flange_thickness",
    )

    name: Named
    outer_diameter: Quantity
    inner_diameter: Quantity
    length: Quantity
    flange_diameter: Quantity | None = None
    flange_thickness: Quantity | None = None
    material: str | None = None

    @model_validator(mode="after")
    def _a_flange_has_both_dimensions(self) -> Bushing:
        if (self.flange_diameter is None) != (self.flange_thickness is None):
            raise _refuse(
                "a flanged bushing states flange_diameter and flange_thickness",
                subject="flange_thickness",
            )
        return self


class Standoff(_Part):
    """A hexagonal standoff: ``across_flats``, ``length`` and a through hole, tapped as data."""

    positive_fields = ("across_flats", "length", "hole_diameter")

    name: Named
    across_flats: Quantity
    length: Quantity
    hole_diameter: Quantity
    thread: str | None = None
    material: str | None = None


class ShaftCollar(_Part):
    """A shaft collar: a ring of ``bore``, ``outer_diameter`` and ``width``.

    ``keyway_width`` and ``keyway_depth`` cut a keyseat along the bore, on the +x side,
    ``keyway_depth`` deep from the bore's surface at the keyseat's centreline. The two are
    stated together.
    """

    positive_fields = ("bore", "outer_diameter", "width", "keyway_width", "keyway_depth")

    name: Named
    bore: Quantity
    outer_diameter: Quantity
    width: Quantity
    keyway_width: Quantity | None = None
    keyway_depth: Quantity | None = None
    material: str | None = None

    @model_validator(mode="after")
    def _a_keyseat_has_both_dimensions(self) -> ShaftCollar:
        if (self.keyway_width is None) != (self.keyway_depth is None):
            raise _refuse("a keyseat states keyway_width and keyway_depth", subject="keyway_depth")
        return self


class ShaftStep(_Part):
    """One step of a shaft: its ``diameter`` and ``length``."""

    positive_fields = ("diameter", "length")

    diameter: Quantity
    length: Quantity


class Keyway(_Part):
    """A keyway milled into one shaft step: ``step`` counts from 1 at the drive end.

    ``offset`` is the distance from the start of that step to the start of the keyway.
    """

    positive_fields = ("width", "depth", "length", "step")

    step: int
    width: Quantity
    depth: Quantity
    length: Quantity
    offset: Quantity | None = None


class SteppedShaft(_Part):
    """A solid round shaft of several diameters along its axis, with optional keyways.

    ``torque`` is the torque the shaft carries through every step. With it the shaft is
    screened in torsion at its shoulders, where the stress is highest: the nominal stress
    in the smaller diameter, raised by ``shoulder_stress_concentration``, against
    ``allowable_shear``. The factor is the caller's, read from a chart for the fillet radius
    and the two diameters; this element states no fillet, so none is assumed. One factor
    covers every shoulder, so state the largest.

    ``bending_moment`` is the largest bending moment any shoulder sees. With it the shaft
    is screened in bending there the same way, by ``shoulder_bending_stress_concentration``
    against ``allowable_bending``; and a shaft that states both loads is also held to the
    two peak stresses together. Without a torque or a moment the shaft is drawn and not
    checked.
    """

    positive_fields = (
        "end_chamfer",
        "torque",
        "allowable_shear",
        "shoulder_stress_concentration",
        "bending_moment",
        "allowable_bending",
        "shoulder_bending_stress_concentration",
    )
    not_lengths = ("torque", "allowable_shear", "bending_moment", "allowable_bending")

    name: Named
    steps: tuple[ShaftStep, ...] = Field(min_length=1, max_length=20)
    keyways: tuple[Keyway, ...] = ()
    end_chamfer: Quantity | None = None
    material: str | None = None
    torque: Quantity | None = None
    shoulder_stress_concentration: float | None = None
    allowable_shear: Quantity | None = None
    bending_moment: Quantity | None = None
    shoulder_bending_stress_concentration: float | None = None
    allowable_bending: Quantity | None = None

    @model_validator(mode="after")
    def _keyways_name_real_steps(self) -> SteppedShaft:
        for keyway in self.keyways:
            if keyway.step > len(self.steps):
                raise _refuse(
                    f"a keyway names step {keyway.step} and the shaft has {len(self.steps)}",
                    subject="keyways",
                )
        for name, wanted, kind in (
            ("torque", "[force] * [length]", "a torque"),
            ("allowable_shear", "[pressure]", "a stress"),
            ("bending_moment", "[force] * [length]", "a moment"),
            ("allowable_bending", "[pressure]", "a stress"),
        ):
            value = getattr(self, name)
            if value is not None and not value.has_dimension(wanted):
                raise _refuse(
                    f"{name} must be {kind}; got {value} ({value.dimensionality})", subject=name
                )
        for name in ("shoulder_stress_concentration", "shoulder_bending_stress_concentration"):
            factor = getattr(self, name)
            if factor is not None and factor < 1.0:
                raise _refuse(
                    f"{name} must be at least 1; got {factor:g}. It is the peak stress at "
                    "the fillet over the nominal stress, and a shoulder never lowers it",
                    subject=name,
                )
        return self


class Pulley(_Part):
    """A V-belt pulley: a disc with a bore and one V groove in its rim.

    ``groove_width`` is the groove's opening at the rim and ``groove_angle_deg`` the
    included angle between its flanks, which the belt section sets.
    """

    positive_fields = (
        "outer_diameter",
        "bore",
        "width",
        "groove_depth",
        "groove_width",
        "groove_angle_deg",
    )
    at_most = MappingProxyType({"groove_angle_deg": 120.0})

    name: Named
    outer_diameter: Quantity
    bore: Quantity
    width: Quantity
    groove_depth: Quantity
    groove_width: Quantity
    groove_angle_deg: float
    material: str | None = None


class Clevis(_Part):
    """A fork: a base block and two ears with a pin hole through both.

    ``width`` is the overall width across the ears and ``gap`` the opening between them.
    ``height`` runs from the bottom of the base to the top of the ears, and the pin hole is
    ``pin_height`` above the bottom.

    ``load`` is the force on the pin, pulling it away from the base. With it the pin and the
    ears are screened, each check against the allowable stress it names: the pin's in shear
    (``pin_allowable_shear``), and the ears' in bearing, tension and shear
    (``allowable_bearing``, ``allowable_tension``, ``allowable_shear``). The allowables are
    the caller's, as a shaft key's are. Without a load the clevis is drawn and not checked.
    """

    not_lengths = (
        "load",
        "pin_allowable_shear",
        "allowable_bearing",
        "allowable_tension",
        "allowable_shear",
    )
    positive_fields = (
        "width",
        "gap",
        "depth",
        "height",
        "base_thickness",
        "pin_diameter",
        "pin_height",
        *not_lengths,
    )

    name: Named
    width: Quantity
    gap: Quantity
    depth: Quantity
    height: Quantity
    base_thickness: Quantity
    pin_diameter: Quantity
    pin_height: Quantity
    material: str | None = None
    load: Quantity | None = None
    pin_allowable_shear: Quantity | None = None
    allowable_bearing: Quantity | None = None
    allowable_tension: Quantity | None = None
    allowable_shear: Quantity | None = None

    @model_validator(mode="after")
    def _a_load_is_a_force_and_an_allowable_a_stress(self) -> Clevis:
        for name in type(self).not_lengths:
            value = getattr(self, name)
            wanted = "[force]" if name == "load" else "[pressure]"
            if value is not None and not value.has_dimension(wanted):
                kind = "a force" if name == "load" else "a stress"
                raise _refuse(
                    f"{name} must be {kind}; got {value} ({value.dimensionality})", subject=name
                )
        return self


class Tube(_Part):
    """A straight tube cut to ``length``: ``round`` (outer diameter) or ``rectangular``.

    ``axis`` is the direction its length runs from the origin: ``z`` stands it up as a
    post, ``x`` or ``y`` lays it down as a rail. A laid-down rectangular tube keeps
    ``height`` vertical, so the same section reads the same way whichever way it runs.
    """

    positive_fields = ("outer_diameter", "width", "height", "wall", "length")

    name: Named
    shape: Literal["round", "rectangular"] = "round"
    axis: Literal["x", "y", "z"] = "z"
    wall: Quantity
    length: Quantity
    outer_diameter: Quantity | None = None
    width: Quantity | None = None
    height: Quantity | None = None
    material: str | None = None

    @model_validator(mode="after")
    def _the_shape_has_its_dimensions(self) -> Tube:
        needs = ("outer_diameter",) if self.shape == "round" else ("width", "height")
        missing = [name for name in needs if getattr(self, name) is None]
        if missing:
            raise _refuse(f"a {self.shape} tube needs {missing}", subject=missing[0])
        return self


class TSlotExtrusion(_Part):
    """A T-slot aluminium extrusion cut to ``length``, by its bundled ``designation``."""

    positive_fields = ("length",)

    name: Named
    designation: str
    length: Quantity


class SheetMetalBracket(_Part):
    """A bracket bent from one sheet: an ``L``, a ``U`` or a ``Z``.

    Flange lengths are outside dimensions. ``inside_radius`` is the bend's inside radius.
    ``k_factor`` locates the neutral axis for the flat pattern; it depends on the material,
    the thickness and the tooling, so it is an input with its ``k_factor_source`` and is
    never assumed. Without it the formed part is still drawn and the flat pattern is not.
    ``reduction_of_area_percent`` is the sheet's tensile reduction of area, with its
    ``reduction_of_area_source``; given one, the inside radius is compared with the smallest
    the material bends to without cracking.
    """

    not_lengths = ("k_factor", "reduction_of_area_percent")
    positive_fields = (
        "thickness",
        "inside_radius",
        "width",
        "flange_a",
        "flange_b",
        "flange_c",
        "k_factor",
        "reduction_of_area_percent",
    )
    at_most = MappingProxyType({"k_factor": 0.5, "reduction_of_area_percent": 100.0})

    name: Named
    shape: Literal["L", "U", "Z"] = "L"
    thickness: Quantity
    inside_radius: Quantity
    width: Quantity
    flange_a: Quantity
    flange_b: Quantity
    flange_c: Quantity | None = None
    k_factor: float | None = None
    k_factor_source: str | None = None
    reduction_of_area_percent: float | None = None
    reduction_of_area_source: str | None = None
    material: str | None = None

    @model_validator(mode="after")
    def _the_shape_has_its_flanges(self) -> SheetMetalBracket:
        if self.shape in ("U", "Z") and self.flange_c is None:
            raise _refuse(f"a {self.shape} bracket needs flange_c", subject="flange_c")
        if self.shape == "L" and self.flange_c is not None:
            raise _refuse(
                "an L bracket has two flanges; flange_c is for U and Z", subject="flange_c"
            )
        for name, straight in zip(_FLANGES, _straights(self), strict=False):
            if straight <= 0:
                raise _refuse(
                    f"{name} ({getattr(self, name)}) is shorter than its bends take up: each "
                    "bend uses inside_radius + thickness of the flange on either side of it",
                    subject=name,
                )
        if self.k_factor is not None and not (self.k_factor_source or "").strip():
            raise _refuse(
                "k_factor needs k_factor_source: the bend table or test it was read from",
                subject="k_factor_source",
            )
        if (
            self.reduction_of_area_percent is not None
            and not (self.reduction_of_area_source or "").strip()
        ):
            raise _refuse(
                "reduction_of_area_percent needs reduction_of_area_source: the material "
                "certificate or tensile test it was read from",
                subject="reduction_of_area_source",
            )
        return self


_FLANGES = ("flange_a", "flange_b", "flange_c")


def _straights(bracket: SheetMetalBracket) -> tuple[float, ...]:
    """The flat length of each flange between its bends, in mm.

    A flange length is an outside dimension, so every bend at an end of a flange takes
    ``inside_radius + thickness`` off it.
    """
    setback = bracket.inside_radius.to("mm").magnitude + bracket.thickness.to("mm").magnitude
    lengths = [getattr(bracket, name) for name in _FLANGES]
    lengths = [length.to("mm").magnitude for length in lengths if length is not None]
    return tuple(
        length - ((index > 0) + (index < len(lengths) - 1)) * setback
        for index, length in enumerate(lengths)
    )


class FlatPattern(_Part):
    """A bent bracket laid flat: its straights, its bends and the length they add up to."""

    not_lengths = ("k_factor",)

    straights: tuple[Quantity, ...]
    bends: int
    k_factor: float
    k_factor_source: str
    bend_allowance: Quantity
    developed_length: Quantity

    def __str__(self) -> str:
        return (
            f"flat pattern {self.developed_length.to('mm').magnitude:.2f} mm long: "
            f"{len(self.straights)} straights and {self.bends} bends of "
            f"{self.bend_allowance.to('mm').magnitude:.2f} mm allowance each, "
            f"K = {self.k_factor:g} from {self.k_factor_source}"
        )


def flat_pattern(bracket: SheetMetalBracket) -> FlatPattern | None:
    """The developed flat pattern of ``bracket``, or ``None`` when it states no K-factor.

    Each 90 degree bend adds the arc of its neutral fibre, the bend allowance
    ``(pi/2) * (inside_radius + k_factor * thickness)`` from
    :func:`anvilate.analysis.sheetmetal.bend_allowance`, to the straights between the bends.
    The K-factor is the declared one and is never assumed.
    """
    if bracket.k_factor is None:
        return None
    allowance = bend_allowance(
        bend_angle=90.0,
        inner_radius=bracket.inside_radius,
        thickness=bracket.thickness,
        k_factor=bracket.k_factor,
    )
    straights = _straights(bracket)
    bends = len(straights) - 1
    return FlatPattern(
        straights=tuple(Quantity(magnitude=value, unit="mm") for value in straights),
        bends=bends,
        k_factor=bracket.k_factor,
        k_factor_source=str(bracket.k_factor_source),
        bend_allowance=allowance,
        developed_length=Quantity(
            magnitude=sum(straights) + bends * allowance.to("mm").magnitude, unit="mm"
        ),
    )


class WallHoles(_Part):
    """Holes through one side wall of an enclosure: a bearing bore, a shaft seal, a gland.

    ``side`` is the wall's outward direction: ``+x`` and ``-x`` are the two walls across the
    width, ``+y`` and ``-y`` the two across the length. Each hole is positioned from the
    centre of the wall's free span -- between the floor's top and the rim, and between the
    two walls beside it -- ``x`` along the wall and ``y`` up it, as seen from outside, and
    goes through the wall; it must fit inside that span, so it cuts neither the floor nor a
    corner. Its round face is named after its tag, so a load or
    a connection on an axis finds the bore by the hole's own name.
    """

    side: Literal["+x", "-x", "+y", "-y"]
    holes: tuple[Hole, ...] = Field(min_length=1, max_length=64)


class Enclosure(_Part):
    """An open-topped box: outside ``width``, ``length`` and ``height`` with a ``wall``.
    ``wall_holes`` cuts holes through its side walls, one entry per wall."""

    positive_fields = ("width", "length", "height", "wall", "floor", "corner_radius")

    name: Named
    width: Quantity
    length: Quantity
    height: Quantity
    wall: Quantity
    floor: Quantity | None = None
    corner_radius: Quantity | None = None
    floor_holes: tuple[Hole, ...] = ()
    floor_patterns: tuple[HolePattern, ...] = ()
    wall_holes: tuple[WallHoles, ...] = ()
    material: str | None = None

    @model_validator(mode="after")
    def _each_wall_once(self) -> Enclosure:
        sides = [entry.side for entry in self.wall_holes]
        twice = sorted({side for side in sides if sides.count(side) > 1})
        if twice:
            raise _refuse(f"wall_holes names the {', '.join(twice)} wall more than once; "
                          "give each wall one entry holding all of its holes",
                          subject="wall_holes")  # fmt: skip
        return self


class EnclosureLid(_Part):
    """A flat lid: a plate ``width`` by ``length``, with an optional lip under it.

    The lip is a rectangular rim that drops into the box's opening and locates the lid. It
    states three dimensions together: ``lip_inset``, how far its outside face sits in from
    the plate's edge (the box's wall plus the clearance wanted); ``lip_wall``, its own
    thickness; and ``lip_height``, how far it drops below the plate. Holes are positioned
    from the centre of the top face and go through the plate.
    """

    positive_fields = (
        "width",
        "length",
        "thickness",
        "corner_radius",
        "lip_inset",
        "lip_wall",
        "lip_height",
    )

    name: Named
    width: Quantity
    length: Quantity
    thickness: Quantity
    corner_radius: Quantity | None = None
    lip_inset: Quantity | None = None
    lip_wall: Quantity | None = None
    lip_height: Quantity | None = None
    holes: tuple[Hole, ...] = ()
    hole_patterns: tuple[HolePattern, ...] = ()
    material: str | None = None

    @model_validator(mode="after")
    def _a_lip_has_all_three_dimensions(self) -> EnclosureLid:
        lip = ("lip_inset", "lip_wall", "lip_height")
        missing = [name for name in lip if getattr(self, name) is None]
        if missing and len(missing) < len(lip):
            raise _refuse("a lip states lip_inset, lip_wall and lip_height", subject=missing[0])
        return self


def _drawn_not_checked(what: str, name: str, *, until: str | None = None) -> Scorecard:
    """The one entry a part with no screen carries: drawn, and not checked.

    ``until`` is for a part that has a screen and has not been given what it runs on: it
    says what to declare.
    """
    checked = until or "no strength or fit check ships for it"
    return Scorecard(
        entries=(
            ScorecardEntry(
                name=f"{name} screening",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"this {what} is drawn, and {checked}; the "
                    "picture and the STEP file are its geometry, not a verdict on it"
                ),
            ),
        )
    )


def screen_mounting_plate(plate: MountingPlate) -> Scorecard:
    """A mounting plate is drawn and not checked."""
    return _drawn_not_checked("mounting plate", str(plate.name))


_BRACKET_REFERENCE = "Shigley, bending of a rectangular section and bearing on a fastener hole"
_BRACKET_ALLOWABLES = {
    "allowable_bending": "the bracket material's allowable bending stress",
    "allowable_bearing": "the bracket material's allowable bearing stress",
}
_NEEDS_A_BRACKET_LOAD = Need(
    declaration="element_params.load",
    takes=(
        "the force on the upright, square to it, with element_params.load_height saying "
        "how far above the bracket's underside it acts"
    ),
    dimension="[force]",
    units=("kN", "lbf"),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)


def screen_angle_bracket(
    bracket: AngleBracket, *, required_safety_factor: float = 2.0
) -> Scorecard:
    """Screen an angle bracket under a load on its upright, or say it is only drawn.

    Two limit states, at ``required_safety_factor`` (2.0, as on a clevis: the allowables
    are plain strengths with no code margin in them). The upright bends about its root, the
    top of the base leg, as a cantilever of the bracket's ``width`` and ``thickness`` with
    the load ``load_height − thickness`` above it; a stiffening rib is not counted, which
    leaves the plain section carrying the whole moment. The same force is shear on the
    base's fixings, and bears on its round holes, shared equally, at the smallest of them;
    a slot carries none of it along its length and is not counted.

    Without a ``load`` nothing is checked, and the one entry says so. Whether a hole is far
    enough from an edge is not checked: the rule for it is a table this library does not
    carry.
    """
    if bracket.load is None:
        (drawn,) = _drawn_not_checked(
            "angle bracket",
            str(bracket.name),
            until=(
                "its upright and its base holes are checked once it states the load on "
                "its upright: declare load and load_height, and the allowable each check "
                "is held against"
            ),
        ).entries
        return Scorecard(entries=(drawn.model_copy(update={"needs": (_NEEDS_A_BRACKET_LOAD,)}),))
    assert bracket.load_height is not None
    width, thickness = bracket.width.to("mm").magnitude, bracket.thickness.to("mm").magnitude
    arm = bracket.load_height.to("mm").magnitude - thickness
    holes = [hole.diameter.to("mm").magnitude for hole in bracket.base_holes]
    for pattern in bracket.base_patterns:
        count = (
            pattern.count
            if pattern.kind == "bolt_circle"
            else (pattern.count_x or 1) * (pattern.count_y or 1)
        )
        holes += [pattern.diameter.to("mm").magnitude] * (count or 0)

    def symbol(name: str, description: str, value: float) -> SymbolValue:
        return SymbolValue(
            symbol=name,
            description=description,
            value=Quantity(magnitude=value, unit="mm"),
            unit="mm",
        )

    common = {
        "allowables": _BRACKET_ALLOWABLES,
        "reference": _BRACKET_REFERENCE,
        "load": "load on the upright",
        "required_safety_factor": required_safety_factor,
    }
    w, t = symbol("w", "bracket width", width), symbol("t", "leg thickness", thickness)
    return Scorecard(
        entries=(
            _clevis_check(
                bracket,
                "leg bending",
                allowable="allowable_bending",
                # σ = M·c/I with M = P·a, c = t/2 and I = w·t³/12: the load over w·t²/(6·a).
                area=width * thickness**2 / (6 * arm) if arm > 0 else 0.0,
                symbolic="σ = 6 · P · a / (w · t²)",
                result=("σ", "bending stress in the upright where it meets the base"),
                inputs=(
                    symbol("a", "from the top of the base leg to the load", arm),
                    w,
                    t,
                ),
                no_area=(
                    "load_height",
                    "load_height is not above the base leg, which the upright stands on",
                ),
                **common,
            ),
            _clevis_check(
                bracket,
                "bolt bearing",
                allowable="allowable_bearing",
                area=len(holes) * min(holes) * thickness if holes else 0.0,
                symbolic="σ_b = P / (n · d · t)",
                result=("σ_b", "bearing stress on the base's holes"),
                inputs=(
                    SymbolValue(
                        symbol="n", description="round holes in the base", value=len(holes)
                    ),
                    symbol("d", "smallest base hole", min(holes) if holes else 0.0),
                    t,
                ),
                no_area=(
                    "base_holes",
                    "the base has no round hole to carry the load in bearing",
                ),
                **common,
            ),
        )
    )


def screen_plate_flange(flange: PlateFlange) -> Scorecard:
    """A plate flange is drawn and not checked."""
    return _drawn_not_checked("plate flange", str(flange.name))


def screen_spacer(spacer: Spacer) -> Scorecard:
    """A spacer is drawn and not checked."""
    return _drawn_not_checked("spacer", str(spacer.name))


def screen_bushing(bushing: Bushing) -> Scorecard:
    """A bushing is drawn and not checked."""
    return _drawn_not_checked("bushing", str(bushing.name))


def screen_standoff(standoff: Standoff) -> Scorecard:
    """A standoff is drawn and not checked."""
    return _drawn_not_checked("standoff", str(standoff.name))


def screen_shaft_collar(collar: ShaftCollar) -> Scorecard:
    """A shaft collar is drawn and not checked."""
    return _drawn_not_checked("shaft collar", str(collar.name))


# Named for what it is, with no section number: none is recorded here to read it from.
_SHOULDER_REFERENCE = (
    "Shigley, torsion and bending of a round shaft and stress concentration at a shoulder"
)
_NEEDS_A_SHAFT_TORQUE = Need(
    declaration="element_params.torque",
    takes="the torque the shaft carries through every step",
    dimension="[force] * [length]",
    units=("N*m", "lbf*in"),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)
_NEEDS_A_SHOULDER_FACTOR = Need(
    declaration="element_params.shoulder_stress_concentration",
    takes=(
        "the torsional stress-concentration factor of the shoulder fillet, read from a "
        "chart for its radius and the two diameters; the largest, if the shoulders differ"
    ),
    dimension="dimensionless",
    sources=(ValueSource.STANDARD, ValueSource.USER),
)
_NEEDS_A_SHAFT_ALLOWABLE = Need(
    declaration="element_params.allowable_shear",
    takes="the shaft material's allowable shear stress",
    dimension="[pressure]",
    units=("MPa", "ksi"),
    sources=(ValueSource.USER, ValueSource.STANDARD),
)
_NEEDS_A_SHAFT_MOMENT = Need(
    declaration="element_params.bending_moment",
    takes="the largest bending moment any shoulder of the shaft sees",
    dimension="[force] * [length]",
    units=("N*m", "lbf*in"),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)
_NEEDS_A_SHOULDER_BENDING_FACTOR = Need(
    declaration="element_params.shoulder_bending_stress_concentration",
    takes=(
        "the bending stress-concentration factor of the shoulder fillet, read from a "
        "chart for its radius and the two diameters; the largest, if the shoulders differ"
    ),
    dimension="dimensionless",
    sources=(ValueSource.STANDARD, ValueSource.USER),
)
_NEEDS_A_SHAFT_BENDING_ALLOWABLE = Need(
    declaration="element_params.allowable_bending",
    takes="the shaft material's allowable bending stress",
    dimension="[pressure]",
    units=("MPa", "ksi"),
    sources=(ValueSource.USER, ValueSource.STANDARD),
)
_NEEDS_A_SHOULDER = Need(
    declaration="element_params.steps",
    takes="two neighbouring steps of different diameters, which is what a shoulder is",
    dimension="[length]",
    units=("mm", "in"),
    sources=(ValueSource.USER,),
)


def _shoulder_check(
    shaft: SteppedShaft,
    check: str,
    *,
    diameter: Quantity | None,
    load: tuple[str, str, Quantity],
    factor: tuple[str, str, float | None, Need],
    allowable: tuple[str, Quantity | None, Need],
    geometry: float,
    result: tuple[str, str],
    required_safety_factor: float,
) -> tuple[ScorecardEntry, Quantity | None]:
    """One load at the governing shoulder: its entry, and the peak stress when there is one.

    The nominal stress is ``geometry``·load/(π·d³), 16 for a torque and 32 for a moment,
    raised by the factor the document states and held against the allowable it states.
    """
    name = f"{shaft.name} shoulder {check}"
    symbol, described, value = load
    factor_symbol, factor_field, stated, factor_need = factor
    allowable_field, strength, allowable_need = allowable
    for missing, why, need in (
        (
            diameter is None,
            "every step is one diameter, so the shaft has no shoulder to check",
            _NEEDS_A_SHOULDER,
        ),
        (
            stated is None,
            "the stress at a shoulder is the nominal stress times a factor set by its "
            f"fillet, and none is assumed; declare {factor_field}",
            factor_need,
        ),
    ):
        if missing:
            return (
                ScorecardEntry(
                    name=name,
                    status=CheckStatus.NOT_EVALUATED,
                    detail=f"not evaluated — {why}",
                    needs=(need,),
                ),
                None,
            )
    assert diameter is not None and stated is not None
    d = diameter.to("mm").magnitude
    peak = Quantity(
        magnitude=stated * geometry * value.to("N*mm").magnitude / (math.pi * d**3), unit="MPa"
    )
    if strength is None:
        return (
            ScorecardEntry(
                name=name,
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"not evaluated — shoulder {check} is held against {allowable_need.takes}, "
                    f"and none is assumed for a material; declare {allowable_field}"
                ),
                needs=(allowable_need,),
            ),
            peak,
        )
    result_symbol, result_described = result
    derivation = Derivation(
        symbolic=f"{result_symbol} = {factor_symbol} · {geometry:g} · {symbol} / (π · d³)",
        inputs=(
            SymbolValue(
                symbol=factor_symbol,
                description=f"stress-concentration factor at the shoulder in {check}, as stated",
                value=stated,
            ),
            SymbolValue(symbol=symbol, description=described, value=value, unit="N*mm"),
            SymbolValue(
                symbol="d",
                description="smallest diameter on the small side of a shoulder",
                value=diameter,
                unit="mm",
            ),
        ),
        result=SymbolValue(
            symbol=result_symbol, description=result_described, value=peak, unit="MPa"
        ),
        citation=_SHOULDER_REFERENCE,
    )
    entry = strength_scorecard(
        name, stress=peak, allowable=strength, required=required_safety_factor
    )
    return (
        entry.model_copy(update={"reference": _SHOULDER_REFERENCE, "derivation": derivation}),
        peak,
    )


def screen_stepped_shaft(shaft: SteppedShaft, *, required_safety_factor: float = 2.0) -> Scorecard:
    """Screen a stepped shaft at its shoulders under a torque, a moment or both.

    At ``required_safety_factor`` (2.0, as on a clevis: the allowables are plain strengths
    with no code margin in them). A torque makes the same nominal stress in every section
    of one diameter, 16·T/(π·d³), so the highest is in the smallest step, and a shoulder
    raises it there by the factor the document states. A bending moment does the same with
    32·M/(π·d³) and its own factor. Each check is made at the smallest diameter any shoulder
    has on its small side, which for the moment is conservative: the stated moment is the
    largest at any shoulder, wherever that shoulder is.

    A shaft carrying both is also held to the two peak stresses together, √(σ² + 3·τ²),
    against ``allowable_bending``. Neither factor is looked up: each depends on a fillet
    radius the element does not state. A keyway's own stress raiser and fatigue are not
    checked here; ``transmission_shaft`` screens one section for fatigue.
    """
    if shaft.torque is None and shaft.bending_moment is None:
        (drawn,) = _drawn_not_checked(
            "stepped shaft",
            str(shaft.name),
            until=(
                "its shoulders are checked once it states what it carries: declare torque "
                "with shoulder_stress_concentration and allowable_shear, or bending_moment "
                "with shoulder_bending_stress_concentration and allowable_bending"
            ),
        ).entries
        return Scorecard(
            entries=(
                drawn.model_copy(update={"needs": (_NEEDS_A_SHAFT_TORQUE, _NEEDS_A_SHAFT_MOMENT)}),
            )
        )
    diameters = [step.diameter.to("mm").magnitude for step in shaft.steps]
    small_sides = [min(here, there) for here, there in pairwise(diameters) if here != there]
    diameter = Quantity(magnitude=min(small_sides), unit="mm") if small_sides else None
    entries: list[ScorecardEntry] = []
    shear = normal = None
    if shaft.torque is not None:
        entry, shear = _shoulder_check(
            shaft,
            "torsion",
            diameter=diameter,
            load=("T", "torque carried", shaft.torque),
            factor=(
                "K_ts",
                "shoulder_stress_concentration",
                shaft.shoulder_stress_concentration,
                _NEEDS_A_SHOULDER_FACTOR,
            ),
            allowable=("allowable_shear", shaft.allowable_shear, _NEEDS_A_SHAFT_ALLOWABLE),
            geometry=16,
            result=("τ", "peak shear stress at the shoulder"),
            required_safety_factor=required_safety_factor,
        )
        entries.append(entry)
    if shaft.bending_moment is not None:
        entry, normal = _shoulder_check(
            shaft,
            "bending",
            diameter=diameter,
            load=("M", "largest bending moment at a shoulder", shaft.bending_moment),
            factor=(
                "K_t",
                "shoulder_bending_stress_concentration",
                shaft.shoulder_bending_stress_concentration,
                _NEEDS_A_SHOULDER_BENDING_FACTOR,
            ),
            allowable=(
                "allowable_bending",
                shaft.allowable_bending,
                _NEEDS_A_SHAFT_BENDING_ALLOWABLE,
            ),
            geometry=32,
            result=("σ", "peak bending stress at the shoulder"),
            required_safety_factor=required_safety_factor,
        )
        entries.append(entry)
    if shaft.torque is not None and shaft.bending_moment is not None:
        entries.append(_shoulder_combined(shaft, normal, shear, required_safety_factor))
    return Scorecard(entries=tuple(entries))


def _shoulder_combined(
    shaft: SteppedShaft,
    normal: Quantity | None,
    shear: Quantity | None,
    required_safety_factor: float,
) -> ScorecardEntry:
    """Both peak stresses at once, by distortion energy, against the bending allowable.

    A shaft that passes in torsion and in bending separately can still yield under the two
    together, so a shaft that states both loads is not left with two separate passes.
    """
    name = f"{shaft.name} shoulder combined"
    if normal is None or shear is None:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                "not evaluated — the two stresses are combined from the torsion and "
                "bending entries above, and one of them has no peak stress yet"
            ),
            needs=(_NEEDS_A_SHOULDER_FACTOR, _NEEDS_A_SHOULDER_BENDING_FACTOR),
        )
    if shaft.allowable_bending is None:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                "not evaluated — the combined stress is held against "
                f"{_NEEDS_A_SHAFT_BENDING_ALLOWABLE.takes}, and none is assumed for a "
                "material; declare allowable_bending"
            ),
            needs=(_NEEDS_A_SHAFT_BENDING_ALLOWABLE,),
        )
    sigma, tau = normal.to("MPa").magnitude, shear.to("MPa").magnitude
    combined = Quantity(magnitude=math.sqrt(sigma**2 + 3 * tau**2), unit="MPa")
    derivation = Derivation(
        symbolic="σ' = (σ ** 2 + 3 * τ ** 2) ** 0.5",
        inputs=(
            SymbolValue(
                symbol="σ", description="peak bending stress at the shoulder", value=normal
            ),
            SymbolValue(symbol="τ", description="peak shear stress at the shoulder", value=shear),
        ),
        result=SymbolValue(
            symbol="σ'",
            description="distortion-energy stress of the two together",
            value=combined,
            unit="MPa",
        ),
        citation=_SHOULDER_REFERENCE,
    )
    entry = strength_scorecard(
        name,
        stress=combined,
        allowable=shaft.allowable_bending,
        required=required_safety_factor,
    )
    return entry.model_copy(update={"reference": _SHOULDER_REFERENCE, "derivation": derivation})


def screen_pulley(pulley: Pulley) -> Scorecard:
    """A pulley is drawn and not checked."""
    return _drawn_not_checked("pulley", str(pulley.name))


# Named for what it is, with no section number: none is recorded here to read it from.
_CLEVIS_REFERENCE = "Shigley, joints loaded in shear: pin shear, bearing, tension, tear-out"
_NEEDS_A_CLEVIS_LOAD = Need(
    declaration="element_params.load",
    takes="the force on the clevis pin, pulling it away from the base",
    dimension="[force]",
    units=("kN", "lbf"),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)
_CLEVIS_ALLOWABLES = {
    "pin_allowable_shear": "the pin material's allowable shear stress",
    "allowable_bearing": "the ear material's allowable bearing stress",
    "allowable_tension": "the ear material's allowable tensile stress",
    "allowable_shear": "the ear material's allowable shear stress",
}


def _clevis_check(
    clevis: Any,
    check: str,
    *,
    allowable: str,
    area: float,
    symbolic: str,
    result: tuple[str, str],
    inputs: tuple[SymbolValue, ...],
    no_area: tuple[str, str],
    required_safety_factor: float,
    allowables: Mapping[str, str] | None = None,
    reference: str | None = None,
    load: str = "load on the pin",
) -> ScorecardEntry:
    """One limit state of a loaded part: the load over ``area`` (mm²) against an allowable.

    Written for the clevis and used by the angle bracket too, which names its own
    allowables, reference and load.
    """
    allowed = allowables or _CLEVIS_ALLOWABLES
    cited = reference or _CLEVIS_REFERENCE
    assert clevis.load is not None
    name = f"{clevis.name} {check}"
    strength = getattr(clevis, allowable)
    if strength is None:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                f"not evaluated — {check} is held against {allowed[allowable]}, "
                f"and none is assumed for a material; declare {allowable}"
            ),
            needs=(
                Need(
                    declaration=f"element_params.{allowable}",
                    takes=allowed[allowable],
                    dimension="[pressure]",
                    units=("MPa", "ksi"),
                    sources=(ValueSource.USER, ValueSource.STANDARD),
                ),
            ),
        )
    if area <= 0:
        field, why = no_area
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail=f"not evaluated — {why}, so there is no section to carry the load",
            needs=(
                Need(
                    declaration=f"element_params.{field}",
                    takes=f"a {field.replace('_', ' ')} that leaves the part a section here",
                    dimension="[length]",
                    units=("mm", "in"),
                    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
                ),
            ),
        )
    stress = Quantity(magnitude=clevis.load.to("N").magnitude / area, unit="MPa")
    symbol, description = result
    derivation = Derivation(
        symbolic=symbolic,
        inputs=(
            SymbolValue(symbol="P", description=load, value=clevis.load, unit="N"),
            *inputs,
        ),
        result=SymbolValue(symbol=symbol, description=description, value=stress, unit="MPa"),
        citation=cited,
    )
    return ScorecardEntry.from_safety_factor(
        name,
        computed=strength.to("MPa").magnitude / stress.magnitude,
        required=required_safety_factor,
    ).model_copy(update={"reference": cited, "derivation": derivation})


def screen_clevis(clevis: Clevis, *, required_safety_factor: float = 2.0) -> Scorecard:
    """Screen a clevis's pin and ears under the load on its pin, or say it is only drawn.

    Four limit states, each the load over the area that carries it, against the allowable
    it names at ``required_safety_factor`` (2.0, as on a shaft key: the allowables are plain
    material strengths with no code margin in them). The pin shears on two planes, one at
    each ear; the ears bear on the pin, pull apart across the hole, and tear out above it
    on two planes each, taken from the edge of the hole to the top of the ear.

    A check whose allowable is not declared is not evaluated and names it. Without a
    ``load`` nothing is checked, and the one entry says so. The base and whatever holds it
    are not part of this element.
    """
    if clevis.load is None:
        (drawn,) = _drawn_not_checked(
            "clevis",
            str(clevis.name),
            until=(
                "its pin and ears are checked once it states the load on its pin: declare "
                "load, and the allowable each check is held against"
            ),
        ).entries
        return Scorecard(entries=(drawn.model_copy(update={"needs": (_NEEDS_A_CLEVIS_LOAD,)}),))
    pin = clevis.pin_diameter.to("mm").magnitude
    depth = clevis.depth.to("mm").magnitude
    ear = (clevis.width.to("mm").magnitude - clevis.gap.to("mm").magnitude) / 2
    above = clevis.height.to("mm").magnitude - clevis.pin_height.to("mm").magnitude - pin / 2
    millimetres = {"d": pin, "t": ear, "w": depth, "a": above}
    described = {
        "d": "pin diameter",
        "t": "thickness of one ear, (width − gap)/2",
        "w": "ear width across the pin hole (depth)",
        "a": "from the edge of the pin hole to the top of the ear",
    }
    symbols = {
        symbol: SymbolValue(
            symbol=symbol,
            description=described[symbol],
            value=Quantity(magnitude=value, unit="mm"),
            unit="mm",
        )
        for symbol, value in millimetres.items()
    }
    no_ear = ("gap", "gap is not below width, which leaves the ears no thickness")

    def check(name: str, allowable: str, area: float, symbolic: str, result, uses, no_area):
        return _clevis_check(
            clevis,
            name,
            allowable=allowable,
            area=area,
            symbolic=symbolic,
            result=result,
            inputs=tuple(symbols[symbol] for symbol in uses),
            no_area=no_area,
            required_safety_factor=required_safety_factor,
        )

    return Scorecard(
        entries=(
            check(
                "pin shear",
                "pin_allowable_shear",
                2 * math.pi * pin**2 / 4,
                "τ_p = P / (2 · π · d² / 4)",
                ("τ_p", "shear stress in the pin, on two planes"),
                "d",
                ("pin_diameter", "the pin has no diameter"),
            ),
            check(
                "ear bearing",
                "allowable_bearing",
                2 * pin * ear,
                "σ_b = P / (2 · d · t)",
                ("σ_b", "bearing stress of the pin on the two ears"),
                "dt",
                no_ear,
            ),
            check(
                "ear net tension",
                "allowable_tension",
                2 * (depth - pin) * ear if ear > 0 else 0.0,
                "σ_t = P / (2 · (w − d) · t)",
                ("σ_t", "tensile stress across the two ears beside the hole"),
                "wdt",
                ("pin_diameter", "pin_diameter is not below depth") if ear > 0 else no_ear,
            ),
            check(
                "ear shear-out",
                "allowable_shear",
                4 * above * ear if ear > 0 else 0.0,
                "τ_s = P / (4 · a · t)",
                ("τ_s", "shear stress on the two tear-out planes of each ear"),
                "at",
                ("pin_height", "the pin hole reaches the top of the ear") if ear > 0 else no_ear,
            ),
        )
    )


def screen_tube(tube: Tube) -> Scorecard:
    """A tube is drawn and not checked."""
    return _drawn_not_checked("tube", str(tube.name))


def screen_t_slot_extrusion(profile: TSlotExtrusion) -> Scorecard:
    """An extrusion profile is drawn and not checked."""
    return _drawn_not_checked("extrusion profile", str(profile.name))


_NEEDS_A_K_FACTOR = Need(
    declaration="element_params.k_factor",
    takes=(
        "the neutral-axis position for this material, thickness and tooling, from the "
        "shop's bend table, with element_params.k_factor_source naming that table"
    ),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)


def screen_sheet_metal_bracket(bracket: SheetMetalBracket) -> Scorecard:
    """A sheet-metal bracket is drawn and not checked, and its flat pattern is stated.

    With a K-factor the developed length is stated beside the drawn part, with the K-factor
    and bend allowance behind it. Without one the flat pattern is not evaluated, and the
    entry names the K-factor as what it needs. The inside radius is compared with the
    smallest the sheet bends to when its reduction of area is declared.
    """
    (drawn,) = _drawn_not_checked("sheet-metal bracket", str(bracket.name)).entries
    radius = _bend_radius_entry(bracket)
    flat = flat_pattern(bracket)
    if flat is not None:
        stated = drawn.model_copy(update={"detail": f"{drawn.detail}. Its {flat}"})
        return Scorecard(entries=(stated, radius))
    missing = ScorecardEntry(
        name=f"{bracket.name} flat pattern",
        status=CheckStatus.NOT_EVALUATED,
        detail=(
            "not evaluated — the developed length needs k_factor, and none is assumed: it "
            "depends on the material, the thickness and the tooling"
        ),
        needs=(_NEEDS_A_K_FACTOR,),
    )
    return Scorecard(entries=(drawn, missing, radius))


_NEEDS_A_REDUCTION_OF_AREA = Need(
    declaration="element_params.reduction_of_area_percent",
    takes=(
        "the sheet's tensile reduction of area in percent, from its material certificate "
        "or a tensile test, with element_params.reduction_of_area_source naming it"
    ),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)


def _bend_radius_entry(bracket: SheetMetalBracket) -> ScorecardEntry:
    """The inside radius against the smallest the sheet bends to without cracking.

    The minimum is :func:`anvilate.analysis.sheetmetal.minimum_bend_radius`, an empirical
    rule on the declared reduction of area. A radius under it fails. A radius over it is
    stated and not passed: the rule is a screen for the outer fibre cracking, and grain
    direction, edge condition and temper move the real limit.
    """
    name = f"{bracket.name} bend radius"
    if bracket.reduction_of_area_percent is None:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                "not evaluated — the smallest radius this sheet bends to needs its "
                "reduction_of_area_percent, and none is assumed for a material"
            ),
            needs=(_NEEDS_A_REDUCTION_OF_AREA,),
        )
    minimum = minimum_bend_radius(
        thickness=bracket.thickness,
        reduction_of_area_percent=bracket.reduction_of_area_percent,
    )
    basis = (
        f"minimum {minimum.to('mm').magnitude:g} mm = thickness x (50 / "
        f"{bracket.reduction_of_area_percent:g} - 1), reduction of area from "
        f"{bracket.reduction_of_area_source}"
    )
    if bracket.inside_radius.to("mm").magnitude < minimum.to("mm").magnitude:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.FAIL,
            detail=(
                f"inside_radius {bracket.inside_radius} is under the smallest this sheet "
                f"bends to without cracking its outer fibre ({basis}). Raise inside_radius "
                "to the minimum or more, or bend a more ductile sheet"
            ),
        )
    return ScorecardEntry(
        name=name,
        status=CheckStatus.NOT_EVALUATED,
        detail=(
            f"inside_radius {bracket.inside_radius} is at or over the empirical minimum "
            f"({basis}) — which is not a pass: grain direction, edge condition and temper "
            "move the real limit, and the shop's bend table decides it"
        ),
    )


def screen_enclosure(enclosure: Enclosure) -> Scorecard:
    """An enclosure is drawn and not checked."""
    return _drawn_not_checked("enclosure", str(enclosure.name))


def screen_enclosure_lid(lid: EnclosureLid) -> Scorecard:
    """An enclosure lid is drawn and not checked."""
    return _drawn_not_checked("enclosure lid", str(lid.name))
