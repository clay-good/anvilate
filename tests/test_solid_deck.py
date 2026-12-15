"""A meshed solid written as a CalculiX deck: the element order, and where each force goes.

The deck's two claims a solver cannot check for us: that each element's nodes are in the
order C3D10 means, and that the nodal forces add up to the load that was declared. Both
are checked here against the geometry, not against the writer's own arithmetic.
"""

from __future__ import annotations

import dataclasses
import math
import re

import pytest

pytest.importorskip("build123d")
np = pytest.importorskip("numpy")
pytest.importorskip("netgen")

from anvilate.cae import (  # noqa: E402
    _TRIANGLE_RULE,
    C3D10_EDGES,
    FaceLoad,
    SolidCase,
    SolidMaterial,
    _face_integrals,
    solid_deck,
)
from anvilate.mesh import TET10_EDGES, mesh_solid  # noqa: E402
from anvilate.units import Quantity  # noqa: E402
from test_solid_mesh import _plate_solid, _shaft  # noqa: E402

_STEEL = SolidMaterial(name="ASTM A36", source="AISC 360-22 Sec. A3.1: E = 200 GPa",
                       youngs_modulus=Quantity.parse("200 GPa"), poissons_ratio=0.3)  # fmt: skip


def _plate_mesh():
    return mesh_solid(_plate_solid(), max_size_mm=60.0)


def _pressed(name="press", tag="top", pressure="1 MPa"):
    return SolidCase(name=name, loads=(FaceLoad(tag=tag, pressure=Quantity.parse(pressure)),))


def _cloads(text: str) -> list[dict[int, np.ndarray]]:
    """Each step's nodal forces, read back out of the deck text."""
    steps = []
    for body in re.findall(r"\*STEP\n(.*?)\*END STEP", text, re.S):
        forces: dict[int, np.ndarray] = {}
        block = body.split("*CLOAD, OP=NEW\n", 1)[1].split("*", 1)[0]
        for line in block.strip().splitlines():
            node, dof, value = line.split(", ")
            forces.setdefault(int(node), np.zeros(3))[int(dof) - 1] += float(value)
        steps.append(forces)
    return steps


def test_the_element_order_is_the_calculix_manuals_and_the_meshs_own():
    """Figure 63 of the CalculiX 2.23 manual, read off the page: 5 on 1-2, 6 on 2-3, 7 on
    3-1, 8 on 1-4, 9 on 2-4, 10 on 3-4. The mesh stores exactly that, so no column moves."""
    assert C3D10_EDGES == TET10_EDGES == ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
    mesh = _plate_mesh()
    deck = solid_deck(mesh, material=_STEEL, fixed=("bottom",), cases=(_pressed(),))
    rows = deck.text.split("*ELEMENT, TYPE=C3D10, ELSET=EALL\n", 1)[1].split("*", 1)[0]
    first = [int(n) - 1 for n in rows.splitlines()[0].split(", ")[1:]]
    assert first == mesh.elements[0].tolist()


def test_the_triangle_rule_is_exact_to_degree_four():
    """Its six points were typed from a published table, so it is held by what it integrates."""
    for a in range(5):
        for b in range(5 - a):
            exact = math.factorial(a) * math.factorial(b) / math.factorial(a + b + 2)
            ruled = sum(w * x**a * y**b for x, y, w in _TRIANGLE_RULE) / 2
            assert ruled == pytest.approx(exact, rel=1e-12), (a, b)


def test_a_unit_pressure_on_a_flat_face_loads_only_its_midside_nodes():
    """The CalculiX manual's Figure 160: corners nothing, each midside node a third."""
    corners = np.array([[0.0, 0, 0], [4.0, 0, 0], [1.0, 3.0, 0]])
    nodes = np.vstack(
        [corners, [(corners[a] + corners[b]) / 2 for a, b in ((0, 1), (1, 2), (2, 0))]]
    )
    vector, scalar = _face_integrals(nodes[None])
    area = 0.5 * 4 * 3
    assert vector[0, :, 2] == pytest.approx([0, 0, 0, area / 3, area / 3, area / 3], abs=1e-12)
    assert scalar[0] == pytest.approx([0, 0, 0, area / 3, area / 3, area / 3], abs=1e-12)


