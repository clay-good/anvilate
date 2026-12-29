"""The contour picture: a nodal field over the outside of its mesh, the peak ringed."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

np = pytest.importorskip("numpy")

from anvilate.contour import (  # noqa: E402
    BANDS,
    ContourError,
    _labels,
    contour_picture,
    outside_triangles,
)
from anvilate.mesh import TET10_EDGES  # noqa: E402


@dataclass
class _Mesh:
    nodes_mm: object
    elements: object


def _cube(size: float = 100.0) -> _Mesh:
    """A cube as twelve tetrahedra, each a face triangle joined to the centre node."""
    corners = [(x, y, z) for x in (0, size) for y in (0, size) for z in (0, size)]
    nodes = np.array([*corners, (size / 2, size / 2, size / 2)], dtype=float)
    index = {c: i for i, c in enumerate(corners)}
    quads = []
    for axis in range(3):
        for side in (0, size):
            face = [c for c in corners if c[axis] == side]
            a, b = (k for k in range(3) if k != axis)
            ordered = sorted(face, key=lambda c: (c[a], c[b]))
            p0, p1, p2, p3 = (index[c] for c in ordered)  # (0,0) (0,1) (1,0) (1,1)
            quads.append((p0, p1, p3, p2))
    centre = len(corners)
    tets = [(centre, q[0], q[1], q[2]) for q in quads] + [(centre, q[0], q[2], q[3]) for q in quads]
    return _Mesh(nodes_mm=nodes, elements=np.array(tets))


def test_the_outside_is_the_faces_no_two_tetrahedra_share_wound_outward():
    mesh = _cube()
    nodes = mesh.nodes_mm
    outside = outside_triangles(mesh.elements, nodes)
    assert len(outside) == 12  # two per cube face; the twelve inner faces are shared
    assert not (outside == 8).any(), "the centre node is inside and on no outside face"
    centre = nodes[8]
    for tri in outside:
        a, b, c = nodes[tri]
        normal = np.cross(b - a, c - a)
        assert np.dot(normal, a - centre) > 0, "a face wound inward"
    # One tetrahedron alone: all four faces are outside, each facing away from the fourth.
    single = outside_triangles(np.array([[0, 1, 2, 3]]), np.eye(4, 3) * 10.0)
    assert len(single) == 4


def test_the_peak_is_drawn_from_a_view_that_sees_it():
    """A field peaking at the corner (0, 100, 0). The three faces that meet there face -x,
    +y and -z, and the first eye tried, (1, -1, 0.8), sees none of them: the picture turns
    to the second rather than ringing a corner behind the cube."""
    mesh = _cube()
    x, y, z = mesh.nodes_mm.T
    field = (100 - x) + y + (100 - z)
    picture = contour_picture(mesh, field, quantity="von Mises stress", unit="MPa", name="cube")
    assert picture.peak == pytest.approx(300.0)
    assert picture.peak_at_mm == (0.0, 100.0, 0.0)
    assert picture.peak_visible and picture.eye == (-1.0, -1.0, 0.8)
    lines = _labels(picture.svg)
    assert "CUBE - VON MISES STRESS MPA" in lines
    assert "PEAK 300 MPA AT (0, 100, 0) MM" in lines
    assert "0" in lines and "300" in lines and "MPA" in lines  # the legend's two ends
    assert picture.png.startswith(b"\x89PNG\r\n\x1a\n")
    assert b'data-peak="2"' in picture.svg  # node 2 is (0, 100, 0)
    # Each face takes the band of its corners' mean, so a coarse face never reaches the
    # peak's own band; the picture still shows the field varying across several.
    faces = picture.svg.split(b"<rect x=")[0]
    assert len({c for c in BANDS if f'fill="{c}"'.encode() in faces}) >= 3
    again = contour_picture(mesh, field, quantity="von Mises stress", unit="MPa", name="cube")
    assert again.svg == picture.svg and again.png == picture.png


def test_a_peak_no_view_can_see_is_said_to_be_hidden():
    mesh = _cube()
    field = np.zeros(9)
    field[8] = 5.0  # the centre node, inside the cube
    picture = contour_picture(mesh, field, quantity="temperature", unit="C", name="cube")
    assert not picture.peak_visible
    assert "PEAK 5 C AT (50, 50, 50) MM - HIDDEN IN THIS VIEW" in _labels(picture.svg)
    assert "hidden from every view tried" in str(picture)

    # One second-order tetrahedron has every node on its outside, so no peak on it is
    # hidden. The drawn triangles hold corners only, and a peak on a midside node, which is
    # on none of them, was reported hidden from all eight views while in plain sight.
    corners = np.array([(0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)], dtype=float)
    mids = [(corners[a] + corners[b]) / 2 for a, b in TET10_EDGES]
    tet = _Mesh(nodes_mm=np.vstack([corners, mids]), elements=np.arange(10).reshape(1, 10))
    for node in range(10):
        field = np.zeros(10)
        field[node] = 5.0
        drawn = contour_picture(tet, field, quantity="temperature", unit="C", name="tet")
        assert drawn.peak_visible, f"node {node} is on the outside"
        assert not any("HIDDEN" in line for line in _labels(drawn.svg))
    # The midside node of an edge inside the cube, from its centre to a corner, still is.
    cube = _cube()
    inner = _Mesh(
        nodes_mm=np.vstack([cube.nodes_mm, (cube.nodes_mm[8] + cube.nodes_mm[0]) / 2]),
        elements=np.hstack([cube.elements, np.full((len(cube.elements), 6), -1)]),
    )
    row, column = next(zip(*np.nonzero(cube.elements == 0), strict=True))
    pair = next(k for k, e in enumerate(TET10_EDGES) if set(e) == {0, int(column)})
    inner.elements[row, 4 + pair] = 9
    field = np.zeros(10)
    field[9] = 5.0
    assert not contour_picture(
        inner, field, quantity="temperature", unit="C", name="cube"
    ).peak_visible


def test_a_uniform_field_draws_in_one_band():
    picture = contour_picture(_cube(), np.full(9, 7.0), quantity="displacement", unit="mm",
                              name="cube")  # fmt: skip
    drawn = picture.svg.split(b"<rect x=")[0]
    assert drawn.count(b"<polygon") and drawn.count(f'fill="{BANDS[-1]}"'.encode()) == drawn.count(
        b"<polygon"
    )


def test_what_cannot_be_drawn_is_refused():
    mesh = _cube()
    kwargs = {"quantity": "q", "unit": "u", "name": "n"}
    for values, match in ((np.zeros(8), r"one number per node \(9\)"),
                          (np.array([np.nan] * 9), "not finite")):  # fmt: skip
        with pytest.raises(ContourError, match=match):
            contour_picture(mesh, values, **kwargs)
    with pytest.raises(ContourError, match="width_px is a whole number"):
        contour_picture(mesh, np.zeros(9), width_px=100, **kwargs)
    with pytest.raises(ContourError, match="mesh is a SolidMesh"):
        contour_picture(object(), np.zeros(9), **kwargs)
