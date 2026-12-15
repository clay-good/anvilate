"""The headless command line: screening, geometry, evidence, verification, and diffing.

`headless-automation` requires the CLI to expose every pipeline capability — "at minimum
``anvilate build``, ``anvilate check``, ``anvilate export``, ``anvilate diff`` — operating on
spec files and producing the same artifacts, scorecards, and **exit codes** deterministically".
Until this module there was no ``anvilate`` command at all; the only console script was the
MCP server.

**Thirteen of the thirteen are backed today**; a fourteenth command, ``verify``, comes from
the attestation capability. ``confirm`` is where a person confirms, at a terminal, the
values an agent read off a picture. ``parts`` lists what a spec can declare,
``read`` measures a CAD
file or lists a folder of them, ``combine`` places several parts by the features they
share, ``doctor`` reports which optional runtimes are present,
``fetch`` is where a user consents to downloading a dataset Anvilate may not ship, and
``view`` writes the part sheet: the drawn part beside its scorecard, as one HTML file.
``study`` runs a declared design search against a spec and prints the edit it proposes.
``build`` now produces STEP for audited ``base_plate``, ``cover_plate``, and
``transmission_shaft`` patterns. Other element types are refused by name rather than sent
through an unreviewed generic generator.
``check`` compiles a spec document and screens it, which is exactly the path
:func:`anvilate.screening.screen_spec` already serves over MCP.
``export`` serves the evidence bundle and QIF results (ISO 23952) from a screened card, and
builds audited geometry before rendering a DXF cut profile. All three go to stdout.

That split was got wrong twice, the same way each time. First ``export`` was refused whole,
on the reasoning that it "writes a downstream artifact from a built part": true of a DXF,
false of the evidence bundle. Then QIF stayed refused on the same reasoning, and that was
false too — ``export_qif_results`` takes a ``BundleSections`` and touches no geometry, which
is what ``artifact-export`` asks of it and what ``docs/quality-interchange.md`` is written
about. A refusal wide enough to cover something that works is as misleading as a missing
one, and the second time it hid a capability the library had shipped, documented and
exampled.

``diff`` runs — only its mass, volume and centre-of-gravity deltas wait on geometry, and the
output says so where they would be.

**The bundle goes to stdout, and that is not an oversight.** Every artifact-emitting entry
point in this package takes a mandatory ``ExportAuthorization`` (see
:mod:`anvilate.export.gate`), and there is no bundle *writer* behind that gate. Printing is
not emitting: a caller redirecting the output is doing their own act, the same as
``check --format json``, and the screening disclaimer is a constant on the rendering rather
than something a writer would have had to remember. Adding a file-writing path here would
be the first one outside :mod:`anvilate.export`, which is exactly the bypass the gate
exists to prevent.

## The exit codes are the interface

A script reads the exit code, not the text. So the code follows the scorecard's own rule
rather than collapsing to pass/fail:

===  ===========================================================================
0    every check passed
1    a check failed
2    the card could not be fully evaluated — **not a pass**, and not a failure
3    the request was wrong: a usage error, a missing file, a document that is not a spec
4    the operation is specified but unbuilt
5    the command itself failed unexpectedly
===  ===========================================================================

Code 2 is the one worth arguing about, and No-silent-green settles it. A screen that could
not run is not a screen that passed, so a CI job gating a merge on ``anvilate check`` must
not go green on it. Making it a distinct code rather than folding it into 1 lets a caller
that genuinely wants "nothing failed" say so, deliberately, in one place.
"""

from __future__ import annotations

import argparse
import codecs
import contextlib
import difflib
import io
import json
import os
import re
import shutil
import sys
import textwrap
import time
import unicodedata
from collections import Counter
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Literal, TextIO

from ._cli_output import cancelled_document, error_document, machine_document, refusal_document
from ._models import _reason, _refusal_line, parse_json, parse_yaml
from .evidence import provenance_for
from .failure_modes import CATALOG_IS_A_FLOOR, UNDECLARABLE_FACTS, facts_from_spec
from .failure_modes import coverage as mode_coverage
from .margin import ledger_for, physics_limited
from .needs import LEVERAGE_IS_NOT_IMPORTANCE, needs_report
from .scorecard import CheckStatus, Scorecard, ScorecardEntry
from .units import Quantity, UnitSystem

__all__ = ["EXIT_CODES", "main", "run"]

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_NOT_EVALUATED = 2
EXIT_BAD_REQUEST = 3
EXIT_UNBUILT = 4
EXIT_INTERNAL_ERROR = 5
# A card whose worst entry is a warning: nothing failed and everything ran, and the design
# is inside a band its document asked to hear about. Not 0, because it is not a pass.
EXIT_WARNING = 6
# The user stopped the run: 128 + SIGINT, the shell's own convention. Not a verdict, a
# refusal or a defect, and reported as none of them.
EXIT_CANCELLED = 130
# Whoever was reading stdout stopped (`anvilate check ... | head`): 128 + SIGPIPE, what `cat`
# and `grep` report in the same place. A verdict cut off mid-write is none of the verdicts,
# and before this it surfaced as 1, "a check failed", or as an internal error.
EXIT_BROKEN_PIPE = 141


#: How long a command may go quiet on a terminal before a person cannot tell a slow tool from
#: a broken one. Anything that can exceed it says what it is doing through `_progress`: a
#: sweep of specs counts them, and one geometry build names the build without a count it
#: does not have. On a pipe it stays silent, so stdout is the result alone.
RESPONSIVENESS_THRESHOLD_SECONDS = 2.0


def _estimate(durations: list[float], remaining: int) -> str:
    """The time left, from same-kind work already finished, and labelled as an estimate.

    Nothing before the first item finishes: a guess with no completed work behind it is
    an invented number. After that, the mean of the finished items times the ones left,
    saying how many it rests on.
    """
    if not durations or remaining <= 0:
        return ""
    left = sum(durations) / len(durations) * remaining
    shown = f"about {left:.0f} s" if left >= 1 else "under 1 s"
    plural = "s" if len(durations) != 1 else ""
    return f" ({shown} left, estimated from {len(durations)} finished spec{plural})"


def _progress(err, activity: str, *, done: int | None = None, total: int | None = None) -> None:
    """One progress line on a terminal: the activity, with counts only when they are known.

    The count is padded to the width of the total, so a value that updates keeps its width:
    ``[ 9/12]`` then ``[10/12]``, and the activity beside it stays in its column line to line
    rather than stepping right when the count gains a digit.
    """
    if not _is_terminal(err):
        return
    count = (
        f"[{done:>{len(str(total))}}/{total}] " if done is not None and total is not None else ""
    )
    print(f"{count}{activity}", file=err, flush=True)


class _Cancelled(Exception):
    """An interrupt caught where the command knows how far it got."""

    def __init__(self, completed: str) -> None:
        super().__init__(completed)
        self.completed = completed


#: The exit code for each rolled-up scorecard status, and nothing else. Written as a total
#: map over the enumeration rather than an if-chain with an else, so a fifth status is a
#: KeyError at the one place that has to decide rather than a silent 0.
EXIT_CODES: dict[CheckStatus, int] = {
    CheckStatus.PASS: EXIT_OK,
    CheckStatus.OVER_MARGIN: EXIT_OK,
    # A deliberate deferral is not a failure: the engineer asked for a concept screen and
    # got one. The card and every rendering still state the count.
    CheckStatus.OUT_OF_DEPTH: EXIT_OK,
    CheckStatus.WARNING: EXIT_WARNING,
    CheckStatus.FAIL: EXIT_FAILED,
    CheckStatus.NOT_EVALUATED: EXIT_NOT_EVALUATED,
}

#: Statuses and exit codes worst-last, so a run over many specs reports the worst one it
#: found. Written as orders rather than compared with `>`: the exit codes are labels, and
#: "2 is worse than 1" is a fact about this list, not about the integers.
_BLOCKING_ORDER = [
    CheckStatus.PASS,
    # A deferral blocks nothing, so it sits between a clean pass and an over-margin warning
    # — see `_STATUS_RANK`, which this mirrors. How hard a verdict blocks is not how bad it
    # is, which is why `_moved_for_the_worse` does not read this list alone.
    CheckStatus.OUT_OF_DEPTH,
    CheckStatus.OVER_MARGIN,
    CheckStatus.WARNING,
    CheckStatus.NOT_EVALUATED,
    CheckStatus.FAIL,
]

#: The statuses in which a check actually produced a verdict. The two that are not here are
#: the two ways a check does not run: it could not, or the document deferred it.
_RAN = frozenset({CheckStatus.PASS, CheckStatus.OVER_MARGIN, CheckStatus.WARNING, CheckStatus.FAIL})
_EXIT_SEVERITY = [EXIT_OK, EXIT_WARNING, EXIT_NOT_EVALUATED, EXIT_FAILED]

# Where the specification for the missing half lives. A URL rather than `openspec/specs/…`:
# the refusals below are read by somebody who ran `pip install anvilate`, and a bare
# repository path names a directory their environment does not contain. It read as a local
# file that was not there.
_GEOMETRY_SPEC = (
    "https://github.com/clay-good/anvilate/tree/main/openspec/specs/geometry-generation"
)

# The command-level gap list. Empty now that every command has a backed path; kept as the
# declaration the CLI/MCP parity gate reads.
_UNBUILT: dict[str, str] = {}

# The half of `diff` that needs a built part, named where the output would have shown it.
_DIFF_NEEDS_GEOMETRY = (
    "mass, volume and centre-of-gravity deltas need two built parts. See " + _GEOMETRY_SPEC + "."
)

# The artifact-level local gap list. Empty now that DXF builds through the same audited
# registry as `build`; kept as the declaration the surface-parity gate reads.
#
# **QIF used to be on this list, and the reason given for it was not true.** It said "QIF
# results carry measured characteristics against a built part", and
# `anvilate.export.qif.export_qif_results` takes a `BundleSections` and touches no geometry
# at all: `artifact-export` asks the layer to export "a validated part's scorecard and
# evidence" as QIF, `docs/quality-interchange.md` is written about exactly that crossing,
# and `examples/lug_scorecard_as_qif.py` produces a schema-valid document from a scorecard.
# A refusal wide enough to cover something that works is as misleading as a missing one —
# which is the same mistake, one level down, that this module's own docstring records
# `export` being refused whole for.
_NEEDS_GEOMETRY: dict[str, str] = {}

# What the shell refuses: what cannot be produced at all. The MCP tool used to refuse DXF and
# QIF on top of that, because its result could carry only the bundle document; it now writes
# files to the server's output folder (`simplify-visual-output`), so the two surfaces serve
# the same artifacts. The shell writes every file a spec makes through `export` (`build`
# stays one release as the same STEP and 3MF writer) and the part sheet through `view`;
# `_MCP_FORMAT_COMMAND` says which command each MCP format corresponds to.
_UNBUILT_ARTIFACTS = _NEEDS_GEOMETRY
_MCP_FORMAT_COMMAND = {
    "evidence_bundle": "export --artifact evidence-bundle",
    "review_package": "export --artifact review-package --output review/",
    "qif": "export --artifact qif",
    "dxf": "export --artifact dxf",
    "step": "export --artifact step --output part.step",
    "3mf": "export --artifact 3mf --output part.3mf",
    "ifc": "export --artifact ifc --output part.ifc",
    "part_sheet": "view",
}
_ARTIFACTS = ("evidence-bundle", "dxf", "qif", "step", "3mf", "ifc", "review-package")
# The three that are the part itself, written to a file `--output` names.
_GEOMETRY_ARTIFACTS = {"step": (".step", ".stp"), "3mf": (".3mf",), "ifc": (".ifc",)}

_COMMAND_EXAMPLES = {
    "check": "anvilate check parts/bracket.yaml --show-work",
    "export": "anvilate export parts/ --format json",
    "verify": "anvilate verify bundle.dsse.json --artifact scorecard.json=scorecard.json",
    "diff": "anvilate diff before.yaml after.yaml --format json",
    "build": "anvilate build part.yaml --output part.step",
    "view": "anvilate view part.yaml",
    "doctor": "anvilate doctor --format json",
    "fetch": "anvilate fetch aisc-shapes --consent",
    "confirm": "anvilate confirm sha256:" + "0" * 64,
    "parts": "anvilate parts mounting_plate",
    "read": "anvilate read drawings/plate.dxf --unit mm",
    "combine": "anvilate combine bracket_on_plate.combination.yaml --output bracket.step",
    "interfaces": "anvilate interfaces mating.step --format json",
    "study": "anvilate study lighter-lug.study.yaml --output studies/",
}


class _Parser(argparse.ArgumentParser):
    """An ``ArgumentParser`` whose usage errors are bad requests, not verdicts.

    ``ArgumentParser.error`` exits **2**, hardcoded — and 2 is this CLI's code for "the card
    could not be evaluated". So `anvilate frobnicate`, `anvilate` with no command, and
    `anvilate check` with no file all exited with the code the docs tell a CI job it may
    accept: ``anvilate check part.yaml || [ $? -eq 2 ]`` treated a typo as a successfully
    not-evaluated screen. A silent green produced by the very feature that exists to stop
    silent greens.

    A usage error is a bad request, which is what code 3 already means — the same bucket as
    a missing file or a document that is not a spec. ``--help`` is unaffected: that goes
    through ``exit()`` rather than ``error()`` and still leaves 0.
    """

    def error(self, message: str) -> None:  # type: ignore[override]
        self.print_usage(sys.stderr)
        self.exit(EXIT_BAD_REQUEST, f"{self.prog}: error: {message}\n")


def _installed_version() -> str:
    """The version of the installed distribution, or a marker saying it is not installed.

    Never `anvilate.__version__`. A script asking a tool its version is asking what it is
    running, and a module constant answers what somebody last typed — the same defect as a
    hand-written bill of materials, one file over.
    """
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("anvilate")
    except PackageNotFoundError:  # pragma: no cover - a source tree with nothing installed
        return "0+not-installed"


def completion_script(parser: argparse.ArgumentParser, shell: str) -> str:
    """A completion script for ``shell``, read off ``parser`` so it cannot drift from it.

    Every command and every option each command takes comes from the parser itself; a
    hand-written list is the one that falls behind the day a flag is added. zsh loads the
    same function through its bash-completion layer.
    """
    top = sorted(o for a in parser._actions for o in a.option_strings)
    (subparsers,) = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    cases = []
    for name, sub in sorted(subparsers.choices.items()):
        options = sorted(o for a in sub._actions for o in a.option_strings)
        cases.append(f'    {name}) options="{" ".join(options)}" ;;')
    commands = " ".join(sorted(subparsers.choices))
    script = "\n".join(
        [
            "_anvilate() {",
            '  local current="${COMP_WORDS[COMP_CWORD]}" command="${COMP_WORDS[1]}" options=""',
            '  if [ "$COMP_CWORD" -eq 1 ]; then',
            f'    COMPREPLY=( $(compgen -W "{commands} {" ".join(top)}" -- "$current") )',
            "    return",
            "  fi",
            '  case "$command" in',
            *cases,
            "  esac",
            '  if [[ "$current" == -* ]]; then',
            '    COMPREPLY=( $(compgen -W "$options" -- "$current") )',
            "  else",
            '    COMPREPLY=( $(compgen -f -- "$current") )',
            "  fi",
            "}",
            "complete -o filenames -F _anvilate anvilate",
            "",
        ]
    )
    if shell == "zsh":
        return "autoload -U +X bashcompinit && bashcompinit\n" + script
    return script


class _Completion(argparse.Action):
    """``--completion SHELL``: print the script and exit, before a command is required."""

    def __call__(self, parser, namespace, values, option_string=None):  # type: ignore[no-untyped-def]
        parser._print_message(completion_script(parser, str(values)), sys.stdout)
        parser.exit()