def test_the_nodal_forces_add_up_to_the_declared_load():
    """A pressure on the plate's top is its area times the pressure, pointing down; a total
    force is that force, whatever the mesh."""
    mesh = _plate_mesh()
    force = SolidCase(name="lift", loads=(FaceLoad(tag="top", force=(
        Quantity.parse("1 kN"), Quantity.parse("0 N"), Quantity.parse("-5 kN"))),))  # fmt: skip
    deck = solid_deck(mesh, material=_STEEL, fixed=("bottom",), cases=(_pressed(), force))
    pressed, lifted = (sum(step.values()) for step in _cloads(deck.text))
    assert pressed == pytest.approx([0, 0, -300 * 240], abs=1e-6)
    assert lifted == pytest.approx([1000, 0, -5000], abs=1e-6)
    top = set(np.unique(mesh.faces["top"]) + 1)
    assert set(_cloads(deck.text)[0]) <= top


def test_a_pressure_on_a_curved_face_is_loaded_on_its_curve():
    """The shaft's outside: no net force, and the radial push is the pressure over its area."""
    built = _shaft()
    mesh = mesh_solid(built, max_size_mm=12.0)
    deck = solid_deck(mesh, material=_STEEL, fixed=("drive_end",),
                      cases=(_pressed(tag="outside_surface"),))  # fmt: skip
    forces = _cloads(deck.text)[0]
    total = sum(forces.values())
    radial = 0.0
    for node, f in forces.items():
        x, y, _z = mesh.nodes_mm[node - 1]
        radial += -(f[0] * x + f[1] * y) / math.hypot(x, y)
    from anvilate.mesh import face_signatures

    area = next(s.area_mm2 for s in face_signatures(built.faces) if s.tag == "outside_surface")
    assert np.abs(total).max() < 1e-6 * area
    assert radial == pytest.approx(area, rel=1e-3)


def test_the_deck_says_what_it_is_and_reads_back_in_an_open_reader(tmp_path):
    meshio = pytest.importorskip("meshio")
    mesh = _plate_mesh()
    deck = solid_deck(mesh, material=_STEEL, fixed=("bottom", "west"),
                      cases=(_pressed(), _pressed("twice", pressure="2 MPa")))  # fmt: skip
    assert deck.nodes == len(mesh.nodes_mm) and deck.elements == len(mesh.elements)
    assert deck.cases == ("press", "twice") and deck.unsolved
    assert "UNSOLVED INPUT" in deck.text.splitlines()[1]
    assert deck.text.count("*STEP") == 2
    assert deck.text.count("*NODE PRINT, NSET=bottom, TOTALS=ONLY") == 2
    assert "*BOUNDARY\nbottom, 1, 3\nwest, 1, 3\n" in deck.text
    assert "*ELASTIC\n200000.0, 0.3\n" in deck.text
    path, _side = deck.write(tmp_path / "plate.inp")
    read = meshio.read(path)
    assert len(read.points) == len(mesh.nodes_mm)
    assert np.allclose(read.points, mesh.nodes_mm)
    assert [len(c.data) for c in read.cells if c.type == "tetra10"] == [len(mesh.elements)]
    assert sorted(read.point_sets["bottom"] + 1) == sorted(np.unique(mesh.faces["bottom"]) + 1)
    again = solid_deck(mesh, material=_STEEL, fixed=("bottom", "west"),
                       cases=(_pressed(), _pressed("twice", pressure="2 MPa")))  # fmt: skip
    assert again.digest == deck.digest


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"fixed": ()}, "fixed names no tag"),
        ({"fixed": "bottom"}, "fixed is a sequence of tags; got the string"),
        ({"fixed": ("lid",)}, "'lid' is not a tag of this mesh"),
        ({"fixed": ("top",)}, r"\['top'\] is fixed and loaded"),
        ({"cases": ()}, "cases must hold at least one SolidCase"),
        ({"cases": (_pressed(), _pressed())}, r"load cases \['press'\] are named twice"),
        ({"mesh": "plate"}, "mesh is a SolidMesh"),
    ],
)
def test_a_deck_that_cannot_be_written_is_refused_by_name(change, message):
    arguments = {"mesh": _plate_mesh(), "material": _STEEL, "fixed": ("bottom",),
                 "cases": (_pressed(),), **change}  # fmt: skip
    mesh = arguments.pop("mesh")
    with pytest.raises(ValueError, match=message):
        solid_deck(mesh, **arguments)


