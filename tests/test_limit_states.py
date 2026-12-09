"""Limit states by identity (add-physical-domain-modules 2.3).

The dynamic half — every check a module screen emits resolves to a registered limit state,
and every registered check is emitted — reads what the suite built and lives in conftest.
This file holds the registry's own rules and the static half: a limit state two screens
evaluate is computed by the one implementation it names, read off each screen's own calls.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

from anvilate.limit_states import (
    DEFAULT_LIMIT_STATES,
    LimitState,
    LimitStateRegistry,
    ScreenCheck,
)
from anvilate.modules import MODULE_MANIFESTS

_PACKS = Path(__file__).parents[1] / "src" / "anvilate" / "packs"


def _state(identifier: str, *checks: tuple[str, str], implementation: str | None = None):
    return LimitState(
        id=identifier,
        description="a limit state under test",
        evaluated_by=tuple(ScreenCheck(screen=s, check=c) for s, c in checks),
        implementation=implementation,
    )


def _calls_reached(module: str, screen: str) -> set[str]:
    """Every name the screen calls, through the module-level functions of its own pack."""
    tree = ast.parse((_PACKS / f"{module}.py").read_text())
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    reached, pending, called = set(), [screen], set()
    while pending:
        name = pending.pop()
        if name in reached or name not in functions:
            continue
        reached.add(name)
        for node in ast.walk(functions[name]):
            if isinstance(node, ast.Call):
                func = node.func
                callee = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
                if callee is not None:
                    called.add(callee)
                    pending.append(callee)
    assert screen in reached, f"{module}.{screen} is not a function in its pack"
    return called


def test_every_evaluating_screen_is_a_screen_a_module_declares():
    declared = {f"{m.id}.{screen}" for m in MODULE_MANIFESTS.manifests for screen in m.screens}
    bound = {binding.screen for state in DEFAULT_LIMIT_STATES for binding in state.evaluated_by}
    assert len(bound) >= 25, bound
    assert bound <= declared, sorted(bound - declared)


def test_a_limit_state_two_screens_evaluate_is_computed_by_its_one_implementation():
    """The composition rule, read from the code: each screen calls the named symbol."""
    shared = [state for state in DEFAULT_LIMIT_STATES if state.implementation is not None]
    assert shared, "no registered limit state is evaluated by two screens, so this checks nothing"
    for state in shared:
        module, _, symbol = state.implementation.rpartition(".")
        target = getattr(importlib.import_module(f"anvilate.{module}"), symbol)
        for screen in sorted({binding.screen for binding in state.evaluated_by}):
            pack, _, function = screen.partition(".")
            called = _calls_reached(pack, function)
            # By name in the call graph AND by identity in the pack's namespace, so a local
            # function that happens to share the name is a second implementation, not this one.
            bound = getattr(importlib.import_module(f"anvilate.packs.{pack}"), symbol, None)
            assert symbol in called and bound is target, (
                f"{screen} evaluates '{state.id}' without calling {state.implementation}; "
                "compose the registered implementation rather than computing it a second time"
            )


def test_a_duplicate_under_a_different_name_is_caught_by_its_id():
    """Two screens, two names, one limit state: refused naming both implementations."""
    original = DEFAULT_LIMIT_STATES.limit_states[0]
    impostor = _state(original.id, ("hydraulics.screen_pipe_run", "conductor rating"))
    with pytest.raises(ValueError, match="screen_feeder and adds its check to the") as refusal:
        DEFAULT_LIMIT_STATES.extended(impostor)
    message = str(refusal.value)
    assert original.implemented_by() in message and "hydraulics.screen_pipe_run" in message


def test_one_name_covering_two_limit_states_does_not_collide():
    """The shipped case: the base plate's and the pedestal's `concrete bearing` differ."""
    base = DEFAULT_LIMIT_STATES.identify("structural.screen_base_plate", "bp concrete bearing")
    pedestal = DEFAULT_LIMIT_STATES.identify(
        "structural.screen_concrete_bearing", "ped concrete bearing"
    )
    assert base is not None and pedestal is not None
    assert base.id != pedestal.id


def test_an_unregistered_check_identifies_as_nothing():
    assert DEFAULT_LIMIT_STATES.identify("structural.screen_lifting_lug", "lug weld shear") is None
    # A check is its screen's: the same words on another screen are not a match.
    assert DEFAULT_LIMIT_STATES.identify("structural.screen_beam_member", "lug net tension") is None


def test_the_longest_matching_check_wins():
    state = DEFAULT_LIMIT_STATES._match(
        "structural.screen_column_member", "post buckling (AISC E3 elastic)"
    )
    assert state is not None and state[1].check == "buckling (AISC E3 elastic)"


def test_a_check_bound_to_two_limit_states_is_refused():
    with pytest.raises(ValueError, match="bound to both"):
        LimitStateRegistry(
            limit_states=(
                _state("a.one", ("m.screen_x", "bending")),
                _state("a.two", ("m.screen_x", "bending")),
            )
        )


def test_two_screens_and_no_implementation_is_two_implementations():
    with pytest.raises(ValueError, match="names no implementation"):
        _state("a.one", ("m.screen_x", "bending"), ("m.screen_y", "bending"))


def test_the_registry_renders_its_population_and_round_trips():
    assert str(DEFAULT_LIMIT_STATES).startswith(f"{len(DEFAULT_LIMIT_STATES)} limit states")
    shared = next(state for state in DEFAULT_LIMIT_STATES if state.implementation is not None)
    assert "implemented by analysis.aisc_flexural_buckling_stress" in str(shared)
    rebuilt = LimitStateRegistry.model_validate(DEFAULT_LIMIT_STATES.model_dump())
    assert rebuilt == DEFAULT_LIMIT_STATES


def test_the_modules_page_counts_what_the_registry_holds():
    import re

    page = (Path(__file__).parents[1] / "docs" / "discipline-modules.md").read_text()
    found = re.search(r"(\d+) limit states across the (\d+) checks", page)
    assert found is not None, "the modules page no longer states the registry's size"
    checks = sum(len(state.evaluated_by) for state in DEFAULT_LIMIT_STATES)
    assert (int(found.group(1)), int(found.group(2))) == (len(DEFAULT_LIMIT_STATES), checks)


def _phenomenon(identifier: str, phenomenon: str, *checks: tuple[str, str]):
    return LimitState(
        id=identifier,
        description="a limit state under test",
        evaluated_by=tuple(ScreenCheck(screen=s, check=c) for s, c in checks),
        phenomenon=phenomenon,
    )


def test_every_shared_phenomenon_is_answered_in_more_than_one_code():
    """The point of the field: a phenomenon is a *cross-code* pairing, not a grouping.

    Two limit states of one code — the Eurocode column's major and minor axis buckling —
    are that code's own split of a failure. Grouping those alone would read as cross-code
    coverage, so every phenomenon is held to spanning two namespaces.
    """
    phenomena = DEFAULT_LIMIT_STATES.phenomena()
    assert phenomena, "no phenomenon is recorded; the cross-code map is empty"
    for phenomenon, ids in phenomena.items():
        codes = {identifier.split(".", 1)[0] for identifier in ids}
        assert len(codes) > 1, f"{phenomenon} is answered only in {codes}"


def test_the_two_halves_of_the_map_partition_the_code_limit_states():
    """A limit state is either paired or one-sided, and nothing is both or neither."""
    codes = ("steel.", "eurocode.")
    paired = {
        identifier
        for ids in DEFAULT_LIMIT_STATES.phenomena().values()
        for identifier in ids
        if identifier.startswith(codes)
    }
    one_sided = set(DEFAULT_LIMIT_STATES.one_sided(*codes))
    everything = {s.id for s in DEFAULT_LIMIT_STATES if s.id.startswith(codes)}
    assert paired | one_sided == everything
    assert not paired & one_sided


def test_lateral_torsional_buckling_is_screened_in_one_code_only():
    """The gap the map exists to show, pinned by name so it cannot quietly persist.

    Both codes have a lateral-torsional buckling clause; only the Eurocode beam screen
    implements one, so the AISC beam screen's card has no entry to pair it with. The day
    `structural.screen_beam_member` grows one, this test fails and the pairing is recorded
    — which is the direction a line leaves the one-sided list in.
    """
    one_sided = DEFAULT_LIMIT_STATES.one_sided("steel.", "eurocode.")
    assert "eurocode.beam_lateral_torsional_buckling" in one_sided
    beam = DEFAULT_LIMIT_STATES.phenomena().get("member_bending_resistance", ())
    assert "steel.beam_bending" in beam  # the AISC beam screen IS paired, on bending
    aisc_checks = {
        binding.check
        for state in DEFAULT_LIMIT_STATES
        for binding in state.evaluated_by
        if binding.screen == "structural.screen_beam_member"
    }
    assert not any("lateral" in check or "torsional" in check for check in aisc_checks)


def test_a_phenomenon_only_one_limit_state_names_is_refused():
    """One code's answer to a failure is not a shared phenomenon; it is the gap."""
    with pytest.raises(ValueError, match="is named only by"):
        LimitStateRegistry(
            limit_states=(_phenomenon("a.one", "a_failure", ("m.screen_x", "bending")),)
        )


