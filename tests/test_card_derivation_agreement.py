"""The worked line under a card has to agree with the card.

`strength_scorecard` and `deflection_scorecard` screen the magnitude of what they are
handed, which is right: a reversed transverse load bends the beam just as hard, and five
element fields are declared direction-free on exactly that ground in
tests/test_element_sign_sweep.py. The derivation printed beneath the verdict went on
carrying the signed figure, so twenty-two cards in the element corpus contradicted
themselves once a signed field was negated — a deflection entry reading "deflection
2.963 mm vs limit 16.000 mm" above a worked line whose result was -2.96296 mm, a bending
card with a safety factor of 9.38 above a peak stress of -26.7 MPa, a plate bearing entry
at 0.67 above -375 MPa.

Nothing noticed, because each half was self-consistent: the card screened a magnitude and
the line substituted its own signed inputs correctly. The disagreement is only visible
between them.

Two ends hold it. A third was written and thrown away, which is worth recording: an entry
carrying a `comparison` states the figure it measured, so comparing that figure's sign with
the worked result's looked like a sharper check than this one. It cannot fail. Both numbers
are read from the same quantity -- `deflection_scorecard(deflection=result.max_deflection)`
and `result.deflection_derivation(...)` -- so they disagree only if someone takes the
magnitude of exactly one of them, which is not a mistake anybody makes. The contradiction is
between the worked result and the figure the card's DETAIL prints, and the detail prints a
magnitude; which is what the first end reads, from the other side.
"""

from __future__ import annotations

import copy
import inspect
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "tests"))

#: A card whose own reported figure is signed, and so whose worked result is too. One, and
#: it is not a demand: an NPSH margin of -1 m is a pump that cavitates, and the sign is the
#: answer. Listed with its reason so that a second one has to be argued for rather than
#: added. The list only comes down.
_SIGNED_RESULTS = {
    ("pump_duty", "NPSH margin"): (
        "a margin, not a demand: the available head minus the required head, and a negative "
        "one is cavitation. The card reports the same signed figure."
    ),
}

#: Floors. The sweep reaches what the corpus holds, so a harness that stopped building
#: cards would agree with itself about nothing at all.
_DERIVATIONS = 130
_FLIPPED_CARDS = 20


def _registry():
    from anvilate.screening import element_registry

    return element_registry()


def _screen_keywords(screen) -> dict:
    if "required_safety_factor" in inspect.signature(screen).parameters:
        return {"required_safety_factor": 2.0}
    return {}


def _documents() -> list[tuple[str, str, dict, str]]:
    """Each corpus element as declared, and once per signed field with that field negated."""
    from test_element_zero_sweep import _corpus

    registry = _registry()
    out: list[tuple[str, str, dict, str]] = []
    for label, element_type, document in _corpus():
        model, _screen = registry[element_type]
        out.append((label, element_type, document, "as declared"))
        for field in getattr(model, "signed_fields", ()):
            value = document.get(field)
            if not isinstance(value, dict) or "magnitude" not in value:
                continue
            flipped = copy.deepcopy(document)
            flipped[field]["magnitude"] = -value["magnitude"]
            out.append((label, element_type, flipped, f"{field} negated"))
    return out


def _cards() -> list[tuple[str, str, str, object]]:
    registry = _registry()
    cards = []
    for label, element_type, document, how in _documents():
        model, screen = registry[element_type]
        try:
            element = model.model_validate(document)
        except (ValueError, LookupError):
            continue
        try:
            card = screen(element, **_screen_keywords(screen))
        except (ValueError, LookupError):
            continue
        cards.append((label, element_type, how, card))
    return cards


def test_no_card_prints_a_negative_result_under_a_verdict_it_screened_as_a_size() -> None:
    """The first end: the worked result is a size wherever the card screens one."""
    negative: list[str] = []
    derivations = 0
    flipped = 0
    for label, element_type, how, card in _cards():
        if how != "as declared":
            flipped += 1
        for entry in card.entries:
            derivation = getattr(entry, "derivation", None)
            if derivation is None:
                continue
            derivations += 1
            magnitude = getattr(derivation.result.value, "magnitude", None)
            if magnitude is None or magnitude >= 0:
                continue
            if (element_type, entry.name) in _SIGNED_RESULTS:
                continue
            negative.append(
                f"{label} ({how}) / {entry.name}: the card's worked line ends at "
                f"{derivation.result.value}, under a verdict screened from its magnitude"
            )
    assert not negative, (
        f"{len(set(negative))} cards print a negative figure as the result of their own "
        "worked line while screening its magnitude above it:\n  "
        + "\n  ".join(sorted(set(negative)))
        + "\nEither the screen should compute the size it screens (see "
        "`_screened_magnitude` in anvilate.packs.structural), or the card's own reported "
        "figure is signed too and the pair belongs in _SIGNED_RESULTS with its reason"
    )
    assert derivations >= _DERIVATIONS, (
        f"only {derivations} derivations were reached, under the {_DERIVATIONS} this held "
        "before; the sweep has stopped finding its subject"
    )
    assert flipped >= _FLIPPED_CARDS, f"only {flipped} sign-flipped cards were built"


def test_a_screen_that_accepts_its_element_returns_a_card() -> None:
    """The third end: the verdict is not lost on the way out.

    A repair hint runs only on a FAILING entry, so it is reached by no card the corpus
    screens as declared. `screen_welded_connection` asked `fillet_weld_leg_for_load` for the
    leg that would meet the margin -- and that inverse refuses a non-positive force, so a
    weld that failed under a reversed load raised out of the screen instead of reporting the
    FAIL its own card had already reached, with the repair beside it. Each signed field is
    negated and scaled to drive the limit states hard, which is what reaches the hints.
    """
    registry = _registry()
    from test_element_zero_sweep import _corpus

    raised: dict[tuple[str, str, float], str] = {}
    screened = 0
    for _label, element_type, document in _corpus():
        model, screen = registry[element_type]
        keywords = _screen_keywords(screen)
        for field in getattr(model, "signed_fields", ()):
            value = document.get(field)
            if not isinstance(value, dict) or "magnitude" not in value:
                continue
            for factor in (-1.0, -50.0, 50.0):
                moved = copy.deepcopy(document)
                moved[field]["magnitude"] = value["magnitude"] * factor
                try:
                    element = model.model_validate(moved)
                except (ValueError, LookupError):
                    continue  # the element refuses it, which is a sentence the user reads
                try:
                    screen(element, **keywords)
                except (ValueError, LookupError) as refusal:
                    raised.setdefault(
                        (element_type, field, factor), f"{type(refusal).__name__}: {refusal}"
                    )
                else:
                    screened += 1
    assert not raised, (
        "these screens accepted the element and then refused, losing the verdict they had "
        "reached:\n  "
        + "\n  ".join(
            f"{key[0]}.{key[1]} x{key[2]:g}: {why}" for key, why in sorted(raised.items())
        )
        + "\nA screen reads what its element declares; what it cannot use, the element "
        "should refuse at validation, where the field can be named with its own remedy"
    )
    assert screened >= 60, f"only {screened} screens ran, so the sweep proves little"
