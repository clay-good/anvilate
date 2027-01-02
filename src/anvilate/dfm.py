"""Geometric DFM rules: the built solid read the way a shop quoting it would.

A part can pass every strength check and still come back from the shop with a list: an
inside corner sharper than any end mill, a hole twelve diameters deep, a flange hole too
close to a bend to form, a molded wall with no draft, an overhang a printer cannot build
without support. None of these needs a solver. Each is a measurement of the built solid
against a threshold in a **process profile**.

Every threshold says where it came from. The bundled ones are **practice defaults**,
labelled as such on every finding: common shop figures, not a standard's clause. A shop
replaces any of them with its own number and its source (:meth:`ProcessProfile.override`),
and the finding then names that source. A licensed handbook's thresholds are never
bundled; a user enters them with their citation.

What is measured, on the solid itself:

- **Internal corner radius** (CNC milling): every concave fillet about the tool axis, and
  every sharp concave straight edge along it (radius 0), found by probing beside the edge:
  for an edge between faces with outward normals n₁ and n₂, the point m + ε(n₁ − n₂) is
  inside the material only when the edge is concave. A corner across the tool axis, where
  a wall meets the floor a flat end mill cuts, takes no cutter radius and is not judged.
- **Hole depth ratio** (CNC milling): each drilled feature's depth over its diameter.
- **Slenderness** (CNC turning): the part's length along the spindle over its largest
  diameter across it, and each exterior cylindrical section's length over its own diameter.
- **Bend radius and hole-to-bend, hole-to-edge distances** (sheet metal): from the
  developed flat profile, in thicknesses.
- **Draft** (injection molding): every face's angle to the pull direction; a planar face
  or a cylinder about the pull axis with less than the profile's draft is reported.
- **Rib ratio** (injection molding): the declared rib over the declared wall it stands on.

:func:`profile_for` picks the pack from the process a spec declares. A rule that cannot
read its property off the part (a wall ratio over fewer than two declared walls) is not
evaluated, naming what is missing, rather than passed.
- **Overhang** (additive, material extrusion): every down-facing planar face's angle above
  horizontal against the build direction, skipping faces on the build plate. Curved
  down-facing faces are not measured, and the report says so.
- **Wall thickness** (material extrusion, powder bed fusion; molding and casting where
  the part declares fewer than two walls): the material under each planar face, the
  diameter of the largest ball that fits there. Powder bed fusion has no overhang rule:
  the powder holds an overhang up.

Findings are :class:`~anvilate.scorecard.ScorecardEntry` objects, one per rule, naming
the faces or features at fault and the measured value against the limit; a bend also
names the inside radius that meets it. They are manufacturability findings: they sit
beside the physics verdicts and change none of them.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from math import acos, asin, degrees, hypot, pi, sqrt
from typing import Any, Self

from pydantic import ConfigDict, model_validator

from ._models import Named, Provenance, StatableModel
from .derivation import DerivationAbsence, Underived
from .geometry import BuiltGeometry
from .refusal import RefusalError, Remedy
from .scorecard import (
    CheckStatus,
    Comparison,
    LimitSense,
    Need,
    ScorecardEntry,
    ValueSource,
)
from .units import Quantity, require_finite

__all__ = [
    "DfmProcess",
    "DfmThreshold",
    "ProcessProfile",
    "default_profile",
    "profile_for",
    "screen_dfm",
]

_PRACTICE = "practice default (a common shop figure, not a standard's clause)"
_PROFILE_SOURCE = "the shop's process profile, with its source"
#: The declared dimensions that are walls, for the uniformity rule.
_WALL_KEYS = frozenset({"wall", "floor", "thickness", "lid_thickness", "rib", "boss_wall"})
#: The catalogued failure mode every DFM entry answers (anvilate.failure_modes).
_ADDRESSES = ("a feature the shop cannot make as drawn",)


class _DfmInputError(RefusalError, ValueError):
    """A DFM input that cannot be used without correction."""


def _refusal(message: str, *, subject: str, source: str = _PROFILE_SOURCE) -> _DfmInputError:
    return _DfmInputError(
        message, remedies=(Remedy(action="replace", subject=subject, source=source),)
    )


class DfmProcess(StrEnum):
    """The processes a profile describes."""

    CNC_MILLING = "cnc_milling"
    CNC_TURNING = "cnc_turning"
    SHEET_METAL = "sheet_metal"
    INJECTION_MOLDING = "injection_molding"
    DIE_CASTING = "die_casting"
    ADDITIVE = "additive"
    POWDER_BED_FUSION = "powder_bed_fusion"


# rule: (unit, the sense that passes, what it is) — one meaning per rule, whatever process.
_RULES: dict[str, tuple[str, LimitSense, str]] = {
    "internal_radius_min": (
        "mm",
        LimitSense.AT_LEAST,
        "the smallest inside corner radius the shop's tools cut",
    ),
    "hole_depth_ratio_max": (
        "dimensionless",
        LimitSense.AT_MOST,
        "the deepest hole, in diameters, the shop drills",
    ),
    "slenderness_max": (
        "dimensionless",
        LimitSense.AT_MOST,
        "the longest part, in diameters, turned held at one end with no tailstock or steady",
    ),
    "bend_radius_ratio_min": (
        "dimensionless",
        LimitSense.AT_LEAST,
        "the smallest inside bend radius, in thicknesses",
    ),
    "hole_to_bend_min": (
        "dimensionless",
        LimitSense.AT_LEAST,
        "a hole's edge to a bend line less the inside bend radius, in thicknesses",
    ),
    "hole_to_edge_min": (
        "dimensionless",
        LimitSense.AT_LEAST,
        "a hole's edge to the blank's edge, in thicknesses",
    ),
    "flange_length_min": (
        "dimensionless",
        LimitSense.AT_LEAST,
        "the shortest flange the brake forms, in thicknesses",
    ),
    "draft_min": ("degree", LimitSense.AT_LEAST, "the least draft on a face along the pull"),
    "rib_ratio_max": (
        "dimensionless",
        LimitSense.AT_MOST,
        "a rib's thickness over the nominal wall it stands on, so it does not sink",
    ),
    "wall_ratio_max": (
        "dimensionless",
        LimitSense.AT_MOST,
        "the thickest declared wall over the thinnest, for even filling",
    ),
    "wall_min": (
        "mm",
        LimitSense.AT_LEAST,
        "the thinnest wall the process builds, measured under each planar face",
    ),
    "overhang_min": (
        "degree",
        LimitSense.AT_LEAST,
        "the least angle above horizontal a down-facing face builds unsupported",
    ),
}

# (process, rule): the bundled practice default.
_DEFAULTS: dict[tuple[DfmProcess, str], float] = {
    (DfmProcess.CNC_MILLING, "internal_radius_min"): 1.0,
    (DfmProcess.CNC_MILLING, "hole_depth_ratio_max"): 10.0,
    (DfmProcess.CNC_TURNING, "slenderness_max"): 4.0,
    (DfmProcess.SHEET_METAL, "bend_radius_ratio_min"): 1.0,
    (DfmProcess.SHEET_METAL, "hole_to_bend_min"): 2.5,
    (DfmProcess.SHEET_METAL, "hole_to_edge_min"): 2.0,
    (DfmProcess.SHEET_METAL, "flange_length_min"): 4.0,
    (DfmProcess.INJECTION_MOLDING, "draft_min"): 1.0,
    (DfmProcess.INJECTION_MOLDING, "wall_ratio_max"): 2.0,
    (DfmProcess.INJECTION_MOLDING, "rib_ratio_max"): 0.6,
    (DfmProcess.DIE_CASTING, "draft_min"): 1.0,
    (DfmProcess.DIE_CASTING, "wall_ratio_max"): 2.0,
    (DfmProcess.ADDITIVE, "overhang_min"): 45.0,
    (DfmProcess.ADDITIVE, "wall_min"): 0.8,
    (DfmProcess.POWDER_BED_FUSION, "wall_min"): 0.7,
}  # fmt: skip


class DfmThreshold(StatableModel):
    """One rule's limit in a process profile, and where it came from."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: A threshold is a requirement, so it must be finite: a NaN limit compared false
    #: against every measurement and reported "within nan mm" as a pass.
    states_requirements = True

    rule: Named
    value: float
    unit: Named
    source: Provenance
    practice_default: bool

    @model_validator(mode="after")
    def _a_limit_the_screen_reads_as_written(self) -> Self:
        # The screen compares a measurement with `value` in the rule's own unit and never
        # converts, so a threshold built directly or read back from JSON is held to what
        # `override` already holds a shop's number to.
        if self.rule not in _RULES:
            raise _refusal(f"no DFM rule is named '{self.rule}'; the rules are "
                           f"{', '.join(sorted(_RULES))}", subject="rule")  # fmt: skip
        unit = _RULES[self.rule][0]
        if self.unit != unit:
            raise _refusal(f"'{self.rule}' is stated in {unit}, and the screen reads its value "
                           f"in {unit} as written; got unit '{self.unit}'. Convert the "
                           f"value rather than relabel it", subject="unit")  # fmt: skip
        _check_value(self.rule, self.value)
        if self.practice_default and self.source != _PRACTICE:
            raise _refusal("a threshold marked as a practice default carries the practice-"
                           "default source; a shop's own figure sets practice_default false "
                           "and names its source", subject="practice_default")  # fmt: skip
        return self


