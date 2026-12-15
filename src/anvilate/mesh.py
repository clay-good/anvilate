"""What a tagged face is, after a mesher has been through it.

A load or a support in the FEA tier lands on a face the spec NAMED — ``top``, ``east``,
the face a bolt pattern opens on. The name is the one thing that does not survive the
trip. Anvilate writes STEP, a mesher reads it, and whether a face's name comes through is
unconfirmed at best: Gmsh's maintainer called carrying STEP names "still a little bit
tricky", and after a boolean ``fragment`` it is not clear which face is even which.

So the name is not what is carried across. The SHAPE is. :func:`face_signatures` records,
when the solid is built, what each tagged face *is*: how much area it has, the point it is
centred on, and — where it is flat — the direction it faces. :func:`match_face_signatures`
puts those against the faces that came back.

**The match is verified, never assumed.** A tag that matches nothing, a tag that matches
more than one face, and a face that two tags both claim are each refused by name rather
than resolved by picking. A load applied to the wrong face is not a wrong number a reader
can argue with; it is a different problem solved correctly, and nothing downstream would
say so.

The centroid is the area centroid (``CenterOf.MASS``) and not the parametric centre. On a
cylinder the two are not the same point — the parametric centre of a shaft's outside
surface sits ON the surface, a radius off the axis — and a parametric point is an artefact
of how the face happens to be parameterised, which is exactly what a round trip is free to
change. For the same reason a curved face records no normal: it does not have one, and the
normal at its parametric centre would be recording the artefact again.

:func:`mesh_solid` is the other side of that trip. It hands the solid to Netgen
(``netgen-mesher``, LGPL-2.1, the ``mesh`` extra) as BREP rather than STEP, because BREP is
OCCT's own format and the faces Netgen reads back are the faces that were written: the
areas and centroids come back identical, where STEP's translation is free to move them.
The tags are then found again by :func:`match_face_signatures` and nothing else, sized and
named on the faces they matched, and the solid is meshed into second-order tetrahedra.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import ConfigDict, Field, model_validator

from ._models import EMPTY_MAP, FrozenMap, Named, StatableModel, each_one
from .refusal import CapabilityUnavailable, RefusalError, Remedy

__all__ = [
    "FaceSignature",
    "SignatureMatch",
    "SolidMesh",
    "TET10_EDGES",
    "TRI6_EDGES",
    "face_signatures",
    "join_meshes",
    "match_face_signatures",
    "mesh_solid",
    "ROUND_TRIP_AREA_TOLERANCE",
    "ROUND_TRIP_DISTANCE_TOLERANCE_MM",
    "ROUND_TRIP_RELATIVE_DISTANCE",
    "NETGEN_AREA_TOLERANCE",
    "MESH_ELEMENT_LIMIT",
]

#: How far a face may move and still be the same face. These are the width of floating-point
#: noise through a STEP write and read, not a physical tolerance: a mesher that moves a
#: centroid further than this has not re-read the face, it has changed it, and a match that
#: refuses is the right answer. The value a particular mesher needs is that mesher's to
#: state, which is why both are parameters. Netgen is wired in and measured: a solid written
#: as BREP comes back with every area and centroid identical to the bit, so these defaults
#: are its round trip with margin, not a guess at one.
ROUND_TRIP_AREA_TOLERANCE = 1e-6
ROUND_TRIP_DISTANCE_TOLERANCE_MM = 1e-6
#: Netgen's own allowance for a face whose mass properties are integrated rather than
#: exact. Measured 2026-12-14 on the NAFEMS LE1 ring, two extruded ellipses in a part 3.25 m
#: across, written as BREP and read back: the outer face's centroid moved 2.4e-5 mm and its
#: area 3e-9 of itself, the inner face's 1.2e-3 mm and 7.7e-7, because two OCCT builds
#: integrate a spline surface to slightly different sums. Analytic faces (planes, cylinders)
#: still come back to the bit. So :func:`mesh_solid` allows a centroid to move this
#: fraction of the part's largest extent, and an area :data:`NETGEN_AREA_TOLERANCE` of
#: itself: the drift with margin, and still far below any gap between two real faces.
ROUND_TRIP_RELATIVE_DISTANCE = 1e-6
NETGEN_AREA_TOLERANCE = 1e-5
#: The most tetrahedra :func:`mesh_solid` will mesh unless told otherwise, as its estimate
#: counts them; the estimate runs high, so the real ceiling is nearer 400,000 to 650,000. The
#: shaft's 446,556 took ten seconds here, which is already past what a screen waits for.
MESH_ELEMENT_LIMIT = 1_000_000

_SOURCE = "the tagged faces of the built solid"


class _MeshInputError(RefusalError, ValueError):
    """A signature or a match that cannot be used as stated."""


def _refuse(message: str, *, subject: str) -> _MeshInputError:
    return _MeshInputError(
        message, remedies=(Remedy(action="correct", subject=subject, source=_SOURCE),)
    )


class FaceSignature(StatableModel):
    """One tagged face, as the shape that identifies it rather than the name it had."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tag: Named
    area_mm2: float = Field(gt=0, allow_inf_nan=False)
    centroid_mm: tuple[float, float, float]
    # Flat faces only. A curved face has no single normal; see this module's docstring.
    normal: tuple[float, float, float] | None = None

    @model_validator(mode="after")
    def _real(self) -> FaceSignature:
        for value in self.centroid_mm:
            if not math.isfinite(value):
                raise _refuse(f"face '{self.tag}' has a centroid at {self.centroid_mm}; "
                              "a centroid is three finite millimetres",
                              subject="centroid_mm")  # fmt: skip
        if self.normal is not None:
            length = math.sqrt(sum(c * c for c in self.normal))
            if not math.isfinite(length) or not math.isclose(length, 1.0, rel_tol=1e-6):
                raise _refuse(f"face '{self.tag}' states a normal of {self.normal}, whose "
                              f"length is {length:.6g}; a normal is a unit direction",
                              subject="normal")  # fmt: skip
        return self

    def __str__(self) -> str:
        where = ", ".join(f"{c:.4g}" for c in self.centroid_mm)
        facing = "" if self.normal is None else (
            " facing " + ", ".join(f"{c:.3g}" for c in self.normal))  # fmt: skip
        return f"{self.tag}: {self.area_mm2:.6g} mm² centred at ({where}) mm{facing}"


