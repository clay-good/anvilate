"""The structural discipline pack: declare a beam member, get a scorecard.

This pack closes the T1 loop for beams. A :class:`BeamMember` declares what the
core Spec IR deliberately does not carry — a member's cross-section, span,
support condition, load, and material. :func:`screen_beam_member` then dispatches
to the matching closed-form beam check in :mod:`anvilate.analysis`, screens the
resulting stress and deflection against the material yield and an optional
deflection limit, and returns a :class:`~anvilate.scorecard.Scorecard`. The
"No silent green" rule carries through — an absent material property or limit
surfaces as NOT_EVALUATED, never a silent pass.

Every check cites the governing AISC 360-16 clause on its scorecard entry — the
"cited clauses" the discipline-packs spec calls for. The code references live
here in the discipline pack, not in the code-agnostic analysis layer.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BeforeValidator, ConfigDict, model_validator

from .._models import Named
from ..analysis import (
    ColumnEnd,
    CrossSection,
    aisc_flexural_buckling_stress,
    aisc_rectangular_hss_flexural_strength,
    aisc_round_hss_flexural_strength,
    axial_stress,
    bearing_stress,
    bolt_shear_stress,
    cantilever_center_patch_load,
    cantilever_end_load,
    cantilever_end_moment,
    cantilever_fundamental_frequency,
    cantilever_offset_load,
    cantilever_offset_moment,
    cantilever_partial_uniform_load,
    cantilever_triangular_load,
    cantilever_triangular_load_peak_at_tip,
    cantilever_uniform_load,
    circular_area,
    deflection_scorecard,
    euler_critical_stress,
    fillet_weld_leg_for_load,
    fillet_weld_throat_stress,
    fixed_fixed_center_load,
    fixed_fixed_center_patch_load,
    fixed_fixed_fundamental_frequency,
    fixed_fixed_offset_load,
    fixed_fixed_partial_uniform_load,
    fixed_fixed_triangular_load,
    fixed_fixed_uniform_load,
    fixed_pinned_center_load,
    fixed_pinned_center_patch_load,
    fixed_pinned_end_moment,
    fixed_pinned_fundamental_frequency,
    fixed_pinned_offset_load,
    fixed_pinned_partial_uniform_load,
    fixed_pinned_triangular_load,
    fixed_pinned_triangular_load_peak_at_prop,
    fixed_pinned_uniform_load,
    frequency_scorecard,
    max_transverse_shear_stress,
    overhang_tip_load,
    overhang_uniform_load,
    simply_supported_center_load,
    simply_supported_center_patch_load,
    simply_supported_end_moment,
    simply_supported_fundamental_frequency,
    simply_supported_offset_load,
    simply_supported_offset_moment,
    simply_supported_partial_uniform_load,
    simply_supported_symmetric_point_loads,
    simply_supported_triangular_load,
    simply_supported_uniform_load,
    slenderness_ratio,
    strength_scorecard,
    von_mises_plane_stress,
)
from ..derivation import Derivation, DerivationAbsence, SymbolValue, Underived
from ..refusal import RefusalError, Remedy
from ..scorecard import (
    CheckStatus,
    Direction,
    Need,
    RepairHint,
    Scorecard,
    ScorecardEntry,
    ValueSource,
)
from ..standards import (
    AllowableBasis,
    MaterialsDatabase,
    PipeDimensions,
    default_materials_db,
    default_pipe_schedule_table,
    default_thread_table,
    resolve_profile,
)
from ..units import Quantity, decimals_distinguishing, spoken
from ._guarded import (
    DESIGN_BASIS,
    DesignAllowable,
    GuardedInputs,
    design_allowable,
    disclosed,
)
from .parts import Hole, HolePattern

_GEOMETRY_SOURCE = "the member's or connection's fabrication drawing"
_SECTION_SOURCE = "the rolled-section table or the section drawing (properties, mass per length)"
_LOAD_SOURCE = "the governing load case from the structural analysis"
_SUPPORT_SOURCE = "the structural model's support and end conditions for the member"
_MATERIAL_SOURCE = "the material datasheet, mill certificate, or concrete mix specification"
_CRITERIA_SOURCE = "the project's design basis (safety factor, deflection and frequency limits)"


class _StructuralPackInputError(RefusalError, ValueError):
    """A structural element input that cannot be used without correction."""


def _structural_pack_refusal(
    message: str, *, subject: str, source: str
) -> _StructuralPackInputError:
    return _StructuralPackInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _structural_pack_input_source(name: str) -> str:
    if name in {"mass_per_length", "section"}:
        return _SECTION_SOURCE
    if name in {"end_condition", "support"}:
        return _SUPPORT_SOURCE
    if name in {
        "axial_load",
        "load",
        "load_position",
        "load_type",
        "loaded_length",
        "moment",
        "pair_offset",
        "patch_centered",
        "tension",
        "triangle_mirrored",
    }:
        return _LOAD_SOURCE
    if name in {
        "bolt_material",
        "concrete_strength",
        "electrode_strength",
        "material",
        "materials",
        "plate_material",
    }:
        return _MATERIAL_SOURCE
    if name in {
        "deflection_limit",
        "max_deflection",
        "min_frequency",
        "required_basis",
        "required_safety_factor",
        "target_safety_factor",
    }:
        return _CRITERIA_SOURCE
    return _GEOMETRY_SOURCE


def _material_need(field: str, prop: str) -> Need:
    """What a screen refused for: the material record's property at the required basis."""
    return Need(
        declaration=f"{field}.{prop}",
        takes=(
            f"the {field.replace('_', ' ')} record's {prop.replace('_', ' ')} at the design "
            "basis the screen requires, or a material whose record states it"
        ),
        dimension="[pressure]",
        units=("MPa", "ksi"),
        sources=(ValueSource.DATABASE, ValueSource.STANDARD, ValueSource.MEASUREMENT),
    )


_NEEDS_A_SHEAR_FORM_FACTOR = Need(
    declaration="section.shear_form_factor",
    takes="the section's peak-to-average shear stress ratio: 1.5 for a solid rectangle",
    dimension="dimensionless",
    sources=(ValueSource.STANDARD, ValueSource.USER),
)


_NEEDS_A_THICKER_WALL = Need(
    declaration="section.wall_thickness",
    takes="a wall thick enough for AISC 360 to give the hollow section a strength",
    dimension="[length]",
    units=("mm", "in"),
    sources=(ValueSource.USER,),
)


def _refused(
    names: tuple[str, ...],
    note: str,
    reference: str | None = None,
    *,
    needs: tuple[Need, ...],
) -> Scorecard:
    """A card of NOT_EVALUATED entries, one per check the screen would have produced.

    Used where a strength feeds a raw formula rather than `strength_scorecard`, so there is
    no `allowable=None` to pass. The check names are kept — a consumer looking for
    "column buckling" must find it saying it could not run, not find nothing at all, which
    is its own kind of silence.
    """
    return Scorecard(
        entries=tuple(
            ScorecardEntry(
                name=name,
                status=CheckStatus.NOT_EVALUATED,
                detail=note,
                reference=reference,
                needs=needs,
            )
            for name in names
        )
    )


__all__ = [
    "Support",
    "LoadType",
    "BeamMember",
    "screen_beam_member",
    "ColumnMember",
    "screen_column_member",
    "BoltedConnection",
    "screen_bolted_connection",
    "WeldedConnection",
    "screen_welded_connection",
    "BasePlate",
    "screen_base_plate",
    "LiftingLug",
    "PlateOutline",
    "screen_lifting_lug",
    "GussetPlate",
    "screen_gusset_plate",
    "TensionMember",
    "screen_tension_member",
    "BeamColumnMember",
    "screen_beam_column",
    "ConcreteBearing",
    "screen_concrete_bearing",
    "ShearPlate",
    "screen_shear_plate",
    "StructuralMember",
    "TwistRestraint",
    "screen_structure",
]

# AISC §J4.3 block-shear rupture: 0.6·Fu·Anv (shear) + Fu·Ant (tension), Ubs=1.
_BLOCK_SHEAR_SHEAR_FRACTION = 0.6


def _flat_bar(designation: str) -> tuple[float, float] | None:
    """The breadth and depth in mm of a flat bar written ``FLAT 50x10``, or ``None``.

    A flat bar is its two dimensions and needs no table: the first is its breadth across the
    load and the second its depth along it, so ``FLAT 50x10`` lies flat under a transverse
    load and ``FLAT 10x50`` stands on edge.
    """
    import re

    number = r"(\d+(?:\.\d+)?)"
    # In any case and spacing, as every other designation is read.
    matched = re.fullmatch(
        rf"FLAT\s{{0,8}}{number}\s{{0,8}}x\s{{0,8}}{number}", designation.strip(), re.IGNORECASE
    )
    if matched is None:
        return None
    breadth, depth = float(matched[1]), float(matched[2])
    return (breadth, depth) if breadth > 0 and depth > 0 else None


def _hollow_bar(designation: str) -> tuple[float, ...] | None:
    """The dimensions in mm of a tube written ``TUBE 60x4`` or a box ``BOX 100x50x4``, or ``None``.

    A round tube is its outside diameter and its wall, and a box is its breadth across the
    load, its depth along it and its wall, so neither needs a table: two numbers are a tube
    and three are a box. The box has square corners, as one welded from four plates has; a
    rolled hollow section rounds them and has a little less metal than this. A wall that
    leaves no bore is refused here by name, rather than looked up as a profile nobody rolls.
    """
    import re

    number = r"(\d+(?:\.\d+)?)"
    by = r"\s{0,8}x\s{0,8}"
    text = designation.strip()
    # In any case and spacing, as every other designation is read.
    tube = re.fullmatch(rf"TUBE\s{{0,8}}{number}{by}{number}", text, re.IGNORECASE)
    box = re.fullmatch(rf"BOX\s{{0,8}}{number}{by}{number}{by}{number}", text, re.IGNORECASE)
    if tube is None and box is None:
        return None
    sizes = tuple(float(size) for size in (tube or box).groups())
    *outside, wall = sizes
    if not 0 < 2 * wall < min(outside):
        across = "outside diameter" if tube else "smaller outside dimension"
        raise _structural_pack_refusal(
            f"{text} has a {wall:g} mm wall, which must be more than zero and less than half "
            f"its {across}, {min(outside):g} mm, to leave a bore",
            subject="section",
            source=_SECTION_SOURCE,
        )
    return sizes


def _pipe_section(designation: str) -> CrossSection | None:
    """The section of a pipe written ``NPS 4 SCH 40``, or ``None`` for anything else.

    The round tube :func:`_pipe_record`'s two dimensions make.
    """
    record = _pipe_record(designation)
    if record is None:
        return None
    outer = record.outside_diameter.quantity
    return CrossSection.hollow_circular(outer_diameter=outer, inner_diameter=record.inside_diameter)


def _pipe_record(designation: str) -> PipeDimensions | None:
    """The bundled pipe written ``NPS 4 SCH 40``, or ``None`` for anything else.

    The member's section and the evidence trail's record of where it came from are both
    read from here, so the two cannot name different pipes.

    Pipe is read from the bundled ASME B36.10M schedule table — the same table a pipe run is
    drawn from, written the same way — and not from the AISC Shapes Database's Pipe rows.
    That workbook tabulates a pipe's area to three figures beside its own outside diameter
    and design wall, and on 18 of its 51 Pipe rows the two disagree by more than half a
    percent: ``Pipe20XS`` is tabulated at 27.6 in², where its own 20.000 in diameter and
    0.465 in design wall give 28.54 in², 3.4% more, and ``Pipe10STD`` disagrees by 3.3% the
    other way. A section computed from the dimensions cannot be held to an area that does
    not follow from them, so the dimensions are taken from the standard that publishes them
    and the member is computed from those.

    A nominal size and schedule the table does not hold is refused by name rather than
    carried on to the profile tables, which hold no pipe: the spelling says what was meant.
    """
    import re

    # In any case and spacing, as every other designation is read: `nps 4 sch 40` and
    # `NPS4 SCH40` are the same pipe, and the table key is written back the standard's way.
    named = re.fullmatch(
        r"NPS\s{0,8}([\d/-]{1,12})\s{0,8}SCH\s{0,8}(\w{1,12})",
        designation.strip(),
        re.IGNORECASE,
    )
    if named is None:
        return None
    table = default_pipe_schedule_table()
    size, schedule = named[1], named[2].upper()
    if not table.has_pipe(size, schedule):
        import difflib

        near = difflib.get_close_matches(f"NPS {size} SCH {schedule}", table.designations(), n=4)
        raise _structural_pack_refusal(
            f"no bundled pipe is designated NPS {size} SCH {schedule}"
            + (f"; did you mean {', '.join(near)}?" if near else ""),
            subject="section",
            source="the bundled ASME B36.10M pipe schedule table",
        )
    return table.get(size, schedule)


def _named_section(value: object) -> object:
    """A profile designation such as ``IPE 200`` or ``W12x26`` resolves to its section.

    EN profiles and ASME B36.10M pipe are bundled. AISC W-shapes, HSS and channels resolve
    only from the verified local cache; this validator never downloads implicitly. A name no
    table holds is refused with near misses. A flat bar, ``FLAT 50x10``, a round tube,
    ``TUBE 60x4``, and a square-cornered box, ``BOX 100x50x4``, are each their own
    dimensions, and a pipe, ``NPS 4 SCH 40``, is its nominal size and schedule.

    A channel and a single angle resolve here for every member kind, and the members that
    cannot screen them then refuse: a channel column, because the section withholds the weak
    axis it would buckle about, and an angle beam, because a leg is not a principal axis. The
    refusal is the member's, so each reason names the member and the kind it should be.
    """
    if isinstance(value, str):
        pipe = _pipe_section(value)
        if pipe is not None:
            return pipe
        flat = _flat_bar(value)
        if flat is not None:
            return CrossSection.rectangular(
                width=Quantity(magnitude=flat[0], unit="mm"),
                height=Quantity(magnitude=flat[1], unit="mm"),
            )
        hollow = _hollow_bar(value)
        if hollow is not None:
            sizes = [Quantity(magnitude=size, unit="mm") for size in hollow]
            if len(sizes) == 2:
                return CrossSection.hollow_circular(
                    outer_diameter=sizes[0],
                    inner_diameter=Quantity(magnitude=hollow[0] - 2 * hollow[1], unit="mm"),
                )
            return CrossSection.hollow_rectangular(
                width=sizes[0], height=sizes[1], wall_thickness=sizes[2]
            )
        try:
            return resolve_profile(value).section()
        except LookupError as unknown:
            # The table's own words end "declared by its properties", which is all a table
            # can say. A member has one more way, and `TUBE 60 x 4` is asking for it.
            raise _structural_pack_refusal(
                f"{unknown.args[0]}, or, for a flat bar, a round tube or a box, by its "
                "dimensions in millimetres: `FLAT 50x10`, `TUBE 60x4`, `BOX 100x50x4`, or, "
                "for pipe, by its nominal size and schedule: `NPS 4 SCH 40`",
                subject="section",
                source=_SECTION_SOURCE,
            ) from None
    return value


#: A member's section: its properties, or the designation of a rolled profile the library
#: carries (``IPE 200``, ``HEA 300``), or a fetched AISC W-shape, HSS, channel or single
#: angle (``W12x26``, ``HSS6X4X1/4``, ``C10X30``, ``L8X4X1``), or a bar named
#: by its own dimensions in millimetres: a flat bar by breadth and depth (``FLAT 50x10``), a
#: round tube by outside diameter and wall (``TUBE 60x4``), or a square-cornered box by
#: breadth, depth and wall (``BOX 100x50x4``); or pipe, by the nominal size and schedule the
#: bundled ASME B36.10M table holds (``NPS 4 SCH 40``).
MemberSection = Annotated[
    CrossSection, BeforeValidator(_named_section, json_schema_input_type=str | CrossSection)
]

# AISC §J8 nominal concrete bearing on a plate is 0.85·f'c (no confinement bonus).
_CONCRETE_BEARING_FRACTION = 0.85

# AISC allowable/nominal fillet-weld shear is 0.6 of the electrode strength F_EXX.
_WELD_SHEAR_FRACTION = 0.6

# Distortion-energy shear-yield fraction of tensile yield (τ_y ≈ 0.577·S_y).
_SHEAR_YIELD_FRACTION = 0.577

# AISC §J3.10 bolt-hole tear-out: R_n = 1.2·l_c·t·Fu on the clear distance to the
# edge, capped by bearing deformation at 2.4·d·t·Fu.
_TEAROUT_CLEAR_FRACTION = 1.2
_TEAROUT_BEARING_CAP_FRACTION = 2.4

# AISC 360-16 clauses each screen cites on its scorecard entry (the discipline
# pack, not the code-agnostic analysis layer, owns these references).
_CLAUSE_FLEXURE = "AISC 360-16 Ch. F"
_CLAUSE_DEFLECTION = "AISC 360-16 §L3"
# The round tube's rule is §F8 of that chapter. It is cited by chapter, as flexure is, until
# §F8 has an edition-difference entry read off AISC's comparison document: a clause pinned
# to an edition says what became of it in the next, and that page has not been read.
_CLAUSE_ROUND_HSS = _CLAUSE_FLEXURE
_CLAUSE_BOX = "AISC 360-16 §F7"

# AISC 360 Table B4.1a, the width-to-thickness ratio past which a wall in uniform compression
# is a slender element: 0.11·E/F_y for a round tube's D/t and 1.40·√(E/F_y) for a box wall.
# Solved out of the figures AISC's Manual prints for F_y = 50 ksi and E = 29,000 ksi, 63.8 and
# 33.7 (16th edition errata of 2025-02-28): 63.8·50/29000 = 0.110, 33.7/√580 = 1.399.
_ROUND_WALL_SLENDER = 0.11
_BOX_WALL_SLENDER = 1.40
_CLAUSE_COMPRESSION = "AISC 360-16 Ch. E"
# Torsion and combined stress on a member that is not an HSS. Cited by chapter, as flexure
# is: the clause number inside Chapter H has not been read from the publisher.
_CLAUSE_TORSION = "AISC 360-16 Ch. H"
_CLAUSE_BEAM_SHEAR = "AISC 360-16 Ch. G"
_CLAUSE_BOLT_SHEAR = "AISC 360-16 §J3.6"
_CLAUSE_BOLT_COMBINED = "AISC 360-16 §J3.7"
_CLAUSE_BEARING = "AISC 360-16 §J3.10"
_CLAUSE_WELD = "AISC 360-16 §J2.4"
_CLAUSE_BEARING_CONCRETE = "AISC 360-16 §J8"
_CLAUSE_BASEPLATE_BENDING = "AISC Design Guide 1"
_CLAUSE_LUG = "ASME BTH-1 §3-3"
_CLAUSE_BLOCK_SHEAR = "AISC 360-16 §J4.3"
_CLAUSE_SHEAR = "AISC 360-16 §J4.2"
_SHEAR_STRENGTH_FRACTION = 0.60  # 0.60·Fy (yield) / 0.60·Fu (rupture) on the shear area
_CLAUSE_TENSION = "AISC 360-16 §D2"
_CLAUSE_INTERACTION = "AISC 360-16 §H1.1"
_CLAUSE_TENSION_FLEXURE = "AISC 360-16 §H1.2"
_CLAUSE_CONCRETE_BEARING_ACI = "ACI 318-19 §22.8.3"
_ACI_BEARING_FRACTION = 0.85  # bearing strength coefficient 0.85·f'c
_ACI_CONFINEMENT_CAP = 2.0  # sqrt(A2/A1) is capped at 2 (ACI §22.8.3.2)


class Support(StrEnum):
    """A beam's end-support condition."""

    CANTILEVER = "cantilever"
    SIMPLY_SUPPORTED = "simply_supported"
    FIXED_FIXED = "fixed_fixed"
    FIXED_PINNED = "fixed_pinned"  # a propped cantilever: one wall, one prop
    OVERHANG = "overhang"  # simply supported with the section run past one support


class TwistRestraint(StrEnum):
    """How an open-section beam's twist is dealt with, when it is dealt with.

    A channel's shear centre is off its web, so a transverse load anywhere else twists it.
    Only two things make the bending entries the whole story: the load acting through the
    shear centre, so no torsion is applied at all, or a restraint holding the section
    against rotating. Both are facts about the installation that no section property
    carries, so they are declared, and the twist entry says the pass rests on the
    declaration rather than on a calculation.
    """

    THROUGH_SHEAR_CENTRE = "through_shear_centre"
    RESTRAINED = "restrained"


