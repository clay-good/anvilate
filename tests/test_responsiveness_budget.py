"""The responsiveness budget is declared once, measured as declared, and blocks only when sustained.

`tools/responsiveness/measure.py` is what a release runs on the reference profile
(add-interaction-quality 6.1). These tests hold its logic offline: the budget names every
operation the harness times and every interactive MCP tool, the no-progress command fits the
CLI's own responsiveness threshold, and a breach blocks only when a second pass repeats it.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "responsiveness"


@pytest.fixture(scope="module")
def measure():
    spec = importlib.util.spec_from_file_location("measure", _TOOL / "measure.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _budget() -> dict:
    return json.loads((_TOOL / "budget.json").read_text(encoding="utf-8"))


def test_every_interactive_mcp_tool_is_budgeted():
    """A tool added to the catalogue without a budget is a wait nobody measures. The FEA
    task is excluded: it is dispatched as a task and reports its own progress."""
    from anvilate.mcp import tool_catalog

    budgeted = {name.removeprefix("mcp ") for name in _budget()["operations"]}
    tools = {tool.name for tool in tool_catalog()} - {"run_fea_validation"}
    assert tools <= budgeted, sorted(tools - budgeted)


def test_a_command_without_progress_fits_the_threshold_it_promises():
    from anvilate.cli import RESPONSIVENESS_THRESHOLD_SECONDS

    assert _budget()["operations"]["cli check"]["seconds"] <= RESPONSIVENESS_THRESHOLD_SECONDS


def _samples(seconds: float) -> dict[str, list[float]]:
    return {name: [seconds] * 3 for name in _budget()["operations"]}


def test_the_harness_times_exactly_what_the_budget_names(measure, monkeypatch, tmp_path):
    # The harness points each repeat at its own store through the environment; saved here so
    # the change is undone when the test ends.
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path))
    seen: list[str] = []
    monkeypatch.setattr(measure, "_cli", lambda *argv, produces=None: seen.append(argv[0]) or 0.1)
    monkeypatch.setattr(
        measure,
        "_mcp_pass",
        lambda: {name: 0.1 for name in _budget()["operations"] if name.startswith("mcp ")},
    )
    samples = measure._one_pass(2)
    assert set(samples) == set(_budget()["operations"])
    assert all(len(values) == 2 for values in samples.values()), samples
    assert set(seen) == {
        name.removeprefix("cli ") for name in _budget()["operations"] if name.startswith("cli ")
    }


def _run(measure, monkeypatch, tmp_path, passes):
    results = iter(passes)
    monkeypatch.setattr(measure, "_one_pass", lambda repeats: next(results))
    out = tmp_path / "record.json"
    monkeypatch.setattr("sys.argv", ["measure.py", "--out", str(out)])
    return measure.main(), json.loads(out.read_text(encoding="utf-8"))


def test_a_breach_one_pass_only_is_noise_and_does_not_block(measure, monkeypatch, tmp_path):
    slow = _samples(0.1)
    slow["cli check"] = [9.0, 9.0, 9.0]
    code, record = _run(measure, monkeypatch, tmp_path, [slow, _samples(0.1)])
    assert code == 0
    assert record["sustained_breaches"] == []
    assert record["second_pass"]["cli check"]["within"] is True


def test_a_breach_both_passes_repeat_blocks_the_release(measure, monkeypatch, tmp_path):
    slow = _samples(0.1)
    slow["mcp build_part"] = [60.0, 60.0, 60.0]
    code, record = _run(measure, monkeypatch, tmp_path, [slow, slow])
    assert code == 1
    assert record["sustained_breaches"] == ["mcp build_part"]


def test_a_refused_operation_is_not_timed(measure, monkeypatch):
    """A refusal returns fast; timing one passes a budget for work that never ran."""

    class Done:
        returncode = 3
        stderr = "anvilate build: output already exists"

    monkeypatch.setattr(measure.subprocess, "run", lambda *a, **k: Done())
    with pytest.raises(SystemExit, match="did not succeed"):
        measure._cli("build", "x.yaml")


def test_every_budgeted_call_fits_the_shortest_client_timeout():
    """Codex stops a tool call at 60 seconds by default, and neither target client supports
    the Tasks extension, so the documented path cannot depend on a long call. Every budget
    is at most 20 seconds, which leaves a slow machine room inside the client's limit."""
    operations = _budget()["operations"]
    assert all(entry["seconds"] <= 20.0 for entry in operations.values()), operations


def _commands() -> set[str]:
    """Every `anvilate` subcommand, from the parser rather than from a list in this file."""
    from anvilate.cli import _build_parser

    return {
        name
        for action in _build_parser()._actions
        if getattr(action, "dest", "") == "command" and action.choices
        for name in action.choices
    }


def test_every_exemption_gives_a_reason_of_its_own():
    """A one-word exemption is an exemption nobody can argue with. Each says what the
    command waits on instead, and no two say the same thing.

    Totality -- every command timed or excused -- is held in
    tests/test_agent_surface.py::test_the_budget_names_every_command_a_user_waits_on, which
    had it before this file existed. This is the part that was missing: that an exemption
    carries an argument, and not just a key.
    """
    reasons = _budget()["cli_without_a_budget"]["commands"]
    assert all(len(reason.split()) >= 12 for reason in reasons.values()), reasons
    assert len(set(reasons.values())) == len(reasons)


def _reaches_progress(command: str) -> bool:
    """Whether `anvilate <command>` can print a progress line, read from cli.py itself.

    The rule this serves lived in prose, inside each budget entry's `why` — *reports
    progress, so it may exceed the threshold*. A claim in a comment cannot fail. The call
    graph inside `cli.py` is walked from the command's own handler, so a command that
    prints through a helper counts, and a `why` that says it reports progress when it does
    not is now a failing test.

    The grain is the command, which is the grain the budget itself uses: a command with two
    paths -- `read` takes a file or a folder -- passes on either one. Narrowing it to the
    path the harness times would mean this test deciding which branch an argv reaches, and
    the budget does not name branches.
    """
    import ast
    import inspect
    from pathlib import Path

    from anvilate import cli

    tree = ast.parse(Path(inspect.getsourcefile(cli)).read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    seen: set[str] = set()
    queue = [f"_{command}"]
    while queue:
        name = queue.pop()
        if name in seen or name not in functions:
            continue
        seen.add(name)
        for node in ast.walk(functions[name]):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id == "_progress":
                    return True
                queue.append(node.func.id)
    return False


def test_a_command_that_cannot_say_what_it_is_doing_fits_the_threshold():
    """The responsiveness rule, over every budgeted command instead of `cli check` alone.

    Either a command finishes inside the threshold, or it says what it is doing — a budget
    above the threshold for a command that prints nothing is a run a user cannot tell from
    a hung one. `doctor` was exactly that: four probes, the geometry kernel among them, and
    silence until the last one finished.
    """
    from anvilate.cli import RESPONSIVENESS_THRESHOLD_SECONDS

    silent_and_slow = {
        name: entry["seconds"]
        for name, entry in _budget()["operations"].items()
        if name.startswith("cli ")
        and entry["seconds"] > RESPONSIVENESS_THRESHOLD_SECONDS
        and not _reaches_progress(name.removeprefix("cli "))
    }
    assert not silent_and_slow, silent_and_slow


def test_the_progress_reader_can_tell_the_two_apart():
    """The gate above is only as good as this reader: a walk that found a progress call
    everywhere, or nowhere, would pass it for the wrong reason."""
    assert _reaches_progress("doctor") is True
    assert _reaches_progress("build") is True
    assert _reaches_progress("parts") is False
    assert _reaches_progress("fetch") is False
