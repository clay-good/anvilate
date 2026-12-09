"""A refusal's message states a bound. Its guard has to enforce that bound.

`if x < 0: raise ... "must be positive"` lets zero through while the sentence says it does
not. In this library the message is the contract: it is what a caller reads, what the agent
surface publishes, and what a reader of a scorecard sees. A message claiming a strict bound
over a guard that admits the endpoint is a false statement about behaviour, and it is
invisible to a test that only checks the refusal fires -- the refusal does fire, for every
value except the one the message is wrong about.

`thermodynamic_efficiency` was the case: "ΔG and ΔH must be negative", guarded by
`dg > 0 or dh > 0`. ΔG = 0 is equilibrium, it passed, and 0 over a negative ΔH is a NEGATIVE
zero -- so a dimensionless efficiency published as 0 to 1 came back as -0.0 beneath a
sentence saying that case could not arise.

Two classes of guard look like this and are not it, so both are read out of the sweep rather
than listed as exceptions:

- `x < 0 or (x == 0 and not allow_zero)` handles zero in another clause of the same guard.
- "must be positive and bearing_length non-negative" names which parameters may be zero, so
  the compound guard and the compound sentence agree.
"""

from __future__ import annotations

import ast
import re
from functools import lru_cache

from conftest import library_sources

#: Phrases that claim the endpoint is excluded.
_STRICT = re.compile(
    r"\b(must be positive|is positive|strictly positive|greater than zero|must be greater "
    r"than 0|above zero|must be non-?zero|cannot be zero|must be negative|less than zero)\b",
    re.I,
)
#: Phrases that say which parameters may hold the endpoint after all.
_INCLUSIVE = re.compile(
    r"(non-?negative|at least zero|zero or more|must not be negative|≥ 0|>= 0)", re.I
)
#: Guard -> why its message and its bound agree after all. Shrink-only: a new entry needs a
#: line saying why the sentence is true of the guard.
_RECONCILED = {
    "en1993_interaction.py:304": (
        "the sentence states a sign convention -- N_Ed is positive in compression -- and "
        "zero axial force is a §6.3.3 member in pure bending, whose utilisation is 0"
    ),
}


def _message(node: ast.Raise) -> str:
    return " ".join(
        inner.value
        for inner in ast.walk(node)
        if isinstance(inner, ast.Constant) and isinstance(inner.value, str)
    )


def _admits_the_endpoint(test: ast.expr, negated: bool = False) -> bool:
    """Whether refusing on `test` still accepts zero.

    Written over the tree because the first draft read the unparsed text: `not x > 0` is
    `x <= 0` and refuses zero, and that is this library's prevailing spelling, so a
    text-matching draft reported fifteen correct guards and nothing else.
    """
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return _admits_the_endpoint(test.operand, not negated)
    if isinstance(test, ast.BoolOp):
        return any(_admits_the_endpoint(value, negated) for value in test.values)
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        if ast.unparse(test.comparators[0]) not in {"0", "0.0"}:
            return False
        return isinstance(test.ops[0], (ast.Lt, ast.Gt)) and not negated
    return False


@lru_cache(maxsize=1)
def _mismatches() -> dict[str, tuple[str, str]]:
    found: dict[str, tuple[str, str]] = {}
    for path, tree in library_sources():
        for node in ast.walk(tree):
            if not isinstance(node, ast.If):
                continue
            raises = [n for n in ast.walk(node) if isinstance(n, ast.Raise)]
            if not raises or not _admits_the_endpoint(node.test):
                continue
            test, message = ast.unparse(node.test), _message(raises[0])
            if not _STRICT.search(message) or _INCLUSIVE.search(message):
                continue
            if re.search(r"(?:==|!=)\s*0(?![.\d])", test):
                continue
            found[f"{path.name}:{node.lineno}"] = (test, message)
    return found


def test_no_refusal_claims_a_bound_its_guard_does_not_enforce():
    unreconciled = {
        where: pair for where, pair in _mismatches().items() if where not in _RECONCILED
    }
    assert not unreconciled, (
        "a refusal's message claims the endpoint is excluded and its guard admits it; fix "
        f"one or the other, or reconcile it in _RECONCILED with a reason: {unreconciled}"
    )


def test_the_detector_still_finds_the_guard_it_was_written_against():
    """An empty sweep reads as a clean bill of health, so the known case is held."""
    found = _mismatches()
    assert "en1993_interaction.py:304" in found, sorted(found)
    assert set(_RECONCILED) <= set(found), "a guard is reconciled that the sweep cannot find"
    assert len(found) <= 4, f"the sweep has started over-reporting: {sorted(found)}"


#: A bound stated in words, with its number. The conjunction "and 2" used to be in here and
#: matched a prose list of published values ("Annex C's values are 1 and 2"), which is not a
#: bound at all.
_QUOTED = re.compile(
    r"\b(?:at least|at most|no more than|not exceed|no less than|greater than|less than|"
    r"above|below|under|over|up to|minimum of|maximum of)\s+"
    r"(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)",
    re.I,
)
#: Guard -> why the number in its sentence is not the number in its test. Shrink-only.
_TRANSFORMED = {
    "capillary_flow.py:130": "the guard is on cos θ, and cos θ <= 0 is θ >= 90 degrees",
    "capillary_flow.py:180": "the guard is on cos θ, and cos θ <= 0 is θ >= 90 degrees",
    "optomechanics.py:998": "the guard is in radians: |θ| >= π/2 is |θ| >= 90 degrees",
    "optomechanics.py:3796": "the guard is in radians: |θ| >= π/2 is |θ| >= 90 degrees",
    "road_curve.py:185": "the guard is on 1 - e·f, and 1 - e·f <= 0 is e·f >= 1",
}


