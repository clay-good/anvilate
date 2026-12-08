"""Every committed ledger, attacked from the direction its own gate does not come from.

A ledger here is a file under `docs/api/` that records debt or a decision, with a test that
reads it: an unlisted case fails, and a listed case that is no longer debt fails too. That
is the gate. What nothing asked was whether the READER can be fooled — whether a line a
parser cannot make sense of is refused, or quietly absorbed into something else.

The sweep that asked it appended one spurious entry to each of the 29 ledgers and ran the
tests that name it. Twenty-six caught it. The three that did not are the subject of this
file, and two were real:

- `citation-authorities.txt` took a new token in silence. The citation gate matches a token
  as a SUBSTRING of a docstring, so an uncredited token is a word that satisfies the gate
  the first time anybody writes it. Seven tokens on the list credited nothing at all.
- `module-cited-symbols.txt` took a new line in silence, and its own header says it "should
  shrink, never grow". Reading it the other way found twenty entries that are no longer
  debt: the symbol names its source in its own docstring now and the line was never struck.
- `split-sign-decisions.txt` *looked* safe and was not. Its parser read a top-level line
  only when a `|` was in it, and let every other one fall through to the reason branch, so a
  key written without its separator became 102 characters of the PREVIOUS entry's reason.
  Sixteen entries in, sixteen entries out, both halves of the gate green, and one entry
  wearing somebody else's reason.

Both of those two gates are in their own files. What is here is the property, held over
every parser of that shape, so the next ledger written in it starts gated: a line the parser
cannot read is REFUSED, and parsing a file with one appended does not change anything the
parser read from the file without it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "tests"))

#: Every ledger read as `key line` + indented reason, with the module and function that
#: reads it. Keyed by the ledger so a reader can see which file each gate is for.
#: ledger, reader module, reader function, a well-formed spare key, a malformed one.
_KEYED_LEDGERS = (
    (
        "docs/api/split-sign-decisions.txt",
        "test_split_sign_decisions",
        "_ledger",
        "zzz_nonexistent | zzz_argument",
        "zzz_nonexistent_entry_with_no_separator",
    ),
    (
        "docs/api/coupled-repairs.txt",
        "test_governing_repairs",
        "_ledger",
        "zzz_nonexistent | zzz_check",
        "zzz_nonexistent_entry_with_no_separator",
    ),
    (
        "docs/api/unconverted-dimensions.txt",
        "test_readers_units",
        "_unconverted",
        "[zzz_nonexistent_dimension]",
        "zzz_nonexistent_dimension_without_its_brackets",
    ),
)


def _reader(module_name: str, function: str):
    import importlib

    return getattr(importlib.import_module(module_name), function)


@pytest.mark.parametrize(
    ("ledger", "module_name", "function", "spare", "malformed"), _KEYED_LEDGERS
)
def test_a_ledger_line_its_parser_cannot_read_is_refused(
    ledger: str, module_name: str, function: str, spare: str, malformed: str
) -> None:
    """A malformed entry fails the run rather than joining the entry above it."""
    path = _REPO / ledger
    read = _reader(module_name, function)
    original = path.read_text(encoding="utf-8")
    takes_text = read.__code__.co_argcount == 1
    before = dict(read(original) if takes_text else read())
    assert before, f"{ledger} parsed to nothing, so this proves nothing"

    added = f"{original.rstrip()}\n{malformed}\n    A reason beneath it.\n"
    path.write_text(added, encoding="utf-8")
    try:
        with pytest.raises(AssertionError):
            read(added) if takes_text else read()
    finally:
        path.write_text(original, encoding="utf-8")

    # And the file is back as it was, so a failure here cannot leave the ledger edited.
    assert path.read_text(encoding="utf-8") == original


@pytest.mark.parametrize(
    ("ledger", "module_name", "function", "spare", "malformed"), _KEYED_LEDGERS
)
def test_a_trailing_entry_does_not_change_what_came_before_it(
    ledger: str, module_name: str, function: str, spare: str, malformed: str
) -> None:
    """The property the absorbed line broke: an added entry adds, and nothing else.

    `split-sign-decisions` failed this before the fix — the malformed key's reason landed on
    the last real entry, which is the shape of defect that reads as a correct ledger. A
    WELL-FORMED trailing entry is used here, because that is the case a parser must get
    right rather than refuse.
    """
    path = _REPO / ledger
    read = _reader(module_name, function)
    original = path.read_text(encoding="utf-8")
    takes_text = read.__code__.co_argcount == 1
    before = dict(read(original) if takes_text else read())

    added = (
        f"{original.rstrip()}\n{spare}\n    A reason for an entry nobody put here, written "
        "long enough to clear any floor there may be on one.\n"
    )
    path.write_text(added, encoding="utf-8")
    try:
        after = dict(read(added) if takes_text else read())
    finally:
        path.write_text(original, encoding="utf-8")

    assert len(after) == len(before) + 1, (
        f"appending one entry to {ledger} changed the entry COUNT by "
        f"{len(after) - len(before)}, so the parser is merging or dropping entries"
    )
    for key, reason in before.items():
        assert after[key] == reason, (
            f"appending an entry to {ledger} changed what {key} says. A line the parser "
            "mis-reads is absorbed into its neighbour, and the ledger then reads as a "
            "correct file with one entry wearing another's reason"
        )


def test_a_section_heading_ends_the_entry_above_it() -> None:
    """`coupled-repairs.txt` is written in sections, and the reset never ran.

    The parser tested `line.startswith("##")` after it had already skipped every line
    starting with `#`, so the branch was unreachable: a `key = None` that could not happen.
    Nothing had gone wrong yet, because no reason is written directly under a heading today.
    What it meant was that the next one would attach to the entry in the section above it —
    a reason filed under the wrong decision, which is the one thing this ledger exists to
    get right.
    """
    from test_governing_repairs import _LEDGER, _ledger

    original = _LEDGER.read_text(encoding="utf-8")
    assert "\n## " in original, "the ledger no longer has sections, so this gate has no subject"
    before = _ledger()
    _LEDGER.write_text(
        f"{original.rstrip()}\n\n## A heading for a section with nothing under it yet\n"
        "    A reason written under the heading and under no entry.\n",
        encoding="utf-8",
    )
    try:
        with pytest.raises(AssertionError):
            _ledger()
    finally:
        _LEDGER.write_text(original, encoding="utf-8")
    assert _ledger() == before
