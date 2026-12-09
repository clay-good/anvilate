"""A card's repairs, applied as a set rather than one at a time.

`tests/test_repair_round_trip.py` asks whether each solved hint lands its OWN check when it
is the only edit made, and 107 of them do. That is not the question a caller asks. An agent
holding a failing card applies the repairs it was given, and `Scorecard.repair_hints()` is
one hint per CHECK -- so a cover plate 10 mm thick, failing bending and flatness at once,
hands back 28.6 mm and 13.2 mm of the same `thickness`. Whichever the caller writes last,
the other check is still failing. Ten element/parameter pairs in the corpus do it: the
lifting lug, the bolted splice, the gear mesh, the shaft, the guardrail, the ventilation
zone, the shaft key and the cover plate.

`Scorecard.governing_repairs()` is the set to apply, and this is its gate: for every card
in the corpus that offers two levers, apply the governing repairs and ask the same question
the round trip asks -- does each failing check whose lever got a value clear? 32 cards over
13 element types, 46 repairs. Two do not, and `docs/api/coupled-repairs.txt` says why: a
compression spring pulls one `free_length` both ways, and a lighting installation's
power-density solve holds fixed the very luminaire count the illuminance repair moves.
"""

from __future__ import annotations

import inspect
import re
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "tests"))

_LEDGER = _REPO / "docs" / "api" / "coupled-repairs.txt"

#: The required factors the sweep screens at, as the round trip does.
_REQUIRED = (3.0, 6.0, 20.0)

#: What the sweep reaches. A floor, so it cannot agree with itself by reaching nothing --
#: and then an equality, because three pieces of prose state these as exact figures (this
#: docstring, the ledger's header, and docs/repair-feedback.md). A floor that tolerates
#: growth under a sentence that asserts a value is a sentence nothing holds: the sweep could
#: reach 35 cards and all three would go on saying 32, with every gate green.
_CARDS = 32
_ELEMENTS = 13
_REPAIRS = 46

#: The page that states the figures outside the ledger.
_PAGE = _REPO / "docs" / "repair-feedback.md"

#: Every ledger entry's reason has to be a reason.
_REASON_FLOOR = 240


def _ledger() -> dict[tuple[str, str], str]:
    """``(subject, lever or check) -> reason``, read from the committed page."""
    entries: dict[tuple[str, str], str] = {}
    key: tuple[str, str] | None = None
    for line in _LEDGER.read_text(encoding="utf-8").splitlines():
        # The section heading goes FIRST. It used to sit after the comment branch, where
        # `##` had already matched `#`, so the reset never ran and a reason written under a
        # new heading would have attached to the entry above it, across the boundary.
        if line.startswith("##"):
            key = None
            continue
        if line.startswith("#") or not line.strip():
            continue
        if line.startswith("    "):
            assert key is not None, f"an indented reason before any entry: {line!r}"
            entries[key] = f"{entries[key]} {line.strip()}".strip()
        else:
            # Refused rather than read as `(the whole line, "")`: an entry written without
            # its separator is a line nobody can act on, and the stale half of the gate
            # would report it as a coupling that no longer exists rather than as a typo.
            assert "|" in line, (
                f"a ledger entry this cannot read: {line!r}. An entry is "
                "`subject | lever or check` with its reason indented beneath"
            )
            left, _, right = line.partition("|")
            key = (left.strip(), right.strip())
            entries[key] = ""
    return entries


def _governing_set(card, document, placer):
    """``(document with every governing repair applied, the levers that got a value)``."""
    moved = document
    placed: dict[str, object] = {}
    for hint in card.governing_repairs()[0]:
        if hint.corrective_value is None:
            continue
        stepped = placer(moved, hint.parameter, hint.corrective_value, hint.unit)
        if stepped is not None:
            moved = stepped
            placed[hint.parameter] = hint
    return moved, placed


