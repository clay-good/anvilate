"""CAE handoff: a declared frame written as an input deck for the analyst's own solver.

Anvilate solves frames itself (:mod:`anvilate.frame`). An analyst on a program with a
commercial solver still rebuilds the same model by hand in that solver's input format, and
that retyping is where a support goes missing or a load lands in the wrong unit. This
writes the model once, from the declaration, in the two open text formats most solvers
read: a **keyword** deck (``.inp``) and a **bulk-data** deck (``.bdf``).

Four rules it keeps.

1. **The mesh is the frame.** One Euler-Bernoulli beam element per member (B33 in the
   keyword deck, CBAR in the bulk-data deck), between the member's own nodes, with the
   section and orientation the frame declares. That is the element Anvilate's solver
   uses, so the deck's answer is the one Anvilate gave, and a disagreement is a finding.
2. **One unit system, stated.** Newton, millimetre, second, tonne, megapascal. It is in
   the deck's header and in the sidecar; a value the format cannot hold is refused.
3. **Each frame is a load case.** Pass several frames that share their nodes, members and
   supports and differ in their loads, and each is one step (``.inp``) or one subcase
   (``.bdf``), named after it. Every load carries a comment naming its declaration.
4. **A deck is input, not evidence.** Its header says UNSOLVED INPUT, and nothing here
   reads a result back. No check on a card changes because a deck was written.

What a format cannot say is refused by name rather than approximated: the keyword deck's
beam releases are rotational only, so a released translation is refused there.

:func:`solid_deck` writes the other kind of model: a solid meshed by
:func:`anvilate.mesh.mesh_solid`, as CalculiX's ten-node tetrahedra (C3D10), supported and
loaded on its tagged faces. A face load is written as the nodal forces it is equivalent to,
integrated over the face, so the deck needs no face numbering and says exactly which force
reaches which node.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, ClassVar, Literal

from pydantic import ConfigDict, Field, field_validator, model_validator

from ._models import Named, StatableModel, csv_encoding_fault, csv_row_fault, each_one
from .frame import Frame, FrameMember, Freedom, _geometry_of
from .refusal import RefusalError, Remedy
from .scorecard import Scorecard
from .units import Quantity

__all__ = [
    "DECK_UNITS",
    "DeckError",
    "AnalysisDeck",
    "DeckRecord",
    "frame_deck",
    "SolidMaterial",
    "FaceLoad",
    "SolidCase",
    "solid_deck",
    "modal_deck",
    "FixedTemperature",
    "HeatFlux",
    "Film",
    "HeatGeneration",
    "thermal_deck",
    "C3D10_EDGES",
    "RESULT_UNITS",
    "ResultSource",
    "InterfaceLoad",
    "CaseBalance",
    "InterfaceImport",
    "read_calculix_interface_forces",
    "read_interface_forces",
    "ImportedGroupCase",
    "ImportedGroupResult",
    "fastener_group_on_import",
    "ImportedWeldCase",
    "ImportedWeldResult",
    "weld_group_on_import",
    "ImportedLugCase",
    "ImportedLugResult",
    "lug_on_import",
    "ImportedBearingCase",
    "ImportedBearingResult",
    "bearing_on_import",
    "RegionPeak",
    "RegionImport",
    "RegionComparison",
    "read_region_peaks",
    "compare_region_peak",
]

#: The consistent unit system every deck is written in, by quantity.
DECK_UNITS: tuple[tuple[str, str], ...] = (
    ("force", "N"),
    ("length", "mm"),
    ("time", "s"),
    ("mass", "t"),
    ("stress", "MPa"),
    ("moment", "N*mm"),
    ("density", "t/mm**3"),
    ("distributed load", "N/mm"),
)

#: Standard gravity in mm/s**2, the value Anvilate's own solve applies (9.80665 m/s**2).
_GRAVITY_MM = 9806.65

_SOURCE = "Anvilate CAE handoff: the deck writer's own rules"

_UNSOLVED = (
    "UNSOLVED INPUT written by Anvilate. This deck is input to your solver, not evidence: "
    "no check passes on it until its results are read back."
)


class DeckError(RefusalError, ValueError):
    """A deck refused: a value the format cannot hold, or a model it cannot say."""


def _refuse(message: str, *, subject: str) -> DeckError:
    return DeckError(message, remedies=(Remedy(action="replace", subject=subject, source=_SOURCE),))


class DeckRecord(StatableModel):
    """A written deck as an evidence bundle lists it: which file, what it holds, and that
    it is unsolved input. ``unsolved`` is always true; nothing on a card rests on it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    file: Named
    format: Literal["inp", "bdf"]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    nodes: int = Field(ge=1)
    elements: int = Field(ge=1)
    cases: tuple[Named, ...]
    unsolved: Literal[True] = True

    def __str__(self) -> str:
        return (f"{self.file}: {self.format} deck, {self.nodes} nodes, {self.elements} "
                f"elements, {len(self.cases)} load case(s) ({', '.join(self.cases)}), sha256 "
                f"{self.sha256[:12]}: UNSOLVED INPUT, no check rests on it")  # fmt: skip


class AnalysisDeck(StatableModel):
    """A written deck: its format, its text, and what a reader needs to trust it.

    ``cases`` are the load cases in order, one step or subcase each. ``digest`` is the
    SHA-256 of ``text``. ``unsolved`` is always true: the deck is input, and a result
    from it counts only when read back.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    format: Literal["inp", "bdf"]
    # The file's whole body, bounded here and checked against `digest` below rather than
    # by the document string rule: a meshed solid's deck runs to megabytes.
    text: str = Field(min_length=1, max_length=256_000_000)
    nodes: int = Field(ge=1)
    elements: int = Field(ge=1)
    cases: tuple[str, ...]
    units: tuple[tuple[str, str], ...] = DECK_UNITS
    digest: str
    unsolved: Literal[True] = True

    payload_fields: ClassVar[frozenset[str]] = frozenset({"text"})

    @model_validator(mode="after")
    def _text_is_its_digest(self) -> AnalysisDeck:
        if hashlib.sha256(self.text.encode()).hexdigest() != self.digest:
            raise _refuse("digest is not the SHA-256 of text; a deck names its content",
                          subject="digest")  # fmt: skip
        return self

    def sidecar(self) -> str:
        """The sidecar as JSON: the format, units, counts, cases and digest, not the text."""
        return json.dumps(
            {
                "format": self.format,
                "units": dict(self.units),
                "nodes": self.nodes,
                "elements": self.elements,
                "cases": list(self.cases),
                "sha256": self.digest,
                "unsolved": True,
                "note": _UNSOLVED,
            },
            indent=2,
        )

    def record(self, file: str) -> DeckRecord:
        """This deck as an evidence bundle lists it, under the file name it was written to."""
        return DeckRecord(file=file, format=self.format, sha256=self.digest, nodes=self.nodes,
                          elements=self.elements, cases=self.cases)  # fmt: skip

    def write(self, path: str | Path) -> tuple[Path, Path]:
        """Write the deck at ``path`` and its sidecar beside it as ``<path>.units.json``."""
        if not isinstance(path, (str, Path)):
            raise _refuse("path must be a file path", subject="path")
        target = Path(path)
        if target.suffix.lower() != f".{self.format}":
            raise _refuse(f"a {self.format} deck is written to a .{self.format} file; got "
                          f"{target.name}", subject="path")  # fmt: skip
        target.write_text(self.text, encoding="utf-8")
        side = target.with_name(target.name + ".units.json")
        side.write_text(self.sidecar() + "\n", encoding="utf-8")
        return target, side

    def __str__(self) -> str:
        return (
            f"{self.format} deck: {self.nodes} nodes, {self.elements} elements, "
            f"{len(self.cases)} load case(s) ({', '.join(self.cases)}); N-mm-s-t-MPa; "
            f"unsolved input, sha256 {self.digest[:12]}"
        )


def frame_deck(frames: Sequence[Frame], *, format: Literal["inp", "bdf"]) -> AnalysisDeck:
    """``frames`` as one input deck, each frame a load case.

    The first frame gives the model: its nodes, members, sections, materials and
    supports. Every other frame must declare the same ones and differ only in its loads
    and self weight; a frame that differs is refused, naming what differs, because a
    deck with one model cannot hold two. The same frames always give the same bytes: the
    deck carries no date, so its digest names its content.
    """
    frames = each_one(frames, Frame, named="frames")
    if not frames:
        raise _refuse("frames must hold at least one Frame, one per load case", subject="frames")
    if format not in ("inp", "bdf"):
        raise _refuse(f"format is 'inp' (keyword) or 'bdf' (bulk data); got {format!r}",
                      subject="format")  # fmt: skip
    model = frames[0]
    names = [f.name for f in frames]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise _refuse(f"load cases {twice} are named twice; each frame names its case",
                      subject="frames")  # fmt: skip
    for other in frames[1:]:
        for field in ("nodes", "members", "supports"):
            if getattr(other, field) != getattr(model, field):
                raise _refuse(f"frame '{other.name}' declares different {field} from "
                              f"'{model.name}'; the load cases of one deck share one model "
                              "and differ only in their loads", subject="frames")  # fmt: skip
    for frame in frames:
        weighed = frame.self_weight and any(m.material.density is not None for m in model.members)
        if not (frame.node_loads or frame.member_loads or weighed):
            raise _refuse(f"load case '{frame.name}' applies no load; a step of nothing reads "
                          "as a case that was checked", subject="frames")  # fmt: skip
    writer = _inp if format == "inp" else _bdf
    text = writer(model, frames)
    return AnalysisDeck(
        format=format, text=text, nodes=len(model.nodes), elements=len(model.members),
        cases=tuple(names), digest=hashlib.sha256(text.encode()).hexdigest(),
    )  # fmt: skip


class SolidMaterial(StatableModel):
    """An isotropic elastic material for a solid deck, with where its values were read."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Named
    source: Named
    youngs_modulus: Quantity
    poissons_ratio: float = Field(gt=-1.0, lt=0.5, allow_inf_nan=False)
    #: Needed only for a modal deck; a static one does not write it.
    density: Quantity | None = None
    #: Needed only for a thermal deck.
    conductivity: Quantity | None = None
    #: The linear expansion coefficient; needed only when a static deck carries a temperature.
    expansion: Quantity | None = None

    @field_validator("expansion")
    @classmethod
    def _an_expansion(cls, value: Quantity | None) -> Quantity | None:
        if value is not None and (not value.has_dimension("1 / [temperature]")
                                  or not math.isfinite(value.magnitude)):  # fmt: skip
            raise _refuse(f"expansion is {value}; it is a finite 1 / [temperature], such as "
                          "12e-6 / K", subject="expansion")  # fmt: skip
        return value

    @field_validator("conductivity")
    @classmethod
    def _a_conductivity(cls, value: Quantity | None) -> Quantity | None:
        if value is not None and (not value.has_dimension("[power] / [length] / [temperature]")
                                  or not value.magnitude > 0):  # fmt: skip
            raise _refuse(f"conductivity is {value}; it is a positive [power] / [length] / "
                          "[temperature]", subject="conductivity")  # fmt: skip
        return value

    @field_validator("density")
    @classmethod
    def _a_density(cls, value: Quantity | None) -> Quantity | None:
        if value is not None and (not value.has_dimension("[mass] / [length] ** 3")
                                  or not value.magnitude > 0):  # fmt: skip
            raise _refuse(f"density is {value}; it is a positive [mass] / [length] ** 3",
                          subject="density")  # fmt: skip
        return value

    @field_validator("youngs_modulus")
    @classmethod
    def _a_stiffness(cls, value: Quantity) -> Quantity:
        if not value.has_dimension("[pressure]") or not value.magnitude > 0:
            raise _refuse(f"youngs_modulus is {value}; it is a positive [pressure]",
                          subject="youngs_modulus")  # fmt: skip
        return value


class FaceLoad(StatableModel):
    """A load on the faces of one tag: a ``pressure`` pushing into the solid, or a total
    ``force`` spread evenly over the tag's area. Exactly one of the two."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tag: Named
    pressure: Quantity | None = None
    force: tuple[Quantity, Quantity, Quantity] | None = None

    @field_validator("pressure")
    @classmethod
    def _a_pressure(cls, value: Quantity | None) -> Quantity | None:
        if value is not None and not value.has_dimension("[pressure]"):
            raise _refuse(f"pressure is {value}; it is a [pressure]", subject="pressure")
        return value

    @field_validator("force")
    @classmethod
    def _a_force(cls, value: tuple[Quantity, ...] | None) -> tuple[Quantity, ...] | None:
        if value is not None and not all(c.has_dimension("[force]") for c in value):
            raise _refuse(f"force is {value}; it is three [force] components",
                          subject="force")  # fmt: skip
        return value

    def model_post_init(self, _context: Any) -> None:
        if (self.pressure is None) == (self.force is None):
            raise _refuse(f"the load on '{self.tag}' states a pressure or a force, and exactly "
                          "one of them", subject="pressure")  # fmt: skip
        # A zero load loads nothing: the keyword deck runs it as an empty case, and the bulk
        # data names a load set it never writes, which Nastran stops on.
        if (self.pressure is not None and self.pressure.magnitude == 0) or (
                self.force is not None and all(c.magnitude == 0 for c in self.force)):  # fmt: skip
            raise _refuse(f"the load on '{self.tag}' is zero; leave it out of the case, which "
                          "then needs another load or a temperature",
                          subject="pressure" if self.pressure is not None else "force")  # fmt: skip


def _a_temperature(value: Quantity, named: str) -> Quantity:
    if not value.has_dimension("[temperature]"):
        raise _refuse(f"{named} is {value}; it is a [temperature]", subject=named)
    return value


class FixedTemperature(StatableModel):
    """Every node of a tag's faces held at one temperature, with where the value was read."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tag: Named
    temperature: Quantity
    source: Named

    @field_validator("temperature")
    @classmethod
    def _a_temperature(cls, value: Quantity) -> Quantity:
        return _a_temperature(value, "temperature")


class HeatFlux(StatableModel):
    """Heat entering the solid through a tag's faces, per unit area; a negative flux leaves."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tag: Named
    flux: Quantity
    source: Named

    @field_validator("flux")
    @classmethod
    def _a_flux(cls, value: Quantity) -> Quantity:
        if not value.has_dimension("[power] / [area]"):
            raise _refuse(f"flux is {value}; it is a [power] / [area]", subject="flux")
        return value


class Film(StatableModel):
    """Convection from a tag's faces to surroundings at ``sink``: q = h (T - sink)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tag: Named
    sink: Quantity
    coefficient: Quantity
    source: Named

    @field_validator("sink")
    @classmethod
    def _a_sink(cls, value: Quantity) -> Quantity:
        return _a_temperature(value, "sink")

    @field_validator("coefficient")
    @classmethod
    def _a_coefficient(cls, value: Quantity) -> Quantity:
        if not value.has_dimension("[power] / [area] / [temperature]") or not value.magnitude > 0:
            raise _refuse(f"coefficient is {value}; it is a positive [power] / [area] / "
                          "[temperature]", subject="coefficient")  # fmt: skip
        return value


