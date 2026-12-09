"""The ledger of refusal expectations that do not say which refusal they expect.

``pytest.raises(ValueError)`` passes on any ValueError. This library raises hundreds of
them, so a bare expectation cannot tell the guard it is about from a different guard, from a
typo in the test's own setup, or from a refusal added later in the same call -- the test
goes green either way, which is the shape of a check that has stopped checking.

This ledger counts the bare ones per file, so the suite has a meter on its own refusal
tests: a new one fails, and so does a file that paid its sites off without lowering its
line.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

from conftest import parsed_source

_ROOT = Path(__file__).parents[1]
_LEDGER = _ROOT / "docs/api/unmatched-refusal-expectations.txt"

#: Exception classes general enough that naming one says nothing about which refusal fired.
#: A narrow class is its own message -- ``UnknownProfileError`` or ``NetworkAttempted`` can
#: only come from one place -- so those expectations are not counted.
_BROAD = {
    "ValueError",
    "ValidationError",
    "RefusalError",
    "KeyError",
    "Exception",
    "TypeError",
    "ArithmeticError",
    "LookupError",
}


def _is_broad(expression: str) -> bool:
    """True when every class in ``expression`` (one, or a tuple of them) is broad."""
    names = {name.strip() for name in expression.strip("()").split(",") if name.strip()}
    return bool(names) and names <= _BROAD


def _census(tree: ast.Module) -> tuple[int, int, int]:
    """``(expectations, with a match=, broad with none)`` in one parsed test module."""
    total = matched = bare = 0
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and ast.unparse(node.func).endswith("raises")):
            continue
        total += 1
        if any(keyword.arg == "match" for keyword in node.keywords):
            matched += 1
        elif node.args and _is_broad(ast.unparse(node.args[0])):
            bare += 1
    return total, matched, bare


def _suite_census() -> tuple[Counter[str], int, int]:
    counts: Counter[str] = Counter()
    expectations = matched = 0
    for path in sorted(_ROOT.glob("tests/**/*.py")):
        total, with_match, bare = _census(parsed_source(path))
        expectations += total
        matched += with_match
        if bare:
            counts[path.relative_to(_ROOT).as_posix()] = bare
    return counts, expectations, matched


def _ledger() -> Counter[str]:
    counts: Counter[str] = Counter()
    for line in _LEDGER.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        path, count = line.rsplit(" ", 1)
        assert path not in counts, f"{path} is listed twice"
        counts[path] = int(count)
    return counts


def test_the_ledger_matches_the_bare_refusal_expectations_in_the_suite() -> None:
    found, expectations, matched = _suite_census()
    # The floor goes first: a census that read nothing would agree with an empty ledger, and
    # a census that stopped recognising `match=` would make every site look bare.
    assert expectations > 3000, f"the census found only {expectations} refusal expectations"
    assert matched > 3000, f"only {matched} expectations name their message"
    assert matched / expectations > 0.9

    recorded = _ledger()
    grew = {path: (recorded[path], n) for path, n in found.items() if n > recorded[path]}
    assert not grew, (
        "refusal expectations that do not say which refusal they expect (ledger, found); "
        "pass `match=` naming the message, or assert inside the loop on the message for "
        f"that input: {grew}"
    )
    shrank = {path: (n, found[path]) for path, n in recorded.items() if found[path] < n}
    assert not shrank, (
        "docs/api/unmatched-refusal-expectations.txt is now too high (ledger, found); lower "
        f"or delete these lines: {shrank}"
    )


def test_the_census_sees_a_bare_expectation_and_passes_over_a_pinned_one(tmp_path) -> None:
    """The census proven on planted sites rather than assumed from its own ledger: an empty
    result and a blind detector look identical from inside the suite.

    Each line below is a shape the gate must get right -- the bare broad expectation it is
    for, the two forms that already say which refusal they expect, and the loop form that
    is what the remaining ledger lines are.
    """
    planted = tmp_path / "test_planted.py"
    planted.write_text(
        "import pytest\n"
        "from anvilate.refusal import RefusalError\n"
        "def test_bare():\n"
        "    with pytest.raises(ValueError):\n"
        "        pass\n"
        "def test_bare_tuple():\n"
        "    with pytest.raises((RefusalError, ValueError)):\n"
        "        pass\n"
        "def test_pinned():\n"
        '    with pytest.raises(ValueError, match="span must be positive"):\n'
        "        pass\n"
        "def test_narrow():\n"
        "    with pytest.raises(UnknownProfileError):\n"
        "        pass\n",
        encoding="utf-8",
    )
    total, matched, bare = _census(ast.parse(planted.read_text(encoding="utf-8")))
    assert (total, matched, bare) == (4, 1, 2)


def test_a_broad_class_is_the_thing_being_counted() -> None:
    """The judgement the gate rests on, pinned: which classes are too general to identify a
    refusal. ``ValueError`` is this library's own refusal base in all but name -- every
    ``RefusalError`` is one -- so an expectation naming either says only that something was
    refused."""
    assert _is_broad("ValueError")
    assert _is_broad("(RefusalError, ValueError)")
    assert _is_broad("(RefusalError, ValidationError)")
    # A narrow class names its own refusal, and a tuple is only broad if all of it is.
    assert not _is_broad("UnknownProfileError")
    assert not _is_broad("(ValueError, UnknownProfileError)")
    assert not _is_broad("")