def test_a_cards_governing_repairs_clear_every_check_they_carry_a_value_for() -> None:
    from anvilate.scorecard import CheckStatus
    from anvilate.screening import element_registry
    from test_element_zero_sweep import _corpus
    from test_repair_round_trip import _with

    ledger = _ledger()
    registry = element_registry()
    cards = 0
    repairs = 0
    elements: set[str] = set()
    contested: set[tuple[str, str]] = set()
    unresolved: set[tuple[str, str]] = set()
    detail: list[str] = []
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
            hinted = [e for e in card.entries if e.repair_hint is not None]
            if len(hinted) < 2:
                continue
            for parameter in card.governing_repairs()[1]:
                contested.add((element_type, parameter))
            moved, placed = _governing_set(card, document, _with)
            if not placed:
                continue
            cards += 1
            elements.add(element_type)
            try:
                again = screen(model.model_validate(moved), **keywords)
            except (ValueError, LookupError) as refusal:
                unresolved.add((element_type, "the element refuses the governing set"))
                detail.append(f"{element_type} at {required:g}: {refusal}")
                continue
            repairs += len(placed)
            by_name = {e.name: e for e in again.entries}
            for entry in hinted:
                if entry.status is not CheckStatus.FAIL:
                    continue
                if entry.repair_hint.parameter not in placed:
                    continue  # contested, or its governing hint is directional
                after = by_name.get(entry.name)
                if after is None or after.status is not CheckStatus.FAIL:
                    continue
                unresolved.add((element_type, entry.name))
                detail.append(
                    f"{element_type} / {entry.name} at {required:g}: "
                    f"{entry.safety_factor:.3g} became {after.safety_factor:.3g}"
                )

    listed = set(ledger)
    assert contested | unresolved == listed, (
        "the ledger of couplings disagrees with the sweep.\n  measured but unlisted: "
        f"{sorted((contested | unresolved) - listed)}\n  listed but no longer coupled: "
        f"{sorted(listed - (contested | unresolved))}\n  measured: {sorted(detail)}\n"
        "A card's repairs are what a caller applies. An unlisted coupling is a set of "
        "repairs that undo each other with nothing written down; a listed one that no "
        "longer couples is a reason that has outlived its defect -- take the line out"
    )
    assert cards >= _CARDS, f"only {cards} multi-lever cards were reached, under {_CARDS}"
    assert len(elements) >= _ELEMENTS, f"only {len(elements)} element types were reached"
    assert repairs >= _REPAIRS, f"only {repairs} governing repairs were applied"
    assert (cards, len(elements), repairs) == (_CARDS, _ELEMENTS, _REPAIRS), (
        f"the sweep now reaches {cards} cards over {len(elements)} element types with "
        f"{repairs} repairs, and the figures written down are {_CARDS}, {_ELEMENTS} and "
        f"{_REPAIRS}. Update the constants above, this module's docstring, the header of "
        f"{_LEDGER.name}, and the sentence in {_PAGE.name}: each states a value, so a floor "
        "is not enough to keep them true"
    )
    page = _PAGE.read_text(encoding="utf-8")
    assert f"{cards} multi-lever cards across {len(elements)} element types" in page, (
        f"{_PAGE.name} states a different pair of figures from the sweep's"
    )


def test_every_coupling_in_the_ledger_names_both_checks_it_is_between() -> None:
    """A coupling is between two checks, and a reason that names one explains nothing."""
    ledger = _ledger()
    assert ledger, "the ledger is empty; so is the claim this gate makes"
    for (subject, lever), reason in sorted(ledger.items()):
        assert len(reason) >= _REASON_FLOOR, (
            f"{subject} | {lever}: the reason is {len(reason)} characters, under the "
            f"{_REASON_FLOOR} this page holds. A coupling needs the two checks, the "
            "quantity they share and what applying both leaves behind"
        )
        quoted = re.findall(r"`([^`]+)`", reason)
        named = [one for one in quoted if " " in one or "-" in one]
        assert len(named) >= 2, (
            f"{subject} | {lever}: the reason quotes {quoted}, which does not name two "
            "checks. Say which two pull against each other, by the names on the card"
        )


