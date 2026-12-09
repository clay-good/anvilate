"""3MF export: a closed triangle mesh as the ISO/IEC 25422 file a printer reads.

3MF (the 3D Manufacturing Format, published as ISO/IEC 25422:2025) is an OPC package: a zip
holding a content-types part, a relationships part and one XML model, whose ``<mesh>`` lists
vertices and the triangles between them. This writer produces exactly that core, in
millimetres, and nothing from the extensions.

Three positions, each of them a refusal or a record:

* **Only a closed, consistently oriented mesh is written.** The core specification requires a
  mesh object to be manifold, and a slicer given one that is not guesses what is inside. Each
  edge must be used by exactly two triangles, once in each direction; an open edge, a
  T-junction or a flipped triangle is refused naming the first one found, rather than written
  and left for the printer to interpret.
* **The file says what it is.** The standard, the writer and its version are written into
  the model's metadata, beside the export watermark every artifact here carries, so the claim
  travels with the file rather than with the email it was attached to.
* **The same mesh gives the same bytes.** Member order, zip timestamps and number spelling are
  fixed, so a file's digest in an evidence bundle identifies its content.

The writer is this module, and its tests read every file back with lib3mf, the 3MF
Consortium's reference implementation. That is the spec's "equivalent validated writer".
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence
from math import isfinite
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from .. import __version__
from ..refusal import RefusalError, Remedy
from .gate import ExportAuthorization

_MESH_SOURCE = "the part's tessellated CAD model (vertices and triangles in mm)"
_PART_MARK_SOURCE = "the part number on the part's drawing"
_EXPORT_GATE_SOURCE = "the authorization authorize_export issued for this part's scorecard"


class _ThreemfInputError(RefusalError, ValueError):
    """A 3MF export input that cannot be used without correction."""


def _threemf_refusal(message: str, *, subject: str, source: str) -> _ThreemfInputError:
    return _ThreemfInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


__all__ = ["render_plate_3mf", "THREEMF_STANDARD", "render_mesh_3mf"]

#: The standard a 3MF file from this module claims, as 3mf.io and ISO's catalogue name it.
THREEMF_STANDARD = "ISO/IEC 25422:2025"

_CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
_ANVILATE = "urn:anvilate:3mf"
_MODEL_PART = "3D/3dmodel.model"
# A fixed timestamp for every zip member, so identical content is identical bytes. 1980 is
# the earliest date a zip header can hold.
_EPOCH = (1980, 1, 1, 0, 0, 0)

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="model" '
    'ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
    "</Types>\n"
)
_RELATIONSHIPS = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    f'<Relationship Target="/{_MODEL_PART}" Id="rel0" '
    'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
    "</Relationships>\n"
)


def _number(value: float) -> str:
    """The shortest spelling that reads back as the same float, and never ``-0``."""
    return repr(float(value) + 0.0)


def _closed_and_oriented(triangles: Sequence[tuple[int, int, int]]) -> None:
    """Refuse a mesh whose edges are not each used once in each direction."""
    directed: dict[tuple[int, int], int] = {}
    for index, (a, b, c) in enumerate(triangles):
        for edge in ((a, b), (b, c), (c, a)):
            if edge in directed:
                raise _threemf_refusal(
                    f"triangles {directed[edge]} and {index} both run edge {edge[0]}->"
                    f"{edge[1]} the same way, so one of them faces inward or the surface "
                    "folds; a 3MF mesh has to be consistently oriented",
                    subject="triangles",
                    source=_MESH_SOURCE,
                )
            directed[edge] = index
    for (a, b), index in directed.items():
        if (b, a) not in directed:
            raise _threemf_refusal(
                f"edge {a}-{b} of triangle {index} has no triangle on its other side, so the "
                "mesh is open there; a 3MF mesh has to be closed for a printer to know what "
                "is inside it",
                subject="triangles",
                source=_MESH_SOURCE,
            )


def render_mesh_3mf(
    *,
    vertices: Sequence[tuple[float, float, float]],
    triangles: Sequence[tuple[int, int, int]],
    name: str,
    authorization: ExportAuthorization,
) -> bytes:
    """A closed triangle mesh, in millimetres, as the bytes of a 3MF file.

    ``vertices`` are (x, y, z) in millimetres. ``triangles`` index into them, counter-clockwise
    seen from outside, which is the 3MF core's orientation rule. ``name`` labels the object.
    ``authorization`` comes from :func:`~anvilate.export.gate.authorize_export` and is
    written into the model metadata with the standard and the writer. Refuses, with a
    ``ValueError`` naming the first fault, a mesh that is empty, has a non-finite coordinate,
    references a vertex that does not exist, has a degenerate triangle, or is not closed and
    consistently oriented.
    """
    if not isinstance(authorization, ExportAuthorization):
        raise _threemf_refusal(
            f"authorization must be an ExportAuthorization; got {authorization!r}",
            subject="authorization",
            source=_EXPORT_GATE_SOURCE,
        )
    if not isinstance(name, str) or not name.strip():
        raise _threemf_refusal(
            "name must label the object; got an empty name",
            subject="name",
            source=_PART_MARK_SOURCE,
        )
    points, faces = _checked_mesh(vertices, triangles)
    return _package([(name.strip(), points, faces, 1)], authorization=authorization)


def _checked_mesh(
    vertices: Sequence[tuple[float, float, float]],
    triangles: Sequence[tuple[int, int, int]],
    subject: str = "vertices and triangles",
) -> tuple[list[Any], list[Any]]:
    """The mesh as lists, refused with the first fault that would stop a printer."""
    points = [tuple(vertex) for vertex in vertices]
    faces = [tuple(triangle) for triangle in triangles]
    if len(points) < 4 or len(faces) < 4:
        raise _threemf_refusal(
            f"a closed mesh needs at least 4 vertices and 4 triangles; got {len(points)} "
            f"and {len(faces)}",
            subject=subject,
            source=_MESH_SOURCE,
        )
    for index, point in enumerate(points):
        if len(point) != 3 or not all(
            isinstance(c, int | float) and not isinstance(c, bool) and isfinite(c) for c in point
        ):
            raise _threemf_refusal(
                f"vertex {index} must be three finite numbers in mm; got {point}",
                subject=subject,
                source=_MESH_SOURCE,
            )
    for index, face in enumerate(faces):
        if len(face) != 3 or not all(
            isinstance(v, int) and not isinstance(v, bool) and 0 <= v < len(points) for v in face
        ):
            raise _threemf_refusal(
                f"triangle {index} must name three of the {len(points)} vertices; got {face}",
                subject=subject,
                source=_MESH_SOURCE,
            )
        if len(set(face)) != 3:
            raise _threemf_refusal(
                f"triangle {index} repeats a vertex {face}, so it has no area",
                subject=subject,
                source=_MESH_SOURCE,
            )
    _closed_and_oriented(faces)  # type: ignore[arg-type]
    return points, faces


def render_plate_3mf(
    *,
    objects: Sequence[tuple[str, Sequence[Any], Sequence[Any], int]],
    authorization: ExportAuthorization,
    gap_mm: float = 5.0,
) -> bytes:
    """Several parts on one 3MF plate: one object per part, placed as many times as its count.

    ``objects`` are (name, vertices, triangles, quantity), each mesh held to the same rules
    as :func:`render_mesh_3mf`. The copies are set out side by side along x, ``gap_mm``
    apart, so a slicer opens the plate with nothing overlapping.
    """
    if not isinstance(authorization, ExportAuthorization):
        raise _threemf_refusal(
            f"authorization must be an ExportAuthorization; got {authorization!r}",
            subject="authorization",
            source=_EXPORT_GATE_SOURCE,
        )
    if not objects:
        raise _threemf_refusal("a plate holds at least one part", subject="objects",
                               source=_MESH_SOURCE)  # fmt: skip
    meshes = []
    for name, vertices, triangles, quantity in objects:
        if not isinstance(name, str) or not name.strip():
            raise _threemf_refusal("each object's name must label it", subject="objects",
                                   source=_PART_MARK_SOURCE)  # fmt: skip
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
            raise _threemf_refusal(f"{name} is placed {quantity!r} times; a part on a plate is "
                                   "placed at least once", subject="objects",
                                   source=_PART_MARK_SOURCE)  # fmt: skip
        # The plate takes `objects`, and each mesh came out of one of its tuples.
        points, faces = _checked_mesh(vertices, triangles, "objects")
        meshes.append((name.strip(), points, faces, quantity))
    return _package(meshes, authorization=authorization, gap_mm=gap_mm)


def _package(
    meshes: Sequence[tuple[str, list[Any], list[Any], int]],
    *,
    authorization: ExportAuthorization,
    gap_mm: float = 5.0,
) -> bytes:
    writer = f"anvilate {__version__} (anvilate.export.threemf)"
    metadata = [
        ("Application", writer),
        ("anvilate:standard", THREEMF_STANDARD),
        ("anvilate:writer", writer),
        *((f"anvilate:{key}", value) for key, value in authorization.metadata()),
    ]
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<model unit="millimeter" xml:lang="en-US" xmlns="{_CORE}" xmlns:anvilate="{_ANVILATE}">',
        *(f"<metadata name={quoteattr(key)}>{escape(value)}</metadata>" for key, value in metadata),
        "<resources>",
    ]
    items: list[str] = []
    cursor = 0.0
    for index, (name, points, faces, quantity) in enumerate(meshes, start=1):
        lines += [
            f'<object id="{index}" type="model" name={quoteattr(name)}>',
            "<mesh>",
            "<vertices>",
            *(f'<vertex x="{_number(x)}" y="{_number(y)}" z="{_number(z)}"/>'
              for x, y, z in points),
            "</vertices>",
            "<triangles>",
            *(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in faces),
            "</triangles>",
            "</mesh>",
            "</object>",
        ]  # fmt: skip
        if len(meshes) == 1 and quantity == 1:
            items.append(f'<item objectid="{index}"/>')
            continue
        low = min(x for x, _y, _z in points)
        width = max(x for x, _y, _z in points) - low
        for _copy in range(quantity):
            shift = cursor - low
            items.append(f'<item objectid="{index}" transform="1 0 0 0 1 0 0 0 1 '
                         f'{_number(shift)} 0 0"/>')  # fmt: skip
            cursor += width + gap_mm
    lines += ["</resources>", "<build>", *items, "</build>", "</model>"]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        for part, text in (
            ("[Content_Types].xml", _CONTENT_TYPES),
            ("_rels/.rels", _RELATIONSHIPS),
            (_MODEL_PART, "\n".join(lines) + "\n"),
        ):
            member = zipfile.ZipInfo(part, date_time=_EPOCH)
            member.compress_type = zipfile.ZIP_DEFLATED
            member.external_attr = 0o644 << 16
            package.writestr(member, text.encode("utf-8"))
    return buffer.getvalue()
