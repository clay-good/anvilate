"""Execute the bundled examples so they stay green in CI (a runnable quickstart)."""

from __future__ import annotations

import ast
import math
import re
import runpy
import tempfile
from pathlib import Path

import pydantic
import pytest

from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity

_EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


_LEDGER = Path(__file__).resolve().parent.parent / "docs" / "api" / "example-figures-unchecked.txt"


def _unchecked() -> dict[str, set[str]]:
    """The figures the ratchet does not yet hold, by example, from the committed ledger.

    A line is ``example.py figure figure …``; ``#`` comments and blank lines are skipped.
    """
    out: dict[str, set[str]] = {}
    for line in _LEDGER.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name, *figures = stripped.split()
        out[name] = set(figures)
    return out


#: Read once: every helper and gate below reads the same ledger.
_UNCHECKED = _unchecked()

#: A grouped integer (``1,500``), or a decimal. **One** decimal place counts only where the
#: integer part has two or more digits: ``212.6`` is a computed magnitude, while ``1.7`` and
#: ``0.5`` are as often a ratio, a fraction or a code factor as a result, and holding those
#: would fail examples over figures that are not claims. Two or more decimal places count
#: whatever their size — ``1.92`` is a result.
_DISTINCTIVE = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+\.\d{2,}|\d{2,}\.\d)(?![\w])")


def _quoted_numbers(example: str) -> list[str]:
    """Every distinctive number an example's docstring quotes that its code does not carry.

    A figure written into the source is an input a reader can see; a figure that appears
    only in the prose is a *result*, and until something recomputes it, it is a claim with
    no gate — the same lens `tests/test_contract.py` applies to `docs/`, one level down.
    """
    source = (_EXAMPLES / example).read_text()
    docstring = ast.get_docstring(ast.parse(source)) or ""
    # Digit separators differ between prose and code — 27,000 in a docstring is 27_000.0
    # in the source — so both sides are compared with their separators removed.
    body = re.sub(r"(?<=\d)[_,](?=\d)", "", source.replace(docstring, "", 1))
    # A clause number is a citation, not a quantity: "29 CFR 1926.251(a)(4)" is the
    # rule's name and there is nothing to recompute about it.
    cited = set(re.findall(r"(?:CFR|§|Part)\s+(\S+)", docstring))
    return [
        number
        for number in sorted(set(_DISTINCTIVE.findall(docstring)))
        if number.replace(",", "") not in body and not any(number in citation for citation in cited)
    ]


def _narrated_numbers(example: str) -> list[str]:
    """The quoted figures this example is **held** to: everything but its ledger entry.

    The detector was narrower than its premise. It counted a figure only at two decimal
    places or more, so `212.6 MPa` and `139.7 N` — results, quoted as results — were
    invisible to the gate that exists to catch exactly that. Widening it put 68 example
    tests into failure at once, which is a measurement and not a change anybody can land,
    so the gap is a ledger instead: every figure in it is one the gate can see and does
    not yet hold, and `docs/api/example-figures-unchecked.txt` may only shrink.
    """
    held = _UNCHECKED.get(example, set())
    return [number for number in _quoted_numbers(example) if number not in held]


def _rounding_of(number: str) -> float:
    """Half of the last place the figure is written to.

    A decimal says its own precision. A grouped integer says it in trailing zeros:
    28,500 is quoted to the hundred and 7,673 to the unit, and holding the first to the
    unit would fail a correct value while holding the second to the hundred would pass a
    wrong one.
    """
    whole, _, fraction = number.replace(",", "").partition(".")
    if fraction:
        return 0.5 * 10 ** -len(fraction)
    zeros = len(whole) - len(whole.rstrip("0"))
    return 0.5 * 10**zeros


def _computed_values(namespace: dict) -> dict[str, float]:
    """Every number an example's own zero-argument entry points produce.

    Scorecard safety factors and the floats (or magnitudes) a summary dict returns —
    the values an example's docstring narrates. Callables that need arguments are the
    example's building blocks rather than its results, and are left alone.
    """
    import contextlib
    import io

    pool: dict[str, float] = {}
    for name, value in list(namespace.items()):
        if name.startswith("_") or name == "main" or not callable(value):
            continue
        code = getattr(value, "__code__", None)
        if code is None or code.co_argcount or code.co_kwonlyargcount:
            continue
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                result = value()
        except Exception:  # noqa: BLE001 — a helper that needs a live resource, not a result
            continue
        for key, number in _numbers_in(result):
            pool[f"{name}:{key}"] = number
    return pool


def _numbers_in(result: object, depth: int = 0) -> list[tuple[str, float]]:
    """Every number a summary carries, at whatever depth its shape puts it.

    An entry point answers in the shape its subject wants: a scorecard, a flat dict of
    floats, one quantity — but also a dict of dicts (the same screen in two materials)
    or a tuple (the governing combination and its demand). The shape is not the claim,
    so a figure one level in is as computed as a figure at the top, and reading only the
    top level excused figures the example does produce.
    """
    if depth > 3:
        return []
    if hasattr(result, "entries"):
        # Not every card's entry carries a safety factor: a margin stack reports a margin,
        # and reaching for the factor by name raises on a model that has no such field.
        return [
            (entry.name, getattr(entry, "safety_factor", None))
            for entry in result.entries
            if getattr(entry, "safety_factor", None) is not None
        ]
    if isinstance(result, bool):
        return []
    if isinstance(result, (int, float)):
        return [("", float(result))]
    if hasattr(result, "magnitude") and isinstance(result.magnitude, (int, float)):
        return [("", float(result.magnitude))]
    if isinstance(result, dict):
        items: list[tuple[str, object]] = [(str(key), value) for key, value in result.items()]
    elif isinstance(result, (list, tuple)):
        items = [(str(index), value) for index, value in enumerate(result)]
    else:
        return []
    found: list[tuple[str, float]] = []
    for key, value in items:
        found.extend(
            (f"{key}.{sub}" if sub else key, number)
            for sub, number in _numbers_in(value, depth + 1)
        )
    return found


def _assert_ledger_still_owes(example: str, pool: dict[str, float] | tuple[float, ...]) -> None:
    """The ledger's other end: an excused figure the example can already prove must leave.

    `_narrated_numbers` subtracts the ledger entry before the figures are checked, so an
    entry is a hole in the gate for as long as it stands — and nothing noticed when the
    example grew the value that fills it. The caps in
    :func:`test_the_unchecked_figure_ledger_only_shrinks` stop the ledger growing; this
    stops it standing still while the code moves underneath it.
    """
    owed = _UNCHECKED.get(example, set())
    if not owed:
        return
    values = pool.values() if isinstance(pool, dict) else pool
    provable = sorted(
        number
        for number in owed
        if any(
            abs(float(number.replace(",", "")) - computed) <= _rounding_of(number) * (1 + 1e-9)
            for computed in values
        )
    )
    assert not provable, (
        f"{example} now computes {provable}, which it is excused from in "
        "docs/api/example-figures-unchecked.txt; strike those figures from the ledger "
        "and lower its caps"
    )


def _assert_narrates_rendered(example: str, namespace: dict, *extra: float) -> None:
    """As :func:`_assert_narrates_computed`, but reading the entries' rendered detail too.

    Some figures a docstring quotes are printed by the check rather than returned by it —
    a deflection against its limit, a stress against an allowable. Those lines are the
    example's own output, so they count; they are a wider pool than the safety factors
    alone, which is why this is a separate helper rather than the default.
    """
    pool = dict(_computed_values(namespace))
    for name, value in list(namespace.items()):
        if name.startswith("_") or name == "main" or not callable(value):
            continue
        code = getattr(value, "__code__", None)
        if code is None or code.co_argcount or code.co_kwonlyargcount:
            continue
        try:
            import contextlib
            import io

            with contextlib.redirect_stdout(io.StringIO()):
                result = value()
        except Exception:  # noqa: BLE001 — a helper that needs a live resource
            continue
        for entry in getattr(result, "entries", ()):
            # Everything the line states except the required safety factor: a limit the
            # prose quotes ("L/360 = 6.94 mm") is a real figure, while "required minimum
            # 1.50" is a threshold that let a mutated figure match by coincidence.
            stated = re.sub(r"required minimum [\d.]+", "", entry.detail or "")
            for token in re.findall(r"-?\d+(?:\.\d+)?", stated):
                pool[f"{name}:{entry.name}:{token}"] = float(token)
    assert pool, f"{example} renders no values to check its docstring against"
    for index, given in enumerate(extra):
        pool[f"(given) {index}"] = given
    used = set()
    for number in _narrated_numbers(example):
        value_ = float(number.replace(",", ""))
        rounding = _rounding_of(number)
        matches = [
            name
            for name, computed in pool.items()
            if abs(value_ - computed) <= rounding * (1 + 1e-9)
        ]
        assert matches, (
            f"{example}'s docstring quotes {number} and the example neither computes "
            "nor prints such a value"
        )
        used.update(matches)
    unused = [pool[name] for name in pool if name.startswith("(given) ") and name not in used]
    assert not unused, f"{example}: no docstring figure uses {unused}"
    _assert_ledger_still_owes(example, pool)


def _assert_narrates_computed(example: str, namespace: dict, *extra: float) -> None:
    """Every figure the docstring narrates is one the example itself computes.

    The batch form of :func:`_assert_narrates`, for an example whose results all come
    back from its own entry points: it does not say *which* value a figure is, but a
    quoted number that matches none of them is a claim the example does not support,
    which is the drift this is here to catch.

    ``extra`` carries the figures the example narrates that its entry points do not
    return — a constant of the standard it reads out, an input it echoes, a closed form
    the prose compares against. Each one still has to be used by some figure, so the
    list cannot drift past what the prose claims, which is what :func:`_assert_narrates`
    checks for the values given to it.
    """
    pool = dict(_computed_values(namespace))
    assert pool, f"{example} exposes no computed values to check its docstring against"
    for index, value in enumerate(extra):
        pool[f"(given) {index}"] = value
    used = set()
    for number in _narrated_numbers(example):
        value = float(number.replace(",", ""))
        rounding = _rounding_of(number)
        matches = [
            name
            for name, computed in pool.items()
            if abs(value - computed) <= rounding * (1 + 1e-9)
        ]
        assert matches, (
            f"{example}'s docstring quotes {number} and the example computes no such value "
            f"(it computes {sorted(pool.items())})"
        )
        used.update(matches)
    unused = [pool[name] for name in pool if name.startswith("(given) ") and name not in used]
    assert not unused, f"{example}: no docstring figure uses {unused}"
    _assert_ledger_still_owes(example, pool)


def _assert_narrates(example: str, *computed: float) -> None:
    """Every number the docstring narrates is one of ``computed``, to its own precision.

    Both directions are checked: a quoted figure with no computed value behind it fails,
    and a computed value no figure uses fails too — a list that has drifted past what the
    prose actually claims is a gate reporting coverage it does not have.
    """
    used = set()
    for number in _narrated_numbers(example):
        value = float(number.replace(",", ""))
        rounding = _rounding_of(number)
        matches = [c for c in computed if abs(value - c) <= rounding * (1 + 1e-9)]
        assert matches, f"{example}'s docstring quotes {number} and nothing computes it"
        used.update(matches)
    unused = [c for c in computed if c not in used]
    assert not unused, f"{example}: no docstring figure uses {unused}"
    _assert_ledger_still_owes(example, computed)


# Three examples quote a figure that is not this library's to compute: a code factor
# the docs say the caller applies, or a physical constant of the source being screened.
# Each is named with the reason, and the gate below refuses an entry that has one of
# its own values behind it — the list cannot grow into an exemption for ordinary drift.
_EXAMPLES_NARRATING_AN_EXTERNAL_FIGURE = {
    "gamma_shield_thickness.py": "Co-60's 1.25 MeV photon energy, a property of the source",
    "rc_floor_beam.py": "ACI's φ = 0.90, documented as the engineer's to apply",
    "rc_t_beam_floor.py": "the same φ = 0.90",
}


def test_every_example_checks_the_figures_its_prose_quotes():
    """The ratchet: an example either checks its narrated figures, or names why it cannot.

    A new example that narrates a result and checks none of it fails here, and an entry
    whose figures the library *can* compute fails here too, so the list cannot drift
    into an excuse. It started this session at 128 entries.
    """
    gated = {
        call.args[0].value
        for call in ast.walk(ast.parse(Path(__file__).read_text()))
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id
        in ("_assert_narrates", "_assert_narrates_computed", "_assert_narrates_rendered")
        and call.args
        and isinstance(call.args[0], ast.Constant)
    }
    ungated = sorted(
        example.name
        for example in _EXAMPLES.glob("*.py")
        if _narrated_numbers(example.name) and example.name not in gated
    )
    excused = set(_EXAMPLES_NARRATING_AN_EXTERNAL_FIGURE)
    stale = sorted(excused - set(ungated))
    assert not stale, f"these are gated now and can leave the list: {stale}"
    unlisted = sorted(set(ungated) - excused)
    assert not unlisted, (
        f"these examples narrate a figure nothing recomputes: {unlisted}. Call "
        "_assert_narrates (or _assert_narrates_computed) in the test that runs each, or "
        "add it to _EXAMPLES_NARRATING_AN_EXTERNAL_FIGURE with the reason."
    )
    for name, reason in _EXAMPLES_NARRATING_AN_EXTERNAL_FIGURE.items():
        assert reason.strip(), f"{name} is excused without a reason"


def _names_reaching_an_execution_call() -> set[str]:
    """Example filenames this file passes to something that actually runs them.

    Read out of the syntax tree rather than searched for in the text. The filename has to be
    a string literal inside a call to a *runner* — a function whose own body reaches
    `runpy.run_path` or `subprocess` — so a name that appears in a comment, in a docstring,
    or as a key in one of the exemption dicts does not count.
    """
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    runners = {"run_path"}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        body = ast.dump(node)
        if "run_path" in body or "subprocess" in body:
            runners.add(node.name)
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        callee = getattr(node.func, "attr", getattr(node.func, "id", ""))
        if callee not in runners:
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                if inner.value.endswith(".py"):
                    found.add(inner.value)
    return found


def test_the_target_band_example_shows_all_three_verdicts_and_both_routes():
    """The capability that shipped with no worked example, and cost four defects for it.

    `constraints.max_safety_factor` is a published 1.3.0 schema field, `OVER_MARGIN` is a
    published enum member, and the status is rendered specially by `governing()`, the bundle
    roll-up, the calculation report and the QIF exporter. Nothing in 491 examples exercised
    the flow end to end, and each of those four surfaces was wrong about it.

    Three thicknesses of one padeye against a 2.00-4.00 band give all three verdicts, and
    the middle one is the point: at 12 mm net tension lands on 4.00 and pin bearing on 2.00,
    so both limit states sit exactly on a bound. Without the ceiling, 20 mm and 12 mm are
    both "pass" and nothing tells a reviewer one of them is 8 mm of wasted plate.
    """
    namespace = runpy.run_path(str(_EXAMPLES / "over_margin_target_band.py"))

    oversized = namespace["screen_the_oversized_plate"]()
    assert oversized.status is CheckStatus.OVER_MARGIN
    assert [e.name for e in oversized.over_margin()] == ["padeye net tension"]
    # The governing check follows the band rather than the tightest passing number.
    governing = oversized.governing()
    assert governing.status is CheckStatus.OVER_MARGIN
    assert governing.name == "padeye net tension"
    # A pass needs no repair hint, and an over-margin entry is a pass.
    assert governing.repair_hint is None

    right = namespace["screen_the_right_plate"]()
    assert right.status is CheckStatus.PASS
    assert right.over_margin() == ()
    factors = {e.name: e.safety_factor for e in right.entries if e.safety_factor is not None}
    assert factors["padeye net tension"] == pytest.approx(4.0, abs=0.01)
    assert factors["padeye pin bearing"] == pytest.approx(2.0, abs=0.01)

    assert namespace["screen_the_thin_plate"]().status is CheckStatus.FAIL

    # The document route asks for the same band and reaches the same verdict.
    assert namespace["screen_the_document"]("20 mm").status is CheckStatus.OVER_MARGIN
    assert namespace["screen_the_document"]("12 mm").status is CheckStatus.PASS

    _assert_narrates_rendered("over_margin_target_band.py", namespace)


def test_the_helical_thrust_couple_example_lets_the_hand_decide_the_verdict():
    """The hand of a helix is not cosmetic, and a helix is not a surcharge on the shaft.

    One gearbox, one shaft, one required factor; the only difference between the two builds
    is which way the teeth lean. The right-hand build passes and the left-hand one fails,
    and the right-hand build is *milder* than the same gearbox cut straight — so neither
    "the helix makes it worse" nor "the hand is the gear shop's business" survives.
    """
    namespace = runpy.run_path(str(_EXAMPLES / "helical_shaft_thrust_couple.py"))

    cards = {hand: namespace["screen_pinion_shaft"](hand) for hand in ("right", None, "left")}
    assert cards["right"].status is CheckStatus.PASS
    assert cards["left"].status is CheckStatus.FAIL
    assert cards[None].status is CheckStatus.FAIL
    assert cards["right"].governing().name == "rotating-shaft fatigue"

    # The couple moves the bending either side of the spur case, by the hand.
    peaks = {
        hand: namespace["peak_bending"](hand).to("N*m").magnitude
        for hand in ("right", None, "left")
    }
    assert peaks["right"] < peaks[None] < peaks["left"]

    # The thrust itself is the same size either way and reverses with the hand; the
    # locating bearing is the one that reports it.
    thrusts = {hand: namespace["thrust_reaction"](hand).to("N").magnitude
               for hand in ("right", "left")}  # fmt: skip
    assert thrusts["right"] == pytest.approx(-thrusts["left"], rel=1e-12)
    assert abs(thrusts["right"]) == pytest.approx(
        namespace["mesh_loads"]()["axial"].to("N").magnitude, rel=1e-12
    )

    _assert_narrates(
        "helical_shaft_thrust_couple.py",
        *(value.to("N").magnitude for value in namespace["mesh_loads"]().values()),
        *(
            next(e for e in cards[hand].entries if e.name == "rotating-shaft fatigue").safety_factor
            for hand in ("right", "left")
        ),
    )


def test_the_reducer_mass_study_finds_a_heavier_design_than_the_drawing():
    """The study's answer is the uncomfortable one, so it is the one worth pinning.

    Three things are checked, because each of them is a claim the prose makes. The
    drawing's design fails, and on pitting rather than on the shaft a reader would be
    tempted to shave. The search's own best design is *heavier* than that failing one —
    a search that came back lighter would mean it had found a design the screens let
    through, and the point of the example is that there is none. And it is locally
    confirmed with pitting on its limit, which is what says the answer converged rather
    than ran out of budget in a feasible corner.
    """
    namespace = runpy.run_path(str(_EXAMPLES / "reducer_mass_study.py"))
    base = namespace["BASE"]

    drawing = namespace["mesh_card"](base)
    assert drawing.status is CheckStatus.FAIL
    assert drawing.governing().name == "surface pitting"
    assert namespace["shaft_card"](base).status is CheckStatus.PASS

    result = namespace["study"]()
    assert result.best is not None
    assert result.confirmed, "the best design has a better feasible neighbor"
    design = namespace["best_design"](result)
    for card in (namespace["mesh_card"](design), namespace["shaft_card"](design)):
        assert card.status is CheckStatus.PASS

    # The lightest passing design is heavier than the drawing that does not pass.
    assert namespace["mass"](design) > namespace["mass"](base)
    # The mesh tier refutes points on its own, which is what the tiering buys.
    assert any(point.tiers == ("gear mesh",) for point in result.points)
    assert any(point.tiers == ("gear mesh", "pinion shaft") for point in result.points)

    def factor(card, name):
        return next(e for e in card.entries if e.name == name).safety_factor

    _assert_narrates(
        "reducer_mass_study.py",
        factor(drawing, "surface pitting"),
        factor(namespace["mesh_card"](design), "surface pitting"),
        factor(namespace["shaft_card"](design), "torsional twist"),
        namespace["mass"](base),
        namespace["mass"](design),
        *(design[name] for name in ("module", "diameter", "face_width")),
    )


def test_the_reducer_housing_does_not_bind_the_mass_study():
    """add-design-optimization 2.4's housing half. Each design gets the housing its own
    gears need -- bores 40 module apart, each the 62-series bearing its shaft takes -- under
    its own bearing reactions, and the converged peak deflection is about a micron for both
    the drawing and the search's answer, far inside the 10 um the study allows a seat. The
    finer module loads its bores harder and moves them a little more."""
    pytest.importorskip("netgen")
    from anvilate.fea import SolverError, find_solver

    try:
        find_solver()
    except SolverError as missing:
        pytest.skip(f"no admitted CalculiX here: {missing}")
    namespace = runpy.run_path(str(_EXAMPLES / "reducer_mass_study.py"))
    searched = {"module": 2.67, "diameter": 24.73, "face_width": 68.10}  # the study's answer
    assert namespace["bearing_for"](28.0).designation == "6206"
    assert namespace["bearing_for"](24.73).designation == "6205"
    moved = {}
    for label, design in (("drawing", namespace["BASE"]), ("search", searched)):
        with tempfile.TemporaryDirectory() as folder:
            (entry,) = namespace["housing_card"](design, folder).entries
        assert entry.status is CheckStatus.PASS
        moved[label] = namespace["SEAT_LIMIT_MM"] / entry.safety_factor
    assert moved["drawing"] == pytest.approx(0.000944, rel=0.02)
    assert moved["drawing"] < moved["search"] < 0.0011


def test_every_example_is_executed_by_this_file():
    """An example nobody runs is an example nobody notices breaking.

    This used to ask whether the filename appeared anywhere in this file's *text*. Every one
    of the 491 does reach a real execution call today — measured — but a substring gate is
    satisfied by a mention, so an example added in a comment, or listed in one of the
    exemption dicts below and never run, would have passed. That is the failure mode this
    repository has been burned by more than once, and the file it guards is the public
    teaching surface.

    So the runners are found in the syntax tree — functions whose bodies reach
    `runpy.run_path` or `subprocess` — and a filename counts only as a literal argument to
    one of them.
    """
    executed = _names_reaching_an_execution_call()
    assert len(executed) >= 400, (
        f"only {len(executed)} example names reach a runner; the way this file executes "
        "examples changed and the detector no longer sees it"
    )
    unexecuted = sorted(p.name for p in _EXAMPLES.glob("*.py") if p.name not in executed)
    assert not unexecuted, (
        f"examples with no test in tests/test_examples.py (they never run in CI): "
        f"{unexecuted}. Naming one in a comment or an exemption list does not run it."
    )


def test_cantilever_bracket_example_screens_to_a_failing_scorecard():
    # run_path executes the module without triggering its __main__ block.
    namespace = runpy.run_path(str(_EXAMPLES / "cantilever_bracket_check.py"))
    card = namespace["screen_cantilever_bracket"]()
    # The aluminum bracket passes yield but fails deflection -> overall FAIL.
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert by_name["bending yield"].status is CheckStatus.PASS
    assert by_name["tip deflection"].status is CheckStatus.FAIL


def test_bolted_joint_example_screens_to_a_passing_scorecard():
    namespace = runpy.run_path(str(_EXAMPLES / "bolted_joint_check.py"))
    card = namespace["screen_bolted_joint"]()
    # The joint is sized so both bearing and shear pass -> overall PASS.
    assert card.status is CheckStatus.PASS
    assert {e.name for e in card.entries} == {"plate bearing", "bolt shear"}
    assert all(e.passed for e in card.entries)


def test_motor_mount_example_flags_a_resonance():
    namespace = runpy.run_path(str(_EXAMPLES / "motor_mount_resonance.py"))
    card = namespace["screen_motor_mount"]()
    # The flexible bracket resonates below the running speed -> FAIL.
    assert card.status is CheckStatus.FAIL
    assert [e.name for e in card.entries] == ["mount resonance"]


def test_mezzanine_structure_example_passes():
    namespace = runpy.run_path(str(_EXAMPLES / "mezzanine_structure.py"))
    card = namespace["screen_mezzanine"]()
    # A well-sized mezzanine: the beam (bending + deflection + shear) and both
    # posts pass.
    assert card.status is CheckStatus.PASS
    assert len(card.entries) == 5
    assert all(e.passed for e in card.entries)


def test_skid_frame_document_example_names_the_member_that_fails():
    namespace = runpy.run_path(str(_EXAMPLES / "skid_frame_document.py"))
    card = namespace["screen_skid_frame"]()
    assert card.status is CheckStatus.FAIL
    # Both eyes' checks are in one card, and the member prefix is what keeps the two
    # identically named checks apart. Without it a reader cannot tell which eye failed.
    names = [e.name for e in card.entries if e.name.startswith("member")]
    assert names == [
        "member 1 (lifting_lug): front eye net tension",
        "member 1 (lifting_lug): front eye pin bearing",
        "member 2 (lifting_lug): rear eye net tension",
        "member 2 (lifting_lug): rear eye pin bearing",
    ]
    assert card.governing().name == "member 2 (lifting_lug): rear eye net tension"
    # The single-element path is unchanged by the composite: the same front eye declared
    # on its own screens to the same two checks, without a member prefix.
    alone = namespace["screen_front_eye_only"]()
    assert alone.status is CheckStatus.PASS
    assert "front eye net tension" in {e.name for e in alone.entries}
    _assert_narrates_computed("skid_frame_document.py", namespace)


def test_lifting_padeye_example_flags_pin_bearing():
    namespace = runpy.run_path(str(_EXAMPLES / "lifting_padeye.py"))
    card = namespace["screen_padeye"]()
    # Net tension and weld pass, but the pin bearing is short of the 2.0 rigging
    # safety factor -> the assembly FAILs, catching an under-sized pin/hole.
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert by_name["padeye net tension"].passed
    assert by_name["padeye_weld weld shear"].passed
    assert not by_name["padeye pin bearing"].passed


def test_brace_tie_example_is_governed_by_net_rupture():
    namespace = runpy.run_path(str(_EXAMPLES / "brace_tie_check.py"))
    card = namespace["screen_brace_tie"]()
    # Both §D2 limit states pass, but shear lag makes net rupture the tighter one:
    # a gross-area-only check would report the looser gross-yield safety factor.
    assert card.status is CheckStatus.PASS
    by_name = {e.name: e for e in card.entries}
    gross = by_name["brace gross yielding"]
    net = by_name["brace net rupture"]
    assert gross.passed and net.passed

    def _sf(entry) -> float:
        # detail reads "safety factor 2.42 vs required minimum 1.67"
        return float(entry.detail.split("safety factor ")[1].split(" ")[0])

    assert _sf(net) < _sf(gross)


def test_load_and_validate_spec_example_round_trips():
    namespace = runpy.run_path(str(_EXAMPLES / "load_and_validate_spec.py"))
    spec = namespace["load_and_validate"]()
    # The golden NEMA 23 bracket spec loads, validates, and round-trips.
    assert spec.name == "nema23_bracket"
    assert spec.material.ref == "AA-6061-T6"


def test_evidence_bundle_example_collects_a_cited_trail():
    namespace = runpy.run_path(str(_EXAMPLES / "evidence_bundle.py"))
    records = namespace["build_evidence"]()
    # Material, two standard components, the ISO 2768 general class, the ISO 286
    # fit on the bore, and ISO 1101 for the geometric call-out -- each cited.
    kinds = [r.kind for r in records]
    assert kinds == ["material", "component", "component", "tolerance", "tolerance", "tolerance"]
    assert {r.ref for r in records} >= {"AA-6061-T6", "NEMA23", "6204", "pilot_bore"}
    assert all(r.sources and all(r.sources) for r in records)


def test_dfm_process_example_flags_and_suggests():
    namespace = runpy.run_path(str(_EXAMPLES / "dfm_process_check.py"))
    result = namespace["screen_manufacturability"]()
    # FDM (0.20 mm floor) cannot hold a 0.02 mm band -> flagged, with tighter
    # processes suggested finest-first.
    assert result["check"].achievable is False
    assert result["alternatives"]  # non-empty
    assert "grinding" in result["alternatives"]
    # The FDM floor the docstring quotes, from the process table itself.
    _assert_narrates(
        "dfm_process_check.py",
        result["check"].finest.to("mm").magnitude,
    )


def test_tolerance_stackup_example_worst_case_fails_but_yield_is_high():
    namespace = runpy.run_path(str(_EXAMPLES / "tolerance_stackup.py"))
    result = namespace["analyze_gap"]()
    # Nominal 0.3 mm gap; worst-case floor 0.20 mm breaks the 0.25 mm minimum, yet
    # the Monte Carlo yield shows almost every assembly clears it -- the classic
    # statistical-tolerancing result.
    assert result["worst_case"].nominal.to("mm").magnitude == pytest.approx(0.3)
    assert result["worst_case_ok"] is False
    assert 0.98 < result["predicted_yield"] < 1.0
    # The worst-case floor the docstring quotes, in millimetres.
    _assert_narrates(
        "tolerance_stackup.py",
        result["worst_case"].lower.to("mm").magnitude,
    )


def test_column_base_plate_example_governed_by_plate_bending():
    namespace = runpy.run_path(str(_EXAMPLES / "column_base_plate.py"))
    card = namespace["screen_base_plate_design"]()
    # Bearing passes comfortably (SF 4.25) but the 25 mm plate's bending stress
    # sits at yield -> plate bending governs and FAILs the 1.5 requirement.
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert by_name["col_base concrete bearing"].passed
    assert not by_name["col_base plate bending"].passed
    # The concrete bearing fraction the docstring names, from the pack that applies it.
    from anvilate.packs import structural as _structural

    _assert_narrates("column_base_plate.py", _structural._CONCRETE_BEARING_FRACTION)


def test_coped_beam_web_example_is_governed_by_shear_rupture():
    namespace = runpy.run_path(str(_EXAMPLES / "coped_beam_web_shear.py"))
    card = namespace["screen_coped_web"]()
    # Both §J4.2 limit states pass the Omega=2.00 requirement, but the three
    # bolt-hole deductions make shear rupture (SF ~2.32) the tighter limit state
    # over gross shear yielding (SF ~2.42).
    assert card.status is CheckStatus.PASS
    by_name = {e.name: e for e in card.entries}
    yielding = by_name["coped web shear yielding"]
    rupture = by_name[
        "coped web shear rupture"
    ]  # The 0.60 both §J4.2 limit states share, from the pack that applies it.
    from anvilate.packs import structural as _structural

    _assert_narrates("coped_beam_web_shear.py", _structural._SHEAR_STRENGTH_FRACTION)
    assert yielding.passed and rupture.passed

    def _sf(entry) -> float:
        # detail reads "safety factor 2.32 vs required minimum 2.0"
        return float(entry.detail.split("safety factor ")[1].split(" ")[0])

    assert _sf(rupture) < _sf(yielding)


def test_beam_bearing_web_checks_example_is_governed_by_crippling():
    namespace = runpy.run_path(str(_EXAMPLES / "beam_bearing_web_checks.py"))
    result = namespace["end_bearing_capacity"]()
    yielding = result["yielding"].to("kN").magnitude
    crippling = result["crippling"].to("kN").magnitude
    # At this short end bearing the thin web buckles (crippling) before it crushes
    # (yielding), so crippling is the smaller strength and governs the ~213 kN capacity.
    assert crippling < yielding
    assert result["governing"] is result["crippling"]
    assert crippling == pytest.approx(212.6, abs=0.5)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("beam_bearing_web_checks.py", namespace)


def test_rc_t_beam_floor_example_flange_adds_strength_and_ductility():
    namespace = runpy.run_path(str(_EXAMPLES / "rc_t_beam_floor.py"))
    r = namespace["floor_beam_capacity"]()
    # The flange adds strength ...
    assert r["t_beam_moment_kn_m"] > r["web_only_moment_kn_m"]
    assert r["t_beam_moment_kn_m"] == pytest.approx(649, abs=5)
    # ... and keeps the section far more ductile (net tensile strain well past 0.005).
    assert r["t_beam_strain"] > 0.02
    assert r["web_only_strain"] < r["t_beam_strain"]


def test_gear_shaft_assembly_example_sizes_three_subsystems():
    namespace = runpy.run_path(str(_EXAMPLES / "gear_shaft_assembly.py"))
    result = namespace["size_the_shaft_assembly"]()
    # The DE-Goodman fatigue diameter drives the design (~28.5 mm, rounded to 30).
    assert result["shaft_diameter_mm"] == pytest.approx(28.5, abs=0.5)
    # The key length and bearing life follow from that shaft, each a real number.
    assert 10 < result["key_length_mm"] < 30
    assert result["bearing_life_hours"] > 50000


def test_cfrp_ply_example_shows_the_anisotropy():
    namespace = runpy.run_path(str(_EXAMPLES / "cfrp_ply_anisotropy.py"))
    p = namespace["ply_properties"]()
    # A unidirectional ply is an order of magnitude stiffer along the fibers than across.
    assert p["longitudinal_modulus_mpa"] > 10 * p["transverse_modulus_mpa"]
    assert p["longitudinal_modulus_mpa"] == pytest.approx(139400, rel=0.01)
    assert p["longitudinal_strength_mpa"] == pytest.approx(2428, abs=5)


def test_aluminum_ladder_rail_example_is_buckling_governed():
    namespace = runpy.run_path(str(_EXAMPLES / "aluminum_ladder_rail.py"))
    r = namespace["rail_strengths"]()
    # Aluminum's low modulus makes the slender strut buckle far below the material
    # strength it reaches in tension.
    assert r["buckling_stress_mpa"] < r["tension_stress_mpa"]
    assert r["buckling_stress_mpa"] == pytest.approx(91.2, abs=0.5)
    assert r["tension_stress_mpa"] == pytest.approx(240, abs=1)
    # kL/r = 80 is past C_c, so this is the elastic branch — and the branch carries the
    # 0.85 out-of-straightness knockdown. Without it the answer would be 107 MPa, which
    # is what the generic straight-line/Euler evaluator returns and what this example
    # used to print: 17.6% unconservative on the number the prose quotes.
    assert r["intersection_slenderness"] < 80.0
    assert r["buckling_stress_mpa"] == pytest.approx(0.85 * math.pi**2 * 69600 / 80.0**2, rel=1e-9)

    # The ADM constants the docstring reads out and the knockdown its last paragraph is
    # about — none of which the summary dict returns.
    from anvilate.analysis import aluminum as _aluminum

    constants = namespace["aluminum_buckling_constants"](
        compressive_yield=namespace["COMPRESSIVE_YIELD"], elastic_modulus=namespace["MODULUS"]
    )
    _assert_narrates_computed(
        "aluminum_ladder_rail.py",
        namespace,
        constants.slope_member.to("MPa").magnitude,
        _aluminum._OUT_OF_STRAIGHTNESS,
        # The three figures the prose reads out of the alloy: the modulus in the gigapascals
        # it is quoted in, the ADM intercept B_c, and the percentage the knockdown is worth
        # -- which is the whole point of the last paragraph and was quoted without a gate.
        namespace["MODULUS"].to("GPa").magnitude,
        constants.intercept_member.to("MPa").magnitude,
        (1.0 / _aluminum._OUT_OF_STRAIGHTNESS - 1.0) * 100.0,
    )


def test_masonry_wall_slenderness_example_combined_check_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "masonry_wall_slenderness.py"))
    a = namespace["wall_check"]()
    # The allowable stress falls monotonically as the wall gets more slender.
    assert a["Fa_hr_30_mpa"] > a["Fa_hr_60_mpa"] > a["Fa_hr_90_mpa"]
    # A slender wall (h/r = 90) has shed nearly 40% of the stocky (h/r = 30) allowable.
    assert a["Fa_hr_90_mpa"] / a["Fa_hr_30_mpa"] < 0.65
    # Gravity alone passes comfortably, but adding the out-of-plane wind bending pushes
    # the TMS 402 unity ratio past 1.0 — the combined check, not either stress, governs.
    assert a["axial_utilization"] < 0.6
    assert a["combined_unity"] > 1.0
    assert a["combined_unity"] == pytest.approx(1.01, abs=0.02)
    # The 0.25·f'm the allowable starts from, recovered at zero slenderness.
    from anvilate.analysis import masonry_allowable_axial_stress

    strength = Quantity.parse("10 MPa")
    _assert_narrates(
        "masonry_wall_slenderness.py",
        masonry_allowable_axial_stress(masonry_strength=strength, slenderness_ratio=1e-9)
        .to("MPa")
        .magnitude
        / strength.to("MPa").magnitude,
        a["axial_utilization"],
    )


def test_clay_backfill_tension_crack_example():
    namespace = runpy.run_path(str(_EXAMPLES / "clay_backfill_tension_crack.py"))
    p = namespace["backfill_pressures"]()
    # A tension crack opens over a substantial fraction of the wall.
    assert p["tension_crack_m"] == pytest.approx(2.38, abs=0.05)
    # Surface pressure is tensile (negative), base pressure compressive.
    assert p["surface_pressure_kpa"] < 0
    assert p["base_pressure_kpa"] > 0


def test_masonry_wall_scorecard_example_combined_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "masonry_wall_scorecard.py"))
    w = namespace["wall_scorecards"]()
    assert w["light_status"] == "pass"
    assert w["design_status"] == "fail"
    # The combined axial+flexure check is what fails under design wind (gravity axial passes).
    assert "combined axial + flexure" in w["design_failures"]


def test_transmission_shaft_example_is_governed_by_windup_not_strength():
    namespace = runpy.run_path(str(_EXAMPLES / "transmission_shaft_scorecard.py"))
    limits = namespace["shaft_limits"]()
    assert limits["status"] == "fail"
    factors = limits["factors"]
    # Strength and fatigue are comfortable; the fourth-power check is the one that fails,
    # which is the whole claim the example is written to make.
    assert factors["combined bending and torsion"] > 2.0
    assert factors["rotating-shaft fatigue"] > 2.0
    assert factors["torsional twist"] < 1.0
    wanted = limits["wanted"]
    assert wanted["torsional twist"] == max(wanted.values())
    _assert_narrates(
        "transmission_shaft_scorecard.py",
        factors["combined bending and torsion"],
        factors["rotating-shaft fatigue"],
        factors["torsional twist"],
        wanted["combined bending and torsion"],
    )


def test_drive_train_example_passes_the_shaft_and_fails_its_neighbours():
    namespace = runpy.run_path(str(_EXAMPLES / "drive_train_scorecard.py"))
    train = namespace["drive_train"]()
    assert train["statuses"] == {"shaft": "pass", "key": "fail", "bearing": "fail"}
    # The example's claim is that nothing a failing check names is the shaft diameter.
    assert "diameter" not in set(train["levers"].values())
    factors = train["factors"]
    # The card carries the life as a ratio, so the hours the docstring quotes are rebuilt
    # here from the published law rather than read back off the rounded factor.
    equivalent = 0.56 * 4.2 + 1.45 * 1.1
    hours = (35.1 / equivalent) ** 3 * 1.0e6 / (60.0 * 1450.0)
    assert factors["bearing rating life"] == pytest.approx(hours / 20000.0, abs=0.005)
    _assert_narrates("drive_train_scorecard.py", factors["key side bearing"], hours)


def test_compression_spring_example_names_one_knob_and_two_directions():
    namespace = runpy.run_path(str(_EXAMPLES / "compression_spring_scorecard.py"))
    limits = namespace["spring_limits"]()
    assert limits["status"] == "fail"
    levers = limits["levers"]
    assert levers["solid-height clearance"] == ("free_length", "increase")
    assert levers["lateral buckling"] == ("free_length", "decrease")
    _assert_narrates("compression_spring_scorecard.py", limits["clearance_length"])


def test_gear_mesh_example_names_two_different_modules():
    namespace = runpy.run_path(str(_EXAMPLES / "gear_mesh_scorecard.py"))
    limits = namespace["mesh_limits"]()
    assert limits["status"] == "fail"
    levers = limits["levers"]
    bending = levers["tooth-root bending"]
    pitting = levers["surface pitting"]
    assert bending[0] == pitting[0] == "module"
    # Two answers from one knob, which is the example's whole claim.
    assert pitting[1] > bending[1]
    _assert_narrates("gear_mesh_scorecard.py", bending[1], pitting[1])


def test_pump_duty_scorecard_example_sound_passes_marginal_fails():
    namespace = runpy.run_path(str(_EXAMPLES / "pump_duty_scorecard.py"))
    d = namespace["duty_scorecards"]()
    assert d["sound_status"] == "pass"
    assert d["marginal_status"] == "fail"
    assert "motor rating" in d["marginal_failures"]
    assert "NPSH margin" in d["marginal_failures"]


def test_retaining_wall_scorecard_example_good_passes_weak_fails():
    namespace = runpy.run_path(str(_EXAMPLES / "retaining_wall_scorecard.py"))
    w = namespace["wall_scorecards"]()
    assert w["good_status"] == "pass"
    assert w["weak_status"] == "fail"
    # The under-built wall fails both external-stability checks.
    assert "overturning" in w["weak_failures"]
    assert "sliding" in w["weak_failures"]


def test_spread_footing_scorecard_example_passes_then_fails():
    namespace = runpy.run_path(str(_EXAMPLES / "spread_footing_scorecard.py"))
    s = namespace["footing_scorecards"]()
    # The service load passes the bearing check; the overload fails it — a cited pass/fail.
    assert s["service_status"] == "pass"
    assert s["overloaded_status"] == "fail"
    assert "3.32" in s["service_detail"]


def test_strip_footing_bearing_example_deeper_founding_lifts_capacity():
    namespace = runpy.run_path(str(_EXAMPLES / "strip_footing_bearing.py"))
    cap = namespace["footing_capacity"]()
    # Founding the same footing deeper adds surcharge (q = gamma*D_f) and raises capacity.
    assert cap["q_ult_D1.5_kpa"] > cap["q_ult_D0.5_kpa"]
    assert cap["q_allow_D1.5_kpa"] > cap["q_allow_D0.5_kpa"]
    # The allowable is the ultimate over the factor of safety of 3.
    assert cap["q_allow_D0.5_kpa"] == pytest.approx(cap["q_ult_D0.5_kpa"] / 3.0, rel=1e-9)
    assert cap["q_ult_D0.5_kpa"] == pytest.approx(1322, abs=5)


def test_clay_layer_settlement_example_fails_serviceability_over_years():
    namespace = runpy.run_path(str(_EXAMPLES / "clay_layer_settlement.py"))
    s = namespace["settlement_summary"]()
    # The soil is strong but the layer consolidates far past a 25 mm serviceability limit.
    assert s["ultimate_settlement_mm"] == pytest.approx(97, abs=2)
    assert s["ultimate_settlement_mm"] > 25.0
    # Reaching 90% consolidation takes years, not days — T_v(90%) = 0.848.
    assert s["time_factor"] == pytest.approx(0.848, abs=0.001)
    assert s["years_to_target"] > 5.0


def test_retaining_wall_stability_example_bearing_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "retaining_wall_stability.py"))
    s = namespace["wall_stability"]()
    # Overturning and sliding both pass their usual minimums.
    assert s["fs_overturning"] >= 2.0
    assert s["fs_sliding"] >= 1.5
    # But the resultant is outside the middle third, so the heel lifts off and the toe
    # pressure spikes — the governing check is bearing, not stability.
    assert s["q_min_kpa"] == pytest.approx(0.0, abs=1e-9)
    assert s["q_max_kpa"] == pytest.approx(148, abs=2)


def test_pump_line_pressure_drop_example_fittings_are_not_minor():
    namespace = runpy.run_path(str(_EXAMPLES / "pump_line_pressure_drop.py"))
    r = namespace["line_losses"]()
    assert r["reynolds"] == pytest.approx(2e5, rel=1e-6)
    assert r["friction_factor"] == pytest.approx(0.0187, abs=0.0005)
    # The fitting head is a real fraction of the friction head, worth ~30 m of extra pipe.
    assert r["fitting_head_m"] > 0.2 * r["friction_head_m"]
    assert r["equivalent_fitting_length_m"] == pytest.approx(29, abs=3)
    # Total pressure the pump must supply.
    assert r["pressure_drop_kpa"] == pytest.approx(48, abs=2)


def test_drainage_channel_capacity_example_passes_and_is_subcritical():
    namespace = runpy.run_path(str(_EXAMPLES / "drainage_channel_capacity.py"))
    c = namespace["channel_check"]()
    # The channel carries more than the 4.5 m3/s design storm.
    assert c["discharge_m3s"] == pytest.approx(5.19, abs=0.05)
    assert c["discharge_m3s"] > 4.5
    # Subcritical flow: Fr < 1 and the flow depth exceeds the critical depth — same verdict.
    assert c["froude"] < 1.0
    assert c["flow_depth_m"] > c["critical_depth_m"]
    assert c["critical_depth_m"] == pytest.approx(0.67, abs=0.02)


def test_trapezoidal_canal_capacity_example_carries_and_is_subcritical():
    namespace = runpy.run_path(str(_EXAMPLES / "trapezoidal_canal_capacity.py"))
    c = namespace["canal_capacity"]()
    # The canal carries more than its 5 m3/s design flow, subcritically.
    assert c["discharge_m3s"] > 5.0
    assert c["discharge_m3s"] == pytest.approx(6.2, abs=0.2)
    assert c["froude"] < 1.0


def test_weir_flow_gauging_example_vnotch_reads_lower():
    namespace = runpy.run_path(str(_EXAMPLES / "weir_flow_gauging.py"))
    w = namespace["weir_discharges"]()
    # At the same head the V-notch passes far less than the 1 m rectangular crest.
    assert w["vnotch_lps"] < w["rectangular_lps"]
    assert w["rectangular_lps"] == pytest.approx(301, abs=5)
    assert w["vnotch_lps"] == pytest.approx(68, abs=3)


def test_spillway_stilling_basin_example_jump_dissipates_energy():
    namespace = runpy.run_path(str(_EXAMPLES / "spillway_stilling_basin.py"))
    d = namespace["jump_design"]()
    # The jump raises the water several-fold and burns real energy.
    assert d["sequent_depth_m"] == pytest.approx(1.34, abs=0.03)
    assert d["depth_ratio"] > 4.0
    assert d["energy_loss_m"] == pytest.approx(0.70, abs=0.03)


def test_pump_selection_from_line_example_chains_to_a_motor():
    namespace = runpy.run_path(str(_EXAMPLES / "pump_selection_from_line.py"))
    d = namespace["pump_duty"]()
    # Total head is the static lift (8 m) plus real friction and fitting losses.
    assert d["total_head_m"] > 8.0
    assert d["total_head_m"] == pytest.approx(19.2, abs=1.0)
    # Shaft power exceeds hydraulic power by the efficiency factor (1/0.7).
    assert d["shaft_power_kw"] == pytest.approx(d["hydraulic_power_kw"] / 0.70, rel=1e-6)
    # Low specific speed -> a centrifugal pump.
    assert d["specific_speed"] < 1.0


def test_submerged_gate_hinge_example_center_of_pressure_below_centroid():
    namespace = runpy.run_path(str(_EXAMPLES / "submerged_gate_hinge.py"))
    g = namespace["gate_loads"]()
    assert g["base_pressure_kpa"] == pytest.approx(29.4, abs=0.2)
    assert g["force_kn"] == pytest.approx(88.3, abs=0.5)
    # The resultant acts at two-thirds of the depth for a surface-piercing gate — below the
    # centroid, the whole point of the check.
    assert g["center_of_pressure_m"] == pytest.approx(2.0, abs=0.01)
    assert g["center_of_pressure_m"] > g["centroid_depth_m"]


def test_stack_effect_draft_example_worse_in_winter():
    namespace = runpy.run_path(str(_EXAMPLES / "stack_effect_draft.py"))
    d = namespace["building_draft"]()
    # The cold day drives a much larger stack pressure than the mild day.
    assert d["winter_pa"] > d["mild_pa"] > 0
    assert d["winter_over_mild"] > 3.0
    assert d["winter_pa"] == pytest.approx(68, abs=3)


def test_pontoon_stability_example_capsizes_with_a_high_load():
    namespace = runpy.run_path(str(_EXAMPLES / "pontoon_stability.py"))
    s = namespace["pontoon_stability"]()
    # Low load: positive metacentric height and a real righting moment.
    assert s["low_load_gm_m"] > 0
    assert s["low_load_righting_knm"] > 0
    # High load: the center of gravity climbs above the metacenter and GM goes negative.
    assert s["high_load_gm_m"] < 0


def test_slope_stability_rain_example_cohesion_holds_until_saturation():
    namespace = runpy.run_path(str(_EXAMPLES / "slope_stability_rain.py"))
    f = namespace["slope_factors"]()
    # Friction alone can't hold a slope steeper than the friction angle.
    assert f["friction_only"] < 1.0
    # Cohesion makes it comfortably stable when dry.
    assert f["dry"] > 1.4
    # Saturation (pore pressure) erodes the margin back toward 1.
    assert f["dry"] > f["saturated"] > 1.0
    assert f["saturated"] == pytest.approx(1.07, abs=0.05)


def test_gas_transport_hot_air_example_properties_climb_with_temperature():
    namespace = runpy.run_path(str(_EXAMPLES / "gas_transport_hot_air.py"))
    p = namespace["hot_air_properties"]()
    # Room-temperature air: the textbook values Sutherland's law reproduces.
    assert p["cold_viscosity_upa_s"] == pytest.approx(18.46, abs=0.1)
    assert p["cold_conductivity_mw_mk"] == pytest.approx(26.2, abs=0.3)
    assert p["cold_prandtl"] == pytest.approx(0.707, abs=0.01)
    # Heating to furnace temperature nearly doubles the viscosity and more than
    # doubles the conductivity — the whole reason a gas calc can't reuse a cold value.
    assert p["hot_viscosity_upa_s"] > p["cold_viscosity_upa_s"]
    assert p["viscosity_ratio"] == pytest.approx(1.96, abs=0.05)
    assert p["conductivity_ratio"] == pytest.approx(2.16, abs=0.05)
    # The Prandtl number barely moves — which is why correlations lean on Pr ~ 0.7.
    assert p["hot_prandtl"] == pytest.approx(0.64, abs=0.02)


def test_mass_transfer_wet_bulb_example_lewis_near_one():
    namespace = runpy.run_path(str(_EXAMPLES / "mass_transfer_wet_bulb.py"))
    g = namespace["air_water_groups"]()
    # Water vapor in air: the textbook Schmidt ~0.6 and Lewis ~0.85.
    assert g["schmidt"] == pytest.approx(0.60, abs=0.01)
    assert g["lewis"] == pytest.approx(0.854, abs=0.01)
    # Lewis is close to 1 — the whole reason wet-bulb ~ adiabatic-saturation for air-water.
    assert 0.8 < g["lewis"] < 1.0
    # The analogy identity Le = Sc/Pr closes tightly with consistent air properties.
    assert g["lewis"] == pytest.approx(g["lewis_via_sc_over_pr"], rel=2e-3)
    # The Sherwood number is the dimensionless mass-transfer coefficient for the plate.
    assert g["sherwood"] == pytest.approx(42.3, abs=0.5)
    _assert_narrates_computed("mass_transfer_wet_bulb.py", namespace)


def test_isentropic_efficiency_compressor_example_real_stage_costs_more():
    namespace = runpy.run_path(str(_EXAMPLES / "isentropic_efficiency_compressor.py"))
    s = namespace["compressor_stage"]()
    # Isentropic discharge 523 K; the real stage overshoots to 572 K.
    assert s["isentropic_outlet_k"] == pytest.approx(523.1, abs=0.5)
    assert s["actual_outlet_k"] == pytest.approx(572.1, abs=0.5)
    assert s["actual_outlet_k"] > s["isentropic_outlet_k"]
    # Work penalty is 1/eta = 1/0.82 = 1.22x, and the efficiency round-trips.
    assert s["work_penalty_factor"] == pytest.approx(1.0 / 0.82, rel=1e-6)
    assert s["recovered_efficiency"] == pytest.approx(0.82, rel=1e-6)


def test_dc_motor_operating_point_example():
    namespace = runpy.run_path(str(_EXAMPLES / "dc_motor_operating_point.py"))
    p = namespace["operating_point"]()
    # 3000 rpm = 314.16 rad/s * 0.05 = 15.71 V back-EMF.
    assert p["back_emf_v"] == pytest.approx(15.71, abs=0.02)
    # Torque is set by current alone: 0.05 * 2 = 0.1 N.m.
    assert p["torque_nm"] == pytest.approx(0.1, rel=1e-6)
    # Terminal voltage = back-EMF + I*R_a = 15.71 + 3 = 18.71 V.
    assert p["terminal_voltage_v"] == pytest.approx(p["back_emf_v"] + 3.0, rel=1e-6)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("dc_motor_operating_point.py", namespace)


def test_exergy_waste_heat_example_shows_the_lost_work():
    namespace = runpy.run_path(str(_EXAMPLES / "exergy_waste_heat.py"))
    c = namespace["heat_exergy_cascade"]()
    # 1000 kW at 1800 K carries ~833 kW of exergy; at 360 K only ~167 kW.
    assert c["flame_exergy_kw"] == pytest.approx(1000 * (1 - 300 / 1800), abs=1.0)
    assert c["water_exergy_kw"] == pytest.approx(1000 * (1 - 300 / 360), abs=1.0)
    # The exergy destroyed is the difference, and the Gouy-Stodola route agrees exactly.
    assert c["destroyed_kw"] == pytest.approx(667.0, abs=1.0)
    assert c["destroyed_gouy_stodola_kw"] == pytest.approx(c["destroyed_kw"], rel=1e-6)


def test_real_gas_co2_cylinder_example_shows_the_deviation():
    namespace = runpy.run_path(str(_EXAMPLES / "real_gas_co2_cylinder.py"))
    d = namespace["co2_deviation"]()
    # At the ideal molar volume, Van der Waals predicts ~46 bar, well below the 60 bar ideal.
    assert d["ideal_pressure_bar"] == pytest.approx(60.0, rel=1e-6)
    assert d["vdw_pressure_bar"] < d["ideal_pressure_bar"]
    assert d["vdw_pressure_bar"] == pytest.approx(45.8, abs=1.0)
    # Z is well below 1 — the gas is denser than ideal.
    assert d["compressibility_factor"] == pytest.approx(0.76, abs=0.02)
    assert d["compressibility_factor"] < 1.0
    # The real molar volume it implies is smaller than the ideal one.
    assert d["real_molar_volume_l_mol"] < d["ideal_molar_volume_l_mol"]
    _assert_narrates_computed("real_gas_co2_cylinder.py", namespace)


def test_vacuum_chamber_pump_down_example():
    namespace = runpy.run_path(str(_EXAMPLES / "vacuum_chamber_pump_down.py"))
    d = namespace["chamber_pump_down"]()
    # t = (100/10)*ln(1000/1) ~ 69 s.
    assert d["pump_down_time_s"] == pytest.approx(69.08, abs=0.1)
    # Q = 10 L/s * 1 mbar = 10 mbar*L/s.
    assert d["throughput_mbar_l_per_s"] == pytest.approx(10.0, rel=1e-6)


def test_acetate_buffer_ph_example():
    namespace = runpy.run_path(str(_EXAMPLES / "acetate_buffer_ph.py"))
    d = namespace["acetate_buffer"]()
    # pH = 4.76 + log10(0.20/0.10) = 5.06.
    assert d["buffer_ph"] == pytest.approx(5.061, abs=0.005)
    # ratio for pH 5.00 = 10^(5.00-4.76) ~ 1.74.
    assert d["ratio_for_target_ph"] == pytest.approx(1.738, abs=0.01)
    _assert_narrates_computed("acetate_buffer_ph.py", namespace)


def test_hall_petch_grain_refinement_example():
    namespace = runpy.run_path(str(_EXAMPLES / "hall_petch_grain_refinement.py"))
    d = namespace["grain_refinement_target"]()
    # At 40 um: 50 + 0.74/sqrt(40e-6) ~ 167 MPa.
    assert d["current_yield_mpa"] == pytest.approx(167.0, abs=1.0)
    # For 300 MPa: [0.74/(250e6/1e6... )]^2 ~ 8.8 um.
    assert d["required_grain_um"] == pytest.approx(8.76, abs=0.1)


def test_reverse_osmosis_seawater_flux_example():
    namespace = runpy.run_path(str(_EXAMPLES / "reverse_osmosis_seawater_flux.py"))
    d = namespace["seawater_ro_performance"]()
    # Net driving pressure 60-28 = 32 bar at 1 LMH/bar -> 32 LMH.
    assert d["water_flux_lmh"] == pytest.approx(32.0, rel=1e-6)
    # C_p = J_s/J_w ~ 1.97 kg/m3; rejection ~0.944.
    assert d["permeate_concentration_kg_m3"] == pytest.approx(1.97, abs=0.02)
    assert d["salt_rejection"] == pytest.approx(0.944, abs=0.005)
    _assert_narrates_computed("reverse_osmosis_seawater_flux.py", namespace)


def test_cyclone_dust_collector_cut_size_example():
    namespace = runpy.run_path(str(_EXAMPLES / "cyclone_dust_collector_cut_size.py"))
    d = namespace["cyclone_performance"]()
    # Lapple cut diameter ~5.08 µm.
    assert d["cut_diameter_um"] == pytest.approx(5.08, abs=0.05)
    # A 10 µm particle (~2x the cut) is collected ~80%.
    assert d["efficiency_10um"] == pytest.approx(0.795, abs=0.01)
    assert d["efficiency_10um"] > 0.5


def test_sprinkler_remote_head_demand_example():
    namespace = runpy.run_path(str(_EXAMPLES / "sprinkler_remote_head_demand.py"))
    d = namespace["remote_head_demand"]()
    # P = (18/5.6)^2 ~ 10.3 psi, and that pressure delivers the 18 gpm back.
    assert d["required_pressure_psi"] == pytest.approx((18 / 5.6) ** 2, rel=1e-6)
    assert d["required_pressure_psi"] == pytest.approx(10.33, abs=0.02)
    assert d["delivered_flow_gpm"] == pytest.approx(18.0, rel=1e-6)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("sprinkler_remote_head_demand.py", namespace)


def test_coating_spec_wet_film_and_coverage_example():
    namespace = runpy.run_path(str(_EXAMPLES / "coating_spec_wet_film_and_coverage.py"))
    d = namespace["coating_spec"]()
    # 125 um DFT at 60% VS: WFT = 125/0.6 = 208 um, coverage = 0.6/125um = 4.8 m^2/L.
    assert d["wet_film_um"] == pytest.approx(125 / 0.6, rel=1e-9)
    assert d["coverage_m2_per_L"] == pytest.approx(4.8, rel=1e-6)
    # 400 m^2 / 4.8 m^2/L ~ 83 L (theoretical, before losses).
    assert d["paint_litres"] == pytest.approx(400 / 4.8, rel=1e-6)


def test_spacer_stack_tolerance_example():
    namespace = runpy.run_path(str(_EXAMPLES / "spacer_stack_tolerance.py"))
    d = namespace["spacer_stack_tolerance"]()
    # Five ±0.05 mm parts: worst case 0.25 mm, RSS sqrt(5)*0.05 = 0.1118 mm.
    assert d["worst_case_mm"] == pytest.approx(0.25, rel=1e-9)
    assert d["rss_mm"] == pytest.approx(5**0.5 * 0.05, rel=1e-9)
    assert d["rss_mm"] < d["worst_case_mm"]
    _assert_narrates_computed("spacer_stack_tolerance.py", namespace)


def test_linear_regulator_heatsink_screen_example():
    namespace = runpy.run_path(str(_EXAMPLES / "linear_regulator_heatsink_screen.py"))
    d = namespace["regulator_thermal_screen"]()
    # (12-5)*1 + 12*0.005 = 7.06 W dissipation; efficiency ~41.5%.
    assert d["dissipation_W"] == pytest.approx(7.06, rel=1e-9)
    assert d["efficiency"] == pytest.approx(5 / (12 * 1.005), rel=1e-9)
    assert d["efficiency"] < 5 / 12
    _assert_narrates_computed("linear_regulator_heatsink_screen.py", namespace)


def test_bench_supply_reservoir_capacitor_example():
    namespace = runpy.run_path(str(_EXAMPLES / "bench_supply_reservoir_capacitor.py"))
    d = namespace["bench_supply_filter"]()
    # C = I/(2*f*V_r) = 1/(2*60*1) -> ~8333 uF for 1 V ripple.
    assert d["capacitor_needed_uF"] == pytest.approx(8333.3, abs=1.0)
    # 10,000 uF part: ripple 0.83 V, DC output ~16.6 V, ripple factor ~2%.
    assert d["ripple_pp_V"] == pytest.approx(0.833, abs=1e-3)
    assert d["dc_output_V"] == pytest.approx(16.58, abs=0.05)
    assert d["ripple_factor"] == pytest.approx(0.02, abs=0.001)
    _assert_narrates_computed("bench_supply_reservoir_capacitor.py", namespace)


def test_comminution_ball_mill_energy_example():
    namespace = runpy.run_path(str(_EXAMPLES / "comminution_ball_mill_energy.py"))
    d = namespace["ball_mill_grinding_energy"]()
    # Bond: 12*(10/sqrt(100) - 10/sqrt(10000)) = 10.8 kWh/t.
    assert d["bond_work_kwh_per_tonne"] == pytest.approx(10.8, rel=1e-6)
    # Rittinger with C_R = 1 J*m/kg: (1/1e-4 - 1/1e-2) = 9900 J/kg = 9.9 kJ/kg.
    assert d["rittinger_energy_kj_per_kg"] == pytest.approx(9.9, rel=1e-6)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("comminution_ball_mill_energy.py", namespace)


def test_fuel_cell_hydrogen_efficiency_example():
    namespace = runpy.run_path(str(_EXAMPLES / "fuel_cell_hydrogen_efficiency.py"))
    d = namespace["hydrogen_cell_efficiency"]()
    # E_rev = 237000/(2*96485) ≈ 1.229 V.
    assert d["reversible_voltage_v"] == pytest.approx(1.229, abs=0.005)
    # η_max = 237/286 ≈ 0.829; η_V = 0.70/1.229 ≈ 0.57.
    assert d["thermodynamic_efficiency"] == pytest.approx(237 / 286, rel=1e-6)
    assert d["voltage_efficiency"] == pytest.approx(0.57, abs=0.01)
    # Overall is the product, ~0.47.
    assert d["overall_efficiency"] == pytest.approx(
        d["thermodynamic_efficiency"] * d["voltage_efficiency"], rel=1e-9
    )
    _assert_narrates_computed("fuel_cell_hydrogen_efficiency.py", namespace)


def test_distillation_benzene_toluene_equilibrium_example():
    namespace = runpy.run_path(str(_EXAMPLES / "distillation_benzene_toluene_equilibrium.py"))
    d = namespace["benzene_toluene_stage"]()
    # α = 178/74 ≈ 2.41.
    assert d["relative_volatility"] == pytest.approx(178 / 74, rel=1e-9)
    # Raoult: 0.40 * 178 = 71.2 kPa.
    assert d["benzene_partial_pressure_kpa"] == pytest.approx(71.2, rel=1e-6)
    # Vapor is richer in benzene than the 0.40 liquid.
    assert d["vapor_benzene_fraction"] == pytest.approx(0.616, abs=0.01)
    assert d["vapor_benzene_fraction"] > 0.40
    _assert_narrates_computed("distillation_benzene_toluene_equilibrium.py", namespace)


def test_packed_bed_reactor_pressure_drop_example():
    namespace = runpy.run_path(str(_EXAMPLES / "packed_bed_reactor_pressure_drop.py"))
    d = namespace["packed_bed_drop"]()
    # ε = 1 - 960/1600 = 0.40.
    assert d["void_fraction"] == pytest.approx(0.40, rel=1e-9)
    # Ergun drop over the 2 m bed is ~1.07 kPa.
    assert d["pressure_drop_kpa"] == pytest.approx(1.07, abs=0.05)
    _assert_narrates_computed("packed_bed_reactor_pressure_drop.py", namespace)


def test_reactor_pfr_vs_cstr_conversion_example():
    namespace = runpy.run_path(str(_EXAMPLES / "reactor_pfr_vs_cstr_conversion.py"))
    d = namespace["reactor_conversion"]()
    # Da = k*tau = 0.5 * 4 = 2.
    assert d["damkohler_number"] == pytest.approx(2.0, rel=1e-9)
    # PFR X = 1 - exp(-2) ~ 0.865; CSTR X = 2/3 ~ 0.667. PFR out-converts CSTR.
    assert d["pfr_conversion"] == pytest.approx(0.8646647, abs=1e-6)
    assert d["cstr_conversion"] == pytest.approx(2.0 / 3.0, rel=1e-9)
    assert d["pfr_conversion"] > d["cstr_conversion"]


def test_clausius_clapeyron_altitude_boiling_example():
    namespace = runpy.run_path(str(_EXAMPLES / "clausius_clapeyron_altitude_boiling.py"))
    a = namespace["altitude_boiling"]()
    # Water boils at ~90 C at 70 kPa (~3000 m), below the 100 C sea-level value.
    assert a["boiling_temperature_c"] == pytest.approx(89.8, abs=0.3)
    assert a["boiling_temperature_c"] < 100.0
    # The two points recover the 40.66 kJ/mol latent heat we started from.
    assert a["recovered_latent_heat_kj_mol"] == pytest.approx(40.66, abs=0.05)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("clausius_clapeyron_altitude_boiling.py", namespace)


def test_temperature_sensor_pt100_vs_thermistor_example():
    namespace = runpy.run_path(str(_EXAMPLES / "temperature_sensor_pt100_vs_thermistor.py"))
    s = namespace["sensor_readings"]()
    # Pt100 at 60 C: 100*(1 + 0.00385*60) = 123.1 ohm.
    assert s["pt100_ohm"] == pytest.approx(123.1, abs=0.1)
    # NTC drops from 10 kohm (25 C) to ~2.5 kohm at 60 C.
    assert s["thermistor_kohm"] == pytest.approx(2.49, abs=0.05)
    assert s["thermistor_kohm"] < 10.0
    # The Pt100 resistance converts back to 60 C.
    assert s["pt100_temperature_c"] == pytest.approx(60.0, abs=0.05)
    # The Ω/°C the docstring quotes: the RTD's own slope, from two readings.
    warm = (
        namespace["rtd_resistance"](
            temperature=Quantity(magnitude=334.15, unit="K"),
            reference_resistance=namespace["PT100_R0"],
            reference_temperature=namespace["PT100_T0"],
            temperature_coefficient=namespace["PT100_ALPHA"],
        )
        .to("ohm")
        .magnitude
    )
    _assert_narrates("temperature_sensor_pt100_vs_thermistor.py", warm - s["pt100_ohm"])


def test_measurement_uncertainty_gauge_block_example():
    namespace = runpy.run_path(str(_EXAMPLES / "measurement_uncertainty_gauge_block.py"))
    b = namespace["uncertainty_budget"]()
    # Type A repeatability of the mean: 0.30/sqrt(10) ~ 0.095 um.
    assert b["type_a_um"] == pytest.approx(0.095, abs=0.002)
    # Combined ~0.17 um, dominated by the largest contributors.
    assert b["combined_um"] == pytest.approx(0.173, abs=0.003)
    assert b["combined_um"] > b["type_a_um"]
    # Expanded at k=2 is twice the combined -> ~0.35 um.
    assert b["expanded_um"] == pytest.approx(2 * b["combined_um"], rel=1e-6)
    _assert_narrates_computed("measurement_uncertainty_gauge_block.py", namespace)


def test_photodetector_receiver_snr_example():
    namespace = runpy.run_path(str(_EXAMPLES / "photodetector_receiver_snr.py"))
    s = namespace["receiver_snr"]()
    # 1550 nm InGaAs at eta=0.8 -> ~1 A/W; 1 uW -> 1 uA photocurrent.
    assert s["responsivity_a_w"] == pytest.approx(1.0, abs=0.02)
    assert s["photocurrent_ua"] == pytest.approx(1.0, abs=0.02)
    # Shot noise over 1 GHz is ~18 nA (18000 pA), giving ~35 dB shot-noise-limited SNR.
    assert s["shot_noise_pa"] == pytest.approx(17900.0, rel=0.05)
    assert s["snr_db"] == pytest.approx(35.0, abs=1.0)


def test_clarifier_primary_sizing_example():
    namespace = runpy.run_path(str(_EXAMPLES / "clarifier_primary_sizing.py"))
    c = namespace["clarifier_loadings"]()
    # 12,000 m3/day in a 720 m3 basin -> ~1.44 h retention.
    assert c["retention_time_h"] == pytest.approx(1.44, abs=0.02)
    # Overflow rate 12000/240 m2 = 50 m3/m2.day, a typical primary value.
    assert c["overflow_rate_m_day"] == pytest.approx(50.0, rel=1e-6)
    # It is a velocity — the capture settling velocity.
    assert c["overflow_rate_mm_s"] == pytest.approx(50000.0 / 86400.0, rel=1e-6)
    # Weir loading 12000/50 = 240 m3/m.day, within the usual 250 limit.
    assert c["weir_loading_m2_day"] == pytest.approx(240.0, rel=1e-6)
    _assert_narrates_computed("clarifier_primary_sizing.py", namespace)


def test_friction_pile_capacity_example_shaft_carries_the_load():
    namespace = runpy.run_path(str(_EXAMPLES / "friction_pile_capacity.py"))
    p = namespace["pile_capacity"]()
    assert p["shaft_kn"] == pytest.approx(990, abs=5)
    assert p["tip_kn"] == pytest.approx(85, abs=3)
    # The shaft carries the large majority — the whole point of a friction pile.
    assert p["shaft_fraction"] > 0.9
    assert p["allowable_kn"] == pytest.approx(430, abs=5)


def test_cofferdam_seepage_piping_example_piping_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "cofferdam_seepage_piping.py"))
    s = namespace["seepage_check"]()
    # The inflow is a small pump duty.
    assert s["inflow_lps"] == pytest.approx(1.5, abs=0.1)
    # The critical gradient is near 1, and the piping FS falls short of the 2.5 target.
    assert 0.9 < s["critical_gradient"] < 1.0
    assert s["piping_fs"] < 2.5
    assert s["piping_fs"] == pytest.approx(1.94, abs=0.05)


def test_square_footing_shape_depth_example_recovers_capacity():
    namespace = runpy.run_path(str(_EXAMPLES / "square_footing_shape_depth.py"))
    r = namespace["corrected_bearing"]()
    # The shape and depth corrections add substantial capacity over the strip estimate.
    assert r["corrected_kpa"] > r["strip_kpa"]
    assert r["ratio"] == pytest.approx(1.6, abs=0.05)
    assert r["strip_kpa"] == pytest.approx(1488, abs=5)


def test_inclined_load_footing_example_loses_capacity():
    namespace = runpy.run_path(str(_EXAMPLES / "inclined_load_footing.py"))
    r = namespace["inclined_capacity"]()
    # The horizontal thrust derates the bearing capacity below the vertical-only value.
    assert r["inclined_kpa"] < r["vertical_kpa"]
    assert r["ratio"] == pytest.approx(0.66, abs=0.03)
    assert r["vertical_kpa"] == pytest.approx(1488, abs=5)


def test_blower_mach_limit_example_fast_jet_is_compressible():
    namespace = runpy.run_path(str(_EXAMPLES / "blower_mach_limit.py"))
    d = namespace["duct_mach_check"]()
    assert d["speed_of_sound_ms"] == pytest.approx(340, abs=2)
    # The normal duct stays well within the incompressible regime; the fast jet crosses M~0.3.
    assert d["normal_mach"] < 0.3
    assert d["fast_mach"] > 0.3
    # The fast jet warms measurably at a stagnation point.
    assert d["fast_stagnation_rise_c"] > 5.0


def test_relief_valve_choked_flow_example_is_choked():
    namespace = runpy.run_path(str(_EXAMPLES / "relief_valve_choked_flow.py"))
    r = namespace["relief_capacity"]()
    # The vessel-to-atmosphere ratio is well below critical, so the valve is choked.
    assert r["actual_ratio"] < r["critical_ratio"]
    assert r["is_choked"] is True
    assert r["critical_ratio"] == pytest.approx(0.528, abs=0.002)
    # It relieves a substantial mass flow, capped by the upstream conditions.
    assert r["mass_flow_kgs"] == pytest.approx(0.595, abs=0.02)
    _assert_narrates_computed("relief_valve_choked_flow.py", namespace)


def test_air_compressor_duty_example_brackets_power_and_heat():
    namespace = runpy.run_path(str(_EXAMPLES / "air_compressor_duty.py"))
    d = namespace["compressor_duty"]()
    # Adiabatic (uncooled) power exceeds the isothermal ideal by about a third.
    assert d["adiabatic_kw"] > d["isothermal_kw"]
    assert d["adiabatic_over_isothermal"] == pytest.approx(1.34, abs=0.03)
    # Air taken to 7:1 in one stage leaves near 230 deg C — the intercooling driver.
    assert d["discharge_degc"] == pytest.approx(229, abs=3)


def test_dew_point_condensation_example_cold_surface_sweats():
    namespace = runpy.run_path(str(_EXAMPLES / "dew_point_condensation.py"))
    m = namespace["room_moisture"]()
    # 25 C / 60% RH air carries ~12 g/kg and dews around 16-17 C.
    assert m["humidity_ratio_gkg"] == pytest.approx(11.9, abs=0.3)
    assert m["dew_point_degc"] == pytest.approx(16.7, abs=0.3)
    # The 15 C pipe is below the dew point, so it condenses.
    assert m["cold_surface_degc"] < m["dew_point_degc"]
    assert m["condenses"] is True


def test_cooling_coil_load_example_latent_is_a_big_share():
    namespace = runpy.run_path(str(_EXAMPLES / "cooling_coil_load.py"))
    c = namespace["coil_load"]()
    # The total load exceeds the sensible-only load — the difference is the latent (drying) load.
    assert c["total_kw"] > c["sensible_kw"]
    assert c["total_kw"] == pytest.approx(33.3, abs=1.0)
    # For warm humid air a large fraction of the load is latent, not temperature.
    assert c["latent_fraction"] > 0.4


def test_chiller_second_law_efficiency_example_ranking_flips():
    namespace = runpy.run_path(str(_EXAMPLES / "chiller_second_law_efficiency.py"))
    g = namespace["chiller_grades"]()
    # By COP the easy-duty chiller looks better; by second-law efficiency the hard-duty one wins.
    assert g["easy_cop"] > g["hard_cop"]
    assert g["hard_eta2"] > g["easy_eta2"]
    assert g["easy_eta2"] == pytest.approx(0.40, abs=0.01)
    assert g["hard_eta2"] == pytest.approx(0.55, abs=0.01)
    _assert_narrates_computed("chiller_second_law_efficiency.py", namespace)


def test_heat_pump_cold_day_example_cop_collapses():
    namespace = runpy.run_path(str(_EXAMPLES / "heat_pump_cold_day.py"))
    p = namespace["heat_pump_performance"]()
    # The Carnot ceiling falls sharply as the outdoor temperature drops.
    assert p["cold_carnot_cop"] < p["mild_carnot_cop"]
    # The same heat demand costs substantially more compressor power on the cold day.
    assert p["cold_power_kw"] > p["mild_power_kw"]
    assert p["cold_power_kw"] / p["mild_power_kw"] > 1.5


def test_machine_sound_power_survey_example_power_then_pressure():
    namespace = runpy.run_path(str(_EXAMPLES / "machine_sound_power_survey.py"))
    s = namespace["survey_and_predict"]()
    # 85 dB intensity over 10 m^2 -> 95 dB power level.
    assert s["sound_power_level_db"] == pytest.approx(95.0, abs=0.1)
    # The predicted operator level is below the source power level.
    assert s["operator_pressure_level_db"] < s["sound_power_level_db"]


def test_machine_noise_placement_example_corner_adds_9db():
    namespace = runpy.run_path(str(_EXAMPLES / "machine_noise_placement.py"))
    lv = namespace["operator_levels"]()
    # Free field < on floor < in corner; the corner is 9 dB over free field.
    assert lv["free_field_q1"] < lv["on_floor_q2"] < lv["in_corner_q8"]
    assert lv["in_corner_q8"] - lv["free_field_q1"] == pytest.approx(9.0, abs=0.1)


def test_plant_noise_exposure_example_loudest_dominates():
    namespace = runpy.run_path(str(_EXAMPLES / "plant_noise_exposure.py"))
    a = namespace["noise_assessment"]()
    # The combined level sits just above the loudest machine (energy summing).
    assert a["combined_db"] == pytest.approx(94.2, abs=0.3)
    assert a["margin_over_loudest"] < 3.0
    # The inverse-square safe distance drops the level to the action level.
    assert a["level_at_safe_distance"] == pytest.approx(85.0, abs=0.1)
    assert a["safe_distance_m"] > 1.0


def test_noncompact_flange_beam_strength_example_penalizes_below_mp():
    namespace = runpy.run_path(str(_EXAMPLES / "noncompact_flange_beam_strength.py"))
    r = namespace["flange_governed_strength"]()
    assert r["flange_class"] == "noncompact"
    # The noncompact flange knocks the plastic moment down (~16%).
    assert r["nominal_moment_kip_in"] < r["plastic_moment_kip_in"]
    assert r["reduction_percent"] == pytest.approx(16.0, abs=1.0)
    # The two §B4.1 slenderness limits the docstring puts the flange between.
    _assert_narrates(
        "noncompact_flange_beam_strength.py",
        *namespace["flexural_flange_slenderness_limits"](
            elastic_modulus=namespace["ELASTIC_MODULUS"],
            yield_strength=namespace["YIELD_STRENGTH"],
        ),
        r["nominal_moment_kip_in"],
    )


def test_beam_flexural_compactness_example_slender_web_reclassifies():
    namespace = runpy.run_path(str(_EXAMPLES / "beam_flexural_compactness.py"))
    c = namespace["classify_sections"]()
    assert c["rolled_w18x50"] == "compact"
    # The plate girder's slender web makes the whole section slender.
    assert c["plate_girder"] == "slender"


def test_rectangular_torsion_bar_stress_example_flat_bar_loses():
    namespace = runpy.run_path(str(_EXAMPLES / "rectangular_torsion_bar_stress.py"))
    b = namespace["bar_stresses"]()
    # The flat bar carries higher stress and more twist than the equal-area square.
    assert b["flat_100x10mm"]["stress_mpa"] > b["square_31.6mm"]["stress_mpa"]
    assert b["flat_100x10mm"]["twist_deg"] > b["square_31.6mm"]["twist_deg"]
    assert b["flat_100x10mm"]["stress_mpa"] == pytest.approx(64.0, abs=1.0)


def test_clutch_thermal_capacity_example_slip_below_brake_limit():
    namespace = runpy.run_path(str(_EXAMPLES / "clutch_thermal_capacity.py"))
    e = namespace["engagement_heat"]()
    # The slip energy is below the brake-limit energy (driven side is finite, not infinite).
    assert e["slip_energy_kj"] < e["brake_limit_kj"]
    assert e["slip_energy_kj"] == pytest.approx(14.21, abs=0.05)
    assert e["brake_limit_kj"] == pytest.approx(18.0, abs=0.05)


def test_vertical_ball_screw_axis_example_needs_a_brake():
    namespace = runpy.run_path(str(_EXAMPLES / "vertical_ball_screw_axis.py"))
    t = namespace["axis_torques"]()
    assert t["drive_torque_nm"] == pytest.approx(7.07, abs=0.05)
    # The load back-drives with a real torque, so a holding brake is required.
    assert t["back_drive_torque_nm"] == pytest.approx(5.09, abs=0.05)
    assert t["back_drive_torque_nm"] > 0


def test_wide_flange_torsional_properties_example_matches_manual():
    namespace = runpy.run_path(str(_EXAMPLES / "wide_flange_torsional_properties.py"))
    t = namespace["w18x50_torsion"]()
    # Thin-wall J runs a little under the Manual's 1.24 in^4; C_w is essentially exact.
    assert t["j_in4"] == pytest.approx(1.18, abs=0.05)
    assert t["j_in4"] < 1.24
    assert t["cw_in6"] == pytest.approx(3040.0, rel=5e-3)


def test_stack_vortex_lock_in_example_flags_common_wind():
    namespace = runpy.run_path(str(_EXAMPLES / "stack_vortex_lock_in.py"))
    s = namespace["stack_viv_screen"]()
    # 0.9 Hz, 1 m, St 0.2 -> lock-in at 4.5 m/s, a common wind speed.
    assert s["lock_in_wind_m_s"] == pytest.approx(4.5, abs=0.05)
    # At lock-in the reduced velocity is 1/St = 5.
    assert s["reduced_velocity_at_lock_in"] == pytest.approx(5.0, rel=1e-6)


def test_engine_cycle_efficiency_example_higher_compression_wins():
    namespace = runpy.run_path(str(_EXAMPLES / "engine_cycle_efficiency.py"))
    c = namespace["cycle_efficiencies"]()
    # At equal compression the diesel cycle is a touch below the Otto.
    assert c["diesel_r10"] < c["otto_r10"]
    # But the diesel's much higher compression ratio overtakes the knock-limited gasoline engine.
    assert c["diesel_r18"] > c["otto_r10"]


def test_boiler_flue_gas_efficiency_example_tuning_matters():
    namespace = runpy.run_path(str(_EXAMPLES / "boiler_flue_gas_efficiency.py"))
    b = namespace["boiler_efficiency"]()
    # The well-tuned boiler loses less up the stack and is more efficient.
    assert b["tuned_loss"] == pytest.approx(5.87, abs=0.05)
    assert b["tuned_efficiency"] == pytest.approx(94.1, abs=0.1)
    assert b["drifted_loss"] > b["tuned_loss"]
    assert b["drifted_efficiency"] < b["tuned_efficiency"]
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("boiler_flue_gas_efficiency.py", namespace)


def test_boiler_combustion_air_example_flue_confirms_excess():
    namespace = runpy.run_path(str(_EXAMPLES / "boiler_combustion_air.py"))
    t = namespace["combustion_tune"]()
    assert t["stoichiometric_afr"] == pytest.approx(17.3, abs=0.2)
    assert t["excess_air_percent"] == pytest.approx(16.8, abs=0.5)
    # The actual ratio is the stoichiometric one scaled up by the excess air.
    assert t["actual_afr"] > t["stoichiometric_afr"]
    _assert_narrates_computed("boiler_combustion_air.py", namespace)


def test_parking_lot_storm_drain_example_swale_carries_the_storm():
    namespace = runpy.run_path(str(_EXAMPLES / "parking_lot_storm_drain.py"))
    d = namespace["drainage_check"]()
    # The rational-method peak runoff and the swale's Manning capacity, with margin > 1.
    assert d["peak_runoff_m3s"] == pytest.approx(0.120, abs=0.005)
    assert d["swale_capacity_m3s"] > d["peak_runoff_m3s"]
    assert d["capacity_margin"] == pytest.approx(1.9, abs=0.1)


def test_highway_curve_superelevation_example_max_speed_matches_design():
    namespace = runpy.run_path(str(_EXAMPLES / "highway_curve_superelevation.py"))
    c = namespace["curve_design"]()
    assert c["radius_m"] == pytest.approx(354.0, abs=2.0)
    # The built curve's max speed returns the 25 m/s design speed.
    assert c["max_speed_m_s"] == pytest.approx(25.0, abs=0.2)
    # The friction-free ideal superelevation far exceeds the 6% actually built.
    assert c["ideal_superelevation_rate"] > 0.06


def test_compressible_pitot_stagnation_example_bernoulli_undercounts():
    namespace = runpy.run_path(str(_EXAMPLES / "compressible_pitot_stagnation.py"))
    r = namespace["stagnation_ratios"]()
    # The compressible pressure ratio exceeds the incompressible Bernoulli approximation.
    assert r["pressure_ratio"] > r["incompressible_pressure_ratio"]
    assert r["pressure_ratio"] == pytest.approx(1.6038, rel=1e-3)
    # The ideal-gas identity holds: p0/p = rho0/rho * T0/T.
    assert r["pressure_ratio"] == pytest.approx(
        r["density_ratio"] * r["temperature_ratio"], rel=1e-9
    )
    _assert_narrates_computed("compressible_pitot_stagnation.py", namespace)


def test_rocket_nozzle_area_ratio_example_two_roots():
    namespace = runpy.run_path(str(_EXAMPLES / "rocket_nozzle_area_ratio.py"))
    r = namespace["nozzle_area_ratios"]()
    assert r["throat_m1"] == pytest.approx(1.0, rel=1e-9)
    # Mach 3 needs a far larger bell than Mach 2.
    assert r["exit_m3"] > r["exit_m2"]
    # The subsonic M~0.33 shares roughly the Mach-2 area ratio (the two-root property).
    assert r["subsonic_m033"] == pytest.approx(r["exit_m2"], rel=0.05)


def test_control_valve_cavitation_example_heavy_throttle_cavitates():
    namespace = runpy.run_path(str(_EXAMPLES / "control_valve_cavitation.py"))
    v = namespace["valve_cavitation"]()
    assert v["light_sigma"] > 1.0
    assert v["heavy_sigma"] < 1.0


def test_fan_total_pressure_selection_example():
    namespace = runpy.run_path(str(_EXAMPLES / "fan_total_pressure_selection.py"))
    d = namespace["fan_duty"]()
    assert d["velocity_pressure_pa"] == pytest.approx(60.0, rel=1e-9)
    assert d["fan_total_pressure_pa"] == pytest.approx(310.0, rel=1e-9)
    # The pitot relation recovers the duct velocity from the velocity pressure.
    assert d["recovered_velocity_ms"] == pytest.approx(10.0, rel=1e-6)


def test_rectangular_duct_sizing_example_equivalent_exceeds_hydraulic():
    namespace = runpy.run_path(str(_EXAMPLES / "rectangular_duct_sizing.py"))
    r = namespace["duct_and_fan"]()
    # The ASHRAE equivalent diameter is larger than the hydraulic 4A/P.
    assert r["equivalent_mm"] > r["hydraulic_mm"]
    assert r["equivalent_mm"] == pytest.approx(381.0, abs=2.0)
    assert r["fan_watts"] == pytest.approx(774.0, abs=2.0)


def test_fuel_injector_droplet_breakup_example_velocity_squared():
    namespace = runpy.run_path(str(_EXAMPLES / "fuel_injector_droplet_breakup.py"))
    w = namespace["droplet_weber"]()
    # The low-velocity droplet stays intact (We < 12); the high-velocity one breaks up.
    assert w["weber_dribble"] < 12
    assert w["weber_spray"] > 12
    # Weber scales with velocity squared: 40x the speed -> 1600x the Weber.
    assert w["weber_spray"] / w["weber_dribble"] == pytest.approx((80 / 2) ** 2, rel=1e-6)


def test_emergency_accumulator_sizing_example():
    namespace = runpy.run_path(str(_EXAMPLES / "emergency_accumulator_sizing.py"))
    r = namespace["clamp_accumulator"]()
    # Sizing a 3.6 L adiabatic stroke lands near a 10 L bottle...
    assert r["size_l"] == pytest.approx(9.94, rel=1e-2)
    # ...and that same bottle delivers more on a slow (isothermal) cycle.
    assert r["isothermal_l"] > 3.6


def test_clarifier_particle_settling_example_d_squared_law():
    namespace = runpy.run_path(str(_EXAMPLES / "clarifier_particle_settling.py"))
    r = namespace["settling_times"]()
    # Both particles are in the Stokes regime (Re < 1).
    assert r["sand_100um"]["reynolds"] < 1.0
    assert r["silt_10um"]["reynolds"] < 1.0
    # The 10x smaller silt settles ~100x slower (the d^2 law).
    ratio = r["silt_10um"]["settle_minutes"] / r["sand_100um"]["settle_minutes"]
    assert ratio == pytest.approx(100.0, rel=1e-6)


def test_generator_capacity_factor_example():
    namespace = runpy.run_path(str(_EXAMPLES / "generator_capacity_factor.py"))
    c = namespace["capacity_factors"]()
    # Baseload gas beats wind beats solar on capacity factor.
    assert c["wind_cf"] == pytest.approx(0.342, abs=0.005)
    assert c["solar_cf"] == pytest.approx(0.20, abs=0.005)
    assert c["gas_cf"] > c["wind_cf"] > c["solar_cf"]
    _assert_narrates_computed("generator_capacity_factor.py", namespace)


def test_wind_turbine_power_curve_example_cube_law():
    namespace = runpy.run_path(str(_EXAMPLES / "wind_turbine_power_curve.py"))
    t = namespace["turbine_output"]()
    assert t["power_12ms_mw"] > t["power_8ms_mw"]
    # 8 m/s over 12 m/s power ratio is (8/12)^3 ~ 0.30.
    assert t["light_over_brisk"] == pytest.approx((8 / 12) ** 3, rel=1e-6)
    assert t["betz_limit"] == pytest.approx(16 / 27, rel=1e-9)


def test_pv_summer_derating_example_hot_cell_loses_power():
    namespace = runpy.run_path(str(_EXAMPLES / "pv_summer_derating.py"))
    m = namespace["module_output"]()
    # The summer cell runs ~63 C and loses output; the cooler spring cell keeps more.
    assert m["summer_cell_c"] == pytest.approx(63.1, abs=0.2)
    assert m["summer_power_w"] < m["spring_power_w"]
    assert m["summer_power_w"] < 400.0
    # The temperature coefficient the docstring gives as a percentage per degree.
    _assert_narrates("pv_summer_derating.py", abs(namespace["TEMPERATURE_COEFFICIENT"]) * 100.0)


def test_incline_conveyor_sizing_example_throughput_and_lift():
    namespace = runpy.run_path(str(_EXAMPLES / "incline_conveyor_sizing.py"))
    c = namespace["conveyor_sizing"]()
    # 540 t/h on a 0.05 m^2 profile -> 2 m/s; a narrower profile needs a faster belt.
    assert c["throughput_tph"] == pytest.approx(540.0, rel=1e-9)
    assert c["belt_speed_ms"] == pytest.approx(2.0, rel=1e-9)
    assert c["narrow_belt_speed_ms"] == pytest.approx(3.03, abs=0.02)
    assert c["narrow_belt_speed_ms"] > c["belt_speed_ms"]
    # Lifting 150 kg/s up 30 m draws ~44 kW.
    assert c["lift_power_kw"] == pytest.approx(44.13, abs=0.1)


def test_press_brake_springback_example_spring_steel_recovers_more():
    namespace = runpy.run_path(str(_EXAMPLES / "press_brake_springback.py"))
    r = namespace["springback_by_material"]()
    mild = r["mild_steel"]
    spring = r["spring_steel"]
    # Mild steel barely springs back (~0.5 deg); spring steel recovers ~2.5 deg.
    assert mild["overbend_deg"] == pytest.approx(0.54, abs=0.05)
    assert spring["overbend_deg"] == pytest.approx(2.52, abs=0.05)
    # The resilient alloy springs back much more, and its factor is further from 1.
    assert spring["overbend_deg"] > mild["overbend_deg"]
    assert spring["springback_factor"] < mild["springback_factor"]
    # The springback factors, sprung radii and sprung angles the docstring quotes for both.
    _assert_narrates(
        "press_brake_springback.py",
        *(
            value
            for material in (mild, spring)
            for value in (
                material["springback_factor"],
                material["sprung_radius_mm"],
                material["sprung_angle_deg"],
            )
        ),
    )
    # Both sprung radii open up past the formed 4 mm.
    assert spring["sprung_radius_mm"] > mild["sprung_radius_mm"] > 4.0


def test_wire_drawing_pass_limit_example_reduction_capped_by_strength():
    namespace = runpy.run_path(str(_EXAMPLES / "wire_drawing_pass_limit.py"))
    d = namespace["drawing_limits"]()
    # Max reduction ~49% with friction, below the frictionless 63% (1 - 1/e).
    assert d["max_reduction"] == pytest.approx(0.492, abs=0.005)
    assert d["ideal_reduction"] == pytest.approx(0.632, abs=0.005)
    assert d["max_reduction"] < d["ideal_reduction"]
    # A 20% working pass draws at ~132 MPa, about a third of the 400 MPa wire strength.
    assert d["pass_stress_mpa"] == pytest.approx(131.7, abs=0.5)
    assert d["stress_ratio"] == pytest.approx(0.329, abs=0.005)
    assert d["stress_ratio"] < 1.0  # the wire survives the pass


def test_surface_grinding_specific_energy_example_governs_on_heat():
    namespace = runpy.run_path(str(_EXAMPLES / "surface_grinding_specific_energy.py"))
    d = namespace["grinding_pass"]()
    # Q'_w = a_e*v_w = 0.02*200 = 4 mm^3/(mm*s).
    assert d["specific_removal_rate_mm2_s"] == pytest.approx(4.0, abs=0.01)
    # h_eq = Q'_w/v_s = 4/30000 mm = 0.133 um; a faster wheel peels a thinner ribbon.
    assert d["equivalent_chip_thickness_um"] == pytest.approx(0.1333, abs=0.001)
    assert d["equivalent_chip_thickness_fast_um"] < d["equivalent_chip_thickness_um"]
    # u = P/(b*Q'_w) = 2400/(20*4) = 30 J/mm^3 — an order of magnitude above a turning cut.
    assert d["specific_energy_j_mm3"] == pytest.approx(30.0, abs=0.1)
    assert d["specific_energy_j_mm3"] > 10.0
    _assert_narrates_computed("surface_grinding_specific_energy.py", namespace)


def test_broach_pull_force_margin_example_tension_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "broach_pull_force_margin.py"))
    d = namespace["broach_margin"]()
    # Three teeth in cut: floor(25/8).
    assert d["teeth_in_cut"] == 3
    # Cutting force 2500 MPa * 3 * 12 mm * 0.06 mm = 5.4 kN.
    assert d["cutting_force_kn"] == pytest.approx(5.4, abs=0.01)
    # Pull capacity 300 MPa * 120 mm^2 = 36 kN, a margin of ~6.7x over the cut.
    assert d["pull_capacity_kn"] == pytest.approx(36.0, abs=0.05)
    assert d["margin"] == pytest.approx(36.0 / 5.4, abs=0.05)
    assert d["margin"] > 1.0  # the broach survives the stroke


def test_drill_press_torque_limit_example_torque_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "drill_press_torque_limit.py"))
    d = namespace["drill_duty"]()
    # 12 mm drill at 0.2 mm/rev, 600 rpm: MRR ~13.6 cm^3/min.
    assert d["removal_rate_cm3_min"] == pytest.approx(13.57, abs=0.05)
    # Torque u*f*d^2/8 = 2000 MPa * 0.2 mm * 144 mm^2 / 8 = 7.2 N*m, under the 10 N*m rating.
    assert d["torque_nm"] == pytest.approx(7.2, abs=0.01)
    # Feed ceiling at 10 N*m: 8*10/(2000*144) = 0.278 mm/rev; the 0.2 used sits inside it.
    assert d["feed_ceiling_mm"] == pytest.approx(0.2778, abs=0.001)
    assert d["feed_used_mm"] < d["feed_ceiling_mm"]
    _assert_narrates_computed("drill_press_torque_limit.py", namespace)


def test_ecm_gap_regulation_example_gap_self_regulates():
    namespace = runpy.run_path(str(_EXAMPLES / "ecm_gap_regulation.py"))
    d = namespace["ecm_operating_point"]()
    # 1000 A -> ~2.2 cm^3/min, 100 A/cm^2 -> ~2.2 mm/min.
    assert d["removal_rate_cm3_min"] == pytest.approx(2.2, abs=0.05)
    assert d["feed_rate_mm_min"] == pytest.approx(2.2, abs=0.05)
    # Equilibrium gap ~0.3 mm, halving to ~0.15 mm at double the feed.
    assert d["gap_mm"] == pytest.approx(0.3, abs=0.005)
    assert d["gap_double_feed_mm"] == pytest.approx(0.15, abs=0.005)
    assert d["gap_double_feed_mm"] < d["gap_mm"]
    _assert_narrates_computed("ecm_gap_regulation.py", namespace)


def test_laser_cut_thickness_limit_example_power_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "laser_cut_thickness_limit.py"))
    d = namespace["laser_cut_envelope"]()
    # e_m = c*dT + L_f = 1.01 MJ/kg.
    assert d["specific_removal_energy_mj_kg"] == pytest.approx(1.01, abs=0.005)
    # 2 kW at 40% coupling severs 5 mm steel at ~4 m/min.
    assert d["speed_on_5mm_m_min"] == pytest.approx(4.04, abs=0.05)
    # At a reliable 2 m/min the ceiling is ~10 mm; slower reaches thicker plate than the 5 mm cut.
    assert d["max_thickness_at_2m_min_mm"] == pytest.approx(10.09, abs=0.05)
    assert d["max_thickness_at_2m_min_mm"] > 5.0
    _assert_narrates_computed("laser_cut_thickness_limit.py", namespace)


def test_edm_roughing_vs_finishing_example_energy_trades_off():
    namespace = runpy.run_path(str(_EXAMPLES / "edm_roughing_vs_finishing.py"))
    d = namespace["edm_settings"]()
    rough, finish = d["roughing"], d["finishing"]
    # Roughing: 50 mJ/spark, 50% duty, 20 mm^3/min.
    assert rough["energy_mj"] == pytest.approx(50.0, abs=0.05)
    assert rough["duty_factor"] == pytest.approx(0.5, abs=0.001)
    assert rough["mrr_mm3_min"] == pytest.approx(20.0, abs=0.05)
    # Finishing: 1 mJ/spark (1/50th the crater), ~17% duty, ~1.33 mm^3/min.
    assert finish["energy_mj"] == pytest.approx(1.0, abs=0.02)
    assert finish["duty_factor"] == pytest.approx(10 / 60, abs=0.005)
    # The finish buys surface at the cost of speed: far less energy and far less removal.
    assert finish["energy_mj"] < rough["energy_mj"]
    assert finish["mrr_mm3_min"] < rough["mrr_mm3_min"]


def test_centrifugal_cast_pipe_speed_example_g_factor_sets_speed():
    namespace = runpy.run_path(str(_EXAMPLES / "centrifugal_cast_pipe_speed.py"))
    d = namespace["centrifugal_cast_setup"]()
    # 90 G at a 75 mm bore radius needs ~1036 rpm.
    assert d["speed_rpm"] == pytest.approx(1036.0, abs=2.0)
    # The G-factor checks back out at the design value.
    assert d["achieved_g_factor"] == pytest.approx(90.0, rel=1e-6)
    # Metallostatic wall pressure ~0.10 MPa.
    assert d["wall_pressure_mpa"] == pytest.approx(0.10, abs=0.01)
    _assert_narrates_computed("centrifugal_cast_pipe_speed.py", namespace)


def test_shot_peening_coverage_time_example_saturates_toward_full():
    namespace = runpy.run_path(str(_EXAMPLES / "shot_peening_coverage_time.py"))
    d = namespace["peening_schedule"]()
    # Coverage rate ~35.3 per s.
    assert d["coverage_rate_per_s"] == pytest.approx(35.34, abs=0.05)
    # 98% coverage in ~0.111 s.
    assert d["full_coverage_time_s"] == pytest.approx(0.1107, abs=0.001)
    # Doubling exposure (200%) reaches ~99.96%, showing the diminishing return.
    assert d["coverage_at_200_percent"] == pytest.approx(0.9996, abs=1e-4)
    # The coverage the docstring quotes as a percentage.
    _assert_narrates(
        "shot_peening_coverage_time.py",
        100.0 * d["coverage_at_200_percent"],
        d["full_coverage_time_s"],
    )
    assert d["coverage_at_200_percent"] < 1.0


def test_casting_gating_choke_and_sprue_example_sizes_the_gate():
    namespace = runpy.run_path(str(_EXAMPLES / "casting_gating_choke_and_sprue.py"))
    d = namespace["gating_design"]()
    # 2000 cm^3 in 5 s under 0.2 m head needs a ~252 mm^2 choke.
    assert d["choke_area_mm2"] == pytest.approx(252.0, abs=1.0)
    # That choke fills in the target 5 s (round-trip).
    assert d["fill_time_s"] == pytest.approx(5.0, abs=0.01)
    # Sprue taper sqrt(0.22/0.02) = 3.317, wider at the top.
    assert d["sprue_taper_ratio"] == pytest.approx(3.317, abs=0.005)
    assert d["sprue_taper_ratio"] > 1.0


def test_thermoforming_wall_thinning_example_deeper_draw_needs_thicker_blank():
    namespace = runpy.run_path(str(_EXAMPLES / "thermoforming_wall_thinning.py"))
    d = namespace["thermoforming_case"]()
    # Areal draw ratio 200000/90000 = 2.222.
    assert d["areal_draw_ratio"] == pytest.approx(2.2222, abs=0.001)
    # A 2 mm sheet thins to ~0.9 mm average wall.
    assert d["average_wall_mm"] == pytest.approx(0.9, abs=0.005)
    # To leave a 0.5 mm wall the blank must start at ~1.11 mm — thicker than the wall.
    assert d["gauge_for_half_mm_wall_mm"] == pytest.approx(1.111, abs=0.005)
    assert d["gauge_for_half_mm_wall_mm"] > 0.5
    _assert_narrates_computed("thermoforming_wall_thinning.py", namespace)


def test_nickel_plating_time_example_faraday_sets_tank_time():
    namespace = runpy.run_path(str(_EXAMPLES / "nickel_plating_time.py"))
    d = namespace["nickel_plating"]()
    # 25 um over 100 cm^2 at 10 A, 95% efficiency needs ~12.8 min.
    assert d["plating_time_min"] == pytest.approx(12.8, abs=0.1)
    # About 2.2 g of nickel deposited in that time.
    assert d["mass_deposited_g"] == pytest.approx(2.23, abs=0.02)
    # Thickness checks back to the 25 um spec (round-trip).
    assert d["thickness_check_um"] == pytest.approx(25.0, abs=0.05)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("nickel_plating_time.py", namespace)


def test_spot_weld_schedule_efficiency_example_needs_kiloamperes():
    namespace = runpy.run_path(str(_EXAMPLES / "spot_weld_schedule_efficiency.py"))
    d = namespace["spot_weld_schedule"]()
    # Nugget melting energy ~198 J.
    assert d["nugget_energy_j"] == pytest.approx(198.2, abs=1.0)
    # At 10% efficiency the machine generates ~1982 J.
    assert d["required_heat_j"] == pytest.approx(1982.0, abs=5.0)
    # That heat over 100 uohm and 0.2 s needs ~10 kA.
    assert d["weld_current_ka"] == pytest.approx(9.95, abs=0.1)
    # The current back-produces the required heat (round-trip through Joule's law).
    assert d["check_heat_j"] == pytest.approx(d["required_heat_j"], rel=1e-6)


def test_shear_spinning_sine_law_example_steep_cone_needs_stages():
    namespace = runpy.run_path(str(_EXAMPLES / "shear_spinning_sine_law.py"))
    d = namespace["spinning_case"]()
    # 30 deg cone from 4 mm -> 2 mm wall, a 50% reduction.
    assert d["wall_at_30deg_mm"] == pytest.approx(2.0, abs=0.005)
    assert d["reduction_at_30deg"] == pytest.approx(0.5, abs=1e-6)
    # A 1.5 mm wall needs a ~22 deg cone, a 62.5% reduction (steeper, likely staged).
    assert d["angle_for_1p5mm_deg"] == pytest.approx(22.02, abs=0.1)
    assert d["reduction_for_1p5mm"] == pytest.approx(0.625, abs=0.002)
    assert d["reduction_for_1p5mm"] > d["reduction_at_30deg"]


def test_steam_condenser_coefficient_example_tube_beats_plate():
    namespace = runpy.run_path(str(_EXAMPLES / "steam_condenser_coefficient.py"))
    d = namespace["condenser_duty"]()
    # Vertical plate ~5738 W/m^2K, horizontal tube ~11155 (roughly double).
    assert d["plate_coefficient"] == pytest.approx(5738.0, abs=5.0)
    assert d["tube_coefficient"] == pytest.approx(11155.0, abs=5.0)
    assert d["tube_coefficient"] > d["plate_coefficient"]
    # Condensate rate over 2 m^2 at the tube coefficient ~0.15 kg/s.
    assert d["condensate_rate_kg_s"] == pytest.approx(0.148, abs=0.005)
    _assert_narrates_computed("steam_condenser_coefficient.py", namespace)


def test_boiling_burnout_margin_example_runs_below_critical_heat_flux():
    namespace = runpy.run_path(str(_EXAMPLES / "boiling_burnout_margin.py"))
    d = namespace["boiling_margin"]()
    # Rohsenow flux at 10 K superheat ~137 kW/m^2.
    assert d["operating_flux_kw_m2"] == pytest.approx(137.0, abs=1.0)
    # Zuber critical heat flux ~1.26 MW/m^2.
    assert d["critical_heat_flux_mw_m2"] == pytest.approx(1.259, abs=0.01)
    # Running at ~11% of burnout — a comfortable margin.
    assert d["fraction_of_burnout"] == pytest.approx(0.109, abs=0.005)
    assert d["fraction_of_burnout"] < 1.0
    # The vapour density the property list quotes, rounded from the example's own input.
    _assert_narrates(
        "boiling_burnout_margin.py",
        namespace["VAPOR_DENSITY"].to("kg/m**3").magnitude,
        d["critical_heat_flux_mw_m2"],
    )


def test_tec_cooler_limit_example_joule_heat_caps_cooling():
    namespace = runpy.run_path(str(_EXAMPLES / "tec_cooler_limit.py"))
    d = namespace["tec_operating_point"]()
    # Seebeck voltage 2.0 V, net cooling 25 W, single-stage ceiling ~98 K.
    assert d["seebeck_voltage_v"] == pytest.approx(2.0, abs=0.01)
    assert d["net_cooling_w"] == pytest.approx(25.0, abs=0.1)
    assert d["max_temperature_difference_k"] == pytest.approx(98.0, abs=0.5)
    assert d["max_temperature_difference_k"] > 40.0  # the 40 K duty is inside the ceiling


def test_normal_shock_inlet_loss_example_static_up_total_lost():
    namespace = runpy.run_path(str(_EXAMPLES / "normal_shock_inlet_loss.py"))
    d = namespace["normal_shock"]()
    # Mach-2 shock: downstream Mach 0.577 (subsonic), p2/p1 = 4.5, p02/p01 ~ 0.721.
    assert d["downstream_mach"] == pytest.approx(0.5774, abs=0.001)
    assert d["downstream_mach"] < 1.0
    assert d["static_pressure_ratio"] == pytest.approx(4.5, abs=0.01)
    assert d["stagnation_pressure_recovery"] == pytest.approx(0.7209, abs=0.001)
    assert d["stagnation_pressure_recovery"] < 1.0  # total pressure is destroyed
    _assert_narrates_computed("normal_shock_inlet_loss.py", namespace)


def test_rocket_engine_thrust_example_vacuum_beats_sea_level():
    namespace = runpy.run_path(str(_EXAMPLES / "rocket_engine_thrust.py"))
    d = namespace["engine_performance"]()
    # Ideal exhaust velocity ~2457 m/s.
    assert d["exhaust_velocity_m_s"] == pytest.approx(2456.7, abs=1.0)
    # Sea-level thrust ~246 kN (perfectly expanded), vacuum ~276 kN (+30 kN pressure term).
    assert d["thrust_sea_level_kn"] == pytest.approx(245.67, abs=0.1)
    assert d["thrust_vacuum_kn"] == pytest.approx(275.67, abs=0.1)
    assert d["thrust_vacuum_kn"] - d["thrust_sea_level_kn"] == pytest.approx(30.0, abs=0.1)
    # Sea-level specific impulse ~251 s.
    assert d["specific_impulse_sea_s"] == pytest.approx(250.5, abs=0.5)


def test_rocket_delta_v_budget_example_single_stage_impossible():
    namespace = runpy.run_path(str(_EXAMPLES / "rocket_delta_v_budget.py"))
    d = namespace["delta_v_budget"]()
    # Stage Δv ~2952 m/s for a 3.33 mass ratio at 250 s.
    assert d["stage_delta_v_m_s"] == pytest.approx(2951.7, abs=1.0)
    # A 9400 m/s orbital budget on one 250 s stage needs ~98% propellant.
    assert d["orbital_propellant_fraction"] == pytest.approx(0.978, abs=0.003)
    assert d["orbital_propellant_fraction"] > 0.95  # structurally impossible -> staging


def test_leo_orbit_and_escape_example_escape_is_sqrt2_times_orbital():
    namespace = runpy.run_path(str(_EXAMPLES / "leo_orbit_and_escape.py"))
    d = namespace["leo_orbit"]()
    # LEO circular speed ~7.67 km/s, period ~92 min, escape ~10.85 km/s.
    assert d["orbital_speed_km_s"] == pytest.approx(7.673, abs=0.005)
    assert d["period_min"] == pytest.approx(92.4, abs=0.2)
    assert d["escape_velocity_km_s"] == pytest.approx(10.851, abs=0.005)
    # Escape is exactly sqrt(2) times the circular speed.
    assert d["escape_velocity_km_s"] == pytest.approx(2**0.5 * d["orbital_speed_km_s"], rel=1e-9)
    _assert_narrates_computed("leo_orbit_and_escape.py", namespace)


def test_leo_to_geo_hohmann_example_total_delta_v():
    namespace = runpy.run_path(str(_EXAMPLES / "leo_to_geo_hohmann.py"))
    d = namespace["hohmann_transfer"]()
    # LEO->GEO Hohmann: first burn ~2.40 km/s, second ~1.46 km/s, total ~3.86 km/s.
    assert d["first_burn_km_s"] == pytest.approx(2.399, abs=0.005)
    assert d["second_burn_km_s"] == pytest.approx(1.457, abs=0.005)
    assert d["total_delta_v_km_s"] == pytest.approx(3.857, abs=0.005)
    # Coast time ~5.3 hours.
    assert d["transfer_time_hours"] == pytest.approx(5.29, abs=0.02)
    _assert_narrates_computed("leo_to_geo_hohmann.py", namespace)


def test_gto_vis_viva_example_perigee_faster_than_apogee():
    namespace = runpy.run_path(str(_EXAMPLES / "gto_vis_viva.py"))
    d = namespace["transfer_orbit"]()
    # Semi-major axis 24468 km; perigee ~10.07 km/s, apogee ~1.62 km/s.
    assert d["semi_major_axis_km"] == pytest.approx(24467.5, abs=1.0)
    assert d["perigee_speed_km_s"] == pytest.approx(10.072, abs=0.005)
    assert d["apogee_speed_km_s"] == pytest.approx(1.617, abs=0.005)
    assert d["perigee_speed_km_s"] > d["apogee_speed_km_s"]
    # Specific energy negative -> bound orbit.
    assert d["specific_energy_mj_kg"] == pytest.approx(-8.15, abs=0.05)
    assert d["specific_energy_mj_kg"] < 0
    _assert_narrates_computed("gto_vis_viva.py", namespace)


def test_ship_turbine_gyroscopic_load_example_couple_in_a_turn():
    namespace = runpy.run_path(str(_EXAMPLES / "ship_turbine_gyroscopic_load.py"))
    d = namespace["turbine_gyro_load"]()
    # Spin angular momentum ~157080 N*m*s, reaction couple ~16.4 kN*m in a 6 deg/s turn.
    assert d["spin_angular_momentum_nms"] == pytest.approx(157080.0, abs=5.0)
    assert d["reaction_moment_kn_m"] == pytest.approx(16.449, abs=0.01)
    # The couple precesses the axis at exactly the ship's turn rate (round-trip).
    assert d["precession_rate_deg_s"] == pytest.approx(6.0, abs=0.001)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("ship_turbine_gyroscopic_load.py", namespace)


def test_muffler_and_pipe_resonance_example_open_vs_closed():
    namespace = runpy.run_path(str(_EXAMPLES / "muffler_and_pipe_resonance.py"))
    d = namespace["resonances"]()
    # Helmholtz ~273 Hz.
    assert d["helmholtz_hz"] == pytest.approx(272.95, abs=0.5)
    # Open pipe 172/343 Hz (all harmonics); closed pipe 86/257 Hz (odd, octave lower).
    assert d["open_pipe_fundamental_hz"] == pytest.approx(171.5, abs=0.1)
    assert d["open_pipe_second_hz"] == pytest.approx(343.0, abs=0.1)
    assert d["closed_pipe_fundamental_hz"] == pytest.approx(85.75, abs=0.1)
    assert d["closed_pipe_second_hz"] == pytest.approx(257.25, abs=0.1)
    # Closed fundamental is an octave (half) below the open fundamental.
    assert d["closed_pipe_fundamental_hz"] == pytest.approx(
        d["open_pipe_fundamental_hz"] / 2, rel=1e-9
    )


def test_doppler_speed_gun_example_recovers_the_source_speed():
    namespace = runpy.run_path(str(_EXAMPLES / "doppler_speed_gun.py"))
    d = namespace["moving_source"]()
    # 1000 Hz from a 30 m/s approaching source heard as ~1096 Hz.
    assert d["shifted_frequency_hz"] == pytest.approx(1095.85, abs=0.1)
    # The Doppler inverse recovers the 30 m/s closing speed.
    assert d["recovered_speed_m_s"] == pytest.approx(30.0, abs=0.01)
    # Mach cone half-angle at Mach 2 is 30 degrees.
    assert d["mach_cone_angle_deg"] == pytest.approx(30.0, abs=0.01)


def test_camera_lens_and_resolution_example_image_and_diffraction_limit():
    namespace = runpy.run_path(str(_EXAMPLES / "camera_lens_and_resolution.py"))
    d = namespace["lens_system"]()
    # 50 mm lens, 2 m object -> image ~51.3 mm behind the lens, magnification ~-0.026.
    assert d["image_distance_mm"] == pytest.approx(51.28, abs=0.05)
    assert d["magnification"] == pytest.approx(-0.02564, abs=0.0005)
    assert d["magnification"] < 0
    # Diffraction limit at 550 nm, 25 mm aperture ~5.5 arcsec.
    assert d["resolution_arcsec"] == pytest.approx(5.54, abs=0.05)
    # The magnification the docstring quotes, in magnitude.
    _assert_narrates_computed("camera_lens_and_resolution.py", namespace, abs(d["magnification"]))


def test_lens_speed_and_depth_example_f_number_trade():
    namespace = runpy.run_path(str(_EXAMPLES / "lens_speed_and_depth.py"))
    d = namespace["lens_speed"]()
    # 50 mm at 25 mm aperture is f/2; Airy spot ~2.7 um; f/8 hyperfocal ~10.4 m.
    assert d["f_number"] == pytest.approx(2.0, rel=1e-9)
    assert d["airy_spot_um"] == pytest.approx(2.684, abs=0.005)
    assert d["hyperfocal_m"] == pytest.approx(10.417, abs=0.02)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("lens_speed_and_depth.py", namespace)


def test_fiber_optic_acceptance_example_refraction_and_trapping():
    namespace = runpy.run_path(str(_EXAMPLES / "fiber_optic_acceptance.py"))
    d = namespace["fiber_optics"]()
    # Air->glass 30 deg refracts to ~19.5 deg; glass critical angle ~41.8 deg.
    assert d["refracted_angle_deg"] == pytest.approx(19.471, abs=0.005)
    assert d["critical_angle_deg"] == pytest.approx(41.81, abs=0.01)
    # Fibre NA ~0.24, acceptance half-angle ~14 deg.
    assert d["fiber_numerical_aperture"] == pytest.approx(0.2425, abs=0.001)
    assert d["acceptance_half_angle_deg"] == pytest.approx(14.03, abs=0.05)
    _assert_narrates_computed("fiber_optic_acceptance.py", namespace)


def test_lifting_magnet_holding_force_example_coil_to_clamp():
    namespace = runpy.run_path(str(_EXAMPLES / "lifting_magnet_holding_force.py"))
    d = namespace["lifting_magnet"]()
    # Bare coil 2.5 mT; 1 T pole -> 0.40 MPa pressure -> ~4.0 kN over 100 cm^2.
    assert d["coil_field_mt"] == pytest.approx(2.513, abs=0.005)
    assert d["pole_pressure_mpa"] == pytest.approx(0.398, abs=0.002)
    assert d["holding_force_kn"] == pytest.approx(3.979, abs=0.01)
    # The pole area in square metres the docstring glosses its 100 cm² as.
    _assert_narrates(
        "lifting_magnet_holding_force.py",
        namespace["POLE_AREA"].to("m**2").magnitude,
        d["pole_pressure_mpa"],
    )


def test_conveyor_discharge_trajectory_example_places_the_chute():
    namespace = runpy.run_path(str(_EXAMPLES / "conveyor_discharge_trajectory.py"))
    d = namespace["discharge_trajectory"]()
    # 3 m/s at 20 deg: ~0.59 m throw, ~5.4 cm peak, ~0.21 s aloft.
    assert d["range_m"] == pytest.approx(0.590, abs=0.005)
    assert d["peak_height_m"] == pytest.approx(0.0537, abs=0.001)
    assert d["time_of_flight_s"] == pytest.approx(0.209, abs=0.002)
    _assert_narrates_computed("conveyor_discharge_trajectory.py", namespace)


def test_highway_cruise_power_example_hills_dominate():
    namespace = runpy.run_path(str(_EXAMPLES / "highway_cruise_power.py"))
    d = namespace["cruise_power"]()
    # Rolling ~177 N, aero ~312 N; flat cruise ~13.6 kW.
    assert d["rolling_force_n"] == pytest.approx(176.5, abs=1.0)
    assert d["aero_force_n"] == pytest.approx(312.0, abs=1.0)
    assert d["flat_power_kw"] == pytest.approx(13.6, abs=0.1)
    # A 5% grade more than doubles the power.
    assert d["grade_power_kw"] == pytest.approx(34.0, abs=0.5)
    assert d["grade_power_kw"] > 2 * d["flat_power_kw"]
    # The grade the docstring gives in degrees for its "5%" slope.
    _assert_narrates_computed("highway_cruise_power.py", namespace, namespace["GRADE_ANGLE"])


def test_radiation_shield_and_view_factor_example():
    namespace = runpy.run_path(str(_EXAMPLES / "radiation_shield_and_view_factor.py"))
    d = namespace["radiation_geometry"]()
    # Parallel strips F12 ~0.414; reciprocity to a 2x surface halves it; 3 shields -> 25%.
    assert d["view_factor_1_to_2"] == pytest.approx(0.4142, abs=0.001)
    assert d["reciprocity_view_factor_2_to_1"] == pytest.approx(0.2071, abs=0.001)
    assert d["shield_reduction_factor"] == pytest.approx(0.25, rel=1e-9)
    _assert_narrates_computed("radiation_shield_and_view_factor.py", namespace)


def test_hopper_feed_and_stockpile_example_sizes_outlet_and_pile():
    namespace = runpy.run_path(str(_EXAMPLES / "hopper_feed_and_stockpile.py"))
    d = namespace["bulk_handling"]()
    # Outlet ~113 mm for 10 kg/s; it passes ~10 kg/s; stockpile ~733 m^3 (~1100 t).
    assert d["outlet_diameter_mm"] == pytest.approx(113.2, abs=0.5)
    assert d["discharge_rate_kg_s"] == pytest.approx(10.0, abs=0.05)
    assert d["stockpile_volume_m3"] == pytest.approx(733.3, abs=1.0)
    assert d["stockpile_tonnes"] == pytest.approx(1100.0, abs=5.0)


def test_screw_conveyor_feeder_example_rates_and_speed():
    namespace = runpy.run_path(str(_EXAMPLES / "screw_conveyor_feeder.py"))
    d = namespace["feeder_rating"]()
    # 250 mm screw, 60 mm core, 250 mm pitch, 0.3 fill, 750 kg/m^3 at 45 rpm.
    assert d["rated_volume_m3_h"] == pytest.approx(9.37, abs=0.05)
    assert d["rated_mass_t_h"] == pytest.approx(7.03, abs=0.05)
    # A 15 t/h target needs ~96 rpm (linear in speed).
    assert d["speed_for_target_rpm"] == pytest.approx(96.1, abs=0.5)


def test_preamp_gain_bandwidth_example():
    namespace = runpy.run_path(str(_EXAMPLES / "preamp_gain_bandwidth.py"))
    d = namespace["preamp_design"]()
    # 90k/10k -> gain 10; 10 MHz GBW: 1000 kHz at gain 10, 100 kHz at gain 100.
    assert d["stage_gain"] == pytest.approx(10.0, rel=1e-12)
    assert d["bandwidth_at_gain_10_khz"] == pytest.approx(1000.0, rel=1e-9)
    assert d["bandwidth_at_gain_100_khz"] == pytest.approx(100.0, rel=1e-9)


def test_amplifier_noise_floor_example():
    namespace = runpy.run_path(str(_EXAMPLES / "amplifier_noise_floor.py"))
    d = namespace["noise_floor"]()
    # 1 kohm, 290 K, 10 kHz: ~0.40 uV, -134 dBm; cooled to 77 K -> ~0.21 uV.
    assert d["room_noise_voltage_uv"] == pytest.approx(0.4002, abs=0.002)
    assert d["noise_power_dbm"] == pytest.approx(-134.0, abs=0.3)
    assert d["cryo_noise_voltage_uv"] == pytest.approx(0.2063, abs=0.002)
    _assert_narrates_computed("amplifier_noise_floor.py", namespace)


def test_police_radar_speed_gun_example():
    namespace = runpy.run_path(str(_EXAMPLES / "police_radar_speed_gun.py"))
    d = namespace["speed_gun"]()
    # 10.5 GHz, 30 m/s: ~2101 Hz shift; recovers 30 m/s; 5 kHz PRF -> ~35.7 m/s max.
    assert d["doppler_shift_hz"] == pytest.approx(2101.45, abs=0.5)
    assert d["recovered_speed_m_s"] == pytest.approx(30.0, rel=1e-9)
    assert d["max_unambiguous_speed_m_s"] == pytest.approx(35.69, abs=0.1)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("police_radar_speed_gun.py", namespace)


def test_silicon_pn_junction_example():
    namespace = runpy.run_path(str(_EXAMPLES / "silicon_pn_junction.py"))
    d = namespace["junction_electrostatics"]()
    # Silicon junction: V_bi ~0.71 V, W ~0.43 um, ~24 nF/cm^2.
    assert d["built_in_potential_v"] == pytest.approx(0.7143, abs=0.001)
    assert d["depletion_width_um"] == pytest.approx(0.4298, abs=0.001)
    assert d["capacitance_nf_cm2"] == pytest.approx(24.10, abs=0.05)
    _assert_narrates_computed("silicon_pn_junction.py", namespace)


def test_hydraulic_press_lift_example():
    namespace = runpy.run_path(str(_EXAMPLES / "hydraulic_press_lift.py"))
    d = namespace["press_performance"]()
    # 100 kPa, 1000 N (10x), 0.5 m input stroke.
    assert d["transmitted_pressure_kpa"] == pytest.approx(100.0, rel=1e-9)
    assert d["output_force_n"] == pytest.approx(1000.0, rel=1e-9)
    assert d["input_stroke_m"] == pytest.approx(0.5, rel=1e-9)


def test_crate_on_ramp_example():
    namespace = runpy.run_path(str(_EXAMPLES / "crate_on_ramp.py"))
    d = namespace["crate_friction"]()
    # 1000 N, mu 0.3: 300 N friction, 16.7 deg repose, ~624 N up a 20-deg ramp.
    assert d["friction_force_n"] == pytest.approx(300.0, rel=1e-9)
    assert d["angle_of_repose_deg"] == pytest.approx(16.70, abs=0.01)
    assert d["ramp_haul_force_n"] == pytest.approx(623.9, abs=0.1)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("crate_on_ramp.py", namespace)


def test_servo_step_response_example():
    namespace = runpy.run_path(str(_EXAMPLES / "servo_step_response.py"))
    d = namespace["servo_step_response"]()
    # zeta=0.5, omega_n=10: ~16.3% overshoot, 0.363 s peak, 0.8 s settle.
    assert d["percent_overshoot"] == pytest.approx(16.30, abs=0.05)
    assert d["peak_time_s"] == pytest.approx(0.3628, abs=0.001)
    assert d["settling_time_s"] == pytest.approx(0.8, rel=1e-6)
    # The natural frequency in hertz the docstring gives for its 10 rad/s tuning.
    _assert_narrates(
        "servo_step_response.py",
        namespace["NATURAL_FREQUENCY"].to("Hz").magnitude,
        d["peak_time_s"],
        d["settling_time_s"],
    )


def test_machining_process_capability_example():
    namespace = runpy.run_path(str(_EXAMPLES / "machining_process_capability.py"))
    d = namespace["shaft_capability"]()
    # Cp 1.67, Cpk 1.33, ~31.7 ppm.
    assert d["cp"] == pytest.approx(1.6667, abs=0.001)
    assert d["cpk"] == pytest.approx(1.3333, abs=0.001)
    assert d["defect_rate_ppm"] == pytest.approx(31.67, abs=0.5)
    _assert_narrates_computed("machining_process_capability.py", namespace)


def test_project_appraisal_example():
    namespace = runpy.run_path(str(_EXAMPLES / "project_appraisal.py"))
    d = namespace["project_appraisal"]()
    # NPV ~$6862, B/C ~1.137, $5000/yr depreciation.
    assert d["net_present_value_usd"] == pytest.approx(6861.80, abs=0.01)
    assert d["benefit_cost_ratio"] == pytest.approx(1.1372, abs=0.001)
    assert d["annual_depreciation_usd"] == pytest.approx(5000.0, rel=1e-9)
    # The discounted benefits the docstring quotes: the NPV plus the outlay it cleared.
    _assert_narrates(
        "project_appraisal.py",
        namespace["annuity_present_value"](payment=15000.0, rate=namespace["RATE"], periods=5),
        d["net_present_value_usd"],
        d["benefit_cost_ratio"],
    )


def test_equipment_financing_example():
    namespace = runpy.run_path(str(_EXAMPLES / "equipment_financing.py"))
    d = namespace["equipment_financing"]()
    # 8%: $1490.29/yr loan, $14486.56 savings FV, 6.25 yr payback.
    assert d["annual_loan_payment_usd"] == pytest.approx(1490.29, abs=0.01)
    assert d["savings_future_value_usd"] == pytest.approx(14486.56, abs=0.01)
    assert d["payback_period_years"] == pytest.approx(6.25, rel=1e-9)
    _assert_narrates_computed("equipment_financing.py", namespace)


def test_project_economics_example():
    namespace = runpy.run_path(str(_EXAMPLES / "project_economics.py"))
    d = namespace["project_economics"]()
    # 8%: PV $6805.83, FV back to $10000, annuity $6710.08.
    assert d["present_value_usd"] == pytest.approx(6805.83, abs=0.01)
    assert d["future_value_usd"] == pytest.approx(10000.0, rel=1e-9)
    assert d["annuity_present_value_usd"] == pytest.approx(6710.08, abs=0.01)
    _assert_narrates_computed("project_economics.py", namespace)


def test_wave_relation_example():
    namespace = runpy.run_path(str(_EXAMPLES / "wave_relation.py"))
    d = namespace["wave_quantities"]()
    # 343 m/s sound, 3 m FM wavelength, ~600 THz green light.
    assert d["sound_speed_m_s"] == pytest.approx(343.2, abs=0.1)
    assert d["fm_wavelength_m"] == pytest.approx(2.998, abs=0.001)
    assert d["green_light_frequency_thz"] == pytest.approx(599.6, abs=0.5)


def test_car_cornering_example():
    namespace = runpy.run_path(str(_EXAMPLES / "car_cornering.py"))
    d = namespace["cornering_dynamics"]()
    # 25 m/s on 50 m: 12.5 m/s^2, 12500 N, ~19.8 m/s max no-slip speed.
    assert d["centripetal_acceleration_m_s2"] == pytest.approx(12.5, rel=1e-9)
    assert d["centripetal_force_n"] == pytest.approx(12500.0, rel=1e-9)
    assert d["max_cornering_speed_m_s"] == pytest.approx(19.81, abs=0.01)
    _assert_narrates_computed("car_cornering.py", namespace)


def test_car_crash_impulse_example():
    namespace = runpy.run_path(str(_EXAMPLES / "car_crash_impulse.py"))
    d = namespace["crash_dynamics"]()
    # 1000 kg at 20 m/s: 20000 kg m/s, 1500 N s, 200 kN for a 0.1 s stop.
    assert d["momentum_kg_m_s"] == pytest.approx(20000.0, rel=1e-9)
    assert d["impulse_n_s"] == pytest.approx(1500.0, rel=1e-9)
    assert d["crash_force_kn"] == pytest.approx(200.0, rel=1e-9)
    _assert_narrates_computed("car_crash_impulse.py", namespace)


def test_roller_coaster_energy_example():
    namespace = runpy.run_path(str(_EXAMPLES / "roller_coaster_energy.py"))
    d = namespace["coaster_energy"]()
    # 1000 kg at 20 m/s: 200 kJ KE, ~98 kJ PE at 10 m, 1.5 kJ work.
    assert d["kinetic_energy_kj"] == pytest.approx(200.0, rel=1e-9)
    assert d["potential_energy_kj"] == pytest.approx(98.07, abs=0.01)
    assert d["drive_work_kj"] == pytest.approx(1.5, rel=1e-9)


def test_resistor_network_example():
    namespace = runpy.run_path(str(_EXAMPLES / "resistor_network.py"))
    d = namespace["resistor_network"]()
    # 2 A/10 ohm: 20 V, 40 W; 10||20 -> 6.67 ohm.
    assert d["voltage_v"] == pytest.approx(20.0, rel=1e-9)
    assert d["power_w"] == pytest.approx(40.0, rel=1e-9)
    assert d["parallel_resistance_ohm"] == pytest.approx(6.6667, abs=0.001)
    _assert_narrates_computed("resistor_network.py", namespace)


def test_parallel_plate_capacitor_example():
    namespace = runpy.run_path(str(_EXAMPLES / "parallel_plate_capacitor.py"))
    d = namespace["capacitor_state"]()
    # 0.01 m^2, 1 mm air: ~88.5 pF, ~8.85 nC at 100 V, 100 kV/m field.
    assert d["capacitance_pf"] == pytest.approx(88.54, abs=0.05)
    assert d["charge_nc"] == pytest.approx(8.854, abs=0.005)
    assert d["field_kv_m"] == pytest.approx(100.0, rel=1e-9)
    _assert_narrates_computed("parallel_plate_capacitor.py", namespace)


def test_biconvex_lens_design_example():
    namespace = runpy.run_path(str(_EXAMPLES / "biconvex_lens_design.py"))
    d = namespace["lens_design"]()
    # Biconvex crown glass: 100 mm focal length, 10 diopters, ~66.7 mm combined.
    assert d["focal_length_mm"] == pytest.approx(100.0, rel=1e-9)
    assert d["power_diopters"] == pytest.approx(10.0, rel=1e-9)
    assert d["combined_focal_length_mm"] == pytest.approx(66.67, abs=0.05)
    # The combined focal length in metres, as the docstring quotes it.
    _assert_narrates("biconvex_lens_design.py", d["combined_focal_length_mm"] / 1000.0)


def test_generator_induction_example():
    namespace = runpy.run_path(str(_EXAMPLES / "generator_induction.py"))
    d = namespace["induction_voltages"]()
    # 1.0 V motional, 10 V Faraday, 100 V self-induced.
    assert d["motional_emf_v"] == pytest.approx(1.0, rel=1e-9)
    assert d["faraday_emf_v"] == pytest.approx(10.0, rel=1e-9)
    assert d["self_induced_emf_v"] == pytest.approx(100.0, rel=1e-9)


def test_point_charge_field_example():
    namespace = runpy.run_path(str(_EXAMPLES / "point_charge_field.py"))
    d = namespace["point_charge_electrostatics"]()
    # Two 1 uC at 1 m: ~8.99 mN; field at 10 cm ~899 kV/m; potential ~89.9 kV.
    assert d["coulomb_force_mn"] == pytest.approx(8.9876, abs=0.001)
    assert d["field_kv_m"] == pytest.approx(898.8, abs=0.5)
    assert d["potential_kv"] == pytest.approx(89.88, abs=0.05)


def test_compressed_air_cylinder_example():
    namespace = runpy.run_path(str(_EXAMPLES / "compressed_air_cylinder.py"))
    d = namespace["cylinder_gas_state"]()
    # 1 mol/22.4 L/0 C ~101 kPa; 2 mol/200 kPa/300 K ~24.9 L; 50 L/20 MPa/15 C ~417 mol.
    assert d["confined_pressure_kpa"] == pytest.approx(101.39, abs=0.05)
    assert d["released_volume_l"] == pytest.approx(24.94, abs=0.05)
    assert d["cylinder_moles"] == pytest.approx(417.4, abs=0.5)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("compressed_air_cylinder.py", namespace)


def test_ice_water_calorimetry_example():
    namespace = runpy.run_path(str(_EXAMPLES / "ice_water_calorimetry.py"))
    d = namespace["calorimetry_quantities"]()
    # 2 kg water 30 K -> 251 kJ; 0.5 kg ice -> 167 kJ; mix 80/20 C -> 50 C.
    assert d["sensible_heat_kj"] == pytest.approx(251.16, abs=0.01)
    assert d["latent_heat_kj"] == pytest.approx(167.0, rel=1e-6)
    assert d["mixing_temperature_c"] == pytest.approx(50.0, abs=0.01)


def test_heisenberg_uncertainty_example():
    namespace = runpy.run_path(str(_EXAMPLES / "heisenberg_uncertainty.py"))
    d = namespace["uncertainty_limits"]()
    # 0.1 nm -> ~5.27e-25 kg m/s; 1 ns -> ~3.29e-7 eV.
    assert d["momentum_uncertainty_kg_m_s"] == pytest.approx(5.2729e-25, abs=1e-29)
    assert d["energy_uncertainty_ev"] == pytest.approx(3.2911e-7, rel=1e-3)


def test_earth_gravitation_example():
    namespace = runpy.run_path(str(_EXAMPLES / "earth_gravitation.py"))
    d = namespace["earth_gravity_chain"]()
    # Earth: g ~9.82 m/s^2, mu ~3.986e14, ~7672 m/s at 6771 km.
    assert d["surface_gravity_m_s2"] == pytest.approx(9.82, abs=0.01)
    assert d["gravitational_parameter_m3_s2"] == pytest.approx(3.9859e14, rel=1e-3)
    assert d["low_orbit_speed_m_s"] == pytest.approx(7672.0, abs=2.0)
    # The orbital radius and the speed the docstring quotes, at the digits it prints.
    assert d["everyday_pull_n"] == pytest.approx(6.674e-5, rel=1e-3)
    _assert_narrates(
        "earth_gravitation.py",
        (namespace["ORBIT_RADIUS"].to("km").magnitude),
        d["low_orbit_speed_m_s"],
        d["surface_gravity_m_s2"],
    )


def test_solar_sail_thrust_example():
    namespace = runpy.run_path(str(_EXAMPLES / "solar_sail_thrust.py"))
    d = namespace["solar_sail_thrust"]()
    # Solar constant, 500 nm, 100 m^2 mirror: ~1.3e-27 kg m/s, ~9.08 uPa, ~0.908 mN.
    assert d["photon_momentum_kg_m_s"] == pytest.approx(1.3252e-27, abs=1e-31)
    assert d["radiation_pressure_upa"] == pytest.approx(9.080, abs=0.01)
    assert d["sail_force_mn"] == pytest.approx(0.9080, abs=0.001)


def test_rocket_engine_performance_example():
    namespace = runpy.run_path(str(_EXAMPLES / "rocket_engine_performance.py"))
    d = namespace["engine_performance"]()
    # 7 MPa, 0.01 m^2 throat: c* 1750 m/s, C_F ~1.43, 100 kN reproduced.
    assert d["characteristic_velocity_m_s"] == pytest.approx(1750.0, rel=1e-9)
    assert d["thrust_coefficient"] == pytest.approx(1.42857, abs=1e-4)
    assert d["thrust_kn"] == pytest.approx(100.0, rel=1e-9)
    _assert_narrates_computed("rocket_engine_performance.py", namespace)


def test_hydrogen_balmer_line_example():
    namespace = runpy.run_path(str(_EXAMPLES / "hydrogen_balmer_line.py"))
    d = namespace["balmer_alpha_line"]()
    # Hydrogen: n=2 at -3.401 eV, ~212 pm radius, 656 nm Balmer-alpha.
    assert d["energy_n2_ev"] == pytest.approx(-3.401, abs=0.005)
    assert d["radius_n2_pm"] == pytest.approx(211.7, abs=0.5)
    assert d["balmer_alpha_nm"] == pytest.approx(656.1, abs=0.5)
    # The two levels the docstring names and the photon between them.
    levels = [
        namespace["bohr_energy_level"](principal_quantum_number=n).to("eV").magnitude
        for n in (2, 3)
    ]
    _assert_narrates("hydrogen_balmer_line.py", -levels[0], -levels[1], levels[1] - levels[0])


def test_relativistic_spaceship_example():
    namespace = runpy.run_path(str(_EXAMPLES / "relativistic_spaceship.py"))
    d = namespace["spaceship_relativity"]()
    # 0.6c (gamma 1.25): 80 m contracted, ~2.25e11 kg m/s momentum, 50 MHz redshift.
    assert d["contracted_length_m"] == pytest.approx(80.0, rel=1e-9)
    assert d["momentum_kg_m_s"] == pytest.approx(1.25 * 1000.0 * 0.6 * 299792458.0, rel=1e-9)
    assert d["received_frequency_mhz"] == pytest.approx(50.0, rel=1e-9)
    # The Lorentz factor at 0.6c, from the library rather than the docstring's arithmetic.
    from anvilate.analysis import lorentz_factor

    _assert_narrates("relativistic_spaceship.py", lorentz_factor(velocity=namespace["VELOCITY"]))


def test_flyball_governor_example():
    namespace = runpy.run_path(str(_EXAMPLES / "flyball_governor.py"))
    d = namespace["governor_operating_point"]()
    # 10 rad/s: ~98 mm Watt height, 10 rad/s back, ~588 mm Porter with 5 kg load.
    assert d["watt_height_mm"] == pytest.approx(98.07, abs=0.02)
    assert d["speed_from_height_rad_s"] == pytest.approx(10.0, rel=1e-9)
    assert d["porter_height_mm"] == pytest.approx(588.4, abs=0.1)


def test_radar_range_budget_example():
    namespace = runpy.run_path(str(_EXAMPLES / "radar_range_budget.py"))
    d = namespace["radar_range_budget"]()
    # X-band radar: ~46 km detection, echo at 1e-13 W floor, ~150 km unambiguous.
    assert d["detection_range_km"] == pytest.approx(46.15, abs=0.05)
    assert d["echo_power_at_rmax_w"] * 1e13 == pytest.approx(1.0, rel=1e-6)
    assert d["unambiguous_range_km"] == pytest.approx(149.9, abs=0.1)


def test_driveshaft_universal_joint_example():
    namespace = runpy.run_path(str(_EXAMPLES / "driveshaft_universal_joint.py"))
    d = namespace["joint_speed_ripple"]()
    # 20 deg joint: peak ratio ~1.064, max ~1.064, fluctuation ~0.125.
    assert d["ratio_at_input_0deg"] == pytest.approx(1.0642, abs=0.001)
    assert d["max_speed_ratio"] == pytest.approx(1.0642, abs=0.001)
    assert d["peak_to_peak_fluctuation"] == pytest.approx(0.1245, abs=0.001)
    # The trough the docstring quotes a quarter-turn later is the reciprocal of the
    # peak — cos β — and the fluctuation is the difference between them.
    _assert_narrates(
        "driveshaft_universal_joint.py",
        d["max_speed_ratio"],
        1.0 / d["max_speed_ratio"],
        d["peak_to_peak_fluctuation"],
        # The same fluctuation as the percentage the prose quotes it as.
        d["peak_to_peak_fluctuation"] * 100.0,
    )


def test_summer_solar_position_example():
    namespace = runpy.run_path(str(_EXAMPLES / "summer_solar_position.py"))
    d = namespace["solstice_sun_position"]()
    # 40N, day 172: +23.45 deg declination, 73.45 deg noon altitude, ~1.04 air mass.
    assert d["declination_deg"] == pytest.approx(23.45, abs=0.02)
    assert d["noon_altitude_deg"] == pytest.approx(73.45, abs=0.02)
    assert d["air_mass"] == pytest.approx(1.043, abs=0.005)
    _assert_narrates_computed("summer_solar_position.py", namespace)


def test_adc_resolution_example():
    namespace = runpy.run_path(str(_EXAMPLES / "adc_resolution.py"))
    d = namespace["adc_resolution"]()
    # 12-bit, 10 V: 74.0 dB ideal SNR, 2.44 mV step, ~11.0 ENOB at 68 dB.
    assert d["ideal_snr_db"] == pytest.approx(74.0, abs=0.01)
    assert d["quantization_step_mv"] == pytest.approx(2.4414, abs=1e-3)
    assert d["effective_number_of_bits"] == pytest.approx(11.0, abs=0.02)
    _assert_narrates_computed("adc_resolution.py", namespace)


def test_singlemode_fiber_link_example():
    namespace = runpy.run_path(str(_EXAMPLES / "singlemode_fiber_link.py"))
    d = namespace["fiber_dispersion_limits"]()
    # SMF over 100 km: ~170 ps broadening, ~1.47 Gbit/s limit, ~58.8 km reach at 2.5 Gbit/s.
    assert d["pulse_broadening_ps"] == pytest.approx(170.0, rel=1e-6)
    assert d["bit_rate_gbit_s"] == pytest.approx(1.4706, abs=0.001)
    assert d["reach_at_2p5g_km"] == pytest.approx(58.82, abs=0.05)
    _assert_narrates_computed("singlemode_fiber_link.py", namespace)


def test_paper_towel_wicking_example():
    namespace = runpy.run_path(str(_EXAMPLES / "paper_towel_wicking.py"))
    d = namespace["paper_wicking"]()
    # 10 um pores, water: ~14.6 kPa suction, ~19.1 mm in 1 s, ~6.9 s to 50 mm.
    assert d["capillary_pressure_kpa"] == pytest.approx(14.56, abs=0.01)
    assert d["penetration_1s_mm"] == pytest.approx(19.079, abs=0.01)
    assert d["time_to_50mm_s"] == pytest.approx(6.868, abs=0.01)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("paper_towel_wicking.py", namespace)


def test_iron_core_magnetic_circuit_example():
    namespace = runpy.run_path(str(_EXAMPLES / "iron_core_magnetic_circuit.py"))
    d = namespace["core_flux"]()
    # 300 turns, 1.5 A, iron ring: 450 A-turns, ~596831 /H, ~0.754 mWb.
    assert d["mmf_ampere_turns"] == pytest.approx(450.0, rel=1e-12)
    assert d["reluctance_per_henry"] == pytest.approx(596831.0, abs=5.0)
    assert d["flux_mwb"] == pytest.approx(0.7540, rel=1e-3)
    _assert_narrates_computed("iron_core_magnetic_circuit.py", namespace)


def test_polarizer_attenuator_example():
    namespace = runpy.run_path(str(_EXAMPLES / "polarizer_attenuator.py"))
    d = namespace["polarizer_attenuation"]()
    # 1000 W/m^2 unpolarized: 500 after first, 375 through 30-deg analyzer, 60 deg for 25%.
    assert d["after_first_polarizer_w_m2"] == pytest.approx(500.0, rel=1e-9)
    assert d["after_analyzer_w_m2"] == pytest.approx(375.0, rel=1e-9)
    assert d["angle_for_25pct_deg"] == pytest.approx(60.0, abs=0.01)


def test_ammonia_synthesis_equilibrium_example():
    namespace = runpy.run_path(str(_EXAMPLES / "ammonia_synthesis_equilibrium.py"))
    d = namespace["ammonia_equilibrium"]()
    # dG ~ -33 kJ/mol, K ~6.08e5 at 298 K, van 't Hoff ratio ~3.34e-7.
    assert d["gibbs_free_energy_kj_mol"] == pytest.approx(-32.996, abs=0.01)
    assert d["equilibrium_constant"] == pytest.approx(6.075e5, rel=1e-3)
    assert d["vant_hoff_ratio_298_to_498"] == pytest.approx(3.34e-7, rel=1e-2)


def test_pump_bearing_reliability_example():
    namespace = runpy.run_path(str(_EXAMPLES / "pump_bearing_reliability.py"))
    d = namespace["bearing_reliability"]()
    # eta=1000 h, beta=2: R(500)~0.779, hazard 0.001/h, MTTF ~886 h.
    assert d["reliability_at_500h"] == pytest.approx(0.7788, abs=0.0005)
    assert d["hazard_rate_per_hour"] == pytest.approx(0.001, rel=1e-6)
    assert d["mean_time_to_failure_h"] == pytest.approx(886.23, abs=0.01)
    _assert_narrates_computed("pump_bearing_reliability.py", namespace)


def test_helicopter_hover_example():
    namespace = runpy.run_path(str(_EXAMPLES / "helicopter_hover.py"))
    d = namespace["rotor_hover"]()
    # 5 kN thrust on a 2 m rotor: ~12.74 m/s downwash, ~63.7 kW ideal, FM ~0.75.
    assert d["induced_velocity_m_s"] == pytest.approx(12.74, abs=0.01)
    assert d["ideal_hover_power_kw"] == pytest.approx(63.719, abs=0.01)
    assert d["figure_of_merit"] == pytest.approx(0.7496, abs=0.001)
    _assert_narrates_computed(
        "helicopter_hover.py",
        namespace,
        # The disk area the prose states for the 2 m rotor.
        namespace["DISK_AREA"].to("m**2").magnitude,
    )


def test_light_aircraft_wing_example():
    namespace = runpy.run_path(str(_EXAMPLES / "light_aircraft_wing.py"))
    d = namespace["wing_performance"]()
    # Light aircraft: ~12250 N lift, C_Di ~0.0133, stall ~28.6 m/s.
    assert d["lift_force_n"] == pytest.approx(12250.0, rel=1e-6)
    assert d["induced_drag_coefficient"] == pytest.approx(0.013263, abs=1e-5)
    assert d["stall_speed_m_s"] == pytest.approx(28.57, abs=0.01)
    _assert_narrates_computed("light_aircraft_wing.py", namespace)


def test_tungsten_cathode_emission_example():
    namespace = runpy.run_path(str(_EXAMPLES / "tungsten_cathode_emission.py"))
    d = namespace["cathode_emission"]()
    # Tungsten at 2500 K: ~6369 A/m^2 Richardson, 0.12 eV Schottky, ~73806 A/m^2 Child-Langmuir.
    assert d["richardson_current_a_m2"] == pytest.approx(6369.2, abs=1.0)
    assert d["schottky_lowering_ev"] == pytest.approx(0.1200, abs=0.001)
    assert d["child_langmuir_current_a_m2"] == pytest.approx(73806.0, abs=1.0)
    _assert_narrates(
        "tungsten_cathode_emission.py",
        d["richardson_current_a_m2"],
        d["child_langmuir_current_a_m2"],
        d["schottky_lowering_ev"],
    )
    _assert_narrates_computed("tungsten_cathode_emission.py", namespace)


def test_flat_plate_boundary_layer_example():
    namespace = runpy.run_path(str(_EXAMPLES / "flat_plate_boundary_layer.py"))
    d = namespace["plate_boundary_layer"]()
    # Air at 20 m/s over 0.1 m: ~1.37 mm layer, C_f ~0.0018, C_D ~0.0036.
    assert d["boundary_layer_thickness_mm"] == pytest.approx(1.369, abs=0.005)
    assert d["skin_friction_coefficient"] == pytest.approx(0.001818, abs=1e-5)
    assert d["plate_drag_coefficient"] == pytest.approx(0.003636, abs=1e-5)
    _assert_narrates_computed("flat_plate_boundary_layer.py", namespace)


def test_barometric_altimeter_example():
    namespace = runpy.run_path(str(_EXAMPLES / "barometric_altimeter.py"))
    d = namespace["altimeter_readings"]()
    # Air at 15 degC: scale height ~8.43 km, ~79935 Pa at 2 km, ~1000 m for 90 kPa.
    assert d["scale_height_km"] == pytest.approx(8.4346, abs=0.001)
    assert d["pressure_at_2km_pa"] == pytest.approx(79935.0, abs=1.0)
    assert d["altitude_for_90kpa_m"] == pytest.approx(999.9, abs=1.0)
    _assert_narrates_computed("barometric_altimeter.py", namespace)


def test_supersonic_expansion_fan_example():
    namespace = runpy.run_path(str(_EXAMPLES / "supersonic_expansion_fan.py"))
    d = namespace["expansion_fan_angles"]()
    # Air at Mach 2: nu ~26.4 deg, Mach angle 30 deg, max turning ~130.5 deg.
    assert d["prandtl_meyer_angle_deg"] == pytest.approx(26.38, abs=0.01)
    assert d["mach_angle_deg"] == pytest.approx(30.0, abs=1e-6)
    assert d["maximum_turning_angle_deg"] == pytest.approx(130.45, abs=0.01)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("supersonic_expansion_fan.py", namespace)


def test_optical_instrument_magnification_example():
    namespace = runpy.run_path(str(_EXAMPLES / "optical_instrument_magnification.py"))
    d = namespace["instrument_powers"]()
    # Telescope 40x, magnifier 5x, microscope 400x.
    assert d["telescope_magnification"] == pytest.approx(40.0, rel=1e-12)
    assert d["magnifier_magnification"] == pytest.approx(5.0, rel=1e-12)
    assert d["microscope_magnification"] == pytest.approx(400.0, rel=1e-12)


def test_elastic_constants_conversion_example():
    namespace = runpy.run_path(str(_EXAMPLES / "elastic_constants_conversion.py"))
    d = namespace["convert_constants"]()
    # Steel E=200 GPa, nu=0.3: K~167 GPa, lambda~115 GPa; E round-trips to 200 GPa.
    assert d["bulk_modulus_gpa"] == pytest.approx(166.667, abs=0.01)
    assert d["lame_parameter_gpa"] == pytest.approx(115.385, abs=0.01)
    assert d["recovered_youngs_gpa"] == pytest.approx(200.0, rel=1e-6)


def test_steel_ultrasonic_wave_speeds_example():
    namespace = runpy.run_path(str(_EXAMPLES / "steel_ultrasonic_wave_speeds.py"))
    d = namespace["steel_wave_speeds"]()
    # Steel: bar ~5050, shear ~3190, P-wave ~5830 m/s.
    assert d["bar_wave_speed_m_s"] == pytest.approx(5047.5, abs=1.0)
    assert d["shear_wave_speed_m_s"] == pytest.approx(3192.3, abs=1.0)
    assert d["p_wave_speed_m_s"] == pytest.approx(5828.4, abs=1.0)


def test_compton_gamma_scatter_example():
    namespace = runpy.run_path(str(_EXAMPLES / "compton_gamma_scatter.py"))
    d = namespace["gamma_scatter"]()
    # 10 pm photon, 90 deg: shift 2.43 pm, scattered 12.43 pm, electron ~24 keV.
    assert d["wavelength_shift_pm"] == pytest.approx(2.426, abs=0.005)
    assert d["scattered_wavelength_pm"] == pytest.approx(12.426, abs=0.01)
    assert d["electron_energy_kev"] == pytest.approx(24.21, abs=0.1)
    _assert_narrates_computed("compton_gamma_scatter.py", namespace)


def test_nuclear_mass_energy_example():
    namespace = runpy.run_path(str(_EXAMPLES / "nuclear_mass_energy.py"))
    d = namespace["nuclear_energetics"]()
    # 1 g -> ~90 TJ; 200 MeV fission -> ~3.6e-28 kg; U-235 ~7.6 MeV/nucleon.
    assert d["gram_mass_energy_tj"] == pytest.approx(89.876, abs=0.01)
    assert d["fission_mass_defect_kg"] * 1e28 == pytest.approx(3.565, rel=1e-3)
    assert d["u235_binding_per_nucleon_mev"] == pytest.approx(7.591, abs=0.01)


def test_glass_surface_reflection_example():
    namespace = runpy.run_path(str(_EXAMPLES / "glass_surface_reflection.py"))
    d = namespace["glass_reflection"]()
    # Air-glass (1.5): 4% surface reflectance, ~92% slab transmittance, ~56 deg Brewster.
    assert d["surface_reflectance_percent"] == pytest.approx(4.0, rel=1e-9)
    assert d["slab_transmittance_percent"] == pytest.approx(92.16, abs=0.01)
    assert d["brewster_angle_deg"] == pytest.approx(56.31, abs=0.01)


def test_cyclotron_mass_spectrometer_example():
    namespace = runpy.run_path(str(_EXAMPLES / "cyclotron_mass_spectrometer.py"))
    d = namespace["mass_spectrometry"]()
    # Proton in 1 T: f_c ~15.2 MHz, Larmor ~1.04 cm; mass recovers to proton mass.
    assert d["cyclotron_frequency_mhz"] == pytest.approx(15.245, abs=0.01)
    assert d["larmor_radius_cm"] == pytest.approx(1.044, abs=0.005)
    assert d["recovered_mass_kg"] * 1e27 == pytest.approx(1.6726, rel=1e-4)
    _assert_narrates_computed("cyclotron_mass_spectrometer.py", namespace)


def test_laboratory_plasma_example():
    namespace = runpy.run_path(str(_EXAMPLES / "laboratory_plasma.py"))
    d = namespace["characterize_plasma"]()
    # 1e18 /m^3, 1 eV: f_p ~9 GHz, Debye ~7.4 um, N_D ~1721.
    assert d["plasma_frequency_ghz"] == pytest.approx(8.979, abs=0.01)
    assert d["debye_length_um"] == pytest.approx(7.434, abs=0.01)
    assert d["plasma_parameter"] == pytest.approx(1720.9, abs=1.0)
    # The electron temperature in kelvin the docstring glosses "1 eV" as.
    _assert_narrates("laboratory_plasma.py", namespace["ELECTRON_TEMPERATURE"].to("K").magnitude)


def test_led_vs_incandescent_efficacy_example():
    namespace = runpy.run_path(str(_EXAMPLES / "led_vs_incandescent_efficacy.py"))
    d = namespace["efficacy_comparison"]()
    # 800 lm: LED 8 W -> 100 lm/W; incandescent 60 W -> ~13 lm/W; LED ~15% efficient.
    assert d["led_efficacy_lm_w"] == pytest.approx(100.0, rel=1e-9)
    assert d["incandescent_efficacy_lm_w"] == pytest.approx(13.33, abs=0.05)
    assert d["led_efficiency_percent"] == pytest.approx(14.64, abs=0.1)


def test_battery_fast_discharge_example():
    namespace = runpy.run_path(str(_EXAMPLES / "battery_fast_discharge.py"))
    d = namespace["fast_discharge"]()
    # 100 Ah at 5 A, k=1.2, drawn at 20 A: ~3.79 hr, ~76 Ah; exponent recovers 1.2.
    assert d["runtime_at_20a_hr"] == pytest.approx(3.789, abs=0.01)
    assert d["delivered_capacity_ah"] == pytest.approx(75.79, abs=0.1)
    assert d["recovered_exponent"] == pytest.approx(1.2, rel=1e-9)
    _assert_narrates_computed("battery_fast_discharge.py", namespace)


def test_solar_cell_iv_example():
    namespace = runpy.run_path(str(_EXAMPLES / "solar_cell_iv.py"))
    d = namespace["grade_cell"]()
    # Mono cell: FF ~0.785, P_max ~5.07 W, efficiency ~20.8%.
    assert d["fill_factor"] == pytest.approx(0.7853, abs=0.001)
    assert d["max_power_w"] == pytest.approx(5.073, abs=0.01)
    assert d["efficiency_percent"] == pytest.approx(20.85, abs=0.1)
    # The cell area the efficiency is taken over, in m².
    _assert_narrates_computed(
        "solar_cell_iv.py",
        namespace,
        namespace["CELL_AREA"].to("m**2").magnitude,
        d["fill_factor"],
        d["max_power_w"],
    )


def test_wr90_waveguide_example():
    namespace = runpy.run_path(str(_EXAMPLES / "wr90_waveguide.py"))
    d = namespace["wr90_dispersion"]()
    # WR-90: cutoff ~6.56 GHz; at 10 GHz guide wl ~39.7 mm, v_p ~1.32c.
    assert d["cutoff_frequency_ghz"] == pytest.approx(6.557, abs=0.005)
    assert d["guide_wavelength_mm"] == pytest.approx(39.707, abs=0.05)
    assert d["phase_velocity_over_c"] == pytest.approx(1.3245, abs=0.001)
    _assert_narrates_computed("wr90_waveguide.py", namespace)


def test_antenna_feedline_match_example():
    namespace = runpy.run_path(str(_EXAMPLES / "antenna_feedline_match.py"))
    d = namespace["feedline_match"]()
    # 75 ohm on 50 ohm: Gamma 0.2, VSWR 1.5, RL ~14 dB.
    assert d["reflection_coefficient"] == pytest.approx(0.2, rel=1e-9)
    assert d["vswr"] == pytest.approx(1.5, rel=1e-9)
    assert d["return_loss_db"] == pytest.approx(13.979, abs=0.02)
    # The comparison case the docstring quotes but the example does not run: a 52 ohm
    # antenna on the same line, whose VSWR the prose gives as 1.04.
    matched = namespace["voltage_standing_wave_ratio"](
        reflection_coefficient=namespace["reflection_coefficient"](
            load_impedance=Quantity.parse("52 ohm"),
            characteristic_impedance=namespace["LINE_IMPEDANCE"],
        )
    )
    _assert_narrates("antenna_feedline_match.py", matched)


def test_receiver_noise_figure_example():
    namespace = runpy.run_path(str(_EXAMPLES / "receiver_noise_figure.py"))
    d = namespace["receiver_chain"]()
    # LNA (1 dB, 20 dB gain) then mixer (10 dB): ~1.3 dB; reversed ~10 dB.
    assert d["lna_first_nf_db"] == pytest.approx(1.3, abs=0.1)
    assert d["lna_first_noise_temp_k"] == pytest.approx(101.0, abs=2.0)
    assert d["mixer_first_nf_db"] == pytest.approx(10.0, abs=0.1)
    # The LNA's noise factor and the cascade the docstring adds up in words.
    _assert_narrates(
        "receiver_noise_figure.py",
        namespace["LNA_NOISE_FACTOR"],
        namespace["cascade_noise_factor"](
            stage_noise_factors=(namespace["LNA_NOISE_FACTOR"], namespace["MIXER_NOISE_FACTOR"]),
            stage_gains=(namespace["LNA_GAIN"], namespace["MIXER_GAIN"]),
        ),
    )


def test_satellite_dish_antenna_example():
    namespace = runpy.run_path(str(_EXAMPLES / "satellite_dish_antenna.py"))
    d = namespace["dish_design"]()
    # 3 m dish at 10 GHz, 60% eff: ~48 dBi, ~0.7 deg beamwidth; 45 dBi -> ~2.2 m.
    assert d["dish_gain_dbi"] == pytest.approx(47.7, abs=0.3)
    assert d["beamwidth_deg"] == pytest.approx(0.7, abs=0.01)
    assert d["diameter_for_45dbi_m"] == pytest.approx(2.19, abs=0.05)
    # The effective aperture the docstring quotes: the dish's circle at its efficiency.
    diameter = namespace["DISH_DIAMETER"].to("m").magnitude
    _assert_narrates(
        "satellite_dish_antenna.py",
        namespace["EFFICIENCY"] * math.pi * diameter**2 / 4.0,
    )


def test_wifi_channel_capacity_example():
    namespace = runpy.run_path(str(_EXAMPLES / "wifi_channel_capacity.py"))
    d = namespace["link_capacity"]()
    # 20 MHz, SNR 100: ~133 Mbit/s; 100 Mbit/s needs ~15 MHz; 4-level Nyquist -> 80 Mbit/s.
    assert d["shannon_capacity_mbit_s"] == pytest.approx(133.16, abs=0.1)
    assert d["bandwidth_for_100mbit_mhz"] == pytest.approx(15.02, abs=0.05)
    assert d["nyquist_4level_mbit_s"] == pytest.approx(80.0, rel=1e-9)


def test_lens_ar_coating_example_index_thickness_and_tuned():
    namespace = runpy.run_path(str(_EXAMPLES / "lens_ar_coating.py"))
    d = namespace["ar_coating_design"]()
    # Glass 1.52: ideal ~1.23; MgF2 for 550 nm -> ~100 nm; tuned back to 550 nm.
    assert d["ideal_coating_index"] == pytest.approx(1.233, abs=0.005)
    assert d["mgf2_thickness_nm"] == pytest.approx(99.64, abs=0.1)
    assert d["tuned_wavelength_nm"] == pytest.approx(550.0, rel=1e-9)
    _assert_narrates_computed("lens_ar_coating.py", namespace)


def test_xrd_and_grating_example_angles_and_spacing():
    namespace = runpy.run_path(str(_EXAMPLES / "xrd_and_grating.py"))
    d = namespace["diffraction_angles"]()
    # Cu K-alpha off 0.314 nm planes -> ~14.2 deg; spacing recovers; 550 nm grating -> ~19.3 deg.
    assert d["bragg_angle_deg"] == pytest.approx(14.195, abs=0.01)
    assert d["recovered_spacing_nm"] == pytest.approx(0.314, rel=1e-9)
    assert d["grating_angle_deg"] == pytest.approx(19.269, abs=0.01)
    # The groove spacing in micrometres the docstring gives for a 600 line/mm grating.
    _assert_narrates_computed(
        "xrd_and_grating.py",
        namespace,
        namespace["GRATING_GROOVE_SPACING"].to("um").magnitude,
    )


def test_gps_and_accelerator_relativity_example():
    namespace = runpy.run_path(str(_EXAMPLES / "gps_and_accelerator_relativity.py"))
    d = namespace["relativistic_effects"]()
    # Electron at 0.9c: ~0.66 MeV; muon at 0.99c: gamma ~7.09, 2.2 us -> ~15.6 us.
    assert d["electron_kinetic_energy_mev"] == pytest.approx(0.6613, abs=0.002)
    assert d["muon_lorentz_factor"] == pytest.approx(7.089, abs=0.01)
    assert d["muon_dilated_lifetime_us"] == pytest.approx(15.6, abs=0.1)
    # The electron's Lorentz factor and the classical ½mv² estimate the docstring
    # contrasts its energy against — the second was wrong at 0.13 MeV, which is the
    # figure for a slower electron, not this one at 0.9c.
    mass = namespace["ELECTRON_MASS"].to("kg").magnitude
    speed = namespace["ELECTRON_SPEED"].to("m/s").magnitude
    joules_per_mev = 1.602176634e-13
    _assert_narrates_computed(
        "gps_and_accelerator_relativity.py",
        namespace,
        namespace["lorentz_factor"](velocity=namespace["ELECTRON_SPEED"]),
        0.5 * mass * speed**2 / joules_per_mev,
        d["electron_kinetic_energy_mev"],
        d["muon_lorentz_factor"],
    )


def test_photocathode_electron_wavelength_example():
    namespace = runpy.run_path(str(_EXAMPLES / "photocathode_and_electron_wavelength.py"))
    d = namespace["quantum_instruments"]()
    # 2 eV work function: threshold ~484 THz; 1e15 Hz -> 2.14 eV; 1e6 m/s electron -> 0.73 nm.
    assert d["threshold_frequency_thz"] == pytest.approx(483.6, abs=0.5)
    assert d["photoelectron_energy_ev"] == pytest.approx(2.1357, abs=0.001)
    assert d["electron_wavelength_nm"] == pytest.approx(0.7274, abs=0.001)
    _assert_narrates_computed("photocathode_and_electron_wavelength.py", namespace)


def test_microchannel_laminar_flow_example_flow_pressure_radius():
    namespace = runpy.run_path(str(_EXAMPLES / "microchannel_laminar_flow.py"))
    d = namespace["size_microchannel"]()
    # 100 um radius, 50 mm, water, 10 kPa: ~7.9 uL/s; 1 uL/s needs ~1.3 kPa; radius ~60 um.
    assert d["flow_at_10kpa_ul_s"] == pytest.approx(7.85, abs=0.1)
    assert d["pressure_for_1ul_s_kpa"] == pytest.approx(1.27, abs=0.05)
    assert d["radius_for_1ul_s_um"] == pytest.approx(59.7, abs=0.5)


def test_transdermal_patch_diffusion_example_flux_and_lag():
    namespace = runpy.run_path(str(_EXAMPLES / "transdermal_patch_diffusion.py"))
    d = namespace["patch_delivery"]()
    # D=1e-11, 50 um, 200 mol/m^3: J=4e-5 mol/(m^2 s); lag ~250 s.
    assert d["steady_flux_mol_m2_s"] == pytest.approx(4e-5, rel=1e-6)
    assert d["membrane_crossing_time_s"] == pytest.approx(250.0, rel=1e-6)


def test_vacuum_mean_free_path_example_speeds_and_path():
    namespace = runpy.run_path(str(_EXAMPLES / "vacuum_mean_free_path.py"))
    d = namespace["vacuum_regime"]()
    # N2 at 300 K: v_rms ~517, v_mean ~476 m/s; mfp at 0.1 Pa ~68 mm.
    assert d["rms_speed_m_s"] == pytest.approx(516.96, abs=0.5)
    assert d["mean_speed_m_s"] == pytest.approx(476.29, abs=0.5)
    assert d["mean_free_path_mm_at_0p1pa"] == pytest.approx(68.1, abs=0.5)


def test_road_salt_and_osmosis_example_freezing_and_pressure():
    namespace = runpy.run_path(str(_EXAMPLES / "road_salt_and_osmosis.py"))
    d = namespace["salt_water_properties"]()
    # 1 molal NaCl (i=2): ~3.7 K depression; 0.6 mol/L NaCl: ~30 bar osmotic.
    assert d["freezing_point_depression_k"] == pytest.approx(3.72, rel=1e-9)
    assert d["osmotic_pressure_bar"] == pytest.approx(29.7, abs=0.2)
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("road_salt_and_osmosis.py", namespace)


def test_colorimetry_concentration_example_absorbance_and_recovery():
    namespace = runpy.run_path(str(_EXAMPLES / "colorimetry_concentration.py"))
    d = namespace["assay_sample"]()
    # 6000 L/(mol*cm), 1e-4 mol/L, 1 cm: A=0.6, T~25%, c recovers to 1e-4 mol/L.
    assert d["absorbance"] == pytest.approx(0.6, rel=1e-9)
    assert d["transmittance_percent"] == pytest.approx(25.12, abs=0.05)
    assert d["recovered_concentration_mol_l"] == pytest.approx(1e-4, rel=1e-9)


def test_ph_electrode_nernst_example_slope_and_ph():
    namespace = runpy.run_path(str(_EXAMPLES / "ph_electrode_nernst.py"))
    d = namespace["read_ph_electrode"]()
    # 25 C, one electron: ~59.2 mV/decade; -0.1775 V reads pH ~3.
    assert d["nernst_slope_mv_per_decade"] == pytest.approx(59.159, abs=0.05)
    assert d["implied_ph"] == pytest.approx(3.0, abs=0.05)
    # The electrode reading the docstring quotes, in volts.
    _assert_narrates_computed(
        "ph_electrode_nernst.py",
        namespace,
        abs(namespace["MEASURED_POTENTIAL"].to("V").magnitude),
    )


def test_accelerated_life_test_example_factor_and_activation_energy():
    namespace = runpy.run_path(str(_EXAMPLES / "accelerated_life_test.py"))
    d = namespace["accelerated_test"]()
    # 80 kJ/mol, 55 C -> 85 C: ~11.7x acceleration; Ea recovers to 80 kJ/mol.
    assert d["acceleration_factor"] == pytest.approx(11.7, abs=0.2)
    assert d["recovered_activation_energy_kj_mol"] == pytest.approx(80.0, rel=1e-6)
    # The field hours a 1000-hour oven run stands in for, at the computed factor.
    _assert_narrates_computed(
        "accelerated_life_test.py", namespace, 1000.0 * d["acceleration_factor"]
    )


def test_dc_dc_converter_topologies_example_outputs():
    namespace = runpy.run_path(str(_EXAMPLES / "dc_dc_converter_topologies.py"))
    d = namespace["converter_outputs"]()
    # 12 V at D=0.4: buck 4.8 V, boost 20 V, buck-boost 8 V.
    assert d["buck_v"] == pytest.approx(4.8, rel=1e-9)
    assert d["boost_v"] == pytest.approx(20.0, rel=1e-9)
    assert d["buck_boost_v"] == pytest.approx(8.0, rel=1e-9)


def test_transformer_impedance_match_example_ports():
    namespace = runpy.run_path(str(_EXAMPLES / "transformer_impedance_match.py"))
    d = namespace["transformer_ports"]()
    # 10:1, 240 V, 1 A, 8 ohm load: 24 V, 10 A, 800 ohm reflected.
    assert d["secondary_voltage_v"] == pytest.approx(24.0, rel=1e-12)
    assert d["secondary_current_a"] == pytest.approx(10.0, rel=1e-12)
    assert d["reflected_impedance_ohm"] == pytest.approx(800.0, rel=1e-12)


def test_wifi_link_budget_example_received_power_and_range():
    namespace = runpy.run_path(str(_EXAMPLES / "wifi_link_budget.py"))
    d = namespace["link_budget"]()
    # 2.4 GHz, 100 mW, 1.64 gains: ~-55.8 dBm at 100 m; ~2.9 km to a -85 dBm receiver.
    assert d["received_power_dbm_at_100m"] == pytest.approx(-55.8, abs=0.2)
    assert d["max_range_km"] == pytest.approx(2.9, abs=0.1)
    # The wavelength the docstring rounds for 2.4 GHz.
    _assert_narrates("wifi_link_budget.py", namespace["WAVELENGTH"].to("m").magnitude)


def test_led_operating_point_example_thermal_voltage_and_current():
    namespace = runpy.run_path(str(_EXAMPLES / "led_operating_point.py"))
    d = namespace["operating_point"]()
    # 300 K: V_T ~25.9 mV; 1 mA needs ~0.536 V; 0.6 V passes ~12 mA.
    assert d["thermal_voltage_mv"] == pytest.approx(25.852, abs=0.01)
    assert d["forward_voltage_for_1ma_v"] == pytest.approx(0.536, abs=0.001)
    assert d["current_at_0p6v_ma"] == pytest.approx(12.01, abs=0.05)
    _assert_narrates_computed("led_operating_point.py", namespace)


def test_photodiode_photon_budget_example_energy_flux_and_cutoff():
    namespace = runpy.run_path(str(_EXAMPLES / "photodiode_photon_budget.py"))
    d = namespace["photon_budget"]()
    # 500 nm -> 2.48 eV; 1 mW -> ~2.52e15 /s; Si 1.12 eV -> ~1107 nm.
    assert d["green_photon_energy_ev"] == pytest.approx(2.4797, abs=0.001)
    assert d["photon_flux_per_s"] == pytest.approx(2.517e15, rel=1e-3)
    assert d["silicon_cutoff_nm"] == pytest.approx(1107.0, abs=1.0)
    _assert_narrates_computed("photodiode_photon_budget.py", namespace)


def test_coriolis_weather_scale_example_parameter_and_rossby():
    namespace = runpy.run_path(str(_EXAMPLES / "coriolis_weather_scale.py"))
    d = namespace["rotation_matters"]()
    # 45 deg on Earth: f ~1.03e-4 /s; weather Ro ~0.10; sink Ro ~1e6x larger.
    assert d["coriolis_parameter_per_s"] == pytest.approx(1.031e-4, abs=0.005e-4)
    assert d["weather_rossby"] == pytest.approx(0.097, abs=0.005)
    assert d["sink_rossby"] == pytest.approx(1e6 * d["weather_rossby"], rel=1e-9)
    _assert_narrates_computed("coriolis_weather_scale.py", namespace)


def test_gamma_shield_thickness_example_hvl_transmission_and_thickness():
    namespace = runpy.run_path(str(_EXAMPLES / "gamma_shield_thickness.py"))
    d = namespace["size_lead_shield"]()
    # Lead mu 0.0668 /mm: HVL ~10.4 mm, ~3.5% through 50 mm, ~103 mm for 1000-fold.
    assert d["half_value_layer_mm"] == pytest.approx(10.376, abs=0.05)
    assert d["transmission_through_50mm"] == pytest.approx(0.03544, abs=0.0005)
    assert d["thickness_for_1000x_mm"] == pytest.approx(103.41, abs=0.5)


def test_cobalt60_source_decay_example_constant_activity_and_time():
    namespace = runpy.run_path(str(_EXAMPLES / "cobalt60_source_decay.py"))
    d = namespace["source_decay"]()
    # Co-60 5.27 yr: lambda ~0.132/yr, ~26.8 GBq after 10 yr, ~17.5 yr to 10 GBq.
    assert d["decay_constant_per_year"] == pytest.approx(0.1315, abs=0.001)
    assert d["activity_after_10yr_gbq"] == pytest.approx(26.84, abs=0.05)
    assert d["time_to_10pct_yr"] == pytest.approx(17.51, abs=0.05)
    _assert_narrates_computed("cobalt60_source_decay.py", namespace)


def test_piezo_force_sensor_example_charge_voltage_and_force():
    namespace = runpy.run_path(str(_EXAMPLES / "piezo_force_sensor.py"))
    d = namespace["force_sensor"]()
    # PZT-5H, 100 N -> 59.3 nC; 1 MPa over 2 mm -> 39.4 V; force round-trips.
    assert d["charge_nc"] == pytest.approx(59.3, rel=1e-6)
    assert d["open_circuit_voltage_v"] == pytest.approx(39.4, rel=1e-6)
    assert d["recovered_force_n"] == pytest.approx(100.0, rel=1e-9)


def test_hall_sensor_example_voltage_field_and_carrier_density():
    namespace = runpy.run_path(str(_EXAMPLES / "hall_sensor_and_characterization.py"))
    d = namespace["hall_readings"]()
    # 1 mA, 0.1 T, n=1e22 /m^3, 0.5 mm -> ~0.125 mV.
    assert d["hall_voltage_mv"] == pytest.approx(0.1248, abs=0.0005)
    assert d["recovered_field_t"] == pytest.approx(0.1, rel=1e-9)
    assert d["recovered_carrier_density"] == pytest.approx(1e22, rel=1e-9)
    _assert_narrates_computed("hall_sensor_and_characterization.py", namespace)


def test_strain_gauge_load_cell_example_bridge_output_and_stress():
    namespace = runpy.run_path(str(_EXAMPLES / "strain_gauge_load_cell.py"))
    d = namespace["read_load_cell"]()
    # GF 2.0 at 1000 microstrain: quarter 0.5 mV/V, full 2.0 mV/V.
    assert d["quarter_bridge_mv_per_v"] == pytest.approx(0.5, rel=1e-9)
    assert d["full_bridge_mv_per_v"] == pytest.approx(2.0, rel=1e-9)
    assert d["recovered_strain"] == pytest.approx(0.001, rel=1e-9)
    # 200 GPa * 0.001 = 200 MPa.
    assert d["stress_mpa"] == pytest.approx(200.0, rel=1e-9)


def test_centrifuge_clarification_example_velocity_and_time():
    namespace = runpy.run_path(str(_EXAMPLES / "centrifuge_clarification.py"))
    d = namespace["clarify_suspension"]()
    # 1 um, 1050 kg/m^3 particle at 10,000 rpm, 100 mm wall -> ~0.30 mm/s.
    assert d["wall_velocity_mm_s"] == pytest.approx(0.305, abs=0.005)
    # Surface (50 mm) to wall (100 mm) in ~228 s.
    assert d["settling_time_s"] == pytest.approx(227.5, abs=1.0)
    _assert_narrates_computed("centrifuge_clarification.py", namespace)


def test_impeller_euler_head_example_tip_speed_and_vane_penalty():
    namespace = runpy.run_path(str(_EXAMPLES / "impeller_euler_head.py"))
    d = namespace["impeller_head"]()
    # 300 mm impeller at 1450 rpm -> ~22.8 m/s tip speed.
    assert d["tip_speed_m_s"] == pytest.approx(22.78, abs=0.05)
    # Backward-curved 25 deg vane ~38 m; radial 90 deg vane ~53 m (more head, less stable).
    assert d["backward_vane_head_m"] == pytest.approx(37.96, abs=0.1)
    assert d["radial_vane_head_m"] == pytest.approx(52.9, abs=0.1)
    assert d["radial_vane_head_m"] > d["backward_vane_head_m"]
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("impeller_euler_head.py", namespace)


def test_aluminium_extrusion_press_example_ratio_pressure_force():
    namespace = runpy.run_path(str(_EXAMPLES / "aluminium_extrusion_press.py"))
    e = namespace["extrusion_press"]()
    # 200 mm -> 32 mm round: ratio (200/32)^2 ~ 39.
    assert e["ratio"] == pytest.approx(39.06, abs=0.05)
    # Ideal ram pressure Y*ln R ~ 183 MPa; the 55% efficiency raises it to ~333 MPa.
    assert e["ideal_pressure_mpa"] == pytest.approx(183.3, abs=0.5)
    assert e["real_pressure_mpa"] == pytest.approx(333.2, abs=0.5)
    assert e["real_pressure_mpa"] > e["ideal_pressure_mpa"]
    # Ram force over the big billet is enormous, ~10,500 kN.
    assert e["ram_force_kn"] == pytest.approx(10467.7, abs=5.0)
    _assert_narrates_computed("aluminium_extrusion_press.py", namespace)


def test_rolling_pass_schedule_example_bite_limit_and_force():
    namespace = runpy.run_path(str(_EXAMPLES / "rolling_pass_schedule.py"))
    p = namespace["rolling_pass"]()
    # Bite limit mu^2*R = 0.09*250 = 22.5 mm.
    assert p["max_draft_mm"] == pytest.approx(22.5, rel=1e-9)
    # A 5 mm pass: 35.4 mm contact, ~1414 kN force.
    assert p["contact_length_mm"] == pytest.approx(35.36, abs=0.05)
    assert p["force_kn"] == pytest.approx(1414.2, abs=1.0)
    # 5 mm fits the bite limit; a greedy 30 mm does not.
    assert p["wanted_feasible"] is True
    assert p["greedy_feasible"] is False
    _assert_narrates_computed("rolling_pass_schedule.py", namespace)


def test_forging_press_sizing_example_friction_hill_dominates():
    namespace = runpy.run_path(str(_EXAMPLES / "forging_press_sizing.py"))
    p = namespace["press_sizing"]()
    # 40 -> 25 mm is a 0.47 true strain; Hollomon flow stress ~508 MPa.
    assert p["true_strain"] == pytest.approx(0.470, abs=0.005)
    assert p["flow_stress_mpa"] == pytest.approx(508.2, abs=0.5)
    # The friction hill raises the load ~27% above the frictionless sigma*A.
    assert p["frictionless_kn"] == pytest.approx(3991.2, abs=1.0)
    assert p["load_kn"] == pytest.approx(5055.5, abs=1.0)
    assert p["load_kn"] > p["frictionless_kn"]
    # The friction-hill multiplier the docstring quotes is the ratio of the two loads.
    _assert_narrates(
        "forging_press_sizing.py",
        p["load_kn"] / p["frictionless_kn"],
        p["frictionless_kn"],
        p["load_kn"],
        p["true_strain"],
    )


def test_injection_molding_machine_pick_example_clamp_and_cooling():
    namespace = runpy.run_path(str(_EXAMPLES / "injection_molding_machine_pick.py"))
    m = namespace["mould_process"]()
    # 120 cm^2 at 45 MPa -> 540 kN (~55 tonnes).
    assert m["clamp_force_kn"] == pytest.approx(540.0, rel=1e-6)
    assert m["clamp_force_tonnes"] == pytest.approx(55.06, abs=0.1)
    # A 980 kN machine holds up to ~218 cm^2 at 45 MPa.
    assert m["max_area_cm2"] == pytest.approx(217.78, abs=0.5)
    # Cooling scales with wall^2: a 3.5 mm wall takes (3.5/2.5)^2 = 1.96x the 2.5 mm time.
    assert m["cooling_3p5mm_s"] / m["cooling_2p5mm_s"] == pytest.approx((3.5 / 2.5) ** 2, rel=1e-6)
    assert m["cooling_3p5mm_s"] > m["cooling_2p5mm_s"]


def test_casting_riser_sizing_example_riser_outlasts_the_casting():
    namespace = runpy.run_path(str(_EXAMPLES / "casting_riser_sizing.py"))
    s = namespace["riser_sizing"]()
    # 200x150x40 mm plate: V/A = 1200/880 = 1.36 cm.
    assert s["casting_modulus_cm"] == pytest.approx(1200.0 / 880.0, rel=1e-6)
    # Chvorinov t = 2 * 1.36^2 ~ 3.72 min.
    assert s["freeze_time_min"] == pytest.approx(2.0 * (1200.0 / 880.0) ** 2, rel=1e-6)
    # The riser modulus target is 1.2x the casting's, so it freezes last.
    assert s["riser_modulus_cm"] == pytest.approx(1.2 * s["casting_modulus_cm"], rel=1e-9)
    assert s["riser_modulus_cm"] > s["casting_modulus_cm"]
    _assert_narrates_computed("casting_riser_sizing.py", namespace)


def test_turning_speed_and_tool_life_example_trades_speed_for_life():
    namespace = runpy.run_path(str(_EXAMPLES / "turning_speed_and_tool_life.py"))
    t = namespace["turning_tradeoff"]()
    # 157 m/min -> ~1000 rpm, ~63 cm3/min, ~42 min life.
    assert t["slow_rpm"] == pytest.approx(1000.0, abs=2.0)
    assert t["slow_mrr"] == pytest.approx(62.8, abs=0.5)
    assert t["slow_life"] == pytest.approx(42.1, abs=0.5)
    # 250 m/min removes ~60% more metal but the tool lasts far less.
    assert t["fast_mrr"] == pytest.approx(100.0, abs=0.5)
    assert t["fast_mrr"] > t["slow_mrr"]
    assert t["fast_life"] < t["slow_life"]
    assert t["slow_life"] / t["fast_life"] > 6.0


def test_weld_heat_input_window_example_travel_speed_band():
    namespace = runpy.run_path(str(_EXAMPLES / "weld_heat_input_window.py"))
    w = namespace["heat_input_window"]()
    # 5 kW arc at 80% efficiency, 4 mm/s -> 1.0 kJ/mm.
    assert w["nominal_heat_input_kj_mm"] == pytest.approx(1.0, rel=1e-9)
    # The 0.8-1.5 kJ/mm window maps to a 2.67-5.0 mm/s travel band.
    assert w["slowest_speed_mm_s"] == pytest.approx(2.667, abs=0.01)
    assert w["fastest_speed_mm_s"] == pytest.approx(5.0, rel=1e-9)
    assert w["fastest_speed_mm_s"] > w["slowest_speed_mm_s"]


def test_stopping_sight_distance_grade_example_downgrade_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "stopping_sight_distance_grade.py"))
    s = namespace["sight_distance_by_grade"]()
    # 110 km/h AASHTO: ~214 m level, ~232 m on a 4% downgrade.
    assert s["level_m"] == pytest.approx(213.7, abs=1.0)
    assert s["downgrade_m"] == pytest.approx(231.6, abs=1.0)
    # The downgrade always needs more sight distance than the level case.
    assert s["extra_m"] > 0
    assert s["downgrade_m"] > s["level_m"]


def test_hydraulic_motor_drive_example_sizes_from_displacement():
    namespace = runpy.run_path(str(_EXAMPLES / "hydraulic_motor_drive.py"))
    d = namespace["size_hydraulic_drive"]()
    # 50 cc/rev at 1500 rpm, 95% volumetric -> ~71 L/min.
    assert d["flow_lpm"] == pytest.approx(71.25, abs=0.1)
    # 200 bar across 50 cc/rev, 90% mechanical -> ~143 N*m.
    assert d["torque_nm"] == pytest.approx(143.2, abs=0.5)
    # The motor runs a little under the 1500 rpm pump because both leak.
    assert d["motor_rpm"] == pytest.approx(1353.75, abs=1.0)
    assert d["motor_rpm"] < 1500.0


def test_cooling_tower_approach_example_rates_by_approach():
    namespace = runpy.run_path(str(_EXAMPLES / "cooling_tower_approach.py"))
    p = namespace["tower_performance"]()
    # 37 C -> 30 C is a 7 K range; 30 C water vs 25 C wet-bulb is a 5 K approach.
    assert p["range_k"] == pytest.approx(7.0, rel=1e-9)
    assert p["approach_k"] == pytest.approx(5.0, rel=1e-9)
    # Effectiveness 7/12 ~ 0.58; a tighter 2 K approach lifts it well above.
    assert p["effectiveness"] == pytest.approx(7.0 / 12.0, rel=1e-9)
    assert p["tight_effectiveness"] == pytest.approx(7.0 / 9.0, rel=1e-9)
    assert p["tight_effectiveness"] > p["effectiveness"]


def test_carnot_ceiling_engine_grade_example_ranks_by_second_law():
    namespace = runpy.run_path(str(_EXAMPLES / "carnot_ceiling_engine_grade.py"))
    g = namespace["grade_engines"]()
    # Carnot ceiling between 1400 C and 15 C is ~83%.
    assert g["carnot_ceiling"] == pytest.approx(0.828, abs=0.005)
    # Both plants sit under the ceiling; the combined cycle grades far higher on the same duty.
    assert g["simple_second_law"] == pytest.approx(0.459, abs=0.005)
    assert g["combined_second_law"] == pytest.approx(0.725, abs=0.005)
    assert g["combined_second_law"] > g["simple_second_law"]
    assert g["combined_second_law"] < 1.0
    _assert_narrates_computed("carnot_ceiling_engine_grade.py", namespace)


def test_micro_hydro_sizing_example_penstock_loss_costs_power():
    namespace = runpy.run_path(str(_EXAMPLES / "micro_hydro_sizing.py"))
    s = namespace["hydro_sizing"]()
    # Net head strips the 4 m penstock loss off the 40 m gross drop.
    assert s["net_head_m"] == pytest.approx(36.0, rel=1e-9)
    # Gross-head power overstates the plant; the net-head number is the honest one.
    assert s["gross_power_kw"] == pytest.approx(16.48, abs=0.05)
    assert s["net_power_kw"] == pytest.approx(14.83, abs=0.05)
    assert s["net_power_kw"] < s["gross_power_kw"]
    # A 12 kW target at the net head needs ~49 L/s, under the 60 L/s the stream carries.
    assert s["flow_for_target_lps"] == pytest.approx(48.6, abs=0.5)
    assert s["flow_for_target_lps"] < 60.0
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("micro_hydro_sizing.py", namespace)


def test_solar_collector_stagnation_example_hot_fluid_bleeds_efficiency():
    namespace = runpy.run_path(str(_EXAMPLES / "solar_collector_stagnation.py"))
    p = namespace["collector_operating_points"]()
    # A near-ambient fluid keeps the collector near its optical ceiling (~0.77);
    # a hot afternoon fluid (45 C rise) bleeds it to ~0.58.
    assert p["morning_efficiency"] == pytest.approx(0.772, abs=0.01)
    assert p["afternoon_efficiency"] < p["morning_efficiency"]
    assert p["afternoon_efficiency"] == pytest.approx(0.584, abs=0.01)
    # The morning efficiency as a fraction of the optical ceiling η₀.
    _assert_narrates(
        "solar_collector_stagnation.py",
        p["morning_efficiency"] / namespace["OPTICAL_EFFICIENCY"],
        p["morning_efficiency"],
        p["afternoon_efficiency"],
    )
    # No-flow stagnation on a 35 C day at full sun climbs to ~181 C.
    assert p["stagnation_c"] == pytest.approx(180.8, abs=1.0)
    assert p["stagnation_c"] > 150.0


def test_off_grid_cabin_solar_battery_example_sizes_both():
    namespace = runpy.run_path(str(_EXAMPLES / "off_grid_cabin_solar_battery.py"))
    s = namespace["off_grid_sizing"]()
    # 6 kWh/day at 4.5 sun hours, 0.78 derate -> ~1709 W array.
    assert s["array_watts"] == pytest.approx(1709.0, abs=5.0)
    # 250 W average over 2 days at 48 V, 50% DoD, 90% -> ~556 Ah.
    assert s["bank_amp_hours"] == pytest.approx(555.6, abs=2.0)


def test_post_tensioned_beam_balancing_example_uniform_stress_at_balance():
    namespace = runpy.run_path(str(_EXAMPLES / "post_tensioned_beam_balancing.py"))
    b = namespace["beam_balancing"]()
    assert b["balanced_load_kn_m"] == pytest.approx(25.0, rel=1e-6)
    # Under the balanced load the bottom fibre is uniform -P/A = -10 MPa (no bending).
    assert b["stress_at_balance_mpa"] == pytest.approx(-10.0, rel=1e-6)
    assert b["cracking_moment_kn_m"] == pytest.approx(720.0, rel=1e-3)


def test_timber_header_shear_governs_example_shear_beats_bending():
    namespace = runpy.run_path(str(_EXAMPLES / "timber_header_shear_governs.py"))
    card = namespace["header_scorecard"]()
    names = {e.name: e for e in card.entries}
    # Bending has room; the short span is governed (and failed) by shear.
    assert names["header bending"].status is CheckStatus.PASS
    assert names["header shear"].status is CheckStatus.FAIL
    # The bearing check clears with the C_b bonus.
    assert namespace["bearing_margin"]() > 1.5
    # The same C_b bonus, quoted in this docstring too.
    from anvilate.analysis import nds_bearing_area_factor as _bearing_factor

    length = Quantity.parse("2 in")
    _assert_narrates(
        "timber_header_shear_governs.py",
        length.to("in").magnitude * (_bearing_factor(bearing_length=length) - 1.0),
    )


def test_pyrometer_color_temperature_example_peak_shifts_and_inverts():
    namespace = runpy.run_path(str(_EXAMPLES / "pyrometer_color_temperature.py"))
    g = namespace["glow_colors"]()
    # The peak wavelength shortens as temperature rises.
    assert g["peak_nm_800K"] > g["peak_nm_1500K"] > g["peak_nm_5800K"]
    assert g["peak_nm_5800K"] == pytest.approx(500, abs=2)
    # The pyrometer inverts a 500 nm peak back to ~5800 K.
    assert g["inferred_T_from_500nm"] == pytest.approx(5796, abs=5)


def test_steam_line_expansion_loop_example_sizes_the_leg():
    namespace = runpy.run_path(str(_EXAMPLES / "steam_line_expansion_loop.py"))
    s = namespace["loop_sizing"]()
    # 60 m of steel over +280 K grows ~200 mm, needing an ~11-12 m loop leg.
    assert s["growth_mm"] == pytest.approx(201.6, abs=1.0)
    assert s["leg_length_m"] == pytest.approx(11.6, abs=0.5)


def test_cooling_coil_bypass_factor_example_deep_vs_shallow():
    namespace = runpy.run_path(str(_EXAMPLES / "cooling_coil_bypass_factor.py"))
    c = namespace["coil_factors"]()
    # The deep coil has a low bypass factor; the shallow one a much higher one.
    assert c["deep_bf"] == pytest.approx(0.09375, abs=0.001)
    assert c["shallow_bf"] == pytest.approx(0.375, abs=0.001)
    assert c["shallow_bf"] > c["deep_bf"]
    _assert_narrates_computed("cooling_coil_bypass_factor.py", namespace)


def test_evaporative_cooler_climate_example_dry_beats_humid():
    namespace = runpy.run_path(str(_EXAMPLES / "evaporative_cooler_climate.py"))
    c = namespace["cooler_climates"]()
    # Same effectiveness both climates, but the dry desert gets far more cooling.
    assert c["desert_effectiveness"] == pytest.approx(0.85, rel=1e-9)
    assert c["humid_effectiveness"] == pytest.approx(0.85, rel=1e-9)
    assert c["desert_leaving_c"] == pytest.approx(23.0, abs=0.1)
    assert c["humid_leaving_c"] > c["desert_leaving_c"]


def test_ahu_mixed_air_example():
    namespace = runpy.run_path(str(_EXAMPLES / "ahu_mixed_air.py"))
    m = namespace["mixed_air"]()
    # The mix is mass-weighted toward the larger return stream.
    assert m["mixed_temperature_c"] == pytest.approx(26.75, rel=1e-6)
    assert m["mixed_humidity_ratio"] == pytest.approx(0.012, rel=1e-6)
    _assert_narrates_computed("ahu_mixed_air.py", namespace)


def test_cooling_coil_sensible_latent_split_example_typical_shr():
    namespace = runpy.run_path(str(_EXAMPLES / "cooling_coil_sensible_latent_split.py"))
    c = namespace["coil_load_split"]()
    assert c["sensible_kw"] > c["latent_kw"]  # a comfort-cooling job is sensible-heavy
    assert c["shr"] == pytest.approx(0.72, abs=0.02)
    # The SHR is the sensible fraction of the total.
    assert c["shr"] == pytest.approx(
        c["sensible_kw"] / (c["sensible_kw"] + c["latent_kw"]), rel=1e-9
    )


def test_home_heating_degree_days_example_heat_pump_cuts_energy():
    namespace = runpy.run_path(str(_EXAMPLES / "home_heating_degree_days.py"))
    s = namespace["seasonal_heating"]()
    assert s["furnace_kwh"] == pytest.approx(20000.0, rel=1e-6)
    # The COP-3 heat pump delivers the same heat for a third of the furnace's fuel.
    assert s["heat_pump_kwh"] == pytest.approx(6000.0, rel=1e-6)
    assert s["furnace_kwh"] / s["heat_pump_kwh"] == pytest.approx(3.0 / 0.9, rel=1e-6)
    _assert_narrates_computed("home_heating_degree_days.py", namespace)


def test_quenched_billet_transient_example_biot_and_fourier():
    namespace = runpy.run_path(str(_EXAMPLES / "quenched_billet_transient.py"))
    q = namespace["quench_regime"]()
    # Bi = 0.25 (above the 0.1 lumped limit) and Fo = 1.25 (past the 0.2 one-term mark).
    assert q["biot"] == pytest.approx(0.25, abs=0.01)
    assert q["biot"] > 0.1
    assert q["fourier"] == pytest.approx(1.25, abs=0.02)
    assert q["fourier"] > 0.2
    _assert_narrates_computed("quenched_billet_transient.py", namespace)


def test_heated_panel_convection_regime_example_height_flips_regime():
    namespace = runpy.run_path(str(_EXAMPLES / "heated_panel_convection_regime.py"))
    r = namespace["panel_regimes"]()
    # The short panel is laminar (Ra < 1e9); the tall one is turbulent (Ra > 1e9).
    assert r["rayleigh_0p3m"] < 1e9
    assert r["rayleigh_2m"] > 1e9


def test_radiant_barrier_shield_example_low_emissivity_cuts_exchange():
    namespace = runpy.run_path(str(_EXAMPLES / "radiant_barrier_shield.py"))
    c = namespace["barrier_comparison"]()
    # The bare steel wall exchanges ~14.5 kW; the low-e barrier cuts it past 10x.
    assert c["bare_steel_w"] == pytest.approx(14516, rel=0.02)
    assert c["bare_steel_w"] / c["radiant_barrier_w"] > 10


def test_insulated_steam_pipe_heat_loss_example_lagging_cuts_loss():
    namespace = runpy.run_path(str(_EXAMPLES / "insulated_steam_pipe_heat_loss.py"))
    p = namespace["pipe_heat_loss"]()
    # Bare pipe sheds ~408 W/m; 50 mm lagging drops it near 45 W/m (~89% less).
    assert p["bare_w_per_m"] == pytest.approx(408.0, abs=5.0)
    assert p["insulated_w_per_m"] == pytest.approx(45.0, abs=2.0)
    assert p["reduction_percent"] > 85.0
    # The pipe radius (50 mm) is far above the 4 mm critical radius.
    assert p["critical_radius_mm"] == pytest.approx(4.0, abs=0.1)


def test_motor_feeder_scorecard_example_long_run_fails_on_drop():
    namespace = runpy.run_path(str(_EXAMPLES / "motor_feeder_scorecard.py"))
    r = namespace["feeder_scorecards"]()
    assert r["short_status"] == "pass"
    assert r["long_status"] == "fail"
    assert r["long_failures"] == "voltage drop"


def test_rc_antialiasing_filter_example_cutoff_and_settling():
    namespace = runpy.run_path(str(_EXAMPLES / "rc_antialiasing_filter.py"))
    r = namespace["rc_filter"]()
    # 10 kohm * 100 nF -> 1 ms tau, ~159 Hz cutoff, ~5 ms settling.
    assert r["time_constant_ms"] == pytest.approx(1.0, rel=1e-6)
    assert r["cutoff_hz"] == pytest.approx(159.2, abs=0.5)
    assert r["settling_ms"] == pytest.approx(5.0, rel=1e-6)


def test_dc_link_capacitor_energy_example_stores_hundreds_of_joules():
    namespace = runpy.run_path(str(_EXAMPLES / "dc_link_capacitor_energy.py"))
    d = namespace["dc_link_design"]()
    # 1500 uF at 650 V stores ~317 J.
    assert d["stored_energy_j"] == pytest.approx(317.0, abs=2.0)
    # The LC filter (2 mH, 1500 uF) rings near 92 Hz.
    assert d["resonant_frequency_hz"] == pytest.approx(92.0, abs=1.0)


def test_battery_round_trip_losses_example():
    namespace = runpy.run_path(str(_EXAMPLES / "battery_round_trip_losses.py"))
    d = namespace["delivered_energy"]()
    # Lithium returns nearly all the surplus; lead-acid loses far more.
    assert d["lithium_kwh"] == pytest.approx(11.28, abs=0.05)
    assert d["lead_acid_kwh"] == pytest.approx(9.6, abs=0.05)
    assert d["lithium_kwh"] > d["lead_acid_kwh"]
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("battery_round_trip_losses.py", namespace)


def test_ups_battery_bank_sizing_example_shallower_dod_shortens_runtime():
    namespace = runpy.run_path(str(_EXAMPLES / "ups_battery_bank_sizing.py"))
    b = namespace["bank_sizing"]()
    # 3 kW over 2 h at 48 V, 50% DoD, 90% eff -> ~278 Ah.
    assert b["capacity_ah"] == pytest.approx(277.8, abs=1.0)
    # Cycling the same bank to only 40% DoD gives 2 h * 0.4/0.5 = 1.6 h.
    assert b["shallow_runtime_h"] == pytest.approx(1.6, abs=0.05)


def test_busbar_skin_effect_example_depth_falls_with_frequency():
    namespace = runpy.run_path(str(_EXAMPLES / "busbar_skin_effect.py"))
    d = namespace["copper_skin_depths"]()
    # Skin depth shrinks steeply with frequency.
    assert d["depth_mm_60hz"] > d["depth_mm_10khz"] > d["depth_mm_1mhz"]
    assert d["depth_mm_60hz"] == pytest.approx(8.42, abs=0.05)
    assert d["depth_mm_1mhz"] == pytest.approx(0.065, abs=0.002)
    _assert_narrates_computed("busbar_skin_effect.py", namespace)


def test_ground_electrode_sizing_example_soil_dominates():
    namespace = runpy.run_path(str(_EXAMPLES / "ground_electrode_sizing.py"))
    g = namespace["grounding_study"]()
    # The 10x-more-resistive sand gives a 10x-worse rod.
    assert g["sand_ohm"] == pytest.approx(10 * g["loam_ohm"], rel=1e-6)
    # Four interfering rods land above the ideal one-quarter.
    assert g["sand_four_rods_ohm"] > g["sand_ideal_quarter_ohm"]


def test_transformer_fault_current_rating_example_stiffer_is_harder():
    namespace = runpy.run_path(str(_EXAMPLES / "transformer_fault_current_rating.py"))
    s = namespace["fault_study"]()
    assert s["full_load_a"] == pytest.approx(1202.8, abs=1.0)
    assert s["fault_5p75_a"] == pytest.approx(20918.0, abs=50.0)
    # A stiffer (lower-impedance) transformer delivers a harder fault.
    assert s["fault_4p0_a"] > s["fault_5p75_a"]


def test_tank_floor_corrosion_life_example_methods_agree():
    namespace = runpy.run_path(str(_EXAMPLES / "tank_floor_corrosion_life.py"))
    a = namespace["floor_assessment"]()
    # The two independent methods land within ~10% of each other.
    assert a["coupon_rate_mm_yr"] == pytest.approx(a["probe_rate_mm_yr"], rel=0.1)
    # 8 mm now, 3 mm retirement, ~0.2 mm/yr -> ~25 years left.
    assert a["remaining_life_yr"] == pytest.approx(24.6, abs=1.0)


def test_welding_shop_ventilation_example_dilution_dwarfs_comfort():
    namespace = runpy.run_path(str(_EXAMPLES / "welding_shop_ventilation.py"))
    s = namespace["shop_ventilation"]()
    # ASHRAE comfort air is modest; fume dilution needs orders of magnitude more.
    assert s["comfort_cfm"] == pytest.approx(400.0, abs=1.0)
    assert s["dilution_cfm"] > 50 * s["comfort_cfm"]
    assert s["dilution_ach"] > 50.0


def test_lab_ventilation_air_changes_example():
    namespace = runpy.run_path(str(_EXAMPLES / "lab_ventilation_air_changes.py"))
    f = namespace["lab_airflow"]()
    # 8 ACH on a 180 m3 room is 0.40 m3/s; the office rate is a quarter of it.
    assert f["lab_flow_m3s"] == pytest.approx(0.40, abs=0.005)
    assert f["office_flow_m3s"] == pytest.approx(0.10, abs=0.005)
    assert f["recovered_ach"] == pytest.approx(8.0, rel=1e-6)
    # The flow in m³/h the docstring works in before converting to m³/s.
    _assert_narrates(
        "lab_ventilation_air_changes.py",
        f["lab_flow_m3s"] * 3600.0,
        f["lab_flow_m3s"],
        f["office_flow_m3s"],
    )


def test_office_ventilation_scorecard_example_lab_fails_on_air_changes():
    namespace = runpy.run_path(str(_EXAMPLES / "office_ventilation_scorecard.py"))
    r = namespace["zone_scorecards"]()
    # The office minimum passes; the lab-grade 6 ACH minimum fails on air changes only.
    assert r["office_status"] == "pass"
    assert r["lab_status"] == "fail"
    assert r["lab_fails"] == "air changes per hour"


def test_lighting_energy_tradeoff_example_middle_count_clears_both():
    namespace = runpy.run_path(str(_EXAMPLES / "lighting_energy_tradeoff.py"))
    r = namespace["layout_scorecards"]()
    # Too few fixtures is too dim; too many blows the energy cap; 20 passes both.
    assert r["count_14"] == "fail"
    assert r["count_14_fails"] == "task illuminance"
    assert r["count_20"] == "pass"
    assert r["count_28"] == "fail"
    assert r["count_28_fails"] == "lighting power density"


def test_worker_noise_dose_scorecard_example_niosh_is_stricter():
    namespace = runpy.run_path(str(_EXAMPLES / "worker_noise_dose_scorecard.py"))
    r = namespace["exposure_scorecards"]()
    # The ~94 dBA combined level over 6 h fails both standards.
    assert r["osha_status"] == "fail"
    assert r["niosh_status"] == "fail"
    assert r["osha_dose_percent"] > 100.0
    # NIOSH's tighter criterion and exchange rate multiply the dose well past OSHA's.
    assert r["niosh_dose_percent"] > r["osha_dose_percent"]


def test_office_lighting_cavity_ratio_example_tall_room_needs_more():
    namespace = runpy.run_path(str(_EXAMPLES / "office_lighting_cavity_ratio.py"))
    f = namespace["fixture_counts"]()
    # The tall cavity doubles the RCR and needs more fixtures for the same target.
    assert f["low_rcr"] == pytest.approx(1.75, abs=0.01)
    assert f["tall_rcr"] == pytest.approx(3.5, abs=0.01)
    assert f["tall_fixtures"] > f["low_fixtures"]
    _assert_narrates_computed("office_lighting_cavity_ratio.py", namespace)


def test_office_lighting_layout_example_installed_grid_clears_target():
    namespace = runpy.run_path(str(_EXAMPLES / "office_lighting_layout.py"))
    r = namespace["lighting_layout"]()
    # The lumen-method inverse asks for ~19; the 5x4 grid of 20 clears 400 lux with margin.
    assert r["required_count"] == pytest.approx(19.0, abs=0.5)
    assert r["installed_count"] == 20
    assert r["achieved_lux"] > 400.0
    # High-bay point source: brightest directly below, dimmer offset to the side.
    assert r["highbay_below_lux"] == pytest.approx(555.6, abs=1.0)
    assert r["highbay_offset_lux"] < r["highbay_below_lux"]


def test_motor_feeder_voltage_drop_example_bigger_conductor_passes():
    namespace = runpy.run_path(str(_EXAMPLES / "motor_feeder_voltage_drop.py"))
    f = namespace["feeder_check"]()
    assert f["current_a"] == pytest.approx(51, abs=1)
    # The small conductor exceeds the 3% drop limit; the large one stays within it.
    assert f["small_drop_percent"] > 3.0
    assert f["large_drop_percent"] < 3.0
    assert f["small_drop_percent"] > f["large_drop_percent"]


def test_column_load_combinations_example_lrfd_exceeds_asd():
    namespace = runpy.run_path(str(_EXAMPLES / "column_load_combinations.py"))
    d = namespace["column_demands"]()
    # LRFD strength-level demand governs higher than the ASD service-level one.
    assert d["lrfd_kn"] == pytest.approx(677, abs=1)
    assert d["asd_kn"] == pytest.approx(535, abs=1)
    assert d["lrfd_kn"] > d["asd_kn"]


def test_roof_step_snow_drift_example_drift_dwarfs_balanced():
    namespace = runpy.run_path(str(_EXAMPLES / "roof_step_snow_drift.py"))
    d = namespace["drift_surcharge"]()
    assert d["balanced_kpa"] == pytest.approx(0.84, abs=0.01)
    assert d["drift_height_m"] == pytest.approx(1.16, abs=0.02)
    # The peak drift surcharge is several times the balanced snow load.
    assert d["drift_surcharge_kpa"] > 3 * d["balanced_kpa"]
    # The three constants of the ASCE drift-height fit the docstring writes out,
    # recovered from the function itself: hd = A·lu^(1/3)·(pg + C)^(1/4) − B is linear
    # in lu^(1/3) at fixed pg, so two fetches give a slope and an intercept, and two
    # ground loads give two slopes whose ratio fixes C.
    from anvilate.analysis import leeward_snow_drift_height

    def _height(fetch: float, ground: float) -> float:
        return (
            leeward_snow_drift_height(
                upwind_fetch=Quantity(magnitude=fetch, unit="m"),
                ground_snow_load=Quantity(magnitude=ground, unit="kPa"),
            )
            .to("m")
            .magnitude
        )

    def _slope_and_intercept(ground: float) -> tuple[float, float]:
        one, eight = _height(1.0, ground), _height(8.0, ground)
        slope = (eight - one) / (8.0 ** (1.0 / 3.0) - 1.0)
        return slope, one - slope

    slope_low, intercept = _slope_and_intercept(1.0)
    slope_high, _ = _slope_and_intercept(3.0)
    offset = (3.0 - 1.0 * (slope_high / slope_low) ** 4) / ((slope_high / slope_low) ** 4 - 1.0)
    _assert_narrates(
        "roof_step_snow_drift.py",
        slope_low / (1.0 + offset) ** 0.25,
        -intercept,
        offset,
        d["balanced_kpa"],
    )


def test_cold_storage_roof_snow_example_freezer_carries_more():
    namespace = runpy.run_path(str(_EXAMPLES / "cold_storage_roof_snow.py"))
    r = namespace["roof_snow_loads"]()
    # The freezer roof (Ct>1) carries more snow than the heated one...
    assert r["freezer_flat_kpa"] == pytest.approx(1.82, abs=0.01)
    assert r["heated_flat_kpa"] == pytest.approx(1.40, abs=0.01)
    assert r["freezer_flat_kpa"] > r["heated_flat_kpa"]
    # ...and the pitch sheds part of the freezer load back off.
    assert r["freezer_sloped_kpa"] < r["freezer_flat_kpa"]
    _assert_narrates_computed("cold_storage_roof_snow.py", namespace)


def test_floor_beam_vibration_governs_capstone():
    namespace = runpy.run_path(str(_EXAMPLES / "floor_beam_vibration_governs.py"))
    card = namespace["screen_floor_beam"]()
    by_name = {e.name: e for e in card.entries}
    # Strength and deflection are comfortable...
    assert by_name["bending strength"].passed
    assert by_name["live-load deflection (L/360)"].passed
    assert "safety factor 4.26" in by_name["bending strength"].detail
    # ...but the long, light span fails the walking-vibration check, which governs.
    vibration = by_name["walking vibration (DG11)"]
    assert vibration.status is CheckStatus.FAIL
    assert "safety factor 0.47" in vibration.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("floor_beam_vibration_governs.py", namespace)


def test_office_floor_vibration_example_springy_bay_fails():
    namespace = runpy.run_path(str(_EXAMPLES / "office_floor_vibration.py"))
    r = namespace["floor_ratios"]()
    # The springy bay exceeds the 0.5% g office comfort limit; the stiff bay clears it.
    assert r["springy_ratio"] > 0.005
    assert r["stiff_ratio"] < 0.005
    assert r["springy_ratio"] > r["stiff_ratio"]
    # The 0.35 in the Design Guide 11 exponent, recovered from the ratio of the same
    # floor evaluated at two frequencies — the constant the docstring writes out.
    from anvilate.analysis import floor_vibration_peak_acceleration_ratio

    common = {
        "effective_panel_weight": Quantity.parse("400 kN"),
        "damping_ratio": 0.03,
        "constant_force": namespace["OFFICE_WALKING_FORCE"],
    }
    low, high = 4.0, 6.0
    ratios = [
        floor_vibration_peak_acceleration_ratio(
            fundamental_frequency=Quantity(magnitude=frequency, unit="Hz"), **common
        )
        for frequency in (low, high)
    ]
    _assert_narrates(
        "office_floor_vibration.py",
        math.log(ratios[0] / ratios[1]) / (high - low),
    )


def test_spread_footing_sizing_example_overburden_grows_the_footing():
    namespace = runpy.run_path(str(_EXAMPLES / "spread_footing_sizing.py"))
    f = namespace["footing_area"]()
    assert f["allowable_kpa"] == pytest.approx(200.0, rel=1e-9)
    # The net-pressure footing (accounting for overburden) is bigger than the gross one.
    assert f["gross_area_m2"] == pytest.approx(4.0, rel=1e-9)
    assert f["net_area_m2"] == pytest.approx(4.571, abs=0.01)
    assert f["net_area_m2"] > f["gross_area_m2"]
    # The two square footings those areas imply, in metres a side.
    _assert_narrates(
        "spread_footing_sizing.py",
        math.sqrt(f["gross_area_m2"]),
        math.sqrt(f["net_area_m2"]),
        f["gross_area_m2"],
        f["net_area_m2"],
    )


def test_building_column_load_path_capstone_reduction_decides():
    namespace = runpy.run_path(str(_EXAMPLES / "building_column_load_path.py"))
    card = namespace["screen_column"]()
    by_name = {e.name: e for e in card.entries}
    # With the code-permitted live-load reduction the column passes...
    reduced = by_name["column with code live-load reduction"]
    assert reduced.passed
    assert "safety factor 1.19" in reduced.detail
    # ...but designed for the full unreduced live load it fails — the reduction decides.
    unreduced = by_name["column without the reduction"]
    assert unreduced.status is CheckStatus.FAIL
    assert "safety factor 0.90" in unreduced.detail

    # The three loads the docstring's argument is made of: the reduced demand, the
    # capacity it clears, and the unreduced demand that does not.
    capacity = namespace["_design_strength_kn"]()
    _assert_narrates(
        "building_column_load_path.py",
        capacity,
        capacity / reduced.safety_factor,
        capacity / unreduced.safety_factor,
        reduced.safety_factor,
    )


def test_flat_roof_rain_vs_snow_example_rain_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "flat_roof_rain_vs_snow.py"))
    r = namespace["roof_loads"]()
    # The blocked-drain rain load narrowly governs over the flat-roof snow.
    assert r["snow_kpa"] == pytest.approx(0.84, abs=0.01)
    assert r["rain_kpa"] == pytest.approx(0.88, abs=0.01)
    assert r["rain_kpa"] > r["snow_kpa"]
    # The ASCE rain constant the docstring writes into its formula, from the module.
    from anvilate.analysis import building_loads as _building_loads

    _assert_narrates(
        "flat_roof_rain_vs_snow.py",
        _building_loads._RAIN_LOAD_CONSTANT,
        r["rain_kpa"],
        r["snow_kpa"],
    )


def test_column_live_load_reduction_example_cuts_the_demand():
    namespace = runpy.run_path(str(_EXAMPLES / "column_live_load_reduction.py"))
    c = namespace["column_live_load"]()
    # Gathering 360 m2, the live load is floored at 40% of the unreduced value.
    assert c["reduced_live_kpa"] == pytest.approx(0.96, abs=0.01)
    assert c["reduced_live_kpa"] < c["unreduced_live_kpa"]
    # The reduction carries through the LRFD combination to a smaller factored demand.
    assert c["lrfd_reduced_kpa"] < c["lrfd_unreduced_kpa"]

    # The two constants of L = L0·(a + b/√(KLL·AT)) the docstring writes out, solved
    # from the function itself at two influence areas above the threshold and below the
    # floor — so a changed constant fails here rather than only in the prose.
    reduce_live = namespace["reduced_live_load"]
    base = Quantity.parse("2.4 kPa")
    ratios = [
        reduce_live(
            unreduced_live_load=base,
            live_load_element_factor=1.0,
            tributary_area=Quantity(magnitude=area, unit="m**2"),
        )
        .to("kPa")
        .magnitude
        / base.to("kPa").magnitude
        for area in (50.0, 200.0)
    ]
    slope = (ratios[0] - ratios[1]) / (1 / math.sqrt(50.0) - 1 / math.sqrt(200.0))
    intercept = ratios[1] - slope / math.sqrt(200.0)
    _assert_narrates("column_live_load_reduction.py", slope, intercept)


def test_seismic_load_effect_combination_example_grows_the_demand():
    namespace = runpy.run_path(str(_EXAMPLES / "seismic_load_effect_combination.py"))
    d = namespace["seismic_demand"]()
    # The assembled E (rho + vertical) is much larger than the raw horizontal force...
    assert d["assembled_e_kn"] == pytest.approx(174.2, abs=0.5)
    assert d["assembled_e_kn"] > d["raw_qe_kn"]
    # ...and carries through to a larger, correct factored demand.
    assert d["demand_adjusted_kn"] > d["demand_raw_kn"]


def test_seismic_p_delta_stability_example_soft_story_amplifies():
    namespace = runpy.run_path(str(_EXAMPLES / "seismic_p_delta_stability.py"))
    s = namespace["stability_check"]()
    # The stiff story's P-delta is negligible; the soft story crosses the 0.10 threshold.
    assert s["stiff_theta"] < 0.10
    assert s["soft_theta"] == pytest.approx(0.110, abs=0.002)
    # The soft story is still under the stability ceiling (stable, but must be amplified).
    assert 0.10 <= s["soft_theta"] < s["theta_max"]
    assert s["theta_max"] == pytest.approx(0.125, rel=1e-6)
    _assert_narrates_computed("seismic_p_delta_stability.py", namespace)


def test_seismic_elf_design_capstone_drift_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "seismic_elf_design.py"))
    card = namespace["screen_seismic_design"]()
    by_name = {e.name: e for e in card.entries}
    # Both serviceability checks pass, but drift is the tight one and P-delta is comfortable.
    assert card.status is CheckStatus.PASS
    assert "safety factor 1.12" in by_name["story drift vs 0.020h limit"].detail
    assert "safety factor 2.24" in by_name["P-delta stability vs ceiling"].detail
    drift_sf = by_name["story drift vs 0.020h limit"].safety_factor
    pdelta_sf = by_name["P-delta stability vs ceiling"].safety_factor
    assert drift_sf < pdelta_sf  # drift governs
    # The long-period cap pulls the governing Cs below the 0.125 SDS/R plateau.
    assert namespace["_governing_cs"]() < 0.125

    # The plateau the cap pulls Cs down from, and the P-delta pair the prose quotes.
    drift = namespace["seismic_design_story_drift"](
        elastic_story_drift=namespace["ELASTIC_STORY_DRIFT"],
        deflection_amplification_factor=namespace["DEFLECTION_AMPLIFICATION"],
    )
    _assert_narrates(
        "seismic_elf_design.py",
        namespace["seismic_response_coefficient"](
            design_spectral_acceleration=namespace["SDS"],
            response_modification_factor=namespace["RESPONSE_MODIFICATION"],
        ),
        namespace["_governing_cs"](),
        namespace["seismic_stability_coefficient"](
            story_gravity_load=namespace["STORY_GRAVITY_LOAD"],
            design_story_drift=drift,
            story_shear=namespace["STORY_SHEAR"],
            story_height=namespace["STORY_HEIGHT"],
            deflection_amplification_factor=namespace["DEFLECTION_AMPLIFICATION"],
        ),
        namespace["seismic_stability_coefficient_limit"](
            deflection_amplification_factor=namespace["DEFLECTION_AMPLIFICATION"]
        ),
        drift_sf,
    )


def test_seismic_story_drift_check_example_amplification_matters():
    namespace = runpy.run_path(str(_EXAMPLES / "seismic_story_drift_check.py"))
    d = namespace["drift_check"]()
    # The Cd-amplified drift is 5.5x the raw elastic value...
    assert d["amplified_mm"] == pytest.approx(66.0, abs=0.5)
    assert d["amplified_mm"] > d["elastic_mm"]
    # ...and the raw drift falsely looks far more comfortable than the real check allows.
    assert d["elastic_mm"] < d["allowable_mm"]
    assert d["amplified_mm"] < d["allowable_mm"]


def test_seismic_accidental_torsion_example_irregular_amplifies():
    namespace = runpy.run_path(str(_EXAMPLES / "seismic_accidental_torsion.py"))
    t = namespace["torsional_moments"]()
    assert t["symmetric_knm"] == pytest.approx(1200.0, rel=1e-9)
    assert t["amplification"] == pytest.approx(1.5625, abs=0.01)
    # The irregular building's amplified torsion is larger than the symmetric baseline.
    assert t["irregular_knm"] == pytest.approx(1875.0, abs=1.0)
    assert t["irregular_knm"] > t["symmetric_knm"]
    # The 5% accidental eccentricity the docstring writes into its formula.
    import inspect as _inspect

    from anvilate.analysis import seismic_accidental_torsional_moment

    _assert_narrates(
        "seismic_accidental_torsion.py",
        _inspect.signature(seismic_accidental_torsional_moment)
        .parameters["eccentricity_ratio"]
        .default,
        t["symmetric_knm"],
        t["irregular_knm"],
        t["amplification"],
    )


def test_seismic_diaphragm_force_example_roof_floored():
    namespace = runpy.run_path(str(_EXAMPLES / "seismic_diaphragm_force.py"))
    d = namespace["diaphragm_forces"]()
    # The roof diaphragm force is floored above its proportional value...
    assert d["roof_fpx_kn"] == pytest.approx(400.0, rel=1e-9)
    assert d["roof_fpx_kn"] > d["roof_proportional_kn"]
    # ...while a mid floor takes its in-band proportional value.
    assert d["mid_fpx_kn"] == pytest.approx(600.0, rel=1e-9)


def test_seismic_story_forces_example_top_heavy():
    namespace = runpy.run_path(str(_EXAMPLES / "seismic_story_forces.py"))
    s = namespace["story_forces"]()
    # The story forces sum to the base shear...
    assert sum(s["k1_forces"]) == pytest.approx(s["base_shear_kn"], rel=1e-6)
    assert sum(s["k2_forces"]) == pytest.approx(s["base_shear_kn"], rel=1e-6)
    # ...and both distributions put the most force on the roof, k=2 more so.
    assert s["k1_forces"][-1] == max(s["k1_forces"])
    assert s["k2_forces"][-1] > s["k1_forces"][-1]


def test_cladding_internal_pressure_example_breach_worsens_suction():
    namespace = runpy.run_path(str(_EXAMPLES / "cladding_internal_pressure.py"))
    s = namespace["corner_panel_suction"]()
    # Both are net suction (negative); breaching the envelope makes it worse.
    assert s["enclosed_kpa"] == pytest.approx(-2.05, abs=0.01)
    assert s["breached_kpa"] == pytest.approx(-2.54, abs=0.01)
    assert s["breached_kpa"] < s["enclosed_kpa"] < 0
    # Both net pressures as the docstring quotes them, in magnitude.
    _assert_narrates("cladding_internal_pressure.py", *(abs(value) for value in s.values()))


def test_seismic_cs_period_cap_example_tall_building_capped():
    namespace = runpy.run_path(str(_EXAMPLES / "seismic_cs_period_cap.py"))
    r = namespace["governing_cs"]()
    # The squat building takes the plateau; the tall building's longer period caps Cs lower.
    assert r["squat"]["governing"] == pytest.approx(r["squat"]["plateau"], rel=1e-9)
    assert r["tall"]["governing"] == pytest.approx(r["tall"]["cap"], rel=1e-9)
    assert r["tall"]["governing"] < r["squat"]["governing"]
    assert r["tall"]["period_s"] > r["squat"]["period_s"]
    # The plateau, the squat building's period, and the cap that bites on the tall one.
    _assert_narrates(
        "seismic_cs_period_cap.py",
        r["squat"]["plateau"],
        r["squat"]["period_s"],
        r["tall"]["cap"],
    )


def test_wind_vs_seismic_base_shear_example_seismic_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "wind_vs_seismic_base_shear.py"))
    d = namespace["lateral_demands"]()
    # The heavy building on a strong-shaking site is seismic-governed.
    assert d["wind_shear_kn"] == pytest.approx(770, abs=10)
    assert d["seismic_shear_kn"] == pytest.approx(6667, abs=10)
    assert d["seismic_shear_kn"] > d["wind_shear_kn"]


def test_motor_starting_inrush_example():
    namespace = runpy.run_path(str(_EXAMPLES / "motor_starting_inrush.py"))
    s = namespace["starting_currents"]()
    # The locked-rotor current is several times the running current.
    assert s["locked_rotor_a"] == pytest.approx(151, abs=1)
    assert s["inrush_ratio"] > 5.0
    assert s["locked_rotor_a"] > s["full_load_a"]


def test_induction_motor_speed_slip_example():
    namespace = runpy.run_path(str(_EXAMPLES / "induction_motor_speed_slip.py"))
    s = namespace["motor_speeds"]()
    # The 2-pole motor is twice the 4-pole speed; the 4-pole slip is a few percent.
    assert s["two_pole_rpm"] == pytest.approx(3600.0, rel=1e-9)
    assert s["four_pole_rpm"] == pytest.approx(1800.0, rel=1e-9)
    assert s["full_load_slip"] == pytest.approx((1800 - 1750) / 1800, rel=1e-9)


def test_motor_branch_circuit_example_efficiency_and_nec_factor():
    namespace = runpy.run_path(str(_EXAMPLES / "motor_branch_circuit.py"))
    m = namespace["motor_circuit"]()
    # The true full-load current exceeds the naive nameplate current...
    assert m["full_load_a"] == pytest.approx(28.3, abs=0.1)
    assert m["full_load_a"] > m["naive_a"]
    # ...and the branch circuit is 125% of it.
    assert m["branch_ampacity_a"] == pytest.approx(1.25 * m["full_load_a"], rel=1e-6)
    # The code sizing factor the docstring writes into its arithmetic, from the function.
    import inspect as _inspect

    from anvilate.analysis import motor_branch_circuit_ampacity

    _assert_narrates_computed(
        "motor_branch_circuit.py",
        namespace,
        _inspect.signature(motor_branch_circuit_ampacity).parameters["sizing_factor"].default,
    )


def test_dc_low_voltage_run_example_small_cable_browns_out():
    namespace = runpy.run_path(str(_EXAMPLES / "dc_low_voltage_run.py"))
    f = namespace["dc_run_check"]()
    # On 24 V DC the small cable drops a crippling ~16%; the fat one clears the 3% limit.
    assert f["small_drop_percent"] == pytest.approx(15.8, abs=0.5)
    assert f["small_drop_percent"] > 3.0
    assert f["large_drop_percent"] < 3.0


def test_sign_wind_drag_example_gust_square_law():
    namespace = runpy.run_path(str(_EXAMPLES / "sign_wind_drag.py"))
    w = namespace["sign_wind_load"]()
    # A 40% faster gust nearly doubles the load (V^2): (42/30)^2 = 1.96.
    assert w["gust_over_mean"] == pytest.approx((42 / 30) ** 2, rel=1e-6)
    assert w["gust_load_kn"] > w["mean_load_kn"]
    assert w["mean_load_kn"] == pytest.approx(4.0, abs=0.2)


def test_multistage_compressor_staging_example_cuts_power_and_heat():
    namespace = runpy.run_path(str(_EXAMPLES / "multistage_compressor_staging.py"))
    s = namespace["staging_comparison"]()
    # More stages -> less power and a much lower per-stage discharge temperature.
    assert s["power_3stage_kw"] < s["power_2stage_kw"] < s["power_1stage_kw"]
    assert s["discharge_3stage_degc"] < s["discharge_2stage_degc"] < s["discharge_1stage_degc"]
    # Single stage runs ferociously hot; three stages tame it.
    assert s["discharge_1stage_degc"] == pytest.approx(603, abs=5)
    assert s["discharge_3stage_degc"] == pytest.approx(144, abs=5)


def test_air_receiver_sizing_example_holds_up_and_sizes():
    namespace = runpy.run_path(str(_EXAMPLES / "air_receiver_sizing.py"))
    r = namespace["receiver_sizing"]()
    # A 1 m^3 tank covers the 10 L/s net burst for a few minutes.
    assert r["holdup_s"] == pytest.approx(197, abs=3)
    # Riding a full 5-minute burst needs a larger receiver.
    assert r["volume_for_5min_m3"] == pytest.approx(1.52, abs=0.05)
    assert r["volume_for_5min_m3"] > 1.0


def test_water_main_hazen_williams_example_agrees_with_darcy():
    namespace = runpy.run_path(str(_EXAMPLES / "water_main_hazen_williams.py"))
    r = namespace["main_head_loss"]()
    # The two methods land within about 20% of each other on the same main.
    assert r["hazen_williams_head_m"] == pytest.approx(5.2, abs=0.2)
    assert r["darcy_head_m"] == pytest.approx(6.3, abs=0.3)
    assert 0.7 < r["ratio"] < 1.0
    # The capacity inverse gives a sensible discharge for the head budget.
    assert r["capacity_at_6m_lps"] == pytest.approx(54, abs=3)


def test_orifice_meter_sizing_example_reads_and_sizes():
    namespace = runpy.run_path(str(_EXAMPLES / "orifice_meter_sizing.py"))
    r = namespace["meter_readings"]()
    # A measured 20 kPa drop reads about 7.8 L/s.
    assert r["operating_flow_lps"] == pytest.approx(7.8, abs=0.2)
    # The 12 L/s full-scale flow sits at a much larger drop than the 20 kPa operating point
    # (flow ~ sqrt(dp)), which is what sets the transmitter range.
    assert r["full_scale_drop_kpa"] == pytest.approx(47, abs=2)
    assert r["full_scale_drop_kpa"] > 20.0


def test_tank_drain_down_example_slow_tail():
    namespace = runpy.run_path(str(_EXAMPLES / "tank_drain_down.py"))
    d = namespace["drain_schedule"]()
    # The two halves sum to the total, and the low-head half is much slower.
    assert d["upper_half_s"] + d["lower_half_s"] == pytest.approx(d["total_s"], rel=1e-9)
    assert d["lower_half_s"] > d["upper_half_s"]
    assert d["lower_over_upper"] == pytest.approx(2.4, abs=0.1)


def test_water_hammer_valve_closure_example_surge_dwarfs_working():
    namespace = runpy.run_path(str(_EXAMPLES / "water_hammer_valve_closure.py"))
    s = namespace["surge_check"]()
    # The wave speed is derived (Korteweg) from the steel pipe, not assumed: ~1191 m/s.
    assert s["wave_speed_ms"] == pytest.approx(1191, abs=5)
    # The surge is several times the working pressure.
    assert s["surge_over_working"] > 3.0
    assert s["surge_kpa"] == pytest.approx(3000, abs=50)
    # The critical closure time is the wave round-trip, well under a second here.
    assert s["critical_closure_s"] == pytest.approx(0.83, abs=0.02)


def test_vfd_pump_energy_saving_example_cube_law():
    namespace = runpy.run_path(str(_EXAMPLES / "vfd_pump_energy_saving.py"))
    op = namespace["vfd_operating_point"]()
    # 80% speed -> 80% flow but 0.8^3 = 51% power.
    assert op["flow_lps"] == pytest.approx(40, abs=0.5)
    assert op["power_fraction"] == pytest.approx(0.512, rel=1e-6)
    # A 20% speed cut is nearly a halving of power.
    assert op["power_fraction"] < 0.55


def test_pump_npsh_cavitation_example_hot_water_cavitates():
    namespace = runpy.run_path(str(_EXAMPLES / "pump_npsh_cavitation.py"))
    s = namespace["suction_margins"]()
    # Cold water has a positive cavitation margin; hot water goes negative.
    assert s["cold_margin_m"] > 0
    assert s["hot_margin_m"] < 0
    assert s["cold_margin_m"] == pytest.approx(1.6, abs=0.2)
    # The vapor pressure rise drops the available NPSH sharply.
    assert s["hot_npsh_available_m"] < s["cold_npsh_available_m"]


def test_pump_suction_specific_speed_limit_example():
    namespace = runpy.run_path(str(_EXAMPLES / "pump_suction_specific_speed_limit.py"))
    s = namespace["suction_speeds"]()
    # The slow pump stays under the ~3.5 reliability cap; the fast one crosses it.
    assert s["slow_nss"] == pytest.approx(2.92, abs=0.05)
    assert s["fast_nss"] == pytest.approx(4.54, abs=0.05)
    assert s["slow_nss"] < 3.5 < s["fast_nss"]


def test_turbine_blade_creep_example_shows_temperature_sensitivity():
    namespace = runpy.run_path(str(_EXAMPLES / "turbine_blade_creep_life.py"))
    summary = namespace["creep_life_summary"]()
    # A 100 K rise collapses the creep life by roughly two orders of magnitude.
    assert summary["excursion_life_hours"] < summary["design_life_hours"] / 100
    # The temperature limit for a 100,000 h life sits between the two service points.
    assert 1050 < summary["temperature_limit_K"] < 1150
    # The two lives the docstring quotes, at the digits it quotes them to.
    _assert_narrates(
        "turbine_blade_creep_life.py",
        summary["design_life_hours"],
        summary["excursion_life_hours"],
    )
    _assert_narrates_computed("turbine_blade_creep_life.py", namespace)


def test_pipe_expansion_loop_example_shows_the_sif_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "pipe_expansion_loop.py"))
    utils = namespace["loop_utilizations"]()
    # Accounting for the elbow SIF raises the utilization well above the straight-pipe
    # value — both pass, but the fitting is where the real stress is.
    assert utils["at_the_elbow"] > utils["straight_pipe"]
    assert utils["at_the_elbow"] < 1.0
    assert utils["at_the_elbow"] == pytest.approx(0.84, abs=0.03)
    # The two stress-intensification factors the docstring quotes for the elbow.
    _assert_narrates(
        "pipe_expansion_loop.py",
        *namespace["asme_b313_bend_stress_intensification"](
            wall_thickness=namespace["WALL"],
            bend_radius=namespace["BEND_RADIUS"],
            mean_radius=namespace["MEAN_RADIUS"],
        ),
        utils["straight_pipe"],
        utils["at_the_elbow"],
    )


def test_spur_gear_agma_example_is_governed_by_pitting():
    namespace = runpy.run_path(str(_EXAMPLES / "spur_gear_agma_check.py"))
    utils = namespace["gear_utilizations"]()
    # Both modes pass, but the flanks (pitting) run a higher utilization than the tooth
    # root (bending) — the pitting-limited case a bending-only check misses.
    assert utils["pitting"] > utils["bending"]
    assert utils["bending"] < 1.0 and utils["pitting"] < 1.0
    assert utils["pitting"] == pytest.approx(0.69, abs=0.03)
    _assert_narrates_computed("spur_gear_agma_check.py", namespace)


def test_plate_girder_design_example_shows_web_penalty_and_shear_reserve():
    namespace = runpy.run_path(str(_EXAMPLES / "plate_girder_design.py"))
    caps = namespace["girder_capacities"]()
    r_pg = caps["bending_reduction"].magnitude
    # The slender web penalizes bending (R_pg < 1) ...
    assert 0.9 < r_pg < 1.0
    assert caps["moment"].to("kN*m").magnitude == pytest.approx(3884, abs=20)
    # ... but stiffening it mobilizes tension-field action for a large shear reserve.
    stiffened = caps["stiffened_shear"].to("kN").magnitude
    unstiffened = caps["unstiffened_shear"].to("kN").magnitude
    assert stiffened > 1.5 * unstiffened
    _assert_narrates_computed("plate_girder_design.py", namespace)


def test_bolted_tension_splice_example_is_governed_by_block_shear():
    namespace = runpy.run_path(str(_EXAMPLES / "bolted_tension_splice.py"))
    caps = namespace["splice_capacities"]()
    yielding = caps["yielding"].to("kN").magnitude
    rupture = caps["rupture"].to("kN").magnitude
    block = caps["block_shear"].to("kN").magnitude
    # Both member checks pass at higher loads, but the end block tears out first —
    # block shear (~450 kN) governs below net rupture (~544) and yielding (~621).
    assert block < rupture < yielding
    assert block == pytest.approx(450, abs=5)


def test_hss_beam_flexure_shear_example_flags_flange_local_buckling():
    namespace = runpy.run_path(str(_EXAMPLES / "hss_beam_flexure_shear.py"))
    result = namespace["hss_beam_capacity"]()
    m_p = result["plastic_moment"].to("kN*m").magnitude
    m_n = result["flexural_strength"].to("kN*m").magnitude
    # The noncompact flange makes §F7 local buckling cut the strength below the plastic
    # moment a naive F_y*Z hand check would use — here about 7% lower.
    assert m_n < m_p
    assert (m_p - m_n) / m_p == pytest.approx(0.068, abs=0.01)
    # Shear (§G5) carries a large margin, as it does for most compact-to-noncompact HSS.
    assert result["shear_strength"].to("kN").magnitude > 500
    # Every figure the docstring reads out as a result.
    _assert_narrates_computed("hss_beam_flexure_shear.py", namespace)


def test_machine_on_floor_beam_example_recovers_margin_from_the_real_position():
    namespace = runpy.run_path(str(_EXAMPLES / "machine_on_floor_beam.py"))
    card = namespace["screen_floor_beam"]()
    # The assume-mid-span screen fails (M = P*L/4 -> SF 1.19 < 1.5), but the real
    # quarter-point moment is 3/4 of that, so the actual-position screen passes
    # (SF 1.58). Same beam, same load -- only the declared position differs.
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert not by_name["assumed mid-span bending"].passed
    assert by_name["actual position bending"].passed
    _assert_narrates_computed("machine_on_floor_beam.py", namespace)


def test_jib_boom_example_recovers_margin_from_the_end_stop():
    namespace = runpy.run_path(str(_EXAMPLES / "jib_boom_trolley.py"))
    card = namespace["screen_jib_boom"]()
    # The assume-at-tip screen fails (M = P*L -> SF 1.33 < 1.5), but the trolley's
    # 750 mm end stop caps the moment at 3/4 of that, so the actual-position
    # screen passes (SF 1.78). Same boom, same hoist -- only the position differs.
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert not by_name["assumed at tip bending"].passed
    assert by_name["at end stop bending"].passed
    _assert_narrates_computed("jib_boom_trolley.py", namespace)


def test_press_on_clamped_beam_example_shows_mid_span_is_unconservative():
    namespace = runpy.run_path(str(_EXAMPLES / "press_on_clamped_beam.py"))
    card = namespace["screen_clamped_beam"]()
    # The opposite lesson of the floor-beam example: on a fixed-fixed beam the
    # wall moment peaks at the third point (4*P*L/27 > P*L/8), so the assumed
    # mid-span screen passes (SF 1.62) while the real position fails (SF 1.36).
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert by_name["assumed mid-span bending"].passed
    assert not by_name["at third point bending"].passed
    _assert_narrates_computed("press_on_clamped_beam.py", namespace)


def test_walkway_beam_example_recovers_deflection_margin_from_end_fixity():
    namespace = runpy.run_path(str(_EXAMPLES / "walkway_beam_end_fixity.py"))
    card = namespace["screen_walkway_beam"]()
    # Bending passes identically both ways (M = w*L^2/8 either way, SF 3.0); only
    # deflection separates them: pin-pin 11.57 mm fails L/360 = 11.11 mm, the
    # propped cantilever's 4.81 mm passes.
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert by_name["assumed pin-pin bending"].passed
    assert not by_name["assumed pin-pin deflection"].passed
    assert by_name["wall end fixed bending"].passed
    assert by_name["wall end fixed deflection"].passed
    _assert_narrates_rendered(
        "walkway_beam_end_fixity.py",
        namespace,
        # The L/360 limit the two end conditions are judged against.
        namespace["DEFLECTION_LIMIT"].to("mm").magnitude,
    )


def test_i_beam_same_steel_example_shows_shape_beats_area():
    namespace = runpy.run_path(str(_EXAMPLES / "i_beam_same_steel.py"))
    card = namespace["screen_same_steel"]()
    # Equal steel area, opposite verdicts: the square bar fails at SF 0.95 while
    # the I-shape's 7.4x section modulus passes at 6.99.
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert not by_name["square bar bending"].passed
    assert by_name["I-beam bending"].passed

    # The two section moduli and the steel area the docstring's argument rests on.
    section = namespace["CrossSection"]
    square = section.rectangular(width=Quantity.parse("55.5 mm"), height=Quantity.parse("55.5 mm"))
    i_shape = section.i_section(
        depth=Quantity.parse("200 mm"),
        flange_width=Quantity.parse("100 mm"),
        flange_thickness=Quantity.parse("10 mm"),
        web_thickness=Quantity.parse("6 mm"),
    )
    _assert_narrates(
        "i_beam_same_steel.py",
        square.section_modulus.to("mm**3").magnitude,
        i_shape.section_modulus.to("mm**3").magnitude,
        square.area.to("mm**2").magnitude,
        by_name["square bar bending"].safety_factor,
        by_name["I-beam bending"].safety_factor,
    )


def test_monorail_trolley_example_fails_only_at_the_true_worst_spot():
    namespace = runpy.run_path(str(_EXAMPLES / "monorail_trolley_sweep.py"))
    card = namespace["screen_runway_beam"]()
    # On a propped cantilever the wall moment peaks at L/sqrt(3) from the prop,
    # 2.6% above mid-span — so mid-span passes at SF 2.03 while the true worst
    # spot fails at 1.98. A mid-span-only screen would have missed it.
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert by_name["trolley at quarter point bending"].passed
    assert by_name["trolley at mid-span bending"].passed
    assert not by_name["trolley at worst spot bending"].passed
    _assert_narrates_computed("monorail_trolley_sweep.py", namespace)


def test_clip_angle_example_fails_only_the_relocated_tearout():
    namespace = runpy.run_path(str(_EXAMPLES / "clip_angle_edge_tearout.py"))
    card = namespace["screen_clip_bolt"]()
    # Shear (SF 1.57) and bearing (1.67) are identical at both positions, but the
    # relocated bolt's clear distance drops to 4 mm and tear-out fails at SF 1.28.
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert by_name["as detailed edge tear-out"].passed
    assert by_name["relocated bolt shear"].passed
    assert by_name["relocated plate bearing"].passed
    assert not by_name["relocated edge tear-out"].passed
    _assert_narrates_computed("clip_angle_edge_tearout.py", namespace)


def test_hanger_bracket_example_fails_only_the_combined_interaction():
    namespace = runpy.run_path(str(_EXAMPLES / "hanger_bracket_bolt.py"))
    card = namespace["screen_hanger_bolt"]()
    # Shear (SF 2.72), bearing (2.40), and tension (2.62) each clear 2.0, but the
    # §J3.7 combined tension+shear interaction fails at SF 1.89 -> overall FAIL.
    assert card.status is CheckStatus.FAIL
    by_name = {e.name: e for e in card.entries}
    assert by_name["bracket bolt shear"].passed
    assert by_name["bracket plate bearing"].passed
    assert by_name["bracket bolt tension"].passed
    assert not by_name["bracket combined tension+shear"].passed


def test_clean_card_example_passes_and_still_names_four_unchecked_modes():
    namespace = runpy.run_path(str(_EXAMPLES / "clean_card_failure_modes.py"))
    card, report = namespace["screen_rail_joint"]()
    # The point of the example: every check ran and passed, so the card alone reads clean.
    assert card.status is CheckStatus.PASS
    assert card.entries and all(entry.passed for entry in card.entries)
    assert {entry.mode.id for entry in report.entries} == {
        "bolt self-loosening",
        "galvanic corrosion",
        "fretting at a clamped interface",
        "a fastener no tool reaches in the state it is driven",
    }
    assert report.addressed() == ()
    assert not report.complete()


def test_over_constrained_mount_example_names_the_dowels_and_the_slot_clears_it():
    namespace = runpy.run_path(str(_EXAMPLES / "over_constrained_mount.py"))
    as_drawn, slotted = namespace["mount_reports"]()
    assert as_drawn.removed == 7 and slotted.removed == 6
    (over,) = as_drawn.over()
    assert {c.feature for c in over.by} == {"dowel A", "dowel B"}
    assert as_drawn.entry().status is CheckStatus.FAIL
    assert slotted.exactly_constrained and slotted.entry().status is CheckStatus.PASS
    shear = namespace["DOWEL_SHEAR"]
    assert "indeterminate load path" in as_drawn.qualify(shear).detail
    assert slotted.qualify(shear) == shear


def test_lens_housing_example_fails_aluminium_and_titanium_and_passes_invar():
    namespace = runpy.run_path(str(_EXAMPLES / "lens_housing_athermal.py"))
    screened = namespace["screen_housings"]()
    statuses = {housing: entry.status for housing, entry in screened.items()}
    assert statuses == {
        "aluminium 6061": CheckStatus.FAIL,
        "titanium Ti-6Al-4V": CheckStatus.FAIL,
        "Invar 36": CheckStatus.PASS,
    }
    assert screened["aluminium 6061"].detail == "defocus 76.4 µm vs depth of focus 17.6 µm"
    assert screened["titanium Ti-6Al-4V"].detail == "defocus 18.4 µm vs depth of focus 17.6 µm"
    assert screened["Invar 36"].detail == "defocus 11.2 µm vs depth of focus 17.6 µm"


def test_lens_focus_budget_fails_with_every_contributing_screen_green():
    namespace = runpy.run_path(str(_EXAMPLES / "lens_focus_budget.py"))
    card = namespace["focus_card"]()
    assert card.entries and all(entry.status is CheckStatus.PASS for entry in card.entries)
    results = namespace["budget_results"]()
    worst = results["worst case"].to_entry()
    assert worst.status is CheckStatus.FAIL
    assert results["worst case"].total == pytest.approx(25.38, abs=0.01)
    # The same three terms under root-sum-square would pass: the rule decides.
    assert results["rss"].to_entry().status is CheckStatus.PASS
    assert results["rss"].total == pytest.approx(14.67, abs=0.01)
    _assert_narrates_rendered("lens_focus_budget.py", namespace)


def test_sealed_lens_housing_passes_its_screens_and_its_pointing_budget_by_rss():
    namespace = runpy.run_path(str(_EXAMPLES / "sealed_lens_housing.py"))
    card = namespace["housing_card"]()
    assert len(card.entries) == 7
    assert all(entry.status is CheckStatus.PASS for entry in card.entries)
    rss = namespace["pointing_budget"]()
    assert rss.to_entry().status is CheckStatus.PASS
    assert rss.total == pytest.approx(36.2, abs=0.05)
    worst = namespace["pointing_budget"](namespace["CombinationRule"].WORST_CASE)
    assert worst.to_entry().status is CheckStatus.FAIL
    assert worst.total == pytest.approx(55.3, abs=0.05)


def test_beam_column_example_passes_h1_interaction():
    namespace = runpy.run_path(str(_EXAMPLES / "beam_column_check.py"))
    card = namespace["screen_beam_column_post"]()
    # The pipe beam-column clears the AISC §H1.1 interaction (SF ~1.64 vs 1.5).
    assert card.status is CheckStatus.PASS
    by_name = {e.name: e for e in card.entries}
    assert by_name["frame_post interaction"].reference == "AISC 360-16 §H1.1"
    # The Chapter E axial check the H1-1b halving rests on rides alongside it.
    assert by_name["frame_post axial capacity"].reference == "AISC 360-16 Ch. E"


def test_wheel_rail_contact_example_fails_on_soft_steel():
    namespace = runpy.run_path(str(_EXAMPLES / "wheel_rail_contact.py"))
    card = namespace["screen_wheel_contact"]()
    # The ~600 MPa surface contact pressure exceeds annealed 4140's 417 MPa yield
    # -> FAIL, the lesson that rolling-contact parts must be surface-hardened.
    assert card.status is CheckStatus.FAIL
    assert [e.name for e in card.entries] == ["wheel/rail surface contact"]
    # The subsurface-shear fraction the docstring names, from the module's constant.
    from anvilate.analysis import contact as _contact

    _assert_narrates("wheel_rail_contact.py", _contact._LINE_SUBSURFACE_SHEAR_COEFF)


def test_shrink_fit_example_passes_hub_yield():
    namespace = runpy.run_path(str(_EXAMPLES / "shrink_fit_check.py"))
    card = namespace["screen_shrink_fit"]()
    # The Ø40 H7/s6 fit in a solid 80 mm steel hub develops a hub bore hoop stress
    # well within 1045 steel's yield -> PASS (SF ~2.87 vs the 2.0 requirement).
    assert card.status is CheckStatus.PASS
    assert [e.name for e in card.entries] == ["hub bore hoop"]


def test_lug_drawing_example_checks_and_draws(tmp_path):
    pytest.importorskip("ezdxf")
    namespace = runpy.run_path(str(_EXAMPLES / "lug_drawing.py"))
    card, path = namespace["check_and_draw_lug"](tmp_path / "padeye.dxf")
    # The full white-space vertical: the lug passes its ASME BTH-1 checks and its
    # DXF outline is written.
    assert card.status is CheckStatus.PASS
    assert path.exists()


def test_flat_bar_strut_example_buckles_about_the_weak_axis():
    namespace = runpy.run_path(str(_EXAMPLES / "flat_bar_strut_weak_axis.py"))
    card = namespace["screen_flat_bar_strut"]()
    # The builder section carries both second moments, so the as-drawn
    # declaration screens about the weak axis automatically and fails
    # honestly; only a hand-built raw section (no transverse I) can still
    # produce the false strong-axis green.
    by_name = {e.name: e for e in card.entries}
    assert by_name["as-drawn (guarded) buckling (AISC E3 elastic)"].status is CheckStatus.FAIL
    assert by_name["raw strong-axis section buckling (AISC E3 inelastic)"].passed
    assert card.status is CheckStatus.FAIL
    # The as-drawn radius of gyration the prose quotes, in millimetres, from the
    # bar's own dimensions: r = h / sqrt(12) through the 60 mm depth. The weak-axis
    # 5.8 mm is below the gate's figure threshold, so passing it is refused.
    _assert_narrates("flat_bar_strut_weak_axis.py", 60.0 / math.sqrt(12.0))


def test_flood_barrier_example_recovers_margin_from_the_true_load_shape():
    namespace = runpy.run_path(str(_EXAMPLES / "flood_barrier_stiffener.py"))
    card = namespace["screen_flood_barrier_stiffener"]()
    by_name = {e.name: e for e in card.entries}
    # Smearing the peak hydrostatic pressure over the span as a UDL fails both
    # checks; the actual triangular load passes both with room to spare.
    assert by_name["peak smeared as UDL bending"].status is CheckStatus.FAIL
    assert by_name["peak smeared as UDL deflection"].status is CheckStatus.FAIL
    assert by_name["actual hydrostatic triangle bending"].passed
    assert by_name["actual hydrostatic triangle deflection"].passed
    _assert_narrates_rendered("flood_barrier_stiffener.py", namespace)


def test_pallet_bay_example_brackets_the_patch_between_the_shortcuts():
    namespace = runpy.run_path(str(_EXAMPLES / "pallet_bay_floor_beam.py"))
    card = namespace["screen_pallet_bay"]()
    by_name = {e.name: e for e in card.entries}
    # The declared half-span patch passes at its true SF 2.32...
    assert by_name["declared half-span patch bending"].passed
    assert "safety factor 2.32" in by_name["declared half-span patch bending"].detail
    # ...while smearing the intensity over the span fails (over-conservative) and
    # spreading the total over the span reports margin that isn't there (2.61).
    assert by_name["intensity smeared over the span bending"].status is CheckStatus.FAIL
    # The patch's own peak moment in kN·m, which is the number the argument turns on.
    load = namespace["PATCH_LOAD"].to("N/mm").magnitude
    patch = namespace["PATCH_LENGTH"].to("mm").magnitude
    span = namespace["SPAN"].to("mm").magnitude
    reaction = load * patch * (span - patch / 2.0) / span
    _assert_narrates(
        "pallet_bay_floor_beam.py",
        reaction**2 / (2.0 * load) / 1e6,
        *(entry.safety_factor for entry in card.entries if entry.safety_factor is not None),
    )
    assert by_name["total spread over the span bending"].passed
    assert "safety factor 2.61" in by_name["total spread over the span bending"].detail


def test_tank_baffle_example_shows_partial_fixity_raising_the_stress():
    namespace = runpy.run_path(str(_EXAMPLES / "tank_baffle_end_fixity.py"))
    card = namespace["screen_tank_baffle"]()
    by_name = {e.name: e for e in card.entries}
    assert card.status is CheckStatus.PASS
    # Welding only the floor seam in CUTS deflection but RAISES the peak stress
    # above the pinned idealization (w0*L^2/15 vs w0*L^2/(9*sqrt(3))); welding
    # both ends recovers strength too.
    assert "safety factor 2.66" in by_name["pinned both ends bending"].detail
    assert "safety factor 2.55" in by_name["welded floor seam only bending"].detail
    assert "safety factor 3.41" in by_name["welded both ends bending"].detail
    assert "deflection 4.986" in by_name["pinned both ends deflection"].detail
    assert "deflection 1.823" in by_name["welded floor seam only deflection"].detail
    assert "deflection 1.000" in by_name["welded both ends deflection"].detail
    _assert_narrates_rendered("tank_baffle_end_fixity.py", namespace)


def test_machine_skid_example_shows_the_stress_neutral_fixity_win():
    namespace = runpy.run_path(str(_EXAMPLES / "machine_skid_end_fixity.py"))
    card = namespace["screen_machine_skid"]()
    by_name = {e.name: e for e in card.entries}
    assert card.status is CheckStatus.PASS
    # Welding the end the skid parks against cuts deflection three-fold at ZERO
    # stress cost — for a half-span end patch the wall moment w*a^2*(2L-a)^2/(8L^2)
    # coincides exactly with the pinned case's sagging peak 9*w*L^2/128 — unlike
    # the tank-baffle triangular case, where the same weld raised the stress.
    assert "safety factor 5.56" in by_name["pinned both ends bending"].detail
    assert "safety factor 5.56" in by_name["welded at the skid end bending"].detail
    assert "safety factor 6.83" in by_name["welded both ends bending"].detail
    assert "deflection 1.398" in by_name["pinned both ends deflection"].detail
    assert "deflection 0.451" in by_name["welded at the skid end deflection"].detail
    assert "deflection 0.285" in by_name["welded both ends deflection"].detail
    _assert_narrates_rendered("machine_skid_end_fixity.py", namespace)


def test_skid_position_example_fails_the_mid_platform_placement():
    namespace = runpy.run_path(str(_EXAMPLES / "skid_position_on_platform.py"))
    card = namespace["screen_skid_positions"]()
    by_name = {e.name: e for e in card.entries}
    # Rolling the skid from the wall to mid-platform doubles the wall moment
    # (w*a^2/2 -> w*a*L/2), halving the stress SF and tripling the tip
    # deflection past L/180 — the placement alone flips the screen.
    assert "safety factor 3.13" in by_name["parked at the wall bending"].detail
    assert "safety factor 1.56" in by_name["parked mid-platform bending"].detail
    assert by_name["parked at the wall deflection"].passed
    assert "deflection 3.883" in by_name["parked at the wall deflection"].detail
    assert by_name["parked mid-platform deflection"].status is CheckStatus.FAIL
    assert "deflection 11.649" in by_name["parked mid-platform deflection"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered("skid_position_on_platform.py", namespace)


def test_stiffener_weld_end_example_fails_opposite_criteria():
    namespace = runpy.run_path(str(_EXAMPLES / "stiffener_weld_end.py"))
    card = namespace["screen_weld_ends"]()
    by_name = {e.name: e for e in card.entries}
    # Welding the sill puts the hydrostatic peak at the wall: stiff but
    # overstressed. Mirroring the fixity trims the wall moment (w0*L^2/15 ->
    # 7*w0*L^2/120) but bears on the softer mid-span — the two orientations
    # fail OPPOSITE criteria.
    assert by_name["welded at the sill (peak at the wall) bending"].status is CheckStatus.FAIL
    assert "safety factor 1.36" in by_name["welded at the sill (peak at the wall) bending"].detail
    assert by_name["welded at the sill (peak at the wall) deflection"].passed
    assert "deflection 2.469" in by_name["welded at the sill (peak at the wall) deflection"].detail
    assert by_name["welded at the waler (peak at the prop) bending"].passed
    assert "safety factor 1.55" in by_name["welded at the waler (peak at the prop) bending"].detail
    assert by_name["welded at the waler (peak at the prop) deflection"].status is CheckStatus.FAIL
    assert "deflection 3.155" in by_name["welded at the waler (peak at the prop) deflection"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered("stiffener_weld_end.py", namespace)


def test_genset_example_recovers_margin_from_the_declared_rails():
    namespace = runpy.run_path(str(_EXAMPLES / "genset_on_two_rails.py"))
    card = namespace["screen_genset_beam"]()
    by_name = {e.name: e for e in card.entries}
    # The lumped 10 kN mid-span resultant fails both screens; the declared
    # third-point rails carry a constant M = F*a, 2/3 of the lumped moment,
    # and pass both.
    assert by_name["lumped mid-span resultant bending"].status is CheckStatus.FAIL
    assert "safety factor 1.25" in by_name["lumped mid-span resultant bending"].detail
    assert by_name["lumped mid-span resultant deflection"].status is CheckStatus.FAIL
    assert "deflection 13.677" in by_name["lumped mid-span resultant deflection"].detail
    assert by_name["declared skid rails bending"].passed
    assert "safety factor 1.87" in by_name["declared skid rails bending"].detail
    assert by_name["declared skid rails deflection"].passed
    assert "deflection 11.650" in by_name["declared skid rails deflection"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered(
        "genset_on_two_rails.py",
        namespace,
        # The L/240 platform limit the prose quotes is this example's own constant.
        namespace["DEFLECTION_LIMIT"].to("mm").magnitude,
    )


def test_canopy_snow_drift_example_flips_on_the_drift_orientation():
    namespace = runpy.run_path(str(_EXAMPLES / "canopy_snow_drift.py"))
    card = namespace["screen_canopy_drift"]()
    by_name = {e.name: e for e in card.entries}
    # Drift assumed against the building face screens green; mirrored to the
    # edge fascia the resultant moves to 2L/3, doubling the wall moment and
    # nearly tripling the tip deflection (1/30 -> 11/120 of w0*L^4/EI).
    assert by_name["drift against the building face bending"].passed
    assert "safety factor 2.29" in by_name["drift against the building face bending"].detail
    assert by_name["drift against the building face deflection"].passed
    assert "deflection 8.855" in by_name["drift against the building face deflection"].detail
    assert by_name["drift against the edge fascia bending"].status is CheckStatus.FAIL
    assert "safety factor 1.14" in by_name["drift against the edge fascia bending"].detail
    assert by_name["drift against the edge fascia deflection"].status is CheckStatus.FAIL
    assert "deflection 24.350" in by_name["drift against the edge fascia deflection"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered("canopy_snow_drift.py", namespace)


def test_davit_example_flips_on_the_sheave_overhang_couple():
    namespace = runpy.run_path(str(_EXAMPLES / "davit_sheave_overhang.py"))
    card = namespace["screen_davit_boom"]()
    by_name = {e.name: e for e in card.entries}
    # The hoist load idealized at the tip clears the rigging factor and L/180;
    # the sheave bracket's true couple F*e grows the wall moment by e/L = 25%
    # and adds M*L^2/2EI of tip deflection — both screens flip to FAIL.
    assert by_name["boom (load at tip) bending"].passed
    assert "safety factor 2.04" in by_name["boom (load at tip) bending"].detail
    assert by_name["boom (load at tip) deflection"].passed
    assert "deflection 5.870" in by_name["boom (load at tip) deflection"].detail
    assert by_name["boom (sheave overhang) bending"].status is CheckStatus.FAIL
    assert "safety factor 1.64" in by_name["boom (sheave overhang) bending"].detail
    assert by_name["boom (sheave overhang) deflection"].status is CheckStatus.FAIL
    # Both deflections the docstring quotes, and the couple's contribution — which is
    # the difference between them and is the sentence's whole point.
    tip = float(
        re.search(r"deflection ([\d.]+)", by_name["boom (load at tip) deflection"].detail).group(1)
    )
    overhung = float(
        re.search(
            r"deflection ([\d.]+)", by_name["boom (sheave overhang) deflection"].detail
        ).group(1)
    )
    _assert_narrates(
        "davit_sheave_overhang.py",
        tip,
        overhung,
        overhung - tip,
        by_name["boom (load at tip) bending"].safety_factor,
        by_name["boom (sheave overhang) bending"].safety_factor,
        float(
            re.search(r"limit ([\d.]+)", by_name["boom (load at tip) deflection"].detail).group(1)
        ),
    )
    assert "deflection 8.071" in by_name["boom (sheave overhang) deflection"].detail
    assert card.status is CheckStatus.FAIL


def test_test_blind_example_sizes_the_plate_through_the_pack():
    namespace = runpy.run_path(str(_EXAMPLES / "test_blind_sizing.py"))
    card = namespace["screen_test_blind"]()
    by_name = {e.name: e for e in card.entries}
    # The gasketed (simply-supported) blind at 12 mm fails both screens;
    # 16 mm passes both, each entry citing the plate theory it ran.
    assert by_name["12 mm blind plate bending"].status is CheckStatus.FAIL
    assert "safety factor 1.21" in by_name["12 mm blind plate bending"].detail
    assert by_name["12 mm blind flatness"].status is CheckStatus.FAIL
    assert "deflection 1.932" in by_name["12 mm blind flatness"].detail
    assert by_name["16 mm blind plate bending"].passed
    assert "safety factor 2.15" in by_name["16 mm blind plate bending"].detail
    assert by_name["16 mm blind flatness"].passed
    assert by_name["16 mm blind flatness"].reference == "Timoshenko plate theory"
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered("test_blind_sizing.py", namespace)


def test_dock_edge_example_is_governed_by_back_span_uplift():
    namespace = runpy.run_path(str(_EXAMPLES / "dock_edge_overhang.py"))
    card = namespace["screen_dock_edge"]()
    by_name = {e.name: e for e in card.entries}
    # Bending clears comfortably; the governing movement is the back span
    # bowing UP (4.20 mm, beating the 3.77 mm tip drop at this short
    # overhang) past the 3 mm deck flatness limit.
    assert by_name["dock edge bending"].passed
    assert "safety factor 2.86" in by_name["dock edge bending"].detail
    assert by_name["dock edge deflection"].status is CheckStatus.FAIL
    assert "deflection 4.203" in by_name["dock edge deflection"].detail
    assert card.status is CheckStatus.FAIL

    # The two deflection extremes Roark gives for this load case, as the docstring
    # states them: the screen reports the uplift because at c = 0.15·L it is the larger.
    member_section = namespace["CrossSection"].hollow_rectangular(
        width=Quantity.parse("80 mm"),
        height=Quantity.parse("120 mm"),
        wall_thickness=Quantity.parse("4 mm"),
    )
    from anvilate.standards import default_materials_db

    stiffness = (
        default_materials_db().get("ASTM-A36").elastic_modulus.quantity.to("MPa").magnitude
        * member_section.second_moment.to("mm**4").magnitude
    )
    load = namespace["PALLET"].to("N").magnitude
    span = namespace["BACK_SPAN"].to("mm").magnitude
    overhang = namespace["OVERHANG"].to("mm").magnitude
    tip_drop = load * overhang**2 * (span + overhang) / (3.0 * stiffness)
    uplift = load * overhang * span**2 / (9.0 * math.sqrt(3.0) * stiffness)
    assert uplift > tip_drop, "the page's point is that the back span wins at this overhang"
    reported = float(
        re.search(r"deflection ([\d.]+)", by_name["dock edge deflection"].detail).group(1)
    )
    assert reported == pytest.approx(uplift, abs=0.005)
    _assert_narrates(
        "dock_edge_overhang.py",
        tip_drop,
        uplift,
        by_name["dock edge bending"].safety_factor,
    )


def test_machine_foot_example_catches_the_smeared_footprint():
    namespace = runpy.run_path(str(_EXAMPLES / "machine_foot_on_panel.py"))
    card = namespace["screen_machine_foot"]()
    by_name = {e.name: e for e in card.entries}
    # The same 5 kN: smeared it screens comfortably green; on its true
    # 100 mm pad it concentrates 4.4x the bending and flips both checks.
    assert by_name["smeared over the panel bending"].passed
    assert "safety factor 6.26" in by_name["smeared over the panel bending"].detail
    assert by_name["smeared over the panel deflection"].passed
    assert by_name["declared 100 mm pad bending"].status is CheckStatus.FAIL
    assert "safety factor 1.41" in by_name["declared 100 mm pad bending"].detail
    # The smeared pressure the docstring quotes, and both bending factors.
    panel = namespace["PANEL"].to("mm").magnitude
    _assert_narrates(
        "machine_foot_on_panel.py",
        by_name["smeared over the panel bending"].safety_factor,
        by_name["declared 100 mm pad bending"].safety_factor,
        float(
            re.search(
                r"deflection ([\d.]+)", by_name["smeared over the panel deflection"].detail
            ).group(1)
        ),
        float(
            re.search(
                r"deflection ([\d.]+)", by_name["declared 100 mm pad deflection"].detail
            ).group(1)
        ),
        namespace["FOOT_LOAD"] / panel**2,
    )
    assert by_name["declared 100 mm pad deflection"].status is CheckStatus.FAIL
    assert "deflection 3.433" in by_name["declared 100 mm pad deflection"].detail
    assert card.status is CheckStatus.FAIL


def test_manway_lid_example_flips_on_the_edge_fixity_assumption():
    namespace = runpy.run_path(str(_EXAMPLES / "manway_lid_fixity.py"))
    card = namespace["screen_manway_lid"]()
    by_name = {e.name: e for e in card.entries}
    # Clamped the lid screens comfortably; modeled honestly as gasketed
    # (simply supported) it deflects (5+nu)/(1+nu) = 4.08x more and busts the
    # gasket flatness limit, while strength still passes.
    assert by_name["welded rim (clamped) bending"].passed
    assert "safety factor 3.84" in by_name["welded rim (clamped) bending"].detail
    assert by_name["welded rim (clamped) flatness"].passed
    assert "deflection 0.771" in by_name["welded rim (clamped) flatness"].detail
    # The two ratios between the edge conditions that the docstring writes as closed
    # forms in Poisson's ratio, computed from the two screens themselves.
    clamped_bow = float(
        re.search(r"deflection ([\d.]+)", by_name["welded rim (clamped) flatness"].detail).group(1)
    )
    gasketed_bow = float(
        re.search(
            r"deflection ([\d.]+)", by_name["gasketed rim (simply supported) flatness"].detail
        ).group(1)
    )
    _assert_narrates(
        "manway_lid_fixity.py",
        clamped_bow,
        gasketed_bow,
        gasketed_bow / clamped_bow,
        by_name["welded rim (clamped) bending"].safety_factor
        / by_name["gasketed rim (simply supported) bending"].safety_factor,
        by_name["welded rim (clamped) bending"].safety_factor,
        by_name["gasketed rim (simply supported) bending"].safety_factor,
    )
    assert by_name["gasketed rim (simply supported) bending"].passed
    assert "safety factor 2.33" in by_name["gasketed rim (simply supported) bending"].detail
    assert by_name["gasketed rim (simply supported) flatness"].status is CheckStatus.FAIL
    assert "deflection 3.145" in by_name["gasketed rim (simply supported) flatness"].detail
    assert card.status is CheckStatus.FAIL


def test_access_cover_example_is_governed_by_stiffness_not_strength():
    namespace = runpy.run_path(str(_EXAMPLES / "access_cover_sizing.py"))
    card = namespace["screen_access_cover"]()
    by_name = {e.name: e for e in card.entries}
    # 6 mm clears the strength screen (SF 2.31) but bows past b/250; 8 mm
    # fixes it — stress falls with t^2 but deflection with t^3.
    assert by_name["6 mm cover bending"].passed
    assert "safety factor 2.31" in by_name["6 mm cover bending"].detail
    assert by_name["6 mm cover flatness"].status is CheckStatus.FAIL
    assert "deflection 2.499" in by_name["6 mm cover flatness"].detail
    assert by_name["8 mm cover bending"].passed
    assert by_name["8 mm cover flatness"].passed
    assert "deflection 1.054" in by_name["8 mm cover flatness"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered("access_cover_sizing.py", namespace)


def test_flywheel_example_moves_the_twist_mode_with_shaft_diameter():
    namespace = runpy.run_path(str(_EXAMPLES / "flywheel_torsional_mode.py"))
    card = namespace["screen_flywheel_drive"]()
    by_name = {e.name: e for e in card.entries}
    # The as-drawn stub's twist mode sits dead on the 3000 rpm torque ripple;
    # a 25% shaft upsize (J ~ d^4, f ~ d^2) moves it 56% and clears the floor.
    assert by_name["Ø20 shaft as drawn"].status is CheckStatus.FAIL
    assert "fundamental 50.5 Hz" in by_name["Ø20 shaft as drawn"].detail
    assert by_name["Ø25 shaft upsized"].passed
    assert "fundamental 78.8 Hz" in by_name["Ø25 shaft upsized"].detail
    assert card.status is CheckStatus.FAIL

    # The flywheel inertia, and the two ratios the upsize buys: J goes as d⁴ and the
    # frequency as its root, which is the sentence the example exists to make.
    polar = [
        namespace["polar_second_moment_solid"](diameter=Quantity.parse(diameter))
        .to("mm**4")
        .magnitude
        for _label, diameter in namespace["_SHAFTS"]
    ]
    _assert_narrates_rendered(
        "flywheel_torsional_mode.py",
        namespace,
        namespace["FLYWHEEL"].to("kg*m**2").magnitude,
        polar[1] / polar[0],
        math.sqrt(polar[1] / polar[0]),
    )


def test_pump_beam_example_fails_only_the_modal_dimension():
    namespace = runpy.run_path(str(_EXAMPLES / "pump_mezzanine_beam.py"))
    card = namespace["screen_pump_beam"]()
    by_name = {e.name: e for e in card.entries}
    # One declaration yields all three dimensions: statically bulletproof
    # (SF 9.27, 2.1 mm inside L/360), yet the fundamental idles at ~80% of
    # the 1450 rpm forcing frequency and the card fails on resonance alone.
    assert by_name["pump beam bending"].passed
    assert "safety factor 9.27" in by_name["pump beam bending"].detail
    assert by_name["pump beam deflection"].passed
    assert "deflection 2.106" in by_name["pump beam deflection"].detail
    assert by_name["pump beam resonance"].status is CheckStatus.FAIL
    assert "fundamental 23.9 Hz" in by_name["pump beam resonance"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered(
        "pump_mezzanine_beam.py",
        namespace,
        # The 20%-over-1450-rpm floor the screen is run against.
        namespace["MIN_FREQUENCY"].to("Hz").magnitude,
    )


def test_fan_deck_example_rescues_resonance_with_end_fixity():
    namespace = runpy.run_path(str(_EXAMPLES / "fan_deck_resonance.py"))
    card = namespace["screen_fan_deck"]()
    by_name = {e.name: e for e in card.entries}
    # Simply supported the deck's first mode sits below the 1450 rpm fan;
    # welding the ends swaps the eigenvalue pi^2 -> 22.37 and clears the
    # 29 Hz floor with the same steel.
    assert by_name["on clip angles (simply supported)"].status is CheckStatus.FAIL
    assert "fundamental 17.0 Hz" in by_name["on clip angles (simply supported)"].detail
    assert by_name["ends welded to headers (fixed-fixed)"].passed
    assert "fundamental 38.6 Hz" in by_name["ends welded to headers (fixed-fixed)"].detail
    assert card.status is CheckStatus.FAIL

    # The eigenvalue the docstring names and the jump it buys, both from the module's
    # own constants rather than from the two frequencies printed above.
    from anvilate.analysis import dynamics as _dynamics

    _assert_narrates_rendered(
        "fan_deck_resonance.py",
        namespace,
        _dynamics._LAMBDA_SQ_FIXED_FIXED,
        _dynamics._LAMBDA_SQ_FIXED_FIXED / _dynamics._LAMBDA_SQ_SIMPLY_SUPPORTED,
        # The 20%-over-running-speed floor the two modes are screened against, and the
        # 1450 rpm the floor is 20% over — the forcing frequency the paragraph opens on.
        namespace["MIN_FREQUENCY"].to("Hz").magnitude,
        namespace["MIN_FREQUENCY"].to("Hz").magnitude / 1.2,
    )


def test_retaining_wall_example_catches_the_unconservative_shortcut():
    namespace = runpy.run_path(str(_EXAMPLES / "retaining_wall_post.py"))
    card = namespace["screen_retaining_post"]()
    by_name = {e.name: e for e in card.entries}
    # The resultant-at-centroid shortcut reproduces the fixed-end moment exactly,
    # so both bending screens agree and pass...
    assert by_name["soldier post bending"].passed
    assert by_name["resultant-at-centroid bending"].passed
    # ...but it under-predicts the tip deflection by 26% (w0*L^4/40.5EI vs /30EI):
    # the shortcut reports a false green while the declared triangle fails L/180.
    assert by_name["resultant-at-centroid deflection"].passed
    assert by_name["soldier post deflection"].status is CheckStatus.FAIL
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered(
        "retaining_wall_post.py",
        namespace,
        # The L/180 cantilever limit the prose quotes.
        namespace["DEFLECTION_LIMIT"].to("mm").magnitude,
    )


def test_plenum_panel_example_hears_the_blower_only_through_the_modal_screen():
    namespace = runpy.run_path(str(_EXAMPLES / "plenum_access_panel.py"))
    card = namespace["screen_plenum_panel"]()
    by_name = {e.name: e for e in card.entries}
    # Statically the clipped panel is nowhere near working hard...
    assert by_name["clipped rim (simply supported) plate bending"].passed
    assert by_name["clipped rim (simply supported) flatness"].passed
    # ...but its first mode sits inside the blade-pass band, and only the
    # min_frequency floor sees it; welding the rim lifts the fundamental 1.9x.
    resonance = by_name["clipped rim (simply supported) resonance"]
    assert resonance.status is CheckStatus.FAIL
    assert "fundamental 108.3 Hz vs required minimum 120.0 Hz" in resonance.detail
    welded = by_name["welded rim (clamped) resonance"]
    assert welded.passed
    assert "fundamental 205.5 Hz" in welded.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered("plenum_access_panel.py", namespace)


def test_sight_port_blind_example_fails_the_passing_blind_on_the_declared_hole():
    namespace = runpy.run_path(str(_EXAMPLES / "sight_port_blind.py"))
    card = namespace["screen_sight_port_blind"]()
    by_name = {e.name: e for e in card.entries}
    # The solid 16 mm blind passes the hydro screen...
    assert by_name["16 mm solid blind plate bending"].passed
    assert "safety factor 2.15" in by_name["16 mm solid blind plate bending"].detail
    # ...but the declared O80 sight port concentrates hoop bending at its free
    # edge (1.77x) and the same blind fails strength.
    ported = by_name["16 mm blind with port plate bending"]
    assert ported.status is CheckStatus.FAIL
    assert "safety factor 1.22" in ported.detail
    # The stress concentration the free hole edge produces, which is the ratio of the
    # two bending factors — the page's "1.77x" and nothing computed it.
    _assert_narrates(
        "sight_port_blind.py",
        by_name["16 mm solid blind plate bending"].safety_factor / ported.safety_factor,
        *(entry.safety_factor for entry in card.entries if entry.safety_factor is not None),
        *(
            float(re.search(r"deflection ([\d.]+)", entry.detail).group(1))
            for entry in card.entries
            if entry.safety_factor is None
        ),
    )
    assert by_name["16 mm blind with port flatness"].passed
    # One size up clears both screens again.
    assert by_name["20 mm blind with port plate bending"].passed
    assert "safety factor 1.90" in by_name["20 mm blind with port plate bending"].detail
    assert by_name["20 mm blind with port flatness"].passed
    assert card.status is CheckStatus.FAIL


def test_cam_spring_example_fails_the_speed_up_on_surge_alone():
    namespace = runpy.run_path(str(_EXAMPLES / "cam_return_spring.py"))
    card = namespace["screen_cam_return_spring"]()
    by_name = {e.name: e for e in card.entries}
    # The wire stress never changes with machine speed...
    assert by_name["return spring wire shear"].passed
    assert "safety factor 2.00" in by_name["return spring wire shear"].detail
    # ...but the coil's own 139.7 Hz surge mode is 28 cam orders up at
    # 300 rpm and only 7 at 1200 — the speed-up fails on surge alone.
    assert by_name["coil surge at 300 rpm"].passed
    assert by_name["coil surge at 1200 rpm"].status is CheckStatus.FAIL
    assert "fundamental 139.7 Hz" in by_name["coil surge at 1200 rpm"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered("cam_return_spring.py", namespace)


def test_hub_heating_example_sizes_the_oven_not_just_the_fit():
    namespace = runpy.run_path(str(_EXAMPLES / "hub_heating_for_assembly.py"))
    card = namespace["screen_hub_heating"]()
    by_name = {e.name: e for e in card.entries}
    # The 150 degC bench oven opens the O40 bore 61 um — past the 59 um
    # interference by 2 um, which is how hubs seize half-way on; the fit
    # plus the 25 um slip allowance needs 84 um (a ~199 degC setpoint).
    bench = by_name["bench oven at 150 degC bore opening"]
    assert bench.status is CheckStatus.FAIL
    assert "opens 61 um vs required 84 um" in bench.detail
    furnace = by_name["furnace at 250 degC bore opening"]
    assert furnace.passed
    assert "opens 108 um" in furnace.detail
    assert "setpoint needed 199 degC" in furnace.detail
    assert card.status is CheckStatus.FAIL


def test_hydraulic_cylinder_example_catches_the_misused_thin_wall_form():
    namespace = runpy.run_path(str(_EXAMPLES / "hydraulic_cylinder_wall.py"))
    card = namespace["screen_cylinder_barrel"]()
    by_name = {e.name: e for e in card.entries}
    # The membrane shortcut at r/t = 2.5 used to read 150 MPa and pass. The scope is now
    # enforced, so the example demonstrates the refusal instead of a number to distrust.
    thin = by_name["thin-wall membrane (r/t 2.5)"]
    assert thin.status is CheckStatus.NOT_EVALUATED
    assert "below the r/t >= 10 scope" in thin.detail
    # The margin the membrane formula used to report, which is the docstring's whole
    # point: the number that looked comfortable before the scope guard existed.
    from anvilate.standards import default_materials_db

    yield_strength = (
        default_materials_db().get(namespace["STEEL"]).yield_strength.quantity.to("MPa").magnitude
    )
    membrane = (
        namespace["PRESSURE"].to("MPa").magnitude
        * namespace["BORE_RADIUS"].to("mm").magnitude
        / namespace["WALL"].to("mm").magnitude
    )
    _assert_narrates(
        "hydraulic_cylinder_wall.py",
        yield_strength / membrane,
        by_name["Lame bore intensity"].safety_factor,
    )
    # ...but the exact Lame bore Tresca intensity (185 hoop on -60 radial)
    # works the bore at 245 MPa and fails the same screen.
    lame = by_name["Lame bore intensity"]
    assert lame.status is CheckStatus.FAIL
    assert "safety factor 1.70" in lame.detail
    assert card.status is CheckStatus.FAIL


def test_off_center_post_example_catches_the_p_delta_feedback():
    namespace = runpy.run_path(str(_EXAMPLES / "off_center_post_load.py"))
    card = namespace["screen_off_center_post"]()
    by_name = {e.name: e for e in card.entries}
    # Plain superposition squeaks past the screen...
    naive = by_name["superposition (no P-delta)"]
    assert naive.passed
    assert "safety factor 2.03" in naive.detail
    # ...but at 60% of Euler the P-delta feedback amplifies the bending 2.88x
    # and the exact secant stress nearly reaches yield.
    # The amplification itself: the bending term of the secant stress over the bending
    # term of the superposition stress, both from the library rather than the formula.
    axial = namespace["LOAD"].to("N").magnitude / namespace["AREA"].to("mm**2").magnitude
    modulus = namespace["default_materials_db"]().get(namespace["STEEL"]).elastic_modulus.quantity
    exact = (
        namespace["secant_column_max_stress"](
            load=namespace["LOAD"],
            eccentricity=namespace["ECCENTRICITY"],
            area=namespace["AREA"],
            second_moment=namespace["SECOND_MOMENT"],
            extreme_fiber=namespace["EXTREME_FIBER"],
            length=namespace["LENGTH"],
            elastic_modulus=modulus,
        )
        .to("MPa")
        .magnitude
    )
    bending = (
        namespace["LOAD"].to("N").magnitude
        * namespace["ECCENTRICITY"].to("mm").magnitude
        * namespace["EXTREME_FIBER"].to("mm").magnitude
        / namespace["SECOND_MOMENT"].to("mm**4").magnitude
    )
    _assert_narrates(
        "off_center_post_load.py",
        (exact - axial) / bending,
        naive.safety_factor,
        by_name["secant formula (exact)"].safety_factor,
    )
    secant = by_name["secant formula (exact)"]
    assert secant.status is CheckStatus.FAIL
    assert "safety factor 1.04" in secant.detail
    assert card.status is CheckStatus.FAIL


def test_guide_spring_buckling_example_folds_past_the_working_stroke():
    namespace = runpy.run_path(str(_EXAMPLES / "guide_spring_buckling.py"))
    card = namespace["screen_guide_spring_buckling"]()
    by_name = {e.name: e for e in card.entries}
    # The wire-stress screen is comfortable at the working load...
    shear = by_name["guide spring wire shear"]
    assert shear.passed
    assert "safety factor 2.00" in shear.detail
    # ...but the 60 mm stroke drives the slender coil past its 45 mm critical
    # buckling deflection, so it folds sideways and the screen FAILs.
    # The Shigley threshold √C₂′ the docstring writes as 2.63, recovered from the
    # library's own criterion: it is the effective slenderness at which a coil stops
    # being absolutely stable, so bisecting on free length finds it.
    from anvilate.analysis import helical_spring_buckling

    end_factor = namespace["SPRING_END_PARALLEL_PLATES"]
    coil = namespace["COIL"].to("mm").magnitude
    low, high = 10.0, 1000.0
    for _ in range(200):
        middle = 0.5 * (low + high)
        stable = (
            helical_spring_buckling(
                free_length=Quantity(magnitude=middle, unit="mm"),
                mean_coil_diameter=namespace["COIL"],
                end_condition_constant=end_factor,
                elastic_modulus=namespace["ELASTIC_MODULUS"],
                shear_modulus=namespace["SHEAR_MODULUS"],
            ).critical_deflection
            is None
        )
        low, high = (middle, high) if stable else (low, middle)
    _assert_narrates("guide_spring_buckling.py", end_factor * low / coil)
    buckling = by_name["guide spring buckling"]
    assert buckling.status is CheckStatus.FAIL
    assert "60.000 mm vs limit 45.418 mm" in buckling.detail
    assert card.status is CheckStatus.FAIL


def test_frame_member_torsion_example_collapses_when_the_seam_is_left_open():
    namespace = runpy.run_path(str(_EXAMPLES / "frame_member_torsion.py"))
    card = namespace["screen_frame_member_torsion"]()
    by_name = {e.name: e for e in card.entries}
    # Closed into a box tube the wall shear is a comfortable SF 4.35...
    closed = by_name["closed box wall shear"]
    assert closed.passed
    assert "safety factor 4.35" in closed.detail
    # ...but the same wall left open (unwelded seam) carries ~20x the shear and
    # blows past the allowable -> the assembly FAILs.
    opened = by_name["open seam wall shear"]
    assert opened.status is CheckStatus.FAIL
    assert "safety factor 0.21" in opened.detail
    assert card.status is CheckStatus.FAIL


def _thread_area(namespace: dict, pitch_factor: float) -> float:
    """The ISO 898 tensile stress area the bolt example's docstring writes out, in mm^2."""
    diameter = namespace["NOMINAL_DIAMETER"].to("mm").magnitude
    reduced = diameter - pitch_factor * namespace["PITCH"].to("mm").magnitude
    return (
        namespace["circular_area"](namespace["Quantity"].parse(f"{reduced} mm"))
        .to("mm**2")
        .magnitude
    )


def test_bolt_tension_thread_area_example_fails_on_the_real_area():
    namespace = runpy.run_path(str(_EXAMPLES / "bolt_tension_thread_area.py"))
    card = namespace["screen_bolt_tension"]()
    by_name = {e.name: e for e in card.entries}
    # Spread over the nominal shank area the tension looks fine (SF 1.73)...
    shank = by_name["shank-area tension (nominal)"]
    assert shank.passed
    assert "safety factor 1.73" in shank.detail
    # ...but on the ISO 898 tensile stress area through the threads -- where the
    # bolt actually fails -- the same load is under the 1.5 requirement (SF 1.29).
    # The ISO 898 pitch factor the docstring writes into its formula, from the module
    # that applies it.
    from anvilate.analysis import fastener as _fastener

    _assert_narrates(
        "bolt_tension_thread_area.py",
        _fastener._TENSILE_AREA_PITCH_FACTOR,
        by_name["tensile-area tension (threads)"].safety_factor,
        # The tensile stress area itself, which the docstring writes out as a formula and
        # a number: the library's own circular area at the pitch-reduced diameter.
        # `Quantity` refuses a scalar product, so the pitch reduction is done in the
        # millimetres both quantities are written in.
        _thread_area(namespace, _fastener._TENSILE_AREA_PITCH_FACTOR),
    )
    thread = by_name["tensile-area tension (threads)"]
    assert thread.status is CheckStatus.FAIL
    assert "safety factor 1.29" in thread.detail
    assert card.status is CheckStatus.FAIL


def test_conveyor_bearing_life_example_needs_the_heavy_bearing():
    namespace = runpy.run_path(str(_EXAMPLES / "conveyor_bearing_life.py"))
    card = namespace["screen_pulley_bearing"]()
    by_name = {e.name: e for e in card.entries}
    # The bearing that fits the shaft lasts only a quarter of the 30,000 h target.
    light = by_name["6208 (light)"]
    assert light.status is CheckStatus.FAIL
    assert "safety factor 0.25" in light.detail
    # Even a medium upsize falls short (SF 0.73)...
    medium = by_name["6308 (medium)"]
    assert medium.status is CheckStatus.FAIL
    assert "safety factor 0.73" in medium.detail
    assert card.status is CheckStatus.FAIL
    # ...only the heavy bearing clears it, with a comfortable life margin.
    heavy = by_name["6310 (heavy)"]
    assert heavy.passed
    assert "safety factor 2.28" in heavy.detail

    # The lives in hours the docstring quotes for the light and medium bearings.
    _assert_narrates(
        "conveyor_bearing_life.py",
        *(
            namespace["life_hours"](rating).to("hour").magnitude
            for _designation, rating in namespace["CANDIDATES"][:2]
        ),
    )


def test_geared_shaft_example_fails_on_combined_loading():
    namespace = runpy.run_path(str(_EXAMPLES / "geared_shaft_sizing.py"))
    card = namespace["screen_geared_shaft"]()
    by_name = {e.name: e for e in card.entries}
    # Sized on torque alone the 30 mm shaft looks fine (SF 2.14)...
    torsion = by_name["torsion-only screen @ 30 mm"]
    assert torsion.passed
    assert "safety factor 2.14" in torsion.detail
    # ...but bending and torsion together bust the 2.0 requirement (SF 1.76).
    combined = by_name["combined bending+torsion @ 30 mm"]
    assert combined.status is CheckStatus.FAIL
    assert "safety factor 1.76" in combined.detail
    assert card.status is CheckStatus.FAIL
    # The 35 mm upsize clears the combined check (SF 2.80).
    upsized = by_name["combined bending+torsion @ 35 mm"]
    assert upsized.passed
    assert "safety factor 2.80" in upsized.detail
    # The combined sizing inverse names the ~31.3 mm floor between them.
    floor = namespace["combined_diameter_floor"]()
    assert floor.to("mm").magnitude == pytest.approx(31.30, rel=1e-3)
    _assert_narrates_computed("geared_shaft_sizing.py", namespace)


def test_tapped_hole_engagement_example_strips_the_soft_threads():
    namespace = runpy.run_path(str(_EXAMPLES / "tapped_hole_engagement.py"))
    card = namespace["screen_tapped_hole"]()
    by_name = {e.name: e for e in card.entries}
    # The steel bolt's own threads clear one diameter of engagement (SF 2.16)...
    steel = by_name["steel bolt threads @ 1*d"]
    assert steel.passed
    assert "safety factor 2.16" in steel.detail
    # The two thread-strip coefficients the docstring writes into its areas.
    from anvilate.analysis import fastener as _fastener

    _assert_narrates(
        "tapped_hole_engagement.py",
        _fastener._EXTERNAL_STRIP_COEFFICIENT,
        _fastener._INTERNAL_STRIP_COEFFICIENT,
        steel.safety_factor,
        *(entry.safety_factor for entry in card.entries if entry.name.startswith("aluminium")),
    )
    # ...but the soft aluminium tapped hole strips first -- one diameter busts the
    # 2.0 requirement (SF 1.29) -> the joint FAILs.
    alum_short = by_name["aluminium hole threads @ 1*d"]
    assert alum_short.status is CheckStatus.FAIL
    assert "safety factor 1.29" in alum_short.detail
    assert card.status is CheckStatus.FAIL
    # Two diameters of engagement halves the stripping stress and recovers it.
    alum_deep = by_name["aluminium hole threads @ 2*d"]
    assert alum_deep.passed
    assert "safety factor 2.58" in alum_deep.detail


def test_coupling_key_example_passes_shear_but_fails_bearing():
    namespace = runpy.run_path(str(_EXAMPLES / "coupling_key_sizing.py"))
    card = namespace["screen_coupling_key"]()
    by_name = {e.name: e for e in card.entries}
    # Sized on shear, the 10 mm key clears the shear screen (SF 1.52)...
    shear = by_name["key shear at 10 mm"]
    assert shear.passed
    assert "safety factor 1.52" in shear.detail
    # ...but a parallel key fails in bearing first -> the side stress busts the
    # 1.5 requirement (SF 0.84) and the assembly FAILs.
    bearing = by_name["key bearing at 10 mm"]
    assert bearing.status is CheckStatus.FAIL
    assert "safety factor 0.84" in bearing.detail
    assert card.status is CheckStatus.FAIL
    # The sizing inverse confirms bearing governs and needs ~18 mm.
    req = namespace["required_key_length"]()
    assert req.governing_mode == "bearing"
    assert req.required_length.to("mm").magnitude == pytest.approx(17.778, rel=1e-3)
    # The tangential force the docstring sizes the intuitive way, F = 2T/d, in kilonewtons.
    _assert_narrates(
        "coupling_key_sizing.py",
        2 * namespace["TORQUE"].to("N*m").magnitude / namespace["SHAFT"].to("m").magnitude / 1000.0,
    )


def test_beam_section_sizing_example_picks_the_section_above_the_floor():
    namespace = runpy.run_path(str(_EXAMPLES / "beam_section_sizing.py"))
    # The required section modulus is the floor a section must clear.
    floor = namespace["floor_section_modulus"]()
    assert floor.to("mm**3").magnitude == pytest.approx(72727.3, rel=1e-4)
    card = namespace["screen_beam_sections"]()
    by_name = {e.name: e for e in card.entries}
    # The 80x120x5 box (Z ~ 62,600 < floor) misses the 1.5 margin...
    small = by_name["80x120x5 box bending"]
    assert small.status is CheckStatus.FAIL
    assert "safety factor 1.29" in small.detail
    # ...the 100x140x6 box (Z ~ 107,000 > floor) clears it comfortably.
    large = by_name["100x140x6 box bending"]
    assert large.passed
    assert "safety factor 2.21" in large.detail
    assert card.status is CheckStatus.FAIL

    # The floor and both candidates' section moduli, which are the docstring's argument.
    _assert_narrates(
        "beam_section_sizing.py",
        floor.to("mm**3").magnitude,
        *(
            section.section_modulus.to("mm**3").magnitude
            for section in namespace["CANDIDATES"].values()
        ),
    )


def test_drive_shaft_sizing_example_fails_when_sized_on_the_mean_torque():
    namespace = runpy.run_path(str(_EXAMPLES / "drive_shaft_sizing.py"))
    on_mean, on_design = namespace["sizing_floors"]()
    # Sizing on the mean torque understates the shaft the peak needs.
    assert on_mean.to("mm").magnitude == pytest.approx(30.21, rel=1e-3)
    assert on_design.to("mm").magnitude == pytest.approx(38.06, rel=1e-3)
    card = namespace["screen_drive_shaft"]()
    by_name = {e.name: e for e in card.entries}
    # Under the service-factored peak the mean-sized 31 mm shaft misses 2.0...
    mean = by_name["mean-sized 31 mm shaft shear"]
    assert mean.status is CheckStatus.FAIL
    assert "safety factor 1.08" in mean.detail
    # ...the design-sized 40 mm shaft clears it.
    design = by_name["design-sized 40 mm shaft shear"]
    assert design.passed
    assert "safety factor 2.32" in design.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("drive_shaft_sizing.py", namespace)


def test_lineshaft_critical_speed_example_resonates_only_when_combined():
    namespace = runpy.run_path(str(_EXAMPLES / "lineshaft_critical_speed.py"))
    card = namespace["screen_lineshaft"]()
    by_name = {e.name: e for e in card.entries}
    # Each pulley checked alone clears the 31.2 Hz resonance floor...
    assert by_name["pulley A alone"].passed
    assert by_name["pulley B alone"].passed
    # ...but the Dunkerley-combined critical speed drops below it -> FAIL.
    combined = by_name["both (Dunkerley)"]
    assert combined.status is CheckStatus.FAIL
    assert "28.8 Hz" in combined.detail
    assert card.status is CheckStatus.FAIL


def test_floor_beam_serviceability_example_is_governed_by_deflection():
    namespace = runpy.run_path(str(_EXAMPLES / "floor_beam_serviceability.py"))
    card = namespace["screen_floor_beam"]()
    by_name = {e.name: e for e in card.entries}
    # The beam is comfortably strong (SF 1.71 in bending)...
    bending = by_name["mid-span bending"]
    assert bending.passed
    assert "safety factor 1.71" in bending.detail
    # ...but too flexible: it sags past the L/360 = 16.67 mm limit -> FAIL.
    deflection = by_name["mid-span deflection (L/360)"]
    assert deflection.status is CheckStatus.FAIL
    assert "18.095 mm vs limit 16.667 mm" in deflection.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered("floor_beam_serviceability.py", namespace)


def test_bracket_weld_sizing_example_fails_the_default_fillet():
    namespace = runpy.run_path(str(_EXAMPLES / "bracket_weld_sizing.py"))
    # The load and length need about an 8 mm leg at the 2.0 margin.
    assert namespace["required_leg"]().to("mm").magnitude == pytest.approx(8.129, rel=1e-3)
    card = namespace["screen_bracket_weld"]()
    by_name = {e.name: e for e in card.entries}
    # The shop-default 5 mm fillet misses the 2.0 requirement (SF 1.23)...
    drawn = by_name["5 mm fillet (as drawn) throat shear"]
    assert drawn.status is CheckStatus.FAIL
    assert "safety factor 1.23" in drawn.detail
    # ...the revised 10 mm fillet clears it.
    revised = by_name["10 mm fillet (revised) throat shear"]
    assert revised.passed
    assert "safety factor 2.46" in revised.detail
    assert card.status is CheckStatus.FAIL

    # The throat factor the docstring writes into its arithmetic, from the module.
    from anvilate.analysis.weld import FILLET_THROAT_FACTOR

    _assert_narrates(
        "bracket_weld_sizing.py",
        FILLET_THROAT_FACTOR,
        drawn.safety_factor,
        revised.safety_factor,
    )


def test_drivetrain_shaft_twist_example_is_governed_by_stiffness():
    namespace = runpy.run_path(str(_EXAMPLES / "drivetrain_shaft_twist.py"))
    card = namespace["screen_drivetrain_shaft"]()
    by_name = {e.name: e for e in card.entries}
    # The shaft is comfortably strong in torsion (SF 2.88)...
    shear = by_name["torsional shear"]
    assert shear.passed
    assert "safety factor 2.88" in shear.detail
    # ...but it winds up past the 0.25 deg/ft positioning limit -> FAIL.
    twist = by_name["shaft twist (0.25 deg/ft)"]
    assert twist.status is CheckStatus.FAIL
    assert "safety factor 0.73" in twist.detail
    assert card.status is CheckStatus.FAIL

    # The twist and the limit it is judged against, in degrees: the safety factor is
    # their ratio and neither number is written down anywhere else.
    limit = namespace["TWIST_LIMIT_PER_FOOT"] * namespace["LENGTH"].to("ft").magnitude
    _assert_narrates(
        "drivetrain_shaft_twist.py",
        limit,
        limit / twist.safety_factor,
        twist.safety_factor,
    )


def test_winch_band_brake_example_is_sized_by_lining_pressure():
    namespace = runpy.run_path(str(_EXAMPLES / "winch_band_brake.py"))
    card = namespace["screen_winch_brake"]()
    by_name = {e.name: e for e in card.entries}
    # The wrap holds the torque with margin at the rated band tension...
    torque = by_name["hold torque"]
    assert torque.passed
    assert "safety factor 1.66" in torque.detail
    # ...but the working tension crushes the lining on the 40 mm strap -> FAIL.
    narrow = by_name["lining pressure (40 mm band)"]
    assert narrow.status is CheckStatus.FAIL
    assert "safety factor 0.75" in narrow.detail
    assert card.status is CheckStatus.FAIL
    # A 60 mm band spreads the same tension under the allowable.
    wide = by_name["lining pressure (60 mm band)"]
    assert wide.passed
    assert "safety factor 1.12" in wide.detail

    # The lining pressure each band width develops, in MPa.
    allowable = namespace["LINING_ALLOWABLE"].to("MPa").magnitude
    _assert_narrates(
        "winch_band_brake.py",
        *(
            allowable / entry.safety_factor
            for entry in card.entries
            if entry.name.startswith("lining pressure")
        ),
        torque.safety_factor,
    )


def test_high_speed_belt_drive_example_hits_the_power_ceiling():
    namespace = runpy.run_path(str(_EXAMPLES / "high_speed_belt_drive.py"))
    card = namespace["screen_belt_drive"]()
    by_name = {e.name: e for e in card.entries}
    # Short at 3,000 rpm...
    slow = by_name["5.5 kW at 3000 rpm"]
    assert slow.status is CheckStatus.FAIL
    assert "safety factor 0.73" in slow.detail
    # ...and doubling the speed barely helps: past v* the belt carries itself.
    fast = by_name["5.5 kW at 6000 rpm"]
    assert fast.status is CheckStatus.FAIL
    assert "safety factor 0.85" in fast.detail
    # No speed works -- the belt's power ceiling sits below the demand.
    ceiling = by_name["power ceiling at v*"]
    assert ceiling.status is CheckStatus.FAIL
    assert "safety factor 0.92" in ceiling.detail
    assert card.status is CheckStatus.FAIL
    # The fix is tension rating (belt width), not rpm.
    wider = by_name["wider (700 N) belt at its v*"]
    assert wider.passed
    assert "safety factor 1.52" in wider.detail


def test_cart_drum_brake_example_has_a_rotation_direction():
    namespace = runpy.run_path(str(_EXAMPLES / "cart_drum_brake.py"))
    card = namespace["screen_cart_brake"]()
    by_name = {e.name: e for e in card.entries}
    # With the drum dragging the shoe in, the lever holds with margin...
    forward = by_name["hold, drum forward (self-energizing)"]
    assert forward.passed
    assert "safety factor 1.17" in forward.detail
    # ...but the same brake creeps when the rotation de-energizes the shoe.
    reverse = by_name["hold, drum reverse (de-energizing)"]
    assert reverse.status is CheckStatus.FAIL
    assert "safety factor 0.87" in reverse.detail
    assert card.status is CheckStatus.FAIL
    # Leverage, not self-energizing geometry, is the honest fix.
    longer = by_name["800 mm lever, drum reverse"]
    assert longer.passed
    assert "safety factor 1.16" in longer.detail


def test_crane_hook_example_fails_the_straight_beam_screen_honestly():
    namespace = runpy.run_path(str(_EXAMPLES / "crane_hook_shank.py"))
    card = namespace["screen_crane_hook"]()
    by_name = {e.name: e for e in card.entries}
    # The straight-beam formula happily passes the 50 mm shank...
    straight = by_name["bore, straight-beam screen (h=50)"]
    assert straight.passed
    assert "safety factor 2.20" in straight.detail
    # ...but curvature crowds 31% more stress onto the bore -> FAIL.
    winkler = by_name["bore, Winkler curved-beam (h=50)"]
    assert winkler.status is CheckStatus.FAIL
    assert "safety factor 1.68" in winkler.detail
    assert card.status is CheckStatus.FAIL
    # Deepening the shank passes with the honest theory.
    deeper = by_name["bore, Winkler curved-beam (h=60)"]
    assert deeper.passed
    assert "safety factor 2.14" in deeper.detail
    _assert_narrates_computed("crane_hook_shank.py", namespace)


def test_fixture_clamp_example_rides_the_belleville_plateau():
    namespace = runpy.run_path(str(_EXAMPLES / "fixture_clamp_washers.py"))
    card = namespace["screen_clamp_washers"]()
    by_name = {e.name: e for e in card.entries}
    # The shallow disc sheds half the clamp force as the joint settles -> FAIL.
    shallow = by_name["shallow disc (h/t = 0.5)"]
    assert shallow.status is CheckStatus.FAIL
    assert "safety factor 0.19" in shallow.detail
    assert card.status is CheckStatus.FAIL
    # The h/t = sqrt(2) disc rides its force plateau: 2.3% loss, 4.3x margin.
    plateau = by_name["plateau disc (h/t = sqrt(2))"]
    assert plateau.passed
    assert "safety factor 4.34" in plateau.detail


def test_winch_planetary_example_checks_teeth_before_torque():
    namespace = runpy.run_path(str(_EXAMPLES / "winch_planetary_reducer.py"))
    card = namespace["screen_winch_reducer"]()
    by_name = {e.name: e for e in card.entries}
    # The motor alone musters a quarter of the drum demand.
    direct = by_name["direct drive, drum torque"]
    assert direct.status is CheckStatus.FAIL
    assert "safety factor 0.28" in direct.detail
    # The tidy 4.5:1 needs a 37.5-tooth planet -- that set cannot be cut...
    half_tooth = by_name["4.5:1 (sun 30, ring 105), buildable"]
    assert half_tooth.status is CheckStatus.FAIL
    assert "no whole-tooth planet fits" in half_tooth.detail
    # ...and 4.7:1 cuts fine but three equally spaced planets never phase in.
    spacing = by_name["4.7:1 (sun 30, ring 110), buildable"]
    assert spacing.status is CheckStatus.FAIL
    assert "cannot assemble" in spacing.detail
    assert card.status is CheckStatus.FAIL
    # The buildable 4.6:1 assembles and clears the torque demand with margin.
    buildable = by_name["4.6:1 (sun 30, ring 108), buildable"]
    assert buildable.passed
    assert "39-tooth planets" in buildable.detail
    torque = by_name["4.6:1 (sun 30, ring 108), drum torque"]
    assert torque.passed
    assert "safety factor 1.26" in torque.detail
    # Unbuildable candidates never get a torque row -- teeth vote first.
    assert "4.5:1 (sun 30, ring 105), drum torque" not in by_name


def test_worm_hoist_example_must_self_lock_before_it_is_efficient():
    namespace = runpy.run_path(str(_EXAMPLES / "worm_hoist_selflock.py"))
    card = namespace["screen_worm_hoist"]()
    by_name = {e.name: e for e in card.entries}
    # Only the single-start worm self-locks -- and it pays in efficiency.
    single = by_name["single-start worm"]
    assert single.passed
    assert "safety factor 1.30" in single.detail
    assert "efficiency 43%" in single.detail
    # The faster multi-start worms back-drive: the load would drop on power loss.
    double = by_name["double-start worm"]
    assert double.status is CheckStatus.FAIL
    assert "efficiency 60%" in double.detail
    triple = by_name["triple-start worm"]
    assert triple.status is CheckStatus.FAIL
    assert "efficiency 69%" in triple.detail
    # A hoist that only self-locks one way overall fails the safe-hold screen.
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("worm_hoist_selflock.py", namespace)


def test_conveyor_chain_example_rejects_the_rough_small_sprocket():
    namespace = runpy.run_path(str(_EXAMPLES / "conveyor_chain_drive.py"))
    card = namespace["screen_conveyor_chain"]()
    by_name = {e.name: e for e in card.entries}
    # The cheap 11-tooth driver ripples 4% -- over twice the 2% spec.
    small = by_name["11-tooth driver"]
    assert small.status is CheckStatus.FAIL
    assert "safety factor 0.49" in small.detail
    # 13 teeth still fail; only 17 teeth clear the smoothness spec.
    assert by_name["13-tooth driver"].status is CheckStatus.FAIL
    good = by_name["17-tooth driver"]
    assert good.passed
    assert "safety factor 1.17" in good.detail
    # A drive that offers a failing sprocket overall fails.
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("conveyor_chain_drive.py", namespace)


def test_highspeed_cam_example_is_a_speed_squared_problem():
    namespace = runpy.run_path(str(_EXAMPLES / "highspeed_cam_follower.py"))
    card = namespace["screen_cam_follower"]()
    by_name = {e.name: e for e in card.entries}
    # Comfortable at 600 rpm...
    slow = by_name["SHM at 600 rpm"]
    assert slow.passed
    assert "safety factor 3.34" in slow.detail
    # ...but doubling the speed quadruples the acceleration and floats the
    # follower (the omega^2 law).
    fast = by_name["SHM at 1200 rpm"]
    assert fast.status is CheckStatus.FAIL
    assert "safety factor 0.83" in fast.detail
    # Cycloidal's smoother ends cost a higher mid-rise peak: it fails harder.
    cyc = by_name["cycloidal at 1200 rpm"]
    assert cyc.status is CheckStatus.FAIL
    assert "safety factor 0.65" in cyc.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("highspeed_cam_follower.py", namespace)


def test_engine_shaking_force_example_turns_on_the_rod_ratio():
    namespace = runpy.run_path(str(_EXAMPLES / "engine_shaking_force.py"))
    card = namespace["screen_shaking_force"]()
    by_name = {e.name: e for e in card.entries}
    # The stubby rod's secondary shake overloads the mounts.
    short = by_name["short rod (L/r = 3.5)"]
    assert short.status is CheckStatus.FAIL
    assert "safety factor 0.95" in short.detail
    # A longer rod lowers the peak and clears the mount rating.
    assert by_name["medium rod (L/r = 5.0)"].passed
    assert "safety factor 1.01" in by_name["medium rod (L/r = 5.0)"].detail
    long = by_name["long rod (L/r = 6.67)"]
    assert long.passed
    assert "safety factor 1.06" in long.detail
    # One failing option makes the overall screen fail.
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("engine_shaking_force.py", namespace)


def test_fourbar_linkage_example_needs_a_healthy_transmission_angle():
    namespace = runpy.run_path(str(_EXAMPLES / "fourbar_linkage_design.py"))
    card = namespace["screen_fourbar_linkage"]()
    by_name = {e.name: e for e in card.entries}
    # The long-coupler linkage turns but binds -- its worst transmission angle
    # falls to 21 deg, below the 45 deg floor.
    poor = by_name["long-coupler crank-rocker"]
    assert poor.status is CheckStatus.FAIL
    assert "safety factor 0.46" in poor.detail
    # Rebalanced lengths keep the transmission angle healthy through the turn.
    good = by_name["balanced crank-rocker"]
    assert good.passed
    assert "safety factor 1.07" in good.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("fourbar_linkage_design.py", namespace)


def test_multistage_reducer_example_sizes_on_delivered_torque():
    namespace = runpy.run_path(str(_EXAMPLES / "multistage_reducer_efficiency.py"))
    card = namespace["screen_reducer"]()
    by_name = {e.name: e for e in card.entries}
    # On ideal (lossless) torque the reducer clears the demand...
    ideal = by_name["ideal (lossless) output torque"]
    assert ideal.passed
    assert "safety factor 1.06" in ideal.detail
    # ...but the compounded three-stage losses drop it below the demand.
    real = by_name["real output torque (three-stage losses)"]
    assert real.status is CheckStatus.FAIL
    assert "safety factor 0.97" in real.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("multistage_reducer_efficiency.py", namespace)


def test_spanning_cable_example_has_no_tension_that_passes_both():
    namespace = runpy.run_path(str(_EXAMPLES / "spanning_cable_tension.py"))
    card = namespace["screen_cable_span"]()
    by_name = {e.name: e for e in card.entries}
    # Slack: protects the cable but sags too far.
    assert by_name["slack (6 kN): sag clearance"].status is CheckStatus.FAIL
    assert by_name["slack (6 kN): cable strength"].passed
    # Balanced: meets clearance exactly but is over the tension allowable.
    assert by_name["balanced (8 kN): sag clearance"].passed
    assert by_name["balanced (8 kN): cable strength"].status is CheckStatus.FAIL
    assert "safety factor 0.98" in by_name["balanced (8 kN): cable strength"].detail
    # Taut: clears the sag with margin but badly overloads the cable.
    assert by_name["taut (12 kN): sag clearance"].passed
    assert by_name["taut (12 kN): cable strength"].status is CheckStatus.FAIL
    # No tension clears both demands -> the window is empty, overall fail.
    assert card.status is CheckStatus.FAIL


def test_shrink_fit_at_speed_example_loses_grip_at_high_speed():
    namespace = runpy.run_path(str(_EXAMPLES / "shrink_fit_at_speed.py"))
    card = namespace["screen_shrink_fit"]()
    by_name = {e.name: e for e in card.entries}
    # Grips cold with margin...
    at_rest = by_name["at rest"]
    assert at_rest.passed
    assert "safety factor 1.67" in at_rest.detail
    # ...still holds at moderate speed, just...
    assert by_name["at 6000 rpm"].passed
    assert "safety factor 1.15" in by_name["at 6000 rpm"].detail
    # ...but the rim growth exceeds the interference at high speed: fit lost.
    fast = by_name["at 12000 rpm"]
    # The rim growth at each speed and the interference it leaves, in millimetres.
    assembly = namespace["ASSEMBLY_INTERFERENCE"].to("mm").magnitude
    remaining = {
        label: namespace["remaining_interference"](speed)
        for label, speed in namespace["SPEEDS"].items()
    }
    _assert_narrates(
        "shrink_fit_at_speed.py",
        assembly - remaining["at 6000 rpm"],
        assembly - remaining["at 12000 rpm"],
        remaining["at 6000 rpm"],
        at_rest.safety_factor,
    )
    assert fast.status is CheckStatus.FAIL
    assert "safety factor -0.40" in fast.detail
    assert card.status is CheckStatus.FAIL


def test_fracture_toughness_example_favors_toughness_over_strength():
    namespace = runpy.run_path(str(_EXAMPLES / "fracture_toughness_screen.py"))
    card = namespace["screen_fracture_toughness"]()
    by_name = {e.name: e for e in card.entries}
    # The high-strength (brittle) steel's critical crack barely exceeds the
    # detectable flaw size -> fails the inspection margin.
    brittle = by_name["high-strength steel (K_IC 50)"]
    assert brittle.status is CheckStatus.FAIL
    assert "safety factor 0.50" in brittle.detail
    # The tougher steel tolerates a comfortably inspectable crack.
    tough = by_name["tough steel (K_IC 100)"]
    assert tough.passed
    # The critical crack length the brittle steel tolerates, in millimetres.
    _assert_narrates(
        "fracture_toughness_screen.py",
        # Both critical crack lengths the prose quotes, in millimetres.
        *(
            namespace["critical_crack_length"](
                fracture_toughness=toughness, remote_stress=namespace["OPERATING_STRESS"]
            )
            .to("mm")
            .magnitude
            for toughness in namespace["MATERIALS"].values()
        ),
        brittle.safety_factor,
        tough.safety_factor,
    )
    assert "safety factor 1.99" in tough.detail
    assert card.status is CheckStatus.FAIL


def test_vacuum_vessel_example_buckles_before_it_bursts():
    namespace = runpy.run_path(str(_EXAMPLES / "vacuum_vessel_buckling.py"))
    card = namespace["screen_vacuum_vessel"]()
    by_name = {e.name: e for e in card.entries}
    # The thin wall is fine for internal pressure but implodes under vacuum.
    thin = by_name["3 mm wall"]
    assert thin.status is CheckStatus.FAIL
    assert "safety factor 0.04" in thin.detail
    # 8 mm is closer but still short of the buckling margin.
    assert by_name["8 mm wall"].status is CheckStatus.FAIL
    # Only the 12 mm wall (t^3 law) clears the external-pressure buckling margin.
    thick = by_name["12 mm wall"]
    assert thick.passed
    assert "safety factor 2.53" in thick.detail

    # The collapse pressure each wall reaches, in MPa.
    _assert_narrates(
        "vacuum_vessel_buckling.py",
        *(
            namespace["cylinder_external_pressure_buckling"](
                wall_thickness=thickness,
                mean_radius=namespace["MEAN_RADIUS"],
                elastic_modulus=namespace["ELASTIC_MODULUS"],
            )
            .to("MPa")
            .magnitude
            for thickness in namespace["WALL_THICKNESSES"].values()
        ),
        by_name["8 mm wall"].safety_factor,
        thick.safety_factor,
    )
    assert card.status is CheckStatus.FAIL


def test_helical_thrust_example_lands_on_the_bearing():
    namespace = runpy.run_path(str(_EXAMPLES / "helical_gear_thrust_bearing.py"))
    card = namespace["screen_helical_thrust"]()
    by_name = {e.name: e for e in card.entries}
    # A shallow helix keeps the thrust within the bearing margin...
    shallow = by_name["15 deg helix"]
    assert shallow.passed
    assert "safety factor 2.24" in shallow.detail
    # ...but a smoother, steeper helix overruns it.
    assert by_name["30 deg helix"].status is CheckStatus.FAIL
    steep = by_name["45 deg helix"]
    assert steep.status is CheckStatus.FAIL
    assert "safety factor 0.60" in steep.detail
    assert card.status is CheckStatus.FAIL

    # The thrust each helix throws, in kilonewtons — the quantity the whole example is
    # about, and none of it appears in the entries.
    _assert_narrates(
        "helical_gear_thrust_bearing.py",
        *(
            namespace["helical_gear_axial_thrust"](
                tangential_load=namespace["TANGENTIAL_LOAD"], helix_angle=angle
            )
            .to("kN")
            .magnitude
            for angle in list(namespace["HELIX_ANGLES"].values())[:2]
        ),
        *(entry.safety_factor for entry in card.entries),
    )


def test_cable_resonance_example_tunes_off_the_forcing():
    namespace = runpy.run_path(str(_EXAMPLES / "cable_resonance_tuning.py"))
    card = namespace["screen_cable_resonance"]()
    by_name = {e.name: e for e in card.entries}
    # The low tension tunes the fundamental right onto the forcing -> resonance.
    low = by_name["40 kN"]
    assert low.status is CheckStatus.FAIL
    assert "safety factor 0.68" in low.detail
    # Tightening lifts the fundamental clear of the keep-out band.
    assert by_name["90 kN"].passed
    high = by_name["150 kN"]
    assert high.passed
    assert "safety factor 1.32" in high.detail
    # With a resonant option present, the overall screen fails.
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed(
        "cable_resonance_tuning.py",
        namespace,
        # The two fundamentals the prose quotes, in hertz. The 40 kN cable's 8.2 Hz is
        # not among them -- the prose says it sits "right onto the forcing" and leaves
        # the figure out -- and an extra no figure uses fails this check.
        *(
            namespace["fundamental"](namespace["TENSIONS"][tension]).to("Hz").magnitude
            for tension in ("90 kN", "150 kN")
        ),
    )


def test_imperfect_column_example_fails_where_euler_passes():
    namespace = runpy.run_path(str(_EXAMPLES / "imperfect_column_capacity.py"))
    card = namespace["screen_column_capacity"]()
    by_name = {e.name: e for e in card.entries}
    # The perfect-column (Euler/yield) screen waves the column through...
    perfect = by_name["Euler / perfect-column screen"]
    assert perfect.passed
    assert "safety factor 1.22" in perfect.detail
    # ...but the real imperfect column is overloaded.
    real = by_name["Perry-Robertson (real imperfection)"]
    assert real.status is CheckStatus.FAIL
    assert "safety factor 0.87" in real.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("imperfect_column_capacity.py", namespace)


def test_glass_thermal_shock_example_favors_low_expansion():
    namespace = runpy.run_path(str(_EXAMPLES / "glass_thermal_shock.py"))
    card = namespace["screen_thermal_shock"]()
    by_name = {e.name: e for e in card.entries}
    # The high-expansion soda-lime glass shatters under the quench...
    soda = by_name["soda-lime tumbler"]
    assert soda.status is CheckStatus.FAIL
    assert "safety factor 0.41" in soda.detail
    # ...but the low-expansion borosilicate survives it.
    boro = by_name["borosilicate beaker"]
    assert boro.passed
    assert "safety factor 1.26" in boro.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("glass_thermal_shock.py", namespace)


def test_machine_isolation_example_needs_a_soft_mount():
    namespace = runpy.run_path(str(_EXAMPLES / "machine_vibration_isolation.py"))
    card = namespace["screen_isolation"]()
    by_name = {e.name: e for e in card.entries}
    # The stiff mount amplifies -- worse than no mount at all.
    stiff = by_name["stiff mount (20 Hz)"]
    assert stiff.status is CheckStatus.FAIL
    assert "safety factor 0.11" in stiff.detail
    # The forcing ratio the stiff mount sits at, which is what puts it in the band.
    _assert_narrates(
        "machine_vibration_isolation.py",
        namespace["FORCING"].to("Hz").magnitude
        / namespace["MOUNTS"]["stiff mount (20 Hz)"].to("Hz").magnitude,
        stiff.safety_factor,
        by_name["medium mount (12 Hz)"].safety_factor,
    )
    # The medium mount isolates a little but falls short of the target.
    assert by_name["medium mount (12 Hz)"].status is CheckStatus.FAIL
    # Only the soft mount clears the isolation target with margin.
    soft = by_name["soft mount (6 Hz)"]
    assert soft.passed
    assert "safety factor 3.02" in soft.detail
    assert card.status is CheckStatus.FAIL


def test_gearbox_output_shaft_example_passes_all_three_modes():
    namespace = runpy.run_path(str(_EXAMPLES / "gearbox_output_shaft.py"))
    card = namespace["screen_output_shaft"]()
    by_name = {e.name: e for e in card.entries}
    # A coherent design clears all three independent failure modes...
    shaft = by_name["shaft, combined bending + torsion"]
    assert shaft.passed
    assert "safety factor 2.98" in shaft.detail
    assert by_name["key, shear"].passed
    # The L10 life in hours the docstring quotes, which is the factor times the target.
    _assert_narrates(
        "gearbox_output_shaft.py",
        by_name["bearings, L10 fatigue life"].safety_factor
        * namespace["BEARING_LIFE_TARGET"].to("hour").magnitude,
        *(entry.safety_factor for entry in card.entries),
    )
    # ...and the bearing fatigue life is the governing (tightest) check.
    bearing = by_name["bearings, L10 fatigue life"]
    assert bearing.passed
    assert "safety factor 1.13" in bearing.detail
    assert card.status is CheckStatus.PASS


def test_spring_buckling_example_folds_the_tall_spring():
    namespace = runpy.run_path(str(_EXAMPLES / "spring_buckling_freelength.py"))
    card = namespace["screen_spring_buckling"]()
    by_name = {e.name: e for e in card.entries}
    # The squat spring is absolutely stable...
    short = by_name["short (120 mm)"]
    assert short.passed
    assert "absolutely stable" in short.detail
    # ...the medium one is a column but safe at the operating deflection...
    medium = by_name["medium (150 mm)"]
    assert medium.passed
    assert "safety factor 1.26" in medium.detail
    # ...and the tall one buckles in service though its wire is fine.
    tall = by_name["tall (180 mm)"]
    assert tall.status is CheckStatus.FAIL
    assert "safety factor 0.92" in tall.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("spring_buckling_freelength.py", namespace)


def test_bevel_gear_thrust_example_loads_the_gear_shaft_harder():
    namespace = runpy.run_path(str(_EXAMPLES / "bevel_gear_thrust.py"))
    card = namespace["screen_bevel_thrust"]()
    by_name = {e.name: e for e in card.entries}
    # The fast pinion's thrust is comfortably held...
    pinion = by_name["pinion (18 teeth)"]
    assert pinion.passed
    assert "safety factor 1.84" in pinion.detail
    # ...but the larger gear throws twice the thrust (the gear ratio) and overruns
    # the same bearing.
    gear = by_name["gear (36 teeth)"]
    assert gear.status is CheckStatus.FAIL
    assert "safety factor 0.92" in gear.detail
    assert card.status is CheckStatus.FAIL
    cone = namespace["bevel_pitch_cone_angle"]
    _assert_narrates_computed(
        "bevel_gear_thrust.py",
        namespace,
        # The two pitch-cone half-angles the prose names, from the library and not retyped.
        cone(pinion_teeth=namespace["PINION_TEETH"], gear_teeth=namespace["GEAR_TEETH"]),
        90.0 - cone(pinion_teeth=namespace["PINION_TEETH"], gear_teeth=namespace["GEAR_TEETH"]),
    )


def test_indexing_table_example_runs_out_of_dwell():
    namespace = runpy.run_path(str(_EXAMPLES / "indexing_table_stations.py"))
    card = namespace["screen_indexing_table"]()
    by_name = {e.name: e for e in card.entries}
    # 6 stations leave just enough dwell for the operation...
    six = by_name["6 stations"]
    assert six.passed
    assert "safety factor 1.05" in six.detail
    # ...but adding stations steals dwell until the operation no longer fits.
    assert by_name["8 stations"].status is CheckStatus.FAIL
    twelve = by_name["12 stations"]
    # The dwell each station count leaves, in seconds — what the argument is made of.
    _assert_narrates(
        "indexing_table_stations.py",
        *(
            namespace["dwell_time"](count)
            for count in list(namespace["STATION_COUNTS"].values())[1:]
        ),
        *(entry.safety_factor for entry in card.entries),
    )
    assert twelve.status is CheckStatus.FAIL
    assert "safety factor 0.92" in twelve.detail
    assert card.status is CheckStatus.FAIL


def test_jacketed_reactor_example_is_governed_by_vacuum():
    namespace = runpy.run_path(str(_EXAMPLES / "jacketed_reactor_vacuum.py"))
    card = namespace["screen_reactor_shell"]()
    by_name = {e.name: e for e in card.entries}
    # Every wall clears the internal pressure with margin...
    assert by_name["3 mm wall: internal pressure (hoop)"].passed
    assert "safety factor 2.07" in by_name["3 mm wall: internal pressure (hoop)"].detail
    assert by_name["12 mm wall: internal pressure (hoop)"].passed
    # ...but the vacuum buckling governs: thin walls fail it.
    assert by_name["3 mm wall: external vacuum (buckling)"].status is CheckStatus.FAIL
    assert by_name["6 mm wall: external vacuum (buckling)"].status is CheckStatus.FAIL
    # The collapse pressure each wall reaches, which is the number the argument turns on.
    _assert_narrates(
        "jacketed_reactor_vacuum.py",
        *(
            namespace["cylinder_external_pressure_buckling"](
                wall_thickness=thickness,
                mean_radius=namespace["MEAN_RADIUS"],
                elastic_modulus=namespace["ELASTIC_MODULUS"],
            )
            .to("MPa")
            .magnitude
            for thickness in list(namespace["WALL_THICKNESSES"].values())[:2]
        ),
        *(
            entry.safety_factor
            for entry in card.entries
            if "vacuum" in entry.name or entry.name.startswith("3 mm")
        ),
    )
    thick_vac = by_name["12 mm wall: external vacuum (buckling)"]
    assert thick_vac.passed
    assert "safety factor 2.53" in thick_vac.detail
    # The 3 mm wall passes pressure but fails vacuum -> overall FAIL.
    assert card.status is CheckStatus.FAIL


def test_bolted_cover_flange_example_counts_bolts_for_the_end_force():
    namespace = runpy.run_path(str(_EXAMPLES / "bolted_cover_flange.py"))
    card = namespace["screen_cover_bolts"]()
    by_name = {e.name: e for e in card.entries}
    # Four bolts overstress the threads under the pressure end-force...
    four = by_name["4 bolts"]
    assert four.status is CheckStatus.FAIL
    assert "safety factor 1.73" in four.detail
    # ...six clear the proof-strength margin, eight give room.
    six = by_name["6 bolts"]
    assert six.passed
    assert "safety factor 2.59" in six.detail
    assert by_name["8 bolts"].passed
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("bolted_cover_flange.py", namespace)


def test_flywheel_speed_limits_example_whirls_though_it_holds():
    namespace = runpy.run_path(str(_EXAMPLES / "flywheel_speed_limits.py"))
    card = namespace["screen_flywheel"]()
    by_name = {e.name: e for e in card.entries}
    # The flywheel stores enough energy and is nowhere near bursting...
    energy = by_name["stored energy"]
    assert energy.passed
    assert "safety factor 1.22" in energy.detail
    assert by_name["rim burst stress"].passed
    assert "safety factor 4.84" in by_name["rim burst stress"].detail
    # ...but the slender shaft whirls near the running speed -> the assembly fails.
    whirl = by_name["shaft whirl critical speed"]
    assert whirl.status is CheckStatus.FAIL
    assert "safety factor 0.86" in whirl.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("flywheel_speed_limits.py", namespace)


def test_fatigue_link_example_passes_static_but_fails_fatigue():
    namespace = runpy.run_path(str(_EXAMPLES / "fatigue_link_stress_riser.py"))
    card = namespace["screen_fatigue_link"]()
    by_name = {e.name: e for e in card.entries}
    # The link is comfortably safe on its peak static load...
    static = by_name["static yield on peak load"]
    assert static.passed
    assert "safety factor 2.40" in static.detail
    # ...but the stress riser drives the modified-Goodman fatigue check below one.
    fatigue = by_name["modified-Goodman fatigue at the hole"]
    assert fatigue.status is CheckStatus.FAIL
    assert "safety factor 0.84" in fatigue.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("fatigue_link_stress_riser.py", namespace)


def test_crack_growth_inspection_interval_example_fails_at_heavy_duty():
    namespace = runpy.run_path(str(_EXAMPLES / "crack_growth_inspection_interval.py"))
    card = namespace["screen_inspection_interval"]()
    by_name = {e.name: e for e in card.entries}
    # The moderate duty cycle grows the crack past twice the inspection interval.
    moderate = by_name["moderate duty (stress range 150 MPa)"]
    assert moderate.passed
    assert "safety factor 1.91" in moderate.detail
    # A 50% larger stress range cuts the propagation life below the doubled
    # interval (the Paris cube law) -> the schedule is unsafe.
    heavy = by_name["heavy duty (stress range 220 MPa)"]
    assert heavy.status is CheckStatus.FAIL
    assert "safety factor 0.60" in heavy.detail
    assert card.status is CheckStatus.FAIL

    # The two propagation lives in cycles the docstring quotes: each factor times the
    # interval-and-margin it is screened against.
    demand = namespace["INSPECTION_INTERVAL"] * namespace["MARGIN"]
    _assert_narrates(
        "crack_growth_inspection_interval.py",
        *(entry.safety_factor * demand for entry in card.entries),
    )


def test_crane_rail_on_foundation_example_the_soft_pad_fails():
    namespace = runpy.run_path(str(_EXAMPLES / "crane_rail_on_foundation.py"))
    card = namespace["screen_crane_rail"]()
    by_name = {e.name: e for e in card.entries}
    # A stiffer foundation concentrates the wheel load and lowers the rail moment.
    stiff = by_name["stiff grout bed (k 100)"]
    assert stiff.passed
    assert "safety factor 1.89" in stiff.detail
    # The softer pad lets the load spread, so the rail bends more and fails 1.5.
    soft = by_name["soft elastomeric pad (k 20)"]
    assert soft.status is CheckStatus.FAIL
    assert "safety factor 1.26" in soft.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("crane_rail_on_foundation.py", namespace)


def test_section_shape_factor_example_ranks_reserve_by_shape():
    namespace = runpy.run_path(str(_EXAMPLES / "section_shape_factor.py"))
    card = namespace["screen_shape_factors"]()
    by_name = {e.name: e for e in card.entries}
    # A solid round bar keeps ~70% in reserve past first yield.
    assert by_name["solid round bar (d 80)"].passed
    assert "safety factor 1.70" in by_name["solid round bar (d 80)"].detail
    # A rectangle's shape factor is exactly 1.5 -- it just meets the requirement.
    assert by_name["solid rectangle (40x120)"].passed
    assert "safety factor 1.50" in by_name["solid rectangle (40x120)"].detail
    # An I-section has almost all its area at the extreme fibre -> little reserve.
    i_beam = by_name["I-section (100x200, 15/10)"]
    assert i_beam.status is CheckStatus.FAIL
    assert "safety factor 1.17" in i_beam.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("section_shape_factor.py", namespace)


def test_plastic_collapse_reserve_example_elastic_fails_plastic_passes():
    namespace = runpy.run_path(str(_EXAMPLES / "plastic_collapse_reserve.py"))
    card = namespace["screen_collapse_reserve"]()
    by_name = {e.name: e for e in card.entries}
    # First-yield (elastic) design rejects the beam at SF 1.25...
    elastic = by_name["first-yield (elastic)"]
    assert elastic.status is CheckStatus.FAIL
    assert "safety factor 1.25" in elastic.detail
    # ...but the true plastic collapse load is 2x higher (shape factor 1.5 x
    # redistribution 16/12), passing with SF 2.50.
    plastic = by_name["plastic collapse"]
    assert plastic.passed
    assert "safety factor 2.50" in plastic.detail
    # The overall card is FAIL because the elastic entry fails (No silent green).
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("plastic_collapse_reserve.py", namespace)


def test_support_beam_resonance_example_beam_mass_moves_it_onto_the_peak():
    namespace = runpy.run_path(str(_EXAMPLES / "support_beam_resonance.py"))
    card = namespace["screen_support_resonance"]()
    by_name = {e.name: e for e in card.entries}
    # Ignoring the beam's own mass, the fundamental clears the running speed.
    ignored = by_name["resonance margin (beam mass ignored)"]
    assert ignored.passed
    assert "safety factor 1.12" in ignored.detail
    # Including 17/35 of the 30 kg beam drops the frequency below the running
    # speed -> the check fails once the support's own mass is counted.
    included = by_name["resonance margin (beam mass included)"]
    assert included.status is CheckStatus.FAIL
    assert "safety factor 0.99" in included.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("support_beam_resonance.py", namespace)


def test_fatigue_criteria_compared_example_three_verdicts():
    namespace = runpy.run_path(str(_EXAMPLES / "fatigue_criteria_compared.py"))
    card = namespace["screen_fatigue_criteria"]()
    by_name = {e.name: e for e in card.entries}
    # The conservative Soderberg (to yield) and Goodman (to ultimate) both fail 1.5...
    assert by_name["Soderberg (to yield)"].status is CheckStatus.FAIL
    assert "safety factor 1.11" in by_name["Soderberg (to yield)"].detail
    assert by_name["Goodman (to ultimate)"].status is CheckStatus.FAIL
    assert "safety factor 1.36" in by_name["Goodman (to ultimate)"].detail
    # ...but the Gerber parabola, hugging the data, passes the same cycle.
    assert by_name["Gerber (parabola)"].passed
    assert "safety factor 1.70" in by_name["Gerber (parabola)"].detail
    # No-silent-green: any failing entry makes the whole card FAIL.
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("fatigue_criteria_compared.py", namespace)


def test_flywheel_bore_stress_example_the_shaft_hole_doubles_the_stress():
    namespace = runpy.run_path(str(_EXAMPLES / "flywheel_bore_stress.py"))
    card = namespace["screen_flywheel_bore"]()
    by_name = {e.name: e for e in card.entries}
    # As a solid disc the peak (centre) stress passes the 2.0 factor.
    solid = by_name["solid disc (peak at centre)"]
    assert solid.passed
    assert "safety factor 2.24" in solid.detail
    # The shaft bore moves the peak to the bore and roughly doubles it -> fails.
    bored = by_name["disc with shaft bore (peak at bore)"]
    assert bored.status is CheckStatus.FAIL
    assert "safety factor 1.12" in bored.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("flywheel_bore_stress.py", namespace)


def test_bearing_reliability_life_example_higher_reliability_costs_life():
    namespace = runpy.run_path(str(_EXAMPLES / "bearing_reliability_life.py"))
    card = namespace["screen_bearing_reliability"]()
    by_name = {e.name: e for e in card.entries}
    # The catalogue L10 (90% reliability) clears the service life comfortably...
    assert by_name["life at 90% reliability"].passed
    assert "safety factor 1.85" in by_name["life at 90% reliability"].detail
    # ...95% still passes, but only just.
    assert by_name["life at 95% reliability"].passed
    assert "safety factor 1.14" in by_name["life at 95% reliability"].detail
    # ...and a 99% requirement (a1 = 0.21) collapses the usable life below target.
    assert by_name["life at 99% reliability"].status is CheckStatus.FAIL
    assert "safety factor 0.39" in by_name["life at 99% reliability"].detail
    assert card.status is CheckStatus.FAIL

    # The three lives in hours the docstring quotes, which are the safety factors times
    # the service life they are screened against.
    service = namespace["REQUIRED_SERVICE_LIFE"].to("hour").magnitude
    _assert_narrates(
        "bearing_reliability_life.py",
        *(entry.safety_factor * service for entry in card.entries),
    )


def test_steam_pipe_thermal_gradient_example_thermal_governs_not_pressure():
    namespace = runpy.run_path(str(_EXAMPLES / "steam_pipe_thermal_gradient.py"))
    card = namespace["screen_steam_pipe"]()
    by_name = {e.name: e for e in card.entries}
    # The pressure hoop stress is a trivial fraction of yield.
    hoop = by_name["pressure hoop stress"]
    assert hoop.passed
    assert "safety factor 12.50" in hoop.detail
    # The through-wall thermal gradient stress -- which the pressure check never
    # sees -- pushes past yield and governs the pipe.
    thermal = by_name["through-wall thermal gradient"]
    assert thermal.status is CheckStatus.FAIL
    assert "safety factor 0.97" in thermal.detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("steam_pipe_thermal_gradient.py", namespace)


def test_bimetal_thermostat_blade_example_length_is_the_lever():
    namespace = runpy.run_path(str(_EXAMPLES / "bimetal_thermostat_blade.py"))
    card = namespace["screen_thermostat_blades"]()
    by_name = {e.name: e for e in card.entries}
    # The short blade's tip does not reach the contact gap -> it fails to trip.
    assert by_name["40 mm blade"].status is CheckStatus.FAIL
    assert "safety factor 0.71" in by_name["40 mm blade"].detail
    # Lengthening the blade grows the stroke as L^2, so 50 and 60 mm both clear it.
    assert by_name["50 mm blade"].passed
    assert "safety factor 1.11" in by_name["50 mm blade"].detail
    assert by_name["60 mm blade"].passed
    assert "safety factor 1.59" in by_name["60 mm blade"].detail
    assert card.status is CheckStatus.FAIL

    # The three tip deflections in millimetres the docstring quotes: each is the entry's
    # safety factor times the contact gap it is screened against.
    gap = namespace["CONTACT_GAP"].to("mm").magnitude
    _assert_narrates(
        "bimetal_thermostat_blade.py",
        *(entry.safety_factor * gap for entry in card.entries),
    )


def test_transmission_line_clearance_example_parabola_hides_a_violation():
    namespace = runpy.run_path(str(_EXAMPLES / "transmission_line_clearance.py"))
    card = namespace["screen_line_clearance"]()
    by_name = {e.name: e for e in card.entries}
    # The parabolic approximation used to say the line clears the sag limit. At d/L = 0.15
    # it is outside its own scope and now refuses, which is the stronger version of the
    # same lesson.
    parabolic = by_name["parabolic-approximation sag"]
    assert parabolic.status is CheckStatus.NOT_EVALUATED
    assert "shallow-sag scope" in parabolic.detail
    # ...but the exact catenary (which sags ~3% more on a deep span) does not.
    assert by_name["exact catenary sag"].status is CheckStatus.FAIL
    assert "safety factor 0.99" in by_name["exact catenary sag"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_rendered("transmission_line_clearance.py", namespace)


def test_cam_base_circle_pressure_angle_example_bigger_base_circle_fixes_jamming():
    namespace = runpy.run_path(str(_EXAMPLES / "cam_base_circle_pressure_angle.py"))
    card = namespace["screen_cam_pressure_angle"]()
    by_name = {e.name: e for e in card.entries}
    # The tight base circle pushes the pressure angle over the 30-degree limit.
    assert by_name["40 mm base circle"].status is CheckStatus.FAIL
    assert "safety factor 0.97" in by_name["40 mm base circle"].detail
    # Opening the base circle flattens the geometry and clears the limit.
    assert by_name["60 mm base circle"].passed
    assert "safety factor 1.29" in by_name["60 mm base circle"].detail
    assert card.status is CheckStatus.FAIL


def test_drivetrain_torsional_mode_example_stiffer_coupling_clears_the_firing_freq():
    namespace = runpy.run_path(str(_EXAMPLES / "drivetrain_torsional_mode.py"))
    card = namespace["screen_drivetrain_mode"]()
    by_name = {e.name: e for e in card.entries}
    # The soft coupling puts the two-rotor mode too near the firing frequency.
    assert by_name["soft coupling (20 kN·m/rad)"].status is CheckStatus.FAIL
    assert "safety factor 0.64" in by_name["soft coupling (20 kN·m/rad)"].detail
    # Stiffening it lifts the mode above the excitation with margin.
    assert by_name["stiff coupling (100 kN·m/rad)"].passed
    assert "safety factor 1.42" in by_name["stiff coupling (100 kN·m/rad)"].detail
    assert card.status is CheckStatus.FAIL

    # Both couplings' separation from the firing frequency, which the docstring quotes
    # for the soft one as a fraction rather than as a mode in hertz.
    _assert_narrates(
        "drivetrain_torsional_mode.py",
        by_name["soft coupling (20 kN·m/rad)"].safety_factor * namespace["REQUIRED_SEPARATION"],
        by_name["stiff coupling (100 kN·m/rad)"].safety_factor,
        # Each coupling's two-rotor mode, in the hertz the prose quotes.
        *(
            namespace["two_rotor_torsional_natural_frequency"](
                torsional_stiffness=stiffness,
                polar_mass_moment_1=namespace["ENGINE_INERTIA"],
                polar_mass_moment_2=namespace["LOAD_INERTIA"],
            )
            .to("Hz")
            .magnitude
            for stiffness in namespace["COUPLINGS"].values()
        ),
    )


def test_cover_plate_edge_fixity_example_clamped_edge_passes():
    namespace = runpy.run_path(str(_EXAMPLES / "cover_plate_edge_fixity.py"))
    card = namespace["screen_cover_plate"]()
    by_name = {e.name: e for e in card.entries}
    # The simply-supported plate dishes past the 1 mm limit...
    assert by_name["simply-supported edge"].status is CheckStatus.FAIL
    assert "safety factor 0.58" in by_name["simply-supported edge"].detail
    # ...but clamping the edge makes the same plate 2.5x stiffer and it clears it.
    assert by_name["clamped edge"].passed
    assert "safety factor 1.47" in by_name["clamped edge"].detail
    assert card.status is CheckStatus.FAIL

    # The two centre deflections in millimetres: each is the limit over its factor.
    limit = namespace["DEFLECTION_LIMIT"].to("mm").magnitude
    _assert_narrates(
        "cover_plate_edge_fixity.py",
        *(limit / entry.safety_factor for entry in card.entries),
    )


def test_bracket_bolt_group_eccentric_example_direct_shear_underestimates():
    namespace = runpy.run_path(str(_EXAMPLES / "bracket_bolt_group_eccentric.py"))
    card = namespace["screen_bracket_bolts"]()
    by_name = {e.name: e for e in card.entries}
    # Sharing the load equally (P/n) looks safe...
    assert by_name["direct-shear estimate (P/n)"].passed
    assert "safety factor 2.50" in by_name["direct-shear estimate (P/n)"].detail
    # ...but the eccentric moment drives the corner bolt to ~2.8x that and it fails.
    assert by_name["true peak (eccentric)"].status is CheckStatus.FAIL
    assert "safety factor 0.90" in by_name["true peak (eccentric)"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed(
        "bracket_bolt_group_eccentric.py",
        namespace,
        # The corner bolt's peak force in the kilonewtons the prose quotes.
        namespace["eccentric_shear_group_peak_force"](
            positions=namespace["_bolt_positions"](),
            load=namespace["LOAD"],
            eccentricity=namespace["ECCENTRICITY"],
        )
        .to("kN")
        .magnitude,
    )


def test_rotor_unbalance_response_example_resonance_amplifies_the_shake():
    namespace = runpy.run_path(str(_EXAMPLES / "rotor_unbalance_response.py"))
    card = namespace["screen_rotor_vibration"]()
    by_name = {e.name: e for e in card.entries}
    # Well below and well above the critical speed the unbalance is comfortable.
    assert by_name["well below critical (r = 0.5)"].passed
    assert "safety factor 3.76" in by_name["well below critical (r = 0.5)"].detail
    assert by_name["super-critical (r = 2.0)"].passed
    assert "safety factor 15.03" in by_name["super-critical (r = 2.0)"].detail
    # Just under the critical speed the dynamic magnification spikes and it fails.
    assert by_name["just under critical (r = 0.95)"].status is CheckStatus.FAIL
    assert "safety factor 0.68" in by_name["just under critical (r = 0.95)"].detail
    assert card.status is CheckStatus.FAIL

    # The magnification at each speed ratio and the shake it turns the unbalance into.
    static = namespace["STATIC_UNBALANCE_DEFLECTION"].to("mm").magnitude
    factors = [
        namespace["dynamic_magnification_factor"](
            frequency_ratio=ratio, damping_ratio=namespace["DAMPING_RATIO"]
        )
        for ratio in namespace["SPEED_RATIOS"].values()
    ]
    _assert_narrates(
        "rotor_unbalance_response.py",
        *factors,
        *(static * factor for factor in factors[:2]),
    )


def test_flat_bar_torsion_penalty_example_thin_section_twists_far_more():
    namespace = runpy.run_path(str(_EXAMPLES / "flat_bar_torsion_penalty.py"))
    card = namespace["screen_torsion_sections"]()
    by_name = {e.name: e for e in card.entries}
    # The compact square (same area, same steel) stays inside the twist limit...
    assert by_name["compact square (31.6 x 31.6 mm)"].passed
    assert "safety factor 1.97" in by_name["compact square (31.6 x 31.6 mm)"].detail
    # ...but the equal-area flat bar twists ~4.5x more and fails.
    assert by_name["flat bar (100 x 10 mm)"].status is CheckStatus.FAIL
    assert "safety factor 0.44" in by_name["flat bar (100 x 10 mm)"].detail
    assert card.status is CheckStatus.FAIL


def test_thin_tube_shell_buckling_example_shell_governs_not_column():
    namespace = runpy.run_path(str(_EXAMPLES / "thin_tube_shell_buckling.py"))
    card = namespace["screen_tube_strut"]()
    by_name = {e.name: e for e in card.entries}
    # As a column the thin tube looks bombproof -- 12x clear of Euler buckling...
    assert by_name["Euler column buckling"].passed
    assert "safety factor 12.28" in by_name["Euler column buckling"].detail
    # ...but its wall crinkles (local shell buckling) below the working stress.
    assert by_name["shell (local wall) buckling"].status is CheckStatus.FAIL
    assert "safety factor 0.91" in by_name["shell (local wall) buckling"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("thin_tube_shell_buckling.py", namespace)


def test_gear_nonstandard_center_example_operating_angle_caps_the_stretch():
    namespace = runpy.run_path(str(_EXAMPLES / "gear_nonstandard_center.py"))
    card = namespace["screen_gear_centers"]()
    by_name = {e.name: e for e in card.entries}
    # A 62 mm centre keeps the operating pressure angle just inside the 25-deg cap.
    assert by_name["62 mm centre"].passed
    assert "safety factor 1.02" in by_name["62 mm centre"].detail
    # Stretching to 63 mm pushes the operating angle past the cap -> a redesign.
    assert by_name["63 mm centre"].status is CheckStatus.FAIL
    assert "safety factor 0.94" in by_name["63 mm centre"].detail
    assert card.status is CheckStatus.FAIL

    # The total profile shift each centre demands — the cost the docstring is quoting.
    _assert_narrates(
        "gear_nonstandard_center.py",
        *(
            namespace["profile_shift_sum_for_center_distance"](
                operating_center_distance=centre, **namespace["PAIR"]
            )
            for centre in namespace["CANDIDATE_CENTERS"]
        ),
    )


def test_bracket_weld_group_eccentric_example_direct_shear_underestimates():
    namespace = runpy.run_path(str(_EXAMPLES / "bracket_weld_group_eccentric.py"))
    card = namespace["screen_bracket_welds"]()
    by_name = {e.name: e for e in card.entries}
    # Spreading the load over the whole weld throat looks very safe...
    assert by_name["direct-shear estimate"].passed
    assert "safety factor 3.39" in by_name["direct-shear estimate"].detail
    # ...but the eccentric moment drives the weld ends to ~4x that and fails.
    assert by_name["true peak (eccentric)"].status is CheckStatus.FAIL
    assert "safety factor 0.90" in by_name["true peak (eccentric)"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed(
        "bracket_weld_group_eccentric.py",
        namespace,
        # The naive direct-shear estimate and the elastic-method peak, both in MPa.
        namespace["fillet_weld_throat_stress"](
            force=namespace["LOAD"],
            leg_size=namespace["LEG_SIZE"],
            length=namespace["TOTAL_WELD_LENGTH"],
        )
        .to("MPa")
        .magnitude,
        namespace["eccentric_weld_group_peak_stress"](
            segments=namespace["_weld_segments"](),
            load=namespace["LOAD"],
            eccentricity=namespace["ECCENTRICITY"],
            leg_size=namespace["LEG_SIZE"],
        )
        .to("MPa")
        .magnitude,
    )


def test_shaft_bearing_misalignment_example_slope_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "shaft_bearing_misalignment.py"))
    card = namespace["screen_shaft"]()
    by_name = {e.name: e for e in card.entries}
    # The shaft is plenty strong and plenty stiff...
    assert by_name["bending stress"].passed
    assert "safety factor 11.45" in by_name["bending stress"].detail
    assert by_name["midspan deflection"].passed
    assert "safety factor 1.18" in by_name["midspan deflection"].detail
    # ...but the slope at its bearings exceeds the tight roller tolerance.
    assert by_name["bearing misalignment slope"].status is CheckStatus.FAIL
    assert "safety factor 0.79" in by_name["bearing misalignment slope"].detail
    assert card.status is CheckStatus.FAIL

    # The slope in radians and the midspan deflection in millimetres: each is its own
    # limit over the factor the screen reports.
    _assert_narrates(
        "shaft_bearing_misalignment.py",
        namespace["BEARING_MISALIGNMENT_TOLERANCE_RAD"]
        / by_name["bearing misalignment slope"].safety_factor,
        namespace["DEFLECTION_LIMIT"].to("mm").magnitude
        / by_name["midspan deflection"].safety_factor,
        by_name["bearing misalignment slope"].safety_factor,
    )


def test_sheet_metal_bend_radius_example_ductility_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "sheet_metal_bend_radius.py"))
    card = namespace["screen_bend"]()
    by_name = {e.name: e for e in card.entries}
    # A 400 kN brake covers the ~104 kN air bend nearly four times over...
    assert by_name["press-brake tonnage"].passed
    assert "safety factor 3.86" in by_name["press-brake tonnage"].detail
    # ...but the 1t radius cracks the H32 temper: a ductility limit no press can move.
    assert by_name["bend radius vs ductility limit"].status is CheckStatus.FAIL
    assert "safety factor 0.67" in by_name["bend radius vs ductility limit"].detail
    assert card.status is CheckStatus.FAIL
    # The flat blank is the tangent flanges plus the bend allowance, not the flange sum.
    flat = namespace["flat_blank_length"]().to("mm").magnitude
    assert flat == pytest.approx(104.52, abs=0.01)
    assert flat > 100.0  # the naive 40+60 flange sum would misplace every downstream hole
    _assert_narrates_computed("sheet_metal_bend_radius.py", namespace)


def test_snap_fit_latch_example_strain_governs_not_force():
    namespace = runpy.run_path(str(_EXAMPLES / "snap_fit_latch_strain.py"))
    drawn = namespace["screen_latch"]()
    by_name = {e.name: e for e in drawn.entries}
    # The stubby finger assembles by hand (46 N < 65 N)...
    assert by_name["mating force vs hand limit"].passed
    assert "safety factor 1.40" in by_name["mating force vs hand limit"].detail
    # ...but over-strains its root at 4.7% vs the 2% allowable and cracks.
    assert by_name["root strain vs allowable"].status is CheckStatus.FAIL
    assert "safety factor 0.43" in by_name["root strain vs allowable"].detail
    assert drawn.status is CheckStatus.FAIL
    # The slender redesign clears the same undercut within the strain allowable.
    fixed = namespace["screen_redesigned_latch"]()
    fixed_by_name = {e.name: e for e in fixed.entries}
    assert fixed_by_name["root strain vs allowable"].passed
    assert "safety factor 1.50" in fixed_by_name["root strain vs allowable"].detail
    assert fixed.status is CheckStatus.PASS


def test_o_ring_gland_fill_example_width_and_depth_are_independent():
    namespace = runpy.run_path(str(_EXAMPLES / "o_ring_gland_fill.py"))
    narrow = namespace["screen_gland"]()
    by_name = {e.name: e for e in narrow.entries}
    # The depth gives a textbook squeeze...
    assert by_name["squeeze vs 15% floor"].passed
    assert "safety factor 1.40" in by_name["squeeze vs 15% floor"].detail
    # ...but the narrow groove overfills and the ring will extrude on swell.
    assert by_name["gland fill vs 90% ceiling"].status is CheckStatus.FAIL
    assert "safety factor 0.97" in by_name["gland fill vs 90% ceiling"].detail
    assert narrow.status is CheckStatus.FAIL
    # Widening the groove fixes fill without touching the (still-passing) squeeze.
    wide = namespace["screen_widened_gland"]()
    wide_by_name = {e.name: e for e in wide.entries}
    assert wide_by_name["gland fill vs 90% ceiling"].passed
    assert "safety factor 1.21" in wide_by_name["gland fill vs 90% ceiling"].detail
    assert wide_by_name["squeeze vs 15% floor"].detail == by_name["squeeze vs 15% floor"].detail
    assert wide.status is CheckStatus.PASS
    _assert_narrates_computed("o_ring_gland_fill.py", namespace)


def test_sling_angle_overload_example_capacity_is_an_angle_problem():
    namespace = runpy.run_path(str(_EXAMPLES / "sling_angle_overload.py"))
    shallow = namespace["screen_sling"]()
    entry = shallow.entries[0]
    # At 30 degrees each leg carries the whole load and blows past its rating.
    assert entry.status is CheckStatus.FAIL
    assert "safety factor 0.67" in entry.detail
    assert shallow.status is CheckStatus.FAIL
    # The same sling and load, rigged steeper, comes back inside the rating.
    steep = namespace["screen_steep_sling"]()
    assert steep.entries[0].passed
    assert "safety factor 1.15" in steep.entries[0].detail
    assert steep.status is CheckStatus.PASS

    # The two factors the docstring quotes outside the screens: straight down, and the
    # 45-degree rigging between the two it does screen.
    rating = namespace["LEG_RATING"].to("kN").magnitude
    legs = namespace["NUMBER_OF_LEGS"]
    load = namespace["LOAD"].to("kN").magnitude
    _assert_narrates(
        "sling_angle_overload.py",
        rating / (load / legs),
        rating / (load / legs / math.sin(math.radians(45.0))),
        entry.safety_factor,
        steep.entries[0].safety_factor,
    )


def test_gasket_flange_leak_example_tightness_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "gasket_flange_leak.py"))
    card = namespace["screen_flange"]()
    by_name = {e.name: e for e in card.entries}
    # The preload seats the gasket and out-pulls the end force...
    assert by_name["seat the gasket at assembly"].passed
    assert "safety factor 2.17" in by_name["seat the gasket at assembly"].detail
    assert by_name["hold against the end force"].passed
    assert "safety factor 1.19" in by_name["hold against the end force"].detail
    # ...but cannot keep the gasket crushed under pressure, so the joint leaks.
    assert by_name["stay tight under pressure"].status is CheckStatus.FAIL
    assert "safety factor 0.85" in by_name["stay tight under pressure"].detail
    assert card.status is CheckStatus.FAIL
    _assert_narrates_computed("gasket_flange_leak.py", namespace)


def test_pump_station_electromechanical_capstone_feeder_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "pump_station_electromechanical.py"))
    card = namespace["screen_station"]()
    by_name = {e.name: e for e in card.entries}
    # The hydraulics are all comfortable...
    assert "safety factor 3.45" in by_name["cavitation margin (NPSHa vs NPSHr)"].detail
    assert "safety factor 1.54" in by_name["inlet reliability (suction specific speed)"].detail
    assert "safety factor 1.17" in by_name["motor rating vs shaft power"].detail
    assert by_name["cavitation margin (NPSHa vs NPSHr)"].passed
    assert by_name["inlet reliability (suction specific speed)"].passed
    assert by_name["motor rating vs shaft power"].passed
    # ...but the undersized feeder over a long run governs and fails the station.
    feeder = by_name["feeder voltage drop vs 3% limit"]
    assert feeder.status is CheckStatus.FAIL
    assert "safety factor 0.65" in feeder.detail
    assert card.status is CheckStatus.FAIL
    # The feeder is the single binding constraint -- every other check passes.
    assert sum(1 for e in card.entries if not e.passed) == 1
    _assert_narrates_computed("pump_station_electromechanical.py", namespace)


def test_hydraulic_cylinder_cap_capstone_seal_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "hydraulic_cylinder_cap.py"))
    card = namespace["screen_cap"]()
    by_name = {e.name: e for e in card.entries}
    # All five subsystems pass -- a validated design.
    assert card.status is CheckStatus.PASS
    assert all(e.passed for e in card.entries)
    # The structural parts are comfortable...
    assert "safety factor 3.09" in by_name["cylinder wall (bore von Mises)"].detail
    assert "safety factor 2.86" in by_name["end cover bending"].detail
    # ...while the seal and bolts are the tight ones, gland fill the tightest.
    assert "safety factor 1.79" in by_name["cap bolts vs end force"].detail
    assert "safety factor 1.40" in by_name["O-ring squeeze vs floor"].detail
    assert "safety factor 1.21" in by_name["O-ring gland fill vs ceiling"].detail
    # The binding constraint is the gland fill, not any structural check.
    tightest = min(
        card.entries, key=lambda e: float(e.detail.split("safety factor ")[1].split(" ")[0])
    )
    assert tightest.name == "O-ring gland fill vs ceiling"


def test_isolator_mount_selection_example_softer_is_better():
    namespace = runpy.run_path(str(_EXAMPLES / "isolator_mount_selection.py"))
    firm = namespace["screen_mount"]()
    # The firm 1 mm mount only reaches 34% isolation -- far short of the 90% target.
    assert firm.status is CheckStatus.FAIL
    assert "safety factor 0.15" in firm.entries[0].detail
    # The soft 4.4 mm mount, sized from the transmissibility inverse, meets it.
    soft = namespace["screen_soft_mount"]()
    assert soft.entries[0].passed
    assert "safety factor 1.01" in soft.entries[0].detail
    assert soft.status is CheckStatus.PASS
    _assert_narrates_computed("isolator_mount_selection.py", namespace)


def test_living_hinge_flip_cap_example_lengthening_fixes_it():
    namespace = runpy.run_path(str(_EXAMPLES / "living_hinge_flip_cap.py"))
    drawn = namespace["screen_hinge"]()
    # The short, sharp web over-strains at 52% vs the 30% allowable.
    assert drawn.status is CheckStatus.FAIL
    assert "safety factor 0.57" in drawn.entries[0].detail
    # Lengthening the web spreads the same fold and brings the strain in band.
    fixed = namespace["screen_redesigned_hinge"]()
    assert fixed.entries[0].passed
    assert "safety factor 1.05" in fixed.entries[0].detail

    # The web length the strain relation inverts to for the permissible strain — the
    # docstring's own inverse, and nothing computed it.
    _assert_narrates(
        "living_hinge_flip_cap.py",
        math.pi
        * namespace["WEB_THICKNESS"].to("mm").magnitude
        / (2.0 * namespace["PERMISSIBLE_STRAIN"]),
        drawn.entries[0].safety_factor,
        fixed.entries[0].safety_factor,
    )
    assert fixed.status is CheckStatus.PASS


def test_flip_top_closure_capstone_hinge_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "flip_top_closure.py"))
    card = namespace["screen_closure"]()
    by_name = {e.name: e for e in card.entries}
    assert card.status is CheckStatus.PASS
    assert all(e.passed for e in card.entries)
    assert "safety factor 1.20" in by_name["hinge fold strain"].detail
    assert "safety factor 1.42" in by_name["latch flex strain"].detail
    assert "safety factor 4.31" in by_name["thumb close force"].detail
    # The hinge, which folds furthest every use, is the binding feature.
    tightest = min(
        card.entries, key=lambda e: float(e.detail.split("safety factor ")[1].split(" ")[0])
    )
    assert tightest.name == "hinge fold strain"
    _assert_narrates_computed("flip_top_closure.py", namespace)


def test_v_belt_drive_capstone_traction_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "v_belt_drive.py"))
    single = namespace["screen_drive"]()
    by_name = {e.name: e for e in single.entries}
    # Geometry and bearings pass comfortably...
    assert by_name["small-pulley wrap angle"].passed
    assert "safety factor 1.40" in by_name["small-pulley wrap angle"].detail
    assert by_name["belt speed"].passed
    assert by_name["pulley bearing L10 life"].passed
    # ...but a single belt slips under the service-factored load.
    assert by_name["belt grip (slip)"].status is CheckStatus.FAIL
    assert "safety factor 0.83" in by_name["belt grip (slip)"].detail
    assert single.status is CheckStatus.FAIL
    # Two belts split the load and restore the grip.
    two = namespace["screen_two_belt_drive"]()
    two_by_name = {e.name: e for e in two.entries}
    assert two_by_name["belt grip (slip)"].passed
    assert "safety factor 1.65" in two_by_name["belt grip (slip)"].detail
    assert two.status is CheckStatus.PASS
    _assert_narrates_computed("v_belt_drive.py", namespace)


def test_spreader_beam_buckling_capstone_column_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "spreader_beam_buckling.py"))
    slender = namespace["screen_spreader"]()
    by_name = {e.name: e for e in slender.entries}
    # The slings are fine...
    assert by_name["top sling leg tension"].passed
    assert "safety factor 1.13" in by_name["top sling leg tension"].detail
    # ...but the spreader buckles as a slender column under the sling compression.
    assert by_name["spreader column buckling"].status is CheckStatus.FAIL
    assert "safety factor 0.89" in by_name["spreader column buckling"].detail
    assert slender.status is CheckStatus.FAIL
    # A stubbier tube (same length and wall) clears the same compression.
    stubby = namespace["screen_stubbier_spreader"]()
    stubby_by_name = {e.name: e for e in stubby.entries}
    assert stubby_by_name["spreader column buckling"].passed
    assert "safety factor 1.80" in stubby_by_name["spreader column buckling"].detail
    assert stubby.status is CheckStatus.PASS
    _assert_narrates_computed("spreader_beam_buckling.py", namespace)


def test_press_fit_gear_capstone_grip_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "press_fit_gear.py"))
    tight = namespace["screen_press_fit"]()
    by_name = {e.name: e for e in tight.entries}
    # Hub and shaft have plenty of margin...
    assert by_name["hub bore hoop stress"].passed
    assert "safety factor 3.34" in by_name["hub bore hoop stress"].detail
    assert by_name["shaft torsional shear"].passed
    assert "safety factor 2.45" in by_name["shaft torsional shear"].detail
    # ...but the fit slips before anything breaks.
    assert by_name["fit grip (slip) vs required torque"].status is CheckStatus.FAIL
    assert "safety factor 0.93" in by_name["fit grip (slip) vs required torque"].detail
    assert tight.status is CheckStatus.FAIL
    # A longer engagement adds grip area and carries the torque.
    longer = namespace["screen_longer_engagement"]()
    longer_by_name = {e.name: e for e in longer.entries}
    assert longer_by_name["fit grip (slip) vs required torque"].passed
    assert "safety factor 1.40" in longer_by_name["fit grip (slip) vs required torque"].detail
    assert longer.status is CheckStatus.PASS
    _assert_narrates_computed("press_fit_gear.py", namespace)


def test_rotating_shaft_fatigue_capstone_fatigue_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "rotating_shaft_fatigue.py"))
    card = namespace["screen_shaft"]()
    by_name = {e.name: e for e in card.entries}
    assert card.status is CheckStatus.PASS
    # Statically robust...
    assert by_name["static yield (keyway peak)"].passed
    assert "safety factor 3.31" in by_name["static yield (keyway peak)"].detail
    # ...but the fatigue margin is less than half, and it governs the shaft's life.
    assert by_name["fatigue (Goodman, fully reversed)"].passed
    assert "safety factor 1.35" in by_name["fatigue (Goodman, fully reversed)"].detail
    static_sf = float(
        by_name["static yield (keyway peak)"].detail.split("safety factor ")[1].split(" ")[0]
    )
    fatigue_sf = float(
        by_name["fatigue (Goodman, fully reversed)"].detail.split("safety factor ")[1].split(" ")[0]
    )
    assert fatigue_sf < static_sf / 2
    _assert_narrates_computed("rotating_shaft_fatigue.py", namespace)


def test_thermal_clearance_seizure_example_thermal_closure_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "thermal_clearance_seizure.py"))
    tight = namespace["screen_clearance"]()
    # The 0.10 mm cold fit cannot cover the 0.144 mm thermal closure -> it seizes hot.
    assert tight.status is CheckStatus.FAIL
    assert "safety factor 0.61" in tight.entries[0].detail
    # Opening the cold clearance to 0.20 mm survives the closure with a film.
    opened = namespace["screen_opened_clearance"]()
    assert opened.entries[0].passed
    assert "safety factor 1.22" in opened.entries[0].detail
    assert opened.status is CheckStatus.PASS

    # The four dimensions the docstring's argument turns on: each part's free growth,
    # the closure that is their difference, and the cold clearance it takes to survive.
    grow = namespace["free_thermal_expansion"]
    rise = namespace["TEMPERATURE_RISE"]
    piston = (
        grow(
            length=namespace["PISTON_DIAMETER"],
            thermal_expansion_coefficient=namespace["PISTON_CTE"],
            temperature_change=rise,
        )
        .to("mm")
        .magnitude
    )
    bore = (
        grow(
            length=namespace["PISTON_DIAMETER"],
            thermal_expansion_coefficient=namespace["BORE_CTE"],
            temperature_change=rise,
        )
        .to("mm")
        .magnitude
    )
    closure = namespace["_thermal_closure"]()
    _assert_narrates(
        "thermal_clearance_seizure.py",
        piston,
        bore,
        closure,
        closure + namespace["MINIMUM_FILM"].to("mm").magnitude,
        tight.entries[0].safety_factor,
        opened.entries[0].safety_factor,
    )
    # The closure itself exceeds the tight cold clearance (why it seizes).
    assert namespace["_thermal_closure"]() > 0.10


def test_overhung_fan_resonance_capstone_critical_speed_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "overhung_fan_resonance.py"))
    slender = namespace["screen_fan_shaft"]()
    by_name = {e.name: e for e in slender.entries}
    # Hugely strong in bending...
    assert by_name["shaft bending vs yield"].passed
    assert "safety factor 18.25" in by_name["shaft bending vs yield"].detail
    # ...but it runs at its critical speed and resonates.
    assert by_name["critical-speed separation"].status is CheckStatus.FAIL
    assert "safety factor 0.74" in by_name["critical-speed separation"].detail
    assert slender.status is CheckStatus.FAIL
    # A stiffer shaft raises the critical speed clear of the running speed.
    stiffer = namespace["screen_stiffer_shaft"]()
    stiffer_by_name = {e.name: e for e in stiffer.entries}
    assert stiffer_by_name["critical-speed separation"].passed
    assert "safety factor 1.71" in stiffer_by_name["critical-speed separation"].detail
    assert stiffer.status is CheckStatus.PASS
    _assert_narrates_computed("overhung_fan_resonance.py", namespace)


def test_single_cylinder_flywheel_example_sizes_from_energy_fluctuation():
    namespace = runpy.run_path(str(_EXAMPLES / "single_cylinder_flywheel.py"))
    # The energy fluctuation of the lumpy single-cylinder torque is ~399 J.
    assert namespace["energy_fluctuation"]().to("J").magnitude == pytest.approx(399.0, abs=2.0)
    # A 6.0 kg*m^2 flywheel holds the 2% coefficient of fluctuation...
    adequate = namespace["screen_flywheel"]()
    assert adequate.entries[0].passed
    assert "safety factor 1.19" in adequate.entries[0].detail
    assert adequate.status is CheckStatus.PASS
    # ...a 4.0 kg*m^2 one does not, and the engine hunts.
    light = namespace["screen_undersized_flywheel"]()
    assert light.entries[0].status is CheckStatus.FAIL
    assert "safety factor 0.79" in light.entries[0].detail

    # The inertia the fluctuation actually demands, which is the wheel it is screened
    # against over the factor the screen reports.
    _assert_narrates(
        "single_cylinder_flywheel.py",
        namespace["ADEQUATE_INERTIA"].to("kg*m**2").magnitude / adequate.entries[0].safety_factor,
        adequate.entries[0].safety_factor,
        light.entries[0].safety_factor,
    )


def test_bushing_wear_life_example_lubrication_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "bushing_wear_life.py"))
    marginal = namespace["screen_bushing"]()
    # At K = 1e-7 the bushing wears out before its service interval.
    assert marginal.status is CheckStatus.FAIL
    assert "safety factor 0.75" in marginal.entries[0].detail
    # Halving the wear coefficient (a better film) doubles the life.
    improved = namespace["screen_better_lubricated_bushing"]()
    assert improved.entries[0].passed
    assert "safety factor 1.49" in improved.entries[0].detail
    assert improved.status is CheckStatus.PASS

    # The three distances the docstring argues from: the sliding the service interval
    # demands, and the sliding each wear coefficient buys before the allowance is gone.
    life = namespace["sliding_distance_for_wear_depth"]
    _assert_narrates(
        "bushing_wear_life.py",
        namespace["_required_sliding_distance"]() / 1000.0,
        marginal.entries[0].safety_factor,
        improved.entries[0].safety_factor,
        *(
            life(
                wear_coefficient=coefficient,
                contact_pressure=namespace["_bearing_pressure"](),
                hardness=namespace["HARDNESS"],
                allowable_depth=namespace["ALLOWABLE_WEAR"],
            )
            .to("km")
            .magnitude
            for coefficient in (
                namespace["MARGINAL_WEAR_COEFFICIENT"],
                namespace["IMPROVED_WEAR_COEFFICIENT"],
            )
        ),
    )


def test_servo_duty_cycle_thermal_example_rms_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "servo_duty_cycle_thermal.py"))
    fast = namespace["screen_fast_cycle"]()
    by_name = {e.name: e for e in fast.entries}
    # Every instant clears the peak rating...
    assert by_name["peak rating vs hardest instant"].passed
    assert "safety factor 1.50" in by_name["peak rating vs hardest instant"].detail
    # ...but the squared-average over the fast cycle exceeds the continuous rating.
    thermal = by_name["continuous rating vs cycle RMS torque"]
    assert thermal.status is CheckStatus.FAIL
    assert "safety factor 0.95" in thermal.detail
    assert fast.status is CheckStatus.FAIL
    # The same moves with a longer dwell cool enough to pass.
    relaxed = namespace["screen_relaxed_cycle"]()
    relaxed_by_name = {e.name: e for e in relaxed.entries}
    assert "safety factor 1.12" in relaxed_by_name["continuous rating vs cycle RMS torque"].detail
    assert relaxed.status is CheckStatus.PASS

    # The RMS torque each cycle produces — the quantity the example is named for.
    zero = Quantity.parse("0 N*m")
    _assert_narrates(
        "servo_duty_cycle_thermal.py",
        *(
            namespace["rms_torque_over_cycle"](
                torques=(namespace["ACCEL_TORQUE"], namespace["ACCEL_TORQUE"], zero),
                durations=(namespace["ACCEL_TIME"], namespace["BRAKE_TIME"], namespace[dwell]),
            )
            .to("N*m")
            .magnitude
            for dwell in ("FAST_DWELL", "RELAXED_DWELL")
        ),
        by_name["continuous rating vs cycle RMS torque"].safety_factor,
        relaxed_by_name["continuous rating vs cycle RMS torque"].safety_factor,
        by_name["peak rating vs hardest instant"].safety_factor,
    )


def test_servo_inertia_matching_example_ratio_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "servo_inertia_matching.py"))
    # Direct drive fails on both torque and the drive's inertia-ratio bound.
    direct = namespace["screen_direct_drive"]()
    by_name = {e.name: e for e in direct.entries}
    assert by_name["motor peak torque vs acceleration demand"].status is CheckStatus.FAIL
    assert "safety factor 0.30" in by_name["motor peak torque vs acceleration demand"].detail
    assert by_name["drive inertia-ratio bound vs reflected load"].status is CheckStatus.FAIL
    assert direct.status is CheckStatus.FAIL
    # The inertia-matched ratio is sqrt(J_L/J_m) = 15.8 and clears both checks.
    assert namespace["matched_ratio"]() == pytest.approx(15.81, abs=0.005)
    matched = namespace["screen_matched_drive"]()
    matched_by_name = {e.name: e for e in matched.entries}
    assert (
        "safety factor 2.37" in matched_by_name["motor peak torque vs acceleration demand"].detail
    )
    # At the matched ratio the reflected load equals the rotor: inertia ratio exactly 1.
    assert (
        "safety factor 10.00"
        in matched_by_name["drive inertia-ratio bound vs reflected load"].detail
    )
    assert matched.status is CheckStatus.PASS

    # The closed-form minimum torque the matched ratio reaches, and the ratio it leaves.
    _assert_narrates_computed(
        "servo_inertia_matching.py",
        namespace,
        by_name["motor peak torque vs acceleration demand"].safety_factor,
        matched_by_name["motor peak torque vs acceleration demand"].safety_factor,
        2.0
        * namespace["LOAD_ACCELERATION"].to("rad/s**2").magnitude
        * math.sqrt(
            namespace["MOTOR_INERTIA"].to("kg*m**2").magnitude
            * namespace["TABLE_INERTIA"].to("kg*m**2").magnitude
        ),
        namespace["reflected_inertia_ratio"](
            load_inertia=namespace["TABLE_INERTIA"],
            motor_inertia=namespace["MOTOR_INERTIA"],
            gear_ratio=namespace["matched_ratio"](),
        ),
    )


def test_retaining_compound_hub_example_bond_beats_friction():
    namespace = runpy.run_path(str(_EXAMPLES / "retaining_compound_hub.py"))
    # The thin hub caps the fit pressure, so friction (mu*p) tops out far short.
    press = namespace["screen_press_fit"]()
    assert press.status is CheckStatus.FAIL
    assert "safety factor 0.28" in press.entries[0].detail
    # The same slip-fit interface bonded at the derated datasheet strength carries it.
    bonded = namespace["screen_bonded_hub"]()
    assert bonded.status is CheckStatus.PASS
    assert "safety factor 1.57" in bonded.entries[0].detail
    _assert_narrates_computed("retaining_compound_hub.py", namespace)


def test_workshop_hoist_system_capstone_full_drum_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "workshop_hoist_system.py"))
    # The friction-amplified lead line, not W/n = 5 kN, sizes the whole chain.
    lead = namespace["lead_line_tension"]()
    assert lead.to("kN").magnitude == pytest.approx(5.82, abs=0.005)
    naive = namespace["screen_hoist_system"]()
    by_name = {e.name: e for e in naive.entries}
    # Rope, sheave, and drum storage all clear against the real lead line...
    assert "safety factor 5.42" in by_name["lead line plus sheave bending vs rope strength"].detail
    assert "safety factor 1.37" in by_name["head-sheave groove pressure vs allowable"].detail
    assert "safety factor 1.07" in by_name["drum rope capacity vs travel"].detail
    # ...and the naive winch even clears the bare drum...
    assert by_name["bare-drum line pull vs lead line"].passed
    assert "safety factor 1.01" in by_name["bare-drum line pull vs lead line"].detail
    # ...but stalls where the lift finishes: on the full drum.
    full = by_name["full-drum line pull vs lead line"]
    assert full.status is CheckStatus.FAIL
    assert "safety factor 0.82" in full.detail
    assert naive.status is CheckStatus.FAIL
    upgraded = namespace["screen_upgraded_winch"]()
    upgraded_by_name = {e.name: e for e in upgraded.entries}
    assert "safety factor 1.14" in upgraded_by_name["full-drum line pull vs lead line"].detail
    assert upgraded.status is CheckStatus.PASS

    # The chain of tensions the capstone narrates: the tackle's real advantage, the
    # lead line it leaves, and the drum pull at each end of the lift.
    lead = namespace["lead_line_tension"]().to("kN").magnitude
    _assert_narrates(
        "workshop_hoist_system.py",
        namespace["LOAD"].to("kN").magnitude / lead,
        lead,
        lead * by_name["bare-drum line pull vs lead line"].safety_factor,
        lead * full.safety_factor,
        namespace["wire_rope_equivalent_bending_load"](
            wire_diameter=namespace["OUTER_WIRE_DIAMETER"],
            sheave_diameter=namespace["HEAD_SHEAVE_DIAMETER"],
            rope_modulus=namespace["ROPE_MODULUS"],
            metal_area=namespace["METAL_AREA"],
        )
        .to("kN")
        .magnitude,
        *(entry.safety_factor for entry in naive.entries),
        *(entry.safety_factor for entry in upgraded.entries),
    )


def test_winch_full_drum_stall_example_top_layer_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "winch_full_drum_stall.py"))
    narrow = namespace["screen_narrow_drum"]()
    by_name = {e.name: e for e in narrow.entries}
    # The rope fits and the bare-drum (catalogue) pull clears...
    assert by_name["stored rope vs required length"].passed
    assert "safety factor 1.06" in by_name["stored rope vs required length"].detail
    assert by_name["line pull at bare drum vs load"].passed
    assert "safety factor 1.14" in by_name["line pull at bare drum vs load"].detail
    # ...but by the fourth layer the grown radius stalls the winch.
    full = by_name["line pull at full drum vs load"]
    assert full.status is CheckStatus.FAIL
    assert "safety factor 0.83" in full.detail
    assert narrow.status is CheckStatus.FAIL
    # Spreading the same rope wider (two layers) buys the lever arm back.
    wide = namespace["screen_wide_drum"]()
    wide_by_name = {e.name: e for e in wide.entries}
    assert "safety factor 1.02" in wide_by_name["line pull at full drum vs load"].detail
    assert wide.status is CheckStatus.PASS

    # The pulls the docstring narrates layer by layer, which nothing recomputed.
    pull = namespace["drum_line_pull"]
    common = {
        "torque": namespace["DRUM_TORQUE"],
        "core_diameter": namespace["CORE_DIAMETER"],
        "rope_diameter": namespace["ROPE_DIAMETER"],
    }
    _assert_narrates(
        "winch_full_drum_stall.py",
        *(pull(layer=layer, **common).to("kN").magnitude for layer in (1, 2, 4)),
        *(entry.safety_factor for entry in narrow.entries),
        *(entry.safety_factor for entry in wide.entries),
    )


def test_winch_tackle_friction_example_friction_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "winch_tackle_friction.py"))
    plain = namespace["screen_plain_bushing_tackle"]()
    by_name = {e.name: e for e in plain.entries}
    # The frictionless W/n estimate clears the winch rating...
    assert by_name["frictionless lead line vs winch rating"].passed
    assert "safety factor 1.20" in by_name["frictionless lead line vs winch rating"].detail
    # ...but on plain bushings the real lead line overloads it.
    actual = by_name["actual lead line vs winch rating"]
    assert actual.status is CheckStatus.FAIL
    assert "safety factor 0.97" in actual.detail
    assert plain.status is CheckStatus.FAIL
    # Better sheaves — not a bigger winch — recover the margin.
    rolling = namespace["screen_rolling_bearing_tackle"]()
    rolling_by_name = {e.name: e for e in rolling.entries}
    assert "safety factor 1.12" in rolling_by_name["actual lead line vs winch rating"].detail
    assert rolling.status is CheckStatus.PASS

    # The mechanical advantage each sheave type actually delivers, and the lead line
    # tension it leaves the winch — the four figures the docstring argues from.
    rating = namespace["WINCH_LINE_PULL_RATING"].to("kN").magnitude
    _assert_narrates(
        "winch_tackle_friction.py",
        *(
            namespace["tackle_mechanical_advantage"](
                supporting_parts=namespace["SUPPORTING_PARTS"],
                sheave_efficiency=efficiency,
                lead_sheaves=namespace["LEAD_SHEAVES"],
            )
            for efficiency in (
                namespace["PLAIN_BUSHING_EFFICIENCY"],
                namespace["ROLLING_BEARING_EFFICIENCY"],
            )
        ),
        rating / actual.safety_factor,
        rating / rolling_by_name["actual lead line vs winch rating"].safety_factor,
        actual.safety_factor,
        rolling_by_name["actual lead line vs winch rating"].safety_factor,
        by_name["frictionless lead line vs winch rating"].safety_factor,
    )


def test_hoist_sheave_bending_example_sheave_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "hoist_sheave_bending.py"))
    compact = namespace["screen_hoist"]()
    by_name = {e.name: e for e in compact.entries}
    # The straight pull is generous...
    assert by_name["static rope tension vs breaking strength"].passed
    assert "safety factor 8.83" in by_name["static rope tension vs breaking strength"].detail
    # ...but the small sheave's equivalent bending load collapses the margin...
    bending = by_name["tension plus sheave bending vs breaking strength"]
    assert bending.status is CheckStatus.FAIL
    assert "safety factor 3.28" in bending.detail
    # ...and over-presses the groove.
    pressure = by_name["sheave bearing pressure vs allowable"]
    assert pressure.status is CheckStatus.FAIL
    assert "safety factor 0.88" in pressure.detail
    assert compact.status is CheckStatus.FAIL
    # A bigger sheave — not a bigger rope — recovers both checks.
    generous = namespace["screen_generous_sheave"]()
    generous_by_name = {e.name: e for e in generous.entries}
    recovered = generous_by_name["tension plus sheave bending vs breaking strength"]
    assert "safety factor 5.18" in recovered.detail
    assert "safety factor 2.11" in generous_by_name["sheave bearing pressure vs allowable"].detail

    # The groove pressures both sheaves develop, which the docstring quotes in MPa.
    _assert_narrates(
        "hoist_sheave_bending.py",
        *(
            namespace["wire_rope_sheave_pressure"](
                tension=namespace["HOIST_LOAD"],
                rope_diameter=namespace["ROPE_DIAMETER"],
                sheave_diameter=namespace[sheave],
            )
            .to("MPa")
            .magnitude
            for sheave in ("COMPACT_SHEAVE", "GENEROUS_SHEAVE")
        ),
        *(entry.safety_factor for entry in compact.entries),
        *(entry.safety_factor for entry in generous.entries),
    )
    assert generous.status is CheckStatus.PASS


def test_hydraulic_rod_buckling_capstone_rod_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "hydraulic_rod_buckling.py"))
    slender = namespace["screen_cylinder"]()
    by_name = {e.name: e for e in slender.entries}
    # The cylinder makes plenty of force...
    assert by_name["extend force vs load"].passed
    assert "safety factor 1.25" in by_name["extend force vs load"].detail
    # ...but the slender rod buckles as a column at full extension.
    assert by_name["rod column buckling at full stroke"].status is CheckStatus.FAIL
    assert "safety factor 0.83" in by_name["rod column buckling at full stroke"].detail
    assert slender.status is CheckStatus.FAIL
    # A stouter rod carries the same thrust standing up.
    stout = namespace["screen_stouter_rod"]()
    stout_by_name = {e.name: e for e in stout.entries}
    assert stout_by_name["rod column buckling at full stroke"].passed
    assert "safety factor 1.41" in stout_by_name["rod column buckling at full stroke"].detail
    assert stout.status is CheckStatus.PASS
    _assert_narrates_computed("hydraulic_rod_buckling.py", namespace)


def test_hydraulic_meter_out_intensification_example_rod_ratio_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "hydraulic_meter_out_intensification.py"))
    fat = namespace["screen_rodside"]()
    # The fat rod intensifies the rod side past the hose rating.
    assert fat.status is CheckStatus.FAIL
    assert "safety factor 0.82" in fat.entries[0].detail
    # A thinner rod lowers the area ratio and the intensified pressure.
    thin = namespace["screen_thinner_rod"]()
    assert thin.entries[0].passed
    assert "safety factor 1.12" in thin.entries[0].detail
    assert thin.status is CheckStatus.PASS

    # The area ratio each rod produces — the mechanism the example is named for.
    bore = namespace["BORE_DIAMETER"].to("mm").magnitude
    _assert_narrates(
        "hydraulic_meter_out_intensification.py",
        *(
            bore**2 / (bore**2 - namespace[rod].to("mm").magnitude ** 2)
            for rod in ("FAT_ROD_DIAMETER", "THIN_ROD_DIAMETER")
        ),
        fat.entries[0].safety_factor,
        thin.entries[0].safety_factor,
    )


def test_cylinder_regeneration_circuit_example_trades_force_for_speed():
    namespace = runpy.run_path(str(_EXAMPLES / "cylinder_regeneration_circuit.py"))
    m = namespace["extend_modes"]()
    # Regen is faster than a normal extend but weaker.
    assert m["regen_speed_mms"] > m["normal_speed_mms"]
    assert m["regen_force_kn"] < m["normal_force_kn"]
    assert m["regen_force_kn"] == pytest.approx(77, abs=1)
    assert m["regen_speed_mms"] == pytest.approx(173, abs=1)
    # The 120 kN forming load exceeds the regen force but not the full extend force.
    assert m["regen_force_kn"] < 120 < m["normal_force_kn"]


def test_gear_pair_layout_example_undercut_governs_the_pinion():
    namespace = runpy.run_path(str(_EXAMPLES / "gear_pair_layout.py"))
    coarse = namespace["screen_pinion"]()
    # The 12-tooth coarse-module pinion fits the centre but undercuts.
    assert coarse.status is CheckStatus.FAIL
    assert "safety factor 0.67" in coarse.entries[0].detail
    # More, finer teeth on the same centre and ratio clear the undercut minimum.
    fine = namespace["screen_finer_pinion"]()
    assert fine.entries[0].passed
    assert "safety factor 1.11" in fine.entries[0].detail
    assert fine.status is CheckStatus.PASS
    _assert_narrates_computed("gear_pair_layout.py", namespace)


def test_key_vs_spline_example_spline_shares_what_a_key_concentrates():
    namespace = runpy.run_path(str(_EXAMPLES / "key_vs_spline.py"))
    card = namespace["screen_connection"]()
    by_name = {e.name: e for e in card.entries}
    # A single key needs ~114 mm of hub for 2000 N*m, more than the 60 mm available.
    assert by_name["single key: hub length vs length needed"].status is CheckStatus.FAIL
    assert "safety factor 0.53" in by_name["single key: hub length vs length needed"].detail
    # A 10-tooth spline carries the same torque in the same length.
    assert by_name["spline: capacity vs torque"].passed
    assert "safety factor 1.06" in by_name["spline: capacity vs torque"].detail
    _assert_narrates_rendered("key_vs_spline.py", namespace)


def test_multi_plate_clutch_example_stacks_surfaces_not_spring_force():
    namespace = runpy.run_path(str(_EXAMPLES / "multi_plate_clutch_stack.py"))
    single = namespace["screen_single_plate_clutch"]()
    # A single plate (2 surfaces) at 2 kN carries 72 N*m against a 135 N*m duty.
    assert single.status is CheckStatus.FAIL
    assert "safety factor 0.53" in single.entries[0].detail
    # Six surfaces from the same spring carry 216 N*m.
    stacked = namespace["screen_stacked_clutch"]()
    assert stacked.status is CheckStatus.PASS
    assert "safety factor 1.60" in stacked.entries[0].detail
    _assert_narrates_computed("multi_plate_clutch_stack.py", namespace)


def test_flange_coupling_example_adds_bolts_not_diameter():
    namespace = runpy.run_path(str(_EXAMPLES / "flange_coupling_bolt_pattern.py"))
    four = namespace["screen_four_bolt_coupling"]()
    # Four bolts see 5,969 N each against a 5 kN allowable.
    assert four.status is CheckStatus.FAIL
    assert "safety factor 0.84" in four.entries[0].detail
    # The inverse says five bolts minimum; the even pattern is six.
    assert namespace["minimum_bolt_count"]() == 5
    six = namespace["screen_six_bolt_coupling"]()
    assert six.status is CheckStatus.PASS
    assert "safety factor 1.26" in six.entries[0].detail

    # The per-bolt shear each pattern carries, which is what the argument is about.
    _assert_narrates(
        "flange_coupling_bolt_pattern.py",
        *(
            namespace["flange_coupling_bolt_force"](
                torque=namespace["DESIGN_TORQUE"],
                num_bolts=count,
                bolt_circle_radius=namespace["BOLT_CIRCLE_RADIUS"],
            )
            .to("N")
            .magnitude
            for count in (4, 6)
        ),
        four.entries[0].safety_factor,
        six.entries[0].safety_factor,
    )


def test_hoist_hook_example_static_pass_fails_on_impact():
    namespace = runpy.run_path(str(_EXAMPLES / "hoist_hook_sudden_load.py"))
    gentle = namespace["screen_gentle_placement"]()
    # Placed gently the beam holds a 2.5 factor on yield.
    assert gentle.status is CheckStatus.PASS
    assert "safety factor 2.50" in gentle.entries[0].detail
    # Suddenly applied (K = 2) the lifting-duty 1.5 margin is gone.
    sudden = namespace["screen_sudden_application"]()
    assert sudden.status is CheckStatus.FAIL
    assert "safety factor 1.25" in sudden.entries[0].detail
    # A 20 mm snatch amplifies 4.3x, past yield itself.
    snatch = namespace["screen_snatch_drop"]()
    assert snatch.status is CheckStatus.FAIL
    assert "safety factor 0.58" in snatch.entries[0].detail
    _assert_narrates_computed("hoist_hook_sudden_load.py", namespace)


def test_journal_bearing_example_finish_decides_the_regime():
    namespace = runpy.run_path(str(_EXAMPLES / "journal_bearing_film_regime.py"))
    ground = namespace["screen_ground_journal"]()
    # Ground on honed: lambda = 8.9 against the full-film floor of 3.
    assert ground.status is CheckStatus.PASS
    assert "safety factor 2.98" in ground.entries[0].detail
    # Turned finishes drop the same 8 um film to lambda = 1.8: mixed lubrication.
    turned = namespace["screen_turned_finishes"]()
    assert turned.status is CheckStatus.FAIL
    assert "safety factor 0.59" in turned.entries[0].detail

    # The Sommerfeld number the docstring quotes for this operating point.
    unit_load = namespace["journal_bearing_unit_load"](
        radial_load=namespace["RADIAL_LOAD"],
        journal_diameter=Quantity(
            magnitude=2 * namespace["JOURNAL_RADIUS"].to("mm").magnitude, unit="mm"
        ),
        bearing_length=namespace["BEARING_LENGTH"],
    )
    _assert_narrates(
        "journal_bearing_film_regime.py",
        namespace["sommerfeld_number"](
            journal_radius=namespace["JOURNAL_RADIUS"],
            radial_clearance=namespace["RADIAL_CLEARANCE"],
            viscosity=namespace["VISCOSITY"],
            speed=namespace["SPEED"],
            unit_load=unit_load,
        ),
    )


def test_riveted_lap_joint_example_second_row_balances_the_modes():
    namespace = runpy.run_path(str(_EXAMPLES / "riveted_lap_joint_efficiency.py"))
    single = namespace["screen_single_riveted_seam"]()
    # Single-riveted: shear governs at 39% efficiency, short of the 50% floor.
    assert single.status is CheckStatus.FAIL
    assert "shearing" in single.entries[0].name
    # Double-riveted: the governing mode flips to tearing and efficiency hits 60%.
    double = namespace["screen_double_riveted_seam"]()
    assert double.status is CheckStatus.PASS
    assert "tearing" in double.entries[0].name
    assert "safety factor 1.20" in double.entries[0].detail


def test_scotch_yoke_example_speed_squared_overloads_the_pin():
    namespace = runpy.run_path(str(_EXAMPLES / "scotch_yoke_pump_speed.py"))
    design = namespace["screen_design_speed"]()
    # At 300 rpm the pin loafs at a 5.6 factor.
    assert design.status is CheckStatus.PASS
    assert "safety factor 5.63" in design.entries[0].detail
    # Tripling the speed multiplies the inertia force nine-fold: 320 N on a 200 N pin.
    uprated = namespace["screen_uprated_speed"]()
    assert uprated.status is CheckStatus.FAIL
    assert "safety factor 0.63" in uprated.entries[0].detail


def test_lifting_lug_calc_report_example_shows_its_work():
    namespace = runpy.run_path(str(_EXAMPLES / "lifting_lug_calc_report.py"))
    report = namespace["build_report"]()
    text = report.to_text()
    # The bearing check shows formula, substitution with units, and result.
    assert "σ_p = P / (d · t)" in text
    assert "σ_p = 50.0 kN / (25.00 mm · 12.00 mm)" in text
    assert "σ_p = 166.7 MPa" in text
    # The rigging factor the docstring names as the requirement the padeye is held to.
    _assert_narrates(
        "lifting_lug_calc_report.py",
        namespace["RIGGING_FACTOR"],
        namespace["_screen"]().entries[1].safety_factor,
    )
    assert "ASME BTH-1 §3-3" in text
    # All three checks declare their own work, so nothing falls back.
    assert report.derivation_coverage() == (3, 3)
    assert "derivation not rendered" not in text
    # Pin bearing at 1.50 against a required 2.00 is what has to change, and the
    # report says how: the lug thickness that lands the required margin.
    assert report.governing().name == "padeye pin bearing"
    assert report.status is CheckStatus.FAIL
    assert "repair: increase thickness to 16.01 mm" in text


def test_rc_floor_beam_example_capacity_and_steel_inverse():
    namespace = runpy.run_path(str(_EXAMPLES / "rc_floor_beam.py"))
    # 1500 mm2 of steel develops ~321 kN.m.
    assert namespace["beam_capacity"]().to("kN*m").magnitude == pytest.approx(320.6, abs=0.5)
    # A 400 kN.m demand needs ~1915 mm2 (about a fourth bar).
    assert namespace["steel_for_demand"]().to("mm**2").magnitude == pytest.approx(1915, abs=5)


def test_cold_formed_stud_flange_example_slender_element_is_reduced():
    namespace = runpy.run_path(str(_EXAMPLES / "cold_formed_stud_flange.py"))
    from anvilate.units import Quantity

    # The 1.5 mm flange is slender: only ~59 mm of the 100 mm is effective.
    thin = namespace["effective_flange_width"](Quantity.parse("1.5 mm"))
    assert thin.to("mm").magnitude == pytest.approx(58.6, abs=0.3)
    # The 3.5 mm flange is compact: fully effective.
    thick = namespace["effective_flange_width"](Quantity.parse("3.5 mm"))
    assert thick.to("mm").magnitude == pytest.approx(100.0, rel=1e-9)

    # docs/cold-formed-steel.md sends a reader here for those two thicknesses, and
    # quotes the reduction as a percentage nothing computed.
    page = (Path(__file__).resolve().parent.parent / "docs" / "cold-formed-steel.md").read_text()
    claim = re.search(
        r"flange that is (\d+)% effective at ([\d.]+) mm and fully effective at ([\d.]+) mm",
        " ".join(page.split()),
    )
    assert claim is not None, "the cold-formed page no longer quotes the example's reduction"
    reduced = namespace["effective_flange_width"](Quantity.parse(f"{claim.group(2)} mm"))
    full = namespace["effective_flange_width"](Quantity.parse(f"{claim.group(3)} mm"))
    assert 100.0 * reduced.to("mm").magnitude / full.to("mm").magnitude == pytest.approx(
        float(claim.group(1)), abs=0.5
    )
    # And the two thicknesses are the ones the example actually walks, not a pair the
    # sentence could name freely and still be true of.
    source = (_EXAMPLES / "cold_formed_stud_flange.py").read_text()
    for thickness in claim.groups()[1:]:
        assert f'"{thickness} mm"' in source, (
            f"the page sends a reader here for {thickness} mm and the example never runs it"
        )

    # The slenderness the thin flange reaches, and the limit the docstring names twice.
    from anvilate.analysis import aisi_plate_slenderness
    from anvilate.analysis.cold_formed_steel import _AISI_SLENDERNESS_LIMIT

    _assert_narrates(
        "cold_formed_stud_flange.py",
        aisi_plate_slenderness(
            flat_width=namespace["FLANGE_WIDTH"],
            thickness=Quantity.parse("1.5 mm"),
            stress=namespace["YIELD_STRESS"],
            elastic_modulus=namespace["MODULUS"],
        ),
        _AISI_SLENDERNESS_LIMIT,
    )


def test_floor_joist_wet_service_example_factor_chain_flips_the_verdict():
    namespace = runpy.run_path(str(_EXAMPLES / "floor_joist_wet_service.py"))
    # The identical joist passes dry and fails wet — the wet-service factor C_M is
    # the whole difference.
    dry = namespace["screen_dry"]()
    assert dry.status is CheckStatus.PASS
    assert dry.entries[0].safety_factor == pytest.approx(1.14, abs=0.01)
    wet = namespace["screen_wet"]()
    assert wet.status is CheckStatus.FAIL
    assert wet.entries[0].safety_factor == pytest.approx(0.97, abs=0.01)


def test_timber_header_bearing_governs_example_fails_at_the_support():
    namespace = runpy.run_path(str(_EXAMPLES / "timber_header_bearing_governs.py"))
    # On a 1.5 in wall plate the beam itself is fine and the bearing crushes: the
    # governing check is at the support, where a bending-only screen never looks.
    plate = namespace["screen_on_wall_plate"]()
    assert plate.status is CheckStatus.FAIL
    by_name = {e.name: e for e in plate.entries}
    assert by_name["header bending"].safety_factor == pytest.approx(1.25, abs=0.01)
    assert by_name["horizontal shear"].safety_factor == pytest.approx(1.14, abs=0.01)
    assert by_name["end bearing"].safety_factor == pytest.approx(0.96, abs=0.01)
    assert by_name["end bearing"].status is CheckStatus.FAIL
    # A 3.5 in post more than doubles the bearing area; bending and shear do not move,
    # so the repair is the bearing detail rather than a deeper member.
    post = namespace["screen_on_post"]()
    assert post.status is CheckStatus.PASS
    post_by_name = {e.name: e for e in post.entries}
    assert post_by_name["end bearing"].safety_factor == pytest.approx(2.24, abs=0.01)
    for check in ("header bending", "horizontal shear"):
        assert post_by_name[check].safety_factor == pytest.approx(
            by_name[check].safety_factor, rel=1e-9
        )

    # The NDS bearing-area bonus the docstring writes into C_b, recovered from the
    # factor itself: C_b = (l_b + bonus)/l_b, so the bonus is l_b·(C_b − 1).
    from anvilate.analysis import nds_bearing_area_factor

    length = Quantity.parse("2 in")
    bonus = length.to("in").magnitude * (nds_bearing_area_factor(bearing_length=length) - 1.0)
    _assert_narrates(
        "timber_header_bearing_governs.py",
        bonus,
        namespace["_reaction"]().to("lbf").magnitude,
        by_name["header bending"].safety_factor,
        by_name["horizontal shear"].safety_factor,
        post_by_name["end bearing"].safety_factor,
    )


def test_timber_post_slenderness_example_shows_the_stability_factor_collapse():
    namespace = runpy.run_path(str(_EXAMPLES / "timber_post_slenderness.py"))
    short = namespace["screen_short_post"]()
    assert short.status is CheckStatus.PASS
    assert short.entries[0].safety_factor == pytest.approx(1.70, abs=0.01)
    # Same post, same load, 50% more length -> C_P collapses and it fails.
    long_post = namespace["screen_long_post"]()
    assert long_post.status is CheckStatus.FAIL
    assert long_post.entries[0].safety_factor == pytest.approx(0.82, abs=0.01)
    assert namespace["stability_factor"](Quantity.parse("8 ft")) == pytest.approx(0.41, abs=0.01)
    assert namespace["stability_factor"](Quantity.parse("12 ft")) == pytest.approx(0.20, abs=0.01)
    # Past the NDS 3.7.1.4 cap the screen refuses rather than quoting a plausible number.
    assert "exceeds the NDS 3.7.1.4 limit of 50" in namespace["refuse_over_slender_post"]()
    _assert_narrates_computed("timber_post_slenderness.py", namespace)


def test_process_pipe_schedule_example_rates_the_available_wall():
    namespace = runpy.run_path(str(_EXAMPLES / "process_pipe_schedule.py"))
    # Schedule 10 looks like plenty at 3.05 mm, but mill tolerance and corrosion leave
    # only ~1.2 mm to hold pressure — below the 5 MPa service.
    sch10 = namespace["screen_schedule_10"]()
    assert sch10.status is CheckStatus.FAIL
    assert sch10.entries[0].safety_factor == pytest.approx(0.57, abs=0.02)
    # Schedule 40 keeps ~3.8 mm available and clears the service with margin.
    sch40 = namespace["screen_schedule_40"]()
    assert sch40.status is CheckStatus.PASS
    assert sch40.entries[0].safety_factor == pytest.approx(1.87, abs=0.03)


def test_power_device_heatsink_example_convection_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "power_device_heatsink.py"))
    # Still air: the sink-to-air convection dominates and the junction cooks.
    still = namespace["screen_natural_convection"]()
    assert still.status is CheckStatus.FAIL
    assert still.entries[0].safety_factor == pytest.approx(0.59, abs=0.02)
    # A fan drops the sink resistance five-fold and the junction sits inside its limit.
    fan = namespace["screen_forced_convection"]()
    assert fan.status is CheckStatus.PASS
    assert fan.entries[0].safety_factor == pytest.approx(1.91, abs=0.03)


def test_welded_bracket_fatigue_example_detail_category_decides_life():
    namespace = runpy.run_path(str(_EXAMPLES / "welded_bracket_fatigue.py"))
    # Identical spectrum, two weld details: the harsh category-56 detail is spent
    # 2.5 times over (fails)...
    harsh = namespace["screen_harsh_detail"]()
    assert harsh.status is CheckStatus.FAIL
    assert harsh.entries[0].safety_factor == pytest.approx(0.394, abs=0.01)
    # ...while the flow-aligned category-90 detail survives the same loads.
    good = namespace["screen_good_detail"]()
    assert good.status is CheckStatus.PASS
    assert good.entries[0].safety_factor == pytest.approx(3.02, abs=0.02)
    # The Miner damage each detail accumulates, which is the reciprocal of its factor.
    _assert_narrates(
        "welded_bracket_fatigue.py",
        1.0 / good.entries[0].safety_factor,
    )


def test_spec_load_combination_check_example_drives_loads_from_the_spec():
    namespace = runpy.run_path(str(_EXAMPLES / "spec_load_combination_check.py"))
    # The spec aggregates its classified cases: dead sums to 18 kN, and the wind
    # uplift keeps its sign.
    loads = namespace["deck_spec"]().combination_loads()
    from anvilate.loads import LoadNature

    assert loads[LoadNature.DEAD] == pytest.approx(18_000.0)
    assert loads[LoadNature.WIND] == pytest.approx(-30_000.0)

    card = namespace["screen_deck"]()
    by_name = {e.name: e for e in card.entries}
    # Strength is governed by a gravity combination; the anchorage by the uplift.
    assert "LRFD 2" in by_name["deck strength"].detail
    assert "LRFD 5" in by_name["edge anchorage uplift"].detail
    assert card.governing().name == "deck strength"

    # A 25 kN case nobody classified never enters the sum, so the check passes on a
    # demand that never saw it — and the same check, told the case exists, refuses.
    from anvilate.scorecard import CheckStatus

    forgotten, classified, guarded = namespace["girder_checks"]()
    assert forgotten.status is CheckStatus.PASS
    assert forgotten.safety_factor == pytest.approx(1.52, abs=0.01)
    assert classified.status is CheckStatus.FAIL
    _assert_narrates(
        "spec_load_combination_check.py",
        forgotten.safety_factor,
        classified.safety_factor,
    )
    assert classified.safety_factor == pytest.approx(1.04, abs=0.01)
    assert guarded.status is CheckStatus.NOT_EVALUATED
    assert "conveyor_reaction" in guarded.detail

    spec = namespace["partly_classified_spec"]()
    assert spec.unclassified_force_cases() == ("conveyor_reaction",)
    assert spec.combination_evidence().status is CheckStatus.NOT_EVALUATED


def test_braced_frame_column_seismic_example_tension_reversal_governs():
    namespace = runpy.run_path(str(_EXAMPLES / "braced_frame_column_seismic.py"))
    card = namespace["screen_column"]()
    by_name = {e.name: e for e in card.entries}
    # The column is comfortable in compression...
    compression = by_name["column axial compression"]
    assert compression.status is CheckStatus.PASS
    assert compression.safety_factor == pytest.approx(600.0 / 348.0, rel=1e-6)
    # ...but the seismic reversal puts the base connection into a net tension that
    # governs and fails — a demand the gravity cases never produce.
    tension = by_name["base connection tension (seismic reversal)"]
    assert tension.status is CheckStatus.FAIL
    assert tension.safety_factor == pytest.approx(220.0 / 192.0, rel=1e-6)
    assert "LRFD 7 (-E)" in tension.detail
    assert card.governing().name == "base connection tension (seismic reversal)"
    _assert_narrates_computed("braced_frame_column_seismic.py", namespace)


def test_canopy_beam_load_combinations_example_uplift_is_hidden():
    namespace = runpy.run_path(str(_EXAMPLES / "canopy_beam_load_combinations.py"))
    down_combo, down = namespace["gravity_envelope"]()
    up_combo, up = namespace["uplift_governing"]()
    # The governing gravity combination is not the reflexive 1.2D + 1.6L: roof live
    # as the principal (combination 3) governs at 47.2 kN.
    assert down_combo.name == "LRFD 3 (+L) [Lr]"
    assert down == pytest.approx(47.2)
    # And a net uplift the gravity cases never show governs the hold-down.
    assert up_combo.name == "LRFD 5"
    assert up == pytest.approx(-26.5)
    _assert_narrates_computed(
        "canopy_beam_load_combinations.py",
        namespace,
        # The prose quotes the uplift twice: signed, as the combination nets it, and then
        # unsigned as the demand on the hold-down. The second is its magnitude.
        abs(up),
    )


def test_bracket_load_scatter_fragility_example_flags_a_nominal_pass():
    namespace = runpy.run_path(str(_EXAMPLES / "bracket_load_scatter_fragility.py"))
    # On single best-guess numbers the bracket clears the required 1.5.
    assert namespace["nominal_safety_factor"]() == pytest.approx(1.70, abs=0.01)

    result = namespace["screen_bracket"]()
    # But the load scatter drags the safety factor below the required 1.5 in about
    # one run in five — a shortfall a single-point check never reports.
    assert result.mean > 1.5  # nominally comfortable
    assert result.shortfall_probability == pytest.approx(0.21, abs=0.03)
    assert result.is_fragile(threshold=0.05)
    # The load is the input to pin down first, by a wide margin.
    assert result.dominant().name == "load"
    assert result.dominant().variance_share > 0.8
    _assert_narrates_computed("bracket_load_scatter_fragility.py", namespace)


def test_base_plate_revision_governing_shift_moves_the_governing_check():
    namespace = runpy.run_path(str(_EXAMPLES / "base_plate_revision_governing_shift.py"))
    before = namespace["thin_plate"]()
    after = namespace["thick_plate"]()

    # The thin plate fails on bending, which governs; the concrete bearing is idle.
    assert before.status is CheckStatus.FAIL
    assert before.governing().name == "col_base plate bending"

    # Thickening relaxes bending (∝ 1/t²) far past the fixed concrete bearing, which
    # now governs — the plate passes.
    assert after.status is CheckStatus.PASS
    assert after.governing().name == "col_base concrete bearing"

    # The revision moved the governing check, and governing_shift names both.
    shift = namespace["governing_shift"]()
    assert shift is not None
    assert shift.previous == "col_base plate bending"
    assert shift.current == "col_base concrete bearing"
    _assert_narrates_computed("base_plate_revision_governing_shift.py", namespace)


def test_sheave_repair_from_inverse_example_repairs_in_one_solve():
    namespace = runpy.run_path(str(_EXAMPLES / "sheave_repair_from_inverse.py"))
    before = namespace["screen_on_compact_sheave"]()
    by_name = {e.name: e for e in before.entries}

    # The rope is over-heavy for pure tension: a passing OVER_MARGIN warning, not
    # a failure and not a silent green.
    static = by_name["static rope tension vs breaking strength"]
    assert static.status is CheckStatus.OVER_MARGIN
    assert static.passed and static.over_margin

    # The small sheave fails the wire bending, and the failing entry carries the
    # sheave diameter that would fix it — a solved hint, not a bare direction.
    bending = by_name["wire bending over the sheave"]
    assert bending.status is CheckStatus.FAIL
    assert "safety factor 0.74" in bending.detail
    hint = bending.repair_hint
    assert hint is not None
    assert hint.parameter == "sheave_diameter"
    assert hint.direction.value == "increase"
    assert hint.corrective_value == pytest.approx(509.3, abs=0.1)
    assert before.status is CheckStatus.FAIL

    # Applying that one value — no iteration — lands the bending check at exactly
    # the required margin, and the assembly is no longer blocked.
    after = namespace["repaired_scorecard"]()
    repaired_bending = {e.name: e for e in after.entries}["wire bending over the sheave"]
    assert repaired_bending.status is CheckStatus.PASS
    assert "safety factor 1.50" in repaired_bending.detail
    assert after.status is CheckStatus.OVER_MARGIN  # only the over-heavy rope remains
    assert after.passed
    _assert_narrates_computed("sheave_repair_from_inverse.py", namespace)


def test_base_to_final_turn_example_bank_governs_the_stall():
    namespace = runpy.run_path(str(_EXAMPLES / "base_to_final_turn.py"))
    steep = namespace["screen_base_to_final_turn"]()
    # The 60-degree bank drives the 2 g accelerated stall above pattern speed -> FAIL.
    assert steep.status is CheckStatus.FAIL
    assert steep.entries[0].name == "approach speed vs accelerated stall"
    # Easing to a 30-degree bank restores the 1.3 Vs approach margin.
    shallow = namespace["screen_disciplined_turn"]()
    assert shallow.entries[0].passed
    assert shallow.status is CheckStatus.PASS

    # The load factor a 30-degree bank pulls — the secant the docstring names.
    stall = namespace["accelerated_stall_speed"]
    level = namespace["WINGS_LEVEL_STALL_SPEED"]
    factor = namespace["load_factor_from_bank_angle"]
    _assert_narrates(
        "base_to_final_turn.py",
        1.0 / math.cos(math.radians(namespace["SHALLOW_BANK"])),
        # Both accelerated stall speeds the prose quotes, in the knots it quotes them in.
        *(
            stall(level_stall_speed=level, load_factor=factor(bank_angle=bank)).to("knot").magnitude
            for bank in (namespace["SHALLOW_BANK"], namespace["STEEP_BANK"])
        ),
    )


def test_roof_rack_rollover_example_raised_cg_tips_it():
    namespace = runpy.run_path(str(_EXAMPLES / "roof_rack_rollover.py"))
    loaded = namespace["screen_roof_loaded"]()
    # The roof box raises the CG, dropping the rollover speed below the ramp speed -> FAIL.
    assert loaded.status is CheckStatus.FAIL
    assert loaded.entries[0].name == "rollover speed vs ramp speed"
    # Empty, the low CG clears the same ramp at the same speed.
    empty = namespace["screen_empty"]()
    assert empty.entries[0].passed
    assert empty.status is CheckStatus.PASS

    # The empty stability factor and the lateral acceleration the ramp demands, which
    # is the comparison the whole example makes.
    from anvilate.analysis import STANDARD_GRAVITY

    speed = namespace["RAMP_SPEED"].to("m/s").magnitude
    _assert_narrates(
        "roof_rack_rollover.py",
        namespace["static_stability_factor"](
            track_width=namespace["TRACK_WIDTH"],
            center_of_gravity_height=namespace["EMPTY_CG_HEIGHT"],
        ),
        namespace["static_stability_factor"](
            track_width=namespace["TRACK_WIDTH"],
            center_of_gravity_height=namespace["ROOF_LOADED_CG_HEIGHT"],
        ),
        speed**2
        / (namespace["RAMP_RADIUS"].to("m").magnitude * STANDARD_GRAVITY.to("m/s**2").magnitude),
        loaded.entries[0].safety_factor,
        empty.entries[0].safety_factor,
    )


def test_laser_cutter_beam_expander_example_widening_tightens_focus():
    namespace = runpy.run_path(str(_EXAMPLES / "laser_cutter_beam_expander.py"))
    raw = namespace["screen_raw_beam"]()
    # The raw 2 mm beam focuses larger than the required kerf spot -> FAIL.
    assert raw.status is CheckStatus.FAIL
    assert raw.entries[0].name == "focused spot vs required kerf"
    # A 2x beam expander halves the spot and clears the requirement.
    expanded = namespace["screen_expanded_beam"]()
    assert expanded.entries[0].passed
    assert expanded.status is CheckStatus.PASS
    _assert_narrates_computed("laser_cutter_beam_expander.py", namespace)


def test_control_valve_sizing_example_undersized_valve_fails():
    namespace = runpy.run_path(str(_EXAMPLES / "control_valve_sizing.py"))
    undersized = namespace["screen_undersized_valve"]()
    # The Cv 50 valve falls short of the duty's required Cv -> FAIL.
    assert undersized.status is CheckStatus.FAIL
    assert undersized.entries[0].name == "rated Cv vs required Cv"
    # The Cv 80 valve passes with margin.
    selected = namespace["screen_selected_valve"]()
    assert selected.entries[0].passed
    assert selected.status is CheckStatus.PASS

    # Both margins the docstring quotes against the required Cv.
    _assert_narrates(
        "control_valve_sizing.py",
        undersized.entries[0].safety_factor,
        selected.entries[0].safety_factor,
        # The duty's required Cv, which is the number both valves are judged against.
        namespace["required_flow_coefficient"](
            flow_rate=namespace["DESIGN_FLOW"],
            pressure_drop=namespace["ALLOTTED_PRESSURE_DROP"],
            specific_gravity=namespace["WATER_SPECIFIC_GRAVITY"],
        ),
    )


def test_batch_reactor_conversion_example_slow_batch_misses_spec():
    namespace = runpy.run_path(str(_EXAMPLES / "batch_reactor_conversion.py"))
    slow = namespace["screen_slow_batch"]()
    # The base-temperature batch cannot reach 95% conversion in the 2-hour hold -> FAIL.
    assert slow.status is CheckStatus.FAIL
    assert slow.entries[0].name == "available hold vs conversion time"
    # Raising the rate constant fits the same hold.
    hot = namespace["screen_hot_batch"]()
    assert hot.entries[0].passed
    assert hot.status is CheckStatus.PASS

    # The unconverted fraction the docstring's arithmetic runs on, and the hot batch's
    # margin — neither is written in the code.
    _assert_narrates(
        "batch_reactor_conversion.py",
        1.0 - namespace["TARGET_CONVERSION"],
        slow.entries[0].safety_factor,
        hot.entries[0].safety_factor,
    )


def test_double_slit_wavelength_bench_example_short_bench_fails():
    namespace = runpy.run_path(str(_EXAMPLES / "double_slit_wavelength_bench.py"))
    short = namespace["screen_short_bench"]()
    # The 1 m bench packs the fringes too fine to read cleanly -> FAIL.
    assert short.status is CheckStatus.FAIL
    assert short.entries[0].name == "fringe spacing vs readable limit"
    # Doubling the screen distance widens the fringes past the readable limit.
    long_bench = namespace["screen_long_bench"]()
    assert long_bench.entries[0].passed
    assert long_bench.status is CheckStatus.PASS

    # The fringe spacing at each screen distance, in millimetres.
    _assert_narrates(
        "double_slit_wavelength_bench.py",
        *(
            namespace["double_slit_fringe_spacing"](
                wavelength=namespace["WAVELENGTH"],
                slit_separation=namespace["SLIT_SEPARATION"],
                screen_distance=distance,
            )
            .to("mm")
            .magnitude
            for distance in (
                namespace["SHORT_SCREEN_DISTANCE"],
                namespace["LONG_SCREEN_DISTANCE"],
            )
        ),
        long_bench.entries[0].safety_factor,
        short.entries[0].safety_factor,
    )


def test_trawler_hull_speed_example_short_hull_falls_short():
    namespace = runpy.run_path(str(_EXAMPLES / "trawler_hull_speed.py"))
    short = namespace["screen_short_hull"]()
    # The 25 ft waterline's hull speed is below the 8-knot schedule -> FAIL.
    assert short.status is CheckStatus.FAIL
    assert short.entries[0].name == "hull speed vs scheduled speed"
    # A longer waterline raises the hull speed above the schedule.
    long_hull = namespace["screen_long_hull"]()
    assert long_hull.entries[0].passed
    assert long_hull.status is CheckStatus.PASS
    _assert_narrates_computed(
        "trawler_hull_speed.py",
        namespace,
        # The 40 ft waterline the second hull is declared with.
        namespace["LONG_WATERLINE"].to("m").magnitude,
    )


def test_ultrasonic_flaw_standoff_example_large_probe_buries_flaw():
    namespace = runpy.run_path(str(_EXAMPLES / "ultrasonic_flaw_standoff.py"))
    large = namespace["screen_large_probe"]()
    # The 10 mm probe's near field swallows the 15 mm flaw -> FAIL.
    assert large.status is CheckStatus.FAIL
    assert large.entries[0].name == "flaw depth vs near-field length"
    # A smaller probe shortens the near field and clears the flaw.
    small = namespace["screen_small_probe"]()
    assert small.entries[0].passed
    assert small.status is CheckStatus.PASS
    _assert_narrates_computed("ultrasonic_flaw_standoff.py", namespace)


def test_isolator_amplifies_example_flips_between_vibration_and_shock():
    namespace = runpy.run_path(str(_EXAMPLES / "isolator_amplifies_at_running_speed.py"))
    selection = namespace["screen_isolator_selection"]()
    # The two soft pads clear the 10% target; the hard pad lands in the amplification
    # region and the entry says so rather than reporting a bare 5.69.
    by_name = {e.name: e for e in selection.entries}
    assert by_name["20 mm neoprene"].status is CheckStatus.PASS
    assert by_name["8 mm ribbed pad"].status is CheckStatus.PASS
    hard = by_name["0.5 mm hard pad"]
    assert hard.status is CheckStatus.FAIL
    assert "AMPLIFIES" in hard.detail

    # The same softness question inverts for shock: the vibration mount is impulsive and
    # passes, while stiffening it to the spectrum peak makes the drop worse.
    shock = {e.name: e for e in namespace["screen_transport_shock"]().entries}
    assert shock["3.5 Hz (the vibration mount)"].status is CheckStatus.PASS
    assert "impulsive" in shock["3.5 Hz (the vibration mount)"].detail
    assert shock["73 Hz (the spectrum peak)"].status is CheckStatus.FAIL
    assert "amplifying" in shock["73 Hz (the spectrum peak)"].detail
    assert (
        shock["300 Hz (near-rigid)"].safety_factor
        > shock["73 Hz (the spectrum peak)"].safety_factor
    )
    _assert_narrates_rendered(
        "isolator_amplifies_at_running_speed.py",
        namespace,
        # The 1450 rpm forcing frequency the paragraph opens on.
        namespace["RUNNING_SPEED"].to("Hz").magnitude,
    )


def test_the_isolator_examples_docstring_numbers_are_its_own_spectrum():
    """The three mounts the docstring narrates: its ratio, its amplification, its g.

    The statuses the test above asserts are true of a great many triples. These are the
    numbers the example argues from — that the same softening helps on one side of the
    spectrum's peak and hurts on the other — and each is derived here from the mount
    frequency the sentence names rather than from the ratio it rounds to.
    """
    from anvilate.analysis import half_sine_shock_amplification

    source = (_EXAMPLES / "isolator_amplifies_at_running_speed.py").read_text()
    docstring = source.split('"""')[1]
    pulse = Quantity.parse("11 ms")
    clauses = [part for part in docstring.split("\n- ") if "τ/T = " in part]
    assert len(clauses) == 3, "the shock narrative in the example's docstring has moved"

    for clause in clauses:
        stated = re.search(r"(\d+(?:\.\d+)?) Hz\D+τ/T = ([\d.]+)", clause)
        assert stated is not None, f"a mount clause no longer names its frequency: {clause!r}"
        frequency = Quantity(magnitude=float(stated.group(1)), unit="Hz")
        # The ratio is τ·f_n, and the docstring rounds it to the digits it prints.
        digits = len(stated.group(2).split(".")[1])
        ratio = pulse.to("s").magnitude * frequency.magnitude
        assert round(ratio, digits) == pytest.approx(float(stated.group(2)), abs=1e-12)

        amplification = half_sine_shock_amplification(
            pulse_duration=pulse, natural_frequency=frequency
        )
        claimed = re.search(r"amplification(?: is)? (\d+\.\d+)", clause)
        if claimed is not None:
            assert amplification == pytest.approx(float(claimed.group(1)), abs=5e-3)
        arrives = re.search(r"(?:it |30 g drop )?arrives\s+as ([\d.]+) g", clause)
        assert arrives is not None, f"a mount clause no longer says what arrives: {clause!r}"
        assert 30.0 * amplification == pytest.approx(float(arrives.group(1)), abs=0.5)


def test_lipped_channel_dsm_example_shifts_its_governing_mode_with_length():
    namespace = runpy.run_path(str(_EXAMPLES / "lipped_channel_dsm.py"))
    card = namespace["screen_column_lengths"]()
    by_name = {e.name: e for e in card.entries}
    # Three lengths, three different governing modes — the whole point of the example.
    assert "distortional buckling governs" in by_name["lipped channel at 1 m"].detail
    assert "local buckling governs" in by_name["lipped channel at 3 m"].detail
    assert "global buckling governs" in by_name["lipped channel at 6 m"].detail
    assert by_name["lipped channel at 1 m"].status is CheckStatus.PASS
    assert by_name["lipped channel at 6 m"].status is CheckStatus.FAIL
    # Without a finite-strip run there is nothing to screen against.
    (unrun,) = namespace["screen_without_a_buckling_analysis"]().entries
    assert unrun.status is CheckStatus.NOT_EVALUATED


def test_welded_aluminum_platform_beam_example_is_governed_by_the_weld():
    namespace = runpy.run_path(str(_EXAMPLES / "welded_aluminum_platform_beam.py"))
    card = namespace["screen_platform_beam"]()
    by_name = {e.name: e for e in card.entries}
    unwelded = by_name["unwelded member"]
    welded = by_name["welded at the connection"]
    missing = by_name["welded, no HAZ data supplied"]
    # The same beam under the same load: the weld is the whole difference.
    assert unwelded.status is CheckStatus.PASS
    assert welded.status is CheckStatus.FAIL
    assert welded.safety_factor is not None and unwelded.safety_factor is not None
    assert welded.safety_factor < unwelded.safety_factor / 2
    # Declared welds with no weld-affected properties never fall back to parent metal.
    assert missing.status is CheckStatus.NOT_EVALUATED
    assert "F_cyw" in missing.detail
    assert card.status is CheckStatus.FAIL

    # The block docs/aluminum-screening.md prints, line for line. Spot-checking the two
    # allowables left the governing sentence in front of them — "member buckling governs:
    # 87.38 MPa" — joined to nothing, and that is the half naming which limit state won.
    page = (_EXAMPLES.parent / "docs" / "aluminum-screening.md").read_text()
    block = re.search(r"names which governed:\n\n```\n(.*?)```", page, re.S)
    assert block is not None, "the screened block on aluminum-screening.md has moved"
    records = re.findall(
        r"^(\S.*?)\s+(pass|fail|not_evaluated)\s+SF\s+(\S+)\n((?:    .*\n)+)",
        block.group(1),
        re.M,
    )
    assert len(records) == len(card.entries), "the page no longer shows every check"
    for entry, (name, status, factor, detail) in zip(card.entries, records, strict=True):
        assert name.strip() == entry.name
        assert status == entry.status.value
        if factor != "—":
            assert entry.safety_factor == pytest.approx(float(factor), abs=0.005)
        else:
            assert entry.safety_factor is None
        # The page elides one clause with "..."; every fragment either side of it has to
        # appear, in order, in the detail the library actually renders.
        rest = " ".join(detail.split())
        for fragment in rest.split("..."):
            assert fragment.strip() in entry.detail, (entry.name, fragment)
    _assert_narrates_rendered("welded_aluminum_platform_beam.py", namespace)


def test_vessel_surface_flaw_fad_example_is_a_screening_margin_not_a_disposition():
    namespace = runpy.run_path(str(_EXAMPLES / "vessel_surface_flaw_fad.py"))
    card = namespace["screen_shell_flaw"]()
    by_name = {e.name: e for e in card.entries}
    service = by_name["service pressure, measured K_IC"]
    over = by_name["overpressure, measured K_IC"]
    estimated = by_name["service pressure, Charpy estimate"]

    assert service.status is CheckStatus.PASS
    assert service.safety_factor == pytest.approx(1.71, abs=0.02)
    # The load-line margin is NOT one over the fracture ratio: L_r rides out with K_r and
    # the curve has come down by the time the point reaches it.
    assert service.safety_factor is not None and service.safety_factor < 2.0
    assert over.status is CheckStatus.FAIL
    # A verdict resting on a Charpy correlation is never reported as a plain pass.
    assert estimated.status is CheckStatus.NOT_EVALUATED
    assert "correlation" in estimated.detail
    # The framing is part of the deliverable, not a garnish.
    for entry in card.entries[:2]:
        assert "screening margin" in entry.detail
        assert "qualified assessor" in entry.detail

    # The docstring's own five figures for the service case, plus the 1/K_r a reader
    # would infer and the diagram does not give.
    assessment = namespace["_assess"](
        namespace["SERVICE_HOOP"], namespace["TOUGHNESS"], estimate=False
    )
    _assert_narrates(
        "vessel_surface_flaw_fad.py",
        assessment.fracture_ratio,
        assessment.load_ratio,
        assessment.acceptable_fracture_ratio,
        assessment.load_line_margin,
        1.0 / assessment.fracture_ratio,
        over.safety_factor,
    )


def test_the_fitness_for_service_pages_three_rows_are_the_examples_scorecard():
    """The page prints a three-row scorecard and the sentence its argument turns on.

    The rows are the example's own entries — same flaw, three provenances — and the
    sentence is the page's whole reason for a FAD: K_r = 0.367 looks like 2.73 in hand
    and the load-line margin is 1.71, because riding the load line out raises L_r too.
    """
    page = (
        Path(__file__).resolve().parent.parent / "docs" / "fitness-for-service-screening.md"
    ).read_text()
    namespace = runpy.run_path(str(_EXAMPLES / "vessel_surface_flaw_fad.py"))
    by_name = {e.name: e for e in namespace["screen_shell_flaw"]().entries}

    rows = re.findall(
        r"\n([a-z][^\n]*?)\s{2,}(pass|fail|not_evaluated)\s+margin\s+([\d.]+|—)", page
    )
    assert len(rows) == 3, "the scorecard block on the fitness-for-service page has moved"
    for name, status, margin in rows:
        entry = by_name[name]
        assert entry.status.value == status
        if margin == "—":
            assert entry.safety_factor is None
        else:
            assert entry.safety_factor == pytest.approx(float(margin), abs=5e-3)

    # The sentence: the fracture ratio, the margin a reader would infer from it, and the
    # margin the diagram actually gives.
    sentence = re.search(
        r"K_r = (\d+\.\d+) would suggest (\d+\.\d+) in hand; the real margin\s+is (\d+\.\d+)", page
    )
    assert sentence is not None, "the page no longer contrasts 1/K_r against the load-line margin"
    fracture_ratio, naive, real = (float(g) for g in sentence.groups())
    assessment = namespace["_assess"](
        namespace["SERVICE_HOOP"], namespace["TOUGHNESS"], estimate=False
    )
    assert assessment.fracture_ratio == pytest.approx(fracture_ratio, abs=5e-4)
    assert 1.0 / assessment.fracture_ratio == pytest.approx(naive, abs=5e-3)
    assert assessment.load_line_margin == pytest.approx(real, abs=5e-3)
    assert real < naive, "the page's contrast is the point of the paragraph"


def test_feature_control_frame_example_refuses_the_five_illegal_callouts():
    namespace = runpy.run_path(str(_EXAMPLES / "feature_control_frame_legality.py"))
    FeatureControlFrame_ = namespace["FeatureControlFrame"]

    legal = namespace["legal_frame"]()
    assert legal.render() == "⌖ | Ø0.2 mm Ⓜ | A | B Ⓜ | C"
    # The 1D contribution the docstring works out, with the bonus its Ⓜ earns.
    _assert_narrates(
        "feature_control_frame_legality.py",
        namespace["position_stack_contribution"](legal, bonus=Quantity.parse("0.1 mm"))
        .to("mm")
        .magnitude,
    )

    # Each of the five builds a frame a drawing can carry and this model will not.
    illegal = namespace["illegal_frames"]()
    assert len(illegal) == 5
    for _label, kwargs in illegal:
        with pytest.raises(pydantic.ValidationError):
            FeatureControlFrame_(**kwargs)

    # The same symmetry callout is legal on the edition that still has it.
    assert namespace["legacy_symmetry"]().render() == "⌯ | 0.05 mm | A"

    contribution = namespace["position_stack_contribution"]
    Quantity_ = namespace["Quantity"]
    assert contribution(legal).to("mm").magnitude == pytest.approx(0.1)
    assert contribution(legal, bonus=Quantity_.parse("0.1 mm")).to("mm").magnitude == (
        pytest.approx(0.15)
    )


def test_mcp_server_session_example_drives_a_real_subprocess():
    """The one example that does not import the library: it starts the server the way a
    client does and reads its stdout."""
    namespace = runpy.run_path(str(_EXAMPLES / "mcp_server_session.py"))
    responses = namespace["session"]()
    by_id = {r.get("id"): r for r in responses}

    # Seven messages in, six responses from that batch — the notification takes none —
    # and then two dependent calls use the handles returned by validation and build.
    assert len(namespace["_requests"]()) == 7
    assert len(responses) == 9
    assert by_id[1]["result"]["protocolVersion"] == "2026-07-28"
    assert len(by_id[2]["result"]["tools"]) == 12

    # A document that is not a spec: both tools that take one refuse it the same way.
    screened, built = by_id[3]["error"], by_id[4]["error"]
    assert screened["code"] == built["code"] == -32602
    assert screened["data"]["remedies"] == built["data"]["remedies"]
    assert any("add `description`" in remedy for remedy in screened["data"]["remedies"])

    # The second real call: a scorecard, whose analytical tier is a named gap rather than
    # an absent entry — a Design Spec declares no element type for a pack screen to select.
    # The material resolves, so the card mixes a pass with a gap: the exact shape in which
    # "nothing failed" and "everything passed" are different sentences.
    card = by_id[5]["result"]["structuredContent"]["scorecard"]
    assert [entry["status"] for entry in card["entries"]] == ["not_evaluated", "pass"]
    assert "declares no structural element type" in card["entries"][0]["detail"]

    # The geometry build is real, and its handle produces a PNG image attachment.
    built = by_id[6]["result"]["structuredContent"]
    geometry = built["geometry"]
    assert geometry["pattern"] == "base_plate/1" and geometry["valid"] is True
    viewport_result = by_id[7]["result"]
    assert "structuredContent" not in viewport_result
    summary, image = viewport_result["content"]
    assert summary["text"].startswith("iso view, 640x480 px, image/png")
    assert image["type"] == "image" and image["mimeType"] == "image/png"
    assert by_id[9]["result"]["structuredContent"]["measurement"] == {
        "query": "area:top",
        "value": 72_000,
        "unit": "mm^2",
        "feature": "top",
    }

    # And the round trip subjects exist for: the card came back with a handle, and reading
    # that handle returns the same card, with no memory in the server between the two calls.
    handle = by_id[5]["result"]["structuredContent"]["subject"]
    assert handle.startswith("sha256:")
    assert by_id[8]["result"]["structuredContent"]["scorecard"] == card


def test_timber_lateral_stability_example_fails_the_rafter_that_bending_stress_passes():
    namespace = runpy.run_path(str(_EXAMPLES / "timber_beam_lateral_stability.py"))
    from anvilate.scorecard import CheckStatus

    skipped = namespace["screen"]("bending (C_L skipped)", None)
    assert skipped.status is CheckStatus.PASS
    assert skipped.safety_factor == pytest.approx(1.42, abs=0.01)

    study = namespace["bracing_study"]()
    labels = [label for label, _, _ in study]
    assert labels == ["supports only", "one strut at midspan", "struts at the third points"]
    factors = [c_l for _, c_l, _ in study]
    assert factors == pytest.approx([0.402, 0.683, 0.834], abs=0.001)
    # One strut is not enough, which is the point of showing three.
    statuses = [entry.status for _, _, entry in study]
    assert statuses == [CheckStatus.FAIL, CheckStatus.FAIL, CheckStatus.PASS]
    ratios = [entry.safety_factor for _, _, entry in study]
    assert ratios == pytest.approx([0.57, 0.97, 1.18], abs=0.01)

    # The docstring's own figures: the three stability factors, the three margins, the
    # F'_b mistake, and the two coefficients it contrasts.
    from anvilate.analysis import nds_bending_buckling_stress, nds_euler_buckling_stress

    modulus = namespace["E_MIN"]
    coefficients = [
        stress(min_modulus=modulus, slenderness_ratio=10.0).to("psi").magnitude
        * 100.0
        / modulus.to("psi").magnitude
        for stress in (nds_bending_buckling_stress, nds_euler_buckling_stress)
    ]
    _assert_narrates(
        "timber_beam_lateral_stability.py",
        *factors,
        *ratios,
        namespace["stability_factor_given_the_adjusted_value"](),
        *coefficients,
    )

    # The number the example's docstring and docs/timber-screening.md both quote for the
    # F'_b mistake, which nothing checked until now: a plausible figure beside a correct
    # mechanism reads as verified and is not.
    overstated = namespace["stability_factor_given_the_adjusted_value"]()
    assert overstated == pytest.approx(0.830, abs=0.001)
    assert overstated / factors[0] == pytest.approx(2.07, abs=0.01), "more than double"


def test_branch_reinforcement_example_shows_the_zone_height_the_run_does_not_set():
    namespace = runpy.run_path(str(_EXAMPLES / "branch_reinforcement_zone.py"))
    from anvilate.scorecard import CheckStatus

    bare = namespace["weldolet"]()
    # L4 is the lesser of the two terms, and here the branch's is the smaller one.
    assert bare.height.magnitude == pytest.approx(2.5 * 2.51, rel=1e-9)
    assert bare.height.magnitude < 2.5 * 4.18

    # Reading L4 as the run's term alone credits 67% more branch area than it earns.
    naive = namespace["naive_branch_credit"]()
    assert naive / bare.branch_excess.magnitude == pytest.approx(1.67, abs=0.01)

    # The five areas and zone heights the docstring argues from, in mm and mm².
    padded = namespace["padded_weldolet"]()
    _assert_narrates(
        "branch_reinforcement_zone.py",
        bare.height.magnitude,
        padded.height.magnitude,
        bare.available.magnitude,
        padded.available.magnitude,
        bare.required.magnitude,
    )
    assert bare.available.magnitude == pytest.approx(37.03, abs=0.01)
    assert bare.run_excess.magnitude + naive == pytest.approx(55.91, abs=0.01)
    # Both are short of the 81.95 mm² required, which is the honest part of the example:
    # the mistake does not flip this verdict, it flips how big a pad you go buy.
    assert bare.required.magnitude == pytest.approx(81.95, abs=0.01)
    assert namespace["verdict"]().status is CheckStatus.FAIL

    # A pad lengthens the branch's zone until the run's cap binds, and no further.
    padded = namespace["padded_weldolet"]()
    assert padded.height.magnitude == pytest.approx(2.5 * 4.18, rel=1e-9)
    assert padded.branch_excess.magnitude > bare.branch_excess.magnitude


def test_agent_driving_eval_example_ranks_the_worse_model_ahead_on_the_naive_average():
    namespace = runpy.run_path(str(_EXAMPLES / "agent_driving_eval.py"))
    reports = namespace["reports"]()
    a, b = reports["model-a"], reports["model-b"]

    # The finding: averaged over every run, the model that gave up looks more efficient.
    naive_a = sum(o.iterations for o in a.outcomes) / len(a.outcomes)
    naive_b = sum(o.iterations for o in b.outcomes) / len(b.outcomes)
    assert naive_b < naive_a
    # Over completed runs, which is what the library reports, the order is honest.
    assert a.mean_iterations == pytest.approx(2.0)
    assert b.mean_iterations == pytest.approx(1.0)
    assert (a.completion_rate, b.completion_rate) == (1.0, 0.5)

    # An invented tool name is a different finding from a malformed argument.
    assert [t for o in b.outcomes for t in o.unknown_tools] == ["fix_the_bracket"]

    # The two-task set deliberately does not cover the surface, and the gate says so.
    issues = namespace["task_set_issues"](namespace["tasks"]())
    assert len(issues) == 1 and "never touched" in issues[0]


def test_feature_control_frame_drawing_example_moves_all_three_consumers(tmp_path):
    namespace = runpy.run_path(str(_EXAMPLES / "feature_control_frame_drawing.py"))
    frame = namespace["hole_position_frame"]()
    text, definition_type, edges = namespace["three_consumers"](frame)

    assert text == "⌖ | Ø0.2 mm Ⓜ | A | B Ⓜ | C"
    assert definition_type == "PositionCharacteristicDefinitionType"
    # Symbol, value, and one compartment per datum — edges bound them, so one more.
    assert len(edges) == 3 + len(frame.datums)
    assert list(edges) == sorted(edges)

    path = namespace["draw"](tmp_path / "callout.dxf")
    assert path.exists() and path.stat().st_size > 0


def test_frame_interop_example_screens_forces_it_did_not_compute():
    namespace = runpy.run_path(str(_EXAMPLES / "frame_member_forces_to_checks.py"))

    card, lines = namespace["screen"]()
    assert card.status is CheckStatus.PASS
    # The sign convention is what makes this a compression check at all: unflipped, the
    # -180 kN reads as tension and the screen routes to a different clause.
    joined = "\n".join(lines)
    assert "axial: 180 kN governing at 0 m" in joined
    # Each component governs at its own station.
    assert "major_bending: 148 kN·m governing at 3 m" in joined
    # Provenance names the tool, the version and the load case, and says Anvilate did not
    # compute these numbers.
    assert "Pynite 1.1.0" in joined
    assert "it did not compute them" in joined
    assert "sectionproperties 3.2.1" in joined
    # What was not screened is as visible as what was.
    assert "not screened: T" in joined
    assert "no shear form factor supplied" in joined
    # A major/minor swap on this section would overstate the flexural capacity 4.4x.
    assert namespace["major_over_minor_modulus"]() == pytest.approx(4.4, abs=0.05)


def test_lifter_verification_example_never_renders_a_plan_as_evidence():
    namespace = runpy.run_path(str(_EXAMPLES / "lifter_verification_matrix.py"))

    plan = namespace["build_plan"]()
    # Two physical items over three checks, one analysis-only, one unresolved.
    assert [item.name for item in plan.items] == ["Proof load test", "Dimensional inspection"]
    assert plan.analysis_only == ("weld throat",)
    assert [name for name, _ in plan.unresolved] == ["fatigue"]
    # The proof load is 1.25x rated and the acceptance line carries the 80% rating rule
    # that is the same statement inverted.
    proof = plan.items[0]
    assert "125 kN" in proof.acceptance
    assert "80% of the load sustained" in proof.acceptance
    # The three figures the acceptance line rests on: the proof factor, its inverse,
    # and the instrument accuracy a tenth of the pin tolerance demands.
    from anvilate import verification as _verification

    _assert_narrates(
        "lifter_verification_matrix.py",
        _verification._PROOF_LOAD_FACTOR,
        _verification._RATED_LOAD_FRACTION_OF_TEST,
        _verification._TEST_ACCURACY_RATIO * namespace["PIN_TOLERANCE"].to("mm").magnitude,
    )
    # Nothing performed: the plan is not_evaluated no matter how green the analysis is.
    assert plan.status is CheckStatus.NOT_EVALUATED
    assert plan.verified == ()

    performed = namespace["after_proof_test"]()
    proof = next(i for i in performed.items if i.name == "Proof load test")
    assert proof.status is CheckStatus.PASS
    # And the plan is still open, because the inspection has not been done.
    assert performed.status is CheckStatus.NOT_EVALUATED


def test_lightest_bracket_example_shows_all_three_ways_a_sweep_lies():
    namespace = runpy.run_path(str(_EXAMPLES / "lightest_passing_bracket.py"))
    SamplingStrategy_ = namespace["SamplingStrategy"]

    full = namespace["sweep"]()
    assert len(full.points) == 81
    assert len(full.feasible) == 26
    assert len(full.front) == 5
    assert full.provisional is False

    # Lie 1: the lightest thing in the box fails, and is 3.75x lighter than the lightest
    # thing that works. An optimiser that ranks by mass alone returns it.
    lightest_evaluated = min(full.points, key=lambda p: p.objectives["mass"])
    assert lightest_evaluated.feasible is False
    assert lightest_evaluated.objectives["mass"] == pytest.approx(0.2512, rel=1e-3)
    lightest_passing = full.best("mass")
    assert lightest_passing.objectives["mass"] == pytest.approx(0.942, rel=1e-3)

    # Lie 2: two thirds of the box is unbuildable, and those points are kept and labelled.
    assert len(full.points) - len(full.feasible) == 55
    assert all(p.governing_check for p in full.points)

    # Lie 3: a truncated grid is the first rows, not a sample — 20 points, none feasible,
    # and best() says None rather than naming one of them.
    truncated = namespace["sweep"](budget=20)
    assert truncated.provisional is True
    assert truncated.coverage == pytest.approx(20 / 81)
    assert truncated.feasible == ()
    assert truncated.best("mass") is None
    # The same budget spent on Halton finds the feasible region the grid never reached.
    halton = namespace["sweep"](budget=20, strategy=SamplingStrategy_.HALTON)
    assert len(halton.feasible) == 7
    assert halton.best("mass").objectives["mass"] == pytest.approx(1.097, rel=1e-3)


def test_the_exploration_pages_numbers_are_the_sweeps_own():
    """`docs/design-space-exploration.md` argues from one bracket sweep, unopened.

    The summary line it prints, the three masses its "the lightest design is not the
    lightest design" claim turns on, the infeasible count, the truncated-budget row and
    the Halton row that is the page's whole argument for a low-discrepancy sequence.
    """
    from anvilate.explore import halton_sequence

    page = " ".join(
        (Path(__file__).resolve().parent.parent / "docs" / "design-space-exploration.md")
        .read_text()
        .split()
    )
    namespace = runpy.run_path(str(_EXAMPLES / "lightest_passing_bracket.py"))
    full = namespace["sweep"]()

    # The example's own docstring tabulates the five front designs and the lightest
    # infeasible one; every figure in it comes from the sweep.
    front = sorted(full.front, key=lambda point: -point.objectives["mass"])
    lightest_point = min(full.points, key=lambda point: point.objectives["mass"])
    _assert_narrates(
        "lightest_passing_bracket.py",
        *(point.objectives["mass"] for point in front),
        *(point.governing_safety_factor for point in front),
        lightest_point.objectives["mass"],
        front[-1].objectives["mass"] / lightest_point.objectives["mass"],
        # The Halton row of the budget table, and the front's two ends as the "Lie 2"
        # paragraph rounds them.
        namespace["sweep"](budget=20, strategy=namespace["SamplingStrategy"].HALTON)
        .best("mass")
        .objectives["mass"],
        front[-1].objectives["mass"],
        front[0].objectives["mass"],
    )

    summary = re.search(
        r"# cantilever bracket: (\d+) of (\d+) points evaluated \((\d+)%, (\w+)\), "
        r"(\d+) feasible, (\d+) on the front",
        page,
    )
    assert summary is not None, "the summary line on the exploration page has moved"
    assert full.summary() == summary.group(0).lstrip("# ")

    masses = re.search(
        r"lightest thing in the box is ([\d.]+) kg and it fails bending\. "
        r"The lightest one that \*works\* is ([\d.]+) kg — \*\*([\d.]+)×",
        page,
    )
    assert masses is not None, "the page no longer contrasts the two lightest designs"
    lightest = min(full.points, key=lambda p: p.objectives["mass"])
    assert lightest.feasible is False
    assert lightest.objectives["mass"] == pytest.approx(float(masses.group(1)), abs=5e-4)
    passing = full.best("mass").objectives["mass"]
    assert passing == pytest.approx(float(masses.group(2)), abs=5e-4)
    assert passing / lightest.objectives["mass"] == pytest.approx(float(masses.group(3)), abs=5e-3)

    infeasible = re.search(r"(\w+)-five of the\s+eighty-one points are infeasible", page)
    assert infeasible is not None, "the page no longer counts the infeasible points"
    assert len(full.points) - len(full.feasible) == {"Fifty": 55}[infeasible.group(1)]

    # The truncated sweep: the budget, the coverage it reports, and the two strategies.
    truncated = re.search(
        r"Cap the budget at (\d+) points and the result is `provisional`, reports (\d+)% "
        r"coverage, and finds \*\*zero feasible designs\*\*",
        page,
    )
    assert truncated is not None, "the truncated-sweep paragraph has moved"
    budget = int(truncated.group(1))
    grid = namespace["sweep"](budget=budget)
    assert grid.provisional is True
    assert 100.0 * grid.coverage == pytest.approx(float(truncated.group(2)), abs=0.5)
    assert grid.feasible == ()

    row = re.search(r"\| Halton \| (\d+) \| ([\d.]+) kg \|", page)
    assert row is not None, "the Halton row of the budget table has moved"
    halton = namespace["sweep"](budget=budget, strategy=namespace["SamplingStrategy"].HALTON)
    assert len(halton.feasible) == int(row.group(1))
    assert halton.best("mass").objectives["mass"] == pytest.approx(float(row.group(2)), abs=5e-4)
    assert grid.best("mass") is None, "the page's grid row says `None`"

    # The radical inverse the page writes out by hand, in both bases.
    bases = re.findall(r"base (\d) gives ([\d/, ]+?)(?: and|\.)", page)
    assert len(bases) == 2, "the page no longer writes out the radical inverse in both bases"
    for base, claimed in bases:
        wanted = []
        for term in claimed.split(", "):
            numerator, denominator = term.split("/")
            wanted.append(int(numerator) / int(denominator))
        dimension = [2, 3].index(int(base))
        drawn = [point[dimension] for point in halton_sequence(count=len(wanted), dimensions=2)]
        assert drawn == pytest.approx(wanted)


def test_the_geotechnical_hydraulics_and_masonry_pages_worked_blocks_run():
    """Three screening pages whose worked blocks print values nothing recomputed.

    Each block is executed as written and its inline comments asserted, and the sentence
    each page uses to narrate its example is checked against the example's own result —
    a wall's two stability factors and its toe pressure, and a masonry wall whose gravity
    utilization is comfortable while the combined ratio is not.
    """
    from anvilate.analysis import (
        darcy_friction_factor,
        darcy_weisbach_head_loss,
        masonry_allowable_axial_stress,
        masonry_allowable_flexural_stress,
        masonry_combined_stress_ratio,
        rankine_earth_pressure_coefficient,
        rankine_lateral_thrust,
        reynolds_number,
    )

    docs = Path(__file__).resolve().parent.parent / "docs"

    # --- geotechnical: the Rankine block, and the retaining-wall sentence -------------
    page = " ".join((docs / "geotechnical-screening.md").read_text().split())
    coefficient = re.search(
        r"rankine_earth_pressure_coefficient\(friction_angle=(\d+)\) # ([\d.]+) \(active\)", page
    )
    assert coefficient is not None, "the Rankine block on the geotechnical page has moved"
    angle = float(coefficient.group(1))
    assert rankine_earth_pressure_coefficient(friction_angle=angle) == pytest.approx(
        float(coefficient.group(2)), abs=5e-4
    )
    thrust = re.search(r"# (\d+) kN/m, acting at H/(\d)", page)
    assert thrust is not None, "the Rankine thrust comment has moved"
    resultant = rankine_lateral_thrust(
        unit_weight=Quantity.parse("18 kN/m**3"),
        height=Quantity.parse("4 m"),
        friction_angle=angle,
    )
    assert resultant.to("kN/m").magnitude == pytest.approx(float(thrust.group(1)), abs=0.5)

    wall = re.search(
        r"overturning \(FS ([\d.]+)\) and sliding \(FS ([\d.]+)\) both pass.*?"
        r"toe pressure climbs to (\d+) kPa",
        page,
    )
    assert wall is not None, "the retaining-wall sentence on the geotechnical page has moved"
    stability = runpy.run_path(str(_EXAMPLES / "retaining_wall_stability.py"))["wall_stability"]()
    assert stability["fs_overturning"] == pytest.approx(float(wall.group(1)), abs=5e-3)
    assert stability["fs_sliding"] == pytest.approx(float(wall.group(2)), abs=5e-3)
    assert stability["q_max_kpa"] == pytest.approx(float(wall.group(3)), abs=0.5)
    assert stability["q_min_kpa"] == 0.0, "the page says the heel lifts"

    # --- hydraulics: Reynolds, Swamee-Jain, and the head it produces -----------------
    page = " ".join((docs / "hydraulics-screening.md").read_text().split())
    block = re.search(
        r'kinematic_viscosity=Quantity\.parse\("(\S+) m\*\*2/s"\), \) # ([\d,]+) \(turbulent\) '
        r"f = darcy_friction_factor\(reynolds=re, relative_roughness=(\S+)\) # ([\d.]+) "
        r"\(Swamee-Jain\)(?:.|\n)*?# ([\d.]+) m",
        page,
    )
    assert block is not None, "the pipe-flow block on the hydraulics page has moved"
    reynolds = reynolds_number(
        velocity=Quantity.parse("2 m/s"),
        diameter=Quantity.parse("0.1 m"),
        kinematic_viscosity=Quantity.parse(f"{block.group(1)} m**2/s"),
    )
    assert reynolds == pytest.approx(float(block.group(2).replace(",", "")), rel=1e-9)
    friction = darcy_friction_factor(reynolds=reynolds, relative_roughness=float(block.group(3)))
    assert friction == pytest.approx(float(block.group(4)), abs=5e-5)
    head = darcy_weisbach_head_loss(
        friction_factor=friction,
        length=Quantity.parse("100 m"),
        diameter=Quantity.parse("0.1 m"),
        velocity=Quantity.parse("2 m/s"),
    )
    assert head.to("m").magnitude == pytest.approx(float(block.group(5)), abs=0.05)

    # --- masonry: the allowables block, and the utilization sentence -----------------
    page = " ".join((docs / "masonry-screening.md").read_text().split())
    flexural = re.search(
        r'masonry_allowable_flexural_stress\(masonry_strength=Quantity\.parse\("(\d+) MPa"\)\) '
        r"# ([\d.]+)\*f'm",
        page,
    )
    assert flexural is not None, "the masonry allowables block has moved"
    strength = Quantity.parse(f"{flexural.group(1)} MPa")
    assert masonry_allowable_flexural_stress(masonry_strength=strength).to(
        "MPa"
    ).magnitude == pytest.approx(float(flexural.group(2)) * strength.to("MPa").magnitude, rel=1e-9)
    unity = masonry_combined_stress_ratio(
        axial_stress=Quantity.parse("1.2 MPa"),
        allowable_axial_stress=masonry_allowable_axial_stress(
            masonry_strength=strength, slenderness_ratio=40
        ),
        flexural_stress=Quantity.parse("2.2 MPa"),
        allowable_flexural_stress=masonry_allowable_flexural_stress(masonry_strength=strength),
    )
    assert unity > 1.0, "the block's own numbers are the page's point"

    sentence = re.search(
        r"gravity utilization is a comfortable ([\d.]+) but whose combined ratio "
        r"climbs past ([\d.]+)",
        page,
    )
    assert sentence is not None, "the masonry page no longer narrates its example"
    check = runpy.run_path(str(_EXAMPLES / "masonry_wall_slenderness.py"))["wall_check"]()
    assert check["axial_utilization"] == pytest.approx(float(sentence.group(1)), abs=5e-3)
    assert check["axial_utilization"] < float(sentence.group(2)) < check["combined_unity"]


def test_spreader_beam_example_fails_only_once_the_device_weight_is_in_the_load():
    namespace = runpy.run_path(str(_EXAMPLES / "spreader_beam_device_screen.py"))
    Quantity_ = namespace["Quantity"]
    DesignCategory_ = namespace["DesignCategory"]

    lifter = namespace["device"]()
    assert lifter.design_load.to("kN").magnitude == pytest.approx(108.0, rel=1e-12)

    rated = namespace["screen_bail"](Quantity_.parse("100 kN")).entries[1]
    designed = namespace["screen_bail"](lifter.design_load).entries[1]
    # 8% more load against a 6% margin: the omission is small and the margin is smaller.
    assert rated.status is CheckStatus.PASS
    assert designed.status is CheckStatus.FAIL
    assert designed.safety_factor == pytest.approx(0.98, abs=0.01)
    # The category is worth 50% of every allowable and nothing in the geometry says which.
    as_a = namespace["screen_bail"](lifter.design_load, category=DesignCategory_.A).entries[1]
    assert as_a.status is CheckStatus.PASS
    assert as_a.safety_factor == pytest.approx(1.48, abs=0.01)
    # The three factors the docstring quotes, and the 1.25 in BTH-1's F_p.
    import inspect as _inspect

    from anvilate.analysis import bth1_allowable_stresses

    _assert_narrates_rendered(
        "spreader_beam_device_screen.py",
        namespace,
        rated.safety_factor,
        designed.safety_factor,
        as_a.safety_factor,
        _inspect.getsource(bth1_allowable_stresses).count("1.25") and 1.25,
    )

    # The bail table in docs/lifting-devices.md: the allowable, both stresses, and the
    # rated-load safety factor. Only the two failing figures were pinned before.
    page = (_EXAMPLES.parent / "docs" / "lifting-devices.md").read_text()
    allowable = float(re.search(r"vs F_p = ([\d.]+) MPa", page).group(1))
    rows = re.findall(r"\| rated[^|]*?(\d+) kN \| ([\d.]+) MPa \| \*{0,2}SF ([\d.]+)", page)
    assert len(rows) == 2, "the bail table has moved"
    for load, claimed_stress, claimed_sf in rows:
        entry = namespace["screen_bail"](Quantity_(magnitude=float(load), unit="kN")).entries[1]
        assert entry.safety_factor == pytest.approx(float(claimed_sf), abs=0.005)
        # The stress is the allowable over the factor, which is what the table shows.
        assert allowable / entry.safety_factor == pytest.approx(float(claimed_stress), abs=0.2)

    # And the sentence after the table, which is the page's argument for the category
    # being a decision rather than a default: the same overload passes as Category A.
    as_category_a = re.search(r"The same (\d+) kN bail as Category A passes at ([\d.]+)\.", page)
    assert as_category_a is not None, "the Category A sentence on lifting-devices.md has moved"
    recomputed = namespace["screen_bail"](
        Quantity_(magnitude=float(as_category_a.group(1)), unit="kN"),
        category=DesignCategory_.A,
    ).entries[1]
    assert recomputed.safety_factor == pytest.approx(float(as_category_a.group(2)), abs=0.005)
    assert recomputed.status is CheckStatus.PASS

    card = namespace["screen_device"]()
    assert card.status is CheckStatus.FAIL
    # Class 2 with no cycle data is not screened, and NOT_EVALUATED is not a pass.
    assert card.entries[-1].status is CheckStatus.NOT_EVALUATED


def test_loose_ring_flange_example_is_governed_by_the_bolt_up_not_the_pressure():
    namespace = runpy.run_path(str(_EXAMPLES / "loose_ring_flange_stress.py"))
    Quantity_ = namespace["Quantity"]

    loads = namespace["bolt_loads"]()
    required = loads["required_bolt_area"].to("mm**2").magnitude
    actual = loads["actual_bolt_area"].to("mm**2").magnitude
    # Bolts come in sizes: the joint is over-bolted 2.1x, and Appendix 2 charges the
    # flange for the bolt-up load a fitter can then actually apply.
    assert actual / required == pytest.approx(2.09, abs=0.02)

    # The two rings the docstring compares, on both conditions: the pressure-only
    # margin that looks comfortable, the seating margin that governs, and the 1/t²
    # the thicker ring buys.
    cards = {
        thickness: namespace["screen_flange"](Quantity.parse(f"{thickness} mm"))
        for thickness in (30, 40)
    }
    operating = {
        thickness: float(re.search(r"S_T ([\d.]+) MPa operating", card.entries[0].detail).group(1))
        for thickness, card in cards.items()
    }
    hot_allowable = namespace["FLANGE_ALLOWABLE_HOT"].to("MPa").magnitude
    _assert_narrates(
        "loose_ring_flange_stress.py",
        cards[30].entries[0].safety_factor,
        cards[40].entries[0].safety_factor,
        hot_allowable / operating[30],
        hot_allowable / operating[40],
        (40.0 / 30.0) ** 2,
        loads["required_bolt_area"].to("mm**2").magnitude,
        loads["actual_bolt_area"].to("mm**2").magnitude,
    )

    thin = namespace["screen_flange"](Quantity_.parse("30 mm"))
    thick = namespace["screen_flange"](Quantity_.parse("40 mm"))
    assert thin.status is CheckStatus.FAIL
    assert thick.status is CheckStatus.PASS
    # The condition that decides the thickness has no pressure in it at all. Checked on
    # pressure alone the 30 mm ring passes; it is the cold seating case that fails it.
    assert thin.entries[0].safety_factor == pytest.approx(0.73, abs=0.01)
    assert "seating governs" in thin.entries[0].detail
    assert thick.entries[0].safety_factor == pytest.approx(1.30, abs=0.01)

    # docs/pressure-equipment.md prints this comparison as a table: two stresses and two
    # safety factors per ring, against the two allowables named in its own header. Only
    # the two seating factors were pinned, as literals here rather than off the page.
    page = (_EXAMPLES.parent / "docs" / "pressure-equipment.md").read_text()
    header = re.search(
        r"\| Ring thickness \| Operating `S_T` \(vs (\d+) MPa hot\) "
        r"\| Seating `S_T` \(vs (\d+) MPa cold\) \| Verdict \|",
        page,
    )
    assert header is not None, "the ring-thickness table on pressure-equipment.md has moved"
    assert float(header.group(1)) == namespace["FLANGE_ALLOWABLE_HOT"].to("MPa").magnitude
    assert float(header.group(2)) == namespace["FLANGE_ALLOWABLE_AMBIENT"].to("MPa").magnitude
    rows = re.findall(
        r"\| (\d+) mm \| ([\d.]+) MPa — (\w+), SF ([\d.]+) "
        r"\| ([\d.]+) MPa — \*{0,2}(\w+), SF ([\d.]+)\*{0,2} \| (\w+) \|",
        page,
    )
    assert len(rows) == 2, "the ring-thickness table no longer has two rings"
    for (
        thickness,
        operating_stress,
        _,
        operating_sf,
        seating_stress,
        _,
        seating_sf,
        verdict,
    ) in rows:
        card = namespace["screen_flange"](Quantity_.parse(f"{thickness} mm"))
        entry = card.entries[0]
        assert card.status.value == verdict.lower()
        stresses = re.search(r"S_T ([\d.]+) MPa operating and ([\d.]+) MPa seating", entry.detail)
        assert stresses is not None
        # The table states whole MPa where the detail carries four figures.
        assert float(operating_stress) == pytest.approx(float(stresses.group(1)), abs=0.6)
        assert float(seating_stress) == pytest.approx(float(stresses.group(2)), abs=0.6)
        # Each stress divides its own allowable — which is the trap the section is about.
        assert float(operating_sf) == pytest.approx(
            float(header.group(1)) / float(stresses.group(1)), abs=5e-3
        )
        assert float(seating_sf) == pytest.approx(
            float(header.group(2)) / float(stresses.group(2)), abs=5e-3
        )
        # The reported factor is the governing one, and seating governs on both rings.
        assert entry.safety_factor == pytest.approx(float(seating_sf), abs=5e-3)

    over_bolted = re.search(
        r"the joint needs ([\d,]+) mm² of bolt and sixteen M20 studs supply ([\d,]+) mm²", page
    )
    assert over_bolted is not None, "the over-bolting sentence on pressure-equipment.md has moved"
    assert float(over_bolted.group(1).replace(",", "")) == pytest.approx(required, abs=0.5)
    assert float(over_bolted.group(2).replace(",", "")) == pytest.approx(actual, abs=0.5)


def test_pressure_vessel_example_fails_at_the_opening_before_it_fails_at_the_wall():
    namespace = runpy.run_path(str(_EXAMPLES / "pressure_vessel_nozzle_and_flange.py"))
    Quantity_ = namespace["Quantity"]
    thick = namespace["screen_vessel"](Quantity_.parse("14 mm"))
    thin = namespace["screen_vessel"](Quantity_.parse("8 mm"))

    assert thick.status is CheckStatus.PASS
    assert thin.status is CheckStatus.FAIL
    by_thin = {e.name: e for e in thin.entries}
    # The wall is still adequate for pressure; the hole in it is not. That gap is the
    # whole example, and it is the component nobody re-checks after trimming a wall.
    assert by_thin["shell wall (UG-27)"].status is CheckStatus.PASS
    assert by_thin["6 in nozzle opening"].status is CheckStatus.FAIL
    assert by_thin["6 in nozzle opening"].safety_factor is not None
    assert by_thin["6 in nozzle opening"].safety_factor == pytest.approx(0.49, abs=0.02)
    # Both walls' verdicts, and the two bolt areas the flange half turns on.
    # The two required bolt areas the flange half turns on: each load carried against
    # its own allowable, which is the distinction the paragraph is about.
    seating, operating, required_area = namespace["flange_bolt_area"]()
    _assert_narrates(
        "pressure_vessel_nozzle_and_flange.py",
        *(entry.safety_factor for entry in thick.entries if entry.safety_factor is not None),
        *(entry.safety_factor for entry in thin.entries if entry.safety_factor is not None),
        seating.to("N").magnitude / namespace["BOLT_ALLOWABLE_AMBIENT"].to("MPa").magnitude,
        required_area.to("mm**2").magnitude,
        namespace["shell_required_thickness"]().to("mm").magnitude,
        # The shell's inside radius, which the opening paragraph states.
        namespace["INSIDE_RADIUS"].to("mm").magnitude,
    )
    # Reinforcement depends on the wall's EXCESS, so it degrades far faster than the
    # wall does: 1.9x thinner shell, 3.4x worse opening.
    by_thick = {e.name: e for e in thick.entries}
    shell_ratio = (
        by_thick["shell wall (UG-27)"].safety_factor / by_thin["shell wall (UG-27)"].safety_factor
    )
    opening_ratio = (
        by_thick["6 in nozzle opening"].safety_factor / by_thin["6 in nozzle opening"].safety_factor
    )
    assert opening_ratio > shell_ratio

    seating, operating, area = namespace["flange_bolt_area"]()
    # The LOADS say seating governs — and that is the wrong conclusion. Each is carried
    # against its own allowable (172 MPa cold, 60 MPa hot), and per-allowable the
    # operating condition governs by 57%. Taking the larger load and dividing by one
    # allowable lands 36% short and names the wrong condition.
    assert seating.to("kN").magnitude > operating.to("kN").magnitude
    assert area.to("mm**2").magnitude == pytest.approx(operating.to("N").magnitude / 60.0, rel=1e-9)
    naive = seating.to("N").magnitude / 172.0
    assert naive < area.to("mm**2").magnitude
    assert naive / area.to("mm**2").magnitude == pytest.approx(0.638, abs=0.01)


def test_spreader_beam_example_passes_as_category_a_and_fails_as_category_b():
    namespace = runpy.run_path(str(_EXAMPLES / "spreader_beam_bth1_category.py"))
    DesignCategory = namespace["DesignCategory"]
    a = namespace["screen_spreader_beam"](DesignCategory.A)
    b = namespace["screen_spreader_beam"](DesignCategory.B)
    by_a = {e.name: e for e in a.entries}
    by_b = {e.name: e for e in b.entries}

    # Identical steel, identical load, identical geometry — only the design factor moves.
    assert by_a["beam bending"].status is CheckStatus.PASS
    assert by_b["beam bending"].status is CheckStatus.FAIL
    assert by_a["beam bending"].safety_factor == pytest.approx(1.15, abs=0.02)
    assert by_b["beam bending"].safety_factor == pytest.approx(0.77, abs=0.02)

    # docs/lifting-devices.md narrates this example: the bending stress, both allowables,
    # and the Category A output block it prints. Those were prose — the assertions above
    # hold the two safety factors and nothing holds the numbers they come from.
    page = (_EXAMPLES.parent / "docs" / "lifting-devices.md").read_text()
    narrative = re.search(
        r"running ([\d.]+) MPa in bending: the allowable is ([\d.]+) MPa as Category A and\s*\n?"
        r"([\d.]+) MPa as\s*\n?Category B",
        page,
    )
    assert narrative is not None, "the category narrative in docs/lifting-devices.md has moved"
    stress = namespace["beam_bending_stress"]().to("MPa").magnitude
    assert stress == pytest.approx(float(narrative.group(1)), abs=0.05)
    # The same sentence ends by restating both margins, which is what a reader carries
    # away from the paragraph — and a restatement drifts from the figures above it.
    restated = re.search(r"\*\*passes at SF ([\d.]+) and fails at ([\d.]+)\*\*", page)
    assert restated is not None, "the two-margin sentence on lifting-devices.md has moved"
    for claimed, entry in (
        (restated.group(1), by_a["beam bending"]),
        (restated.group(2), by_b["beam bending"]),
    ):
        assert entry.safety_factor == pytest.approx(float(claimed), abs=5e-3)
    assert float(restated.group(2)) < 1.0 < float(restated.group(1))
    for allowable, entry in (
        (narrative.group(2), by_a["beam bending"]),
        (narrative.group(3), by_b["beam bending"]),
    ):
        assert entry.safety_factor * stress == pytest.approx(float(allowable), abs=0.1)

    from anvilate.analysis.lifting_device import DesignCategory, ServiceClass

    # The Category A block the page prints, row by row: its header states the design
    # factor and the roll-up, and each row a status and a factor. Reading one row left
    # the rest — including the factor the beam-bending sentence above it argues from —
    # joined to nothing.
    block = re.search(r"```\nCategory A \(N_d = ([\d.]+)\) -> (\w+)\n((?:  .*\n)+)```", page)
    assert block is not None, "the Category A output block has moved"
    assert float(block.group(1)) == DesignCategory.A.design_factor
    assert block.group(2) == a.status.value
    rows = re.findall(r"^  (\S.*?)\s\s+(\w+)\s+SF\s+(\S+)$", block.group(3), re.M)
    assert len(rows) == len(a.entries), "the block no longer shows every check"
    for entry, (name, status, factor) in zip(a.entries, rows, strict=True):
        assert name.strip() == entry.name
        assert status == entry.status.value
        if factor == "—":
            assert entry.safety_factor is None
        else:
            assert entry.safety_factor == pytest.approx(float(factor), abs=0.005)
    # Every allowable scales by exactly 2/3 between the categories, so every margin does.
    # The two design factors the docstring names, and the Service Class 0 boundary,
    # from the enumerations that define them.
    _assert_narrates_computed(
        "spreader_beam_bth1_category.py",
        namespace,
        DesignCategory.A.design_factor,
        DesignCategory.B.design_factor,
        float(ServiceClass.CLASS_0.cycle_range[1]),
        by_a["beam bending"].safety_factor,
        by_b["beam bending"].safety_factor,
    )

    for name in ("beam bending", "lug net tension"):
        assert by_b[name].safety_factor == pytest.approx(
            by_a[name].safety_factor * 2.0 / 3.0, rel=1e-9
        )

    # 50,000 lifts is Service Class 1, which is not exempt — and with no stress range
    # supplied the fatigue row is NOT_EVALUATED, so even Category A does not roll up to
    # a clean pass. That is the honest answer, not a gap in the example.
    fatigue = next(e for e in a.entries if e.name.startswith("fatigue"))
    assert fatigue.status is CheckStatus.NOT_EVALUATED
    assert "Only Class 0 is exempt" in fatigue.detail
    assert a.status is CheckStatus.NOT_EVALUATED
    assert b.status is CheckStatus.FAIL


def test_bracket_redesign_example_is_dominated_by_the_material_the_yield_threw_away():
    namespace = runpy.run_path(str(_EXAMPLES / "bracket_redesign_embodied_carbon.py"))
    card = namespace["screen_bracket_variants"]()
    by_name = {e.name: e for e in card.entries}
    machined = by_name["machined from solid (35% yield)"]
    stamped = by_name["near-net stamping (88% yield)"]
    unsourced = by_name["stamping + unsourced fasteners"]

    # The lighter part is not automatically the lower-carbon one — the yield decides.
    assert machined.status is CheckStatus.FAIL
    assert stamped.status is CheckStatus.PASS
    assert machined.safety_factor is not None and stamped.safety_factor is not None
    assert stamped.safety_factor > 3 * machined.safety_factor
    assert "process loss carries 65%" in machined.detail
    # A material with no factor is not zero carbon.
    assert unsourced.status is CheckStatus.NOT_EVALUATED
    assert "fasteners" in unsourced.detail
    # Every line carries its scope and its screening label.
    for entry in (machined, stamped):
        assert "A1-A3" in entry.detail
        assert "screening estimate" in entry.detail

    # The block docs/embodied-carbon-screening.md prints, held against what the example
    # computes. It is an abridged rendering rather than byte-for-byte output, so the
    # numbers are extracted and compared — which is the part a reader would check.
    page = (_EXAMPLES.parent / "docs" / "embodied-carbon-screening.md").read_text()
    for entry, pattern in (
        (
            machined,
            r"machined from solid \(35% yield\)\s+fail\s+([\d.]+) kgCO2e \(([\d.]+)-([\d.]+)\)",
        ),
        (
            stamped,
            r"near-net stamping \(88% yield\)\s+pass\s+([\d.]+) kgCO2e \(([\d.]+)-([\d.]+)\)",
        ),
    ):
        claimed = re.search(pattern, page)
        assert claimed is not None, f"the block for {entry.name!r} has moved in the docs"
        for value in claimed.groups():
            assert f"{float(value):g}" in entry.detail, (
                f"docs/embodied-carbon-screening.md prints {value} for {entry.name!r}; "
                f"the example says {entry.detail[:80]}"
            )

    saving = re.search(
        r"takes ([\d.]+) kg off the part and ([\d.]+) kgCO2e off the estimate — (\d+)%", page
    )
    assert saving is not None, "the page no longer states the redesign saving"
    machined_kg = float(re.search(r"([\d.]+) kgCO2e", machined.detail).group(1))
    stamped_kg = float(re.search(r"([\d.]+) kgCO2e", stamped.detail).group(1))
    assert machined_kg - stamped_kg == pytest.approx(float(saving.group(2)), abs=0.05)
    assert 100 * (machined_kg - stamped_kg) / machined_kg == pytest.approx(
        float(saving.group(3)), abs=0.5
    )


def test_retrofit_example_fails_the_bundle_until_the_mix_is_signed_for():
    namespace = runpy.run_path(str(_EXAMPLES / "retrofit_two_code_editions.py"))
    card = namespace["screen_retrofit_bundle"]()
    by_name = {e.name: e for e in card.entries}
    assert by_name["new mezzanine only"].status is CheckStatus.PASS
    unwaived = by_name["whole bundle, unwaived"]
    waived = by_name["whole bundle, waived"]
    # Nothing about the structural checks changed between these two — what failed is the
    # claim the bundle was making about itself.
    assert unwaived.status is CheckStatus.FAIL
    assert "AISC 360 appears at editions 16, 22" in unwaived.detail
    assert waived.status is CheckStatus.PASS
    assert "engineer of record" in waived.detail
    # An edition other than the pinned one is reported in both, never the reason for the
    # failure.
    for entry in (unwaived, waived):
        assert "AISC 360-16 against the pinned 22" in entry.detail


def test_reviewer_dossier_example_puts_the_unevaluated_check_first():
    namespace = runpy.run_path(str(_EXAMPLES / "bracket_reviewer_dossier.py"))
    before, reviewed, after_change = namespace["review_the_bracket"]()
    order = [item.entry.name for item in before.items]
    # Ahead of the failure: a FAIL is already visible, a NOT_EVALUATED is the check that
    # silently is not there.
    assert order == ["fatigue", "deflection", "bending", "shear"]
    # The requirement the shear entry sits close to, from the card the example declares.
    _assert_narrates(
        "bracket_reviewer_dossier.py",
        namespace["BRACKET"].entries[1].required_safety_factor,
    )
    # `bending` passes at SF 3.0 and is still surfaced, because nobody sourced its input.
    assert before.items[2].entry.status is CheckStatus.PASS
    assert "nobody sourced" in before.items[2].headline
    # A recorded exception never changes the verdict.
    assert reviewed.items[1].entry.status is CheckStatus.FAIL
    assert reviewed.status is CheckStatus.FAIL
    assert "A. Engineer, P.E." in reviewed.summary()
    # And the review does not carry across a change to the design.
    assert after_change.stale_record is True
    assert "no longer applies" in after_change.summary()


def test_attested_bundle_example_reproduces_its_digest_and_catches_the_tamper():
    namespace = runpy.run_path(str(_EXAMPLES / "attested_evidence_bundle.py"))
    bundle, rebuilt, bumped, verified, tampered, unkeyed, unread = namespace["attest_the_lug"]()
    # Same inputs, same address; a materials-database bump moves it.
    assert bundle.digest == rebuilt.digest
    assert bundle.digest != bumped.digest
    assert verified.status is CheckStatus.PASS
    # HMAC is symmetric: tamper-evident, but it does not establish authorship.
    assert verified.attested is False
    assert tampered.status is CheckStatus.FAIL
    assert "'lug.dxf' digest mismatch" in tampered.problems[0]
    # A signature nobody checked is not a checked signature.
    assert unkeyed.status is CheckStatus.NOT_EVALUATED
    # A bundle that says more than this verifier knows how to read. Signed, verified, every
    # subject matching — and still not a pass, because part of what was attested was not
    # read. The three assertions are separate on purpose: a report that recorded the key and
    # still said PASS would satisfy the first and none of the others.
    assert unread.unread_predicate_keys == ("waivers",)
    from anvilate.attestation import SignatureState

    assert unread.signature_state is SignatureState.SYMMETRIC_VERIFIED
    assert not unread.problems and not unread.unchecked_subjects
    assert unread.status is CheckStatus.NOT_EVALUATED
    assert "predicate states waivers, not read here" in str(unread)

    # And an envelope that declares no payload type at all is refused, not defaulted: the
    # pre-authentication encoding binds the type, so a reader supplying it verifies against
    # a string the envelope never said.
    field, kind = namespace["read_an_envelope_that_declares_no_type"]()
    assert (field, kind) == ("payloadType", "missing")


def test_plated_shaft_callouts_example_turns_a_pass_into_a_fail():
    namespace = runpy.run_path(str(_EXAMPLES / "plated_shaft_callouts_change_the_verdict.py"))
    result = namespace["screen_the_shaft"]()
    ignored, ignored_factor = result["ignored"]
    as_drawn, as_drawn_factor = result["as_drawn"]
    revised, revised_factor = result["revised"]
    # Ignore the drawing and the journal screens as a polished laboratory specimen.
    assert ignored_factor == 1.0
    assert ignored.status is CheckStatus.PASS
    # Read the as-forged finish and the same shaft fails.
    assert as_drawn_factor == pytest.approx(0.429, rel=1e-2)
    assert as_drawn.status is CheckStatus.FAIL
    assert revised_factor == pytest.approx(0.809, rel=1e-2)
    assert revised.status is CheckStatus.PASS
    # The heat treatment names a condition no record backs: not evaluated, never assumed.
    heat = next(e for e in result["consumption"].entries if "heat treatment" in e.name)
    assert heat.status is CheckStatus.NOT_EVALUATED
    assert "'QT'" in heat.detail
    # The thread's pitch diameter moves four times the plating, not twice.
    low, high = result["thread_shift"]
    assert low.to("um").magnitude == pytest.approx(20.0)
    assert high.to("um").magnitude == pytest.approx(52.0)
    # And a revised value keeps its characteristic: one change, nothing added or removed.
    assert result["diff"].unchanged_identity is True
    assert len(result["diff"].changed) == 1

    # The three verdicts and the two Marin factors the docstring narrates.
    _assert_narrates(
        "plated_shaft_callouts_change_the_verdict.py",
        ignored.entries[0].safety_factor,
        as_drawn.entries[0].safety_factor,
        revised.entries[0].safety_factor,
        as_drawn_factor,
        revised_factor,
        as_drawn.entries[0].required_safety_factor,
    )


def test_lug_evidence_bundle_example_shows_a_plan_is_not_evidence():
    namespace = runpy.run_path(str(_EXAMPLES / "lug_evidence_bundle_roll_up.py"))
    result = namespace["roll_up_the_lug"]()
    # A screening bundle passes and says what it does not cover.
    assert result["checks_only"].status is CheckStatus.PASS
    assert result["checks_only"].verified is False
    assert "verification" in result["checks_only"].missing()
    # The scorecard has not moved, and the bundle drops anyway.
    assert result["planned"].scorecard.status is CheckStatus.PASS
    assert result["planned"].status is CheckStatus.NOT_EVALUATED
    # Only a performed, passing plan earns the phrase.
    assert result["performed"].status is CheckStatus.PASS
    assert result["performed"].verified is True
    # And a review that no longer covers the artifact pulls it back down.
    assert result["stale"].status is CheckStatus.NOT_EVALUATED
    assert "no longer applies" in result["stale"].render()
    # The address moves when a layer arrives, because the bundle claims more.
    assert result["sealed"].digest != result["unsealed"].digest


def test_rfq_ingestion_example_refuses_to_release_a_contradicted_sheet():
    namespace = runpy.run_path(str(_EXAMPLES / "rfq_sheet_to_confirmed_inputs.py"))
    draft, conflicts, blocked_reason, resolved, released = namespace["ingest_the_rfq"]()
    # Five quantities taken from eight labelled lines; the other three are recorded, not
    # dropped — a part number, a finish, and a bare count.
    assert len(draft.values) == 5
    assert len(draft.unparsed) == 3
    assert all(v.state.value == "draft" for v in draft.values)
    # The sheet contradicts itself and both sides are kept.
    assert len(conflicts) == 1
    assert conflicts[0].field == "design_load"
    # Confirming both sides does not unblock it: two values for one field is not a field.
    assert blocked_reason is not None and "disagreeing values" in blocked_reason
    # Resolved by rejecting one side, which stays in the record as a decision.
    assert set(released) == {
        "design_load",
        "rated_capacity",
        "service_temperature",
        "bore_diameter",
    }
    assert released["design_load"].magnitude == pytest.approx(50.0)
    assert any(v.state.value == "rejected" for v in resolved.values)


def test_qif_export_example_carries_the_unevaluated_check_across():
    namespace = runpy.run_path(str(_EXAMPLES / "lug_scorecard_as_qif.py"))
    document = namespace["lug_as_qif"]()
    read = {record["name"]: record for record in namespace["read_back"](document)}
    # All five checks cross — nothing is filtered on the way out.
    assert len(read) == 5
    assert read["net tension"]["status"] == "FAIL"
    # Over-margin has no QIF status of its own; it is a pass, and it is a pass here.
    assert read["weld shear"]["status"] == "PASS"
    # The one that matters: present, requirement stated, no actual, and not a pass.
    assert read["plate tear-out"]["status"] == "NOT_ANALYZED"
    assert read["plate tear-out"]["required"] == "2.0"
    assert read["plate tear-out"]["actual"] is None
    # A verdict-only check gets QIF's attribute gauge, not an invented threshold.
    assert read["tip deflection"]["kind"] == "attribute"
    assert read["tip deflection"]["required"] is None
    # Same evidence, same bytes.
    assert namespace["lug_as_qif"]() == document


def test_measured_shaft_example_fails_on_the_number_and_says_the_measurement_cannot_settle_it():
    namespace = runpy.run_path(str(_EXAMPLES / "measured_shaft_from_certificate.py"))
    result = namespace["screen_measured_shaft"]()
    # The certificate is unsigned, and the provenance says so rather than saying nothing.
    certificate = result["certificate"]
    assert certificate.provenance.identifier == "CAL-2026-04711"
    assert "no signature" in certificate.provenance.signature_line()
    # A measured value is a draft: the release is refused before confirmation.
    assert result["blocked"] is not None and "draft is not an input" in result["blocked"]
    # And the confirmed value still names the certificate it came from.
    assert result["confirmed"].certificate.identifier == "CAL-2026-04711"
    # 25.0004 mm against an h6 upper limit of 25.0000 mm: a failure by 0.4 micrometres.
    lower, upper = result["limits"]
    assert upper == pytest.approx(25.0)
    assert lower == pytest.approx(24.987)
    entry = result["card"].entries[0]
    assert entry.status is CheckStatus.FAIL
    # The certificate's own uncertainty is three times the overshoot, so the measurement is
    # consistent with an in-tolerance shaft about a quarter of the time. Reporting the FAIL
    # without that is as misleading as reporting a pass without it.
    assert entry.uncertainty is not None
    assert entry.uncertainty.shortfall_probability == pytest.approx(0.75, abs=0.05)


def test_the_quality_repair_and_verification_pages_numbers_are_the_librarys_own():
    """Three more pages nothing opened, each arguing from a number in prose.

    The measured shaft's overshoot and the uncertainty around it; the repair line a
    solved inverse prints and the governing-shift line beside it; and the proof-load
    identity the verification page says the suite asserts.
    """
    from anvilate import verification
    from anvilate.scorecard import Direction, RepairHint, Scorecard, ScorecardEntry
    from anvilate.verification import DEFAULT_ARCHETYPES

    docs = Path(__file__).resolve().parent.parent / "docs"

    # --- quality interchange: the shaft the certificate measures ---------------------
    page = " ".join((docs / "quality-interchange.md").read_text().split())
    claim = re.search(
        r"a (\d+) mm shaft called to ISO 286 h6, measured at ([\d.]+) mm with an expanded "
        r"uncertainty of ±([\d.]+) mm at k = (\d+)\. The number fails by ([\d.]+) µm\. "
        r"The certificate's own uncertainty is (\w+) times the overshoot, so the measurement "
        r"is consistent with an in-tolerance shaft about a (\w+) of the time",
        page,
    )
    assert claim is not None, "the measured-shaft paragraph on the quality page has moved"
    result = runpy.run_path(str(_EXAMPLES / "measured_shaft_from_certificate.py"))[
        "screen_measured_shaft"
    ]()
    measured = result["measured"].quantity.to("mm").magnitude
    _lower, upper = result["limits"]
    assert measured == pytest.approx(float(claim.group(2)), abs=5e-5)
    # The h6 zone the drawing calls, both limits, as the docstring prints them.
    _assert_narrates("measured_shaft_from_certificate.py", *(limit for limit in result["limits"]))
    assert upper == pytest.approx(float(claim.group(1)), abs=5e-4)
    overshoot_um = 1000.0 * (measured - upper)
    assert overshoot_um == pytest.approx(float(claim.group(5)), abs=0.05)

    distribution = result["measured"].distribution
    assert distribution.sigma_level == float(claim.group(4))
    assert distribution.half_width == pytest.approx(float(claim.group(3)), abs=5e-6)
    multiple = {"three": 3.0}[claim.group(6)]
    assert distribution.half_width * 1000.0 / overshoot_um == pytest.approx(multiple, abs=0.05)
    fraction = {"quarter": 0.25}[claim.group(7)]
    inside = 1.0 - result["card"].entries[0].uncertainty.shortfall_probability
    assert inside == pytest.approx(fraction, abs=0.05)

    # --- repair feedback: the two lines the page prints ------------------------------
    page = " ".join((docs / "repair-feedback.md").read_text().split())
    block = re.search(
        r'RepairHint\.solved\( "(\w+)", direction=Direction\.(\w+), value=([\d.]+), '
        r'unit="(\w+)", provenance="(\w+)", \).*?'
        r"computed=([\d.]+), required=([\d.]+), repair_hint=hint, \) "
        r"print\(entry\.repair_hint\) # ([^`]+?) ```",
        page,
    )
    assert block is not None, "the repair-hint block on the repair page has moved"
    entry = ScorecardEntry.from_safety_factor(
        "wire bending over the sheave",
        computed=float(block.group(6)),
        required=float(block.group(7)),
        repair_hint=RepairHint.solved(
            block.group(1),
            direction=getattr(Direction, block.group(2)),
            value=float(block.group(3)),
            unit=block.group(4),
            provenance=block.group(5),
        ),
    )
    assert entry.status is CheckStatus.FAIL, "the page's own point is that a hint rides a FAIL"
    assert str(entry.repair_hint) == block.group(8).strip()
    # The block's numbers are the example's, not a plausible failing pair: same check,
    # same required factor, and the solved diameter the inverse actually returns.
    sheave = runpy.run_path(str(_EXAMPLES / "sheave_repair_from_inverse.py"))
    bending = {e.name: e for e in sheave["screen_on_compact_sheave"]().entries}[
        "wire bending over the sheave"
    ]
    assert bending.safety_factor == pytest.approx(float(block.group(6)), abs=5e-3)
    assert bending.required_safety_factor == pytest.approx(float(block.group(7)), abs=1e-12)
    assert sheave["corrective_sheave_diameter"]().to("mm").magnitude == pytest.approx(
        float(block.group(3)), abs=0.05
    )

    shift = re.search(
        r"governing check changed: '(\w+)' \(util ([\d.]+)\) → '([\w ]+)' \(util ([\d.]+)\)",
        page,
    )
    assert shift is not None, "the governing-shift line on the repair page has moved"
    before = Scorecard(
        entries=(
            ScorecardEntry.from_safety_factor(
                shift.group(1), computed=1.0, required=float(shift.group(2))
            ),
            ScorecardEntry.from_safety_factor(
                shift.group(3), computed=1.0, required=float(shift.group(4))
            ),
        )
    )
    # The utilizations the line prints are required ÷ computed, and the larger governs.
    assert before.governing().name == shift.group(1)
    assert float(shift.group(2)) > float(shift.group(4))

    # --- verification planning: the archetype table and the proof identity -----------
    page = " ".join((docs / "verification-planning.md").read_text().split())
    identity = re.search(r"1/([\d.]+) = ([\d.]+) exactly", page)
    assert identity is not None, "the verification page no longer states the proof identity"
    assert 1.0 / float(identity.group(1)) == pytest.approx(float(identity.group(2)), abs=1e-12)

    rows = re.findall(
        r"\| (Proof load|Hydrostatic|Dimensional) \| (\w+) \| ([^|]+?) \| ([^|]+?) \|", page
    )
    assert len(rows) == 3, "the archetype table on the verification page has moved"
    by_title = {a.title.split()[0]: a for a in DEFAULT_ARCHETYPES}
    for title, method, criterion, source in rows:
        archetype = by_title[title.split()[0]]
        assert archetype.method.value == method.lower()
        if "practice default" in source:
            assert archetype.practice_default, "the page marks a cited archetype as practice"
        else:
            assert not archetype.practice_default
            assert archetype.citation.startswith(source.split(" with ")[0].strip())
        # Each row's criterion carries the constant the module applies for it.
        factors = {
            "Proof load": verification._PROOF_LOAD_FACTOR,
            "Hydrostatic": verification._HYDROSTATIC_FACTOR,
            "Dimensional": verification._TEST_ACCURACY_RATIO,
        }
        if title == "Dimensional":
            assert "a tenth" in criterion
            assert factors[title] == pytest.approx(0.1, abs=1e-12)
        else:
            stated = re.match(r"([\d.]+) ×", criterion)
            assert stated is not None, f"the {title} row no longer states its factor"
            assert float(stated.group(1)) == pytest.approx(factors[title], abs=1e-12)
    # The proof identity is about that same constant, not a number the page picked.
    assert float(identity.group(1)) == pytest.approx(verification._PROOF_LOAD_FACTOR, abs=1e-12)
    assert float(identity.group(2)) == pytest.approx(
        verification._RATED_LOAD_FRACTION_OF_TEST, abs=1e-12
    )


def test_mcp_tool_catalog_example_splits_the_surface_the_way_the_spec_states():
    namespace = runpy.run_path(str(_EXAMPLES / "mcp_tool_catalog.py"))
    lines = namespace["describe_tool_surface"]()
    # One header plus one line per operation, and the header is not counted as a tool.
    assert len(lines) == 13  # the header and twelve tools
    assert lines[0].startswith("tool")
    body = "\n".join(lines[1:])
    # The bounded build and the one task-dispatched operation.
    assert "build_part          synchronous" in body
    assert "run_fea_validation  task" in body
    assert "export_artifact     synchronous   validation,watermark" in body
    # And the example's own assertions run, including the scorecard $ref.
    namespace["main"]()


def test_the_timber_pages_figures_are_the_packs_own():
    """`docs/timber-screening.md` carries more numbers than any other page, and the only
    test that named it named it in a comment — so the ratchet counted it opened and
    nothing read it.

    Three bullets narrate examples, two constants separate the beam's buckling stress from
    the column's, and a four-row table claims its anchors are pinned by name.
    """
    import ast

    from anvilate.analysis import (
        nds_beam_stability_factor,
        nds_bending_buckling_stress,
        nds_euler_buckling_stress,
    )

    root = Path(__file__).resolve().parent.parent
    page = " ".join((root / "docs" / "timber-screening.md").read_text().split())

    # The two coefficients in the identical shape, derived rather than restated.
    coefficients = re.search(
        r"F_bE = \*\*([\d.]+)\*\*·E'_min/R_B²\. The column's Euler stress uses \*\*([\d.]+)\*\*",
        page,
    )
    assert coefficients is not None, "the timber page no longer contrasts the two coefficients"
    modulus = Quantity.parse("850000 psi")
    slenderness = 11.54
    for claimed, stress in (
        (coefficients.group(1), nds_bending_buckling_stress),
        (coefficients.group(2), nds_euler_buckling_stress),
    ):
        value = stress(min_modulus=modulus, slenderness_ratio=slenderness).to("psi").magnitude
        assert value * slenderness**2 / modulus.to("psi").magnitude == pytest.approx(
            float(claimed), abs=5e-4
        )
    understatement = float(coefficients.group(2)) / float(coefficients.group(1))
    assert understatement == pytest.approx(2.0 / 3.0, abs=0.02), (
        "the page says swapping them understates the beam's buckling stress by a third"
    )

    # C_L's two fixed constants, checked by evaluating the page's own formula.
    stability = re.search(
        r"C_L = \(1\+x\)/([\d.]+) − √\(\[\(1\+x\)/([\d.]+)\]² − x/([\d.]+)\)", page
    )
    assert stability is not None, "the C_L formula on the timber page has moved"
    assert stability.group(1) == stability.group(2), "the page writes two different denominators"
    first, _, second = (float(g) for g in stability.groups())
    x = 2.77
    expected = (1 + x) / first - math.sqrt(((1 + x) / first) ** 2 - x / second)
    assert nds_beam_stability_factor(
        buckling_stress=Quantity.parse("7659 psi"),
        reference_bending_value=Quantity.parse(f"{7659 / x} psi"),
    ) == pytest.approx(expected, abs=5e-4)

    # The rafter bullet: the margin bending alone reports, the three braced cases, and
    # the factor the F'_b mistake returns.
    rafter = re.search(
        r"a 2x12 rafter with (\d+)% in hand on bending stress and C_L = ([\d.]+) unbraced: it "
        r"fails at ([\d.]+), still fails at ([\d.]+) with one strut at midspan, and passes at "
        r"([\d.]+) braced at the third points\. Handing C_L the fully adjusted F'_b instead of "
        r"F_b\* returns ([\d.]+)",
        page,
    )
    assert rafter is not None, "the rafter bullet on the timber page has moved"
    beam = runpy.run_path(str(_EXAMPLES / "timber_beam_lateral_stability.py"))
    skipped = beam["screen"]("bending (C_L skipped)", None)
    assert 100.0 * (skipped.safety_factor - 1.0) == pytest.approx(float(rafter.group(1)), abs=0.5)
    study = beam["bracing_study"]()
    assert [c_l for _label, c_l, _entry in study][0] == pytest.approx(
        float(rafter.group(2)), abs=5e-4
    )
    assert [entry.safety_factor for _label, _c_l, entry in study] == pytest.approx(
        [float(rafter.group(i)) for i in (3, 4, 5)], abs=0.005
    )
    assert beam["stability_factor_given_the_adjusted_value"]() == pytest.approx(
        float(rafter.group(6)), abs=5e-4
    )

    # The post bullet, and the two C_P values quoted a section earlier.
    post = re.search(
        r"the same 4x4 under the same ([\d,]+) lb passes at (\d+) ft \(SF ([\d.]+)\) and fails "
        r"at (\d+) ft \(([\d.]+)\)",
        page,
    )
    assert post is not None, "the post bullet on the timber page has moved"
    posts = runpy.run_path(str(_EXAMPLES / "timber_post_slenderness.py"))
    assert posts["screen_short_post"]().entries[0].safety_factor == pytest.approx(
        float(post.group(3)), abs=0.01
    )
    assert posts["screen_long_post"]().entries[0].safety_factor == pytest.approx(
        float(post.group(5)), abs=0.01
    )
    collapse = re.search(
        r"an (\d+) ft 4x4 sits at (\d+\.\d+), the same post at (\d+) ft at (\d+\.\d+)", page
    )
    assert collapse is not None, "the C_P collapse sentence on the timber page has moved"
    for length, claimed in (
        (collapse.group(1), collapse.group(2)),
        (collapse.group(3), collapse.group(4)),
    ):
        assert posts["stability_factor"](Quantity.parse(f"{length} ft")) == pytest.approx(
            float(claimed), abs=0.005
        )

    # The header bullet: three checks on a wall plate and the one that moves on a post.
    header = re.search(
        r"whose bending \(SF ([\d.]+)\) and shear \(([\d.]+)\) both pass while the bearing on a "
        r"([\d.]+) in wall plate crushes at ([\d.]+)\. Landing it on a ([\d.]+) in post takes "
        r"bearing to ([\d.]+)",
        page,
    )
    assert header is not None, "the header bullet on the timber page has moved"
    headers = runpy.run_path(str(_EXAMPLES / "timber_header_bearing_governs.py"))
    plate = {e.name: e for e in headers["screen_on_wall_plate"]().entries}
    on_post = {e.name: e for e in headers["screen_on_post"]().entries}
    for name, claimed in (
        ("header bending", header.group(1)),
        ("horizontal shear", header.group(2)),
        ("end bearing", header.group(4)),
    ):
        assert plate[name].safety_factor == pytest.approx(float(claimed), abs=0.01)
    assert on_post["end bearing"].safety_factor == pytest.approx(float(header.group(6)), abs=0.01)
    for name in ("header bending", "horizontal shear"):
        assert on_post[name].safety_factor == pytest.approx(plate[name].safety_factor, rel=1e-9)

    # The anchor table's claim about where its own numbers are pinned.
    anchors = re.search(
        r"(\w+) textbook problems are pinned end to end in `tests/([\w.]+)` against numbers "
        r"worked by hand.*?three of them as `(\w+)\*`",
        page,
    )
    assert anchors is not None, "the worked-anchor sentence on the timber page has moved"
    suite = (root / "tests" / anchors.group(2)).read_text()
    named = re.findall(rf"^def ({re.escape(anchors.group(3))}\w*)\(", suite, re.MULTILINE)
    assert len(named) == 3, f"the page names three {anchors.group(3)}* tests and there are {named}"

    rows = re.findall(
        r"\| (Floor joist|Post|Beam stability|Beam-column) \| [^|]+ \| ([^|]+) \| ([^|]+) \|",
        page,
    )
    assert len(rows) == {"Four": 4}[anchors.group(1)], "the anchor table and its count disagree"

    # Every figure the table quotes has to be a value one of the pack's own tests asserts,
    # to the digits the page prints. Searching the whole suite is not the same check: a
    # 40,000-line file carries a near-miss for almost any number, and the first version of
    # this loop passed a mutated 1.08 -> 1.09 on an unrelated test's 1.0929.
    pinned = [
        float(call.args[0].value)
        for function in ast.walk(ast.parse(suite))
        if isinstance(function, ast.FunctionDef) and function.name.startswith("test_nds_")
        for call in ast.walk(function)
        if isinstance(call, ast.Call)
        and getattr(call.func, "attr", None) == "approx"
        and call.args
        and isinstance(call.args[0], ast.Constant)
        and isinstance(call.args[0].value, float)
    ]
    assert len(pinned) > 20, "the NDS tests assert fewer values than this check assumes"
    for _label, result, lesson in rows:
        result = f"{result} {lesson}"
        # Both the result and the lesson beside it: the lesson column is where "skipping
        # C_P reports 2.52 on the same post" lives, which is a computed number too.
        quoted = re.findall(r"(?<![\w.])(\d+\.\d+|\d{1,3},\d{3})(?![\w])", result)
        assert quoted, f"the {_label} row quotes no figure"
        for number in quoted:
            value = float(number.replace(",", ""))
            if value in {float(coefficients.group(1)), float(coefficients.group(2))}:
                continue  # the two coefficients, already derived from the functions above
            rounding = 0.5 * 10 ** -len(number.partition(".")[2])
            assert any(abs(value - p) <= rounding for p in pinned), (
                f"the page quotes {number} for {_label} and no NDS test asserts it"
            )


def test_every_example_runs_its_main_and_prints_something():
    """The part a reader sees, which CI did not run.

    `runpy.run_path` executes a module without firing its `if __name__ == "__main__"`
    guard, and every example puts its printing inside `main()`. So the tests above import
    491 examples and exercise their *computation*, and exactly one of them called a
    `main()`. The output — the whole of what somebody gets when they follow the quickstart
    and type `python examples/anything.py` — was unexercised.

    Two properties, both cheap (2.5 seconds for all 491): the entry point exists and
    completes, and it puts something on stdout. A `main()` that raises, or one that prints
    nothing because a rename left its final block dead, is the first thing a new reader
    would hit and the last thing anything here would notice.
    """
    import contextlib
    import io

    missing: list[str] = []
    silent: list[str] = []
    broken: list[str] = []
    for path in sorted(_EXAMPLES.glob("*.py")):
        buffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(buffer):
                namespace = runpy.run_path(str(path))
                entry = namespace.get("main")
                if not callable(entry):
                    missing.append(path.name)
                    continue
                entry()
        except Exception as error:  # noqa: BLE001 — the finding is that it raised at all
            broken.append(f"{path.name}: {type(error).__name__}: {error}")
            continue
        if not buffer.getvalue().strip():
            silent.append(path.name)

    assert not broken, (
        "these examples raise when run the way a reader runs them:\n  " + "\n  ".join(broken)
    )
    assert not missing, (
        f"these examples have no `main()`, so `python examples/<name>.py` prints nothing: {missing}"
    )
    assert not silent, (
        f"these examples run and print nothing, so following the quickstart with them shows "
        f"a reader an empty terminal: {silent}"
    )


def test_no_example_prints_a_unit_the_way_the_machine_writes_it():
    """The corpus, read for `mm ** 2` where a document says `mm²`.

    This library has a unit renderer that writes compound units the way a drawing does,
    and three surfaces were not using it. `rc_floor_beam.py` printed both spellings in the
    SAME SENTENCE — "Provided 1500 mm ** 2 develops M_n = 321 kN·m" — which is how visible
    this is once anyone looks at the output rather than at the assertions about it.

    Everything below `str(Quantity)` is machine-readable on purpose: that is the spelling a
    spec card round-trips through and a parser reads back. The finding is a surface meant
    for a person using it.
    """
    import contextlib
    import io
    import re

    # A unit spelled the machine way, and only where a unit can be: immediately after a
    # number. Matching a bare `X * Y` anywhere caught a printed FORMULA — "roof
    # proportional (SigmaF/SigmaW * wpx)" — which is a symbol name doing exactly what a
    # symbol name should.
    machine_unit = re.compile(r"\d\s*[a-zA-Z][\w]*\s*(?:(?:\*\*|\^)\s*-?\d+|\*\s*[a-zA-Z])")
    offenders: list[str] = []
    lines_read = 0
    for path in sorted(_EXAMPLES.glob("*.py")):
        buffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(buffer):
                namespace = runpy.run_path(str(path))
                entry = namespace.get("main")
                if callable(entry):
                    entry()
        except Exception:  # noqa: BLE001 — a broken example is the test above's finding
            continue
        for line in buffer.getvalue().splitlines():
            lines_read += 1
            if machine_unit.search(line):
                offenders.append(f"{path.name}: {line.strip()}")

    # The reader has to have read something: an example corpus that stopped printing, or a
    # regex that stopped matching, would report nothing and pass.
    assert lines_read >= 2000, (
        f"only {lines_read} printed lines were read across the corpus; the sweep has "
        f"stopped running the examples"
    )
    # `^` as well as `**`: the sweep's own premise check — every line a LOOSER reading
    # flags that this one does not — turned up 18, seventeen of them ASCII formulas
    # ("phi*Pn", "K*eps^n", "s/sqrt(10)") that are right as they are, and one unit:
    # "specific removal rate Q'_w: 4.0 mm^3/(mm*s)".
    for spelling in (
        "72727.3 mm ** 3",
        "nameplate torque: 392.437 m * N",
        "1500 mm**2",
        "4.0 mm^3/(mm*s)",
    ):
        assert machine_unit.search(spelling), (
            f"the detector no longer matches {spelling!r}, one of the lines it was written for"
        )
    for formula in (
        "roof proportional (SigmaF/SigmaW * wpx) : 250 kN",
        "freezing time   : 3.7 min (Chvorinov, t = B*M^2)",
        "flow stress      : 508 MPa (Hollomon, K*eps^n)",
        "column design strength phi*Pn : 1451 kN",
    ):
        assert not machine_unit.search(formula), (
            f"the detector is matching a printed FORMULA again, not a unit: {formula!r}"
        )
    assert not offenders, (
        "these examples print a unit the way the machine writes it, in output a person "
        "reads. Render it with `anvilate.units.render(..., pretty=True)`:\n  "
        + "\n  ".join(offenders)
    )


def test_the_readme_does_not_promise_a_scorecard_from_every_example():
    """The front page said "each ... prints a scorecard". Most of them do not.

    491 examples; 280 print no verdict vocabulary at all — `aluminum_ladder_rail.py` prints
    three stresses and a sentence about buckling, which is the right output for what it
    demonstrates and is not a scorecard. A reader who takes "any of the worked examples" at
    its word and picks one at random is more likely than not to get something else.

    So the sentence now distinguishes the two kinds, and this holds it to the distinction
    rather than to a count that would expire.
    """
    import contextlib
    import io
    import re

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    assert "prints a scorecard for" not in readme, "the universal claim is back"
    assert "a scorecard for the screening examples, the computed values for the analysis ones" in (
        readme
    ), "the sentence distinguishing the two kinds of example has moved"

    verdict = re.compile(r"\[(?:PASS|FAIL|NOT_EVALUATED|OVER_MARGIN)\]|scorecard", re.I)
    with_a_card = 0
    without = 0
    for path in sorted(_EXAMPLES.glob("*.py")):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            namespace = runpy.run_path(str(path))
            namespace["main"]()
        if verdict.search(buffer.getvalue()):
            with_a_card += 1
        else:
            without += 1
    # Both kinds exist in quantity, which is exactly what makes the universal claim wrong
    # and the distinguishing one right. Named as a property, not pinned to today's split.
    assert with_a_card >= 50, f"only {with_a_card} examples print a scorecard"
    assert without >= 50, (
        f"only {without} examples print something other than a scorecard — if that has "
        "genuinely become a handful, the README can go back to the simpler sentence"
    )


def test_an_example_that_prints_a_card_prints_the_checks_on_it():
    """A summary line is not a scorecard, and a hundred examples printed only the summary.

    `Scorecard.__str__` is one line on purpose — its docstring says why — and `print(card)`
    is the lazy path straight to it. So a reader who ran `hoist_sheave_bending.py` saw

        scorecard FAIL (3 checks); governing: tension plus sheave bending vs breaking...

    and not which check failed or by how much, while the curated index for that very file
    quotes `8.83`, `3.28`, `0.88`, `5.18` and `2.11` — every one of them a number on an
    entry the example computed and threw away. `Scorecard.report()` is the other call, and
    the hundred `print(card)` sites are now `print(card.report())`.

    The gate is the summary's own count against the entries on the screen: a card claiming
    three checks must show three. It reads the printed text rather than the objects, which
    is the point — the objects were always right.
    """
    import contextlib
    import io
    import re

    summary = re.compile(r"^scorecard \w+ \((\d+) checks?[^)]*\)", re.M)
    entry = re.compile(r"^\[(?:PASS|FAIL|NOT_EVALUATED|OVER_MARGIN)\]", re.M)

    cards = 0
    hidden: list[str] = []
    for path in sorted(_EXAMPLES.glob("*.py")):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            namespace = runpy.run_path(str(path))
            namespace["main"]()
        printed = buffer.getvalue()
        claimed = [int(n) for n in summary.findall(printed)]
        if not claimed:
            continue
        cards += 1
        shown = len(entry.findall(printed))
        if shown < sum(claimed):
            hidden.append(f"{path.name}: summaries count {sum(claimed)} checks, {shown} printed")

    assert cards >= 150, (
        f"only {cards} examples printed a scorecard summary; the pattern this reads has "
        "moved and the gate is looking at almost nothing"
    )
    assert not hidden, (
        "these print a card's verdict and hide the checks behind it, so a reader is told "
        "something failed and not which:\n  " + "\n  ".join(hidden)
    )


def test_bracket_margin_stack_example_multiplies_out_the_delivered_plate():
    namespace = runpy.run_path(str(_EXAMPLES / "bracket_margin_stack.py"))
    result = namespace["margin_stack"]()
    # Code minimum and as delivered: two stock sizes apart for the same load.
    assert result["code_stock_mm"] == 16.0
    assert result["delivered_stock_mm"] == 20.0
    # The cumulative factor is the product of all five entries, the rounding included.
    stack = result["ledger"].stack(namespace["QUANTITY"])
    rounding = result["delivered_stock_mm"] / result["delivered_nominal_mm"]
    assert stack.cumulative == pytest.approx(1.67 * 1.25 * 1.15 * 1.1 * rounding, rel=1e-12)
    # The two contingencies from two origins are named, and both stay in the product.
    assert result["double_count"] == pytest.approx(1.15 * 1.1, rel=1e-12)
    # Judged at code minimum the delivered plate is exactly its code-only utilization:
    # the elected multipliers are divided out and the stock size is kept.
    code_only = namespace["_utilization"](result["delivered_stock_mm"], 1.0)
    assert result["code_minimum_utilization"] == pytest.approx(code_only, rel=1e-12)
    assert result["delivered_utilization"] <= 1.0
    _assert_narrates_computed("bracket_margin_stack.py", namespace)


def test_optical_bench_budgets_example_fails_the_budget_its_screens_all_pass():
    namespace = runpy.run_path(str(_EXAMPLES / "optical_bench_budgets.py"))
    mass = namespace["mass_budget"]().evaluate()
    pointing = namespace["pointing_budget"]().evaluate()
    # Two budgets on one part, and only the combination rule tells them apart.
    assert mass.status is CheckStatus.PASS
    assert pointing.status is CheckStatus.FAIL
    assert pointing.governing == ("mount",)  # not jitter, the largest single term
    # Ignoring the correlation would have passed the same four numbers.
    assert namespace["uncorrelated_pointing_total"]() < pointing.total
    assert (
        namespace["uncorrelated_pointing_total"]() < namespace["pointing_budget"]().limit.magnitude
    )
    _assert_narrates_computed("optical_bench_budgets.py", namespace)


def test_concept_and_detailed_depth_example_screens_one_document_two_ways():
    namespace = runpy.run_path(str(_EXAMPLES / "concept_and_detailed_depth.py"))
    result = namespace["depth_comparison"]()
    # The concept card is shorter, and what it left out is counted rather than implied.
    assert result["concept_deferred"] == 2
    assert result["detailed_deferred"] == 0
    assert result["detailed_checks"] > result["concept_checks"] - result["concept_deferred"]
    # A deferral is not a pass: the same document rolls up differently at the two depths.
    assert result["concept_status"] is CheckStatus.OUT_OF_DEPTH
    assert result["detailed_status"] is CheckStatus.PASS
    # And the raise states its return and its price.
    assert result["newly_run"] == 3
    assert result["newly_required"] == 0
    _assert_narrates_computed("concept_and_detailed_depth.py", namespace)


def test_heat_to_clearance_chain_example_runs_in_order_and_propagates_its_gap():
    namespace = runpy.run_path(str(_EXAMPLES / "heat_to_clearance_chain.py"))
    figures = namespace["chain_figures"]()
    # The finding is six links from the heat source, and it is a failure.
    assert figures["status"] is CheckStatus.FAIL
    assert figures["tight_by_mm"] == pytest.approx(0.041, abs=0.001)
    # Declaration order does not decide: the graph declares the chain back to front.
    order = list(figures["order"])
    assert order.index("heat rise") < order.index("rail growth") < order.index("running clearance")
    assert order.index("rail stiffness") < order.index("mount frequency")
    # With the heat source unmeasured, nothing downstream is computed from a default.
    assert figures["blocked_count"] == 3
    _assert_narrates_computed("heat_to_clearance_chain.py", namespace)


def test_injected_display_example_fails_on_its_ribbon_and_passes_rerouted():
    namespace = runpy.run_path(str(_EXAMPLES / "injected_display_housing.py"))
    assert namespace["card"]().status is CheckStatus.FAIL
    assert namespace["repaired_card"]().status is CheckStatus.PASS
    _assert_narrates_rendered("injected_display_housing.py", namespace)


def test_ruggedized_example_fails_three_ways_and_passes_repaired():
    namespace = runpy.run_path(str(_EXAMPLES / "ruggedized_shock_assembly.py"))
    drawn = namespace["card"]()
    assert [entry.status for entry in drawn.entries] == [CheckStatus.FAIL] * 3
    assert namespace["repaired_card"]().status is CheckStatus.PASS
    _assert_narrates_rendered("ruggedized_shock_assembly.py", namespace)


def test_thermal_range_example_repairs_to_not_evaluated_not_to_pass():
    namespace = runpy.run_path(str(_EXAMPLES / "thermal_range_assembly.py"))
    assert namespace["card"]().status is CheckStatus.FAIL
    # Retention after cycling is the test's to show, so the repaired card cannot pass.
    assert namespace["repaired_card"]().status is CheckStatus.NOT_EVALUATED
    _assert_narrates_rendered("thermal_range_assembly.py", namespace)


def test_the_gear_reducer_journey_example_answers_one_request_with_its_whole_journey():
    """Guided design journey 3.1. The gallery's first product journey, in one request.

    What the example teaches is the thing a reader would otherwise get wrong: the
    whole-product checks all PASS, and the design is still not screened, because seven of
    its items are placeholders. A journey read from either half alone says the wrong thing.
    """
    pytest.importorskip("build123d")
    namespace = runpy.run_path(str(_EXAMPLES / "gear_reducer_journey.py"))
    answer = namespace["answered"]()
    assert answer["whole_product"]["status"] == "pass"
    assert any("375 rpm, inside the required 370 to 380 rpm" in e["detail"]
               for e in answer["whole_product"]["entries"])  # fmt: skip
    assert answer["journey"]["stage"] == "described"
    screened = next(s for s in answer["journey"]["stages"] if s["stage"] == "screened")
    assert screened["state"] == "not_reached" and len(screened["gaps"]) == 7
    for stage, state in (("simulated", "not_applicable"), ("optimized", "not_applicable")):
        assert next(s for s in answer["journey"]["stages"] if s["stage"] == stage)["state"] == state
    step = answer["next"]["steps"][0]
    assert step["tool"] == "build_combination"
    assert step["arguments"] == {"declare": "definitions[].spec"}
    # The one figure the prose quotes that its own source does not carry: the input speed
    # the 375 rpm output follows from, read back off the document the example asks about.
    from anvilate._models import parse_yaml

    document = parse_yaml(namespace["_PRODUCT"].read_text(encoding="utf-8"))
    speed = document["drive_train"]["input"]["speed"]
    assert speed["unit"] == "rpm"
    _assert_narrates("gear_reducer_journey.py", float(speed["magnitude"]))


def test_enclosure_keepouts_example_fails_on_its_corridor_and_passes_repaired():
    pytest.importorskip("build123d")
    namespace = runpy.run_path(str(_EXAMPLES / "enclosure_keepouts.py"))
    drawn = {entry.name: entry for entry in namespace["card"]().entries}
    corridor = drawn["keepout service_corridor"]
    assert corridor.status is CheckStatus.FAIL
    assert drawn["keepout j1_mating_envelope"].status is CheckStatus.PASS
    assert corridor.repair_hint is not None
    assert corridor.repair_hint.parameter == "plate_thickness"
    assert corridor.repair_hint.corrective_value == pytest.approx(19.5, abs=0.01)
    assert namespace["repaired_card"]().status is CheckStatus.PASS
    _assert_narrates_rendered("enclosure_keepouts.py", namespace)


def test_sealed_housing_example_cannot_focus_once_closed_until_the_side_port():
    namespace = runpy.run_path(str(_EXAMPLES / "sealed_housing_adjustment.py"))
    (drawn,) = namespace["card"]().entries
    assert drawn.status is CheckStatus.FAIL
    assert "cover (installed in closed) occupies top opening" in drawn.detail
    (revised,) = namespace["repaired_card"]().entries
    assert revised.status is CheckStatus.PASS
    assert "reachable in closed via side port" in revised.detail


def test_laminate_first_ply_failure_example():
    namespace = runpy.run_path(str(_EXAMPLES / "laminate_first_ply_failure.py"))
    d = namespace["laminate_first_ply_failure"]()
    # [0/45/-45/90]s at 100 N/mm: the 90° plies crack first, well before the 0° fibres.
    assert d["transverse_stress_mpa"] == pytest.approx(16.88, abs=0.005)
    assert d["first_ply_ratio"] == pytest.approx(2.70, abs=0.005)
    assert d["criterion"] == "maximum strain (transverse)"
    assert d["fibre_ratio"] == pytest.approx(7.73, abs=0.005)
    assert d["first_ply_ratio"] < d["fibre_ratio"] / 2
    _assert_narrates_computed("laminate_first_ply_failure.py", namespace)


def test_random_vibration_box_example():
    namespace = runpy.run_path(str(_EXAMPLES / "random_vibration_box.py"))
    d = namespace["random_vibration_box"]()
    # GEVS Table 2.4-3 qualification: 14.1 Grms; 100 Hz, Q 10 on the 0.16 g²/Hz plateau.
    assert d["input_grms"] == pytest.approx(14.14, abs=0.005)
    assert d["response_grms"] == pytest.approx(15.85, abs=0.005)
    assert d["peak_3_sigma"] == pytest.approx(47.56, abs=0.005)
    assert d["combined_rss"] == pytest.approx(47.94, abs=0.005)
    assert d["combined_absolute"] == pytest.approx(53.56, abs=0.005)
    assert d["peak_3_sigma_q25"] == pytest.approx(d["peak_3_sigma"] * (25 / 10) ** 0.5, rel=1e-12)
    _assert_narrates_computed("random_vibration_box.py", namespace)


def test_thin_cylinder_knockdown_example():
    namespace = runpy.run_path(str(_EXAMPLES / "thin_cylinder_knockdown.py"))
    d = namespace["thin_cylinder_knockdown"]()
    # r/t = 500: γ 0.322 axial, 0.450 bending; r/t = 1000: γ 0.224.
    assert d["classical_mpa"] == pytest.approx(90.3, abs=0.05)
    assert d["gamma"] == pytest.approx(0.322, abs=5e-4)
    assert d["design_mpa"] == pytest.approx(29.0, abs=0.05)
    assert d["gamma_bending"] == pytest.approx(0.450, abs=5e-4)
    assert d["design_bending_mpa"] == pytest.approx(40.6, abs=0.05)
    assert d["gamma_thin"] == pytest.approx(0.224, abs=5e-4)
    assert d["design_thin_mpa"] == pytest.approx(10.1, abs=0.05)
    # thinner by half, weaker by about two thirds: the knockdown falls with r/t
    assert d["design_thin_mpa"] / d["design_mpa"] == pytest.approx(0.35, abs=0.01)
    _assert_narrates_computed("thin_cylinder_knockdown.py", namespace)


def test_preloaded_bracket_joint_example():
    namespace = runpy.run_path(str(_EXAMPLES / "preloaded_bracket_joint.py"))
    d = namespace["preloaded_bracket_joint"]()
    # 12 kN nominal, ±5% torque, dry default Γ 0.35, four bolts, 5% relaxation:
    # max 1.05 × 1.35 × 12,000 = 17,010; slip min 0.95 × 0.825 × 12,000 × 0.95 = 8,934.75
    assert d["maximum_preload"] == pytest.approx(17_010, rel=1e-12)
    assert d["minimum_slip_preload"] == pytest.approx(8_934.75, rel=1e-12)
    # nφ = 0.125: P′sep = 17,010/0.875 = 19,440
    assert d["separation_load"] == pytest.approx(19_440, rel=1e-12)
    assert d["ultimate_margin"] == pytest.approx(36_600 / (1.15 * 1.4 * 2_500) - 1, rel=1e-12)
    # slip: 0.1 × 8,934.75 / (1.15 × 1.25 × (1,200 + 0.1 × 2,500)) = 0.4287
    assert d["slip_ratio"] == pytest.approx(0.1 * 8_934.75 / (1.4375 * 1_450), rel=1e-12)
    assert d["slip_ratio"] < d["slip_ratio_lubricated"] < d["slip_ratio_clean"] < 1
    _assert_narrates_computed("preloaded_bracket_joint.py", namespace)


def test_z_stringer_crippling_example():
    namespace = runpy.run_path(str(_EXAMPLES / "z_stringer_crippling.py"))
    d = namespace["z_stringer_crippling"]()
    assert d["stress_mpa"] == pytest.approx(142.2, abs=0.05)
    assert d["ratio"] == pytest.approx(0.49, abs=0.005)
    assert d["cutoff"] == pytest.approx(0.52, abs=0.005)
    assert d["stress_hardened_mpa"] == pytest.approx(172.4, abs=0.05)
    # β 3.3 -> 4.0 at the same parameter: the stress scales by exactly 4.0/3.3
    assert d["stress_hardened_mpa"] / d["stress_mpa"] == pytest.approx(4.0 / 3.3, rel=1e-12)
    _assert_narrates_computed("z_stringer_crippling.py", namespace)
    # the docstring's stubbier section: flat corners refused, hardened corners inside
    from anvilate.analysis import CripplingSection, gerard_crippling_stress
    from anvilate.refusal import RefusalError

    with pytest.raises(RefusalError, match="eq. 73"):
        gerard_crippling_stress(
            section=CripplingSection.FORMED_TWO_CORNER,
            thickness=Quantity(magnitude=1.0, unit="mm"),
            area=Quantity(magnitude=60.0, unit="mm**2"),
            compressive_yield=Quantity(magnitude=290.0, unit="MPa"),
            elastic_modulus=Quantity(magnitude=72_400.0, unit="MPa"),
            count=2,
            corner_yield_ratio=1.0,
            web_width=Quantity(magnitude=30.0, unit="mm"),
        )
    inside = gerard_crippling_stress(
        section=CripplingSection.FORMED_TWO_CORNER,
        thickness=Quantity(magnitude=1.0, unit="mm"),
        area=Quantity(magnitude=60.0, unit="mm**2"),
        compressive_yield=Quantity(magnitude=290.0, unit="MPa"),
        elastic_modulus=Quantity(magnitude=72_400.0, unit="MPa"),
        count=2,
        corner_yield_ratio=1.25,
        web_width=Quantity(magnitude=30.0, unit="mm"),
    )
    assert inside.ratio < inside.cutoff


def test_short_stiffener_plasticity_example():
    namespace = runpy.run_path(str(_EXAMPLES / "short_stiffener_plasticity.py"))
    d = namespace["short_stiffener_plasticity"]()
    # web k = 4: 4π² × 72,400/(12 × 0.8911) × (1.6/30)² = 760.3 MPa elastic
    assert d["elastic_mpa"] == pytest.approx(760.3, abs=0.05)
    assert d["plastic_mpa"] == pytest.approx(335.2, abs=0.05)
    # the stocky section is past Gerard's cutoff, so eq. 73 hands it to local buckling
    assert d["crippling_source"] == "local buckling (NACA TN 3784 eq. 73)"
    assert d["crippling_mpa"] == d["plastic_mpa"]
    assert d["fraction_of_yield"] == pytest.approx(0.97, abs=0.005)
    assert d["overstatement"] == pytest.approx(2.27, abs=0.005)
    assert d["crippling_thin_mpa"] == pytest.approx(243.6, abs=0.05)
    _assert_narrates_computed("short_stiffener_plasticity.py", namespace)


def test_eccentric_bolt_pattern_example():
    namespace = runpy.run_path(str(_EXAMPLES / "eccentric_bolt_pattern.py"))
    d = namespace["eccentric_bolt_pattern"]()
    # direct 1,500 down; torsion 600,000 × 35.36/5,000 = 4,243 on each bolt; on B at
    # (+25, −25) the two add to (−3,000, −4,500)... |F| = √(3,000² + 4,500²) = 5,408 N
    assert d["governing"] in {"B", "C"}
    assert d["shear_n"] == pytest.approx((3_000**2 + 4_500**2) ** 0.5, rel=1e-9)
    assert d["body_index"] == pytest.approx((5_408.3 / 6_300) ** 2.5 + (2_000 / 9_000) ** 1.5,
                                            abs=1e-3)  # fmt: skip
    assert d["body_index"] < 1 < d["threads_index"]
    _assert_narrates_computed("eccentric_bolt_pattern.py", namespace)


def test_honeycomb_panel_local_modes_example():
    namespace = runpy.run_path(str(_EXAMPLES / "honeycomb_panel_local_modes.py"))
    d = namespace["honeycomb_panel_local_modes"]()
    assert d["dimpling_mpa"] == pytest.approx(106.5, abs=0.05)
    assert d["wrinkling_mpa"] == pytest.approx(212.2, abs=0.05)
    assert d["governing_coarse"] == "intracell dimpling"
    # dimpling scales with 1/s²: (9.5/4.8)² = 3.917
    assert d["dimpling_fine_mpa"] / d["dimpling_mpa"] == pytest.approx((9.5 / 4.8) ** 2, rel=1e-12)
    assert d["governing_fine"] == "face wrinkling"
    _assert_narrates_computed("honeycomb_panel_local_modes.py", namespace)


def test_handheld_drop_example():
    namespace = runpy.run_path(str(_EXAMPLES / "handheld_drop.py"))
    d = namespace["handheld_drop"]()
    # mgh = 0.4 × 9.80665 × 1.2 = 4.707 J; τ = π√(0.4/5e5) = 2.810 ms
    assert d["energy_j"] == pytest.approx(4.7072, abs=1e-4)
    assert d["pulse_ms"] == pytest.approx(2.810, abs=1e-3)
    assert d["peak_g"] == pytest.approx(553.1, abs=0.05)
    # τ·f_n = 0.843, near the half-sine spectrum's 1.77 peak at ρ ≈ 0.8
    assert d["amplification"] == pytest.approx(1.77, abs=0.005)
    assert d["board_load_n"] == pytest.approx(0.05 * d["board_g"] * 9.80665, rel=1e-12)
    assert 1 < d["stiff_amplification"] < d["amplification"]
    _assert_narrates_computed("handheld_drop.py", namespace)


def test_rainflow_block_damage_example():
    namespace = runpy.run_path(str(_EXAMPLES / "rainflow_block_damage.py"))
    d = namespace["rainflow_block_damage"]()
    assert d["cycles"] == 4 and d["largest_range_mpa"] == 600
    assert d["naive_largest_mpa"] == 500
    # Basquin: N = (σa/900)^(1/−0.09); the 600 MPa range alone, σa 300: (1/3)^(−11.11)
    largest_life = (300 / 900) ** (1 / -0.09)
    assert d["largest_share"] == pytest.approx((1 / largest_life) / d["damage_per_block"])
    assert d["blocks_to_failure"] == pytest.approx(197_869, abs=1)
    _assert_narrates_computed("rainflow_block_damage.py", namespace)


def test_bracket_duty_cycle_example():
    namespace = runpy.run_path(str(_EXAMPLES / "bracket_duty_cycle.py"))
    d = namespace["bracket_duty_cycle"]()
    assert d["governing"] == "pothole"
    assert d["damage"] == pytest.approx(4.054, abs=5e-4)
    assert d["lives"] < 1 < d["lives_uncorrected"]  # the correction decides pass or fail
    assert d["pothole_share"] + d["cornering_share"] < 1  # braking takes the rest
    _assert_narrates_computed("bracket_duty_cycle.py", namespace)


def test_o_ring_cold_squeeze_example():
    namespace = runpy.run_path(str(_EXAMPLES / "o_ring_cold_squeeze.py"))
    d = namespace["o_ring_cold_squeeze"]()
    assert d["cold_squeeze"] == pytest.approx(0.17074, abs=1e-5)
    assert (d["at_15"], d["at_17_5"], d["aged"]) == ("pass", "fail", "fail")
    assert d["squeeze_left"] == pytest.approx(d["cold_squeeze"] * 0.75, rel=1e-12)
    assert d["hot_fill"] == pytest.approx(0.729, abs=5e-4)
    _assert_narrates_computed("o_ring_cold_squeeze.py", namespace)


def test_clip_retention_example():
    namespace = runpy.run_path(str(_EXAMPLES / "clip_retention.py"))
    d = namespace["clip_retention"]()
    assert d["force_n"] == pytest.approx(40 * 4_000 / 6_000, rel=1e-12)
    assert d["fraction"] == pytest.approx(2 / 3, rel=1e-12)
    assert d["force_300_n"] == pytest.approx(28.41, abs=0.005)
    assert "no time is extrapolated" in d["beyond"]
    _assert_narrates_computed("clip_retention.py", namespace)


def test_proof_test_correlation_example_files_a_candidate_without_moving_the_verdict():
    """The one loop the doctrine demands: a green check whose proof test came in low.

    Both halves are asserted, because either alone would be the wrong behaviour — a
    finding that moved the verdict would rewrite the analysis after the fact, and a
    verdict left alone with no finding is the silence the change exists to break.
    """
    namespace = runpy.run_path(str(_EXAMPLES / "proof_test_correlation.py"))
    d = namespace["proof_test_correlation"]()
    assert d["ratio"] == pytest.approx(92 / 100, rel=1e-12)
    assert d["shortfall_beyond_band"] == pytest.approx(0.08 - 0.05, abs=1e-12)
    assert d["candidates_filed"] == 1.0
    assert d["verdict_is_still_pass"] == 1.0
    # One recorded test, and it did not agree — so there is no favourable comparison and
    # the validation factor is 0, not 2.
    assert d["validation_level"] == 0.0
    _assert_narrates_computed("proof_test_correlation.py", namespace)


def test_conveyor_bearing_maintenance_example_schedules_and_names_what_it_misses():
    """A passing card and a plan that is not a record, in one example.

    Both halves are asserted. A plan reporting anything but `not_evaluated` with no task
    performed would be claiming maintenance nobody did, and a plan that listed only the
    item it covers would read like a complete one.
    """
    namespace = runpy.run_path(str(_EXAMPLES / "conveyor_bearing_maintenance.py"))
    d = namespace["conveyor_maintenance"]()
    assert d["card_is_passing"] == 1.0
    assert d["plan_is_not_a_record"] == 1.0
    assert d["interval_hours"] == pytest.approx(d["rating_life_hours"] * 0.5, rel=1e-12)
    assert d["rating_life_hours"] > 30_000  # the 6310 is the bearing that clears the target
    assert d["items_without_a_life_basis"] == 3.0
    assert d["spares_over_service_life"] == math.ceil(10 * 4_000 / d["interval_hours"])
    _assert_narrates_computed("conveyor_bearing_maintenance.py", namespace)


def test_skid_frame_solved_example_screens_members_on_forces_nobody_typed():
    """The case that was not possible before: an indeterminate load path, solved.

    Four legs under two tied longitudinals is one redundancy more than statics can
    resolve, so every assertion here is on a number the solve produced rather than on one
    the example's author knew.
    """
    namespace = runpy.run_path(str(_EXAMPLES / "skid_frame_solved.py"))
    card, d = namespace["screen_skid"](), namespace["skid_numbers"]()

    # It fails on strength and passes serviceability, which is the pair worth separating.
    assert card.status is CheckStatus.FAIL
    assert d["governing_safety_factor"] < namespace["REQUIRED_SAFETY_FACTOR"]
    deflection = next(e for e in card.entries if e.name.endswith("deflection"))
    assert deflection.status is CheckStatus.PASS

    # Every bending entry ran on a solved moment and says so.
    from anvilate.dependency import COMPUTED_FROM

    bending = [e for e in card.entries if e.name.endswith(" bending")]
    assert len(bending) == len(namespace["BEAMS"])
    assert all(COMPUTED_FROM in entry.detail for entry in bending)
    assert all("moment_y" in entry.detail for entry in bending)

    # The redundancy is the point: the loaded longitudinal carries far more than the far
    # one, and no hand split would have said by how much.
    assert d["mid_span_moment_knm"] > 10.0
    assert d["heaviest_leg_kn"] == pytest.approx(20.6, abs=0.5)
    assert d["equilibrium_residual_n"] < 1e-6
    _assert_narrates_computed("skid_frame_solved.py", namespace)


def test_mezzanine_guardrail_example_shows_which_clause_actually_governs():
    """The finding is the point: for a steel post of ordinary height, 1910.29(b)(3)
    always fails before (b)(4), and the crossover diameter says why."""
    namespace = runpy.run_path(str(_EXAMPLES / "mezzanine_guardrail.py"))
    d = namespace["mezzanine_guardrail"]()

    assert d["drawn_passes"] == 1.0 and d["light_fails"] == 1.0
    assert d["drawn_strength_factor"] > 1.0 > d["light_strength_factor"]
    # The failing run still clears the deflection floor, which is the whole point.
    assert d["light_deflected_height_mm"] > d["floor_mm"]
    # And the crossover is a rod, not a guardrail.
    assert d["crossover_diameter_mm"] == pytest.approx(17.1, abs=0.2)
    _assert_narrates_computed("mezzanine_guardrail.py", namespace)


def test_ship_stair_example_is_three_violations_as_one_kind_and_none_as_the_other():
    """`kind` is a declaration: the same steel comes out of two paragraphs opposite ways."""
    namespace = runpy.run_path(str(_EXAMPLES / "ship_stair_access.py"))
    d = namespace["ship_stair_access"]()

    assert d["standard_geometry_failures"] == 3.0
    assert d["ship_geometry_failures"] == 0.0
    # It passes five-times and fails the 1,000 lb floor, which is the half nobody checks.
    assert d["tread_factor_against_five_times"] > 1.0
    assert d["tread_factor_against_the_floor"] < 1.0
    assert d["ship_fails"] == 1.0 and d["stronger_passes"] == 1.0
    _assert_narrates_computed("ship_stair_access.py", namespace)


def test_bolted_timber_splice_example_shows_the_gap_term_has_no_floor():
    """The finding: the gap enters the governing mode as a lever arm, so the loss keeps
    growing, and the yield limit clause an engineer reaches for first has no such term."""
    namespace = runpy.run_path(str(_EXAMPLES / "bolted_timber_splice.py"))
    d = namespace["bolted_timber_splice"]()

    # Every gap costs capacity, and a bigger gap costs strictly more: no floor.
    assert d["tight_lbf"] > d["quarter_inch_gap_lbf"] > d["one_inch_gap_lbf"]
    assert d["quarter_inch_loss_percent"] == pytest.approx(10.9, abs=0.1)
    assert d["one_inch_loss_percent"] == pytest.approx(34.7, abs=0.1)
    # And resolving the grain angle costs again, on top of a tight connection.
    assert d["angled_grain_loss_percent"] == pytest.approx(9.4, abs=0.1)
    # Mode IIIs governs throughout — the gap never hands the connection to another mode,
    # which is why the loss is unbounded rather than capped by the next mode up.
    for result in (
        namespace["drawn_tight"](),
        namespace["with_a_gap"](namespace["Q"]("4 inch")),
        namespace["at_an_angle_to_the_grain"](),
    ):
        assert result.governing.mode.value == "IIIs"
    _assert_narrates_computed("bolted_timber_splice.py", namespace)


def test_bolt_row_example_shows_a_seventh_bolt_making_the_row_weaker():
    """`n x C_g x C_Delta` is not monotone in n: the spacing both factors read shrinks."""
    namespace = runpy.run_path(str(_EXAMPLES / "bolt_row_weakened_by_a_bolt.py"))
    d = namespace["bolt_row_weakened_by_a_bolt"]()

    assert d["six_bolts_effective"] > d["seven_bolts_effective"]
    assert d["best_count"] == 6.0
    assert d["loss_percent_for_the_seventh"] == pytest.approx(3.9, abs=0.1)
    # The eighth is not a small factor, it is a refusal.
    assert d["first_refused_count"] == 8.0
    assert d["eighth_spacing_in"] < 2.25 <= d["seventh_spacing_in"]
    # Up to six the row does grow, so the turnover is a turnover and not a falling curve.
    rows = namespace["the_row"]()
    worked = [v for v in rows.values() if isinstance(v, float)]
    assert worked[:5] == sorted(worked[:5]), "the row grows up to six bolts"
    # worked is n = 2 to 7, so index 4 is six bolts and index 5 is seven.
    assert worked[3] < worked[4] > worked[5], "and turns over at the seventh"
    _assert_narrates_computed("bolt_row_weakened_by_a_bolt.py", namespace)


def test_guardrail_post_base_example_puts_three_kilonewtons_into_two_anchors():
    """The finding: a hand on a rail is three kilonewtons of anchor tension, and the only
    lever in the problem is the bolt spacing."""
    namespace = runpy.run_path(str(_EXAMPLES / "guardrail_post_base_anchors.py"))
    d = namespace["guardrail_post_base_anchors"]()

    assert d["tension_at_150_n"] == pytest.approx(3098, abs=1)
    assert d["tension_at_300_n"] == pytest.approx(1512, abs=1)
    # Opening the pattern is monotone, and a shade better than proportional.
    assert d["tension_at_150_n"] > d["tension_at_200_n"] > d["tension_at_300_n"]
    assert d["wide_over_tight"] < 0.5
    # The post's own weight is nearly irrelevant, which is why the repair is the pattern.
    assert d["weight_share_percent"] < 3.0
    # Two bolts in line carry double, because only one of them is ever in tension.
    assert d["two_bolt_tension_n"] == pytest.approx(2 * d["tension_at_150_n"], rel=1e-9)
    # And two bolts across the load are refused rather than given a number.
    refusal = namespace["two_bolts_across"]()
    assert "resists no moment about it" in refusal
    _assert_narrates_computed("guardrail_post_base_anchors.py", namespace)


def test_roof_cabinet_example_shows_the_edition_tripling_the_force():
    """The finding: nothing about the cabinet changed and the design force went up 3.3x.

    It is the one thing a reader of a seismic anchorage calculation most needs to know,
    and the figure the example exists to put a number on. The cap is the second finding:
    on an ordinary roof-mounted cabinet, Eq. 13.3-2 is what the anchors are actually sized
    by, not Eq. 13.3-1.
    """
    namespace = runpy.run_path(str(_EXAMPLES / "roof_cabinet_component_force_by_edition.py"))
    d = namespace["roof_cabinet_component_force_by_edition"]()

    assert d["edition_ratio"] == pytest.approx(10.0 / 3.0, rel=1e-6)
    assert d["force_2022_n"] > d["force_2016_n"]
    # The 2022 force is the cap, not the equation: Eq. 13.3-2 is doing the work.
    assert d["force_2022_uncapped_n"] > d["force_2022_n"]
    assert d["force_2022_n"] == pytest.approx(1.6 * 4700.0, rel=1e-9)
    # H_f helps a little and R_mu helps; the component factors are what move it.
    assert d["height_factor"] > 3.0
    assert d["ductility_factor"] > 1.3
    # The vertical term is a rounding error here, because the weight barely resisted.
    assert d["anchor_tension_n"] > d["anchor_tension_without_vertical_n"]
    assert d["vertical_term_percent"] < 5.0
    assert d["weight_share_percent"] < 20.0
    # Two of four anchors take the tension; all four take the shear.
    demand = namespace["anchor_demand"](with_vertical=True)
    in_tension = [a for a in demand.anchors if a.tension.to("N").magnitude > 0]
    assert len(in_tension) == 2
    assert {a.shear.to("N").magnitude for a in demand.anchors} == {d["anchor_shear_n"]}
    _assert_narrates_computed("roof_cabinet_component_force_by_edition.py", namespace)


def test_eurocode_classification_example_reproduces_the_reports_two_sections():
    """The anchor: both worked classifications, and the three readings that go wrong.

    The tube reading is the one worth a test of its own — the standard's coefficients are
    on epsilon SQUARED, and taking them on epsilon runs one class optimistic, which the
    example shows disagreeing on three of its four tubes.
    """
    namespace = runpy.run_path(str(_EXAMPLES / "eurocode_section_classification.py"))
    d = namespace["eurocode_section_classification"]()

    assert round(d["heb_web_ratio"], 2) == 20.25
    assert round(d["heb_flange_ratio"], 2) == 5.44
    assert round(d["ipe_web_ratio"], 2) == 38.49
    assert round(d["ipe_flange_ratio"], 2) == 4.79
    assert d["ipe_web_flat_mm"] == 331
    # The mistaken reading is LARGER, so it is conservative; the example says so.
    assert d["ipe_web_full_depth_ratio"] > d["ipe_web_ratio"]
    # Both worked sections come back class 1, web and flange alike.
    for entry in (namespace["heb_340_in_compression"](), namespace["ipe_400_in_bending"]()):
        assert [int(c) for c in entry] == [1, 1, 1]
    # The tube limits, and the three disagreements.
    assert round(d["tube_class_3_limit"], 2) == 59.58
    assert round(d["tube_class_3_limit_mistaken"], 2) == 73.23
    readings = namespace["tube_readings"]()
    assert sum(1 for _r, standard, mistaken in readings if standard is not mistaken) == 3
    for _ratio, standard, mistaken in readings:
        assert int(mistaken) <= int(standard), "the mistake is optimistic, never pessimistic"
    # And every refusal is a sentence, not an empty string.
    assert all(message.strip() for message in namespace["refusals"]().values())
    _assert_narrates_computed("eurocode_section_classification.py", namespace)


def test_eurocode_beam_grade_example_reads_the_yield_from_the_grade_and_thickness():
    """A beam naming its grade screens the same as one naming a raw yield, and the grade's
    f_y falls with thickness — the point of reading it from Table 3.1 rather than typing it."""
    namespace = runpy.run_path(str(_EXAMPLES / "eurocode_beam_grade.py"))
    d = namespace["eurocode_beam_grade"]()

    # S355: full strength up to 40 mm, reduced above it.
    assert d["s355_thin_mpa"] == 355
    assert d["s355_thick_60mm_mpa"] == 335
    assert d["s355_thick_60mm_mpa"] < d["s355_thin_mpa"]
    # The factors the prose quotes: the cross-section bending, and the governing LTB.
    assert round(d["bending_safety_factor"], 2) == 3.87
    assert round(d["ltb_safety_factor"], 2) == 1.10
    # The grade route and the raw-yield route agree, and the card is annotated.
    screened = namespace["by_grade_matches_by_yield"]()
    assert screened["match"] is True
    assert screened["grade_note_on_card"] is True
    _assert_narrates_computed("eurocode_beam_grade.py", namespace)


def test_eurocode_beam_column_example_screens_class_three_on_the_elastic_modulus():
    """Raising the axial load on one IPE 360 pushes its web from class 1 to class 3, and the
    §6.3.3 interaction then runs on the elastic modulus rather than the plastic one — the
    distinction the pack's class-3 path exists to carry. Both cases screen cleanly."""
    namespace = runpy.run_path(str(_EXAMPLES / "eurocode_beam_column.py"))
    d = namespace["eurocode_beam_column"]()

    low, high = namespace["class_one_two_beam_column"](), namespace["class_three_beam_column"]()
    # The branch: the same profile, class 1 under light axial and class 3 under heavy axial.
    assert "class 1" in next(e for e in low.entries if e.name.endswith("section class")).detail
    assert "class 3" in next(e for e in high.entries if e.name.endswith("section class")).detail
    # Which section modulus the bending resistance is taken on — the point of the example.
    assert namespace["_modulus_of"](low) == "W_pl"
    assert namespace["_modulus_of"](high) == "W_el"
    # Both screen (no refusal, no crash) and the class-3 member is the tighter of the two.
    assert low.status is CheckStatus.PASS and high.status is CheckStatus.PASS
    assert namespace["_governing"](high) < namespace["_governing"](low)
    # The factors the prose quotes.
    assert round(d["class1_major_sf"], 2) == 2.45
    assert round(d["class1_minor_sf"], 2) == 2.00
    assert round(d["class3_major_sf"], 2) == 1.40
    assert round(d["class3_minor_sf"], 2) == 1.05
    _assert_narrates_computed("eurocode_beam_column.py", namespace)


def test_eurocode_hollow_section_example_reproduces_published_resistances():
    """A CHS screens to EN 1993-1-1 and its computed resistances match eurocodeapplied's
    published S235 values; an SHS is the same screen on a box section, bending on W_pl."""
    namespace = runpy.run_path(str(_EXAMPLES / "eurocode_hollow_section.py"))
    d = namespace["eurocode_hollow_section"]()

    # The CHS resistances reproduce the published S235, gamma_M0 = 1.0 figures.
    assert d["chs_shear_resistance_kn"] == pytest.approx(881.79, rel=5e-3)
    assert d["chs_bending_resistance_knm"] == pytest.approx(155.42, rel=5e-3)
    assert d["shs_bending_resistance_knm"] == pytest.approx(124.37, rel=5e-3)
    # The CHS is a class-1 circular section; the SHS a class-2 box — both pass, both on W_pl.
    chs, shs = namespace["circular_hollow_section"](), namespace["square_hollow_section"]()
    assert chs.status is CheckStatus.PASS and shs.status is CheckStatus.PASS
    chs_class = next(e for e in chs.entries if e.name.endswith("section class"))
    shs_class = next(e for e in shs.entries if e.name.endswith("section class"))
    assert "circular" in chs_class.detail and "class 1" in chs_class.detail
    assert "box" in shs_class.detail and "W_pl" in shs_class.detail
    _assert_narrates_rendered("eurocode_hollow_section.py", namespace)


def test_timber_beam_nds_example_screens_the_joist_by_hand_worked_numbers():
    """The 2x10 DF-L No.2 joist: bending governs, shear is comfortable, deflection clears."""
    namespace = runpy.run_path(str(_EXAMPLES / "timber_beam_nds.py"))
    d = namespace["timber_beam"]()
    assert round(d["bending_safety_factor"], 2) == 1.23
    assert round(d["shear_safety_factor"], 2) == 3.47
    card = namespace["nds_joist"]()
    assert card.status is CheckStatus.PASS
    assert {e.name for e in card.entries} == {"joist bending", "joist shear", "joist deflection"}
    _assert_narrates_computed("timber_beam_nds.py", namespace)


def test_pipe_run_head_budget_example_resolves_the_darcy_weisbach_loss():
    """0.05 m³/s through a 150 mm, 100 m pipe: velocity, friction factor and head loss vs 10 m."""
    namespace = runpy.run_path(str(_EXAMPLES / "pipe_run_head_budget.py"))
    d = namespace["pipe_run_head_budget"]()
    assert round(d["velocity_ms"], 2) == 2.83
    assert round(d["friction_factor"], 4) == 0.0166
    assert round(d["head_loss_m"], 2) == 6.55
    assert round(d["safety_factor"], 2) == 1.53
    assert namespace["pipe_run"]().status is CheckStatus.PASS
    _assert_narrates_computed("pipe_run_head_budget.py", namespace)


def test_infinite_slope_drained_cut_example_screens_the_model_not_the_primitive():
    """The drained c-φ cut: σ' and τ_d resolve onto the plane for a factor of safety of 1.72."""
    namespace = runpy.run_path(str(_EXAMPLES / "infinite_slope_drained_cut.py"))
    d = namespace["infinite_slope_figures"]()
    assert round(d["slope_safety_factor"], 2) == 1.72
    assert round(d["effective_normal_stress_kpa"], 1) == 31.9
    assert round(d["driving_shear_stress_kpa"], 1) == 22.3
    assert namespace["infinite_slope"]().status is CheckStatus.PASS
    _assert_narrates_computed("infinite_slope_drained_cut.py", namespace)


def test_driven_pile_clay_capacity_example_sums_shaft_and_base_by_the_alpha_method():
    """The α-method pile: shaft friction dominates end bearing for a safety factor of 1.23."""
    namespace = runpy.run_path(str(_EXAMPLES / "driven_pile_clay_capacity.py"))
    d = namespace["driven_pile_figures"]()
    assert round(d["pile_safety_factor"], 2) == 1.23
    assert round(d["shaft_friction_kn"], 1) == 989.6
    assert round(d["end_bearing_kn"], 1) == 84.8
    assert d["shaft_friction_kn"] > d["end_bearing_kn"]
    assert namespace["driven_pile"]().status is CheckStatus.PASS
    _assert_narrates_computed("driven_pile_clay_capacity.py", namespace)


def test_timber_bolt_dowel_yield_example_ranks_the_modes_by_design_value():
    """The NDS yield-limit screen: mode Im governs the design value Z' = 420 lbf, SF 1.40."""
    namespace = runpy.run_path(str(_EXAMPLES / "timber_bolt_dowel_yield.py"))
    d = namespace["timber_connection_figures"]()
    assert round(d["connection_safety_factor"], 2) == 1.40
    assert round(d["design_value_lbf"]) == 420
    assert namespace["timber_connection"]().status is CheckStatus.PASS
    _assert_narrates_computed("timber_bolt_dowel_yield.py", namespace)


def test_gusset_block_shear_example_sums_the_shear_and_tension_terms():
    """The A36 brace gusset: R_n = 0.6·F_u·A_nv + F_u·A_nt = 560 kN, a safety factor of 2.80."""
    namespace = runpy.run_path(str(_EXAMPLES / "gusset_block_shear.py"))
    d = namespace["gusset_plate_figures"]()
    assert round(d["block_shear_safety_factor"], 2) == 2.80
    assert round(d["block_shear_capacity_kn"]) == 560
    card = namespace["gusset_plate"]()
    assert card.status is CheckStatus.PASS
    assert card.entries[0].reference == "AISC 360-16 §J4.3"
    _assert_narrates_computed("gusset_block_shear.py", namespace)


def test_concrete_bearing_example_caps_the_confinement_factor_at_two():
    """The pedestal: A2/A1 = 6.25 would give √6.25 = 2.50, but ACI caps it at 2; B_n = 1700 kN."""
    namespace = runpy.run_path(str(_EXAMPLES / "concrete_bearing_confinement.py"))
    d = namespace["concrete_bearing_figures"]()
    assert round(d["bearing_safety_factor"], 3) == 2.125
    assert round(d["bearing_capacity_kn"]) == 1700
    assert round(d["area_ratio"], 2) == 6.25
    assert round(d["uncapped_confinement_factor"], 2) == 2.50
    card = namespace["concrete_bearing"]()
    assert card.status is CheckStatus.PASS
    assert card.entries[0].reference == "ACI 318-19 §22.8.3"
    _assert_narrates_computed("concrete_bearing_confinement.py", namespace)


def test_clevis_pin_joint_example_screens_four_modes_and_pin_shear_governs():
    """The clevis: τ_p = 88.42 MPa in double shear governs at 2.71, below bearing and tension."""
    namespace = runpy.run_path(str(_EXAMPLES / "clevis_pin_joint.py"))
    d = namespace["clevis_figures"]()
    assert round(d["pin_shear_safety_factor"], 2) == 2.71
    assert round(d["pin_shear_stress_mpa"], 2) == 88.42
    assert round(d["bearing_safety_factor"], 2) == 3.00
    assert round(d["net_tension_safety_factor"], 2) == 4.50
    assert round(d["shear_out_safety_factor"], 2) == 2.90
    # Pin shear is the smallest of the four — the governing mode.
    assert d["pin_shear_safety_factor"] == min(
        d["pin_shear_safety_factor"],
        d["bearing_safety_factor"],
        d["net_tension_safety_factor"],
        d["shear_out_safety_factor"],
    )
    assert namespace["clevis"]().status is CheckStatus.PASS
    _assert_narrates_computed("clevis_pin_joint.py", namespace)


def test_stepped_shaft_shoulder_example_lets_the_combined_stress_govern():
    """The drive shaft: τ and σ each pass, but the von Mises σ′ = 101.23 MPa governs at 2.47."""
    namespace = runpy.run_path(str(_EXAMPLES / "stepped_shaft_shoulder.py"))
    d = namespace["stepped_shaft_figures"]()
    assert round(d["torsion_safety_factor"], 2) == 3.56
    assert round(d["bending_safety_factor"], 2) == 3.44
    assert round(d["combined_safety_factor"], 2) == 2.47
    assert round(d["torsion_stress_mpa"], 2) == 40.74
    assert round(d["bending_stress_mpa"], 2) == 72.57
    assert round(d["von_mises_stress_mpa"], 2) == 101.23
    # The combined check is the smallest of the three — neither pure mode governs.
    assert d["combined_safety_factor"] == min(
        d["torsion_safety_factor"], d["bending_safety_factor"], d["combined_safety_factor"]
    )
    assert namespace["stepped_shaft"]().status is CheckStatus.PASS
    _assert_narrates_computed("stepped_shaft_shoulder.py", namespace)


def test_angle_bracket_example_lets_the_cantilever_root_govern_over_the_bolts():
    """The shelf bracket: leg bending σ = 53.33 MPa governs at 3.09, far below the bolts' 18.15."""
    namespace = runpy.run_path(str(_EXAMPLES / "angle_bracket_cantilever.py"))
    d = namespace["angle_bracket_figures"]()
    assert round(d["bending_safety_factor"], 2) == 3.09
    assert round(d["bending_stress_mpa"], 2) == 53.33
    assert round(d["bolt_bearing_safety_factor"], 2) == 18.15
    assert round(d["bolt_bearing_stress_mpa"], 2) == 12.12
    # The cantilever leg bending is the smaller margin — the bolts are not the weak link.
    assert d["bending_safety_factor"] < d["bolt_bearing_safety_factor"]
    assert namespace["angle_bracket"]().status is CheckStatus.PASS
    _assert_narrates_computed("angle_bracket_cantilever.py", namespace)


def test_eurocode_beam_column_example_carries_the_class_through_to_a_resistance():
    """Classification is a branch, not an answer: this is the branch taken.

    Two things it must get right and the report lets us check: the reduction factor itself,
    and the a <= 0,5 cap, which runs UNCONSERVATIVE if it is left out — an uncapped ratio
    reports more moment resistance than the clause allows.
    """
    namespace = runpy.run_path(str(_EXAMPLES / "eurocode_beam_column_resistance.py"))
    d = namespace["eurocode_beam_column_resistance"]()

    assert round(d["plastic_axial_kn"], 1) == pytest.approx(5726.2, abs=0.06)
    assert round(d["plastic_moment_knm"], 1) == pytest.approx(762.9, abs=0.05)
    # The reduction applies: N_Ed is above a quarter of N_pl,Rd.
    assert d["applied_axial_kn"] > d["quarter_of_it_kn"]
    assert d["reduced_moment_knm"] < d["plastic_moment_knm"]
    # And the whole gap to the report's printed 606,9 is its own rounding of n and a.
    assert d["on_the_reports_rounding_knm"] == pytest.approx(606.9, abs=0.05)
    assert d["rounding_gap_knm"] == pytest.approx(
        d["reduced_moment_knm"] - d["on_the_reports_rounding_knm"], rel=1e-9
    )
    assert 0 < d["rounding_gap_knm"] < 2.0
    # The cap, and which direction leaving it out runs.
    assert d["second_raw_ratio"] > 0.5
    assert d["second_capped_knm"] == pytest.approx(81.5, abs=0.05)
    assert d["second_uncapped_knm"] > d["second_capped_knm"], (
        "an uncapped area ratio must report MORE than the clause allows, or this test is "
        "asserting the cap is harmless"
    )
    assert d["second_unearned_percent"] > 0
    # And a class 3 section is refused W_pl rather than answered with it.
    assert "W_el,min" in namespace["class_three_refusal"]()
    _assert_narrates_computed("eurocode_beam_column_resistance.py", namespace)


def test_eurocode_buckling_example_shows_the_curve_is_the_design_decision():
    """The spread between the five curves, and the two methods disagreeing on one section.

    The second cap of the alternative method is the part worth a test: without it the
    alternative would stay more generous than the general method at every slenderness, and
    the example prints the point where it binds instead.
    """
    namespace = runpy.run_path(str(_EXAMPLES / "eurocode_member_buckling.py"))
    d = namespace["eurocode_member_buckling"]()

    # The curves are far apart, and ordered.
    assert d["curve_a0_at_one"] > d["curve_d_at_one"]
    assert d["a0_over_d_percent"] == pytest.approx(55.3, abs=0.1)
    # The column: buckling takes a third off the cross-section resistance.
    assert d["column_buckling_kn"] < d["column_cross_section_kn"]
    assert d["column_taken_off_percent"] == pytest.approx(30.6, abs=0.1)
    # And the gap to the report's printed value is its rounding of chi, under 1%.
    assert 0 < d["column_rounding_gap_percent"] < 1.0
    # The beam: same section, same curve, two slendernesses, very different answers.
    assert d["beam_short_slenderness"] > d["beam_long_slenderness"]
    assert d["beam_short_chi"] < d["beam_long_chi"]
    assert d["beam_short_resistance_knm"] < d["beam_long_resistance_knm"] / 3
    # The two methods take different curves from identical geometry.
    methods = namespace["methods_disagree"]()
    assert methods["general"] == "a" and methods["alternative"] == "b"
    # The alternative is more generous in range, and its second cap eventually binds.
    rows = namespace["method_comparison"]()
    assert all(row["alternative"] > row["general"] for row in rows)
    binding = [r for r in rows if r["alternative"] <= r["second_cap"] + 1e-12]
    assert binding, "the second cap never binds, so the example does not show it"
    assert max(r["slenderness"] for r in rows) == 2.0
    assert rows[-1]["alternative"] == pytest.approx(0.25, abs=1e-9)
    _assert_narrates_computed("eurocode_member_buckling.py", namespace)


def test_eurocode_beam_column_example_shows_the_two_axes_disagreeing():
    """The two inequalities, and the pair of bounds that point opposite ways.

    The part worth a test is that the two worked members are governed about **different**
    axes: a reader who checks one inequality and assumes the other follows gets one of them
    wrong, and an example where both members happened to be governed the same way would not
    show it.

    The other is the bound direction. k_yy's is a ceiling and k_zy's is a floor, on
    expressions that look alike, and the difference on the source's own column is 0.14% —
    so this asserts which of the two candidate values each factor actually takes, not just
    that the answer is plausible.
    """
    namespace = runpy.run_path(str(_EXAMPLES / "eurocode_beam_column_interaction.py"))
    d = namespace["eurocode_beam_column_interaction"]()

    # The two members are governed about different axes, which is the example's point.
    assert d["column_about_z"] > d["column_about_y"], "the column is governed about z"
    assert d["hollow_about_y"] > d["hollow_about_z"], "the hollow section about y"
    # Both members are verified, as the source concludes.
    for key in ("column_about_y", "column_about_z", "hollow_about_y", "hollow_about_z"):
        assert d[key] <= 1.0, key

    # k_zy's bound is a FLOOR: the larger of the two candidates is what is returned.
    assert d["column_k_zy"] > d["column_k_zy_unbounded"]
    assert d["column_k_zy"] == pytest.approx(0.966, abs=0.0005)
    # And reading it as a ceiling understates the second inequality by a tenth of a percent
    # — small enough that only a test of the direction catches it.
    assert d["column_z_if_bound_read_as_ceiling"] < d["column_about_z"]
    assert 0.0 < d["column_z_understated_percent"] < 0.2

    column = namespace["worked_column"]()
    # k_yy's bound is a CEILING, and it does not bind on this member.
    assert column["k_yy"] < column["k_yy_cap"]

    hollow = namespace["worked_hollow_section"]()
    # The allowance makes the second inequality a pure flexural-buckling check: the moment
    # term is gone, so the left-hand side IS the axial term.
    assert hollow["k_zy"] == 0.0
    assert hollow["about_z"] == pytest.approx(d["hollow_about_z"])
    # C_my sits exactly on Table B.3's floor for this member (ψ = -0,50).
    assert hollow["c_my"] == pytest.approx(0.40)

    # The two bounds coincide at a slenderness of 1,0 and separate either side of it, which
    # is why a test at 1,0 alone could not tell the two readings apart.
    rows = {row["slenderness"]: row for row in namespace["which_bound_governs"]()}
    at_one = rows[1.0]
    assert at_one["k_yy_line"] == pytest.approx(at_one["k_yy_cap"])
    assert at_one["k_zy_line"] == pytest.approx(at_one["k_zy_floor"])
    assert rows[2.0]["k_yy"] == pytest.approx(rows[2.0]["k_yy_cap"]), "the cap binds above 1"
    assert rows[2.0]["k_zy"] == pytest.approx(rows[2.0]["k_zy_floor"]), "the floor does too"
    assert rows[0.5]["k_yy"] == pytest.approx(rows[0.5]["k_yy_line"]), "the line below it"

    _assert_narrates_computed("eurocode_beam_column_interaction.py", namespace)


def test_eurocode_bolted_connection_example_shows_the_category_is_the_decision():
    """The two levers a slip-resistant connection has, and the asymmetric combined check."""
    namespace = runpy.run_path(str(_EXAMPLES / "eurocode_bolted_connection.py"))
    d = namespace["eurocode_bolted_connection"]()

    # Bearing governs the category A joint; the preloaded one resists more before slipping.
    assert d["bearing_kn"] < d["shear_kn"]
    assert d["slip_kn"] > d["bearing_kn"]
    assert d["slip_kn"] < d["preload_kn"], "slip resistance is less than the clamp itself"

    # The friction surface is worth a factor of 2.5 across Table 3.7's four classes.
    assert d["surface_spread_factor"] == pytest.approx(2.5, abs=1e-9)
    # And the hole costs up to 37%.
    assert d["worst_hole_share"] == pytest.approx(0.63, abs=1e-9)
    # Tension spends more than half the resistance well before it undoes the preload.
    assert 50.0 < d["tension_cost_percent"] < 60.0

    # The combined check is NOT linear: the 1,4 under the tension term is why.
    assert d["combined_utilisation"] < d["linear_utilisation"]
    assert d["combined_utilisation"] == pytest.approx(0.6 + 0.6 / 1.4, abs=1e-9)

    # The hole ordering the example calls counter-intuitive, asserted rather than asserted
    # in prose alone: a short parallel slot beats a long perpendicular one.
    holes = {row["hole"]: row["resistance_kn"] for row in namespace["the_hole_is_part_of_it"]()}
    assert holes["short slot parallel"] > holes["long slot perpendicular"]
    assert d["short_parallel_share"] == pytest.approx(0.76, abs=1e-9)
    assert d["long_perpendicular_share"] == pytest.approx(0.70, abs=1e-9)

    _assert_narrates_computed("eurocode_bolted_connection.py", namespace)


def test_eurocode_fillet_weld_example_shows_the_method_is_a_declaration():
    """The methods agree along a weld and not across it, and the 0,9 check stands alone."""
    namespace = runpy.run_path(str(_EXAMPLES / "eurocode_fillet_weld.py"))
    d = namespace["eurocode_fillet_weld"]()

    assert d["along_directional_kn"] == pytest.approx(d["along_simplified_kn"])
    assert d["across_simplified_kn"] == pytest.approx(d["along_simplified_kn"])
    assert d["directional_gain"] == pytest.approx(1.5**0.5)
    assert d["s420_along_kn"] < d["along_directional_kn"]
    assert d["normal_alone_combined"] < 1.0 < d["normal_alone_normal"]

    _assert_narrates_computed("eurocode_fillet_weld.py", namespace)


def test_the_unchecked_figure_ledger_names_real_examples_and_real_figures():
    """A line nothing can act on is worse than no line: it reads as debt and is noise."""
    for name, figures in _UNCHECKED.items():
        assert (_EXAMPLES / name).is_file(), f"{name} is listed and does not exist"
        seen = set(_quoted_numbers(name))
        missing = sorted(figures - seen)
        assert not missing, (
            f"{name} is excused from {missing} and its docstring no longer quotes them "
            "(or its code now carries them); strike the figures from "
            "docs/api/example-figures-unchecked.txt"
        )


def test_the_unchecked_figure_ledger_only_shrinks():
    """The ratchet. It opened at 89 examples and 158 figures on 2026-12-07, and stands at 58/96.

    Both numbers are here rather than in the file's header, because a count in a comment is
    a count nothing recomputes — which is the whole subject of this ledger.

    Two payments, 41 figures, and not one example had to change. Nine quote a constant the
    example declares — a deflection limit, a forcing frequency, a waterline — which the test
    now passes in as a given, so the prose is tied to the input it reads out. Three were
    hidden only because the value pool read the top level of a return while those entry
    points answer with a nested dict, a tuple, or the figure signed one way and quoted the
    other. The rest were figures the screen already *prints* — a deflection against its
    limit, a mode against its floor — which the rendered pool reads and the computed pool
    does not, so their tests moved to :func:`_assert_narrates_rendered`; four were already
    on it and listed anyway.

    The third payment, 2026-12-08, took 14 examples and 21 figures, and is the first that
    had to read the examples to find the value: a joint's speed fluctuation quoted as a
    percentage, the second of two critical crack lengths, a radius of gyration the bar's
    own dimensions give, and one figure the prose had simply written wrong (17.2 kg of air
    per kg of fuel, where the library computes 17.3). That payment also built the ledger's
    other end, :func:`_assert_ledger_still_owes`: these caps stop the list growing, and
    nothing stopped an entry standing while the example grew the value that fills it.
    """
    figures = sum(len(f) for f in _UNCHECKED.values())
    assert len(_UNCHECKED) <= 58, (
        f"{len(_UNCHECKED)} examples are excused; the ledger may not grow. A new example is "
        "held to every figure it quotes"
    )
    assert figures <= 96, f"{figures} figures are excused; the ledger may not grow"


def test_no_excused_figure_is_one_its_example_can_already_prove():
    """The pressure that makes the ledger shrink, and the reason it cannot become an excuse.

    An entry survives only while the example's own values do not contain the figure. The
    moment one does — because the example grew an entry point, or because its figure was
    always in reach — the line has to go. This runs each listed example once, which is why
    the ledger is read before anything is run: nothing else here needs these namespaces.
    """
    provable: dict[str, list[str]] = {}
    for name, figures in sorted(_UNCHECKED.items()):
        try:
            namespace = runpy.run_path(str(_EXAMPLES / name))
        except Exception:  # noqa: BLE001 — an example needing a live resource is not the subject
            continue
        pool = _computed_values(namespace).values()
        for figure in sorted(figures):
            value = float(figure.replace(",", ""))
            rounding = _rounding_of(figure)
            if any(abs(value - computed) <= rounding * (1 + 1e-9) for computed in pool):
                provable.setdefault(name, []).append(figure)
    assert not provable, (
        "these excused figures are in reach of their example's own values; check them in "
        f"the test and strike the lines: {provable}"
    )


def test_lug_axial_transverse_oblique_example():
    namespace = runpy.run_path(str(_EXAMPLES / "lug_axial_transverse_oblique.py"))
    d = namespace["lug_screens"]()
    # AFFDL-TR-69-42 §9.6: 1.304 × 1.46 × 0.75 × 40,000 × 1.00 × 0.50 = 28,557.6 lb, which
    # the manual rounds to 28,600, and 2 × 1.304 × 0.74 × 40,000 × 1.50 × 0.50 = 57,897.6,
    # which it prints as 57,898 for the pair of female lugs.
    assert d["bearing_lbf"] == pytest.approx(28_557.6, abs=0.1)
    assert d["manual_pair_tension_lbf"] == pytest.approx(57_898.0, abs=1.0)
    # Shear-bearing governs, so the axial allowable is the bearing one.
    assert d["axial_lbf"] == pytest.approx(d["bearing_lbf"], rel=1e-12)
    assert d["axial_lbf"] < d["tension_lbf"]
    # Across the axis the same lug is weaker, and the interaction is the two together.
    assert d["transverse_lbf"] < d["axial_lbf"]
    assert d["interaction"] == pytest.approx(
        d["axial_ratio"] ** 1.6 + d["transverse_ratio"] ** 1.6, rel=1e-12
    )
    assert d["safety_factor"] == pytest.approx(d["interaction"] ** -0.625, rel=1e-12)
    # The transverse pound costs more of the lug than the axial one.
    assert d["transverse_ratio"] / d["transverse_component_lbf"] > (
        d["axial_ratio"] / d["axial_component_lbf"]
    )
    # The thinned lug is past Figure 9-2's D/t limit of 5, which is why it is not screened.
    assert d["thin_diameter_to_thickness"] > 5.0
    _assert_narrates_computed("lug_axial_transverse_oblique.py", namespace)


def test_skid_anchors_example_swaps_the_governing_failure_at_the_slab_edge():
    namespace = runpy.run_path(str(_EXAMPLES / "skid_anchors_in_a_slab_edge.py"))
    card = namespace["anchor_screens"]()
    by_name = {entry.name: entry for entry in card.entries}
    inside = by_name["tension, well inside the slab"]
    at_edge = by_name["tension, 80 mm from a free edge"]
    # Both pass, and the edge costs a third of the cone — but the thing to see is that the
    # failure governing the anchorage is not the same one in the two positions.
    assert inside.passed and at_edge.passed
    assert "pull-out governs" in inside.detail
    assert "concrete cone governs" in at_edge.detail
    assert at_edge.safety_factor < inside.safety_factor
    # Annex C §1.3 is static load only, so the seismic case is not screened at all.
    seismic = by_name["the same anchorage, seismic"]
    assert seismic.status is CheckStatus.NOT_EVALUATED
    assert "§1.3" in seismic.detail
    assert card.status is CheckStatus.NOT_EVALUATED
    # The shear half: the same lateral push, and at the edge it is pointed at it. Pry-out
    # is never close inside the slab; the edge cone is six times smaller than it.
    inside_shear = by_name["shear, well inside the slab"]
    edge_shear = by_name["shear, 80 mm from a free edge"]
    assert "concrete pry-out governs" in inside_shear.detail
    assert "concrete edge governs" in edge_shear.detail
    assert edge_shear.safety_factor < inside_shear.safety_factor / 4
    # And the point of §5.2.4: both directions pass on their own at the edge, and the
    # interaction of the two is the smallest factor on the card.
    oblique_inside = by_name["tension and shear together, well inside the slab"]
    oblique_edge = by_name["tension and shear together, 80 mm from a free edge"]
    assert inside_shear.passed and edge_shear.passed
    assert oblique_inside.passed and oblique_edge.passed
    assert oblique_edge.safety_factor < min(at_edge.safety_factor, edge_shear.safety_factor)
    # Inside the slab the combination costs almost nothing; at the edge it costs a quarter.
    assert oblique_inside.safety_factor > 0.95 * inside.safety_factor
    assert oblique_edge.safety_factor < 0.75 * at_edge.safety_factor
    cost = namespace["edge_cost"]()
    assert cost["kept"] == pytest.approx(0.659, abs=0.001)
    assert cost["oblique_factor_at_edge"] == pytest.approx(3.813, abs=0.001)
    assert cost["oblique_factor_inside"] == pytest.approx(6.377, abs=0.001)
    _assert_narrates_computed("skid_anchors_in_a_slab_edge.py", namespace)