def _build_parser() -> argparse.ArgumentParser:
    # The description says what is true of *every* command. An earlier version stated
    # `check`'s rule — "exit 0 only when every check passed" — as though it were the
    # program's, and it is false for `diff`, whose 0 means nothing got worse and which
    # says so on a run where every check fails. The first thing a user reads was
    # contradicted by a command in the same help output.
    parser = _Parser(
        prog="anvilate",
        description="Screen Design Specs without a UI. Exit code 0 is the only success; "
        "1 means something failed, 2 that something could not be evaluated — which is "
        "never a pass — 3 a bad request, 4 an operation that is specified and unbuilt, "
        "5 an unexpected internal error. "
        "What counts as failure differs per command; each says so in its own help.",
        epilog="Run `anvilate <command> --help` for the exit codes that command uses.",
    )
    # Subcommands inherit `_Parser`: `add_subparsers` defaults `parser_class` to the parent's
    # own type, so "check: the following arguments are required: spec" lands on the same code
    # as a top-level usage error. Passing it explicitly changed nothing and killed no
    # mutation, which is how that was established rather than assumed.
    # Read from the installed metadata, not from `anvilate.__version__`: a script asking a
    # tool its version is asking what is installed, and the two are the same only because a
    # gate says so.
    parser.add_argument("--version", action="version", version=f"anvilate {_installed_version()}")
    parser.add_argument(
        "--completion",
        choices=("bash", "zsh"),
        action=_Completion,
        help="print a shell completion script built from this parser, and exit; "
        'e.g. `eval "$(anvilate --completion bash)"`',
    )
    commands = parser.add_subparsers(dest="command", required=True)

    interfaces = commands.add_parser(
        "interfaces",
        help="detect planar faces and through-hole patterns in a mating STEP",
        description="Import one local STEP and list measured interface candidates. "
        "No candidate becomes a Design Spec contract until a user confirms it. Exit 0 "
        "means the import and detection completed, and any requested fit check passed; "
        "an out-of-zone fit check exits 1, a bad file exits 3, and a missing geometry "
        "runtime exits 4.",
        epilog=f"Example: {_COMMAND_EXAMPLES['interfaces']}",
    )
    interfaces.add_argument("step", type=Path, help="the local mating-part STEP file to inspect")
    interfaces.add_argument(
        "--format", choices=("text", "json"), default="text", help="how to render the candidates"
    )
    interfaces.add_argument(
        "--solid",
        metavar="SOLID_ID",
        help="only list and accept candidates belonging to this exact detected solid",
    )
    interfaces.add_argument(
        "--accept",
        metavar="CANDIDATE_ID",
        help="accept this exact detected candidate. Its id says what it is: a hole pattern "
        "(pattern-...) becomes an interface contract, and a planar contact (contact-...), "
        "a cylindrical mate (cylindrical-mate-...) or a planar gap (planar-gap-...) is "
        "accepted as measured, with no fit or clearance invented",
    )
    interfaces.add_argument(
        "--limit",
        action="append",
        metavar="NAME=QUANTITY",
        help="a limit the accepted candidate is checked against, with its unit; repeat for "
        "each. NAME is min-contact-area (a contact), min-engagement or basic-size (a mate), "
        "min-gap or max-gap (a gap). Example: --limit min-gap='0.5 mm'",
    )
    interfaces.add_argument(
        "--accept-contact",
        metavar="CONTACT_ID",
        help="the same as --accept with a contact id; kept for one release",
    )
    interfaces.add_argument(
        "--accept-mate",
        metavar="MATE_ID",
        help="the same as --accept with a cylindrical-mate id; kept for one release",
    )
    interfaces.add_argument(
        "--accept-gap",
        metavar="GAP_ID",
        help="the same as --accept with a planar-gap id; kept for one release",
    )
    interfaces.add_argument(
        "--fit",
        metavar="HOLE/SHAFT",
        help="check the accepted cylindrical mate against this explicit ISO 286 fit",
    )
    interfaces.add_argument(
        "--basic-size",
        metavar="QUANTITY",
        help="the same as --limit basic-size=QUANTITY; kept for one release",
    )
    interfaces.add_argument(
        "--min-contact-area",
        metavar="QUANTITY",
        help="the same as --limit min-contact-area=QUANTITY; kept for one release",
    )
    interfaces.add_argument(
        "--min-engagement",
        metavar="QUANTITY",
        help="the same as --limit min-engagement=QUANTITY; kept for one release",
    )
    interfaces.add_argument(
        "--min-gap",
        metavar="QUANTITY",
        help="the same as --limit min-gap=QUANTITY; kept for one release",
    )
    interfaces.add_argument(
        "--max-gap",
        metavar="QUANTITY",
        help="the same as --limit max-gap=QUANTITY; kept for one release",
    )
    interfaces.add_argument(
        "--requirement",
        help="source clause for caller-supplied contact-area or gap limits",
    )
    interfaces.add_argument("--name", help="semantic name for the accepted artifact")
    interfaces.add_argument(
        "--mating-plane", help="semantic mating-face tag to publish in the accepted contract"
    )
    interfaces.add_argument(
        "--confirmed-by", help="name of the person who reviewed and accepts the measured candidate"
    )
    interfaces.add_argument(
        "--locator",
        metavar="FEATURE_ID",
        help="also accept this exact concentric bore, boss, or counterbore candidate",
    )

    check = commands.add_parser(
        "check",
        help="compile a spec document and screen it, printing the scorecard",
        description="Screen every spec given, or every spec under a directory. Exit 0 "
        "only when every check passed, 1 if one failed, 2 if a card could not be fully "
        "evaluated. Blocking checks are listed on stderr with the spec they came from.",
        epilog=f"Example: {_COMMAND_EXAMPLES['check']}",
    )
    check.add_argument(
        "spec",
        type=Path,
        nargs="+",
        help="Design Spec documents, or directories to search for them",
    )
    check.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="text for a person, json for a script that wants the whole card",
    )
    check.add_argument(
        "--node",
        metavar="PATH",
        help="for a product document: print the full card of the node at this path, such as "
        "stage/drive[2]/motor, rather than the summary tree",
    )
    check.add_argument(
        "--profile",
        metavar="NAME_OR_FILE",
        help="screen under an industry profile: a shipped one by name (spaceflight, "
        "transport-aircraft, medical-device, industrial-machinery, automotive, "
        "consumer-product, general) or a profile YAML file, layered on the shipped profile "
        "it extends. The checks it requires for --item-class reach the card even when "
        "nothing triggered them",
    )
    check.add_argument(
        "--item-class",
        metavar="CLASS",
        help="the class the profile screens these parts as, such as 'flight box'",
    )
    check.add_argument(
        "--show-work",
        action="store_true",
        help="print each check's worked calculation — the formula, the values put into "
        "it, the result, and the symbol glossary. A check with no derivation says so "
        "rather than being left out",
    )
    check.add_argument(
        "--sarif",
        type=Path,
        metavar="FILE",
        help="write a SARIF 2.1.0 log of every failing, not-evaluated and warning check, "
        "each on the line of the spec field it is about, for a code-scanning upload",
    )
    check.add_argument(
        "--sarif-category",
        metavar="NAME",
        default="anvilate",
        help="the code-scanning category the SARIF declares (its automationDetails id). "
        "One per spec set, so two runs over two folders do not overwrite each other",
    )
    check.add_argument(
        "--junit",
        type=Path,
        metavar="FILE",
        help="write a JUnit XML report: one test case per check per spec, a check that "
        "could not run reported as skipped and never as a pass",
    )
    check.add_argument(
        "--baseline",
        type=Path,
        metavar="FILE",
        help="compare every card against this committed baseline and report what changed. "
        "Reading only: a sweep never writes the baseline it is judged against",
    )
    check.add_argument(
        "--write-baseline",
        type=Path,
        metavar="FILE",
        help="write the baseline these specs screen to, and screen nothing else. This is "
        "the only thing that writes one, and the file is meant to be committed",
    )
    check.add_argument(
        "--summary",
        type=Path,
        metavar="FILE",
        help="append the change table to this file, as a CI job summary (set it to "
        "$GITHUB_STEP_SUMMARY). Needs --baseline",
    )
    verify = commands.add_parser(
        "verify",
        help="verify an attestation envelope or STEP import integrity",
        description="Check a DSSE envelope's signature, subject digests and predicate schema, "
        "or compare a .step/.stp file's imported geometry with its CAx-IF validation properties, "
        "offline. Exit 0 only when every applicable check passes; 1 on a mismatch; 2 when an "
        "attestation check could not run.",
        epilog=f"Example: {_COMMAND_EXAMPLES['verify']}",
    )
    verify.add_argument("envelope", type=Path, help="a DSSE envelope as JSON, or a STEP file")
    verify.add_argument(
        "--artifact",
        action="append",
        default=[],
        metavar="NAME=PATH",
        help="an attested subject and the file to hash against it; repeatable. A subject "
        "with no file is reported unchecked, never assumed to match",
    )
    verify.add_argument(
        "--hmac-key-file",
        type=Path,
        help="a local symmetric signing key. Without it the signature is reported "
        "not_checked, which is not a pass",
    )
    verify.add_argument(
        "--format", choices=("text", "json"), default="text", help="how to render the report"
    )

    diff = commands.add_parser(
        "diff",
        help="compare two spec documents and the verdicts they screen to",
        description="Report the spec change and every check whose verdict moved. The exit "
        "code is about what got WORSE, not about the new card: 0 when nothing regressed, "
        "even on a run where every check fails, because a part that was already failing "
        "has not got worse.",
        epilog=f"Example: {_COMMAND_EXAMPLES['diff']}",
    )
    diff.add_argument("before", type=Path, help="the spec as it was")
    diff.add_argument("after", type=Path, help="the spec as it is")
    diff.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="text for a person, json for the merge gate that has to decide",
    )

    export = commands.add_parser(
        "export",
        help="write a downstream artifact from a screened spec",
        description="Render the chosen artifact for every spec given, or every spec under "
        "a directory. The exit code is the bundle roll-up, which is never better than its "
        "worst section: 0 when every section passed, 1 when one failed, 2 when one could "
        "not be evaluated. QIF and DXF results are gated on the card passing, as "
        "`artifact-export` asks; unsupported geometry is refused with 4. STEP and 3MF are "
        "the part itself: one spec, written to the file --output names, exit 0 when it was "
        "written.",
        epilog=f"Example: {_COMMAND_EXAMPLES['export']}",
    )
    export.add_argument(
        "spec",
        type=Path,
        nargs="+",
        help="Design Spec documents, or directories to search for them",
    )
    export.add_argument(
        "--artifact",
        choices=_ARTIFACTS,
        default="evidence-bundle",
        help="which artifact; DXF builds an audited plate profile before rendering",
    )
    export.add_argument(
        "--format", choices=("text", "json"), default="text", help="how to render it"
    )
    export.add_argument(
        "--output",
        type=Path,
        help="for --artifact step, 3mf or ifc: the file to write (.step, .stp, .3mf or .ifc); "
        "for review-package: the folder to write the package into",
    )
    export.add_argument(
        "--draft",
        action="store_true",
        help="for review-package: write it although a check has no verdict, every file "
        "marked draft",
    )
    export.add_argument(
        "--unvalidated",
        action="store_true",
        help="for step or 3mf: write a watermarked file when the scorecard does not pass",
    )
    export.add_argument(
        "--ifc-schema",
        choices=("IFC4", "IFC4X3_ADD2"),
        help="for an .ifc output: the IFC schema, IFC4 (ISO 16739-1:2018, the default) or "
        "IFC 4.3 (ISO 16739-1:2024, as IfcOpenShell names it)",
    )
    export.add_argument(
        "--ap214",
        action="store_true",
        help="for step: the explicit AP214 fallback for a legacy receiver (AP242 is the default)",
    )
    export.add_argument(
        "--force",
        action="store_true",
        help="for step or 3mf: replace an existing output file deliberately",
    )

    doctor = commands.add_parser(
        "doctor",
        help="check which Anvilate runtime capabilities are ready",
        description="Check solvers, geometry, the MCP server, viewport support, "
        "and bundled database integrity independently. Exit 0 when nothing you can change "
        "is wrong; a capability this release does not build is listed as not shipped.",
        epilog=f"Example: {_COMMAND_EXAMPLES['doctor']}",
    )
    doctor.add_argument(
        "--format", choices=("text", "json"), default="text", help="how to render the report"
    )

    parts = commands.add_parser(
        "parts",
        help="list the parts a spec can declare, or describe one",
        description="With no argument, list every element a Design Spec can declare, "
        "marking the ones that are drawn and the ones that are drawn and not checked. "
        "With an element type, print its fields and an example spec to copy and edit. "
        "The same catalog the MCP tool describe_part returns.",
        epilog=f"Example: {_COMMAND_EXAMPLES['parts']}",
    )
    parts.add_argument(
        "element_type", nargs="?", help="the element to describe, such as mounting_plate"
    )

    combine = commands.add_parser(
        "combine",
        help="place several parts by the features they share, and check where they meet",
        description="Build a combination document: catalog parts, each with its own Design "
        "Spec, placed by mates (hole_pattern, face_to_face, edge_flush, shaft_in_bore) with "
        "no coordinates written, and the bolts, washers and nuts in them. Prints where each "
        "part landed, the parts list, and the card: each part's own verdict, whether mated "
        "holes line up, bolt clearance and length, and interference. --output writes a STEP "
        "assembly and --picture the numbered drawing. Exit 0 means the card passes.",
        epilog=f"Example: {_COMMAND_EXAMPLES['combine']}",
    )
    combine.add_argument("combination", type=Path, help="the combination document (YAML or JSON)")
    combine.add_argument(
        "--output",
        type=Path,
        help="write the assembly here: STEP, or IFC when it ends in .ifc (structural parts)",
    )
    combine.add_argument(
        "--picture", type=Path, help="write the numbered drawing here (.png or .svg)"
    )
    combine.add_argument(
        "--exploded",
        action="store_true",
        help="draw the picture with the parts apart, each off the part it goes onto",
    )
    combine.add_argument(
        "--unvalidated",
        action="store_true",
        help="write the STEP assembly marked unvalidated when the card does not pass",
    )
    combine.add_argument("--force", action="store_true", help="replace an existing output")
    combine.add_argument(
        "--ifc-schema",
        choices=("IFC4", "IFC4X3_ADD2"),
        help="for an .ifc output: the IFC schema, IFC4 (ISO 16739-1:2018, the default) or "
        "IFC 4.3 (ISO 16739-1:2024, as IfcOpenShell names it)",
    )

    read = commands.add_parser(
        "read",
        help="measure a STEP, DXF, STL or 3MF file, or list a folder of them",
        description="Given a CAD file, print what it holds, measured: size, volume, holes "
        "and hole patterns, a drawing's closed profiles and dimensions, in millimetres, "
        "with the unit the file was written in. Given a folder, list its engineering files "
        "and whose each is to read. The same facts the MCP tools read_cad_file and "
        "list_context return. Nothing is written.",
        epilog=f"Example: {_COMMAND_EXAMPLES['read']}",
    )
    read.add_argument("path", type=Path, help="a CAD file to measure, or a folder to list")
    read.add_argument(
        "--unit",
        choices=("mm", "cm", "m", "in", "ft"),
        help="the unit of a DXF or STL that states none",
    )
    read.add_argument(
        "--material",
        help="what a STEP file's solids are made of, as a material id; adds each solid's mass",
    )
    read.add_argument(
        "--against",
        type=Path,
        metavar="SPEC",
        help="a spec whose agent-read values to hold against what the file measures",
    )

    fetch = commands.add_parser(
        "fetch",
        help="download a dataset Anvilate may read but not ship, once, with your consent",
        description="With no dataset, list the datasets Anvilate can fetch and whether each "
        "is cached. With one, download it from its publisher, verify its SHA-256, and cache it "
        "with its source, licence and today's date; every later read is offline. Nothing is "
        "downloaded without --consent: without it the command says what it would fetch and "
        "exits 3. Exit 0 means the dataset is cached and verified; a download or "
        "verification failure exits 1.",
        epilog=f"Example: {_COMMAND_EXAMPLES['fetch']}",
    )
    fetch.add_argument("dataset", nargs="?", choices=sorted(_DATASETS), help="the dataset to fetch")
    fetch.add_argument(
        "--consent",
        action="store_true",
        help="you agree to download it from the publisher named in the listing",
    )
    fetch.add_argument(
        "--format", choices=("text", "json"), default="text", help="how to render the result"
    )

    study = commands.add_parser(
        "study",
        help="search a spec's declared variables for the best design found under a budget",
        description="Run the design search a study document declares against the spec it "
        "names: every candidate is screened by the same checks `check` runs, and the best "
        "feasible design found is printed with the edit it proposes to the spec. The spec is "
        "not changed. Exit 0 when a feasible design was found, 1 when none was, 3 for a "
        "study or spec that cannot be read.",
        epilog=f"Example: {_COMMAND_EXAMPLES['study']}",
    )
    study.add_argument("study", type=Path, help="the study document (.study.yaml)")
    study.add_argument(
        "--format", choices=("text", "json"), default="text", help="how to render the result"
    )
    study.add_argument(
        "--output",
        type=Path,
        metavar="DIR",
        help="also write the full search record, every point evaluated, into this folder",
    )

    confirm = commands.add_parser(
        "confirm",
        help="confirm, at this terminal, values your agent read off a picture or a PDF",
        description="Show each value an agent read from a picture, a scan or a PDF in the "
        "screening or build the handle names, and record the ones you confirm, with your name "
        "and today's date, as typed at an interactive terminal. The MCP server reads the record "
        "on its next call. It runs only at an interactive terminal, because a confirmation is "
        "the person's and not the agent's. Exit 0 means every listed value was confirmed; 2 "
        "means some remain drafts; 3 means no terminal, or a handle the store does not hold.",
        epilog=f"Example: {_COMMAND_EXAMPLES['confirm']}",
    )
    confirm.add_argument(
        "subject",
        help="the subject handle a run_validation or build_part result returned",
    )

    build = commands.add_parser(
        "build",
        help="build an audited Design Spec geometry pattern as STEP or 3MF",
        description="The same writer as `export --artifact step` and `export --artifact "
        "3mf`, kept for one release. Build one Design Spec as a valid B-Rep and write a "
        "validation-stamped "
        "STEP, or a 3MF mesh when --output ends in .3mf. Base plates, cover plates, and "
        "transmission shafts are supported; unsupported "
        "patterns exit 4 and name "
        "the missing pattern. A nonpassing card writes nothing unless --unvalidated is "
        "explicit. Exit 0 means the STEP was written; a bad spec or output exits 3, and an "
        "unexpected kernel error exits 5. Existing files are not overwritten unless "
        "--force is given.",
        epilog=f"Example: {_COMMAND_EXAMPLES['build']}",
    )
    build.add_argument("spec", type=Path, help="the Design Spec document to build")
    build.add_argument(
        "--output",
        type=Path,
        required=True,
        help="STEP (.step, .stp) or 3MF (.3mf) file to write; the suffix picks the format",
    )
    build.add_argument(
        "--unvalidated",
        action="store_true",
        help="write a conspicuously watermarked STEP when the scorecard does not pass",
    )
    build.add_argument(
        "--ap214",
        action="store_true",
        help="use the explicit AP214 fallback for a legacy receiver (AP242 is the default)",
    )
    build.add_argument(
        "--force", action="store_true", help="replace an existing output file deliberately"
    )
    build.add_argument(
        "--format", choices=("text", "json"), default="text", help="how to render the result"
    )

    view = commands.add_parser(
        "view",
        help="write a one-page HTML part sheet: the drawn part beside its scorecard",
        description="Screen one Design Spec and write a self-contained HTML part sheet: "
        "the part drawn in four views (iso, front, top, right) above every check with its "
        "clause and margin. One file and no server; it opens in your browser when run from "
        "a terminal, and prints and mails like any document. A part with no geometry "
        "pattern says why it is not drawn. Exit 0 means the sheet was written, whatever "
        "the verdict on it; a bad spec or output exits 3. Existing files are not "
        "overwritten unless --force is given.",
        epilog=f"Example: {_COMMAND_EXAMPLES['view']}",
    )
    view.add_argument("spec", type=Path, help="the Design Spec document to draw and screen")
    view.add_argument(
        "--output",
        type=Path,
        help="the HTML file to write (default: the spec's path with .html)",
    )
    view.add_argument(
        "--no-open", action="store_true", help="write the sheet without opening a browser"
    )
    view.add_argument(
        "--force", action="store_true", help="replace an existing output file deliberately"
    )

    # Third-party modules load only when named here; nothing is discovered. Each one runs
    # confined and every entry it contributes is marked unverified-origin.
    for screening in (check, diff, export, build, view):
        screening.add_argument(
            "--module",
            action="append",
            default=[],
            metavar="PATH",
            help="enable a third-party discipline module from this .py file (repeatable); "
            "it runs confined and its results are marked unverified-origin",
        )

    return parser


# What a terminal acts on rather than shows: C0 and C1 controls other than tab and newline,
# and the bidirectional overrides. A spec's `name: "pad\x1b[2J\x1b]0;title\x07eye"` cleared
# the screen and retitled the window of whoever ran `anvilate check` on it, and U+202E
# reversed the rest of the line. The text formats print document strings verbatim, so the
# streams show these as escapes instead; the JSON format already escapes them.
_TERMINAL_CONTROLS = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]"
)


def _shown(match: re.Match[str]) -> str:
    code = ord(match.group())
    return f"\\x{code:02x}" if code <= 0xFF else f"\\u{code:04x}"


class _Visible:
    """A text stream that writes terminal controls as visible escapes."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream

    def write(self, text: str) -> int:
        return self._stream.write(_TERMINAL_CONTROLS.sub(_shown, text))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def run(
    argv: list[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Run one command and return its exit code, writing nothing to the real streams.

    Split from :func:`main` so the whole surface is exercised in-process: a CLI tested only
    through a subprocess is a CLI whose branches are mostly unvisited.
    """
    out: Any = _Visible(sys.stdout if stdout is None else stdout)
    err: Any = _Visible(sys.stderr if stderr is None else stderr)
    arguments = list(sys.argv[1:] if argv is None else argv)
    json_requested = _wants_json(arguments)
    _STATED_REMEDIES.set(())
    parser = _build_parser()
    if json_requested:
        parse_diagnostics = io.StringIO()
        try:
            with contextlib.redirect_stderr(parse_diagnostics):
                args = parser.parse_args(arguments)
        except SystemExit as failure:
            if failure.code == EXIT_OK:
                raise
            diagnostic = parse_diagnostics.getvalue()
            print(diagnostic, end="", file=err)
            _print_refusal(
                command=_requested_command(arguments),
                code=EXIT_BAD_REQUEST,
                diagnostic=diagnostic,
                out=out,
            )
            return EXIT_BAD_REQUEST
        captured = io.StringIO()
        captured_out = io.StringIO()
        command_err = captured
        command_out = captured_out
    else:
        args = parser.parse_args(arguments)
        command_err = err
        command_out = out

    try:
        if args.command == "build":
            code = _build(args, out=command_out, err=command_err)
        elif args.command == "interfaces":
            code = _interfaces(args, out=command_out, err=command_err)
        elif args.command == "export":
            code = _export(args, out=command_out, err=command_err)
        elif args.command == "verify":
            code = _verify(args, out=command_out, err=command_err)
        elif args.command == "diff":
            code = _diff(args, out=command_out, err=command_err)
        elif args.command == "doctor":
            code = _doctor(args, out=command_out, err=command_err)
        elif args.command == "parts":
            code = _parts(args, out=command_out, err=command_err)
        elif args.command == "read":
            code = _read(args, out=command_out, err=command_err)
        elif args.command == "combine":
            code = _combine(args, out=command_out, err=command_err)
        elif args.command == "fetch":
            code = _fetch(args, out=command_out, err=command_err)
        elif args.command == "confirm":
            code = _confirm(args, out=command_out, err=command_err)
        elif args.command == "view":
            code = _view(args, out=command_out, err=command_err)
        elif args.command == "study":
            code = _study(args, out=command_out, err=command_err)
        else:
            code = _check(args, out=command_out, err=command_err)
    except (KeyboardInterrupt, _Cancelled) as stopped:
        completed = (
            stopped.completed
            if isinstance(stopped, _Cancelled)
            else "the command did not reach a result"
        )
        print(
            f"anvilate {args.command}: cancelled — {completed}; nothing was reported as a "
            "verdict and no partial artifact was left as complete",
            file=err,
        )
        if json_requested:
            print(
                json.dumps(
                    cancelled_document(args.command, completed=completed),
                    indent=2,
                    sort_keys=True,
                ),
                file=out,
            )
        return EXIT_CANCELLED
    except BrokenPipeError:
        return EXIT_BROKEN_PIPE
    except Exception as failure:
        print(
            f"anvilate {args.command}: internal error: {type(failure).__name__}: {failure}",
            file=command_err,
        )
        code = EXIT_INTERNAL_ERROR

    if json_requested:
        diagnostic = captured.getvalue()
        payload = captured_out.getvalue()
        print(diagnostic, end="", file=err)
        if payload:
            print(payload, end="", file=out)
        elif code == EXIT_INTERNAL_ERROR:
            _print_error(command=args.command, diagnostic=diagnostic, out=out)
        elif diagnostic:
            _print_refusal(command=args.command, code=code, diagnostic=diagnostic, out=out)
    return code


def _wants_json(arguments: list[str]) -> bool:
    """Whether an invocation requested JSON, even when the parser will reject it."""
    return "--format=json" in arguments or any(
        option == "--format" and value == "json"
        for option, value in zip(arguments, arguments[1:], strict=False)
    )


def _requested_command(arguments: list[str]) -> str:
    """Best command identity available before a malformed invocation can be parsed."""
    commands = {
        "build",
        "check",
        "verify",
        "diff",
        "export",
        "doctor",
        "interfaces",
        "combine",
        "parts",
        "read",
        "view",
        "confirm",
        "study",
        *_UNBUILT,
    }
    return next((argument for argument in arguments if argument in commands), "anvilate")


# The remedies a refusal stated for itself during this invocation. A spec that fails
# validation knows what to do about each problem, such as "add `manufacturing` to the
# document, for example ...", and the JSON refusal used to replace all of that with one
# generic sentence. A script reading `remedy` now gets the refusal's own.
_STATED_REMEDIES: ContextVar[tuple[str, ...]] = ContextVar("_STATED_REMEDIES", default=())


def _as_sentence(remedy: str) -> str:
    """``remedy`` capitalised and ended, so several read as sentences side by side."""
    return remedy[:1].upper() + remedy[1:] + ("" if remedy.endswith(("?", ".")) else ".")


def _state_remedies(remedies: tuple[str, ...]) -> None:
    _STATED_REMEDIES.set(_STATED_REMEDIES.get() + remedies)


def _derived_remedies(lines: tuple[str, ...], command: str) -> tuple[str, ...]:
    """A remedy for each refusal this CLI emits in a known form, read off its own wording.

    interaction-quality 2.1: the JSON `remedy` a script reads was the generic "correct the
    arguments or input document named in diagnostics" for a missing file, a UTF-16 file, a
    YAML syntax error, a missing optional dependency, an export past a failing card and every
    argparse error, although most of those diagnostics already say what to do. The forms are
    this tool's own (and argparse's, which it does not reword), so each is matched exactly;
    anything else keeps the generic sentence.
    """
    remedies: list[str] = []
    for line in lines:
        if found := re.search(r"No such file or directory: '([^']+)'", line):
            missing = Path(found.group(1))
            siblings = [p.name for p in missing.parent.iterdir()] if missing.parent.is_dir() else []
            near = difflib.get_close_matches(missing.name, siblings, n=1)
            hint = f", did you mean {missing.parent / near[0]}?" if near else ""
            remedies.append(f"check the path {missing}: nothing exists there{hint}")
        elif "no Design Spec found in" in line:
            remedies.append(
                f"point anvilate {command} at a Design Spec, a YAML file declaring "
                "`anvilate_spec`, or at a directory that holds one"
            )
        elif found := re.search(r"(Re-save it as UTF-8[^.]*\))\.?$", line):
            remedies.append(found.group(1))
        elif found := re.search(r"line (\d+), column (\d+): the document is not valid YAML", line):
            remedies.append(
                f"fix the YAML at line {found.group(1)}, column {found.group(2)}: every "
                "bracket, brace and quote opened before it must close"
            )
        elif "anvilate[geometry]" in line:
            from .capabilities import install_remedy

            remedies.append(install_remedy("geometry"))
        elif "anvilate export has no override" in line:
            remedies.append(
                "fix the failing checks the card names, or export `--artifact evidence-bundle`, "
                "which is served whatever the verdict and carries the failure"
            )
        elif found := re.search(r"the following arguments are required: (.+)$", line):
            remedies.append(
                f"pass {found.group(1)} — `anvilate {command} --help` lists what it takes"
            )
        elif found := re.search(r"invalid choice: '([^']*)' \(choose from (.+)\)$", line):
            # Python 3.12 lists the choices bare and 3.11 and 3.13 quote them.
            choices = [choice.strip().strip("'") for choice in found.group(2).split(",")]
            near = difflib.get_close_matches(found.group(1), choices, n=1)
            remedies.append(
                f"use {near[0]!r} rather than {found.group(1)!r}"
                if near
                else f"use one of {', '.join(choices)}"
            )
        elif found := re.search(r"unrecognized arguments: (.+)$", line):
            remedies.append(
                f"remove {found.group(1)} — `anvilate {command} --help` lists what it takes"
            )
    return tuple(dict.fromkeys(remedies))


def _print_refusal(*, command: str, code: int, diagnostic: str, out) -> None:
    """Write the JSON refusal corresponding to diagnostics already sent to stderr."""
    lines = tuple(line for line in diagnostic.splitlines() if line)
    stated = _STATED_REMEDIES.get() or _derived_remedies(lines, command)
    remedy = (
        " ".join(_as_sentence(each) for each in stated)
        if stated
        else (
            f"Correct the {command} arguments or input document named in diagnostics, then retry."
            if code == EXIT_BAD_REQUEST
            else (
                f"Use a backed command, or implement the capability named by anvilate {command}."
                if code == EXIT_UNBUILT
                else f"Resolve the {command} condition named in diagnostics, then retry."
            )
        )
    )
    print(
        json.dumps(
            refusal_document(
                command,
                exit_code=code,
                diagnostics=lines,
                remedy=remedy,
            ),
            indent=2,
            sort_keys=True,
        ),
        file=out,
    )


def _print_error(*, command: str, diagnostic: str, out) -> None:
    """Write an unexpected defect without making a script parse a traceback."""
    print(
        json.dumps(
            error_document(
                command,
                diagnostic=diagnostic.strip(),
                remedy=(
                    "Retry once; if the error repeats, report this diagnostic as an Anvilate bug."
                ),
            ),
            indent=2,
            sort_keys=True,
        ),
        file=out,
    )


def _mcp_server() -> dict[str, Any]:
    """Whether the MCP server's tool catalog builds and every tool schema stands alone.

    Anvilate's language model is the user's own agent, driving it over MCP, so the server is
    the runtime that matters. Checked in-process: building the catalog and resolving its
    schemas opens no connection.
    """
    from .mcp import catalog_issues, wire_definitions

    issues = catalog_issues()
    unresolved = [
        f"{tool['name']}.{label} -> {ref}"
        for tool in wire_definitions()
        for label in ("inputSchema", "outputSchema")
        # A tool that returns an image publishes no output schema.
        for ref in _external_refs(tool.get(label, {}))
    ]
    if issues or unresolved:
        return {
            "name": "MCP server",
            "status": "fail",
            "detail": "; ".join([*issues, *unresolved])[:500],
            "remedy": "Reinstall Anvilate; a catalog that does not build is a packaging defect.",
        }
    count = len(wire_definitions())
    return {
        "name": "MCP server",
        "status": "pass",
        "detail": (
            f"{count} tools build and every schema they reference is embedded; start it with "
            "`anvilate-mcp` from your agent's MCP configuration."
        ),
        "remedy": None,
    }


def _external_refs(schema: dict[str, Any]) -> list[str]:
    """``$ref``s in ``schema`` that its own ``$defs`` do not carry."""
    from .mcp import _refs

    embedded = set((schema.get("$defs") or {}).keys())
    return sorted(ref for ref in _refs(schema) if not ref.startswith("#") and ref not in embedded)


def _combine(args: argparse.Namespace, *, out, err) -> int:
    """Build one combination document, print it, and write what was asked for."""
    import yaml

    from ._models import parse_yaml
    from .combination import (
        CombinationError,
        build_combination,
        parse_combination,
        render_combination,
        write_step_assembly,
    )
    from .export.gate import ExportRefused, authorize_export
    from .geometry import GeometryUnavailable

    for target in (args.output, args.picture):
        if target is not None and target.exists() and not args.force:
            print(
                f"anvilate combine: output already exists: {target}; pass --force to replace it",
                file=err,
            )
            return EXIT_BAD_REQUEST
    if args.picture is not None and args.picture.suffix.lower() not in (".png", ".svg"):
        print(
            f"anvilate combine: --picture takes a .png or .svg file; got {args.picture}", file=err
        )
        return EXIT_BAD_REQUEST
    if args.ifc_schema is not None and (
        args.output is None or args.output.suffix.lower() != ".ifc"
    ):
        print(
            "anvilate combine: --ifc-schema chooses the schema of an .ifc --output, and none is "
            "named; drop --ifc-schema, or write an .ifc file",
            file=err,
        )
        return EXIT_BAD_REQUEST
    try:
        document = parse_yaml(args.combination.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, yaml.YAMLError) as failure:
        print(f"anvilate combine: {args.combination}: {failure}", file=err)
        return EXIT_BAD_REQUEST
    if not isinstance(document, dict):
        print(f"anvilate combine: {args.combination}: not a combination document", file=err)
        return EXIT_BAD_REQUEST
    if "anvilate_product" in document:
        return _combine_product(args, out=out, err=err)
    try:
        combination = parse_combination(document)
        # Before the build, not after: the kernel import and the placement are the wait,
        # and the count comes from the document that has already been read.
        _progress(err, f"building and placing {len(combination.parts)} parts")
        built = build_combination(combination)
    except GeometryUnavailable as failure:
        print(f"anvilate combine: {failure}", file=err)
        return EXIT_UNBUILT
    except CombinationError as refused:
        print(f"anvilate combine: {args.combination}: {refused}", file=err)
        return EXIT_BAD_REQUEST
    print(built.summary(), file=out)
    print(f"  card: {built.card.status.value.replace('_', ' ')}", file=out)
    for entry in built.card.entries:
        print(f"  {entry.status.value:<14} {entry.name}", file=out)
        print(f"  {'':<14} {entry.detail}", file=out)
    if args.picture is not None:
        image, _width, _height = render_combination(
            built, format=args.picture.suffix.lower().lstrip("."), exploded=args.exploded
        )
        args.picture.write_bytes(image)
        print(f"wrote {args.picture}", file=out)
    if args.output is not None:
        try:
            authorization = authorize_export(built.card, override=args.unvalidated)
        except ExportRefused as refused:
            print(
                f"anvilate combine: {refused.unmet}. Pass --unvalidated to write the assembly "
                "marked unvalidated",
                file=err,
            )
            return EXIT_CODES[built.card.status]
        except ValueError as failure:
            print(f"anvilate combine: {failure}. Remove --unvalidated.", file=err)
            return EXIT_BAD_REQUEST
        if args.output.suffix.lower() == ".ifc":
            from .export.dxf import _atomic_path
            from .export.ifc import combination_ifc_parts, render_ifc

            try:
                data = render_ifc(
                    combination_ifc_parts(built),
                    name=built.name,
                    authorization=authorization,
                    assembly=built.name,
                    schema=args.ifc_schema or "IFC4",
                )
            except ValueError as refused:
                print(f"anvilate combine: {refused}", file=err)
                return EXIT_BAD_REQUEST
            with _atomic_path(args.output) as staging:
                staging.write_bytes(data)
        else:
            write_step_assembly(built, args.output, authorization=authorization)
        print(f"wrote {args.output} ({authorization.status})", file=out)
    return EXIT_CODES[built.card.status]