class SignatureMatch(StatableModel):
    """Which face of the imported solid is which tag, and nothing that was guessed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: The index into the imported faces, by the tag it carries: a tag's first face.
    faces: FrozenMap[str, int]
    #: A tag the build recorded on several faces (a top a counterbore steps down, a run of
    #: rounded corners): its faces after the first, each matched on its own.
    also: FrozenMap[str, tuple[int, ...]] = Field(default_factory=lambda: EMPTY_MAP)

    def indices(self, tag: str) -> tuple[int, ...]:
        """Every imported face ``tag`` was matched on, first one first."""
        return (self.faces[tag], *self.also.get(tag, ()))

    def __str__(self) -> str:
        return ", ".join(f"{tag} -> face{'s' if tag in self.also else ''} "
                         f"{', '.join(str(i) for i in self.indices(tag))}"
                         for tag in sorted(self.faces))  # fmt: skip


def face_signatures(faces: Mapping[str, Sequence[Any]]) -> tuple[FaceSignature, ...]:
    """The signature of every tagged face of a built solid, in tag order.

    ``faces`` is the ``faces`` mapping of a :class:`~anvilate.geometry.BuiltGeometry`: the
    kernel's faces under the names the pattern gave them. A tag carrying several faces gets
    a signature each, under the same tag, because each has to be found again on its own.
    """
    from build123d import CenterOf, GeomType

    if not isinstance(faces, Mapping) or not faces:
        raise _refuse("faces is the tagged faces of a built solid, and it has none",
                      subject="faces")  # fmt: skip
    signed: list[FaceSignature] = []
    for tag, tagged in faces.items():
        for face in tagged:
            flat = face.geom_type == GeomType.PLANE
            centre = face.center(CenterOf.MASS)
            normal = None
            if flat:
                direction = face.normal_at(face.center())
                normal = tuple(round(float(c), 12) for c in direction)
            signed.append(FaceSignature(
                tag=tag, area_mm2=float(face.area),
                centroid_mm=tuple(float(c) for c in centre), normal=normal,
            ))  # fmt: skip
    return tuple(signed)


def _same(recorded: FaceSignature, found: FaceSignature, area: float, distance: float) -> bool:
    """Whether two signatures describe one face, within the tolerances given."""
    if not math.isclose(recorded.area_mm2, found.area_mm2, rel_tol=area):
        return False
    apart = math.dist(recorded.centroid_mm, found.centroid_mm)
    if apart > distance:
        return False
    if (recorded.normal is None) != (found.normal is None):
        return False
    if recorded.normal is None or found.normal is None:
        return True
    # Direction, not sign-free: a face's outward normal is which way it faces, and two
    # faces of a plate agree on everything else and differ only in this.
    return math.dist(recorded.normal, found.normal) <= 1e-6 + distance


def match_face_signatures(
    recorded: Sequence[FaceSignature],
    found: Sequence[FaceSignature],
    *,
    area_tolerance: float = ROUND_TRIP_AREA_TOLERANCE,
    distance_tolerance_mm: float = ROUND_TRIP_DISTANCE_TOLERANCE_MM,
) -> SignatureMatch:
    """Which imported face is which tag, refusing anything it cannot say for certain.

    Three refusals, and each of them is a setup failure rather than a result: a tag that
    matches no imported face, a tag that matches more than one, and an imported face that
    two tags both claim. None of them is resolved by choosing, because a load applied to
    the wrong face is a different problem solved correctly and nothing downstream says so.

    ``found`` carries whatever tags the importer had — usually none, and they are not read:
    the whole point is that the name did not come through and the shape did.
    """
    recorded = each_one(recorded, FaceSignature, named="recorded")
    found = each_one(found, FaceSignature, named="found")
    if not recorded:
        raise _refuse("recorded is the signatures taken when the solid was built, and it "
                      "is empty", subject="recorded")  # fmt: skip
    if not found:
        raise _refuse("found is the signatures of the imported faces, and it is empty; a "
                      "mesher that returned no face has not read the solid",
                      subject="found")  # fmt: skip
    if area_tolerance <= 0 or distance_tolerance_mm <= 0:
        raise _refuse(f"the tolerances are positive; got {area_tolerance} and "
                      f"{distance_tolerance_mm} mm", subject="area_tolerance")  # fmt: skip
    matched: dict[str, int] = {}
    also: dict[str, tuple[int, ...]] = {}
    claimed: dict[int, str] = {}
    for signature in recorded:
        hits = [i for i, candidate in enumerate(found)
                if _same(signature, candidate, area_tolerance, distance_tolerance_mm)]  # fmt: skip
        if not hits:
            raise _refuse(f"no imported face matches {signature}; the solid the mesher read "
                          "is not the solid these signatures were taken from, or the "
                          "tolerances are tighter than its round trip",
                          subject="found")  # fmt: skip
        if len(hits) > 1:
            raise _refuse(f"{len(hits)} imported faces match {signature}, at indices "
                          f"{hits}; a tag that names more than one face cannot be applied "
                          "to one of them by choosing", subject="found")  # fmt: skip
        taken = claimed.get(hits[0])
        if taken is not None:
            raise _refuse(f"imported face {hits[0]} is claimed by '{taken}' and by "
                          f"'{signature.tag}'; one face carries one tag",
                          subject="recorded")  # fmt: skip
        if signature.tag in matched:
            also[signature.tag] = (*also.get(signature.tag, ()), hits[0])
        else:
            matched[signature.tag] = hits[0]
        claimed[hits[0]] = signature.tag
    return SignatureMatch(faces=matched, also=also)


#: The midside nodes of a ten-node tetrahedron, as the corner pairs each one bisects, in the
#: order :class:`SolidMesh` stores them after its four corners. The corners are ordered so
#: that ``(c1 - c0) x (c2 - c0) . (c3 - c0)`` is positive. This is the mesh's own layout,
#: held by its tests against the node positions; a solver deck maps it to the solver's.
TET10_EDGES: tuple[tuple[int, int], ...] = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
#: The same for a six-node boundary triangle, whose corners run anticlockwise seen from
#: outside the solid, so the right-hand normal points out of it.
TRI6_EDGES: tuple[tuple[int, int], ...] = ((0, 1), (1, 2), (2, 0))

# Netgen's own layouts, read off its node positions and held by the same tests: its
# tetrahedra are negatively oriented, with the midside nodes in lexicographic pair order,
# and its triangles put each midside node opposite the corner it does not touch.
_NETGEN_TET_EDGES = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
_NETGEN_TRI_EDGES = ((1, 2), (0, 2), (0, 1))


def _layout(corners: tuple[int, ...], ours: tuple[tuple[int, int], ...],
            theirs: tuple[tuple[int, int], ...]) -> list[int]:  # fmt: skip
    """The column order taking Netgen's nodes of one element to ours."""
    mids = [len(corners) + theirs.index(tuple(sorted((corners[a], corners[b]))))
            for a, b in ours]  # fmt: skip
    return [*corners, *mids]


