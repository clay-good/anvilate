"""The documents a reader copies, corrupted the way a person corrupts them.

Thirty-four spec documents ship under `examples/`. The README tells a reader to run one, and
`test_element_sign_sweep.py` sweeps the element corpus in
`src/anvilate/packs/element_examples.json` -- a different artifact. Nothing swept the shipped
documents themselves, which are the ones somebody edits.

`screen_spec` answers a bad element parameter with a NOT_EVALUATED entry rather than a raised
refusal, which is the library's contract: it declines instead of guessing. A decline that
does not say WHICH field is wrong leaves a reader with a document and no line to look at, so
each of 767 ordinary corruptions has to come back naming the field it touched.

Three answers are allowed, and the third is the only one that needs a list:

1. a NOT_EVALUATED entry whose detail names the corrupted field -- what almost all of them do;
2. a decline for a reason the document itself explains: five of these documents state no
   `constraints.min_safety_factor`, so every screen of them declines on that ground before
   it reads a parameter. That is read off the document, not off the message, so it cannot
   excuse a decline that happens for some other reason;
3. a field whose SIGN carries no information, declared with its cause in
   `test_element_sign_sweep._DIRECTION_FREE` and imported from there rather than restated. A
   lifting lug's load is the live example: negating it changes nothing because a pin load is
   along the lug's axis whichever way the scalar is written, and the padeye still passes at
   -61 kN. The declaration is the reason that is not a defect.
"""

from __future__ import annotations

import copy
from pathlib import Path

import yaml

from anvilate.screening import element_registry, screen_spec
from anvilate.spec.validate import SpecValidationError, parse_spec
from test_element_sign_sweep import _DIRECTION_FREE

_REPO = Path(__file__).resolve().parents[1]


def _documents() -> list[Path]:
    """Every shipped spec document, wherever it sits.

    Two explicit globs -- `*.spec.yaml` and `parts/*.spec.yaml` -- reached 34 of the 36 and
    silently skipped `context/plate_from_drawing.spec.yaml` and
    `third_party_module/hanger_rod.spec.yaml`, which are exactly the two that exercise
    something the others do not. A directory list is a claim about the tree; `rglob` is the
    tree.
    """
    return sorted((_REPO / "examples").rglob("*.spec.yaml"))


def _corruptions(value: object):
    """What a person actually gets wrong in one field of a YAML document."""
    if isinstance(value, dict) and "magnitude" in value:
        yield "negative magnitude", {**value, "magnitude": -abs(value["magnitude"]) - 1.0}
        yield "misspelled unit", {**value, "unit": f"{value.get('unit', 'mm')}2"}
        yield "string magnitude", {**value, "magnitude": "lots"}
        yield "magnitude removed", {k: v for k, v in value.items() if k != "magnitude"}
    elif isinstance(value, bool):
        return
    elif isinstance(value, (int, float)):
        yield "negative number", -abs(value) - 1.0
        yield "string for a number", "lots"
    elif isinstance(value, str):
        yield "number for a string", 12345
    elif isinstance(value, list):
        yield "scalar for a list", 1


def _states_a_safety_factor(document: dict) -> bool:
    """Whether the document gives the figure every structural screen is judged against.

    Read from the DOCUMENT. Reading it from the decline's wording instead would let any
    message mentioning a safety factor excuse itself.
    """
    return bool((document.get("constraints") or {}).get("min_safety_factor"))


def _declines(card: object) -> list[object]:
    return [
        entry
        for entry in card.entries
        if getattr(entry.status, "value", entry.status) == "not_evaluated"
    ]


def _said(entry: object) -> str:
    """The sentence a reader sees under a declined entry.

    The field is `detail`. Reading `note`, which no entry has, found nothing on every one of
    147 declines and reported them all as saying nothing -- a detector that cannot pass.
    `test_a_declined_entry_says_something_under_detail` holds this to the model.
    """
    return f"{getattr(entry, 'detail', '') or ''} {entry.name}"


def _names_the_field(field: str, said: str) -> bool:
    """Whether a reader is told which field to fix."""
    return field in said


def _excused(*, states_a_safety_factor: bool, element_field: str, registered: bool = True) -> bool:
    """Whether a decline that does not name the field is accounted for anyway.

    These decisions live in a function because the SWEEP cannot exercise them: the library
    names the field everywhere, so the reporting branches never run, and disabling each of
    them passed every test -- surviving mutations of the same shape as a gate whose threshold
    no input touches. `test_the_excuses_are_pressed_from_both_sides` supplies the cases the
    library does not.

    Three excuses, each read off the DOCUMENT or the registry and never off the decline's
    wording, so none can absorb a decline that happened for a different reason:

    - `registered`: `third_party_module/hanger_rod.spec.yaml` declares `element_type:
      hanger_rod`, which a third-party module registers and a plain run does not have. The
      screen declines naming the element type and listing the 53 it does have, which is the
      right answer and says nothing about any field.
    - `states_a_safety_factor`: five documents state no `constraints.min_safety_factor`, so
      every screen of them declines on that ground before it reads a parameter.
    - `_DIRECTION_FREE`: a field whose sign carries no information, declared with its cause.
    """
    if not registered:
        return True
    if not states_a_safety_factor:
        return True
    return element_field in _DIRECTION_FREE