def _read(args: argparse.Namespace, *, out, err) -> int:
    """Measure one CAD file, or list a folder's engineering files."""
    from .context import ContextError, inventory, read_cad_file, seed_part
    from .refusal import CapabilityUnavailable

    try:
        if args.path.is_dir():
            _progress(err, f"listing the engineering files under {args.path}")
            print(inventory(args.path), file=out)
        else:
            _progress(err, f"measuring {args.path.name}")
            facts = read_cad_file(args.path, unit=args.unit, material=args.material)
            print(facts, file=out)
            seed = seed_part(facts)
            if seed is not None:
                print(f"  {seed}", file=out)
            if args.against is not None:
                from .context import compare_readings

                spec = _load(args.against, err=err, command="read")
                if isinstance(spec, int):
                    return spec
                print(compare_readings(spec, facts), file=out)
    except CapabilityUnavailable as unavailable:
        # Before `ContextError`, which this also is: a reader this install does not have is
        # not a fault in the file. `anvilate interfaces` and `anvilate verify` have always
        # answered 4 and named the install command for the same STEP file.
        print(f"anvilate read: {unavailable}", file=err)
        return EXIT_UNBUILT
    except ContextError as refused:
        print(f"anvilate read: {refused}", file=err)
        return EXIT_BAD_REQUEST
    return EXIT_OK


def _parts(args: argparse.Namespace, *, out, err) -> int:
    """List the element catalog, or print one element's fields and its example spec."""
    import yaml

    from .geometry import GeometryError
    from .patterns import describe_part, describe_parts

    if args.element_type is None:
        catalog = describe_parts()
        width = max(len(part.element_type) for part in catalog)
        for part in catalog:
            mark = "drawn" if part.drawable else "     "
            checked = "" if part.screened else "  (drawn, not checked)"
            print(f"  {part.element_type:<{width}}  {mark}  {part.summary}{checked}", file=out)
        drawn = sum(part.drawable for part in catalog)
        print(
            f"{len(catalog)} elements, {drawn} drawn. `anvilate parts NAME` describes one.",
            file=out,
        )
        return EXIT_OK
    try:
        (part,) = describe_part(args.element_type)
    except GeometryError as refused:
        print(f"anvilate parts: {refused}", file=err)
        return EXIT_BAD_REQUEST
    print(f"{part.element_type}: {part.summary}", file=out)
    if not part.screened:
        print("  drawn, not checked: its exports carry the unvalidated mark", file=out)
    if part.envelope:
        print("  an envelope: where the component goes, not how it is made", file=out)
    if part.outputs:
        print(f"  outputs: {', '.join(part.outputs)}", file=out)

    def listed(title: str, parameters) -> None:
        print(f"  {title}:", file=out)
        for parameter in parameters:
            need = "required" if parameter.required else "optional"
            print(f"    {parameter.name:<24} {need}  {parameter.takes}", file=out)

    listed("fields", part.parameters)
    for name, parameters in part.types.items():
        listed(name, parameters)
    if part.example is not None:
        print("  example spec:", file=out)
        text = yaml.safe_dump(dict(part.example), sort_keys=False, default_flow_style=None)
        for line in text.splitlines():
            print(f"    {line}", file=out)
    return EXIT_OK


def _fea_solver() -> dict[str, Any]:
    """The T3 tier's solver, found the way `run_fea_validation` finds it.

    The user installs CalculiX; Anvilate does not ship it. So a solver that is not there is
    ``optional``, named with its install command, like an extra: the T1 screens run without
    it. One that is configured and refused (another version, a file that is not a program)
    is ``fail``, because the T3 run would refuse the same way and the user can fix it.
    """
    from .fea import SolverError, _SolverMissing, find_solver

    try:
        solver = find_solver()
    except _SolverMissing:
        return {
            "name": "FEA solver",
            "status": "optional",
            "detail": "CalculiX not found; needed only for the T3 FEA tier (run_fea_validation).",
            "remedy": (
                "Install it with `conda install -c conda-forge calculix=2.24`, or name the "
                "executable in ANVILATE_CCX."
            ),
        }
    except SolverError as refused:
        return {
            "name": "FEA solver",
            "status": "fail",
            "detail": f"A CalculiX solver is configured and refused: {refused}",
            "remedy": (
                "Point ANVILATE_CCX at CalculiX 2.24, installed with "
                "`conda install -c conda-forge calculix=2.24`, then run doctor again."
            ),
        }
    return {
        "name": "FEA solver",
        "status": "pass",
        "detail": f"{solver}, admitted for the T3 FEA tier.",
        "remedy": None,
    }


def _doctor(args: argparse.Namespace, *, out, err) -> int:
    """Report each required runtime capability independently and actionably.

    Each stage says it is starting, because this command is the one a user runs when
    something is already wrong and it probes four things that can each be slow: the server,
    the geometry kernel's cold import, the optional extras and the bundled databases. It
    printed nothing until every probe had finished, which on a cold install is seconds of
    silence from the command whose whole job is to say what is working.
    """
    from importlib.metadata import PackageNotFoundError, version

    from .capabilities import capability, install_command, install_remedy, installed
    from .contracts import DOCTOR_RESULT_VERSION
    from .standards import default_standards_resolver

    checks: list[dict[str, Any]] = [_fea_solver(), _mcp_server()]
    _progress(err, "probing the MCP server", done=1, total=_DOCTOR_STAGES)
    _progress(err, "probing the geometry kernel and the viewport", done=2,
              total=_DOCTOR_STAGES)  # fmt: skip
    try:
        from build123d import Box

        from .geometry import BASE_PLATE_PATTERN, BuiltGeometry, render_viewport

        probe = Box(1, 1, 1)
        if not probe.is_valid or len(probe.solids()) != 1:
            raise RuntimeError("the kernel probe did not produce one valid solid")
        viewport = render_viewport(
            BuiltGeometry(
                name="doctor",
                pattern=BASE_PLATE_PATTERN,
                shape=probe,
                faces={},
                dimensions_mm={"width": 1, "depth": 1, "plate_thickness": 1},
            ),
            width_px=64,
        )
        if not viewport.data.startswith(b'<?xml version="1.0"'):
            raise RuntimeError("the viewport probe did not produce an SVG image")
        build123d_version = version("build123d")
        ocp_version = version("cadquery-ocp-novtk")
    except (ImportError, PackageNotFoundError) as failure:
        # The geometry extra is optional: missing, it is reported and the run still passes.
        # Installed and failing its probe is a broken install, which the next branch fails.
        remedy = _as_sentence(install_remedy("geometry"))
        checks.insert(1, {"name": "geometry kernel", "status": "optional",
                          "detail": f"Not installed ({failure}); the core screens without it.",
                          "remedy": remedy})  # fmt: skip
        checks.insert(2, {"name": "viewport prerequisites", "status": "optional",
                          "detail": "Viewport images need the geometry kernel, not installed.",
                          "remedy": remedy})  # fmt: skip
    except RuntimeError as failure:
        checks.insert(
            1,
            {
                "name": "geometry kernel",
                "status": "fail",
                "detail": f"The build123d/OCCT geometry runtime is installed and broken: {failure}",
                "remedy": _as_sentence(
                    f"reinstall it: {install_command('geometry')}, then run doctor again"
                ),
            },
        )
        checks.insert(
            2,
            {
                "name": "viewport prerequisites",
                "status": "fail",
                "detail": (
                    f"Viewport rendering is not ready because geometry is unavailable: {failure}"
                ),
                "remedy": _as_sentence(
                    f"reinstall it: {install_command('geometry')}, then run doctor again"
                ),
            },
        )
    else:
        checks.insert(
            1,
            {
                "name": "geometry kernel",
                "status": "pass",
                "detail": (
                    f"build123d {build123d_version} with cadquery-ocp-novtk {ocp_version} "
                    "produced one valid B-Rep probe solid."
                ),
                "remedy": None,
            },
        )
        checks.insert(
            2,
            {
                "name": "viewport prerequisites",
                "status": "pass",
                "detail": "The deterministic SVG renderer produced a 64 px viewport image.",
                "remedy": None,
            },
        )
    _progress(err, "looking for the optional extras", done=3, total=_DOCTOR_STAGES)
    for extra in ("export", "ifc", "pdf", "mesh"):
        found = capability(extra)
        ready = installed(extra)
        checks.append({
            "name": found.name,
            "status": "pass" if ready else "optional",
            "detail": (f"{found.module} is installed, for {found.purpose}." if ready
                       else f"Not installed; needed only for {found.purpose}."),
            "remedy": None if ready else _as_sentence(install_remedy(extra)),
        })  # fmt: skip
    _progress(err, "reading the bundled databases and any fetched dataset", done=4,
              total=_DOCTOR_STAGES)  # fmt: skip
    resolver = default_standards_resolver()
    material_count = len(resolver.known_materials())
    component_count = len(resolver.known_components())
    # The fetched datasets are part of the same integrity: a cached AISC workbook that no
    # longer verifies turns every W-shape check NOT_EVALUATED, and this is where a user looks.
    from .fetch import IntegrityError, cached_dataset

    fetched, unreadable = [], []
    for name in sorted(_DATASETS):
        try:
            found = cached_dataset(_dataset_recipe(name))
        except IntegrityError:
            unreadable.append(name)
        else:
            fetched.append(f"{name} {'not fetched' if found is None else 'cached'}")
    checks.append(
        {
            "name": "database integrity",
            "status": "fail" if unreadable else "pass",
            "detail": (
                f"Loaded {material_count} material and {component_count} component designations "
                "from the bundled standards databases. Fetched datasets: "
                + ", ".join(fetched + [f"{name} unreadable" for name in unreadable])
                + "."
            ),
            "remedy": (
                "Run `anvilate fetch` to see why, delete the named cache files, and fetch again "
                + " ".join(f"with `anvilate fetch {name} --consent`." for name in unreadable)
                if unreadable
                else None
            ),
        }
    )
    status = "fail" if any(check["status"] == "fail" for check in checks) else "pass"
    if args.format == "json":
        print(
            json.dumps(
                machine_document(
                    "doctor",
                    {
                        "result_version": DOCTOR_RESULT_VERSION,
                        "status": status,
                        "checks": checks,
                    },
                ),
                indent=2,
                sort_keys=True,
            ),
            file=out,
        )
    else:
        print(f"doctor: {status.upper()}", file=out)
        for check in checks:
            shown = check["status"].replace("_", " ")
            print(f"  {shown:<11}  {check['name']}: {check['detail']}", file=out)
            if check["remedy"]:
                # Nothing fixes a capability that is not built; what is said is what to do
                # without it.
                label = "fix" if check["status"] == "fail" else "note"
                print(f"               {label}: {check['remedy']}", file=out)
    return EXIT_OK if status == "pass" else EXIT_FAILED


#: What `doctor` probes, in order, and so the denominator of its progress lines. A count
#: and not a list: the stages are written out at their own call sites, where the work is.
_DOCTOR_STAGES = 4

# The datasets `anvilate fetch` names, each a recipe the library already uses. A test
# requires every `DatasetRecipe` in the package to be listed, so a new one cannot ship with
# no way for a user to consent to it outside Python.
_DATASETS = {
    "aisc-shapes": ("anvilate.standards.profiles", "AISC_SHAPES_V16"),
    "muse-index": ("anvilate.specbench", "MUSE_CASE_INDEX"),
}


def _dataset_recipe(name: str):
    from importlib import import_module

    module, attribute = _DATASETS[name]
    return getattr(import_module(module), attribute)


