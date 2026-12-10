"""The npm ``overrides`` gate: does the lockfile actually honour what package.json pins?

``package.json`` carries no direct npm dependency that is vulnerable. Every advisory this
repository has answered since the first one arrived was in a *transitive* package, and the
answer was always the same: add an entry to the ``overrides`` block and regenerate
``package-lock.json``. Thirteen entries have accumulated that way, one advisory at a time.

Nothing held them. An ``overrides`` entry is a request to npm, not a guarantee: npm may
place a second, nested copy of a package that the hoisted override does not reach, a
regenerated lockfile may resolve a copy below the pin, and an entry whose package has left
the tree goes on sitting in the list protecting nothing. Any of those is silent -- the
install succeeds, the lockfile is well-formed, and only a later ``npm audit`` against the
live advisory database would notice. CI installs no npm dependency at all, so nothing in
this repository ran that audit.

This reads the two files and holds three things:

- every overridden package is *present* in the lockfile, so a dead entry is visible rather
  than inert;
- *every* copy of it, nested copies included, satisfies the pin -- the lockfile holds 60
  nested copies overall, so a leak is a real shape, not a hypothetical one;
- the pin syntax is one this comparison understands, so an entry written in a form it
  cannot read fails here instead of being skipped into a pass.

It needs no network and no ``node_modules``: the committed lockfile is the whole input.
It cannot see a *new* advisory -- only Dependabot can -- but it is what says the answers
already given are still in force.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parent.parent
_MANIFEST = _REPO / "package.json"
_LOCKFILE = _REPO / "package-lock.json"


def _version_core(version: str) -> tuple[int, ...]:
    """The numeric ``X.Y.Z`` of an npm version, without any prerelease or build tag."""
    core = version.split("-", 1)[0].split("+", 1)[0]
    parts = core.split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise ValueError(f"not an X.Y.Z version: {version!r}")
    return tuple(int(part) for part in parts)


def _pin_floor(spec: str) -> tuple[int, ...]:
    """The lowest version an override spec accepts.

    Only the forms this repository's ``overrides`` block uses are understood. Anything
    else raises, so a spec written in an unread form fails the gate rather than being
    quietly skipped -- a skipped entry would make this a gate that passes by not looking.
    """
    if spec.startswith(("^", "~")):
        return _version_core(spec[1:])
    return _version_core(spec)


def _is_prerelease(version: str) -> bool:
    return "-" in version.split("+", 1)[0]


def _overrides() -> dict[str, str]:
    return json.loads(_MANIFEST.read_text())["overrides"]


def _copies() -> dict[str, list[tuple[str, str]]]:
    """Every installed copy in the lockfile, keyed by package name.

    A lockfile path is a filesystem path, so the package a key names is the segment after
    its *last* ``node_modules/``: ``node_modules/a/node_modules/tar`` is a copy of ``tar``,
    not of ``a/node_modules/tar``. Keying on the first segment instead would hide exactly
    the nested copies this gate exists to catch.
    """
    packages = json.loads(_LOCKFILE.read_text())["packages"]
    copies: dict[str, list[tuple[str, str]]] = {}
    for path, meta in packages.items():
        if "node_modules/" not in path:
            continue
        version = meta.get("version")
        if version is None:  # a link or a workspace entry carries no version
            continue
        copies.setdefault(path.rsplit("node_modules/", 1)[1], []).append((path, version))
    return copies


def test_the_gate_has_something_to_hold():
    # Both halves of the input must be non-empty, or every assertion below passes by
    # iterating over nothing. The nested-copy count is asserted too: it is the shape the
    # name-splitting above exists for, and a lockfile with no nested copy at all would
    # make that half of the gate untested.
    overrides = _overrides()
    copies = _copies()
    assert len(overrides) >= 13, f"overrides block shrank to {len(overrides)} entries"
    assert len(copies) >= 300, f"lockfile lists only {len(copies)} packages"
    nested = [
        path for paths in copies.values() for path, _ in paths if path.count("node_modules/") > 1
    ]
    assert nested, "no nested copy in the lockfile: the nested half of this gate is untested"


def test_every_override_spec_is_one_this_gate_can_read():
    for name, spec in _overrides().items():
        try:
            _pin_floor(spec)
        except ValueError as exc:
            pytest.fail(f"override {name!r} = {spec!r} is in a form this gate cannot read: {exc}")


def test_every_overridden_package_is_present_in_the_lockfile():
    copies = _copies()
    absent = sorted(name for name in _overrides() if name not in copies)
    assert not absent, (
        "these overrides name packages the lockfile no longer holds, so they pin nothing: "
        f"{absent}. Remove them, or find what reintroduced the dependency."
    )


def test_every_copy_of_an_overridden_package_satisfies_its_pin():
    copies = _copies()
    violations = []
    for name, spec in _overrides().items():
        floor = _pin_floor(spec)
        for path, version in copies.get(name, []):
            core = _version_core(version)
            # npm orders a prerelease below the release it shares a core with, so
            # 8.1.7-rc.1 does not satisfy ^8.1.7.
            below = core < floor or (core == floor and _is_prerelease(version))
            if below or core[0] != floor[0]:
                violations.append(f"{path} is {version}, override wants {spec}")
    assert not violations, "lockfile copies that escape their override:\n  " + "\n  ".join(
        violations
    )