def _check_value(rule: str, value: float) -> None:
    if value < 0:
        raise _refusal(f"a threshold is zero or positive; got {value}", subject="value")
    if _RULES[rule][0] == "degree" and value > 90:
        # Draft and overhang are angles between a face and an axis or a plane: 0° to 90°.
        # A limit past 90° fails every face it reads, which no shop means.
        raise _refusal(f"'{rule}' is an angle from 0° to 90°; got {value:g}°", subject="value")


class ProcessProfile(StatableModel):
    """A process's DFM thresholds; practice defaults until a shop overrides them with a source."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    process: DfmProcess
    thresholds: tuple[DfmThreshold, ...]

    @model_validator(mode="after")
    def _one_threshold_per_rule(self) -> Self:
        # `threshold` answers the first match and `override` replaced every match, so a
        # profile holding a rule twice screened against one figure and reported the other.
        rules = [t.rule for t in self.thresholds]
        repeated = sorted({r for r in rules if rules.count(r) > 1})
        if repeated:
            raise _refusal(f"a profile holds each rule once; {', '.join(repeated)} appears "
                           f"more than once", subject="thresholds")  # fmt: skip
        return self

    def threshold(self, rule: str) -> DfmThreshold:
        """The threshold for ``rule``, refusing one this profile does not hold."""
        for t in self.thresholds:
            if t.rule == rule:
                return t
        raise _refusal(f"profile for {self.process.value} has no rule '{rule}'; it holds "
                       f"{[t.rule for t in self.thresholds]}", subject="rule")  # fmt: skip

    def override(self, rule: str, value: float, *, source: str) -> ProcessProfile:
        """This profile with ``rule`` set to the shop's ``value``, citing ``source``."""
        current = self.threshold(rule)
        v = require_finite(value, name="value")
        _check_value(rule, v)
        if not isinstance(source, str) or not source.strip():
            raise _refusal("an override names its source: the shop standard or the "
                           "machine's documented capability", subject="source")  # fmt: skip
        replaced = DfmThreshold(rule=rule, value=v, unit=current.unit, source=source,
                                practice_default=False)  # fmt: skip
        return self.model_copy(
            update={"thresholds": tuple(replaced if t.rule == rule else t for t in self.thresholds)}
        )