def _at_a_terminal() -> bool:
    """Whether a person could be typing: both ends of this process are a terminal."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def _confirm(args: argparse.Namespace, *, out, err) -> int:
    """``confirm``: the terminal channel for a person-only confirmation of agent readings.

    The handle names a screening or a build the MCP server published, so the person sees the
    exact values the agent sent, read from the subject store. Each confirmed value is recorded
    as typed at an interactive terminal, keyed by the value and the file it was read from, so
    the server's next call finds it. The command refuses to run without a terminal: an agent
    running it through a pipe is the case this channel exists to tell apart.
    """
    from datetime import date

    from .confirmation import (
        ConfirmationChannel,
        ConfirmationRecord,
        PersonOnlyConfirmation,
        _value_in,
        apply_confirmations,
        draft_value_subject,
        record_confirmation,
    )
    from .spec import parse_spec
    from .store import UnknownSubject, subject_store

    if not _at_a_terminal():
        print(
            "anvilate confirm: this runs only at an interactive terminal, because a "
            "confirmation is the person's. Run it yourself in a terminal, or write a "
            "confirmation file in the MCP server's output folder",
            file=err,
        )
        return EXIT_BAD_REQUEST
    try:
        record = subject_store().resolve(args.subject)
        spec = parse_spec(record["spec"] if "spec" in record else record)
    except (UnknownSubject, ValueError, TypeError, KeyError) as unknown:
        print(f"anvilate confirm: {unknown.args[0] if unknown.args else unknown}", file=err)
        return EXIT_BAD_REQUEST
    spec = apply_confirmations(spec)
    waiting = [s for s in spec.sources if s.origin == "agent_read" and s.confirmed_by is None]
    if not waiting:
        print(f"{spec.name}: no value read by an agent is waiting for a confirmation", file=out)
        return EXIT_OK
    document = spec.model_dump(mode="json")
    print(
        f"{spec.name}: {len(waiting)} value(s) an agent read from a file. Confirm a value only "
        "if you have checked it against the file yourself.",
        file=out,
    )
    name = input("Your name: ").strip()
    if not name:
        print("anvilate confirm: a confirmation names the person; nothing recorded", file=err)
        return EXIT_NOT_EVALUATED
    confirmed = 0
    for source in waiting:
        where = f", {source.locator}" if source.locator else ""
        value = _value_in(document, source.field)
        shown = (
            f"{value['magnitude']} {value['unit']}"
            if isinstance(value, dict) and {"magnitude", "unit"} <= set(value)
            else value
        )
        print(f"  {source.field} = {shown}, read from {source.file}{where}", file=out)
        if input("  Is this value correct? Type yes to confirm: ").strip().lower() != "yes":
            print("  left as a draft", file=out)
            continue
        record_confirmation(
            ConfirmationRecord(
                confirms=PersonOnlyConfirmation.DRAFT_VALUE,
                subject=draft_value_subject(spec, source.field),
                person=name[:200],
                on=date.today(),
                via=ConfirmationChannel.TERMINAL,
            )
        )
        confirmed += 1
        print(f"  confirmed by {name[:200]} at this terminal", file=out)
    print(f"{confirmed} of {len(waiting)} confirmed", file=out)
    return EXIT_OK if confirmed == len(waiting) else EXIT_NOT_EVALUATED


def _fetch(args: argparse.Namespace, *, out, err) -> int:
    """``fetch``: the user-facing consent the standards-data fetch-on-first-use rule asks for.

    The library cannot ask a person, so :func:`anvilate.fetch.fetch_dataset` takes consent
    as an argument. Until this command, a refusal for an unfetched AISC shape told a shell
    or MCP user to call that function from Python. The date recorded is today's: the CLI
    is the caller the library leaves the clock to.
    """
    from datetime import date

    from .fetch import (
        ConsentRequired,
        IntegrityError,
        attribution,
        cache_root,
        cached_dataset,
        fetch_dataset,
    )

    if args.dataset is None and args.consent:
        print(
            "anvilate fetch: --consent agrees to one named download, and none was named. "
            f"Choose one of {', '.join(sorted(_DATASETS))}",
            file=err,
        )
        _state_remedies(("run `anvilate fetch` to see each dataset, then name one",))
        return EXIT_BAD_REQUEST
    if args.dataset is None:
        rows = []
        for name in sorted(_DATASETS):
            recipe = _dataset_recipe(name)
            try:
                found = cached_dataset(recipe)
            except IntegrityError as unreadable:
                state, retrieved, problem = "unreadable", None, str(unreadable)
            else:
                state = "not_fetched" if found is None else "cached"
                retrieved = None if found is None else found[1].retrieved
                problem = None
            rows.append(
                {
                    "dataset": name,
                    "state": state,
                    "retrieved": retrieved,
                    "problem": problem,
                    "source": recipe.source,
                    "license": recipe.license,
                    "url": recipe.url,
                    "sha256": recipe.sha256,
                    "redistributable": recipe.redistributable,
                }
            )
        if args.format == "json":
            document = machine_document("fetch", {"cache": str(cache_root()), "datasets": rows})
            print(json.dumps(document, indent=2, sort_keys=True), file=out)
        else:
            print(f"datasets (cache: {cache_root()})", file=out)
            for row in rows:
                print(f"  {row['dataset']}: {row['state'].replace('_', ' ')}", file=out)
                print(f"    {row['source']}, {row['license']}", file=out)
                print(f"    {row['url']}", file=out)
                if row["problem"]:
                    print(f"    problem: {row['problem']}", file=out)
        return EXIT_OK

    recipe = _dataset_recipe(args.dataset)
    try:
        already = cached_dataset(recipe) is not None
        path, provenance = fetch_dataset(
            recipe, retrieved=date.today().isoformat(), consent=args.consent
        )
    except ConsentRequired:
        shipping = "" if recipe.redistributable else "; it is kept on this machine, never shipped"
        print(
            f"anvilate fetch: {args.dataset} is not cached. It would be downloaded from "
            f"{recipe.url} ({recipe.source}, {recipe.license}{shipping}). Nothing is "
            "downloaded without your agreement",
            file=err,
        )
        _state_remedies((f"run `anvilate fetch {args.dataset} --consent` to agree",))
        return EXIT_BAD_REQUEST
    except IntegrityError as failure:
        print(f"anvilate fetch: {args.dataset}: {failure}", file=err)
        return EXIT_FAILED
    except OSError as failure:
        # A file error names its path; a network error does not. They have different
        # remedies, and a cache directory that cannot be written was reported as a download
        # that failed.
        if getattr(failure, "filename", None):
            print(
                f"anvilate fetch: could not write {args.dataset} into the cache at "
                f"{cache_root()} ({failure.strerror or failure}); nothing was cached. Set "
                "ANVILATE_DATA_HOME to a writable directory",
                file=err,
            )
        else:
            print(
                f"anvilate fetch: could not download {args.dataset} from {recipe.url} "
                f"({failure}); nothing was cached",
                file=err,
            )
        return EXIT_FAILED
    if args.format == "json":
        document = machine_document(
            "fetch",
            {
                "dataset": args.dataset,
                "fetched": not already,
                "path": str(path),
                "attribution": attribution(provenance),
                "provenance": provenance.model_dump(mode="json"),
            },
        )
        print(json.dumps(document, indent=2, sort_keys=True), file=out)
    else:
        verb = "already cached" if already else "fetched and verified"
        print(f"{args.dataset}: {verb} at {path}", file=out)
        print(f"  {attribution(provenance)}", file=out)
    return EXIT_OK


def _diff(args: argparse.Namespace, *, out, err) -> int:
    """``diff``, for the half of it a spec change alone can answer.

    `headless-automation` asks `diff` to "compare two builds of a part **(or a spec
    change)** and report mass/volume/CG deltas, changed-dimension summary, and
    validation-verdict changes". The parenthesis is the whole of what is possible without a
    geometry kernel, and it is the half a merge gate actually reads: the scenario is a
    commit that changes a shared pattern and makes a downstream part fail.

    **The exit code is about what got worse, not about the new card.** A part that was
    already failing and still fails has not regressed, and a diff that failed the build for
    it would fail every build until somebody fixed an unrelated part. So the code is the
    worst *new* status among checks that moved for the worse, and zero when none did.

    The geometry half is named in the output rather than omitted, for the same reason the
    unbuilt commands are named rather than left unknown: a reader who sees no mass delta
    should be told there is none to be had, not left to wonder whether the mass was equal.
    """
    modules = _modules(args, err=err, command="diff")
    if isinstance(modules, int):
        return modules
    from .screening import screen_spec

    loaded = _load_all([args.before, args.after], err=err, command="diff")
    if isinstance(loaded, int):
        return loaded
    cards, names = [], []
    for _path, spec in loaded:
        cards.append(screen_spec(spec, **_with_modules(modules)))
        names.append(spec)

    before_card, after_card = cards
    before_spec, after_spec = names
    document = _diff_document(
        before_spec,
        after_spec,
        before_card,
        after_card,
        before_path=args.before,
        after_path=args.after,
    )
    if args.format == "json":
        print(
            json.dumps(machine_document("diff", document), indent=2, sort_keys=True),
            file=out,
        )
    else:
        print(_render_diff(document), file=out)

    regressions = _regressions(before_card, after_card)
    for name, was, now in regressions:
        print(f"anvilate diff: {name}: {was.value} → {now.value}", file=err)
    # The card's own verdict, which no per-check comparison can see. A revision that renames
    # the element deletes every check by name and adds a not-evaluated gap in their place:
    # nothing "moved for the worse", and the part went from screened to unscreened. A
    # different set of checks is not a worse set — that decision stands — but a different
    # verdict is a worse verdict, and the roll-up is defined for exactly this comparison.
    #
    # `_moved_for_the_worse`, not `_BLOCKING_ORDER` directly: this line used the blocking
    # order, which sorts FAIL above NOT_EVALUATED because a failure is the thing to look at
    # first — so it read `fail → not_evaluated` as an improvement and exited 0 over a change
    # that deleted the failing checks. Deleting the element does it, and so does deleting the
    # constraint they are judged against.
    worse = _moved_for_the_worse(before_card.status, after_card.status)
    if worse:
        print(
            f"anvilate diff: the card: {before_card.status.value} → {after_card.status.value}",
            file=err,
        )
    # Off the document rather than recomputed beside it. `regression.status` is the one
    # conclusion a consumer cannot rebuild from the rest of the payload without
    # reimplementing `_moved_for_the_worse`, and an exit code computed separately from the
    # number the payload publishes is two answers to one question.
    regressed_to = document["regression"]["status"]
    return EXIT_OK if regressed_to is None else EXIT_CODES[CheckStatus(regressed_to)]


def _moved_for_the_worse(was: CheckStatus, now: CheckStatus) -> bool:
    """Did this verdict get worse? Which is not the question ``_BLOCKING_ORDER`` answers.

    That list ranks how hard a verdict *blocks* — a FAIL is the thing to look at before a
    NOT_EVALUATED, so it sorts above it — and the diff read it as an ordering of badness. On
    that reading ``fail → not_evaluated`` is an **improvement**, and `anvilate diff` exited 0,
    "nothing regressed", over a change that deleted two failing checks and left the tier
    unevaluated. Its own rendering said ``- padeye net tension: removed (was fail)`` three
    lines above the exit code that contradicted it. Deleting the thing being checked is the
    way to silence a failing gate, so it is the one change a gate must never call an
    improvement.

    So a verdict that becomes NOT_EVALUATED is a regression from anything else. "A screen that
    could not run is not a screen that passed" is this library's rule, and this is the rest of
    it: nor is it a screen that improved on one that failed. Going from a known failure to not
    knowing loses the check. Everything else is the blocking order, which is right for the
    comparisons that stay inside the screened statuses.

    **FAIL and NOT_EVALUATED are therefore incomparable, and that is the point.** Both
    directions between them are reported: one loses the check, the other reveals a failure, and
    neither is an improvement. No single ordering of the five statuses can say that, which is
    how a list built to rank blocking urgency came to be read as a scale of badness.

    ``OUT_OF_DEPTH`` is the same rule stated once more, for a check that stops running because
    the document deferred it. A deliberate deferral is an honest answer and it is not an
    improvement on a check that ran: `fail → out_of_depth` silences a failing gate exactly as
    `fail → not_evaluated` does, and by declaring a depth rather than by deleting an element.
    Nor is `not_evaluated → out_of_depth` an improvement — the check still does not run, and a
    revision that only relabels why must not report progress. The one ordered pair is
    `out_of_depth → pass`, which is a check that now runs and passes.
    """
    if was is now:
        return False
    if was in _RAN and now not in _RAN:
        return True  # the check stopped producing a verdict, however deliberately
    if was not in _RAN and now not in _RAN:
        return True  # it still does not run; relabelling why is not progress
    return _BLOCKING_ORDER.index(now) > _BLOCKING_ORDER.index(was)


def _regressions(before: Scorecard, after: Scorecard):
    """Checks whose status moved for the worse, by name.

    A check present in only one card is not a regression *or* an improvement — it is a
    different set of checks — and it is reported in the rendering as added or removed
    rather than silently counted as either.
    """
    was = {entry.name: entry.status for entry in before.entries}
    return [
        (entry.name, was[entry.name], entry.status)
        for entry in after.entries
        if entry.name in was and _moved_for_the_worse(was[entry.name], entry.status)
    ]


#: How many decimals a safety factor is shown to, everywhere this tool prints one.
#:
#: The comparison below is made at this precision rather than on the raw floats, so the
#: command never reports a move a reader cannot see in the figures it is shown — and never
#: stays silent about one they can.
_MARGIN_DECIMALS = 2


def _margin_move(was: ScorecardEntry, now: ScorecardEntry) -> dict[str, Any] | None:
    """The safety factor's movement between two revisions of one check, or ``None``.

    ``None`` for a check that carries no safety factor on either side — a resolution, a
    classification, a tier that did not run — and for one whose figure is the same to the
    decimals it is printed with.
    """
    before, after = was.safety_factor, now.safety_factor
    if before is None and after is None:
        return None
    shown = (
        None if before is None else round(before, _MARGIN_DECIMALS),
        None if after is None else round(after, _MARGIN_DECIMALS),
    )
    if shown[0] == shown[1]:
        return None
    return {"before": before, "after": after, "worse": _margin_is_worse(before, after)}


def _margin_is_worse(before: float | None, after: float | None) -> bool:
    """Whether the margin moved toward its limit. A check that gained or lost one moved.

    Reported rather than graded: it does not reach the exit code. See the `margin` branch in
    :func:`_diff_document` for why.
    """
    if before is None or after is None:
        return True
    return after < before


def _diff_document(
    before_spec,
    after_spec,
    before: Scorecard,
    after: Scorecard,
    *,
    before_path: Path,
    after_path: Path,
) -> dict[str, Any]:
    """The comparison itself, as data, before anybody has decided how to print it.

    Both renderings and the exit code come off this one structure. The text rendering used
    to *be* the comparison — the sections were built as strings, and the exit code was
    computed a second time, separately, from the cards — so a machine-readable diff written
    as a second renderer would have been a second implementation of "what moved", free to
    disagree with the first. A merge gate reads `diff`, and the thing it reads has to be the
    thing the human reviewer is shown.

    Every key is present on every run, including the sections with nothing in them. A shape
    that changes with the content is a shape every caller has to branch on, and the branch is
    wrong the first time a comparison happens to be empty — the same rule `check --format
    json` follows about `governing`, and the reason the text rendering prints ``GEOMETRY``
    even though it has nothing to say under it.
    """
    import difflib

    from .spec import dump_spec_yaml

    changed = [
        line
        for line in difflib.unified_diff(
            dump_spec_yaml(before_spec).splitlines(),
            dump_spec_yaml(after_spec).splitlines(),
            lineterm="",
            n=0,
        )
        if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
    ]

    was = {entry.name: entry for entry in before.entries}
    now = {entry.name: entry for entry in after.entries}
    moved: list[dict[str, Any]] = []
    for name in sorted(set(was) | set(now)):
        if name not in now:
            # Removed and added are `worse: false` deliberately. A different set of checks
            # is not a worse set, and the exit code has never claimed otherwise; what makes
            # a deletion visible is the card's own verdict below, which cannot be deleted.
            moved.append(
                {
                    "name": name,
                    "change": "removed",
                    "before": was[name].status.value,
                    "after": None,
                    "detail": None,
                    "margin": None,
                    "worse": False,
                }
            )
        elif name not in was:
            moved.append(
                {
                    "name": name,
                    "change": "added",
                    "before": None,
                    "after": now[name].status.value,
                    "detail": now[name].detail,
                    "margin": None,
                    "worse": False,
                }
            )
        elif was[name].status is not now[name].status:
            moved.append(
                {
                    "name": name,
                    "change": "moved",
                    "before": was[name].status.value,
                    "after": now[name].status.value,
                    "detail": now[name].detail,
                    "margin": _margin_move(was[name], now[name]),
                    "worse": _moved_for_the_worse(was[name].status, now[name].status),
                }
            )
        elif (margin := _margin_move(was[name], now[name])) is not None:
            # A check whose verdict held and whose margin moved. Cutting a padeye from 20 mm
            # to 12 mm took its pin bearing from 3.33 to exactly its required 2.00, and this
            # command — whose whole job is telling an engineer what a revision did — answered
            # `no verdict changed / (3 unchanged)`. "Unchanged" was true about the verdict
            # and false about the check.
            #
            # `worse` stays False, deliberately. The exit code is a verdict contract a merge
            # gate reads, and a margin that moved inside its band has not regressed; making
            # this exit non-zero would fail every ordinary revision. It is reported, not
            # graded.
            moved.append(
                {
                    "name": name,
                    "change": "margin",
                    "before": was[name].status.value,
                    "after": now[name].status.value,
                    "detail": now[name].detail,
                    "margin": margin,
                    "worse": False,
                }
            )

    verdict_worse = _moved_for_the_worse(before.status, after.status)
    # The worst status anything regressed *to*, which is what the exit code is. `max` over
    # the exit severity rather than over the statuses: `fail` and `not_evaluated` are
    # incomparable as verdicts, but the codes they exit with are ordered, and it is the code
    # this line has to pick.
    regressed_to = [entry["after"] for entry in moved if entry["worse"]]
    if verdict_worse:
        regressed_to.append(after.status.value)
    return {
        "before": {
            "path": str(before_path),
            "name": before_spec.name,
            "status": before.status.value,
        },
        "after": {
            "path": str(after_path),
            "name": after_spec.name,
            "status": after.status.value,
        },
        "spec": {"changed": bool(changed), "lines": changed},
        "verdict": {
            "before": before.status.value,
            "after": after.status.value,
            "worse": verdict_worse,
        },
        "checks": {
            "moved": moved,
            "unchanged": sum(
                1
                for name in set(was) & set(now)
                if was[name].status is now[name].status
                and _margin_move(was[name], now[name]) is None
            ),
        },
        "geometry": {"compared": False, "reason": _DIFF_NEEDS_GEOMETRY},
        "regression": {
            "regressed": bool(regressed_to),
            "status": (
                None
                if not regressed_to
                else max(
                    regressed_to, key=lambda s: _EXIT_SEVERITY.index(EXIT_CODES[CheckStatus(s)])
                )
            ),
        },
    }


def _margin_figure(value: float | None) -> str:
    """A safety factor for the diff line, or the word for a check that carries none."""
    return "none" if value is None else f"{value:.{_MARGIN_DECIMALS}f}"


# What a candidate's id says it is, and the flag that accepted that kind before `--accept`
# took them all. A hole pattern's id starts `pattern-` and is `--accept`'s own.
_ACCEPTED_BY_ID = {
    "contact-": "accept_contact",
    "cylindrical-mate-": "accept_mate",
    "planar-gap-": "accept_gap",
}
_LIMITS = ("min-contact-area", "min-engagement", "basic-size", "min-gap", "max-gap")


def _one_accept_and_one_limit(args: argparse.Namespace, *, err) -> int | None:
    """Read ``--accept ID`` and ``--limit NAME=QUANTITY`` into the flags they stand for.

    One flag accepts any candidate, because the id already says which kind it is, and one
    flag states any limit. The flag per kind and per limit stay one release and mean the
    same; saying one thing both ways is refused rather than settled by whichever is read
    last.
    """
    for prefix, older in _ACCEPTED_BY_ID.items():
        if args.accept is not None and args.accept.startswith(prefix):
            flag = "--" + older.replace("_", "-")
            if getattr(args, older) is not None:
                print(
                    f"anvilate interfaces: --accept {args.accept} and {flag} both name a "
                    "candidate to accept; give one",
                    file=err,
                )
                return EXIT_BAD_REQUEST
            setattr(args, older, args.accept)
            args.accept = None
    for stated in args.limit or ():
        name, equals, quantity = stated.partition("=")
        if not equals or not quantity.strip() or name not in _LIMITS:
            print(
                f"anvilate interfaces: --limit takes NAME=QUANTITY, such as "
                f"--limit min-gap='0.5 mm', and NAME is one of {', '.join(_LIMITS)}; "
                f"got {stated!r}",
                file=err,
            )
            return EXIT_BAD_REQUEST
        older = name.replace("-", "_")
        if getattr(args, older) is not None:
            print(
                f"anvilate interfaces: {name} is stated twice; give it once, as "
                f"--limit {name}=QUANTITY",
                file=err,
            )
            return EXIT_BAD_REQUEST
        setattr(args, older, quantity.strip())
    return None


def _interfaces(args: argparse.Namespace, *, out, err) -> int:
    """Inspect one local STEP file for measured, unconfirmed mating interfaces."""
    from .geometry import (
        GeometryError,
        GeometryUnavailable,
        _assembly_interface_scorecard,
        _interference_scorecard,
        check_cylindrical_mate_engagement,
        check_cylindrical_mate_fit,
        check_planar_contact_area,
        check_planar_gap_clearance,
        confirm_cylindrical_mate,
        confirm_planar_contact,
        confirm_planar_gap,
        confirm_step_interface,
        detect_step_interfaces,
    )

    refused = _one_accept_and_one_limit(args, err=err)
    if refused is not None:
        return refused
    pattern_acceptance = {
        "--accept": args.accept,
        "--name": args.name,
        "--mating-plane": args.mating_plane,
        "--confirmed-by": args.confirmed_by,
    }
    pattern_supplied = {option for option, value in pattern_acceptance.items() if value is not None}
    acceptance_modes = {
        "--accept": args.accept,
        "--accept-contact": args.accept_contact,
        "--accept-mate": args.accept_mate,
        "--accept-gap": args.accept_gap,
    }
    supplied_modes = [option for option, value in acceptance_modes.items() if value is not None]
    if len(supplied_modes) > 1:
        print(
            "anvilate interfaces: --accept, --accept-contact, --accept-mate, and "
            "--accept-gap are mutually exclusive",
            file=err,
        )
        return EXIT_BAD_REQUEST
    if (args.fit is not None or args.basic_size is not None) and args.accept_mate is None:
        print("anvilate interfaces: --fit and --basic-size require --accept-mate", file=err)
        return EXIT_BAD_REQUEST
    if args.accept_contact is not None:
        contact_acceptance = {
            "--accept-contact": args.accept_contact,
            "--name": args.name,
            "--confirmed-by": args.confirmed_by,
        }
        contact_supplied = {
            option for option, value in contact_acceptance.items() if value is not None
        }
        if len(contact_supplied) != len(contact_acceptance):
            missing = ", ".join(
                option for option in contact_acceptance if option not in contact_supplied
            )
            print(
                "anvilate interfaces: accepting a contact requires --accept-contact, --name, "
                f"and --confirmed-by; missing {missing}",
                file=err,
            )
            return EXIT_BAD_REQUEST
        if args.mating_plane is not None:
            print("anvilate interfaces: --mating-plane requires --accept", file=err)
            return EXIT_BAD_REQUEST
    elif args.accept_mate is not None:
        mate_acceptance = {
            "--accept-mate": args.accept_mate,
            "--name": args.name,
            "--confirmed-by": args.confirmed_by,
        }
        mate_supplied = {option for option, value in mate_acceptance.items() if value is not None}
        if len(mate_supplied) != len(mate_acceptance):
            missing = ", ".join(option for option in mate_acceptance if option not in mate_supplied)
            print(
                "anvilate interfaces: accepting a cylindrical mate requires --accept-mate, "
                f"--name, and --confirmed-by; missing {missing}",
                file=err,
            )
            return EXIT_BAD_REQUEST
        if args.mating_plane is not None:
            print("anvilate interfaces: --mating-plane requires --accept", file=err)
            return EXIT_BAD_REQUEST
    elif args.accept_gap is not None:
        gap_acceptance = {
            "--accept-gap": args.accept_gap,
            "--name": args.name,
            "--confirmed-by": args.confirmed_by,
        }
        gap_supplied = {option for option, value in gap_acceptance.items() if value is not None}
        if len(gap_supplied) != len(gap_acceptance):
            missing = ", ".join(option for option in gap_acceptance if option not in gap_supplied)
            print(
                "anvilate interfaces: accepting a planar gap requires --accept-gap, --name, "
                f"and --confirmed-by; missing {missing}",
                file=err,
            )
            return EXIT_BAD_REQUEST
        if args.mating_plane is not None:
            print("anvilate interfaces: --mating-plane requires --accept", file=err)
            return EXIT_BAD_REQUEST
    elif pattern_supplied and len(pattern_supplied) != len(pattern_acceptance):
        missing = ", ".join(
            option for option in pattern_acceptance if option not in pattern_supplied
        )
        print(
            "anvilate interfaces: accepting a candidate requires --accept, --name, "
            f"--mating-plane, and --confirmed-by; missing {missing}",
            file=err,
        )
        return EXIT_BAD_REQUEST
    if args.locator is not None and args.accept is None:
        print("anvilate interfaces: --locator requires --accept", file=err)
        return EXIT_BAD_REQUEST
    fit_acceptance = {"--fit": args.fit, "--basic-size": args.basic_size}
    fit_supplied = {option for option, value in fit_acceptance.items() if value is not None}
    if fit_supplied:
        if len(fit_supplied) != len(fit_acceptance):
            missing = ", ".join(option for option in fit_acceptance if option not in fit_supplied)
            print(
                "anvilate interfaces: a fit check requires --fit and --basic-size; "
                f"missing {missing}",
                file=err,
            )
            return EXIT_BAD_REQUEST
    contact_check_acceptance = {
        "--min-contact-area": args.min_contact_area,
        "--requirement": args.requirement,
    }
    contact_check_supplied = {
        option for option, value in contact_check_acceptance.items() if value is not None
    }
    if args.accept_contact is not None or args.min_contact_area is not None:
        if contact_check_supplied:
            if args.accept_contact is None:
                print(
                    "anvilate interfaces: --min-contact-area and --requirement require "
                    "--accept-contact",
                    file=err,
                )
                return EXIT_BAD_REQUEST
            if len(contact_check_supplied) != len(contact_check_acceptance):
                missing = ", ".join(
                    option
                    for option in contact_check_acceptance
                    if option not in contact_check_supplied
                )
                print(
                    "anvilate interfaces: a contact-area check requires --min-contact-area "
                    f"and --requirement; missing {missing}",
                    file=err,
                )
                return EXIT_BAD_REQUEST
    engagement_check_acceptance = {
        "--min-engagement": args.min_engagement,
        "--requirement": args.requirement,
    }
    engagement_check_supplied = {
        option for option, value in engagement_check_acceptance.items() if value is not None
    }
    if args.accept_mate is not None or args.min_engagement is not None:
        if engagement_check_supplied:
            if args.accept_mate is None:
                print(
                    "anvilate interfaces: --min-engagement and --requirement require --accept-mate",
                    file=err,
                )
                return EXIT_BAD_REQUEST
            if len(engagement_check_supplied) != len(engagement_check_acceptance):
                missing = ", ".join(
                    option
                    for option in engagement_check_acceptance
                    if option not in engagement_check_supplied
                )
                print(
                    "anvilate interfaces: an engagement check requires --min-engagement "
                    f"and --requirement; missing {missing}",
                    file=err,
                )
                return EXIT_BAD_REQUEST
    gap_check_acceptance = {
        "--min-gap": args.min_gap,
        "--max-gap": args.max_gap,
        "--requirement": args.requirement,
    }
    gap_check_supplied = {
        option for option, value in gap_check_acceptance.items() if value is not None
    }
    if args.accept_gap is not None or args.min_gap is not None or args.max_gap is not None:
        if gap_check_supplied:
            if args.accept_gap is None:
                print(
                    "anvilate interfaces: gap limits and --requirement require --accept-gap",
                    file=err,
                )
                return EXIT_BAD_REQUEST
            if len(gap_check_supplied) != len(gap_check_acceptance):
                missing = ", ".join(
                    option for option in gap_check_acceptance if option not in gap_check_supplied
                )
                print(
                    "anvilate interfaces: a gap check requires --min-gap, --max-gap, and "
                    f"--requirement; missing {missing}",
                    file=err,
                )
                return EXIT_BAD_REQUEST
    if (
        args.requirement is not None
        and args.accept_contact is None
        and args.accept_mate is None
        and args.accept_gap is None
    ):
        print(
            "anvilate interfaces: --requirement requires --accept-contact, --accept-mate, "
            "or --accept-gap",
            file=err,
        )
        return EXIT_BAD_REQUEST

    try:
        detected = detect_step_interfaces(args.step)
        if args.solid is not None:
            solid_ids = sorted(
                {face.solid_id for face in detected.planar_faces if face.solid_id is not None}
            )
            if args.solid not in solid_ids:
                if solid_ids:
                    available = ", ".join(solid_ids)
                    raise GeometryError(
                        f"solid candidate {args.solid!r} was not found; available: {available}",
                        action="select",
                        subject=f"the --solid candidate {args.solid!r}",
                        source=f"the detected solid IDs in STEP file {args.step}",
                    )
                raise GeometryError(
                    "this STEP contains one solid and exposes no solid ID; omit --solid",
                    action="omit",
                    subject=f"--solid {args.solid!r} for the single-solid STEP file",
                    source="the unambiguous single solid detected in the input STEP file",
                )
            related_interferences = tuple(
                candidate
                for candidate in detected.solid_interferences
                if args.solid in {candidate.first_solid_id, candidate.second_solid_id}
            )
            detected = detected.model_copy(
                update={
                    "solids": tuple(solid for solid in detected.solids if solid.id == args.solid),
                    "planar_contacts": tuple(
                        contact
                        for contact in detected.planar_contacts
                        if args.solid in {contact.first_solid_id, contact.second_solid_id}
                    ),
                    "planar_gaps": tuple(
                        gap
                        for gap in detected.planar_gaps
                        if args.solid in {gap.first_solid_id, gap.second_solid_id}
                    ),
                    "cylindrical_mates": tuple(
                        mate
                        for mate in detected.cylindrical_mates
                        if args.solid in {mate.bore_solid_id, mate.shaft_solid_id}
                    ),
                    "solid_interferences": related_interferences,
                    "interference_scorecard": _interference_scorecard(
                        related_interferences, pair_count=len(detected.solids) - 1
                    ),
                    "planar_faces": tuple(
                        face for face in detected.planar_faces if face.solid_id == args.solid
                    ),
                }
            )
        accepted = None
        accepted_contact = None
        accepted_mate = None
        accepted_gap = None
        contact_check = None
        engagement_check = None
        fit_check = None
        gap_check = None
        if args.accept is not None:
            accepted = confirm_step_interface(
                detected,
                pattern_id=args.accept,
                name=args.name,
                mating_plane=args.mating_plane,
                confirmed_by=args.confirmed_by,
                locating_feature_id=args.locator,
            )
        elif args.accept_contact is not None:
            accepted_contact = confirm_planar_contact(
                detected,
                contact_id=args.accept_contact,
                name=args.name,
                confirmed_by=args.confirmed_by,
            )
            if args.min_contact_area is not None:
                try:
                    contact_check = check_planar_contact_area(
                        accepted_contact,
                        minimum_overlap_area=Quantity.parse(args.min_contact_area),
                        reference=args.requirement,
                    )
                except ValueError as failure:
                    raise GeometryError(
                        str(failure),
                        action="correct",
                        subject=f"the --min-contact-area value {args.min_contact_area!r}",
                        source="an area quantity from the cited --requirement",
                    ) from failure
        elif args.accept_mate is not None:
            accepted_mate = confirm_cylindrical_mate(
                detected,
                mate_id=args.accept_mate,
                name=args.name,
                confirmed_by=args.confirmed_by,
            )
            if args.min_engagement is not None:
                try:
                    engagement_check = check_cylindrical_mate_engagement(
                        accepted_mate,
                        minimum_engagement=Quantity.parse(args.min_engagement),
                        reference=args.requirement,
                    )
                except ValueError as failure:
                    raise GeometryError(
                        str(failure),
                        action="correct",
                        subject=f"the --min-engagement value {args.min_engagement!r}",
                        source="a length quantity from the cited --requirement",
                    ) from failure
            if args.fit is not None:
                try:
                    basic_size = Quantity.parse(args.basic_size)
                    fit_check = check_cylindrical_mate_fit(
                        accepted_mate,
                        basic_size=basic_size,
                        designation=args.fit,
                    )
                except ValueError as failure:
                    raise GeometryError(
                        str(failure),
                        action="correct",
                        subject="the --basic-size and --fit values",
                        source="an ISO 286 basic size and encoded fit designation",
                    ) from failure
        elif args.accept_gap is not None:
            accepted_gap = confirm_planar_gap(
                detected,
                gap_id=args.accept_gap,
                name=args.name,
                confirmed_by=args.confirmed_by,
            )
            if args.min_gap is not None:
                try:
                    gap_check = check_planar_gap_clearance(
                        accepted_gap,
                        minimum_gap=Quantity.parse(args.min_gap),
                        maximum_gap=Quantity.parse(args.max_gap),
                        reference=args.requirement,
                    )
                except ValueError as failure:
                    raise GeometryError(
                        str(failure),
                        action="correct",
                        subject="the --min-gap and --max-gap values",
                        source="ordered length limits from the cited --requirement",
                    ) from failure
        assembly_scorecard = (
            None
            if detected.interference_scorecard is None
            else _assembly_interface_scorecard(
                detected,
                contact_check=contact_check,
                engagement_check=engagement_check,
                fit_check=fit_check,
                gap_check=gap_check,
            )
        )
    except GeometryUnavailable as failure:
        print(f"anvilate interfaces: {failure}", file=err)
        return EXIT_UNBUILT
    except GeometryError as failure:
        print(f"anvilate interfaces: {failure}", file=err)
        return EXIT_BAD_REQUEST
    result_code = EXIT_OK if assembly_scorecard is None else EXIT_CODES[assembly_scorecard.status]
    if args.format == "json":
        document = {
            "path": str(args.step),
            "candidates": detected.model_dump(mode="json", exclude_unset=True),
        }
        if accepted is not None:
            document["accepted"] = accepted.model_dump(mode="json", exclude_unset=True)
        if accepted_contact is not None:
            document["accepted_contact"] = accepted_contact.model_dump(mode="json")
        if contact_check is not None:
            document["contact_check"] = contact_check.model_dump(mode="json")
        if engagement_check is not None:
            document["engagement_check"] = engagement_check.model_dump(mode="json")
        if accepted_mate is not None:
            document["accepted_mate"] = accepted_mate.model_dump(mode="json")
        if accepted_gap is not None:
            document["accepted_gap"] = accepted_gap.model_dump(mode="json")
        if fit_check is not None:
            document["fit_check"] = fit_check.model_dump(mode="json")
        if gap_check is not None:
            document["gap_check"] = gap_check.model_dump(mode="json")
        if assembly_scorecard is not None:
            document["assembly_scorecard"] = assembly_scorecard.model_dump(mode="json")
        payload = machine_document("interfaces", document)
        print(json.dumps(payload, indent=2, sort_keys=True), file=out)
        return result_code

    print(f"{args.step}: {len(detected.planar_faces)} planar interface candidates", file=out)
    if detected.interference_scorecard is not None:
        interference_result = detected.interference_scorecard.status.value.upper()
        if (
            detected.interference_scorecard.status is CheckStatus.FAIL
            and assembly_scorecard is not None
            and assembly_scorecard.passed
        ):
            interference_result = "PASS after declared fit allowance"
        print(
            f"  assembly interference: {interference_result}",
            file=out,
        )
    if assembly_scorecard is not None:
        governing = assembly_scorecard.governing()
        governing_name = "none" if governing is None else governing.name
        print(
            f"  assembly scorecard: {assembly_scorecard.status.value.upper()}  "
            f"governing {governing_name}",
            file=out,
        )
    for solid in detected.solids:
        center = ", ".join(f"{value:g}" for value in solid.center_mm)
        minimum = ", ".join(f"{value:g}" for value in solid.bounds_min_mm)
        maximum = ", ".join(f"{value:g}" for value in solid.bounds_max_mm)
        print(
            f"  {solid.id}  volume {solid.volume_mm3:g} mm³  center ({center}) mm  "
            f"bounds ({minimum})–({maximum}) mm",
            file=out,
        )
    for contact in detected.planar_contacts:
        print(
            f"  {contact.id}  {contact.first_solid_id}/{contact.first_face_candidate_id} ↔ "
            f"{contact.second_solid_id}/{contact.second_face_candidate_id}  "
            f"overlap {contact.overlap_area_mm2:g} mm²",
            file=out,
        )
    for gap in detected.planar_gaps:
        print(
            f"  {gap.id}  {gap.first_solid_id}/{gap.first_face_candidate_id} ↔ "
            f"{gap.second_solid_id}/{gap.second_face_candidate_id}  "
            f"gap {gap.separation_mm:g} mm  projected overlap {gap.overlap_area_mm2:g} mm²",
            file=out,
        )
    for interference in detected.solid_interferences:
        center = ", ".join(f"{value:g}" for value in interference.center_mm)
        print(
            f"  {interference.id}  {interference.first_solid_id} ↔ "
            f"{interference.second_solid_id}  overlap {interference.overlap_volume_mm3:g} mm³  "
            f"center ({center}) mm",
            file=out,
        )
    for mate in detected.cylindrical_mates:
        print(
            f"  {mate.id}  bore {mate.bore_solid_id}/{mate.bore_surface_id} "
            f"⌀{mate.bore_diameter_mm:g} mm ↔ shaft "
            f"{mate.shaft_solid_id}/{mate.shaft_surface_id} ⌀{mate.shaft_diameter_mm:g} mm  "
            f"clearance {mate.diametral_clearance_mm:g} mm  "
            f"engagement {mate.axial_engagement_mm:g} mm",
            file=out,
        )
    for face in detected.planar_faces:
        solid = "" if face.solid_id is None else f"  solid {face.solid_id}"
        center = ", ".join(f"{value:g}" for value in face.center_mm)
        normal = ", ".join(f"{value:g}" for value in face.normal)
        measurements = f"area {face.area_mm2:g} mm²  center ({center}) mm  normal ({normal})"
        print(
            f"  {face.id}{solid}  {measurements}",
            file=out,
        )
        for pattern in face.hole_patterns:
            print(
                f"    {pattern.id}  {pattern.hole_count} × ⌀{pattern.hole_diameter_mm:g} mm "
                f"on ⌀{pattern.pitch_diameter_mm:g} mm pitch circle",
                file=out,
            )
        for feature in face.locating_features:
            through = (
                ""
                if feature.through_diameter_mm is None
                else f", through ⌀{feature.through_diameter_mm:g} mm"
            )
            print(
                f"    {feature.id}  {feature.kind} ⌀{feature.diameter_mm:g} mm × "
                f"{feature.axial_extent_mm:g} mm axial extent{through}",
                file=out,
            )
    for warning in detected.warnings:
        print(f"  note: {warning}", file=out)
    if accepted is not None:
        contract = accepted.contract
        print(
            f"  accepted: {contract.name} on {contract.mating_plane}, confirmed by "
            f"{accepted.confirmed_by}",
            file=out,
        )
    if accepted_contact is not None:
        contact_identity = f"{accepted_contact.name} ({accepted_contact.contact_candidate_id})"
        print(
            f"  accepted contact: {contact_identity}, confirmed by {accepted_contact.confirmed_by}",
            file=out,
        )
    if contact_check is not None:
        print(
            f"  contact-area requirement: {contact_check.status.upper()}  measured "
            f"{contact_check.confirmed_contact.overlap_area_mm2:g} mm²  minimum "
            f"{contact_check.minimum_overlap_area_mm2:g} mm²",
            file=out,
        )
    if accepted_mate is not None:
        mate_identity = f"{accepted_mate.name} ({accepted_mate.mate_candidate_id})"
        print(
            f"  accepted cylindrical mate: {mate_identity}, "
            f"confirmed by {accepted_mate.confirmed_by}",
            file=out,
        )
    if engagement_check is not None:
        print(
            f"  engagement requirement: {engagement_check.status.upper()}  measured "
            f"{engagement_check.confirmed_mate.axial_engagement_mm:g} mm  minimum "
            f"{engagement_check.minimum_axial_engagement_mm:g} mm",
            file=out,
        )
    if accepted_gap is not None:
        gap_identity = f"{accepted_gap.name} ({accepted_gap.gap_candidate_id})"
        print(
            f"  accepted planar gap: {gap_identity}, confirmed by {accepted_gap.confirmed_by}",
            file=out,
        )
    if fit_check is not None:
        print(
            f"  ISO 286 {fit_check.fit_designation}: {fit_check.status.upper()}  "
            f"hole {'PASS' if fit_check.hole.within_zone else 'FAIL'}  "
            f"shaft {'PASS' if fit_check.shaft.within_zone else 'FAIL'}",
            file=out,
        )
    if gap_check is not None:
        print(
            f"  gap requirement: {gap_check.status.upper()}  measured "
            f"{gap_check.confirmed_gap.separation_mm:g} mm  allowed "
            f"{gap_check.minimum_gap_mm:g}–{gap_check.maximum_gap_mm:g} mm",
            file=out,
        )
    return result_code


def _render_diff(document: dict[str, Any]) -> str:
    """The three sections, each present even when it has nothing in it.

    **The header names the files as well as the specs.** Two revisions of one spec is what
    `diff` is *for*, and a spec keeps its name across a revision — so the ordinary case
    printed `nema23_bracket → nema23_bracket` and said nothing about which two documents had
    been compared. The payload has carried `path` for both sides since it was published, for
    the same reason `check --format json` carries it: two specs sharing a name have to be
    distinguishable. Rendered unconditionally rather than only when the names collide,
    following the rule the rest of this function already follows — a section that is
    sometimes absent is a branch every reader has to make, and it is wrong the first time.
    """
    before, after = document["before"], document["after"]
    lines = [
        f"{before['name']} ({before['path']}) → {after['name']} ({after['path']})",
        "",
        "SPEC",
    ]
    lines.extend(f"  {line}" for line in document["spec"]["lines"] or ("no change",))

    verdict = document["verdict"]
    lines.extend(["", f"VERDICT  {verdict['before']} → {verdict['after']}", "", "CHECKS"])
    moved = []
    for entry in document["checks"]["moved"]:
        if entry["change"] == "removed":
            moved.append(f"  - {entry['name']}: removed (was {entry['before']})")
        elif entry["change"] == "added":
            moved.append(f"  + {entry['name']}: added ({entry['after']})")
        elif entry["change"] == "margin":
            margin = entry["margin"]
            moved.append(
                f"  ~ {entry['name']}: {entry['after']}, safety factor "
                f"{_margin_figure(margin['before'])} → {_margin_figure(margin['after'])}"
            )
            moved.append(f"      {entry['detail']}")
        else:
            moved.append(f"  ! {entry['name']}: {entry['before']} → {entry['after']}")
            if entry["margin"] is not None:
                moved[-1] += (
                    f", safety factor {_margin_figure(entry['margin']['before'])} → "
                    f"{_margin_figure(entry['margin']['after'])}"
                )
            moved.append(f"      {entry['detail']}")
    lines.extend(moved or ["  no verdict changed and no margin moved"])
    lines.append(f"  ({document['checks']['unchanged']} unchanged)")

    lines.extend(["", "GEOMETRY", f"  not compared: {document['geometry']['reason']}"])
    return "\n".join(lines)


def _verify(args: argparse.Namespace, *, out, err) -> int:
    """``verify``, the command `evidence-attestation` names.

    "Anvilate SHALL provide a verification command that checks signature, subject digests,
    and predicate schema." The library has done all three since the attestation layer
    shipped; nothing at the shell called it.

    **Three states, and the middle one is why this is not a boolean.** A signature nobody
    could check is `not_checked` and is *not* a pass — the same rule the whole library
    follows about a check that could not run, and the reason the exit code is 2 rather than
    0 when no key is supplied. An unsigned envelope says unsigned. A subject with no file
    given is reported unchecked rather than assumed to match.

    **Only local symmetric keys.** `LocalHmacSigner` is what this package ships, so
    `--hmac-key-file` is a shared secret and not public material. Keyless and asymmetric
    verification are unimplemented, and saying "verified" for a signature nothing could
    check is exactly the claim this command exists to avoid making.
    """
    if args.envelope.suffix.lower() in {".step", ".stp"}:
        return _verify_step(args, out=out, err=err)
    if args.envelope.is_dir() and (args.envelope / "manifest.json").is_file():
        return _verify_package(args, out=out, err=err)

    from pydantic import ValidationError

    from .attestation import Attestation, LocalHmacSigner, verify_attestation

    try:
        envelope = parse_json(args.envelope.read_text(encoding="utf-8"))
    except IsADirectoryError:
        print(f"anvilate verify: {_is_a_directory(args.envelope, command='verify')}", file=err)
        return EXIT_BAD_REQUEST
    except OSError as failure:
        print(f"anvilate verify: {failure}", file=err)
        return EXIT_BAD_REQUEST
    except UnicodeDecodeError as failure:
        # Before `json.JSONDecodeError`, because it is not one: the decode fails on the way
        # from bytes to text and never reaches the parser. An envelope arrives from somewhere
        # else, so this is the input most likely to be the wrong file entirely.
        print(f"anvilate verify: {_not_utf8(args.envelope, failure)}", file=err)
        return EXIT_BAD_REQUEST
    except ValueError as failure:
        print(f"anvilate verify: {args.envelope}: not JSON: {failure}", file=err)
        return EXIT_BAD_REQUEST
    try:
        attestation = Attestation.model_validate(envelope)
    except ValidationError as failure:
        # Each problem as `field: reason`, as a spec's are. pydantic's own text named the
        # Python class, split across lines, and ended each with a documentation URL.
        problems = "; ".join(
            _refusal_line(".".join(str(part) for part in error["loc"]), error["msg"])
            for error in failure.errors()
        )
        print(f"anvilate verify: {args.envelope}: not a DSSE envelope: {problems}", file=err)
        return EXIT_BAD_REQUEST
    except ValueError as failure:
        print(f"anvilate verify: {args.envelope}: not a DSSE envelope: {failure}", file=err)
        return EXIT_BAD_REQUEST

    artifacts: dict[str, bytes] = {}
    for pair in args.artifact:
        name, separator, path = pair.partition("=")
        if not separator or not name:
            print(f"anvilate verify: --artifact takes NAME=PATH; got {pair!r}", file=err)
            return EXIT_BAD_REQUEST
        try:
            artifacts[name] = Path(path).read_bytes()
        except OSError as failure:
            print(f"anvilate verify: {failure}", file=err)
            return EXIT_BAD_REQUEST

    signer = None
    if args.hmac_key_file is not None:
        try:
            signer = LocalHmacSigner(args.hmac_key_file.read_bytes())
        except OSError as failure:
            print(f"anvilate verify: {failure}", file=err)
            return EXIT_BAD_REQUEST

    report = verify_attestation(attestation, artifacts=artifacts or None, signer=signer)
    # Both renderings read the carried statement for the toolchain, and `statement()` parses
    # the payload — which `verify_attestation` has just *reported* as unreadable when it is.
    # An envelope whose payload is valid base64 over non-JSON therefore produced the right
    # report and then a JSONDecodeError on the way to printing it. An envelope arriving from
    # somewhere else is untrusted input; a traceback is the one answer this command must not
    # give to it.
    try:
        statement = attestation.statement()
    except (ValueError, UnicodeDecodeError):
        statement = {}
    if not isinstance(statement, dict):
        # And JSON that parses is not JSON shaped like a statement. `verify_attestation` was
        # hardened for exactly this and names the case in its own comment — a payload of
        # `[1,2,3]` comes back as "the envelope payload is a JSON list, not a statement
        # object" — and the shell then called `.get` on that list while *rendering* the
        # report, so the one input the library had already been taught about was the one
        # that answered with an AttributeError traceback. The guard above covered the
        # exception and not the value.
        statement = {}
    if args.format == "json":
        # `status`, `attested` and the attested toolchain are computed rather than stored,
        # so `model_dump` left all three out and the payload carried only the fields behind
        # them. `attested` is the consequential one: a consumer reading
        # `signature_state: symmetric_verified` and nothing else concludes the envelope is
        # attested, which is exactly what the text rendering exists to correct — a shared
        # secret proves the envelope was not altered, not who made it. And the requirement
        # asks this command to report the toolchain the envelope attests, which was true of
        # one of its two renderings.
        payload = machine_document(
            "verify",
            {
                **report.model_dump(mode="json"),
                "status": report.status.value,
                "attested": report.attested,
                **_attested_toolchain(statement),
            },
        )
        print(json.dumps(payload, indent=2, sort_keys=True), file=out)
    else:
        print(_render_verification(report, statement), file=out)
    for problem in report.problems:
        print(f"anvilate verify: {problem}", file=err)
    return EXIT_CODES[report.status]


def _verify_package(args: argparse.Namespace, *, out, err) -> int:
    """Verify a release package folder: every file its manifest lists, by its SHA-256."""
    from pydantic import ValidationError

    from .release import verify_package

    try:
        problems = verify_package(args.envelope)
    except (ValueError, ValidationError) as refused:
        print(f"anvilate verify: {args.envelope}: {refused}", file=err)
        return EXIT_BAD_REQUEST
    if args.format == "json":
        document = machine_document(
            "verify", {"package": str(args.envelope), "intact": not problems,
                       "problems": list(problems)},
        )  # fmt: skip
        print(json.dumps(document, indent=2), file=out)
    elif problems:
        print(f"{args.envelope}: {len(problems)} file(s) do not match the manifest", file=out)
        for problem in problems:
            print(f"  {problem}", file=out)
    else:
        print(f"{args.envelope}: every file matches the manifest", file=out)
    return EXIT_FAILED if problems else EXIT_OK


def _verify_step(args: argparse.Namespace, *, out, err) -> int:
    """Verify a received STEP solid against its embedded CAx-IF properties."""
    from .geometry import (
        GeometryError,
        GeometryUnavailable,
        UnreadableExchangeFile,
        read_step_validation_properties,
        verify_step_integrity,
    )

    if args.artifact or args.hmac_key_file is not None:
        print(
            "anvilate verify: --artifact and --hmac-key-file apply to DSSE envelopes, not STEP",
            file=err,
        )
        return EXIT_BAD_REQUEST
    properties = None
    problems = []
    try:
        properties = read_step_validation_properties(args.envelope)
        verify_step_integrity(args.envelope)
    except GeometryUnavailable as failure:
        print(f"anvilate verify: {failure}", file=err)
        return EXIT_UNBUILT
    except UnreadableExchangeFile as refused:
        # Before the rest: a file the kernel could not parse is a bad request, not a part
        # that failed. Reported the way `read` and `interfaces` report the same file, and
        # the way this command already reports a malformed attestation envelope.
        print(f"anvilate verify: {refused}", file=err)
        return EXIT_BAD_REQUEST
    except (GeometryError, OSError) as failure:
        problems.append(str(failure))

    status = "pass" if not problems else "fail"
    property_document = (
        {
            "volume_mm3": properties.volume_mm3,
            "surface_area_mm2": properties.surface_area_mm2,
            "centroid_mm": properties.centroid_mm,
        }
        if properties is not None
        else None
    )
    if args.format == "json":
        payload = machine_document(
            "verify",
            {
                "artifact": "step",
                "path": str(args.envelope),
                "status": status,
                "properties": property_document,
                "problems": problems,
            },
        )
        print(json.dumps(payload, indent=2, sort_keys=True), file=out)
    else:
        print(f"{status.upper()}  STEP integrity {args.envelope}", file=out)
        if properties is not None:
            centroid = ", ".join(f"{value:g}" for value in properties.centroid_mm)
            print(f"  volume       {properties.volume_mm3:g} mm³", file=out)
            print(f"  surface area {properties.surface_area_mm2:g} mm²", file=out)
            print(f"  centroid     ({centroid}) mm", file=out)
        for problem in problems:
            print(f"  problem      {problem}", file=out)
    for problem in problems:
        print(f"anvilate verify: {problem}", file=err)
    return EXIT_OK if status == "pass" else EXIT_FAILED


def _attested_toolchain(statement: dict) -> dict:
    """``producer`` and ``toolchain`` as the verified statement records them.

    Read out of the statement rather than out of the environment, for the reason the text
    renderer gives: what a verifier wants to know is what produced the artifact, not what is
    installed on the machine reading it. One reader for both renderings, so they cannot come
    to report different toolchains for the same envelope.
    """
    bom = (statement.get("predicate") or {}).get("bom") or {}
    metadata = (bom.get("metadata") or {}).get("component") or {}
    return {
        "producer": (
            None
            if not metadata
            else {"name": metadata.get("name"), "version": metadata.get("version")}
        ),
        "toolchain": [
            {"name": component.get("name"), "version": component.get("version")}
            for component in bom.get("components") or []
        ],
    }


def _render_verification(report, statement: dict) -> str:
    """The report as a person reads it, with `attested` explained where it would mislead.

    **Everything the verdict is computed from is on the page.** `status` reads four fields —
    the signature state, the unchecked subjects, the signatures under keys this run did not
    hold, and the predicate keys this verifier does not read — and this rendering showed the
    first two. A bundle stating one unread key came back `NOT_EVALUATED` with every subject
    checked, nothing unchecked and no problem on stderr: a non-pass with nothing on the page
    saying why. `test_the_human_rendering_shows_everything_the_verdict_is_computed_from`
    moves each field and requires the rendering to move with it.

    The toolchain the envelope attests is printed too, because the requirement's own
    scenario says an engineer running this "confirms the signature, that artifact digests
    match, **and reports the toolchain versions attested**" — and the first version showed
    the first two. It is read out of the verified statement rather than out of the
    environment: what a verifier wants to know is what produced the artifact, not what is
    installed on the machine reading it.

    `attested` is True only for a clean verification of an **authorship-establishing**
    signature. A local HMAC is a shared secret: it proves the envelope was not altered by
    anyone without the key, and it proves nothing about who made it, because everybody
    holding the key could have. So a fully checked symmetric envelope reads PASS with
    `attested=False`, and printing that pair without the reason invites exactly the wrong
    conclusion.
    """
    from .attestation import SignatureState

    lines = [
        f"{report.status.value.upper()}  attested={report.attested}",
        f"  signature   {report.signature_state.value}",
        f"  bundle      {report.bundle_digest}",
        f"  predicate   {report.predicate_type}",
    ]
    for label, listed in (
        ("checked", report.checked_subjects),
        ("unchecked", report.unchecked_subjects),
        # The other two things that make a verdict NOT_EVALUATED, and neither reached this
        # rendering. A signed bundle stating one key this verifier does not read came back
        # `NOT_EVALUATED` with every subject checked, nothing unchecked and no problem on
        # stderr — a non-pass with nothing on the page saying why, which is the worst answer
        # a report can give. `report.status` reads four things; this printed two of them.
        ("unverified", report.unverified_signatures),
        ("unread", report.unread_predicate_keys),
    ):
        # All four always render. A run that checked nothing and one whose subjects all
        # matched must not look the same.
        lines.append(f"  {label:11} {', '.join(listed) or 'none'}")
    attested = _attested_toolchain(statement)
    components = attested["toolchain"]
    producer = attested["producer"]
    if producer is not None:
        lines.append(f"  produced by {producer['name']} {producer['version']}")
    # Always rendered, `none` included: a bundle attesting no toolchain and one whose
    # toolchain nobody printed must not read the same.
    listed = ", ".join(f"{component['name']} {component['version']}" for component in components)
    lines.append(f"  toolchain   {listed or 'none attested'}")
    for problem in report.problems:
        lines.append(f"  problem     {problem}")
    if not report.attested and report.signature_state is SignatureState.SYMMETRIC_VERIFIED:
        lines.append(
            "  note        a symmetric key proves the envelope was not altered, not who "
            "made it — anyone holding the key could have, so this is not attestation"
        )
    return "\n".join(lines)


def _qif(results, *, worst, fmt: str, out, err) -> int:
    """``export --artifact qif``: the same sections, in ISO 23952 rather than in the bundle.

    **The export gate applies here and it does not at the bundle.** `artifact-export` gates
    CAD artifacts on the acceptance checks passing, and a QIF results file is one — it is
    the document a quality system measures a part against. The evidence bundle is the
    evidence *including* the evidence that a part failed, which is why it is printed for any
    verdict; a characteristic list is a statement about a part that may be built from it.
    So a card that does not pass is refused here, in the gate's own words, and the exit code
    is the card's — the same code the same spec gets from the same command asking for the
    bundle, because the exit code is about the screening either way.

    There is no ``--override``. `authorize_export(card, override=True)` exists so that
    exporting past a failing card is a deliberate act by somebody who has read the card, and
    a flag on a CI-facing command is the opposite of that. Adding one is a decision to make
    with `artifact-export` open, not a convenience to fall into.
    """
    from .attestation import EnvironmentBOM, canonical_json, sha256_hex
    from .export.gate import ExportRefused, authorize_export
    from .export.qif import export_qif_results

    # One BOM for the run: it describes the environment that produced the documents, and
    # rebuilding it per spec would let two documents from one invocation disagree about it.
    bom = EnvironmentBOM.of_this_environment()
    documents: list[tuple[Path, Any, str]] = []
    for path, spec, sections in results:
        try:
            authorization = authorize_export(sections.scorecard)
        except ExportRefused as refused:
            # `ExportRefused` ends with "Pass override=True to export anyway", which is a
            # remedy for somebody holding the library and none at all for somebody holding a
            # shell — this command has no override, deliberately. So the refusal keeps the
            # part that says what is unmet and gains the part a caller here can act on.
            print(
                f"anvilate export --artifact qif: {path}: {refused.unmet}.\n"
                f"anvilate export has no override: exporting past a failing card is a "
                f"deliberate act by somebody who has read it. "
                f"`--artifact evidence-bundle` is served whatever the verdict and carries "
                f"the failure.",
                file=err,
            )
            return EXIT_CODES[worst]
        documents.append(
            (
                path,
                spec,
                export_qif_results(
                    sections,
                    part_name=spec.name,
                    # The digest of the spec's own canonical JSON, not of the file's bytes:
                    # two YAML files that differ only in whitespace are the same revision,
                    # and the MCP surface holds the document rather than the file it came
                    # from. One definition, so the two surfaces cannot disagree.
                    spec_digest="sha256:"
                    + sha256_hex(canonical_json(spec.model_dump(mode="json")).encode("utf-8")),
                    bom=bom,
                    authorization=authorization,
                ),
            )
        )

    if fmt == "json":
        payload = machine_document(
            "export",
            {
                "status": worst.value,
                "documents": [
                    {
                        "path": str(path),
                        "name": spec.name,
                        "format": "qif",
                        "qif": document,
                        "sha256": sha256_hex(document.encode("utf-8")),
                    }
                    for path, spec, document in documents
                ],
            },
            artifact="qif",
        )
        print(json.dumps(payload, indent=2, sort_keys=True), file=out)
    else:
        for index, (path, _spec, document) in enumerate(documents):
            if index:
                print("", file=out)
            if len(documents) > 1:
                # An XML comment, because the run separator has to survive being redirected
                # into a file a QIF reader opens.
                print(f"<!-- {path} -->", file=out)
            print(document, end="" if document.endswith("\n") else "\n", file=out)
    return EXIT_CODES[worst]


def _dxf(results, *, worst, fmt: str, out, err) -> int:
    """Build and render validated plate profiles through the audited geometry registry."""
    from .attestation import sha256_hex
    from .export.dxf import render_geometry_dxf
    from .export.gate import ExportRefused, authorize_export
    from .geometry import GeometryError, GeometryUnavailable, UnsupportedGeometry, build_spec

    documents: list[tuple[Path, Any, bytes]] = []
    for path, spec, sections in results:
        try:
            authorization = authorize_export(sections.scorecard)
        except ExportRefused as refused:
            print(
                f"anvilate export --artifact dxf: {path}: {refused.unmet}.\n"
                f"anvilate export has no override: exporting past a failing card is a "
                f"deliberate act by somebody who has read it. "
                f"`--artifact evidence-bundle` is served whatever the verdict and carries "
                f"the failure.",
                file=err,
            )
            return EXIT_CODES[worst]
        try:
            geometry = build_spec(spec)
            document = render_geometry_dxf(geometry=geometry, authorization=authorization)
        except ImportError as failure:
            print(f"anvilate export --artifact dxf: {path}: {failure}", file=err)
            return EXIT_UNBUILT
        except (GeometryUnavailable, UnsupportedGeometry) as failure:
            print(
                f"anvilate export --artifact dxf: {path}: {failure}. See {_GEOMETRY_SPEC}.",
                file=err,
            )
            return EXIT_UNBUILT
        except GeometryError as failure:
            print(f"anvilate export --artifact dxf: {path}: {failure}", file=err)
            return EXIT_BAD_REQUEST
        documents.append((path, spec, document))

    if fmt == "json":
        payload = machine_document(
            "export",
            {
                "status": worst.value,
                "documents": [
                    {
                        "path": str(path),
                        "name": spec.name,
                        "format": "dxf",
                        "dxf": document.decode("utf-8"),
                        "sha256": sha256_hex(document),
                    }
                    for path, spec, document in documents
                ],
            },
            artifact="dxf",
        )
        print(json.dumps(payload, indent=2, sort_keys=True), file=out)
    else:
        for index, (path, _spec, document) in enumerate(documents):
            if index:
                print("", file=out)
            if len(documents) > 1:
                print(f"999\n{path}", file=out)
            print(document.decode("utf-8"), end="", file=out)
    return EXIT_CODES[worst]


def _export_geometry(args: argparse.Namespace, *, out, err) -> int:
    """``export --artifact step|3mf``: the part itself, through the writer ``build`` uses."""
    suffixes = _GEOMETRY_ARTIFACTS[args.artifact]
    wanted = " or ".join(suffixes)
    if args.output is None:
        print(
            f"anvilate export: --artifact {args.artifact} writes a file; name it with "
            f"--output, ending in {wanted}",
            file=err,
        )
        return EXIT_BAD_REQUEST
    if args.output.suffix.lower() not in suffixes:
        print(
            f"anvilate export: --artifact {args.artifact} writes a file ending in {wanted}, "
            f"and --output is {args.output.name}",
            file=err,
        )
        return EXIT_BAD_REQUEST
    if len(args.spec) != 1 or args.spec[0].is_dir():
        print(
            f"anvilate export: --artifact {args.artifact} writes one part to one file; give "
            "it one spec document, not several or a directory",
            file=err,
        )
        return EXIT_BAD_REQUEST
    one = argparse.Namespace(**{**vars(args), "spec": args.spec[0]})
    return _build(one, out=out, err=err, command="export")


def _export(args: argparse.Namespace, *, out, err) -> int:
    """``export``, for the artifacts a spec file alone can produce."""
    modules = _modules(args, err=err, command="export")
    if isinstance(modules, int):
        return modules
    from .bundle import BundleSections, combinations_for
    from .screening import carbon_estimate_for
    from .standards.datasets import bundled_datasets

    if args.artifact in _UNBUILT_ARTIFACTS:
        print(
            f"anvilate export --artifact {args.artifact}: {_UNBUILT_ARTIFACTS[args.artifact]}",
            file=err,
        )
        return EXIT_UNBUILT
    if args.artifact in _GEOMETRY_ARTIFACTS:
        return _export_geometry(args, out=out, err=err)
    # A flag that is read for two artifacts and ignored for the rest would be a request
    # dropped without a word: `--unvalidated` on a DXF would look like it had been honoured.
    if args.artifact != "review-package" and args.draft:
        print(f"anvilate export: --draft marks a review package, and this is --artifact "
              f"{args.artifact}", file=err)  # fmt: skip
        return EXIT_BAD_REQUEST
    given = [
        flag
        for flag, value in (
            ("--output", args.output is not None and args.artifact != "review-package"),
            ("--unvalidated", args.unvalidated),
            ("--ap214", args.ap214),
            ("--ifc-schema", args.ifc_schema is not None),
            ("--force", args.force),
        )
        if value
    ]
    if given:
        print(
            f"anvilate export: {', '.join(given)} "
            f"{'is' if len(given) == 1 else 'are'} for --artifact step, 3mf or ifc, and this is "
            f"--artifact {args.artifact}, which is printed; redirect it to keep it",
            file=err,
        )
        return EXIT_BAD_REQUEST

    from .screening import screen_spec

    # The same path handling `check` has, for the same reason: `headless-automation` asks
    # CI to publish evidence bundles for a repository, and a command taking one file at a
    # time makes that a shell loop in a script nothing type-checks.
    resolved = _resolve(args.spec, err=err, command="export")
    if isinstance(resolved, int):
        return resolved
    paths, refused = resolved
    loaded = _load_all(paths, err=err, command="export")
    if isinstance(loaded, int) or refused:
        return EXIT_BAD_REQUEST
    results = []
    for index, (path, spec) in enumerate(loaded, start=1):
        if len(paths) > 1:
            _progress(err, f"assembling the bundle for {path}", done=index, total=len(paths))
        # The spec goes in the bundle, not only through it. `artifact-export`'s scenario is
        # a reviewer holding only this document and re-running the analysis, and until the
        # spec was carried they were holding verdicts with no inputs behind them.
        results.append(
            (
                path,
                spec,
                BundleSections(
                    scorecard=screen_spec(spec, **_with_modules(modules)),
                    spec=spec,
                    # Where every number came from, which the bundle has had a place for
                    # since it was published and nothing filled in: `collect_provenance`
                    # takes its databases explicitly, so every caller it had was a test.
                    citations=provenance_for(spec),
                    # And the layer whose result was already on the card while the roll-up
                    # above it said the layer was not covered.
                    combinations=combinations_for(spec),
                    # The estimate the card's carbon entry judged, from the same function.
                    carbon=carbon_estimate_for(spec),
                    datasets=bundled_datasets(),
                ),
            )
        )

    # One roll-up, read by the exit code and by both renderings. `check` prints its
    # run-level verdict in each; this printed it in neither, so a CI job publishing bundles
    # for a repository got N blocks and had to find the worst by scanning them. The exit
    # code carried it, and a verdict only an exit code carries is one nobody reads in a log.
    worst = _worst_status(sections for _p, _s, sections in results)

    if args.artifact == "review-package":
        return _review_packages(results, args, out=out, err=err)
    if args.artifact == "qif":
        return _qif(results, worst=worst, fmt=args.format, out=out, err=err)
    if args.artifact == "dxf":
        return _dxf(results, worst=worst, fmt=args.format, out=out, err=err)

    if args.format == "json":
        payload = machine_document(
            "export",
            {
                "status": worst.value,
                "bundles": [
                    {"path": str(path), "name": spec.name, "bundle": sections.to_document_dict()}
                    for path, spec, sections in results
                ],
            },
            artifact="evidence-bundle",
        )
        print(json.dumps(payload, indent=2, sort_keys=True), file=out)
    else:
        for index, (path, _spec, sections) in enumerate(results):
            if index:
                print("", file=out)
            if len(results) > 1:
                print(f"# {path}", file=out)
            print(sections.render_document(), file=out)
        if len(results) > 1:
            statuses = [sections.status for _p, _s, sections in results]
            print("\n" + _run_summary("bundles", statuses, worst), file=out)
    return EXIT_CODES[worst]


def _review_packages(results: list, args: argparse.Namespace, *, out, err) -> int:
    """``export --artifact review-package``: one package per spec, into ``--output``."""
    import hashlib

    from ._outputs import safe_stem
    from .journey import write_review_package
    from .refusal import RefusalError

    if args.output is None:
        print("anvilate export --artifact review-package: --output names the folder to write "
              "the package into", file=err)  # fmt: skip
        return EXIT_BAD_REQUEST
    folder = args.output
    folder.mkdir(parents=True, exist_ok=True)

    def write(name: str, data: bytes) -> dict[str, Any]:
        target = folder / name
        if target.exists() and not args.force:
            raise FileExistsError(f"{target} exists; pass --force to replace it")
        target.write_bytes(data)
        return {"path": str(target), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    packages = []
    for path, spec, sections in results:
        try:
            packages.append(write_review_package(
                spec, sections.scorecard, sections, stem=safe_stem(str(spec.name)),
                draft=args.draft, toolchain=f"anvilate {_installed_version()}", write=write,
            ))  # fmt: skip
        except (RefusalError, FileExistsError) as refused:
            print(f"anvilate export --artifact review-package: {path}: {refused}", file=err)
            return EXIT_BAD_REQUEST
    if args.format == "json":
        payload = machine_document(
            "export",
            {"packages": [{**p, "files": list(p["files"])} for p in packages]},
            artifact="review-package",
        )
        print(json.dumps(payload, indent=2, sort_keys=True), file=out)
    else:
        for package in packages:
            kind = "draft review package" if package["draft"] else "review package"
            print(f"wrote a {kind} for content sha256:{package['content_sha256']}", file=out)
            for file in package["files"]:
                print(f"  {file['path']}", file=out)
    return EXIT_OK


def _study(args: argparse.Namespace, *, out, err) -> int:
    """``study``: a declared search against a spec, and the edit its best design proposes."""

    import yaml

    from .refusal import RefusalError
    from .search import run_search, search_diff, spec_evaluator, study_from_document
    from .spec import parse_spec

    path = args.study
    try:
        data = parse_yaml(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("spec"), str):
            print(f"anvilate study: {path}: a study document names the spec it varies under "
                  "`spec`", file=err)  # fmt: skip
            return EXIT_BAD_REQUEST
        spec_path = path.parent / data["spec"]
        spec_document = parse_yaml(spec_path.read_text(encoding="utf-8"))
        parse_spec(spec_document)
        study, base = study_from_document(data, spec_document=spec_document)
    except (OSError, UnicodeDecodeError, ValueError, yaml.YAMLError, RefusalError) as refused:
        print(f"anvilate study: {path}: {refused}", file=err)
        return EXIT_BAD_REQUEST
    with _interruptible() as asked_to_stop:
        result = run_search(
            study,
            spec_evaluator(spec_document, objective=study.objective),
            progress=lambda step: _progress(
                err,
                f"{study.name}: {_best_so_far(step)}"
                if step.counted
                else f"{study.name}: checking the neighbors of the best design",
                done=step.evaluations if step.counted else None,
                total=step.budget if step.counted else None,
            ),
            stop=asked_to_stop,
        )
    diff = search_diff(result, base) if result.best is not None else None
    record = None
    if args.output is not None:
        args.output.mkdir(parents=True, exist_ok=True)
        record = args.output / f"{_safe_name(study.name)}.study-record.json"
        record.write_text(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True)
                          + "\n", encoding="utf-8")  # fmt: skip
    if args.format == "json":
        best = None if result.best is None else result.points[result.best]
        payload = machine_document("study", {
            "name": study.name,
            "spec": str(spec_path),
            "label": result.label,
            "evaluations": len(result.history),
            "confirmed": result.confirmed,
            "exhaustive": result.exhaustive,
            "interrupted": result.interrupted,
            "best": None if best is None else {
                "values": dict(best.values), "objective": best.objective,
                "governing_check": best.governing_check},
            "cited": [] if result.best is None else list(result.cited(result.best)),
            "changes": [] if diff is None else [
                {"path": p, "from": a, "to": b} for p, a, b in diff.changes],
            "record_sha256": None if diff is None else diff.record_sha256,
            "record": None if record is None else str(record),
        })  # fmt: skip
        print(json.dumps(payload, indent=2, sort_keys=True), file=out)
    else:
        print(str(result), file=out)
        if diff is not None:
            print(str(diff), file=out)
        if record is not None:
            print(f"record: {record}", file=out)
    if result.interrupted:
        # Not EXIT_OK: the caller stopped this run, and a zero exit says the study it asked
        # for ran. The best design found is reported rather than thrown away, and the label
        # and the `interrupted` field both say what it is.
        return EXIT_CANCELLED
    return EXIT_OK if result.best is not None else EXIT_FAILED


def _best_so_far(step) -> str:  # type: ignore[no-untyped-def]
    """What a progress line says about a search that has not finished.

    The objective and not the design: a line that printed every variable would wrap, and
    the design is in the result. "nothing feasible yet" rather than a blank, because a
    search can run its whole budget without finding one and the line should say so while
    it happens rather than only at the end.
    """
    return "nothing feasible yet" if step.best is None else f"best {step.best:.6g}"


@contextlib.contextmanager
def _interruptible():  # type: ignore[no-untyped-def]
    """Turn the first Ctrl-C into a request to stop, and restore the handler after.

    A search that let KeyboardInterrupt out of the evaluator would lose every point it had
    evaluated -- which for a long study is the whole run -- so the first signal sets a flag
    the search reads between batches and the run ends with the best design it reached. The
    DEFAULT handler is put back as soon as the flag is set, so a second Ctrl-C from someone
    who means it now interrupts as it always did rather than being swallowed too.

    Only on the main thread of a process that has signals: `signal.signal` raises elsewhere,
    and a study run from a worker thread or an embedded interpreter should keep working
    without an interrupt hook rather than refuse to run.
    """
    import signal

    stopped = False

    def requested() -> bool:
        return stopped

    def handle(_number, _frame) -> None:  # type: ignore[no-untyped-def]
        nonlocal stopped
        stopped = True
        signal.signal(signal.SIGINT, previous)

    try:
        previous = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, handle)
    except (ValueError, OSError, AttributeError):
        yield requested
        return
    try:
        yield requested
    finally:
        with contextlib.suppress(ValueError, OSError):
            signal.signal(signal.SIGINT, previous)


def _safe_name(name: str) -> str:
    from ._outputs import safe_stem

    return safe_stem(name)


# The byte-order marks a text editor writes ahead of a non-UTF-8 save. Named because the
# remedy is the same for all of them and saying which one it is turns "invalid start byte"
# into a sentence about what the caller did.
_BOMS: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xfe\x00\x00", "UTF-32 (little-endian)"),
    (b"\x00\x00\xfe\xff", "UTF-32 (big-endian)"),
    (b"\xff\xfe", "UTF-16 (little-endian)"),
    (b"\xfe\xff", "UTF-16 (big-endian)"),
)


def _candidates(directory: Path, *, err, command: str) -> list[Path] | int:
    """Every document under ``directory`` that could be a spec, or the code saying why not.

    This was ``rglob``, and ``rglob`` swallows the error from a directory it cannot look
    inside: a specs subdirectory the sweep had no permission to read yielded nothing, with no
    line anywhere in the output, and the run went green over every part in it. That is the
    worst version of the silent green this command exists to refuse — not a misdescription
    but silence — and it is invisible from the outside, because a directory that is empty and
    one that cannot be opened look identical in the result.

    So the walk is this function's own, and ``onerror`` is the whole reason for it: a
    directory the sweep could not enter is a bad request naming it, because the caller asked
    for every part under here and the answer would not be about all of them.
    """
    import os

    unreadable: list[str] = []

    def _cannot_enter(failure: OSError) -> None:
        unreadable.append(
            f"{failure.filename}: could not be searched "
            f"({failure.strerror or failure}), so the parts in it were not screened"
        )

    found: list[Path] = []
    # `followlinks` stays off, which is what `rglob` did: a `latest -> .` symlink inside a
    # specs directory is an ordinary thing to find and must not be walked into forever.
    for parent, _dirs, files in os.walk(directory, onerror=_cannot_enter):
        for name in files:
            if name.endswith((".yaml", ".yml", ".json")):
                found.append(Path(parent) / name)
    if unreadable:
        for problem in sorted(unreadable):
            print(f"anvilate {command}: {problem}", file=err)
        return EXIT_BAD_REQUEST
    return sorted(found)


def _is_a_spec(document: dict) -> bool:
    """Is a document found by searching a Design Spec?

    Two surfaces used to disagree about what one is. A file the caller *names* is a spec if
    :class:`~anvilate.spec.DesignSpec` validates it, and ``anvilate_spec`` is optional there
    on purpose — `spec-screening` calls it "a record, not an assertion", the version a
    document actually reached, so a document that declares none is a current one. The sweep
    recognised a spec by that key alone. So a spec written without it was screened when named
    and reported ``not a Design Spec, skipped`` when found, and ``anvilate check specs/`` —
    the merge-gate form — exited over a part nobody screened. The repository's own
    ``examples/padeye.spec.yaml``, the document the README tells a reader to run, is one.

    So the sweep asks the loader. The key is still enough on its own, because a document that
    claims to be a spec is treated as one whatever its state; validating is what recognises
    the rest. Nothing else is at risk of being mistaken for a spec: ``DesignSpec`` forbids
    unknown keys and requires five, so a CI config or a lockfile fails it. What remains, and
    is documented rather than papered over, is that a *broken* spec declaring no version is
    still indistinguishable from a stray file — declaring ``anvilate_spec`` is what makes a
    sweep's refusal unconditional.
    """
    if "anvilate_spec" in document:
        return True
    from .spec import parse_spec

    try:
        parse_spec(document)
    except Exception:
        # `except Exception`, not `SpecValidationError`: the question here is only whether
        # this file is somebody's part, and anything at all going wrong answers "no". A file
        # that *is* a spec and fails to load is the named-file case, and `_load` reports it
        # with every path in the document.
        return False
    return True


# The commands that take a directory and search it. Named in the refusal below, because the
# reason somebody hands a directory to `diff` is that they learned it works for `check`.
_SEARCHING_COMMANDS = ("check", "export")


def _is_a_directory(path: Path, *, command: str) -> str:
    """Why a directory is not the argument, and which command does take one.

    `[Errno 21] Is a directory: 'specs'` is true, names the path, and says nothing a caller
    can act on — least of all that they were not simply wrong to try, since ``check`` and
    ``export`` search a directory and this command does not. That asymmetry is the whole
    reason the mistake gets made, so the refusal states it.
    """
    searching = " and ".join(f"`anvilate {name}`" for name in _SEARCHING_COMMANDS)
    return (
        f"{path} is a directory, and {command} takes a file. {searching} are the commands "
        f"that search a directory for the specs in it."
    )


def _claims_a_spec(path: Path) -> bool:
    """Does an undecodable file still say ``anvilate_spec`` somewhere in its bytes?

    The directory sweep decides "somebody's broken spec" from "a stray file" on whether the
    document names the key, and a file that will not decode has no text to search. Decoding
    with ``errors="replace"`` would not answer it either: UTF-16 interleaves a NUL after
    every ASCII byte, so the token comes back as ``a?n?v?…`` and the substring never matches.
    So the token is encoded instead — the three encodings a text editor actually writes — and
    looked for in the raw bytes.
    """
    try:
        raw = path.read_bytes()
    except OSError:  # pragma: no cover - the read that raised got this far
        return False
    return any(
        "anvilate_spec".encode(encoding) in raw for encoding in ("utf-8", "utf-16-le", "utf-16-be")
    )


def _not_utf8(path: Path, failure: UnicodeDecodeError) -> str:
    """Why a file that opened cannot be read, and what to do about it.

    Every door here reads its input as UTF-8, and ``UnicodeDecodeError`` descends from
    ``ValueError`` rather than from ``OSError`` — so it fell through the ``except OSError``
    that guards the open and reached the top as a traceback with exit 1, the code that means
    a part *failed*. The commonest way to arrive at one is not a hostile file: it is a spec
    saved as "Unicode" from Notepad, which writes UTF-16 with a byte-order mark. So when the
    first bytes are a mark, this says which encoding wrote it and what to re-save it as, and
    otherwise it reports the offending byte and its offset.
    """
    try:
        head = path.read_bytes()[:4]
    except OSError:  # pragma: no cover - the read that raised got this far
        head = b""
    for mark, encoding in _BOMS:
        if head.startswith(mark):
            return (
                f"{path}: is {encoding}, not UTF-8 — every document this tool reads is "
                f"UTF-8. Re-save it as UTF-8 (in Notepad, 'UTF-8' rather than 'Unicode')."
            )
    return (
        f"{path}: is not valid UTF-8 text — byte {failure.object[failure.start]:#04x} at "
        f"offset {failure.start} cannot be decoded. Every document this tool reads is UTF-8; "
        f"if this is a binary file, it is not the file you meant to name."
    )


def _load(path: Path, *, err, command: str, named: bool = False):
    """The spec at ``path``, or the exit code that says why not.

    Shared by every command that takes a spec file, so a second one cannot report a missing
    file differently from the first. ``named`` puts the path on each refusal and remedy,
    for a command that reads more than one file: `anvilate check specs/` refused a document
    with "constraints.min_safety_factor.origin: ..." and a remedy to write `user_stated`,
    and nothing said which of the directory's specs it meant.
    """
    from .spec import SpecValidationError, load_spec_yaml

    try:
        document = path.read_text(encoding="utf-8")
    except IsADirectoryError:
        print(f"anvilate {command}: {_is_a_directory(path, command=command)}", file=err)
        return EXIT_BAD_REQUEST
    except OSError as failure:
        print(f"anvilate {command}: {failure}", file=err)
        return EXIT_BAD_REQUEST
    except UnicodeDecodeError as failure:
        print(f"anvilate {command}: {_not_utf8(path, failure)}", file=err)
        return EXIT_BAD_REQUEST
    where = f"{path}: " if named else ""
    try:
        return load_spec_yaml(document)
    except SpecValidationError as failure:
        # Every path, not the first one: a script author fixing a spec one error per run is
        # the experience this avoids, and the paths are what the loader already produced.
        for problem in failure.errors:
            line = _refusal_line(problem["loc"], problem["msg"])
            print(f"anvilate {command}: {where}{line}", file=err)
        _state_remedies(
            tuple(f"in {path}, {remedy}" for remedy in failure.remedy_texts)
            if named
            else failure.remedy_texts
        )
        return EXIT_BAD_REQUEST
    except (ValueError, TypeError, KeyError) as failure:
        print(f"anvilate {command}: {where}{_reason(failure)}", file=err)
        return EXIT_BAD_REQUEST


def _load_all(paths: list[Path], *, err, command: str) -> list[tuple[Path, Any]] | int:
    """Every spec at ``paths``, or the exit code once each one refused has said why."""
    loaded: list[tuple[Path, Any]] = []
    refused: int | None = None
    for path in paths:
        spec = _load(path, err=err, command=command, named=len(paths) > 1)
        if isinstance(spec, int):
            refused = spec if refused is None else refused
            continue
        loaded.append((path, spec))
    return loaded if refused is None else refused


def _with_modules(modules: tuple[Any, ...]) -> dict[str, Any]:
    """The keyword ``screen_spec`` takes for enabled modules, empty when there are none.

    Empty rather than ``modules=()`` so a run with none calls ``screen_spec(spec)`` exactly
    as it did before third-party modules existed.
    """
    return {"modules": modules} if modules else {}


def _beside(path: Path, spec: Any) -> dict[str, Any]:
    """Where a spec's cited source files are looked for: the folder the spec itself is in.

    Empty for a spec that cites none, so its screen is called exactly as before.
    """
    return {"source_roots": (path.resolve().parent,)} if spec.sources else {}


def _industry_profile(args: argparse.Namespace, *, err) -> Any:
    """The resolved industry profile --profile names, ``None`` without one, or an exit code."""
    name, item_class = getattr(args, "profile", None), getattr(args, "item_class", None)
    if name is None:
        if item_class is not None:
            print("anvilate check: --item-class needs --profile, the profile whose classes "
                  "it names", file=err)  # fmt: skip
            return EXIT_BAD_REQUEST
        return None
    from .industry import bundled_profiles, industry_profile, layer, load_profile, resolve
    from .refusal import RefusalError

    try:
        path = Path(name)
        if path.suffix in (".yaml", ".yml", ".json") or path.is_file():
            profile = load_profile(path.read_text(encoding="utf-8"))
            if profile.extends is None:
                resolved = resolve(profile)
            else:
                parents = {p.urn: p for p in bundled_profiles()}
                if profile.extends not in parents:
                    print(f"anvilate check: --profile {name} extends {profile.extends}, which "
                          f"is not a shipped profile ({sorted(parents)})", file=err)  # fmt: skip
                    return EXIT_BAD_REQUEST
                resolved = layer(parents[profile.extends], profile)
        else:
            resolved = resolve(industry_profile(name))
        if item_class is not None and item_class not in resolved.profile.item_classes:
            print(f"anvilate check: --item-class {item_class!r} is not a class "
                  f"{resolved.profile.name} declares ({list(resolved.profile.item_classes)})",
                  file=err)  # fmt: skip
            return EXIT_BAD_REQUEST
    except (OSError, UnicodeDecodeError, RefusalError, ValueError) as refused:
        print(f"anvilate check: --profile {name}: {refused}", file=err)
        return EXIT_BAD_REQUEST
    return resolved


def _modules(args: argparse.Namespace, *, err, command: str) -> tuple[Any, ...] | int:
    """The third-party modules named with --module, enabled; or the exit code once refused."""
    if not args.module:
        return ()
    from .thirdparty import ThirdPartyModuleError, enable_module

    enabled = []
    for path in args.module:
        try:
            enabled.append(enable_module(path))
        except ThirdPartyModuleError as refused:
            print(f"anvilate {command}: --module {path}: {refused}", file=err)
            return EXIT_BAD_REQUEST
        _progress(err, f"enabled third-party module {enabled[-1].origin}")
    return tuple(enabled)


_VIEWS = ("iso", "front", "top", "right")


def _view(args: argparse.Namespace, *, out, err) -> int:
    """``view``: the part and its verdict on one page, written as a file and not served.

    Engineers read a part as a drawing beside its numbers. A web server would be one more
    process to run and stop for a page that never changes once written, so the sheet is a
    single HTML file: the drawings are embedded, it needs nothing beside it, and it opens
    from disk.
    """
    modules = _modules(args, err=err, command="view")
    if isinstance(modules, int):
        return modules
    from .export.dxf import _atomic_path
    from .screening import screen_spec
    from .sheet import part_sheet

    output = args.output or args.spec.with_suffix(".html")
    if output.suffix.lower() not in (".html", ".htm"):
        print(f"anvilate view: the sheet is HTML; name it .html, not {output.name}", file=err)
        return EXIT_BAD_REQUEST
    if not output.parent.is_dir():
        print(f"anvilate view: output directory does not exist: {output.parent}", file=err)
        return EXIT_BAD_REQUEST
    if output.exists() and args.spec.exists() and output.samefile(args.spec):
        # A spec saved as part.html makes its own path the default output, and --force
        # would then replace the document with the sheet drawn from it.
        print(
            f"anvilate view: {output} is the spec itself; name the sheet with --output",
            file=err,
        )
        return EXIT_BAD_REQUEST
    if output.exists() and not args.force:
        print(
            f"anvilate view: output already exists: {output}; pass --force to replace it",
            file=err,
        )
        return EXIT_BAD_REQUEST
    spec = _load(args.spec, err=err, command="view")
    if isinstance(spec, int):
        return spec

    _progress(err, f"drawing and screening {args.spec}")
    card = screen_spec(spec, **_with_modules(modules))
    sheet = part_sheet(spec, card)
    try:
        with _atomic_path(output) as staging:
            staging.write_text(sheet.html, "utf-8")
    except OSError as failure:
        print(f"anvilate view: could not write {output} ({failure.strerror or failure})", file=err)
        return EXIT_BAD_REQUEST

    drawn = f"{sheet.views} views" if sheet.views else "not drawn"
    print(f"{spec.name}: {card.status.value} ({drawn}) — wrote {output}", file=out)
    if not args.no_open and _is_terminal(out):
        import webbrowser

        webbrowser.open(output.resolve().as_uri())
    return EXIT_OK


def _build(args: argparse.Namespace, *, out, err, command: str = "build") -> int:
    """Build one supported Design Spec pattern and write a valid STEP solid.

    ``command`` is the name it was asked for under, ``build`` or ``export``: the same
    writer, and each says its own name in what it prints.
    """
    modules = _modules(args, err=err, command=command)
    if isinstance(modules, int):
        return modules
    import hashlib

    from .geometry import (
        GeometryError,
        GeometryUnavailable,
        UnsupportedGeometry,
        build_spec,
        render_3mf,
        write_step,
    )

    suffix = args.output.suffix.lower()
    # IFC is written by `export --artifact ifc`; `build` keeps the two it has always had.
    suffixes = {".step", ".stp", ".3mf"} | ({".ifc"} if command == "export" else set())
    if suffix not in suffixes:
        wanted = ".step, .stp, .3mf or .ifc" if command == "export" else ".step, .stp or .3mf"
        print(f"anvilate {command}: --output must end in {wanted}", file=err)
        return EXIT_BAD_REQUEST
    as_3mf = suffix == ".3mf"
    as_ifc = suffix == ".ifc"
    # `build` has no such flag; on `export` a schema for a file that is not IFC is refused
    # rather than dropped without a word.
    ifc_schema = getattr(args, "ifc_schema", None)
    if ifc_schema is not None and not as_ifc:
        print(
            f"anvilate {command}: --ifc-schema chooses an IFC schema and the output is "
            f"{args.output.name}; drop --ifc-schema, or write an .ifc file",
            file=err,
        )
        return EXIT_BAD_REQUEST
    if (as_3mf or as_ifc) and args.ap214:
        print(
            f"anvilate {command}: --ap214 chooses a STEP schema and the output is "
            f"{'3MF' if as_3mf else 'IFC'}; drop --ap214, or write a .step file",
            file=err,
        )
        return EXIT_BAD_REQUEST
    if not args.output.parent.is_dir():
        print(
            f"anvilate {command}: output directory does not exist: {args.output.parent}", file=err
        )
        return EXIT_BAD_REQUEST
    if args.output.exists() and not args.force:
        print(
            f"anvilate {command}: output already exists: {args.output}; pass --force to replace it",
            file=err,
        )
        return EXIT_BAD_REQUEST

    from .refusal import CapabilityUnavailable

    spec = _load(args.spec, err=err, command=command)
    if isinstance(spec, int):
        return spec
    if as_ifc:
        # Before the build and the gate: an element IFC has no class for is refused as it
        # stands, not after being told to pass --unvalidated for a file it will never get.
        from .export.ifc import ifc_class_for

        try:
            ifc_class_for(spec.element_type, ifc_schema or "IFC4")
        except CapabilityUnavailable as unavailable:
            # Before `ValueError`, which it also is: the writer not being installed says
            # nothing about this element. Answered the way a missing geometry kernel is, so
            # one exit code means "install something" whichever extra is absent.
            print(f"anvilate {command}: {unavailable}", file=err)
            return EXIT_UNBUILT
        except ValueError as failure:
            print(f"anvilate {command}: {failure}", file=err)
            return EXIT_BAD_REQUEST
    # One build, so no count: the line names what is running rather than a percentage the
    # kernel cannot report.
    _progress(err, f"building geometry for {args.spec}")
    try:
        built = build_spec(spec)
    except (GeometryUnavailable, UnsupportedGeometry) as failure:
        print(f"anvilate {command}: {failure}. See {_GEOMETRY_SPEC}.", file=err)
        return EXIT_UNBUILT
    except GeometryError as failure:
        print(f"anvilate {command}: {failure}", file=err)
        return EXIT_BAD_REQUEST

    from .export.gate import ExportRefused, authorize_export
    from .screening import screen_spec

    card = screen_spec(spec, **_with_modules(modules))
    # Both refusals below are worded for a caller holding the library ("override=True"), so
    # this surface states them in its own flag: a shell user cannot pass a keyword argument.
    try:
        authorization = authorize_export(card, override=args.unvalidated)
    except ExportRefused as refused:
        print(
            f"anvilate {command}: {refused.unmet}.\n"
            "Pass --unvalidated only after reviewing the scorecard; the "
            f"{'3MF' if as_3mf else 'IFC' if as_ifc else 'STEP'} will be "
            "watermarked and is not released for fabrication.",
            file=err,
        )
        return EXIT_CODES[card.status]
    except ValueError:
        print(
            f"anvilate {command}: --unvalidated was given for a part whose acceptance checks "
            "pass, so there is nothing to override. An override that is a no-op means the "
            "caller expected a failing card and did not get one. Remove --unvalidated.",
            file=err,
        )
        return EXIT_BAD_REQUEST

    step_schema: Literal["ap242", "ap214"] = "ap214" if args.ap214 else "ap242"
    try:
        if as_3mf or as_ifc:
            if as_3mf:
                data = render_3mf(built, authorization=authorization)
            else:
                from .export.ifc import ifc_part, render_ifc

                data = render_ifc(
                    [ifc_part(spec, built, card)],
                    name=spec.name,
                    authorization=authorization,
                    schema=ifc_schema or "IFC4",
                )
            # Written beside the target and renamed into place, so an interrupted run leaves
            # no partial file presented as complete (interaction-quality 7.2), under a name
            # unique to this run, so a concurrent build of the same target cannot clobber it.
            from .export.dxf import _atomic_path

            with _atomic_path(args.output) as staging:
                staging.write_bytes(data)
        else:
            # The document's own tolerances, as AP242 semantic PMI: the model the drawing
            # frame and the QIF characteristic render from, so all three carry one value.
            write_step(
                built,
                args.output,
                authorization=authorization,
                schema=step_schema,
                tolerances=tuple(spec.geometric_tolerances),
            )
        digest = hashlib.sha256(args.output.read_bytes()).hexdigest()
    except CapabilityUnavailable as unavailable:
        # Before `ValueError`: the IFC writer not being installed is a missing capability,
        # answered the way a missing geometry kernel is at the top of this function. One exit
        # code for "install something", whichever extra it is.
        print(f"anvilate {command}: {unavailable}", file=err)
        return EXIT_UNBUILT
    except ValueError as failure:  # a GeometryError, or a mesh the 3MF writer refused
        print(f"anvilate {command}: {failure}", file=err)
        return EXIT_BAD_REQUEST
    except OSError as failure:
        # Named by the file the user asked for: the error's own filename is the hidden
        # staging file beside it, a path they never typed and will not find.
        print(
            f"anvilate {command}: could not write {args.output} ({failure.strerror or failure})",
            file=err,
        )
        return EXIT_BAD_REQUEST

    result = {
        "name": spec.name,
        "source": str(args.spec),
        "artifact": {
            "path": str(args.output),
            "format": "3mf" if as_3mf else "ifc" if as_ifc else "step",
            "sha256": digest,
            "pattern": built.pattern,
            "volume_mm3": built.volume_mm3,
            "dimensions_mm": dict(built.dimensions_mm),
            "face_tags": sorted(built.faces),
            "authorization": authorization.status.lower(),
        },
    }
    if args.format == "json":
        if command == "export":
            # `artifact` names which one, as it does for every other export, so the file's
            # own facts go under `built`.
            document = machine_document(
                "export",
                {"name": result["name"], "source": result["source"], "built": result["artifact"]},
                artifact="3mf" if as_3mf else "ifc" if as_ifc else "step",
            )
        else:
            document = machine_document("build", result)
        print(json.dumps(document, indent=2, sort_keys=True), file=out)
    else:
        print(f"{spec.name}: BUILT", file=out)
        if as_3mf:
            from .export.threemf import THREEMF_STANDARD

            print(f"  3MF           {args.output}", file=out)
            print(f"  standard      {THREEMF_STANDARD}", file=out)
        elif as_ifc:
            print(f"  IFC           {args.output}", file=out)
            print(f"  schema        {ifc_schema or 'IFC4'}", file=out)
        else:
            print(f"  STEP          {args.output}", file=out)
            print(f"  schema        {step_schema.upper()}", file=out)
            if spec.geometric_tolerances:
                print(
                    f"  semantic PMI  {len(spec.geometric_tolerances)} geometric tolerance(s)",
                    file=out,
                )
        print(f"  pattern       {built.pattern}", file=out)
        print(f"  volume        {built.volume_mm3:g} mm³", file=out)
        print(f"  semantic faces {', '.join(sorted(built.faces))}", file=out)
        print(f"  authorization  {authorization.status}", file=out)
        print(f"  sha256        {digest}", file=out)
    return EXIT_OK


def _mode_summary(card: Scorecard, spec) -> dict[str, Any]:
    """The failure-mode coverage as `_cli_output.ModeSummary` describes it."""
    report = mode_coverage(card, facts_from_spec(spec))
    return {
        "catalog_size": report.catalog_size,
        "applicable": report.applicable,
        "caveats": [CATALOG_IS_A_FLOOR, UNDECLARABLE_FACTS],
        "modes": [
            {
                "id": entry.mode.id,
                "stage": entry.mode.stage.value,
                "citation": entry.mode.citation,
                "checks": list(entry.checks),
                "tests": list(entry.tests),
                "state": (
                    "addressed"
                    if entry.addressed
                    else ("left_to_a_test" if entry.planned else "unaddressed")
                ),
            }
            for entry in report.entries
        ],
    }


def _needs_summary(card: Scorecard) -> dict[str, Any]:
    """The consolidated needs report as `_cli_output.NeedsSummary` describes it."""
    report = needs_report(card)
    not_evaluated, out_of_depth = card.completeness()
    return {
        "not_evaluated": not_evaluated,
        "out_of_depth": out_of_depth,
        "ordering": LEVERAGE_IS_NOT_IMPORTANCE,
        "items": [
            {
                "declaration": item.need.declaration,
                "takes": item.need.takes,
                "dimension": item.need.dimension,
                "units": list(item.need.units),
                "sources": [source.value for source in item.need.sources],
                "leverage": item.leverage,
                "unblocks": list(item.unblocks),
            }
            for item in report.items
        ],
    }


def _margin_summary(spec, card: Scorecard) -> dict[str, Any]:
    """The declared margins as `_cli_output.MarginSummary` describes them."""
    ledger = ledger_for(card, spec)
    return {
        "entries": [entry.model_dump(mode="json") for entry in ledger.entries],
        "stacks": [
            {
                "quantity": stack.quantity,
                "cumulative": stack.cumulative,
                "physics_limited": stack.physics_limited,
                "elected": stack.elected,
                "multiplication": stack.multiplication(),
                "dominant": [entry.label for entry in stack.dominant()],
            }
            for stack in ledger.stacks()
        ],
        "double_counts": [
            {
                "quantity": double.quantity,
                "kind": double.kind.value,
                "combined": double.combined,
                "origins": sorted({entry.origin for entry in double.entries}),
            }
            for double in ledger.double_counts()
        ],
    }


def _is_terminal(stream: object) -> bool:
    """Whether ``stream`` is an interactive terminal; a file, a pipe or a buffer is not."""
    isatty = getattr(stream, "isatty", None)
    return bool(isatty()) if callable(isatty) else False


def _product_document(paths: list[Path]) -> tuple[Path, dict[str, Any]] | None:
    """The one product document ``paths`` names, or None when they name something else."""
    import yaml

    if len(paths) != 1 or not paths[0].is_file():
        return None
    try:
        document = parse_yaml(paths[0].read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None  # the spec path reports what it cannot read
    if not isinstance(document, dict) or "anvilate_product" not in document:
        return None
    return paths[0], document


def _product_library(path: Path) -> dict[str, Any]:
    """The products beside ``path``, the ``*.product.yaml`` files, by name, with theirs.

    Every sibling is read, so a document the caller did not ask about can be the one that
    fails. `load_product` names the field but not the file, and both callers label whatever
    this raises with the path the caller DID ask about -- so a half-finished draft left in
    the folder was reported as a defect in the document being checked, at a field that
    document got right. The sibling is named here, where it is known.
    """
    import yaml

    from .product import ProductError, load_product
    from .refusal import Remedy

    library: dict[str, Any] = {}
    for sibling in sorted(path.parent.glob("*.product.y*ml")):
        if sibling.resolve() != path.resolve():
            try:
                sub, below = load_product(sibling)
            except (ProductError, yaml.YAMLError, OSError, UnicodeDecodeError) as refused:
                raise ProductError(
                    f"a product document beside it cannot be read: {sibling}: {refused}",
                    remedies=(
                        Remedy(
                            action="correct or move",
                            subject=str(sibling),
                            source="the *.product.yaml files in the folder being read",
                        ),
                    ),
                ) from refused
            library.update(below)
            library[sub.name] = sub
    return library


def _combine_product(args: argparse.Namespace, *, out, err) -> int:
    """``combine`` on a product document: place it, print its summary, write its assembly."""
    import yaml

    from .export.gate import ExportRefused, authorize_export
    from .geometry import GeometryUnavailable
    from .product import (
        ProductError,
        load_product,
        place_product,
        product_tree,
        summarize_product,
        write_product_step,
    )

    if args.picture is not None:
        print("anvilate combine: --picture draws a combination; a product is not drawn yet",
              file=err)  # fmt: skip
        return EXIT_BAD_REQUEST
    try:
        product, library = load_product(args.combination)
        library = {**_product_library(args.combination), **library}
        placed = place_product(product, library=library, root=args.combination.parent)
        summary = summarize_product(
            placed,
            product_tree(product, library=library),
            more=f"any node's full card: anvilate check {args.combination} --node PATH",
        )
    except GeometryUnavailable as failure:
        print(f"anvilate combine: {failure}", file=err)
        return EXIT_UNBUILT
    except (ProductError, yaml.YAMLError, OSError, UnicodeDecodeError) as refused:
        print(f"anvilate combine: {args.combination}: {refused}", file=err)
        return EXIT_BAD_REQUEST
    print(summary, file=out)
    as_ifc = args.output is not None and args.output.suffix.lower() == ".ifc"
    if args.ifc_schema is not None and not as_ifc:
        print(
            "anvilate combine: --ifc-schema chooses the schema of an .ifc --output, and none is "
            "named; drop --ifc-schema, or write an .ifc file",
            file=err,
        )
        return EXIT_BAD_REQUEST
    if as_ifc:
        # Before the gate: an item IFC has no element for is refused as it stands, not after
        # being told to pass --unvalidated for a file it will never get.
        from .export.ifc import product_ifc_parts
        from .refusal import RefusalError

        try:
            parts = product_ifc_parts(product, library=library, root=args.combination.parent)
        except (RefusalError, ValueError) as failure:
            print(f"anvilate combine: {failure}", file=err)
            return EXIT_BAD_REQUEST
    if args.output is not None:
        try:
            authorization = authorize_export(placed.card.flattened(), override=args.unvalidated)
        except ExportRefused as refused:
            print(f"anvilate combine: {refused.unmet}. Pass --unvalidated to write the assembly "
                  "marked unvalidated", file=err)  # fmt: skip
            return EXIT_CODES[summary.status]
        except ValueError as failure:
            print(f"anvilate combine: {failure}. Remove --unvalidated.", file=err)
            return EXIT_BAD_REQUEST
        if as_ifc:
            from .export.dxf import _atomic_path
            from .export.ifc import render_ifc

            data = render_ifc(
                parts,
                name=product.name,
                authorization=authorization,
                schema=args.ifc_schema or "IFC4",
                assembly=product.name,
            )
            with _atomic_path(args.output) as staging:
                staging.write_bytes(data)
        else:
            write_product_step(product, args.output, authorization=authorization, library=library,
                               root=args.combination.parent)  # fmt: skip
        print(f"wrote {args.output} ({authorization.status})", file=out)
    return EXIT_CODES[summary.status]


def _check_product(
    found: tuple[Path, dict[str, Any]], args: argparse.Namespace, *, out, err
) -> int:
    """``check`` on a product document: place it, and print its summary tree or one node.

    Sub-products are read from the other ``*.product.yaml`` files beside it, by name.

    The tree is each item's own card. Beside it go the checks only the WHOLE product has —
    its mass roll-up and budget, how close its items come to each other standing still and
    turning, how its load reaches the floor, its mobility, and its drive train's. Those are
    what `product_screening` derives, and until they were printed here they were reachable
    from Python and from nowhere a user or an agent could see.
    """
    import yaml

    from .geometry import GeometryUnavailable
    from .product import (
        ProductError,
        load_product,
        place_product,
        product_tree,
        summarize_product,
    )
    from .product_screening import _product_scorecard, load_path_supersedes, product_screening
    from .scorecard import Scorecard

    path, _document = found
    try:
        product, library = load_product(path)
        library = {**_product_library(path), **library}
        placed = place_product(product, library=library, root=path.parent)
        tree = product_tree(product, library=library)
        screening = product_screening(product, library=library, root=path.parent)
        whole = Scorecard(entries=screening.entries)
        superseded = load_path_supersedes(placed, screening)
        # The verdict is over both halves at once, with the superseded item entries
        # dropped, so a caster the load path fails is not softened by the same caster's
        # own "no load stated".
        overall = _product_scorecard(placed, screening).status
    except GeometryUnavailable as failure:
        # The same answer `combine` gives, for the same reason: placing a product builds its
        # leaves, so a core install cannot do it. Reported as the missing capability it is,
        # not as a bad request and not -- as it was -- as an internal error.
        print(f"anvilate check: {failure}", file=err)
        return EXIT_UNBUILT
    except (ProductError, yaml.YAMLError, OSError, UnicodeDecodeError) as refused:
        print(f"anvilate check: {path}: {refused}", file=err)
        return EXIT_BAD_REQUEST
    if args.node is not None:
        try:
            card = placed.card.find(args.node)
        except ProductError as refused:
            print(f"anvilate check: {path}: {refused}", file=err)
            return EXIT_BAD_REQUEST
        if args.format == "json":
            document = machine_document(
                "check", {"status": card.status.value, "node": card.model_dump(mode="json")}
            )
            print(json.dumps(document, indent=2), file=out)
        else:
            print(card, file=out)
        return EXIT_CODES[card.status]
    summary = summarize_product(
        placed, tree, more=f"any node's full card: anvilate check {path} --node PATH"
    )
    # The verdict is the worse of the two: a product whose items each pass and whose own
    # mass budget fails has not passed, and reporting the tree's verdict alone would say
    # it had.
    if args.format == "json":
        document = machine_document("check", {
            "status": overall.value, "product": summary.model_dump(mode="json"),
            "whole_product": whole.model_dump(mode="json"),
            "superseded": list(superseded),
        })  # fmt: skip
        print(json.dumps(document, indent=2), file=out)
    else:
        print(summary, file=out)
        if whole.entries:
            print(f"\nthe product as a whole: {whole.status.value}", file=out)
            for entry in whole.entries:
                print(f"  {entry.status.value} — {entry.name}: {entry.detail}", file=out)
        if superseded:
            print(f"\n{len(superseded)} of those answer a check the item's own card above "
                  "could not, because an item is screened before any load path exists: "
                  + ", ".join(superseded), file=out)  # fmt: skip
    return _product_ci_reports(args, path, placed.card, tree, EXIT_CODES[overall], err=err)


def _product_ci_reports(args, path: Path, card, tree, verdict: int, *, err) -> int:
    """The SARIF, JUnit and baseline for a product document, one entry per node.

    A node of a product has no fields of its own in the file — it is an instance of a
    definition — so its findings are annotated on the definition it instantiates, which
    is the thing a reader edits. A node whose definition cannot be found is annotated on
    the document rather than on another node's line.
    """
    from . import __version__
    from .ci import Baseline, compare, product_specs, sarif_json, summary_table, to_junit

    if not any((args.sarif, args.junit, args.baseline, args.write_baseline, args.summary)):
        return verdict
    if args.summary is not None and args.baseline is None:
        print(
            "anvilate check: --summary writes the change table, which needs --baseline to "
            "compare against",
            file=err,
        )
        return EXIT_BAD_REQUEST

    def definitions(node, into: dict[str, str]) -> dict[str, str]:
        into[node.path] = node.definition
        for child in node.children:
            definitions(child, into)
        return into

    specs = product_specs(path.as_posix(), _read_text(path) or "", card, definitions(tree, {}))
    if args.sarif is not None:
        _write_report(
            args.sarif,
            sarif_json(specs, tool_version=__version__, category=args.sarif_category),
        )
    if args.junit is not None:
        _write_report(args.junit, to_junit(specs))
    if args.write_baseline is not None:
        _write_report(args.write_baseline, Baseline.of(specs).to_json())
        print(f"anvilate check: wrote {len(specs)} nodes to {args.write_baseline}; "
              "commit it", file=err)  # fmt: skip
        return EXIT_OK
    if args.baseline is not None:
        try:
            baseline = Baseline.parse(args.baseline.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as unreadable:
            print(f"anvilate check: cannot read {args.baseline}: {unreadable}", file=err)
            return EXIT_BAD_REQUEST
        changes = compare(baseline, specs)
        table = summary_table(changes)
        if args.summary is not None:
            with args.summary.open("a", encoding="utf-8") as handle:
                handle.write(table + "\n")
        news = [line for line in changes if line.change.is_news]
        for line in news:
            print(f"anvilate check: {line}", file=err)
        if news and verdict == EXIT_OK:
            return EXIT_FAILED
    return verdict


def _check(args: argparse.Namespace, *, out, err) -> int:
    """``check``, over one spec or every spec under a directory.

    `headless-automation` asks for "regenerating and revalidating **all specs in a
    repository** on push", so a directory is a valid argument and the exit code is the worst
    verdict across everything found — one failing part fails the run, which is what a merge
    gate needs.
    """
    product = _product_document(args.spec)
    if product is not None:
        return _check_product(product, args, out=out, err=err)
    if args.node is not None:
        print("anvilate check: --node reads a node of a product document; "
              f"{', '.join(str(p) for p in args.spec)} is not one", file=err)  # fmt: skip
        return EXIT_BAD_REQUEST
    modules = _modules(args, err=err, command="check")
    if isinstance(modules, int):
        return modules
    profile = _industry_profile(args, err=err)
    if isinstance(profile, int):
        return profile
    from .screening import screen_spec

    resolved = _resolve(args.spec, err=err)
    if isinstance(resolved, int):
        return resolved
    paths, refused = resolved

    # Progress on stderr, and only for a person watching: a directory of specs can take
    # long enough to look hung, and stdout must stay the result alone so it still pipes.
    # Every document is loaded before any is screened, so each one refused is reported in
    # this run rather than the first one alone, and a refused run prints no cards.
    loaded = _load_all(paths, err=err, command="check")
    if isinstance(loaded, int) or refused:
        return EXIT_BAD_REQUEST

    results = []
    durations: list[float] = []
    for index, (path, spec) in enumerate(loaded, start=1):
        started = time.monotonic()
        if len(paths) > 1:
            _progress(
                err,
                f"screening {path}{_estimate(durations, len(paths) - index + 1)}",
                done=index,
                total=len(paths),
            )
        try:
            card = screen_spec(spec, **_with_modules(modules), **_beside(path, spec))
            if profile is not None:
                from .industry import apply_profile

                item_class = args.item_class or spec.item_class
                if item_class is not None and item_class not in profile.profile.item_classes:
                    print(f"anvilate check: {path} declares item_class {item_class!r}, which "
                          f"{profile.profile.name} does not declare "
                          f"({list(profile.profile.item_classes)})", file=err)  # fmt: skip
                    return EXIT_BAD_REQUEST
                card = apply_profile(card, profile, item_class=item_class).card
            results.append((path, spec, card))
            durations.append(time.monotonic() - started)
        except KeyboardInterrupt:
            raise _Cancelled(
                f"{len(results)} of {len(paths)} spec{'s' if len(paths) != 1 else ''} screened"
            ) from None

    if args.format == "json":
        # A list whatever the count. A shape that changes with the number of arguments is a
        # shape every caller has to branch on, and the branch is wrong the first time a
        # directory happens to hold one spec.
        # `status` and `governing` are the two conclusions the text rendering prints and
        # this payload used to drop. The verdict is recoverable from the exit code, but
        # `governing` is not recoverable at all: it is the worst check by a specific
        # ordering, and a consumer left to recompute it from `entries` is reimplementing
        # `Scorecard.governing()` at every call site. Both are always present, `governing`
        # as null when there is none — a card with nothing to govern and a payload missing
        # the key must not look the same, which is the rule the text line already follows.
        payload = machine_document(
            "check",
            {
                "status": _worst_status(card for _path, _spec, card in results).value,
                "profile": None
                if profile is None
                else {
                    "urn": profile.profile.urn,
                    "version": profile.profile.version,
                    "item_class": args.item_class,
                    "header": profile.header(),
                    "changes": list(profile.changes()),
                },
                "specs": [
                    {
                        "path": str(path),
                        "name": spec.name,
                        "status": card.status.value,
                        "governing": (
                            None
                            if (governing := card.governing()) is None
                            else {"name": governing.name, "status": governing.status.value}
                        ),
                        "scorecard": card.model_dump(mode="json"),
                        "margins": _margin_summary(spec, card),
                        "needs": _needs_summary(card),
                        "failure_modes": _mode_summary(card, spec),
                    }
                    for path, spec, card in results
                ],
            },
        )
        print(json.dumps(payload, indent=2, sort_keys=True), file=out)
    else:
        # The path is printed alongside the name whenever more than one spec ran. Two
        # parts in a repository can share a name — a `bracket.yaml` under two assemblies —
        # and the first version printed the name alone, so a repo-wide run produced two
        # identical blocks and no way to tell which was which.
        if profile is not None:
            print(str(profile) + "\n", file=out)
        for index, (path, spec, card) in enumerate(results):
            if index:
                print("", file=out)
            heading = spec.name if len(results) == 1 else f"{spec.name}  ({path})"
            print(
                _render(
                    heading,
                    card,
                    show_work=args.show_work,
                    system=spec.units.value if spec.units else None,
                    spec=spec,
                ),
                file=out,
            )
            # Only when the spec declares margins: the quickstart's card is byte-for-byte what
            # the README shows, and a spec that states no conservatism has no ledger to print.
            # The JSON payload carries the empty summary either way.
            if spec.constraints.margins:
                ledger = ledger_for(card, spec)
                print("\n" + str(ledger), file=out)
                for result in physics_limited(card, ledger):
                    print(f"  {result}", file=out)
        if len(results) > 1:
            worst = _worst_status(card for _p, _s, card in results)
            statuses = [card.status for _p, _s, card in results]
            print("\n" + _run_summary("specs", statuses, worst), file=out)

    # Every blocking check on stderr, which is what the requirement asks for and what a CI
    # log actually shows. A check that could not run is listed too, labelled as such: it
    # blocks exactly as hard and calling it a failure would be a different claim.
    from .report import ReportSection

    for path, spec, card in results:
        system = spec.units.value if spec.units else None
        for entry in card.entries:
            if entry.status in (CheckStatus.FAIL, CheckStatus.WARNING, CheckStatus.NOT_EVALUATED):
                # The spec's units here too. This line is what a CI log shows, and it is
                # the one place a failing check is reported to somebody who never opens the
                # card — so it printing millimetres for a US document is the same defect
                # with the widest reach.
                verdict = ReportSection(entry=entry).verdict(system=system)
                print(
                    f"anvilate check: {path}: {entry.status.value}: {entry.name} — {verdict}",
                    file=err,
                )
    verdict = max(
        (EXIT_CODES[card.status] for _p, _s, card in results),
        key=_EXIT_SEVERITY.index,
    )
    return _ci_reports(args, results, verdict, out=out, err=err)


def _ci_reports(args, results, verdict: int, *, out, err) -> int:
    """Write the SARIF, JUnit, baseline and summary a CI run asked for, and decide the exit.

    ``verdict`` is the worst status across the cards, which is what the run exits with
    when nothing here has anything worse to say. A sweep against a baseline can: a spec
    the baseline records and the sweep did not find is news on a repository where every
    card passes, and exiting 0 on it would make the gate silent about a part somebody
    deleted or renamed.
    """
    from . import __version__
    from .ci import Baseline, compare, sarif_json, screened, summary_table, to_junit

    wants = (args.sarif, args.junit, args.baseline, args.write_baseline, args.summary)
    if not any(wants):
        return verdict
    if args.summary is not None and args.baseline is None:
        print(
            "anvilate check: --summary writes the change table, which needs --baseline to "
            "compare against",
            file=err,
        )
        return EXIT_BAD_REQUEST
    specs = [
        screened(path.as_posix(), spec.name, card, _read_text(path)) for path, spec, card in results
    ]
    if args.sarif is not None:
        _write_report(
            args.sarif,
            sarif_json(specs, tool_version=__version__, category=args.sarif_category),
        )
    if args.junit is not None:
        _write_report(args.junit, to_junit(specs))
    if args.write_baseline is not None:
        _write_report(args.write_baseline, Baseline.of(specs).to_json())
        print(
            f"anvilate check: wrote {len(specs)} spec"
            f"{'s' if len(specs) != 1 else ''} to {args.write_baseline}; commit it",
            file=err,
        )
        # Writing the baseline is not screening against one. The run records what the
        # repository screens to today, whatever that is, and saying it failed because a
        # part fails would make the command unusable on the day you most need it.
        return EXIT_OK
    if args.baseline is not None:
        try:
            baseline = Baseline.parse(args.baseline.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as unreadable:
            # The decode error too: a baseline saved as UTF-16 by an editor is a file a
            # caller named, and `UnicodeDecodeError` is a `ValueError` that would
            # otherwise reach the top as an internal error about the wrong thing.
            print(f"anvilate check: cannot read {args.baseline}: {unreadable}", file=err)
            return EXIT_BAD_REQUEST
        changes = compare(baseline, specs)
        table = summary_table(changes)
        if args.summary is not None:
            with args.summary.open("a", encoding="utf-8") as handle:
                handle.write(table + "\n")
        news = [line for line in changes if line.change.is_news]
        for line in news:
            print(f"anvilate check: {line}", file=err)
        if news and verdict == EXIT_OK:
            # The cards all passed and the repository still changed in a way a person has
            # to look at. Exiting 0 here is the gate being silent about the one thing it
            # was asked to watch.
            return EXIT_FAILED
    return verdict


def _read_text(path: Path) -> str | None:
    """The document's own text, for its line marks. ``None`` when it cannot be read."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _write_report(path: Path, text: str) -> None:
    """Write a report beside wherever the caller asked, making the folder if it is new."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _resolve(paths: list[Path], *, err, command: str = "check") -> tuple[list[Path], bool] | int:
    """The spec documents behind the arguments, in a stable order.

    A directory is searched; a file named on the command line is taken at its word. The
    difference matters: a document *found* by searching that is not a Design Spec is some
    other YAML file and is skipped — reported, never silently — while one the caller *named*
    is an error, because they said it was a spec and it is not. :func:`_is_a_spec` is what
    that recognition rests on, and it used to be the ``anvilate_spec`` key alone.

    Returns the specs found and whether any candidate was refused, so the caller can report
    the documents that fail to load in the same run before it refuses.
    """
    import yaml

    found: list[Path] = []
    # Every refused candidate is reported before the run refuses, not the first: a sweep
    # that stopped at one left the others to surface one rerun at a time.
    refused = False
    for path in paths:
        if path.is_dir():
            candidates = _candidates(path, err=err, command=command)
            if isinstance(candidates, int):
                return candidates
            for candidate in candidates:
                try:
                    text = candidate.read_text(encoding="utf-8")
                except OSError as failure:
                    # Not "not a Design Spec": the sweep does not know what this file is, and
                    # saying it is something else is the misdescription the YAML case above
                    # settled. A `*.yaml` the tool cannot open is either somebody's part or a
                    # broken symlink where one used to be, and `text = ""` reported both as
                    # a stray file and let the run exit 0 over a part nobody screened — with
                    # a spec that *declares* `anvilate_spec` among them, since the byte probe
                    # cannot read an unreadable file either.
                    print(
                        f"anvilate {command}: {candidate}: could not be read "
                        f"({failure.strerror or failure}), so it was not screened",
                        file=err,
                    )
                    refused = True
                    continue
                except UnicodeDecodeError:
                    # A candidate that is not UTF-8 text gets the same treatment as one that
                    # will not parse, and for the same reason: whether it is somebody's spec
                    # or a stray file is decided on whether it *claims* to be one, and the
                    # claim is still legible in the raw bytes even when the text is not.
                    # `text = ""` alone would report a UTF-16 spec — what Notepad writes when
                    # asked for "Unicode" — as "not a Design Spec, skipped", and the sweep
                    # would exit 0 over a part nobody screened.
                    if _claims_a_spec(candidate):
                        print(
                            f"anvilate {command}: {candidate}: names anvilate_spec and is "
                            f"not valid UTF-8 text, so it was not screened",
                            file=err,
                        )
                        refused = True
                        continue
                    text = ""
                try:
                    document = parse_yaml(text)
                except yaml.YAMLError:
                    # A file that will not parse cannot be told apart from "some other YAML
                    # file" by its keys, because parsing is what reveals them — but its raw
                    # text still can. One that *says* `anvilate_spec` and will not parse is
                    # somebody's broken spec, and skipping it with "not a Design Spec" both
                    # misdescribes it and lets a repository sweep pass over a part nobody
                    # screened. That is the silent green this tool exists to refuse, so it
                    # is a bad request naming the file. A malformed YAML file that claims
                    # nothing is still just a stray file, and is still skipped.
                    if "anvilate_spec" in text:
                        print(
                            f"anvilate {command}: {candidate}: names anvilate_spec and is "
                            f"not valid YAML, so it was not screened",
                            file=err,
                        )
                        refused = True
                        continue
                    document = None
                if isinstance(document, dict) and _is_a_spec(document):
                    found.append(candidate)
                elif isinstance(document, dict) and "anvilate_product" in document:
                    # A product is a tree of items; checked on its own, it prints its tree.
                    print(
                        f"anvilate {command}: {candidate}: a product document; check it on "
                        "its own with `anvilate check` and build it with `anvilate combine`",
                        file=err,
                    )
                elif isinstance(document, dict) and "anvilate_combination" in document:
                    # A combination is several specs and the mates between them. It is
                    # not one of the specs this command screens, and it is not a stray file.
                    print(
                        f"anvilate {command}: {candidate}: a combination document; build "
                        "and check it with `anvilate combine`",
                        file=err,
                    )
                else:
                    print(
                        f"anvilate {command}: {candidate}: not a Design Spec, skipped",
                        file=err,
                    )
            continue
        found.append(path)
    if not found and not refused:
        print(
            f"anvilate {command}: no Design Spec found in " + ", ".join(str(p) for p in paths),
            file=err,
        )
        return EXIT_BAD_REQUEST
    return found, refused


def _render(
    name: str,
    card: Scorecard,
    *,
    show_work: bool = False,
    system: UnitSystem | None = None,
    spec=None,
) -> str:
    """The card as a person reads it, with the governing check named at the end.

    **The governing check is the line a reviewer reads first and the card did not carry
    it.** `Scorecard.governing()` has always known which check is closest to (or furthest
    past) its limit — blocking status first, then utilization — and the calculation report
    prints it. The shell printed the entries in the order they were produced and left the
    reader to rank them.

    It is printed even when there is none, and the reason matters: `governing()` returns
    None when nothing blocks *and* no check carries a safety factor, which is an ordinary
    card of passing deflection checks rather than an error. A missing line and a card with
    nothing to govern must not look the same.

    ``system`` is the spec's own declared unit system, and it was not read. A document
    saying `units: US` had every worked calculation and every comparison printed back to it
    in millimetres and megapascals — the tool ignoring the one line of the document that
    says what the reader works in.
    """
    from .report import ReportSection

    lines = [f"{name}: {card.status.value.upper()}"]
    for entry in card.entries:
        lines.append(f"  {entry.status.value:<14} {entry.name}")
        # Through the report's own renderer, so a comparison verdict is restated in the
        # spec's units rather than the ones it was screened in.
        verdict = ReportSection(entry=entry).verdict(system=system)
        if verdict:
            lines.append(f"                 {verdict}")
        # The clause is what separates this from a spreadsheet, and the shell dropped it.
        # `ScorecardEntry.__str__` has always appended it; this renderer builds its own lines
        # and printed the detail alone, so every cited check read as an uncited one.
        if entry.reference:
            lines.append(f"                 [{entry.reference}]")
        # A third-party module's word, said on the line under its verdict, so it never
        # reads as a check this library ships.
        if entry.origin is not None:
            lines.append(f"                 [{entry.origin}]")
        # A verdict at "1.00 required" whose margin sits inside the capacity reads as no
        # margin at all unless the factor is printed beside it.
        inside = entry.inside_capacity()
        if inside:
            lines.append(f"                 {inside}")
        # The repair hint is the most actionable thing a failing entry carries — where a
        # design inverse exists it is the value that lands exactly on the required margin —
        # and it was printed by the calculation report and by nothing at the shell. A reader
        # was told the check failed and left to solve the inverse themselves.
        # In the spec's own units too: the shell printed the value that lands the margin
        # in the unit the inverse solved in, under a verdict restated in the reader's.
        if entry.repair_hint is not None:
            lines.append(f"                 → {entry.repair_hint.rendered(system=system)}")
        # The library computes a worked calculation for most cited checks and the shell
        # could not show it: a reader at the terminal saw a safety factor and had to open
        # Python, or read the JSON, to find the formula behind it. `--show-work` prints the
        # block the calculation report prints, through the report's own renderer, indented
        # to sit under the entry it belongs to.
        if show_work:
            section = ReportSection(entry=entry)
            worked = section.worked_lines(system=system)
            if worked:
                lines.extend(f"{' ' * 15}{line}" for line in worked)
            else:
                # Said out loud. A check silently missing from a --show-work listing reads
                # as one whose formula was not worth showing, and those are different. The
                # label comes from the section so this surface and the report cannot
                # describe one absent derivation two ways.
                lines.append(f"                 [{section.fallback_label}]")
    governing = card.governing()
    if governing is None:
        lines.append("  governing:     none — nothing blocks and no check carries a margin")
    else:
        lines.append(f"  governing:     {governing.name} ({governing.status.value})")
    # Completeness beside the verdict, stated in both directions. A reader's question is not
    # only what passed but what nobody looked at, and a card that says nothing about its
    # unevaluated checks reads as complete whether it is or not — so the zero is printed too.
    blocked, deferred = card.not_evaluated(), card.out_of_depth()
    lines.append(f"  not evaluated: {len(blocked)}")
    # Its own line, never folded into the one above: a check the engineer deferred and one
    # that could not run are different facts, and one "incomplete" number would let a
    # reader act on the wrong one.
    lines.append(f"  out of depth:  {len(deferred)}")
    unverified = [entry for entry in card.entries if entry.origin is not None]
    if unverified:
        lines.append(
            f"  unverified:    {len(unverified)} from third-party modules, evidence to weigh "
            "rather than validation"
        )
    if spec is not None:
        modes = mode_coverage(card, facts_from_spec(spec))
        if modes.entries:
            # Only when a mode applies: the caveats belong beside a finding, and a card that
            # reaches none of the catalogue would otherwise carry two paragraphs saying so.
            lines.extend(f"  {line}" for line in str(modes).splitlines())
    report = needs_report(card)
    if len(report):
        # Indented under the card and with no blank line before it: a run over a directory
        # separates one spec's block from the next with a blank line, and a blank line
        # inside a block would make the needs list read as a spec of its own.
        lines.extend(f"  {line}" for line in str(report).splitlines())
    elif blocked:
        # The counts disagree with the report, and saying so is the honest end of it: these
        # checks could not run and none of them stated a declaration that would let them.
        lines.append(f"                 {len(blocked)} could not run and none states what it needs")
    return "\n".join(lines)


def _run_summary(noun: str, statuses: list[CheckStatus], worst: CheckStatus) -> str:
    """The one line a reader takes away from a multi-spec run, with its counts.

    `Scorecard.__str__` already argues this one level down: "a reader who sees
    `scorecard FAIL (2 checks)` knows something failed and not which check to fix". The run
    summary had the same shape — `60 specs: FAIL` over a run where 58 passed reads as a run
    that failed wholesale, and a reviewer scanning a CI log cannot tell two broken parts
    from sixty.

    The blocking counts are named only when non-zero, like the card's, so an all-passing run
    stays short. The `N specs: WORST` prefix is unchanged, because it is what the page
    documents and what a log filter greps for.
    """
    tally = Counter(statuses)
    parts = []
    for status, word in (
        (CheckStatus.FAIL, "failed"),
        (CheckStatus.NOT_EVALUATED, "not evaluated"),
        (CheckStatus.WARNING, "warning"),
        (CheckStatus.OVER_MARGIN, "over margin"),
    ):
        if tally[status]:
            parts.append(f"{tally[status]} {word}")
    if tally[CheckStatus.PASS]:
        parts.append(f"{tally[CheckStatus.PASS]} passed")
    counts = f" — {', '.join(parts)}" if parts else ""
    return f"{len(statuses)} {noun}: {worst.value.upper()}{counts}"


def _worst_status(cards):
    """The blocking-worst status over a run, which both renderings report.

    One function rather than two, because the text summary and the JSON payload disagreeing
    about the verdict of the same run is the defect that having two of them invites.
    """
    return max((card.status for card in cards), key=_BLOCKING_ORDER.index)


# What a character this library prints becomes on a stream that cannot encode it — a dumb
# terminal, `LANG=C`, a CI log opened as ASCII. Spellings a reader understands, not `?`: a
# clause sign read as "Sec." still sends them to the clause.
#: Greek letters are spelled from their Unicode names instead, by `_spelled`.
_GREEK_LETTER = re.compile(r"^GREEK (SMALL|CAPITAL) LETTER (?:FINAL )?([A-Z]+)$")

_ASCII_SPELLINGS = {
    "§": "Sec.",
    "→": "->",
    "←": "<-",
    "↔": "<->",
    "≤": "<=",
    "≥": ">=",
    "≠": "!=",
    "≈": "~=",
    "≪": "<<",
    "≫": ">>",
    "≲": "<~",
    "≳": ">~",
    "≷": "><",
    "∝": "prop.to",
    "∞": "inf",
    "±": "+/-",
    "∓": "-/+",
    "×": "x",
    "·": "*",
    "⋅": "*",
    "÷": "/",
    "−": "-",
    "–": "-",
    "—": "--",
    "µ": "u",
    "μ": "u",
    "°": " deg",
    "√": "sqrt",
    "…": "...",
    "‘": "'",
    "’": "'",
    "“": '"',
    "”": '"',
    # Feet and inches, and the prime that ACI's `f'c` is written with.
    "′": "'",
    "″": '"',
    # Vulgar fractions are spelled rather than left to the NFKD layer below, which
    # decomposes them through a FRACTION SLASH and would render one half as "12".
    "½": "1/2",
    "¼": "1/4",
    "¾": "3/4",
    "⅓": "1/3",
    "⅔": "2/3",
    # The diameter sign, and the stroked O a GD&T refusal uses for it. A refusal that says
    # "drop the Ø" has to be able to name the character it is asking about.
    "⌀": "dia",
    "Ø": "dia",
    "ø": "o",
    # GD&T: the characteristic symbols and the material-condition modifiers. No font
    # fallback reaches these, and a geometric tolerance printed as `?` says nothing.
    "⊥": "perp",
    "∥": "parallel",
    "∠": "angle",
    "⌖": "position",
    "⌭": "cylindricity",
    "⌯": "symmetry",
    "⌓": "profile",
    "⌒": "arc",
    "⌰": "total-runout",
    "○": "circularity",
    "◎": "concentricity",
    "▱": "flatness",
    "↗": "runout",
    "Ⓜ": "(M)",
    "Ⓟ": "(P)",
    "Ⓣ": "(T)",
    "Ⓛ": "(L)",
    "Ⓕ": "(F)",
    "Ⓢ": "(S)",
    # Operators that appear in a printed derivation.
    "∂": "d",
    "∇": "grad",
    "∫": "integral",
    "∏": "product",
    "∈": "in",
    "⌈": "ceil(",
    "⌉": ")",
    "⌊": "floor(",
    "⌋": ")",
    "⟨": "<",
    "⟩": ">",
    "〈": "<",
    "〉": ">",
    "ℏ": "hbar",
    "ℓ": "l",
    "Å": "Angstrom",
    # U+2206 INCREMENT is not U+0394 GREEK CAPITAL LETTER DELTA, which the Greek rule
    # spells; the package writes both, and the two look identical in a diff. The same trap
    # as the two micro signs above and the two dot operators.
    "∆": "delta ",
    # The replacement character already means "a character that could not be carried", so
    # the question mark is its spelling rather than the fallback's shrug. Stated, so the
    # completeness gate reads it as a decision.
    "\ufffd": "?",
    # A byte-order mark marks nothing a reader can see. Combining marks are handled by a
    # rule in `_spelled` rather than listed one by one.
    "\ufeff": "",
}


#: Superscript characters, and the dot a superscript decimal is written with. `MPa⁰⋅⁵` is a
#: unit this library prints, and spelling it character by character would give `MPa^0*5` --
#: a product where there is an exponent. A run is read as one exponent instead.
_SUPERSCRIPTS = {
    "⁰": "0",
    "¹": "1",
    "²": "2",
    "³": "3",
    "⁴": "4",
    "⁵": "5",
    "⁶": "6",
    "⁷": "7",
    "⁸": "8",
    "⁹": "9",
    "⁻": "-",
    "⁺": "+",
    "ⁿ": "n",
    "⋅": ".",
    "ᵀ": "T",
    "ᵖ": "p",
    "ᵗ": "t",
    "ᶠ": "f",
}

#: Subscripts, read as one index for the same reason: `σ₀₂` is `sigma_02`, not `sigma_0_2`.
_SUBSCRIPTS = {
    "₀": "0",
    "₁": "1",
    "₂": "2",
    "₃": "3",
    "₄": "4",
    "₅": "5",
    "₆": "6",
    "₇": "7",
    "₈": "8",
    "₉": "9",
    "ᵢ": "i",
    "ₐ": "a",
    "ₓ": "x",
    "ₛ": "s",
    "ₜ": "t",
    "ₙ": "n",
    "ₕ": "h",
}


def _spelled(char: str) -> str:
    """One character's ASCII spelling: the table, then an exponent or index, then NFKD.

    Greek is a rule rather than two dozen table entries, and deliberately so: a table entry
    is a character in this file, every character in this package has to draw as a real glyph
    in the PDF report, and `test_every_character_the_package_writes_has_a_real_glyph` is what
    said so -- it failed on the Greek capitals a first draft listed here, none of which this
    library ever prints. `unicodedata` already knows their names.

    The NFKD layer is what keeps accented letters out of the table. A citation's author is
    written with the letter they use -- `Lamé`, `Ćurković` -- and decomposition strips the
    mark and leaves the letter, which is the spelling a reader wants and not one worth
    hand-listing per name. It is tried last because it would otherwise turn `²` into `2`,
    losing the exponent, and `½` into `12`.
    """
    if char in _ASCII_SPELLINGS:
        return _ASCII_SPELLINGS[char]
    if char in _SUPERSCRIPTS:
        return f"^{_SUPERSCRIPTS[char]}"
    if char in _SUBSCRIPTS:
        return f"_{_SUBSCRIPTS[char]}"
    if unicodedata.combining(char):
        return ""
    greek = _GREEK_LETTER.match(unicodedata.name(char, ""))
    if greek is not None:
        word = greek.group(2).lower()
        return word.capitalize() if greek.group(1) == "CAPITAL" else word
    decomposed = unicodedata.normalize("NFKD", char)
    if decomposed != char:
        return "".join(c if ord(c) < 128 else _spelled(c) for c in decomposed)
    return "?"


#: The one superscript character that means something else on its own. `⁰⋅⁵` is an exponent's
#: decimal point, while the `⋅` in `a⋅b` is a product, so a run of nothing but these is not
#: read as an exponent and falls through to the table, which spells it `*`.
_AMBIGUOUS_SCRIPTS = frozenset({"⋅"})


def _run_length(text: str, start: int, table: dict[str, str]) -> int:
    """How many characters from `start` form one exponent or index.

    Zero unless the run holds a character that can only be a superscript or a subscript, so
    that a lone dot operator is spelled as the product it is.
    """
    end = start
    while end < len(text) and text[end] in table:
        end += 1
    if not any(char not in _AMBIGUOUS_SCRIPTS for char in text[start:end]):
        return 0
    return end - start


def _ascii_spelling(error: UnicodeError) -> tuple[str, int]:
    """Transliterate what the stream cannot encode, falling back to `?` for the rest.

    The handler is given the whole unencodable run, so an exponent or an index arrives
    intact and is spelled with one marker rather than one per digit -- `σ₀₂` is `sigma_02`.
    """
    assert isinstance(error, UnicodeEncodeError)
    text = error.object[error.start : error.end]
    spelled: list[str] = []
    index = 0
    while index < len(text):
        for table, marker in ((_SUPERSCRIPTS, "^"), (_SUBSCRIPTS, "_")):
            length = _run_length(text, index, table)
            if length:
                spelled.append(
                    marker + "".join(table[char] for char in text[index : index + length])
                )
                index += length
                break
        else:
            spelled.append(_spelled(text[index]))
            index += 1
    return "".join(spelled), error.end


def _json_escape(error: UnicodeError) -> tuple[str, int]:
    """Escape what the stream cannot encode as JSON does, so the document is unchanged."""
    assert isinstance(error, UnicodeEncodeError)
    text = error.object[error.start : error.end]
    escaped = "".join(
        f"\\u{ord(char):04x}"
        if ord(char) < 0x10000
        else "".join(f"\\u{unit:04x}" for unit in _surrogates(ord(char)))
        for char in text
    )
    return escaped, error.end


def _surrogates(code: int) -> tuple[int, int]:
    code -= 0x10000
    return 0xD800 + (code >> 10), 0xDC00 + (code & 0x3FF)


codecs.register_error("anvilate-ascii", _ascii_spelling)
codecs.register_error("anvilate-json", _json_escape)


def _degrade_gracefully(json_requested: bool) -> None:
    """Keep the real streams writable when they cannot encode what the library prints.

    Only characters the stream cannot encode are touched: a UTF-8 terminal sees exactly what
    it always did. JSON gets `\\u` escapes, which leave the document it describes unchanged;
    text gets ASCII spellings a reader can follow.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            handler = (
                "anvilate-json" if json_requested and stream is sys.stdout else "anvilate-ascii"
            )
            stream.reconfigure(errors=handler)