def test_the_excuses_are_pressed_from_both_sides():
    assert _names_the_field("width", "width must not be negative; got -301 mm")
    assert not _names_the_field("width", "the screen is judged against a safety factor")
    # A document stating no minimum safety factor declines before it reads a parameter.
    assert _excused(states_a_safety_factor=False, element_field="base_plate.width")
    # A field whose sign carries no information, declared with its cause elsewhere.
    assert _excused(states_a_safety_factor=True, element_field="lifting_lug.load")
    assert "lifting_lug.load" in _DIRECTION_FREE
    # And a field that is neither is not excused.
    assert not _excused(states_a_safety_factor=True, element_field="base_plate.width")
    assert not _excused(states_a_safety_factor=True, element_field="base_plate.not_a_field")
    # An element type no loaded module has registered declines before it reads a field.
    assert _excused(
        states_a_safety_factor=True, element_field="hanger_rod.diameter", registered=False
    )
    assert not _excused(
        states_a_safety_factor=True, element_field="hanger_rod.diameter", registered=True
    )


def test_a_declined_entry_says_something_under_detail():
    """The attribute this sweep reads, pinned to the model rather than to my memory of it."""
    document = yaml.safe_load((_REPO / "examples" / "base_plate.spec.yaml").read_text("utf-8"))
    document["element_params"]["width"]["magnitude"] = -301.0
    declined = _declines(screen_spec(parse_spec(document)))
    assert declined, "a negative width has to decline"
    assert "width" in _said(declined[0])
    assert not any(getattr(entry, "note", None) for entry in declined), (
        "an entry has acquired a `note`; this sweep reads `detail` and would now be "
        "reading only half of what a reader sees"
    )


def test_every_shipped_document_names_the_field_a_reader_broke():
    documents = _documents()
    assert len(documents) >= 36, f"only {len(documents)} shipped spec documents found"
    # Named, because the two a directory list missed are the interesting ones.
    found = {path.name for path in documents}
    assert {"plate_from_drawing.spec.yaml", "hanger_rod.spec.yaml"} <= found

    tried = 0
    kinds: set[str] = set()
    unnamed: list[str] = []
    answered: list[str] = []
    for path in documents:
        document = yaml.safe_load(path.read_text("utf-8"))
        parameters = document.get("element_params") or {}
        element = document.get("element_type")
        try:
            screen_spec(parse_spec(copy.deepcopy(document)))
        except Exception as refused:  # noqa: BLE001 - a document that cannot screen is skipped
            unnamed.append(f"{path.name}: the shipped document does not screen: {refused!r:.90}")
            continue
        for field, value in list(parameters.items()):
            for what, broken in _corruptions(value):
                tried += 1
                kinds.add(what)
                mutated = copy.deepcopy(document)
                mutated["element_params"][field] = broken
                try:
                    card = screen_spec(parse_spec(mutated))
                except SpecValidationError:
                    continue  # a raised refusal carries its own field paths
                declined = _declines(card)
                if not declined:
                    if f"{element}.{field}" in _DIRECTION_FREE:
                        continue
                    status = getattr(card.status, "value", card.status)
                    answered.append(f"{path.name} {field} ({what}): screened {status}")
                    continue
                if _excused(
                    states_a_safety_factor=_states_a_safety_factor(document),
                    element_field=f"{element}.{field}",
                    registered=element in element_registry(),
                ):
                    continue
                if not _names_the_field(field, " ".join(_said(e) for e in declined)):
                    unnamed.append(
                        f"{path.name} {field} ({what}): declined without naming the field — "
                        + " ".join(_said(entry) for entry in declined)[:100]
                    )

    # The floor first: a sweep that stopped corrupting would report nothing wrong. A count
    # alone is too loose -- dropping one of the four kinds entirely still cleared 600 -- so
    # every kind the ladder offers has to have been applied to something.
    assert tried > 600, f"only {tried} corruptions built; the sweep has stopped reaching them"
    # Written out, not read back from `_corruptions`. Deriving the expected set from the
    # ladder itself made the two agree however the ladder changed: dropping a kind dropped it
    # from both sides and the assertion held, which is a census regenerating its own answer.
    offered = {
        "negative magnitude",
        "misspelled unit",
        "string magnitude",
        "magnitude removed",
        "negative number",
        "string for a number",
        "number for a string",
        "scalar for a list",
    }
    assert kinds == offered, (
        f"these corruption kinds reached nothing: {sorted(offered - kinds)}; and these are "
        f"new and unaccounted for: {sorted(kinds - offered)}"
    )
    assert not answered, (
        "these corrupted documents screened to an answer; a field whose sign carries no "
        "information belongs in test_element_sign_sweep._DIRECTION_FREE with its cause:\n  "
        + "\n  ".join(answered)
    )
    assert not unnamed, (
        "these declined without naming the field a reader would have to fix:\n  "
        + "\n  ".join(unnamed)
    )