class HeatGeneration(StatableModel):
    """Heat made throughout the solid, per unit volume, with where the value was read."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rate: Quantity
    source: Named

    @field_validator("rate")
    @classmethod
    def _a_rate(cls, value: Quantity) -> Quantity:
        if not value.has_dimension("[power] / [volume]"):
            raise _refuse(f"rate is {value}; it is a [power] / [volume]", subject="rate")
        return value


class SolidCase(StatableModel):
    """One load case of a solid deck: its name and the face loads it applies. A case with no
    face load is loaded by the deck's temperature alone, and needs one."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Named
    loads: tuple[FaceLoad, ...] = Field(default=(), max_length=256)


#: The C3D10 node order, CalculiX CrunchiX User's Manual 2.23 (2025-10-19), section 6.2.7
#: and Figure 63: corners 1-4, then midside 5 on 1-2, 6 on 2-3, 7 on 3-1, 8 on 1-4, 9 on 2-4
#: and 10 on 3-4. Zero-based, that is :data:`anvilate.mesh.TET10_EDGES` exactly, so a
#: mesh's elements are written in their own column order.
C3D10_EDGES: tuple[tuple[int, int], ...] = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))

# A six-point rule exact to degree four on the triangle (0,0), (1,0), (0,1), whose area is
# a half: a load on a curved six-node face is a quadratic shape function times a quadratic
# area element. The degree is held by the tests against the integrals of the monomials.
_TRIANGLE_RULE = (
    (0.445948490915965, 0.445948490915965, 0.223381589678011),
    (0.445948490915965, 0.108103018168070, 0.223381589678011),
    (0.108103018168070, 0.445948490915965, 0.223381589678011),
    (0.091576213509771, 0.091576213509771, 0.109951743655322),
    (0.091576213509771, 0.816847572980459, 0.109951743655322),
    (0.816847572980459, 0.091576213509771, 0.109951743655322),
)

_SET_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,79}")


def _face_integrals(points: Any) -> tuple[Any, Any]:
    """Per six-node triangle, the integral of each shape function times the area vector
    (``n dA``, outward) and times the area (``dA``): ``(t, 6, 3)`` and ``(t, 6)``."""
    import numpy as np

    vector = np.zeros((len(points), 6, 3))
    scalar = np.zeros((len(points), 6))
    for xi, eta, weight in _TRIANGLE_RULE:
        a, b, c = 1 - xi - eta, xi, eta
        shape = np.array([a * (2 * a - 1), b * (2 * b - 1), c * (2 * c - 1),
                          4 * a * b, 4 * b * c, 4 * c * a])  # fmt: skip
        d_xi = np.array([1 - 4 * a, 4 * b - 1, 0.0, 4 * (a - b), 4 * c, -4 * c])
        d_eta = np.array([1 - 4 * a, 0.0, 4 * c - 1, -4 * b, 4 * b, 4 * (a - c)])
        area = np.cross(np.einsum("tnk,n->tk", points, d_xi),
                        np.einsum("tnk,n->tk", points, d_eta)) * (weight / 2)  # fmt: skip
        vector += shape[None, :, None] * area[:, None, :]
        scalar += shape[None, :] * np.linalg.norm(area, axis=1)[:, None]
    return vector, scalar


def solid_deck(
    mesh: Any,
    *,
    material: SolidMaterial | Mapping[str, SolidMaterial],
    fixed: Sequence[str],
    cases: Sequence[SolidCase],
    format: Literal["inp", "bdf"] = "inp",
    temperature_c: Any = None,
    stress_free_c: float | None = None,
    rollers: Mapping[str | tuple[str, str], str] | None = None,
    ties: Sequence[tuple[str, str]] = (),
) -> AnalysisDeck:
    """A meshed solid as an input deck: ten-node tetrahedra, one step or subcase per case.

    ``temperature_c``, one value per node of ``mesh`` in degrees Celsius (a
    :class:`~anvilate.fea.ThermalResults`' ``temperature_c`` read on the same mesh), loads
    every case with the thermal strain ``expansion * (T - stress_free_c)``, as the CalculiX
    2.24 manual's *EXPANSION (7.57) defines it for a constant coefficient: the part is
    stress-free at ``stress_free_c`` everywhere, and each step's *TEMPERATURE (7.131) sets
    every node's value. The keyword deck only; bulk data with a temperature is refused.

    ``format`` is ``"inp"``, a CalculiX keyword deck of C3D10 elements, or ``"bdf"``, large-
    field bulk data of CTETRA elements under a PSOLID and an MAT1. Both name the midside
    nodes in the same order, which is the mesh's own.

    ``mesh`` is a :class:`~anvilate.mesh.SolidMesh`. Every node of the faces of each tag in
    ``fixed`` is held in all three translations, and the reaction on each is printed as a
    total. Each case's face loads become the nodal forces they are equivalent to, integrated
    over the tagged faces through their midside nodes, so a curved face is loaded on its
    curve. On a flat face a uniform pressure gives the corners nothing and each midside node
    a third of the triangle's load, as the CalculiX manual's Figure 160 shows.

    ``rollers`` maps a tag to the axes its nodes are held along, ``"x"``, ``"y"``, ``"z"``
    or two of them together such as ``"xy"``; they move freely along the rest. A plane of
    symmetry is a roller along its normal. A pair of tags, ``("upper", "lower")``, names the
    nodes the two faces share, the edge between them, so a part can be held on a line.
    ``fixed`` may then be empty, so long as the rollers alone hold the part.

    ``material`` is one :class:`SolidMaterial` for the whole mesh, or for a mesh that
    :func:`anvilate.mesh.join_meshes` laid down, one per part name: each part is then an
    element set with its own section, so a steel shaft can be tied into an aluminium hub.

    ``ties`` joins the parts of an assembly (:func:`anvilate.mesh.join_meshes`) where they
    meet: each ``(slave, master)`` pair of tags is a CalculiX 2.24 ``*TIE`` (manual 7.132)
    between two element-face ``*SURFACE`` cards (7.128), which holds every slave node to
    the master face it lies on. A slave face may be tied once and may not also be held, nor
    share a node with a held face or roller edge, since the manual allows its nodes no
    other constraint. A slave node farther from the
    master than the solver's tolerance (2.5% of a typical element) is not connected, and
    :func:`anvilate.fea.run_deck` fails such a run. The keyword deck only.
    """
    from .mesh import SolidMesh

    if not isinstance(mesh, SolidMesh):
        raise _refuse(f"mesh is a SolidMesh from anvilate.mesh.mesh_solid; got "
                      f"{type(mesh).__name__}", subject="mesh")  # fmt: skip

    assigned = _assigned(mesh, material)
    if isinstance(fixed, str):
        raise _refuse(f"fixed is a sequence of tags; got the string {fixed!r}", subject="fixed")
    fixed = tuple(fixed)
    cases = tuple(each_one(cases, SolidCase, named="cases"))
    if rollers is None:
        rollers = {}
    if not isinstance(rollers, Mapping):
        raise _refuse("rollers maps a tag to the axis it is held along, 'x', 'y' or 'z'",
                      subject="rollers")  # fmt: skip
    rolled = {}
    for key, axes in rollers.items():
        tags = (key,) if isinstance(key, str) else key
        if (not isinstance(tags, tuple) or len(tags) not in (1, 2) or len(set(tags)) != len(tags)
                or not all(isinstance(t, str) for t in tags) or not isinstance(axes, str)
                or not 1 <= len(axes) <= 2 or len(set(axes)) != len(axes)
                or not set(axes) <= set(_AXES)):  # fmt: skip
            raise _refuse(f"rollers maps a tag, or a pair of tags for the edge they share, to "
                          f"'x', 'y' or 'z' or two of them; got {key!r}: {axes!r}",
                          subject="rollers")  # fmt: skip
        rolled["_".join(tags)] = (tags, tuple(sorted(_AXES[a] for a in axes)))
    if not fixed and not rolled:
        raise _refuse("fixed names no tag; a solid held nowhere has no static answer",
                      subject="fixed")  # fmt: skip
    if set(fixed) & set(rolled):
        raise _refuse(f"{sorted(set(fixed) & set(rolled))} is both fixed and a roller; a "
                      "fixed face is already held along every axis", subject="rollers")  # fmt: skip
    if not cases:
        raise _refuse("cases must hold at least one SolidCase, one step each", subject="cases")
    ties = _checked_ties(
        mesh,
        ties,
        format,
        set(fixed) | {t for tags, _axes in rolled.values() for t in tags},
    )
    if format not in ("inp", "bdf"):
        raise _refuse(f"format is 'inp' (keyword) or 'bdf' (bulk data); got {format!r}",
                      subject="format")  # fmt: skip
    thermal = _thermal_load(mesh, [m for _, _, m in assigned], format, temperature_c,
                            stress_free_c)  # fmt: skip
    if thermal is None:
        unloaded = [c.name for c in cases if not c.loads]
        if unloaded:
            raise _refuse(f"cases {unloaded} apply no face load and the deck carries no "
                          "temperature, so nothing loads them", subject="cases")  # fmt: skip
    names = [c.name for c in cases]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise _refuse(f"load cases {twice} are named twice", subject="cases")
    loaded = {load.tag for case in cases for load in case.loads}
    on_rollers = {t for tags, _ in rolled.values() for t in tags}
    for tag in sorted(set(fixed) | on_rollers | loaded):
        if tag not in mesh.faces:
            where = "fixed" if tag in fixed else "rollers" if tag in on_rollers else "cases"
            raise _refuse(f"'{tag}' is not a tag of this mesh; its tags are "
                          f"{sorted(mesh.faces)}", subject=where)  # fmt: skip
    both = sorted(set(fixed) & loaded)
    if both:
        raise _refuse(f"{both} is fixed and loaded; a load on a held face goes straight into "
                      "the support and never reaches the part", subject="cases")  # fmt: skip
    _set_names(fixed + tuple(rolled))
    held = {}
    for name, (tags, dofs) in rolled.items():
        members = _shared_nodes(mesh, tags)
        if len(tags) == 2 and (name in mesh.faces or len(members) == 0):
            raise _refuse(f"rollers {tags!r} " + ("name the set of tag " + repr(name)
                          if name in mesh.faces else "share no node, so no edge")
                          + "; a pair names the edge between two faces that meet",
                          subject="rollers")  # fmt: skip
        held[name] = (members, dofs)
    # A slave face that only touches a held one (an edge, a corner) has its shared nodes
    # constrained twice: the solver drops them from the tie and the run is refused as an
    # unconnected tie, naming a gap there is not. Refused here, by the nodes and the cause.
    import numpy as np

    supports = {tag: np.unique(mesh.faces[tag]) for tag in fixed}
    supports |= {name: members for name, (members, _dofs) in held.items()}
    for slave, _master in ties:
        for support, members in supports.items():
            shared = np.intersect1d(np.unique(mesh.faces[slave]), members)
            if len(shared):
                raise _refuse(f"tie slave '{slave}' shares {len(shared)} node(s) with the held "
                              f"'{support}'; CalculiX allows a slave node no other constraint, "
                              "so hold the master side or tie the other way round",
                              subject="ties")  # fmt: skip

    nodes, elements = mesh.nodes_mm, mesh.elements
    forces = [_case_forces(mesh, case) for case in cases]
    if format == "inp":
        text = _solid_inp(mesh, material, fixed, cases, forces, thermal, held, ties)
    else:
        text = _solid_bdf(mesh, material, fixed, cases, forces, held)
    return AnalysisDeck(
        format=format, text=text, nodes=len(nodes), elements=len(elements),
        cases=tuple(names), digest=hashlib.sha256(text.encode()).hexdigest(),
    )  # fmt: skip


def _thermal_load(mesh: Any, materials: list[SolidMaterial], format: str, temperature_c: Any,
                  stress_free_c: Any) -> tuple[Any, float] | None:  # fmt: skip
    """The checked temperature field and stress-free temperature, or None for none."""
    import numpy as np

    if temperature_c is None:
        if stress_free_c is not None:
            raise _refuse("stress_free_c is stated with no temperature_c to load the part by",
                          subject="temperature_c")  # fmt: skip
        return None
    if format != "inp":
        raise _refuse("a temperature field is written in the keyword deck only; the bulk "
                      "data's TEMP cards are not verified here", subject="format")  # fmt: skip
    for material in materials:
        if material.expansion is None:
            raise _refuse(f"material {material.name} states no expansion coefficient, so a "
                          "temperature strains nothing", subject="expansion")  # fmt: skip
    if isinstance(stress_free_c, bool) or not isinstance(stress_free_c, (int, float)) \
            or not math.isfinite(stress_free_c):  # fmt: skip
        raise _refuse(f"stress_free_c is the temperature, in degC, at which the part is "
                      f"unstrained; got {stress_free_c!r}", subject="stress_free_c")  # fmt: skip
    try:
        field = np.asarray(temperature_c, dtype=float)
    except (TypeError, ValueError):
        raise _refuse("temperature_c is one number per node, in degC",
                      subject="temperature_c") from None  # fmt: skip
    if field.shape != (len(mesh.nodes_mm),) or not np.isfinite(field).all():
        raise _refuse(f"temperature_c holds {field.shape} values and the mesh "
                      f"{len(mesh.nodes_mm)} nodes; it is one finite number per node, read on "
                      "this mesh", subject="temperature_c")  # fmt: skip
    return field, float(stress_free_c)


def _checked_ties(mesh: Any, ties: Any, format: str, held: set[str]) -> tuple[tuple[str, str], ...]:
    """The ``(slave, master)`` pairs, each two different tags of the mesh, every slave tied
    once and held by nothing else."""
    if isinstance(ties, str) or not isinstance(ties, Sequence):
        raise _refuse("ties is a sequence of (slave, master) pairs of tags", subject="ties")
    checked = []
    for pair in ties:
        if (not isinstance(pair, tuple) or len(pair) != 2
                or not all(isinstance(t, str) for t in pair) or pair[0] == pair[1]):  # fmt: skip
            raise _refuse(f"a tie is a (slave, master) pair of two different tags; got {pair!r}",
                          subject="ties")  # fmt: skip
        for tag in pair:
            if re.fullmatch(r"T\d+(S|M|SLAVE)", tag, re.IGNORECASE):
                raise _refuse(f"tag '{tag}' is a name the deck gives a tie's own sets",
                              subject="ties")  # fmt: skip
            if tag not in mesh.faces:
                raise _refuse(f"'{tag}' is not a tag of this mesh; its tags are "
                              f"{sorted(mesh.faces)}", subject="ties")  # fmt: skip
        checked.append(pair)
    if checked and format != "inp":
        raise _refuse("a tie is written in the keyword deck only; bulk data's glued contact "
                      "is not verified here", subject="format")  # fmt: skip
    slaves = [slave for slave, _ in checked]
    twice = sorted({t for t in slaves if slaves.count(t) > 1})
    if twice:
        raise _refuse(f"{twice} is the slave of two ties; a slave node is held to one master",
                      subject="ties")  # fmt: skip
    if set(slaves) & held:
        raise _refuse(f"{sorted(set(slaves) & held)} is a tie's slave and also held; CalculiX "
                      "allows a slave node no other constraint, so make it the master",
                      subject="ties")  # fmt: skip
    return tuple(checked)