class _Wrapped(io.TextIOBase):
    """A text stream that wraps each line it is given to ``width`` columns.

    Continuation lines are indented under the line they continue, words are never broken, and
    a line already within the width passes through untouched. Only a terminal gets one: a
    pipe or a file receives exactly the lines the command wrote.
    """

    def __init__(self, target: TextIO, width: int) -> None:
        self._target = target
        self._width = width
        self._pending = ""

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        self._pending += text
        *lines, self._pending = self._pending.split("\n")
        for line in lines:
            self._target.write(self._wrap(line) + "\n")
        return len(text)

    def flush(self) -> None:
        if self._pending:
            self._target.write(self._wrap(self._pending))
            self._pending = ""
        self._target.flush()

    def _wrap(self, line: str) -> str:
        if len(line) <= self._width:
            return line
        indent = line[: len(line) - len(line.lstrip())]
        return textwrap.fill(
            line.strip(),
            width=self._width,
            initial_indent=indent,
            subsequent_indent=indent + "    ",
            break_long_words=False,
            break_on_hyphens=False,
        )


def _for_the_terminal(stream: TextIO, json_requested: bool) -> TextIO:
    """``stream`` wrapped to the terminal's width when a person is reading text on it."""
    if json_requested or not _is_terminal(stream):
        return stream
    width = shutil.get_terminal_size(fallback=(100, 24)).columns
    return _Wrapped(stream, max(width, 40))  # type: ignore[return-value]


def main() -> None:
    """The ``anvilate`` console script."""
    json_requested = _wants_json(sys.argv[1:])
    _degrade_gracefully(json_requested)
    out = _for_the_terminal(sys.stdout, json_requested)
    try:
        code = run(stdout=out)
        out.flush()
    except BrokenPipeError:
        # Nothing more can reach the reader, and the interpreter's own flush at exit would
        # raise again and print a traceback, so stdout is pointed at the null device.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        code = EXIT_BROKEN_PIPE
    raise SystemExit(code)


if __name__ == "__main__":  # pragma: no cover - exercised as a subprocess in the tests
    main()
