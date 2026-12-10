"""Session-wide hooks: two ratchets that only a running suite can measure.

The first catches assertions ``pytest.approx`` has disarmed. The second — at the foot of
this file — is the derivation-coverage ratchet, which records which cited clauses ship a
worked calculation and which do not.

THE DISARMED-APPROX RATCHET.

``pytest.approx`` applies a DEFAULT ``abs=1e-12`` alongside whatever ``rel=`` is written,
and takes whichever tolerance is *looser*. On a sub-nanoscale quantity that floor is
enormous relative to the value — for a 1.67e-27 kg proton mass it is 1e15 times the
number — so the ``rel=`` does nothing and the assertion degenerates to "the answer is
small". A formula wrong by fifteen orders of magnitude passes. That is a silent green of
exactly the kind this library exists to refuse.

The static gate in ``tests/test_contract.py`` reads the source and catches every form
whose expected value can be folded: a literal, an arithmetic expression, a module-level
constant, the ``expected=`` keyword. It cannot catch the form that matters most in this
suite — ``approx(some_call().magnitude / other)``, where the value only exists at run
time — and an audit found 38 such sites, none of them visible to source reading.

So this records them as they actually happen. The recorded set is held against
``docs/api/disarmed-approx-sites.txt`` as a ratchet, the same shape as the citation and
design-inverse manifests: a new disarmed site fails the run, and a listed site that has
since been armed must be struck off, so the list can only shrink and cannot go stale.

To pay a line off: assert in a scaled unit (pm, ps, pW, uA) so the magnitude is
order-one, or pass an explicit ``abs=`` sized to the value. Comparisons against a literal
zero are exempt — there the absolute floor is the whole point.
"""

from __future__ import annotations

import ast
import inspect
import os
import re
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parent.parent
_MANIFEST = _REPO / "docs" / "api" / "disarmed-approx-sites.txt"

# The scale below which the 1e-12 default floor swamps a relative tolerance.
_DISARMED_BELOW = 1e-9

_recorded: set[str] = set()
_real_approx = pytest.approx


def _site() -> str | None:
    """The test that called approx, as 'file.py::test_name'.

    Keyed on the test rather than the line, because a line number is invalidated by any
    edit above it — a manifest of line numbers would go stale on the first unrelated
    change and the ratchet would report nonsense. The test is the unit of repair anyway:
    several disarmed assertions in one test are one thing to fix.
    """
    for frame in inspect.stack()[2:]:
        path = Path(frame.filename)
        if path.name.startswith("test_") and path.suffix == ".py":
            if frame.function.startswith("test_"):
                return f"{path.name}::{frame.function}"
            return f"{path.name}::{frame.function} (helper)"
    return None


def _recording_approx(expected=None, rel=None, abs=None, nan_ok=False):  # noqa: A002
    if abs is None and isinstance(expected, (int, float)) and not isinstance(expected, bool):
        if 0 < builtins_abs(expected) < _DISARMED_BELOW:
            site = _site()
            if site is not None:
                _recorded.add(site)
    return _real_approx(expected, rel=rel, abs=abs, nan_ok=nan_ok)


builtins_abs = abs  # captured before the parameter named `abs` shadows it


def _manifest() -> set[str]:
    if not _MANIFEST.exists():  # pragma: no cover - the file ships with the repo
        return set()
    return {
        line.strip()
        for line in _MANIFEST.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


# Packages only the scheduled CI jobs install: the interchange-schema job adds lxml, the
# optional-adapter job adds the finite-element packages. Every *other* import a test can
# skip on is promised by the dev extra, and a skip for one of those in CI means the gate
# did not run and the build went green anyway — the quietest silent green there is.
# `lxml.etree` is listed beside `lxml` because that is the name a test imports.
# `tests/test_contract.py` holds this set against what the workflow's scheduled jobs
# actually install, so it cannot quietly grow an entry no job backs.
_SCHEDULED_ONLY_IMPORTS = frozenset(
    {"lxml", "lxml.etree", "sectionproperties", "pycufsm", "pyNastran", "xmlschema"}
)

_import_skips: set[str] = set()

#: Tests whose `parametrize` list is allowed to be empty, by test function name.
#:
#: An empty parameter set is the purest case of the rule above -- pytest reports the test as
#: skipped, so the gate did not run -- and it is not a missing optional package, so the
#: import rule cannot see it. Both of these sweep a list of operations the library has not
#: built yet, and both lists are now empty because everything on them was built. That is
#: good news rather than a hole, and the emptiness itself is held by
#: `test_the_unbuilt_list_is_the_specs_own_minimum_minus_what_is_backed`: if either list
#: grows an entry again, that test fails and these parametrized gates start running.
#:
#: Positive evidence only, so a `-k` run that collects neither is not a failure. A site NOT
#: on this list that skips for an empty parameter set is reported, because a parametrized
#: gate nobody populated is a gate that silently proves nothing.
_EMPTY_PARAMETER_SETS_ALLOWED = frozenset(
    {
        "test_an_unbuilt_command_is_refused_by_name_with_what_it_waits_on",
        "test_an_artifact_that_needs_geometry_is_refused_by_name",
    }
)

_empty_parameter_skips: set[str] = set()


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    """Record which module each skipped test could not import."""
    if report.skipped and isinstance(report.longrepr, tuple):
        _, _, reason = report.longrepr
        missing = re.search(r"could not import '([^']+)'", reason)
        if missing is not None:
            _import_skips.add(f"{missing.group(1)}|{report.nodeid}")
        elif "got empty parameter set" in reason:
            # The nodeid carries pytest's `[NOTSET]` placeholder for the parameter it never
            # got; the function name is what the allow-list is keyed on.
            function = report.nodeid.rsplit("::", 1)[-1].split("[", 1)[0]
            if function not in _EMPTY_PARAMETER_SETS_ALLOWED:
                _empty_parameter_skips.add(f"{report.nodeid}  ({reason.strip()})")


@pytest.fixture(autouse=True)
def _subject_store_stays_out_of_the_users_cache(tmp_path, monkeypatch):
    """The MCP subject store defaults to the user's cache directory, and a test that publishes
    a handle would write there.

    The dataset cache has the same shape, and is held here too: a test that resolved
    `W12x26` read whatever AISC workbook the developer's own machine had fetched. An autouse
    fixture is the version that cannot be forgotten, since a test three files away can
    publish a subject by calling a tool.
    """
    monkeypatch.setenv("ANVILATE_SUBJECT_STORE", str(tmp_path / "subjects"))
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path / "datasets"))
    # The MCP server's output folder is process state set by `main()`. A test that starts the
    # server (even one that expects it to refuse) left it pointing at ./anvilate-out, and
    # every later test that rendered or exported wrote into the repository.
    # The context folders it may read are the same kind of state, set the same way.
    from anvilate import _outputs, context

    monkeypatch.delenv("ANVILATE_OUT", raising=False)
    monkeypatch.delenv("ANVILATE_CONTEXT", raising=False)
    _outputs.set_output_folder(None)
    context.set_context_roots(None)
    yield
    _outputs.set_output_folder(None)
    context.set_context_roots(None)


class NetworkInTest(AssertionError):
    """A test tried to reach a host other than this machine."""


def _is_loopback(host: object) -> bool:
    import ipaddress

    if host in ("localhost", "", None):
        return True
    try:
        return ipaddress.ip_address(str(host).split("%")[0]).is_loopback
    except ValueError:
        return False


@pytest.fixture(autouse=True)
def _no_test_reaches_the_network(monkeypatch):
    """Every test is offline unless the scheduled job says otherwise.

    A test of `anvilate fetch` ran the command a refusal printed, `--consent` included, and
    downloaded AISC's workbook: nothing but the golden-path test in test_air_gapped.py held
    the suite offline. The scheduled job sets ANVILATE_ALLOW_NETWORK for the few tests that
    exercise the real transport, and those skip without it.
    """
    if os.environ.get("ANVILATE_ALLOW_NETWORK"):
        return
    import socket

    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def refuse(where: object) -> NetworkInTest:
        return NetworkInTest(
            f"a test tried to reach {where!r}; tests run offline. Inject the transport, or "
            "gate a real-network test on ANVILATE_ALLOW_NETWORK"
        )

    def guarded(real):
        def call(self, address, *args):
            if self.family == getattr(socket, "AF_UNIX", None) or _is_loopback(address[0]):
                return real(self, address, *args)
            raise refuse(address)

        return call

    def getaddrinfo(host, *args, **kwargs):
        if not _is_loopback(host):
            raise refuse(host)
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded(real_connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guarded(real_connect_ex))
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