def test_a_roller_holds_its_face_along_one_axis_in_both_formats():
    """A symmetry plane is a roller along its normal: one degree of freedom in the keyword
    deck's *BOUNDARY and one SPC1 component in bulk data, its reaction printed like a fixed
    face's. Rollers alone may hold the part."""
    mesh = _plate_mesh()
    deck = solid_deck(mesh, material=_STEEL, fixed=(), cases=(_pressed(),),
                      rollers={"west": "x", "south": "y", "bottom": "z"})  # fmt: skip
    boundary = deck.text.split("*BOUNDARY\n")[1].split("**")[0].splitlines()
    assert boundary == ["west, 1, 1", "south, 2, 2", "bottom, 3, 3"]
    assert "*NODE PRINT, NSET=south, TOTALS=ONLY" in deck.text
    both = solid_deck(mesh, material=_STEEL, fixed=("bottom",), cases=(_pressed(),),
                      rollers={"west": "x"})  # fmt: skip
    assert "bottom, 1, 3\nwest, 1, 1\n" in both.text
    bulk = solid_deck(mesh, material=_STEEL, fixed=(), cases=(_pressed(),), format="bdf",
                      rollers={"west": "x", "bottom": "z"})  # fmt: skip
    spc = {int(c[2]): {int(n) for n in c[3:] if n} for c in _cards(bulk.text) if c[0] == "SPC1"}
    assert spc == {1: set(np.unique(mesh.faces["west"]) + 1),
                   3: set(np.unique(mesh.faces["bottom"]) + 1)}  # fmt: skip


def test_a_roller_holds_two_axes_and_a_pair_of_tags_holds_their_edge():
    """``"xy"`` is two *BOUNDARY lines and the SPC1 component 12; a pair of tags is a node
    set of the nodes both faces carry, the edge where they meet, and nothing else."""
    mesh = _plate_mesh()
    edge = set(np.intersect1d(mesh.faces["south"], mesh.faces["top"]) + 1)
    deck = solid_deck(mesh, material=_STEEL, fixed=(), cases=(_pressed(),),
                      rollers={"west": "xy", "east": "y", ("south", "top"): "z"})  # fmt: skip
    boundary = deck.text.split("*BOUNDARY\n")[1].split("**")[0].splitlines()
    assert boundary == ["west, 1, 1", "west, 2, 2", "east, 2, 2", "south_top, 3, 3"]
    block = deck.text.split("*NSET, NSET=south_top\n")[1].split("*")[0]
    assert {int(n) for n in block.replace("\n", ",").split(",") if n.strip()} == edge
    assert "*NODE PRINT, NSET=south_top, TOTALS=ONLY" in deck.text
    bulk = solid_deck(mesh, material=_STEEL, fixed=(), cases=(_pressed(),), format="bdf",
                      rollers={"west": "xy", ("south", "top"): "z"})  # fmt: skip
    spc = {int(c[2]): {int(n) for n in c[3:] if n} for c in _cards(bulk.text) if c[0] == "SPC1"}
    assert spc == {12: set(np.unique(mesh.faces["west"]) + 1), 3: edge}
    assert "$ roller south_top, held along z" in bulk.text


def _two_plates():
    from anvilate.mesh import join_meshes

    return join_meshes({"lower": _plate_mesh(), "upper": _plate_mesh()})


