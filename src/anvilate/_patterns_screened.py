"""Builders and registrations for elements a pack already screens and nothing drew.

Each draws from fields the element already declares, or from the bundled table its
designation names. Where the screen never needed a dimension the drawing does (how high a
lug's hole stands, which bearing this is), the element takes it as an optional field and
the build is refused, naming it, when it is absent: a shape is never guessed.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from . import features, geometry
from ._patterns_parts import (
    _X,
    _Y,
    _built,
    _cuts,
    _flat_cuts,
    _low,
    _mm,
    _refuse,
    _ring,
    _rounded_rectangle,
)
from .geometry import BuiltGeometry, FlatProfile, GeometryError
from .packs.hydraulics import PipeRun
from .packs.machinery import (
    HelicalCompressionSpring,
    RollingBearing,
    ShaftKey,
    SpurGearMesh,
)
from .packs.structural import (
    BeamColumnMember,
    BeamMember,
    ColumnMember,
    GussetPlate,
    LiftingLug,
    ShearPlate,
    TensionMember,
)
from .patterns import Pattern, register

__all__: list[str] = []


def _needs(element: str, field: str, what: str) -> GeometryError:
    return GeometryError(
        f"{element} is drawn from {what}, and this one does not state it; add "
        f"element_params.{field}",
        action="declare",
        subject=f"the {element} element_params.{field}",
        source=f"the drawing or catalog page the {element.replace('_', ' ')} was taken from",
    )


def build_lifting_lug(lug: LiftingLug, name: str, params: Mapping[str, Any]) -> BuiltGeometry:
    """A plate standing on z = 0 with a round top concentric with its pin hole."""
    geometry._kernel()

    from build123d import Align, Box, Cylinder, Pos, Rot

    tag = "lifting_lug"
    if lug.hole_height is None:
        raise _needs(tag, "hole_height", "the height of its pin hole above its base")
    width, thickness = _mm(lug.width, "width", tag), _mm(lug.thickness, "thickness", tag)
    hole = _mm(lug.hole_diameter, "hole_diameter", tag)
    height = _mm(lug.hole_height, "hole_height", tag)
    if hole >= width:
        raise _refuse(
            f"hole_diameter ({hole:g} mm) must be below width ({width:g} mm)",
            element=tag,
            field="hole_diameter",
        )
    body = Box(width, thickness, height, align=(Align.CENTER, Align.CENTER, Align.MIN))
    crown = Pos(0, 0, height) * Rot(90, 0, 0) * Cylinder(width / 2, thickness)
    host = features.Host(
        "the lug's face",
        (0.0, -thickness / 2, height),
        _X,
        (0.0, 0.0, 1.0),
        (0.0, -1.0, 0.0),
        thickness,
        radius=width / 2,
    )
    shape, cut = features.apply(body + crown, host, [features.through_hole("pin", 0.0, 0.0, hole)])
    dimensions = {
        "width": width,
        "thickness": thickness,
        "hole_diameter": hole,
        "hole_height": height,
        "height": height + width / 2,
    }
    # The lug's face is the x-z plane: a rectangle to the hole's height, a half disc above.
    profile = FlatProfile(
        outline=(
            (-width / 2, 0.0, 0.0),
            (width / 2, 0.0, 0.0),
            (width / 2, height, 1.0),
            (-width / 2, height, 0.0),
        ),
        circles=((0.0, height, hole),),
    )
    return _built(lug, tag, shape, dimensions, cut, profile=profile)


def build_shaft_key(key: ShaftKey, name: str, params: Mapping[str, Any]) -> BuiltGeometry:
    """A parallel key lying on z = 0: its length along x, its width along y."""
    geometry._kernel()

    from build123d import Box

    tag = "shaft_key"
    width, height = _mm(key.key_width, "key_width", tag), _mm(key.key_height, "key_height", tag)
    length = _mm(key.key_length, "key_length", tag)
    dimensions = {"key_length": length, "key_width": width, "key_height": height}
    return _built(key, tag, Box(length, width, height, align=_low()), dimensions, name=name)


def build_spring(
    spring: HelicalCompressionSpring, name: str, params: Mapping[str, Any]
) -> BuiltGeometry:
    """An envelope: the tube a compression spring occupies at its free length."""
    geometry._kernel()
    tag = "helical_compression_spring"
    wire = _mm(spring.wire_diameter, "wire_diameter", tag)
    mean = _mm(spring.mean_coil_diameter, "mean_coil_diameter", tag)
    free = _mm(spring.free_length, "free_length", tag)
    if wire >= mean:
        raise _refuse(
            f"wire_diameter ({wire:g} mm) must be below mean_coil_diameter ({mean:g} mm)",
            element=tag,
            field="wire_diameter",
        )
    dimensions = {
        "outer_diameter": mean + wire,
        "inner_diameter": mean - wire,
        "free_length": free,
        "wire_diameter": wire,
    }
    shape = _ring(mean + wire, mean - wire, free)
    return _built(spring, tag, shape, dimensions, envelope=True, name=name)


def build_rolling_bearing(
    bearing: RollingBearing, name: str, params: Mapping[str, Any]
) -> BuiltGeometry:
    """An envelope: the ring a bearing occupies, from its ISO 15 boundary dimensions."""
    from .standards.bearings import default_bearing_table

    geometry._kernel()
    tag = "rolling_bearing"
    if bearing.designation is None:
        raise _needs(tag, "designation", "its catalog designation, such as 6204")
    table = default_bearing_table()
    if not table.has_bearing(bearing.designation):
        import difflib

        near = difflib.get_close_matches(bearing.designation, table.designations(), n=4)
        raise GeometryError(
            f"rolling_bearing: no bundled bearing is designated {bearing.designation!r}"
            + (f"; closest: {', '.join(near)}" if near else ""),
            action="select",
            subject="the rolling_bearing element_params.designation",
            source="the bundled ISO 15 deep-groove ball bearing table",
        )
    record = table.get(bearing.designation)
    bore = float(record.bore.quantity.to("mm").magnitude)
    outer = float(record.outer_diameter.quantity.to("mm").magnitude)
    width = float(record.width.quantity.to("mm").magnitude)
    dimensions = {"bore": bore, "outer_diameter": outer, "width": width}
    return _built(bearing, tag, _ring(outer, bore, width), dimensions, envelope=True, name=name)


# How far an area the element was screened on may sit from the one its outline has before
# the picture is of another plate: the same half percent a pipe's bore is held to.
_AREA_AGREEMENT = 0.005


def _cut_by_a_line(cut: Any, across: int) -> float:
    """The most hole a straight line along the plate removes, in mm of its length.

    ``across`` is the coordinate the line holds constant: 0 for a line along y, 1 for one
    along x. Every hole's own centreline is tried, and it takes every hole it passes
    through, so staggered holes are counted only where one line does cross them.
    """
    worst = 0.0
    for through in cut:
        at = through.position_mm[across]
        worst = max(
            worst,
            sum(
                other.diameter_mm
                for other in cut
                if abs(other.position_mm[across] - at) < other.diameter_mm / 2
            ),
        )
    return worst


def _outlined(tag: str, areas: Any) -> Any:
    """A builder for a plate element drawn from its ``outline``, held to its own areas.

    ``areas`` takes the element and the outline's width, length, thickness and cut holes,
    and yields ``(field, declared mm², drawn mm², exact)``: an exact area has to be the
    drawn one, and any other may be smaller than it (a net area carries a hole allowance
    the drawing does not) and never larger.
    """

    def build(element: Any, name: str, params: Mapping[str, Any]) -> BuiltGeometry:
        geometry._kernel()

        from build123d import Box

        outline = element.outline
        if outline is None:
            raise _needs(tag, "outline", "its outline: a width, a length and a thickness")
        width, length = _mm(outline.width, "width", tag), _mm(outline.length, "length", tag)
        thickness = _mm(outline.thickness, "thickness", tag)
        host = features.Host(
            "the plate's top face", (0.0, 0.0, thickness), _X, _Y, (0.0, 0.0, 1.0), thickness,
            width, length,
        )  # fmt: skip
        shape, cut = features.apply(
            Box(width, length, thickness, align=_low()),
            host,
            _cuts(tag, outline.holes, outline.hole_patterns),
        )
        for field, declared, drawn, exact in areas(element, width, length, thickness, cut):
            apart = declared - drawn
            if apart > _AREA_AGREEMENT * drawn or (exact and -apart > _AREA_AGREEMENT * drawn):
                raise GeometryError(
                    f"{tag}: {field} is {declared:g} mm² and the outline has {drawn:g} mm² "
                    f"there, {'more than' if exact else 'less by more than'} "
                    f"{_AREA_AGREEMENT:.1%}{' apart' if exact else ''}; the element was "
                    "screened on one plate and this would draw another. State the area "
                    "this outline has, or the outline that area came from",
                    action="replace",
                    subject=f"the {tag} element_params.{field}",
                    source=f"the area of the declared outline, {drawn:g} mm²",
                )
        circles, slots = _flat_cuts(cut)
        dimensions = {"width": width, "length": length, "thickness": thickness}
        profile = FlatProfile(
            outline=_rounded_rectangle(width, length, 0.0), circles=circles, slots=slots
        )
        return _built(element, tag, shape, dimensions, cut, name=name, profile=profile)

    return build


def _mm2(value: Any) -> float:
    return float(value.to("mm**2").magnitude)


def _shear_plate_areas(plate: ShearPlate, width: float, length: float, t: float, cut: Any):
    """Sheared along its length: the gross plane is length x t, the net one less its holes."""
    yield "gross_shear_area", _mm2(plate.gross_shear_area), length * t, True
    yield "net_shear_area", _mm2(plate.net_shear_area), (length - _cut_by_a_line(cut, 0)) * t, False


def _tension_member_areas(member: TensionMember, width: float, length: float, t: float, cut: Any):
    """Pulled along its length: the gross section is width x t, the net one less its holes."""
    yield "gross_area", _mm2(member.gross_area), width * t, True
    yield "net_area", _mm2(member.net_area), (width - _cut_by_a_line(cut, 1)) * t, False


def _gusset_plate_areas(plate: GussetPlate, width: float, length: float, t: float, cut: Any):
    """A block tears out on one tension plane across and two shear planes along, at most."""
    yield "net_tension_area", _mm2(plate.net_tension_area), width * t, False
    yield "net_shear_area", _mm2(plate.net_shear_area), 2 * length * t, False


# How far a declared bore may sit from its designation's before the two are different pipes.
# Friction head goes with the fifth power of the bore, so half a percent of bore is two and
# a half percent of head: inside what a screen resolves, and wide enough for a bore written
# to three figures.
_BORE_AGREEMENT = 0.005


def build_pipe_run(pipe: PipeRun, name: str, params: Mapping[str, Any]) -> BuiltGeometry:
    """An envelope: the run drawn straight along y at its length, from its ASME B36.10M size.

    The bends and fittings summed into the run's loss coefficient are not drawn. The bore
    the head loss was worked from has to be the designation's, or the picture would be of a
    pipe the card did not screen.
    """
    import difflib
    import re

    geometry._kernel()

    from build123d import Circle, Plane, extrude

    from .standards.pipe import default_pipe_schedule_table

    tag = "pipe_run"
    if pipe.designation is None:
        raise _needs(tag, "designation", "its nominal size and schedule, such as NPS 2 SCH 40")
    table = default_pipe_schedule_table()
    named = re.fullmatch(r"NPS (\S+) SCH (\S+)", pipe.designation)
    if named is None or not table.has_pipe(*named.groups()):
        near = difflib.get_close_matches(pipe.designation, table.designations(), n=4)
        raise GeometryError(
            f"pipe_run: no bundled pipe is designated {pipe.designation!r}"
            + (f"; closest: {', '.join(near)}" if near else "; write it as NPS 2 SCH 40"),
            action="select",
            subject="the pipe_run element_params.designation",
            source="the bundled ASME B36.10M pipe schedule table",
        )
    record = table.get(*named.groups())
    outer = float(record.outside_diameter.quantity.to("mm").magnitude)
    wall = float(record.wall_thickness.quantity.to("mm").magnitude)
    bore = float(record.inside_diameter.to("mm").magnitude)
    declared = _mm(pipe.diameter, "diameter", tag)
    if abs(declared - bore) > _BORE_AGREEMENT * bore:
        raise GeometryError(
            f"pipe_run: diameter is {declared:g} mm and the bore of {pipe.designation} is "
            f"{bore:g} mm, more than {_BORE_AGREEMENT:.1%} apart; the head loss was worked "
            "from one pipe and this would draw another. State the bore of the pipe named, "
            "or name the pipe with that bore",
            action="replace",
            subject="the pipe_run element_params.diameter",
            source=f"the bore of {pipe.designation} in ASME B36.10M, {bore:g} mm",
        )
    length = _mm(pipe.length, "length", tag)
    dimensions = {
        "outside_diameter": outer,
        "wall_thickness": wall,
        "inside_diameter": bore,
        "length": length,
    }
    ring = Circle(outer / 2) - Circle(bore / 2)
    shape = extrude(Plane.XZ * ring, amount=length / 2, both=True)
    return _built(pipe, tag, shape, dimensions, envelope=True, name=name)


def build_gear_mesh(mesh: SpurGearMesh, name: str, params: Mapping[str, Any]) -> BuiltGeometry:
    """An envelope: the pinion and the gear as their tip cylinders, at their centre distance.

    Standard full-depth proportions: tip diameter m(z + 2), root diameter m(z - 2.5), and a
    centre distance of m(z1 + z2)/2. The tooth form is not modelled.
    """
    geometry._kernel()

    from build123d import Cylinder, Pos

    tag = "spur_gear_mesh"
    module = _mm(mesh.module, "module", tag)
    face = _mm(mesh.face_width, "face_width", tag)
    pinion, gear = mesh.pinion_teeth, mesh.gear_teeth
    centre = module * (pinion + gear) / 2
    shape = Cylinder(module * (pinion + 2) / 2, face, align=_low()) + Pos(centre, 0, 0) * Cylinder(
        module * (gear + 2) / 2, face, align=_low()
    )
    dimensions = {
        "module": module,
        "face_width": face,
        "centre_distance": centre,
        "pinion_pitch_diameter": module * pinion,
        "pinion_tip_diameter": module * (pinion + 2),
        "pinion_root_diameter": module * (pinion - 2.5),
        "gear_pitch_diameter": module * gear,
        "gear_tip_diameter": module * (gear + 2),
        "gear_root_diameter": module * (gear - 2.5),
    }
    return _built(mesh, tag, shape, dimensions, envelope=True, name=name)


def _angle_outline(profile: Any) -> tuple[Any, dict[str, float]]:
    """A rolled single angle's outline, centred on its own bounding box, and its dimensions.

    Two sharp-cornered rectangles meeting at the heel, the shape
    :meth:`~anvilate.analysis.section.CrossSection.angle` takes its properties from. The
    heel sits at the lower left of the bounding box, so the drawn solid stands the way the
    section was computed.
    """
    from build123d import Pos, Rectangle

    depth, width, thickness = (
        float(getattr(profile, field).quantity.to("mm").magnitude)
        for field in ("depth", "width", "thickness")
    )
    # Centred on the bounding box: the heel's outer corner at (-width/2, -depth/2).
    heel_x, heel_y = -width / 2, -depth / 2
    outline = Pos(heel_x + thickness / 2, heel_y + depth / 2) * Rectangle(thickness, depth)
    outstand = width - thickness
    outline += Pos(heel_x + thickness + outstand / 2, heel_y + thickness / 2) * Rectangle(
        outstand, thickness
    )
    return outline, {
        "depth": depth,
        "width": width,
        "thickness": thickness,
        "section_area": depth * thickness + outstand * thickness,
    }


def _channel_outline(profile: Any) -> tuple[Any, dict[str, float]]:
    """A rolled channel's outline, centred on its own bounding box, and its dimensions.

    Three sharp-cornered rectangles: the web down one side and a flange along each end,
    the same shape :meth:`~anvilate.analysis.section.CrossSection.channel` takes its
    properties from, so the metal drawn is the area the screen divides the load by. A
    rolled channel's root fillets add a little more than this, which is why the screened
    properties sit up to 1.8% under the published ones, on the safe side.
    """
    from build123d import Pos, Rectangle

    depth, flange, web, thick = (
        float(getattr(profile, field).quantity.to("mm").magnitude)
        for field in ("depth", "flange_width", "web_thickness", "flange_thickness")
    )
    # Centred on the bounding box: the web's back face at x = -flange/2.
    outline = Pos(-(flange - web) / 2, 0) * Rectangle(web, depth)
    outstand = flange - web
    for side in (1, -1):
        outline += Pos(web / 2, side * (depth - thick) / 2) * Rectangle(outstand, thick)
    return outline, {
        "depth": depth,
        "flange_width": flange,
        "web_thickness": web,
        "flange_thickness": thick,
        "section_area": depth * web + 2 * outstand * thick,
    }


def _hollow_outline(
    sizes: tuple[float, ...], wall: float, corner: float = 0.0
) -> tuple[Any, dict[str, float]]:
    """A round tube's or a box's outline, centred, and its dimensions.

    ``corner`` is a rolled box's outside corner radius; the inside corner keeps the wall.
    """
    from build123d import Circle, Rectangle, RectangleRounded

    if len(sizes) == 1:
        (outside,) = sizes
        bore = outside - 2 * wall
        return Circle(outside / 2) - Circle(bore / 2), {
            "outside_diameter": outside,
            "wall_thickness": wall,
            "section_area": math.pi * (outside**2 - bore**2) / 4,
        }
    breadth, box_depth = sizes
    if corner > 0:
        from .analysis.section import _box_properties

        within = corner - wall
        inside = (
            RectangleRounded(breadth - 2 * wall, box_depth - 2 * wall, within)
            if within > 0
            else Rectangle(breadth - 2 * wall, box_depth - 2 * wall)
        )
        return RectangleRounded(breadth, box_depth, corner) - inside, {
            "width": breadth,
            "depth": box_depth,
            "wall_thickness": wall,
            "corner_radius": corner,
            "section_area": _box_properties(breadth, box_depth, wall, corner)[0],
        }
    inside = Rectangle(breadth - 2 * wall, box_depth - 2 * wall)
    return Rectangle(breadth, box_depth) - inside, {
        "width": breadth,
        "depth": box_depth,
        "wall_thickness": wall,
        "section_area": breadth * box_depth - (breadth - 2 * wall) * (box_depth - 2 * wall),
    }


def _section_outline(section: Any) -> tuple[Any, dict[str, float]]:
    """The outline of a section that records the tube or box it is of."""
    return _hollow_outline(
        tuple(size.to("mm").magnitude for size in section.outside),
        section.wall_thickness.to("mm").magnitude,
        0.0 if section.corner_radius is None else section.corner_radius.to("mm").magnitude,
    )


def _rolled_section(
    tag: str, params: Mapping[str, Any], section: Any
) -> tuple[Any, dict[str, float]]:
    """The 2D outline of the member's section, centred, and its dimensions.

    A named rolled profile is drawn from its table, pipe from the schedule table's two
    dimensions, and a bar named by its dimensions from them. A section declared by its
    properties says its shape only when it records the tube or box it is of, and then it is
    drawn as that.
    """
    from build123d import Circle, Pos, Rectangle

    from .standards.profiles import resolve_profile

    named = params.get("section")
    if not isinstance(named, str):
        if section.outside is not None:
            return _section_outline(section)
        raise GeometryError(
            f"{tag} is drawn from a named rolled profile, such as `section: IPE 200`, or a "
            "bar named by its dimensions, such as `section: FLAT 50x10` or `TUBE 60x4`; "
            "this one states its section properties, which do not say its shape",
            action="declare",
            subject=f"the {tag} element_params.section",
            source="the bundled rolled-profile table, by designation",
        )
    from .packs.structural import _flat_bar, _hollow_bar, _pipe_section

    # Pipe is a table lookup, and the lookup already happened: the member's section is the
    # round tube the standard's two dimensions make, so it is drawn from that.
    if _pipe_section(named) is not None:
        return _section_outline(section)
    flat = _flat_bar(named)
    if flat is not None:
        breadth, bar_depth = flat
        return Rectangle(breadth, bar_depth), {
            "width": breadth,
            "depth": bar_depth,
            "section_area": breadth * bar_depth,
        }
    hollow = _hollow_bar(named)
    if hollow is not None:
        return _hollow_outline(hollow[:-1], hollow[-1])
    profile = resolve_profile(named)
    if hasattr(profile, "thickness"):  # a rolled single angle: two legs at the heel
        return _angle_outline(profile)
    if not hasattr(profile, "flange_width"):  # a rolled HSS: drawn from its own section
        return _section_outline(section)
    if not hasattr(profile, "root_radius"):  # a rolled channel: web and two flanges
        return _channel_outline(profile)
    depth, flange, web, thick, root = (
        float(getattr(profile, field).quantity.to("mm").magnitude)
        for field in (
            "depth",
            "flange_width",
            "web_thickness",
            "flange_thickness",
            "root_radius",
        )
    )
    outline = Rectangle(web, depth - 2 * thick)
    for side in (1, -1):
        outline += Pos(0, side * (depth - thick) / 2) * Rectangle(flange, thick)
    if root > 0:
        for across in (1, -1):
            for up in (1, -1):
                corner = (across * (web / 2 + root / 2), up * (depth / 2 - thick - root / 2))
                centre = (across * (web / 2 + root), up * (depth / 2 - thick - root))
                outline += Pos(*corner) * Rectangle(root, root) - Pos(*centre) * Circle(root)
    dimensions = {
        "depth": depth,
        "flange_width": flange,
        "web_thickness": web,
        "flange_thickness": thick,
        "root_radius": root,
        "section_area": 2 * flange * thick + (depth - 2 * thick) * web + (4 - math.pi) * root**2,
    }
    return outline, dimensions


def _member(tag: str, upright: bool):
    def build(member: Any, name: str, params: Mapping[str, Any]) -> BuiltGeometry:
        geometry._kernel()

        from build123d import Plane, extrude

        outline, dimensions = _rolled_section(tag, params, member.section)
        length = _mm(member.length, "length", tag)
        # A beam lies along y with its web vertical; a column stands along z.
        plane = Plane.XY if upright else Plane.XZ
        shape = extrude(plane * outline, amount=length / 2, both=True)
        return _built(member, tag, shape, {**dimensions, "length": length}, name=name)

    return build


def _register(element_type: str, model: type, builder: Any, summary: str, **options: Any) -> None:
    register(
        Pattern(
            name=f"{element_type}/1",
            element_type=element_type,
            model=model,
            build=builder,
            summary=summary,
            example=f"parts/{element_type}.spec.yaml",
            **options,
        )
    )


_register(
    "lifting_lug",
    LiftingLug,
    build_lifting_lug,
    "A lifting lug (pad eye): a plate with a round top concentric with its pin hole.",
    outputs=("views", "step", "3mf", "dxf"),
)
_register(
    "shaft_key", ShaftKey, build_shaft_key, "A parallel shaft key: a bar of its width and height."
)
_register(
    "helical_compression_spring",
    HelicalCompressionSpring,
    build_spring,
    "A helical compression spring, drawn as the tube it occupies at its free length.",
    envelope=True,
)
_register(
    "rolling_bearing",
    RollingBearing,
    build_rolling_bearing,
    "A deep-groove ball bearing, drawn as a ring from its ISO 15 boundary dimensions.",
    envelope=True,
)
_register(
    "spur_gear_mesh",
    SpurGearMesh,
    build_gear_mesh,
    "A spur gear pair, drawn as its two tip cylinders at their centre distance.",
    envelope=True,
)
_OUTLINE = {
    "width": {"magnitude": 100.0, "unit": "mm"},
    "length": {"magnitude": 240.0, "unit": "mm"},
    "thickness": {"magnitude": 10.0, "unit": "mm"},
}
_register(
    "shear_plate",
    ShearPlate,
    _outlined("shear_plate", _shear_plate_areas),
    "A shear plate drawn from its outline: a rectangle sheared along its length, with holes.",
    outputs=("views", "step", "3mf", "dxf"),
    example_params={"outline": _OUTLINE},
)
_register(
    "tension_member",
    TensionMember,
    _outlined("tension_member", _tension_member_areas),
    "A flat tension member drawn from its outline: a bar pulled along its length, with holes.",
    outputs=("views", "step", "3mf", "dxf"),
    example_params={"outline": {**_OUTLINE, "width": {"magnitude": 200.0, "unit": "mm"}}},
)
_register(
    "gusset_plate",
    GussetPlate,
    _outlined("gusset_plate", _gusset_plate_areas),
    "A gusset plate drawn from its outline: a rectangle with its bolt holes.",
    outputs=("views", "step", "3mf", "dxf"),
    example_params={"outline": {**_OUTLINE, "width": {"magnitude": 300.0, "unit": "mm"}}},
)
_register(
    "pipe_run",
    PipeRun,
    build_pipe_run,
    "A pipe run drawn straight at its length, from its ASME B36.10M size and schedule.",
    envelope=True,
    example_params={
        "designation": "NPS 6 SCH 40",
        "diameter": {"magnitude": 154.08, "unit": "mm"},
    },
)
_register(
    "beam_member",
    BeamMember,
    _member("beam_member", upright=False),
    "A beam cut to length from a rolled I, H or channel profile, or a flat bar, round tube "
    "or box named by its dimensions (`FLAT 50x10`, `TUBE 60x4`, `BOX 100x50x4`), or pipe "
    "by its nominal size and schedule (`NPS 4 SCH 40`). A channel's card says its twist "
    "is not evaluated until twist_restraint says how it is dealt with. Not a single angle: "
    "a leg is not a principal axis.",
    example_params={"section": "IPE 200"},
)
_register(
    "column_member",
    ColumnMember,
    _member("column_member", upright=True),
    "A column cut to length from a rolled I or H profile, a single angle, or a flat bar, "
    "round tube or box named by its dimensions (`FLAT 50x10`, `TUBE 60x4`, `BOX 100x50x4`), "
    "or pipe by its nominal size and schedule (`NPS 4 SCH 40`). An angle buckles about "
    "its minor principal axis. Not a channel: the weak axis it would buckle about is "
    "not derived.",
    example_params={"section": "IPE 200"},
)
_register(
    "beam_column_member",
    BeamColumnMember,
    _member("beam_column_member", upright=True),
    "A beam-column cut to length from a rolled I or H profile, or a flat bar, round tube or "
    "box named by its dimensions (`FLAT 50x10`, `TUBE 60x4`, `BOX 100x50x4`), or pipe "
    "by its nominal size and schedule (`NPS 4 SCH 40`). Not a channel, whose weak axis "
    "is not derived, and not a single angle, whose legs are not principal axes.",
    example_params={"section": "IPE 200"},
)
