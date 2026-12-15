"""A built solid meshed by Netgen: second-order tetrahedra, its tags still on their faces.

What is held here is what a solver deck will trust without looking: that every element is
right-handed, that each midside node is where the layout says it is, that a tag's triangles
are the face that tag was recorded on and face out of the solid, that a size asked for on a
tag is the size that tag gets, and that a curved face's midside nodes sit on the face.
Each is checked against the node positions, not against Netgen's word for it.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

pytest.importorskip("build123d")
np = pytest.importorskip("numpy")
pytest.importorskip("netgen")

from anvilate._models import parse_yaml  # noqa: E402
from anvilate.capabilities import install_command  # noqa: E402
from anvilate.geometry import build_base_plate, build_spec  # noqa: E402
from anvilate.mesh import (  # noqa: E402
    TET10_EDGES,
    TRI6_EDGES,
    face_signatures,
    match_face_signatures,
    mesh_solid,
)
from anvilate.refusal import CapabilityUnavailable  # noqa: E402
from anvilate.spec import parse_spec  # noqa: E402
from test_geometry import _plate  # noqa: E402

_EXAMPLES = Path(__file__).parents[1] / "examples"


def _plate_solid():
    return build_base_plate(_plate())


def _shaft():
    document = _EXAMPLES / "transmission_shaft.spec.yaml"
    return build_spec(parse_spec(parse_yaml(document.read_text(encoding="utf-8"))))


def _corner_volumes(mesh) -> np.ndarray:
    v = mesh.nodes_mm[mesh.elements[:, :4]]
    return np.einsum("ij,ij->i", np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]),
                     v[:, 3] - v[:, 0]) / 6  # fmt: skip


def test_every_element_is_right_handed_and_its_midside_nodes_bisect_the_stated_edges():
    """The layout is read off the positions, so a deck can map it without trusting Netgen.

    The plate has straight edges only, so every midside node is exactly the midpoint of the
    two corners :data:`TET10_EDGES` pairs it with, and the corners' signed volume is the
    element's own volume and positive.
    """
    mesh = mesh_solid(_plate_solid(), max_size_mm=60.0)
    assert mesh.elements.shape[1] == 10 and len(mesh.elements) > 100
    volumes = _corner_volumes(mesh)
    assert volumes.min() > 0
    assert volumes.sum() == pytest.approx(300 * 240 * 25, rel=1e-9)
    points = mesh.nodes_mm[mesh.elements]
    for column, (a, b) in enumerate(TET10_EDGES, start=4):
        midpoint = (points[:, a] + points[:, b]) / 2
        assert np.abs(points[:, column] - midpoint).max() < 1e-9, (column, a, b)


def test_a_tags_triangles_are_its_face_and_face_out_of_the_solid():
    """The physical group of each tag: its area is the face's, its normal the face's own."""
    built = _plate_solid()
    mesh = mesh_solid(built, max_size_mm=60.0)
    signed = {s.tag: s for s in face_signatures(built.faces)}
    assert set(mesh.faces) == set(signed)
    for tag, triangles in mesh.faces.items():
        points = mesh.nodes_mm[triangles]
        for column, (a, b) in enumerate(TRI6_EDGES, start=3):
            midpoint = (points[:, a] + points[:, b]) / 2
            assert np.abs(points[:, column] - midpoint).max() < 1e-9, (tag, column)
        normals = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]) / 2
        assert np.linalg.norm(normals, axis=1).sum() == pytest.approx(signed[tag].area_mm2)
        outward = normals / np.linalg.norm(normals, axis=1)[:, None]
        assert np.abs(outward - np.array(signed[tag].normal)).max() < 1e-9, tag
    # The two faces that differ only in which way they face are different groups.
    assert not set(map(tuple, mesh.faces["top"])) & set(map(tuple, mesh.faces["bottom"]))


def test_a_size_asked_for_on_a_tag_is_the_size_that_tag_gets():
    """`sizes_mm` refines the faces of one tag and leaves the rest at the global size."""
    built = _plate_solid()
    coarse = mesh_solid(built, max_size_mm=60.0)
    fine = mesh_solid(built, max_size_mm=60.0, sizes_mm={"top": 10.0})

    def longest(mesh, tag):
        points = mesh.nodes_mm[mesh.faces[tag][:, :3]]
        edges = [np.linalg.norm(points[:, a] - points[:, b], axis=1) for a, b in TRI6_EDGES]
        return np.max(edges)

    assert longest(fine, "top") < 1.5 * 10.0 < longest(coarse, "top")
    assert len(fine.faces["top"]) > 10 * len(coarse.faces["top"])
    assert len(fine.elements) > len(coarse.elements)
    assert fine.sizes_mm == {"top": 10.0} and coarse.sizes_mm == {}


def test_a_curved_faces_midside_nodes_sit_on_the_face_and_not_on_the_chord():
    """Second order means curved: every node of the shaft's outside surface is on its radius.

    On a chord the midside nodes would sit inside the cylinder, and the corners' straight-
    sided volume is short of the solid's by exactly that. The quadratic element's own
    volume, integrated through its midside nodes, closes most of the gap.
    """
    built = _shaft()
    mesh = mesh_solid(built, max_size_mm=12.0)
    outside = mesh.nodes_mm[np.unique(mesh.faces["outside_surface"])]
    radii = np.hypot(outside[:, 0], outside[:, 1])
    assert radii.max() - radii.min() < 1e-6 * radii.max()

    # The ten-node element's volume: the determinant of its Jacobian at four Gauss points.
    alpha, beta = 0.5854101966249685, 0.1381966011250105
    points = mesh.nodes_mm[mesh.elements]
    quadratic = 0.0
    for gauss in ((alpha, beta, beta), (beta, alpha, beta), (beta, beta, alpha),
                  (beta, beta, beta)):  # fmt: skip
        r, s, t = gauss
        u = 1 - r - s - t
        # Derivatives of the shape functions of corners 1-3 (parameters r, s, t) and 0 (u),
        # with each midside node in the order TET10_EDGES gives it.
        barycentric = (u, r, s, t)
        grads = np.array([[-1, -1, -1], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
        dshape = np.zeros((10, 3))
        for corner in range(4):
            dshape[corner] = (4 * barycentric[corner] - 1) * grads[corner]
        for column, (a, b) in enumerate(TET10_EDGES, start=4):
            dshape[column] = 4 * (barycentric[a] * grads[b] + barycentric[b] * grads[a])
        jacobians = np.einsum("enk,nj->ekj", points, dshape)
        quadratic += np.linalg.det(jacobians).sum() / 24
    straight = _corner_volumes(mesh).sum()
    assert abs(quadratic - built.volume_mm3) < 0.1 * abs(straight - built.volume_mm3)
    assert quadratic == pytest.approx(built.volume_mm3, rel=1e-3)


def test_the_round_trip_through_brep_returns_every_tagged_face_exactly():
    """The measurement the default tolerances rest on: no face moves at all.

    Tightened a million times below the defaults, the match still finds every tag once.
    """
    from anvilate.mesh import _found_signatures, _netgen

    netgen = _netgen()
    import tempfile

    from build123d import export_brep

    for built in (_plate_solid(), _shaft()):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "solid.brep")
            export_brep(built.shape, path)
            shape = netgen.occ.OCCGeometry(path).shape
        surface = netgen.occ.OCCGeometry(shape).GenerateMesh(
            maxh=20.0, perfstepsend=netgen.meshing.MeshingStep.MESHSURFACE)  # fmt: skip
        recorded = face_signatures(built.faces)
        found = _found_signatures(shape, surface)
        match = match_face_signatures(recorded, found, area_tolerance=1e-12,
                                      distance_tolerance_mm=1e-12)  # fmt: skip
        assert set(match.faces) == {s.tag for s in recorded}


def _elliptic_ring():
    """NAFEMS LE1's quarter elliptic ring in millimetres, 100 mm thick: inside
    (x/2000)^2 + (y/1000)^2 = 1, outside (x/3250)^2 + (y/2750)^2 = 1. Its edges are
    tagged by the benchmark's letters: AB on x = 0, CD on y = 0, BC outside, DA inside."""
    from build123d import Align, Box, Ellipse, extrude

    from anvilate.geometry import BuiltGeometry

    ring = extrude(Ellipse(3250, 2750), 100) - extrude(Ellipse(2000, 1000), 100)
    shape = ring & Box(4000, 4000, 100, align=(Align.MIN, Align.MIN, Align.MIN))
    faces = {}
    for face in shape.faces():
        c = face.center()
        if abs(c.Z) < 1e-6 or abs(c.Z - 100) < 1e-6:
            name = "z0" if abs(c.Z) < 1e-6 else "z1"
        elif abs(c.X) < 1e-6:
            name = "AB"
        elif abs(c.Y) < 1e-6:
            name = "CD"
        else:
            name = "DA" if (c.X / 2000) ** 2 + (c.Y / 1000) ** 2 < 1.5 else "BC"
        faces[name] = (face,)
    return BuiltGeometry(name="le1", pattern="NAFEMS LE1", shape=shape, faces=faces,
                         dimensions_mm={})  # fmt: skip