def default_profile(process: DfmProcess) -> ProcessProfile:
    """The bundled practice defaults for ``process``, each labelled as one."""
    if not isinstance(process, DfmProcess):
        raise _refusal(f"process must be a DfmProcess; got {process!r}", subject="process")
    return ProcessProfile(
        process=process,
        thresholds=tuple(
            DfmThreshold(
                rule=rule,
                value=value,
                unit=_RULES[rule][0],
                source=_PRACTICE,
                practice_default=True,
            )
            for (p, rule), value in _DEFAULTS.items()
            if p is process
        ),
    )


# The process a spec declares, and the pack it reads. FDM is material extrusion (the
# additive pack) and SLS powder bed fusion; grinding, wire EDM and reaming are finishing
# operations with no pack of their own.
_PACKS = {
    "cnc_milling": DfmProcess.CNC_MILLING,
    "cnc_turning": DfmProcess.CNC_TURNING,
    "sheet_metal": DfmProcess.SHEET_METAL,
    "injection_molding": DfmProcess.INJECTION_MOLDING,
    "die_casting": DfmProcess.DIE_CASTING,
    "fdm": DfmProcess.ADDITIVE,
    "sls": DfmProcess.POWDER_BED_FUSION,
}


def profile_for(process: Any) -> ProcessProfile:
    """The practice-default profile for the process a spec declares (``manufacturing.process``).

    Refused, naming the processes that have a pack, for one that has none.
    """
    name = str(getattr(process, "value", process))
    pack = _PACKS.get(name)
    if pack is None:
        raise _refusal(f"no DFM rule pack reads the process '{name}'; packs exist for "
                       f"{', '.join(sorted(_PACKS))}", subject="process",
                       source="the spec's manufacturing.process")  # fmt: skip
    return default_profile(pack)


