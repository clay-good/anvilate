"""A guard on exact degeneracy protects a caller that states one input, not one that searches.

`anchor_pattern_demand` refuses the load direction exactly across a line of anchors: their
spread along the load is zero, so nothing resists the overturning moment. Sound, and exact,
while the tension it guards grows without limit on the approach rather than only at the
point. `governing_anchor_direction` sweeps 720 directions for the worst of them, so it
skipped the refused step and took the one half a degree off it: two anchors 100 mm apart
came back with 1.14 MN of tension, three orders of magnitude out, under a clause that says
"in any direction". The defect was in the pairing. Neither function was wrong alone.

This sweeps the library for that pairing -- a loop that steps a number and calls a function
which refuses an exact degeneracy -- and holds the result to one known pair. A second one
arriving is not necessarily a defect, but it is the shape that produced one, so it has to be
read rather than discovered later.
"""

from __future__ import annotations

import ast
import re
from functools import lru_cache

from conftest import library_sources

#: Comparisons that make a guard exact: against zero, or a tolerance small enough that the
#: guard has no width. Two drafts of this were wrong. The first matched the source spelling
#: `1e-9`, which `ast.unparse` writes as `1e-09`, so it reported three unrelated guards in
#: the one function whose real guard it had missed. The second matched `<= 0` as a substring,
#: which is also how `<= 0.05 * span` begins -- a bound with plenty of width read as exact.
#: Hence the trailing boundary: the number has to end where the comparison does.
_EXACT = ("1e-09", "1e-12", "1e-15", "1e-10", "1e-06", "0.0", "0")
_EXACTLY = re.compile(
    r"(?:<=|<|==)\s*(?:" + "|".join(re.escape(value) for value in _EXACT) + r")(?![.\d])"
)
#: Pair -> why it is not the anchorage defect again. Shrink-only: removing a pair is always
#: allowed, adding one takes a line here saying what the caller does about the singularity.
_ANSWERED = {
    ("governing_anchor_direction", "anchor_pattern_demand"): (
        "the sweep refuses a collinear pattern before it steps, because such a pattern has "
        "no worst direction at all rather than a large one"
    ),
    ("solid_deck", "_value"): (
        "the loop writes each node and nodal force once, not a search: a zero is written as "
        "the zero it is, and a value no deck field can hold refuses the deck by name"
    ),
}


@lru_cache(maxsize=1)
def _functions() -> tuple[dict[str, ast.FunctionDef], dict[str, str]]:
    """Every function in the library, from the session's parse cache.

    Eighteen sweeps in this suite walk these modules, and parsing is what they cost: a
    sweep that parsed the 320 files itself added about 2.5 s to the run for a tree that
    does not change while it runs. `conftest.library_sources` is the shared copy -- read
    only, never mutated. A contract test holds every sweep in `tests/` to it, and caught
    this file doing its own parsing on the first full run.
    """
    found: dict[str, ast.FunctionDef] = {}
    where: dict[str, str] = {}
    for path, tree in library_sources():
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                found.setdefault(node.name, node)
                where.setdefault(node.name, path.name)
    return found, where


def _exact_guards(function: ast.FunctionDef) -> list[str]:
    """The refusals in one function that trigger only at an exact value."""
    guards = []
    for node in ast.walk(function):
        if not isinstance(node, ast.If) or not any(
            isinstance(inner, ast.Raise) for inner in ast.walk(node)
        ):
            continue
        test = ast.unparse(node.test)
        if _EXACTLY.search(test):
            guards.append(test)
    return guards


def _steps_a_number(loop: ast.For | ast.While) -> bool:
    if isinstance(loop, ast.While):
        # A convergence loop searches too, in another spelling.
        return any(isinstance(node, (ast.AugAssign, ast.Assign)) for node in ast.walk(loop))
    iterated = ast.unparse(loop.iter)
    return iterated.startswith("range(") or "linspace" in iterated


@lru_cache(maxsize=1)
def _pairs() -> dict[tuple[str, str], list[str]]:
    functions, _where = _functions()
    found: dict[tuple[str, str], list[str]] = {}
    for name, function in functions.items():
        loops = [n for n in ast.walk(function) if isinstance(n, (ast.For, ast.While))]
        for loop in loops:
            if not _steps_a_number(loop):
                continue
            for call in [n for n in ast.walk(loop) if isinstance(n, ast.Call)]:
                callee = ast.unparse(call.func).rsplit(".", 1)[-1]
                if callee == name or callee not in functions:
                    continue
                guards = _exact_guards(functions[callee])
                if guards:
                    found[(name, callee)] = guards
    return found


def test_no_new_search_steps_through_an_exact_guard():
    functions, _where = _functions()
    assert len(functions) > 4000, f"the reader found {len(functions)} functions"
    unanswered = {pair: guards for pair, guards in _pairs().items() if pair not in _ANSWERED}
    assert not unanswered, (
        "a loop steps a number through a function that refuses an exact degeneracy; read it "
        f"and add a line to _ANSWERED saying what the caller does about it: {unanswered}"
    )


def test_the_detector_still_finds_the_pair_it_was_written_for():
    """An empty ledger proves nothing. This holds the one pair, and its real guard.

    The guard that produced the defect is the spread of the anchors along the load. The
    detector must be looking at that one -- not merely at some other refusal in the same
    function, which is exactly the mistake its first draft made.
    """
    pairs = _pairs()
    pair = ("governing_anchor_direction", "anchor_pattern_demand")
    assert pair in pairs, sorted(pairs)
    assert any("leeward - windward <= 1e-09" in guard for guard in pairs[pair]), pairs[pair]
    assert set(_ANSWERED) <= set(pairs), "a pair is answered here that the detector cannot find"


def test_the_detector_reads_a_stepped_loop_and_a_stated_call_apart():
    """The premise: a function that calls a guarded function ONCE is not a search."""
    functions, _where = _functions()
    stated = ast.parse("def f():\n    return guarded(1.0)\n").body[0]
    swept = ast.parse("def f():\n    for i in range(10):\n        guarded(i)\n").body[0]
    converging = ast.parse("def f():\n    x = 1.0\n    while x > 0:\n        x = x / 2\n").body[0]
    assert not [n for n in ast.walk(stated) if isinstance(n, (ast.For, ast.While))]
    assert _steps_a_number(next(n for n in ast.walk(swept) if isinstance(n, ast.For)))
    assert _steps_a_number(next(n for n in ast.walk(converging) if isinstance(n, ast.While)))
    # And an exact guard is told from an ordinary bound.
    exact = ast.parse("def g():\n    if spread <= 1e-9:\n        raise ValueError('x')\n").body[0]
    loose = ast.parse(
        "def g():\n    if spread <= 0.05 * span:\n        raise ValueError('x')\n"
    ).body[0]
    silent = ast.parse("def g():\n    if spread <= 1e-9:\n        return None\n").body[0]
    assert _exact_guards(exact) and not _exact_guards(loose) and not _exact_guards(silent)
    assert "anchor_pattern_demand" in functions
