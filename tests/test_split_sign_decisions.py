"""An argument one of a module's functions refuses and another accepts, held with its reason.

`docs/api/load-sign-response.txt` records what each public analysis function does with one
negated argument. Joining that census with itself asks a sharper question than any single
row does: when two functions of the SAME module take the SAME parameter, and one refuses a
negative value while the other returns an answer, one of them is probably wrong.

Twenty-one arguments were split when the join was first run, and fourteen rows of the census
moved as a result — a lumen method that returned a negative illuminance while its own inverse
refused the flux, three readers of a bolt `preload` that accepted a clamp force pulling the
joint open, a stress-intensity factor for a closed crack, four gear forms rating a tooth on a
signed load beside a fifth that already refused it, and a weld throat stress whose sibling's
refusal message asserted it refused what it in fact accepted.

Thirteen splits are left and every one of them is right. `docs/api/split-sign-decisions.txt`
says why, one entry per split, and this is its gate: an unlisted split fails, and so does a
listed entry that is no longer a split.
"""

from __future__ import annotations

import inspect
from collections import defaultdict
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_CENSUS = _REPO / "docs" / "api" / "load-sign-response.txt"
_LEDGER = _REPO / "docs" / "api" / "split-sign-decisions.txt"

#: The cap, which may only come down. Thirteen splits, each one deliberate.
LISTED = 13

#: The shortest a reason may be. A split is a judgement about two formulas; a line of it
#: does not fit in a clause.
_REASON_FLOOR = 160


def _splits(census: str) -> dict[tuple[str, str], tuple[frozenset[str], frozenset[str]]]:
    """The arguments a module refuses in one function and accepts in another.

    Keyed by (module, argument), valued (refused, accepted) as sets of bare function names.
    Deliberately keyed on the module as well as the argument: `current` reaches eleven
    modules that share nothing but the word, and ten of them refuse a negative one. Keyed on
    the argument alone, that would read as a split with nine modules on one side of it.
    """
    sides: dict[tuple[str, str], dict[bool, set[str]]] = defaultdict(lambda: defaultdict(set))
    for line in census.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        where, argument, response = (field.strip() for field in stripped.split("|", 2))
        module, function = where.split(".", 1)
        sides[(module, argument)][response == "refused"].add(function)
    return {
        key: (frozenset(side[True]), frozenset(side[False]))
        for key, side in sides.items()
        if side[True] and side[False]
    }


def _ledger(text: str) -> dict[tuple[str, str], str]:
    """The entries of the hand-written ledger: a `module | argument` line and its reason."""
    entries: dict[tuple[str, str], list[str]] = {}
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        if not line.strip():
            current = None
            continue
        if not line.startswith(" "):
            # A top-level line is an entry, and one this cannot read is REFUSED rather than
            # fed to the branch below. It used to fall through: a key line written without
            # its separator became part of the PREVIOUS entry's reason, so the ledger read
            # the same thirteen entries with one of them wearing somebody else's reason, and
            # the reason floor was easier to meet for it. Measured: 102 characters of a
            # malformed entry landed on its neighbour and both halves of the gate passed.
            assert "|" in line, (
                f"a ledger entry this cannot read: {line!r}. An entry is "
                "`module | argument` with its reason indented beneath"
            )
            module, argument = (field.strip() for field in line.split("|", 1))
            current = entries.setdefault((module, argument), [])
            continue
        if current is not None:
            current.append(line.strip())
    return {key: " ".join(reason) for key, reason in entries.items()}


def test_every_split_sign_decision_is_listed_with_its_reason() -> None:
    """The gate, both ways. An unlisted split fails; so does an entry that is not one."""
    splits = _splits(_CENSUS.read_text(encoding="utf-8"))
    listed = _ledger(_LEDGER.read_text(encoding="utf-8"))

    unlisted = sorted(set(splits) - set(listed))
    assert not unlisted, (
        f"{len(unlisted)} arguments are refused in one function of their module and accepted "
        f"in another, with no reason recorded: {unlisted}. Either the split is wrong and one "
        "of the two functions has to change, or it is right and belongs in "
        "docs/api/split-sign-decisions.txt with the reason written out"
    )
    stale = sorted(set(listed) - set(splits))
    assert not stale, (
        f"docs/api/split-sign-decisions.txt explains {stale}, which is no longer split: the "
        "two sides agree now. Strike the entry and lower LISTED"
    )
    assert len(listed) <= LISTED, (
        f"{len(listed)} split sign decisions, over the {LISTED} this held before. The ledger "
        "only comes down: a new split is a question to answer, not an entry to add"
    )


