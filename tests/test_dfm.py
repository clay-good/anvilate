"""Geometric DFM rules measured on built solids, each finding held to a hand reading.

The parts are the catalog's examples and a few small solids built here, whose geometry is
known exactly: an L-shaped block has one sharp inside corner along z; an extrusion tapered
by 2° has 2° of draft on every side.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest

pytest.importorskip("build123d")

from anvilate.dfm import (  # noqa: E402
    DfmProcess,
    DfmThreshold,
    ProcessProfile,
    default_profile,
    screen_dfm,
)
from anvilate.features import Feature  # noqa: E402
from anvilate.geometry import BuiltGeometry, build_spec  # noqa: E402
from anvilate.refusal import RefusalError  # noqa: E402
from anvilate.scorecard import CheckStatus  # noqa: E402
from anvilate.spec import load_spec_yaml  # noqa: E402

_PARTS = Path(__file__).resolve().parents[1] / "examples" / "parts"


def _part(name: str) -> BuiltGeometry:
    return build_spec(load_spec_yaml((_PARTS / f"{name}.spec.yaml").read_text()))


def _solid(shape, name="block", **dims) -> BuiltGeometry:
    return BuiltGeometry(name=name, pattern="test/1", shape=shape, faces={}, dimensions_mm=dims)


def _l_block() -> BuiltGeometry:
    from build123d import Box, Pos

    # 40 × 40 × 10 with a 20 × 20 quarter removed: one concave edge along z, sharp
    return _solid(Box(40, 40, 10) - Pos(10, 10, 0) * Box(20, 20, 10), name="l-block")


# --- CNC milling ---------------------------------------------------------------------------


def test_a_sharp_inside_corner_along_the_tool_axis_is_radius_zero():
    (radius, _) = screen_dfm(_l_block(), default_profile(DfmProcess.CNC_MILLING),
                               tool_direction=(0, 0, 1))  # fmt: skip
    assert radius.status is CheckStatus.FAIL
    assert (
        "1 of 1 internal corner radii" in radius.detail and "sharp internal edge" in radius.detail
    )
    assert radius.comparison.measured.magnitude == 0.0
    assert "a practice default" in radius.detail


def test_a_corner_across_the_tool_axis_takes_no_cutter_radius():
    (radius, _) = screen_dfm(_l_block(), default_profile(DfmProcess.CNC_MILLING),
                               tool_direction=(1, 0, 0))  # fmt: skip
    assert radius.status is CheckStatus.PASS


def test_an_enclosure_pocket_is_judged_on_its_vertical_corners_only():
    enclosure = _part("enclosure")  # corner radius 6, wall 3: pocket corners of radius 3
    profile = default_profile(DfmProcess.CNC_MILLING)
    (radius, holes) = screen_dfm(enclosure, profile, tool_direction=(0, 0, 1))
    # four pocket corners about z; the floor-to-wall edges, across the axis, are not judged
    assert radius.status is CheckStatus.PASS and "all 4 internal corner radii" in radius.detail
    shop = profile.override("internal_radius_min", 4.0, source="shop: smallest pocket tool Ø8")
    (radius, _) = screen_dfm(enclosure, shop, tool_direction=(0, 0, 1))
    assert radius.status is CheckStatus.FAIL
    assert radius.comparison.measured.magnitude == pytest.approx(3.0, abs=1e-6)
    assert "shop: smallest pocket tool Ø8" in radius.detail
    assert radius.repair_hint is None  # the pocket radius is the part's, not this screen's
    assert holes.status is CheckStatus.PASS


def test_a_deep_hole_is_reported_by_its_ratio():
    plate = _part("mounting_plate")
    deep = Feature(tag="deep", kind="blind_hole", diameter_mm=3.0, depth_mm=36.0,
                   position_mm=(0.0, 0.0, 6.0), axis=(0.0, 0.0, 1.0))  # fmt: skip
    built = dataclasses.replace(plate, features=(*plate.features, deep))
    (_, holes) = screen_dfm(built, default_profile(DfmProcess.CNC_MILLING),
                              tool_direction=(0, 0, 1))  # fmt: skip
    assert holes.status is CheckStatus.FAIL and "deep (blind_hole" in holes.detail
    assert holes.comparison.measured.magnitude == pytest.approx(12.0)  # 36/3


# --- sheet metal ---------------------------------------------------------------------------


def test_bend_radius_against_thickness():
    bracket = _part("sheet_metal_bracket")  # inside radius 2, thickness 2: ratio 1
    profile = default_profile(DfmProcess.SHEET_METAL)
    (bend, _, _, _) = screen_dfm(bracket, profile)
    assert bend.status is CheckStatus.PASS
    brake = profile.override("bend_radius_ratio_min", 1.5, source="shop brake tooling list")
    (bend, _, _, _) = screen_dfm(bracket, brake)
    assert bend.status is CheckStatus.FAIL
    assert "an inside_radius of 3 mm meets the limit" in bend.detail  # 1.5 × 2 mm


def test_a_hole_too_close_to_a_bend():
    bracket = _part("sheet_metal_bracket")
    (a, _), _ = bracket.profile.bends[0]  # the first bend line at x = 28.26
    near = dataclasses.replace(bracket.profile, circles=((a + 5.0, 0.0, 4.0),))
    built = dataclasses.replace(bracket, profile=near)
    (_, to_bend, to_edge, _) = screen_dfm(built, default_profile(DfmProcess.SHEET_METAL))
    # edge of a Ø4 hole 5 mm from the bend: 3 mm, less the 2 mm inside radius, 0.5
    # thicknesses, under 2.5; the hole needs 2.5 × 2 + 2 = 7 mm
    assert to_bend.status is CheckStatus.FAIL
    assert to_bend.comparison.measured.magnitude == pytest.approx(0.5, abs=1e-9)
    assert "a hole edge needs 7 mm from a bend line" in to_bend.detail
    assert "3 mm from its nearest bend line" in to_bend.detail
    # 18 mm from the blank's long edge (y = ±20): 9 thicknesses
    assert to_edge.status is CheckStatus.PASS
    assert to_edge.comparison.measured.magnitude == pytest.approx(9.0, abs=1e-9)


def test_a_part_that_is_not_formed_is_refused_for_sheet_metal():
    with pytest.raises(RefusalError, match="not a formed sheet-metal part"):
        screen_dfm(_part("mounting_plate"), default_profile(DfmProcess.SHEET_METAL))


# --- injection molding and additive --------------------------------------------------------


def test_an_undrafted_box_fails_and_a_drafted_one_passes():
    from build123d import Rectangle, extrude

    enclosure = _part("enclosure")
    (draft, *_) = screen_dfm(enclosure, default_profile(DfmProcess.INJECTION_MOLDING),
                            pull_direction=(0, 0, 1))  # fmt: skip
    assert draft.status is CheckStatus.FAIL and draft.comparison.measured.magnitude == 0.0
    tapered = _solid(extrude(Rectangle(40, 30), amount=20, taper=2), name="tapered")
    (draft, *_) = screen_dfm(tapered, default_profile(DfmProcess.INJECTION_MOLDING),
                            pull_direction=(0, 0, 1))  # fmt: skip
    assert draft.status is CheckStatus.PASS
    assert draft.comparison.measured.magnitude == pytest.approx(2.0, abs=1e-6)


def test_an_upside_down_enclosure_has_a_floor_to_support():
    enclosure = _part("enclosure")
    profile = default_profile(DfmProcess.ADDITIVE)
    (upright, _) = screen_dfm(enclosure, profile, build_direction=(0, 0, 1))
    assert upright.status is CheckStatus.PASS
    (flipped, _) = screen_dfm(enclosure, profile, build_direction=(0, 0, -1))
    # built rim-down, the inside of the floor faces straight down: 0° above horizontal
    assert flipped.status is CheckStatus.FAIL
    assert flipped.comparison.measured.magnitude == pytest.approx(0.0, abs=1e-9)


# --- refusals ------------------------------------------------------------------------------


def test_each_process_needs_its_direction():
    with pytest.raises(RefusalError, match="tool_direction"):
        screen_dfm(_l_block(), default_profile(DfmProcess.CNC_MILLING))
    with pytest.raises(RefusalError, match="pull_direction"):
        screen_dfm(_l_block(), default_profile(DfmProcess.INJECTION_MOLDING))
    with pytest.raises(ValueError, match="build_direction"):
        screen_dfm(_l_block(), default_profile(DfmProcess.ADDITIVE),
                     build_direction=(0, 0, float("nan")))  # fmt: skip


def test_an_override_names_its_source_and_its_rule():
    profile = default_profile(DfmProcess.CNC_MILLING)
    with pytest.raises(RefusalError, match="source"):
        profile.override("internal_radius_min", 2.0, source=" ")
    with pytest.raises(RefusalError, match="no rule 'draft_min'"):
        profile.override("draft_min", 2.0, source="shop")
    assert all(t.practice_default for t in profile.thresholds)


@pytest.mark.parametrize("angle", [90.5, 360.0])
def test_an_angle_override_past_ninety_degrees_is_refused(angle):
    profile = default_profile(DfmProcess.INJECTION_MOLDING)
    with pytest.raises(RefusalError, match="0° to 90°"):
        profile.override("draft_min", angle, source="shop")
    assert profile.override("draft_min", 90.0, source="shop").threshold("draft_min").value == 90


def _built_profile(**update) -> ProcessProfile:
    """The milling profile with its corner threshold rebuilt from ``update``, the way one
    read back from JSON or written by hand arrives: through the constructor, not override."""
    base = default_profile(DfmProcess.CNC_MILLING)
    corner = base.threshold("internal_radius_min").model_dump() | update
    return ProcessProfile(process=base.process,
                          thresholds=(DfmThreshold(**corner), *base.thresholds[1:]))  # fmt: skip


@pytest.mark.parametrize(
    ("update", "match"),
    [
        # NaN compared false with every corner and the sharp L-block reported "within nan mm"
        ({"value": float("nan")}, "finite"),
        # inches relabelled, not converted: 0.04 was read as 0.04 mm
        ({"value": 0.04, "unit": "inch", "source": "shop", "practice_default": False}, "unit"),
        ({"value": -1.0}, "zero or positive"),
        ({"rule": "corner_min"}, "no DFM rule"),
        # a shop's figure labelled a practice default reads "a practice default" on the card
        ({"value": 4.0, "source": "shop standard MS-12"}, "practice default"),
    ],
)
def test_a_threshold_built_directly_is_held_to_what_override_holds(update, match):
    with pytest.raises(ValueError, match=match):
        _built_profile(**update)


def test_a_profile_holds_each_rule_once():
    base = default_profile(DfmProcess.CNC_MILLING)
    with pytest.raises(ValueError, match="internal_radius_min appears more than once"):
        ProcessProfile(process=base.process, thresholds=(*base.thresholds, base.thresholds[0]))


def test_a_profile_survives_a_json_round_trip_and_screens_the_same():
    profile = default_profile(DfmProcess.CNC_MILLING).override(
        "internal_radius_min", 4.0, source="shop standard MS-12"
    )
    assert ProcessProfile.model_validate_json(profile.model_dump_json()) == profile


def test_the_docs_page_states_the_defaults_the_code_bundles():
    page = (Path(__file__).resolve().parents[1] / "docs" / "dfm-rules.md").read_text()
    for process in DfmProcess:
        for t in default_profile(process).thresholds:
            unit = "°" if t.unit == "degree" else (" mm" if t.unit == "mm" else "")
            assert f"| `{t.rule}` |" in page and f"| {t.value:g}{unit} |" in page, t.rule


def test_die_casting_reads_draft_and_wall_uniformity():
    enclosure = _part("enclosure")  # wall 3, floor 3, thickness not declared
    profile = default_profile(DfmProcess.DIE_CASTING)
    (draft, walls) = screen_dfm(enclosure, profile, pull_direction=(0, 0, 1))
    assert draft.status is CheckStatus.FAIL
    assert walls.status is CheckStatus.PASS and walls.comparison.measured.magnitude == 1.0
    uneven = dataclasses.replace(enclosure, dimensions_mm={**enclosure.dimensions_mm,
                                                           "wall": 2.0, "floor": 5.0})  # fmt: skip
    (_, walls) = screen_dfm(uneven, profile, pull_direction=(0, 0, 1))
    assert walls.status is CheckStatus.FAIL
    assert walls.comparison.measured.magnitude == pytest.approx(2.5)  # 5/2


def test_a_rib_that_will_sink():
    """The spec's scenario: a 2.5 mm rib on a 2.5 mm wall against 0.6 fails, naming the
    1.5 mm rib that meets it."""
    enclosure = _part("enclosure")
    ribbed = dataclasses.replace(enclosure, dimensions_mm={**enclosure.dimensions_mm,
                                                           "wall": 2.5, "rib": 2.5})  # fmt: skip
    (_, _, rib) = screen_dfm(ribbed, default_profile(DfmProcess.INJECTION_MOLDING),
                             pull_direction=(0, 0, 1))  # fmt: skip
    assert rib.status is CheckStatus.FAIL
    assert rib.comparison.measured.magnitude == pytest.approx(1.0)
    assert "rib 2.5 mm on a 2.5 mm wall" in rib.detail
    assert "a rib of at most 1.5 mm meets the limit" in rib.detail


def test_walls_are_measured_on_the_solid_when_fewer_than_two_are_declared():
    """A tray, 2 mm walls on x, 5 mm on y, a 4 mm floor: the thickness map reads each wall
    under its face, a rim by its width and not its height, and the ratio is 5 / 2."""
    from build123d import Box, Pos

    tray = _solid(Box(40, 40, 10) - Pos(0, 0, 4) * Box(36, 30, 10), name="tray", wall=2.0)
    (_, walls) = screen_dfm(tray, default_profile(DfmProcess.DIE_CASTING),
                            pull_direction=(0, 0, 1))  # fmt: skip
    assert walls.status is CheckStatus.FAIL
    assert walls.comparison.measured.magnitude == pytest.approx(2.5)
    assert "thickest 5 mm" in walls.detail and "thinnest 2 mm" in walls.detail
    assert "walls are measured on the solid" in walls.detail
    even = _solid(Box(40, 40, 10) - Pos(0, 0, 2) * Box(36, 36, 10), name="even")
    (_, walls) = screen_dfm(even, default_profile(DfmProcess.DIE_CASTING),
                            pull_direction=(0, 0, 1))  # fmt: skip
    assert walls.status is CheckStatus.PASS
    assert walls.comparison.measured.magnitude == pytest.approx(1.0)


def test_a_wall_ratio_with_nothing_to_measure_is_not_evaluated():
    from build123d import Sphere

    casting = default_profile(DfmProcess.DIE_CASTING)
    (_, walls) = screen_dfm(_solid(Sphere(10), name="ball"), casting, pull_direction=(0, 0, 1))
    assert walls.status is CheckStatus.NOT_EVALUATED
    assert "has no planar face to measure one under" in walls.detail


def test_a_short_flange_against_the_brake():
    bracket = _part("sheet_metal_bracket")  # flanges 30, 50, 25 at t = 2: 15, 25, 12.5
    profile = default_profile(DfmProcess.SHEET_METAL)
    flange = screen_dfm(bracket, profile)[-1]
    assert flange.status is CheckStatus.PASS
    assert flange.comparison.measured.magnitude == pytest.approx(12.5)
    deep_die = profile.override("flange_length_min", 15.0, source="shop: 30 mm V-die")
    flange = screen_dfm(bracket, deep_die)[-1]
    assert flange.status is CheckStatus.FAIL and "flange_c 25 mm" in flange.detail


# --- CNC turning ---------------------------------------------------------------------------


@pytest.mark.parametrize(("height", "status"), [(60, CheckStatus.PASS), (100, CheckStatus.FAIL)])
def test_a_turned_part_is_judged_on_its_length_over_its_diameter(height, status):
    from build123d import Cylinder

    turning = default_profile(DfmProcess.CNC_TURNING)
    (slender,) = screen_dfm(_solid(Cylinder(10, height), name="pin"), turning,
                            tool_direction=(0, 0, 1))  # fmt: skip
    assert slender.status is status
    assert slender.comparison.measured.magnitude == pytest.approx(height / 20)
    assert "a practice default" in slender.detail
    if status is CheckStatus.FAIL:
        assert f"length {height:g} mm over diameter 20 mm" in slender.detail


def test_a_spindle_axis_off_the_coordinate_axes_is_refused():
    from build123d import Cylinder

    with pytest.raises(RefusalError, match="lies along x, y or z"):
        screen_dfm(_solid(Cylinder(10, 60)), default_profile(DfmProcess.CNC_TURNING),
                   tool_direction=(1, 1, 0))  # fmt: skip


@pytest.mark.parametrize(
    ("sample", "ratio", "status"),
    [
        ("violating", 6.0, CheckStatus.FAIL),
        ("passing", 3.0, CheckStatus.PASS),
    ],
)
@pytest.mark.parametrize(
    ("rotation", "direction"),
    [
        ((0, 0, 0), (0, 0, 1)),
        ((0, 0, 0), (0, 0, -1)),
        ((0, 90, 0), (1, 0, 0)),
        ((90, 0, 0), (0, -1, 0)),
    ],
)
def test_issue_27_step_sections(sample, ratio, status, rotation, direction):
    from build123d import Pos, Rot, import_step

    path = Path(__file__).parent / "fixtures" / "dfm" / "turning-sections" / f"{sample}.step"
    shape = Pos(12, -34, 56) * Rot(*rotation) * import_step(path)
    assert shape.is_valid and len(shape.solids()) == 1
    (entry,) = screen_dfm(_solid(shape), default_profile(DfmProcess.CNC_TURNING),
                         tool_direction=direction)  # fmt: skip
    assert entry.status is status
    assert entry.comparison.measured.magnitude == pytest.approx(ratio)
    assert entry.comparison.limit.magnitude == 4.0
    assert "workholding" in entry.detail
    if status is CheckStatus.FAIL:
        assert "section" in entry.detail
        assert "length 60 mm over diameter 10 mm" in entry.detail


def test_turning_sections_exclude_a_slender_bore():
    from build123d import Cylinder

    tube = Cylinder(20, 60) - Cylinder(1, 60)
    (entry,) = screen_dfm(_solid(tube), default_profile(DfmProcess.CNC_TURNING),
                         tool_direction=(0, 0, 1))  # fmt: skip
    assert entry.status is CheckStatus.PASS
    assert entry.comparison.measured.magnitude == pytest.approx(1.5)
    assert "all 2 length-to-diameter ratios" in entry.detail


@pytest.mark.parametrize(("limit", "status"), [(6.0, CheckStatus.PASS), (5.9, CheckStatus.FAIL)])
def test_turning_section_uses_shop_limit_including_equality(limit, status):
    from build123d import import_step

    path = Path(__file__).parent / "fixtures/dfm/turning-sections/violating.step"
    profile = default_profile(DfmProcess.CNC_TURNING).override(
        "slenderness_max", limit, source="shop turning setup"
    )
    (entry,) = screen_dfm(_solid(import_step(path)), profile, tool_direction=(0, 0, 1))
    assert entry.status is status
    assert entry.comparison.measured.magnitude == pytest.approx(6.0)
    assert entry.comparison.limit.magnitude == limit
    assert "shop turning setup" in entry.detail


def test_turning_retains_overall_ratio_across_short_sections():
    from build123d import Align, Cylinder, Pos

    # Each section is below 4, but overall length 100 / diameter 20 = 5.
    align = (Align.CENTER, Align.CENTER, Align.MIN)
    shape = Cylinder(10, 30, align=align)
    shape += Pos(0, 0, 30) * Cylinder(9, 40, align=align)
    shape += Pos(0, 0, 70) * Cylinder(10, 30, align=align)
    (entry,) = screen_dfm(_solid(shape), default_profile(DfmProcess.CNC_TURNING),
                         tool_direction=(0, 0, 1))  # fmt: skip
    assert entry.status is CheckStatus.FAIL
    assert entry.comparison.measured.magnitude == pytest.approx(5.0)
    # The two Ø20 sections must stay separate across the narrower middle section.
    assert "1 of 4 length-to-diameter ratios" in entry.detail


@pytest.mark.parametrize("split", ["axial", "angular"])
def test_split_cylindrical_faces_form_one_exterior_section(split, tmp_path):
    from build123d import Align, Axis, Box, Cylinder, Pos, SkipClean, export_step, import_step

    align = (Align.CENTER, Align.CENTER, Align.MIN)
    with SkipClean():
        if split == "axial":
            journal = Cylinder(5, 30, align=align).fuse(
                Pos(0, 0, 30) * Cylinder(5, 30, align=align)
            )
        else:
            half = Cylinder(5, 60, align=align) & Pos(0, 10, 30) * Box(20, 20, 80)
            journal = half.fuse(half.rotate(Axis.Z, 180))
        shape = journal.fuse(Pos(0, 0, -20) * Cylinder(20, 20, align=align))
    path = tmp_path / "split.step"
    export_step(shape, path)
    restored = import_step(path)
    assert restored.is_valid and len(restored.solids()) == 1
    assert sum(f.geom_type.name == "CYLINDER" for f in restored.faces()) == 3
    (entry,) = screen_dfm(_solid(restored), default_profile(DfmProcess.CNC_TURNING),
                         tool_direction=(0, 0, 1))  # fmt: skip
    assert entry.status is CheckStatus.FAIL
    assert entry.comparison.measured.magnitude == pytest.approx(6.0)
    assert "1 of 3 length-to-diameter ratios" in entry.detail


def test_partial_cylindrical_round_is_not_a_turning_section():
    from build123d import Align, Box, Cylinder, Pos

    align = (Align.CENTER, Align.CENTER, Align.MIN)
    half = Cylinder(5, 60, align=align) & Pos(0, 10, 30) * Box(20, 20, 80)
    shape = half + Pos(0, 0, -20) * Cylinder(20, 20, align=align)
    (entry,) = screen_dfm(_solid(shape), default_profile(DfmProcess.CNC_TURNING),
                         tool_direction=(0, 0, 1))  # fmt: skip
    assert entry.status is CheckStatus.PASS
    assert entry.comparison.measured.magnitude == pytest.approx(2.0)
    assert "all 2 length-to-diameter ratios" in entry.detail


def test_cylinders_across_the_spindle_are_not_turning_sections():
    from build123d import Rot

    shape = Rot(0, 90, 0) * _turning_sample("violating").shape
    (entry,) = screen_dfm(_solid(shape), default_profile(DfmProcess.CNC_TURNING),
                         tool_direction=(0, 0, 1))  # fmt: skip
    assert entry.status is CheckStatus.PASS
    assert entry.comparison.measured.magnitude == pytest.approx(0.5)
    assert "all 1 length-to-diameter ratios" in entry.detail


def test_a_wall_thinner_than_the_printer_builds_fails_and_powder_needs_no_support():
    from build123d import Box, Pos

    # 0.5 mm walls on x, 2 mm on y, a 2 mm floor
    shell = _solid(Box(20, 20, 10) - Pos(0, 0, 2) * Box(19, 16, 10), name="shell")
    (wall,) = screen_dfm(shell, default_profile(DfmProcess.POWDER_BED_FUSION))
    assert wall.status is CheckStatus.FAIL
    assert wall.comparison.measured.magnitude == pytest.approx(0.5)
    assert "a practice default" in wall.detail
    (_, extruded_wall) = screen_dfm(shell, default_profile(DfmProcess.ADDITIVE),
                                    build_direction=(0, 0, 1))  # fmt: skip
    assert extruded_wall.status is CheckStatus.FAIL


def test_a_card_separates_manufacturability_from_physics_and_keeps_both_verdicts():
    """validation-gauntlet: a DFM failure sits beside the physics checks, and a reader can
    filter one kind from the other. The filter is the failure-mode catalogue's own
    classification: a mode normally found in production."""
    from anvilate.scorecard import Scorecard
    from anvilate.screening import screen_spec

    spec = load_spec_yaml((_PARTS / "mounting_plate.spec.yaml").read_text())
    physics = screen_spec(spec)
    tight = default_profile(DfmProcess.CNC_MILLING).override(
        "internal_radius_min", 500.0, source="a test limit no corner meets"
    )
    findings = screen_dfm(build_spec(spec), tight, tool_direction=(0, 0, 1))
    assert any(f.status is CheckStatus.FAIL for f in findings)
    card = Scorecard(entries=(*physics.entries, *findings))
    assert card.manufacturability() == tuple(findings)
    assert card.physics() == physics.entries
    assert [e.status for e in card.physics()] == [e.status for e in physics.entries]
    assert physics.manufacturability() == ()


def test_the_pack_is_chosen_by_the_process_the_spec_declares():
    from anvilate.dfm import profile_for
    from anvilate.spec import ManufacturingProcess

    assert profile_for(ManufacturingProcess.SLS).process is DfmProcess.POWDER_BED_FUSION
    assert profile_for(ManufacturingProcess.FDM).process is DfmProcess.ADDITIVE
    assert profile_for("cnc_turning").process is DfmProcess.CNC_TURNING
    spec = load_spec_yaml((_PARTS / "mounting_plate.spec.yaml").read_text())
    assert profile_for(spec.manufacturing.process).process.value == str(spec.manufacturing.process)
    with pytest.raises(RefusalError, match="no DFM rule pack reads the process 'grinding'"):
        profile_for(ManufacturingProcess.GRINDING)


# --- every bundled rule, as an exchanged rule arrives --------------------------------------
#
# Design decision D6: a manufacturability rule crosses into this library as a cited rule, a
# part that violates it, a part that passes it, and the finding each must produce. This table
# is that shape for every rule already bundled, so a rule contributed that way lands as one
# row here, and a bundled rule nobody can show failing and passing is refused.


def _bracket(**dims: float) -> BuiltGeometry:
    """The Z bracket with some of its element_params, in mm, replaced."""
    text = (_PARTS / "sheet_metal_bracket.spec.yaml").read_text()
    for key, value in dims.items():
        text, n = re.subn(rf"(\n  {key}: {{magnitude: )[0-9.]+", rf"\g<1>{value}", text)
        assert n == 1, key
    return build_spec(load_spec_yaml(text))


def _bracket_hole(x_past_bend: float, y: float) -> BuiltGeometry:
    """The Z bracket with one Ø4 hole, ``x_past_bend`` mm along from its first bend line."""
    bracket = _part("sheet_metal_bracket")
    (a, _), _ = bracket.profile.bends[0]
    holed = dataclasses.replace(bracket.profile, circles=((a + x_past_bend, y, 4.0),))
    return dataclasses.replace(bracket, profile=holed)


def _plate_hole(depth: float) -> BuiltGeometry:
    plate = _part("mounting_plate")
    hole = Feature(tag="hole", kind="blind_hole", diameter_mm=3.0, depth_mm=depth,
                   position_mm=(0.0, 0.0, 6.0), axis=(0.0, 0.0, 1.0))  # fmt: skip
    return dataclasses.replace(plate, features=(*plate.features, hole))


def _enclosure(**dims: float) -> BuiltGeometry:
    enclosure = _part("enclosure")
    return dataclasses.replace(enclosure, dimensions_mm={**enclosure.dimensions_mm, **dims})


def _tapered() -> BuiltGeometry:
    from build123d import Rectangle, extrude

    return _solid(extrude(Rectangle(40, 30), amount=20, taper=2), name="tapered")


def _turning_sample(sample: str) -> BuiltGeometry:
    from build123d import import_step

    path = Path(__file__).parent / "fixtures" / "dfm" / "turning-sections" / f"{sample}.step"
    return _solid(import_step(path), name=sample)


def _shell(inner_x: float) -> BuiltGeometry:
    """A 20 × 20 × 10 cup with a 2 mm floor and walls of (20 - inner_x) / 2 on x, 2 mm on y."""
    from build123d import Box, Pos

    return _solid(Box(20, 20, 10) - Pos(0, 0, 2) * Box(inner_x, 16, 10), name="shell")


def _chamfered() -> BuiltGeometry:
    """A 20 × 20 × 10 block whose bottom edges are chamfered 4 across by 2 up: four planar
    faces looking down at 63° above horizontal."""
    from build123d import Axis, Box, chamfer

    box = Box(20, 20, 10)
    return _solid(chamfer(box.edges().group_by(Axis.Z)[0], length=4, length2=2), name="chamfered")


_UP = (0.0, 0.0, 1.0)
_DOWN = (0.0, 0.0, -1.0)

# (process, rule): (the part that violates it, the part that passes it, the direction keyword
# and, per part, its value). Each factory builds its part only when its row runs.
_SAMPLES = {
    (DfmProcess.CNC_MILLING, "internal_radius_min"):
        (_l_block, lambda: _part("enclosure"), "tool_direction", (_UP, _UP)),
    (DfmProcess.CNC_MILLING, "hole_depth_ratio_max"):
        (lambda: _plate_hole(36.0), lambda: _plate_hole(15.0), "tool_direction", (_UP, _UP)),
    (DfmProcess.CNC_TURNING, "slenderness_max"):
        (lambda: _turning_sample("violating"), lambda: _turning_sample("passing"),
         "tool_direction", (_UP, _UP)),
    (DfmProcess.SHEET_METAL, "bend_radius_ratio_min"):
        (lambda: _bracket(inside_radius=1.0), lambda: _part("sheet_metal_bracket"), None, None),
    (DfmProcess.SHEET_METAL, "hole_to_bend_min"):
        (lambda: _bracket_hole(5.0, 0.0), lambda: _bracket_hole(15.0, 0.0), None, None),
    (DfmProcess.SHEET_METAL, "hole_to_edge_min"):
        (lambda: _bracket_hole(15.0, 17.0), lambda: _bracket_hole(15.0, 0.0), None, None),
    (DfmProcess.SHEET_METAL, "flange_length_min"):
        (lambda: _bracket(flange_c=6.0), lambda: _part("sheet_metal_bracket"), None, None),
    (DfmProcess.INJECTION_MOLDING, "draft_min"):
        (lambda: _part("enclosure"), _tapered, "pull_direction", (_UP, _UP)),
    (DfmProcess.INJECTION_MOLDING, "wall_ratio_max"):
        (lambda: _enclosure(wall=2.0, floor=5.0), lambda: _part("enclosure"),
         "pull_direction", (_UP, _UP)),
    (DfmProcess.INJECTION_MOLDING, "rib_ratio_max"):
        (lambda: _enclosure(wall=2.5, rib=2.5), lambda: _enclosure(wall=2.5, rib=1.0),
         "pull_direction", (_UP, _UP)),
    (DfmProcess.DIE_CASTING, "draft_min"):
        (lambda: _part("enclosure"), _tapered, "pull_direction", (_UP, _UP)),
    (DfmProcess.DIE_CASTING, "wall_ratio_max"):
        (lambda: _enclosure(wall=2.0, floor=5.0), lambda: _part("enclosure"),
         "pull_direction", (_UP, _UP)),
    (DfmProcess.ADDITIVE, "overhang_min"):
        (lambda: _part("enclosure"), _chamfered, "build_direction", (_DOWN, _UP)),
    (DfmProcess.ADDITIVE, "wall_min"):
        (lambda: _shell(19.0), lambda: _shell(16.0), "build_direction", (_UP, _UP)),
    (DfmProcess.POWDER_BED_FUSION, "wall_min"):
        (lambda: _shell(19.0), lambda: _shell(16.0), None, None),
}  # fmt: skip


def test_every_bundled_rule_has_a_violating_and_a_passing_part():
    bundled = {(p, t.rule) for p in DfmProcess for t in default_profile(p).thresholds}
    assert set(_SAMPLES) == bundled, (
        f"without samples: {sorted(bundled - set(_SAMPLES))}; "
        f"samples for no bundled rule: {sorted(set(_SAMPLES) - bundled)}"
    )


@pytest.mark.parametrize("key", list(_SAMPLES), ids=lambda k: f"{k[0].value}-{k[1]}")
@pytest.mark.parametrize(("index", "expected"), [(0, CheckStatus.FAIL), (1, CheckStatus.PASS)],
                         ids=["violating", "passing"])  # fmt: skip
def test_a_rule_fails_its_violating_part_and_passes_its_passing_one(key, index, expected):
    process, rule = key
    factories = _SAMPLES[key][:2]
    direction, values = _SAMPLES[key][2:]
    kwargs = {direction: values[index]} if direction else {}
    entries = screen_dfm(factories[index](), default_profile(process), **kwargs)
    name = f"DFM {rule.replace('_', ' ')}: "
    (entry,) = [e for e in entries if e.name.startswith(name)]
    assert entry.status is expected, entry.detail
    if expected is CheckStatus.PASS:
        assert not entry.detail.startswith("no "), f"a pass with nothing judged: {entry.detail}"