# Swapping two corners turns Netgen's negative orientation positive.
_TET_COLUMNS = _layout((0, 2, 1, 3), TET10_EDGES, _NETGEN_TET_EDGES)
_TRI_COLUMNS = _layout((0, 1, 2), TRI6_EDGES, _NETGEN_TRI_EDGES)


class _MesherUnavailable(CapabilityUnavailable, _MeshInputError):
    """The mesher is not installed. Not a statement about the solid handed to it."""


@dataclass(frozen=True)
class SolidMesh:
    """A built solid as second-order tetrahedra, with its tagged faces still named.

    ``nodes_mm`` is an ``(n, 3)`` array of node positions in millimetres; ``elements`` an
    ``(m, 10)`` array of zero-based node indices, four corners then the midside nodes of
    :data:`TET10_EDGES`; and ``faces`` the boundary triangles of each tag, ``(k, 6)`` the
    same way by :data:`TRI6_EDGES`. A tag's faces are its physical group: what a support or
    a load is applied to. ``match`` says which imported face each tag was found on.
    """

    nodes_mm: Any
    elements: Any
    faces: Mapping[str, Any]
    match: SignatureMatch
    mesher: str
    max_size_mm: float
    sizes_mm: Mapping[str, float] = field(default_factory=dict)
    #: For a mesh :func:`join_meshes` laid down, each part's elements as a half-open range of
    #: element indices, in order; empty for one solid's own mesh.
    parts: Mapping[str, tuple[int, int]] = field(default_factory=dict)

    def __str__(self) -> str:
        sized = "".join(f", {tag} at {size:g} mm" for tag, size in sorted(self.sizes_mm.items()))
        return (f"{len(self.elements)} ten-node tetrahedra on {len(self.nodes_mm)} nodes, "
                f"{self.max_size_mm:g} mm at most{sized}; {len(self.faces)} tagged faces; "
                f"{self.mesher}")  # fmt: skip