def test_governing_repairs_takes_the_value_that_satisfies_both() -> None:
    """The rule, on a card built here: largest to increase, smallest to decrease."""
    from anvilate.scorecard import CheckStatus, Direction, RepairHint, Scorecard, ScorecardEntry

    def entry(name: str, hint: RepairHint) -> ScorecardEntry:
        return ScorecardEntry.from_safety_factor(name, computed=1.0, required=2.0, repair_hint=hint)

    bigger = RepairHint.solved("thickness", direction=Direction.INCREASE, value=28.0, unit="mm")
    smaller = RepairHint.solved("thickness", direction=Direction.INCREASE, value=13.0, unit="mm")
    card = Scorecard(entries=(entry("bending", bigger), entry("flatness", smaller)))
    assert card.entries[0].status is CheckStatus.FAIL
    governing, contested = card.governing_repairs()
    assert [h.corrective_value for h in governing] == [bigger.corrective_value]
    assert contested == ()

    # Downward, the smallest value is the one that satisfies both.
    low = RepairHint.solved("stress", direction=Direction.DECREASE, value=4.0, unit="MPa")
    high = RepairHint.solved("stress", direction=Direction.DECREASE, value=9.0, unit="MPa")
    down = Scorecard(entries=(entry("a", high), entry("b", low)))
    assert [h.corrective_value for h in down.governing_repairs()[0]] == [low.corrective_value]

    # A directional hint governs over a solved one: it says no single value reaches.
    vague = RepairHint.directional("thickness", direction=Direction.INCREASE)
    mixed = Scorecard(entries=(entry("a", bigger), entry("b", vague)))
    assert mixed.governing_repairs()[0] == (vague,)

    # Opposite directions have no governing value, and none is invented.
    shorter = RepairHint.solved("free_length", direction=Direction.DECREASE, value=90.0, unit="mm")
    longer = RepairHint.solved("free_length", direction=Direction.INCREASE, value=310.0, unit="mm")
    spring = Scorecard(entries=(entry("buckling", shorter), entry("clearance", longer)))
    assert spring.governing_repairs() == ((), ("free_length",))

    # One lever each passes straight through, in the card's own reading order.
    other = RepairHint.solved("width", direction=Direction.INCREASE, value=50.0, unit="mm")
    plain = Scorecard(entries=(entry("a", bigger), entry("b", other)))
    assert plain.governing_repairs() == ((bigger, other), ())


def test_the_spring_is_the_contested_case_the_ledger_names() -> None:
    """The real card behind the ledger's first entry, so the rule is not only synthetic."""
    from anvilate.packs.machinery import HelicalCompressionSpring, screen_compression_spring

    spring = HelicalCompressionSpring.model_validate(
        {
            "wire_diameter": {"magnitude": 3.0, "unit": "mm"},
            "mean_coil_diameter": {"magnitude": 24.0, "unit": "mm"},
            "free_length": {"magnitude": 200.0, "unit": "mm"},
            "active_coils": 20.0,
            "total_coils": 22.0,
            "operating_force": {"magnitude": 120.0, "unit": "N"},
            "allowable_shear_stress": {"magnitude": 700.0, "unit": "MPa"},
            "shear_modulus": {"magnitude": 79.3, "unit": "GPa"},
            "elastic_modulus": {"magnitude": 207.0, "unit": "GPa"},
            "end_condition_constant": 0.5,
        }
    )
    card = screen_compression_spring(spring, required_safety_factor=6.0)
    pulls = {e.repair_hint.direction for e in card.entries if e.repair_hint is not None}
    assert len(pulls) == 2, "the spring no longer pulls its free length both ways"
    governing, contested = card.governing_repairs()
    assert contested == ("free_length",)
    assert all(hint.parameter != "free_length" for hint in governing)


def test_a_card_with_no_repairs_has_no_governing_repairs() -> None:
    from anvilate.scorecard import Scorecard, ScorecardEntry

    passing = Scorecard(
        entries=(ScorecardEntry.from_safety_factor("bending", computed=3.0, required=2.0),)
    )
    assert passing.repair_hints() == ()
    assert passing.governing_repairs() == ((), ())


@pytest.mark.parametrize("page", [_LEDGER])
def test_the_ledger_is_committed_and_names_its_gate(page: Path) -> None:
    text = page.read_text(encoding="utf-8")
    assert "tests/test_governing_repairs.py" in text
    assert f"{_CARDS} multi-lever cards" in text
    assert f"{_ELEMENTS} element types" in text


def test_a_journeys_steps_never_set_one_lever_twice() -> None:
    """The defect in the form a caller actually meets it.

    `next_steps` is what an agent follows: a `set` step per failing check, in card order.
    Ten (element, lever) pairs in the corpus got two of them for one field, and in six the
    LAST one -- the value an agent that applies them in order keeps -- was the smaller,
    undoing the repair it had just made. The steps are one per lever now.
    """
    from anvilate.journey import next_steps
    from anvilate.screening import element_registry
    from test_element_zero_sweep import _corpus

    registry = element_registry()
    cards = 0
    multi = 0
    clashes: list[str] = []
    for _label, element_type, document in _corpus():
        model, screen = registry[element_type]
        if "required_safety_factor" not in inspect.signature(screen).parameters:
            continue
        for required in _REQUIRED:
            try:
                card = screen(model.model_validate(document), required_safety_factor=required)
            except (ValueError, LookupError):
                continue
            cards += 1
            written: dict[str, list[str]] = {}
            for step in next_steps(card, document=document):
                arguments = dict(step.arguments)
                if "set" in arguments:
                    written.setdefault(str(arguments["set"]), []).append(str(arguments["to"]))
            for lever, values in written.items():
                if len(values) > 1:
                    clashes.append(f"{element_type} at {required:g}: {lever} <- {values}")
            if any(len(v) == 1 for v in written.values()) and len(written) > 1:
                multi += 1
    assert not clashes, (
        f"{len(clashes)} journeys tell the caller to set one lever to two values:\n  "
        + "\n  ".join(sorted(clashes))
        + "\nA step list is applied in order, so the last value is the one that survives "
        "-- and it is not the governing one. Emit the governing repair, not one per check"
    )
    assert cards >= 120, f"only {cards} cards reached next_steps"
    assert multi >= 12, f"only {multi} journeys named more than one lever at all"


