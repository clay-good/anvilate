"""The bundled ISO 54 module table, and the rounding-up a gear design actually does.

The values are Table 1 of ISO 54:1996, read from the publisher's own preview of the
second edition on 2026-12-08. The text layer of that PDF truncates the table at 32 and 36
— the page itself carries 40, 45 and 50 — so the rows below were read off the rendered
page, and the two series are pinned here so a later edit to the data file has to argue
with the standard rather than with nothing.
"""

from __future__ import annotations

import pytest

from anvilate.refusal import RefusalError
from anvilate.search import TABLES, table_choice
from anvilate.standards import gear_modules, next_preferred_module
from anvilate.units import Quantity

_SERIES_I = (1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 32, 40, 50)
_SERIES_II = (1.125, 1.375, 1.75, 2.25, 2.75, 3.5, 4.5, 5.5, 6.5, 7, 9, 11, 14, 18, 22, 28,
              36, 45)  # fmt: skip


def test_the_table_is_iso_54s_two_series_and_nothing_else():
    """Both directions: a value the standard lists and the file does not is as wrong as
    a value the file holds and the standard does not."""
    listed = gear_modules()
    assert tuple(m.module.magnitude for m in listed if m.series == "I") == _SERIES_I
    assert tuple(m.module.magnitude for m in listed if m.series == "II") == _SERIES_II
    assert all(m.module.unit == "mm" for m in listed)
    assert [m.designation for m in listed] == sorted(
        (m.designation for m in listed), key=lambda d: float(d[1:])
    )


def test_the_one_module_the_standard_says_to_avoid_is_marked_and_kept():
    """ISO 54 lists 6,5 in parentheses and says it should be avoided.

    Dropping the row would make the table disagree with its source and leave a study that
    wanted it no way to ask; marking it lets every reader of the table decide.
    """
    avoided = [m for m in gear_modules() if m.avoid]
    assert [m.module.magnitude for m in avoided] == [6.5]
    assert avoided[0].series == "II"


@pytest.mark.parametrize(("wanted", "series", "answer"), [
    (3.17, "I", 4.0),      # the preferred series skips 3,5
    (3.17, "any", 3.5),
    (6.1, "any", 7.0),     # 6,5 is listed and avoided, so the answer is the next one up
    (6.1, "I", 8.0),
    (4.0, "I", 4.0),       # at a listed value, that value
    (0.2, "I", 1.0),       # the standard says nothing below m 1; the coarser module is safe
    (50.0, "I", 50.0),
])  # fmt: skip
def test_the_module_a_design_can_be_cut_with_is_the_next_one_listed(wanted, series, answer):
    """A sizing calculation returns 3.17 mm and nobody cuts a 3.17 mm gear."""
    found = next_preferred_module(Quantity(magnitude=wanted, unit="mm"), series=series)
    assert found.module.magnitude == answer
    assert not found.avoid and "ISO 54" in found.source


def test_a_module_coarser_than_the_standard_tabulates_is_refused():
    """Not rounded down to 50: that would hand back teeth too small for the loading."""
    with pytest.raises(RefusalError, match="lists no module at or above 60"):
        next_preferred_module(Quantity(magnitude=60, unit="mm"))


def test_a_minimum_that_is_not_a_length_is_refused():
    with pytest.raises(RefusalError, match="must be a length"):
        next_preferred_module(Quantity(magnitude=3, unit="kg"))


def test_a_study_can_choose_a_module_and_cites_the_row_it_chose():
    """The third bundled table a search variable can bind to."""
    assert "gear_modules" in TABLES
    variable = table_choice("module", table="gear_modules", field="module")
    assert variable.choices == tuple(sorted(_SERIES_I + _SERIES_II))
    assert "ISO 54:1996" in variable.source
    avoided = variable.rows[variable.choices.index(6.5)]
    assert "the source says to avoid it" in avoided


def test_every_table_a_choice_can_bind_to_resolves():
    """`TABLES` and the record key each table's rows sit under are two maps of one set."""
    for table, fields in TABLES.items():
        for field in fields:
            assert table_choice("v", table=table, field=field).choices