def pytest_configure(config: pytest.Config) -> None:
    pytest.approx = _recording_approx
    _install_the_coverage_collector()
    _install_the_rendering_collector()
    _install_the_screen_collector()
    _install_the_reasonless_collector()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    pytest.approx = _real_approx

    # A gate that skips is a gate that did not run. Locally that is fine — the optional
    # packages are optional. In CI the dev extra is installed, so a skip for anything but
    # the scheduled-job packages means a dependency quietly went missing.
    if os.environ.get("CI"):
        unexpected = sorted(
            entry
            for entry in _import_skips
            if entry.split("|", 1)[0] not in _SCHEDULED_ONLY_IMPORTS
        )
        if unexpected:
            print(
                "\nGATES SKIPPED IN CI: these tests skipped because a package the dev "
                "extra promises is missing, so the checks they carry did not run:\n  "
                + "\n  ".join(unexpected)
            )
            session.exitstatus = 1
            return

    # A parametrized gate with no cases, which the import rule above cannot see. Checked
    # everywhere rather than only in CI: an empty parameter set is not a package that may
    # legitimately be absent on a developer's machine.
    if _empty_parameter_skips:
        print(
            "\nGATES WITH NO CASES: these tests were skipped because their `parametrize` "
            "list was empty, so what they assert did not run. Populate the list, assert the "
            "emptiness directly, or add the test to `_EMPTY_PARAMETER_SETS_ALLOWED` with the "
            "reason:\n  " + "\n  ".join(sorted(_empty_parameter_skips))
        )
        session.exitstatus = 1
        return

    recorded, known = _recorded, _manifest()

    new = sorted(recorded - known)
    if new:
        print(
            "\nDISARMED APPROX ASSERTIONS (new): pytest.approx's default abs=1e-12 swamps "
            "the rel= at these sites, so the tolerance does nothing. Assert in a scaled "
            "unit or pass an explicit abs=:\n  " + "\n  ".join(new)
        )
        session.exitstatus = 1
        return

    citations = _observed_citations()
    overlong = sorted(_designations_at_or_past_the_bound(citations))
    if overlong:
        # A bound picked out of the air is a bound that refuses a real standard one day.
        # `_CITATION`'s designation is a *bounded* repetition because an unbounded lazy one
        # made the scan quadratic in a subject the library does not control — and the bound
        # is only safe while it is far above anything real. Positive evidence, so a filtered
        # run reports on the subset it saw, like the other rules that read what the library
        # built rather than what it failed to build.
        print(
            "\nCITATION DESIGNATIONS: these are at or past half the length "
            "`anvilate.standards.effectivity._LONGEST_DESIGNATION` allows, so the bound that "
            "keeps citation parsing linear is no longer comfortably clear of the data:\n  "
            + "\n  ".join(overlong)
        )
        session.exitstatus = 1
        return

    unversioned = sorted(_editionless_citations(citations) - _editionless_manifest())
    if unversioned:
        print(
            "\nEDITIONLESS CITATIONS: these name a normative standard and not its edition. "
            "Add the edition exactly as the standard spells it (AISC 360-16, ACI 318-19, "
            "EN 1993-1-9:2005) — do NOT add the reference to "
            "docs/api/editionless-citations.txt:\n  " + "\n  ".join(unversioned)
        )
        session.exitstatus = 1
        return

    # Unit fidelity, over every entry the suite built rather than over a corpus somebody
    # listed. It fires on positive evidence — a line that carries a unit it should not — so
    # a filtered run checks the subset it reached and is never wrong about it.
    unglossed, glossed = _derivations_with_an_unglossed_symbol()
    if unglossed:
        print(
            "\nSYMBOL GLOSSARY: these derivations use a symbol they do not define, so the "
            "report renders them as a table of inputs instead of the worked calculation "
            "`calculation-report` requires:\n  " + "\n  ".join(unglossed[:20])
        )
        session.exitstatus = 1
        return

    # Positive evidence — it reports the lines that DO say a forbidden thing — so a
    # filtered run checks the subset it reached and is never wrong about it. The floor
    # that keeps it from passing on an empty set reads an absence, so it waits for a full
    # run, below.
    assurance, assurance_swept = _assurance_language_lines()
    if assurance:
        print(
            "\nASSURANCE LANGUAGE: a screening tool must never use the vocabulary of "
            "certification about a user's design, and these renderings do:\n  "
            + "\n  ".join(assurance)
        )
        session.exitstatus = 1
        return

    mixed = _mixed_unit_lines()
    if mixed:
        print(
            "\nUNIT FIDELITY: these lines carry a unit from a system the document did not "
            "declare, so a reviewer is asked to check arithmetic across two systems:\n  "
            + "\n  ".join(mixed)
        )
        session.exitstatus = 1
        return

    coverage = _observed_coverage()
    registry = _read_registry()
    uncovered = _coverage_failures(coverage, registry)
    if uncovered:
        print(
            "\nDERIVATION COVERAGE: these checks do not agree with "
            "docs/api/underived-checks.txt:\n  " + "\n  ".join(uncovered)
        )
        session.exitstatus = 1
        return

    # The other direction of the ratchet: a site that has since been armed must come off
    # the list, or the list drifts and stops meaning anything. Only checked on a FULL
    # run — a filtered, path-restricted or failed run simply did not reach the rest of
    # the sites, and failing it would punish `pytest tests/test_contract.py`, which is a
    # thing people do all day.
    # `getattr`, because these options belong to plugins that can be switched off. `--lf`
    # comes from `cacheprovider`, so `pytest -p no:cacheprovider` — a legal invocation —
    # raised `AttributeError: 'Namespace' object has no attribute 'lf'` out of this hook and
    # reported a crash where the run had actually passed. A ratchet that crashes on a
    # supported way of running the suite is worse than one that skips.
    # Every entry shape this run collected has to survive the QIF export as itself. A
    # positive fact about what was reached, so a filtered run checks its own subset.
    uncrossed = _uncrossed_shapes()
    if uncrossed:
        print(
            "\nQIF CROSSING: an entry shape the library builds did not cross the export as "
            "itself, so a check a reader is owed is missing from the document or is under "
            "the wrong status:\n  " + "\n  ".join(uncrossed)
        )
        session.exitstatus = 1
        return

    # Every check a module screen emitted evaluates a registered limit state. Positive
    # evidence — only checks this run built are read — so a filtered run checks its subset.
    unregistered = _unregistered_checks()
    if unregistered:
        print(
            "\nLIMIT STATES: these module checks evaluate no registered limit state. Add each "
            "to anvilate.limit_states.DEFAULT_LIMIT_STATES — under an existing id if another "
            "screen already implements it, and then compose that implementation:\n  "
            + "\n  ".join(unregistered)
        )
        session.exitstatus = 1
        return

    # Interaction-quality 2.1: a check this library could not run says why, and what would
    # let it. Positive evidence — the calls this run made — so a filtered run checks its own.
    if _reasonless_calls:
        print(
            "\nNOT EVALUATED WITHOUT A REASON: these call ScorecardEntry.from_safety_factor "
            "with no computed factor and no `unavailable=` saying why, so the reader is told "
            "only 'safety factor unavailable':\n  " + "\n  ".join(sorted(_reasonless_calls))
        )
        session.exitstatus = 1
        return

    _report_render_truth(session, full_run=False)
    _report_typesetting(session, full_run=False)
    _report_repair_hints(session, full_run=False)
    _report_machine_spellings(session, full_run=False)

    option = session.config.option
    filtered = bool(
        getattr(option, "keyword", None)
        or getattr(option, "markexpr", None)
        or getattr(option, "lf", False)
        or list(session.config.args) != list(session.config.getini("testpaths"))
    )
    if exitstatus != 0 or filtered or session.testsfailed:
        return

    # Below the guard: this reads an *absence* — a rendering nothing called — so it is only
    # meaningful over a whole run. A filtered run simply did not reach the tests that would
    # have rendered them.
    complaint = _rendering_debt_failure(
        _declared_strings, _rendered_strings, _unrendered_manifest()
    )
    if complaint is not None:
        print("\nRENDERINGS NOBODY LOOKED AT: " + complaint)
        session.exitstatus = 1
    armed = sorted(known - recorded)
    if armed:
        print(
            "\nDISARMED APPROX ASSERTIONS (now armed): these are recorded as disarmed but "
            "no longer are. Strike them from docs/api/disarmed-approx-sites.txt so the "
            "list stays honest:\n  " + "\n  ".join(armed)
        )
        session.exitstatus = 1

    # Every screen a module declares has to have produced a verdict somewhere in this run.
    # An absence, so it is below the full-run guard; and reported as a counted fraction
    # against the population, because "nothing unexercised" over an empty set of declared
    # screens is what a gate reading a broken registry would also say.
    declared_screens = _declared_screen_count()
    unexercised = _unexercised_screens()
    if declared_screens < 25:
        print(
            f"\nMODULE EXERCISE: only {declared_screens} screens are declared across the "
            "module manifests, so this gate is measuring an all but empty population"
        )
        session.exitstatus = 1
        return
    if unexercised:
        share = (declared_screens - len(unexercised)) / declared_screens
        print(
            f"\nMODULE EXERCISE: {len(unexercised)} of {declared_screens} declared screens "
            f"({share:.1%} exercised) never ran in this suite. A screen that ships and has "
            "never produced a verdict is a check nobody has read:\n  " + "\n  ".join(unexercised)
        )
        session.exitstatus = 1
        return

    # And what each module's checks actually cite, against what its manifest declares.
    # Below the full-run guard with the exercise floor above, for the same reason: the
    # "declares and nothing cites" half reads an absence.
    observed_citations = _observed_standard_citations()
    if observed_citations < 6:
        print(
            f"\nMODULE STANDARDS: only {observed_citations} module/standard pairs were "
            "observed, so this gate is measuring an all but empty population"
        )
        session.exitstatus = 1
        return
    drift = _standards_drift()
    if drift:
        print(
            "\nMODULE STANDARDS: a manifest and the citations its own screens write "
            "disagree:\n  " + "\n  ".join(drift)
        )
        session.exitstatus = 1
        return

    # The reason gate above reads positive evidence and so passes on an empty record; over a
    # whole run the library's own gaps are two dozen call sites, so a handful is a broken
    # collector, not a clean library.
    if len(_reasoned_calls) < 20:
        print(
            f"\nNOT EVALUATED WITHOUT A REASON: only {len(_reasoned_calls)} library call sites "
            "were seen building a gap, so this gate is measuring an all but empty population"
        )
        session.exitstatus = 1
        return

    # And every registered check was emitted by its screen somewhere in the run: a binding
    # nothing produces is an identity the duplicate rule keys on for a check that does not
    # exist. An absence, so below the guard; floored so an empty record cannot pass.
    if len(_screen_checks) < 200:
        print(
            f"\nLIMIT STATES: only {len(_screen_checks)} module checks were observed, so this "
            "gate is measuring an all but empty population"
        )
        session.exitstatus = 1
        return
    unemitted = _unemitted_bindings()
    if unemitted:
        print(
            "\nLIMIT STATES: these registered checks were never emitted by their screen in "
            "this run; strike the binding or fix the check name:\n  " + "\n  ".join(unemitted)
        )
        session.exitstatus = 1
        return

    # The same, for the assurance sweep: a renderer that started returning blank would
    # empty it without failing anything. The library builds thousands of entries on a full
    # run, so a few hundred texts is a floor no honest run comes near.
    if assurance_swept < 500:
        print(
            f"\nASSURANCE LANGUAGE: only {assurance_swept} rendered texts were swept, so "
            f"this gate is passing on an all but empty set"
        )
        session.exitstatus = 1
        return

    # And the floor under it: the shape key is what makes one document stand for 5,980
    # entries, so a key that stopped distinguishing anything would collapse the sweep to a
    # handful of representatives without failing. A full run reaches 32.
    shapes = len(_export_shapes())
    if shapes < 25:
        print(
            f"\nQIF CROSSING: the library's entries fell into only {shapes} export shapes, "
            f"so this sweep is standing for the corpus on an all but empty set"
        )
        session.exitstatus = 1
        return

    # The discoverer has to keep discovering. A parser that stopped RECOGNISING standards
    # would make the editionless set empty and both directions of that ratchet would go
    # green for ever.
    from anvilate.standards.effectivity import names_a_standard

    recognised = sum(1 for text in citations if names_a_standard(text) is not None)
    if recognised < 10:
        print(
            f"\nEDITIONLESS CITATIONS: names_a_standard recognises only {recognised} of "
            f"the {len(citations)} references this suite builds, so the effectivity gate "
            f"is passing on an all but empty set"
        )
        session.exitstatus = 1
        return

    versioned = sorted(_editionless_manifest() - _editionless_citations(citations))
    if versioned:
        print(
            "\nEDITIONLESS CITATIONS: these are recorded as editionless but no longer are, "
            "or are no longer cited. Strike them from "
            "docs/api/editionless-citations.txt:\n  " + "\n  ".join(versioned)
        )
        session.exitstatus = 1
        return

    paid = _paid_off_debts(coverage, registry)
    if paid:
        print(
            "\nDERIVATION COVERAGE: every entry of these now carries a derivation or "
            "states why it has none, so they are no longer debt. Strike them from [debt] in "
            "docs/api/underived-checks.txt:\n  " + "\n  ".join(paid)
        )
        session.exitstatus = 1

    worked, answered, cited = _derivation_coverage_ratio(coverage)
    print(
        f"\nderivation coverage: {worked}/{cited} cited clauses fully worked, "
        f"{answered}/{cited} fully answered"
    )

    # A registered clause nothing produces any more is a line that can never be paid off
    # and can never fail, which is how a ratchet stops meaning anything. Only a full run
    # can tell a retired check from one this selection did not reach.
    _report_render_truth(session, full_run=True)
    _report_typesetting(session, full_run=True)
    _report_repair_hints(session, full_run=True)
    _report_machine_spellings(session, full_run=True)

    stale = _stale_registry_lines(coverage, registry)
    if stale:
        print(
            "\nDERIVATION COVERAGE: these clauses are registered in "
            "docs/api/underived-checks.txt but no check cites them any more. Strike "
            "them:\n  " + "\n  ".join(stale)
        )
        session.exitstatus = 1


