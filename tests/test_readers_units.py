"""The one actionable line on the page, in the units the rest of the page is in.

A repair hint is written in the unit its inverse solved in, which is the library's own. The
US calculation report for a lifting lug printed `t = 0.472 in` under the check and then
`repair: increase thickness to 16.01 mm` under that — the one line a detailer acts on, in the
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
    # 16.01 rather than 16 for a solve of 16: the stored value sits a part in 10^12 past
    # the boundary and `written_value` rounds on the side the direction needs, so the last
    # figure moves up rather than back onto the solve.
    assert str(hint) == "increase thickness to 16.01 mm"
    assert hint.rendered() == str(hint)
    assert hint.rendered(system=UnitSystem.SI) == "increase thickness to 16.01 mm"
    # Rounded AFTER converting, in the unit it is printed in: 16.000000000016 mm is
    # 0.62992... in, whose nearest four figures are short, so the inch figure is its own
    # step up. Rounding in mm first and converting would have printed 0.6303 in.
    assert hint.rendered(system=UnitSystem.US) == "increase thickness to 0.63 in"

    # Four significant figures, not conventional precision: a hint is a target to round up
    # from, and `render` would fall to two.
    area = RepairHint.solved(
        "gross_shear_area", direction=Direction.INCREASE, value=4000.0, unit="mm**2"
    )
    assert area.rendered(system=UnitSystem.US) == "increase gross_shear_area to 6.201 in²"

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


_UNCONVERTED = _REPO / "docs" / "api" / "unconverted-dimensions.txt"

#: Floors for the dimension sweep, so it cannot pass by rendering nothing.
_DIMENSIONS = 20
_QUANTITIES = 400


def _unconverted() -> dict[str, str]:
    """``dimensionality -> reason``, from the committed page."""
    listed: dict[str, str] = {}
    key: str | None = None
    for line in _UNCONVERTED.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        if line.startswith("    "):
            assert key is not None, f"a reason before any dimension: {line!r}"
            listed[key] = f"{listed[key]} {line.strip()}".strip()
        else:
            # A key is a pint dimensionality, so it carries a bracketed base dimension.
            # Refused rather than read as a key: a mistyped heading would otherwise be
            # reported by the gate below as an exemption that no longer exempts anything,
            # which sends a reader looking for a mapping instead of at the typo.
            assert "[" in line, (
                f"a ledger entry this cannot read: {line!r}. An entry is a dimensionality "
                "such as `[mass] / [length] ** 3`, with its reason indented beneath"
            )
            key = line.strip()
            listed[key] = ""
    return listed


def test_every_dimension_a_card_renders_is_converted_or_written_down() -> None:
    """The gap that put `kg/m³` beside `ksi` inside one equals sign, asked as a question.

    `UnitSystem` converts per dimension. One it does not name is printed in the unit the
    screen wrote it in, which inside an otherwise-converted substituted line is two systems
    in one equals sign. Three separate audits each found one such dimension; this asks it of
    every quantity the corpus renders at once, and holds the answer against a page that
    says which ones are deliberate.
    """
    from anvilate.screening import element_registry
    from anvilate.units import Quantity, UnitSystem
    from anvilate.units.format import _system_unit
    from test_element_zero_sweep import _corpus

    listed = _unconverted()
    registry = element_registry()
    quantities = 0
    seen: dict[str, set[str]] = {}
    unmapped: dict[str, set[str]] = {}

    def note(quantity: object, where: str) -> None:
        nonlocal quantities
        if not isinstance(quantity, Quantity):
            return
        quantities += 1
        dimension = str(quantity.pint.dimensionality)
        if dimension in ("", "dimensionless"):
            return
        seen.setdefault(dimension, set()).add(where)
        if any(_system_unit(quantity, system) is None for system in UnitSystem):
            unmapped.setdefault(dimension, set()).add(f"{where} [{quantity.unit}]")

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
            where = f"{element_type} / {entry.name}"
            if entry.comparison is not None:
                note(entry.comparison.measured, where)
                note(entry.comparison.limit, where)
            derivation = entry.derivation
            for item in list(getattr(derivation, "inputs", ()) or ()):
                note(getattr(item, "value", None), where)
            note(getattr(getattr(derivation, "result", None), "value", None), where)

    assert quantities >= _QUANTITIES, f"only {quantities} quantities were reached"
    assert len(seen) >= _DIMENSIONS, f"only {len(seen)} dimensions were reached"
    missing = sorted(set(unmapped) - set(listed))
    stale = sorted(set(listed) - set(unmapped))
    assert not missing, (
        "these dimensions reach a rendered quantity and no unit system names a unit for "
        "them, so a declared system prints them in whatever the screen wrote:\n  "
        + "\n  ".join(f"{dimension}: {sorted(unmapped[dimension])[:2]}" for dimension in missing)
        + "\nAdd the convention to UnitSystem and the dimension to format._system_unit, or "
        "record the decision in docs/api/unconverted-dimensions.txt with its reason"
    )
    assert not stale, (
        f"docs/api/unconverted-dimensions.txt lists {stale}, which every unit system now "
        "names a unit for. Take the lines out: a page of exemptions that no longer exempt "
        "anything reads as a list of gaps"
    )


def test_each_unconverted_dimension_gives_a_reason_and_not_a_restatement() -> None:
    listed = _unconverted()
    assert len(listed) >= 8, f"only {len(listed)} dimensions are recorded"
    for dimension, reason in sorted(listed.items()):
        assert len(reason) >= 60, f"{dimension}: the reason is {len(reason)} characters"
        assert dimension not in reason, (
            f"{dimension}: the reason repeats the dimensionality instead of naming the "
            "unit and saying why US practice writes the same one"
        )


@pytest.mark.parametrize(
    ("unit", "attribute"),
    [
        ("kg/m**3", "density_unit"),
        ("kN/m**3", "unit_weight_unit"),
        ("kg/m**2", "areal_density_unit"),
        ("m/s", "velocity_unit"),
        ("m/s**2", "acceleration_unit"),
        ("m**3/s", "volumetric_flow_unit"),
        ("W/m**2", "power_density_unit"),
        ("MPa**0.5", "stress_root_unit"),
    ],
)
def test_the_metre_family_converts_both_ways(unit: str, attribute: str) -> None:
    """Each new convention is reachable from the dimension and holds the same quantity."""
    from anvilate.units import Quantity, UnitSystem, system_unit

    quantity = Quantity(magnitude=1.0, unit=unit)
    si = getattr(UnitSystem.SI, attribute)
    us = getattr(UnitSystem.US, attribute)
    assert si != us, f"{attribute} is the same spelling in both systems"

    # Spelling is normalised through the registry on both sides: `MPa**0.5` and
    # `MPa ** 0.5` are one unit, and the property is the spelling an author types.
    def canonical(spelling: str) -> str:
        # Through the registry: `Quantity.unit` is the string the author typed.
        return str(Quantity(magnitude=1.0, unit=spelling).pint.units)

    assert canonical(system_unit(quantity, UnitSystem.SI)) == canonical(si)
    assert canonical(system_unit(quantity, UnitSystem.US)) == canonical(us)
    there = quantity.to(us)
    assert there.to(si).magnitude == pytest.approx(1.0, rel=1e-12)