def _shared_nodes(mesh: Any, tags: tuple[str, ...]) -> Any:
    """The zero-based nodes on every face of ``tags``: a face's own, or two faces' edge."""
    import numpy as np

    members = np.unique(mesh.faces[tags[0]])
    for tag in tags[1:]:
        members = np.intersect1d(members, mesh.faces[tag])
    return members


def _assigned(mesh: Any, material: Any) -> tuple[tuple[str, Any, SolidMaterial], ...]:
    """Each element set's name, its zero-based elements (None for every element) and its
    material: the one material on ``EALL``, or a joined mesh's parts one each."""
    import numpy as np

    if isinstance(material, SolidMaterial):
        return (("EALL", None, material),)
    if not isinstance(material, Mapping) or not material:
        raise _refuse("material is a SolidMaterial, or for a joined mesh one per part name",
                      subject="material")  # fmt: skip
    parts = dict(getattr(mesh, "parts", {}) or {})
    if not parts:
        raise _refuse("this mesh is one solid, so its material is one SolidMaterial; a "
                      "material per part needs a mesh from join_meshes",
                      subject="material")  # fmt: skip
    if set(material) != set(parts):
        missing, extra = sorted(set(parts) - set(material)), sorted(set(material) - set(parts))
        raise _refuse(f"material names each part of the mesh once, {sorted(parts)}; "
                      + "; ".join(x for x in (f"missing {missing}" if missing else "",
                                              f"no such part {extra}" if extra else "") if x),
                      subject="material")  # fmt: skip
    named: dict[str, SolidMaterial] = {}
    for part in parts:
        each = material[part]
        if not isinstance(each, SolidMaterial):
            raise _refuse(f"material for part {part} is a SolidMaterial; got "
                          f"{type(each).__name__}", subject="material")  # fmt: skip
        key = _material_name(each.name).upper()
        if named.setdefault(key, each) != each:
            raise _refuse(f"two different materials are both named {each.name!r}; the deck "
                          "names a material by its name, so name them apart",
                          subject="material")  # fmt: skip
    return tuple((part, np.arange(*parts[part]), material[part]) for part in parts)


def _set_names(fixed: tuple[str, ...]) -> None:
    """Each fixed tag names a CalculiX node set, and no two of them name the same one."""
    seen: dict[str, str] = {}
    for tag in fixed:
        upper = tag.upper()
        if not _SET_NAME.fullmatch(tag) or upper in ("NALL", "EALL"):
            raise _refuse(f"tag '{tag}' cannot name a CalculiX set: a name is a letter and up to "
                          "79 letters, digits or underscores, and NALL and EALL are this "
                          "deck's own", subject="fixed")  # fmt: skip
        if upper in seen and seen[upper] != tag:
            raise _refuse(f"tags '{seen[upper]}' and '{tag}' are one set to CalculiX, which "
                          "reads names in upper case", subject="fixed")  # fmt: skip
        seen[upper] = tag


def modal_deck(mesh: Any, *, material: SolidMaterial, fixed: Sequence[str],
               modes: int) -> AnalysisDeck:  # fmt: skip
    """A meshed solid's lowest ``modes`` natural frequencies, as a CalculiX keyword deck.

    One ``*FREQUENCY`` step (CalculiX 2.24 manual, section 7.63) on the same C3D10 mesh,
    supports and material a static deck writes, with the material's ``*DENSITY`` (7.36),
    which a frequency step needs and a static one does not. ``modes`` is 1 to 100.
    """
    from .mesh import SolidMesh

    if not isinstance(mesh, SolidMesh):
        raise _refuse(f"mesh is a SolidMesh from anvilate.mesh.mesh_solid; got "
                      f"{type(mesh).__name__}", subject="mesh")  # fmt: skip
    if not isinstance(material, SolidMaterial):
        raise _refuse("material is a SolidMaterial", subject="material")
    if material.density is None:
        raise _refuse(f"material {material.name} states no density, and a natural frequency "
                      "is stiffness over mass", subject="density")  # fmt: skip
    if isinstance(fixed, str):
        raise _refuse(f"fixed is a sequence of tags; got the string {fixed!r}", subject="fixed")
    fixed = each_one(fixed, str, named="fixed")
    if not fixed:
        raise _refuse("fixed names no tag; a solid held nowhere has six frequencies of zero",
                      subject="fixed")  # fmt: skip
    for tag in fixed:
        if tag not in mesh.faces:
            raise _refuse(f"'{tag}' is not a tag of this mesh; its tags are "
                          f"{sorted(mesh.faces)}", subject="fixed")  # fmt: skip
    _set_names(fixed)
    if isinstance(modes, bool) or not isinstance(modes, int) or not 1 <= modes <= 100:
        raise _refuse(f"modes is a whole number from 1 to 100; got {modes!r}", subject="modes")
    lines = _solid_inp(mesh, material, fixed, (), []).splitlines()
    lines += ["** natural frequencies", "*STEP", "*FREQUENCY", str(modes), "*NODE FILE", "U",
              "*END STEP"]  # fmt: skip
    text = "\n".join(lines) + "\n"
    return AnalysisDeck(format="inp", text=text, nodes=len(mesh.nodes_mm),
                        elements=len(mesh.elements), cases=("modes",),
                        digest=hashlib.sha256(text.encode()).hexdigest())  # fmt: skip


def _case_forces(mesh: Any, case: SolidCase) -> Any:
    """The nodal forces one case's face loads are equivalent to, ``(n, 3)`` in newtons."""
    import numpy as np

    nodes = mesh.nodes_mm
    forces = np.zeros((len(nodes), 3))
    for load in case.loads:
        triangles = mesh.faces[load.tag]
        vector, scalar = _face_integrals(nodes[triangles])
        if load.pressure is not None:
            # Pushing into the solid is against the outward area vector.
            pressure = _value(load.pressure.to("MPa").magnitude, f"pressure on {load.tag}")
            share = -pressure * vector
        else:
            total = np.array([_value(c.to("N").magnitude, f"force on {load.tag}")
                              for c in load.force or ()])  # fmt: skip
            share = scalar[:, :, None] * (total / scalar.sum())[None, None, :]
        np.add.at(forces, triangles, share)
    return forces


def _loaded(forces: Any) -> list[tuple[int, int, float]]:
    """Each nonzero nodal force component as (one-based node, one-based dof, value)."""
    import numpy as np

    out = []
    for node in np.flatnonzero(np.abs(forces).max(axis=1) > 0):
        for dof in range(3):
            value = float(forces[node, dof])
            if value != 0:
                out.append((int(node) + 1, dof + 1, _value(value, "a nodal force")))
    return out


def _solid_header(mesh: Any, mark: str, element: str) -> list[str]:
    return [f"{mark} {_UNSOLVED}",
            f"{mark} Units: {', '.join(f'{q} {u}' for q, u in DECK_UNITS)}.",
            f"{mark} Mesh: {mesh}.",
            f"{mark} Elements: {element}."]  # fmt: skip


def _solid_inp(mesh: Any, material: Any, fixed: tuple[str, ...],
               cases: tuple[SolidCase, ...], forces: list[Any],
               thermal: tuple[Any, float] | None = None,
               rollers: Mapping[str, tuple[Any, tuple[int, ...]]] | None = None,
               ties: tuple[tuple[str, str], ...] = ()) -> str:  # fmt: skip
    import numpy as np

    rollers = rollers or {}
    assigned = _assigned(mesh, material)
    lines = _mesh_lines(mesh, fixed, {name: nodes for name, (nodes, _) in rollers.items()})
    for name, members, _ in assigned:
        if members is not None:
            lines.append(f"*ELSET, ELSET={name}")
            lines += [", ".join(str(int(n)) for n in members[i : i + 16] + 1)
                      for i in range(0, len(members), 16)]  # fmt: skip
    written: set[str] = set()
    for _, _, each in assigned:
        if _material_name(each.name) in written:
            continue
        written.add(_material_name(each.name))
        e = _value(each.youngs_modulus.to("MPa").magnitude, "youngs_modulus")
        lines.append(f"** material {each.name} ({each.source})")
        lines.append(f"*MATERIAL, NAME={_material_name(each.name)}")
        lines.append("*ELASTIC")
        lines.append(f"{_f(e)}, {_f(each.poissons_ratio)}")
        if thermal is not None and each.expansion is not None:
            alpha = _value(each.expansion.to("1/K").magnitude, "expansion")
            lines += ["*EXPANSION", _f(alpha)]
        if each.density is not None and not cases:
            lines.append("*DENSITY")
            density = each.density.to("t/mm**3").magnitude
            lines.append(_f(_value(density, "density")))
    for name, _, each in assigned:
        lines.append(f"*SOLID SECTION, ELSET={name}, MATERIAL={_material_name(each.name)}")
    for k, (slave, master) in enumerate(ties, start=1):
        lines.append(f"** tie {k}: {slave} held to {master}")
        for side, tag in (("S", slave), ("M", master)):
            lines.append(f"*SURFACE, NAME=T{k}{side}, TYPE=ELEMENT")
            lines += [f"{element}, S{face}" for element, face in _element_faces(mesh, tag)]
        # A curved master is faceted, so a slave node on the true surface lies off its flat
        # facets by up to 4/3 of an edge's sag; the solver's own tolerance is a fraction of an
        # element, which the facets of a small radius outrun. Twice the sag, and on a flat
        # master nothing: its ties are written as before.
        sag = _facet_sag(mesh, master)
        tolerance = f", POSITION TOLERANCE={_f(2.0 * sag)}" if sag > 1e-9 else ""
        lines += [f"*TIE, NAME=TIE{k}{tolerance}", f"T{k}S, T{k}M"]
        # The slave's nodes by name, so a run can say which tie a node it missed was on.
        lines.append(f"*NSET, NSET=T{k}SLAVE")
        slaves = np.unique(mesh.faces[slave]) + 1
        lines += [", ".join(str(int(n)) for n in slaves[i : i + 16])
                  for i in range(0, len(slaves), 16)]  # fmt: skip
    lines.append("*BOUNDARY")
    lines += [f"{tag}, 1, 3" for tag in fixed]
    lines += [f"{name}, {dof}, {dof}" for name, (_, dofs) in rollers.items() for dof in dofs]
    if thermal is not None:
        lines += ["*INITIAL CONDITIONS, TYPE=TEMPERATURE", f"NALL, {_f(thermal[1])}"]
    for case, case_forces in zip(cases, forces, strict=True):
        lines.append(
            f"** load case {case.name}: "
            + "; ".join(f"{_load_text(load)} on {load.tag}" for load in case.loads)
        )
        lines.append("*STEP")
        lines.append("*STATIC")
        # OP=NEW in every step: each case is its own, not an increment on the last.
        lines.append("*CLOAD, OP=NEW")
        lines += [f"{node}, {dof}, {_f(value)}" for node, dof, value in _loaded(case_forces)]
        if thermal is not None:
            lines.append("*TEMPERATURE")
            lines += [f"{n}, {_f(float(t))}" for n, t in enumerate(thermal[0], start=1)]
        lines.append("*NODE FILE")
        lines.append("U")
        lines.append("*EL FILE")
        lines.append("S")
        for tag in fixed + tuple(rollers):
            lines.append(f"*NODE PRINT, NSET={tag}, TOTALS=ONLY")
            lines.append("RF")
        lines.append("*END STEP")
    return "\n".join(lines) + "\n"


def _mesh_lines(mesh: Any, sets: tuple[str, ...],
                more: Mapping[str, Any] | None = None) -> list[str]:  # fmt: skip
    """The heading, nodes, C3D10 elements and a node set for each tag in ``sets``, then one
    for each name in ``more``, of its zero-based nodes."""
    import numpy as np

    lines = ["*HEADING", f"Solid: {_UNSOLVED}"]
    lines += _solid_header(mesh, "**", "C3D10, node order of the CalculiX manual's Fig. 63")
    lines.append("*NODE, NSET=NALL")
    for number, (x, y, z) in enumerate(mesh.nodes_mm, start=1):
        lines.append(f"{number}, {_f(_value(x, 'a node'))}, {_f(_value(y, 'a node'))}, "
                     f"{_f(_value(z, 'a node'))}")  # fmt: skip
    lines.append("*ELEMENT, TYPE=C3D10, ELSET=EALL")
    for number, row in enumerate(mesh.elements + 1, start=1):
        lines.append(f"{number}, " + ", ".join(str(int(n)) for n in row))
    named = {tag: np.unique(mesh.faces[tag]) for tag in sets} | dict(more or {})
    for tag, zero_based in named.items():
        members = np.asarray(zero_based) + 1
        lines.append(f"*NSET, NSET={tag}")
        lines += [", ".join(str(int(n)) for n in members[i : i + 16])
                  for i in range(0, len(members), 16)]  # fmt: skip
    return lines


# A roller's axis as the translational degree of freedom it holds.
_AXES = {"x": 1, "y": 2, "z": 3}

# The faces of a tetrahedron by its corners, CalculiX 2.24 manual 7.40 (*DFLUX) and 7.59
# (*FILM): face 1 is 1-2-3, 2 is 1-4-2, 3 is 2-4-3 and 4 is 3-4-1.
_TET_FACES = {1: (0, 1, 2), 2: (0, 3, 1), 3: (1, 3, 2), 4: (2, 3, 0)}


def _facet_sag(mesh: Any, tag: str) -> float:
    """The farthest a face's mid-side node lies from the midpoint of its edge's chord, in mm:
    how far a curved surface strays from the flat facets through its corner nodes."""
    import numpy as np

    triangles = np.asarray(mesh.faces[tag])
    if triangles.shape[1] < 6:
        return 0.0
    nodes = np.asarray(mesh.nodes_mm)
    corners = nodes[triangles[:, :3]]
    chords = (corners + np.roll(corners, -1, axis=1)) / 2
    mids = nodes[triangles[:, 3:6]]
    # Each mid-side node against the nearest chord midpoint of its own face: its edge's.
    apart = np.linalg.norm(mids[:, :, None, :] - chords[:, None, :, :], axis=-1).min(axis=2)
    return float(apart.max())


def _element_faces(mesh: Any, tag: str) -> list[tuple[int, int]]:
    """Each boundary triangle of ``tag`` as the one-based element and the face it is."""
    wanted = {frozenset(int(n) for n in tri[:3]) for tri in mesh.faces[tag]}
    found = []
    for number, row in enumerate(mesh.elements, start=1):
        for face, corners in _TET_FACES.items():
            if frozenset(int(row[k]) for k in corners) in wanted:
                found.append((number, face))
    return found