# ---------------------------------------------------------------------------
# The QIF crossing sweep.
#
# `artifact-export` requires that checks which were not evaluated "SHALL be represented as
# unevaluated characteristics, never omitted". What enforced it was a set-equality over the
# five entries one fixture hand-builds — which proves those five cross, and cannot see an
# entry shape the library actually produces going missing or crossing with the wrong word.
#
# The library builds 5,980 entries on a full run and they fall into 32 shapes the export
# distinguishes, so exporting one representative of each is the whole corpus at the cost of
# a single document — seven milliseconds, measured. The sweep reads a POSITIVE fact —
# every shape collected crossed — so a
# filtered run checks the subset it reached and is never wrong about it. The floor on the
# shape count is the absence-reading half, and only a full run may act on it.
# ---------------------------------------------------------------------------


def _export_shapes() -> dict[tuple[object, ...], object]:
    """One representative library entry per shape the QIF mapping distinguishes.

    The key is what the export branches on: the status it maps, whether there is a value to
    write and whether it is finite, whether there is a requirement and a band to write it
    against, how it compares, and which of the optional records the mapping carries across
    the entry is holding.
    """
    from math import isfinite

    shapes: dict[tuple[object, ...], object] = {}
    for entry in _library_entries.values():
        factor = entry.safety_factor
        key = (
            entry.status,
            factor is None,
            factor is not None and not isfinite(factor),
            entry.required_safety_factor is None,
            entry.upper_safety_factor is None,
            entry.comparison is None,
            not entry.detail,
            entry.uncertainty is None,
            entry.repair_hint is None,
            entry.derivation is None,
            entry.underived is None,
            bool(entry.reference),
        )
        shapes.setdefault(key, entry)
    return shapes


def _uncrossed_shapes() -> list[str]:
    """Shapes whose representative did not cross the export as itself.

    Returns a complaint per shape that was dropped from the characteristic list or landed
    under a status other than the one the mapping declares for it.
    """
    import xml.etree.ElementTree as ET

    from anvilate.attestation import Component, ComponentKind, EnvironmentBOM
    from anvilate.bundle import BundleSections
    from anvilate.export.gate import authorize_export
    from anvilate.export.qif import QIF_NAMESPACE, export_qif_results
    from anvilate.scorecard import CheckStatus, Scorecard

    # Spelled out here rather than read from the export's own `_CHARACTERISTIC_STATUS`. A
    # gate that computes what it expects from the constant it is checking moves both sides
    # of its own comparison: mapping NOT_EVALUATED to PASS — the precise thing this
    # requirement forbids — passed such a gate silently. This is the reference, so drift
    # against it is a failure and not a coincidence.
    in_qif = {
        CheckStatus.PASS: "PASS",
        CheckStatus.OVER_MARGIN: "PASS",  # QIF has no "passed too well"; the finding is prose
        CheckStatus.WARNING: "PASS",  # met its limit; the caution band is in the Description
        CheckStatus.FAIL: "FAIL",
        CheckStatus.NOT_EVALUATED: "NOT_ANALYZED",
        # A deferred characteristic was not analyzed either. Written here independently, as
        # the comment above says: this is the reference the export is held against.
        CheckStatus.OUT_OF_DEPTH: "NOT_ANALYZED",
    }
    assert set(in_qif) == set(CheckStatus), (
        f"this reference does not cover {sorted(set(CheckStatus) - set(in_qif))}; a status it "
        "does not name would be a KeyError in the middle of the sweep below rather than a "
        "statement about what QIF should say"
    )

    shapes = _export_shapes()
    if not shapes:
        return []
    entries = tuple(shapes.values())
    card = Scorecard(entries=entries)
    sections = BundleSections(scorecard=card)
    document = export_qif_results(
        sections,
        part_name="every-shape-the-library-builds",
        spec_digest="sha256:" + "0" * 64,
        bom=EnvironmentBOM(
            application=Component(name="anvilate", version="0.0.1", kind=ComponentKind.APPLICATION),
            components=(),
        ),
        authorization=authorize_export(card, override=not card.passed),
    )
    ns = {"q": QIF_NAMESPACE}
    root = ET.fromstring(document)
    # Read it back the way a quality package would: from the measurement, which is where
    # the status lives, keyed to its characteristic item by id.
    names = {
        item.get("id"): item.findtext("q:Name", namespaces=ns)
        for item in root.findall("./q:Characteristics/q:CharacteristicItems/*", ns)
    }
    crossed: list[tuple[str | None, str | None]] = [
        (
            names.get(measurement.findtext("q:CharacteristicItemId", namespaces=ns)),
            measurement.findtext("q:Status/q:CharacteristicStatusEnum", namespaces=ns),
        )
        for measurement in root.findall(
            "./q:Results/q:MeasurementResultsSet/q:MeasurementResults"
            "/q:MeasuredCharacteristics/q:CharacteristicMeasurements/*",
            ns,
        )
    ]
    # Names are disambiguated on collision, so counting statuses is what compares: two
    # entries of one shape must not become one characteristic.
    wanted = sorted(in_qif[entry.status] for entry in entries)
    got = sorted(status for _, status in crossed if status is not None)
    if wanted == got and len(crossed) == len(entries):
        return []
    return [
        f"{len(entries)} shapes exported as {len(crossed)} characteristics; "
        f"expected statuses {wanted} but the document carries {got}"
    ]