class LoadType(StrEnum):
    """How the member is loaded: a single point load, a uniform distributed load,
    a linearly varying (triangular) one — zero at one support, peaking at the
    other (at the fixed end on a cantilever or fixed-pinned member), as
    hydrostatic pressure loads a stiffener — or an applied end moment (a couple
    a bracket or hub hands the member at the tip of a cantilever, at one
    support of a simply-supported span, or at the prop of a fixed-pinned
    member)."""

    POINT = "point"
    DISTRIBUTED = "distributed"
    TRIANGULAR = "triangular"
    MOMENT = "moment"


# (support, load_type) -> the analysis check and the keyword its load takes.
_POINT_CHECKS = {
    Support.CANTILEVER: cantilever_end_load,
    Support.SIMPLY_SUPPORTED: simply_supported_center_load,
    Support.FIXED_FIXED: fixed_fixed_center_load,
    Support.FIXED_PINNED: fixed_pinned_center_load,
}
_DISTRIBUTED_CHECKS = {
    Support.CANTILEVER: cantilever_uniform_load,
    Support.SIMPLY_SUPPORTED: simply_supported_uniform_load,
    Support.FIXED_FIXED: fixed_fixed_uniform_load,
    Support.FIXED_PINNED: fixed_pinned_uniform_load,
}
_OFFSET_POINT_CHECKS = {
    Support.CANTILEVER: cantilever_offset_load,
    Support.SIMPLY_SUPPORTED: simply_supported_offset_load,
    Support.FIXED_FIXED: fixed_fixed_offset_load,
    Support.FIXED_PINNED: fixed_pinned_offset_load,
}
_TRIANGULAR_CHECKS = {
    Support.CANTILEVER: cantilever_triangular_load,
    Support.SIMPLY_SUPPORTED: simply_supported_triangular_load,
    Support.FIXED_FIXED: fixed_fixed_triangular_load,
    Support.FIXED_PINNED: fixed_pinned_triangular_load,
}
_PARTIAL_UDL_CHECKS = {
    Support.CANTILEVER: cantilever_partial_uniform_load,
    Support.SIMPLY_SUPPORTED: simply_supported_partial_uniform_load,
    Support.FIXED_FIXED: fixed_fixed_partial_uniform_load,
    Support.FIXED_PINNED: fixed_pinned_partial_uniform_load,
}
_CENTER_PATCH_CHECKS = {
    Support.CANTILEVER: cantilever_center_patch_load,
    Support.SIMPLY_SUPPORTED: simply_supported_center_patch_load,
    Support.FIXED_FIXED: fixed_fixed_center_patch_load,
    Support.FIXED_PINNED: fixed_pinned_center_patch_load,
}
# A triangle's mirror orientation (peak away from the wall) is only distinct on
# the two supports with a wall; simply-supported and fixed-fixed are symmetric.
_MIRRORED_TRIANGULAR_CHECKS = {
    Support.CANTILEVER: cantilever_triangular_load_peak_at_tip,
    Support.FIXED_PINNED: fixed_pinned_triangular_load_peak_at_prop,
}
# An applied end couple is encoded where an end is free to receive one: the tip
# of a cantilever, a support of a simply-supported span, or the prop of a
# fixed-pinned member. A built-in wall absorbs an applied couple directly, so
# fixed-fixed (both ends walls) is not a case.
_MOMENT_CHECKS = {
    Support.CANTILEVER: cantilever_end_moment,
    Support.SIMPLY_SUPPORTED: simply_supported_end_moment,
    Support.FIXED_PINNED: fixed_pinned_end_moment,
}
# A couple away from its default position: short of the tip on a cantilever,
# inside the span on a simply-supported member. A wall absorbs an applied
# couple, so fixed-fixed/fixed-pinned interior couples are not encoded.
_OFFSET_MOMENT_CHECKS = {
    Support.CANTILEVER: cantilever_offset_moment,
    Support.SIMPLY_SUPPORTED: simply_supported_offset_moment,
}
# Peak transverse shear V as a multiple of the load (F for a point load, w*L
# for a distributed/triangular one), from the support reactions of the simple
# full-span cases. Off-default positions, patches and pairs are computed from statics
# where it settles them (`_off_default_peak_shear`); the rest say they were not.
_PEAK_SHEAR_FACTORS = {
    (Support.CANTILEVER, LoadType.POINT): 1.0,
    (Support.SIMPLY_SUPPORTED, LoadType.POINT): 0.5,
    (Support.FIXED_FIXED, LoadType.POINT): 0.5,
    (Support.FIXED_PINNED, LoadType.POINT): 11.0 / 16.0,
    (Support.CANTILEVER, LoadType.DISTRIBUTED): 1.0,
    (Support.SIMPLY_SUPPORTED, LoadType.DISTRIBUTED): 0.5,
    (Support.FIXED_FIXED, LoadType.DISTRIBUTED): 0.5,
    (Support.FIXED_PINNED, LoadType.DISTRIBUTED): 5.0 / 8.0,
    (Support.CANTILEVER, LoadType.TRIANGULAR): 0.5,
    (Support.SIMPLY_SUPPORTED, LoadType.TRIANGULAR): 1.0 / 3.0,
    (Support.FIXED_FIXED, LoadType.TRIANGULAR): 7.0 / 20.0,
    (Support.FIXED_PINNED, LoadType.TRIANGULAR): 2.0 / 5.0,
}

# Distributed-mass fundamental frequency per support (exact Euler-Bernoulli
# eigenvalues), for the optional resonance screen.
_MODAL_CHECKS = {
    Support.CANTILEVER: cantilever_fundamental_frequency,
    Support.SIMPLY_SUPPORTED: simply_supported_fundamental_frequency,
    Support.FIXED_FIXED: fixed_fixed_fundamental_frequency,
    Support.FIXED_PINNED: fixed_pinned_fundamental_frequency,
}


