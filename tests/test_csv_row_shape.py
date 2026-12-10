"""A CSV row that is not the header's width, in every reader that takes cells by name.

`csv.DictReader` files everything past the header under its restkey and leaves a short row's
tail as None. A reader that takes its cells by name sees neither, so a row with one field too
many was read as if it were whole and the extra was dropped.

That is exactly the shape a decimal comma makes. `1,5` written for `1.5` splits one number
into two cells, so every column after it is read from its neighbour: in a grid-point force
file a force can arrive under `mx` and be reported as a moment, with nothing said. A wrong
answer, from one keystroke, in the file a whole free-body balance rests on.

`fmea.py` already refused it -- `if None in raw` -- which is why this is a gate and not a
discovery about CSV: the library had the check in one of its four readers and not the other
three. `read_interface_forces`, `read_region_peaks` and the compliance substance list now
carry it too.

The sweep below also pins which columns legitimately take anything, because `case`,
`interface` and `point` are labels and a region named "nan" is a region.

The same shape of mistake, in the same readers, is the file's ENCODING: `csv_encoding_fault`
sits beside `csv_row_fault` in `_models.py` and is held here across the same doors for the
same reason. A UTF-16 file saved without a byte-order mark decodes as valid UTF-8, so the
header arrived as `c\x00a\x00s\x00` and the reader refused it for a missing column it
actually has.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from anvilate._models import csv_row_fault
from anvilate.cae import read_interface_forces, read_region_peaks
from anvilate.refusal import RefusalError

_HEADER = "case,interface,point,x,y,z,fx,fy,fz,mx,my,mz"
_COLUMNS = tuple(_HEADER.split(","))
_GOOD = (
    "limit,base,1,20,20,0,0,0,1500,0,0,0",
    "limit,base,2,20,-20,0,0,0,1500,0,0,0",
    "limit,base,3,-20,20,0,0,0,-1000,0,0,0",
    "limit,base,4,-20,-20,0,0,0,-1000,0,0,0",
    "limit,tip,9,100,0,0,0,0,-1000,0,0,0",
)

#: The ways a person breaks one cell. `comma decimal` is the one that changes the row's shape.
_CORRUPTIONS = {
    "not a number": "heavy",
    "blank": "",
    "inf": "inf",
    "nan": "nan",
    "whitespace": "   ",
    "huge": "1e400",
    "comma decimal": "1,5",
}

#: The columns that are labels, so any text is a legitimate value. Written out, not derived:
#: a set computed from the reader would agree with whatever the reader happens to do.
_LABELS = ("case", "interface", "point")


def _read(tmp_path: Path, text: str):
    path = tmp_path / "gpforce.csv"
    path.write_text(text, encoding="utf-8")
    return read_interface_forces(
        path, solver="a declared solver", version="1", units="N-mm", coordinate_system="basic"
    )


def test_every_cell_of_the_force_table_is_pressed_and_only_labels_take_anything(tmp_path):
    accepted = set()
    for index, column in enumerate(_COLUMNS):
        for kind, value in _CORRUPTIONS.items():
            rows = list(_GOOD)
            cells = rows[0].split(",")
            cells[index] = value
            rows[0] = ",".join(cells)
            text = f"{_HEADER}\n" + "\n".join(rows) + "\n"
            try:
                _read(tmp_path, text)
            except RefusalError as refused:
                # Whatever the fault, the refusal says which line to go and look at.
                assert "line 2" in str(refused), (column, kind, str(refused))
            else:
                accepted.add((column, kind))

    # A label takes any text EXCEPT one that changes the row's width.
    expected = {
        (column, kind)
        for column in _LABELS
        for kind in _CORRUPTIONS
        if kind != "comma decimal" and not (column != "point" and kind in ("blank", "whitespace"))
    }
    assert accepted == expected, accepted ^ expected


@pytest.mark.parametrize(
    ("row", "said"),
    [
        ("limit,base,1,1,5,0,0,0,1500,0,0,0,0", "has 13 fields where its header has 12"),
        ("limit,base,1,0,0,0,0,0,1500,0,0,0,9,9", "has 14 fields where its header has 12"),
        ("limit,base,1,0,0,0,0,0,1500,0,0", "ends early: it has no mz field"),
    ],
)
def test_a_row_that_is_not_the_headers_width_is_refused_naming_the_count(tmp_path, row, said):
    text = f"{_HEADER}\n{row}\n" + _GOOD[4] + "\n"
    with pytest.raises(RefusalError, match=said):
        _read(tmp_path, text)


def test_the_decimal_comma_is_named_as_the_cause(tmp_path):
    """The refusal says what a reader should go and look for, not only that it is wrong."""
    text = f"{_HEADER}\nlimit,base,1,1,5,0,0,0,1500,0,0,0,0\n" + _GOOD[4] + "\n"
    with pytest.raises(RefusalError, match="decimal comma") as refused:
        _read(tmp_path, text)
    said = str(refused.value)
    assert "decimal comma" in said and "'1,5'" in said and "'1.5'" in said, said


def test_the_region_peak_reader_carries_the_same_check(tmp_path):
    path = tmp_path / "peaks.csv"
    path.write_text("case,region,quantity,value\na,r,stress,1,5\n", encoding="utf-8")
    with pytest.raises(RefusalError, match="has 5 fields where its header has 4"):
        read_region_peaks(path, solver="s", version="1", units="N-mm", coordinate_system="basic")


def test_the_substance_list_carries_the_same_check(tmp_path):
    from anvilate.compliance import load_substance_list

    path = tmp_path / "list.csv"
    path.write_text("cas,name,threshold\n7439-92-1,lead,0,1\n", encoding="utf-8")
    with pytest.raises(RefusalError, match="has 4 fields where its header has 3"):
        load_substance_list(
            path,
            name="a declared list",
            version="2026.1",
            basis="a declared basis",
            source="a declared source",
        )


def test_the_detector_tells_the_three_row_shapes_apart():
    """Its premise: a whole row is no fault, and each broken shape is named as itself."""

    def row(header: str, line: str) -> dict:
        return next(iter(csv.DictReader(io.StringIO(f"{header}\n{line}\n"))))

    assert csv_row_fault(row("a,b,c", "1,2,3"), 3) is None
    assert "has 4 fields where its header has 3" in (
        csv_row_fault(row("a,b,c", "1,2,3,4"), 3) or ""
    )
    assert "ends early: it has no c field" in (csv_row_fault(row("a,b,c", "1,2"), 3) or "")
    # An empty cell is a value, not a missing field: only `None` means the row ended.
    assert csv_row_fault(row("a,b,c", "1,,3"), 3) is None


def test_the_region_peak_reader_names_the_encoding_too(tmp_path):
    """The second of the three doors that decode a caller's CSV."""
    path = tmp_path / "peaks.csv"
    text = "case,region,quantity,value\na,r,stress,1\n"

    marked = tmp_path / "marked.csv"
    marked.write_bytes(text.encode("utf-16"))
    with pytest.raises(RefusalError, match="UTF-16 .little-endian. byte-order mark"):
        read_region_peaks(marked, solver="s", version="1", units="N-mm", coordinate_system="basic")

    path.write_bytes(text.encode("utf-16-le"))
    with pytest.raises(RefusalError, match="NUL byte") as refused:
        read_region_peaks(path, solver="s", version="1", units="N-mm", coordinate_system="basic")
    assert "column" not in str(refused.value), "the refusal blames the header"


def test_the_substance_list_names_the_encoding_too(tmp_path):
    """The third. One reader carrying a check the others do not is what this file is about."""
    from anvilate.compliance import load_substance_list

    declared = {
        "name": "a declared list",
        "version": "2026.1",
        "basis": "homogeneous material",
        "source": "a declared source",
    }
    path = tmp_path / "list.csv"
    path.write_bytes("cas,name,threshold\n7439-92-1,lead,0.001\n".encode("utf-16-le"))
    with pytest.raises(RefusalError, match="NUL byte") as refused:
        load_substance_list(path, **declared)
    assert "column" not in str(refused.value), "the refusal blames the header"

    # The UTF-8 mark is the one a reader here takes, so it must still load.
    fine = tmp_path / "bom.csv"
    fine.write_bytes("cas,name,threshold\n7439-92-1,lead,0.001\n".encode("utf-8-sig"))
    assert load_substance_list(fine, **declared).sha256