def test_a_tie_is_two_element_face_surfaces_and_one_tie_card():
    """CalculiX 2.24 manual 7.128 and 7.132: each side of a tie is a *SURFACE of element
    faces, one "element, Sx" per line, and the *TIE names the slave then the master. The
    slave's nodes follow as a set, so a run that misses some can say which tie they were on."""
    from anvilate.cae import _element_faces

    mesh = _two_plates()
    deck = solid_deck(mesh, material=_STEEL, fixed=("lower_bottom",),
                      cases=(_pressed(tag="upper_top"),),
                      ties=[("lower_top", "upper_bottom")])  # fmt: skip
    block = deck.text.split("** tie 1: lower_top held to upper_bottom\n")[1].split("*BOUNDARY")[0]
    lines = block.splitlines()
    slave_end = lines.index("*SURFACE, NAME=T1M, TYPE=ELEMENT")
    assert lines[0] == "*SURFACE, NAME=T1S, TYPE=ELEMENT"
    assert lines[1:slave_end] == [f"{e}, S{f}" for e, f in _element_faces(mesh, "lower_top")]
    tie = lines.index("*TIE, NAME=TIE1")
    master = _element_faces(mesh, "upper_bottom")
    assert lines[slave_end + 1 : tie] == [f"{e}, S{f}" for e, f in master]
    assert lines[tie + 1 : tie + 3] == ["T1S, T1M", "*NSET, NSET=T1SLAVE"]
    listed = {int(n) for line in lines[tie + 3 :] for n in line.split(",") if n.strip()}
    assert listed == set(np.unique(mesh.faces["lower_top"]) + 1)
    assert len(_element_faces(mesh, "lower_top")) == len(mesh.faces["lower_top"])


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"ties": [("lower_top", "lower_top")]}, "two different tags"),
        ({"ties": [("lower_top",)]}, "a tie is a \\(slave, master\\) pair"),
        ({"ties": "lower_top"}, "ties is a sequence"),
        ({"ties": [("lower_top", "lid")]}, "'lid' is not a tag of this mesh"),
        (
            {"ties": [("lower_top", "upper_bottom"), ("lower_top", "upper_west")]},
            "is the slave of two ties",
        ),
        ({"ties": [("lower_bottom", "upper_bottom")]}, "a tie's slave and also held"),
        (
            {"ties": [("lower_top", "upper_bottom")], "rollers": {"lower_top": "z"}},
            "a tie's slave and also held",
        ),
        # A slave that only touches a held face, on an edge or a corner, shares nodes with it:
        # these were accepted and the run then refused, naming a gap there was not.
        (
            {"ties": [("lower_top", "upper_bottom")], "fixed": ("lower_bottom", "lower_west")},
            r"slave 'lower_top' shares \d+ node\(s\) with the held 'lower_west'",
        ),
        (
            {
                "ties": [("lower_top", "upper_bottom")],
                "rollers": {("lower_top", "lower_west"): "x"},
            },
            "a tie's slave and also held",
        ),
        (
            {
                "ties": [("lower_top", "upper_bottom")],
                "rollers": {("lower_west", "lower_south"): "x"},
            },
            r"shares \d+ node\(s\) with the held 'lower_west_lower_south'",
        ),
        (
            {"ties": [("lower_top", "upper_bottom")], "format": "bdf"},
            "a tie is written in the keyword deck only",
        ),
    ],
)
def test_a_tie_that_cannot_be_written_is_refused(change, message):
    arguments = {"material": _STEEL, "fixed": ("lower_bottom",),
                 "cases": (_pressed(tag="upper_top"),)} | change  # fmt: skip
    with pytest.raises(ValueError, match=message):
        solid_deck(_two_plates(), **arguments)


_ALUMINIUM = SolidMaterial(name="6061-T6", source="test value", poissons_ratio=0.33,
                           youngs_modulus=Quantity.parse("70 GPa"))  # fmt: skip


def test_each_part_of_a_joined_mesh_carries_its_own_material():
    """Each part is an *ELSET of its own elements with a *SOLID SECTION naming its material,
    and each material is written once; in bulk data each part is a PSOLID on its MAT1, and
    every CTETRA names its part's property."""
    mesh = _two_plates()
    lower, upper = mesh.parts["lower"], mesh.parts["upper"]
    assert lower == (0, upper[0]) and upper[1] == len(mesh.elements)
    materials = {"lower": _STEEL, "upper": _ALUMINIUM}
    deck = solid_deck(mesh, material=materials, fixed=("lower_bottom",),
                      cases=(_pressed(tag="upper_top"),))  # fmt: skip
    block = deck.text.split("*ELSET, ELSET=upper\n")[1].split("*")[0]
    listed = [int(n) for line in block.splitlines() for n in line.split(",")]
    assert listed == list(range(upper[0] + 1, upper[1] + 1))
    assert deck.text.count("*MATERIAL, NAME=") == 2
    from anvilate.cae import _material_name

    for part, each in materials.items():
        assert f"*SOLID SECTION, ELSET={part}, MATERIAL={_material_name(each.name)}\n" in deck.text
    assert "ELSET=EALL, MATERIAL" not in deck.text
    bulk = solid_deck(mesh, material=materials, fixed=("lower_bottom",),
                      cases=(_pressed(tag="upper_top"),), format="bdf")  # fmt: skip
    cards = _cards(bulk.text)
    assert {int(c[1]): int(c[2]) for c in cards if c[0] == "PSOLID"} == {1: 1, 2: 2}
    pids = [int(c[2]) for c in cards if c[0] == "CTETRA"]
    assert pids == [1] * lower[1] + [2] * (upper[1] - upper[0])
    same = solid_deck(mesh, material={"lower": _STEEL, "upper": _STEEL}, fixed=("lower_bottom",),
                      cases=(_pressed(tag="upper_top"),))  # fmt: skip
    assert same.text.count("*MATERIAL, NAME=") == 1


