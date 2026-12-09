"""A coarse thread written with its pitch is the same thread, and the shipped specs resolve.

ISO 261 gives one coarse pitch per nominal diameter, and the designation rule is that THAT
pitch may be omitted: `M4` and `M4x0.7` name one thread. The bundled table keyed only the
short form, so the long form -- which is what a drawing usually carries -- raised
`UnknownThreadSizeError` for a thread sitting in the table.

Nothing caught it because no check reads a standoff's thread, and so `examples/standoff.spec
.yaml`, which writes `thread: M4x0.7`, named a thread the library could not resolve. A free
string that no code reads is not checked by anything, and the shipped example is where that
shows up first.

The sweep below is over the designations the SHIPPED documents carry, so a thread written in
an example has to resolve, whether or not a check reads it today.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from anvilate import features
from anvilate.geometry import GeometryError, build_spec
from anvilate.spec import parse_spec
from anvilate.standards.threads import UnknownThreadSizeError, default_thread_table

_REPO = Path(__file__).resolve().parents[1]

#: Every field across the library that carries a metric thread designation as a free string.
_THREAD_FIELDS = ("thread",)


def _threads_in(node: object, path: str = "") -> list[tuple[str, str]]:
    """(where, designation) for every thread designation inside one loaded document.

    It descends lists as well as maps because `Hole.thread` and `HolePattern.thread` exist:
    a thread designation lives at `element_params.holes[0].thread` the moment anyone writes
    one, and no shipped document does yet.
    """
    found: list[tuple[str, str]] = []
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}.{key}".lstrip(".")
            if key in _THREAD_FIELDS and isinstance(value, str) and value:
                found.append((here, value))
            found.extend(_threads_in(value, here))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            found.extend(_threads_in(value, f"{path}[{i}]"))
    return found


def _shipped_threads() -> list[tuple[str, str, str]]:
    """(document, where, designation) for every thread designation under `examples/`."""
    found: list[tuple[str, str, str]] = []
    for path in sorted(_REPO.joinpath("examples").rglob("*.yaml")):
        document = yaml.safe_load(path.read_text("utf-8"))
        found.extend((path.name, where, value) for where, value in _threads_in(document))
    return found


def test_the_walk_reaches_a_thread_inside_a_list():
    """The branch no shipped document exercises: a hole's thread, found and named by path."""
    document = {
        "element_params": {
            "thread": "M6",
            "holes": [{"tag": "a", "thread": "M3"}, {"tag": "b"}],
            "hole_patterns": [{"thread": "M8x1"}],
        }
    }
    assert _threads_in(document) == [
        ("element_params.thread", "M6"),
        ("element_params.holes[0].thread", "M3"),
        ("element_params.hole_patterns[0].thread", "M8x1"),
    ]
    # An empty or non-string value is not a designation.
    assert _threads_in({"thread": ""}) == []
    assert _threads_in({"thread": 4}) == []


def test_every_thread_a_shipped_document_names_resolves():
    """The gate the standoff needed: a designation in an example is one the table knows."""
    table = default_thread_table()
    shipped = _shipped_threads()
    # `standoff.spec.yaml` is the one that found this; a floor keeps the walk honest if the
    # field is renamed or the examples move.
    assert shipped, "the walk found no thread designation at all"
    assert any(document == "standoff.spec.yaml" for document, _where, _value in shipped)

    unresolved = []
    for document, where, value in shipped:
        try:
            table.get(value)
        except UnknownThreadSizeError as refused:
            unresolved.append(f"{document}:{where} = {value!r}: {refused}")
    assert not unresolved, "\n".join(unresolved)


def test_a_coarse_thread_resolves_written_either_way():
    """For every coarse entry, `M<d>` and `M<d>x<its pitch>` return the same record."""
    table = default_thread_table()
    checked = 0
    for size in table.sizes():
        record = table.get(size)
        pitch = record.pitch.quantity.to("mm").magnitude
        if "x" in size:
            continue  # keyed fine threads are addressed by their own designation
        spelled = f"{size}x{pitch:g}"
        assert table.get(spelled) is record, f"{spelled} is {size}, one thread"
        checked += 1
    # Every bare key in the bundled table is a coarse thread, so this covers all of them.
    assert checked >= 15, checked