def test_a_spline_face_matches_within_netgens_stated_allowance():
    """An extruded ellipse's mass properties are integrated, and two OCCT builds sum them
    slightly differently: the LE1 ring's inner face comes back 1.2e-3 mm off and 7.7e-7 in
    area. The library defaults refuse that; `mesh_solid` allows Netgen its measured drift,
    scaled to the part, and the ring meshes with every tag found."""
    import tempfile

    import netgen.meshing
    import netgen.occ
    from build123d import export_brep

    from anvilate.mesh import NETGEN_AREA_TOLERANCE, ROUND_TRIP_RELATIVE_DISTANCE, _found_signatures

    ring = _elliptic_ring()
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "ring.brep")
        export_brep(ring.shape, path)
        shape = netgen.occ.OCCGeometry(path).shape
    surface = netgen.occ.OCCGeometry(shape).GenerateMesh(
        maxh=400.0, perfstepsend=netgen.meshing.MeshingStep.MESHSURFACE)  # fmt: skip
    recorded, found = face_signatures(ring.faces), _found_signatures(shape, surface)
    with pytest.raises(ValueError, match="no imported face matches"):
        match_face_signatures(recorded, found)
    allowed = ROUND_TRIP_RELATIVE_DISTANCE * 3250  # the ring's largest extent
    match = match_face_signatures(recorded, found, area_tolerance=NETGEN_AREA_TOLERANCE,
                                  distance_tolerance_mm=allowed)  # fmt: skip
    assert set(match.faces) == set(ring.faces)
    mesh = mesh_solid(ring, max_size_mm=400.0)
    assert set(mesh.faces) == set(ring.faces)