def test_a_contested_lever_is_one_step_that_names_both_checks() -> None:
    """The spring's journey, which must not tell the caller to set the free length at all."""
    from anvilate.journey import next_steps
    from anvilate.packs.machinery import HelicalCompressionSpring, screen_compression_spring

    document = {
        "wire_diameter": {"magnitude": 3.0, "unit": "mm"},
        "mean_coil_diameter": {"magnitude": 24.0, "unit": "mm"},
        "free_length": {"magnitude": 200.0, "unit": "mm"},
        "active_coils": 20.0,
        "total_coils": 22.0,
        "operating_force": {"magnitude": 120.0, "unit": "N"},
        "allowable_shear_stress": {"magnitude": 700.0, "unit": "MPa"},
        "shear_modulus": {"magnitude": 79.3, "unit": "GPa"},
        "elastic_modulus": {"magnitude": 207.0, "unit": "GPa"},
        "end_condition_constant": 0.5,
    }
    card = screen_compression_spring(
        HelicalCompressionSpring.model_validate(document), required_safety_factor=6.0
    )
    steps = next_steps(card, document=document)
    assert not any("free_length" in str(dict(s.arguments).get("set", "")) for s in steps), (
        "the journey sets a free length that one of the two checks will refuse"
    )
    resolve = [s for s in steps if "resolve" in str(dict(s.arguments).get("change", ""))]
    assert len(resolve) == 1, f"expected one resolve step, got {[dict(s.arguments) for s in steps]}"
    assert "solid-height clearance" in resolve[0].reason
    assert "lateral buckling" in resolve[0].reason
    assert "no value of" in resolve[0].reason


def test_a_contested_lever_whose_other_hint_is_directional_still_gets_one_step() -> None:
    """The corpus has no card like this, and the guard for it would be untested without one.

    A contested parameter is two checks pulling apart, and one of the two can be directional
    -- a hint with a direction and no value. That entry falls through to the loop that emits
    "increase <lever>", which is the very move the other check refuses. Dropping the
    contested guard there passes every other test in this file.
    """
    from anvilate.journey import next_steps
    from anvilate.scorecard import Direction, RepairHint, Scorecard, ScorecardEntry

    def entry(name: str, hint: RepairHint) -> ScorecardEntry:
        return ScorecardEntry.from_safety_factor(name, computed=1.0, required=2.0, repair_hint=hint)

    up = RepairHint.directional("free_length", direction=Direction.INCREASE)
    down = RepairHint.solved("free_length", direction=Direction.DECREASE, value=90.0, unit="mm")
    card = Scorecard(entries=(entry("clearance", up), entry("buckling", down)))
    assert card.governing_repairs() == ((), ("free_length",))
    steps = next_steps(card)
    moves = [str(dict(s.arguments).get("change", "")) for s in steps]
    assert "increase free_length" not in moves, (
        "the journey tells the caller to increase a lever another failing check wants "
        "decreased: " + repr(moves)
    )
    assert [m for m in moves if m.startswith("resolve")] == ["resolve free_length"]


def _two_lever_report():
    """A report over a card whose two failing checks name one lever with two values."""
    from anvilate.report import CalculationReport, ReportSection
    from anvilate.scorecard import Direction, RepairHint, ScorecardEntry

    def entry(name: str, hint: RepairHint) -> ScorecardEntry:
        return ScorecardEntry.from_safety_factor(name, computed=1.0, required=2.0, repair_hint=hint)

    bending = RepairHint.solved("thickness", direction=Direction.INCREASE, value=28.0, unit="mm")
    flatness = RepairHint.solved("thickness", direction=Direction.INCREASE, value=13.0, unit="mm")
    entries = (entry("manway plate bending", bending), entry("manway flatness", flatness))
    report = CalculationReport(
        title="cover plate",
        sections=tuple(ReportSection(entry=one) for one in entries),
    )
    assert report.scorecard().entries == entries
    return report