def _a_size(value: object, named: str) -> float:
    if (isinstance(value, bool) or not isinstance(value, int | float)
            or not math.isfinite(value) or value <= 0):  # fmt: skip
        raise _refuse(f"{named} is a positive number of millimetres; got {value!r}",
                      subject=named)  # fmt: skip
    return float(value)


def _netgen() -> Any:
    try:
        import netgen
        import netgen.meshing
        import netgen.occ
    except ImportError:
        from .capabilities import install_remedy

        raise _MesherUnavailable(
            f"meshing a solid needs Netgen; {install_remedy('mesh')}",
            remedies=(Remedy(action="add", subject="the mesh extra",
                             source="pyproject.toml [project.optional-dependencies] mesh"),),
        ) from None  # fmt: skip
    return netgen


def _found_signatures(shape: Any, surface: Any) -> tuple[FaceSignature, ...]:
    """Each face Netgen read, signed the way :func:`face_signatures` signs a built one.

    The area and centroid are the kernel's own. Whether the face is flat, and which way it
    faces, are read off its surface mesh: a flat face's triangles share one outward normal,
    and a curved face's do not. A curved face small enough to be one triangle would read as
    flat, and then match nothing a curved face recorded, which refuses rather than guesses.
    """
    import numpy as np

    points = surface.Coordinates()
    triangles = surface.Elements2D().NumPy()
    signed = []
    for number, face in enumerate(shape.faces, start=1):
        corners = triangles["nodes"][triangles["index"] == number][:, :3] - 1
        a, b, c = (points[corners[:, i]] for i in range(3))
        normals = np.cross(b - a, c - a)
        units = normals / np.linalg.norm(normals, axis=1)[:, None]
        normal = None
        if len(units) and np.allclose(units, units[0], rtol=0.0, atol=1e-9):
            total = normals.sum(axis=0)
            normal = tuple(round(float(x), 12) for x in total / np.linalg.norm(total))
        centre = face.center
        signed.append(FaceSignature(tag=f"face {number - 1}", area_mm2=float(face.mass),
                                    centroid_mm=(centre.x, centre.y, centre.z),
                                    normal=normal))  # fmt: skip
    return tuple(signed)