def test_a_keyed_fine_thread_is_not_shadowed_by_the_coarse_rule():
    """An exact key wins: M12x1.5 is the fine record, not M12's coarse 1.75."""
    table = default_thread_table()
    fine = table.get("M12x1.5")
    assert fine.designation == "M12x1.5"
    assert fine.pitch.quantity.to("mm").magnitude == pytest.approx(1.5)
    assert table.get("M12").pitch.quantity.to("mm").magnitude == pytest.approx(1.75)
    # And the coarse pitch spelled out reaches the coarse record, not the fine one.
    assert table.get("M12x1.75") is table.get("M12")


def test_a_pitch_the_table_does_not_carry_is_still_refused():
    """The rule widens one spelling, not the table: a pitch it lacks still refuses."""
    table = default_thread_table()
    for size in ("M4x0.75", "M4x0.5", "M10x1.1"):
        with pytest.raises(UnknownThreadSizeError) as refused:
            table.get(size)
        said = str(refused.value)
        assert "coarse pitch 0.7 mm" in said or "coarse pitch 1.5 mm" in said, said
        # It does not claim the caller's pitch is not a thread -- M4x0.5 is in ISO 261.
        assert "not a thread" not in said, said
    # A diameter the table has never heard of falls back to the near-miss list.
    with pytest.raises(UnknownThreadSizeError) as unknown:
        table.get("M99x1")
    assert unknown.value.instead is None
    assert "did you mean" in str(unknown.value)


def test_the_spelling_reader_only_fires_on_a_pitch():
    """The premise: the `M<d>x<p>` reader does not mistake other strings for a pitch."""
    table = default_thread_table()
    for size in ("M4x", "M4xabc", "Mx", "M4x0.7x1", ""):
        with pytest.raises(UnknownThreadSizeError):
            table.get(size)


def test_a_thread_no_table_record_names_is_refused_at_the_cut():
    """A tapped feature's thread is published, so a designation naming no thread refuses.

    `anvilate.geometry` serializes `thread` beside the hole's diameter in the feature an
    agent reads, which makes an unresolvable one a wrong answer carried to a consumer. Its
    siblings were already held to their tables -- a pipe run's `NPS 2 SCH 40` and a bearing's
    `6204` are both refused when no bundled record matches -- and the thread was the one that
    was not.
    """
    assert features.through_hole("h", 0.0, 0.0, 4.5, thread="M4x0.7").thread == "M4x0.7"
    assert features.through_hole("h", 0.0, 0.0, 4.5, thread=None).thread is None
    for bad in ("NOT-A-REAL-THREAD", "M4x0.75", ""):
        with pytest.raises(GeometryError) as refused:
            features.through_hole("h", 0.0, 0.0, 4.5, thread=bad)
        said = str(refused.value)
        assert "h: no record for thread size" in said, said
        # The structured remedy names the input, so a caller need not read the sentence.
        (remedy,) = refused.value.remedies
        assert remedy.subject == "the thread of h"
        assert remedy.action == "replace"
        assert "ISO 261" in remedy.source


@pytest.mark.parametrize(
    ("document", "where"),
    [
        ("standoff.spec.yaml", ("element_params", "thread")),
        ("enclosure_lid.spec.yaml", ("element_params", "holes", 0, "thread")),
    ],
)
def test_the_front_door_refuses_a_bad_thread_wherever_it_sits(
    document: str, where: tuple[object, ...]
) -> None:
    """Through `build_spec`: a standoff's own thread, and a hole's inside a list."""
    import copy

    source = yaml.safe_load(next(_REPO.joinpath("examples").rglob(document)).read_text("utf-8"))

    def put(value: str) -> dict:
        out = copy.deepcopy(source)
        node = out
        for key in where[:-1]:
            node = node[key]
        node[where[-1]] = value
        return out

    # A real designation builds, and the thread survives into the published feature.
    built = build_spec(parse_spec(put("M3")))
    assert "M3" in [feature.thread for feature in built.features]
    with pytest.raises(GeometryError, match="no record for thread size"):
        build_spec(parse_spec(put("NOT-A-REAL-THREAD")))