# ---------------------------------------------------------------------------
# The derivation-coverage ratchet.
#
# `calculation-report` requires CI to report the worked/total ratio and to fail when a new
# check ships without derivation metadata. A check is keyed by the clause it cites — the
# same key docs/api/editionless-citations.txt uses, and the thing a reviewer reads — and a
# clause counts as covered only when EVERY library-produced entry citing it has ANSWERED.
# Half a clause renders a worked formula for some parts and a bare table for others, which
# reads as though all of it was derived.
#
# ANSWERED means the entry carries a Derivation, or carries an `Underived` — the check's
# own statement that it has no formula and why. The second is what the clause key could
# not express: a clause cited by a computing check and by an exempt one is one line in the
# registry, and the line has to be right for both. Three debts were nothing but that
# failure and could not be worked off at all — paying off the derivable half of one moved
# the ratio by nothing, which is a meter that stops while the work happens.
#
# So the registry no longer decides the kind; the entry does, and what is left in the file
# is debt. See the header of docs/api/underived-checks.txt. The distinction is still
# enforced from the data rather than from the honesty of the reason: an entry carrying a
# computed safety factor is a quotient, a quotient is a formula, and `ScorecardEntry`
# refuses to let such an entry declare it has none. So a debt cannot be retired by being
# relabelled.
# ---------------------------------------------------------------------------

_REGISTRY = _REPO / "docs" / "api" / "underived-checks.txt"

# The entry and derivation machinery is never the check that produced an entry — every
# pack reaches ScorecardEntry through `from_safety_factor`, so the nearest source frame is
# scorecard.py for library and test callers alike, and reading it would count every entry a
# test hand-builds as one of the library's own checks.
_ENTRY_MACHINERY = frozenset({"scorecard.py", "derivation.py", "_models.py"})

# ---------------------------------------------------------------------------
# Reading a node's source text, for the AST sweeps.
#
# `ast.get_source_segment` re-splits the ENTIRE file on every call, so a sweep over one
# module's 210 raise sites costs 1.6 seconds — and three such gates added 56 seconds to the
# pre-push gate before anybody measured them. Slicing pre-split lines is ~13,000x faster and
# gives whole lines rather than exact columns, which is all a regex over a refusal message
# needs.
# ---------------------------------------------------------------------------

_SOURCE_LINES: dict[Path, list[str]] = {}


def source_text(path: Path, node: object) -> str:
    """The source lines ``node`` spans, from a per-file cache."""
    lines = _SOURCE_LINES.get(path)
    if lines is None:
        lines = _SOURCE_LINES[path] = path.read_text(encoding="utf-8").splitlines()
    start = getattr(node, "lineno", 0) - 1
    end = getattr(node, "end_lineno", None) or (start + 1)
    return "\n".join(lines[start:end])


_SRC = _REPO / "src" / "anvilate"

_PARSED: dict[Path, ast.Module] = {}


def parsed_source(path: Path) -> ast.Module:
    """``path`` parsed once for the whole session.

    Eighteen sweeps in this suite walk every module under ``src/anvilate``, and each one
    parsed all 320 of them from scratch — about 2.5 s a sweep, some 45 s of a 277 s run, for
    a tree that does not change while the suite is running. Parsing dominates those sweeps:
    one full ``ast.walk`` over the same 320 modules is 0.6 s.

    **The tree is shared, so a caller must not mutate it.** Every sweep in this suite reads;
    one that needs to rewrite a tree should parse its own copy and say why.
    """
    tree = _PARSED.get(path)
    if tree is None:
        tree = _PARSED[path] = ast.parse(path.read_text(encoding="utf-8"))
    return tree


def library_sources() -> list[tuple[Path, ast.Module]]:
    """Every module under ``src/anvilate``, in path order, parsed once for the session."""
    return [(path, parsed_source(path)) for path in sorted(_SRC.rglob("*.py"))]


# Surviving library-built entries, by id. Kept as strong references for the whole run so no
# id is reused, and superseded when the library copies an entry to attach its citation or
# its derivation — the pre-copy value is a half-built entry, not a check that shipped.
_library_entries: dict[int, object] = {}


def _built_by_the_library() -> bool:
    """Whether the call being made now comes from a check inside ``src/anvilate``."""
    frame = inspect.currentframe()
    while frame is not None:
        path = Path(frame.f_code.co_filename)
        if path.name not in _ENTRY_MACHINERY:
            try:
                path.relative_to(_SRC)
            except ValueError:
                pass
            else:
                return True
        frame = frame.f_back
    return False


# ---------------------------------------------------------------------------
# Which discipline screen each module declares, and which of them the suite runs.
#
# A module manifest names the screens its pack exports. A screen nothing exercises is a
# check that ships and has never produced a verdict — the shape `add-physical-domain-modules`
# asks for an exercise floor about. Recorded by wrapping each pack's screens once, at
# configure time, so the record is what the suite CALLED rather than what it imported.

_screens_run: set[str] = set()

#: Which standards bodies each pack's screens actually cited, `pack -> {body}`. Attributed
#: to the INNERMOST pack frame — the screen that wrote the citation — where the exercise
#: record above takes every frame, because a member screen's clause belongs to the member's
#: pack and not to whatever composed it.
_screen_standards: dict[str, set[str]] = {}

#: Every (innermost pack screen, entry name) the suite built, for the limit-state gate: which
#: registered limit state each module check evaluates, read off what the screens emitted.
_screen_checks: set[tuple[str, str]] = set()

#: Where a pack's screens live, for the stack walk below.
_PACKS_DIR = _SRC / "packs"


#: Library call sites (`file:function`) that built a NOT_EVALUATED entry with no reason.
_reasonless_calls: set[str] = set()
#: And the ones that gave a reason — the population the gate measured, floored below.
_reasoned_calls: set[str] = set()


def _install_the_reasonless_collector() -> None:
    """Record every library caller of `from_safety_factor(computed=None)` that gave no reason.

    Wrapped on the class, which is how every caller reaches it. Only frames in the library
    count: a test or an example building a bare gap is exercising the default, not shipping it.
    """
    from anvilate.scorecard import ScorecardEntry

    original = ScorecardEntry.from_safety_factor.__func__

    def recording(cls, name, *, computed, unavailable=None, **kwargs):
        if computed is None:
            caller = inspect.currentframe().f_back
            path = Path(caller.f_code.co_filename)
            if _SRC in path.parents:
                where = f"{path.relative_to(_SRC)}:{caller.f_code.co_name}"
                if unavailable is None:
                    _reasonless_calls.add(f"{where} ({name})")
                else:
                    _reasoned_calls.add(where)
        return original(cls, name, computed=computed, unavailable=unavailable, **kwargs)

    ScorecardEntry.from_safety_factor = classmethod(recording)


def _install_the_screen_collector() -> None:
    """Record the screen that built each entry, off the stack that built it.

    Not by wrapping the functions: a test that writes `from anvilate.packs.structural import
    screen_base_plate` binds the original at import time, so a wrapper installed on the
    module records nothing for it and the gate reports a screen nobody ran. The stack is the
    one place that cannot be bypassed — the frame is there however the caller reached it.
    """
    from anvilate.scorecard import ScorecardEntry

    original_init = ScorecardEntry.__init__
    original_copy = ScorecardEntry.model_copy

    def _record(entry) -> None:
        """Attribute this entry to the pack screens on the stack that built it."""
        from anvilate.standards.effectivity import names_a_standard

        body = names_a_standard(entry.reference or "")
        innermost = True
        frame = inspect.currentframe()
        while frame is not None:
            path = Path(frame.f_code.co_filename)
            if path.parent == _PACKS_DIR and frame.f_code.co_name.startswith("screen_"):
                if body is not None and innermost:
                    _screen_standards.setdefault(path.stem, set()).add(body)
                if innermost:
                    _screen_checks.add((f"{path.stem}.{frame.f_code.co_name}", entry.name))
                innermost = False
                # EVERY screen frame on the stack, not the nearest one. `screen_structure`
                # dispatches each member back through the element registry, so the entries
                # are built inside the member's screen and it has no entry of its own — a
                # detector that stopped at the innermost frame reported the one screen that
                # composes the others as the one screen nobody runs.
                _screens_run.add(f"{path.stem}.{frame.f_code.co_name}")
            frame = frame.f_back

    def recording_init(self, **data):
        original_init(self, **data)
        _record(self)

    def recording_copy(self, **kwargs):
        # The copy too, and this is where the citations are: a pack builds an entry through
        # `from_safety_factor` — which knows no clause — and attaches `reference` with a
        # `model_copy`. Reading only `__init__` saw one standard in the whole library.
        copied = original_copy(self, **kwargs)
        _record(copied)
        return copied

    ScorecardEntry.__init__ = recording_init
    ScorecardEntry.model_copy = recording_copy


