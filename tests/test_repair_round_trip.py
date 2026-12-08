"""Every solved repair hint, applied to its own element and screened again.

A failing check carries a repair hint, and where an inverse exists the hint names the VALUE
that lands the required margin: "increase plate_thickness to 14.1 mm". The library already
holds two things about those values — that the lever is recorded
(`docs/api/repair-levers.txt`) and that some test would notice if the number were 5% wrong
(the sweep in tests/test_contract.py). Neither can tell whether the number WORKS, because a
hint can be a correct solve of the wrong relation and every test that asserts the number
still passes.

So this feeds each one back through the whole screen, which is the doctrine
`docs/api/design-inverses.txt` states for inverses applied one layer up: a hint's answer,
put into the element it came from, has to land the margin it promised.

Two did not.

`bolted_connection` solved the edge distance from R_n = 1.2·l_c·t·F_u, which is linear in
the clear distance — but §J3.10 takes the LESSER of that and the 2.4·d·t·F_u
bearing-deformation cap, which the edge distance does not move at all. Applying the hint
took the clevis from 1.76 to 2.56 against a required 6, and a detailer who cut the plate to
it would find the check still failing. Both terms are linear in the plate thickness, so
that is the knob once the cap governs.

A third case looked like a defect and was not. `shear_plate` solves a net shear area of
6,250 mm² on a plate whose gross area is smaller, and `ShearPlate` refuses a net section
larger than its gross one — so that edit cannot be entered ON ITS OWN. But the card carries
a hint for the gross section too, and the two are meant to be applied together, which is
what `test_each_tension_limit_state_solves_its_own_area` does. Capping the net solve at
today's gross area would have been a wrong answer dressed as a safe one. So the gate falls
back: where a single edit is refused, it applies EVERY solved hint on that card at once and
asks the same question of the result. Only a hint that lands nowhere either way is a
finding.
"""

from __future__ import annotations

import copy
import inspect
import re
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "tests"))

#: The required factors the sweep screens at. One is not enough: a hint's branch can depend
#: on how far short the check falls, which is exactly where the tear-out cap was hiding.
_REQUIRED = (3.0, 6.0, 20.0)

#: Floors. The sweep reaches what the corpus fails, so a harness that stopped driving the
#: elements into FAIL would round-trip nothing and agree with itself.
_APPLIED = 100
_ELEMENTS = 20


def _holders(node: object, field: str) -> list[dict]:
    """Every mapping in ``node``, at any depth, that holds ``field`` directly."""
    found: list[dict] = []
    if isinstance(node, dict):
        if field in node:
            found.append(node)
        for value in node.values():
            found.extend(_holders(value, field))
    elif isinstance(node, list):
        for value in node:
            found.extend(_holders(value, field))
    return found


def _with(document: dict, parameter: str, value: float, unit: str | None) -> dict | None:
    """``document`` with ``parameter`` set to ``value``, or None if it is not resolvable.

    A structure's members each carry their own fields, so the lever is looked for at any
    depth; where the name occurs more than once there is no telling which member the hint
    meant, and the case is skipped rather than guessed at.
    """
    moved = copy.deepcopy(document)
    holders = _holders(moved, parameter)
    if len(holders) != 1:
        return None
    holder = holders[0]
    current = holder[parameter]
    if isinstance(current, dict) and "magnitude" in current:
        holder[parameter] = {"magnitude": value, "unit": unit or current.get("unit")}
    elif isinstance(current, bool) or not isinstance(current, int | float):
        return None
    else:
        holder[parameter] = value
    return moved


def _all_solved(document: dict, card: object) -> dict | None:
    """``document`` with every solved hint on ``card`` applied at once, or None for no edit.

    Some levers only reach the margin as a set: a net area past the current gross one is
    enterable once the gross hint is entered beside it. Where two hints name the same
    parameter the later one wins, which is what a caller typing both would get.
    """
    moved: dict = document
    for entry in card.entries:  # type: ignore[attr-defined]
        hint = entry.repair_hint
        if hint is None or hint.corrective_value is None:
            continue
        stepped = _with(moved, hint.parameter, hint.corrective_value, hint.unit)
        if stepped is not None:
            moved = stepped
    return None if moved is document else moved