def test_a_phenomenon_naming_two_limit_states_of_one_screen_is_refused():
    """A screen's own split of a failure — major and minor axis — is not two codes."""
    with pytest.raises(ValueError, match="not two codes answering it"):
        LimitStateRegistry(
            limit_states=(
                _phenomenon("a.major", "a_failure", ("m.screen_x", "major buckling")),
                _phenomenon("a.minor", "a_failure", ("m.screen_x", "minor buckling")),
            )
        )


def test_the_shared_limit_state_page_is_what_its_writer_writes():
    """The exact gate: the page is read off the registry, so it cannot drift from it."""
    import subprocess
    import sys

    repo = Path(__file__).parents[1]
    done = subprocess.run(
        [sys.executable, "tools/audit/limit_states.py", "--check"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    page = (repo / "docs" / "api" / "shared-limit-states.txt").read_text()
    # Both halves are there, and neither is empty — an empty half is a map that says
    # nothing while passing an exactness check against its own emptiness.
    assert "## Answered in more than one code" in page
    assert "## Answered in one code only" in page
    assert "member_bending_resistance" in page
    assert "eurocode.beam_lateral_torsional_buckling" in page

    # The Eurocode page quotes the number of paired phenomena in prose, where nothing
    # recomputes it. Here is where it is recomputed.
    words = {3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight"}
    count = len(DEFAULT_LIMIT_STATES.phenomena())
    stated = (repo / "docs" / "eurocode-steel.md").read_text()
    assert f"{words[count]} phenomena are\nanswered in both" in stated, (
        f"docs/eurocode-steel.md does not say {words[count]} phenomena are paired"
    )