def thermal_deck(mesh: Any, *, material: SolidMaterial,
                 temperatures: Sequence[FixedTemperature] = (),
                 fluxes: Sequence[HeatFlux] = (), films: Sequence[Film] = (),
                 generation: HeatGeneration | None = None) -> AnalysisDeck:  # fmt: skip
    """A meshed solid's steady temperature field, as a CalculiX keyword deck.

    One ``*HEAT TRANSFER, STEADY STATE`` step (CalculiX 2.24 manual, section 7.73) on the
    C3D10 mesh, with the material's ``*CONDUCTIVITY`` (7.17). Each tag in ``temperatures``
    is held at its value (``*BOUNDARY`` on degree of freedom 11), each in ``fluxes`` takes
    its heat in through its element faces (``*DFLUX``, 7.40) and each in ``films`` convects
    to its sink (``*FILM``, 7.59); ``generation`` is heat made in every element, per unit
    volume. Temperatures are written in degrees Celsius and heat in milliwatts, the deck's
    millimetre-second-tonne units. A field with no fixed temperature and no film has no
    steady state, and is refused.
    """
    from .mesh import SolidMesh

    if not isinstance(mesh, SolidMesh):
        raise _refuse(f"mesh is a SolidMesh from anvilate.mesh.mesh_solid; got "
                      f"{type(mesh).__name__}", subject="mesh")  # fmt: skip
    if not isinstance(material, SolidMaterial):
        raise _refuse("material is a SolidMaterial", subject="material")
    if material.conductivity is None:
        raise _refuse(f"material {material.name} states no conductivity, which a heat "
                      "transfer analysis needs", subject="conductivity")  # fmt: skip
    temperatures = each_one(temperatures, FixedTemperature, named="temperatures")
    fluxes = each_one(fluxes, HeatFlux, named="fluxes")
    films = each_one(films, Film, named="films")
    if not temperatures and not films:
        raise _refuse("no tag is held at a temperature or convects to a sink, so the heat has "
                      "nowhere to go and there is no steady state",
                      subject="temperatures")  # fmt: skip
    for inputs, named in ((temperatures, "temperatures"), (fluxes, "fluxes"), (films, "films")):
        for item in inputs:
            if item.tag not in mesh.faces:
                raise _refuse(f"'{item.tag}' in {named} is not a tag of this mesh; its tags "
                              f"are {sorted(mesh.faces)}", subject=named)  # fmt: skip
    held = tuple(dict.fromkeys(t.tag for t in temperatures))
    if len(held) != len(temperatures):
        raise _refuse("a tag is held at two temperatures", subject="temperatures")
    _set_names(held)
    if generation is not None and not isinstance(generation, HeatGeneration):
        raise _refuse(f"generation is a HeatGeneration; got {type(generation).__name__}",
                      subject="generation")  # fmt: skip
    k = _value(material.conductivity.to("mW/(mm*K)").magnitude, "conductivity")
    lines = _mesh_lines(mesh, held)
    lines.append(f"** material {material.name} ({material.source})")
    lines.append(f"*MATERIAL, NAME={_material_name(material.name)}")
    lines += ["*CONDUCTIVITY", _f(k)]
    lines.append(f"*SOLID SECTION, ELSET=EALL, MATERIAL={_material_name(material.name)}")
    lines += ["** steady heat transfer", "*STEP", "*HEAT TRANSFER, STEADY STATE", "1., 1."]
    if temperatures:
        lines.append("*BOUNDARY")
        for item in temperatures:
            lines.append(f"** {item.tag} held at {item.temperature} ({item.source})")
            value = _value(item.temperature.to("degC").magnitude, "temperature")
            lines.append(f"{item.tag}, 11, 11, {_f(value)}")
    surface = []
    for item in fluxes:
        q = _value(item.flux.to("mW/mm**2").magnitude, "flux")
        surface.append(f"** {item.flux} into {item.tag} ({item.source})")
        surface += [f"{e}, S{f}, {_f(q)}" for e, f in _element_faces(mesh, item.tag)]
    if generation is not None:
        q = _value(generation.rate.to("mW/mm**3").magnitude, "generation")
        surface += [f"** {generation.rate} made in every element ({generation.source})",
                    f"EALL, BF, {_f(q)}"]  # fmt: skip
    if surface:
        lines += ["*DFLUX", *surface]
    if films:
        lines.append("*FILM")
        for item in films:
            sink = _value(item.sink.to("degC").magnitude, "sink")
            h = _value(item.coefficient.to("mW/(mm**2*K)").magnitude, "coefficient")
            lines.append(f"** {item.tag} to {item.sink} at {item.coefficient} ({item.source})")
            lines += [f"{e}, F{f}, {_f(sink)}, {_f(h)}" for e, f in _element_faces(mesh, item.tag)]
    lines += ["*NODE FILE", "NT", "*END STEP"]
    text = "\n".join(lines) + "\n"
    return AnalysisDeck(format="inp", text=text, nodes=len(mesh.nodes_mm),
                        elements=len(mesh.elements), cases=("heat",),
                        digest=hashlib.sha256(text.encode()).hexdigest())  # fmt: skip


def _solid_bdf(mesh: Any, material: Any, fixed: tuple[str, ...],
               cases: tuple[SolidCase, ...], forces: list[Any],
               rollers: Mapping[str, tuple[Any, tuple[int, ...]]] | None = None,
               ) -> str:  # fmt: skip
    """Large-field bulk data. Field orders from the MSC Nastran 2022.1 Quick Reference
    Guide: CTETRA (Figure 9-69, G5-G10 on edges 1-2, 2-3, 3-1, 1-4, 2-4, 3-4), PSOLID, and
    MAT1 with G blank so it is computed from E and NU (MAT1 Remark 2)."""
    import numpy as np

    nodes, elements = mesh.nodes_mm, mesh.elements
    assigned = _assigned(mesh, material)
    lines = _solid_header(mesh, "$", "CTETRA, node order of the MSC Nastran QRG's Fig. 9-69")
    lines += ["SOL 101", "CEND", "TITLE = solid: unsolved input written by Anvilate",
              "ECHO = NONE", "DISPLACEMENT = ALL", "STRESS = ALL", "SPCFORCES = ALL",
              "SPC = 1"]  # fmt: skip
    for k, case in enumerate(cases, start=1):
        lines += [f"SUBCASE {k}", f"  LABEL = {case.name}", f"  LOAD = {k}"]
    lines.append("BEGIN BULK")
    for number, (x, y, z) in enumerate(nodes, start=1):
        lines += _card("GRID", number, None, _value(float(x), "a node"),
                       _value(float(y), "a node"), _value(float(z), "a node"))  # fmt: skip
    mids: dict[str, int] = {}
    property_of = np.ones(len(elements), dtype=int)
    for pid, (name, members, each) in enumerate(assigned, start=1):
        key = _material_name(each.name)
        if key not in mids:
            mid = mids[key] = len(mids) + 1
            e = _value(each.youngs_modulus.to("MPa").magnitude, "youngs_modulus")
            lines.append(f"$ material {mid} = {each.name} ({each.source})")
            lines += _card("MAT1", mid, e, None, each.poissons_ratio)
        if members is not None:
            lines.append(f"$ property {pid} = part {name}")
            property_of[members] = pid
        lines += _card("PSOLID", pid, mids[key])
    for number, (row, pid) in enumerate(zip(elements + 1, property_of, strict=True), start=1):
        lines += _card("CTETRA", number, int(pid), *(int(n) for n in row))
    for tag in fixed:
        lines.append(f"$ fixed tag {tag}")
        lines += _card("SPC1", 1, 123, *(int(n) for n in np.unique(mesh.faces[tag]) + 1))
    for name, (members, dofs) in (rollers or {}).items():
        lines.append(f"$ roller {name}, held along {''.join('xyz'[d - 1] for d in dofs)}")
        component = int("".join(str(d) for d in dofs))
        lines += _card("SPC1", 1, component, *(int(n) for n in members + 1))
    for k, (case, case_forces) in enumerate(zip(cases, forces, strict=True), start=1):
        lines.append(
            f"$ load case {k} = {case.name}: "
            + "; ".join(f"{_load_text(load)} on {load.tag}" for load in case.loads)
        )
        by_node: dict[int, list[float]] = {}
        for node, dof, value in _loaded(case_forces):
            by_node.setdefault(node, [0.0, 0.0, 0.0])[dof - 1] = value
        for node, (fx, fy, fz) in by_node.items():
            lines += _card("FORCE", k, node, 0, 1.0, fx, fy, fz)
    lines.append("ENDDATA")
    return "\n".join(lines) + "\n"


def _material_name(name: str) -> str:
    """A material name CalculiX reads: its characters past letters, digits and underscores
    become underscores, at most 80."""
    return re.sub(r"[^A-Za-z0-9_]", "_", name)[:80]


def _load_text(load: FaceLoad) -> str:
    if load.pressure is not None:
        return f"pressure {load.pressure}"
    return "force (" + ", ".join(str(c) for c in load.force or ()) + ")"


# --- values ----------------------------------------------------------------------------------


def _value(number: float, what: str) -> float:
    if not math.isfinite(number):
        raise _refuse(f"{what} is {number}, which no deck can hold", subject="frames")
    if number != 0 and not (1e-99 <= abs(number) < 1e99):
        raise _refuse(f"{what} is {number:g}, past what a 16-character field holds in "
                      "N-mm-s-t-MPa", subject="frames")  # fmt: skip
    return number


def _mm(member_or_node: object, attribute: str) -> float:
    quantity = getattr(member_or_node, attribute)
    return _value(quantity.to("mm").magnitude, f"{member_or_node}'s {attribute}")


def _section(member: FrameMember) -> tuple[float, float, float, float]:
    section = member.section
    return (
        _value(section.area.to("mm**2").magnitude, f"{section.name}'s area"),
        _value(section.second_moment_y.to("mm**4").magnitude, f"{section.name}'s Iy"),
        _value(section.second_moment_z.to("mm**4").magnitude, f"{section.name}'s Iz"),
        _value(section.torsion_constant.to("mm**4").magnitude, f"{section.name}'s J"),
    )


def _material(member: FrameMember) -> tuple[float, float, float | None]:
    material = member.material
    e = _value(material.elastic_modulus.to("MPa").magnitude, f"{material.name}'s E")
    g = _value(material.shear_modulus.to("MPa").magnitude, f"{material.name}'s G")
    rho = None
    if material.density is not None:
        rho = _value(material.density.to("t/mm**3").magnitude, f"{material.name}'s density")
    return e, g, rho


def _local_y(model: Frame, member: FrameMember) -> tuple[float, float, float]:
    """The member's local y axis, as Anvilate's solver defines it, in global axes."""
    points = {n.name: n.metres for n in model.nodes}
    ey = _geometry_of(member, points).rotation[1]
    return (ey[0], ey[1], ey[2])


def _loads(frame: Frame) -> tuple[list[tuple[str, int, float, str]], list[tuple[str, int, float]]]:
    """Each node load component as (node, dof 1-6, value, comment), and each member's
    distributed components as (member, direction 1-3, N/mm), both global."""
    point: list[tuple[str, int, float, str]] = []
    for index, load in enumerate(frame.node_loads):
        for dof, (name, unit) in enumerate(
            (("fx", "N"), ("fy", "N"), ("fz", "N"),
             ("mx", "N*mm"), ("my", "N*mm"), ("mz", "N*mm")), start=1,
        ):  # fmt: skip
            quantity = getattr(load, name)
            if quantity is not None:
                value = _value(quantity.to(unit).magnitude, f"node_loads[{index}].{name}")
                point.append((load.node, dof, value, f"node_loads[{index}].{name}"))
    spread: list[tuple[str, int, float]] = []
    for index, load in enumerate(frame.member_loads):
        for axis, name in enumerate(("wx", "wy", "wz"), start=1):
            quantity = getattr(load, name)
            if quantity is not None:
                value = _value(quantity.to("N/mm").magnitude, f"member_loads[{index}].{name}")
                spread.append((load.member, axis, value))
    return point, spread


def _header(model: Frame, mark: str) -> list[str]:
    units = ", ".join(f"{q} {u}" for q, u in DECK_UNITS)
    return [
        f"{mark} {_UNSOLVED}",
        f"{mark} Model: frame '{model.name}'.",
        f"{mark} Units: {units}.",
        f"{mark} Elements: one Euler-Bernoulli beam per member, the element Anvilate solves.",
    ]


# --- keyword deck ------------------------------------------------------------------------

#: A released set of rotations, as the keyword deck's release combination names it. M1 is
#: about the section's first axis (local y here), M2 about the second (local z), T torsion.
_RELEASE_NAMES = {
    frozenset({Freedom.RY}): "M1",
    frozenset({Freedom.RZ}): "M2",
    frozenset({Freedom.RX}): "T",
    frozenset({Freedom.RY, Freedom.RZ}): "M1-M2",
    frozenset({Freedom.RY, Freedom.RX}): "M1-T",
    frozenset({Freedom.RZ, Freedom.RX}): "M2-T",
    frozenset({Freedom.RX, Freedom.RY, Freedom.RZ}): "ALLM",
}


def _f(number: float) -> str:
    """A value to twelve significant figures: past that is unit-conversion noise, and a
    direction cosine of 6e-17 is a zero that reads as a number."""
    tidy = float(f"{number:.12g}")
    return repr(0.0 if abs(tidy) < 1e-12 and abs(number) < 1e-12 else tidy)


