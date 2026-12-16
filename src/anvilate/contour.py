"""A solved field drawn on its mesh: banded contours on the outside, with the peak marked.

The FEA tier answers with numbers, and a number does not say *where*. This draws one nodal
field (a von Mises stress, a displacement magnitude, a temperature) over the outside of the
:class:`~anvilate.mesh.SolidMesh` it was solved on, in nine bands, with a legend of the
band edges and a ring on the node that carries the peak. It is the same SVG vocabulary
:mod:`anvilate.projection` writes and :mod:`anvilate.raster` reads, so the SVG and the PNG
are one drawing and the text is the same strokes in both.

**The peak is drawn where it can be seen, or the picture says it cannot.** The view is
picked from eight isometric directions, the first from which the peak node lies on a face
turned toward the viewer with nothing nearer in front of it. A peak hidden from all eight
(inside a bore, say) is still ringed and its label says ``HIDDEN IN THIS VIEW``, so the
picture never implies the peak is where the eye lands.

Each outside triangle takes the band of the mean of its three corner values. That is a
picture of the field, not a reading of it: the peak's value is the node's own, printed.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .refusal import RefusalError, Remedy

__all__ = ["BANDS", "ContourError", "ContourPicture", "contour_picture", "outside_triangles"]

#: Nine sequential bands, lowest first (viridis at nine even stops): light toward the peak,
#: so the peak band reads as the brightest and stays distinct from the dark ink of the ring.
BANDS = (
    "#440154",
    "#472d7b",
    "#3b528b",
    "#2c728e",
    "#21918c",
    "#28ae80",
    "#5ec962",
    "#addc30",
    "#fde725",
)

# Eight isometric directions (from the part toward the eye), tried in this order.
_EYES = tuple(
    (sx, sy, sz)
    for sz in (0.8, -0.8)
    for sx, sy in ((1.0, -1.0), (-1.0, -1.0), (-1.0, 1.0), (1.0, 1.0))
)
_RING = "#0f172a"


class ContourError(RefusalError, ValueError):
    """A field that cannot be drawn on the mesh it was given."""


def _refuse(message: str, *, subject: str) -> ContourError:
    return ContourError(
        message,
        remedies=(Remedy(action="correct", subject=subject, source="anvilate.contour"),),
    )


@dataclass(frozen=True)
class ContourPicture:
    """One field drawn: the SVG and PNG bytes, and where its peak is and whether it shows."""

    svg: bytes
    png: bytes
    peak: float
    peak_at_mm: tuple[float, float, float]
    peak_visible: bool
    eye: tuple[float, float, float]

    def __str__(self) -> str:
        x, y, z = self.peak_at_mm
        seen = "" if self.peak_visible else ", hidden from every view tried"
        return f"contour picture, peak {self.peak:.4g} at ({x:.4g}, {y:.4g}, {z:.4g}) mm{seen}"


def outside_triangles(elements: Any, nodes: Any) -> Any:
    """The corner triangles of the tetrahedra's faces no two tetrahedra share, each wound
    so its normal points out of the solid: an ``(k, 3)`` array of node indices."""
    import numpy as np

    corners = np.asarray(elements)[:, :4]
    # Each face with the corner opposite it, so the winding can be set outward.
    faces = np.concatenate([corners[:, [1, 2, 3]], corners[:, [0, 3, 2]],
                            corners[:, [0, 1, 3]], corners[:, [0, 2, 1]]])  # fmt: skip
    opposite = np.concatenate([corners[:, 0], corners[:, 1], corners[:, 2], corners[:, 3]])
    keys = np.sort(faces, axis=1)
    _, first, counts = np.unique(keys, axis=0, return_index=True, return_counts=True)
    once = first[counts == 1]
    faces, opposite = faces[once], opposite[once]
    a, b, c = (nodes[faces[:, k]] for k in range(3))
    normal = np.cross(b - a, c - a)
    inward = np.einsum("ij,ij->i", normal, nodes[opposite] - a) > 0
    faces[inward] = faces[inward][:, [0, 2, 1]]
    return faces


def contour_picture(
    mesh: Any,
    values: Any,
    *,
    quantity: str,
    unit: str,
    name: str,
    width_px: int = 800,
) -> ContourPicture:
    """``values``, one per node of ``mesh``, drawn in nine bands with the peak ringed.

    ``quantity`` and ``unit`` title the picture and the legend (``"von Mises stress"``,
    ``"MPa"``); ``name`` is the part's. The peak is the largest value, at its node.
    """
    import numpy as np

    from .mesh import TET10_EDGES
    from .projection import _cross, _document, _plain, _polyline, _text, _unit
    from .raster import svg_to_png

    nodes = np.asarray(getattr(mesh, "nodes_mm", None), dtype=float)
    elements = np.asarray(getattr(mesh, "elements", None))
    if nodes.ndim != 2 or nodes.shape[1] != 3 or elements.ndim != 2 or elements.shape[1] < 4:
        raise _refuse("mesh is a SolidMesh from anvilate.mesh.mesh_solid", subject="mesh")
    field = np.asarray(values, dtype=float)
    if field.shape != (len(nodes),):
        raise _refuse(f"values holds one number per node ({len(nodes)}); got shape "
                      f"{field.shape}", subject="values")  # fmt: skip
    if not np.isfinite(field).all():
        raise _refuse("values holds a value that is not finite", subject="values")
    if isinstance(width_px, bool) or not isinstance(width_px, int) or width_px < 320:
        raise _refuse(f"width_px is a whole number of pixels, 320 or more; got {width_px!r}",
                      subject="width_px")  # fmt: skip
    triangles = outside_triangles(elements, nodes)
    peak_node = int(np.argmax(field))
    # The outside triangles the peak lies on. They are drawn corner to corner, so a midside
    # node is on those that hold both ends of the edge it bisects.
    touching = np.zeros(len(triangles), dtype=bool)
    for element, column in np.argwhere(elements == peak_node)[:1]:
        ends = (column,) if column < 4 else TET10_EDGES[column - 4]
        touching = np.logical_and.reduce(
            [(triangles == elements[element, end]).any(axis=1) for end in ends])  # fmt: skip
    low, high = float(field.min()), float(field.max())
    span = high - low

    def frame(eye: tuple[float, float, float]) -> tuple[Any, ...]:
        toward = np.array(_unit(eye))
        right = np.array(_unit(_cross((0.0, 0.0, 1.0), tuple(toward))))
        up = np.cross(toward, right)
        centre = (nodes.min(axis=0) + nodes.max(axis=0)) / 2
        relative = nodes - centre
        flat = np.stack([relative @ right, relative @ up], axis=1)
        depth = relative @ toward
        a, b, c = (nodes[triangles[:, k]] for k in range(3))
        facing = np.cross(b - a, c - a) @ toward > 0
        return flat, depth, facing

    def seen(flat: Any, depth: Any, facing: Any) -> bool:
        if not (facing & touching).any():
            return False
        point, near = flat[peak_node], depth[peak_node]
        tolerance = 1e-6 * float(np.ptp(nodes, axis=0).max())
        front = triangles[facing & ~touching]
        p0, p1, p2 = flat[front[:, 0]], flat[front[:, 1]], flat[front[:, 2]]
        v0, v1, v2 = p1 - p0, p2 - p0, point - p0
        det = v0[:, 0] * v1[:, 1] - v0[:, 1] * v1[:, 0]
        ok = np.abs(det) > 1e-12
        det = np.where(ok, det, 1.0)
        u = (v2[:, 0] * v1[:, 1] - v2[:, 1] * v1[:, 0]) / det
        v = (v0[:, 0] * v2[:, 1] - v0[:, 1] * v2[:, 0]) / det
        inside = ok & (u > 1e-9) & (v > 1e-9) & (u + v < 1 - 1e-9)
        d = (depth[front[:, 0]] * (1 - u - v) + depth[front[:, 1]] * u
             + depth[front[:, 2]] * v)  # fmt: skip
        return not (inside & (d > near + tolerance)).any()

    eye, visible = _EYES[0], False
    for candidate in _EYES:
        if seen(*frame(candidate)):
            eye, visible = candidate, True
            break
    flat, depth, facing = frame(eye)

    width, height = width_px, round(width_px * 0.75)
    margin = width * 0.05
    plot_w, top, bottom = width * 0.74, height * 0.12, height * 0.86
    lo, hi = flat.min(axis=0), flat.max(axis=0)
    scale = min((plot_w - 2 * margin) / max(hi[0] - lo[0], 1e-9),
                (bottom - top) / max(hi[1] - lo[1], 1e-9))  # fmt: skip
    mid = (lo + hi) / 2

    def px(point: Any) -> tuple[float, float]:
        return (plot_w / 2 + (point[0] - mid[0]) * scale,
                (top + bottom) / 2 - (point[1] - mid[1]) * scale)  # fmt: skip

    def band(value: float) -> int:
        if span <= 0:
            return len(BANDS) - 1
        return min(len(BANDS) - 1, int((value - low) / span * len(BANDS)))

    body = []
    shown = triangles[facing]
    order = np.argsort(depth[shown].mean(axis=1))  # farthest first
    for tri in shown[order]:
        colour = BANDS[band(float(field[tri].mean()))]
        points = " ".join(f"{x:.2f},{y:.2f}" for x, y in (px(flat[n]) for n in tri))
        body.append(f'<polygon points="{points}" fill="{colour}" stroke="{colour}"/>')

    ring_x, ring_y = px(flat[peak_node])
    radius = max(6.0, width / 90)

    def ring(r: float) -> list[tuple[float, float]]:
        turns = [2 * math.pi * k / 24 for k in range(25)]
        return [(ring_x + r * math.cos(t), ring_y + r * math.sin(t)) for t in turns]

    circle, halo = ring(radius), ring(radius + 2)
    body.append(f'<path d="{_polyline(halo)}" fill="none" stroke="#ffffff" stroke-width="3"/>')
    body.append(f'<path d="{_polyline(circle)}" fill="none" stroke="{_RING}" '
                f'stroke-width="2.5" data-peak="{peak_node}"/>')  # fmt: skip

    size = max(9.0, width / 64)
    body.append(_text(_plain(f"{name} - {quantity} {unit}").upper(), margin, top * 0.6, size))
    x, y, z = (float(c) for c in nodes[peak_node])
    where = f"PEAK {high:.4g} {unit} AT ({x:.4g}, {y:.4g}, {z:.4g}) MM"
    if not visible:
        where += " - HIDDEN IN THIS VIEW"
    body.append(_text(where.upper(), margin, height - size * 1.2, size * 0.9))

    key_x, key_w = width * 0.80, width * 0.05
    step = (bottom - top) / len(BANDS)
    for k, colour in enumerate(BANDS):
        y0 = bottom - (k + 1) * step
        body.append(f'<rect x="{key_x:.2f}" y="{y0:.2f}" width="{key_w:.2f}" '
                    f'height="{step:.2f}" fill="{colour}" stroke="{colour}"/>')  # fmt: skip
    for k in range(len(BANDS) + 1):
        edge = low + span * k / len(BANDS)
        body.append(_text(f"{edge:.4g}", key_x + key_w + 6, bottom - k * step + size * 0.35,
                          size * 0.8))  # fmt: skip
    body.append(_text(_plain(unit).upper(), key_x, top - size * 0.6, size * 0.8))

    label = _plain(f"{name} {quantity} contour picture")
    svg = _document(width, height, label, body)
    return ContourPicture(svg=svg, png=svg_to_png(svg), peak=high, peak_at_mm=(x, y, z),
                          peak_visible=visible, eye=eye)  # fmt: skip


def _labels(svg: bytes) -> Sequence[str]:
    """Every line of text the picture prints, for tests and readers."""
    import re

    return re.findall(r'aria-label="([^"]*)"', svg.decode("utf-8"))
