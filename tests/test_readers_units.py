"""The one actionable line on the page, in the units the rest of the page is in.

A repair hint is written in the unit its inverse solved in, which is the library's own. The
US calculation report for a lifting lug printed `t = 0.472 in` under the check and then
`repair: increase thickness to 16 mm` under that — the one line a detailer acts on, in the
one system the rest of the document does not use, and a number that reads as a plausible
thickness in inches. Four surfaces print a repair and all four did it: both forms of the
report, the evidence bundle and `anvilate check`.

Underneath it was a second fault, latent. Two places recovered "the unit this system reads
a quantity in" by splitting `render()`'s answer on its last space. That is right for
`"0.630 in"` and returns `"2"` for `"6.20 in ** 2"`, so the first scorecard comparison
carried in an area, a section modulus, a moment or a power density would have raised
`could not read the unit '2'` out of the renderer of a document rather than printing it.
No check in the library carries one today, which is why nothing had failed yet.
`units.system_unit` is that question asked once, and the sweep below holds every comparison
and every hint the corpus produces against both systems so the next compound unit lands on
a test and not on a reader.
"""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "tests"))

#: Floors, so the sweep cannot pass by reaching nothing.
_ENTRIES = 140
_HINTS = 20

_COMPOUND = ("mm**2", "mm**3", "mm**4", "N*m", "W/m**2", "kN/m", "kg/m**3")


@pytest.mark.parametrize("unit", _COMPOUND)
def test_system_unit_answers_with_something_the_quantity_can_convert_to(unit: str) -> None:
    """The split-on-the-last-space idiom returned the exponent for every one of these."""
    from anvilate.units import Quantity, UnitSystem, system_unit

    quantity = Quantity(magnitude=1.0, unit=unit)
    for system in (UnitSystem.SI, UnitSystem.US):
        target = system_unit(quantity, system)
        assert target not in {"2", "3", "4"}, f"{unit} in {system.value} gave {target!r}"
        converted = quantity.to(target)
        assert converted.magnitude > 0.0
        # Round-trip: the unit a system reads it in holds the same quantity.
        assert converted.to(unit).magnitude == pytest.approx(1.0, rel=1e-12)


def test_system_unit_agrees_with_what_render_prints() -> None:
    """One question, one answer: `render` converts with this and then writes the figure."""
    from anvilate.units import Quantity, UnitSystem, render, system_unit

    for unit in ("mm", "kN", "MPa", "degree", "°C", *_COMPOUND):
        quantity = Quantity(magnitude=2.0, unit=unit)
        for system in (UnitSystem.SI, UnitSystem.US):
            target = system_unit(quantity, system)
            figure = float(render(quantity, system=system).split(" ")[0])
            assert figure == pytest.approx(quantity.to(target).magnitude, rel=5e-3)


def test_a_comparison_in_a_compound_unit_renders_in_both_systems() -> None:
    """The latent crash, in the shape it would have arrived in."""
    from anvilate.scorecard import Comparison, LimitSense
    from anvilate.units import Quantity, UnitSystem

    comparison = Comparison(
        measured=Quantity(magnitude=1200.0, unit="mm**2"),
        limit=Quantity(magnitude=4000.0, unit="mm**2"),
        sense=LimitSense.AT_LEAST,
        measured_label="net area",
        limit_label="minimum",
    )
    assert "mm**2" in comparison.sentence()
    us = comparison.sentence(system=UnitSystem.US)
    assert "in" in us and "1.86" in us and "6.20" in us
    assert "mm" not in us
    assert "mm" in comparison.sentence(system=UnitSystem.SI)