def _inp(model: Frame, frames: Sequence[Frame]) -> str:
    node_id = {n.name: i for i, n in enumerate(model.nodes, start=1)}
    lines = ["*HEADING", f"Frame {model.name}: {_UNSOLVED}"]
    lines += _header(model, "**")
    # The names first: a comment inside a data block ends it for some readers.
    lines += [f"** node {node_id[n.name]} = {n.name}" for n in model.nodes]
    lines.append("*NODE, NSET=NALL")
    for node in model.nodes:
        lines.append(f"{node_id[node.name]}, {_f(_mm(node, 'x'))}, {_f(_mm(node, 'y'))}, "
                     f"{_f(_mm(node, 'z'))}")  # fmt: skip
    heavy: list[str] = []
    releases: list[str] = []
    for k, member in enumerate(model.members, start=1):
        elset = f"M{k}"
        a, iy, iz, j = _section(member)
        e, g, rho = _material(member)
        n1 = _local_y(model, member)
        lines.append(f"** element {k} = member {member.name}; section {member.section.name} "
                     f"({member.section.source}); material {member.material.name} "
                     f"({member.material.source})")  # fmt: skip
        lines.append(f"*ELEMENT, TYPE=B33, ELSET={elset}")
        lines.append(f"{k}, {node_id[member.start]}, {node_id[member.end]}")
        density = "" if rho is None else f", DENSITY={_f(rho)}"
        lines.append(f"*BEAM GENERAL SECTION, ELSET={elset}, SECTION=GENERAL{density}")
        lines.append(f"{_f(a)}, {_f(iy)}, 0.0, {_f(iz)}, {_f(j)}")
        lines.append(", ".join(_f(c) for c in n1))
        lines.append(f"{_f(e)}, {_f(g)}")
        if rho is not None:
            heavy.append(str(k))
        for released, end in ((member.releases_start, "S1"), (member.releases_end, "S2")):
            if not released:
                continue
            name = _RELEASE_NAMES.get(frozenset(released))
            if name is None:
                moved = sorted(f.value for f in released if f not in _ROTATIONS)
                raise _refuse(f"member '{member.name}' releases {moved} at its "
                              f"{'start' if end == 'S1' else 'end'}; a keyword deck releases "
                              "rotations only. Write a bdf deck, whose pin flags take all "
                              "six", subject="format")  # fmt: skip
            releases.append(f"{k}, {end}, {name}")
    if releases:
        lines.append("*RELEASE")
        lines += releases
    if heavy:
        lines.append("*ELSET, ELSET=WEIGHED")
        lines += [", ".join(heavy[i : i + 8]) for i in range(0, len(heavy), 8)]
    if model.supports:
        lines.append("*BOUNDARY")
        for support in model.supports:
            for freedom in support.restrained:
                dof = freedom.index + 1
                lines.append(f"{node_id[support.node]}, {dof}, {dof}")
    member_id = {m.name: k for k, m in enumerate(model.members, start=1)}
    for frame in frames:
        point, spread = _loads(frame)
        lines.append(f"** load case {frame.name}")
        lines.append("*STEP")
        lines.append("*STATIC")
        # OP=NEW in every step: a step otherwise inherits the loads of the one before, and
        # each frame is its own case, not an increment on the last.
        lines.append("*CLOAD, OP=NEW")
        for node, dof, value, comment in point:
            lines.append(f"** {comment} at node {node}")
            lines.append(f"{node_id[node]}, {dof}, {_f(value)}")
        lines.append("*DLOAD, OP=NEW")
        for index, (member, axis, value) in enumerate(spread):
            lines.append(f"** member_loads on {member} ({index})")
            lines.append(f"{member_id[member]}, P{'XYZ'[axis - 1]}, {_f(value)}")
        if frame.self_weight and heavy:
            lines.append("** self_weight: gravity along -Z on every member with a density")
            lines.append(f"WEIGHED, GRAV, {_f(_GRAVITY_MM)}, 0.0, 0.0, -1.0")
        lines.append("*NODE PRINT, NSET=NALL")
        lines.append("U, RF")
        lines.append("*END STEP")
    return "\n".join(lines) + "\n"


_ROTATIONS = (Freedom.RX, Freedom.RY, Freedom.RZ)


# --- bulk-data deck ----------------------------------------------------------------------


def _field(value: int | float | str | None) -> str:
    if value is None:
        return " " * 16
    if isinstance(value, int):
        return f"{value:>16d}"
    if isinstance(value, float):
        return f"{float(_f(value)):16.9E}"
    return f"{value:>16s}"


def _card(name: str, *fields: int | float | str | None) -> list[str]:
    """One large-field card: the name in eight columns, then four sixteen-column fields a
    line, each continuation line opening with an asterisk."""
    lines = []
    rows = [fields[i : i + 4] for i in range(0, len(fields), 4)] or [()]
    for n, row in enumerate(rows):
        lead = f"{name + '*':<8s}" if n == 0 else f"{'*':<8s}"
        lines.append((lead + "".join(_field(v) for v in row)).rstrip())
    return lines


def _digits(freedoms: Sequence[Freedom]) -> str:
    """Freedoms as a component string, 1 to 6 in order: ux uy uz rx ry rz."""
    return "".join(str(f.index + 1) for f in sorted(freedoms, key=lambda f: f.index))


def _bdf(model: Frame, frames: Sequence[Frame]) -> str:
    node_id = {n.name: i for i, n in enumerate(model.nodes, start=1)}
    lines = _header(model, "$")
    lines += ["SOL 101", "CEND", f"TITLE = {model.name}: unsolved input written by Anvilate",
              "ECHO = NONE", "DISPLACEMENT = ALL", "SPCFORCES = ALL", "FORCE = ALL"]  # fmt: skip
    if model.supports:
        lines.append("SPC = 1")
    for k, frame in enumerate(frames, start=1):
        lines += [f"SUBCASE {k}", f"  LABEL = {frame.name}", f"  LOAD = {k}"]
    lines.append("BEGIN BULK")
    for node in model.nodes:
        lines.append(f"$ node {node_id[node.name]} = {node.name}")
        lines += _card("GRID", node_id[node.name], None,
                       _mm(node, "x"), _mm(node, "y"), _mm(node, "z"))  # fmt: skip
    materials: dict[tuple[float, float, float | None], int] = {}
    properties: dict[tuple[int, float, float, float, float], int] = {}
    for k, member in enumerate(model.members, start=1):
        e, g, rho = _material(member)
        mid = materials.get((e, g, rho))
        if mid is None:
            mid = materials[(e, g, rho)] = len(materials) + 1
            lines.append(f"$ material {mid} = {member.material.name} ({member.material.source})")
            lines += _card("MAT1", mid, e, g, None, rho)
        a, iy, iz, j = _section(member)
        # A bar's I1 bends it in its plane 1, the plane of its axis and its orientation
        # vector: about its z axis. Its I2 is about its y axis.
        key = (mid, a, iz, iy, j)
        pid = properties.get(key)
        if pid is None:
            pid = properties[key] = len(properties) + 1
            lines.append(f"$ property {pid} = section {member.section.name} "
                         f"({member.section.source})")  # fmt: skip
            lines += _card("PBAR", pid, mid, a, iz, iy, j)
        v = _local_y(model, member)
        pins = []
        for released in (member.releases_start, member.releases_end):
            digits = _digits(released)
            pins.append(int(digits) if digits else None)
        lines.append(f"$ element {k} = member {member.name}")
        tail = (pins[0], pins[1]) if any(p is not None for p in pins) else ()
        lines += _card("CBAR", k, pid, node_id[member.start], node_id[member.end],
                       v[0], v[1], v[2], None, *tail)  # fmt: skip
    for support in model.supports:
        digits = _digits(support.restrained)
        lines.append(f"$ support at {support.node}")
        lines += _card("SPC1", 1, int(digits), node_id[support.node])
    member_id = {m.name: k for k, m in enumerate(model.members, start=1)}
    heavy = any(m.material.density is not None for m in model.members)
    for k, frame in enumerate(frames, start=1):
        simple, gravity = 100 + k, 200 + k
        point, spread = _loads(frame)
        lines.append(f"$ load case {k} = {frame.name}")
        sets: list[int] = []
        for node, dof, value, comment in point:
            lines.append(f"$ {comment} at node {node}")
            direction = [0.0, 0.0, 0.0]
            direction[(dof - 1) % 3] = 1.0
            lines += _card("FORCE" if dof <= 3 else "MOMENT", simple, node_id[node], 0,
                           value, *direction)  # fmt: skip
        for index, (member, axis, value) in enumerate(spread):
            lines.append(f"$ member_loads on {member} ({index})")
            lines += _card("PLOAD1", simple, member_id[member], f"F{'XYZ'[axis - 1]}", "FR",
                           0.0, value, 1.0, value)  # fmt: skip
        if point or spread:
            sets.append(simple)
        if frame.self_weight and heavy:
            # A gravity entry may not share its set with simple loads; a LOAD entry adds them.
            lines.append("$ self_weight: gravity along -Z on every member with a density")
            lines += _card("GRAV", gravity, 0, _GRAVITY_MM, 0.0, 0.0, -1.0)
            sets.append(gravity)
        combined: list[int | float] = [1.0]
        for each in sets:
            combined += [1.0, each]
        lines += _card("LOAD", k, *combined)
    lines.append("ENDDATA")
    return "\n".join(lines) + "\n"


# --- results read back -------------------------------------------------------------------

#: The unit systems an imported result may declare, as its force and length units.
RESULT_UNITS: tuple[tuple[str, str, str], ...] = (
    ("N-mm", "N", "mm"),
    ("N-m", "N", "m"),
    ("kN-mm", "kN", "mm"),
    ("kN-m", "kN", "m"),
    ("lbf-in", "lbf", "inch"),
    ("lbf-ft", "lbf", "foot"),
    ("kip-in", "kip", "inch"),
    ("kip-ft", "kip", "foot"),
)
_SYSTEMS = {name: (force, length) for name, force, length in RESULT_UNITS}
_COLUMNS = ("case", "interface", "point", "x", "y", "z", "fx", "fy", "fz", "mx", "my", "mz")


class ResultSource(StatableModel):
    """Where an imported result came from, as the import declared it and as its bytes are.

    ``sha256`` is the file's own digest. ``solver`` and ``version`` are as declared:
    nothing here can check them, so they are recorded and named, not vouched for.
    ``coordinate_system`` is the one the forces are in; nothing here rotates them.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    file: Named
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    solver: Named
    version: Named
    units: Named
    coordinate_system: Named

    @field_validator("units")
    @classmethod
    def _a_system(cls, value: str) -> str:
        if value not in _SYSTEMS:
            raise _refuse(f"units {value!r} is not one of {', '.join(_SYSTEMS)}",
                          subject="units")  # fmt: skip
        return value

    def __str__(self) -> str:
        return (f"{self.file} (sha256 {self.sha256[:12]}) from {self.solver} {self.version}, "
                f"{self.units}, in {self.coordinate_system}")  # fmt: skip


class InterfaceLoad(StatableModel):
    """The resultant at one interface in one load case, in N and N*mm.

    ``moment_nmm`` is about ``about_mm``, the centroid of the interface's points, so it
    is the moment a joint screen at that interface reads. ``points`` counts the rows
    summed into it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    case: Named
    interface: Named
    force_n: tuple[float, float, float]
    moment_nmm: tuple[float, float, float]
    about_mm: tuple[float, float, float]
    points: int = Field(ge=1)

    def __str__(self) -> str:
        f = ", ".join(f"{v:.4g}" for v in self.force_n)
        m = ", ".join(f"{v:.4g}" for v in self.moment_nmm)
        return f"{self.case} at {self.interface}: F ({f}) N, M ({m}) N*mm"


class CaseBalance(StatableModel):
    """One case's free body: what its forces and moments leave over, against its tolerance.

    ``residual_force_n`` is the length of the summed force; ``residual_moment_nmm`` that
    of the summed moment about the centroid of every point in the case. Each is held to
    ``tolerance`` times the largest force, or the largest moment, any one row brings.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    case: Named
    residual_force_n: float
    residual_moment_nmm: float
    largest_force_n: float
    largest_moment_nmm: float
    tolerance: float
    balanced: bool

    def __str__(self) -> str:
        verdict = "balances" if self.balanced else "DOES NOT BALANCE"
        return (f"{self.case} {verdict}: residual {self.residual_force_n:.4g} N against the "
                f"largest {self.largest_force_n:.4g} N, {self.residual_moment_nmm:.4g} N*mm "
                f"against {self.largest_moment_nmm:.4g} N*mm, at {self.tolerance:g}")  # fmt: skip


class InterfaceImport(StatableModel):
    """Interface loads read back from the user's solver, with where they came from.

    One :class:`InterfaceLoad` per case and interface, and one :class:`CaseBalance` per
    case. ``unbalanced`` names the cases whose free body leaves more than the tolerance.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: ResultSource
    loads: tuple[InterfaceLoad, ...]
    balance: tuple[CaseBalance, ...]

    @property
    def cases(self) -> tuple[str, ...]:
        """The load cases, in the order the file gives them."""
        return tuple(b.case for b in self.balance)

    @property
    def unbalanced(self) -> tuple[str, ...]:
        """The cases whose free body does not balance within the tolerance."""
        return tuple(b.case for b in self.balance if not b.balanced)

    def at(self, interface: str) -> tuple[InterfaceLoad, ...]:
        """Every case's load at ``interface``, in case order."""
        found = tuple(load for load in self.loads if load.interface == interface)
        if not found:
            names = sorted({load.interface for load in self.loads})
            raise _refuse(f"no load was read at interface {interface!r}; the file holds "
                          f"{', '.join(names)}", subject="interface")  # fmt: skip
        return found

    def __str__(self) -> str:
        off = f"; unbalanced: {', '.join(self.unbalanced)}" if self.unbalanced else ""
        interfaces = len({load.interface for load in self.loads})
        return (f"{len(self.balance)} case(s) at {interfaces} interface(s) from "
                f"{self.source}{off}")  # fmt: skip


def read_interface_forces(
    path: str | Path,
    *,
    solver: str,
    version: str,
    units: str | None,
    coordinate_system: str,
    tolerance: float = 1e-3,
) -> InterfaceImport:
    """Interface loads read from a CSV of the forces on one free body, case by case.

    Columns: ``case, interface, point, x, y, z, fx, fy, fz, mx, my, mz``. Each row is
    the force and moment acting **on the free body** at one point: the forces at its cut
    interfaces, and any load applied to it under an interface name of its own. Every
    solver's grid-point force output can be written this way.

    ``units`` is the system the file is in, one of :data:`RESULT_UNITS`; a file read
    without one is refused, naming it. The rows are converted to N and N*mm, and each
    interface's resultant is taken about the centroid of its own points. Each case's
    free body is held to ``tolerance``: a case whose forces do not sum to zero is
    reported with its residual, never dropped and never corrected.
    """
    if not isinstance(path, (str, Path)):
        raise _refuse("path must be the path of a CSV file", subject="path")
    name = Path(path).name
    if units is None:
        raise _refuse(f"{name} declares no unit system; a result file states its own, one of "
                      f"{', '.join(_SYSTEMS)}", subject="units")  # fmt: skip
    if units not in _SYSTEMS:
        raise _refuse(f"{name}: units {units!r} is not one of {', '.join(_SYSTEMS)}",
                      subject="units")  # fmt: skip
    if not isinstance(tolerance, (int, float)) or not 0 < tolerance < 1:
        raise _refuse(f"tolerance is a fraction between 0 and 1; got {tolerance!r}",
                      subject="tolerance")  # fmt: skip
    raw = Path(path).read_bytes()
    source = ResultSource(file=name, sha256=hashlib.sha256(raw).hexdigest(), solver=solver,
                          version=version, units=units,
                          coordinate_system=coordinate_system)  # fmt: skip
    force_unit, length_unit = _SYSTEMS[units]
    to_n = Quantity(magnitude=1.0, unit=force_unit).to("N").magnitude
    to_mm = Quantity(magnitude=1.0, unit=length_unit).to("mm").magnitude
    if (fault := csv_encoding_fault(raw)) is not None:
        raise _refuse(f"{name} {fault}", subject="path")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as failure:
        raise _refuse(f"{name} is not UTF-8 text", subject="path") from failure
    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip().lower() for h in (reader.fieldnames or ())]
    missing = [c for c in _COLUMNS if c not in header]
    if missing:
        raise _refuse(f"{name} has no {', '.join(missing)} column; its header is "
                      f"{reader.fieldnames}", subject="path")  # fmt: skip
    reader.fieldnames = header
    rows: dict[str, list[tuple[str, list[float], list[float], list[float]]]] = {}
    for line, row in enumerate(reader, start=2):
        if (fault := csv_row_fault(row, len(header))) is not None:
            raise _refuse(f"{name} line {line} {fault}", subject="path")
        values = []
        for column in _COLUMNS[3:]:
            cell = (row.get(column) or "").strip()
            try:
                number = float(cell)
            except ValueError as failure:
                raise _refuse(f"{name} line {line}: {column} {cell!r} is not a number",
                              subject="path") from failure  # fmt: skip
            if not math.isfinite(number):
                raise _refuse(f"{name} line {line}: {column} is {cell}", subject="path")
            values.append(number)
        case, interface = (row.get("case") or "").strip(), (row.get("interface") or "").strip()
        if not case or not interface:
            raise _refuse(f"{name} line {line} names no case or no interface", subject="path")
        point = [v * to_mm for v in values[0:3]]
        force = [v * to_n for v in values[3:6]]
        moment = [v * to_n * to_mm for v in values[6:9]]
        rows.setdefault(case, []).append((interface, point, force, moment))
    if not rows:
        raise _refuse(f"{name} holds a header and no rows", subject="path")
    return _imported(source, rows, tolerance)