# --- measuring the solid -------------------------------------------------------------------


@dataclass(frozen=True)
class _Item:
    where: str
    value: float


def _unit(v: Any) -> tuple[float, float, float]:
    x, y, z = float(v.X), float(v.Y), float(v.Z)
    n = sqrt(x * x + y * y + z * z) or 1.0
    return x / n, y / n, z / n


def _point(v: Any) -> tuple[float, float, float]:
    return float(v.X), float(v.Y), float(v.Z)


def _dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _face_tag(built: BuiltGeometry, face: Any) -> str:
    for tag, faces in built.faces.items():
        if any(face.is_same(f) for f in faces):
            return tag
    return "untagged face"


def _turning_sections(built: BuiltGeometry, along: int) -> list[_Item]:
    """Full exterior cylinders, joining touching face spans but never bridging a step.

    Group by axis and radius within each solid so STEP face splits do not shorten a
    section. Area must cover the full cylindrical wall; partial rounds are not sections.
    """
    from .geometry import _canonical_axis

    items = []
    for solid in built.shape.solids():
        groups: dict[tuple[Any, float], list[tuple[float, float, float]]] = {}
        for face in solid.faces():
            if face.geom_type.name != "CYLINDER":
                continue
            axis = face.axis_of_rotation
            if abs(_unit(axis.direction)[along]) < 1 - 1e-9:
                continue
            origin, direction = _canonical_axis(_point(axis.position), _unit(axis.direction))
            on = _point(face.position_at(0.5, 0.5))
            offset = tuple(on[i] - origin[i] for i in range(3))
            axial = _dot(offset, direction)
            radial = tuple(offset[i] - axial * direction[i] for i in range(3))
            if _dot(radial, _unit(face.normal_at(face.position_at(0.5, 0.5)))) <= 0:
                continue  # inward-facing cylinders are bores, not exterior sections
            box = face.bounding_box()
            start, end = _point(box.min)[along], _point(box.max)[along]
            key = (origin, round(float(face.radius), 7))
            groups.setdefault(key, []).append((start, end, float(face.area)))
        for (origin, radius), spans in sorted(groups.items()):
            merged: list[tuple[float, float, float]] = []
            for start, end, area in sorted(spans):
                if merged and start <= merged[-1][1] + 1e-6:
                    lo, hi, total = merged.pop()
                    merged.append((lo, max(hi, end), total + area))
                else:
                    merged.append((start, end, area))
            for start, end, area in merged:
                length, diameter = end - start, 2 * radius
                if length <= 1e-6 or area < 0.999999 * pi * diameter * length:
                    continue
                items.append(
                    _Item(
                        f"exterior section on axis through {origin}, "
                        f"length {length:g} mm over diameter {diameter:g} mm",
                        length / diameter,
                    )
                )
    return items