def test_a_repair_hint_is_written_in_the_readers_units() -> None:
    from anvilate.scorecard import Direction, RepairHint
    from anvilate.units import UnitSystem

    hint = RepairHint.solved("thickness", direction=Direction.INCREASE, value=16.0, unit="mm")
    assert str(hint) == "increase thickness to 16 mm"
    assert hint.rendered() == str(hint)
    assert hint.rendered(system=UnitSystem.SI) == "increase thickness to 16 mm"
    assert hint.rendered(system=UnitSystem.US) == "increase thickness to 0.6299 in"

    # Four significant figures, not conventional precision: a hint is a target to round up
    # from. `render` would have written 0.63 in, which is BELOW the value that lands.
    area = RepairHint.solved(
        "gross_shear_area", direction=Direction.INCREASE, value=4000.0, unit="mm**2"
    )
    assert area.rendered(system=UnitSystem.US) == "increase gross_shear_area to 6.2 in²"

    # Nothing to convert: a count, and a hint with no value at all.
    count = RepairHint.solved(
        "luminaire_count", direction=Direction.INCREASE, value=114.0, whole=True
    )
    assert count.rendered(system=UnitSystem.US) == str(count)
    bare = RepairHint.directional("thickness", direction=Direction.INCREASE)
    assert bare.rendered(system=UnitSystem.US) == "increase thickness"


def test_every_surface_that_prints_a_repair_converts_it() -> None:
    """All four, against one definition, so none of them drifts back.

    The US report, its HTML, the evidence bundle's check block and `anvilate check` each
    print a repair line, and each one of them printed millimetres into an inch document.
    """
    from anvilate.bundle import _check_block
    from anvilate.cli import _render
    from anvilate.report import CalculationReport, ReportSection
    from anvilate.scorecard import Direction, RepairHint, Scorecard, ScorecardEntry
    from anvilate.units import UnitSystem

    hint = RepairHint.solved("thickness", direction=Direction.INCREASE, value=16.0, unit="mm")
    entry = ScorecardEntry.from_safety_factor(
        "pin bearing", computed=1.5, required=2.0, repair_hint=hint
    )
    wanted = hint.rendered(system=UnitSystem.US)
    assert wanted.endswith("in")

    report = CalculationReport(
        title="padeye",
        sections=(ReportSection(entry=entry),),
        unit_system=UnitSystem.US,
    )
    surfaces = {
        "report text": report.to_text(),
        "report html": report.to_html(),
        "evidence bundle": "\n".join(_check_block(entry, system=UnitSystem.US)),
        "anvilate check": _render("padeye", Scorecard(entries=(entry,)), system=UnitSystem.US),
    }
    missing = [name for name, text in surfaces.items() if wanted not in text]
    assert not missing, (
        f"{missing} print a repair that is not in the reader's units. Every figure on a "
        "page is in the document's system; the repair is the one a reader acts on"
    )
    for name, text in surfaces.items():
        assert "to 16 mm" not in text, f"{name} still carries the solved unit"


def test_no_card_in_the_corpus_fails_to_render_in_either_system() -> None:
    """The guard for the next compound unit, over every comparison and hint there is."""
    from anvilate.report import ReportSection
    from anvilate.screening import element_registry
    from anvilate.units import UnitSystem
    from test_element_zero_sweep import _corpus

    registry = element_registry()
    entries = 0
    hints = 0
    broken: list[str] = []
    for _label, element_type, document in _corpus():
        model, screen = registry[element_type]
        keywords = (
            {"required_safety_factor": 2.0}
            if "required_safety_factor" in inspect.signature(screen).parameters
            else {}
        )
        try:
            card = screen(model.model_validate(document), **keywords)
        except (ValueError, LookupError):
            continue
        for entry in card.entries:
            entries += 1
            if entry.repair_hint is not None:
                hints += 1
            section = ReportSection(entry=entry)
            for system in (UnitSystem.SI, UnitSystem.US):
                try:
                    section.verdict(system=system)
                    section.repair_line(system=system)
                except Exception as exc:  # noqa: BLE001 - the point is which class
                    broken.append(f"{element_type} / {entry.name} in {system.value}: {exc}")
    assert not broken, "\n  ".join(["these entries cannot be rendered:", *sorted(set(broken))])
    assert entries >= _ENTRIES, f"only {entries} entries were rendered, under {_ENTRIES}"
    assert hints >= _HINTS, f"only {hints} of them carried a repair, under {_HINTS}"