def _imported(source: ResultSource, rows: dict[str, list], tolerance: float) -> InterfaceImport:
    """Each interface's resultant about its own points' centroid, and each case's balance."""
    loads, balance = [], []
    for case, entries in rows.items():
        for interface in dict.fromkeys(e[0] for e in entries):
            mine = [e for e in entries if e[0] == interface]
            centre = _centroid([e[1] for e in mine])
            f, m = _resultant(mine, centre)
            loads.append(InterfaceLoad(case=case, interface=interface,
                                       force_n=_rounded(f), moment_nmm=_rounded(m),
                                       about_mm=_rounded(centre), points=len(mine)))  # fmt: skip
        balance.append(_balance(case, entries, tolerance))
    return InterfaceImport(source=source, loads=tuple(loads), balance=tuple(balance))


_FORCES = re.compile(r"\s*forces \(fx,fy,fz\) for set (\S+) and time\s+(\S+)\s*")
_FORCE_ROW = re.compile(r"\s*(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s*")


def read_calculix_interface_forces(
    dat: str | Path,
    frd: str | Path,
    *,
    units: str | None,
    coordinate_system: str,
    tolerance: float = 1e-3,
) -> InterfaceImport:
    """Interface loads read from a CalculiX run: the ``.dat`` its ``*NODE PRINT`` wrote and
    the ``.frd`` that holds its node coordinates.

    Each ``*NODE PRINT, NSET=<interface>`` block of ``RF`` is one interface, its node set's
    name the interface's. CalculiX prints at each node the external force on the body
    there: the reaction where it is held and the applied load where it is loaded, read off
    a 2.24 run, where a cantilever's 25 root nodes sum to -100 N and its 16 tip nodes to
    +100 N. So the sets a deck prints are the free body's interfaces, and the body
    balances when they cover every node a force acts on. Ten-node elements carry no
    moment at a node; each interface's moment is its forces' about their centroid.

    A step is a case, ``step 1``; a step printed at several times is a case per time. A
    ``TOTALS=ONLY`` block has no nodes to place its force at and is not read. A node
    printed under two sets in one case would be counted twice and is refused. The version
    is the one the ``.frd`` names, which this reader was checked against; ``units`` is the
    system the deck was written in, which CalculiX does not record, so it is required.
    """
    from .fea import _frd_nodes

    for given, kind in ((dat, ".dat"), (frd, ".frd")):
        if not isinstance(given, (str, Path)):
            raise _refuse(f"{kind} must be the path of CalculiX's {kind} file", subject=kind)
    dat, frd = Path(dat), Path(frd)
    if units is None:
        raise _refuse(f"{dat.name} records no unit system, and CalculiX writes none; state "
                      f"the one its deck was written in, one of {', '.join(_SYSTEMS)}",
                      subject="units")  # fmt: skip
    if units not in _SYSTEMS:
        raise _refuse(f"{dat.name}: units {units!r} is not one of {', '.join(_SYSTEMS)}",
                      subject="units")  # fmt: skip
    if not isinstance(tolerance, (int, float)) or not 0 < tolerance < 1:
        raise _refuse(f"tolerance is a fraction between 0 and 1; got {tolerance!r}",
                      subject="tolerance")  # fmt: skip
    version, where = _frd_nodes(frd)
    raw = dat.read_bytes()
    source = ResultSource(file=dat.name, sha256=hashlib.sha256(raw).hexdigest(),
                          solver="CalculiX", version=version, units=units,
                          coordinate_system=coordinate_system)  # fmt: skip
    force_unit, length_unit = _SYSTEMS[units]
    to_n = Quantity(magnitude=1.0, unit=force_unit).to("N").magnitude
    to_mm = Quantity(magnitude=1.0, unit=length_unit).to("mm").magnitude
    try:
        lines = raw.decode("ascii").splitlines()
    except UnicodeDecodeError:
        raise _refuse(f"{dat.name} is not the ASCII CalculiX writes", subject=".dat") from None
    printed: dict[tuple[int, float], dict[str, list]] = {}
    step = 0
    i = 0
    while i < len(lines):
        if re.fullmatch(r"\s*S T E P\s+\d+\s*", lines[i]):
            step = int(lines[i].split()[-1])
        elif (found := _FORCES.fullmatch(lines[i])) is not None:
            if not step:
                raise _refuse(f"{dat.name} line {i + 1}: forces printed before any step",
                              subject=".dat")  # fmt: skip
            try:
                time = float(found.group(2))
            except ValueError:
                raise _refuse(f"{dat.name} line {i + 1}: the time {found.group(2)!r} is not "
                              "a number", subject=".dat") from None  # fmt: skip
            nodes: list = []
            k = i + 1
            while k < len(lines) and not lines[k].strip():
                k += 1
            while k < len(lines) and (row := _FORCE_ROW.fullmatch(lines[k])) is not None:
                node = int(row.group(1))
                try:
                    force = [float(row.group(n)) * to_n for n in (2, 3, 4)]
                except ValueError:
                    raise _refuse(f"{dat.name} line {k + 1}: a force is not a number",
                                  subject=".dat") from None  # fmt: skip
                if not all(math.isfinite(f) for f in force):
                    raise _refuse(f"{dat.name} line {k + 1}: a force is not finite",
                                  subject=".dat")  # fmt: skip
                if node not in where:
                    raise _refuse(f"{dat.name} line {k + 1}: node {node} is not one of the "
                                  f"{len(where)} nodes in {frd.name}; the two files are not "
                                  "from one run", subject=".frd")  # fmt: skip
                nodes.append((node, force))
                k += 1
            if not nodes:
                raise _refuse(f"{dat.name} line {i + 1}: set {found.group(1)} is printed "
                              "with no nodes", subject=".dat")  # fmt: skip
            printed.setdefault((step, time), {})[found.group(1)] = nodes
            i = k
            continue
        i += 1
    if not printed:
        raise _refuse(f"{dat.name} holds no node forces. Print each interface's node set "
                      "with *NODE PRINT, NSET=<set> and RF, without TOTALS=ONLY, which "
                      "prints no nodes", subject=".dat")  # fmt: skip
    times: dict[int, int] = {}
    for at_step, _time in printed:
        times[at_step] = times.get(at_step, 0) + 1
    rows: dict[str, list] = {}
    for (at_step, time), sets in printed.items():
        case = f"step {at_step}" if times[at_step] == 1 else f"step {at_step} at time {time:g}"
        owner: dict[int, str] = {}
        for interface, nodes in sets.items():
            for node, force in nodes:
                if node in owner:
                    raise _refuse(f"{dat.name}: in {case}, node {node} is printed under both "
                                  f"{owner[node]} and {interface}, so its force would be "
                                  "counted twice; print sets that do not overlap",
                                  subject=".dat")  # fmt: skip
                owner[node] = interface
                point = [v * to_mm for v in where[node]]
                rows.setdefault(case, []).append((interface, point, force, [0.0, 0.0, 0.0]))
    return _imported(source, rows, tolerance)


def _centroid(points: list[list[float]]) -> list[float]:
    return [sum(p[i] for p in points) / len(points) for i in range(3)]


def _arm(point: list[float], centre: list[float], force: list[float]) -> list[float]:
    r = [point[i] - centre[i] for i in range(3)]
    return [r[1] * force[2] - r[2] * force[1], r[2] * force[0] - r[0] * force[2],
            r[0] * force[1] - r[1] * force[0]]  # fmt: skip


def _resultant(entries: list, centre: list[float]) -> tuple[list[float], list[float]]:
    force = [sum(e[2][i] for e in entries) for i in range(3)]
    moment = [0.0, 0.0, 0.0]
    for _interface, point, f, m in entries:
        turn = _arm(point, centre, f)
        moment = [moment[i] + m[i] + turn[i] for i in range(3)]
    return force, moment


def _balance(case: str, entries: list, tolerance: float) -> CaseBalance:
    centre = _centroid([e[1] for e in entries])
    force, moment = _resultant(entries, centre)
    largest_f = max(math.hypot(*e[2]) for e in entries)
    largest_m = max(math.hypot(*e[3]) + math.hypot(*_arm(e[1], centre, e[2])) for e in entries)
    residual_f, residual_m = math.hypot(*force), math.hypot(*moment)
    balanced = residual_f <= tolerance * largest_f and residual_m <= tolerance * largest_m
    return CaseBalance(case=case, residual_force_n=residual_f, residual_moment_nmm=residual_m,
                       largest_force_n=largest_f, largest_moment_nmm=largest_m,
                       tolerance=tolerance, balanced=balanced)  # fmt: skip


def _rounded(vector: list[float]) -> tuple[float, float, float]:
    return (round(vector[0], 9), round(vector[1], 9), round(vector[2], 9))


# --- joint screens on imported loads -----------------------------------------------------


class ImportedGroupCase(StatableModel):
    """One imported case on a fastener pattern: the loads it put there, and the verdict.

    Loads are on the pattern, in N and N*mm, about its weighted centroid. ``evaluated`` is
    false, with ``note`` saying why, for a case whose free body did not balance or that
    carries a moment about an in-plane axis, which the group method does not distribute.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    case: Named
    evaluated: bool
    note: str = Field(default="", max_length=400)
    shear_x_n: float
    shear_y_n: float
    twist_nmm: float
    tension_n: float
    out_of_plane_nmm: float
    governing: str | None = None
    governing_index: float | None = None
    governing_shear_n: float | None = None


class ImportedGroupResult(StatableModel):
    """A fastener pattern screened case by case on loads read back from a solver.

    ``governing_case`` is the evaluated case with the highest NASA-STD-5020B interaction
    index; ``not_evaluated`` names the rest. ``source`` is where every load came from.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    interface: Named
    source: ResultSource
    cases: tuple[ImportedGroupCase, ...]
    governing_case: str | None
    governing_index: float | None
    not_evaluated: tuple[str, ...] = ()

    def __str__(self) -> str:
        if self.governing_case is None:
            head = f"{self.interface}: no case evaluated"
        else:
            worst = next(c for c in self.cases if c.case == self.governing_case)
            head = (f"{self.interface}: case {self.governing_case} governs, fastener "
                    f"{worst.governing} at interaction {self.governing_index:.3f} "
                    "(NASA-STD-5020B, without the bending term)")  # fmt: skip
        skipped = ", ".join(self.not_evaluated)
        skipped = f"; not evaluated: {skipped}" if skipped else ""
        return f"{head}{skipped}; loads from {self.source}"


def fastener_group_on_import(
    fasteners: Sequence[Any],
    imported: InterfaceImport,
    interface: str,
    *,
    coordinate_system: str,
    away: Literal["+z", "-z"],
) -> ImportedGroupResult:
    """Each imported case's load at ``interface``, shared over a fastener pattern.

    The pattern lies in the x-y plane of ``coordinate_system``, its fasteners placed in
    that system, and it must be the system the import declared: nothing here rotates a
    load, so a different one is refused naming both. ``away`` is the direction the joined
    part leaves the pattern; the tension on the pattern is the pull along it, and a push
    bears on the plates and carries none.

    An imported load is the force **on** the free body at the interface, so the pattern
    carries its opposite. The in-plane shear and the twist about z go to
    :func:`~anvilate.analysis.fastener_group.fastener_group_loads`, which shares them by
    NASA TM X-73305 §B1.1.1 and checks each fastener by NASA-STD-5020B §4.4.4. A case
    whose free body did not balance, or that carries a moment about an in-plane axis
    beyond the import's own tolerance, is not evaluated and says why.
    """
    from .analysis.fastener_group import GroupFastener, fastener_group_loads

    group = each_one(fasteners, GroupFastener, named="fasteners")
    if not group:
        raise _refuse("fasteners must hold the pattern's fasteners", subject="fasteners")
    if not isinstance(imported, InterfaceImport):
        raise _refuse("imported must be an InterfaceImport from read_interface_forces",
                      subject="imported")  # fmt: skip
    if coordinate_system != imported.source.coordinate_system:
        raise _refuse(f"the pattern is in {coordinate_system!r} and the loads in "
                      f"{imported.source.coordinate_system!r}; nothing here rotates a load "
                      "between them", subject="coordinate_system")  # fmt: skip
    if away not in ("+z", "-z"):
        raise _refuse(f"away is '+z' or '-z'; got {away!r}", subject="away")
    loads = imported.at(interface)
    balance = {b.case: b for b in imported.balance}
    xs = [f.x.to("mm").magnitude for f in group]
    ys = [f.y.to("mm").magnitude for f in group]
    weights = [f._weight(by_stiffness=all(g.stiffness is not None for g in group)) for f in group]
    total = sum(weights)
    centre = [sum(w * x for w, x in zip(weights, xs, strict=True)) / total,
              sum(w * y for w, y in zip(weights, ys, strict=True)) / total, 0.0]  # fmt: skip
    normal = 1.0 if away == "+z" else -1.0
    cases = []
    for load in loads:
        # The pattern carries the opposite of the force on the free body, moved to its
        # centroid. The z of that centroid is taken as the interface's own.
        centre[2] = load.about_mm[2]
        force = [-v for v in load.force_n]
        moment = [-v for v in load.moment_nmm]
        moment = [m + a for m, a in zip(moment, _arm(list(load.about_mm), centre, force),
                                        strict=True)]  # fmt: skip
        tension = max(0.0, force[2] * normal)
        prying = math.hypot(moment[0], moment[1])
        said = balance[load.case]
        common: dict[str, Any] = {
            "case": load.case, "shear_x_n": force[0], "shear_y_n": force[1],
            "twist_nmm": moment[2], "tension_n": tension, "out_of_plane_nmm": prying,
        }  # fmt: skip
        if not said.balanced:
            short = f"its free body leaves {said.residual_force_n:.4g} N unbalanced"
            cases.append(ImportedGroupCase(evaluated=False, note=short, **common))
            continue
        if prying > said.tolerance * said.largest_moment_nmm:
            cases.append(ImportedGroupCase(evaluated=False, note=(
                f"it carries {prying:.4g} N*mm about an in-plane axis, which the group "
                "method does not distribute into the fasteners"), **common))  # fmt: skip
            continue
        result = fastener_group_loads(
            group, shear_x=Quantity(magnitude=force[0], unit="N"),
            shear_y=Quantity(magnitude=force[1], unit="N"),
            moment=Quantity(magnitude=moment[2], unit="N*mm"),
            load_x=Quantity(magnitude=centre[0], unit="mm"),
            load_y=Quantity(magnitude=centre[1], unit="mm"),
            tension=Quantity(magnitude=tension, unit="N"),
        )  # fmt: skip
        worst = next(f for f in result.fasteners if f.name == result.governing)
        cases.append(ImportedGroupCase(evaluated=True, governing=result.governing,
                                       governing_index=result.governing_index,
                                       governing_shear_n=worst.shear, **common))  # fmt: skip
    evaluated = [c for c in cases if c.evaluated]
    top = max(evaluated, key=lambda c: c.governing_index or 0.0) if evaluated else None
    return ImportedGroupResult(
        interface=interface, source=imported.source, cases=tuple(cases),
        governing_case=top.case if top else None,
        governing_index=top.governing_index if top else None,
        not_evaluated=tuple(c.case for c in cases if not c.evaluated),
    )  # fmt: skip