def _screened(model, screen, document: dict, keywords: dict, name: str):
    """The named entry after ``document`` is built and screened, or why it could not be."""
    try:
        element = model.model_validate(document)
    except (ValueError, LookupError) as refusal:
        return f"the element itself refuses it: {refusal}"
    try:
        card = screen(element, **keywords)
    except (ValueError, LookupError) as refusal:
        return f"the screen refuses it: {refusal}"
    repaired = {one.name: one for one in card.entries}.get(name)
    if repaired is None:
        return "the entry is gone from the card after its own repair"
    return repaired


def test_every_solved_repair_hint_lands_the_margin_it_promised() -> None:
    from anvilate.scorecard import CheckStatus
    from anvilate.screening import element_registry
    from test_element_zero_sweep import _corpus

    registry = element_registry()
    applied = 0
    together_landed = 0
    elements: set[str] = set()
    unresolved: list[str] = []
    failures: list[str] = []
    for _label, element_type, document in _corpus():
        model, screen = registry[element_type]
        if "required_safety_factor" not in inspect.signature(screen).parameters:
            continue
        for required in _REQUIRED:
            keywords = {"required_safety_factor": required}
            try:
                card = screen(model.model_validate(document), **keywords)
            except (ValueError, LookupError):
                continue
            for entry in card.entries:
                hint = entry.repair_hint
                if entry.status is not CheckStatus.FAIL or hint is None:
                    continue
                if hint.corrective_value is None:
                    continue  # directional: it promises a direction, not a value
                moved = _with(document, hint.parameter, hint.corrective_value, hint.unit)
                if moved is None:
                    unresolved.append(f"{element_type} / {entry.name} -> {hint.parameter}")
                    continue
                said = (
                    f"{element_type} / {entry.name} at {required:g}: the hint sets "
                    f"{hint.parameter} = {hint.corrective_value:.6g} {hint.unit or ''}"
                )
                outcome = _screened(model, screen, moved, keywords, entry.name)
                if isinstance(outcome, str):
                    # The edit alone is refused. A card's levers can be enterable only as a
                    # set, so ask the same question of all of its solved hints together.
                    together = _all_solved(document, card)
                    retry = (
                        _screened(model, screen, together, keywords, entry.name)
                        if together is not None
                        else "there is no other hint on the card to enter beside it"
                    )
                    if isinstance(retry, str):
                        failures.append(
                            f"{said}, which nothing can enter: alone, {outcome}; with every "
                            f"other solved hint on the card, {retry}"
                        )
                        continue
                    outcome = retry
                    together_landed += 1
                applied += 1
                elements.add(element_type)
                if outcome.status is CheckStatus.FAIL:
                    failures.append(
                        f"{said} and the check still FAILS — {entry.safety_factor:.3g} "
                        f"became {outcome.safety_factor:.3g} against {required:g}"
                    )
    assert not failures, (
        f"{len(failures)} solved repair hints do not land the margin they promise:\n  "
        + "\n  ".join(sorted(set(failures)))
        + "\nA solved hint's whole claim is its value. Where no single value reaches the "
        "margin -- a term the lever does not move, a ceiling the model refuses -- the hint "
        "belongs on a parameter that does reach it, or is directional with the reason"
    )
    assert applied >= _APPLIED, (
        f"only {applied} solved hints were applied, under the {_APPLIED} this held before; "
        "the sweep has stopped driving the corpus into FAIL and is agreeing with itself"
    )
    assert len(elements) >= _ELEMENTS, f"only {len(elements)} element types were reached"
    assert together_landed, (
        "no hint needed the whole card to land, so the all-together fallback above ran "
        "for nothing and proves nothing. If every lever is now enterable on its own, "
        "delete the fallback rather than leave an untested branch standing"
    )
    # Not an assertion: a structure's members share field names, so some levers cannot be
    # placed without guessing which member was meant. Printed so the number is visible when
    # it grows, rather than silently swallowing the sweep's subject.
    if unresolved:
        print(f"\n{len(set(unresolved))} levers could not be placed: {sorted(set(unresolved))}")


#: Floors for the printed-value sweep. Lower than the sweep above, because it is the same
#: hints read three ways and only those whose printed figure is placeable count.
_PRINTED = 330
_PRINTED_SYSTEMS = 4

_LINE = re.compile(r" to (-?[\d.]+(?:[eE][-+]?\d+)?)(?: (.+))?$")


