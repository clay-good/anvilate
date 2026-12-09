"""Every line excused from coverage carries an argument, and the arguments that are
measurements are measured.

A `# pragma: no cover` is a check somebody argued away: the branch is not exercised, so
nothing tests the reason it does not need to be. Four of the fifty-one in this library had
no reason at all, and two of those argued their case in the raised message instead. The
rule here is uniform rather than clever -- a reason on the pragma, always -- so a new
suppression cannot arrive as a bare directive.

Two of the reasons are claims about a population rather than about their own line, and both
are held here: `packs/_guarded.py` stops walking a nested input model past a depth "no input
model nests this deep", and `evidence.py` calls a line unreachable because the database it
falls back to is the first provider the loop already tried.
"""

from __future__ import annotations

import re
from pathlib import Path

_SOURCE = Path(__file__).parents[1] / "src/anvilate"
#: The reason, if any, after a pragma: `# pragma: no cover - because ...`.
_PRAGMA = re.compile(r"#\s*pragma:\s*no cover(?P<reason>.*)$")


def _excused() -> list[tuple[str, int, str]]:
    found = []
    for path in sorted(_SOURCE.rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            match = _PRAGMA.search(line)
            if match:
                found.append(
                    (path.relative_to(_SOURCE).as_posix(), number, match["reason"].strip(" -"))
                )
    return found


def test_every_excused_line_says_why_it_cannot_run() -> None:
    """A bare directive is a silenced check with no argument at all."""
    excused = _excused()
    assert len(excused) > 40, f"the pragma reader found {len(excused)}; it has stopped matching"
    # Two words is the floor: `annotations only` is a whole argument for a TYPE_CHECKING
    # block, and one word is not an argument for anything.
    bare = [(path, number) for path, number, reason in excused if len(reason.split()) < 2]
    assert not bare, bare


def test_the_reader_would_notice_a_bare_one() -> None:
    """The gate above is a regex; a regex that matched nothing would pass it."""
    assert _PRAGMA.search("    return  # pragma: no cover")["reason"].strip(" -") == ""
    assert (
        _PRAGMA.search("    x()  # pragma: no cover - because y").group("reason").strip(" -")
        == "because y"
    )
    assert _PRAGMA.search("    x()  # nothing here") is None


def test_no_input_model_nests_deeper_than_the_guard_walks() -> None:
    """`packs/_guarded.py` stops at depth 4 "because no input model nests this deep".

    Measured, not asserted: the guard refuses a negative or non-finite quantity anywhere
    inside a nested input model, and past its cut-off it returns and checks nothing. The
    deepest registered element today is a plate at 2 (`outline` -> `holes`), so there are two
    levels of margin. A model that outgrows the cut-off would lose its deep checks silently,
    which is the way this guard has already failed once: it tested `BaseModel` before
    `Quantity`, recursed into the quantity, and checked nothing at all.
    """
    import inspect
    import typing

    from pydantic import BaseModel

    from anvilate.packs import _guarded
    from anvilate.screening import element_registry
    from anvilate.units import Quantity

    cut_off = next(
        int(match.group(1))
        for match in [re.search(r"_depth > (\d+)", inspect.getsource(_guarded._check_nested))]
        if match
    )

    def models_in(annotation: object) -> list[type]:
        out, stack = [], [annotation]
        while stack:
            candidate = stack.pop()
            if isinstance(candidate, type):
                out.append(candidate)
            else:
                stack.extend(a for a in typing.get_args(candidate) if a is not type(None))
        return out

    def depth(model: type[BaseModel], seen: tuple[type, ...] = ()) -> tuple[int, str]:
        if model in seen:
            return 0, "<cycle>"
        best, path = 0, ""
        for name, field in model.model_fields.items():
            for candidate in models_in(field.annotation):
                if candidate is Quantity or not issubclass(candidate, BaseModel):
                    continue
                below, trail = depth(candidate, (*seen, model))
                if below + 1 > best:
                    best, path = below + 1, f"{name}:{candidate.__name__} {trail}".strip()
        return best, path

    registry = element_registry()
    assert len(registry) > 40, f"the registry holds {len(registry)} elements; too few to sweep"
    deepest = max((depth(model) + (tag,) for tag, (model, _screen) in registry.items()))
    assert deepest[0] <= cut_off, (
        f"{deepest[2]} nests {deepest[0]} deep ({deepest[1]}), and the guard stops walking "
        f"past {cut_off}: its deepest quantities are no longer checked"
    )


def test_the_unreachable_component_fallback_is_the_first_provider() -> None:
    """`evidence.py` calls a line unreachable, and the reason is an ordering.

    After the provider loop it calls `components.get(ref)` to raise the database's own
    `UnknownComponentError`, then raises `AssertionError("unreachable")`. That line is
    unreachable only because `components` is the FIRST provider and `has_component` is the
    same lookup as `get` — so a ref `get` would return was returned by the loop. Reorder or
    drop that triple and the assertion becomes a user-visible crash on a known component.
    """
    from anvilate.evidence import _component_providers
    from anvilate.standards import default_bearing_table, default_components_db

    components = default_components_db()
    providers = _component_providers(components, default_bearing_table())
    has, get, _describe = providers[0]
    assert has == components.has_component
    assert get == components.get
    # And the two agree, which is the other half of the argument.
    known = components.known_components()[0]
    assert has(known) and get(known) is not None
    assert not has("not-a-frame-designation")