def join_meshes(parts: Mapping[str, SolidMesh]) -> SolidMesh:
    """Several meshed solids as one mesh of an assembly, each part's tags named for it.

    Each part keeps its own nodes, so where two parts meet their faces are not joined: they
    are two surfaces a deck ties together (:func:`anvilate.cae.solid_deck`'s ``ties``).
    Tag ``top`` of part ``lid`` becomes ``lid_top``, so it can name a CalculiX set. Parts
    are laid down in the order given, nodes and elements numbered on from the last, and
    ``parts`` keeps each one's elements, so a deck can give each part its own material.
    """
    import numpy as np

    if not isinstance(parts, Mapping) or len(parts) < 2:
        raise _refuse("parts maps two or more part names to the SolidMesh of each",
                      subject="parts")  # fmt: skip
    nodes, elements, faces, matched, more, sizes, ranges = [], [], {}, {}, {}, {}, {}
    offset = start = 0
    for name, part in parts.items():
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", name)
                or name.upper() in ("NALL", "EALL")):  # fmt: skip
            raise _refuse(f"part name {name!r} is a letter then letters or digits, so each "
                          "tag it prefixes is still a set name", subject="parts")  # fmt: skip
        if not isinstance(part, SolidMesh):
            raise _refuse(f"part {name} is a SolidMesh from mesh_solid; got "
                          f"{type(part).__name__}", subject="parts")  # fmt: skip
        for tag, triangles in part.faces.items():
            faces[f"{name}_{tag}"] = triangles + offset
        matched |= {f"{name}_{tag}": index for tag, index in part.match.faces.items()}
        more |= {f"{name}_{tag}": indices for tag, indices in part.match.also.items()}
        sizes |= {f"{name}_{tag}": size for tag, size in part.sizes_mm.items()}
        nodes.append(part.nodes_mm)
        elements.append(part.elements + offset)
        offset += len(part.nodes_mm)
        ranges[name] = (start, start + len(part.elements))
        start += len(part.elements)
    meshers = sorted({part.mesher for part in parts.values()})
    return SolidMesh(nodes_mm=np.concatenate(nodes), elements=np.concatenate(elements),
                     faces=faces, match=SignatureMatch(faces=matched, also=more),
                     mesher=" and ".join(meshers),
                     max_size_mm=max(part.max_size_mm for part in parts.values()),
                     sizes_mm=sizes, parts=ranges)  # fmt: skip


