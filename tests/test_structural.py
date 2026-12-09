"""Tests for the structural pack: BeamMember declaration and auto-dispatch."""

from __future__ import annotations

import re

import pytest
from pydantic import ValidationError

from anvilate.analysis import (
    ColumnEnd,
    CrossSection,
    cantilever_end_load,
    cantilever_triangular_load,
    fixed_fixed_center_load,
    simply_supported_center_patch_load,
    simply_supported_partial_uniform_load,
    simply_supported_triangular_load,
    simply_supported_uniform_load,
)
from anvilate.packs.structural import (
    BasePlate,
    BeamColumnMember,
    BeamMember,
    BoltedConnection,
    ColumnMember,
    ConcreteBearing,
    GussetPlate,
    LiftingLug,
    LoadType,
    ShearPlate,
    Support,
    TensionMember,
    WeldedConnection,
    screen_base_plate,
    screen_beam_column,
    screen_beam_member,
    screen_bolted_connection,
    screen_column_member,
    screen_concrete_bearing,
    screen_gusset_plate,
    screen_lifting_lug,
    screen_shear_plate,
    screen_structure,
    screen_tension_member,
    screen_welded_connection,
)
from anvilate.scorecard import CheckStatus, Direction
from anvilate.standards import AllowableBasis
from anvilate.units import Quantity


def _q(text: str) -> Quantity:
    return Quantity.parse(text)


def _section() -> CrossSection:
    return CrossSection.rectangular(width=_q("20 mm"), height=_q("10 mm"))


def _member(
    support: Support, load_type: LoadType, load: str, material: str = "ASTM-A36"
) -> BeamMember:
    return BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=support,
        load=_q(load),
        load_type=load_type,
        material=material,
    )


def test_point_load_dispatches_to_the_matching_check():
    # A cantilever point-load member must produce the same stress the standalone
    # cantilever_end_load gives for the same section, span, and load.
    member = _member(Support.CANTILEVER, LoadType.POINT, "100 N")
    card = screen_beam_member(member, required_safety_factor=1.5)
    # The bending entry passes (A36 yield 250 MPa vs the 150 MPa cantilever stress).
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.PASS
    # Cross-check the dispatched stress against the standalone helper.
    standalone = cantilever_end_load(
        force=_q("100 N"),
        length=_q("500 mm"),
        second_moment=_section().second_moment,
        extreme_fibre=_section().extreme_fibre,
        elastic_modulus=Quantity.parse("200 GPa"),
    )
    assert standalone.max_bending_stress.to("MPa").magnitude == pytest.approx(150.0, rel=1e-4)