def _standards_drift() -> list[str]:
    """Where a module's declared standards and the ones its entries cite disagree.

    Both directions. A body a screen cites and the manifest omits is a dependency nobody
    can pin an edition to; a body a manifest declares and no entry cites is a claim about
    the module that its own output does not support — the shape a hand-written list drifts
    into, and the one this gate was written after finding (`industrial` declared AISC
    because its docstring says "AISC-flavored").

    Read off what the suite ran, so it reports the subset it reached and nothing more.
    """
    from anvilate.modules import MODULE_MANIFESTS

    drift = []
    for manifest in MODULE_MANIFESTS.manifests:
        cited = _screen_standards.get(manifest.id, set())
        declared = set(manifest.standards)
        undeclared = sorted(cited - declared)
        uncited = sorted(declared - cited)
        if undeclared:
            drift.append(f"{manifest.id} cites {undeclared} and declares {sorted(declared)}")
        if uncited:
            drift.append(f"{manifest.id} declares {uncited} and no entry of its own cites them")
    return drift


def _observed_standard_citations() -> int:
    """How many (module, body) pairs the run saw — the population the gate measured."""
    return sum(len(bodies) for bodies in _screen_standards.values())


def _unregistered_checks() -> list[str]:
    """Every module check this run built that no registered limit state names."""
    from anvilate.limit_states import DEFAULT_LIMIT_STATES

    return sorted(
        f"{screen}: {name}"
        for screen, name in _screen_checks
        if DEFAULT_LIMIT_STATES.identify(screen, name) is None
    )


def _unemitted_bindings() -> list[str]:
    """Every registered (screen, check) no entry of this run was identified as."""
    from anvilate.limit_states import DEFAULT_LIMIT_STATES

    emitted = set()
    for screen, name in _screen_checks:
        match = DEFAULT_LIMIT_STATES._match(screen, name)
        if match is not None:
            emitted.add(str(match[1]))
    return sorted(
        str(binding)
        for state in DEFAULT_LIMIT_STATES
        for binding in state.evaluated_by
        if str(binding) not in emitted
    )


def _unexercised_screens() -> list[str]:
    """Every declared screen this run never called, as `module.screen_name`."""
    from anvilate.modules import MODULE_MANIFESTS

    declared = {
        f"{manifest.id}.{screen}"
        for manifest in MODULE_MANIFESTS.manifests
        for screen in manifest.screens
    }
    return sorted(declared - _screens_run)


def _declared_screen_count() -> int:
    from anvilate.modules import MODULE_MANIFESTS

    return sum(len(manifest.screens) for manifest in MODULE_MANIFESTS.manifests)


# ---------------------------------------------------------------------------
# Renderings, over every `__str__` this package defines.
#
# An audit once read the `__str__` bodies of this library and found four that dropped the
# field distinguishing two objects from each other. It was an audit and not a gate, so
# renderings have gone on being added that nothing ever calls: `BTH1Allowables` carried five
# allowable stresses, printed three, and called one of the two the standard names "F_t"
# just "F_t" — a reader was shown an unlabelled value and could not tell which, while the
# net-section allowable a lug's net-tension check is judged against was printed nowhere.
#
# So the audit is a ratchet now. Every class in `src/anvilate` that defines its own
# `__str__` has to be rendered at least once by the suite, or be recorded in
# `docs/api/unrendered-strings.txt` — and the list can only shrink, in the same shape as
# the editionless-citation debt beside it.
#
# What it does NOT catch is a *branch* of a rendering nobody takes; `weld_affected_governs`
# has never been True in any run. Class-level is where the four defects were.
# ---------------------------------------------------------------------------

_UNRENDERED = _REPO / "docs" / "api" / "unrendered-strings.txt"
_rendered_strings: set[str] = set()
_declared_strings: set[str] = set()


def _install_the_rendering_collector() -> None:
    """Wrap every `__str__` this package defines so a run records which were called."""
    import importlib
    import pkgutil

    import anvilate

    for module in pkgutil.walk_packages(anvilate.__path__, "anvilate."):
        try:
            importlib.import_module(module.name)
        except Exception:  # noqa: BLE001 - an optional dependency is not a gate failure
            continue

    for name, module in list(sys.modules.items()):
        if not name.startswith("anvilate"):
            continue
        for obj in list(vars(module).values()):
            # `"__str__" in vars(obj)` and not `hasattr`: every class has one by
            # inheritance, and the question is which classes *wrote* one.
            if not isinstance(obj, type) or "__str__" not in vars(obj):
                continue
            if not getattr(obj, "__module__", "").startswith("anvilate"):
                continue
            label = f"{obj.__module__}.{obj.__qualname__}"
            if label in _declared_strings:
                continue
            original = vars(obj)["__str__"]

            def wrapper(self, _original=original, _label=label):
                _rendered_strings.add(_label)
                return _original(self)

            try:
                obj.__str__ = wrapper
            except (AttributeError, TypeError):
                continue
            _declared_strings.add(label)


def _rendering_debt_failure(declared: set[str], rendered: set[str], listed: set[str]) -> str | None:
    """The rule itself, as a function of three sets, so it can be made to fire.

    The session rule that calls this lives below the filtered-run guard — it reads an
    *absence*, so it is only meaningful over a whole run — which means a meta-test cannot
    reach it with a subset in a subprocess. Written here it is three set comparisons and a
    floor, and each of the four can be shown to fire on its own.
    """
    never = sorted(declared - rendered - listed)
    if never:
        return (
            "these classes define their own `__str__` and nothing in the suite ever called "
            "it. A rendering nobody has read is one that can drop the field distinguishing "
            "two objects and stay green — four of them did. Render each in a test, or add "
            "it to docs/api/unrendered-strings.txt with the reason:\n  " + "\n  ".join(never)
        )
    struck = sorted(listed & rendered)
    if struck:
        return (
            "these are recorded as unrendered and are now rendered. Strike them from "
            "docs/api/unrendered-strings.txt so the list can only shrink:\n  " + "\n  ".join(struck)
        )
    stale = sorted(listed - declared)
    if stale:
        return (
            "these are on the list and no longer define a `__str__` of their own — renamed, "
            "removed, or the rendering was deleted. Strike them from "
            "docs/api/unrendered-strings.txt:\n  " + "\n  ".join(stale)
        )
    if len(declared) < 100:
        return (
            f"only {len(declared)} `__str__` definitions were wrapped, so this gate is "
            "looking at an all but empty set"
        )
    return None