# --- peak values in a region -------------------------------------------------------------

_QUANTITIES = ("stress", "strain", "displacement")


class RegionPeak(StatableModel):
    """One peak value a solver reported in a named region, in one case."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case: Named
    region: Named
    quantity: Literal["stress", "strain", "displacement"]
    value: Quantity

    def __str__(self) -> str:
        return f"{self.case}: peak {self.quantity} {self.value} in {self.region}"


class RegionImport(StatableModel):
    """Peak values read back from the user's solver, with where they came from."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: ResultSource
    peaks: tuple[RegionPeak, ...] = Field(min_length=1)

    def __str__(self) -> str:
        return f"{len(self.peaks)} peak value(s) from {self.source}"


class RegionComparison(StatableModel):
    """An imported peak as a cited input: its own verdict, and the hand estimate beside it.

    ``within_limit`` is the imported value held to ``limit`` when one is given (a
    displacement or stress at most it), and ``None`` otherwise. ``difference`` is the
    imported value over the estimate, less one; ``agrees`` is whether its size is within
    ``tolerance``. Neither value replaces the other: a disagreement is a finding about one
    of them, and both are named.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    case: Named
    region: Named
    quantity: Named
    imported: Quantity
    estimate: Quantity
    estimate_source: Named
    difference: float
    tolerance: float
    agrees: bool
    limit: Quantity | None = None
    limit_source: str | None = None
    within_limit: bool | None = None
    source: ResultSource

    def __str__(self) -> str:
        side = "above" if self.difference > 0 else "below"
        said = (f"{self.case}, {self.region}: the solver's peak {self.quantity} {self.imported} "
                f"is {abs(self.difference):.0%} {side} the estimate {self.estimate} "
                f"({self.estimate_source})")  # fmt: skip
        said += (", within the stated tolerance" if self.agrees else
                 f": they DISAGREE past the {self.tolerance:.0%} tolerance")  # fmt: skip
        if self.limit is not None:
            verdict = "within" if self.within_limit else "PAST"
            said += f"; {verdict} the limit {self.limit} ({self.limit_source})"
        return f"{said}; from {self.source}"


def read_region_peaks(
    path: str | Path,
    *,
    solver: str,
    version: str,
    units: str | None,
    coordinate_system: str,
) -> RegionImport:
    """Peak values read from a CSV with ``case, region, quantity, value`` columns.

    ``quantity`` is ``stress``, ``strain`` or ``displacement``. Stress is in the declared
    system's force over length squared, displacement in its length, strain a ratio. A
    file without its unit system is refused, naming it, as for interface forces.
    """
    if not isinstance(path, (str, Path)):
        raise _refuse("path must be the path of a CSV file", subject="path")
    name = Path(path).name
    if units is None:
        raise _refuse(f"{name} declares no unit system; a result file states its own, one of "
                      f"{', '.join(_SYSTEMS)}", subject="units")  # fmt: skip
    if units not in _SYSTEMS:
        raise _refuse(f"{name}: units {units!r} is not one of {', '.join(_SYSTEMS)}",
                      subject="units")  # fmt: skip
    raw = Path(path).read_bytes()
    source = ResultSource(file=name, sha256=hashlib.sha256(raw).hexdigest(), solver=solver,
                          version=version, units=units,
                          coordinate_system=coordinate_system)  # fmt: skip
    force, length = _SYSTEMS[units]
    unit_of = {"stress": f"{force}/{length}**2", "strain": "dimensionless",
               "displacement": length}  # fmt: skip
    if (fault := csv_encoding_fault(raw)) is not None:
        raise _refuse(f"{name} {fault}", subject="path")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as failure:
        raise _refuse(f"{name} is not UTF-8 text", subject="path") from failure
    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip().lower() for h in (reader.fieldnames or ())]
    missing = [c for c in ("case", "region", "quantity", "value") if c not in header]
    if missing:
        raise _refuse(f"{name} has no {', '.join(missing)} column; its header is "
                      f"{reader.fieldnames}", subject="path")  # fmt: skip
    reader.fieldnames = header
    peaks = []
    for line, row in enumerate(reader, start=2):
        if (fault := csv_row_fault(row, len(header))) is not None:
            raise _refuse(f"{name} line {line} {fault}", subject="path")
        case, region = (row.get("case") or "").strip(), (row.get("region") or "").strip()
        quantity = (row.get("quantity") or "").strip().lower()
        cell = (row.get("value") or "").strip()
        if not case or not region:
            raise _refuse(f"{name} line {line} names no case or no region", subject="path")
        if quantity not in _QUANTITIES:
            raise _refuse(f"{name} line {line}: quantity {quantity!r} is one of "
                          f"{', '.join(_QUANTITIES)}", subject="path")  # fmt: skip
        try:
            number = float(cell)
        except ValueError as failure:
            raise _refuse(f"{name} line {line}: value {cell!r} is not a number",
                          subject="path") from failure  # fmt: skip
        if not math.isfinite(number):
            raise _refuse(f"{name} line {line}: value is {cell}", subject="path")
        value = Quantity(magnitude=number, unit=unit_of[quantity])
        peaks.append(RegionPeak.model_validate(
            {"case": case, "region": region, "quantity": quantity, "value": value}))  # fmt: skip
    if not peaks:
        raise _refuse(f"{name} holds a header and no rows", subject="path")
    return RegionImport(source=source, peaks=tuple(peaks))


def compare_region_peak(
    imported: RegionImport,
    *,
    region: str,
    quantity: Literal["stress", "strain", "displacement"],
    estimate: Quantity,
    estimate_source: str,
    tolerance: float,
    case: str | None = None,
    limit: Quantity | None = None,
    limit_source: str | None = None,
) -> RegionComparison:
    """An imported peak beside the closed-form estimate for the same region.

    ``case`` picks one case; left out, the case with the largest magnitude governs.
    ``tolerance`` is the fraction the two may differ by and still agree, and is the
    caller's to state. ``limit``, with its ``limit_source``, gives the imported value a
    verdict of its own; it is never applied to the estimate in its place.
    """
    if not isinstance(imported, RegionImport):
        raise _refuse("imported must be a RegionImport from read_region_peaks",
                      subject="imported")  # fmt: skip
    if not isinstance(tolerance, (int, float)) or not 0 < tolerance < 1:
        raise _refuse(f"tolerance is a fraction between 0 and 1; got {tolerance!r}",
                      subject="tolerance")  # fmt: skip
    found = [p for p in imported.peaks if p.region == region and p.quantity == quantity
             and (case is None or p.case == case)]  # fmt: skip
    if not found:
        held = sorted({f"{p.region} {p.quantity}" for p in imported.peaks})
        raise _refuse(f"no peak {quantity} was read in region {region!r}"
                      + (f" for case {case!r}" if case else "") + f"; the file holds "
                      f"{', '.join(held)}", subject="region")  # fmt: skip
    peak = max(found, key=lambda p: abs(p.value.magnitude))
    if not isinstance(estimate, Quantity) or not estimate.has_dimension(
        str(peak.value.pint.dimensionality)
    ):
        raise _refuse(f"estimate must be a quantity of the same kind as the peak "
                      f"{quantity} ({peak.value.unit}); got {estimate!r}",
                      subject="estimate")  # fmt: skip
    if not isinstance(estimate_source, str) or not estimate_source.strip():
        raise _refuse("estimate_source names the check the estimate came from",
                      subject="estimate_source")  # fmt: skip
    expected = estimate.to(peak.value.unit).magnitude
    if expected == 0 or not math.isfinite(expected):
        raise _refuse(f"the estimate is {estimate}; a ratio to it needs a finite, nonzero "
                      "value", subject="estimate")  # fmt: skip
    difference = abs(peak.value.magnitude) / abs(expected) - 1.0
    within = None
    if limit is not None:
        if not isinstance(limit, Quantity) or not limit.has_dimension(
            str(peak.value.pint.dimensionality)
        ):
            raise _refuse(f"limit must be a quantity of the same kind as the peak {quantity}",
                          subject="limit")  # fmt: skip
        if not limit_source:
            raise _refuse("a limit names its source", subject="limit_source")
        within = abs(peak.value.magnitude) <= limit.to(peak.value.unit).magnitude
    return RegionComparison(
        case=peak.case, region=region, quantity=quantity, imported=peak.value,
        estimate=estimate, estimate_source=estimate_source, difference=difference,
        tolerance=tolerance, agrees=abs(difference) <= tolerance, limit=limit,
        limit_source=limit_source, within_limit=within, source=imported.source,
    )  # fmt: skip


# --- a weld group on imported loads ------------------------------------------------------


class ImportedWeldCase(StatableModel):
    """One imported case on a fillet-weld group: the load it put there and the verdict.

    ``shear_n`` is the in-plane force on the weld, ``twist_nmm`` its moment about the weld
    line's centroid, and ``eccentricity_mm`` their ratio, the offset the elastic method
    takes. ``evaluated`` is false, with ``note`` saying why, for a case the elastic method
    cannot take: unbalanced, pulling the weld out of its plane, bending it about an
    in-plane axis, or twisting it with no shear to set a direction.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    case: Named
    evaluated: bool
    note: str = Field(default="", max_length=400)
    shear_n: float
    twist_nmm: float
    out_of_plane_n: float
    out_of_plane_nmm: float
    eccentricity_mm: float | None = None
    peak_stress_mpa: float | None = None
    ratio: float | None = None