@pytest.mark.parametrize(
    ("material", "message"),
    [
        ({"lower": _STEEL}, r"missing \['upper'\]"),
        ({"lower": _STEEL, "upper": _STEEL, "lid": _STEEL}, r"no such part \['lid'\]"),
        ({"lower": _STEEL, "upper": "steel"}, "material for part upper is a SolidMaterial"),
        (
            {"lower": _STEEL, "upper": _ALUMINIUM.model_copy(update={"name": _STEEL.name})},
            "two different materials are both named",
        ),
        ({}, "or for a joined mesh one per part name"),
    ],
)
def test_a_material_per_part_that_cannot_be_written_is_refused(material, message):
    with pytest.raises(ValueError, match=message):
        solid_deck(_two_plates(), material=material, fixed=("lower_bottom",),
                   cases=(_pressed(tag="upper_top"),))  # fmt: skip


def test_a_material_per_part_on_one_solid_is_refused():
    with pytest.raises(ValueError, match="this mesh is one solid"):
        solid_deck(_plate_mesh(), material={"plate": _STEEL}, fixed=("bottom",),
                   cases=(_pressed(),))  # fmt: skip


def test_a_tag_spelled_like_a_ties_own_set_is_refused():
    from anvilate.mesh import join_meshes

    plate = _plate_mesh()
    renamed = plate.__class__(**{**plate.__dict__, "faces": {**plate.faces,
                                 "T1SLAVE": plate.faces["top"]}})  # fmt: skip
    mesh = join_meshes({"a": renamed, "b": plate})
    with pytest.raises(ValueError, match="a name the deck gives a tie's own sets"):
        solid_deck(mesh, material=_STEEL, fixed=("a_bottom",), cases=(_pressed(tag="b_top"),),
                   ties=[("T1SLAVE", "b_bottom")])  # fmt: skip


@pytest.mark.parametrize(
    ("rollers", "message"),
    [
        ({"west": "w"}, "rollers maps a tag, or a pair of tags"),
        ({"west": "xyz"}, "or two of them; got 'west': 'xyz'"),
        ({"west": "xx"}, "got 'west': 'xx'"),
        ({("west", "west"): "z"}, r"got \('west', 'west'\)"),
        ({("west", "east"): "z"}, "share no node, so no edge"),
        ({("west", "lid"): "z"}, "'lid' is not a tag of this mesh"),
        ({"bottom": "z"}, r"\['bottom'\] is both fixed and a roller"),
        ({"lid": "x"}, "'lid' is not a tag of this mesh"),
        (["west"], "rollers maps a tag to the axis"),
    ],
)
def test_a_roller_that_cannot_be_written_is_refused(rollers, message):
    with pytest.raises(ValueError, match=message):
        solid_deck(_plate_mesh(), material=_STEEL, fixed=("bottom",), cases=(_pressed(),),
                   rollers=rollers)  # fmt: skip


def test_a_tag_calculix_cannot_name_or_tell_apart_is_refused():
    mesh = _plate_mesh()
    clash = dataclasses.replace(mesh, faces={**mesh.faces, "Bottom": mesh.faces["bottom"]})
    with pytest.raises(ValueError, match="'bottom' and 'Bottom' are one set to CalculiX"):
        solid_deck(clash, material=_STEEL, fixed=("bottom", "Bottom"), cases=(_pressed(),))
    reserved = dataclasses.replace(mesh, faces={**mesh.faces, "nall": mesh.faces["bottom"]})
    with pytest.raises(ValueError, match="tag 'nall' cannot name a CalculiX set"):
        solid_deck(reserved, material=_STEEL, fixed=("nall",), cases=(_pressed(),))