def test_the_report_says_what_to_change_once_per_lever() -> None:
    """The per-check repair lines stay; the summary adds the one value that covers them.

    Each failing section prints its own repair, on its own page, and a reviewer reading
    28.6 mm under one check and 13.2 mm under another has no way to tell which to cut to.
    """
    report = _two_lever_report()
    text = report.to_text()
    assert "repair: increase thickness to 28" in text  # under the bending section
    assert "repair: increase thickness to 13" in text  # under the flatness section
    summary = text.split("Margin summary")[1]
    assert "to repair: increase thickness to 28" in summary
    assert "13" not in summary.split("to repair:")[1].split("\n")[0], (
        "the summary names the smaller value, which does not satisfy both checks"
    )
    assert summary.count("to repair:") == 1, "one line per lever, not one per check"


def test_both_renderings_of_the_report_carry_the_same_repairs() -> None:
    """A summary correct in the text and missing from the HTML is the older bug here."""
    report = _two_lever_report()
    html = report.to_html()
    assert '<ul class="repairs">' in html
    assert "to repair: increase thickness to 28" in html
    for line in report._repair_lines():
        assert line in report.to_text(), line
        assert line in html, line


def test_a_clean_report_gains_no_repair_block() -> None:
    from anvilate.report import CalculationReport, ReportSection
    from anvilate.scorecard import ScorecardEntry

    report = CalculationReport(
        title="plate",
        sections=(
            ReportSection(
                entry=ScorecardEntry.from_safety_factor("bending", computed=3.0, required=2.0)
            ),
        ),
    )
    assert report._repair_lines() == ()
    assert "to repair:" not in report.to_text()
    assert 'class="repairs"' not in report.to_html()


def test_a_contested_lever_is_named_in_the_report_as_having_no_value() -> None:
    from anvilate.report import CalculationReport, ReportSection
    from anvilate.scorecard import Direction, RepairHint, ScorecardEntry

    def entry(name: str, hint: RepairHint) -> ScorecardEntry:
        return ScorecardEntry.from_safety_factor(name, computed=1.0, required=2.0, repair_hint=hint)

    longer = RepairHint.solved("free_length", direction=Direction.INCREASE, value=310.0, unit="mm")
    shorter = RepairHint.solved("free_length", direction=Direction.DECREASE, value=90.0, unit="mm")
    report = CalculationReport(
        title="spring",
        sections=(
            ReportSection(entry=entry("solid-height clearance", longer)),
            ReportSection(entry=entry("lateral buckling", shorter)),
        ),
    )
    (line,) = report._repair_lines()
    assert line.startswith("no single value of free_length")
    assert "solid-height clearance wants it increased" in line
    assert "lateral buckling wants it decreased" in line
    assert line in report.to_text() and line in report.to_html()
    assert "to repair:" not in report.to_text()


#: What the prose about this defect claims, measured. A count written in a sentence has no
#: gate unless something recomputes it: the first draft of these pages said "six of the
#: ten", which was read off a probe that printed one required factor per pair and never
#: checked the others.
_LAST_IS_NOT_GOVERNING = (5, 11)