class ImportedWeldResult(StatableModel):
    """A fillet-weld group screened case by case on loads read back from a solver."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    interface: Named
    source: ResultSource
    allowable_mpa: float
    allowable_source: Named
    cases: tuple[ImportedWeldCase, ...]
    governing_case: str | None
    governing_ratio: float | None
    not_evaluated: tuple[str, ...] = ()

    @property
    def passes(self) -> bool | None:
        """Whether every evaluated case is within the allowable; None when none was."""
        return None if self.governing_ratio is None else self.governing_ratio <= 1.0

    def __str__(self) -> str:
        if self.governing_case is None:
            head = f"{self.interface}: no case evaluated"
        else:
            worst = next(c for c in self.cases if c.case == self.governing_case)
            verdict = "within" if self.passes else "PAST"
            head = (f"{self.interface}: case {self.governing_case} governs at "
                    f"{worst.peak_stress_mpa:.4g} MPa on the throat, {verdict} the "
                    f"{self.allowable_mpa:.4g} MPa allowable "
                    f"({self.allowable_source})")  # fmt: skip
        skipped = ", ".join(self.not_evaluated)
        skipped = f"; not evaluated: {skipped}" if skipped else ""
        return f"{head}{skipped}; loads from {self.source}"


def weld_group_on_import(
    segments: Sequence[tuple[tuple[Quantity, Quantity], tuple[Quantity, Quantity]]],
    imported: InterfaceImport,
    interface: str,
    *,
    coordinate_system: str,
    leg_size: Quantity,
    allowable: Quantity,
    allowable_source: str,
) -> ImportedWeldResult:
    """Each imported case's load at ``interface``, on a fillet-weld group by the elastic
    method (:func:`~anvilate.analysis.eccentric_weld_group_peak_stress`).

    The weld lines lie in the x-y plane of ``coordinate_system``, which must be the one
    the import declared. The weld carries the opposite of the force on the free body. Its
    in-plane force and its twist about the weld line's own centroid become the elastic
    method's load and eccentricity, with the segments turned so the load lies along +y:
    the method is stated for that direction, and turning the geometry rather than the
    load keeps it exact. A case the method cannot take is reported not evaluated, with
    the reason: an unbalanced free body, a force or moment out of the weld's plane beyond
    the import's tolerance, or a twist with no shear.
    """
    from .analysis.weld import eccentric_weld_group_peak_stress

    if not isinstance(imported, InterfaceImport):
        raise _refuse("imported must be an InterfaceImport from read_interface_forces",
                      subject="imported")  # fmt: skip
    if coordinate_system != imported.source.coordinate_system:
        raise _refuse(f"the weld group is in {coordinate_system!r} and the loads in "
                      f"{imported.source.coordinate_system!r}; nothing here rotates a load "
                      "between them", subject="coordinate_system")  # fmt: skip
    for quantity, name in ((leg_size, "leg_size"), (allowable, "allowable")):
        if not isinstance(quantity, Quantity):
            raise _refuse(f"{name} must be a quantity", subject=name)
    if not allowable.has_dimension("[pressure]") or not allowable.magnitude > 0:
        raise _refuse(f"allowable is a positive stress; got {allowable}", subject="allowable")
    if not isinstance(allowable_source, str) or not allowable_source.strip():
        raise _refuse("allowable_source names where the allowable comes from",
                      subject="allowable_source")  # fmt: skip
    lines = _segments_mm(segments)
    loads = imported.at(interface)
    balance = {b.case: b for b in imported.balance}
    total = sum(math.dist(a, b) for a, b in lines)
    centre = [sum(math.dist(a, b) * (a[i] + b[i]) / 2 for a, b in lines) / total
              for i in range(2)] + [0.0]  # fmt: skip
    allow = allowable.to("MPa").magnitude
    cases = []
    for load in loads:
        centre[2] = load.about_mm[2]
        force = [-v for v in load.force_n]
        moment = [-v for v in load.moment_nmm]
        moment = [m + a for m, a in zip(moment, _arm(list(load.about_mm), centre, force),
                                        strict=True)]  # fmt: skip
        shear = math.hypot(force[0], force[1])
        said = balance[load.case]
        common: dict[str, Any] = {
            "case": load.case, "shear_n": shear, "twist_nmm": moment[2],
            "out_of_plane_n": abs(force[2]),
            "out_of_plane_nmm": math.hypot(moment[0], moment[1]),
        }  # fmt: skip
        reason = ""
        if not said.balanced:
            reason = f"its free body leaves {said.residual_force_n:.4g} N unbalanced"
        elif abs(force[2]) > said.tolerance * said.largest_force_n:
            reason = (f"it pulls {abs(force[2]):.4g} N out of the weld's plane, which the "
                      "elastic in-plane method does not take")  # fmt: skip
        elif common["out_of_plane_nmm"] > said.tolerance * said.largest_moment_nmm:
            reason = (f"it bends the weld {common['out_of_plane_nmm']:.4g} N*mm about an "
                      "in-plane axis, which the elastic in-plane method does not take")  # fmt: skip
        elif shear <= said.tolerance * said.largest_force_n:
            reason = "it twists the weld with no shear to set the load's direction"
        if reason:
            cases.append(ImportedWeldCase(evaluated=False, note=reason, **common))
            continue
        # Turn the geometry so the load lies along +y; the twist and its arm do not change.
        angle = math.atan2(force[0], force[1])
        turned = tuple(tuple(_turn(p, centre, angle) for p in line) for line in lines)
        eccentricity = moment[2] / shear
        peak = eccentric_weld_group_peak_stress(
            segments=turned, load=Quantity(magnitude=shear, unit="N"),
            eccentricity=Quantity(magnitude=eccentricity, unit="mm"), leg_size=leg_size,
        ).to("MPa").magnitude  # fmt: skip
        cases.append(ImportedWeldCase(evaluated=True, eccentricity_mm=eccentricity,
                                      peak_stress_mpa=peak, ratio=peak / allow,
                                      **common))  # fmt: skip
    evaluated = [c for c in cases if c.evaluated]
    top = max(evaluated, key=lambda c: c.ratio or 0.0) if evaluated else None
    return ImportedWeldResult(
        interface=interface, source=imported.source, allowable_mpa=allow,
        allowable_source=allowable_source, cases=tuple(cases),
        governing_case=top.case if top else None,
        governing_ratio=top.ratio if top else None,
        not_evaluated=tuple(c.case for c in cases if not c.evaluated),
    )  # fmt: skip


def _segments_mm(segments: Any) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    if isinstance(segments, (str, bytes)) or not isinstance(segments, Sequence) or not segments:
        raise _refuse("segments lists the weld lines, each ((x1, y1), (x2, y2))",
                      subject="segments")  # fmt: skip
    lines = []
    for index, segment in enumerate(segments):
        try:
            (x1, y1), (x2, y2) = segment
            a = (x1.to("mm").magnitude, y1.to("mm").magnitude)
            b = (x2.to("mm").magnitude, y2.to("mm").magnitude)
        except (TypeError, ValueError, AttributeError) as failure:
            raise _refuse(f"segments[{index}] is not ((x1, y1), (x2, y2)) in lengths",
                          subject="segments") from failure  # fmt: skip
        if math.dist(a, b) <= 0:
            raise _refuse(f"segments[{index}] has no length", subject="segments")
        lines.append((a, b))
    return lines


def _turn(
    point: tuple[float, float], centre: list[float], angle: float
) -> tuple[Quantity, Quantity]:
    """``point`` turned by ``angle`` about ``centre``: the turn that carries the load's
    direction onto +y (a load along +x turns a quarter counter-clockwise)."""
    x, y = point[0] - centre[0], point[1] - centre[1]
    c, s = math.cos(angle), math.sin(angle)
    return (Quantity(magnitude=centre[0] + c * x - s * y, unit="mm"),
            Quantity(magnitude=centre[1] + s * x + c * y, unit="mm"))  # fmt: skip


# --- a lifting lug on imported loads -----------------------------------------------------


class ImportedLugCase(StatableModel):
    """One imported case on a lifting lug: the pull along its axis, what lies across it,
    and the lug's card under that pull. ``card`` is absent, with ``note`` saying why, for a
    case the axial screen cannot take."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case: Named
    evaluated: bool
    note: str = Field(default="", max_length=400)
    axial_n: float
    transverse_n: float
    card: Scorecard | None = None


class ImportedLugResult(StatableModel):
    """A lifting lug screened case by case on loads read back from a solver.

    ``governing_case`` is the evaluated case whose card's governing check has the lowest
    safety factor; ``not_evaluated`` names the cases the axial screen could not take.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    lug: Named
    interface: Named
    source: ResultSource
    cases: tuple[ImportedLugCase, ...]
    governing_case: str | None
    governing_factor: float | None
    not_evaluated: tuple[str, ...] = ()

    def __str__(self) -> str:
        if self.governing_case is None:
            head = f"{self.lug} at {self.interface}: no case evaluated"
        else:
            worst = next(c for c in self.cases if c.case == self.governing_case)
            check = worst.card.governing() if worst.card is not None else None
            named = f", {check.name}" if check is not None else ""
            head = (f"{self.lug} at {self.interface}: case {self.governing_case} governs"
                    f"{named} at a safety factor of {self.governing_factor:.3g}")  # fmt: skip
        skipped = ", ".join(self.not_evaluated)
        skipped = f"; not evaluated: {skipped}" if skipped else ""
        return f"{head}{skipped}; loads from {self.source}"


def lug_on_import(
    lug: Any,
    imported: InterfaceImport,
    interface: str,
    *,
    coordinate_system: str,
    axis: tuple[float, float, float],
    required_safety_factor: float,
) -> ImportedLugResult:
    """Each imported case's load at ``interface`` on a lifting lug, by
    :func:`~anvilate.packs.structural.screen_lifting_lug` (ASME BTH-1 net tension and pin
    bearing).

    The free body is the part that carries the lug, so the force read at its interface is
    the pin's force on the lug. ``axis`` is the lug's outward axis, from its base toward
    the pin, in ``coordinate_system``, which must be the import's; the lug is screened on
    the pull along it. The screen is axial: a case with a component across the axis beyond
    the import's tolerance (an oblique pull, which a lug's own oblique interaction answers
    and this screen does not), or that pushes the lug rather than pulls it, is reported
    not evaluated, with the reason. Each case's lug is built anew from the declaration with
    the case's load, so the lug's own rules run on it.
    """
    from .packs.structural import LiftingLug, screen_lifting_lug

    if not isinstance(lug, LiftingLug):
        raise _refuse("lug must be a LiftingLug", subject="lug")
    if not isinstance(imported, InterfaceImport):
        raise _refuse("imported must be an InterfaceImport from read_interface_forces",
                      subject="imported")  # fmt: skip
    if coordinate_system != imported.source.coordinate_system:
        raise _refuse(f"the lug is in {coordinate_system!r} and the loads in "
                      f"{imported.source.coordinate_system!r}; nothing here rotates a load "
                      "between them", subject="coordinate_system")  # fmt: skip
    unit = _direction(axis)
    balance = {b.case: b for b in imported.balance}
    declared = lug.model_dump()
    cases = []
    for load in imported.at(interface):
        force = load.force_n
        axial = sum(f * u for f, u in zip(force, unit, strict=True))
        across = math.sqrt(max(0.0, sum(f * f for f in force) - axial * axial))
        said = balance[load.case]
        reason = ""
        if not said.balanced:
            reason = f"its free body leaves {said.residual_force_n:.4g} N unbalanced"
        elif across > said.tolerance * said.largest_force_n:
            reason = (f"it pulls {across:.4g} N across the lug's axis, an oblique load the "
                      "axial screen does not take")  # fmt: skip
        elif axial <= 0:
            reason = "it pushes the lug along its axis rather than pulling it"
        if reason:
            cases.append(ImportedLugCase(case=load.case, evaluated=False, note=reason,
                                         axial_n=axial, transverse_n=across))  # fmt: skip
            continue
        pulled = LiftingLug(**(declared | {"load": Quantity(magnitude=axial, unit="N")}))
        card = screen_lifting_lug(pulled, required_safety_factor=required_safety_factor)
        cases.append(ImportedLugCase(case=load.case, evaluated=True, axial_n=axial,
                                     transverse_n=across, card=card))  # fmt: skip
    factors = [(c, _least_factor(c.card)) for c in cases if c.card is not None]
    factors = [(c, f) for c, f in factors if f is not None]
    top = min(factors, key=lambda pair: pair[1]) if factors else None
    return ImportedLugResult(
        lug=lug.name, interface=interface, source=imported.source, cases=tuple(cases),
        governing_case=top[0].case if top else None,
        governing_factor=top[1] if top else None,
        not_evaluated=tuple(c.case for c in cases if not c.evaluated),
    )  # fmt: skip


def _least_factor(card: Scorecard | None) -> float | None:
    found = [e.safety_factor for e in card.entries if e.safety_factor is not None] if card else []
    return min(found) if found else None


# --- a rolling bearing on imported loads -------------------------------------------------


class ImportedBearingCase(StatableModel):
    """One imported case on a rolling bearing: its radial and axial load, and its card.
    ``card`` is absent, with ``note`` saying why, for a case the bearing screen cannot take."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case: Named
    evaluated: bool
    note: str = Field(default="", max_length=400)
    radial_n: float
    axial_n: float
    moment_nmm: float
    card: Scorecard | None = None


class ImportedBearingResult(StatableModel):
    """A rolling bearing screened case by case on loads read back from a solver.

    ``governing_case`` is the evaluated case whose card holds the lowest safety factor,
    rating life or static capacity.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    interface: Named
    source: ResultSource
    cases: tuple[ImportedBearingCase, ...]
    governing_case: str | None
    governing_factor: float | None
    not_evaluated: tuple[str, ...] = ()

    def __str__(self) -> str:
        if self.governing_case is None:
            head = f"bearing at {self.interface}: no case evaluated"
        else:
            worst = next(c for c in self.cases if c.case == self.governing_case)
            check = worst.card.governing() if worst.card is not None else None
            named = f", {check.name}" if check is not None else ""
            head = (f"bearing at {self.interface}: case {self.governing_case} governs{named} "
                    f"at a safety factor of {self.governing_factor:.3g}, on "
                    f"{worst.radial_n:.4g} N radial and {worst.axial_n:.4g} N axial")  # fmt: skip
        skipped = ", ".join(self.not_evaluated)
        skipped = f"; not evaluated: {skipped}" if skipped else ""
        return f"{head}{skipped}; loads from {self.source}"


def bearing_on_import(
    unit: Any,
    imported: InterfaceImport,
    interface: str,
    *,
    coordinate_system: str,
    axis: tuple[float, float, float],
    required_safety_factor: float = 1.0,
) -> ImportedBearingResult:
    """Each imported case's load at ``interface`` on a rolling bearing, by
    :func:`~anvilate.packs.machinery.screen_rolling_bearing` (L10 rating life and static
    capacity).

    The force at the bearing's interface splits on its shaft ``axis``, in
    ``coordinate_system``, which must be the import's: the component along the axis is
    the axial load and the rest the radial, both as magnitudes. A single rolling bearing
    carries no moment, so a case with one at the bearing beyond the import's tolerance is
    reported not evaluated, as is a case whose free body did not balance. Each case's
    bearing is built anew from the declaration with the case's loads, so its own rules run
    on them.
    """
    from .packs.machinery import RollingBearing, screen_rolling_bearing

    if not isinstance(unit, RollingBearing):
        raise _refuse("unit must be a RollingBearing", subject="unit")
    if not isinstance(imported, InterfaceImport):
        raise _refuse("imported must be an InterfaceImport from read_interface_forces",
                      subject="imported")  # fmt: skip
    if coordinate_system != imported.source.coordinate_system:
        raise _refuse(f"the bearing is in {coordinate_system!r} and the loads in "
                      f"{imported.source.coordinate_system!r}; nothing here rotates a load "
                      "between them", subject="coordinate_system")  # fmt: skip
    direction = _direction(axis)
    balance = {b.case: b for b in imported.balance}
    declared = {name: getattr(unit, name) for name in type(unit).model_fields}
    cases = []
    for load in imported.at(interface):
        force = load.force_n
        along = sum(f * u for f, u in zip(force, direction, strict=True))
        radial = math.sqrt(max(0.0, sum(f * f for f in force) - along * along))
        moment = math.hypot(*load.moment_nmm)
        said = balance[load.case]
        common: dict[str, Any] = {"case": load.case, "radial_n": radial, "axial_n": abs(along),
                                  "moment_nmm": moment}  # fmt: skip
        reason = ""
        if not said.balanced:
            reason = f"its free body leaves {said.residual_force_n:.4g} N unbalanced"
        elif moment > said.tolerance * said.largest_moment_nmm:
            reason = (f"it puts {moment:.4g} N*mm of moment on the bearing, which a single "
                      "rolling bearing does not carry")  # fmt: skip
        if reason:
            cases.append(ImportedBearingCase(evaluated=False, note=reason, **common))
            continue
        loaded = RollingBearing(**(declared | {"radial_load": Quantity(magnitude=radial, unit="N"),
                                               "axial_load": Quantity(magnitude=abs(along),
                                                                      unit="N")}))  # fmt: skip
        card = screen_rolling_bearing(loaded, required_safety_factor=required_safety_factor)
        cases.append(ImportedBearingCase(evaluated=True, card=card, **common))
    factors = [(c, _least_factor(c.card)) for c in cases if c.card is not None]
    factors = [(c, f) for c, f in factors if f is not None]
    top = min(factors, key=lambda pair: pair[1]) if factors else None
    return ImportedBearingResult(
        interface=interface, source=imported.source, cases=tuple(cases),
        governing_case=top[0].case if top else None,
        governing_factor=top[1] if top else None,
        not_evaluated=tuple(c.case for c in cases if not c.evaluated),
    )  # fmt: skip


def _direction(axis: Any) -> list[float]:
    """``axis`` as a unit vector, or a refusal naming it."""
    try:
        components = [float(c) for c in axis]
        length = math.sqrt(sum(c * c for c in components))
        unit = [c / length for c in components]
    except (TypeError, ValueError, ZeroDivisionError) as failure:
        raise _refuse(f"axis is a direction of three components; got {axis!r}",
                      subject="axis") from failure  # fmt: skip
    if len(unit) != 3 or not all(math.isfinite(c) for c in unit):
        raise _refuse(f"axis is a direction of three components; got {axis!r}", subject="axis")
    return unit