def test_offset_point_load_dispatches_to_the_offset_check():
    # A load_position off mid-span must route to simply_supported_offset_load:
    # at the quarter point M = P*a*b/L = 9375 N*mm -> sigma 28.125 MPa (not the
    # mid-span 37.5), so the bending SF is the offset case's.
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.SIMPLY_SUPPORTED,
        load=_q("100 N"),
        load_type=LoadType.POINT,
        material="ASTM-A36",
        load_position=_q("125 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.PASS
    # A36 yield 250 / 28.125 = 8.89, vs 6.67 for the mid-span case.
    assert "8.89" in bending.detail


def test_offset_cantilever_point_load_dispatches_to_the_offset_check():
    # A load_position short of the tip must route to cantilever_offset_load:
    # at mid-length M = F*a = 25000 N*mm -> sigma 75 MPa (not the tip case's 150),
    # so the bending SF is the offset case's 250/75 = 3.33 (vs 1.67 at the tip).
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.CANTILEVER,
        load=_q("100 N"),
        load_type=LoadType.POINT,
        material="ASTM-A36",
        load_position=_q("250 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.PASS
    assert "3.33" in bending.detail


def test_offset_fixed_fixed_point_load_dispatches_to_the_offset_check():
    # A load_position off mid-span must route to fixed_fixed_offset_load: at the
    # quarter point the nearer-wall moment M = F*a*b^2/L^2 = 7031.25 N*mm ->
    # sigma 21.09 MPa (above the mid-span case's 18.75 — off-center is *worse*
    # on a fixed-fixed beam), so the bending SF is the offset case's 11.85.
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.FIXED_FIXED,
        load=_q("100 N"),
        load_type=LoadType.POINT,
        material="ASTM-A36",
        load_position=_q("125 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.PASS
    assert "11.85" in bending.detail


def test_load_position_requires_a_point_load():
    for support, load_type, load in (
        (Support.SIMPLY_SUPPORTED, LoadType.DISTRIBUTED, "1 N/mm"),
        (Support.CANTILEVER, LoadType.DISTRIBUTED, "1 N/mm"),
        (Support.FIXED_FIXED, LoadType.DISTRIBUTED, "1 N/mm"),
    ):
        with pytest.raises(ValidationError, match="only supported for a point load"):
            BeamMember(
                name="beam",
                section=_section(),
                length=_q("500 mm"),
                support=support,
                load=_q(load),
                load_type=load_type,
                material="ASTM-A36",
                load_position=_q("125 mm"),
            )


def test_offset_fixed_pinned_point_load_dispatches_to_the_offset_check():
    # A load_position on a propped cantilever must route to
    # fixed_pinned_offset_load: 125 mm from the prop the moment under the load
    # governs, M = 7910 N*mm -> sigma 23.73 MPa -> SF 250/23.73 = 10.53 (vs the
    # mid-span case's 8.89).
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.FIXED_PINNED,
        load=_q("100 N"),
        load_type=LoadType.POINT,
        material="ASTM-A36",
        load_position=_q("125 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.PASS
    assert "10.53" in bending.detail


def test_fixed_pinned_member_dispatches_to_the_propped_checks():
    # A propped-cantilever point member must produce the fixed_pinned_center_load
    # stress: M = 3*F*L/16 = 9375 N*mm -> sigma 28.125 MPa -> SF 250/28.125 = 8.89.
    card = screen_beam_member(
        _member(Support.FIXED_PINNED, LoadType.POINT, "100 N"), required_safety_factor=1.5
    )
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.PASS
    assert "8.89" in bending.detail
    # And the distributed member the fixed_pinned_uniform_load stress: M = w*L^2/8
    # = 31250 N*mm -> sigma 93.75 MPa -> SF 250/93.75 = 2.67.
    card = screen_beam_member(
        _member(Support.FIXED_PINNED, LoadType.DISTRIBUTED, "1 N/mm"),
        required_safety_factor=1.5,
    )
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.PASS
    assert "2.67" in bending.detail


def test_support_condition_changes_the_dispatch():
    # For the same load, a fixed-fixed beam is far less stressed than a cantilever,
    # confirming the support drives which check runs.
    cantilever = screen_beam_member(
        _member(Support.CANTILEVER, LoadType.POINT, "100 N"), required_safety_factor=1.5
    )
    fixed = screen_beam_member(
        _member(Support.FIXED_FIXED, LoadType.POINT, "100 N"), required_safety_factor=1.5
    )
    # Both pass on A36, but the fixed-fixed member is the safer one; check the
    # underlying dispatch produced the fixed-fixed moment (F*L/8, not F*L).
    assert cantilever.status is CheckStatus.PASS
    assert fixed.status is CheckStatus.PASS
    ff = fixed_fixed_center_load(
        force=_q("100 N"),
        length=_q("500 mm"),
        second_moment=_section().second_moment,
        extreme_fibre=_section().extreme_fibre,
        elastic_modulus=Quantity.parse("200 GPa"),
    )
    assert ff.max_bending_stress.to("MPa").magnitude == pytest.approx(18.75, rel=1e-4)


def test_distributed_load_dispatches_and_screens_deflection():
    member = _member(Support.SIMPLY_SUPPORTED, LoadType.DISTRIBUTED, "1 N/mm")
    card = screen_beam_member(member, required_safety_factor=1.5, max_deflection=_q("1 mm"))
    # A36 simply-supported UDL: 93.75 MPa (PASS vs 250) but 2.44 mm deflection
    # exceeds the 1 mm limit -> the member FAILs overall.
    assert card.status is CheckStatus.FAIL
    names = {e.name for e in card.entries}
    assert names == {"beam bending", "beam deflection", "beam shear"}
    ss = simply_supported_uniform_load(
        distributed_load=_q("1 N/mm"),
        length=_q("500 mm"),
        second_moment=_section().second_moment,
        extreme_fibre=_section().extreme_fibre,
        elastic_modulus=Quantity.parse("200 GPa"),
    )
    assert ss.max_bending_stress.to("MPa").magnitude == pytest.approx(93.75, rel=1e-4)


def test_deflection_omitted_when_no_limit_given():
    card = screen_beam_member(
        _member(Support.CANTILEVER, LoadType.POINT, "100 N"), required_safety_factor=1.5
    )
    assert [e.name for e in card.entries] == ["beam bending", "beam shear"]


def test_point_member_rejects_a_distributed_load_dimension():
    with pytest.raises(ValidationError, match="point load must be a"):
        _member(Support.CANTILEVER, LoadType.POINT, "1 N/mm")


def test_distributed_member_rejects_a_force():
    with pytest.raises(ValidationError, match="distributed load must be a"):
        _member(Support.SIMPLY_SUPPORTED, LoadType.DISTRIBUTED, "100 N")


def test_triangular_load_dispatches_to_the_simply_supported_case():
    member = _member(Support.SIMPLY_SUPPORTED, LoadType.TRIANGULAR, "1 N/mm")
    card = screen_beam_member(member, required_safety_factor=1.5)
    # M = w0*L^2/(9*sqrt(3)) = 16037 N*mm -> sigma = M*c/I = 48.11 MPa, about half
    # the 93.75 MPa the same peak intensity gives as a full UDL.
    assert card.status is CheckStatus.PASS
    tri = simply_supported_triangular_load(
        peak_distributed_load=_q("1 N/mm"),
        length=_q("500 mm"),
        second_moment=_section().second_moment,
        extreme_fibre=_section().extreme_fibre,
        elastic_modulus=Quantity.parse("200 GPa"),
    )
    assert tri.max_bending_stress.to("MPa").magnitude == pytest.approx(48.113, rel=1e-4)
    assert "safety factor 5.20" in card.entries[0].detail  # 250 / 48.113


def test_loaded_length_dispatches_to_the_partial_udl_case():
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.SIMPLY_SUPPORTED,
        load=_q("1 N/mm"),
        load_type=LoadType.DISTRIBUTED,
        material="ASTM-A36",
        loaded_length=_q("250 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    standalone = simply_supported_partial_uniform_load(
        distributed_load=_q("1 N/mm"),
        loaded_length=_q("250 mm"),
        length=_q("500 mm"),
        second_moment=_section().second_moment,
        extreme_fibre=_section().extreme_fibre,
        elastic_modulus=Quantity.parse("200 GPa"),
    )
    expected_sf = 250 / standalone.max_bending_stress.to("MPa").magnitude
    assert card.entries[0].passed
    assert f"safety factor {expected_sf:.2f}" in card.entries[0].detail
    # The half-span patch is milder than the same intensity over the full span.
    full = simply_supported_uniform_load(
        distributed_load=_q("1 N/mm"),
        length=_q("500 mm"),
        second_moment=_section().second_moment,
        extreme_fibre=_section().extreme_fibre,
        elastic_modulus=Quantity.parse("200 GPa"),
    )
    assert (
        standalone.max_bending_stress.to("MPa").magnitude
        < full.max_bending_stress.to("MPa").magnitude
    )


def test_loaded_length_dispatches_to_the_cantilever_patch_case():
    # A wall-adjacent half-length patch on a cantilever: M = w*a^2/2 = 31250 N*mm
    # -> sigma 93.75 MPa -> SF 250/93.75 = 2.67 (vs 0.67 for the full-span UDL).
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.CANTILEVER,
        load=_q("1 N/mm"),
        load_type=LoadType.DISTRIBUTED,
        material="ASTM-A36",
        loaded_length=_q("250 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    assert card.entries[0].passed
    assert "safety factor 2.67" in card.entries[0].detail


def test_loaded_length_dispatches_to_the_fixed_fixed_patch_case():
    # A wall-adjacent half-span patch on a fixed-fixed beam: the loaded-wall
    # moment M = w*a^2*(6L^2 - 8aL + 3a^2)/(12L^2) = 14323 N*mm -> sigma
    # 42.97 MPa -> SF 250/42.97 = 5.82 (vs 4.00 for the full-span UDL).
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.FIXED_FIXED,
        load=_q("1 N/mm"),
        load_type=LoadType.DISTRIBUTED,
        material="ASTM-A36",
        loaded_length=_q("250 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    assert card.entries[0].passed
    assert "safety factor 5.82" in card.entries[0].detail


def test_loaded_length_dispatches_to_the_fixed_pinned_patch_case():
    # A wall-adjacent half-span patch on a propped cantilever: the wall moment
    # M = w*a^2*(2L - a)^2/(8L^2) = 17578 N*mm -> sigma 52.73 MPa -> SF
    # 250/52.73 = 4.74 (vs 2.67 for the full-span UDL).
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.FIXED_PINNED,
        load=_q("1 N/mm"),
        load_type=LoadType.DISTRIBUTED,
        material="ASTM-A36",
        loaded_length=_q("250 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    assert card.entries[0].passed
    assert "safety factor 4.74" in card.entries[0].detail


def test_loaded_length_rejects_non_distributed_loads():
    for support, load_type, load in (
        (Support.SIMPLY_SUPPORTED, LoadType.POINT, "100 N"),
        (Support.SIMPLY_SUPPORTED, LoadType.TRIANGULAR, "1 N/mm"),
        (Support.FIXED_PINNED, LoadType.POINT, "100 N"),
    ):
        with pytest.raises(ValidationError, match="loaded_length is only encoded for"):
            BeamMember(
                name="beam",
                section=_section(),
                length=_q("500 mm"),
                support=support,
                load=_q(load),
                load_type=load_type,
                material="ASTM-A36",
                loaded_length=_q("250 mm"),
            )


def test_patch_centered_dispatches_to_the_center_patch_case():
    # A centered half-span patch on a simply-supported beam: M = w*a*(2L - a)/8
    # = 23437.5 N*mm -> sigma 70.31 MPa -> SF 250/70.31 = 3.56 (vs 4.74 for the
    # same patch parked against a support).
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.SIMPLY_SUPPORTED,
        load=_q("1 N/mm"),
        load_type=LoadType.DISTRIBUTED,
        material="ASTM-A36",
        loaded_length=_q("250 mm"),
        patch_centered=True,
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    standalone = simply_supported_center_patch_load(
        distributed_load=_q("1 N/mm"),
        loaded_length=_q("250 mm"),
        length=_q("500 mm"),
        second_moment=_section().second_moment,
        extreme_fibre=_section().extreme_fibre,
        elastic_modulus=Quantity.parse("200 GPa"),
    )
    expected_sf = 250 / standalone.max_bending_stress.to("MPa").magnitude
    assert card.entries[0].passed
    assert f"safety factor {expected_sf:.2f}" in card.entries[0].detail
    assert "safety factor 3.56" in card.entries[0].detail


def test_patch_centered_dispatches_on_every_support_condition():
    # Wall moments for a centered half-span patch (w = 1 N/mm, a = 250, L = 500):
    # cantilever M = w*a*L/2 = 62500 N*mm -> sigma 187.5 -> SF 1.33;
    # fixed-fixed M = w*a*(3L^2 - a^2)/(24L) = 14323 -> sigma 42.97 -> SF 5.82;
    # fixed-pinned M = w*a*(3L^2 - a^2)/(16L) = 21484 -> sigma 64.45 -> SF 3.88.
    for support, expected_sf in (
        (Support.CANTILEVER, "1.33"),
        (Support.FIXED_FIXED, "5.82"),
        (Support.FIXED_PINNED, "3.88"),
    ):
        member = BeamMember(
            name="beam",
            section=_section(),
            length=_q("500 mm"),
            support=support,
            load=_q("1 N/mm"),
            load_type=LoadType.DISTRIBUTED,
            material="ASTM-A36",
            loaded_length=_q("250 mm"),
            patch_centered=True,
        )
        card = screen_beam_member(member, required_safety_factor=1.2)
        assert card.entries[0].passed
        assert f"safety factor {expected_sf}" in card.entries[0].detail


def test_patch_centered_requires_a_loaded_length():
    with pytest.raises(ValidationError, match="patch_centered requires a loaded_length"):
        BeamMember(
            name="beam",
            section=_section(),
            length=_q("500 mm"),
            support=Support.SIMPLY_SUPPORTED,
            load=_q("1 N/mm"),
            load_type=LoadType.DISTRIBUTED,
            material="ASTM-A36",
            patch_centered=True,
        )


def test_triangular_load_dispatches_to_the_cantilever_case():
    member = _member(Support.CANTILEVER, LoadType.TRIANGULAR, "1 N/mm")
    card = screen_beam_member(member, required_safety_factor=1.5)
    # M = w0*L^2/6 = 41667 N*mm -> sigma = M*c/I = 125 MPa, a third of the 375 MPa
    # the same peak intensity gives as a full UDL on the cantilever.
    assert card.status is CheckStatus.PASS
    tri = cantilever_triangular_load(
        peak_distributed_load=_q("1 N/mm"),
        length=_q("500 mm"),
        second_moment=_section().second_moment,
        extreme_fibre=_section().extreme_fibre,
        elastic_modulus=Quantity.parse("200 GPa"),
    )
    assert tri.max_bending_stress.to("MPa").magnitude == pytest.approx(125.0, rel=1e-6)
    assert "safety factor 2.00" in card.entries[0].detail  # 250 / 125


def test_triangular_load_dispatches_to_the_fixed_fixed_case():
    # A fixed-fixed triangular member: the peak-end wall governs, M = w0*L^2/20
    # = 12500 N*mm -> sigma 37.5 MPa -> SF 250/37.5 = 6.67.
    member = _member(Support.FIXED_FIXED, LoadType.TRIANGULAR, "1 N/mm")
    card = screen_beam_member(member, required_safety_factor=1.5)
    assert card.entries[0].passed
    assert "safety factor 6.67" in card.entries[0].detail


def test_triangular_load_dispatches_to_the_fixed_pinned_case():
    # A propped-cantilever triangular member (peak at the wall): M = w0*L^2/15
    # = 16667 N*mm -> sigma 50 MPa -> SF 250/50 = 5.00. Every support condition
    # now dispatches a declared triangle.
    member = _member(Support.FIXED_PINNED, LoadType.TRIANGULAR, "1 N/mm")
    card = screen_beam_member(member, required_safety_factor=1.5)
    assert card.entries[0].passed
    assert "safety factor 5.00" in card.entries[0].detail


def test_triangular_member_rejects_a_force():
    with pytest.raises(ValidationError, match="triangular load must be a"):
        _member(Support.SIMPLY_SUPPORTED, LoadType.TRIANGULAR, "100 N")


def test_mirrored_triangle_dispatches_on_the_fixed_pinned_member():
    # The same fixed-pinned triangle mirrored to peak at the prop: the wall
    # moment drops from w0*L^2/15 to 7*w0*L^2/120 = 14583 N*mm -> sigma
    # 43.75 MPa -> SF 250/43.75 = 5.71 (vs 5.00 with the peak at the wall).
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.FIXED_PINNED,
        load=_q("1 N/mm"),
        load_type=LoadType.TRIANGULAR,
        material="ASTM-A36",
        triangle_mirrored=True,
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    assert card.entries[0].passed
    assert "safety factor 5.71" in card.entries[0].detail


def test_mirrored_triangle_dispatches_on_the_cantilever_member():
    # The same cantilever triangle mirrored to peak at the tip: the wall moment
    # doubles (w0*L^2/6 -> w0*L^2/3 = 83333 N*mm) -> sigma 250 MPa, exactly at
    # yield -> SF 1.00 FAILs where the peak-at-wall orientation screened 2.00.
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.CANTILEVER,
        load=_q("1 N/mm"),
        load_type=LoadType.TRIANGULAR,
        material="ASTM-A36",
        triangle_mirrored=True,
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    assert card.entries[0].status is CheckStatus.FAIL
    assert "safety factor 1.00" in card.entries[0].detail


def test_mirrored_triangle_rejects_symmetric_supports_and_other_load_types():
    # The mirrored orientation is only distinct on the two supports with a wall:
    # simply-supported/fixed-fixed triangles are symmetric, and it says nothing
    # about a non-triangular load.
    common = {
        "name": "beam",
        "section": _section(),
        "length": _q("500 mm"),
        "material": "ASTM-A36",
    }
    with pytest.raises(ValidationError, match="triangle_mirrored is only encoded"):
        BeamMember(
            support=Support.SIMPLY_SUPPORTED,
            load=_q("1 N/mm"),
            load_type=LoadType.TRIANGULAR,
            triangle_mirrored=True,
            **common,
        )
    with pytest.raises(ValidationError, match="triangle_mirrored is only encoded"):
        BeamMember(
            support=Support.FIXED_PINNED,
            load=_q("1 N/mm"),
            load_type=LoadType.DISTRIBUTED,
            triangle_mirrored=True,
            **common,
        )


def test_pair_offset_dispatches_to_the_symmetric_pair_check():
    # 100 N at 150 mm from EACH support of a 500 mm span: four-point bending
    # carries a constant M = F*a = 15000 N*mm -> sigma 45 MPa -> SF 250/45 =
    # 5.56, vs 3.33 had the 200 N total been lumped at mid-span (M = 25000).
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.SIMPLY_SUPPORTED,
        load=_q("100 N"),
        load_type=LoadType.POINT,
        material="ASTM-A36",
        pair_offset=_q("150 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.PASS
    assert "safety factor 5.56" in bending.detail


def test_pair_offset_rejects_other_supports_load_types_and_load_position():
    # The pair case is only encoded on a simply-supported point member, and a
    # pair's position IS its offset — load_position has no meaning beside it.
    common = {
        "name": "beam",
        "section": _section(),
        "length": _q("500 mm"),
        "material": "ASTM-A36",
    }
    with pytest.raises(ValidationError, match="pair_offset is only encoded"):
        BeamMember(
            support=Support.CANTILEVER,
            load=_q("100 N"),
            load_type=LoadType.POINT,
            pair_offset=_q("150 mm"),
            **common,
        )
    with pytest.raises(ValidationError, match="pair_offset is only encoded"):
        BeamMember(
            support=Support.SIMPLY_SUPPORTED,
            load=_q("1 N/mm"),
            load_type=LoadType.DISTRIBUTED,
            pair_offset=_q("150 mm"),
            **common,
        )
    with pytest.raises(ValidationError, match="mutually exclusive"):
        BeamMember(
            support=Support.SIMPLY_SUPPORTED,
            load=_q("100 N"),
            load_type=LoadType.POINT,
            pair_offset=_q("150 mm"),
            load_position=_q("125 mm"),
            **common,
        )


def test_mass_per_length_adds_a_resonance_entry():
    # The 20x10 steel bar carries 1.57 kg/m: simply supported over 500 mm its
    # exact first mode is 91.6 Hz (clears a 50 Hz floor); the same bar as a
    # cantilever drops to 32.6 Hz (lambda^2 3.516 vs pi^2) and fails it —
    # distinct modal dispatch per support.
    common = {
        "name": "beam",
        "section": _section(),
        "length": _q("500 mm"),
        "load": _q("100 N"),
        "load_type": LoadType.POINT,
        "material": "ASTM-A36",
        "mass_per_length": _q("1.57 kg/m"),
        "min_frequency": _q("50 Hz"),
    }
    ss = screen_beam_member(
        BeamMember(support=Support.SIMPLY_SUPPORTED, **common), required_safety_factor=1.5
    )
    cant = screen_beam_member(
        BeamMember(support=Support.CANTILEVER, **common), required_safety_factor=1.5
    )
    ss_entry = next(e for e in ss.entries if "resonance" in e.name)
    assert ss_entry.passed
    assert "fundamental 91.6 Hz" in ss_entry.detail
    cant_entry = next(e for e in cant.entries if "resonance" in e.name)
    assert cant_entry.status is CheckStatus.FAIL
    assert "fundamental 32.6 Hz" in cant_entry.detail


def test_mass_without_a_floor_is_not_evaluated_never_silent():
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.SIMPLY_SUPPORTED,
        load=_q("100 N"),
        load_type=LoadType.POINT,
        material="ASTM-A36",
        mass_per_length=_q("1.57 kg/m"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    entry = next(e for e in card.entries if "resonance" in e.name)
    assert entry.status is CheckStatus.NOT_EVALUATED


def test_min_frequency_requires_the_mass():
    with pytest.raises(ValidationError, match="min_frequency requires a mass_per_length"):
        BeamMember(
            name="beam",
            section=_section(),
            length=_q("500 mm"),
            support=Support.SIMPLY_SUPPORTED,
            load=_q("100 N"),
            load_type=LoadType.POINT,
            material="ASTM-A36",
            min_frequency=_q("50 Hz"),
        )
    with pytest.raises(ValidationError, match="mass_per_length must be a"):
        BeamMember(
            name="beam",
            section=_section(),
            length=_q("500 mm"),
            support=Support.SIMPLY_SUPPORTED,
            load=_q("100 N"),
            load_type=LoadType.POINT,
            material="ASTM-A36",
            mass_per_length=_q("5 kg"),  # a lumped mass, not a line density
        )


def test_overhang_member_dispatches_tip_and_overhang_loads():
    # 100 N at the tip of a 250 mm overhang past a 500 mm back span: sigma =
    # F*c*cf/I = 75 MPa -> SF 3.33; the 4.6875 mm tip drop busts a 4 mm limit.
    common = {
        "name": "dock edge",
        "section": _section(),
        "length": _q("500 mm"),
        "support": Support.OVERHANG,
        "material": "ASTM-A36",
        "overhang_length": _q("250 mm"),
        "deflection_limit": _q("4 mm"),
    }
    tip = screen_beam_member(
        BeamMember(load=_q("100 N"), load_type=LoadType.POINT, **common),
        required_safety_factor=1.5,
    )
    bending = next(e for e in tip.entries if "bending" in e.name)
    assert bending.passed
    assert "safety factor 3.33" in bending.detail
    deflection = next(e for e in tip.entries if "deflection" in e.name)
    assert deflection.status is CheckStatus.FAIL
    assert "4.688 mm" in deflection.detail
    # The overhang carries its whole tip load in shear at the inner support
    # (V = F): tau = 1.5*100/200 = 0.75 MPa — trivially passing here, but on
    # the card rather than silently absent.
    shear = next(e for e in tip.entries if "shear" in e.name)
    assert shear.passed
    # The same overhang under 1 N/mm on the overhang only: w*c^2/2 -> 93.75
    # MPa -> SF 2.67 (a distinct dispatch from the tip point load).
    udl = screen_beam_member(
        BeamMember(load=_q("1 N/mm"), load_type=LoadType.DISTRIBUTED, **common),
        required_safety_factor=1.5,
    )
    bending = next(e for e in udl.entries if "bending" in e.name)
    assert "safety factor 2.67" in bending.detail


def test_overhang_member_validators():
    common = {
        "name": "beam",
        "section": _section(),
        "length": _q("500 mm"),
        "material": "ASTM-A36",
    }
    with pytest.raises(ValidationError, match="requires an overhang_length"):
        BeamMember(support=Support.OVERHANG, load=_q("100 N"), load_type=LoadType.POINT, **common)
    with pytest.raises(ValidationError, match="only meaningful for an overhang member"):
        BeamMember(
            support=Support.SIMPLY_SUPPORTED,
            load=_q("100 N"),
            load_type=LoadType.POINT,
            overhang_length=_q("250 mm"),
            **common,
        )
    with pytest.raises(ValidationError, match="only encoded for a tip point load"):
        BeamMember(
            support=Support.OVERHANG,
            load=_q("1 N/mm"),
            load_type=LoadType.TRIANGULAR,
            overhang_length=_q("250 mm"),
            **common,
        )
    with pytest.raises(ValidationError, match="resonance screen is not encoded"):
        BeamMember(
            support=Support.OVERHANG,
            load=_q("100 N"),
            load_type=LoadType.POINT,
            overhang_length=_q("250 mm"),
            mass_per_length=_q("1.57 kg/m"),
            **common,
        )
    # The one refusal in this block nothing had ever run, and it is the one that would cost
    # margin rather than raise an error. An overhang dispatches on the tip, so a
    # `load_position` handed to it is not applied -- it is *ignored*, and the beam is
    # screened at the tip for a load that is somewhere else.
    #
    # Two of the three fields reach it; `pair_offset` is caught one validator earlier by the
    # rule that it is only encoded for a simply-supported point load. Each is asserted
    # against the message it actually gets, because a test written against the message it
    # ought to get would have passed on the earlier refusal and left this one cold.
    for field, value, load, load_type, expected in (
        (
            "load_position",
            _q("100 mm"),
            _q("100 N"),
            LoadType.POINT,
            "not encoded for an overhang member",
        ),
        (
            "loaded_length",
            _q("120 mm"),
            _q("1 N/mm"),
            LoadType.DISTRIBUTED,
            "not encoded for an overhang member",
        ),
        (
            "pair_offset",
            _q("50 mm"),
            _q("100 N"),
            LoadType.POINT,
            "only encoded for a simply-supported point load",
        ),
    ):
        with pytest.raises(ValidationError, match=expected):
            BeamMember(
                support=Support.OVERHANG,
                load=load,
                load_type=load_type,
                overhang_length=_q("250 mm"),
                **{field: value},
                **common,
            )
    # And the overhang still builds without them, or the refusal above is a ban on the
    # member rather than on the combination.
    assert (
        BeamMember(
            support=Support.OVERHANG,
            load=_q("100 N"),
            load_type=LoadType.POINT,
            overhang_length=_q("250 mm"),
            **common,
        ).load_position
        is None
    )


def test_shear_screen_uses_the_section_form_factor():
    # A short, heavily loaded span is where shear matters: 50 N/mm over
    # 200 mm simply supported -> V = wL/2 = 5000 N; the 20x10 bar's k = 1.5
    # gives tau = 1.5*5000/200 = 37.5 MPa vs 0.577*250 = 144.25 -> SF 3.85.
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("200 mm"),
        support=Support.SIMPLY_SUPPORTED,
        load=_q("50 N/mm"),
        load_type=LoadType.DISTRIBUTED,
        material="ASTM-A36",
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    shear = next(e for e in card.entries if "shear" in e.name)
    assert shear.passed
    assert "safety factor 3.85" in shear.detail
    assert shear.reference == "AISC 360-16 Ch. G"


def test_shear_screen_not_evaluated_for_a_hand_built_section():
    # A raw section records no shear form factor, so the shear entry surfaces
    # NOT_EVALUATED — never a silent pass.
    raw = CrossSection(
        area=_q("200 mm**2"),
        second_moment=_q("1666.667 mm**4"),
        extreme_fibre=_q("5 mm"),
    )
    member = BeamMember(
        name="beam",
        section=raw,
        length=_q("500 mm"),
        support=Support.CANTILEVER,
        load=_q("100 N"),
        load_type=LoadType.POINT,
        material="ASTM-A36",
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    shear = next(e for e in card.entries if "shear" in e.name)
    assert shear.status is CheckStatus.NOT_EVALUATED


def test_an_off_default_beam_gets_a_shear_entry_from_statics_or_a_stated_bound():
    """Off-default positions, pairs and couples used to get no shear entry at all, which a
    card reads as a member nobody needed to check in shear. Statics settles the simple span
    and the cantilever; an indeterminate member is screened on a bound, and says so."""

    def shear(support: Support, load: str, load_type: LoadType, **extra):  # type: ignore[no-untyped-def]
        member = BeamMember(
            name="beam",
            section=_section(),
            length=_q("500 mm"),
            support=support,
            load=_q(load),
            load_type=load_type,
            material="ASTM-A36",
            **extra,
        )
        card = screen_beam_member(member, required_safety_factor=1.5)
        return next((e for e in card.entries if e.name == "beam shear"), None)

    def peak(entry) -> float:  # type: ignore[no-untyped-def]
        v = next(i for i in entry.derivation.inputs if i.symbol == "V")
        return v.value.to("N").magnitude

    # 100 N at 125 mm of a 500 mm simple span: the near reaction is 100 x 375/500 = 75 N.
    offset = shear(Support.SIMPLY_SUPPORTED, "100 N", LoadType.POINT, load_position=_q("125 mm"))
    assert peak(offset) == pytest.approx(75.0)
    assert "bound" not in offset.detail
    # A pair of 100 N loads: each reaction carries one of them.
    pair = shear(Support.SIMPLY_SUPPORTED, "100 N", LoadType.POINT, pair_offset=_q("100 mm"))
    assert peak(pair) == pytest.approx(100.0)
    # A 50 N·m couple on a 500 mm simple span: reactions ±M/L = 100 N.
    couple = shear(Support.SIMPLY_SUPPORTED, "50 N*m", LoadType.MOMENT)
    assert peak(couple) == pytest.approx(100.0)
    # A couple on a cantilever puts no shear in it, so there is no check to report.
    assert shear(Support.CANTILEVER, "50 N*m", LoadType.MOMENT) is None
    # Indeterminate: the whole load bounds the shear, and the entry says it is a bound.
    fixed = shear(Support.FIXED_FIXED, "100 N", LoadType.POINT, load_position=_q("125 mm"))
    assert peak(fixed) == pytest.approx(100.0)
    assert "bound" in fixed.detail
    # A couple on a propped member has no such bound: said, not dropped.
    propped = shear(Support.FIXED_PINNED, "50 N*m", LoadType.MOMENT)
    assert propped.status is CheckStatus.NOT_EVALUATED
    assert "not computed" in propped.detail
    # An out-of-range pair is refused by its own name, not the analysis function's
    # `load_offset`, which the document does not have.
    with pytest.raises(ValidationError, match=r"pair_offset must lie within the half-span"):
        shear(Support.SIMPLY_SUPPORTED, "100 N", LoadType.POINT, pair_offset=_q("300 mm"))


def test_moment_load_dispatches_on_the_cantilever_member():
    # A 50 N*m couple at the tip: sigma = M*c/I = 150 MPa everywhere -> SF
    # 250/150 = 1.67, and the tip deflection M*L^2/2EI = 18.75 mm busts a 10 mm
    # limit — the couple bends the whole span, unlike an equal-wall-moment force.
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.CANTILEVER,
        load=_q("50 N*m"),
        load_type=LoadType.MOMENT,
        material="ASTM-A36",
        deflection_limit=_q("10 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.PASS
    assert "safety factor 1.67" in bending.detail
    deflection = next(e for e in card.entries if "deflection" in e.name)
    assert deflection.status is CheckStatus.FAIL
    assert "18.750 mm" in deflection.detail


def test_moment_load_dispatches_on_the_simply_supported_member():
    # The same couple on a simply-supported span: the end stress matches the
    # cantilever's 150 MPa, but the deflection M*L^2/(9*sqrt(3)*EI) = 2.406 mm
    # clears the same 10 mm limit the cantilever busts — distinct dispatch.
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.SIMPLY_SUPPORTED,
        load=_q("50 N*m"),
        load_type=LoadType.MOMENT,
        material="ASTM-A36",
        deflection_limit=_q("10 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    deflection = next(e for e in card.entries if "deflection" in e.name)
    assert deflection.status is CheckStatus.PASS
    assert "2.406 mm" in deflection.detail


def test_moment_load_dispatches_on_the_fixed_pinned_member():
    # The same couple at the prop of a propped cantilever: the wall carry-over
    # is M0/2 so the applied couple still governs (sigma 150 MPa, as on the
    # other supports), but delta_max = M*L^2/27EI = 1.389 mm — the stiffest of
    # the three encoded supports.
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.FIXED_PINNED,
        load=_q("50 N*m"),
        load_type=LoadType.MOMENT,
        material="ASTM-A36",
        deflection_limit=_q("10 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.PASS
    assert "safety factor 1.67" in bending.detail
    deflection = next(e for e in card.entries if "deflection" in e.name)
    assert deflection.status is CheckStatus.PASS
    assert "1.389 mm" in deflection.detail


def test_offset_moment_dispatches_on_the_cantilever_member():
    # The 50 N*m couple moved to mid-length: pure bending at 150 MPa from the
    # wall to the couple (same SF 1.67 as at the tip — stress does not drop
    # with position), but the tip deflection falls 18.75 -> M*a*(2L-a)/2EI =
    # 14.0625 mm, so the 15 mm limit flips from FAIL to PASS.
    common = {
        "name": "beam",
        "section": _section(),
        "length": _q("500 mm"),
        "support": Support.CANTILEVER,
        "load": _q("50 N*m"),
        "load_type": LoadType.MOMENT,
        "material": "ASTM-A36",
        "deflection_limit": _q("15 mm"),
    }
    at_tip = screen_beam_member(BeamMember(**common), required_safety_factor=1.5)
    mid = screen_beam_member(
        BeamMember(load_position=_q("250 mm"), **common), required_safety_factor=1.5
    )
    assert next(e for e in at_tip.entries if "deflection" in e.name).status is CheckStatus.FAIL
    mid_deflection = next(e for e in mid.entries if "deflection" in e.name)
    assert mid_deflection.status is CheckStatus.PASS
    assert "14.062 mm" in mid_deflection.detail
    # The strength entries agree exactly: pure bending at M0 either way.
    assert (
        next(e for e in mid.entries if "bending" in e.name).detail
        == next(e for e in at_tip.entries if "bending" in e.name).detail
    )


def test_offset_moment_dispatches_on_the_simply_supported_member():
    # A 50 N*m couple at the quarter point of a simply-supported span: the
    # moment peaks at M0*max(a,b)/L = 37500 N*mm just past the couple ->
    # sigma 112.5 MPa -> SF 250/112.5 = 2.22 (vs 1.67 with the couple at a
    # support — mid-span placement is the couple's mildest, not its worst).
    member = BeamMember(
        name="beam",
        section=_section(),
        length=_q("500 mm"),
        support=Support.SIMPLY_SUPPORTED,
        load=_q("50 N*m"),
        load_type=LoadType.MOMENT,
        material="ASTM-A36",
        load_position=_q("125 mm"),
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.PASS
    assert "safety factor 2.22" in bending.detail


def test_offset_moment_rejects_walled_supports():
    with pytest.raises(ValidationError, match="off-end couple is only encoded"):
        BeamMember(
            name="beam",
            section=_section(),
            length=_q("500 mm"),
            support=Support.FIXED_PINNED,
            load=_q("50 N*m"),
            load_type=LoadType.MOMENT,
            material="ASTM-A36",
            load_position=_q("250 mm"),
        )


def test_moment_member_rejects_a_force_and_the_fixed_fixed_support():
    # The load must be a couple, and only a support with an end free to receive
    # one is encoded — both ends of a fixed-fixed member are built-in walls,
    # which absorb an applied couple.
    with pytest.raises(ValidationError, match="moment load must be a"):
        _member(Support.CANTILEVER, LoadType.MOMENT, "100 N")
    with pytest.raises(ValidationError, match="moment load is only encoded"):
        _member(Support.FIXED_FIXED, LoadType.MOMENT, "50 N*m")


def _column(length: str, load: str = "5 kN") -> ColumnMember:
    return ColumnMember(
        name="col",
        section=_section(),  # r = 2.887 mm about the weak axis
        length=_q(length),
        end_condition=ColumnEnd.PINNED_PINNED,
        axial_load=_q(load),
        material="ASTM-A36",
    )


def test_slender_column_uses_the_euler_regime():
    # 500 mm pinned column, r = 2.887 -> lambda = 173 > lambda_1 (125.7) -> Euler;
    # sigma_cr ~ 65.8 MPa vs 25 MPa applied (5 kN / 200 mm^2) -> SF ~ 2.6 -> PASS.
    card = screen_column_member(_column("500 mm"), required_safety_factor=2.0)
    assert card.status is CheckStatus.PASS
    assert "AISC E3 elastic" in card.entries[0].name


def test_stubby_column_uses_the_johnson_regime():
    # 200 mm pinned column -> lambda = 69 < lambda_1 -> Johnson (inelastic).
    card = screen_column_member(_column("200 mm"), required_safety_factor=2.0)
    assert card.status is CheckStatus.PASS
    assert "AISC E3 inelastic" in card.entries[0].name


def test_column_screen_ignores_which_axis_was_declared():
    # A strong-axis declaration cannot inflate buckling capacity: the same
    # 20x10 bar declared either way around screens with the weak-axis r.
    common = {
        "name": "col",
        "length": _q("500 mm"),
        "end_condition": ColumnEnd.PINNED_PINNED,
        "axial_load": _q("5 kN"),
        "material": "ASTM-A36",
    }
    weak = screen_column_member(
        ColumnMember(
            section=CrossSection.rectangular(width=_q("20 mm"), height=_q("10 mm")), **common
        ),
        required_safety_factor=2.0,
    )
    strong = screen_column_member(
        ColumnMember(
            section=CrossSection.rectangular(width=_q("10 mm"), height=_q("20 mm")), **common
        ),
        required_safety_factor=2.0,
    )
    assert strong.entries[0].detail == weak.entries[0].detail
    assert "AISC E3 elastic" in strong.entries[0].name


def test_column_screen_falls_back_to_the_declared_axis_without_transverse_i():
    # A hand-built section records no transverse second moment, so the caller
    # still owns the weak-axis choice: a strong-axis raw section screens about
    # the declared axis (higher capacity than the builder's least-axis screen).
    raw = CrossSection(
        area=_q("200 mm**2"),
        second_moment=_q("6666.667 mm**4"),  # the 20x10 bar's STRONG axis
        extreme_fibre=_q("10 mm"),
    )
    card = screen_column_member(
        ColumnMember(
            name="col",
            section=raw,
            length=_q("500 mm"),
            end_condition=ColumnEnd.PINNED_PINNED,
            axial_load=_q("5 kN"),
            material="ASTM-A36",
        ),
        required_safety_factor=2.0,
    )
    guarded = screen_column_member(_column("500 mm"), required_safety_factor=2.0)
    assert card.entries[0].detail != guarded.entries[0].detail
    assert "AISC E3 inelastic" in card.entries[0].name  # strong-axis lambda = 86.6 < lambda_1


def test_a_zero_length_member_is_refused_by_the_field_the_document_wrote():
    """A column or beam-column 0 mm long used to build, and the screen then refused
    `effective_length`, a field no document writes. The refusal names `length`."""
    with pytest.raises(ValidationError, match=r"\blength must be greater than zero"):
        _column("0 mm")
    with pytest.raises(ValidationError, match=r"\blength must be greater than zero"):
        BeamColumnMember(
            name="bc",
            section=CrossSection.rectangular(width=_q("60 mm"), height=_q("100 mm")),
            length=_q("0 mm"),
            axial_load=_q("100 kN"),
            moment=_q("20 kN*m"),
            material="ASTM-A992",
        )


def test_overloaded_column_fails():
    # A large axial load drops the buckling safety factor below the requirement.
    card = screen_column_member(_column("500 mm", load="20 kN"), required_safety_factor=2.0)
    assert card.status is CheckStatus.FAIL


def test_member_carried_deflection_limit_is_applied():
    # A beam declaring its own deflection_limit is screened against it without a
    # max_deflection argument.
    member = BeamMember(
        name="joist",
        section=_section(),
        length=_q("500 mm"),
        support=Support.SIMPLY_SUPPORTED,
        load=_q("1 N/mm"),
        load_type=LoadType.DISTRIBUTED,
        material="ASTM-A36",
        deflection_limit=_q("1 mm"),  # the 2.44 mm deflection exceeds this
    )
    card = screen_beam_member(member, required_safety_factor=1.5)
    assert {e.name for e in card.entries} == {"joist bending", "joist deflection", "joist shear"}
    assert card.status is CheckStatus.FAIL


def test_screen_structure_rolls_up_beams_and_columns():
    beam = _member(Support.SIMPLY_SUPPORTED, LoadType.POINT, "100 N")
    column = _column("500 mm")
    card = screen_structure(
        [beam, column], required_safety_factor=2.0, required_basis=AllowableBasis.TYPICAL
    )
    # One card with entries from both members; both pass on A36 -> PASS.
    names = [e.name for e in card.entries]
    assert any("beam bending" == n for n in names)
    assert any("buckling" in n for n in names)
    assert card.status is CheckStatus.PASS


def test_screen_structure_refuses_a_member_it_does_not_screen():
    """The last branch of the dispatch used to be the shear plate rather than a refusal, so
    any member the chain did not recognise was screened *as* a shear plate.

    Nothing that ships today carries the fields `screen_shear_plate` reads, so what a caller
    saw was an AttributeError naming a missing `material` — a diagnosis pointing at the
    member's contents when the fault is its type. A member that did carry them would have
    been screened on the wrong limit states with nothing saying so. The annotation cannot
    catch it: `list[StructuralMember]` on a plain function is checked by nobody at run time.
    """
    from anvilate.packs.hydraulics import PumpDuty

    duty = PumpDuty(
        flow_rate=Quantity.parse("20 m**3/hour"),
        total_head=Quantity.parse("30 m"),
        fluid_density=Quantity.parse("998 kg/m**3"),
        efficiency=0.7,
        motor_rating=Quantity.parse("5 kW"),
        npsh_available=Quantity.parse("6 m"),
        npsh_required=Quantity.parse("3 m"),
    )
    with pytest.raises(TypeError, match="cannot screen a PumpDuty"):
        screen_structure([duty], required_safety_factor=2.0)


def test_screen_structure_fails_if_any_member_fails():
    beam = _member(Support.SIMPLY_SUPPORTED, LoadType.POINT, "100 N")
    overloaded_column = _column("500 mm", load="20 kN")
    card = screen_structure(
        [beam, overloaded_column], required_safety_factor=2.0, required_basis=AllowableBasis.TYPICAL
    )
    assert card.status is CheckStatus.FAIL


def _connection(
    load: str = "8 kN", tension: str | None = None, edge_distance: str | None = None
) -> BoltedConnection:
    return BoltedConnection(
        name="splice",
        bolt_diameter=_q("8 mm"),
        plate_thickness=_q("6 mm"),
        load=_q(load),
        bolt_material="AISI-4140",
        plate_material="ASTM-A36",
        tension=_q(tension) if tension else None,
        edge_distance=_q(edge_distance) if edge_distance else None,
    )


def test_bolted_connection_screens_shear_and_bearing():
    # M8 single shear, 8 kN, 6 mm A36 plate, 4140 bolt: shear 159 MPa vs 0.577*417
    # = 241 (SF 1.51) and bearing 167 MPa vs 250 (SF 1.5) -> both just pass at 1.5.
    card = screen_bolted_connection(
        _connection(), required_safety_factor=1.5, required_basis=AllowableBasis.TYPICAL
    )
    assert card.status is CheckStatus.PASS
    assert {e.name for e in card.entries} == {"splice bolt shear", "splice plate bearing"}


def test_overloaded_bolted_connection_fails():
    card = screen_bolted_connection(
        _connection(load="20 kN"), required_safety_factor=1.5, required_basis=AllowableBasis.TYPICAL
    )
    assert card.status is CheckStatus.FAIL


def test_bolted_connection_rejects_non_force_load():
    with pytest.raises(ValidationError, match="load must be a"):
        BoltedConnection(
            name="c",
            bolt_diameter=_q("8 mm"),
            plate_thickness=_q("6 mm"),
            load=_q("8 MPa"),
            bolt_material="AISI-4140",
            plate_material="ASTM-A36",
        )


def test_bolted_connection_tension_adds_tension_and_combined_checks():
    # 4 kN tension on the M8: sigma = 79.6 MPa (SF 5.24 vs 417) and the von Mises
    # combined sqrt(79.6^2 + 3*159.2^2) = 287 MPa (SF 1.45) -> all pass at 1.4.
    card = screen_bolted_connection(
        _connection(tension="4 kN"),
        required_safety_factor=1.4,
        required_basis=AllowableBasis.TYPICAL,
    )
    assert card.status is CheckStatus.PASS
    by_name = {e.name: e for e in card.entries}
    assert set(by_name) == {
        "splice bolt shear",
        "splice plate bearing",
        "splice bolt tension",
        "splice combined tension+shear",
    }
    assert by_name["splice bolt tension"].reference == "AISC 360-16 §J3.6"
    assert by_name["splice combined tension+shear"].reference == "AISC 360-16 §J3.7"


def test_bolted_connection_combined_interaction_governs():
    # At 1.5 every individual check passes (shear SF 1.51, bearing 1.50, tension
    # 5.24) but the combined tension+shear equivalent stress fails (SF 1.45) --
    # the interaction catches what the one-axis checks miss.
    card = screen_bolted_connection(
        _connection(tension="4 kN"),
        required_safety_factor=1.5,
        required_basis=AllowableBasis.TYPICAL,
    )
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert by_name["splice bolt shear"].passed
    assert by_name["splice bolt tension"].passed
    assert not by_name["splice combined tension+shear"].passed


def test_bolted_connection_without_tension_keeps_two_checks():
    card = screen_bolted_connection(
        _connection(), required_safety_factor=1.5, required_basis=AllowableBasis.TYPICAL
    )
    assert len(card.entries) == 2


def test_bolted_connection_rejects_bad_tension():
    with pytest.raises(ValidationError, match="tension must be a"):
        _connection(tension="4 MPa")
    with pytest.raises(ValidationError, match="tension must be non-negative"):
        _connection(tension="-4 kN")


def test_bolted_connection_edge_distance_adds_tearout_check():
    # 12 mm edge on the M8 in 6 mm A36: l_c = 12 - 4 = 8 mm, R_n = 1.2*8*6*400
    # = 23.0 kN (SF 2.88 at 8 kN) -> passes at 1.5 alongside shear and bearing.
    card = screen_bolted_connection(
        _connection(edge_distance="12 mm"),
        required_safety_factor=1.5,
        required_basis=AllowableBasis.TYPICAL,
    )
    assert card.status is CheckStatus.PASS
    by_name = {e.name: e for e in card.entries}
    assert set(by_name) == {"splice bolt shear", "splice plate bearing", "splice edge tear-out"}
    assert by_name["splice edge tear-out"].reference == "AISC 360-16 §J3.10"


def test_bolted_connection_tearout_governs_near_edge():
    # At 8 mm edge distance l_c = 4 mm, R_n = 1.2*4*6*400 = 11.5 kN (SF 1.44) --
    # tear-out fails at 1.5 while bolt shear (1.51) and bearing (1.50) still pass.
    card = screen_bolted_connection(
        _connection(edge_distance="8 mm"),
        required_safety_factor=1.5,
        required_basis=AllowableBasis.TYPICAL,
    )
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert by_name["splice bolt shear"].passed
    assert by_name["splice plate bearing"].passed
    assert not by_name["splice edge tear-out"].passed


def test_bolted_connection_tearout_capped_by_bearing_deformation():
    # A 30 mm edge gives 1.2*l_c*t*Fu = 74.9 kN, but the 2.4*d*t*Fu deformation
    # cap holds R_n at 46.1 kN (SF 5.76) -- uncapped the SF would be 9.36.
    card = screen_bolted_connection(
        _connection(edge_distance="30 mm"),
        required_safety_factor=6.0,
        required_basis=AllowableBasis.TYPICAL,
    )
    by_name = {e.name: e for e in card.entries}
    assert not by_name["splice edge tear-out"].passed
    card = screen_bolted_connection(
        _connection(edge_distance="30 mm"),
        required_safety_factor=5.7,
        required_basis=AllowableBasis.TYPICAL,
    )
    by_name = {e.name: e for e in card.entries}
    assert by_name["splice edge tear-out"].passed


def test_bolted_connection_rejects_bad_edge_distance():
    with pytest.raises(ValidationError, match="edge_distance must be a"):
        _connection(edge_distance="12 MPa")
    with pytest.raises(ValidationError, match="must exceed half the bolt"):
        _connection(edge_distance="3 mm")


def _weld(load: str = "20 kN") -> WeldedConnection:
    return WeldedConnection(
        name="fillet",
        leg_size=_q("6 mm"),
        weld_length=_q("100 mm"),
        load=_q(load),
        electrode_strength=_q("483 MPa"),  # E70 electrode
    )


def test_welded_connection_screens_throat_shear():
    # F=20 kN on a 6 mm x 100 mm E70 fillet: throat = 0.707*6*100 = 424 mm^2,
    #   tau = 20000/424 = 47.1 MPa vs allowable 0.6*483 = 290 -> SF 6.2 -> PASS.
    card = screen_welded_connection(_weld(), required_safety_factor=2.0)
    assert card.status is CheckStatus.PASS
    assert card.entries[0].name == "fillet weld shear"
    assert card.entries[0].reference == "AISC 360-16 §J2.4"
    # Pin the number, not just the verdict. The 0.6 of AISC 360-16 §J2.4 lives in a
    # private pack constant that nothing else guards -- inflating it to 0.9 (a 50%
    # rise in every fillet-weld allowable) left the whole suite green, because both
    # this verdict and the overload one below sit far from the 2.0 threshold.
    throat_mm2 = 0.707 * 6.0 * 100.0
    assert card.entries[0].safety_factor == pytest.approx(0.6 * 483.0 / (20_000.0 / throat_mm2))


def test_overloaded_weld_fails():
    card = screen_welded_connection(_weld(load="150 kN"), required_safety_factor=2.0)
    assert card.status is CheckStatus.FAIL
    assert card.entries[0].safety_factor == pytest.approx(
        0.6 * 483.0 / (150_000.0 / (0.707 * 6.0 * 100.0))
    )


def test_weld_rejects_non_pressure_electrode_strength():
    with pytest.raises(ValidationError, match="electrode_strength must be a"):
        WeldedConnection(
            name="w",
            leg_size=_q("6 mm"),
            weld_length=_q("100 mm"),
            load=_q("20 kN"),
            electrode_strength=_q("483 N"),
        )


def test_screen_structure_includes_welds():
    card = screen_structure(
        [_member(Support.SIMPLY_SUPPORTED, LoadType.POINT, "100 N"), _weld()],
        required_safety_factor=2.0,
    )
    assert any("weld shear" in e.name for e in card.entries)
    assert card.status is CheckStatus.PASS


def _base_plate(load: str = "200 kN") -> BasePlate:
    return BasePlate(
        name="col_base",
        width=_q("300 mm"),
        depth=_q("300 mm"),
        axial_load=_q(load),
        concrete_strength=_q("25 MPa"),
    )


def test_base_plate_screens_concrete_bearing():
    # 200 kN over a 300x300 plate: bearing = 200000/90000 = 2.22 MPa vs capacity
    #   0.85*25 = 21.25 MPa -> SF 9.6 -> PASS, citing AISC J8.
    card = screen_base_plate(_base_plate(), required_safety_factor=2.0)
    assert card.status is CheckStatus.PASS
    assert card.entries[0].name == "col_base concrete bearing"
    assert card.entries[0].reference == "AISC 360-16 §J8"
    # Bearing-only base plate: no plate-bending entry.
    assert len(card.entries) == 1


def test_base_plate_adds_plate_bending_when_details_given():
    # f_p = 2.22 MPa, cantilever 75 mm, thickness 20 mm:
    #   sigma = 3*f_p*l^2/t^2 = 3*2.22*75^2/20^2 = 93.7 MPa vs A36 250 -> SF 2.67.
    plate = BasePlate(
        name="col_base",
        width=_q("300 mm"),
        depth=_q("300 mm"),
        axial_load=_q("200 kN"),
        concrete_strength=_q("25 MPa"),
        plate_thickness=_q("20 mm"),
        cantilever=_q("75 mm"),
        plate_material="ASTM-A36",
    )
    card = screen_base_plate(plate, required_safety_factor=2.0)
    names = {e.name for e in card.entries}
    assert names == {"col_base concrete bearing", "col_base plate bending"}
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.reference == "AISC Design Guide 1"
    assert card.status is CheckStatus.PASS


def test_thin_base_plate_bending_hint_repairs_in_one_solve():
    # A 10 mm plate is too thin for bending: sigma = 3*2.22*75^2/10^2 = 374.8 MPa
    # vs A36 250 -> SF 0.667, failing the required 2.0. Bearing is unaffected.
    def _plate(thickness: str) -> BasePlate:
        return BasePlate(
            name="col_base",
            width=_q("300 mm"),
            depth=_q("300 mm"),
            axial_load=_q("200 kN"),
            concrete_strength=_q("25 MPa"),
            plate_thickness=_q(thickness),
            cantilever=_q("75 mm"),
            plate_material="ASTM-A36",
        )

    card = screen_base_plate(_plate("10 mm"), required_safety_factor=2.0)
    bending = next(e for e in card.entries if "bending" in e.name)
    assert bending.status is CheckStatus.FAIL
    hint = bending.repair_hint
    assert hint is not None
    assert hint.parameter == "plate_thickness"
    assert hint.direction is Direction.INCREASE
    # SF is quadratic in t, so the fix is t*sqrt(required/SF) = 10*sqrt(2/0.667).
    assert hint.corrective_value == pytest.approx(17.32, abs=0.05)
    # The concrete-bearing check, decoupled from thickness, carries no hint.
    bearing = next(e for e in card.entries if "concrete bearing" in e.name)
    assert bearing.repair_hint is None

    # Rebuild at the hint thickness: the bending check lands on the required margin AND
    # comes back green. The verdict is the assertion that matters and it was missing —
    # the exact solve t*sqrt(required/SF) landed at 1.9999999999999996 against a required
    # 2.0, so the plate this library named as the fix was itself a FAIL, under a test
    # that checked the safety factor to nine figures and never asked for the status.
    repaired = screen_base_plate(_plate(f"{hint.corrective_value} mm"), required_safety_factor=2.0)
    repaired_bending = next(e for e in repaired.entries if "bending" in e.name)
    assert repaired_bending.status is CheckStatus.PASS
    assert repaired_bending.safety_factor == pytest.approx(2.0, rel=1e-9)
    assert repaired_bending.repair_hint is None
    # And the exact solve, without the nudge `RepairHint.solved` applies, does not.
    exact = 10.0 * (2.0 / bending.safety_factor) ** 0.5
    assert exact < hint.corrective_value
    assert (
        next(
            e
            for e in screen_base_plate(_plate(f"{exact} mm"), required_safety_factor=2.0).entries
            if "bending" in e.name
        ).status
        is CheckStatus.FAIL
    )


def test_base_plate_bending_rejects_partial_plate_details():
    with pytest.raises(ValidationError, match="plate_thickness, cantilever, and"):
        BasePlate(
            name="b",
            width=_q("300 mm"),
            depth=_q("300 mm"),
            axial_load=_q("200 kN"),
            concrete_strength=_q("25 MPa"),
            plate_thickness=_q("20 mm"),  # cantilever + plate_material missing
        )


@pytest.mark.parametrize(("width", "depth"), [("300 mm", "240 mm"), ("240 mm", "300 mm")])
def test_a_base_plate_cantilever_runs_from_a_column_that_has_a_size(width, depth):
    """Design Guide 1's cantilevers run from the column face to the plate edge, so one at
    half the larger plan dimension describes a column of no size. A 500 mm cantilever on a
    300 x 240 mm plate screened as a bending FAIL with a hint to thicken the plate."""

    def plate(cantilever: str) -> BasePlate:
        return BasePlate(
            name="b",
            width=_q(width),
            depth=_q(depth),
            axial_load=_q("200 kN"),
            concrete_strength=_q("25 MPa"),
            plate_thickness=_q("25 mm"),
            cantilever=_q(cantilever),
            plate_material="ASTM-A36",
        )

    with pytest.raises(ValidationError, match=r"cantilever \(150 mm\) must be less than half"):
        plate("150 mm")
    with pytest.raises(ValidationError, match=r"larger plan dimension \(150 mm\)"):
        plate("500 mm")
    assert plate("149.9 mm").cantilever == _q("149.9 mm")


def test_overloaded_base_plate_fails():
    card = screen_base_plate(_base_plate(load="2500 kN"), required_safety_factor=2.0)
    assert card.status is CheckStatus.FAIL


def test_base_plate_rejects_non_pressure_concrete_strength():
    with pytest.raises(ValidationError, match="concrete_strength must be a"):
        BasePlate(
            name="b",
            width=_q("300 mm"),
            depth=_q("300 mm"),
            axial_load=_q("200 kN"),
            concrete_strength=_q("25 N"),
        )


def test_screen_structure_includes_base_plates():
    card = screen_structure(
        [_column("500 mm"), _base_plate()],
        required_safety_factor=2.0,
    )
    assert any("concrete bearing" in e.name for e in card.entries)
    assert card.status is CheckStatus.PASS


def _lug(load: str = "50 kN") -> LiftingLug:
    return LiftingLug(
        name="pad_eye",
        width=_q("80 mm"),
        hole_diameter=_q("25 mm"),
        thickness=_q("12 mm"),
        load=_q(load),
        material="ASTM-A36",
    )


def test_lifting_lug_screens_tension_and_bearing():
    # 50 kN through an 80 mm lug, 25 mm hole, 12 mm thick:
    #   net tension = 50000/((80-25)*12) = 75.8 MPa; bearing = 50000/(25*12) = 166.7
    #   MPa. Both pass vs A36 250 MPa (bearing governs at SF 1.5). Cites ASME BTH-1.
    card = screen_lifting_lug(_lug(), required_safety_factor=1.4)
    assert card.status is CheckStatus.PASS
    names = {e.name for e in card.entries}
    assert names == {"pad_eye net tension", "pad_eye pin bearing"}
    assert all(e.reference == "ASME BTH-1 §3-3" for e in card.entries)


def test_overloaded_lug_fails():
    card = screen_lifting_lug(_lug(load="200 kN"), required_safety_factor=1.4)
    assert card.status is CheckStatus.FAIL


def test_over_plated_lug_flags_over_margin_when_a_band_is_given():
    # A light 20 kN load on the standard 12 mm lug: bearing SF = 250/(20000/(25*12))
    # = 3.75, net tension SF = 250/(20000/((80-25)*12)) = 8.25 — both comfortably
    # over a 1.4-2.5 target band, so both flag OVER MARGIN (a pass, not a failure).
    card = screen_lifting_lug(
        _lug(load="20 kN"), required_safety_factor=1.4, target_safety_factor=2.5
    )
    assert card.status is CheckStatus.OVER_MARGIN
    assert card.passed  # over-plated is not blocking
    assert {e.name for e in card.over_margin()} == {
        "pad_eye net tension",
        "pad_eye pin bearing",
    }
    # Over-margin is opt-in: without a band, the same lug passes clean.
    plain = screen_lifting_lug(_lug(load="20 kN"), required_safety_factor=1.4)
    assert plain.status is CheckStatus.PASS
    assert plain.over_margin() == ()


def test_passing_lug_carries_no_repair_hints():
    card = screen_lifting_lug(_lug(), required_safety_factor=1.4)
    assert card.status is CheckStatus.PASS
    assert all(e.repair_hint is None for e in card.entries)
    assert card.repair_hints() == ()


def test_failing_lug_hint_thickness_repairs_the_check_in_one_solve():
    required = 1.4
    card = screen_lifting_lug(_lug(load="200 kN"), required_safety_factor=required)
    assert card.status is CheckStatus.FAIL

    # Every failing check names thickness as the lever, with a solved value.
    for entry in card.failures():
        hint = entry.repair_hint
        assert hint is not None
        assert hint.parameter == "thickness"
        assert hint.direction is Direction.INCREASE
        assert hint.corrective_value is not None

    # The governing (tightest) check drives the thickness: rebuild at that value
    # and every check lands at or above the required margin — the governing one
    # exactly on it (a single solve, no search). At the exact boundary the PASS
    # verdict is float-fragile, so assert the margin landed, not the ≥ flip.
    governing = card.governing()
    thickness = governing.repair_hint.corrective_value
    repaired = LiftingLug(
        name="pad_eye",
        width=_q("80 mm"),
        hole_diameter=_q("25 mm"),
        thickness=_q(f"{thickness} mm"),
        load=_q("200 kN"),
        material="ASTM-A36",
    )
    after = screen_lifting_lug(repaired, required_safety_factor=required)
    by_name = {e.name: e for e in after.entries}
    # The governing check lands on the required margin; the other clears it.
    assert by_name[governing.name].safety_factor == pytest.approx(required, rel=1e-9)
    assert all(e.safety_factor >= required * (1 - 1e-9) for e in after.entries)


def test_lug_rejects_hole_wider_than_lug():
    with pytest.raises(ValidationError, match="hole_diameter"):
        LiftingLug(
            name="l",
            width=_q("25 mm"),
            hole_diameter=_q("25 mm"),
            thickness=_q("12 mm"),
            load=_q("50 kN"),
            material="ASTM-A36",
        )


def test_screen_structure_includes_lugs():
    card = screen_structure(
        [_lug()], required_safety_factor=1.4, required_basis=AllowableBasis.TYPICAL
    )
    assert {e.name for e in card.entries} == {"pad_eye net tension", "pad_eye pin bearing"}
    assert card.status is CheckStatus.PASS


def _gusset(load: str = "200 kN") -> GussetPlate:
    return GussetPlate(
        name="brace_gusset",
        net_shear_area=_q("1500 mm**2"),
        net_tension_area=_q("500 mm**2"),
        load=_q(load),
        material="ASTM-A36",
    )


def test_gusset_block_shear_screen():
    # A36 Fu = 400 MPa: R_n = 0.6*400*1500 + 400*500 = 560 kN; vs 200 kN -> SF 2.8.
    card = screen_gusset_plate(_gusset(), required_safety_factor=2.0)
    assert card.status is CheckStatus.PASS
    assert card.entries[0].name == "brace_gusset block shear"
    assert card.entries[0].reference == "AISC 360-16 §J4.3"
    assert "2.80" in card.entries[0].detail


def test_overloaded_gusset_fails():
    card = screen_gusset_plate(_gusset(load="400 kN"), required_safety_factor=2.0)
    assert card.status is CheckStatus.FAIL


def test_gusset_rejects_non_area_inputs():
    with pytest.raises(ValidationError, match="net_shear_area must be an area"):
        GussetPlate(
            name="g",
            net_shear_area=_q("1500 mm"),  # a length, not an area
            net_tension_area=_q("500 mm**2"),
            load=_q("200 kN"),
            material="ASTM-A36",
        )


def test_screen_structure_includes_gussets():
    card = screen_structure(
        [_gusset()], required_safety_factor=2.0, required_basis=AllowableBasis.TYPICAL
    )
    assert any("block shear" in e.name for e in card.entries)
    assert card.status is CheckStatus.PASS


def _tension(load: str = "200 kN", shear_lag_factor: float = 1.0) -> TensionMember:
    return TensionMember(
        name="brace_tie",
        gross_area=_q("2000 mm**2"),
        net_area=_q("1500 mm**2"),
        load=_q(load),
        material="ASTM-A36",
        shear_lag_factor=shear_lag_factor,
    )


def test_tension_member_screens_both_limit_states():
    # A36 Fy=250, Fu=400. Gross: 200kN/2000mm2=100MPa -> SF 2.50 (§D2a).
    # Net (U=1): Ae=1500mm2, 200kN/1500=133.3MPa -> SF 3.00 (§D2b). Gross governs.
    card = screen_tension_member(_tension(), required_safety_factor=2.0)
    assert card.status is CheckStatus.PASS
    names = [e.name for e in card.entries]
    assert names == ["brace_tie gross yielding", "brace_tie net rupture"]
    assert all(e.reference == "AISC 360-16 §D2" for e in card.entries)
    assert "2.50" in card.entries[0].detail
    assert "3.00" in card.entries[1].detail


def test_tension_member_shear_lag_reduces_net_rupture():
    # U=0.8: Ae=1200mm2, 200kN/1200=166.7MPa -> SF 400/166.7=2.40, below gross 2.50.
    card = screen_tension_member(_tension(shear_lag_factor=0.8), required_safety_factor=1.5)
    assert card.status is CheckStatus.PASS
    assert "2.40" in card.entries[1].detail


def test_overloaded_tension_member_yields():
    # 500kN/2000mm2=250MPa = Fy -> gross-yield SF 1.0, fails required 2.0.
    card = screen_tension_member(_tension(load="500 kN"), required_safety_factor=2.0)
    assert card.status is CheckStatus.FAIL


def test_a_failing_weld_solves_the_leg_the_welder_lays_down():
    """The lever is the leg, not the length: the length is the joint the detailer was
    given, and a weld longer than its joint is not a repair."""
    from anvilate.packs.structural import WeldedConnection, screen_welded_connection

    def weld(leg: Quantity) -> WeldedConnection:
        return WeldedConnection(
            name="seat",
            leg_size=leg,
            weld_length=_q("250 mm"),
            load=_q("180 kN"),
            electrode_strength=_q("490 MPa"),
        )

    entry = screen_welded_connection(weld(_q("5 mm")), required_safety_factor=2.0).entries[0]
    assert entry.status is CheckStatus.FAIL
    hint = entry.repair_hint
    assert hint is not None
    assert (hint.parameter, hint.direction, hint.unit) == ("leg_size", Direction.INCREASE, "mm")
    # Throat shear is linear in the leg, so the leg scales with the shortfall.
    assert hint.corrective_value == pytest.approx(5.0 * 2.0 / entry.safety_factor, rel=1e-9)

    repaired = screen_welded_connection(
        weld(Quantity(magnitude=hint.corrective_value, unit="mm")), required_safety_factor=2.0
    ).entries[0]
    assert repaired.status is CheckStatus.PASS
    assert repaired.safety_factor == pytest.approx(2.0, rel=1e-9)
    assert repaired.repair_hint is None


def test_a_failing_gusset_solves_the_shear_area_at_the_bolt_gauge_given():
    """Block shear adds two areas, so neither is the lever on its own. The hint solves for
    the shear area holding the tension one, and the arithmetic is stated here rather than
    scaled: the two areas do not share a multiplier, so A_nv is NOT A_nv·required/computed.
    """
    from anvilate.packs.structural import GussetPlate, screen_gusset_plate

    def gusset(shear_area: Quantity) -> GussetPlate:
        return GussetPlate(
            name="gp",
            net_shear_area=shear_area,
            net_tension_area=_q("600 mm**2"),
            load=_q("500 kN"),
            material="ASTM-A36",
        )

    entry = screen_gusset_plate(gusset(_q("1200 mm**2")), required_safety_factor=2.0).entries[0]
    assert entry.status is CheckStatus.FAIL
    hint = entry.repair_hint
    assert hint.parameter == "net_shear_area"
    # A36 F_u = 400 MPa: (2.0*500e3/400 - 600)/0.6.
    assert hint.corrective_value == pytest.approx((2.0 * 500e3 / 400.0 - 600.0) / 0.6, rel=1e-9)
    # The naive scaling would be wrong, and by a lot — the tension term does not scale.
    assert hint.corrective_value != pytest.approx(1200.0 * 2.0 / entry.safety_factor, rel=1e-3)

    repaired = screen_gusset_plate(
        gusset(Quantity(magnitude=hint.corrective_value, unit="mm**2")), required_safety_factor=2.0
    ).entries[0]
    assert repaired.status is CheckStatus.PASS
    assert repaired.safety_factor == pytest.approx(2.0, rel=1e-9)
    assert repaired.repair_hint is None


def test_each_tension_limit_state_solves_its_own_area():
    """Two checks, two DIFFERENT levers. Gross yielding is on the gross section and net
    rupture through the holes, so a hint that named one area for both would tell a
    detailer to grow the wrong thing — a wrong answer, not a vague one."""
    card = screen_tension_member(
        _tension(load="500 kN", shear_lag_factor=0.85), required_safety_factor=2.0
    )
    assert card.status is CheckStatus.FAIL
    hints = {e.name: e.repair_hint for e in card.entries}
    assert hints["brace_tie gross yielding"].parameter == "gross_area"
    assert hints["brace_tie net rupture"].parameter == "net_area"
    assert all(h.direction is Direction.INCREASE for h in hints.values())
    assert all(h.unit == "mm**2" for h in hints.values())

    # Capacity is linear in the area, so the answer is A·required/computed.
    for entry in card.entries:
        area = 2000.0 if "gross" in entry.name else 1500.0
        assert entry.repair_hint.corrective_value == pytest.approx(
            area * 2.0 / entry.safety_factor, rel=1e-9
        )

    # Applied, both checks pass at the required margin, and the hints are gone.
    repaired = screen_tension_member(
        TensionMember(
            name="brace_tie",
            gross_area=Quantity(
                magnitude=hints["brace_tie gross yielding"].corrective_value, unit="mm**2"
            ),
            net_area=Quantity(
                magnitude=hints["brace_tie net rupture"].corrective_value, unit="mm**2"
            ),
            load=_q("500 kN"),
            material="ASTM-A36",
            shear_lag_factor=0.85,
        ),
        required_safety_factor=2.0,
    )
    assert repaired.status is CheckStatus.PASS
    for entry in repaired.entries:
        assert entry.safety_factor == pytest.approx(2.0, rel=1e-9)
        assert entry.repair_hint is None

    # A passing member is offered nothing.
    assert all(
        e.repair_hint is None
        for e in screen_tension_member(_tension(), required_safety_factor=2.0).entries
    )


def test_each_shear_plate_limit_state_solves_its_own_area():
    plate = ShearPlate(
        name="tab",
        gross_shear_area=_q("1200 mm**2"),
        net_shear_area=_q("900 mm**2"),
        load=_q("400 kN"),
        material="ASTM-A36",
    )
    card = screen_shear_plate(plate, required_safety_factor=1.5)
    assert card.status is CheckStatus.FAIL
    hints = {e.name: e.repair_hint for e in card.entries}
    assert hints["tab shear yielding"].parameter == "gross_shear_area"
    assert hints["tab shear rupture"].parameter == "net_shear_area"

    repaired = screen_shear_plate(
        plate.model_copy(
            update={
                "gross_shear_area": Quantity(
                    magnitude=hints["tab shear yielding"].corrective_value, unit="mm**2"
                ),
                "net_shear_area": Quantity(
                    magnitude=hints["tab shear rupture"].corrective_value, unit="mm**2"
                ),
            }
        ),
        required_safety_factor=1.5,
    )
    assert repaired.status is CheckStatus.PASS
    for entry in repaired.entries:
        assert entry.safety_factor == pytest.approx(1.5, rel=1e-9)
        assert entry.repair_hint is None


def test_tension_member_rejects_net_area_above_gross():
    with pytest.raises(ValidationError, match="cannot exceed gross_area"):
        TensionMember(
            name="t",
            gross_area=_q("1000 mm**2"),
            net_area=_q("1500 mm**2"),
            load=_q("100 kN"),
            material="ASTM-A36",
        )


def test_tension_member_rejects_out_of_range_shear_lag():
    with pytest.raises(ValidationError, match="shear_lag_factor must be in"):
        TensionMember(
            name="t",
            gross_area=_q("2000 mm**2"),
            net_area=_q("1500 mm**2"),
            load=_q("100 kN"),
            material="ASTM-A36",
            shear_lag_factor=1.5,
        )


def test_screen_structure_includes_tension_members():
    card = screen_structure(
        [_tension()], required_safety_factor=2.0, required_basis=AllowableBasis.TYPICAL
    )
    assert any("gross yielding" in e.name for e in card.entries)
    assert any("net rupture" in e.name for e in card.entries)
    assert card.status is CheckStatus.PASS


def _beam_column(axial: str = "200 kN", moment: str = "20 kN*m") -> BeamColumnMember:
    return BeamColumnMember(
        name="bc",
        section=CrossSection.rectangular(width=_q("60 mm"), height=_q("100 mm")),
        length=_q("2000 mm"),
        axial_load=_q(axial),
        moment=_q(moment),
        material="ASTM-A992",
        end_condition=ColumnEnd.PINNED_PINNED,
    )


def test_beam_column_interaction_low_axial_branch():
    # A992: E=200 GPa, Fy=345. Section 60x100 bends about its strong axis
    # (S=100000) but buckles about its weak one: r=60/sqrt(12)=17.32,
    # lambda=2000/17.32=115.5 -> F_e=148.0 MPa. F_y/F_e = 345/148.0 = 2.33 > 2.25, so
    # AISC E3 takes its elastic branch: F_cr = 0.877*148.0 = 129.8 MPa (the old
    # Euler/Johnson screen used the un-knocked-down 148.0 and ran 14% high here).
    # Pc=778.6 kN, Mc=Fy*S=34.5 kN*m. Pr/Pc=0.128 < 0.2 so H1.1(b):
    # ratio = 0.128/2 + 20/34.5 = 0.0642 + 0.5797 = 0.644 -> SF 1/ratio = 1.55.
    card = screen_beam_column(_beam_column(axial="100 kN"), required_safety_factor=1.5)
    assert card.status is CheckStatus.PASS
    by_name = {e.name: e for e in card.entries}
    assert by_name["bc interaction"].reference == "AISC 360-16 §H1.1"
    assert "1.55" in by_name["bc interaction"].detail
    # H1-1b halves the axial term and is only allowed to because Chapter E caps
    # P_r <= P_c on its own, so the card carries that check too — without it the card
    # reported exactly twice the buckling safety factor screen_column_member gives.
    assert by_name["bc axial capacity"].reference == "AISC 360-16 Ch. E"
    assert by_name["bc axial capacity"].safety_factor == pytest.approx(778.6 / 100.0, rel=0.02)


def test_beam_column_interaction_high_axial_branch_uses_8_9_form():
    # Pr=200 kN against the weak-axis Pc=778.6 kN -> Pr/Pc=0.257 >= 0.2 so
    # H1.1(a): ratio = 0.257 + (8/9)*0.5797 = 0.772 -> SF 1.30 (this member
    # screened well above 1.5 when the axial term trusted the declared strong axis —
    # the flip is the point of the least-radius screen).
    card = screen_beam_column(_beam_column(), required_safety_factor=1.5)
    assert card.status is CheckStatus.FAIL  # 1.35 < 1.5
    assert "1.30" in next(e for e in card.entries if e.name == "bc interaction").detail


def test_beam_column_flexural_term_keeps_the_declared_axis():
    # Swapping the declared bending axis (60x100 -> 100x60) leaves the axial
    # term alone (least r either way) but drops S from 100000 to 60000, so the
    # interaction worsens: ratio = 0.0642 + 20/20.7 = 1.0304 -> SF 0.97.
    member = BeamColumnMember(
        name="bc",
        section=CrossSection.rectangular(width=_q("100 mm"), height=_q("60 mm")),
        length=_q("2000 mm"),
        axial_load=_q("100 kN"),
        moment=_q("20 kN*m"),
        material="ASTM-A992",
        end_condition=ColumnEnd.PINNED_PINNED,
    )
    card = screen_beam_column(member, required_safety_factor=1.5)
    assert "0.97" in next(e for e in card.entries if e.name == "bc interaction").detail


def test_beam_column_rejects_non_moment():
    with pytest.raises(ValidationError, match="moment must be a"):
        BeamColumnMember(
            name="bc",
            section=CrossSection.rectangular(width=_q("60 mm"), height=_q("100 mm")),
            length=_q("2000 mm"),
            axial_load=_q("200 kN"),
            moment=_q("20 kN"),  # a force, not a moment
            material="ASTM-A992",
        )


def test_screen_structure_includes_beam_columns():
    card = screen_structure(
        [_beam_column(axial="100 kN")],
        required_safety_factor=1.5,
        required_basis=AllowableBasis.TYPICAL,
    )
    assert any("interaction" in e.name for e in card.entries)
    assert card.status is CheckStatus.PASS


def _bearing(support: str = "250000 mm**2", load: str = "800 kN") -> ConcreteBearing:
    return ConcreteBearing(
        name="pedestal",
        bearing_area=_q("40000 mm**2"),  # a 200x200 plate
        support_area=_q(support),
        concrete_strength=_q("25 MPa"),
        load=_q(load),
    )


def test_concrete_bearing_confinement_is_capped_at_two():
    # A2/A1 = 6.25 -> sqrt 2.5 capped at 2.0: Bn = 0.85*25*40000*2.0 = 1700 kN;
    # vs 800 kN -> SF 2.12 (ACI 318 §22.8.3).
    card = screen_concrete_bearing(_bearing(), required_safety_factor=2.0)
    assert card.status is CheckStatus.PASS
    assert card.entries[0].name == "pedestal concrete bearing"
    assert card.entries[0].reference == "ACI 318-19 §22.8.3"
    assert "2.12" in card.entries[0].detail


def test_screen_structure_carries_every_lever_its_members_offer():
    """The aggregator's card is where a whole-structure caller reads its repairs.

    `screen_structure` dispatches each member through the same registry a top-level element
    goes through and concatenates the entries, so its levers are its members' — which is
    why the inventory records ten rows against it. Nothing checked that they arrive: a
    member screen could stop hinting, or the aggregator could rebuild an entry and drop the
    hint, and every per-member test would still pass.
    """
    members = [
        ShearPlate(
            name="tab",
            gross_shear_area=_q("1200 mm**2"),
            net_shear_area=_q("900 mm**2"),
            load=_q("400 kN"),
            material="ASTM-A36",
        ),
        WeldedConnection(
            name="seat",
            leg_size=_q("5 mm"),
            weld_length=_q("250 mm"),
            load=_q("180 kN"),
            electrode_strength=_q("490 MPa"),
        ),
        ConcreteBearing(
            name="ped",
            bearing_area=_q("40000 mm**2"),
            support_area=_q("900000 mm**2"),
            concrete_strength=_q("25 MPa"),
            load=_q("6000 kN"),
        ),
        BoltedConnection(
            # 40 kN, not 90: past a tear-out shortfall of 2·d/l_c the §J3.10 bearing
            # cap governs and the lever is the thickness, so a heavier splice would
            # take `edge_distance` off the card for a reason that is not the dispatch.
            name="splice",
            bolt_diameter=_q("12 mm"),
            plate_thickness=_q("8 mm"),
            load=_q("40 kN"),
            bolt_material="ASTM-A36",
            plate_material="ASTM-A36",
            shear_planes=1,
            edge_distance=_q("20 mm"),
        ),
        TensionMember(
            name="brace",
            gross_area=_q("2000 mm**2"),
            net_area=_q("1500 mm**2"),
            load=_q("500 kN"),
            material="ASTM-A36",
        ),
        LiftingLug(
            name="lug",
            width=_q("120 mm"),
            hole_diameter=_q("40 mm"),
            thickness=_q("8 mm"),
            load=_q("120 kN"),
            material="ASTM-A36",
        ),
    ]
    card = screen_structure(members, required_safety_factor=1.5)
    hinted = {e.name: e.repair_hint for e in card.entries if e.repair_hint is not None}
    assert card.status is CheckStatus.FAIL
    # Every lever the inventory records against `screen_structure`, arriving through the
    # dispatch — which is a chain of isinstance branches, so a member type dropped from it
    # loses its hints silently.
    assert {h.parameter for h in hinted.values()} == {
        "gross_shear_area",
        "net_shear_area",
        "leg_size",
        "bearing_area",
        "bolt_diameter",
        "plate_thickness",
        "edge_distance",
        "gross_area",
        "net_area",
        "thickness",
    }

    # Every hint is the one the member's own screen would have given, unchanged.
    alone = {
        e.name: e.repair_hint
        for e in screen_shear_plate(members[0], required_safety_factor=1.5).entries
    }
    for name, hint in alone.items():
        assert hinted[name].corrective_value == pytest.approx(hint.corrective_value, rel=1e-12)
        assert hinted[name].provenance == hint.provenance


def test_an_overlong_column_is_told_to_brace_and_not_told_a_number():
    """A DIRECTION, and the reason is the §E3 curve's two branches.

    In the elastic branch the critical stress goes as 1/L² and the length that reaches the
    margin would be L·√(SF/required) exactly — but a length short enough to clear the check
    often lands in the INELASTIC branch, where F_cr = 0.658^(F_y/F_e)·F_y has no closed
    inverse. A value right only when the answer happens to stay on one side of the
    λ = 4.71√(E/F_y) transition is worse than a direction right everywhere.

    A direction is a claim about the whole domain, so it is swept rather than asserted:
    the margin falls monotonically with the unbraced length across BOTH branches, which
    the check's own name reports as it crosses.
    """
    from anvilate.scorecard import Direction

    section = CrossSection(
        area=_q("2500 mm**2"),
        second_moment=_q("2.1e6 mm**4"),
        section_modulus=_q("42000 mm**3"),
        extreme_fibre=_q("50 mm"),
    )

    def column(length: float) -> ColumnMember:
        return ColumnMember(
            name="col",
            section=section,
            length=Quantity(magnitude=length, unit="m"),
            axial_load=_q("60 kN"),
            material="ASTM-A36",
        )

    slender = screen_column_member(column(8.0), required_safety_factor=1.67).entries[0]
    assert slender.status is CheckStatus.FAIL
    hint = slender.repair_hint
    assert (hint.parameter, hint.direction) == ("length", Direction.DECREASE)
    assert hint.corrective_value is None, "the inelastic branch has no closed inverse"

    lengths = (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0)
    cards = [
        screen_column_member(column(x), required_safety_factor=1.67).entries[0] for x in lengths
    ]
    factors = [e.safety_factor for e in cards]
    assert factors == sorted(factors, reverse=True), "the direction is claimed over all of this"
    # The sweep really does cross the transition the docstring is about.
    regimes = {"inelastic" in e.name for e in cards}
    assert regimes == {True, False}

    # A braced column is offered nothing.
    assert (
        screen_column_member(column(3.0), required_safety_factor=1.67).entries[0].repair_hint
        is None
    )


def test_each_bolted_check_names_the_knob_that_is_its_own_and_not_the_bolt():
    """Three knobs that do not agree, and the bolt is the one that fights back.

    Bolt shear and bolt tension go as 1/d², so a bigger bolt is their answer. Plate bearing
    goes as 1/(d·t) and is answered with the PLATE, because the diameter is the standard's
    and the plate is the detailer's. Tear-out is the reason it matters: R_n is linear in the
    clear distance l_c = e − d/2, so **a bigger bolt makes tear-out worse** — and this test
    shows it doing exactly that.

    The load is the one that leaves the edge distance ABLE to reach the margin. §J3.10 takes
    the lesser of 1.2·l_c·t·F_u and the 2.4·d·t·F_u bearing-deformation cap, and the edge
    distance does not move the cap at all, so past a shortfall of 2·d/l_c the edge is no
    longer the knob. The second half of this test takes the connection there.
    """
    from anvilate.scorecard import Direction

    def splice(
        diameter: str = "12 mm",
        thickness: str = "8 mm",
        edge: str = "20 mm",
        load: str = "40 kN",
    ):
        return BoltedConnection(
            name="splice",
            bolt_diameter=_q(diameter),
            plate_thickness=_q(thickness),
            load=_q(load),
            bolt_material="ASTM-A36",
            plate_material="ASTM-A36",
            shear_planes=1,
            edge_distance=_q(edge),
        )

    card = screen_bolted_connection(splice(), required_safety_factor=2.0)
    hints = {e.name: e.repair_hint for e in card.entries}
    assert all(e.status is CheckStatus.FAIL for e in card.entries)
    assert hints["splice bolt shear"].parameter == "bolt_diameter"
    assert hints["splice plate bearing"].parameter == "plate_thickness"
    assert hints["splice edge tear-out"].parameter == "edge_distance"
    assert all(h.direction is Direction.INCREASE for h in hints.values())

    # THE BOLT FIGHTS THE EDGE. Taking only the shear answer clears shear and leaves
    # tear-out far worse than it was, because the clear distance is what shrank.
    bolt_only = screen_bolted_connection(
        splice(diameter=f"{hints['splice bolt shear'].corrective_value} mm"),
        required_safety_factor=2.0,
    )
    by_name = {e.name: e for e in bolt_only.entries}
    assert by_name["splice bolt shear"].safety_factor == pytest.approx(2.0, rel=1e-9)
    assert by_name["splice edge tear-out"].status is CheckStatus.FAIL
    assert (
        by_name["splice edge tear-out"].safety_factor
        < next(e for e in card.entries if e.name.endswith("tear-out")).safety_factor
    )

    # Each knob taken together clears the card.
    repaired = screen_bolted_connection(
        splice(
            diameter=f"{hints['splice bolt shear'].corrective_value} mm",
            thickness=f"{hints['splice plate bearing'].corrective_value} mm",
            edge=f"{hints['splice edge tear-out'].corrective_value} mm",
        ),
        required_safety_factor=2.0,
    )
    assert repaired.status is CheckStatus.PASS
    assert all(e.repair_hint is None for e in repaired.entries)

    # The tear-out answer moves the CLEAR distance by the shortfall, not the edge distance:
    # scaling e itself would leave the hole where it is and undershoot.
    tear = next(e for e in card.entries if e.name.endswith("tear-out"))
    clear = 20.0 - 12.0 / 2.0
    assert hints["splice edge tear-out"].corrective_value == pytest.approx(
        clear * 2.0 / tear.safety_factor + 6.0, rel=1e-9
    )
    assert hints["splice edge tear-out"].corrective_value != pytest.approx(
        20.0 * 2.0 / tear.safety_factor, rel=1e-3
    )

    # PAST THE CAP THE EDGE IS NOT THE KNOB. At 90 kN the tear-out shortfall is 3.35 and
    # 2·d/l_c is 1.71, so no edge distance reaches the margin: the lever is the thickness,
    # which both §J3.10 terms are linear in. Solving the edge anyway landed 2.56 of a
    # required 6 and a detailer who cut the plate to it would find the check still failing.
    capped = screen_bolted_connection(splice(load="90 kN"), required_safety_factor=6.0)
    deep = {e.name: e for e in capped.entries}["splice edge tear-out"]
    assert deep.status is CheckStatus.FAIL
    assert 6.0 / deep.safety_factor > 2.0 * 12.0 / clear
    assert deep.repair_hint.parameter == "plate_thickness"
    assert "bearing-deformation cap" in deep.repair_hint.provenance
    after = screen_bolted_connection(
        splice(load="90 kN", thickness=f"{deep.repair_hint.corrective_value} mm"),
        required_safety_factor=6.0,
    )
    assert {e.name: e for e in after.entries}[
        "splice edge tear-out"
    ].safety_factor == pytest.approx(6.0, rel=1e-9)


def test_the_bearing_lever_solves_in_whichever_confinement_branch_it_lands_in():
    """ACI 318 §22.8.3 has two branches and they solve differently.

    Below A₂/4 the √(A₂/A₁) confinement is capped at 2 and the capacity is LINEAR in the
    plate area; above it the confinement fades as the plate grows and the capacity goes as
    √A₁. Growing a small plate can carry it out of the capped branch, so "scale A₁ by the
    shortfall" is wrong under either formula on its own — and the answers differ by more
    than rounding.
    """
    from anvilate.scorecard import Direction

    def pedestal(area: float, load: str) -> ConcreteBearing:
        return ConcreteBearing(
            name="pedestal",
            bearing_area=Quantity(magnitude=area, unit="mm**2"),
            support_area=_q("900000 mm**2"),
            concrete_strength=_q("25 MPa"),
            load=_q(load),
        )

    # Capped: the demand needs 141,176 mm², which is still under A₂/4 = 225,000.
    capped = screen_concrete_bearing(pedestal(40000, "6000 kN"), required_safety_factor=1.0)
    hint = capped.entries[0].repair_hint
    assert capped.status is CheckStatus.FAIL
    assert (hint.parameter, hint.direction, hint.unit) == (
        "bearing_area",
        Direction.INCREASE,
        "mm**2",
    )
    assert hint.corrective_value < 900000 / 4, "this answer is in the capped branch"
    assert hint.corrective_value == pytest.approx(6000e3 / (0.85 * 25 * 2), rel=1e-9)

    # Uncapped: the demand needs 354,325 mm², past A₂/4, where the confinement has faded.
    uncapped = screen_concrete_bearing(pedestal(200000, "12000 kN"), required_safety_factor=1.0)
    far = uncapped.entries[0].repair_hint
    assert far.corrective_value > 900000 / 4, "this answer is in the uncapped branch"
    assert far.corrective_value == pytest.approx((12000e3 / (0.85 * 25)) ** 2 / 900000, rel=1e-9)
    # The capped formula would have named a plate 25% smaller, which does not carry it.
    naive = 12000e3 / (0.85 * 25 * 2)
    assert naive < far.corrective_value
    assert (
        screen_concrete_bearing(pedestal(naive, "12000 kN"), required_safety_factor=1.0).status
        is CheckStatus.FAIL
    )

    for area, load in ((40000.0, "6000 kN"), (200000.0, "12000 kN")):
        card = screen_concrete_bearing(pedestal(area, load), required_safety_factor=1.0)
        repaired = screen_concrete_bearing(
            pedestal(card.entries[0].repair_hint.corrective_value, load),
            required_safety_factor=1.0,
        )
        assert repaired.status is CheckStatus.PASS
        assert repaired.entries[0].safety_factor == pytest.approx(1.0, rel=1e-9)
        assert repaired.entries[0].repair_hint is None

    # AND THE LEVER RUNS OUT. A plate cannot be wider than its support, so the most this
    # footing can ever carry is 0.85·f′c·A₂ = 19,125 kN. Past that no plate reaches it, and
    # the check offers nothing rather than naming an area the model would refuse.
    hopeless = screen_concrete_bearing(pedestal(200000, "19500 kN"), required_safety_factor=1.0)
    assert hopeless.status is CheckStatus.FAIL
    assert hopeless.entries[0].repair_hint is None
    # A hair under the ceiling still gets an answer, so the silence is the ceiling and not
    # a rounding away from it.
    reachable = screen_concrete_bearing(pedestal(200000, "19000 kN"), required_safety_factor=1.0)
    assert reachable.entries[0].repair_hint is not None


def test_concrete_bearing_uses_partial_confinement():
    # A2 = 90000 (300x300): sqrt(2.25) = 1.5 (below the cap); Bn = 1275 kN;
    # vs 800 kN -> SF 1.59, below the 2.0 requirement -> FAIL.
    card = screen_concrete_bearing(_bearing(support="90000 mm**2"), required_safety_factor=2.0)
    assert card.status is CheckStatus.FAIL
    assert "1.59" in card.entries[0].detail


def test_concrete_bearing_rejects_support_below_bearing_area():
    with pytest.raises(ValidationError, match="cannot be smaller than the"):
        ConcreteBearing(
            name="p",
            bearing_area=_q("40000 mm**2"),
            support_area=_q("30000 mm**2"),  # smaller than the plate
            concrete_strength=_q("25 MPa"),
            load=_q("800 kN"),
        )


def test_screen_structure_includes_concrete_bearing():
    card = screen_structure(
        [_bearing()], required_safety_factor=2.0, required_basis=AllowableBasis.TYPICAL
    )
    assert any("concrete bearing" in e.name for e in card.entries)
    assert card.status is CheckStatus.PASS


def _shear_plate(load: str = "200 kN") -> ShearPlate:
    return ShearPlate(
        name="tab",
        gross_shear_area=_q("2000 mm**2"),
        net_shear_area=_q("1500 mm**2"),
        load=_q(load),
        material="ASTM-A36",
    )


def test_shear_plate_screens_yield_and_rupture():
    # A36 Fy=250, Fu=400. Yield 0.6*250*2000=300 kN -> SF 1.50 (§J4.2);
    # rupture 0.6*400*1500=360 kN -> SF 1.80. Yield governs.
    card = screen_shear_plate(_shear_plate(), required_safety_factor=1.5)
    assert card.status is CheckStatus.PASS
    assert [e.name for e in card.entries] == ["tab shear yielding", "tab shear rupture"]
    assert all(e.reference == "AISC 360-16 §J4.2" for e in card.entries)
    # Pin the computed factors directly. The substring check that used to stand here --
    # `"1.50" in card.entries[0].detail` -- only LOOKED like a pin: the detail reads "safety
    # factor 2.25 vs required minimum 1.50", so the match landed on the required minimum the
    # test itself passed in, and the computed factor was never read at all.
    assert card.entries[0].safety_factor == pytest.approx(1.50, rel=1e-12)
    assert card.entries[1].safety_factor == pytest.approx(1.80, rel=1e-12)


def test_overloaded_shear_plate_yields():
    # 210 kN isolates YIELDING, which is what this test is named for: yield SF 300/210 = 1.4286
    # fails while rupture SF 360/210 = 1.7143 still passes, so the card's FAIL can only come from
    # the yield path. At the previous 250 kN both checks failed (1.20 and 1.44), so an inflated
    # yield factor was carried to FAIL by rupture regardless and the yield path went unpinned.
    card = screen_shear_plate(_shear_plate(load="210 kN"), required_safety_factor=1.5)
    assert card.status is CheckStatus.FAIL
    assert card.entries[0].status is CheckStatus.FAIL
    assert card.entries[1].status is CheckStatus.PASS
    assert card.entries[0].safety_factor == pytest.approx(300.0 / 210.0, rel=1e-12)
    assert card.entries[1].safety_factor == pytest.approx(360.0 / 210.0, rel=1e-12)


def test_shear_plate_rejects_net_above_gross():
    with pytest.raises(ValidationError, match="cannot exceed the"):
        ShearPlate(
            name="t",
            gross_shear_area=_q("1000 mm**2"),
            net_shear_area=_q("1500 mm**2"),
            load=_q("200 kN"),
            material="ASTM-A36",
        )


def test_screen_structure_includes_shear_plates():
    card = screen_structure(
        [_shear_plate()], required_safety_factor=1.5, required_basis=AllowableBasis.TYPICAL
    )
    assert any("shear yielding" in e.name for e in card.entries)
    assert any("shear rupture" in e.name for e in card.entries)
    assert card.status is CheckStatus.PASS


def test_checks_cite_the_governing_aisc_clause():
    # The discipline pack cites the AISC 360-16 clause on each scorecard entry.
    beam = screen_beam_member(
        _member(Support.SIMPLY_SUPPORTED, LoadType.DISTRIBUTED, "1 N/mm"),
        required_safety_factor=1.5,
        max_deflection=_q("5 mm"),
    )
    refs = {e.name: e.reference for e in beam.entries}
    assert refs["beam bending"] == "AISC 360-16 Ch. F"
    assert refs["beam deflection"] == "AISC 360-16 §L3"

    column = screen_column_member(_column("500 mm"), required_safety_factor=2.0)
    assert column.entries[0].reference == "AISC 360-16 Ch. E"

    conn = screen_bolted_connection(
        _connection(), required_safety_factor=1.5, required_basis=AllowableBasis.TYPICAL
    )
    conn_refs = {e.name: e.reference for e in conn.entries}
    assert conn_refs["splice bolt shear"] == "AISC 360-16 §J3.6"
    assert conn_refs["splice plate bearing"] == "AISC 360-16 §J3.10"


def test_screen_structure_includes_connections():
    # A beam, a column, and a bolted connection all roll into one scorecard.
    card = screen_structure(
        [
            _member(Support.SIMPLY_SUPPORTED, LoadType.POINT, "100 N"),
            _column("500 mm"),
            _connection(),
        ],
        required_safety_factor=1.5,
        required_basis=AllowableBasis.TYPICAL,
    )
    names = [e.name for e in card.entries]
    assert any("bolt shear" in n for n in names)
    assert any("plate bearing" in n for n in names)
    assert card.status is CheckStatus.PASS


def test_column_rejects_non_force_axial_load():
    with pytest.raises(ValidationError, match="axial_load must be a"):
        ColumnMember(
            name="col",
            section=_section(),
            length=_q("500 mm"),
            axial_load=_q("5 MPa"),
            material="ASTM-A36",
        )


def _shear_safety_factor(member: BeamMember) -> float:
    card = screen_beam_member(member, required_safety_factor=1.5)
    (entry,) = [e for e in card.entries if e.name.endswith("shear")]
    return entry.safety_factor


def test_overhang_shear_sees_the_back_span_when_the_overhang_is_long() -> None:
    """The overhang shear entry never looked at the overhang length. Unconservative.

    The code took V = F at the inner support, which is the OVERHANG segment's shear. The
    back span carries a constant |R_A| = F*c/L, and that overtakes F once c > L. Nothing
    in the model constrains c against L, so a long overhang reported the short-overhang
    shear: at c = 4L the safety factor came out 4x the true one.
    """
    section = CrossSection.rectangular(width=_q("50 mm"), height=_q("100 mm"))
    common = {
        "section": section,
        "length": _q("1000 mm"),
        "support": Support.OVERHANG,
        "material": "ASTM-A36",
    }

    def tip_load(overhang: str) -> BeamMember:
        return BeamMember(
            name="ov",
            load_type=LoadType.POINT,
            load=_q("10 kN"),
            overhang_length=_q(overhang),
            **common,
        )

    # c < L: the overhang governs, and the answer is unchanged.
    short = _shear_safety_factor(tip_load("500 mm"))
    assert short == pytest.approx(48.083333333333336, rel=1e-9)
    # c = 2L and c = 4L: the back span governs at F*c/L, so the factor halves and quarters.
    assert _shear_safety_factor(tip_load("2000 mm")) == pytest.approx(short / 2.0, rel=1e-9)
    assert _shear_safety_factor(tip_load("4000 mm")) == pytest.approx(short / 4.0, rel=1e-9)
    # The seam is continuous: at c = L exactly the two expressions agree.
    assert _shear_safety_factor(tip_load("1000 mm")) == pytest.approx(short, rel=1e-9)

    def udl(overhang: str) -> BeamMember:
        return BeamMember(
            name="ov",
            load_type=LoadType.DISTRIBUTED,
            load=_q("10 N/mm"),
            overhang_length=_q(overhang),
            **common,
        )

    # For a UDL on the overhang the back-span shear is w*c^2/(2L), which overtakes w*c
    # only at c > 2L -- so the crossover sits at twice the point-load one.
    assert _shear_safety_factor(udl("1000 mm")) == pytest.approx(48.083333333333336, rel=1e-9)
    assert _shear_safety_factor(udl("2000 mm")) == pytest.approx(24.041666666666668, rel=1e-9)
    # w = 10 N/mm over c = 3000 mm against L = 1000: V = 10*3000^2/(2*1000) = 45 kN.
    assert _shear_safety_factor(udl("3000 mm")) == pytest.approx(10.685185185185187, rel=1e-9)


def test_column_screen_applies_the_effective_length_factor() -> None:
    """No screen test ever passed an end condition other than PINNED_PINNED (K = 1.0).

    Deleting the ``end_condition.factor() *`` from both column screens left the whole
    suite green, so the entire end-restraint model was unpinned. K enters the slenderness
    linearly and the Euler stress as K**2, so a cantilever column (FIXED_FREE, K = 2)
    would have had its capacity over-predicted fourfold -- a buckling-unsafe column
    reported as passing, in exactly the case the library exists to catch.
    """

    def screen(end_condition):
        card = screen_column_member(
            ColumnMember(
                name="col",
                section=CrossSection.rectangular(width=_q("20 mm"), height=_q("10 mm")),
                length=_q("500 mm"),
                end_condition=end_condition,
                axial_load=_q("5 kN"),
                material="ASTM-A36",
            ),
            required_safety_factor=2.0,
        )
        return card.entries[0]

    free = screen(ColumnEnd.FIXED_FREE)
    pinned = screen(ColumnEnd.PINNED_PINNED)
    # Both are in the Euler range, where sigma_cr goes as 1/(K*L)**2 -- so halving K from
    # 2.0 to 1.0 must multiply the safety factor by exactly 4.
    assert "AISC E3 elastic" in free.name and "AISC E3 elastic" in pinned.name
    assert pinned.safety_factor == pytest.approx(4.0 * free.safety_factor)
    # And the factor of 4 is the difference between failing and passing.
    assert free.status is CheckStatus.FAIL
    assert pinned.status is CheckStatus.PASS
    # A stiffer restraint is monotonically better.
    assert screen(ColumnEnd.FIXED_PINNED).safety_factor > pinned.safety_factor
    assert (
        screen(ColumnEnd.FIXED_FIXED).safety_factor > screen(ColumnEnd.FIXED_PINNED).safety_factor
    )


def test_beam_column_with_no_demand_is_not_evaluated_rather_than_an_infinite_pass() -> None:
    """The 20th site of the zero-demand idiom, and the last one still spelling it ``inf``.

    An interaction of zero means P_r = M_r = 0: the AISC H1.1 criterion had nothing to
    evaluate, not a member with infinite reserve. It is reachable from ordinary input —
    an unclassified load case leaves both at zero — and the ``inf`` spelling made it
    worse than a plain wrong pass: ``utilization`` for an infinite factor is 0.0, so the
    unevaluated check sorted *below every passing check* when ``governing()`` looked for
    the thing to point the reviewer at.
    """
    loaded = screen_beam_column(_beam_column(), required_safety_factor=1.5)
    assert all(e.safety_factor is not None for e in loaded.entries)

    card = screen_beam_column(
        _beam_column(axial="0 kN", moment="0 kN*m"), required_safety_factor=1.5
    )
    for entry in card.entries:
        assert entry.status is CheckStatus.NOT_EVALUATED
        assert entry.safety_factor is None
    assert not card.passed
    # A net tension is a demand, not the absence of one: §D2 and §H1.2 screen it.
    tension = screen_beam_column(
        _beam_column(axial="-200 kN", moment="0 kN*m"), required_safety_factor=1.5
    )
    assert all(e.safety_factor is not None for e in tension.entries)

    # A member with only a moment, or only an axial load, still has a demand to evaluate.
    assert (
        next(
            e
            for e in screen_beam_column(
                _beam_column(axial="0 kN", moment="20 kN*m"), required_safety_factor=1.5
            ).entries
            if e.name == "bc interaction"
        ).safety_factor
        is not None
    )


def test_a_non_positive_demand_is_not_evaluated_rather_than_an_infinite_pass() -> None:
    """Five structural screens returned float("inf") for a non-positive load, i.e. PASS.

    Every other pack in the library spells the same degenerate case ``else None``, which
    ``from_safety_factor`` reports as NOT_EVALUATED; these five were the only ``inf``.
    The effect is visible within a single card: on a sign flip, edge tear-out went from
    FAIL at 0.35 to an infinite PASS while its two neighbours kept failing.
    """

    def bolted(load: str):
        return screen_bolted_connection(
            BoltedConnection(
                name="bc",
                bolt_diameter=_q("16 mm"),
                plate_thickness=_q("10 mm"),
                load=_q(load),
                bolt_material="ASTM-A36",
                plate_material="ASTM-A36",
                edge_distance=_q("30 mm"),
            ),
            required_safety_factor=1.5,
        )

    tearout = {e.name: e for e in bolted("300 kN").entries}["bc edge tear-out"]
    assert tearout.status is CheckStatus.FAIL
    for degenerate in ("-300 kN", "0 kN"):
        entry = {e.name: e for e in bolted(degenerate).entries}["bc edge tear-out"]
        assert entry.status is CheckStatus.NOT_EVALUATED
        assert entry.safety_factor is None
        # And the card as a whole is never a clean pass on a demand that was not evaluated.
        assert not bolted(degenerate).passed


def test_the_lifting_lug_allowable_is_the_yield_not_the_ultimate():
    """Six lug tests, no numeric assertion between them.

    Swapping the lug's allowable from A36's 250 MPa yield to its 400 MPa ultimate — a 60%
    inflation of every lifting-lug capacity in the pack — left all 112 tests in this file
    green. The verdicts did not move because the margins are wide on both sides, and the
    repair round-trip asserts the *repaired* factor equals the requirement, which the
    one-solve inverse produces by construction for any allowable. This pins the number.
    """
    card = screen_lifting_lug(_lug(), required_safety_factor=1.4)
    by_name = {e.name: e for e in card.entries}
    # 50 kN / (25 mm x 12 mm) = 166.67 MPa bearing against A36's 250 MPa yield.
    assert by_name["pad_eye pin bearing"].safety_factor == pytest.approx(1.5, rel=1e-6)
    # 50 kN / ((80 - 25) mm x 12 mm) = 75.76 MPa net tension against the same 250 MPa.
    assert by_name["pad_eye net tension"].safety_factor == pytest.approx(3.3, rel=1e-6)
    # Against the 400 MPa ultimate both would read 1.6x higher, which is the mutation.
    assert by_name["pad_eye pin bearing"].safety_factor < 1.6 * 1.5


def test_the_base_plate_concrete_bearing_fraction_is_pinned():
    """0.85·f'c appeared in a comment and in no assertion.

    Doubling ``_CONCRETE_BEARING_FRACTION`` to 1.70 left all 112 tests here green — the
    overload case fails either way. The constant is used nowhere else in the pack, so
    nothing else guards it; this is the same gap a previous audit closed on the weld 0.6.
    """
    from anvilate.packs.structural import _CONCRETE_BEARING_FRACTION

    assert _CONCRETE_BEARING_FRACTION == pytest.approx(0.85)
    card = screen_base_plate(_base_plate(), required_safety_factor=2.0)
    bearing = next(e for e in card.entries if "bearing" in e.name)
    # 200 kN / (300 x 300) mm² = 2.222 MPa against 0.85 x 25 = 21.25 MPa allowable.
    assert bearing.safety_factor == pytest.approx(21.25 / 2.2222, rel=1e-4)


# --- the design-allowable gate ------------------------------------------------------------
#
# `require_basis` shipped one session earlier with **no consumers at all**: every pack read
# `record.yield_strength.quantity` directly, so a check citing a published clause consumed a
# *typical* (mean) strength silently. For AA-6061-T6 that is 276 MPa where the specification
# guarantees 240 — a 15% unconservative overstatement with a valid dimension and a clean
# PASS, which no unit check and no scorecard can see. 8 of the 17 bundled materials carry a
# typical basis.


def test_a_code_cited_check_refuses_a_typical_basis_strength():
    """A published clause is written on the strength the material is sold with, not the
    middle of its scatter."""
    member = TensionMember(
        name="tie",
        gross_area=_q("2000 mm**2"),
        net_area=_q("1800 mm**2"),
        load=_q("400 kN"),
        material="AA-6061-T6",
    )
    card = screen_tension_member(member, required_safety_factor=1.67)
    assert card.status is CheckStatus.NOT_EVALUATED
    # Every check the screen would have produced is still named — a consumer looking for
    # "gross yielding" must find it saying it could not run, not find nothing at all.
    assert {e.name for e in card.entries} == {"tie gross yielding", "tie net rupture"}
    for entry in card.entries:
        assert entry.status is CheckStatus.NOT_EVALUATED
        # And the refusal says what to do about it: which material, which property, what
        # basis it carries, and what was asked for.
        assert "AA-6061-T6" in entry.detail
        assert "typical" in entry.detail
        # The document's words, not the machine's: an enum value interpolated raw puts a
        # snake_case token in the detail a reviewer reads.
        assert "specification minimum" in entry.detail
        assert "specification_minimum" not in entry.detail


def test_a_specification_minimum_material_screens_as_before():
    """The gate is a gate, not a wall: 9 of the 17 bundled materials carry a basis good
    enough for a code-cited check, and nothing about them changed."""
    member = TensionMember(
        name="tie",
        gross_area=_q("2000 mm**2"),
        net_area=_q("1800 mm**2"),
        load=_q("400 kN"),
        material="ASTM-A36",
    )
    card = screen_tension_member(member, required_safety_factor=1.67)
    assert card.status is CheckStatus.FAIL
    yielding = next(e for e in card.entries if "gross yielding" in e.name)
    # 400 kN / 2000 mm^2 = 200 MPa against the A36 specified minimum of 250.
    assert yielding.safety_factor == pytest.approx(1.25, rel=1e-3)


def test_the_opt_in_screens_a_typical_strength_and_says_so_on_every_entry():
    """The escape hatch is a declaration, not a default. An opt-in that produced an ordinary
    PASS would reintroduce exactly the silence the gate removed, so the disclosure lands on
    every entry the screen produced — including the ones that passed."""
    member = TensionMember(
        name="tie",
        gross_area=_q("2000 mm**2"),
        net_area=_q("1800 mm**2"),
        load=_q("200 kN"),
        material="AA-6061-T6",
    )
    card = screen_tension_member(
        member, required_safety_factor=1.2, required_basis=AllowableBasis.TYPICAL
    )
    assert card.status is CheckStatus.PASS
    for entry in card.entries:
        assert "typical strength for AA-6061-T6" in entry.detail
        assert "which the caller declared" in entry.detail


def test_a_beam_s_shear_refuses_the_typical_strength_its_bending_refuses():
    """The shear entry read the record's own yield, so on the nine materials carrying only a
    typical value the bending entry refused and the shear entry on the same beam passed on
    the number it refused. Both now read the one gated allowable, and say so."""
    member = BeamMember(
        name="rafter",
        section=_section(),
        length=_q("1 m"),
        load=_q("1 kN"),
        load_type=LoadType.POINT,
        support=Support.SIMPLY_SUPPORTED,
        material="AA-6061-T6",
    )
    card = screen_beam_member(member, required_safety_factor=2.0)
    entries = {e.name: e for e in card.entries}
    assert entries["rafter bending"].status is CheckStatus.NOT_EVALUATED
    shear = entries["rafter shear"]
    assert shear.status is CheckStatus.NOT_EVALUATED
    assert "typical" in shear.detail and "AA-6061-T6" in shear.detail
    opted = screen_beam_member(
        member, required_safety_factor=2.0, required_basis=AllowableBasis.TYPICAL
    )
    for entry in opted.entries:
        if entry.name in ("rafter bending", "rafter shear"):
            assert entry.status is not CheckStatus.NOT_EVALUATED
            assert "typical strength for AA-6061-T6" in entry.detail


_RAW_STRENGTH = re.compile(r"\.\w*_strength\.quantity\b")


def _raw_strength_reads(source: str) -> list[str]:
    return [
        line.strip() for line in source.splitlines() if _RAW_STRENGTH.search(line.split("#", 1)[0])
    ]


def test_no_pack_reads_a_strength_past_the_design_allowable_gate():
    """A pack turns a material record into an allowable in one place, `design_allowable`,
    which refuses a typical value where a specification minimum is demanded. A read of
    `record.yield_strength.quantity` goes around it, and one did, in the beam's shear
    entry, added after the gate's own sweep."""
    from pathlib import Path

    packs = Path(__file__).resolve().parents[1] / "src" / "anvilate" / "packs"
    sources = sorted(p for p in packs.glob("*.py") if p.name != "_guarded.py")
    assert len(sources) >= 10, f"only {len(sources)} pack modules were read"
    found = {p.name: reads for p in sources if (reads := _raw_strength_reads(p.read_text()))}
    assert found == {}, found
    # The adversary: the line this gate was written for is caught, and prose is not.
    assert _raw_strength_reads('    y = record.yield_strength.quantity.to("MPa")')
    assert not _raw_strength_reads("    # read record.yield_strength.quantity directly")


@pytest.mark.parametrize(
    ("screen", "member_factory", "expected_names"),
    [
        (
            screen_column_member,
            lambda: ColumnMember(
                name="post",
                section=_section(),
                length=_q("1000 mm"),
                end_condition=ColumnEnd.PINNED_PINNED,
                axial_load=_q("5 kN"),
                material="AISI-4140",
            ),
            {"post buckling"},
        ),
        (
            screen_tension_member,
            lambda: TensionMember(
                name="tie",
                gross_area=_q("2000 mm**2"),
                net_area=_q("1800 mm**2"),
                load=_q("400 kN"),
                material="AISI-4140",
            ),
            {"tie gross yielding", "tie net rupture"},
        ),
    ],
)
def test_every_wired_screen_refuses_and_keeps_its_check_names(
    screen, member_factory, expected_names
):
    """A screen whose strength feeds a raw formula has no `allowable=None` to pass, so it
    returns a refusal card built from the names it would have produced. Losing the names
    would be its own kind of silence."""
    card = screen(member_factory(), required_safety_factor=1.5)
    assert card.status is CheckStatus.NOT_EVALUATED
    assert {e.name for e in card.entries} == expected_names
    assert all("AISI-4140" in e.detail for e in card.entries)


def _hollow_beam(section: str | CrossSection, material: str = "ASTM-A36") -> BeamMember:
    return BeamMember(
        name="rail",
        section=section,
        length=_q("3 m"),
        support=Support.SIMPLY_SUPPORTED,
        load=_q("1 kN"),
        load_type=LoadType.POINT,
        material=material,
    )


def _wall(member: BeamMember, required: float = 1.5):
    card = screen_beam_member(member, required_safety_factor=required)
    by_name = {entry.name: entry for entry in card.entries}
    return by_name.get("rail wall local buckling"), by_name["rail bending"]


def test_a_hollow_beam_is_held_to_what_its_wall_carries_and_not_to_yield_alone():
    """A thin wall buckles before the fibre yields, and the bending entry cannot see it.

    Each range of AISC 360 §F8 is solved by hand here from the material's own E and F_y:
    a stocky wall carries the plastic moment, and a slender one F_cr = 0.33·E/(D/t), which
    is below yield. The wall entry divides that by the same stress the bending entry does.
    """
    from anvilate.standards import default_materials_db

    steel = default_materials_db().get("ASTM-A36")
    modulus = steel.elastic_modulus.quantity.to("MPa").magnitude
    fy = steel.yield_strength.quantity.to("MPa").magnitude
    stocky, bending = _wall(_hollow_beam("TUBE 100x10"))
    assert 100 / 10 < 0.07 * modulus / fy
    # M_p / M_y of an annulus: Z/S = (D³ − d³)/6 over π(D⁴ − d⁴)/(32D).
    shape_factor = ((100**3 - 80**3) / 6) / (3.141592653589793 * (100**4 - 80**4) / (32 * 100))
    assert stocky.status is CheckStatus.PASS and stocky.reference == "AISC 360-16 Ch. F"
    assert stocky.safety_factor == pytest.approx(bending.safety_factor * shape_factor, rel=1e-9)
    slender, bending = _wall(_hollow_beam("TUBE 300x1"))
    assert 0.31 * modulus / fy < 300 < 0.45 * modulus / fy
    critical = 0.33 * modulus / 300
    assert critical < fy
    assert slender.safety_factor == pytest.approx(bending.safety_factor * critical / fy, rel=1e-9)
    # The bending entry alone passed this beam; the wall is what governs it.
    assert slender.safety_factor < bending.safety_factor
    one_passes = screen_beam_member(
        _hollow_beam("TUBE 300x1"),
        required_safety_factor=(slender.safety_factor + bending.safety_factor) / 2,
    )
    statuses = {entry.name: entry.status for entry in one_passes.entries}
    assert statuses["rail bending"] is CheckStatus.PASS
    assert statuses["rail wall local buckling"] is CheckStatus.FAIL
    assert one_passes.status is CheckStatus.FAIL


def test_a_wall_past_what_the_clause_covers_is_not_evaluated_and_never_a_pass():
    past, bending = _wall(_hollow_beam("TUBE 400x1"))
    assert bending.status is CheckStatus.PASS
    assert past.status is CheckStatus.NOT_EVALUATED
    assert "D/t = 400.0 exceeds the §F8 applicability limit" in past.detail
    slender_flange, bending = _wall(_hollow_beam("BOX 300x150x2"))
    assert bending.status is CheckStatus.PASS
    assert slender_flange.status is CheckStatus.NOT_EVALUATED
    assert "slender flange (b/t = 148.0" in slender_flange.detail
    assert slender_flange.reference == "AISC 360-16 §F7"
    card = screen_beam_member(_hollow_beam("TUBE 400x1"), required_safety_factor=1.5)
    assert card.status is not CheckStatus.PASS
    # A material whose yield the screen refuses leaves the wall unscreened for that reason.
    refused, _ = _wall(_hollow_beam("TUBE 100x10", material="AISI-4140"))
    assert refused.status is CheckStatus.NOT_EVALUATED and "AISI-4140" in refused.detail


def test_a_box_beam_reads_its_flats_about_the_axis_it_bends_on():
    """`BOX 100x150x8` bends about its breadth: Z = (b·h² − b_i·h_i²)/4, flats inside the walls."""
    stocky, bending = _wall(_hollow_beam("BOX 100x150x8"))
    plastic = (100 * 150**2 - 84 * 134**2) / 4
    elastic = (100 * 150**3 - 84 * 134**3) / 12 / 75
    assert stocky.status is CheckStatus.PASS
    assert stocky.safety_factor == pytest.approx(
        bending.safety_factor * plastic / elastic, rel=1e-9
    )
    built = CrossSection.hollow_rectangular(
        width=_q("100 mm"), height=_q("150 mm"), wall_thickness=_q("8 mm")
    )
    assert _wall(_hollow_beam(built))[0].safety_factor == stocky.safety_factor


def test_only_a_section_that_records_a_wall_gets_a_wall_entry():
    for solid in ("IPE 200", "FLAT 50x100", _section()):
        assert _wall(_hollow_beam(solid))[0] is None
    declared = CrossSection(
        area=_q("2827 mm**2"), second_moment=_q("2.9e6 mm**4"), extreme_fibre=_q("50 mm")
    )
    assert _wall(_hollow_beam(declared))[0] is None


def test_a_section_stating_a_wall_is_held_to_being_that_tube_or_box():
    """Otherwise it could be screened for buckling as one tube and for stress as another."""
    tube = CrossSection.hollow_circular(outer_diameter=_q("60 mm"), inner_diameter=_q("52 mm"))
    assert tube.outside == (_q("60 mm"),) and tube.wall_thickness == _q("4 mm")
    box = CrossSection.hollow_rectangular(
        width=_q("4 in"), height=_q("2 in"), wall_thickness=_q("0.25 in")
    )
    assert [size.to("in").magnitude for size in box.outside] == pytest.approx([4.0, 2.0])
    for section in (tube, box):
        assert CrossSection.model_validate_json(section.model_dump_json()) == section
    stated = tube.model_dump()
    for change, reason in (
        ({"area": {"magnitude": 900.0, "unit": "mm**2"}}, "area is 900 and the tube"),
        ({"second_moment": {"magnitude": 3.0e5, "unit": "mm**4"}}, "second_moment is 300000"),
        ({"extreme_fibre": {"magnitude": 25.0, "unit": "mm"}}, "extreme_fibre is 25"),
        ({"wall_thickness": None}, "both outside and wall_thickness, or neither"),
        ({"outside": None}, "both outside and wall_thickness, or neither"),
        ({"outside": ()}, "got 0 lengths"),
        ({"wall_thickness": {"magnitude": 30.0, "unit": "mm"}}, "below half the smaller"),
        ({"wall_thickness": {"magnitude": 0.0, "unit": "mm"}}, "wall_thickness must be positive"),
    ):
        with pytest.raises(ValueError, match=reason):
            CrossSection.model_validate({**stated, **change})
    wrong_shape = {**box.model_dump(), "outside": [box.outside[0].model_dump()]}
    with pytest.raises(ValueError, match="and the tube that outside and wall_thickness describe"):
        CrossSection.model_validate(wrong_shape)


def _hollow_column(section: str, material: str = "ASTM-A992") -> ColumnMember:
    return ColumnMember(
        name="post",
        section=section,
        length=_q("2 m"),
        end_condition=ColumnEnd.PINNED_PINNED,
        axial_load=_q("10 kN"),
        material=material,
    )


def test_a_hollow_columns_wall_is_classified_against_the_figures_the_manual_prints():
    """At F_y = 50 ksi and E = 29,000 ksi a round wall is slender past D/t = 63.8 and a box
    wall past b/t = 33.7. A992 is that steel, so the limits are read back off the entries."""
    from anvilate.standards import default_materials_db

    steel = default_materials_db().get("ASTM-A992")
    assert steel.yield_strength.quantity.to("ksi").magnitude == pytest.approx(50.0, rel=2e-3)
    assert steel.elastic_modulus.quantity.to("ksi").magnitude == pytest.approx(29000, rel=2e-3)

    def wall(section: str):
        card = screen_column_member(_hollow_column(section), required_safety_factor=1.5)
        (entry,) = [e for e in card.entries if e.name == "post wall slenderness"]
        return entry, card

    round_within, card = wall("TUBE 126x2")
    assert round_within.status is CheckStatus.PASS and card.status is CheckStatus.PASS
    assert round_within.derivation.result.value == pytest.approx(63.8, abs=0.1)
    assert "D/t = 63.0 against 0.11·E/F_y = 63.8" in round_within.detail
    round_past, card = wall("TUBE 130x2")
    assert round_past.status is CheckStatus.NOT_EVALUATED
    assert card.status is CheckStatus.NOT_EVALUATED
    assert "D/t = 65.0" in round_past.detail and "slender element" in round_past.detail
    assert [need.declaration for need in round_past.needs] == ["section.wall_thickness"]
    # A box is read on the flat of its wider wall, whichever way round it is named.
    for within, past in (("BOX 70x40x2", "BOX 72x40x2"), ("BOX 40x70x2", "BOX 40x72x2")):
        entry, _card = wall(within)
        assert entry.status is CheckStatus.PASS
        assert entry.derivation.result.value == pytest.approx(33.7, abs=0.05)
        assert "= 33.0 against" in entry.detail
        assert wall(past)[0].status is CheckStatus.NOT_EVALUATED
    # The buckling entry alone passed every one of them.
    for section in ("TUBE 130x2", "BOX 72x40x2"):
        card = screen_column_member(_hollow_column(section), required_safety_factor=1.5)
        assert card.entries[0].status is CheckStatus.PASS


def test_only_a_hollow_compression_member_gets_a_wall_slenderness_entry():
    for solid in ("IPE 200", "FLAT 50x100"):
        card = screen_column_member(_hollow_column(solid), required_safety_factor=1.5)
        assert not [e for e in card.entries if "wall" in e.name]

    def leg(section: str, axial: str):
        return BeamColumnMember(
            name="leg",
            section=section,
            length=_q("2 m"),
            end_condition=ColumnEnd.PINNED_PINNED,
            axial_load=_q(axial),
            moment=_q("0.2 kN*m"),
            material="ASTM-A992",
        )

    for axial in ("10 kN", "-10 kN"):
        names = {
            section: {
                e.name: e.status
                for e in screen_beam_column(leg(section, axial), required_safety_factor=1.5).entries
            }
            for section in ("TUBE 126x2", "TUBE 130x2", "IPE 200")
        }
        assert names["TUBE 126x2"]["leg wall slenderness"] is CheckStatus.PASS
        assert names["TUBE 130x2"]["leg wall slenderness"] is CheckStatus.NOT_EVALUATED
        assert "leg wall slenderness" not in names["IPE 200"]


def test_the_bolt_shear_hint_names_the_thread_the_standard_lists() -> None:
    """26.4 mm is not a bolt anyone buys.

    The solved value stays the hint's value -- it is the least diameter that clears -- and
    the next coarse thread in the bundled ISO 261 table is reported beside it. Only when the
    DECLARED diameter is a listed size: that is how the screen knows which catalogue the
    caller is in, and this check carries an AISC clause, so a connection detailed in inches
    must not be answered with an M-size.
    """
    from anvilate.packs.structural import _next_coarse_thread
    from anvilate.standards import default_thread_table

    sizes = {float(s[1:]): s for s in default_thread_table().sizes() if "x" not in s}

    def splice(diameter: str = "12 mm", **extra):
        return BoltedConnection(
            name="splice",
            bolt_diameter=_q(diameter),
            plate_thickness=_q("8 mm"),
            load=_q("40 kN"),
            bolt_material="ASTM-A36",
            plate_material="ASTM-A36",
            shear_planes=1,
            edge_distance=_q("20 mm"),
            **extra,
        )

    card = screen_bolted_connection(splice(), required_safety_factor=2.0)
    shear = {e.name: e for e in card.entries}["splice bolt shear"]
    hint = shear.repair_hint
    assert hint is not None and hint.corrective_value is not None
    named = hint.provenance.split("; ISO 261 lists ")[1].removesuffix(" next")
    assert named in sizes.values()
    diameter = float(named[1:])
    assert diameter >= hint.corrective_value
    # And the least listed one: naming a coarser thread than the check needs is naming a
    # value that is not the one to act on.
    assert not [d for d in sizes if hint.corrective_value <= d < diameter]

    # An inch bolt gets no clause: no inch thread table is bundled, and 12.7 mm is a
    # half-inch bolt that happens to be declared in millimetres.
    inch = screen_bolted_connection(splice(diameter="0.5 in"), required_safety_factor=2.0)
    assert (
        "ISO 261"
        not in {e.name: e for e in inch.entries}["splice bolt shear"].repair_hint.provenance
    )

    # And the tension check gets none either. Both checks model the bolt as a plain bar of
    # the declared diameter, which is right for a shear plane through the shank; an M12's
    # thread stress area is 84.3 mm² against a 12 mm bar's 113 mm², so a reader who bought
    # the thread and re-declared its nominal diameter here would be 34% optimistic.
    pulled = screen_bolted_connection(splice(tension=_q("30 kN")), required_safety_factor=2.0)
    by_name = {e.name: e for e in pulled.entries}
    assert by_name["splice bolt tension"].repair_hint.parameter == "bolt_diameter"
    assert "ISO 261" not in by_name["splice bolt tension"].repair_hint.provenance
    assert "ISO 261" in by_name["splice bolt shear"].repair_hint.provenance

    # The table ends at M30, and a solve past it drops the clause rather than naming the
    # last row: a connection needing 40 mm is not repaired by an M30.
    assert _next_coarse_thread(29.0, _q("24 mm")) == "; ISO 261 lists M30 next"
    assert _next_coarse_thread(40.0, _q("24 mm")) == ""

    # The clause reads coarse threads only, and today that cannot be observed: every fine
    # size in the bundled table shares a diameter with a coarse one, and a tie breaks on the
    # designation, where "M27" sorts before "M27x2". So the premise is pinned instead. Add a
    # fine-only diameter -- M18x1.5, say, where the coarse table jumps 16 to 20 -- and a
    # caller who declared a coarse bolt would be answered with a fine thread, which is a
    # different product; this failing is the signal to gate the filter directly.
    fine_only = {
        float(size[1:].split("x")[0]) for size in default_thread_table().sizes() if "x" in size
    } - {float(size[1:]) for size in default_thread_table().sizes() if "x" not in size}
    assert not fine_only, (
        f"{sorted(fine_only)} mm are fine-only diameters now, so the coarse filter in "
        "`_next_coarse_thread` has become observable and needs a gate of its own"
    )