def test_the_count_the_pages_quote_is_the_count_the_corpus_holds() -> None:
    """How often the old per-check emission ended on the wrong value, pinned.

    Measured from the card, not from `next_steps`, so it still measures the defect after
    the surface that had it was fixed: the entries that name one lever, in card order,
    and whether the LAST of them carries the governing value. The claim the pages make is
    about the value a caller keeps, and a step list is applied in order.
    """
    from anvilate.scorecard import CheckStatus, Direction
    from anvilate.screening import element_registry
    from test_element_zero_sweep import _corpus

    registry = element_registry()
    pairs: dict[tuple[str, str], list[bool]] = {}
    for _label, element_type, document in _corpus():
        model, screen = registry[element_type]
        if "required_safety_factor" not in inspect.signature(screen).parameters:
            continue
        for required in _REQUIRED:
            try:
                card = screen(model.model_validate(document), required_safety_factor=required)
            except (ValueError, LookupError):
                continue
            claims: dict[str, list] = {}
            for entry in card.entries:
                hint = entry.repair_hint
                if entry.status is CheckStatus.FAIL and hint and hint.corrective_value is not None:
                    claims.setdefault(hint.parameter, []).append(hint)
            for lever, hints in claims.items():
                values = [hint.corrective_value for hint in hints]
                if len(values) < 2 or len({round(v, 9) for v in values}) == 1:
                    continue
                pick = max if hints[0].direction is Direction.INCREASE else min
                pairs.setdefault((element_type, lever), []).append(values[-1] == pick(values))

    wrong_pairs = sum(1 for landings in pairs.values() if not all(landings))
    wrong_cases = sum(1 for landings in pairs.values() for ok in landings if not ok)
    assert len(pairs) == 10, f"{len(pairs)} levers are claimed twice on one card, not 10"
    assert (wrong_pairs, wrong_cases) == _LAST_IS_NOT_GOVERNING, (
        f"the corpus now ends on the wrong value in {wrong_pairs} pairs and {wrong_cases} "
        f"cases, against the {_LAST_IS_NOT_GOVERNING} docs/repair-feedback.md, "
        "docs/contributing-analysis.md and docs/api/coupled-repairs.txt quote. Re-measure "
        "and rewrite the sentences, or the pages are telling a reader a number nothing holds"
    )


def test_the_pages_quote_that_count_in_words() -> None:
    """The gate above is worth nothing if no page still says the number."""
    quoting = [
        _REPO / "docs" / "repair-feedback.md",
        _REPO / "docs" / "contributing-analysis.md",
        _LEDGER,
    ]
    # Whitespace-insensitive: two of the three pages wrap the phrase across a line, and a
    # gate that a reflow can break teaches the next author to delete it.
    said = [
        p
        for p in quoting
        if "five of the ten" in re.sub(r"[\s#]+", " ", p.read_text(encoding="utf-8"))
    ]
    assert len(said) == len(quoting), (
        "these pages no longer say 'five of the ten': "
        f"{[p.name for p in quoting if p not in said]}. A pinned count whose prose has moved "
        "on pins nothing"
    )


def test_every_solved_step_carries_the_provenance_of_the_value_it_sets() -> None:
    """The step the caller acts on says why its value is the value.

    The provenance was reaching the structured card and nowhere else, and two hints now
    name what a catalogue lists beside a solved value -- *ISO 54:1996 series I lists 5 mm
    next* for a module, *ISO 261 lists M27 next* for a bolt. A step reading only "set
    module = 4.505 mm" was the one place a reader could not see it.

    The ceiling is here too. `reason` is a cited field, so construction is refused past
    1,024 characters -- far past the point where a step stops being readable. 235 is the
    longest the corpus holds.
    """
    from anvilate.journey import next_steps
    from anvilate.screening import element_registry
    from test_element_zero_sweep import _corpus

    registry = element_registry()
    steps = 0
    longest = 0
    silent: list[str] = []
    for _label, element_type, document in _corpus():
        model, screen = registry[element_type]
        if "required_safety_factor" not in inspect.signature(screen).parameters:
            continue
        for required in _REQUIRED:
            try:
                card = screen(model.model_validate(document), required_safety_factor=required)
            except (ValueError, LookupError):
                continue
            # Every provenance offered for a lever, not one: where two checks claim the
            # same lever, `governing_repairs` collapses them and the step carries the
            # governing hint's own sentence, which is not always the last one declared.
            stated: dict[str, set[str]] = {}
            for entry in card.entries:
                hint = entry.repair_hint
                if hint is not None and hint.provenance:
                    stated.setdefault(hint.parameter, set()).add(hint.provenance)
            for step in next_steps(card, document=document):
                lever = dict(step.arguments).get("set")
                if lever is None:
                    continue
                steps += 1
                longest = max(longest, len(step.reason))
                parameter = str(lever).rsplit(".", 1)[-1]
                offered = stated.get(parameter)
                if offered and not any(step.reason.endswith(f" -- {why}") for why in offered):
                    silent.append(f"{element_type} at {required:g}: {parameter}")
    assert not silent, (
        f"{len(silent)} solved steps do not carry the provenance of the hint they apply:\n  "
        + "\n  ".join(sorted(set(silent)))
        + "\nA value with no reason beside it is one the caller can only take on trust"
    )
    assert steps >= 70, f"only {steps} solved steps reached next_steps"
    assert longest <= 400, (
        f"the longest step reason is now {longest} characters. `reason` is refused past "
        "1,024, which is far past the point where a step stops being read; keep the "
        "provenance a clause and not a paragraph"
    )