def _compared_numbers(test: ast.expr) -> set[str]:
    """Every number the guard compares against, signs included.

    Two drafts, two bugs, both of which made the sweep weaker rather than noisier:

    - `-1.0` is not a Constant: it parses as UnaryOp(USub, Constant(1.0)), so the first
      draft read the bound as 1 and reported seven correct guards whose sentence says -1.
    - Adding the negated value was not enough, because `ast.walk` then visits the operand
      on its own and the set held both 1 and -1. A guard testing `x <= -1` would have
      matched a sentence quoting 1, which is the mismatch this is for.
    """
    negated = {
        id(node.operand)
        for node in ast.walk(test)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
    }
    found = set()
    for node in ast.walk(test):
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            inner = node.operand
            if isinstance(inner, ast.Constant) and isinstance(inner.value, (int, float)):
                found.add(f"{-float(inner.value):g}")
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            if not isinstance(node.value, bool) and id(node) not in negated:
                found.add(f"{float(node.value):g}")
    return found


@lru_cache(maxsize=1)
def _quoting_another_number() -> dict[str, tuple[str, str]]:
    found: dict[str, tuple[str, str]] = {}
    for path, tree in library_sources():
        for node in ast.walk(tree):
            if not isinstance(node, ast.If):
                continue
            raises = [n for n in ast.walk(node) if isinstance(n, ast.Raise)]
            if not raises:
                continue
            compared = _compared_numbers(node.test)
            if not compared:
                continue
            message = _message(raises[0])
            quoted = {f"{float(number):g}" for number in _QUOTED.findall(message)}
            if quoted - compared:
                found[f"{path.name}:{node.lineno}"] = (
                    ast.unparse(node.test)[:96],
                    ",".join(sorted(quoted - compared)),
                )
    return found


def test_no_refusal_quotes_a_number_its_guard_does_not_compare():
    """A sentence saying "at least 2" over a guard testing `< 3` is wrong by one and silent.

    Every candidate the library has is a guard written over a TRANSFORM of the quantity its
    sentence names -- cos θ for an angle in degrees, radians for degrees, 1 - e·f for e·f --
    and each is equivalent, so each is reconciled by a line rather than changed. What this
    holds is the next one, where the two numbers disagree because somebody edited one.
    """
    unreconciled = {
        where: pair
        for where, pair in _quoting_another_number().items()
        if where not in _TRANSFORMED
    }
    assert not unreconciled, (
        "a refusal quotes a bound its guard does not compare against; fix one, or reconcile "
        f"it in _TRANSFORMED with the transform that makes them agree: {unreconciled}"
    )


def test_the_number_reader_finds_the_transformed_guards_and_the_signs():
    """The reconciled five, and the signed bounds a first draft of this misread."""
    found = _quoting_another_number()
    assert set(_TRANSFORMED) <= set(found), sorted(set(_TRANSFORMED) - set(found))
    assert len(found) <= 8, f"the reader has started over-reporting: {sorted(found)}"

    def test_of(source: str) -> ast.expr:
        return ast.parse(f"if {source}:\n    raise ValueError('x')\n").body[0].test

    assert _compared_numbers(test_of("rate <= -1.0")) == {"-1"}
    assert _compared_numbers(test_of("reynolds < 100000.0")) == {"100000"}
    assert _QUOTED.findall("must be at least 1e5 for the correlation") == ["1e5"]
    assert _QUOTED.findall("rate must be greater than -1") == ["-1"]
    assert _QUOTED.findall("the values are 1 and 2") == []


def test_the_detector_reads_the_four_spellings_apart():
    def test_of(source: str) -> ast.expr:
        return ast.parse(f"if {source}:\n    raise ValueError('x')\n").body[0].test

    # Refusing on a strict comparison admits zero; the library's `not ... > 0` does not.
    assert _admits_the_endpoint(test_of("x < 0"))
    assert _admits_the_endpoint(test_of("a <= 0 or b < 0"))
    assert not _admits_the_endpoint(test_of("not x > 0"))
    assert not _admits_the_endpoint(test_of("x <= 0"))
    assert not _admits_the_endpoint(test_of("not (math.isfinite(x) and x > 0)"))
    # A comparison against anything but zero is a different question.
    assert not _admits_the_endpoint(test_of("x < 1.0"))
    assert not _admits_the_endpoint(test_of("spread <= 0.05 * span"))
    # And the two sentence classes.
    assert _STRICT.search("thickness must be positive; got 0 mm")
    assert _INCLUSIVE.search("must be positive and bearing_length non-negative")
    assert _INCLUSIVE.search("story_weights_above must be positive, story_forces_above ≥ 0")