def _thickness_map(built: BuiltGeometry) -> list[_Item]:
    """The wall thickness under each planar face, measured on the solid.

    From a point on the face, a ray inward along the face's normal gives the depth of
    material beneath it, and twice the distance from the ray's midpoint to the nearest face
    bounds it from the side, so a rim measures its width and not its height: the thickness is
    the smaller, the diameter of the largest ball that fits there. Curved faces are not
    sampled.
    """
    from OCP.BRep import BRep_Builder, BRep_Tool  # type: ignore[import-untyped]
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex  # type: ignore[import-untyped]
    from OCP.BRepClass import BRepClass_FaceClassifier  # type: ignore[import-untyped]
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape  # type: ignore[import-untyped]
    from OCP.BRepTools import BRepTools  # type: ignore[import-untyped]
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Pnt2d  # type: ignore[import-untyped]
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector  # type: ignore[import-untyped]
    from OCP.TopAbs import TopAbs_IN  # type: ignore[import-untyped]
    from OCP.TopoDS import TopoDS_Compound  # type: ignore[import-untyped]

    shape = built.shape
    rays = IntCurvesFace_ShapeIntersector()
    rays.Load(shape.wrapped, 1e-6)
    boundary = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(boundary)
    for face in shape.faces():
        builder.Add(boundary, face.wrapped)
    fractions = (0.5, 0.25, 0.75, 0.1, 0.9)
    items = []
    for face in shape.faces():
        if face.geom_type.name != "PLANE":
            continue
        # A point on the face itself: a ring's centroid sits over its hole.
        umin, umax, vmin, vmax = BRepTools.UVBounds_s(face.wrapped)
        surface = BRep_Tool.Surface_s(face.wrapped)
        on = next(
            (
                surface.Value(umin + fu * (umax - umin), vmin + fv * (vmax - vmin))
                for fu in fractions
                for fv in fractions
                if BRepClass_FaceClassifier(
                    face.wrapped,
                    gp_Pnt2d(umin + fu * (umax - umin), vmin + fv * (vmax - vmin)),
                    1e-7,
                ).State()
                == TopAbs_IN
            ),
            None,
        )
        if on is None:
            continue
        n = _unit(face.normal_at(face.center()))
        eps = 1e-4
        start = gp_Pnt(on.X() - n[0] * eps, on.Y() - n[1] * eps, on.Z() - n[2] * eps)
        rays.Perform(gp_Lin(start, gp_Dir(-n[0], -n[1], -n[2])), 0.0, 1e9)
        if rays.NbPnt() == 0:
            continue
        depth = min(rays.WParameter(i) for i in range(1, rays.NbPnt() + 1)) + eps
        middle = gp_Pnt(
            *(c - k * depth / 2 for c, k in zip((on.X(), on.Y(), on.Z()), n, strict=True))
        )
        side = BRepExtrema_DistShapeShape(
            BRepBuilderAPI_MakeVertex(middle).Vertex(), boundary
        ).Value()
        where = tuple(round(c, 1) for c in (on.X(), on.Y(), on.Z()))
        items.append(_Item(f"{_face_tag(built, face)} at {where}", min(depth, 2 * side)))
    return items


def _internal_radii(built: BuiltGeometry, tool: tuple[float, float, float]) -> list[_Item]:
    from build123d import Vector

    from .context import _solid_facts

    items = [
        _Item(f"concave fillet about {tuple(round(a, 3) for a in c.axis)} at "
              f"{tuple(round(p, 1) for p in c.position_mm)}", c.diameter_mm / 2)
        for c in _solid_facts(built.shape).cylinders
        if c.kind == "fillet" and abs(_dot(c.axis, tool)) > 0.999
    ]  # fmt: skip
    shape = built.shape
    for edge in shape.edges():
        if edge.geom_type.name != "LINE":
            continue
        # Only a corner along the tool axis takes the cutter's radius: a flat end mill
        # leaves a sharp corner where a wall meets the floor it cuts.
        if abs(_dot(_unit(edge.tangent_at(0.5)), tool)) < 0.999:
            continue
        faces = [f for f in shape.faces() if any(edge.is_same(e) for e in f.edges())]
        if len(faces) != 2 or any(f.geom_type.name != "PLANE" for f in faces):
            continue
        mid = edge.position_at(0.5)
        n1, n2 = (_unit(f.normal_at(mid)) for f in faces)
        if abs(_dot(n1, n2)) > 0.999:
            continue
        eps = 0.05
        probe = Vector(*(m + eps * (a - b) for m, a, b in zip(tuple(mid), n1, n2, strict=True)))
        if shape.is_inside(probe):
            items.append(_Item(f"sharp internal edge at {tuple(round(float(c), 1) for c in mid)}",
                               0.0))  # fmt: skip
    return items


def _segment_distance(
    p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]
) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length2))
    return hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _vector(direction: tuple[float, float, float] | None, name: str) -> tuple[float, float, float]:
    if direction is None:
        raise _refusal(
            f"this process needs a {name}: the cutter's axis, the mold's pull, or the build "
            "direction, as the setup fixes it",
            subject=name,
            source="the tooling or build setup",
        )
    x, y, z = (require_finite(c, name=name) for c in direction)
    n = sqrt(x * x + y * y + z * z)
    if n == 0:
        raise _refusal(
            f"{name} is the zero vector", subject=name, source="the tooling or build setup"
        )
    return x / n, y / n, z / n


# --- the rules -----------------------------------------------------------------------------