def test_a_material_and_a_load_state_what_a_deck_needs():
    with pytest.raises(ValueError, match="youngs_modulus is 200 mm; it is a positive"):
        SolidMaterial(name="x", source="y", youngs_modulus=Quantity.parse("200 mm"),
                      poissons_ratio=0.3)  # fmt: skip
    with pytest.raises(ValueError, match="less than 0.5"):
        SolidMaterial(name="x", source="y", youngs_modulus=Quantity.parse("200 GPa"),
                      poissons_ratio=0.5)  # fmt: skip
    with pytest.raises(ValueError, match="a pressure or a force, and exactly one"):
        FaceLoad(tag="top")
    with pytest.raises(ValueError, match="a pressure or a force, and exactly one"):
        FaceLoad(tag="top", pressure=Quantity.parse("1 MPa"),
                 force=(Quantity.parse("1 N"),) * 3)  # fmt: skip
    with pytest.raises(ValueError, match="pressure is 1 N; it is a"):
        FaceLoad(tag="top", pressure=Quantity.parse("1 N"))


def test_a_deck_whose_digest_is_not_its_text_is_refused():
    """The digest names the content, so a deck carrying another's is not that deck."""
    deck = solid_deck(_plate_mesh(), material=_STEEL, fixed=("bottom",), cases=(_pressed(),))
    with pytest.raises(ValueError, match="digest is not the SHA-256 of text"):
        type(deck).model_validate({**deck.model_dump(), "text": deck.text + "** edited\n"})


def _cards(text: str) -> list[list[str]]:
    """Each large-field card as its name and fields, continuation lines joined."""
    cards: list[list[str]] = []
    for line in text.splitlines():
        if line.startswith("$") or "*" not in line[:8]:
            continue
        fields = [line[8 + 16 * i : 24 + 16 * i].strip() for i in range(4)]
        if line.startswith("*"):
            cards[-1] += fields
        else:
            cards.append([line[:8].rstrip("* "), *fields])
    return cards


def test_the_bulk_data_deck_holds_the_same_mesh_order_support_and_load():
    """The same solid in bulk data: CTETRA in the QRG's Figure 9-69 order, the mesh's own."""
    mesh = _plate_mesh()
    deck = solid_deck(mesh, material=_STEEL, fixed=("bottom",), cases=(_pressed(),),
                      format="bdf")  # fmt: skip
    assert deck.format == "bdf" and "UNSOLVED INPUT" in deck.text.splitlines()[0]
    cards = _cards(deck.text)
    tetras = [c for c in cards if c[0] == "CTETRA"]
    assert len(tetras) == len(mesh.elements)
    assert [int(n) - 1 for n in tetras[0][3:13]] == mesh.elements[0].tolist()
    assert sum(c[0] == "GRID" for c in cards) == len(mesh.nodes_mm)
    material = next(c for c in cards if c[0] == "MAT1")
    assert float(material[2]) == 200e3 and material[3] == "" and float(material[4]) == 0.3
    held = {int(n) for c in cards if c[0] == "SPC1" for n in c[3:] if n}
    assert held == set(np.unique(mesh.faces["bottom"]) + 1)
    total = sum(np.array([float(v) for v in c[5:8]]) for c in cards if c[0] == "FORCE")
    assert total == pytest.approx([0, 0, -300 * 240], abs=1e-6)


@pytest.mark.parametrize(
    "load",
    [{"pressure": "0 MPa"}, {"force": ("0 N", "0 N", "0 N")}],
)
def test_a_zero_face_load_is_refused(load):
    """A zero load loads nothing; the bulk-data deck would name a LOAD set it never wrote."""
    from anvilate.cae import FaceLoad
    from anvilate.units import Quantity

    given = {k: Quantity.parse(v) if isinstance(v, str) else tuple(map(Quantity.parse, v))
             for k, v in load.items()}  # fmt: skip
    with pytest.raises(ValueError, match="the load on 'top' is zero"):
        FaceLoad(tag="top", **given)
