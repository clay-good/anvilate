"""A module-private constant nothing reads is a claim made and not made.

A constant here is rarely a convenience. It is a refusal's `source=` — where a corrected
value comes from — or a `_CLAUSE_*` naming the clause a number is cited to, or the table a
check consults. One that nothing reads sits beside the live ones, reads as though it were in
force, and is not. Ruff cannot see it: F841 is local scope, and a module-level name is never
"unused" to it, so until this gate there was nothing between a leftover and the source.

`docs/api/unread-constants.txt` is the debt, read both ways, and the count may only shrink.
"""

from __future__ import annotations

import ast
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_LEDGER = _REPO / "docs" / "api" / "unread-constants.txt"
_ROOTS = ("src/anvilate", "tests", "tools", "examples")

#: The debt, as at the head of this file's history. It may only shrink. It opened at 24,
#: and the `rule` entry was the first to leave by having its rule applied rather than
#: its constant deleted — `en1993_bolts._PRELOADED`, now read by
#: `preloadable_class_for_category`.
LISTED = 21


def _is_constant(name: str) -> bool:
    """A module-private constant: leading underscore, and nothing lower-case in it."""
    return name.startswith("_") and bool(name.lstrip("_")) and name == name.upper()


def _reachable(roots: tuple[Path, ...]) -> set[str]:
    """Names anything outside its own module could be reading a constant through.

    Every imported name and every attribute read in the tree. Deliberately wide: a
    constant imported by one test, or reached as `module._NAME`, is in force, and this
    gate would rather miss a leftover than call a live constant dead.
    """
    names: set[str] = set()
    for root in roots:
        for path in sorted(root.rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names.update(alias.name.split(".")[-1] for alias in node.names)
                    names.update(alias.asname for alias in node.names if alias.asname)
                elif isinstance(node, ast.Attribute):
                    names.add(node.attr)
    return names


def unread(package: Path, roots: tuple[Path, ...]) -> list[tuple[str, int, str]]:
    """Every module-private constant in ``package`` that nothing reads, in file order.

    A constant is read when its own module loads it by name, or when any file under
    ``roots`` imports it or reads it as an attribute. The two are kept separate because
    a private name is module-scoped: the only ways out of its module are an import and
    an attribute, and both are text this can see.
    """
    reachable = _reachable(roots)
    found: list[tuple[str, int, str]] = []
    for path in sorted(package.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        loaded = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store)
        }
        for node in tree.body:
            if isinstance(node, ast.Assign):
                targets = [t for t in node.targets if isinstance(t, ast.Name)]
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets = [node.target]
            else:
                continue
            for target in targets:
                if (
                    _is_constant(target.id)
                    and target.id not in loaded
                    and target.id not in reachable
                ):
                    found.append((str(path.relative_to(package.parent)), node.lineno, target.id))
    return found


def _listed() -> dict[tuple[str, str], str]:
    """The ledger as ``{(module, NAME): kind}``; `#` comments and blanks are skipped."""
    out: dict[tuple[str, str], str] = {}
    for line in _LEDGER.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        where, name, kind, _what = (field.strip() for field in stripped.split("|", 3))
        out[(where, name)] = kind
    return out


def test_every_constant_nothing_reads_is_on_the_ledger_and_every_line_is_still_debt():
    """Both directions. A new leftover fails by name; one that has been wired up fails too.

    The second direction is the one a ledger usually lacks: an entry subtracts its subject
    from the gate, so it is a hole for as long as it stands, and nothing notices when the
    code moves underneath it.
    """
    found = unread(_REPO / "src" / "anvilate", tuple(_REPO / root for root in _ROOTS))
    assert found, "the detector found no constants at all, so it is not detecting"
    seen = {(path.removeprefix("anvilate/"), name) for path, _line, name in found}
    listed = _listed()
    unlisted = sorted(seen - set(listed))
    assert not unlisted, (
        f"these constants are declared and nothing reads them: {unlisted}. Read the "
        "constant where it belongs, or delete it — and only then add a line to "
        "docs/api/unread-constants.txt with what it was for"
    )
    stale = sorted(set(listed) - seen)
    assert not stale, (
        f"these are read now, or gone, and can leave the list: {stale}; strike them from "
        "docs/api/unread-constants.txt and lower its count"
    )
    assert len(listed) <= LISTED, f"{len(listed)} constants are excused; the list may not grow"
    assert set(listed.values()) <= {"source", "citation", "rule", "table"}, listed


def test_the_ledger_lines_point_at_the_constant_they_name():
    """A line nothing can act on is worse than no line: the module has to assign that name.

    Found in the syntax tree rather than at a pinned line. The first draft of this ledger
    carried `module.py:line`, and the very change that wrote it inserted a helper above
    three of the entries and invalidated them — a line-keyed census is stale as soon as
    anything is added above it.
    """
    for line in _LEDGER.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        module, name, _kind, what = (field.strip() for field in stripped.split("|", 3))
        path = _REPO / "src" / "anvilate" / module
        assert path.is_file(), f"{module} is listed and does not exist"
        assigned = {
            target.id
            for node in ast.parse(path.read_text(encoding="utf-8")).body
            for target in (
                node.targets
                if isinstance(node, ast.Assign)
                else [node.target]
                if isinstance(node, ast.AnnAssign)
                else []
            )
            if isinstance(target, ast.Name)
        }
        assert name in assigned, f"{module} does not assign {name} at module level"
        assert what, f"{name} is listed without saying what it was for"


def test_the_detector_reads_a_constant_through_each_way_out_of_its_module(tmp_path):
    """The attack. A planted leftover is found; the four ways a constant is in force are not.

    An empty sweep is the answer this gate gives on a clean tree, so the mechanism is
    proved on sources whose answer is known: one constant nothing touches, and four that
    are read — in the module, by an import, under an alias, and as an attribute.
    """
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "subject.py").write_text(
        "_DEAD = 'nothing reads this'\n"
        "_LOADED_HERE = 'read in the module'\n"
        "_IMPORTED = 'imported by name'\n"
        "_ALIASED = 'imported under another name'\n"
        "_ATTRIBUTE = 'read through the module object'\n"
        "def use() -> str:\n    return _LOADED_HERE\n",
        encoding="utf-8",
    )
    reader = tmp_path / "readers"
    reader.mkdir()
    (reader / "reads.py").write_text(
        "from pkg.subject import _IMPORTED\n"
        "from pkg.subject import _ALIASED as alias\n"
        "import pkg.subject\n"
        "VALUES = (_IMPORTED, alias, pkg.subject._ATTRIBUTE)\n",
        encoding="utf-8",
    )
    found = unread(package, (package, reader))
    assert [name for _p, _l, name in found] == ["_DEAD"]
    # And a lower-case or public name is not this gate's subject.
    (package / "other.py").write_text("_lower = 1\nPUBLIC = 2\n", encoding="utf-8")
    assert [name for _p, _l, name in unread(package, (package, reader))] == ["_DEAD"]