def _entry(
    built: BuiltGeometry,
    rule: str,
    threshold: DfmThreshold,
    items: list[_Item],
    *,
    label: str,
    note: str = "",
    unmeasured: str | None = None,
    needs: str = "",
) -> ScorecardEntry:
    unit, sense, meaning = _RULES[rule]
    basis = "a practice default" if threshold.practice_default else threshold.source
    reason = Underived(
        kind=DerivationAbsence.NUMERIC_RESULT,
        reason=f"measured on the built solid of {built.pattern}: {meaning}",
    )
    name = f"DFM {rule.replace('_', ' ')}: {built.name}"
    if unmeasured is not None:
        # Not a pass: the rule could not read its property off this part, which is not the
        # same as the part having none of it to judge.
        detail = f"{label} not measured on {built.name}: {unmeasured}"
        need = Need(declaration="element_params.wall", takes=needs, dimension="[length]",
                    units=("mm",), sources=(ValueSource.USER,))  # fmt: skip
        return ScorecardEntry(name=name, status=CheckStatus.NOT_EVALUATED, underived=reason,
                              detail=detail, needs=(need,))  # fmt: skip
    if not items:
        return ScorecardEntry(name=name, status=CheckStatus.PASS, underived=reason,
                              detail=f"no {label} to judge on {built.name}{note}")  # fmt: skip
    worst = (min if sense is LimitSense.AT_LEAST else max)(items, key=lambda i: i.value)
    failing = [
        i
        for i in items
        if (
            i.value < threshold.value if sense is LimitSense.AT_LEAST else i.value > threshold.value
        )
    ]
    comparison = Comparison(
        measured=Quantity(magnitude=worst.value, unit=unit),
        limit=Quantity(magnitude=threshold.value, unit=unit),
        sense=sense,
        measured_label=f"worst {label}",
        # The source is free text and may carry a unit of its own ("30 mm V-die"), so it
        # stays in the detail; the label says only what kind of limit it is.
        limit_label="limit (a practice default)"
        if threshold.practice_default
        else "limit (the shop's override)",
    )
    suffix = {"mm": " mm", "degree": "°"}.get(unit, "")
    where = "; ".join(f"{i.where} ({i.value:.3g}{suffix})" for i in failing[:5])
    more = f" and {len(failing) - 5} more" if len(failing) > 5 else ""
    detail = (
        f"{len(failing)} of {len(items)} {label} beyond the limit of "
        f"{threshold.value:g}{suffix} ({basis}): {where}{more}{note}"
        if failing
        else f"all {len(items)} {label} within {threshold.value:g}{suffix} ({basis}){note}"
    )
    return ScorecardEntry(
        name=name,
        status=CheckStatus.FAIL if failing else CheckStatus.PASS,
        detail=detail,
        comparison=comparison,
        underived=reason,
    )


def screen_dfm(
    built: BuiltGeometry,
    profile: ProcessProfile,
    *,
    pull_direction: tuple[float, float, float] | None = None,
    build_direction: tuple[float, float, float] | None = None,
    tool_direction: tuple[float, float, float] | None = None,
) -> tuple[ScorecardEntry, ...]:
    """The DFM findings for a built part under ``profile``, one entry per rule.

    ``tool_direction`` (CNC milling and turning), ``pull_direction`` (injection molding) and
    ``build_direction`` (additive) are the axis the cutter or the spindle turns about, the
    direction the tool opens, and the direction the part grows; each process refuses a call
    without the one it needs. A turned part's spindle axis lies along x, y or z.
    """
    entries = _findings(
        built,
        profile,
        pull_direction=pull_direction,
        build_direction=build_direction,
        tool_direction=tool_direction,
    )
    # Every DFM entry answers the one catalogued manufacturability mode.
    return tuple(entry.model_copy(update={"addresses": _ADDRESSES}) for entry in entries)


