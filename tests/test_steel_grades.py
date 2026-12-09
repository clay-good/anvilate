"""EN 1993-1-1 Table 3.1 steel grades: nominal strength by grade and thickness."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from anvilate.standards.steel_grades import (
    SteelGrade,
    SteelGradeTable,
    StrengthBand,
    UnknownSteelGradeError,
    canonical_grade,
    default_steel_grade_table,
)
from anvilate.units import Quantity

Q = Quantity.parse

# EN 1993-1-1 Table 3.1, as eurocodeapplied.com reproduces it (read 2026-12-01): for each
# grade, the (f_y, f_u) in MPa at t ≤ 40 mm and at 40 < t ≤ 80 mm.
_TABLE_3_1 = {
    "S235": ((235, 360), (215, 360)),
    "S275": ((275, 430), (255, 410)),
    "S355": ((355, 490), (335, 470)),
    "S450": ((440, 550), (410, 550)),
    "S275 N": ((275, 390), (255, 370)),
    "S355 N": ((355, 490), (335, 470)),
    "S420 N": ((420, 520), (390, 520)),
    "S460 N": ((460, 540), (430, 540)),
    "S275 M": ((275, 370), (255, 360)),
    "S355 M": ((355, 470), (335, 450)),
    "S420 M": ((420, 520), (390, 500)),
    "S460 M": ((460, 540), (430, 530)),
}


def _mpa(q) -> float:
    return q.to("MPa").magnitude


def test_every_grade_gives_table_3_1s_strengths_at_both_thicknesses():
    table = default_steel_grade_table()
    assert set(table.designations()) == set(_TABLE_3_1)
    for designation, ((fy40, fu40), (fy80, fu80)) in _TABLE_3_1.items():
        grade = table.get(designation)
        fy, fu = grade.strength(Q("20 mm"))  # inside the first band
        assert (_mpa(fy), _mpa(fu)) == (fy40, fu40), designation
        fy, fu = grade.strength(Q("40 mm"))  # on the first band's boundary
        assert (_mpa(fy), _mpa(fu)) == (fy40, fu40), designation
        fy, fu = grade.strength(Q("60 mm"))  # inside the second band
        assert (_mpa(fy), _mpa(fu)) == (fy80, fu80), designation
        fy, fu = grade.strength(Q("80 mm"))  # on the second band's boundary
        assert (_mpa(fy), _mpa(fu)) == (fy80, fu80), designation


def test_the_yield_strength_falls_with_thickness():
    """The whole reason to record by band: a thick element yields lower."""
    table = default_steel_grade_table()
    for designation in table.designations():
        grade = table.get(designation)
        thin = _mpa(grade.strength(Q("20 mm"))[0])
        thick = _mpa(grade.strength(Q("60 mm"))[0])
        assert thick <= thin, designation
    # S355 specifically: 355 thin, 335 thick.
    s355 = table.get("S355")
    assert _mpa(s355.strength(Q("20 mm"))[0]) == 355
    assert _mpa(s355.strength(Q("60 mm"))[0]) == 335


@pytest.mark.parametrize(
    ("written", "canonical"),
    [
        ("S355", "S355"),
        ("s355", "S355"),
        ("  S 355 ", "S355"),
        ("S355 N", "S355 N"),
        ("s355nl", "S355 N"),
        ("S460 ML", "S460 M"),
        ("S460M", "S460 M"),
    ],
)
def test_a_grade_resolves_however_it_is_written(written, canonical):
    assert canonical_grade(written) == canonical
    assert default_steel_grade_table().get(written).designation == canonical


def test_a_thickness_beyond_the_table_is_refused_not_guessed():
    grade = default_steel_grade_table().get("S355")
    with pytest.raises(ValueError, match="directly for a thicker element") as refused:
        grade.strength(Q("100 mm"))
    assert "80" in str(refused.value)
    with pytest.raises(ValueError, match="mm must be positive"):
        grade.strength(Q("0 mm"))


def test_a_grade_the_table_does_not_hold_is_refused_with_a_suggestion():
    with pytest.raises(UnknownSteelGradeError) as refused:
        default_steel_grade_table().get("S356")
    assert "did you mean" in str(refused.value) and "S355" in str(refused.value)
    assert canonical_grade("HEB 300") is None
    assert canonical_grade("355") is None


def _band(t: float, fy: float, fu: float) -> StrengthBand:
    return StrengthBand(
        max_thickness=Q(f"{t} mm"),
        yield_strength=Q(f"{fy} MPa"),
        ultimate_strength=Q(f"{fu} MPa"),
    )


def test_a_band_whose_ultimate_is_below_its_yield_is_refused():
    """A steel does not rupture before it yields; a band that says so is a typo, not a steel."""
    _band(40, 355, 490)  # fine
    with pytest.raises(ValidationError, match="MPa is below yield_strength"):
        _band(40, 500, 360)
    with pytest.raises(ValidationError, match="max_thickness must be a"):
        _band(0, 355, 490)  # a non-positive thickness
    with pytest.raises(ValidationError, match="yield_strength must be a"):
        _band(40, -355, 490)


def test_bands_out_of_thickness_order_are_refused():
    """`strength()` returns the first band a thickness falls in, so an unordered list would hand
    back the wrong f_y silently. The model refuses it instead of answering wrongly."""
    SteelGrade(
        designation="S355", standard="EN 10025-2", bands=(_band(40, 355, 490), _band(80, 335, 470))
    )
    with pytest.raises(ValidationError, match="bands must be in strictly increasing"):  # reversed
        SteelGrade(
            designation="S355",
            standard="EN 10025-2",
            bands=(_band(80, 335, 470), _band(40, 355, 490)),
        )
    with pytest.raises(
        ValidationError, match="bands must be in strictly increasing"
    ):  # duplicate boundary
        SteelGrade(
            designation="S355",
            standard="EN 10025-2",
            bands=(_band(40, 355, 490), _band(40, 335, 470)),
        )
    with pytest.raises(ValidationError, match="For further information visit https"):  # no bands
        SteelGrade(designation="S355", standard="EN 10025-2", bands=())


def test_the_table_carries_its_source_and_version():
    table = default_steel_grade_table()
    note = table.source_note()
    assert note is not None
    assert "EN 1993-1-1:2005 Table 3.1" in note
    assert f"v{table.version}" in note and table.retrieved in note
    assert SteelGradeTable({}).source_note() is None


def test_the_grade_renderings_show_every_distinguishing_field():
    """A `__str__` nobody reads can drop the field telling two grades apart and stay green.

    Every field of each model has to appear in its rendering, and the fields checked are the
    models' own `model_fields`, so adding a field fails this test until the renderer and this
    list are updated together. (The renderings sweep in tests/test_renderings.py detects only
    `__str__` bodies; this pins their content.)
    """
    grade = default_steel_grade_table().get("S355")

    band = grade.bands[0]
    assert set(StrengthBand.model_fields) == {
        "max_thickness",
        "yield_strength",
        "ultimate_strength",
    }
    rendered_band = str(band)
    for field in StrengthBand.model_fields:
        assert str(getattr(band, field)) in rendered_band, field

    assert set(SteelGrade.model_fields) == {"designation", "standard", "bands"}
    rendered_grade = str(grade)
    assert str(grade.designation) in rendered_grade
    assert str(grade.standard) in rendered_grade
    for a_band in grade.bands:
        assert str(a_band) in rendered_grade
    # S355's two bands differ in f_y (355 vs 335 MPa), so a rendering that dropped the second
    # band or its strengths would read the same for both — this catches that.
    assert "335 MPa" in rendered_grade and "355 MPa" in rendered_grade