class BeamMember(GuardedInputs):
    """A structural beam member and everything a T1 screen needs to check it.

    ``load`` is a force for a ``point`` member, a force-per-length for a
    ``distributed`` or ``triangular`` one (the triangle's peak intensity — at
    either support on a simply-supported member, at the fixed end on a
    cantilever or fixed-pinned member, where the wall moment governs), and a
    force-times-length couple for a ``moment`` one (applied at the tip of a
    cantilever, at one support of a simply-supported member, or at the prop of
    a fixed-pinned one — every support with an end free to receive a couple) —
    the model validates the dimension matches ``load_type``.
    ``material`` is a database id (its E and yield drive the checks). An optional
    ``load_position`` places a point load away from its default position — off
    mid-span on a simply-supported or fixed-fixed member (measured from either
    support), short of the tip on a cantilever (measured from the fixed end), or
    anywhere on a fixed-pinned member (measured from the propped end). Point
    loads accept it on every support; a moment load accepts it on a
    cantilever (the couple moves short of the tip, measured from the fixed
    end) or a simply-supported member (the couple moves inside the span) —
    a wall absorbs an applied couple, so the other supports reject it.
    An optional ``loaded_length`` restricts a distributed
    load to a patch of that length adjacent to one support (the fixed end on a
    cantilever or fixed-pinned member) instead of the full span — encoded for
    every support condition, but only for distributed loads. Setting
    ``patch_centered`` moves that patch to mid-span (a machine footprint in the
    middle of the member rather than parked against a support); it requires a
    ``loaded_length``. An optional ``pair_offset`` splits a point load into TWO
    equal loads of ``load`` each at that distance from EACH support of a
    simply-supported member (four-point bending — a machine on two skid rails,
    a spreader-beam lift; the only encoded pair case) — it excludes
    ``load_position``, whose single-load meaning it replaces. Setting
    ``triangle_mirrored`` flips a triangular load
    end-for-end so it peaks away from the wall — at the tip of a cantilever or
    the prop of a fixed-pinned member, the only supports where the orientation
    is distinct (simply-supported and fixed-fixed members are symmetric).
    Declaring a ``mass_per_length`` (self-weight plus smeared attachments)
    adds a resonance entry — the support's exact distributed-mass fundamental
    frequency screened against ``min_frequency``. The floor requires the mass;
    a declared mass with no floor surfaces NOT_EVALUATED, never a silent pass.
    An ``overhang`` member is a simply-supported back span of ``length`` whose
    section runs ``overhang_length`` past one support: a ``point`` load sits
    at the free tip and a ``distributed`` one covers the overhang only (the
    dock-edge cases; the shear entry uses the full overhang reaction); other
    load types, positions, patches, and the resonance screen are not encoded
    for it.

    A section with a shear centre off its own axis — a channel — carries a ``twist``
    entry, and ``twist_restraint`` is how that entry is answered: declare
    ``through_shear_centre`` when the load acts through the shear centre, so no torsion is
    applied, or ``restrained`` when something holds the section against rotating. Without
    it the entry is NOT_EVALUATED, because the screen cannot tell where the load acts.
    Declaring it on a section that has no shear-centre offset is refused, rather than
    accepted and ignored.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    # A zero floor passes every frequency, so it is not a requirement; and a zero mass or
    # overhang leaves the case it selects with nothing to compute.
    positive_fields = ("length", "mass_per_length", "min_frequency", "overhang_length")
    # `load_position` was declared here, on the ground that a position is measured either
    # way from a datum. Nothing downstream accepts one: every offset-load case refuses a
    # position outside (0, length), so the declaration only moved the refusal from this
    # model -- which knows the span and can name the field with its own remedy -- into the
    # beam module, raised from inside a screen that had already accepted the element.
    signed_fields = (
        "load",
        "pair_offset",
    )

    name: Named
    section: MemberSection
    length: Quantity
    support: Support
    load: Quantity
    load_type: LoadType
    material: str
    deflection_limit: Quantity | None = None  # a member may carry its own limit
    load_position: Quantity | None = None  # a point load may sit off mid-span
    pair_offset: Quantity | None = None  # a point load may split into a symmetric pair
    loaded_length: Quantity | None = None  # a distributed load may cover a patch
    overhang_length: Quantity | None = None  # required for (and only for) OVERHANG
    mass_per_length: Quantity | None = None  # enables the resonance screen
    min_frequency: Quantity | None = None  # the resonance floor (needs mass_per_length)
    patch_centered: bool = False  # the patch may sit at mid-span instead of at a support
    triangle_mirrored: bool = False  # a triangle may peak at the tip/prop instead of the wall
    #: How the twist of an open section is dealt with. Only an open section has one, and
    #: without it that section's `twist` entry is NOT_EVALUATED.
    twist_restraint: TwistRestraint | None = None

    @model_validator(mode="after")
    def _well_formed(self) -> BeamMember:
        if not self.length.has_dimension("[length]"):
            raise _structural_pack_refusal(
                f"length must be a [length] quantity; got {self.length}",
                subject="length",
                source=_GEOMETRY_SOURCE,
            )
        if self.deflection_limit is not None and not self.deflection_limit.has_dimension(
            "[length]"
        ):
            raise _structural_pack_refusal(
                f"deflection_limit must be a [length] quantity; got {self.deflection_limit}",
                subject="deflection_limit",
                source=_CRITERIA_SOURCE,
            )
        if self.load_type is LoadType.POINT:
            expected = "[force]"
        elif self.load_type is LoadType.MOMENT:
            expected = "[force] * [length]"
        else:
            expected = "[force] / [length]"
        if not self.load.has_dimension(expected):
            raise _structural_pack_refusal(
                f"a {self.load_type.value} load must be a {expected} quantity; got "
                f"{self.load.dimensionality} ({self.load})",
                subject="load and load_type",
                source=_LOAD_SOURCE,
            )
        if self.load_type is LoadType.MOMENT and self.support not in _MOMENT_CHECKS:
            raise _structural_pack_refusal(
                "a moment load is only encoded for a member with an end free to "
                "receive a couple (cantilever, simply-supported, or fixed-pinned); "
                f"got {self.support.value}/{self.load_type.value}",
                subject="load_type and support",
                source=_SUPPORT_SOURCE,
            )
        if self.load_position is not None:
            if not self.load_position.has_dimension("[length]"):
                raise _structural_pack_refusal(
                    f"load_position must be a [length] quantity; got {self.load_position}",
                    subject="load_position",
                    source=_LOAD_SOURCE,
                )
            if self.load_type is LoadType.MOMENT:
                if self.support not in _OFFSET_MOMENT_CHECKS:
                    raise _structural_pack_refusal(
                        "an off-end couple is only encoded on a cantilever or "
                        "simply-supported member; got "
                        f"{self.support.value}/{self.load_type.value}",
                        subject="load_position, load_type, and support",
                        source=_SUPPORT_SOURCE,
                    )
            elif self.load_type is not LoadType.POINT:
                raise _structural_pack_refusal(
                    "load_position is only supported for a point load; got "
                    f"{self.support.value}/{self.load_type.value}",
                    subject="load_position and load_type",
                    source=_LOAD_SOURCE,
                )
        if self.pair_offset is not None:
            if not self.pair_offset.has_dimension("[length]"):
                raise _structural_pack_refusal(
                    f"pair_offset must be a [length] quantity; got {self.pair_offset}",
                    subject="pair_offset",
                    source=_LOAD_SOURCE,
                )
            if self.load_type is not LoadType.POINT or self.support is not Support.SIMPLY_SUPPORTED:
                raise _structural_pack_refusal(
                    "pair_offset is only encoded for a simply-supported point load; "
                    f"got {self.support.value}/{self.load_type.value}",
                    subject="pair_offset, load_type, and support",
                    source=_LOAD_SOURCE,
                )
            if self.load_position is not None:
                raise _structural_pack_refusal(
                    "pair_offset and load_position are mutually exclusive — a pair "
                    "sits at pair_offset from each support",
                    subject="pair_offset and load_position",
                    source=_LOAD_SOURCE,
                )
            half = self.length.to("mm").magnitude / 2
            if half > 0 and not 0 < self.pair_offset.to("mm").magnitude <= half:
                raise _structural_pack_refusal(
                    f"pair_offset must lie within the half-span (0, {half:g} mm], since each "
                    f"load sits that far from its own support; got {self.pair_offset}",
                    subject="pair_offset and length",
                    source=_LOAD_SOURCE,
                )
        if self.loaded_length is not None:
            if not self.loaded_length.has_dimension("[length]"):
                raise _structural_pack_refusal(
                    f"loaded_length must be a [length] quantity; got {self.loaded_length}",
                    subject="loaded_length",
                    source=_LOAD_SOURCE,
                )
            if self.load_type is not LoadType.DISTRIBUTED:
                raise _structural_pack_refusal(
                    "loaded_length is only encoded for a distributed load; got "
                    f"{self.support.value}/{self.load_type.value}",
                    subject="loaded_length and load_type",
                    source=_LOAD_SOURCE,
                )
        if self.patch_centered and self.loaded_length is None:
            raise _structural_pack_refusal(
                "patch_centered requires a loaded_length",
                subject="patch_centered and loaded_length",
                source=_LOAD_SOURCE,
            )
        if self.support is Support.OVERHANG:
            if self.overhang_length is None:
                raise _structural_pack_refusal(
                    "an overhang member requires an overhang_length",
                    subject="support and overhang_length",
                    source=_GEOMETRY_SOURCE,
                )
            if not self.overhang_length.has_dimension("[length]"):
                raise _structural_pack_refusal(
                    f"overhang_length must be a [length] quantity; got {self.overhang_length}",
                    subject="overhang_length",
                    source=_GEOMETRY_SOURCE,
                )
            if self.load_type not in (LoadType.POINT, LoadType.DISTRIBUTED):
                raise _structural_pack_refusal(
                    "an overhang member is only encoded for a tip point load or a "
                    f"distributed load on the overhang; got {self.load_type.value}",
                    subject="load_type and support",
                    source=_LOAD_SOURCE,
                )
            if (
                self.load_position is not None
                or self.pair_offset is not None
                or self.loaded_length is not None
            ):
                raise _structural_pack_refusal(
                    "load_position, pair_offset, and loaded_length are not encoded "
                    "for an overhang member",
                    subject="load_position, pair_offset, loaded_length, and support",
                    source=_LOAD_SOURCE,
                )
            if self.mass_per_length is not None:
                raise _structural_pack_refusal(
                    "the resonance screen is not encoded for an overhang member "
                    "(no distributed-mass eigenvalue)",
                    subject="mass_per_length and support",
                    source=_SUPPORT_SOURCE,
                )
        elif self.overhang_length is not None:
            raise _structural_pack_refusal(
                f"overhang_length is only meaningful for an overhang member; got "
                f"{self.support.value}",
                subject="overhang_length and support",
                source=_SUPPORT_SOURCE,
            )
        if self.mass_per_length is not None and not self.mass_per_length.has_dimension(
            "[mass] / [length]"
        ):
            raise _structural_pack_refusal(
                f"mass_per_length must be a [mass] / [length] quantity; got {self.mass_per_length}",
                subject="mass_per_length",
                source=_SECTION_SOURCE,
            )
        if self.min_frequency is not None:
            if not self.min_frequency.has_dimension("[frequency]"):
                raise _structural_pack_refusal(
                    f"min_frequency must be a [frequency] quantity; got {self.min_frequency}",
                    subject="min_frequency",
                    source=_CRITERIA_SOURCE,
                )
            if self.mass_per_length is None:
                raise _structural_pack_refusal(
                    "min_frequency requires a mass_per_length — the fundamental "
                    "cannot be computed without the member's distributed mass",
                    subject="min_frequency and mass_per_length",
                    source=_SECTION_SOURCE,
                )
        if self.triangle_mirrored and (
            self.load_type is not LoadType.TRIANGULAR
            or self.support not in _MIRRORED_TRIANGULAR_CHECKS
        ):
            raise _structural_pack_refusal(
                "triangle_mirrored is only encoded for a cantilever or fixed-pinned "
                f"triangular load; got {self.support.value}/{self.load_type.value}",
                subject="triangle_mirrored, load_type, and support",
                source=_LOAD_SOURCE,
            )
        _refuse_a_non_principal_bending_axis(self.section, "beam")
        if self.twist_restraint is not None and self.section.shear_centre_offset is None:
            raise _structural_pack_refusal(
                f"twist_restraint is declared {self.twist_restraint.value!r}, and this "
                "section's shear centre is on the axis the load acts along, so there is no "
                "twist to restrain and no entry for this to answer. Remove twist_restraint from "
                "element_params, or state a section with a shear_centre_offset",
                subject="twist_restraint",
                source=(
                    "the member's section, which says whether its shear centre is off the "
                    "axis the load acts along"
                ),
            )
        return self


def screen_beam_member(
    member: BeamMember,
    *,
    required_safety_factor: float,
    max_deflection: Quantity | None = None,
    materials: MaterialsDatabase | None = None,
    required_basis: AllowableBasis = DESIGN_BASIS,
) -> Scorecard:
    """Screen a :class:`BeamMember` and return its scorecard.

    Dispatches on the member's support and load type to the matching closed-form
    beam check, then screens the peak bending stress against the material's yield
    strength (at ``required_safety_factor``) and, when a limit is set, the peak
    deflection against it. The deflection limit is the ``max_deflection`` argument,
    or the member's own ``deflection_limit`` when the argument is omitted. A
    member declaring a ``mass_per_length`` also gets its distributed-mass
    fundamental frequency screened against its ``min_frequency`` floor.
    Members whose section records a shear form factor also get a transverse-shear
    entry (τ = k·V/A vs 0.577·Fy) wherever statics gives the peak shear alone; a
    hand-built section, a couple, or an indeterminate member with an off-default load
    gets a NOT_EVALUATED shear entry saying so, rather than none.
    ``materials`` defaults to the bundled database; an unknown material id raises
    its lookup error.
    """
    if max_deflection is None:
        max_deflection = member.deflection_limit
    materials = materials or default_materials_db()
    record = materials.get(member.material)
    common = {
        "length": member.length,
        "second_moment": member.section.second_moment,
        "extreme_fibre": member.section.extreme_fibre,
        "elastic_modulus": record.elastic_modulus.quantity,
    }
    # Every limit state this screen reaches is a size: the bending stress, the peak
    # shear and the deflection are all screened by magnitude, and `beam_member.load` is
    # declared direction-free on that ground. Reading the size here rather than leaving
    # the sign to be dropped later is what keeps the worked lines under the card
    # agreeing with it -- the deflection line read -2.96296 mm under a card reporting
    # 2.963 mm against its limit.
    carried = _screened_magnitude(member.load)
    if member.support is Support.OVERHANG:
        overhang_common = {
            "back_span": member.length,
            "overhang": member.overhang_length,
            "second_moment": member.section.second_moment,
            "extreme_fibre": member.section.extreme_fibre,
            "elastic_modulus": record.elastic_modulus.quantity,
        }
        if member.load_type is LoadType.POINT:
            result = overhang_tip_load(force=carried, **overhang_common)
        else:
            result = overhang_uniform_load(distributed_load=carried, **overhang_common)
    elif member.pair_offset is not None:
        result = simply_supported_symmetric_point_loads(
            force=carried, load_offset=member.pair_offset, **common
        )
    elif member.load_position is not None and member.load_type is LoadType.MOMENT:
        result = _OFFSET_MOMENT_CHECKS[member.support](
            moment=carried, load_position=member.load_position, **common
        )
    elif member.load_position is not None:
        result = _OFFSET_POINT_CHECKS[member.support](
            force=carried, load_position=member.load_position, **common
        )
    elif member.load_type is LoadType.POINT:
        result = _POINT_CHECKS[member.support](force=carried, **common)
    elif member.load_type is LoadType.MOMENT:
        result = _MOMENT_CHECKS[member.support](moment=carried, **common)
    elif member.load_type is LoadType.TRIANGULAR:
        checks = _MIRRORED_TRIANGULAR_CHECKS if member.triangle_mirrored else _TRIANGULAR_CHECKS
        result = checks[member.support](peak_distributed_load=carried, **common)
    elif member.loaded_length is not None:
        checks = _CENTER_PATCH_CHECKS if member.patch_centered else _PARTIAL_UDL_CHECKS
        result = checks[member.support](
            distributed_load=carried, loaded_length=member.loaded_length, **common
        )
    else:
        result = _DISTRIBUTED_CHECKS[member.support](distributed_load=carried, **common)

    yield_allowable = design_allowable(
        record, "yield_strength", material_id=member.material, basis=required_basis
    )
    # A compound adjective in front of a noun: a *simply-supported* beam.
    named_support = spoken(member.support.value, joined_by="-")
    entries = [
        strength_scorecard(
            f"{member.name} bending",
            stress=result.max_bending_stress,
            allowable=yield_allowable.quantity,
            required=required_safety_factor,
            unavailable_detail=yield_allowable.note,
        ).model_copy(
            update={
                "reference": _CLAUSE_FLEXURE,
                # The peak moment depends on the support and load case; the stress
                # it makes on the section does not. The moment is shown as the
                # value the case produced, so the flexure formula reads the same
                # for every one of them.
                "derivation": Derivation(
                    symbolic="σ_b = M · c / I",
                    inputs=(
                        SymbolValue(
                            symbol="M",
                            description=(
                                f"peak bending moment, {named_support} beam under "
                                f"{member.load_type.value} load"
                            ),
                            value=result.max_moment,
                            unit="kN*m",
                        ),
                        SymbolValue(
                            symbol="c",
                            description="distance from the neutral axis to the extreme fibre",
                            value=member.section.extreme_fibre,
                        ),
                        SymbolValue(
                            symbol="I",
                            description="second moment of area about the bending axis",
                            value=member.section.second_moment,
                            unit="mm^4",
                        ),
                    ),
                    result=SymbolValue(
                        symbol="σ_b",
                        description="peak bending stress",
                        value=result.max_bending_stress,
                    ),
                    citation=_CLAUSE_FLEXURE,
                ),
            }
        )
    ]
    if max_deflection is not None:
        update: dict = {"reference": _CLAUSE_DEFLECTION}
        # Assembled by the case, not here. This block used to name the symbols itself, from
        # a fixed F/w, L, E, I set — which is right for the eight full-span cases and for
        # nothing else: an offset load's formula names an `a` nobody declared, and an
        # applied couple was going to be glossed as a distributed load. The case knows
        # which symbols its own formula uses; this only supplies the clause.
        derivation = result.deflection_derivation(_CLAUSE_DEFLECTION)
        if derivation is not None:
            update["derivation"] = derivation
        else:
            # Every load case answers for its deflection one way or the other, so this is
            # never a silence: the six whose peak sits at a solved position say that on the
            # entry, and the report prints the reason beside the fallback table.
            update["underived"] = result.deflection_underived
        entries.append(
            deflection_scorecard(
                f"{member.name} deflection",
                deflection=result.max_deflection,
                limit=max_deflection,
            ).model_copy(update=update)
        )
    if member.mass_per_length is not None:
        fundamental = _MODAL_CHECKS[member.support](
            mass_per_length=member.mass_per_length,
            length=member.length,
            second_moment=member.section.second_moment,
            elastic_modulus=record.elastic_modulus.quantity,
        )
        entries.append(
            frequency_scorecard(
                f"{member.name} resonance",
                frequency=fundamental,
                min_frequency=member.min_frequency,
            )
        )
    shear_entry = _shear_entry(member, yield_allowable, required_safety_factor)
    if shear_entry is not None:
        entries.append(shear_entry)
    wall_entry = _wall_buckling_entry(
        member,
        result,
        yield_allowable,
        record.elastic_modulus.quantity,
        required_safety_factor,
    )
    if wall_entry is not None:
        entries.append(wall_entry)
    twist_entry = _twist_entry(member)
    if twist_entry is not None:
        entries.append(twist_entry)
    return disclosed(
        Scorecard(entries=tuple(entries)),
        yield_allowable,
    )


# Every twist entry renders the same absence, so the sentence is written once: the shear
# centre's position is arithmetic, and whether the load passes through it is not.
_TWIST_IS_NOT_ARITHMETIC = Underived(
    kind=DerivationAbsence.LOOKUP,
    reason=(
        "the verdict is a declaration about the installation, not arithmetic: the shear "
        "centre's position is computed from the section, but whether the load acts through "
        "it, or something holds the section, is a fact nothing here calculates"
    ),
)


_NEEDS_THE_TWIST_SETTLED = Need(
    declaration="element_params.twist_restraint",
    takes=(
        "how the twist of this open section is dealt with: `through_shear_centre` when the "
        "load acts through the shear centre, or `restrained` when something holds the "
        "section against rotating"
    ),
    sources=(ValueSource.USER,),
)


def _twist_entry(member) -> ScorecardEntry | None:
    """An open section's twist entry, or ``None`` for a section with no shear centre offset.

    A channel is not symmetric about the axis the load acts along, so its shear centre is
    not on its web: a transverse load through the web twists it as well as bending it, which
    is why a channel purlin rolls over unless it is restrained. The bending and deflection
    entries beside this one are pure bending, and this says so rather than letting the card
    read as though the twist had been checked. It is NOT_EVALUATED until ``twist_restraint``
    says how the twist is dealt with, and then it passes on that declaration and says so.
    """
    offset = getattr(member.section, "shear_centre_offset", None)
    if offset is None:
        return None
    name = f"{member.name} twist"
    millimetres = offset.to("mm").magnitude
    where = f"{millimetres:.3g} mm outside the back of its web"
    declared = getattr(member, "twist_restraint", None)
    if declared is TwistRestraint.THROUGH_SHEAR_CENTRE:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.PASS,
            detail=(
                f"the load is declared to act through the shear centre, {where}, so no "
                "torsion is applied and the bending entries on this card are the whole of "
                "it. This passes on that declaration, not on a calculation: nothing here "
                "measures where the load lands"
            ),
            reference=_CLAUSE_TORSION,
            underived=_TWIST_IS_NOT_ARITHMETIC,
        )
    if declared is TwistRestraint.RESTRAINED:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.PASS,
            detail=(
                f"the section is declared restrained against rotating, so the twist a load "
                f"off the shear centre ({where}) would cause is held. This passes on that "
                "declaration, not on a calculation, and the force the restraint carries is "
                "not sized here — screen the restraint itself"
            ),
            reference=_CLAUSE_TORSION,
            underived=_TWIST_IS_NOT_ARITHMETIC,
        )
    return ScorecardEntry(
        name=name,
        status=CheckStatus.NOT_EVALUATED,
        detail=(
            f"not evaluated — the shear centre of this section is {where}, so a transverse "
            "load applied anywhere else twists it as well as bending it. The bending and "
            "deflection entries on this card are pure bending: they do not carry the "
            "torsion, and the stress a twist adds is not computed here. Declare "
            "twist_restraint once the load line or the restraint is known"
        ),
        reference=_CLAUSE_TORSION,
        needs=(_NEEDS_THE_TWIST_SETTLED,),
        underived=_TWIST_IS_NOT_ARITHMETIC,
    )


def _box_flats(section: CrossSection) -> tuple[float, float]:
    """The flat width of a box's two walls in mm, breadth then depth.

    Between the walls for a box welded from plates. A rolled box, which states its corner
    radius, is read the way AISC tabulates it: the outside dimension less three walls. That
    is solved out of the Shapes Database's own b/tdes and h/tdes columns, which give
    (B − 3·t)/t on every one of its 525 rectangular rows, to their rounding.
    """
    wall = section.wall_thickness.to("mm").magnitude
    removed = 2.0 if section.corner_radius is None else 3.0
    breadth, depth = (size.to("mm").magnitude for size in section.outside)
    return breadth - removed * wall, depth - removed * wall


def _wall_slenderness_entries(
    member, yield_strength: Quantity, elastic_modulus: Quantity
) -> tuple[ScorecardEntry, ...]:
    """Whether a hollow compression member's wall is a slender element, or nothing.

    The column curve gives a stress, and the screens multiply it by the whole area. That is
    right while the wall holds its shape to yield: a round tube up to D/t = 0.11·E/F_y and
    a box wall up to b/t = 1.40·√(E/F_y), b being the flat between the walls (AISC 360
    Table B4.1a; at F_y = 50 ksi and E = 29,000 ksi those are 63.8 and 33.7, the figures
    AISC's Manual prints). Within them the entry passes and says so. Past them the wall
    buckles first and only part of the area is effective (§E7), which is not computed here,
    so the entry is NOT_EVALUATED: the strength beside it counts metal that is not working.
    """
    section = member.section
    if section.outside is None or section.wall_thickness is None:
        return ()
    name = f"{member.name} wall slenderness"
    wall = section.wall_thickness.to("mm").magnitude
    sizes = [size.to("mm").magnitude for size in section.outside]
    ratio = elastic_modulus.to("MPa").magnitude / yield_strength.to("MPa").magnitude
    if len(sizes) == 1:
        slenderness, limit = sizes[0] / wall, _ROUND_WALL_SLENDER * ratio
        measure, bound = "D/t", f"{_ROUND_WALL_SLENDER:g}·E/F_y"
        symbolic = f"λ_r = {_ROUND_WALL_SLENDER:g} * E / F_y"
    else:
        slenderness, limit = max(_box_flats(section)) / wall, _BOX_WALL_SLENDER * ratio**0.5
        measure, bound = "b/t of the wider wall", f"{_BOX_WALL_SLENDER:.2f}·√(E/F_y)"
        symbolic = f"λ_r = {_BOX_WALL_SLENDER:.2f} * (E / F_y) ** 0.5"
    places = decimals_distinguishing(slenderness, limit, minimum=1)
    figures = f"{measure} = {slenderness:.{places}f} against {bound} = {limit:.{places}f}"
    derivation = Derivation(
        symbolic=symbolic,
        inputs=(
            SymbolValue(symbol="E", description="elastic modulus", value=elastic_modulus),
            SymbolValue(symbol="F_y", description="material yield strength", value=yield_strength),
        ),
        result=SymbolValue(
            symbol="λ_r",
            description=f"largest {measure} at which the wall is not a slender element",
            value=limit,
        ),
        citation=_CLAUSE_COMPRESSION,
    )
    if slenderness <= limit:
        return (
            ScorecardEntry(
                name=name,
                status=CheckStatus.PASS,
                detail=(
                    f"{figures}: the wall is not a slender element, so the whole area "
                    "carries the buckling stress"
                ),
                reference=_CLAUSE_COMPRESSION,
                derivation=derivation,
            ),
        )
    return (
        ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                f"not evaluated — {figures}: the wall is a slender element and buckles "
                "before the member does. The strength on this card counts its whole area, "
                "and the effective area of a slender wall (AISC 360 §E7) is not computed here"
            ),
            reference=_CLAUSE_COMPRESSION,
            derivation=derivation,
            needs=(_NEEDS_A_THICKER_WALL,),
        ),
    )


def _wall_buckling_entry(
    member,
    result,
    yield_allowable: DesignAllowable,
    elastic_modulus: Quantity,
    required_safety_factor: float,
) -> ScorecardEntry | None:
    """The wall local-buckling entry of a hollow beam, or ``None`` for any other section.

    The bending entry holds the extreme fibre to yield, which a thin wall never reaches:
    it buckles first. A section that records its wall (a round tube or a box) is held to
    the moment AISC 360 §F8 or §F7 lets that wall carry, written as the stress it makes on
    the elastic section, M_n / S, so it reads beside the bending entry. A stocky wall
    carries the plastic moment and this entry then passes wherever bending does. A wall
    past what the clause covers is NOT_EVALUATED saying so, never a pass on yield alone.
    """
    section = member.section
    if section.outside is None or section.wall_thickness is None:
        return None
    name = f"{member.name} wall local buckling"
    sizes = [size.to("mm").magnitude for size in section.outside]
    round_tube = len(sizes) == 1
    reference = _CLAUSE_ROUND_HSS if round_tube else _CLAUSE_BOX
    if yield_allowable.quantity is None:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail=yield_allowable.note,
            reference=reference,
            needs=(_material_need("material", "yield_strength"),),
        )
    common = {
        "yield_strength": yield_allowable.quantity,
        "elastic_modulus": elastic_modulus,
        "elastic_section_modulus": section.section_modulus,
    }
    try:
        if round_tube:
            nominal = aisc_round_hss_flexural_strength(
                diameter=section.outside[0],
                thickness=section.wall_thickness,
                plastic_section_modulus=section.plastic_modulus,
                **common,
            )
        else:
            flat_breadth, flat_depth = _box_flats(section)
            nominal = aisc_rectangular_hss_flexural_strength(
                flange_flat_width=Quantity(magnitude=flat_breadth, unit="mm"),
                web_flat_height=Quantity(magnitude=flat_depth, unit="mm"),
                wall_thickness=section.wall_thickness,
                plastic_section_modulus=section.plastic_modulus,
                **common,
            )
    except ValueError as too_thin:
        return ScorecardEntry(
            name=name,
            status=CheckStatus.NOT_EVALUATED,
            detail=f"not evaluated — {too_thin}",
            reference=reference,
            needs=(_NEEDS_A_THICKER_WALL,),
        )
    modulus = section.section_modulus
    capacity = Quantity(
        magnitude=nominal.to("N*mm").magnitude / modulus.to("mm**3").magnitude, unit="MPa"
    )
    return strength_scorecard(
        name,
        stress=result.max_bending_stress,
        allowable=capacity,
        required=required_safety_factor,
    ).model_copy(
        update={
            "reference": reference,
            "derivation": Derivation(
                symbolic="σ_n = M_n / S",
                inputs=(
                    SymbolValue(
                        symbol="M_n",
                        description="moment the wall carries before it buckles locally",
                        value=nominal,
                        unit="kN*m",
                    ),
                    SymbolValue(
                        symbol="S",
                        description="elastic section modulus about the bending axis",
                        value=modulus,
                        unit="mm^3",
                    ),
                ),
                result=SymbolValue(
                    symbol="σ_n",
                    description="bending stress at which the wall buckles locally",
                    value=capacity,
                ),
                citation=reference,
            ),
        }
    )


def _off_default_peak_shear(member) -> tuple[float, bool] | None:
    """The peak transverse shear, in N, of an off-default arrangement, and whether it is a
    bound rather than the value.

    Where statics settles the reactions alone it is the larger one, since shear is constant
    or falls away from the supports: a point load at a from one end of a simple span,
    P·max(a, L − a)/L; a pair at the same offset from each end, P; a point load short of a
    cantilever's tip, P; a patch of length c against one end of a simple span,
    w·c·(2L − c)/(2L), and centred, w·c/2; a patch on a cantilever, w·c; a triangle peaking
    at a cantilever's tip, w·L/2; a couple M anywhere on a simple span, M/L.

    A fixed-fixed or fixed-pinned member is indeterminate. Under a load of one sign, neither
    of its supports reacts more than the whole load W, so |V| ≤ W bounds the shear
    everywhere, and the entry says it is a bound. A couple on one has no such bound, and
    returns None.
    """
    length = member.length.to("mm").magnitude
    indeterminate = member.support in (Support.FIXED_FIXED, Support.FIXED_PINNED)
    if member.load_type is LoadType.MOMENT:
        if member.support is Support.SIMPLY_SUPPORTED:
            return abs(member.load.to("N*mm").magnitude) / length, False
        return None
    if member.load_type is LoadType.POINT:
        force = abs(member.load.to("N").magnitude)
        if indeterminate:
            return force, True
        if member.support is Support.SIMPLY_SUPPORTED:
            if member.pair_offset is not None:
                return force, False
            if member.load_position is not None:
                a = member.load_position.to("mm").magnitude
                return force * max(a, length - a) / length, False
        if member.support is Support.CANTILEVER and member.load_position is not None:
            return force, False
        return None
    w = abs(member.load.to("N/mm").magnitude)
    if member.load_type is LoadType.DISTRIBUTED and member.loaded_length is not None:
        c = member.loaded_length.to("mm").magnitude
        if indeterminate:
            return w * c, True
        if member.support is Support.CANTILEVER:
            return w * c, False
        if member.support is Support.SIMPLY_SUPPORTED:
            if member.patch_centered:
                return w * c / 2, False
            return w * c * (2 * length - c) / (2 * length), False
        return None
    if member.load_type is LoadType.TRIANGULAR and member.triangle_mirrored:
        if indeterminate:
            return w * length / 2, True
        if member.support is Support.CANTILEVER:
            return w * length / 2, False
    return None


def _shear_entry(
    member, yield_allowable: DesignAllowable, required_safety_factor: float
) -> ScorecardEntry | None:
    """The transverse-shear entry for every beam member.

    The tabled (support, load_type) cases at their default positions and the off-default
    arrangements statics settles alone (:func:`_off_default_peak_shear`) are screened. Any
    other member gets an entry saying its shear was not computed, rather than no entry,
    and a section with no shear form factor (hand-built) is NOT_EVALUATED naming it. A
    couple on a cantilever gets none, because it puts no shear in the member.
    """
    off_default = (
        member.load_position is not None
        or member.pair_offset is not None
        or member.loaded_length is not None
        or member.triangle_mirrored
    )
    if member.support is Support.OVERHANG:
        # The overhang carries its whole load in shear at the inner support -- V = F for a tip
        # point load, w*c for an overhang-only UDL -- but that is only the overhang segment.
        # The BACK SPAN carries the constant shear |R_A| = F*c/L (point) or w*c^2/(2L) (UDL),
        # which OVERTAKES the overhang value once c > L (or c > 2L). Nothing constrains c
        # against L, so a long overhang used to report the short-overhang shear and pass:
        # at c = 4L the reported safety factor was 4x the true one, unconservatively.
        span_mm = member.length.to("mm").magnitude
        overhang_mm = member.overhang_length.to("mm").magnitude
        if member.load_type is LoadType.POINT:
            factor = max(1.0, overhang_mm / span_mm)
        else:
            factor = max(1.0, overhang_mm / (2.0 * span_mm))
        shear_length = member.overhang_length
    else:
        factor = _PEAK_SHEAR_FACTORS.get((member.support, member.load_type))
        shear_length = member.length
    if member.load_type is LoadType.MOMENT:
        if member.support is Support.CANTILEVER:
            # A couple on a cantilever bends it uniformly and puts no transverse shear in it
            # anywhere, so there is no shear check to report, not one that could not run.
            return None
        off_default = True
    off_default_shear = _off_default_peak_shear(member) if off_default else None
    if (off_default and off_default_shear is None) or (not off_default and factor is None):
        # Named, not dropped: a card with no shear entry reads as a member nobody needed to
        # check in shear, and one with a pair of loads near a support is exactly one that
        # does.
        return ScorecardEntry(
            name=f"{member.name} shear",
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                "not evaluated — the peak shear of a "
                f"{spoken(member.support.value, joined_by='-')} member under this "
                f"{member.load_type.value} load arrangement is not computed here; its "
                "bending and deflection entries are"
            ),
            reference=_CLAUSE_BEAM_SHEAR,
        )
    if member.section.shear_form_factor is None:
        return ScorecardEntry(
            name=f"{member.name} shear",
            status=CheckStatus.NOT_EVALUATED,
            detail="not evaluated — the section records no shear form factor",
            reference=_CLAUSE_BEAM_SHEAR,
            needs=(_NEEDS_A_SHEAR_FORM_FACTOR,),
        )
    if off_default_shear is not None:
        peak_shear = Quantity(magnitude=off_default_shear[0], unit="N")
    elif member.load_type is LoadType.POINT:
        peak_shear = Quantity(magnitude=factor * member.load.to("N").magnitude, unit="N")
    else:
        peak_shear = Quantity(
            magnitude=factor * member.load.to("N/mm").magnitude * shear_length.to("mm").magnitude,
            unit="N",
        )
    # The PEAK shear, which is a size: the entry screens it against 0.577*Fy and the sign
    # tells a reader nothing about whether the web yields. `beam.max_transverse_shear_stress`
    # keeps the sign for a direct caller, so the magnitude is taken here, beside the card
    # that reads it -- the shear line printed -1 MPa under a safety factor of 144.25.
    peak_shear = _screened_magnitude(peak_shear)
    shear = max_transverse_shear_stress(
        shear_force=peak_shear,
        area=member.section.area,
        form_factor=member.section.shear_form_factor,
    )
    # The same basis-gated yield the bending entry reads. This used to be the record's own
    # value, so on the nine materials that carry only a typical yield the bending entry
    # refused and the shear entry on the same member passed on the number it refused.
    if yield_allowable.quantity is None:
        return ScorecardEntry(
            name=f"{member.name} shear",
            status=CheckStatus.NOT_EVALUATED,
            detail=yield_allowable.note,
            reference=_CLAUSE_BEAM_SHEAR,
            needs=(_material_need("material", "yield_strength"),),
        )
    shear_yield = Quantity(
        magnitude=_SHEAR_YIELD_FRACTION * yield_allowable.quantity.to("MPa").magnitude,
        unit="MPa",
    )
    derivation = Derivation(
        # The form factor k carries the section shape: 3/2 for a rectangle, 4/3 for
        # a circle — the peak at the neutral axis, not the V/A average.
        symbolic="τ = k · V / A",
        inputs=(
            SymbolValue(
                symbol="k",
                description="section shear form factor, peak over average",
                value=member.section.shear_form_factor,
            ),
            SymbolValue(
                symbol="V",
                description=(
                    "an upper bound on the peak transverse shear: the whole load, which "
                    "neither support of an indeterminate member can exceed"
                    if off_default_shear is not None and off_default_shear[1]
                    else "peak transverse shear force in the span"
                ),
                value=peak_shear,
                unit="kN",
            ),
            SymbolValue(symbol="A", description="cross-sectional area", value=member.section.area),
        ),
        result=SymbolValue(symbol="τ", description="peak transverse shear stress", value=shear),
        citation=_CLAUSE_BEAM_SHEAR,
    )
    entry = strength_scorecard(
        f"{member.name} shear",
        stress=shear,
        allowable=shear_yield,
        required=required_safety_factor,
    ).model_copy(update={"reference": _CLAUSE_BEAM_SHEAR, "derivation": derivation})
    if off_default_shear is not None and off_default_shear[1]:
        entry = entry.model_copy(
            update={
                "detail": (
                    f"{entry.detail} (on the whole load as the shear: the member is "
                    "indeterminate and its reactions are not computed, so this is a bound)"
                )
            }
        )
    return entry


class ColumnMember(GuardedInputs):
    """A structural compression member and what a buckling screen needs.

    The screen buckles the member about the least axis ``section`` carries
    (its ``least_radius_of_gyration``) — a strong-axis declaration cannot
    inflate the capacity. A hand-built section with no transverse second
    moment is screened about its declared bending axis, so the caller owns
    the weak-axis choice there. ``end_condition`` sets the effective-length
    factor; ``axial_load`` is the compressive force; ``material`` a database
    id (E and yield drive the screen).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    signed_fields = ("axial_load",)
    # A zero length got past construction and was refused by the buckling formula as
    # `effective_length`, a field no document writes.
    positive_fields = ("length",)

    name: Named
    section: MemberSection
    length: Quantity
    end_condition: ColumnEnd = ColumnEnd.PINNED_PINNED
    axial_load: Quantity
    material: str

    @model_validator(mode="after")
    def _well_formed(self) -> ColumnMember:
        if not self.length.has_dimension("[length]"):
            raise _structural_pack_refusal(
                f"length must be a [length] quantity; got {self.length}",
                subject="length",
                source=_GEOMETRY_SOURCE,
            )
        if not self.axial_load.has_dimension("[force]"):
            raise _structural_pack_refusal(
                f"axial_load must be a [force] quantity; got {self.axial_load}",
                subject="axial_load",
                source=_LOAD_SOURCE,
            )
        _refuse_a_withheld_weak_axis(self.section, "column")
        return self


def _refuse_a_withheld_weak_axis(section, kind: str) -> None:
    """Refuse a compression member whose section withheld the weak axis it would buckle on.

    A section that records a shear centre off its web is an open, singly-symmetric one — a
    channel. :meth:`~anvilate.analysis.section.CrossSection.channel` reports no
    ``second_moment_transverse`` on purpose, because a rolled channel's weak axis turns on
    the flange taper its four tabulated dimensions do not give. The compression screens
    buckle a member about the least axis the section carries, and with the weak one absent
    that falls back to the STRONG axis: a C10X30 would be screened on r = 3.43 in where its
    weak axis is nearer 0.92, over-stating what it carries by about four times. So this is
    refused, not screened and not passed.
    """
    if getattr(section, "shear_centre_offset", None) is None:
        return
    if section.second_moment_transverse is not None:
        return
    raise _structural_pack_refusal(
        f"this is a channel, and a {kind} buckles about the weak axis it states none for. A "
        "rolled channel's weak axis turns on the flange taper its four dimensions do not "
        "give, and derived from them it reads up to 30% high. Screen it as a beam_member, "
        "or state second_moment_transverse with the section's other properties",
        subject="section",
        source="the rolled-section table's weak-axis second moment (I_y), or the section drawing",
    )


def _refuse_a_non_principal_bending_axis(section, kind: str) -> None:
    """Refuse a flexural member whose section bends about an axis that is not principal.

    A section stating a ``principal_axis_tangent`` says its own axes are tilted off the ones
    its properties are given about — a single angle, whose principal axes lie across its
    legs. Bending such a section in the plane of a leg is not uniaxial bending: it curves
    about both principal axes at once and deflects out of the load plane, so the stress is
    higher than ``M/S`` about either leg. The screens here compute exactly that ``M/S``, so
    they would under-state it. The single-angle flexure clause of AISC 360-16 Chapter F is
    not implemented, so this is refused rather than screened low. It is cited by chapter,
    as flexure is here, because pinning the clause number would need the edition-difference
    entry read off AISC's 360-22 comparison, and the publisher refuses that fetch (403).

    An angle in pure compression is fine, and screened: :attr:`least_radius_of_gyration`
    takes the minor principal axis, which is the one a strut bows about.
    """
    tangent = getattr(section, "principal_axis_tangent", None)
    if not tangent:
        return
    raise _structural_pack_refusal(
        f"this section's principal axes are tilted off its legs (tan α = {tangent:.3g}), so "
        f"a {kind} loaded in the plane of a leg bends about both at once and this screen's "
        "M/S would read under the real stress. The single-angle flexure clause of AISC "
        "360-16 Chapter F is not implemented. Screen it as a column_member, which buckles "
        "it about its minor principal axis, or state a section whose axes are its own",
        subject="section",
        source="the single-angle flexure clause of AISC 360-16 Chapter F, or the section drawing",
    )


def screen_column_member(
    member: ColumnMember,
    *,
    required_safety_factor: float,
    materials: MaterialsDatabase | None = None,
    required_basis: AllowableBasis = DESIGN_BASIS,
) -> Scorecard:
    """Screen a :class:`ColumnMember` for buckling and return its scorecard.

    Computes the slenderness λ = K·L/r about the section's LEAST radius of gyration —
    a pin-ended column bows whichever way is easiest, whatever axis was declared — and
    takes the AISC 360 §E3 flexural buckling stress from it: F_cr = 0.658^(F_y/F_e)·F_y
    while F_y/F_e ≤ 2.25, and 0.877·F_e above it. The critical stress is screened against
    the applied axial stress (load/area) at ``required_safety_factor``. ``materials``
    defaults to the bundled database. A net tension (a negative ``axial_load``) does not
    buckle, and the screen says so rather than buckling its magnitude.

    This screen used to compute Euler above a transition slenderness and the J. B.
    Johnson parabola below it, while citing §E either way. Those are different curves:
    the old pair ran 9-14% HIGH for a small A36 section, which was enough to flip a
    verdict at a required safety factor of 2.6. The §E3 curve is the one the citation
    names, and its elastic branch carries the 0.877 out-of-straightness knockdown the
    bare Euler stress does not.
    """
    if member.axial_load.magnitude < 0:
        return _refused(
            (f"{member.name} buckling",),
            f"not evaluated — the axial_load is a net tension ({member.axial_load}), which "
            "does not buckle; screen the member in tension with `screen_tension_member`",
            _CLAUSE_COMPRESSION,
            needs=(),
        )
    materials = materials or default_materials_db()
    record = materials.get(member.material)
    modulus = record.elastic_modulus.quantity
    column_allowable = design_allowable(
        record, "yield_strength", material_id=member.material, basis=required_basis
    )
    if column_allowable.quantity is None:
        return _refused(
            (f"{member.name} buckling",),
            column_allowable.note,
            needs=(_material_need("material", "yield_strength"),),
        )
    yield_strength = column_allowable.quantity

    effective_length = Quantity(
        magnitude=member.end_condition.factor() * member.length.to("mm").magnitude,
        unit="mm",
    )
    lam = slenderness_ratio(
        effective_length=effective_length,
        radius_of_gyration=member.section.least_radius_of_gyration,
    )
    # AISC 360 §E3, which is what this entry cites. It used to compute Euler above the
    # transition slenderness and the Johnson parabola below it, and stamp the §E citation
    # on the result anyway. The two curves are not the same: for a 50 x 50 mm A36 section
    # the old one ran 9-14% HIGH, which was enough to flip a verdict (a 3 m post at
    # required_safety_factor = 2.6 passed at 2.856 and fails at 2.504 on the real curve).
    # §E3 is the modern column curve and it is the one the reference names.
    euler = euler_critical_stress(elastic_modulus=modulus, slenderness_ratio=lam)
    critical = aisc_flexural_buckling_stress(yield_strength=yield_strength, euler_stress=euler)
    inelastic = yield_strength.to("MPa").magnitude / euler.to("MPa").magnitude <= 2.25
    regime = "AISC E3 inelastic" if inelastic else "AISC E3 elastic"

    applied = axial_stress(force=member.axial_load, area=member.section.area)
    yield_symbol = SymbolValue(
        symbol="F_y", description="material yield strength", value=yield_strength
    )
    euler_symbol = SymbolValue(
        symbol="F_e",
        description="elastic (Euler) buckling stress π²·E/λ²",
        value=euler,
    )
    if inelastic:
        derivation = Derivation(
            symbolic="F_cr = 0.658 ** (F_y / F_e) * F_y",
            inputs=(yield_symbol, euler_symbol),
            result=SymbolValue(
                symbol="F_cr",
                description=(
                    f"inelastic flexural buckling stress (F_y/F_e = "
                    f"{yield_strength.to('MPa').magnitude / euler.to('MPa').magnitude:.3g} "
                    f"≤ 2.25), at λ = {lam:.3g}"
                ),
                value=critical,
            ),
            citation=_CLAUSE_COMPRESSION,
        )
    else:
        derivation = Derivation(
            symbolic="F_cr = 0.877 * F_e",
            inputs=(euler_symbol,),
            result=SymbolValue(
                symbol="F_cr",
                description=(
                    f"elastic flexural buckling stress (F_y/F_e = "
                    f"{yield_strength.to('MPa').magnitude / euler.to('MPa').magnitude:.3g} "
                    f"> 2.25), the Euler stress with the §E3 out-of-straightness "
                    f"knockdown, at λ = {lam:.3g}"
                ),
                value=critical,
            ),
            citation=_CLAUSE_COMPRESSION,
        )
    entry = strength_scorecard(
        f"{member.name} buckling ({regime})",
        stress=applied,
        allowable=critical,
        required=required_safety_factor,
    ).model_copy(update={"reference": _CLAUSE_COMPRESSION, "derivation": derivation})
    if entry.status is CheckStatus.FAIL:
        # A DIRECTION, not a value, and the reason is the §E3 curve's two branches. In the
        # elastic one the critical stress goes as 1/L² and the length that reaches the
        # margin would be L·√(SF/required) exactly — but a length short enough to clear the
        # check often lands in the INELASTIC branch, where F_cr = 0.658^(F_y/F_e)·F_y has
        # no closed inverse. A value that is right only when the answer happens to stay on
        # one side of λ = 4.71√(E/F_y) is worse than a direction that is right everywhere.
        #
        # And it IS right everywhere: the margin falls monotonically with the unbraced
        # length across both branches, swept in tests/test_structural.py. Bracing a column
        # is the standard fix, and the unbraced length — unlike a beam's span, which the
        # architecture fixes — is what that decision changes.
        entry = entry.model_copy(
            update={
                "repair_hint": RepairHint.directional(
                    "length",
                    direction=Direction.DECREASE,
                    provenance=(
                        "AISC §E3 margin, monotone in the unbraced length through both "
                        "branches — no closed inverse across the inelastic one"
                    ),
                )
            }
        )
    return disclosed(
        Scorecard(entries=(entry, *_wall_slenderness_entries(member, yield_strength, modulus))),
        column_allowable,
    )


class BoltedConnection(GuardedInputs):
    """A bolted lap/clevis connection transferring a transverse load.

    ``bolt_diameter`` is the shank diameter, ``shear_planes`` 1 (single) or 2
    (double), ``plate_thickness`` the bearing plate; ``load`` the transferred
    force. ``bolt_material`` and ``plate_material`` are database ids — the bolt's
    yield sets the shear allowable (0.577·S_y) and the plate's the bearing one.
    An optional ``tension`` (a hanger or prying pull along the bolt axis) adds a
    bolt tension check and the §J3.7 combined tension-plus-shear interaction.
    An optional ``edge_distance`` (bolt center to the plate edge, in the load
    direction) adds the §J3.10 bolt-hole tear-out check.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    positive_fields = ("bolt_diameter", "plate_thickness")
    signed_fields = (
        "load",
        "tension",
    )

    name: Named
    bolt_diameter: Quantity
    plate_thickness: Quantity
    load: Quantity
    bolt_material: str
    plate_material: str
    shear_planes: int = 1
    tension: Quantity | None = None
    edge_distance: Quantity | None = None

    @model_validator(mode="after")
    def _well_formed(self) -> BoltedConnection:
        for value, name in (
            (self.bolt_diameter, "bolt_diameter"),
            (self.plate_thickness, "plate_thickness"),
        ):
            if not value.has_dimension("[length]"):
                raise _structural_pack_refusal(
                    f"{name} must be a [length] quantity; got {value}",
                    subject=name,
                    source=_structural_pack_input_source(name),
                )
        if not self.load.has_dimension("[force]"):
            raise _structural_pack_refusal(
                f"load must be a [force] quantity; got {self.load}",
                subject="load",
                source=_LOAD_SOURCE,
            )
        if self.tension is not None:
            if not self.tension.has_dimension("[force]"):
                raise _structural_pack_refusal(
                    f"tension must be a [force] quantity; got {self.tension}",
                    subject="tension",
                    source=_LOAD_SOURCE,
                )
            if self.tension.to("N").magnitude < 0:
                raise _structural_pack_refusal(
                    f"tension must be non-negative; got {self.tension}",
                    subject="tension",
                    source=_LOAD_SOURCE,
                )
        if self.shear_planes < 1:
            raise _structural_pack_refusal(
                f"shear_planes must be a positive integer; got {self.shear_planes}",
                subject="shear_planes",
                source=_GEOMETRY_SOURCE,
            )
        if self.edge_distance is not None:
            if not self.edge_distance.has_dimension("[length]"):
                raise _structural_pack_refusal(
                    f"edge_distance must be a [length] quantity; got {self.edge_distance}",
                    subject="edge_distance",
                    source=_GEOMETRY_SOURCE,
                )
            if self.edge_distance.to("mm").magnitude <= self.bolt_diameter.to("mm").magnitude / 2:
                raise _structural_pack_refusal(
                    f"edge_distance ({self.edge_distance}) must exceed half the bolt "
                    f"diameter ({self.bolt_diameter}) — the hole would break the edge",
                    subject="edge_distance and bolt_diameter",
                    source=_GEOMETRY_SOURCE,
                )
        return self


# What a check here could not run without, for the report in `anvilate.needs`.
_NEEDS_A_LOAD = Need(
    declaration="element_params.load",
    takes="the load the connection or plate transfers",
    dimension="[force]",
    units=("kN", "kip"),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)
_NEEDS_AN_AXIAL_LOAD = Need(
    declaration="element_params.axial_load",
    takes="the axial load the member carries",
    dimension="[force]",
    units=("kN", "kip"),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)
_NEEDS_A_MOMENT = Need(
    declaration="element_params.moment",
    takes="the bending moment the member carries",
    dimension="[force] * [length]",
    units=("kN*m", "kip*ft"),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)


def screen_bolted_connection(
    connection: BoltedConnection,
    *,
    required_safety_factor: float,
    materials: MaterialsDatabase | None = None,
    required_basis: AllowableBasis = DESIGN_BASIS,
) -> Scorecard:
    """Screen a :class:`BoltedConnection`'s failure modes into a scorecard.

    Screens the bolt shear stress against the bolt's shear yield (0.577·S_y) and
    the plate bearing stress against the plate's yield, both at
    ``required_safety_factor``. If the connection declares an ``edge_distance``,
    the §J3.10 bolt-hole tear-out follows: R_n = 1.2·l_c·t·Fu on the clear distance
    l_c = edge_distance − d/2 (hole taken at the shank diameter), capped by bearing
    deformation at 2.4·d·t·Fu. If it declares a ``tension``, two more entries
    follow: the bolt's direct tensile stress against its yield (§J3.6) and the
    von Mises combined tension-plus-shear equivalent stress (§J3.7 combined
    loading). ``materials`` defaults to the bundled database.
    """
    materials = materials or default_materials_db()
    bolt = materials.get(connection.bolt_material)
    plate = materials.get(connection.plate_material)
    bolt_allowable = design_allowable(
        bolt, "yield_strength", material_id=connection.bolt_material, basis=required_basis
    )
    plate_allowable = design_allowable(
        plate, "yield_strength", material_id=connection.plate_material, basis=required_basis
    )
    plate_ultimate = design_allowable(
        plate, "ultimate_strength", material_id=connection.plate_material, basis=required_basis
    )
    if bolt_allowable.quantity is None or plate_allowable.quantity is None:
        return _refused(
            (
                f"{connection.name} plate bearing",
                f"{connection.name} bolt shear",
                f"{connection.name} edge tear-out",
            ),
            bolt_allowable.note or plate_allowable.note,
            needs=tuple(
                _material_need(field, "yield_strength")
                for field, allowable in (
                    ("bolt_material", bolt_allowable),
                    ("plate_material", plate_allowable),
                )
                if allowable.quantity is None
            ),
        )

    # The two entries this load drives -- the bolt shear and the plate bearing -- screen a
    # stress as a size, and their derivations printed the signed figure anyway: a plate
    # bearing entry reporting a safety factor of 0.67 carried -375 MPa under it. The
    # Section J3.10 tear-out DOES read the sign: a compressive load bears on the far side of
    # the hole and tears nothing out, and it refuses one. So the magnitude is used here and
    # `connection.load` is passed through to the tear-out, which is why this field is not
    # declared direction-free and the element sign sweep still sees its sign.
    carried = _screened_magnitude(connection.load)

    shear = bolt_shear_stress(
        force=carried,
        diameter=connection.bolt_diameter,
        shear_planes=connection.shear_planes,
    )
    bolt_sy = bolt_allowable.quantity.to("MPa").magnitude
    shear_yield = Quantity(magnitude=_SHEAR_YIELD_FRACTION * bolt_sy, unit="MPa")

    bearing = bearing_stress(
        force=carried,
        diameter=connection.bolt_diameter,
        thickness=connection.plate_thickness,
    )
    load_symbol = SymbolValue(
        symbol="P",
        description="magnitude of the load transferred by the connection",
        value=carried,
    )
    diameter_symbol = SymbolValue(
        symbol="d", description="bolt shank diameter", value=connection.bolt_diameter
    )
    thickness_symbol = SymbolValue(
        symbol="t", description="plate thickness", value=connection.plate_thickness
    )
    entries = [
        strength_scorecard(
            f"{connection.name} bolt shear",
            stress=shear,
            allowable=shear_yield,
            required=required_safety_factor,
        ).model_copy(
            update={
                "reference": _CLAUSE_BOLT_SHEAR,
                "derivation": Derivation(
                    symbolic="τ = P / (n · π · d² / 4)",
                    inputs=(
                        load_symbol,
                        SymbolValue(
                            symbol="n",
                            description="shear planes through the bolt",
                            value=float(connection.shear_planes),
                        ),
                        diameter_symbol,
                    ),
                    result=SymbolValue(symbol="τ", description="bolt shear stress", value=shear),
                    citation=_CLAUSE_BOLT_SHEAR,
                ),
            }
        ),
        strength_scorecard(
            f"{connection.name} plate bearing",
            stress=bearing,
            allowable=plate_allowable.quantity,
            required=required_safety_factor,
        ).model_copy(
            update={
                "reference": _CLAUSE_BEARING,
                "derivation": Derivation(
                    symbolic="σ_p = P / (d · t)",
                    inputs=(load_symbol, diameter_symbol, thickness_symbol),
                    result=SymbolValue(
                        symbol="σ_p",
                        description="bearing stress on the projected hole area",
                        value=bearing,
                    ),
                    citation=_CLAUSE_BEARING,
                ),
            }
        ),
    ]
    if connection.edge_distance is not None:
        d_mm = connection.bolt_diameter.to("mm").magnitude
        t_mm = connection.plate_thickness.to("mm").magnitude
        fu = plate_ultimate.quantity.to("MPa").magnitude
        clear = connection.edge_distance.to("mm").magnitude - d_mm / 2
        tear_capacity = _TEAROUT_CLEAR_FRACTION * clear * t_mm * fu
        deformation_cap = _TEAROUT_BEARING_CAP_FRACTION * d_mm * t_mm * fu
        capacity = min(tear_capacity, deformation_cap)
        load_n = connection.load.to("N").magnitude
        tearout_sf = capacity / load_n if load_n > 0 else None
        ultimate_symbol = SymbolValue(
            symbol="F_u",
            description="plate ultimate tensile strength",
            value=plate_ultimate.quantity,
        )
        # §J3.10 takes the lesser of tear-out on the clear distance and the
        # bearing-deformation cap. Show the one that actually governed rather than
        # a min() the reader has to evaluate.
        if tear_capacity <= deformation_cap:
            tearout_derivation = Derivation(
                symbolic="R_n = 1.2 · l_c · t · F_u",
                inputs=(
                    SymbolValue(
                        symbol="l_c",
                        description="clear distance from hole edge to plate edge, e − d/2",
                        value=Quantity(magnitude=clear, unit="mm"),
                    ),
                    thickness_symbol,
                    ultimate_symbol,
                ),
                result=SymbolValue(
                    symbol="R_n",
                    description="tear-out capacity (below the bearing-deformation cap)",
                    value=Quantity(magnitude=capacity, unit="N"),
                ),
                citation=_CLAUSE_BEARING,
            )
        else:
            tearout_derivation = Derivation(
                symbolic="R_n = 2.4 · d · t · F_u",
                inputs=(diameter_symbol, thickness_symbol, ultimate_symbol),
                result=SymbolValue(
                    symbol="R_n",
                    description=(
                        "bearing-deformation cap, which governs below the tear-out capacity"
                    ),
                    value=Quantity(magnitude=capacity, unit="N"),
                ),
                citation=_CLAUSE_BEARING,
            )
        entries.append(
            ScorecardEntry.from_safety_factor(
                f"{connection.name} edge tear-out",
                computed=tearout_sf,
                required=required_safety_factor,
                unavailable=(
                    "the connection's load is zero, so there is no demand to screen; declare the "
                    "`load` the joint transfers"
                    if connection.load.magnitude == 0
                    else f"the connection's load is negative ({connection.load}), so the bolt "
                    "bears toward the opposite edge from the one edge_distance measures; "
                    "declare the load as a magnitude and the edge_distance it tears toward"
                ),
                needs=(_NEEDS_A_LOAD,) if connection.load.magnitude == 0 else (),
            ).model_copy(update={"reference": _CLAUSE_BEARING, "derivation": tearout_derivation})
        )
    if connection.tension is not None:
        tensile = axial_stress(
            force=connection.tension, area=circular_area(connection.bolt_diameter)
        )
        combined = von_mises_plane_stress(
            sigma_x=tensile, sigma_y=Quantity(magnitude=0.0, unit="MPa"), tau_xy=shear
        )
        tension_symbol = SymbolValue(
            symbol="P_t", description="tensile load on the bolt", value=connection.tension
        )
        shear_result = SymbolValue(symbol="τ", description="bolt shear stress", value=shear)
        tensile_result = SymbolValue(
            symbol="σ_t", description="bolt direct tensile stress", value=tensile
        )
        entries.append(
            strength_scorecard(
                f"{connection.name} bolt tension",
                stress=tensile,
                allowable=bolt_allowable.quantity,
                required=required_safety_factor,
            ).model_copy(
                update={
                    "reference": _CLAUSE_BOLT_SHEAR,
                    "derivation": Derivation(
                        symbolic="σ_t = P_t / (π · d² / 4)",
                        inputs=(tension_symbol, diameter_symbol),
                        result=tensile_result,
                        citation=_CLAUSE_BOLT_SHEAR,
                    ),
                }
            )
        )
        entries.append(
            strength_scorecard(
                f"{connection.name} combined tension+shear",
                stress=combined,
                allowable=bolt_allowable.quantity,
                required=required_safety_factor,
            ).model_copy(
                update={
                    "reference": _CLAUSE_BOLT_COMBINED,
                    "derivation": Derivation(
                        # Plane stress with no transverse direct stress, so the
                        # general von Mises form collapses to tension and shear.
                        symbolic="σ_vm = √(σ_t² + 3 · τ²)",
                        inputs=(tensile_result, shear_result),
                        result=SymbolValue(
                            symbol="σ_vm",
                            description="von Mises equivalent stress under combined loading",
                            value=combined,
                        ),
                        citation=_CLAUSE_BOLT_COMBINED,
                    ),
                }
            )
        )
    return disclosed(
        Scorecard(entries=tuple(_bolted_hints(entries, connection, required_safety_factor))),
        bolt_allowable,
        plate_allowable,
        plate_ultimate,
    )


def _next_coarse_thread(solved_mm: float, declared: Quantity) -> str:
    """What ISO 261 lists at or above a solved bolt diameter, as a provenance clause.

    A bolt is bought, not turned: 11.3 mm is a shank nobody stocks. The solved value stays
    the hint's value -- it is the least diameter that clears the check -- and the next listed
    thread is reported beside it.

    Only when the DECLARED diameter is itself a listed coarse size. That is how the screen
    knows which catalogue the caller is working from: this check carries an AISC clause and
    a connection detailed in inches would be answered with an M-size nobody on that drawing
    can buy, and no inch thread table is bundled to answer it with. A 12.7 mm bolt is a
    half-inch bolt that happens to be declared in millimetres, and it gets no clause.
    """
    table = default_thread_table()
    coarse = sorted((float(size[1:]), size) for size in table.sizes() if "x" not in size)
    held = declared.to("mm").magnitude
    if not any(abs(held - diameter) < 1e-9 for diameter, _ in coarse):
        return ""
    for diameter, size in coarse:
        if diameter >= solved_mm:
            return f"; ISO 261 lists {size} next"
    return ""


def _bolted_hints(
    entries: list[ScorecardEntry], connection: BoltedConnection, required: float
) -> list[ScorecardEntry]:
    """Each failing bolted check named to the knob that is actually its own.

    Three knobs, and they do not agree. Bolt shear and bolt tension both go as 1/d², so a
    bigger bolt is their answer. Plate bearing goes as 1/(d·t), and the answer given here is
    the PLATE, because the diameter is the shackle's or the standard's while the plate is
    the detailer's. Tear-out is the reason that matters: R_n is linear in the clear distance
    l_c = e − d/2, so **a bigger bolt makes tear-out worse**. A card that answered every
    check with the diameter would hand a detailer a bolt that fails a check it just passed.

    The combined tension+shear check is left alone: it moves with both the bolt and the
    load and there is no single knob to name.
    """
    diameter = connection.bolt_diameter.to("mm").magnitude
    thickness = connection.plate_thickness.to("mm").magnitude
    hinted: list[ScorecardEntry] = []
    for entry in entries:
        if entry.status is not CheckStatus.FAIL or not entry.safety_factor:
            hinted.append(entry)
            continue
        shortfall = required / entry.safety_factor
        if entry.name.endswith(("bolt shear", "bolt tension")):
            wanted = diameter * shortfall**0.5
            # A declared edge distance is a ceiling on the bolt: the model refuses a hole
            # whose radius reaches the plate edge, and this solve walked past it. At a
            # required factor of 20 the clevis asked for a 72.8 mm bolt in a plate with
            # 30 mm of edge -- a repair the caller cannot enter at all. And a bigger bolt
            # makes the tear-out on that same edge WORSE, since l_c = e − d/2, so there is
            # no single value here: the edge distance has to grow with the bolt.
            edge_mm = (
                connection.edge_distance.to("mm").magnitude
                if connection.edge_distance is not None
                else None
            )
            if edge_mm is not None and wanted >= 2.0 * edge_mm:
                hint = RepairHint.directional(
                    "bolt_diameter",
                    direction=Direction.INCREASE,
                    provenance=(
                        f"bolt stress goes as 1/d², but the {wanted:.6g} mm that reaches the "
                        f"margin needs more than the declared edge_distance "
                        f"({connection.edge_distance}) allows -- and a bigger bolt shortens "
                        "the clear distance the tear-out is linear in, so the edge has to "
                        "grow with it"
                    ),
                )
            else:
                hint = RepairHint.solved(
                    "bolt_diameter",
                    direction=Direction.INCREASE,
                    value=wanted,
                    unit="mm",
                    provenance="bolt stress, which goes as 1/d²"
                    + (
                        # The shear check only. Both checks model the bolt as a plain bar
                        # of the declared shank diameter, and that is right for a shear
                        # plane through the shank -- but an M12's thread stress area is
                        # 84.3 mm² against the 113 mm² of a 12 mm bar, so a reader who
                        # bought the M12 this clause named and re-declared 12 mm against
                        # the TENSION check would be 34% optimistic. The thread the
                        # standard lists is not the bar the tension check assumes.
                        _next_coarse_thread(wanted, connection.bolt_diameter)
                        if entry.name.endswith("bolt shear")
                        else ""
                    ),
                )
        elif entry.name.endswith("plate bearing"):
            hint = RepairHint.solved(
                "plate_thickness",
                direction=Direction.INCREASE,
                value=thickness * shortfall,
                unit="mm",
                provenance="bearing stress, which is linear in the plate thickness",
            )
        elif entry.name.endswith("edge tear-out") and connection.edge_distance is not None:
            # R_n = 1.2·l_c·t·F_u is linear in l_c, and l_c is e − d/2, so the edge
            # distance moves by the shortfall in the CLEAR distance, not in itself.
            clear = connection.edge_distance.to("mm").magnitude - diameter / 2.0
            # But §J3.10 is the LESSER of that and the 2.4·d·t·F_u bearing-deformation cap,
            # which the edge distance does not move at all. Past the point where 1.2·l_c
            # overtakes 2.4·d the solve above names an edge distance that reaches a margin
            # the connection cannot: applying it took the clevis from 1.76 to 2.56 against a
            # required 6, and the detailer who cut the plate to it would find the check
            # still failing. Both terms ARE linear in the plate thickness, so that is the
            # knob that reaches the margin once the cap governs.
            reachable = _TEAROUT_BEARING_CAP_FRACTION * diameter / (_TEAROUT_CLEAR_FRACTION * clear)
            if shortfall > reachable:
                hint = RepairHint.solved(
                    "plate_thickness",
                    direction=Direction.INCREASE,
                    value=thickness * shortfall,
                    unit="mm",
                    provenance=(
                        "plate thickness, which both §J3.10 terms are linear in, past the "
                        "point where the 2.4·d·t·F_u bearing-deformation cap governs and "
                        "the edge distance stops reaching the margin"
                    ),
                )
            else:
                hint = RepairHint.solved(
                    "edge_distance",
                    direction=Direction.INCREASE,
                    value=clear * shortfall + diameter / 2.0,
                    unit="mm",
                    provenance="clear distance to the hole, which the tear-out is linear in",
                )
        else:
            hinted.append(entry)
            continue
        hinted.append(entry.model_copy(update={"repair_hint": hint}))
    return hinted


class WeldedConnection(GuardedInputs):
    """A fillet-welded connection carrying a load in shear on the weld throat.

    ``leg_size`` is the fillet leg w (the effective throat is 0.707·w),
    ``weld_length`` the total weld length L, ``load`` the transferred force, and
    ``electrode_strength`` the weld-metal tensile strength F_EXX (e.g. 483 MPa for
    an E70 electrode). The allowable weld shear is 0.6·F_EXX (AISC §J2.4).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    signed_fields = ("load",)
    positive_fields = ("weld_length", "electrode_strength")

    name: Named
    leg_size: Quantity
    weld_length: Quantity
    load: Quantity
    electrode_strength: Quantity

    @model_validator(mode="after")
    def _well_formed(self) -> WeldedConnection:
        for value, name in ((self.leg_size, "leg_size"), (self.weld_length, "weld_length")):
            if not value.has_dimension("[length]"):
                raise _structural_pack_refusal(
                    f"{name} must be a [length] quantity; got {value}",
                    subject=name,
                    source=_structural_pack_input_source(name),
                )
        if not self.load.has_dimension("[force]"):
            raise _structural_pack_refusal(
                f"load must be a [force] quantity; got {self.load}",
                subject="load",
                source=_LOAD_SOURCE,
            )
        if not self.electrode_strength.has_dimension("[pressure]"):
            raise _structural_pack_refusal(
                f"electrode_strength must be a [pressure] quantity; got {self.electrode_strength}",
                subject="electrode_strength",
                source=_MATERIAL_SOURCE,
            )
        return self


def _screened_magnitude(value: Quantity) -> Quantity:
    """The magnitude of a figure the scorecard screens as a size.

    `strength_scorecard` and `deflection_scorecard` read the magnitude of what they are
    handed, which is right and is what five element fields are declared direction-free on
    the strength of in tests/test_element_sign_sweep.py: a reversed transverse load bends
    the beam just as hard, and a fillet weld's throat carries its load either way. The
    DERIVATION under the card went on carrying the signed figure, so a card reporting
    "deflection 2.963 mm vs limit 16.000 mm" sat directly above a worked line whose result
    read -2.96296 mm, and a bending card with a safety factor of 9.38 above a peak stress
    of -26.7 MPa. The screen reads the size, so the size is what it computes from.

    Only for a check whose limit state does not see the direction. Where the sign IS read —
    a bolt-hole tear-out that refuses a compressive load, a column in tension — the screen
    passes the declared value through, and the element sign sweep holds that distinction.
    """
    return Quantity(magnitude=abs(value.magnitude), unit=str(value.unit))


def screen_welded_connection(
    connection: WeldedConnection,
    *,
    required_safety_factor: float,
) -> Scorecard:
    """Screen a :class:`WeldedConnection`'s throat shear into a scorecard.

    The shear on the effective throat is τ = F/(0.707·w·L); it is screened against
    the allowable weld shear 0.6·F_EXX at ``required_safety_factor`` (AISC §J2.4).
    No material lookup is needed — the electrode strength is carried on the member.
    """
    # The throat carries the load either way it is applied, which is what
    # tests/test_element_sign_sweep.py declares about `welded_connection.load` and what
    # `fillet_weld_throat_stress` now reads. The derivation has to show the figure the
    # formula used, or its substituted line does not evaluate to the stress printed under
    # it -- and the repair hint below has to use it too: `fillet_weld_leg_for_load` refuses
    # a non-positive force, so a FAILING weld under a reversed load raised out of this
    # screen rather than reporting the verdict its own card had already reached.
    carried = _screened_magnitude(connection.load)
    shear = fillet_weld_throat_stress(
        force=carried,
        leg_size=connection.leg_size,
        length=connection.weld_length,
    )
    allowable = Quantity(
        magnitude=_WELD_SHEAR_FRACTION * connection.electrode_strength.to("MPa").magnitude,
        unit="MPa",
    )
    derivation = Derivation(
        # 0.707·w is the effective throat of an equal-leg fillet: the shortest path
        # through the weld, at 45° to the legs.
        symbolic="τ = P / (0.707 · w · L)",
        inputs=(
            SymbolValue(
                symbol="P",
                description="magnitude of the load carried by the weld",
                value=carried,
            ),
            SymbolValue(symbol="w", description="fillet leg size", value=connection.leg_size),
            SymbolValue(symbol="L", description="total weld length", value=connection.weld_length),
        ),
        result=SymbolValue(
            symbol="τ", description="shear stress on the effective throat", value=shear
        ),
        citation=_CLAUSE_WELD,
    )
    entry = strength_scorecard(
        f"{connection.name} weld shear",
        stress=shear,
        allowable=allowable,
        required=required_safety_factor,
    ).model_copy(update={"reference": _CLAUSE_WELD, "derivation": derivation})
    if entry.status is CheckStatus.FAIL:
        # The library's own sizing inverse, asked at the required margin. The leg is the
        # lever rather than the length because the length is the joint the detailer was
        # given and the leg is what the welder is told to lay down — and a weld longer
        # than its joint is not a repair. Rounding UP to a standard leg is the caller's
        # step; this is the least leg that meets the margin, which is what to round from.
        entry = entry.model_copy(
            update={
                "repair_hint": RepairHint.solved(
                    "leg_size",
                    direction=Direction.INCREASE,
                    value=fillet_weld_leg_for_load(
                        force=carried,
                        length=connection.weld_length,
                        allowable_shear=allowable,
                        required_safety_factor=required_safety_factor,
                    )
                    .to("mm")
                    .magnitude,
                    unit="mm",
                    provenance="fillet_weld_leg_for_load at the required margin",
                )
            }
        )
    return Scorecard(entries=(entry,))


class BasePlate(GuardedInputs):
    """A column base plate bearing on a concrete footing.

    ``width`` B and ``depth`` N are the plate's plan dimensions, ``axial_load`` P
    the column load it spreads, and ``concrete_strength`` the footing's f'c. The
    bearing pressure P/(B·N) is screened against the concrete bearing capacity
    0.85·f'c (AISC §J8, no confinement bonus).

    The plate-bending thickness check is added when the optional plate details are
    given: ``plate_thickness`` t, ``cantilever`` l (the plate overhang beyond the
    column), and ``plate_material`` (a database id). The cantilevered plate bends
    under the bearing pressure, σ = 3·f_p·l²/t², screened against the plate yield.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    signed_fields = ("axial_load",)
    positive_fields = ("width", "depth", "plate_thickness")

    name: Named
    width: Quantity
    depth: Quantity
    axial_load: Quantity
    concrete_strength: Quantity
    plate_thickness: Quantity | None = None
    cantilever: Quantity | None = None
    plate_material: str | None = None

    @model_validator(mode="after")
    def _well_formed(self) -> BasePlate:
        for value, name in ((self.width, "width"), (self.depth, "depth")):
            if not value.has_dimension("[length]"):
                raise _structural_pack_refusal(
                    f"{name} must be a [length] quantity; got {value}",
                    subject=name,
                    source=_structural_pack_input_source(name),
                )
        if not self.axial_load.has_dimension("[force]"):
            raise _structural_pack_refusal(
                f"axial_load must be a [force] quantity; got {self.axial_load}",
                subject="axial_load",
                source=_LOAD_SOURCE,
            )
        if not self.concrete_strength.has_dimension("[pressure]"):
            raise _structural_pack_refusal(
                f"concrete_strength must be a [pressure] quantity; got {self.concrete_strength}",
                subject="concrete_strength",
                source=_MATERIAL_SOURCE,
            )
        bending_fields = (self.plate_thickness, self.cantilever, self.plate_material)
        if any(f is not None for f in bending_fields) and not all(
            f is not None for f in bending_fields
        ):
            raise _structural_pack_refusal(
                "the plate-bending check needs plate_thickness, cantilever, and "
                "plate_material together, or none of them",
                subject="plate_thickness, cantilever, and plate_material",
                source=_GEOMETRY_SOURCE,
            )
        for value, name in (
            (self.plate_thickness, "plate_thickness"),
            (self.cantilever, "cantilever"),
        ):
            if value is not None and not value.has_dimension("[length]"):
                raise _structural_pack_refusal(
                    f"{name} must be a [length] quantity; got {value}",
                    subject=name,
                    source=_structural_pack_input_source(name),
                )
        if self.cantilever is not None:
            # AISC Design Guide 1 measures the cantilevers from the column to the plate edge,
            # (N − 0.95·d)/2 and (B − 0.8·b_f)/2, so one at or past half the larger plan
            # dimension describes a column of no size. It used to screen as a plate-bending
            # FAIL with a repair hint to thicken a plate that cannot exist.
            half = max(self.width.to("mm").magnitude, self.depth.to("mm").magnitude) / 2
            if not self.cantilever.to("mm").magnitude < half:
                raise _structural_pack_refusal(
                    f"cantilever ({self.cantilever}) must be less than half the plate's larger "
                    f"plan dimension ({half:g} mm), since it runs from the column face to the "
                    "plate edge",
                    subject="cantilever, width, and depth",
                    source=_GEOMETRY_SOURCE,
                )
        return self


def screen_base_plate(
    plate: BasePlate,
    *,
    required_safety_factor: float,
    materials: MaterialsDatabase | None = None,
    required_basis: AllowableBasis = DESIGN_BASIS,
) -> Scorecard:
    """Screen a :class:`BasePlate`'s concrete bearing (and plate bending) into a card.

    The bearing pressure f_p = P/(B·N) is screened against the concrete bearing
    capacity 0.85·f'c (AISC §J8). When the plate details are given, the cantilevered
    plate's bending stress σ = 3·f_p·l²/t² is also screened against the plate yield
    (AISC Design Guide 1). Both at ``required_safety_factor``; ``materials`` defaults
    to the bundled database.

    A negative ``axial_load`` is a net uplift. It lifts the plate off the concrete, so
    bearing does not act, and the plate then bends about its anchor rods (AISC Design
    Guide 1), which this screen does not compute. Both checks say so.
    """
    if plate.axial_load.magnitude < 0:
        names = (f"{plate.name} concrete bearing",)
        if plate.plate_thickness is not None:
            names += (f"{plate.name} plate bending",)
        return _refused(
            names,
            f"not evaluated — the axial_load is a net uplift ({plate.axial_load}), which "
            "lifts the plate off the concrete, so bearing does not act; the plate then bends "
            "about its anchor rods, which this screen does not compute",
            _CLAUSE_BEARING_CONCRETE,
            needs=(),
        )
    area = plate.width.to("mm").magnitude * plate.depth.to("mm").magnitude
    bearing_mpa = plate.axial_load.to("N").magnitude / area
    bearing = Quantity(magnitude=bearing_mpa, unit="MPa")
    capacity = Quantity(
        magnitude=_CONCRETE_BEARING_FRACTION * plate.concrete_strength.to("MPa").magnitude,
        unit="MPa",
    )
    bearing_symbol = SymbolValue(
        symbol="f_p", description="bearing pressure under the plate", value=bearing
    )
    entries = [
        strength_scorecard(
            f"{plate.name} concrete bearing",
            stress=bearing,
            allowable=capacity,
            required=required_safety_factor,
        ).model_copy(
            update={
                "reference": _CLAUSE_BEARING_CONCRETE,
                "derivation": Derivation(
                    symbolic="f_p = P / (B · N)",
                    inputs=(
                        SymbolValue(
                            symbol="P", description="column axial load", value=plate.axial_load
                        ),
                        SymbolValue(symbol="B", description="plate width", value=plate.width),
                        SymbolValue(symbol="N", description="plate depth", value=plate.depth),
                    ),
                    result=bearing_symbol,
                    citation=_CLAUSE_BEARING_CONCRETE,
                ),
            }
        )
    ]
    # Declared before the branch: the plate-bending check is optional, and the disclosure at
    # the return has to be reachable whether or not it ran.
    base_allowable = DesignAllowable()
    if plate.plate_thickness is not None:
        materials = materials or default_materials_db()
        base_allowable = design_allowable(
            materials.get(plate.plate_material),
            "yield_strength",
            material_id=plate.plate_material,
            basis=required_basis,
        )
        if base_allowable.quantity is None:
            return _refused(
                (f"{plate.name} concrete bearing", f"{plate.name} plate bending"),
                base_allowable.note,
                needs=(_material_need("plate_material", "yield_strength"),),
            )
        plate_yield = base_allowable.quantity
        cantilever = plate.cantilever.to("mm").magnitude
        thickness = plate.plate_thickness.to("mm").magnitude
        plate_bending = Quantity(
            magnitude=3 * bearing_mpa * cantilever**2 / thickness**2, unit="MPa"
        )
        bending_entry = strength_scorecard(
            f"{plate.name} plate bending",
            stress=plate_bending,
            allowable=plate_yield,
            required=required_safety_factor,
        ).model_copy(
            update={
                "reference": _CLAUSE_BASEPLATE_BENDING,
                "derivation": Derivation(
                    # The plate is treated as a cantilever of length l carrying
                    # the bearing pressure: M = f_p·l²/2 over a section modulus
                    # t²/6, which collapses to 3·f_p·l²/t².
                    symbolic="σ = 3 · f_p · l² / t²",
                    inputs=(
                        bearing_symbol,
                        SymbolValue(
                            symbol="l",
                            description="cantilever from the column face to the plate edge",
                            value=plate.cantilever,
                        ),
                        SymbolValue(
                            symbol="t",
                            description="base plate thickness",
                            value=plate.plate_thickness,
                        ),
                    ),
                    result=SymbolValue(
                        symbol="σ",
                        description="bending stress in the cantilevered plate",
                        value=plate_bending,
                    ),
                    citation=_CLAUSE_BASEPLATE_BENDING,
                ),
            }
        )
        # The plate-bending stress runs ∝ 1/t², so the safety factor is ∝ t² and
        # the thickness that reaches the required margin is t·√(required/SF) —
        # exact, and decoupled from the footprint (which sets f_p and l). A thicker
        # plate is the standard fix, so the hint names thickness unambiguously.
        if bending_entry.status is CheckStatus.FAIL and bending_entry.safety_factor:
            bending_entry = bending_entry.model_copy(
                update={
                    "repair_hint": RepairHint.solved(
                        "plate_thickness",
                        direction=Direction.INCREASE,
                        value=thickness
                        * (required_safety_factor / bending_entry.safety_factor) ** 0.5,
                        unit="mm",
                        provenance="base-plate bending inverse (σ ∝ 1/t², so SF ∝ t²)",
                    )
                }
            )
        entries.append(bending_entry)
    return disclosed(
        Scorecard(entries=tuple(entries)),
        base_allowable,
    )


class LiftingLug(GuardedInputs):
    """A lifting lug (pad eye) loaded in tension through a pin hole.

    ``width`` is the lug width across the hole, ``hole_diameter`` the pin hole,
    ``thickness`` the plate thickness, and ``load`` the lifted force. Two limit
    states are screened: net-section tension across the reduced width (W−d)·t and
    bearing on the pin d·t, both against the lug material's yield (ASME BTH-1).

    ``hole_height`` is the height of the pin hole's centre above the lug's base. No check
    reads it; it is what a drawing of the lug needs and the screen never did, so it is
    optional and a lug without it screens exactly as before and is not drawn.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    signed_fields = ("load",)
    positive_fields = ("thickness", "hole_diameter", "hole_height")

    name: Named
    width: Quantity
    hole_diameter: Quantity
    thickness: Quantity
    load: Quantity
    material: str
    hole_height: Quantity | None = None

    @model_validator(mode="after")
    def _well_formed(self) -> LiftingLug:
        for value, name in (
            (self.width, "width"),
            (self.hole_diameter, "hole_diameter"),
            (self.thickness, "thickness"),
            (self.hole_height, "hole_height"),
        ):
            if value is not None and not value.has_dimension("[length]"):
                raise _structural_pack_refusal(
                    f"{name} must be a [length] quantity; got {value}",
                    subject=name,
                    source=_structural_pack_input_source(name),
                )
        if not self.load.has_dimension("[force]"):
            raise _structural_pack_refusal(
                f"load must be a [force] quantity; got {self.load}",
                subject="load",
                source=_LOAD_SOURCE,
            )
        if self.hole_diameter.to("mm").magnitude >= self.width.to("mm").magnitude:
            raise _structural_pack_refusal(
                f"hole_diameter ({self.hole_diameter}) must be below the lug width ({self.width})",
                subject="hole_diameter and width",
                source=_GEOMETRY_SOURCE,
            )
        return self


def _bearing_area_hint(
    *, a1: float, a2: float, fc: float, load_n: float, required: float
) -> RepairHint | None:
    """The plate area that carries the load, across BOTH confinement regimes — or nothing.

    ACI 318 §22.8.3 is B_n = 0.85·f′c·A₁·min(√(A₂/A₁), 2), and the two branches solve
    differently. Below A₂/4 the cap is binding and the capacity is LINEAR in A₁; above it
    the confinement fades as the plate grows and the capacity goes as √A₁. Growing a small
    plate can carry it out of the capped branch, so the answer is not "scale A₁ by the
    shortfall" under either formula on its own.

    Writing the demand as ``target = load·required/(0.85·f′c)`` — the A₁·confinement the
    load needs — the capped answer is target/2 and the uncapped one target²/A₂, and which
    applies is decided by the same A₂/2 boundary in the target that A₂/4 is in A₁.

    **And the lever runs out.** A₁ cannot exceed A₂ (a plate wider than its support is
    refused at construction), so the most this footing can ever carry is 0.85·f′c·A₂. Past
    that no plate reaches it — the answer is a bigger footing, stronger concrete or a
    spread detail, none of which is this parameter — and the check offers nothing.
    """
    if load_n <= 0 or fc <= 0:
        return None
    target = load_n * required / (_ACI_BEARING_FRACTION * fc)
    if target > a2:
        return None
    needed = target / _ACI_CONFINEMENT_CAP if target <= a2 / 2.0 else target**2 / a2
    if needed <= a1:
        return None
    return RepairHint.solved(
        "bearing_area",
        direction=Direction.INCREASE,
        value=needed,
        unit="mm**2",
        provenance=("ACI 318 §22.8.3 solved in the confinement branch the answer lands in"),
    )


def _with_area_hints(
    card: Scorecard,
    *,
    required: float,
    areas: dict[str, tuple[str, Quantity]],
) -> Scorecard:
    """The card, with each failing entry carrying the area that reaches the margin.

    Both shear-plate limit states and both tension-member ones are a capacity over a load
    with the area as a plain multiplier, so the safety factor is linear in it and the area
    that reaches the margin is A·required/computed. Each check names its OWN area: shear
    yielding is on the gross section and rupture on the net one, and telling a detailer to
    grow the gross plate when the holes are what failed is a wrong answer, not a vague one.

    ``areas`` maps an entry name to that entry's ``(parameter, area)``; an entry not in it
    keeps whatever hint it already had.

    BOTH AREAS ARE MEANT TO BE APPLIED. A net area solved past the CURRENT gross one is
    not an unreachable answer: the card carries a hint for the gross section too, and the
    pair is entered together, as `test_each_tension_limit_state_solves_its_own_area` does.
    Capping the net solve at today's gross area would be a wrong answer dressed as a safe
    one, so the solve stays linear and unbounded here.
    """
    hinted = []
    for entry in card.entries:
        target = areas.get(entry.name)
        if target is None or entry.status is not CheckStatus.FAIL or not entry.safety_factor:
            hinted.append(entry)
            continue
        parameter, area = target
        hint = RepairHint.solved(
            parameter,
            direction=Direction.INCREASE,
            value=area.to("mm**2").magnitude * required / entry.safety_factor,
            unit="mm**2",
            provenance=f"{parameter} inverse (capacity is linear in the area)",
        )
        hinted.append(entry.model_copy(update={"repair_hint": hint}))
    return card.model_copy(update={"entries": tuple(hinted)})


def _thickness_repair_hint(entry: ScorecardEntry, thickness: Quantity, required: float):
    """A solved repair hint for a lug check that failed on thickness.

    Both lug limit states run stress ∝ 1/t, so the safety factor is linear in the
    plate thickness: the thickness that reaches the required margin is simply
    t · required / computed. Thickness is the lug's design lever — the pin
    diameter is set by the shackle, the width by clearance — so the hint names it
    unambiguously. Returns ``None`` for a check that did not fail.
    """
    if entry.status is not CheckStatus.FAIL or not entry.safety_factor:
        return None
    t_mm = thickness.to("mm").magnitude
    return RepairHint.solved(
        "thickness",
        direction=Direction.INCREASE,
        value=t_mm * required / entry.safety_factor,
        unit="mm",
        provenance="lug thickness inverse (σ ∝ 1/t, so SF ∝ t)",
    )


def screen_lifting_lug(
    lug: LiftingLug,
    *,
    required_safety_factor: float,
    target_safety_factor: float | None = None,
    materials: MaterialsDatabase | None = None,
    required_basis: AllowableBasis = DESIGN_BASIS,
) -> Scorecard:
    """Screen a :class:`LiftingLug`'s tension and bearing limit states.

    Screens the net-section tension P/((W−d)·t) and the pin bearing P/(d·t), both
    against the lug material's yield at ``required_safety_factor`` (ASME BTH-1).
    A failing check carries a typed repair hint: because both limit states run
    stress ∝ 1/t, the thickness that reaches the required margin is t·required/SF,
    solved directly rather than searched.

    ``target_safety_factor`` opts into a two-sided band: a check running above it
    is flagged ``OVER_MARGIN`` — a pass, never blocking — so an over-plated lug is
    as visible as an under-plated one. ``materials`` defaults to the bundled
    database.
    """
    materials = materials or default_materials_db()
    record = materials.get(lug.material)
    lug_allowable = design_allowable(
        record, "yield_strength", material_id=lug.material, basis=required_basis
    )
    if lug_allowable.quantity is None:
        return _refused(
            (f"{lug.name} pin bearing", f"{lug.name} net tension"),
            lug_allowable.note,
            needs=(_material_need("material", "yield_strength"),),
        )
    yield_strength = lug_allowable.quantity

    width = lug.width.to("mm").magnitude
    hole = lug.hole_diameter.to("mm").magnitude
    thickness = lug.thickness.to("mm").magnitude
    # A lifted load hangs one way, and both entries here are stresses screened as sizes:
    # `lifting_lug.load` is declared direction-free. The derivations printed the signed
    # figure, so a padeye card with a safety factor of 3.30 carried a net tension of
    # -75.8 MPa under it.
    carried = _screened_magnitude(lug.load)
    force = carried.to("N").magnitude

    net_tension = Quantity(magnitude=force / ((width - hole) * thickness), unit="MPa")
    bearing = bearing_stress(force=carried, diameter=lug.hole_diameter, thickness=lug.thickness)

    load_symbol = SymbolValue(symbol="P", description="magnitude of the lifted load", value=carried)
    width_symbol = SymbolValue(symbol="W", description="lug width across the hole", value=lug.width)
    hole_symbol = SymbolValue(symbol="d", description="pin hole diameter", value=lug.hole_diameter)
    thickness_symbol = SymbolValue(
        symbol="t", description="lug plate thickness", value=lug.thickness
    )
    tension_derivation = Derivation(
        symbolic="σ_t = P / ((W − d) · t)",
        inputs=(load_symbol, width_symbol, hole_symbol, thickness_symbol),
        result=SymbolValue(
            symbol="σ_t", description="net-section tensile stress", value=net_tension
        ),
        citation=_CLAUSE_LUG,
    )
    bearing_derivation = Derivation(
        symbolic="σ_p = P / (d · t)",
        inputs=(load_symbol, hole_symbol, thickness_symbol),
        result=SymbolValue(symbol="σ_p", description="pin bearing stress", value=bearing),
        citation=_CLAUSE_LUG,
    )
    tension_entry = strength_scorecard(
        f"{lug.name} net tension",
        stress=net_tension,
        allowable=yield_strength,
        required=required_safety_factor,
        upper=target_safety_factor,
    ).model_copy(update={"reference": _CLAUSE_LUG, "derivation": tension_derivation})
    bearing_entry = strength_scorecard(
        f"{lug.name} pin bearing",
        stress=bearing,
        allowable=yield_strength,
        required=required_safety_factor,
        upper=target_safety_factor,
    ).model_copy(update={"reference": _CLAUSE_LUG, "derivation": bearing_derivation})
    return disclosed(
        Scorecard(
            entries=(
                tension_entry.model_copy(
                    update={
                        "repair_hint": _thickness_repair_hint(
                            tension_entry, lug.thickness, required_safety_factor
                        )
                    }
                ),
                bearing_entry.model_copy(
                    update={
                        "repair_hint": _thickness_repair_hint(
                            bearing_entry, lug.thickness, required_safety_factor
                        )
                    }
                ),
            )
        ),
        lug_allowable,
    )


class PlateOutline(GuardedInputs):
    """The outline a plate element is drawn from: a rectangle of one thickness, with holes.

    ``width`` runs along x and ``length`` along y, which is the direction the element's
    load acts in: a shear plate is sheared along its length and a tension member pulled
    along it. Holes are positioned from the centre of the face, in the vocabulary every
    drawn part uses. No check reads an outline. The drawing does, and it is refused when
    the outline cannot have the areas the element was screened on.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    positive_fields = ("width", "length", "thickness")

    width: Quantity
    length: Quantity
    thickness: Quantity
    holes: tuple[Hole, ...] = ()
    hole_patterns: tuple[HolePattern, ...] = ()

    @model_validator(mode="after")
    def _lengths(self) -> PlateOutline:
        for name in type(self).positive_fields:
            value = getattr(self, name)
            if not value.has_dimension("[length]"):
                raise _structural_pack_refusal(
                    f"outline.{name} must be a [length] quantity; got {value}",
                    subject=f"outline.{name}",
                    source=_GEOMETRY_SOURCE,
                )
        return self


class GussetPlate(GuardedInputs):
    """A gusset (or connection element) checked for block-shear rupture.

    ``net_shear_area`` A_nv and ``net_tension_area`` A_nt are the areas along the
    tear-out failure path (from the bolt pattern geometry); ``load`` is the force
    transferred. The block-shear capacity R_n = 0.6·Fu·A_nv + Fu·A_nt (AISC §J4.3,
    Ubs = 1) uses the material's ultimate strength.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    signed_fields = ("load",)

    name: Named
    net_shear_area: Quantity
    net_tension_area: Quantity
    load: Quantity
    material: str
    outline: PlateOutline | None = None

    @model_validator(mode="after")
    def _well_formed(self) -> GussetPlate:
        for value, name in (
            (self.net_shear_area, "net_shear_area"),
            (self.net_tension_area, "net_tension_area"),
        ):
            if not value.has_dimension("[length]**2"):
                raise _structural_pack_refusal(
                    f"{name} must be an area ([length]**2); got {value}",
                    subject=name,
                    source=_structural_pack_input_source(name),
                )
        if not self.load.has_dimension("[force]"):
            raise _structural_pack_refusal(
                f"load must be a [force] quantity; got {self.load}",
                subject="load",
                source=_LOAD_SOURCE,
            )
        return self


def screen_gusset_plate(
    gusset: GussetPlate,
    *,
    required_safety_factor: float,
    materials: MaterialsDatabase | None = None,
    required_basis: AllowableBasis = DESIGN_BASIS,
) -> Scorecard:
    """Screen a :class:`GussetPlate` for block-shear rupture into a scorecard.

    The block-shear capacity R_n = 0.6·Fu·A_nv + Fu·A_nt is compared to the
    transferred load; the safety factor is R_n / load, judged against
    ``required_safety_factor`` (AISC §J4.3). ``materials`` defaults to the bundled
    database.
    """
    materials = materials or default_materials_db()
    gusset_allowable = design_allowable(
        materials.get(gusset.material),
        "ultimate_strength",
        material_id=gusset.material,
        basis=required_basis,
    )
    if gusset_allowable.quantity is None:
        return _refused(
            (f"{gusset.name} block shear",),
            gusset_allowable.note,
            needs=(_material_need("material", "ultimate_strength"),),
        )
    ultimate = gusset_allowable.quantity.to("MPa").magnitude
    shear_area = gusset.net_shear_area.to("mm**2").magnitude
    tension_area = gusset.net_tension_area.to("mm**2").magnitude
    capacity_n = ultimate * (_BLOCK_SHEAR_SHEAR_FRACTION * shear_area + tension_area)
    load_n = gusset.load.to("N").magnitude
    safety = capacity_n / load_n if load_n > 0 else None
    derivation = Derivation(
        # Block shear tears a wedge out: the shear planes carry 0.6·Fu, the tension
        # plane the full Fu.
        symbolic="R_n = 0.6 · F_u · A_nv + F_u · A_nt",
        inputs=(
            SymbolValue(
                symbol="F_u",
                description="plate ultimate tensile strength",
                value=gusset_allowable.quantity,
            ),
            SymbolValue(
                symbol="A_nv",
                description="net area along the shear planes",
                value=gusset.net_shear_area,
            ),
            SymbolValue(
                symbol="A_nt",
                description="net area across the tension plane",
                value=gusset.net_tension_area,
            ),
        ),
        result=SymbolValue(
            symbol="R_n",
            description="block-shear rupture capacity",
            value=Quantity(magnitude=capacity_n, unit="N"),
        ),
        citation=_CLAUSE_BLOCK_SHEAR,
    )
    entry = ScorecardEntry.from_safety_factor(
        f"{gusset.name} block shear",
        computed=safety,
        required=required_safety_factor,
        unavailable=(
            "the gusset's load is zero, so there is no tear-out demand to screen; declare the "
            "`load` it transfers"
            if gusset.load.magnitude == 0
            else f"the gusset's load is a compression ({gusset.load}), which does not tear a "
            "block out; a gusset in compression buckles, which this screen does not compute"
        ),
        needs=(_NEEDS_A_LOAD,) if gusset.load.magnitude == 0 else (),
    ).model_copy(update={"reference": _CLAUSE_BLOCK_SHEAR, "derivation": derivation})
    if entry.status is CheckStatus.FAIL:
        # Block shear adds two areas, so neither is "the" lever on its own — the hint
        # solves for the SHEAR area holding the tension one, because the tension plane's
        # width is fixed by the bolt gauge while lengthening the connection (more bolts in
        # the line) is what a detailer actually does. Rearranging
        # R_n = F_u·(0.6·A_nv + A_nt) for A_nv at the required margin gives
        # A_nv = (SF·P/F_u − A_nt)/0.6, and it cannot come out negative on a check that
        # failed: the capacity was below the demand, so SF·P/F_u already exceeds A_nt.
        entry = entry.model_copy(
            update={
                "repair_hint": RepairHint.solved(
                    "net_shear_area",
                    direction=Direction.INCREASE,
                    value=(required_safety_factor * load_n / ultimate - tension_area)
                    / _BLOCK_SHEAR_SHEAR_FRACTION,
                    unit="mm**2",
                    provenance="AISC J4.3 block shear solved for A_nv at the bolt gauge given",
                )
            }
        )
    return disclosed(
        Scorecard(entries=(entry,)),
        gusset_allowable,
    )


class TensionMember(GuardedInputs):
    """An axially loaded tension member checked for the two AISC §D2 limit states.

    A rod, angle, or plate carrying ``load`` in tension. ``gross_area`` A_g is the
    full cross-section; ``net_area`` A_n is the area after deducting bolt holes.
    ``shear_lag_factor`` U (default 1.0) reduces the net area to the effective net
    area A_e = U·A_n where the load engages only part of the section (§D3). Two
    limit states are screened: tensile yielding on the gross section (P/A_g vs Fy)
    and tensile rupture on the effective net section (P/A_e vs Fu).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    signed_fields = ("load",)
    positive_fields = ("net_area",)

    name: Named
    gross_area: Quantity
    net_area: Quantity
    load: Quantity
    material: str
    shear_lag_factor: float = 1.0
    outline: PlateOutline | None = None

    @model_validator(mode="after")
    def _well_formed(self) -> TensionMember:
        for value, name in (
            (self.gross_area, "gross_area"),
            (self.net_area, "net_area"),
        ):
            if not value.has_dimension("[length]**2"):
                raise _structural_pack_refusal(
                    f"{name} must be an area ([length]**2); got {value}",
                    subject=name,
                    source=_structural_pack_input_source(name),
                )
        if not self.load.has_dimension("[force]"):
            raise _structural_pack_refusal(
                f"load must be a [force] quantity; got {self.load}",
                subject="load",
                source=_LOAD_SOURCE,
            )
        if self.net_area.to("mm**2").magnitude > self.gross_area.to("mm**2").magnitude:
            raise _structural_pack_refusal(
                f"net_area ({self.net_area}) cannot exceed gross_area ({self.gross_area})",
                subject="net_area and gross_area",
                source=_GEOMETRY_SOURCE,
            )
        if not 0.0 < self.shear_lag_factor <= 1.0:
            raise _structural_pack_refusal(
                f"shear_lag_factor must be in (0, 1]; got {self.shear_lag_factor}",
                subject="shear_lag_factor",
                source=_GEOMETRY_SOURCE,
            )
        return self


def screen_tension_member(
    member: TensionMember,
    *,
    required_safety_factor: float,
    materials: MaterialsDatabase | None = None,
    required_basis: AllowableBasis = DESIGN_BASIS,
) -> Scorecard:
    """Screen a :class:`TensionMember`'s gross-yield and net-rupture limit states.

    Gross-section yielding screens P/A_g against the material yield Fy (§D2(a));
    net-section rupture screens P/A_e against the ultimate Fu (§D2(b)) with the
    effective net area A_e = U·A_n. The lesser safety factor governs the member.
    ``materials`` defaults to the bundled database. A net compression (a negative
    ``load``) is not screened here, because a member in compression buckles first.
    """
    if member.load.magnitude < 0:
        return _refused(
            (f"{member.name} gross yielding", f"{member.name} net rupture"),
            f"not evaluated — the load is a net compression ({member.load}), which these "
            "tension limit states do not govern; screen the member for buckling with "
            "`screen_column_member`",
            _CLAUSE_TENSION,
            needs=(),
        )
    materials = materials or default_materials_db()
    record = materials.get(member.material)
    yield_allowable = design_allowable(
        record, "yield_strength", material_id=member.material, basis=required_basis
    )
    ultimate_allowable = design_allowable(
        record, "ultimate_strength", material_id=member.material, basis=required_basis
    )

    force = member.load.to("N").magnitude
    effective_net = member.shear_lag_factor * member.net_area.to("mm**2").magnitude

    # Through `axial_stress`, which the beam-column's tensile yielding also calls: the
    # limit-state registry names it as the one implementation of gross yielding.
    gross_stress = axial_stress(force=member.load, area=member.gross_area)
    net_stress = Quantity(magnitude=force / effective_net, unit="MPa")
    load_symbol = SymbolValue(symbol="P", description="axial tension", value=member.load)
    return disclosed(
        _with_area_hints(
            Scorecard(
                entries=(
                    strength_scorecard(
                        f"{member.name} gross yielding",
                        stress=gross_stress,
                        allowable=yield_allowable.quantity,
                        required=required_safety_factor,
                        unavailable_detail=yield_allowable.note,
                    ).model_copy(
                        update={
                            "reference": _CLAUSE_TENSION,
                            "derivation": Derivation(
                                symbolic="σ_g = P / A_g",
                                inputs=(
                                    load_symbol,
                                    SymbolValue(
                                        symbol="A_g",
                                        description="gross cross-sectional area",
                                        value=member.gross_area,
                                    ),
                                ),
                                result=SymbolValue(
                                    symbol="σ_g",
                                    description="stress on the gross section",
                                    value=gross_stress,
                                ),
                                citation=_CLAUSE_TENSION,
                            ),
                        }
                    ),
                    strength_scorecard(
                        f"{member.name} net rupture",
                        stress=net_stress,
                        allowable=ultimate_allowable.quantity,
                        required=required_safety_factor,
                        unavailable_detail=ultimate_allowable.note,
                    ).model_copy(
                        update={
                            "reference": _CLAUSE_TENSION,
                            "derivation": Derivation(
                                # The shear-lag factor U reduces the net area to the part of
                                # the section the connection actually engages.
                                symbolic="σ_n = P / (U · A_n)",
                                inputs=(
                                    load_symbol,
                                    SymbolValue(
                                        symbol="U",
                                        description="shear-lag factor",
                                        value=member.shear_lag_factor,
                                    ),
                                    SymbolValue(
                                        symbol="A_n",
                                        description="net area through the connection",
                                        value=member.net_area,
                                    ),
                                ),
                                result=SymbolValue(
                                    symbol="σ_n",
                                    description="stress on the effective net section",
                                    value=net_stress,
                                ),
                                citation=_CLAUSE_TENSION,
                            ),
                        }
                    ),
                )
            ),
            required=required_safety_factor,
            areas={
                f"{member.name} gross yielding": ("gross_area", member.gross_area),
                # The rupture check runs on the EFFECTIVE net area U·A_n, and U is a
                # property of the connection rather than a size to grow, so the area the
                # detailer moves is the net one — and the linearity is the same either way.
                f"{member.name} net rupture": ("net_area", member.net_area),
            },
            # `TensionMember` refuses a net area past the gross one, so a solve that lands
            # there is a repair the caller cannot enter.
        ),
        yield_allowable,
        ultimate_allowable,
    )


class BeamColumnMember(GuardedInputs):
    """A member carrying combined axial compression and bending (a beam-column).

    Screened by the AISC §H1.1 interaction equation. ``section``'s
    ``second_moment`` is the declared bending axis, which the flexural term
    keeps; the axial (buckling) term uses the least axis the section carries
    (its ``least_radius_of_gyration``), falling back to the bending axis for a
    hand-built section with no transverse second moment. ``end_condition``
    sets the effective-length factor; ``axial_load`` is the compression and
    ``moment`` the applied bending moment; ``material`` a database id (E and
    yield drive both capacities).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    signed_fields = (
        "axial_load",
        "moment",
    )
    positive_fields = ("length",)  # as on ColumnMember: refused as `length`, not later

    name: Named
    section: MemberSection
    length: Quantity
    axial_load: Quantity
    moment: Quantity
    material: str
    end_condition: ColumnEnd = ColumnEnd.PINNED_PINNED

    @model_validator(mode="after")
    def _well_formed(self) -> BeamColumnMember:
        if not self.length.has_dimension("[length]"):
            raise _structural_pack_refusal(
                f"length must be a [length] quantity; got {self.length}",
                subject="length",
                source=_GEOMETRY_SOURCE,
            )
        if not self.axial_load.has_dimension("[force]"):
            raise _structural_pack_refusal(
                f"axial_load must be a [force] quantity; got {self.axial_load}",
                subject="axial_load",
                source=_LOAD_SOURCE,
            )
        if not self.moment.has_dimension("[force] * [length]"):
            raise _structural_pack_refusal(
                f"moment must be a [force]*[length] quantity; got {self.moment.dimensionality}",
                subject="moment",
                source=_LOAD_SOURCE,
            )
        _refuse_a_withheld_weak_axis(self.section, "beam-column")
        _refuse_a_non_principal_bending_axis(self.section, "beam-column")
        return self


def screen_beam_column(
    member: BeamColumnMember,
    *,
    required_safety_factor: float,
    materials: MaterialsDatabase | None = None,
    required_basis: AllowableBasis = DESIGN_BASIS,
) -> Scorecard:
    """Screen a :class:`BeamColumnMember` by the AISC §H1.1 interaction equation.

    The available axial strength Pc is the buckling critical stress (Euler or
    Johnson, chosen by slenderness, as in :func:`screen_column_member`) times the
    area; the available flexural strength Mc is the first-yield moment Fy·S. The
    §H1.1 interaction ratio — Pr/Pc + 8/9·Mr/Mc when Pr/Pc ≥ 0.2, else Pr/(2·Pc) +
    Mr/Mc — is unity at capacity, so its reciprocal is the safety factor screened
    against ``required_safety_factor``. ``materials`` defaults to the bundled
    database.

    A net tension (a negative ``axial_load``) takes §H1.2 instead: the same two
    equations, with Pc the available tensile strength of §D2. That is gross-section
    yielding Fy·A_g here, which governs a member without holes, since Fu > Fy; a member
    with bolt holes also needs net-section rupture, and the entry says so. The
    permitted §H1.2 increase of C_b is not taken, which is conservative.
    """
    materials = materials or default_materials_db()
    record = materials.get(member.material)
    modulus = record.elastic_modulus.quantity
    beam_column_allowable = design_allowable(
        record, "yield_strength", material_id=member.material, basis=required_basis
    )
    if beam_column_allowable.quantity is None:
        return _refused(
            (f"{member.name} axial", f"{member.name} interaction"),
            beam_column_allowable.note,
            needs=(_material_need("material", "yield_strength"),),
        )
    yield_strength = beam_column_allowable.quantity

    effective_length = Quantity(
        magnitude=member.end_condition.factor() * member.length.to("mm").magnitude,
        unit="mm",
    )
    lam = slenderness_ratio(
        effective_length=effective_length,
        radius_of_gyration=member.section.least_radius_of_gyration,
    )
    # The §H1.1 axial term P_r/P_c consumes the SAME capacity as screen_column_member, so
    # it moves to §E3 with it. Leaving the two on different curves is how one quantity
    # ends up computed two ways in one library.
    critical = aisc_flexural_buckling_stress(
        yield_strength=yield_strength,
        euler_stress=euler_critical_stress(elastic_modulus=modulus, slenderness_ratio=lam),
    )

    axial_capacity = critical.to("MPa").magnitude * member.section.area.to("mm**2").magnitude
    flexural_capacity = (
        yield_strength.to("MPa").magnitude * member.section.section_modulus.to("mm**3").magnitude
    )
    # The MOMENT is a magnitude. §H1.1 sums demand ratios, and a sign-reversed demand
    # still consumes capacity — left signed, a hogging moment SUBTRACTED from the sum and
    # flipped a FAIL at 1.19 into a PASS at 6.34 on the same member. `moment` is declared
    # signed on BeamColumnMember precisely so a real hogging moment can be expressed,
    # which is exactly why the consumer has to take the magnitude.
    #
    # The AXIAL load is NOT a magnitude, because its sign changes which clause applies: a
    # net tension plus flexure is §H1.2, a different interaction with a different capacity
    # on the axial term. Screening it as compression would be conservative but silent, so
    # it is reported as not evaluated instead, naming the clause it needs.
    axial_n = member.axial_load.to("N").magnitude
    pr_pc = axial_n / axial_capacity
    mr_mc = abs(member.moment.to("N*mm").magnitude) / flexural_capacity
    if pr_pc >= 0.2:
        interaction = pr_pc + (8.0 / 9.0) * mr_mc
    else:
        interaction = pr_pc / 2.0 + mr_mc

    # The 20th site of the zero-demand idiom, and the only one that spelled it `inf`. An
    # interaction of zero means P_r = M_r = 0: the AISC H1.1 criterion had nothing to
    # evaluate, not a member with infinite reserve. `None` -> NOT_EVALUATED, matching the
    # 19 sibling screens and the doctrine loads.combination_scorecard spells out.
    safety = 1.0 / interaction if interaction > 0 else None
    tension_governed = axial_n < 0
    tensile_capacity = (
        yield_strength.to("MPa").magnitude * member.section.area.to("mm**2").magnitude
    )
    capacity_symbols = (
        SymbolValue(symbol="P_r", description="required axial strength", value=member.axial_load),
        SymbolValue(
            symbol="P_c",
            description="available axial strength, buckling stress × area",
            value=Quantity(magnitude=axial_capacity, unit="N"),
        ),
        # The MAGNITUDE. §H1.1 judges a moment on its size — the code takes |M_r| — and
        # declaring the signed value put a hogging member's line at `8/9 · -17.70 kip·in /
        # 46.10 kip·in` beside a printed interaction ratio of 0.840. Worked as written it
        # gives 0.158, so a reviewer could not reproduce the number the card decided on.
        SymbolValue(
            symbol="M_r",
            description="required flexural strength (magnitude; §H1.1 judges its size)",
            value=Quantity(magnitude=abs(member.moment.to("N*mm").magnitude), unit="N*mm"),
            unit="N*mm",
        ),
        SymbolValue(
            symbol="M_c",
            description="available flexural strength, first yield F_y·S",
            value=Quantity(magnitude=flexural_capacity, unit="N*mm"),
        ),
    )
    ratio_result = SymbolValue(
        symbol="IR",
        description="interaction ratio; the member is at capacity at 1.0",
        value=interaction,
    )
    # §H1.1 switches form at Pr/Pc = 0.2. Show the branch that actually applied,
    # not both with a condition for the reader to resolve.
    interaction_derivation = (
        Derivation(
            symbolic="IR = P_r/P_c + 8/9 · M_r/M_c",
            inputs=capacity_symbols,
            result=ratio_result,
            citation=_CLAUSE_INTERACTION,
        )
        if pr_pc >= 0.2
        else Derivation(
            symbolic="IR = P_r/(2 · P_c) + M_r/M_c",
            inputs=capacity_symbols,
            result=ratio_result,
            citation=_CLAUSE_INTERACTION,
        )
    )
    if tension_governed:
        # A net tension plus flexure is §H1.2: equations H1-1a and H1-1b again, with the
        # axial term against the §D2 tensile strength rather than the buckling capacity.
        # Gross yielding F_y·A_g is the §D2 strength of a member without holes, because
        # rupture on A_e = A_g is F_u·A_g and F_u exceeds F_y.
        tension_ratio = -axial_n / tensile_capacity
        if tension_ratio >= 0.2:
            tension_interaction = tension_ratio + (8.0 / 9.0) * mr_mc
            symbolic = "IR = P_r/P_c + 8/9 · M_r/M_c"
        else:
            tension_interaction = tension_ratio / 2.0 + mr_mc
            symbolic = "IR = P_r/(2 · P_c) + M_r/M_c"
        # Its own name, not "interaction": the limit-state registry attributes a check by
        # its name, and §H1.1's buckling interaction and §H1.2's are different limit states.
        entry = ScorecardEntry.from_safety_factor(
            f"{member.name} tension interaction",
            computed=1.0 / tension_interaction,
            required=required_safety_factor,
        )
        entry = entry.model_copy(
            update={
                "detail": (
                    f"{entry.detail} (§H1.2, net tension {-axial_n / 1e3:.4g} kN against "
                    "gross-section yielding; a member with bolt holes also needs "
                    "net-section rupture, which screen_tension_member computes)"
                ),
                "reference": _CLAUSE_TENSION_FLEXURE,
                "derivation": Derivation(
                    symbolic=symbolic,
                    inputs=(
                        SymbolValue(
                            symbol="P_r",
                            description="required axial strength, a net tension (magnitude)",
                            value=Quantity(magnitude=-axial_n, unit="N"),
                        ),
                        SymbolValue(
                            symbol="P_c",
                            description="available tensile strength, gross yielding F_y·A_g",
                            value=Quantity(magnitude=tensile_capacity, unit="N"),
                        ),
                        capacity_symbols[2].model_copy(
                            update={
                                "description": (
                                    "required flexural strength (magnitude; §H1.2 judges its size)"
                                )
                            }
                        ),
                        capacity_symbols[3],
                    ),
                    result=SymbolValue(
                        symbol="IR",
                        description="interaction ratio; the member is at capacity at 1.0",
                        value=tension_interaction,
                    ),
                    citation=_CLAUSE_TENSION_FLEXURE,
                ),
            }
        )
    else:
        entry = ScorecardEntry.from_safety_factor(
            f"{member.name} interaction",
            computed=safety,
            required=required_safety_factor,
            unavailable=(
                "the member carries no axial_load and no moment, so the §H1.1 ratio has nothing in"
                " it; declare the `axial_load` and `moment` it carries"
            ),
            needs=(_NEEDS_AN_AXIAL_LOAD, _NEEDS_A_MOMENT),
        ).model_copy(
            update={"reference": _CLAUSE_INTERACTION, "derivation": interaction_derivation}
        )
    # H1-1b HALVES the axial term, and it is only permitted to because Chapter E caps
    # P_r <= P_c independently. Screening the interaction alone reported exactly TWICE the
    # buckling safety factor `screen_column_member` gives for the same member, all through
    # the P_r/P_c < 0.2 region — and it flipped verdicts: a column failing at 5.21 passed
    # at 10.41. The axial check is not optional context for the interaction; it is the
    # premise the interaction's own form rests on, so the card carries both.
    pr = member.axial_load.to("N").magnitude
    if pr < 0:
        # The same premise in tension: H1-1b halves the axial term because §D2 caps P_r at
        # P_c on its own, so the card carries that cap as its own entry.
        tension_stress = axial_stress(
            force=Quantity(magnitude=-pr, unit="N"), area=member.section.area
        )
        axial_entry = strength_scorecard(
            f"{member.name} tensile yielding",
            stress=tension_stress,
            allowable=yield_strength,
            required=required_safety_factor,
        )
        tension_safety = yield_strength.to("MPa").magnitude / tension_stress.to("MPa").magnitude
        axial_entry = axial_entry.model_copy(
            update={
                "reference": _CLAUSE_TENSION,
                "derivation": Derivation(
                    symbolic="n = F_y · A_g / P_r",
                    inputs=(
                        SymbolValue(
                            symbol="F_y",
                            description="material yield strength",
                            value=yield_strength,
                        ),
                        SymbolValue(
                            symbol="A_g",
                            description="gross cross-sectional area",
                            value=member.section.area,
                        ),
                        SymbolValue(
                            symbol="P_r",
                            description="required axial strength, a net tension (magnitude)",
                            value=Quantity(magnitude=-pr, unit="N"),
                        ),
                    ),
                    result=SymbolValue(
                        symbol="n",
                        description="axial safety factor against gross-section yielding (§D2)",
                        value=tension_safety,
                    ),
                    citation=_CLAUSE_TENSION,
                ),
            }
        )
        return disclosed(
            Scorecard(
                entries=(
                    axial_entry,
                    entry,
                    *_wall_slenderness_entries(member, yield_strength, modulus),
                )
            ),
            beam_column_allowable,
        )
    axial_safety = axial_capacity / pr if pr > 0 else None
    axial_entry = ScorecardEntry.from_safety_factor(
        f"{member.name} axial capacity",
        computed=axial_safety,
        required=required_safety_factor,
        unavailable=(
            "the axial_load is zero, so there is no compression for the §E3 curve to "
            "judge; declare the `axial_load` the member carries"
        ),
        needs=(_NEEDS_AN_AXIAL_LOAD,),
    ).model_copy(
        update={
            "reference": _CLAUSE_COMPRESSION,
            "derivation": Derivation(
                symbolic="n = P_c / P_r",
                inputs=capacity_symbols[:2],
                result=SymbolValue(
                    symbol="n",
                    description="axial safety factor against buckling (AISC Chapter E)",
                    value=axial_safety if axial_safety is not None else 0.0,
                ),
                citation=_CLAUSE_COMPRESSION,
            )
            if axial_safety is not None
            else None,
        }
    )
    return disclosed(
        Scorecard(
            entries=(
                axial_entry,
                entry,
                *_wall_slenderness_entries(member, yield_strength, modulus),
            )
        ),
        beam_column_allowable,
    )


class ConcreteBearing(GuardedInputs):
    """A plate bearing on concrete, checked by the ACI 318 confined-bearing rule.

    When the loaded area ``bearing_area`` A₁ (a base plate or pedestal cap) is
    smaller than the ``support_area`` A₂ of the concrete beneath it, the surrounding
    concrete confines the bearing zone and raises its strength by √(A₂/A₁), capped
    at 2. ``concrete_strength`` is the compressive strength f′c; ``load`` the force
    delivered. The nominal bearing strength is 0.85·f′c·A₁·√(A₂/A₁).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    signed_fields = ("load",)
    positive_fields = ("bearing_area",)

    name: Named
    bearing_area: Quantity
    support_area: Quantity
    concrete_strength: Quantity
    load: Quantity

    @model_validator(mode="after")
    def _well_formed(self) -> ConcreteBearing:
        for value, name in (
            (self.bearing_area, "bearing_area"),
            (self.support_area, "support_area"),
        ):
            if not value.has_dimension("[length]**2"):
                raise _structural_pack_refusal(
                    f"{name} must be an area ([length]**2); got {value}",
                    subject=name,
                    source=_structural_pack_input_source(name),
                )
        if not self.concrete_strength.has_dimension("[pressure]"):
            raise _structural_pack_refusal(
                f"concrete_strength must be a [pressure] quantity; got {self.concrete_strength}",
                subject="concrete_strength",
                source=_MATERIAL_SOURCE,
            )
        if not self.load.has_dimension("[force]"):
            raise _structural_pack_refusal(
                f"load must be a [force] quantity; got {self.load}",
                subject="load",
                source=_LOAD_SOURCE,
            )
        if self.support_area.to("mm**2").magnitude < self.bearing_area.to("mm**2").magnitude:
            raise _structural_pack_refusal(
                f"support_area ({self.support_area}) cannot be smaller than the "
                f"bearing_area ({self.bearing_area})",
                subject="support_area and bearing_area",
                source=_GEOMETRY_SOURCE,
            )
        return self


def screen_concrete_bearing(
    bearing: ConcreteBearing,
    *,
    required_safety_factor: float,
) -> Scorecard:
    """Screen a :class:`ConcreteBearing` by the ACI 318 §22.8.3 confined-bearing rule.

    The nominal bearing strength Bn = 0.85·f′c·A₁·√(A₂/A₁), with the confinement
    factor √(A₂/A₁) capped at 2, is compared to the delivered load; the safety
    factor Bn/load is judged against ``required_safety_factor``.
    """
    a1 = bearing.bearing_area.to("mm**2").magnitude
    a2 = bearing.support_area.to("mm**2").magnitude
    fc = bearing.concrete_strength.to("MPa").magnitude
    load_n = bearing.load.to("N").magnitude

    unconfined = (a2 / a1) ** 0.5
    capped = unconfined > _ACI_CONFINEMENT_CAP
    confinement = min(unconfined, _ACI_CONFINEMENT_CAP)
    capacity_n = _ACI_BEARING_FRACTION * fc * a1 * confinement
    safety = capacity_n / load_n if load_n > 0 else None
    bearing_hint = _bearing_area_hint(
        a1=a1, a2=a2, fc=fc, load_n=load_n, required=required_safety_factor
    )
    # The rendered formula has to be the one that was actually evaluated. Writing
    # √(A₂/A₁) while the §22.8.3 cap is binding prints a substituted line that does not
    # multiply out to the result under it — 25% high whenever A₂ > 4·A₁ — in the one
    # artifact whose whole purpose is being re-derivable by its reader. So the capped
    # branch renders the cap, and drops A₂ from the inputs because the evaluated formula
    # genuinely does not use it.
    strength_inputs = [
        SymbolValue(
            symbol="f′c",
            description="concrete compressive strength",
            value=bearing.concrete_strength,
        ),
        SymbolValue(symbol="A₁", description="loaded (bearing) area", value=bearing.bearing_area),
    ]
    if capped:
        symbolic = f"B_n = 0.85 · f′c · A₁ · {_ACI_CONFINEMENT_CAP:.0f}"
        result_note = (
            f", confinement factor √(A₂/A₁) = {unconfined:.2f} capped at "
            f"{_ACI_CONFINEMENT_CAP:.0f} by ACI 318 §22.8.3"
        )
    else:
        symbolic = "B_n = 0.85 · f′c · A₁ · √(A₂/A₁)"
        result_note = f", confinement factor {confinement:.2f}"
        strength_inputs.append(
            SymbolValue(
                symbol="A₂",
                description="supporting concrete area, confining the bearing zone",
                value=bearing.support_area,
            )
        )
    derivation = Derivation(
        symbolic=symbolic,
        inputs=tuple(strength_inputs),
        result=SymbolValue(
            symbol="B_n",
            description="nominal bearing strength" + result_note,
            value=Quantity(magnitude=capacity_n, unit="N"),
        ),
        citation=_CLAUSE_CONCRETE_BEARING_ACI,
    )
    entry = ScorecardEntry.from_safety_factor(
        f"{bearing.name} concrete bearing",
        computed=safety,
        required=required_safety_factor,
        unavailable=(
            "the bearing load is zero, so there is no pressure to screen; declare the `load` the "
            "plate delivers"
            if bearing.load.magnitude == 0
            else f"the bearing load is negative ({bearing.load}), a pull on the concrete rather "
            "than a push, so bearing does not act; anchorage in tension is not computed here"
        ),
        needs=(_NEEDS_A_LOAD,) if bearing.load.magnitude == 0 else (),
    ).model_copy(update={"reference": _CLAUSE_CONCRETE_BEARING_ACI, "derivation": derivation})
    if entry.status is CheckStatus.FAIL and bearing_hint is not None:
        entry = entry.model_copy(update={"repair_hint": bearing_hint})
    return Scorecard(entries=(entry,))


class ShearPlate(GuardedInputs):
    """A plate element loaded in direct shear (a shear tab, coped-beam web, bracket).

    Screened for the two AISC §J4.2 limit states: shear yielding on the gross shear
    area ``gross_shear_area`` A_gv (0.60·Fy·A_gv) and shear rupture on the net shear
    area ``net_shear_area`` A_nv after bolt-hole deductions (0.60·Fu·A_nv). ``load``
    is the shear force transferred; ``material`` a database id (Fy and Fu drive the
    two checks). This is the pure-shear limit state, distinct from block-shear
    tear-out (§J4.3) and bolt shear (§J3.6).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    signed_fields = ("load",)

    name: Named
    gross_shear_area: Quantity
    net_shear_area: Quantity
    load: Quantity
    material: str
    outline: PlateOutline | None = None

    @model_validator(mode="after")
    def _well_formed(self) -> ShearPlate:
        for value, name in (
            (self.gross_shear_area, "gross_shear_area"),
            (self.net_shear_area, "net_shear_area"),
        ):
            if not value.has_dimension("[length]**2"):
                raise _structural_pack_refusal(
                    f"{name} must be an area ([length]**2); got {value}",
                    subject=name,
                    source=_structural_pack_input_source(name),
                )
        if not self.load.has_dimension("[force]"):
            raise _structural_pack_refusal(
                f"load must be a [force] quantity; got {self.load}",
                subject="load",
                source=_LOAD_SOURCE,
            )
        if self.net_shear_area.to("mm**2").magnitude > self.gross_shear_area.to("mm**2").magnitude:
            raise _structural_pack_refusal(
                f"net_shear_area ({self.net_shear_area}) cannot exceed the "
                f"gross_shear_area ({self.gross_shear_area})",
                subject="net_shear_area and gross_shear_area",
                source=_GEOMETRY_SOURCE,
            )
        return self


def screen_shear_plate(
    plate: ShearPlate,
    *,
    required_safety_factor: float,
    materials: MaterialsDatabase | None = None,
    required_basis: AllowableBasis = DESIGN_BASIS,
) -> Scorecard:
    """Screen a :class:`ShearPlate`'s two AISC §J4.2 shear limit states.

    Shear yielding compares 0.60·Fy·A_gv to the load; shear rupture compares
    0.60·Fu·A_nv. Each safety factor (capacity/load) is judged against
    ``required_safety_factor``; the lesser governs. ``materials`` defaults to the
    bundled database.
    """
    materials = materials or default_materials_db()
    record = materials.get(plate.material)
    shear_yield = design_allowable(
        record, "yield_strength", material_id=plate.material, basis=required_basis
    )
    shear_ultimate = design_allowable(
        record, "ultimate_strength", material_id=plate.material, basis=required_basis
    )
    if shear_yield.quantity is None or shear_ultimate.quantity is None:
        return _refused(
            (f"{plate.name} shear yielding", f"{plate.name} shear rupture"),
            shear_yield.note or shear_ultimate.note,
            needs=tuple(
                _material_need("material", prop)
                for prop, allowable in (
                    ("yield_strength", shear_yield),
                    ("ultimate_strength", shear_ultimate),
                )
                if allowable.quantity is None
            ),
        )
    fy = shear_yield.quantity.to("MPa").magnitude
    fu = shear_ultimate.quantity.to("MPa").magnitude
    gross = plate.gross_shear_area.to("mm**2").magnitude
    net = plate.net_shear_area.to("mm**2").magnitude
    # Shear yielding and rupture of a plate do not depend on which way the shear acts, so a
    # negative load is screened by its magnitude. It used to be read as no load at all.
    load_n = abs(plate.load.to("N").magnitude)

    yield_capacity = _SHEAR_STRENGTH_FRACTION * fy * gross
    rupture_capacity = _SHEAR_STRENGTH_FRACTION * fu * net
    yield_sf = yield_capacity / load_n if load_n > 0 else None
    rupture_sf = rupture_capacity / load_n if load_n > 0 else None
    return disclosed(
        _with_area_hints(
            Scorecard(
                entries=(
                    ScorecardEntry.from_safety_factor(
                        f"{plate.name} shear yielding",
                        computed=yield_sf,
                        required=required_safety_factor,
                        unavailable=(
                            "the shear plate's load is zero, so there is no shear to screen; "
                            "declare the `load` it transfers"
                        ),
                        needs=(_NEEDS_A_LOAD,),
                    ).model_copy(
                        update={
                            "reference": _CLAUSE_SHEAR,
                            "derivation": Derivation(
                                # Yielding is checked on the gross area: the whole section
                                # has to go plastic before the plate deforms.
                                symbolic="R_n = 0.60 · F_y · A_gv",
                                inputs=(
                                    SymbolValue(
                                        symbol="F_y",
                                        description="plate yield strength",
                                        value=shear_yield.quantity,
                                    ),
                                    SymbolValue(
                                        symbol="A_gv",
                                        description="gross area resisting shear",
                                        value=plate.gross_shear_area,
                                    ),
                                ),
                                result=SymbolValue(
                                    symbol="R_n",
                                    description="shear yielding capacity",
                                    value=Quantity(magnitude=yield_capacity, unit="N"),
                                ),
                                citation=_CLAUSE_SHEAR,
                            ),
                        }
                    ),
                    ScorecardEntry.from_safety_factor(
                        f"{plate.name} shear rupture",
                        computed=rupture_sf,
                        required=required_safety_factor,
                        unavailable=(
                            "the shear plate's load is zero, so there is no shear to screen; "
                            "declare the `load` it transfers"
                        ),
                        needs=(_NEEDS_A_LOAD,),
                    ).model_copy(
                        update={
                            "reference": _CLAUSE_SHEAR,
                            "derivation": Derivation(
                                # Rupture is checked on the net area, through the holes, and
                                # against the ultimate rather than the yield strength.
                                symbolic="R_n = 0.60 · F_u · A_nv",
                                inputs=(
                                    SymbolValue(
                                        symbol="F_u",
                                        description="plate ultimate tensile strength",
                                        value=shear_ultimate.quantity,
                                    ),
                                    SymbolValue(
                                        symbol="A_nv",
                                        description="net area resisting shear, through the holes",
                                        value=plate.net_shear_area,
                                    ),
                                ),
                                result=SymbolValue(
                                    symbol="R_n",
                                    description="shear rupture capacity",
                                    value=Quantity(magnitude=rupture_capacity, unit="N"),
                                ),
                                citation=_CLAUSE_SHEAR,
                            ),
                        }
                    ),
                )
            ),
            required=required_safety_factor,
            areas={
                f"{plate.name} shear yielding": ("gross_shear_area", plate.gross_shear_area),
                f"{plate.name} shear rupture": ("net_shear_area", plate.net_shear_area),
            },
            # As on `TensionMember`: `ShearPlate` refuses a net area past the gross one.
        ),
        shear_yield,
        shear_ultimate,
    )


# The members `screen_structure` dispatches, as a tuple as well as a type union: the union
# is an annotation, which nothing checks at run time, and the refusal below has to name them.
_STRUCTURAL_MEMBER_TYPES = (
    BeamMember,
    ColumnMember,
    BoltedConnection,
    WeldedConnection,
    BasePlate,
    LiftingLug,
    GussetPlate,
    TensionMember,
    BeamColumnMember,
    ConcreteBearing,
    ShearPlate,
)

StructuralMember = (
    BeamMember
    | ColumnMember
    | BoltedConnection
    | WeldedConnection
    | BasePlate
    | LiftingLug
    | GussetPlate
    | TensionMember
    | BeamColumnMember
    | ConcreteBearing
    | ShearPlate
)


def screen_structure(
    members: list[StructuralMember],
    *,
    required_safety_factor: float,
    materials: MaterialsDatabase | None = None,
    required_basis: AllowableBasis = DESIGN_BASIS,
) -> Scorecard:
    """Screen a whole structure — beams, columns, and connections — into one card.

    Each member is dispatched to its own screen (beams by support/load, columns by
    slenderness regime, bolted connections by shear/bearing, welds by throat shear;
    a beam applies its own ``deflection_limit`` if set) and all the entries are
    collected into a single :class:`~anvilate.scorecard.Scorecard`.
    The roll-up honours No-silent-green: the structure passes only when every
    member's every check ran and passed.
    """
    materials = materials or default_materials_db()
    entries = []
    for member in members:
        if isinstance(member, BeamMember):
            card = screen_beam_member(
                member,
                required_safety_factor=required_safety_factor,
                materials=materials,
                required_basis=required_basis,
            )
        elif isinstance(member, ColumnMember):
            card = screen_column_member(
                member,
                required_safety_factor=required_safety_factor,
                materials=materials,
                required_basis=required_basis,
            )
        elif isinstance(member, BoltedConnection):
            card = screen_bolted_connection(
                member,
                required_safety_factor=required_safety_factor,
                materials=materials,
                required_basis=required_basis,
            )
        elif isinstance(member, WeldedConnection):
            card = screen_welded_connection(member, required_safety_factor=required_safety_factor)
        elif isinstance(member, BasePlate):
            card = screen_base_plate(
                member,
                required_safety_factor=required_safety_factor,
                materials=materials,
                required_basis=required_basis,
            )
        elif isinstance(member, LiftingLug):
            card = screen_lifting_lug(
                member,
                required_safety_factor=required_safety_factor,
                materials=materials,
                required_basis=required_basis,
            )
        elif isinstance(member, GussetPlate):
            card = screen_gusset_plate(
                member,
                required_safety_factor=required_safety_factor,
                materials=materials,
                required_basis=required_basis,
            )
        elif isinstance(member, TensionMember):
            card = screen_tension_member(
                member,
                required_safety_factor=required_safety_factor,
                materials=materials,
                required_basis=required_basis,
            )
        elif isinstance(member, BeamColumnMember):
            card = screen_beam_column(
                member,
                required_safety_factor=required_safety_factor,
                materials=materials,
                required_basis=required_basis,
            )
        elif isinstance(member, ConcreteBearing):
            card = screen_concrete_bearing(member, required_safety_factor=required_safety_factor)
        elif isinstance(member, ShearPlate):
            card = screen_shear_plate(
                member,
                required_safety_factor=required_safety_factor,
                materials=materials,
                required_basis=required_basis,
            )
        else:
            # The last branch used to be the shear plate rather than a refusal, so anything
            # this chain did not recognise was screened *as* a shear plate. Nothing that
            # ships today carries the fields it reads, so what a caller actually saw was an
            # AttributeError naming a missing `material` -- a diagnosis pointing at the
            # member's contents when the fault is its type. And a member that did carry them
            # would have been screened on the wrong limit states with no sign of it.
            raise TypeError(
                f"screen_structure cannot screen a {type(member).__name__}; a member must be "
                f"one of {', '.join(sorted(m.__name__ for m in _STRUCTURAL_MEMBER_TYPES))}"
            )
        entries.extend(card.entries)
    return Scorecard(entries=tuple(entries))