def mesh_solid(
    built: Any,
    *,
    max_size_mm: float,
    sizes_mm: Mapping[str, float] | None = None,
    max_elements: int = MESH_ELEMENT_LIMIT,
) -> SolidMesh:
    """Mesh a built solid into second-order tetrahedra, its tags kept as physical groups.

    ``built`` is a :class:`~anvilate.geometry.BuiltGeometry`. ``max_size_mm`` is the
    largest element edge anywhere, and ``sizes_mm`` a smaller one on the faces of a tag,
    which is where a load lands or a stress concentrates. Every tag is found again on the
    meshed solid by its shape (:func:`match_face_signatures`), never by its name, and a tag
    that cannot be found once and only once refuses the mesh.

    Midside nodes on a curved face sit on the face, not on the chord between its corners.

    **The size is checked before anything is meshed.** Netgen runs in this process, so a
    size a thousand times too small (a millimetre written where a metre was meant) would
    not fail: it would fill the machine's memory. The element count is estimated as the
    solid's volume over a regular tetrahedron's, plus a layer of the smaller size along
    each sized tag, and a mesh estimated past ``max_elements`` is refused naming the
    estimate. Measured against Netgen on the base plate and the transmission shaft, from
    a size a twentieth of the part down, Netgen meshes 0.39 to 0.65 of the estimate: it
    counts high, so it refuses early rather than late.
    """
    netgen = _netgen()
    import tempfile
    from pathlib import Path

    import numpy as np
    from build123d import export_brep

    largest = _a_size(max_size_mm, "max_size_mm")
    if sizes_mm is not None and not isinstance(sizes_mm, Mapping):
        raise _refuse(f"sizes_mm maps a tag to a size; got {sizes_mm!r}", subject="sizes_mm")
    sizes = {tag: _a_size(size, f"sizes_mm[{tag!r}]") for tag, size in (sizes_mm or {}).items()}
    unknown = sorted(set(sizes) - set(built.faces))
    if unknown:
        raise _refuse(f"sizes_mm names {unknown}, which this solid does not tag; its tags are "
                      f"{sorted(built.faces)}", subject="sizes_mm")  # fmt: skip
    if isinstance(max_elements, bool) or not isinstance(max_elements, int) or max_elements < 1:
        raise _refuse(f"max_elements is a positive whole number; got {max_elements!r}",
                      subject="max_elements")  # fmt: skip
    recorded = face_signatures(built.faces)
    tetrahedron = 1 / (6 * math.sqrt(2))
    estimate = float(built.volume_mm3) / (tetrahedron * largest**3)
    for signature in recorded:
        if signature.tag in sizes:
            local = sizes[signature.tag]
            estimate += signature.area_mm2 * local / (tetrahedron * local**3)
    if estimate > max_elements:
        raise _refuse(f"a mesh of {largest:g} mm"
                      + "".join(f", {t} at {h:g} mm" for t, h in sorted(sizes.items()))
                      + f" is estimated at {estimate:,.0f} tetrahedra, past max_elements "
                      f"({max_elements:,}); a size that small is usually a unit slip. Raise "
                      "max_elements to mesh it on purpose", subject="max_size_mm")  # fmt: skip
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "solid.brep"
        export_brep(built.shape, str(path))
        shape = netgen.occ.OCCGeometry(str(path)).shape
    surface = netgen.occ.OCCGeometry(shape).GenerateMesh(
        maxh=largest, perfstepsend=netgen.meshing.MeshingStep.MESHSURFACE)  # fmt: skip
    box = built.shape.bounding_box().size
    allowed = max(ROUND_TRIP_DISTANCE_TOLERANCE_MM,
                  ROUND_TRIP_RELATIVE_DISTANCE * max(box.X, box.Y, box.Z))  # fmt: skip
    match = match_face_signatures(recorded, _found_signatures(shape, surface),
                                  area_tolerance=NETGEN_AREA_TOLERANCE,
                                  distance_tolerance_mm=allowed)  # fmt: skip
    faces = list(shape.faces)
    for tag in match.faces:
        for index in match.indices(tag):
            faces[index].name = tag
            if tag in sizes:
                faces[index].maxh = sizes[tag]
    mesh = netgen.occ.OCCGeometry(shape).GenerateMesh(maxh=largest)
    mesh.SecondOrder()
    points = np.array(mesh.Coordinates(), dtype=float)
    elements = mesh.Elements3D().NumPy()["nodes"][:, _TET_COLUMNS] - 1
    triangles = mesh.Elements2D().NumPy()
    nodes = triangles["nodes"][:, _TRI_COLUMNS] - 1
    tagged = {tag: nodes[np.isin(triangles["index"], np.add(match.indices(tag), 1))]
              for tag in match.faces}  # fmt: skip
    return SolidMesh(nodes_mm=points, elements=np.ascontiguousarray(elements),
                     faces=tagged, match=match, mesher=f"netgen-mesher {netgen.__version__}",
                     max_size_mm=largest, sizes_mm=sizes)  # fmt: skip