def _unrendered_manifest() -> set[str]:
    return {
        line.strip()
        for line in _UNRENDERED.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def _install_the_coverage_collector() -> None:
    from anvilate.scorecard import ScorecardEntry

    original_init = ScorecardEntry.__init__
    original_copy = ScorecardEntry.model_copy

    def recording_init(self, **data):
        original_init(self, **data)
        # A third-party module's entry is built here from the module's JSON, but its check
        # is the module's: no gate on this library's derivations or citations applies to it.
        if _built_by_the_library() and self.origin is None:
            _library_entries[id(self)] = self

    def recording_copy(self, **kwargs):
        copied = original_copy(self, **kwargs)
        if _built_by_the_library():
            _library_entries.pop(id(self), None)
            if copied.origin is None:
                _library_entries[id(copied)] = copied
        return copied

    ScorecardEntry.__init__ = recording_init
    ScorecardEntry.model_copy = recording_copy


def _counts_as_worked(entry) -> bool:
    """Whether ``entry`` carries a derivation the report will actually render as worked.

    The same condition :meth:`anvilate.report.ReportSection.is_worked` applies, and it has
    to be the same one: a derivation whose formula names a symbol it never declares renders
    with a bare symbol where a number belongs, so the document falls back to the inputs
    table. Counting it here would report a coverage the document does not deliver.
    """
    derivation = getattr(entry, "derivation", None)
    return derivation is not None and not derivation.unresolved_symbols()


def _observed_coverage() -> dict[str, tuple[int, int, int, int]]:
    """Per cited clause: how many entries are worked, how many ANSWERED, how many were
    evaluated, and how many carry a computed safety factor.

    An entry is *answered* when it carries a worked derivation **or** declares, on itself,
    why it has none. The two are the same fact to a reviewer — the check has said what its
    arithmetic is, including when there is not any — and separating them is what made a
    clause cited by one computing check and one exempt check impossible to work off.
    """
    from anvilate.scorecard import CheckStatus

    coverage: dict[str, list[int]] = {}
    for entry in _library_entries.values():
        if not entry.reference:
            continue
        # A check that could not run has no result, so it has no worked calculation to
        # render and asking it for one is asking it to invent the number it just refused
        # to produce. NOT_EVALUATED entries are outside the denominator; a clause that
        # only ever refuses leaves the census altogether.
        if entry.status is CheckStatus.NOT_EVALUATED:
            continue
        counts = coverage.setdefault(str(entry.reference), [0, 0, 0, 0])
        counts[2] += 1
        if _counts_as_worked(entry) or getattr(entry, "underived", None) is not None:
            counts[1] += 1
        # WORKED, not merely present. A derivation whose formula names a symbol it never
        # declares renders with a bare symbol where a number belongs, so `Report` refuses
        # to show it as worked and falls back to the inputs table. Counting it as covered
        # here would report a coverage the document does not deliver — the hidden gap
        # `Derivation.unresolved_symbols` exists to prevent, arrived at from the other side.
        if _counts_as_worked(entry):
            counts[0] += 1
        if entry.safety_factor is not None:
            counts[3] += 1
    return {clause: tuple(counts) for clause, counts in coverage.items()}


def _read_registry() -> dict[str, tuple[str, str]]:
    """The registry as ``clause -> (section, reason)``."""
    registry: dict[str, tuple[str, str]] = {}
    section = ""
    for line in _REGISTRY.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if text.startswith("[") and text.endswith("]"):
            section = text[1:-1]
            continue
        clause, separator, reason = text.partition(" :: ")
        registry[clause] = (section, reason if separator else "")
    return registry


def _coverage_failures(
    coverage: dict[str, tuple[int, int, int, int]],
    registry: dict[str, tuple[str, str]],
) -> list[str]:
    """Everything the ratchet can conclude from the clauses this run actually observed.

    Every rule here fires on positive evidence — an underived entry that exists, a
    derivation that exists, a safety factor that exists — so it is correct on a filtered
    run too: a subset of the suite observes a subset of the clauses and never a clause
    that is not there.

    The two rules that read an ABSENCE need the whole suite and live below: a debt with no
    underived entry left, and a registered clause nothing produced at all. On a filtered
    run both are indistinguishable from a test that simply did not run — `pytest
    tests/test_contract.py` alone reaches the derived half of the plate checks and none of
    the rest, and reported the plate clause as paid off.
    """
    failures: list[str] = []
    for clause in sorted(coverage):
        _derived, answered, total, _safety_factors = coverage[clause]
        if answered < total and clause not in registry:
            failures.append(
                f"{clause}: {total - answered} of {total} entries neither carry a "
                f"derivation nor declare why they have none, and the clause is not in "
                f"docs/api/underived-checks.txt. Attach a Derivation to the check — a new "
                f"check ships with one — or, if it has no formula, an Underived"
            )
    return failures


def _paid_off_debts(
    coverage: dict[str, tuple[int, int, int, int]],
    registry: dict[str, tuple[str, str]],
) -> list[str]:
    """Registered clauses whose every evaluated entry has now ANSWERED — full runs only.

    Answered, not derived: the three debts this rule could never clear were clauses whose
    computing entries were fully worked and whose one non-computing entry had nothing to
    render. Paying off the derivable half of such a clause moved the ratio by nothing,
    which is a meter that stops while the work happens.

    It reads an ABSENCE — no unanswered entry left — so a filtered run cannot act on it: a
    selection that happens to reach only a clause's answering entries would report a line
    as strikeable when it is not.
    """
    return sorted(
        clause
        for clause, (_, answered, total, _sf) in coverage.items()
        if clause in registry and answered == total
    )


def _stale_registry_lines(
    coverage: dict[str, tuple[int, int, int, int]],
    registry: dict[str, tuple[str, str]],
) -> list[str]:
    """Registered clauses no check produced at all — only meaningful on a full run."""
    return sorted(set(registry) - set(coverage))


def _derivation_coverage_ratio(
    coverage: dict[str, tuple[int, int, int, int]],
) -> tuple[int, int, int]:
    """Clauses fully worked, clauses fully answered, and clauses cited.

    Both numerators are reported because they measure different things. *Worked* is how
    much of the library renders a substitutable formula. *Answered* is how much of it has
    said anything at all about its arithmetic, and it is the one that reaches 100% — a
    lifter's Class 0 exemption will never acquire a formula, and a clause carrying one is
    finished, not short.
    """
    return (
        sum(1 for derived, _, total, _sf in coverage.values() if derived == total),
        sum(1 for _, answered, total, _sf in coverage.values() if answered == total),
        len(coverage),
    )


# ---------------------------------------------------------------------------
# The unit-fidelity sweep.
#
# `calculation-report`'s "Unit-system fidelity in derivations" says nothing in a document
# may carry a unit from a system the document did not declare. Two fixes made that true —
# a display preference no longer overrides a declared system, and a comparison verdict is
# restated by the report rather than baked by the screen — and both were found by rendering
# a report and reading it, which is not a thing CI does.
#
# So it is swept here, over every entry the suite actually built, in the same way the
# derivation ratchet is: a listed corpus checks the packs somebody remembered.
# ---------------------------------------------------------------------------

# Matched on a WORD boundary, not as a substring. The first version looked for " in" and
# found it in "/ inf" — a Miner sum whose allowable life is infinite below the cutoff — and
# reported two fatigue derivations as mixing unit systems. A gate's own false positive is
# indistinguishable from the defect it hunts until somebody reads the line.
_SI_ONLY = ("mm", "MPa", "GPa", "kPa", "kN·m", "N·mm")
_US_ONLY = ("in", "ft", "kip", "ksi", "psi")


def _mixed_unit_lines() -> list[str]:
    """Every rendered line that carries a unit belonging to the other system."""
    from anvilate.units import UnitSystem

    offenders: list[str] = []
    seen: set[tuple[str, str]] = set()
    for entry in _library_entries.values():
        renderings = []
        if entry.comparison is not None:
            renderings.append(("verdict", entry.comparison.sentence))
        if entry.derivation is not None:
            renderings.append(("derivation", entry.derivation.substituted))
        for what, render_line in renderings:
            for system, forbidden in ((UnitSystem.US, _SI_ONLY), (UnitSystem.SI, _US_ONLY)):
                line = render_line(system=system)
                stray = sorted(
                    {unit for unit in forbidden if re.search(rf"(?<![\w·]){unit}\b", line)}
                )
                if not stray:
                    continue
                key = (system.value, line)
                if key in seen:
                    continue
                seen.add(key)
                offenders.append(
                    f"{entry.name} {what} under {system.value} carries {stray}: {line}"
                )
    return sorted(offenders)


# ---------------------------------------------------------------------------
# The effectivity ratchet, moved here from tests/test_contract.py.
#
# It held the same property it holds now — a reference naming a standards body must name
# an edition or be listed — over a much smaller set: the structural pack's entries plus
# whatever the render-truth sample happened to reach. Every other pack's citations were
# outside it, and the debt read as six references when the library actually builds
# twenty-two. It now reads the same collector the derivation ratchet does, so it cannot
# again be narrower than the library it is auditing.
# ---------------------------------------------------------------------------

_EDITIONLESS = _REPO / "docs" / "api" / "editionless-citations.txt"


def _observed_citations() -> set[str]:
    """Every citation string the library put on an entry or into a derivation.

    These are the references the evidence bundle carries — the ones a reviewer reads —
    rather than the prose in a docstring. Effectivity is a claim about the bundle, so this
    is the surface that has to carry an edition.
    """
    citations: set[str] = set()
    for entry in _library_entries.values():
        if entry.reference:
            citations.add(str(entry.reference))
        if entry.derivation is not None and entry.derivation.citation:
            citations.add(str(entry.derivation.citation))
    return citations


# ---------------------------------------------------------------------------
# Assurance language, over every entry the suite builds.
#
# `test_no_pack_ever_says_certified_about_a_user_s_design` calls itself "the library-wide
# half" and swept the structural pack plus a hand-reached derivation sample — the same
# narrowness the effectivity ratchet carried until it moved here. The risk it names is not
# confined to one pack: every detail line, verdict sentence and derivation the library
# builds is a statement about the user's design, and any one of them can be pasted into an
# email and read as assurance. So it runs off the same collector.
#
# Docstrings stay out of scope, for the reason the review suite gives: prose about the
# policy has to be able to name the thing it prohibits.
# ---------------------------------------------------------------------------


def _assurance_language_lines() -> tuple[list[str], int]:
    """Offending renderings, and how many texts were swept to find them.

    The count comes back because this rule fires on POSITIVE evidence: it reports the
    lines that say a forbidden thing, so a sweep over nothing finds nothing and passes.
    The caller holds it to a floor for the same reason the effectivity ratchet holds
    ``names_a_standard`` to one — a renderer that started returning blank would empty this
    gate and it would go green for ever.
    """
    from anvilate.review import PROHIBITED_ASSURANCE_LANGUAGE

    swept = 0
    offenders: list[str] = []
    seen: set[tuple[str, str]] = set()
    for entry in _library_entries.values():
        texts: list[tuple[str, str]] = [("name", entry.name), ("detail", entry.detail)]
        if entry.reference:
            texts.append(("reference", str(entry.reference)))
        if entry.comparison is not None:
            texts.append(("verdict", entry.comparison.sentence()))
        if entry.derivation is not None:
            texts.append(("derivation", entry.derivation.substituted()))
            if entry.derivation.citation:
                texts.append(("derivation citation", str(entry.derivation.citation)))
        for what, text in texts:
            if not text.strip():
                continue
            swept += 1
            lowered = text.lower()
            for phrase in sorted(PROHIBITED_ASSURANCE_LANGUAGE):
                if phrase not in lowered:
                    continue
                key = (phrase, text)
                if key in seen:
                    continue
                seen.add(key)
                offenders.append(f"{entry.name} {what} says {phrase!r}: {text}")
    return sorted(offenders), swept


# ---------------------------------------------------------------------------
# The symbol glossary, over every derivation the suite builds.
#
# `calculation-report` requires that a derivation "carry the check's citation … and a glossary
# line for **every symbol used**". `Derivation.unresolved_symbols` is the library's own
# scanner for that, and its docstring says what happens when it is non-empty: "the report
# refuses to render such a derivation as worked". So an unglossed symbol does not fail — the
# worked calculation quietly degrades to a table of inputs and outputs, which is the
# derivation-shaped version of a check that reports without saying it could not run.
#
# One hand-built derivation was gated for a universal requirement. This is the corpus.
# ---------------------------------------------------------------------------


def _derivations_with_an_unglossed_symbol() -> tuple[list[str], int]:
    """Offending derivations, and how many carried a formula to check."""
    offenders: list[str] = []
    checked = 0
    for entry in _library_entries.values():
        derivation = entry.derivation
        if derivation is None or not derivation.symbolic:
            continue
        checked += 1
        missing = derivation.unresolved_symbols()
        if missing:
            offenders.append(
                f"{entry.name}: {derivation.symbolic} leaves {list(missing)} unglossed"
            )
    return sorted(set(offenders)), checked


def _editionless_manifest() -> set[str]:
    return {
        line.strip()
        for line in _EDITIONLESS.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def _designations_at_or_past_the_bound(citations: set[str]) -> set[str]:
    """Citations whose designation is within a factor of two of the parser's length bound.

    Reported at *half* the bound rather than at it, because a rule that fires only once the
    bound is already exceeded fires after the first real standard has been silently
    mis-parsed. The longest designation the library emits today is "Aluminum Design Manual"
    at 22 characters against a bound of 62.
    """
    from anvilate.standards.effectivity import _CITATION, _LONGEST_DESIGNATION

    found = set()
    for text in citations:
        match = _CITATION.search(text)
        if match is not None and len(match.group("standard")) * 2 >= _LONGEST_DESIGNATION:
            found.add(f"{text!r} — designation {len(match.group('standard'))} characters")
    return found


def _editionless_citations(citations: set[str]) -> set[str]:
    """Those naming a normative standards body and no edition."""
    from anvilate.standards.effectivity import names_a_standard, parse_citation

    return {
        text
        for text in citations
        if names_a_standard(text) is not None and parse_citation(text) is None
    }


# ---------------------------------------------------------------------------
# The render-truth sweep, session-wide.
#
# `tests/test_contract.py` already evaluates each substituted derivation line and compares
# it with the number printed under it — over a HAND-WRITTEN sample of cards. That is the
# right thing for an author writing one screen, and it is narrower than the library by
# however much the list has fallen behind: 107 lines against the 1,900-odd the suite
# actually builds. Everything below was invisible to it and none of it was hypothetical.
#
#   * `9·√3` in the three-point-bending deflection. pint DROPPED the radical over a bare
#     number and used the 3, so every deflection line in this library evaluated 1.73x low.
#   * `min(1, a·S_u^b)`, where pint reads `min` as a MINUTE and the line comes back in
#     [time].
#   * §H1.1's interaction and the BTH-1 and NDS margins declared a SIGNED demand while
#     their code divides by its magnitude, so a hogging member's line read
#     `8/9 · -17.70 kip·in/46.10 kip·in` beside a printed 0.840 and works out to 0.158.
#   * Four checks that were NOT EVALUATED carried a derivation anyway, printing a result
#     of 0.0 over a line reading `n = F / 0`.
#
# So it runs off the same collector the derivation-coverage and effectivity ratchets read,
# and cannot be narrower than the library it audits. It costs about 2.3 s at session end
# for the ~3,900 readings a full run produces, measured — a sweep this wide is worth
# knowing the price of. The typesetting sweep beside it costs 0.35 s for 8,000-odd lines.


def _render_truth_findings() -> tuple[int, list[str], list[str], list[str]]:
    """Every distinct substituted line the suite built, read and compared."""
    from anvilate.units import UnitSystem
    from render_truth import _rounding_slack, disagrees, read_line

    seen: set[str] = set()
    unreadable: list[str] = []
    disagreeing: list[str] = []
    # The self-attack on the tolerance itself. It is computed from the line's own printed
    # figures, and a model that starts over-counting buys the gate away without failing
    # anything — the first draft of it read a load combination's own factors as rounded
    # measurements and handed that line 37% of slack. Across 1,976 lines the widest earned
    # today is 1.5%, so anything past 3% is either that mistake coming back or a report
    # printing too few figures for a reader to check the line at all.
    slack: list[str] = []
    checked = 0
    for entry in _library_entries.values():
        derivation = getattr(entry, "derivation", None)
        if derivation is None:
            continue
        for system in (UnitSystem.SI, UnitSystem.US):
            reading = read_line(derivation, system)
            if reading is None or reading.substituted in seen:
                continue
            seen.add(reading.substituted)
            if reading.problem is not None:
                unreadable.append(f"{entry.name}: {reading.substituted} — {reading.problem}")
            elif disagrees(reading):
                disagreeing.append(
                    f"{entry.name}: {reading.substituted} -> printed {reading.expected}, "
                    f"line evaluates to {reading.value:.6g}"
                )
            else:
                checked += 1
                earned = _rounding_slack(reading.substituted)
                if earned > 0.03:
                    slack.append(
                        f"{entry.name}: {reading.substituted} — its printed figures leave "
                        f"{earned * 100:.1f}% of doubt"
                    )
    return checked, unreadable, disagreeing, slack


def _report_render_truth(session, *, full_run: bool) -> None:
    """Fail the run when a substituted line and the number under it do not agree.

    Split by what the evidence is, the way the ratchets above are. A line that disagrees
    with its own printed result is POSITIVE evidence about the lines this run reached, so it
    fails on any selection — running `pytest tests/test_analysis.py` while writing a
    derivation is the moment the answer is most useful. The FLOOR is a claim about what the
    sweep failed to reach, and only a full run can make it.
    """
    checked, unreadable, disagreeing, slack = _render_truth_findings()
    # A collector that stops collecting, or an evaluator that starts refusing everything,
    # would otherwise report a clean sweep of nothing — the failure every other census in
    # this repository guards.
    if full_run:
        if checked < 1500:
            print(
                f"\nRENDER TRUTH: only {checked} substituted lines were checkable; the "
                f"suite builds far more, and a sweep that stops finding its subject passes"
            )
            session.exitstatus = 1
        return
    if unreadable:
        print(
            "\nRENDER TRUTH: substituted lines the checker could not evaluate. A gate that "
            "skips what it cannot read reports coverage it does not have:\n  "
            + "\n  ".join(sorted(set(unreadable)))
        )
        session.exitstatus = 1
    if disagreeing:
        print(
            "\nRENDER TRUTH: substituted lines that do not evaluate to the result printed "
            "under them:\n  " + "\n  ".join(sorted(set(disagreeing)))
        )
        session.exitstatus = 1
    if slack:
        print(
            "\nRENDER TRUTH: these lines buy more tolerance from their own printed figures "
            "than any line in this library has earned. Either the tolerance model has "
            "started counting exact coefficients as rounded measurements, or the report is "
            "printing too few figures for a reviewer to check the line:\n  "
            + "\n  ".join(sorted(set(slack)))
        )
        session.exitstatus = 1


# ---------------------------------------------------------------------------
# The typesetting sweep, session-wide, for the same reason the render-truth one is.
#
# `test_every_declared_derivation_typesets` in test_contract.py holds the MathML renderer
# against the hand-written card sample. A formula the renderer declines falls back to plain
# text — honest, but it is a submittal document losing the stacked fractions and exponents
# that make it readable — and the sample could not see 2,500 of the lines the suite builds.
# Sixteen of them were being declined, in three families, each one a formula whose exponent
# or operator is the whole point:
#
#   * `(P_crd/P_y)^0.6` and `F_c^(1/3)·F_e^(2/3)` — a CARET exponent. The grammar took `**`
#     and the superscript digits and not the spelling the DSM and aluminium checks use.
#   * `min(1, 4.51·655^-0.265)` — the Marin surface factor. `min` is a word operator the
#     derivation module declares, and to this grammar it was three italic letters.
#
# Both are in the grammar now, and this is the gate that would have said so.


_NUMBER_TOKEN = re.compile(r"<mn>([^<]*)</mn>")


def _typesetting_findings() -> tuple[int, list[str], list[str]]:
    """Every distinct derivation line the suite built, put to the MathML renderer."""
    from xml.etree import ElementTree as ET

    from anvilate.report.mathml import formula_to_mathml

    seen: set[str] = set()
    declined: list[str] = []
    mangled: list[str] = []
    typeset = 0
    for entry in _library_entries.values():
        derivation = getattr(entry, "derivation", None)
        if derivation is None:
            continue
        for line in derivation.lines():
            if line in seen:
                continue
            seen.add(line)
            math = formula_to_mathml(line)
            if math is None:
                declined.append(f"{entry.name}: {line}")
                continue
            # Valid XML, or the report is not a document a browser can open.
            ET.fromstring(math)
            # A number token carrying a letter is the tokenizer having split a number in the
            # wrong place, and **the round trip cannot see it**: the wrong tree writes back
            # out as exactly the string it came from. `1.74e+09` used to become the number
            # `1.74e` plus the number `09`, so a bearing's rating-life line typeset as
            # "divided by 1.74e, plus 09" — a formula in a submittal document saying
            # something the check did not. It took a person rendering the page to find it,
            # which is the argument for this being a gate.
            lettered = [
                number
                for number in _NUMBER_TOKEN.findall(math)
                if any(char.isalpha() for char in number)
            ]
            if lettered:
                mangled.append(f"{entry.name}: {line} — typeset with {lettered} as numbers")
                continue
            typeset += 1
    return typeset, declined, mangled


def _report_typesetting(session, *, full_run: bool) -> None:
    """Fail the run when a derivation the library builds will not typeset.

    Split the same way the render-truth sweep is: a declined line is positive evidence about
    what this run reached and fails on any selection; the floor is a claim about reach and
    needs a full run.
    """
    typeset, declined, mangled = _typesetting_findings()
    if full_run:
        if typeset < 2000:
            print(
                f"\nTYPESETTING: only {typeset} derivation lines were rendered; the suite "
                f"builds far more, and a sweep that stops finding its subject passes"
            )
            session.exitstatus = 1
        return
    if mangled:
        print(
            "\nTYPESETTING: these lines typeset with a number token carrying a letter, "
            "which is the tokenizer splitting a number in the wrong place — and the "
            "renderer's round trip cannot see it, because the wrong tree writes back out as "
            "the string it came from:\n  " + "\n  ".join(sorted(set(mangled)))
        )
        session.exitstatus = 1
    if declined:
        print(
            "\nTYPESETTING: derivations the MathML renderer declined, so a submittal "
            "document shows them as a line of plain text. Widen the grammar in "
            "src/anvilate/report/mathml.py, or reword the formula:\n  "
            + "\n  ".join(sorted(set(declined)))
        )
        session.exitstatus = 1


# ---------------------------------------------------------------------------
# The repair-hint sweep.
#
# `docs/api/repair-levers.txt` and its gates in test_contract.py hold WHICH parameter each
# screen names. What nothing held is whether the hint a caller actually receives is one they
# can act on, and the first run of this found a corrective value labelled `teeth` — a unit
# string the library's own registry cannot parse, so a consumer converting the value raises
# on a number that is otherwise correct. A count is dimensionless and says so with no unit
# at all, which is what the luminaire count and the isolator frequency ratio already do.
#
# The other three rules held on their first run and are here because they are the ones a
# reader of a card relies on: a hint rides a FAIL and nothing else, its value is a finite
# number, and it says where it came from.


def _repair_hint_findings() -> tuple[int, list[str]]:
    """Every distinct repair hint the suite built, checked for usability."""
    from math import isfinite

    from anvilate.scorecard import CheckStatus
    from anvilate.units.registry import UREG

    seen: set[tuple] = set()
    findings: list[str] = []
    hints = 0
    for entry in _library_entries.values():
        hint = getattr(entry, "repair_hint", None)
        if hint is None:
            continue
        key = (entry.name, hint.parameter, hint.corrective_value, hint.unit)
        if key in seen:
            continue
        seen.add(key)
        hints += 1
        where = f"{entry.name} -> {hint.parameter}"
        if entry.status is not CheckStatus.FAIL:
            findings.append(f"{where}: a hint on a {entry.status.value} check")
        if not hint.provenance:
            findings.append(f"{where}: no provenance, so a reader cannot check the value")
        if hint.corrective_value is not None and not isfinite(hint.corrective_value):
            findings.append(f"{where}: corrective value is {hint.corrective_value}")
        if hint.unit is not None:
            try:
                UREG.Unit(hint.unit)
            except Exception as exc:  # noqa: BLE001 - any refusal is the finding
                findings.append(
                    f"{where}: the corrective value is labelled {hint.unit!r}, which this "
                    f"library cannot parse as a unit ({exc}). A dimensionless value — a "
                    f"count, a ratio — carries no unit rather than a word"
                )
    return hints, findings


def _report_repair_hints(session, *, full_run: bool) -> None:
    """Fail the run when a repair hint is not one a caller can act on."""
    hints, findings = _repair_hint_findings()
    if full_run:
        if hints < 150:
            print(
                f"\nREPAIR HINTS: only {hints} distinct hints were swept; the library "
                f"offers far more, and a sweep that stops finding its subject passes"
            )
            session.exitstatus = 1
        return
    if findings:
        print(
            "\nREPAIR HINTS: these are not hints a caller can act on:\n  "
            + "\n  ".join(sorted(set(findings)))
        )
        session.exitstatus = 1


# ---------------------------------------------------------------------------
# The machine-spelling sweep.
#
# `units.unit_label` exists because a repair hint printed `4000 mm**2` — a unit the way the
# machine writes it — in a document a reviewer signs. A `StrEnum`'s value is the same kind
# of thing: `simply_supported`, `quasi_static`, `as_forged` are identifiers, and
# interpolating one into a sentence puts a snake_case token on the page. Sixteen rendered
# descriptions read "peak bending moment, fixed_fixed beam under point load".
#
# The gate RESOLVES rather than matching a spelling: it collects every enum value the
# package actually declares and looks for those, so a snake_case token that is a field name
# the CLI is quoting back ("element_params do not build a BasePlate") is not a finding, and
# a new enum is covered the day it ships. `units.spoken` is the fix at the interpolation.


_WORD_SHAPED = re.compile(r"[a-z][a-z0-9]+(?:_[a-z][a-z0-9]+)+")


def _declared_enum_values() -> set[str]:
    """Every multi-word value declared by an enum anywhere in the package."""
    import enum
    import importlib
    import pkgutil

    import anvilate

    values: set[str] = set()
    for info in pkgutil.walk_packages(anvilate.__path__, "anvilate."):
        try:
            module = importlib.import_module(info.name)
        except Exception:  # noqa: BLE001 - an optional dependency is not this gate's subject
            continue
        for member in vars(module).values():
            if isinstance(member, type) and issubclass(member, enum.Enum):
                for item in member:
                    # WORD-shaped values only. An enum whose value is a SYMBOL — the
                    # aluminium strengths are `F_c`, `F_cy` — is the way an engineer writes
                    # that symbol, and is house style everywhere else in these documents.
                    # What this gate is about is an identifier standing where English does.
                    if isinstance(item.value, str) and _WORD_SHAPED.fullmatch(item.value):
                        values.add(item.value)
    return values


def _machine_spelling_findings() -> tuple[int, list[str]]:
    """Every rendered text the suite built, checked for an enum's own spelling."""
    declared = _declared_enum_values()
    seen: set[tuple[str, str]] = set()
    findings: list[str] = []
    swept = 0
    for entry in _library_entries.values():
        texts = [("detail", entry.name, entry.detail)]
        derivation = getattr(entry, "derivation", None)
        if derivation is not None:
            for symbol in (*derivation.inputs, derivation.result):
                texts.append(("description", symbol.symbol, symbol.description))
        for kind, where, text in texts:
            if (kind, text) in seen:
                continue
            seen.add((kind, text))
            swept += 1
            # A value the text is QUOTING — in backticks or straight quotes — is the
            # document's own key being read back, which is what a diagnostic should do.
            for value in declared:
                if re.search(rf"(?<![`'\"\w]){re.escape(value)}(?![`'\"\w])", text):
                    findings.append(
                        f"{kind} [{where}]: {value!r} is an enum's own spelling — "
                        f"`units.spoken` is how a document writes it: {text[:80]!r}"
                    )
    return swept, findings


def _report_machine_spellings(session, *, full_run: bool) -> None:
    """Fail the run when a rendered text carries an identifier where English belongs."""
    swept, findings = _machine_spelling_findings()
    if full_run:
        if swept < 1500:
            print(
                f"\nMACHINE SPELLINGS: only {swept} rendered texts were swept; the suite "
                f"builds far more, and a sweep that stops finding its subject passes"
            )
            session.exitstatus = 1
        return
    if findings:
        print(
            "\nMACHINE SPELLINGS: these rendered texts carry an enum's own value where "
            "English belongs:\n  " + "\n  ".join(sorted(set(findings)))
        )
        session.exitstatus = 1