def test_each_reason_names_a_function_from_each_side_of_its_split() -> None:
    """A reason about signs in general explains nothing about THIS disagreement.

    The ledger's own format line asks for a function from each side, which is the one check
    that makes a reason specific: naming the function that refuses and the function that does
    not forces the writer to have looked at both, and leaves the next reader somewhere to go.
    """
    splits = _splits(_CENSUS.read_text(encoding="utf-8"))
    listed = _ledger(_LEDGER.read_text(encoding="utf-8"))
    for key, reason in sorted(listed.items()):
        if key not in splits:
            continue  # a stale entry; the gate above is the one that reports it
        refused, accepted = splits[key]
        assert len(reason) >= _REASON_FLOOR, f"{key}: {len(reason)} characters of reason"
        assert any(function in reason for function in refused), (
            f"{key}: the reason names none of the functions that REFUSE a negative value "
            f"({sorted(refused)})"
        )
        assert any(function in reason for function in accepted), (
            f"{key}: the reason names none of the functions that ACCEPT one ({sorted(accepted)})"
        )


def test_the_ledger_pins_the_decisions_it_was_written_for() -> None:
    """Thirteen entries pass whatever they say, so the ones carrying a judgement are named.

    The ledger is hand-written and the census is generated, so the way to defeat the gate
    above is to change a formula and write a fresh entry for the split it opens. These rows
    are the judgements themselves, read off the committed census: a sign that is the answer,
    a sign that is a size, and a sign that is not an input.
    """
    splits = _splits(_CENSUS.read_text(encoding="utf-8"))

    # The split that is the library's standing example: one module, all three answers.
    refused, accepted = splits[("torsion", "torque")]
    assert refused == {"shaft_diameter_for_torque"}
    assert {"shaft_twist_angle", "shaft_torsional_stress"} <= accepted

    # A tooth is rated on a magnitude; the thrust a bearing takes has a direction.
    refused, accepted = splits[("gear", "tangential_load")]
    assert {"lewis_bending_stress", "agma_contact_stress"} <= refused
    assert {"helical_gear_axial_thrust", "gear_radial_load"} <= accepted

    # And the splits the fourteen fixes closed stay closed: these were split and are not.
    for module, argument in (
        ("illumination", "lumens_per_luminaire"),
        ("fastener", "preload"),
        ("fracture", "remote_stress"),
        ("fracture", "stress_intensity"),
        ("hall_petch", "friction_stress"),
    ):
        assert (module, argument) not in splits, (
            f"{module}.{argument} is split again; it was one of the fourteen the first run "
            "of this join closed"
        )


def test_the_contributing_page_counts_the_splits_this_gate_holds() -> None:
    """A count written in prose expires. This one is the ledger's own cap, so it is read."""
    import re

    page = " ".join(
        (_REPO / "docs" / "contributing-analysis.md").read_text(encoding="utf-8").split()
    )
    claim = re.search(r"The remaining (\d+) splits are right", page)
    assert claim is not None, "the split-sign section's count has moved off the page"
    assert int(claim.group(1)) == LISTED == len(_ledger(_LEDGER.read_text(encoding="utf-8")))


def test_the_detector_finds_a_split_and_only_a_split() -> None:
    """The gate is only as good as the join. Four censuses it has to read correctly."""
    header = "# a census\n"
    both = header + "\n".join(
        (
            "m.refuses_it | load | refused",
            "m.takes_it | load | signed",
        )
    )
    assert _splits(both) == {("m", "load"): (frozenset({"refuses_it"}), frozenset({"takes_it"}))}

    # All on one side is not a split, either way round.
    assert _splits(header + "m.a | load | refused\nm.b | load | refused") == {}
    assert _splits(header + "m.a | load | signed\nm.b | load | magnitude") == {}

    # The same argument name in two modules is two arguments, not a split.
    assert _splits(header + "one.a | load | refused\ntwo.b | load | signed") == {}

    # `magnitude` and `other` are answers, not refusals: each splits against a refusal.
    for response in ("magnitude", "other", "shape"):
        assert _splits(header + f"m.a | load | refused\nm.b | load | {response}"), response


def test_every_listed_entry_names_a_module_and_one_of_its_parameters() -> None:
    """Both halves of the key have to resolve, or the entry points at nothing."""
    from anvilate import analysis

    parameters: dict[str, set[str]] = defaultdict(set)
    for name in analysis.__all__:
        value = getattr(analysis, name)
        if inspect.isfunction(value):
            module = inspect.getmodule(value).__name__.split(".")[-1]
            parameters[module] |= set(inspect.signature(value).parameters)
    for module, argument in sorted(_ledger(_LEDGER.read_text(encoding="utf-8"))):
        assert module in parameters, f"{module} is not an analysis module with public functions"
        assert argument in parameters[module], f"no public function of {module} takes {argument}"
