"""Tests for the DXF plate export (round-tripped through ezdxf)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from anvilate.export.dxf import Hole, Slot, export_plate_dxf, render_geometry_dxf
from anvilate.export.gate import authorize_export
from anvilate.units import Quantity


def _q(text: str) -> Quantity:
    return Quantity.parse(text)


# These tests are about geometry, not about the export gate — `tests/test_export_gate.py`
# owns that. An explicit override is the authorization a caller with no acceptance card
# can obtain, so it is the one that keeps this file's subject unchanged.
_AUTH = authorize_export(None, override=True)


def test_audited_base_plate_dxf_is_centered_semantic_and_deterministic():
    ezdxf = pytest.importorskip("ezdxf")
    from io import StringIO

    from anvilate.geometry import build_base_plate
    from anvilate.packs.structural import BasePlate

    plate = BasePlate(
        name="bp1",
        width=_q("300 mm"),
        depth=_q("240 mm"),
        axial_load=_q("200 kN"),
        concrete_strength=_q("25 MPa"),
        plate_thickness=_q("25 mm"),
        cantilever=_q("50 mm"),
        plate_material="ASTM-A36",
    )
    built = build_base_plate(plate)
    first = render_geometry_dxf(geometry=built, authorization=_AUTH)
    second = render_geometry_dxf(geometry=built, authorization=_AUTH)
    assert first == second

    doc = ezdxf.read(StringIO(first.decode("utf-8")))
    outline = list(doc.modelspace().query("LWPOLYLINE"))
    assert len(outline) == 1 and outline[0].dxf.layer == "OUTLINE"
    # pytest 9.2 refuses nested approx, so compare the points flattened.
    flat = [c for point in outline[0].get_points("xy") for c in point]
    assert flat == pytest.approx([-150, -120, 150, -120, 150, 120, -150, 120])


def test_audited_annular_cover_dxf_separates_profile_and_bore():
    ezdxf = pytest.importorskip("ezdxf")
    from io import StringIO

    from anvilate.geometry import build_cover_plate
    from anvilate.packs.industrial import CoverPlate

    built = build_cover_plate(
        CoverPlate(
            name="access-cover",
            pressure=_q("15 kPa"),
            thickness=_q("8 mm"),
            material="ASTM-A36",
            diameter=_q("300 mm"),
            hole_diameter=_q("80 mm"),
        )
    )
    data = render_geometry_dxf(geometry=built, authorization=_AUTH)
    doc = ezdxf.read(StringIO(data.decode("utf-8")))
    circles = list(doc.modelspace().query("CIRCLE"))
    assert [(circle.dxf.layer, circle.dxf.radius) for circle in circles] == [
        ("OUTLINE", 150),
        ("HOLES", 40),
    ]


def test_export_lug_outline_round_trips(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    # An 80 x 120 mm lug plate with a 25 mm pin hole 90 mm up, centred.
    out = export_plate_dxf(
        authorization=_AUTH,
        width=_q("80 mm"),
        height=_q("120 mm"),
        holes=[Hole(x=_q("40 mm"), y=_q("90 mm"), diameter=_q("25 mm"))],
        path=tmp_path / "lug.dxf",
    )
    assert out.exists()

    doc = ezdxf.readfile(out)
    msp = doc.modelspace()
    polylines = list(msp.query("LWPOLYLINE"))
    circles = list(msp.query("CIRCLE"))
    assert len(polylines) == 1
    assert len(circles) == 1
    # Profile and pierces land on separate named layers for the CNC controller.
    assert polylines[0].dxf.layer == "OUTLINE"
    assert circles[0].dxf.layer == "HOLES"
    # The plate outline is a closed 4-point rectangle spanning the plate.
    points = [(round(p[0]), round(p[1])) for p in polylines[0].get_points("xy")]
    assert points == [(0, 0), (80, 0), (80, 120), (0, 120)]
    # The hole circle sits where declared with the right radius.
    circle = circles[0]
    assert (round(circle.dxf.center.x), round(circle.dxf.center.y)) == (40, 90)
    assert circle.dxf.radius == pytest.approx(12.5)


def test_export_writes_an_optional_part_label(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    out = export_plate_dxf(
        authorization=_AUTH,
        width=_q("80 mm"),
        height=_q("120 mm"),
        holes=[],
        path=tmp_path / "labelled.dxf",
        label="PADEYE  ASTM-A36",
    )
    doc = ezdxf.readfile(out)
    texts = list(doc.modelspace().query("TEXT"))
    assert len(texts) == 1
    assert texts[0].dxf.text == "PADEYE  ASTM-A36"
    assert texts[0].dxf.layer == "TEXT"


def test_export_omits_text_when_no_label(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    out = export_plate_dxf(
        authorization=_AUTH,
        width=_q("80 mm"),
        height=_q("120 mm"),
        holes=[],
        path=tmp_path / "plain.dxf",
    )
    doc = ezdxf.readfile(out)
    assert list(doc.modelspace().query("TEXT")) == []


def test_export_draws_a_slotted_hole_as_an_obround(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    # A 40 mm-long, 16 mm-wide horizontal slot centred at (40, 60).
    out = export_plate_dxf(
        authorization=_AUTH,
        width=_q("80 mm"),
        height=_q("120 mm"),
        holes=[],
        slots=[Slot(x=_q("40 mm"), y=_q("60 mm"), length=_q("40 mm"), width=_q("16 mm"))],
        path=tmp_path / "slot.dxf",
    )
    doc = ezdxf.readfile(out)
    msp = doc.modelspace()
    # The slot is a closed 4-vertex polyline on the HOLES layer with two arc caps.
    obrounds = [p for p in msp.query("LWPOLYLINE") if p.dxf.layer == "HOLES"]
    assert len(obrounds) == 1
    verts = obrounds[0].get_points("xyb")
    assert obrounds[0].closed
    assert [round(b, 1) for _, _, b in verts] == [0.0, 1.0, 0.0, 1.0]  # two semicircle caps
    xs = [round(x) for x, _, _ in verts]
    assert min(xs) == 28 and max(xs) == 52  # straight run; caps add the 8 mm radius


def test_export_rejects_slot_outside_the_plate(tmp_path):
    pytest.importorskip("ezdxf")
    with pytest.raises(ValueError, match="falls outside"):
        export_plate_dxf(
            authorization=_AUTH,
            width=_q("80 mm"),
            height=_q("120 mm"),
            holes=[],
            slots=[Slot(x=_q("70 mm"), y=_q("60 mm"), length=_q("40 mm"), width=_q("16 mm"))],
            path=tmp_path / "bad_slot.dxf",
        )


def test_export_rejects_slot_length_not_over_width(tmp_path):
    pytest.importorskip("ezdxf")
    with pytest.raises(ValueError, match="length > width"):
        export_plate_dxf(
            authorization=_AUTH,
            width=_q("80 mm"),
            height=_q("120 mm"),
            holes=[],
            slots=[Slot(x=_q("40 mm"), y=_q("60 mm"), length=_q("16 mm"), width=_q("16 mm"))],
            path=tmp_path / "bad_slot.dxf",
        )


def test_export_rejects_hole_outside_the_plate(tmp_path):
    pytest.importorskip("ezdxf")
    with pytest.raises(ValueError, match="falls outside"):
        export_plate_dxf(
            authorization=_AUTH,
            width=_q("80 mm"),
            height=_q("120 mm"),
            holes=[Hole(x=_q("75 mm"), y=_q("90 mm"), diameter=_q("25 mm"))],
            path=tmp_path / "bad.dxf",
        )


def test_export_rejects_non_positive_plate(tmp_path):
    pytest.importorskip("ezdxf")
    with pytest.raises(ValueError, match="must be positive"):
        export_plate_dxf(
            authorization=_AUTH,
            width=_q("0 mm"),
            height=_q("120 mm"),
            holes=[],
            path=tmp_path / "empty.dxf",
        )


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_a_plate_length_that_is_no_number_is_refused_not_summed(bad, tmp_path):
    """`plate_cut_length` answered `nan mm` for a NaN width and `inf mm` for an infinite one:
    every guard here was `<= 0`, which a NaN passes. A Hole took a NaN diameter the same way,
    and the writer drew it."""
    from anvilate.export.dxf import plate_cut_length, plate_mass

    odd = Quantity(magnitude=bad, unit="mm")
    with pytest.raises(ValueError, match="width must be finite"):
        plate_cut_length(width=odd, height=_q("50 mm"))
    with pytest.raises(ValueError, match="thickness must be finite"):
        plate_mass(
            width=_q("100 mm"), height=_q("50 mm"), thickness=odd, density=_q("7850 kg/m**3")
        )
    with pytest.raises(ValueError, match="diameter must be finite"):
        Hole(x=_q("0 mm"), y=_q("0 mm"), diameter=odd)
    pytest.importorskip("ezdxf")
    with pytest.raises(ValueError, match=r"holes\[0\]\.x must be finite|x must be finite"):
        export_plate_dxf(
            authorization=_AUTH,
            width=_q("100 mm"),
            height=_q("50 mm"),
            holes=[Hole(x=odd, y=_q("0 mm"), diameter=_q("6 mm"))],
            path=tmp_path / "odd.dxf",
        )
    assert not (tmp_path / "odd.dxf").exists()


def test_bolt_circle_holes_places_evenly_on_the_circle():
    from math import cos, radians, sin

    from anvilate.export.dxf import bolt_circle_holes

    holes = bolt_circle_holes(
        center_x=_q("50 mm"),
        center_y=_q("50 mm"),
        bolt_circle_diameter=_q("100 mm"),
        hole_diameter=_q("10 mm"),
        count=4,
    )
    assert len(holes) == 4
    # Four holes on a 100 mm circle centred at (50, 50): at 0, 90, 180, 270 degrees.
    expected = [(100, 50), (50, 100), (0, 50), (50, 0)]
    for hole, (ex, ey) in zip(holes, expected, strict=True):
        assert hole.x.to("mm").magnitude == pytest.approx(ex, abs=1e-9)
        assert hole.y.to("mm").magnitude == pytest.approx(ey, abs=1e-9)
        assert hole.diameter.to("mm").magnitude == 10.0
    # Every hole sits exactly the pitch radius from the centre, at the start angle offset.
    offset = bolt_circle_holes(
        center_x=_q("0 mm"),
        center_y=_q("0 mm"),
        bolt_circle_diameter=_q("80 mm"),
        hole_diameter=_q("8 mm"),
        count=6,
        start_angle=30.0,
    )
    for i, hole in enumerate(offset):
        angle = radians(30.0 + 60.0 * i)
        assert hole.x.to("mm").magnitude == pytest.approx(40 * cos(angle), abs=1e-9)
        assert hole.y.to("mm").magnitude == pytest.approx(40 * sin(angle), abs=1e-9)
    with pytest.raises(ValueError, match="count must be at least 1"):
        bolt_circle_holes(
            center_x=_q("0 mm"),
            center_y=_q("0 mm"),
            bolt_circle_diameter=_q("80 mm"),
            hole_diameter=_q("8 mm"),
            count=0,
        )


def test_bolt_circle_holes_feed_the_plate_export(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")

    from anvilate.export.dxf import bolt_circle_holes, export_plate_dxf

    holes = bolt_circle_holes(
        center_x=_q("100 mm"),
        center_y=_q("100 mm"),
        bolt_circle_diameter=_q("140 mm"),
        hole_diameter=_q("14 mm"),
        count=8,
    )
    out = export_plate_dxf(
        authorization=_AUTH,
        width=_q("200 mm"),
        height=_q("200 mm"),
        holes=holes,
        path=tmp_path / "flange.dxf",
    )
    doc = ezdxf.readfile(out)
    circles = list(doc.modelspace().query("CIRCLE"))
    assert len(circles) == 8


def test_linear_hole_pattern_marches_along_the_pitch_line():
    from math import cos, radians, sin

    from anvilate.export.dxf import linear_hole_pattern

    row = linear_hole_pattern(
        start_x=_q("10 mm"),
        start_y=_q("10 mm"),
        hole_diameter=_q("6 mm"),
        count=4,
        pitch=_q("20 mm"),
    )
    assert [h.x.to("mm").magnitude for h in row] == pytest.approx([10, 30, 50, 70])
    assert all(h.y.to("mm").magnitude == pytest.approx(10) for h in row)
    # An angled row steps along the pitch direction.
    diag = linear_hole_pattern(
        start_x=_q("0 mm"),
        start_y=_q("0 mm"),
        hole_diameter=_q("6 mm"),
        count=3,
        pitch=_q("10 mm"),
        angle=45.0,
    )
    for i, h in enumerate(diag):
        assert h.x.to("mm").magnitude == pytest.approx(10 * i * cos(radians(45)), abs=1e-9)
        assert h.y.to("mm").magnitude == pytest.approx(10 * i * sin(radians(45)), abs=1e-9)
    with pytest.raises(ValueError, match="pitch must be positive"):
        linear_hole_pattern(
            start_x=_q("0 mm"),
            start_y=_q("0 mm"),
            hole_diameter=_q("6 mm"),
            count=3,
            pitch=_q("0 mm"),
        )


def test_grid_hole_pattern_fills_a_rectangular_array():
    from anvilate.export.dxf import grid_hole_pattern

    grid = grid_hole_pattern(
        origin_x=_q("0 mm"),
        origin_y=_q("0 mm"),
        hole_diameter=_q("6 mm"),
        columns=3,
        rows=2,
        x_pitch=_q("25 mm"),
        y_pitch=_q("30 mm"),
    )
    assert len(grid) == 6
    coords = [(h.x.to("mm").magnitude, h.y.to("mm").magnitude) for h in grid]
    assert coords == [(0, 0), (25, 0), (50, 0), (0, 30), (25, 30), (50, 30)]
    with pytest.raises(ValueError, match="columns and rows must be at least 1"):
        grid_hole_pattern(
            origin_x=_q("0 mm"),
            origin_y=_q("0 mm"),
            hole_diameter=_q("6 mm"),
            columns=0,
            rows=2,
            x_pitch=_q("25 mm"),
            y_pitch=_q("30 mm"),
        )


def test_plate_cut_length_sums_outline_holes_and_slots():
    from math import pi

    from anvilate.export.dxf import Hole, Slot, plate_cut_length

    # Bare rectangle: just the outline perimeter.
    assert plate_cut_length(width=_q("100 mm"), height=_q("80 mm")).to(
        "mm"
    ).magnitude == pytest.approx(2 * (100 + 80))
    # Outline + a round hole (pi*d) + an obround slot (2*(L-w) + pi*w).
    total = plate_cut_length(
        width=_q("100 mm"),
        height=_q("80 mm"),
        holes=[Hole(x=_q("50 mm"), y=_q("40 mm"), diameter=_q("20 mm"))],
        slots=[Slot(x=_q("30 mm"), y=_q("20 mm"), length=_q("40 mm"), width=_q("10 mm"))],
    )
    expected = 2 * (100 + 80) + pi * 20 + (2 * (40 - 10) + pi * 10)
    assert total.to("mm").magnitude == pytest.approx(expected, rel=1e-12)
    with pytest.raises(ValueError, match="plate width and height must be positive"):
        plate_cut_length(width=_q("0 mm"), height=_q("80 mm"))


def test_plate_mass_is_net_of_holes_and_slots():
    from math import pi

    from anvilate.export.dxf import Hole, Slot, plate_mass

    # Bare 100x80x5 steel plate: 8000 mm^2 * 5 mm * 7850 kg/m^3 = 0.314 kg.
    bare = plate_mass(
        width=_q("100 mm"), height=_q("80 mm"), thickness=_q("5 mm"), density=_q("7850 kg/m**3")
    )
    assert bare.to("kg").magnitude == pytest.approx(8000 * 5 * 1e-9 * 7850, rel=1e-12)
    # Holes and slots subtract their areas.
    net = plate_mass(
        width=_q("100 mm"),
        height=_q("80 mm"),
        thickness=_q("5 mm"),
        density=_q("7850 kg/m**3"),
        holes=[Hole(x=_q("50 mm"), y=_q("40 mm"), diameter=_q("20 mm"))],
        slots=[Slot(x=_q("30 mm"), y=_q("20 mm"), length=_q("40 mm"), width=_q("10 mm"))],
    )
    net_area = 8000 - pi * 20**2 / 4 - ((40 - 10) * 10 + pi * 10**2 / 4)
    assert net.to("kg").magnitude == pytest.approx(net_area * 5 * 1e-9 * 7850, rel=1e-12)
    assert net.to("kg").magnitude < bare.to("kg").magnitude
    with pytest.raises(ValueError, match="density must be a mass/volume"):
        plate_mass(
            width=_q("100 mm"), height=_q("80 mm"), thickness=_q("5 mm"), density=_q("7850 kg")
        )


def test_export_gear_blank_dxf_draws_the_reference_circles(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")

    from anvilate.analysis import (
        gear_outside_diameter,
        gear_pitch_diameter,
        gear_root_diameter,
    )
    from anvilate.export.dxf import export_gear_blank_dxf

    # A module-2, 20-tooth gear blank with a 12 mm bore.
    out = export_gear_blank_dxf(
        authorization=_AUTH,
        outside_diameter=gear_outside_diameter(module=_q("2 mm"), teeth=20),
        pitch_diameter=gear_pitch_diameter(module=_q("2 mm"), teeth=20),
        root_diameter=gear_root_diameter(module=_q("2 mm"), teeth=20),
        bore_diameter=_q("12 mm"),
        path=tmp_path / "gear.dxf",
        label="m2 z20",
    )
    assert out.exists()
    doc = ezdxf.readfile(out)
    circles = list(doc.modelspace().query("CIRCLE"))
    # Outside, bore, pitch, and root -> four concentric circles.
    assert len(circles) == 4
    radii = sorted(c.dxf.radius for c in circles)
    assert radii == pytest.approx([6.0, 17.5, 20.0, 22.0])  # bore, root, pitch, outside


def test_export_gear_blank_dxf_rejects_bad_diameter_order(tmp_path):
    pytest.importorskip("ezdxf")

    from anvilate.export.dxf import export_gear_blank_dxf

    with pytest.raises(ValueError, match="outside > pitch > root > bore"):
        export_gear_blank_dxf(
            authorization=_AUTH,
            outside_diameter=_q("40 mm"),
            pitch_diameter=_q("44 mm"),  # pitch above outside -> invalid
            root_diameter=_q("35 mm"),
            bore_diameter=_q("12 mm"),
            path=tmp_path / "bad.dxf",
        )


def test_export_rounds_the_plate_corners_with_quarter_arcs(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    from math import pi, tan

    out = export_plate_dxf(
        authorization=_AUTH,
        width=_q("80 mm"),
        height=_q("120 mm"),
        holes=[],
        corner_radius=_q("10 mm"),
        path=tmp_path / "rounded.dxf",
    )
    doc = ezdxf.readfile(out)
    outline = doc.modelspace().query("LWPOLYLINE")[0]
    assert outline.closed
    points = outline.get_points("xyb")
    # Eight vertices: a straight edge then a quarter-arc at each corner, CCW.
    coords = [(round(p[0]), round(p[1])) for p in points]
    assert coords == [
        (10, 0),
        (70, 0),
        (80, 10),
        (80, 110),
        (70, 120),
        (10, 120),
        (0, 110),
        (0, 10),
    ]
    # Alternate segments carry the 90-degree arc bulge tan(pi/8); edges are straight.
    bulges = [p[2] for p in points]
    for i, bulge in enumerate(bulges):
        expected = tan(pi / 8) if i % 2 == 1 else 0.0
        assert bulge == pytest.approx(expected, abs=1e-12)


def test_export_rejects_an_oversized_corner_radius(tmp_path):
    pytest.importorskip("ezdxf")
    with pytest.raises(ValueError, match="corner_radius .* under half the shorter"):
        export_plate_dxf(
            authorization=_AUTH,
            width=_q("80 mm"),
            height=_q("120 mm"),
            holes=[],
            corner_radius=_q("40 mm"),
            path=tmp_path / "bad.dxf",
        )


def test_plate_cut_length_and_mass_account_for_rounded_corners():
    from math import pi

    from anvilate.export.dxf import plate_cut_length, plate_mass

    # Each rounded corner swaps 2r of straight edge for a quarter arc pi*r/2:
    # the outline shortens by (8 - 2*pi)*r in total.
    rounded = plate_cut_length(width=_q("100 mm"), height=_q("80 mm"), corner_radius=_q("10 mm"))
    assert rounded.to("mm").magnitude == pytest.approx(
        2 * (100 + 80) - (8 - 2 * pi) * 10, rel=1e-12
    )
    # A zero radius is exactly the sharp-cornered perimeter.
    sharp = plate_cut_length(width=_q("100 mm"), height=_q("80 mm"), corner_radius=_q("0 mm"))
    assert sharp.to("mm").magnitude == pytest.approx(2 * (100 + 80), rel=1e-12)
    # The mass loses the four corner cut-offs, (4 - pi)*r^2 of area.
    mass = plate_mass(
        width=_q("100 mm"),
        height=_q("80 mm"),
        thickness=_q("5 mm"),
        density=_q("7850 kg/m**3"),
        corner_radius=_q("10 mm"),
    )
    expected_area = 100 * 80 - (4 - pi) * 10**2
    assert mass.to("kg").magnitude == pytest.approx(expected_area * 5 * 1e-9 * 7850, rel=1e-12)


def test_a_plate_its_cut_outs_consume_is_refused_rather_than_weighed():
    """The mass is density times *net* area, so a plate whose holes remove all of it has a
    mass of zero or less — a number in kilograms that no plate has.

    The refusal was never executed by anything. Pinned by its boundary: a cut-out pattern
    just inside the limit still weighs something, and one just past it is refused.
    """
    from math import pi

    from anvilate.export.dxf import plate_mass

    plate = {
        "width": _q("100 mm"),
        "height": _q("100 mm"),
        "thickness": _q("5 mm"),
        "density": _q("7850 kg/m**3"),
    }
    # One hole whose area is just under, then just over, the 10 000 mm² plate.
    under = 2.0 * (10000.0 * 0.999 / pi) ** 0.5
    over = 2.0 * (10000.0 * 1.001 / pi) ** 0.5
    assert (
        plate_mass(**plate, holes=[Hole(diameter=_q(f"{under} mm"), x=_q("0 mm"), y=_q("0 mm"))])
        .to("kg")
        .magnitude
        > 0
    )
    with pytest.raises(ValueError, match="net area is not positive"):
        plate_mass(**plate, holes=[Hole(diameter=_q(f"{over} mm"), x=_q("0 mm"), y=_q("0 mm"))])
    # And through the slots, which subtract a different shape and so are a separate path.
    with pytest.raises(ValueError, match="net area is not positive"):
        plate_mass(
            **plate,
            slots=[
                Slot(
                    length=_q("200 mm"),
                    width=_q("99 mm"),
                    x=_q("0 mm"),
                    y=_q("0 mm"),
                    angle=0.0,
                )
            ],
        )


def test_the_gdt_writer_handles_every_stroke_the_union_declares():
    """`export/dxf.py` raises `TypeError: unknown stroke primitive` after its isinstance
    chain, excused as unreachable because "the stroke union is closed".

    The excuse is true and the fact it rests on is not held by anything: `Stroke` is a union
    in `export/fcf.py`, and a fourth member added there would make the refusal reachable and
    every frame carrying one silently undrawn. So the union's members are read from the
    annotation and each one must be named in the writer's chain.
    """
    import inspect
    import typing

    from anvilate.export import dxf, fcf

    members = typing.get_args(fcf.Stroke)
    assert len(members) >= 3, f"the Stroke union has {len(members)} members"
    source = inspect.getsource(dxf)
    for member in members:
        assert f"isinstance(stroke, {member.__name__})" in source, (
            f"{member.__name__} is a Stroke and the DXF writer's chain does not name it, so "
            "a frame carrying one raises 'unknown stroke primitive' at export"
        )


def test_a_hole_with_no_size_is_refused_before_it_reaches_a_drawing():
    """A negative diameter wrote `radius = -5.0` into the DXF a shop cuts from.

    `export_plate_dxf` checks each feature against the plate — and that check cannot stand in
    for this one. It is `cx - radius >= 0 and cx + radius <= w`, which a *negative* radius
    satisfies **more easily** than a real one: a Ø-10 mm hole at (50, 50) tests 55 and 45, both
    comfortably inside, so the guard that exists let it through and ezdxf wrote a CIRCLE with a
    negative radius — an entity no reader is required to accept. A zero diameter passed the
    same way and wrote a radius-0 circle.

    Three of the four ways to get a `Hole` already refused it: each pattern helper checks the
    diameter it is handed. The unguarded one was the way the docstrings tell a caller to build
    a plate — construct a `Hole`, pass it to the writer — so the rule belongs on the model,
    where all four paths meet.
    """
    for bad in ("-10 mm", "0 mm", "-1 um"):
        with pytest.raises(ValueError, match="hole diameter must be positive"):
            Hole(x=_q("50 mm"), y=_q("50 mm"), diameter=_q(bad))
    Hole(x=_q("50 mm"), y=_q("50 mm"), diameter=_q("10 mm"))  # and a real one is fine

    # A slot's length and width were checked by the writer and not by the model, so a slot
    # handed to anything else was unguarded in the same way.
    for field, kwargs in (
        ("width", {"length": _q("30 mm"), "width": _q("0 mm")}),
        ("width", {"length": _q("30 mm"), "width": _q("-8 mm")}),
        ("length", {"length": _q("0 mm"), "width": _q("8 mm")}),
    ):
        with pytest.raises(ValueError, match=f"slot {field} must be positive"):
            Slot(x=_q("50 mm"), y=_q("50 mm"), **kwargs)

    # The relational rule stays in the writer, because it is about the pair rather than a field.
    with pytest.raises(ValueError, match="needs length > width > 0"):
        export_plate_dxf(
            width=_q("100 mm"),
            height=_q("100 mm"),
            holes=[],
            slots=[Slot(x=_q("50 mm"), y=_q("50 mm"), length=_q("8 mm"), width=_q("8 mm"))],
            path="unused.dxf",
            authorization=authorize_export(None, override=True),
        )


def test_a_feature_dimension_that_is_not_a_length_is_refused_by_the_model_too():
    """`_mm` in the writer says this, and said it only there. A `Hole` carrying a mass reached
    every other consumer of the model unremarked."""
    for bad in ("3 kg", "5 N", "2 deg"):
        with pytest.raises(ValueError, match="hole diameter must be a .length. quantity"):
            Hole(x=_q("50 mm"), y=_q("50 mm"), diameter=_q(bad))


def test_model_copy_cannot_put_a_sizeless_hole_back():
    """`model_copy` does not re-run field validators, so the rule above would hold only until
    somebody copied a good hole into a bad one. Both models are `RevalidatedModel` for that
    reason — the same decision this repository has already made for its spec models."""
    good = Hole(x=_q("50 mm"), y=_q("50 mm"), diameter=_q("10 mm"))
    with pytest.raises(ValueError, match="hole diameter must be positive"):
        good.model_copy(update={"diameter": _q("-10 mm")})

    slot = Slot(x=_q("50 mm"), y=_q("50 mm"), length=_q("30 mm"), width=_q("8 mm"))
    with pytest.raises(ValueError, match="slot width must be positive"):
        slot.model_copy(update={"width": _q("0 mm")})


def test_a_vertical_slot_is_drawn_as_tall_as_it_was_asked_for(tmp_path):
    """The vertical case put its bulges on the long sides, so the caps came out flat.

    A DXF bulge belongs to the segment that *starts* at its vertex. The vertical vertices were
    the horizontal ones with x and y swapped, which moves the corners correctly and leaves each
    bulge on the segment it was already on — the two semicircles landed on the long sides and
    the end caps became straight lines. A 10 x 40 slot was drawn as a **40 x 30 lens**: four
    times too wide, 10 mm short, bulging ±15 mm either side of where the slot belongs.

    **The vertices alone cannot show this**, which is why it survived: their bounding box is
    10 x 30 either way, and only the arcs differ. So this flattens the polyline the way any
    reader does and measures the path that gets cut.

    Found by rendering a plate and looking at it.
    """
    ezdxf = pytest.importorskip("ezdxf")
    from ezdxf.path import make_path

    out = tmp_path / "slots.dxf"
    export_plate_dxf(
        width=_q("200 mm"),
        height=_q("200 mm"),
        holes=[],
        slots=[
            Slot(
                x=_q("60 mm"), y=_q("100 mm"), length=_q("40 mm"), width=_q("10 mm"), vertical=True
            ),
            Slot(x=_q("140 mm"), y=_q("100 mm"), length=_q("40 mm"), width=_q("10 mm")),
        ],
        path=out,
        authorization=authorize_export(None, override=True),
    )
    drawn = []
    for entity in ezdxf.readfile(out).modelspace():
        if entity.dxftype() != "LWPOLYLINE" or entity.dxf.layer != "HOLES":
            continue
        points = list(make_path(entity).flattening(0.01))
        xs = [p.x for p in points]
        ys = [p.y for p in points]
        drawn.append((max(xs) - min(xs), max(ys) - min(ys)))
    vertical, horizontal = sorted(drawn, key=lambda wh: wh[0])

    assert vertical == pytest.approx((10.0, 40.0), abs=0.05), (
        f"the vertical slot is drawn {vertical[0]:.1f} x {vertical[1]:.1f}; a 10 x 40 slot "
        f"has to be 10 wide and 40 tall"
    )
    assert horizontal == pytest.approx((40.0, 10.0), abs=0.05), horizontal


def test_a_vertical_slot_cannot_be_drawn_off_the_plate_the_check_let_it_onto(tmp_path):
    """The bounds check and the writer have to be about the same shape.

    `export_plate_dxf` tests a slot against the plate with the *intended* half-extents. While
    the drawn shape was a lens four times too wide, a 10 x 60 vertical slot centred 8 mm from
    the left edge passed on its envelope of x 3..13 and was drawn spanning x −22..38 — 22 mm
    off the edge of the plate, in a file a shop cuts from.

    So the property is the two agreeing: whatever the writer accepts, it draws inside.
    """
    ezdxf = pytest.importorskip("ezdxf")
    from ezdxf.path import make_path

    out = tmp_path / "edge.dxf"
    export_plate_dxf(
        width=_q("100 mm"),
        height=_q("100 mm"),
        holes=[],
        slots=[
            Slot(x=_q("8 mm"), y=_q("50 mm"), length=_q("60 mm"), width=_q("10 mm"), vertical=True)
        ],
        path=out,
        authorization=authorize_export(None, override=True),
    )
    for entity in ezdxf.readfile(out).modelspace():
        if entity.dxftype() != "LWPOLYLINE" or entity.dxf.layer != "HOLES":
            continue
        points = list(make_path(entity).flattening(0.01))
        assert min(p.x for p in points) >= -0.05, (
            "the writer accepted this slot and drew it off the left edge of the plate"
        )
        assert max(p.x for p in points) <= 100.05
        assert min(p.y for p in points) >= -0.05
        assert max(p.y for p in points) <= 100.05


# --- Reproducibility of every published artifact -----------------------------------------
#
# `test_the_same_tolerances_give_the_same_bytes` in tests/test_geometry.py writes a STEP
# twice in ONE process and compares the bytes. The attestation suite says why that is not
# the claim anyone cares about: "Comparing two digests inside one process is nearly a
# tautology: it shares the module state, the dict insertion orders, and one PYTHONHASHSEED."
# Three surfaces are already held across processes -- the attestation digest, a bundle
# digest, and a report -- and the exported FILES were not, in any format.


def _artifact_digests(out_dir: Path) -> dict[str, str]:
    """Export every published artifact once, as ``{artifact: sha256}``.

    Run in a subprocess by the test below, so the digests come from a fresh interpreter
    with its own hash seed. Keyed on the CLI's own ``_ARTIFACTS``, so a format added there
    joins this sweep rather than being quietly left out of it.
    """
    import contextlib
    import hashlib
    import io
    import sys

    from anvilate.cli import _ARTIFACTS, main

    #: Which artifacts `--output` names a path for, and the extension each demands. The
    #: rest are refused an `--output` and carry their content in the result document.
    written = {"step": ".step", "3mf": ".3mf", "ifc": ".ifc", "review-package": ""}
    spec = "examples/base_plate.spec.yaml"

    def digest_of(path: Path) -> str:
        if path.is_dir():
            running = hashlib.sha256()
            for found in sorted(p for p in path.rglob("*") if p.is_file()):
                running.update(str(found.relative_to(path)).encode())
                running.update(found.read_bytes())
            return running.hexdigest()
        return hashlib.sha256(path.read_bytes()).hexdigest()

    digests: dict[str, str] = {}
    for artifact in sorted(_ARTIFACTS):
        argv = ["anvilate", "export", spec, "--artifact", artifact]
        target: Path | None = None
        if artifact in written:
            target = out_dir / f"{artifact}{written[artifact]}"
            argv += ["--output", str(target)]
        else:
            argv += ["--format", "json"]
        printed = io.StringIO()
        saved = sys.argv
        sys.argv = argv
        try:
            with contextlib.redirect_stdout(printed):
                try:
                    main()
                except SystemExit:
                    pass
        finally:
            sys.argv = saved
        if target is not None:
            digests[artifact] = digest_of(target) if target.exists() else "WROTE NOTHING"
        else:
            # The DXF text and the QIF document are carried in the result document -- the
            # bytes are in there, so hashing it hashes the artifact.
            digests[artifact] = hashlib.sha256(printed.getvalue().encode()).hexdigest()
    return digests


def test_every_published_artifact_reproduces_across_hash_seeds():
    """Identical inputs, two interpreters, two hash seeds, same bytes for every format.

    Python randomizes string hashing per process, so anything that walks a set or an
    unordered mapping on its way into a file writes a different file each run. These files'
    digests are recorded in manifests and bundles, which makes byte reproducibility a
    property the library's own provenance depends on.

    The three writers that embed a time pin it (`export/ifc.py` `_TIMESTAMP`,
    `export/threemf.py` `_EPOCH`, and the STEP `FILE_NAME` header), which is what makes
    this answerable at all; the test below holds those pins directly, because two runs
    seconds apart can agree on a clock by luck and that is a race, not a gate.
    """
    import json
    import os
    import subprocess
    import sys

    from anvilate.cli import _ARTIFACTS

    script = (
        "import json, pathlib, sys, tempfile; sys.path.insert(0, 'tests');"
        "from test_export import _artifact_digests;"
        "print(json.dumps(_artifact_digests(pathlib.Path(tempfile.mkdtemp()))))"
    )
    root = Path(__file__).resolve().parent.parent
    runs = []
    for seed in ("911", "70003"):
        done = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            check=True,
            cwd=str(root),
            env=os.environ | {"PYTHONHASHSEED": seed, "PYTHONPATH": "src"},
        )
        runs.append(json.loads(done.stdout.strip().splitlines()[-1]))

    first, second = runs
    # The population, before the claim about it: every published format, each one actually
    # written. A sweep that exported nothing would otherwise pass by agreeing on nothing.
    assert set(first) == set(_ARTIFACTS), (
        f"the sweep covered {sorted(first)}, the CLI publishes {sorted(_ARTIFACTS)}"
    )
    empty = sorted(name for name, value in first.items() if value == "WROTE NOTHING")
    assert not empty, f"these artifacts wrote nothing, so their digest proves nothing: {empty}"

    differing = sorted(name for name in first if first[name] != second[name])
    assert not differing, (
        "these artifacts depend on the interpreter's hash seed, so their recorded digest "
        f"cannot be reproduced: {differing}"
    )


def test_the_writers_that_embed_a_time_pin_it(tmp_path):
    """A pinned clock, held where a byte comparison would be a race.

    Two exports seconds apart can land in the same second and agree by luck, so the test
    above cannot be trusted to catch a writer that switched to the wall clock. These are
    the sentinels themselves: STEP and IFC name a fixed instant in their header, and every
    3MF zip entry carries the ZIP epoch. If a writer starts stamping `datetime.now()`, the
    sentinel goes missing and this fails on the first run, whatever the clock said.
    """
    import zipfile

    from anvilate.cli import main

    pinned = "2000-01-01T00:00:00"
    for artifact, suffix in (("step", ".step"), ("ifc", ".ifc"), ("3mf", ".3mf")):
        target = tmp_path / f"part{suffix}"
        argv = [
            "anvilate", "export", "examples/base_plate.spec.yaml",
            "--artifact", artifact, "--output", str(target),
        ]  # fmt: skip
        saved = sys.argv
        sys.argv = argv
        try:
            try:
                main()
            except SystemExit:
                pass
        finally:
            sys.argv = saved
        assert target.exists(), f"{artifact} wrote nothing, so this proves nothing"
        if artifact == "3mf":
            with zipfile.ZipFile(target) as bundle:
                stamps = {entry.date_time for entry in bundle.infolist()}
            assert stamps == {(1980, 1, 1, 0, 0, 0)}, (
                f"a 3MF entry carries a live clock, not the ZIP epoch: {sorted(stamps)}"
            )
        else:
            assert pinned in target.read_text(errors="replace"), (
                f"the {artifact} header no longer carries the pinned instant {pinned}"
            )
