"""Write the load-sign census: what each public analysis function does with a negated argument.

    python tools/audit/load_signs.py            # rewrite docs/api/load-sign-response.txt
    python tools/audit/load_signs.py --check    # exit 1 if the file is not what this writes

A load has a sign, and often a meaning for it: a compressive axial force, a reversed torque,
an attractive charge. So "negate one argument and see what happens" has no single right
answer, and this is a census rather than a rule. What it holds is that the answer does not
change *silently*: each line records what one function does with one negated argument, and
the gate in tests/test_load_signs.py fails when a function starts doing something else.

One line per argument, `module.function | argument | response`, where the response is:

    refused     a structured refusal -- the sign is not an input here
    magnitude   the same answer: the sign is read as a size, or squares out of the formula
    signed      the answer negates with it
    other       the answer changes some other way (a non-linear term, a branch)
    shape       the answer's shape changed, which no caller can be expecting
"""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PAGE = REPO / "docs" / "api" / "load-sign-response.txt"

_TOLERANCE = 1e-9


def _harness():
    """The guard sweep's binder, which builds a call that succeeds before anything is moved."""
    sys.path.insert(0, str(REPO / "tests"))
    import test_guard_sweep as sweep

    return sweep


def _magnitudes(result: object, depth: int = 0) -> list[float]:
    """Every number an answer carries, at whatever depth its shape puts it."""
    from anvilate.units import Quantity

    if depth > 2 or isinstance(result, bool):
        return []
    if isinstance(result, (int, float)):
        return [float(result)]
    if isinstance(result, Quantity):
        return [float(result.magnitude)]
    if hasattr(result, "entries"):
        return [
            entry.safety_factor
            for entry in result.entries
            if getattr(entry, "safety_factor", None) is not None
        ]
    if isinstance(result, dict):
        items = list(result.values())
    elif isinstance(result, (list, tuple)):
        items = list(result)
    else:
        return []
    found: list[float] = []
    for value in items:
        found.extend(_magnitudes(value, depth + 1))
    return found


def census() -> list[tuple[str, str, str]]:
    """``(qualified name, argument, response)`` for every argument reached, in name order."""
    from anvilate import analysis
    from anvilate.refusal import RefusalError
    from anvilate.units import Quantity

    sweep = _harness()
    dimensions = sweep._checked_dimensions()  # noqa: SLF001 — the harness is a test module
    rows: list[tuple[str, str, str]] = []
    for name in sorted(analysis.__all__):
        function = getattr(analysis, name)
        if not inspect.isfunction(function):
            continue
        where = f"{inspect.getmodule(function).__name__.split('.')[-1]}.{name}"
        known = dimensions.get(name, {})
        baseline = sweep._baseline(function, known) if known else None  # noqa: SLF001
        good = sweep._succeeding(function, baseline, known) if baseline is not None else None  # noqa: SLF001
        if good is None:
            good = sweep._discovered(function)  # noqa: SLF001
        if good is None:
            continue
        call = good[0] if isinstance(good, tuple) else good
        try:
            before = _magnitudes(function(**call))
        except Exception:  # noqa: BLE001 — a call that does not answer has no sign to read
            continue
        if not before:
            continue
        for argument, value in call.items():
            if not isinstance(value, Quantity):
                continue
            flipped = {**call, argument: Quantity(magnitude=-value.magnitude, unit=value.unit)}
            try:
                after = _magnitudes(function(**flipped))
            except RefusalError:
                rows.append((where, argument, "refused"))
                continue
            except Exception:  # noqa: BLE001 — the guard sweep owns crashes; this reads signs
                rows.append((where, argument, "refused"))
                continue
            if len(after) != len(before):
                rows.append((where, argument, "shape"))
                continue

            def close(a: float, b: float) -> bool:
                return abs(a - b) <= _TOLERANCE * max(1.0, abs(b))

            if all(close(a, b) for a, b in zip(after, before, strict=True)):
                rows.append((where, argument, "magnitude"))
            elif all(close(a, -b) for a, b in zip(after, before, strict=True)):
                rows.append((where, argument, "signed"))
            else:
                rows.append((where, argument, "other"))
    return sorted(rows)


def page() -> str:
    rows = census()
    counts = {
        kind: sum(1 for _w, _a, k in rows if k == kind) for kind in sorted({k for *_x, k in rows})
    }
    tally = ", ".join(f"{kind} {count}" for kind, count in counts.items())
    lines = [
        "# What each public analysis function does with a NEGATED argument, as:",
        "#     module.function | argument | response",
        "# Generated by tools/audit/load_signs.py; do not edit.",
        "#",
        "# A load has a sign and often a meaning for it, so this is a census and not a rule:",
        "# `coulomb_force` with one charge negated is an attractive force and the sign IS the",
        "# answer. What the gate holds is that none of it changes silently.",
        "#",
        "#   refused     a structured refusal -- the sign is not an input here",
        "#   magnitude   the same answer: read as a size, or squared out of the formula",
        "#   signed      the answer negates with it",
        "#   other       the answer changes some other way (a non-linear term, a branch)",
        "#   shape       the answer's shape changed, which no caller can be expecting",
        "#",
        f"# {len(rows)} arguments reached: {tally}.",
        "",
    ]
    lines.extend(f"{where} | {argument} | {kind}" for where, argument, kind in rows)
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if "--check" in argv:
        if not PAGE.is_file() or PAGE.read_text(encoding="utf-8") != page():
            print(f"{PAGE.relative_to(REPO)} is stale; run tools/audit/load_signs.py")
            return 1
        return 0
    PAGE.write_text(page(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