def _as_printed(hint: object, system: object) -> tuple[float, str | None, str]:
    """The value and unit a surface PRINTS for ``hint``, read back off the line itself.

    ``system`` of ``"field"`` reads `applied_value` out of the serialised payload instead.
    That is the same promise made to a consumer that never renders a line -- an agent
    reading JSON over MCP -- and it is read from the dump rather than the attribute, because
    a conclusion that does not serialise does not reach that consumer.
    """
    if system == "field":
        payload = hint.model_dump(mode="json")  # type: ignore[attr-defined]
        return (
            payload["applied_value"],
            payload["unit"],
            f"applied_value {payload['applied_value']!r}",
        )
    line = str(hint) if system is None else hint.rendered(system=system)  # type: ignore[attr-defined]
    found = _LINE.search(line)
    assert found is not None, f"a hint's line does not end in a value: {line!r}"
    return (float(found.group(1)), found.group(2) or None, line)


def test_every_repair_hint_lands_the_margin_as_the_reader_reads_it() -> None:
    """The same question as above, asked of the figure a surface actually prints.

    The sweep above applies `hint.corrective_value`, the stored float. Nobody applies that.
    A reader applies the four significant figures the line carries, and an agent applies
    the string in the step -- and rounding to the NEAREST four figures lands below the solve
    half the time. Applying the printed figure rather than the stored one left **118 of the
    315** cases this sweep reaches still FAILING, every one of them from a line whose own
    reason called itself the repair: `increase diameter to 28.65 mm` for a solve of
    28.65188969577009.

    The direction-aware rounding existed, in `journey._rounded`, written when exactly this
    was found in a step. It was never moved to the hint, so the four surfaces that print the
    hint itself -- both forms of the report, the evidence bundle and `anvilate check` --
    kept the nearest figure. `scorecard.written_value` is that rounding, in one place.

    Both declared systems are read, because the rounding has to happen in the unit the
    figure is printed in: 300.0000000003 mm is 11.81102 in, whose nearest four figures are
    a part in 10^4 short rather than the part in 10^12 the stored value allows for.
    """
    from anvilate.scorecard import CheckStatus
    from anvilate.screening import element_registry
    from anvilate.units import UnitSystem
    from test_element_zero_sweep import _corpus

    registry = element_registry()
    applied = 0
    systems: set[str] = set()
    failures: list[str] = []
    for _label, element_type, document in _corpus():
        model, screen = registry[element_type]
        if "required_safety_factor" not in inspect.signature(screen).parameters:
            continue
        for required in _REQUIRED:
            keywords = {"required_safety_factor": required}
            try:
                card = screen(model.model_validate(document), **keywords)
            except (ValueError, LookupError):
                continue
            for entry in card.entries:
                hint = entry.repair_hint
                if entry.status is not CheckStatus.FAIL or hint is None:
                    continue
                if hint.corrective_value is None:
                    continue
                for system in (None, "field", *UnitSystem):
                    value, unit, line = _as_printed(hint, system)
                    moved = _with(document, hint.parameter, value, unit)
                    if moved is None:
                        continue
                    outcome = _screened(model, screen, moved, keywords, entry.name)
                    if isinstance(outcome, str):
                        continue  # the single edit is refused; the sweep above owns that
                    applied += 1
                    systems.add("stored" if system is None else getattr(system, "name", system))
                    if outcome.status is CheckStatus.FAIL:
                        # A blocking check without a safety factor can still FAIL, and
                        # formatting its None was the first thing the mutation hit.
                        landed = (
                            "no safety factor"
                            if outcome.safety_factor is None
                            else f"{outcome.safety_factor:.4g}"
                        )
                        failures.append(
                            f"{element_type} / {entry.name} at {required:g} prints "
                            f"'{line}' for a solved {hint.corrective_value:.12g}, and "
                            f"applying what it prints leaves {landed} "
                            f"against {required:g}"
                        )
    assert not failures, (
        f"{len(failures)} repair lines do not land the margin as printed:\n  "
        + "\n  ".join(sorted(set(failures))[:12])
        + "\nA figure rounded to the nearest significant figures is below the solve half "
        "the time. `scorecard.written_value` rounds on the side the direction needs, in "
        "the unit the figure is printed in; a surface that formats the value itself, or "
        "converts after rounding rather than before, reopens this"
    )
    assert applied >= _PRINTED, (
        f"only {applied} printed figures were applied, under the {_PRINTED} this held "
        "before; the sweep has stopped reaching the corpus's repairs"
    )
    assert len(systems) >= _PRINTED_SYSTEMS, (
        f"only {sorted(systems)} were read, so the conversion half of the question — "
        "rounding in the unit the figure is printed in — is not being asked"
    )