def _findings(
    built: BuiltGeometry,
    profile: ProcessProfile,
    *,
    pull_direction: tuple[float, float, float] | None,
    build_direction: tuple[float, float, float] | None,
    tool_direction: tuple[float, float, float] | None,
) -> tuple[ScorecardEntry, ...]:
    if not isinstance(built, BuiltGeometry):
        raise _refusal("built must be a BuiltGeometry from the geometry layer", subject="built",
                       source="geometry.build_spec")  # fmt: skip
    if not isinstance(profile, ProcessProfile):
        raise _refusal("profile must be a ProcessProfile", subject="profile")
    dims = built.dimensions_mm
    process = profile.process
    if process is DfmProcess.CNC_MILLING:
        tool = _vector(tool_direction, "tool_direction")
        radius = profile.threshold("internal_radius_min")
        depth = profile.threshold("hole_depth_ratio_max")
        holes = [
            _Item(f"{f.tag} ({f.kind}, Ø{f.diameter_mm:g} × {f.depth_mm:g} mm)",
                  f.depth_mm / f.diameter_mm)
            for f in built.features
            if f.kind in {"through_hole", "blind_hole", "counterbore", "countersink"}
        ]  # fmt: skip
        return (
            _entry(built, "internal_radius_min", radius, _internal_radii(built, tool),
                   label="internal corner radii"),
            _entry(built, "hole_depth_ratio_max", depth, holes,
                   label="hole depth-to-diameter ratios"),
        )  # fmt: skip
    if process is DfmProcess.CNC_TURNING:
        spindle = _vector(tool_direction, "tool_direction")
        along = [i for i in range(3) if abs(spindle[i]) > 0.999]
        if not along:
            raise _refusal(f"a turned part's spindle axis lies along x, y or z; got {spindle}",
                           subject="tool_direction", source="the turning setup")  # fmt: skip
        box = built.shape.bounding_box()
        size = (box.size.X, box.size.Y, box.size.Z)
        length = size[along[0]]
        diameter = max(size[i] for i in range(3) if i != along[0])
        items = [_Item(f"length {length:g} mm over diameter {diameter:g} mm", length / diameter)]
        items.extend(_turning_sections(built, along[0]))
        return (
            _entry(built, "slenderness_max", profile.threshold("slenderness_max"), items,
                   label="length-to-diameter ratios",
                   note="; includes overall and full exterior cylindrical section ratios; "
                   "bores are excluded; actual unsupported length depends on workholding "
                   "and support; cumulative overhang across steps is not evaluated"),
        )  # fmt: skip
    if process is DfmProcess.SHEET_METAL:
        profile_flat = built.profile
        t = dims.get("thickness")
        if profile_flat is None or not profile_flat.bends or t is None:
            raise _refusal(f"{built.name} is not a formed sheet-metal part: it has no developed "
                           "profile with bend lines and a thickness", subject="built",
                           source="a sheet-metal pattern")  # fmt: skip
        bend = profile.threshold("bend_radius_ratio_min")
        to_bend = profile.threshold("hole_to_bend_min")
        to_edge = profile.threshold("hole_to_edge_min")
        inside = dims.get("inside_radius", 0.0)
        ratio = inside / t
        radius_items = [_Item("every bend (inside radius over thickness)", ratio)]
        bend_items, edge_items = [], []
        outline = [(x, y) for x, y, _ in profile_flat.outline]
        edges = list(zip(outline, outline[1:] + outline[:1], strict=False))
        for x, y, d in profile_flat.circles:
            gap = min(_segment_distance((x, y), a, b) for a, b in profile_flat.bends) - d / 2
            bend_items.append(_Item(f"hole Ø{d:g} at ({x:g}, {y:g}), {gap:.3g} mm from its "
                                    "nearest bend line", (gap - inside) / t))  # fmt: skip
            if edges:
                edge = min(_segment_distance((x, y), a, b) for a, b in edges) - d / 2
                edge_items.append(_Item(f"hole Ø{d:g} at ({x:g}, {y:g}) to the blank's edge",
                                        edge / t))  # fmt: skip
        target = bend.value * t
        flange_items = [
            _Item(f"{key} {value:g} mm", value / t)
            for key, value in sorted(dims.items())
            if key.startswith("flange_")
        ]
        return (
            _entry(built, "bend_radius_ratio_min", bend, radius_items,
                   label="bend radius ratios",
                   note=f"; an inside_radius of {target:g} mm meets the limit"),
            _entry(built, "hole_to_bend_min", to_bend, bend_items,
                   label="hole-to-bend distances over thickness",
                   note=f"; a hole edge needs {to_bend.value * t + inside:g} mm from a bend line "
                   f"({to_bend.value:g} thicknesses plus the {inside:g} mm inside radius)"),
            _entry(built, "hole_to_edge_min", to_edge, edge_items,
                   label="hole-to-edge distances over thickness",
                   note="; arcs in the outline are measured as their chords"),
            _entry(built, "flange_length_min", profile.threshold("flange_length_min"),
                   flange_items, label="flange lengths over thickness"),
        )  # fmt: skip
    if process in (DfmProcess.INJECTION_MOLDING, DfmProcess.DIE_CASTING):
        pull = _vector(pull_direction, "pull_direction")
        draft = profile.threshold("draft_min")
        items = []
        for face in built.shape.faces():
            kind = face.geom_type.name
            if kind == "PLANE":
                n = _unit(face.normal_at(face.center()))
                along = abs(_dot(n, pull))
                if along > 0.999:
                    continue  # faces across the pull part the mold, they need no draft
                angle = degrees(asin(min(1.0, along)))
            elif kind == "CYLINDER":
                axis = (
                    _unit(face.axis_of_rotation.direction)
                    if hasattr(face, "axis_of_rotation")
                    else None
                )
                if axis is None or abs(_dot(axis, pull)) < 0.999:
                    continue
                angle = 0.0
            else:
                continue
            items.append(_Item(_face_tag(built, face), angle))
        walls = {k: v for k, v in dims.items() if k in _WALL_KEYS}
        ratio_items = (
            [
                _Item(
                    f"thickest over thinnest of {sorted(walls)}",
                    max(walls.values()) / min(walls.values()),
                )
            ]
            if len(walls) >= 2
            else []
        )
        few = None
        wall_note = "; walls are read from the part's declared dimensions"
        if len(walls) < 2:
            # Fewer than two declared: the walls measured on the solid instead.
            measured = _thickness_map(built)
            if measured:
                thick = max(measured, key=lambda i: i.value)
                thin = min(measured, key=lambda i: i.value)
                ratio_items = [_Item(f"thickest {thick.value:.3g} mm ({thick.where}) over "
                                     f"thinnest {thin.value:.3g} mm ({thin.where})",
                                     thick.value / thin.value)]  # fmt: skip
                wall_note = "; walls are measured on the solid, under each planar face"
            else:
                few = (f"it declares {len(walls)} wall thickness"
                       f"{'es' if len(walls) != 1 else ''} and has no planar face to measure "
                       "one under")  # fmt: skip
        ribs: tuple[ScorecardEntry, ...] = ()
        if process is DfmProcess.INJECTION_MOLDING:
            rib_limit = profile.threshold("rib_ratio_max")
            rib, wall = dims.get("rib"), dims.get("wall")
            rib_items = ([_Item(f"rib {rib:g} mm on a {wall:g} mm wall", rib / wall)]
                         if rib is not None and wall else [])  # fmt: skip
            ribs = (
                _entry(built, "rib_ratio_max", rib_limit, rib_items,
                       label="rib-to-wall ratios",
                       note=(f"; a rib of at most {rib_limit.value * wall:g} mm meets the limit"
                             if rib is not None and wall else ""),
                       unmeasured=("it declares a rib and no wall for it to stand on"
                                   if rib is not None and not wall else None),
                       needs="the nominal wall thickness the rib stands on"),
            )  # fmt: skip
        return (
            _entry(built, "draft_min", draft, items, label="face drafts",
                   note="; curved faces other than cylinders about the pull are not measured"),
            _entry(built, "wall_ratio_max", profile.threshold("wall_ratio_max"), ratio_items,
                   label="wall thickness ratios",
                   note=wall_note, unmeasured=few,
                   needs="a second wall thickness (wall, floor, thickness, lid_thickness, rib "
                   "or boss_wall), so the ratio has two to compare"),
            *ribs,
        )  # fmt: skip
    thickness = _thickness_map(built)
    walls = _entry(built, "wall_min", profile.threshold("wall_min"), thickness,
                   label="measured wall thicknesses",
                   unmeasured=None if thickness else "it has no planar face to measure under",
                   needs="a part with a planar face, or the wall checked by hand")  # fmt: skip
    if process is DfmProcess.POWDER_BED_FUSION:
        # The powder holds an overhang up as it builds: polymer powder bed fusion needs no
        # support, so its pack judges walls only.
        return (walls,)
    up = _vector(build_direction, "build_direction")
    overhang = profile.threshold("overhang_min")
    heights = [_dot(_point(v), up) for v in built.shape.vertices()]
    floor = min(heights) if heights else 0.0
    items = []
    for face in built.shape.faces():
        if face.geom_type.name != "PLANE":
            continue
        n = _unit(face.normal_at(face.center()))
        downward = -_dot(n, up)
        if downward <= 1e-9:
            continue
        lowest = min(_dot(_point(v), up) for v in face.vertices())
        highest = max(_dot(_point(v), up) for v in face.vertices())
        if highest - floor < 1e-6 and lowest - floor < 1e-6:
            continue  # on the build plate
        # The angle between the face's normal and straight down IS the face's angle above
        # horizontal: a face looking straight down is horizontal, 0°; a vertical wall is 90°.
        above_horizontal = degrees(acos(min(1.0, downward)))
        items.append(_Item(_face_tag(built, face), above_horizontal))
    return (
        _entry(built, "overhang_min", overhang, items, label="down-facing face angles",
               note="; curved down-facing faces are not measured"),
        walls,
    )  # fmt: skip