def test_the_same_solid_meshes_the_same_way_twice():
    """A mesh is product behavior: two runs on one solid are one mesh, node for node."""
    built = _shaft()
    first, second = (mesh_solid(built, max_size_mm=15.0) for _ in range(2))
    assert np.array_equal(first.nodes_mm, second.nodes_mm)
    assert np.array_equal(first.elements, second.elements)
    for tag in first.faces:
        assert np.array_equal(first.faces[tag], second.faces[tag])


def test_the_mesh_reads_as_its_size_and_the_mesher_that_made_it():
    mesh = mesh_solid(_plate_solid(), max_size_mm=60.0, sizes_mm={"top": 30.0})
    rendered = str(mesh)
    assert rendered.startswith(
        f"{len(mesh.elements)} ten-node tetrahedra on {len(mesh.nodes_mm)} nodes, "
        "60 mm at most, top at 30 mm"
    )
    assert rendered.endswith("; 6 tagged faces; netgen-mesher 6.2.2608")
    assert mesh.match.faces.keys() == mesh.faces.keys()


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"max_size_mm": 0.0}, "max_size_mm is a positive number of millimetres; got 0.0"),
        ({"max_size_mm": math.nan}, "max_size_mm is a positive number"),
        ({"max_size_mm": True}, "max_size_mm is a positive number"),
        ({"max_size_mm": "40"}, "max_size_mm is a positive number"),
        ({"max_size_mm": 40.0, "sizes_mm": {"top": -1.0}}, r"sizes_mm\['top'\] is a positive"),
        ({"max_size_mm": 40.0, "sizes_mm": [("top", 5.0)]}, "sizes_mm maps a tag to a size"),
        ({"max_size_mm": 40.0, "sizes_mm": {"lid": 5.0}},
         r"sizes_mm names \['lid'\], which this solid does not tag; its tags are"),
    ],
)  # fmt: skip
def test_a_mesh_that_cannot_be_asked_for_is_refused_by_name(arguments, message):
    with pytest.raises(ValueError, match=message):
        mesh_solid(_plate_solid(), **arguments)


def test_without_the_mesh_extra_the_refusal_is_the_install_command(monkeypatch):
    """Missing Netgen is a missing capability, said the way every other one is said."""
    monkeypatch.setitem(sys.modules, "netgen", None)
    with pytest.raises(CapabilityUnavailable) as refused:
        mesh_solid(_plate_solid(), max_size_mm=40.0)
    assert "meshing a solid needs Netgen; volume mesher is an optional capability" in str(
        refused.value
    )
    assert install_command("mesh") in str(refused.value)
    assert isinstance(refused.value, ValueError)


