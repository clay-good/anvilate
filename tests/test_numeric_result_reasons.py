"""What a `numeric_result` reason is allowed to say, enforced rather than asserted.

`docs/api/underived-checks.txt` explains why the LOOKUP kind is enforced mechanically and
NUMERIC_RESULT is not: a safety factor can itself be a solved quantity, so no property of
the data can judge it, and the kind "rests on its stated reason, and the reason has to say
what was solved".

Read against the library, that last clause was false for sixteen of the thirty declarations
— and not because any of them was evasive. Five honest things get a reader to the same
place, and only one of them is a solve:

    solved       a root, a converged series, a factorisation, a scan over a radius
    measured     the number comes off the built geometry: an exact B-Rep common volume,
                 a gauged clearance, a mass summed over placed solids
    aggregated   a sum or a root-sum-square over a list of arbitrary length, which the
                 result itemizes term by term instead of substituting into one line
    delegated    the arithmetic is in another document, and the reason says which
    branched     the result is the greater of two evaluated branches, and which one
                 governs depends on the geometry, so there is no single expression

So the rule is now the five, and it is a gate: every declaration in the library has to
reach one of them, which refuses the reason the registry actually warns about — a bare "no
formula here" on a check that owes one. Each class carries its own floor, because the
classes are very unequal in size and a single total would let the small ones die unnoticed.
"""

from __future__ import annotations

import ast
import re

from conftest import library_sources

#: `root` only where it is the root OF something: "root-sum-square" is an aggregation, and
#: matching the bare word called three sums a solve.
_SOLVED = re.compile(
    r"\b(solv\w*|roots? of|interior root|bisect\w*|iterat\w*|invert\w*|implicit|"
    r"converg\w*|scann?\w*|factorisation|factorization|secant|newton|brent|"
    r"no closed form)\b",
    re.IGNORECASE,
)
_MEASURED = re.compile(
    r"\b(measured|b-rep|common volume|placed (?:solids|bodies)|gauged|intersected|"
    r"minimum distance|built solid|overlap area|axial engagement|separation|diameter)\b",
    re.IGNORECASE,
)
_AGGREGATED = re.compile(
    r"\b(sum|summed|root-sum-square|quadrature|governing value|one term per link|"
    r"per-keepout measurements)\b",
    re.IGNORECASE,
)
_DELEGATED = re.compile(
    r"\b(?:own|part's|child|each part)\b[^.]*\b(?:scorecard|card|document|derivation)\b",
    re.IGNORECASE,
)
#: "the greater of two evaluations", where both branches are closed and which governs is
#: not: a max over cases has no one substitutable line either.
_BRANCHED = re.compile(
    r"\b(?:(?:greater|larger|lesser|smaller) of (?:two|the two)|whichever (?:of them )?"
    r"(?:is |governs)|either side of it)\b",
    re.IGNORECASE,
)
_CLASSES = (
    ("solved", _SOLVED),
    ("measured", _MEASURED),
    ("aggregated", _AGGREGATED),
    ("delegated", _DELEGATED),
    ("branched", _BRANCHED),
)
#: The floor per class, one below what the library carries today, so the gate notices a
#: class emptying out rather than only the total falling.
_FLOOR = {"solved": 10, "measured": 12, "aggregated": 6, "delegated": 1, "branched": 1}


def _text(node: ast.expr) -> str:
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else ""
    if isinstance(node, ast.JoinedStr):
        return " ".join(_text(value) for value in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return f"{_text(node.left)} {_text(node.right)}"
    return ""


def _declarations() -> list[tuple[str, str]]:
    """Every `Underived(kind=...NUMERIC_RESULT, reason=...)` the library constructs."""
    found = []
    for path, tree in library_sources():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            kinds = [kw for kw in node.keywords if kw.arg == "kind"]
            if not kinds or "NUMERIC_RESULT" not in ast.unparse(kinds[0].value):
                continue
            reasons = [kw for kw in node.keywords if kw.arg == "reason"]
            found.append((f"{path.name}:{node.lineno}", _text(reasons[0].value) if reasons else ""))
    return found


def _classify(reason: str) -> list[str]:
    return [name for name, pattern in _CLASSES if pattern.search(reason)]


def test_every_numeric_result_reason_says_which_of_the_five_it_is() -> None:
    declarations = _declarations()
    assert len(declarations) >= 28, f"the sweep found only {len(declarations)} declarations"
    unclassified = [
        f"{where}: {reason[:120]!r}" for where, reason in declarations if not _classify(reason)
    ]
    assert unclassified == [], (
        "these declare a numeric result and the reason says neither what was solved, nor "
        "what was measured, nor what was aggregated and itemized, nor which document "
        "holds the arithmetic, nor which branches it takes the greater of. One of those "
        "five, or the check owes a Derivation: "
        f"{unclassified}"
    )


def test_each_kind_of_reason_is_still_in_use() -> None:
    """A floor per class: five unequal populations, and the small ones matter most."""
    counted = dict.fromkeys(_FLOOR, 0)
    for _where, reason in _declarations():
        for name in _classify(reason):
            counted[name] += 1
    short = {name: counted[name] for name, floor in _FLOOR.items() if counted[name] < floor}
    assert short == {}, (
        f"these classes of reason fell below their floor {_FLOOR}: {short}. If a class is "
        "genuinely gone, lower its floor deliberately; if a detector stopped matching, it "
        "would otherwise report a clean library."
    )


def test_a_bare_refusal_to_derive_is_not_one_of_the_five() -> None:
    """The gate's own check, on the reason the registry warns about."""
    assert _classify("there is no formula here") == []
    assert _classify("not derivable") == []
    assert _classify("the value cannot be shown as a line") == []
    assert _classify("the peak is a root of the elastic curve, bisected for") == ["solved"]
    assert _classify("exact B-Rep common volume against the keepout") == ["measured"]
    assert _classify("the greater of two evaluations of the elastic curve") == ["branched"]