def test_a_size_that_would_fill_the_machine_is_refused_before_anything_is_meshed():
    """A millimetre written for a metre: the plate at 0.5 mm is about a hundred million
    tetrahedra. Refused at once, naming the estimate, and meshable when asked for on purpose."""
    import time

    start = time.perf_counter()
    with pytest.raises(ValueError, match=r"estimated at [\d,]+ tetrahedra, past max_elements"):
        mesh_solid(_plate_solid(), max_size_mm=0.5)
    assert time.perf_counter() - start < 2.0
    with pytest.raises(ValueError, match=r"top at 0\.5 mm is estimated"):
        mesh_solid(_plate_solid(), max_size_mm=60.0, sizes_mm={"top": 0.5})
    with pytest.raises(ValueError, match="max_elements is a positive whole number"):
        mesh_solid(_plate_solid(), max_size_mm=60.0, max_elements=0)
    with pytest.raises(ValueError, match="past max_elements \\(100\\)"):
        mesh_solid(_plate_solid(), max_size_mm=12.0, max_elements=100)


def test_the_element_estimate_counts_high_so_the_guard_refuses_early_not_late():
    """The measurement the guard rests on: at sizes small beside each part Netgen meshes
    0.39 to 0.65 of the estimate (0.42 and 0.61 for the plate at 12 and 8 mm, 0.39 for the
    shaft at 6 mm), so a mesh it lets through is never more than it said."""
    for built, size in ((_plate_solid(), 12.0), (_plate_solid(), 8.0), (_shaft(), 6.0)):
        mesh = mesh_solid(built, max_size_mm=size)
        estimate = built.volume_mm3 / (size**3 / (6 * math.sqrt(2)))
        assert 0.3 < len(mesh.elements) / estimate < 1.0, (size, len(mesh.elements), estimate)


def test_joined_meshes_keep_each_part_and_name_its_tags_for_it():
    """Two parts laid down one after the other: the second's nodes and elements are numbered
    on from the first's, its tags carry its name, and no node is shared, so where the parts
    meet is two surfaces a deck ties, not one."""
    from anvilate.mesh import join_meshes

    lower = mesh_solid(_plate_solid(), max_size_mm=60.0)
    upper = mesh_solid(_plate_solid(), max_size_mm=80.0)
    joined = join_meshes({"lower": lower, "upper": upper})
    n = len(lower.nodes_mm)
    assert len(joined.nodes_mm) == n + len(upper.nodes_mm)
    assert np.array_equal(joined.elements[: len(lower.elements)], lower.elements)
    assert np.array_equal(joined.elements[len(lower.elements) :], upper.elements + n)
    assert sorted(joined.faces) == sorted([f"lower_{t}" for t in lower.faces]
                                          + [f"upper_{t}" for t in upper.faces])  # fmt: skip
    assert np.array_equal(joined.faces["upper_top"], upper.faces["top"] + n)
    assert joined.match.faces["upper_west"] == upper.match.faces["west"]
    assert joined.max_size_mm == 80.0


@pytest.mark.parametrize(
    ("parts", "message"),
    [
        ({"only": "one"}, "two or more part names"),
        (["a", "b"], "two or more part names"),
        ({"a": None, "b": None}, "part a is a SolidMesh"),
        ({"1st": None, "b": None}, "part name '1st' is a letter"),
        ({"a_b": None, "c": None}, "part name 'a_b' is a letter"),
    ],
)
def test_meshes_that_cannot_be_joined_are_refused(parts, message):
    from anvilate.mesh import join_meshes

    with pytest.raises(ValueError, match=message):
        join_meshes(parts)


def test_a_tag_on_several_faces_is_meshed_on_every_one_of_them():
    """The mounting plate's top steps down into its counterbore and its twelve rounded
    corners and hole walls share one tag: each face is matched on its own, the first under
    ``faces`` and the rest under ``also``, and the tag's triangles cover all of them."""
    document = _EXAMPLES / "parts" / "mounting_plate.spec.yaml"
    built = build_spec(parse_spec(parse_yaml(document.read_text(encoding="utf-8"))))
    mesh = mesh_solid(built, max_size_mm=8.0)
    for tag, faces in built.faces.items():
        assert len(mesh.match.indices(tag)) == len(faces), tag
    assert len(mesh.match.also["round"]) == len(built.faces["round"]) - 1
    top = mesh.nodes_mm[np.unique(mesh.faces["top"])]
    assert set(np.round(top[:, 2], 6)) == {3.0, 6.0}  # the counterbore floor and the top
    assert "top -> faces " in str(mesh.match)
