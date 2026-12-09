"""The next step: what a result says to do, derived from the result alone.

An agent that has just screened a part has a card and no plan. Left to itself it stops at
the first green line, or retries the same call, or asks the person what to do about a
failure the card already knows how to repair. :func:`next_steps` turns a card into an
ordered list of typed steps, each naming the tool to call, what to pass it, and why, by
one fixed precedence:

1. a refusal's own remedies;
2. failed checks whose design inverse solved a corrective value (re-validate with it);
3. failed checks with no solved value (re-validate after moving the named parameter);
4. tiers the document demands that did not run (build the solid; run the FEA);
5. checks held back by a value nobody declared, one step per missing declaration;
6. when nothing holds the result back, the export of the review package.

A call that was REFUSED has no card to read, and :func:`steps_after_refusal` turns its own
remedies into the same typed steps, naming the tool to call again. A BUILT PART has no card
either -- geometry is not a verdict -- and :func:`steps_after_build` names the one call that
turns it into one.

Rule 4 never names the call that just returned. The tool that runs a tier is also a tool
whose own result reports that tier, and this release ships no finite-element solver, so a
card read back from ``run_fea_validation`` holds T3 FEA unevaluated for a reason no further
call can mend: derived without ``just_ran``, the step would be "run the FEA", for ever.

The list is a function of the result: the same card gives the same steps, and it is never
empty, because a result short of review always has something left to do, even if that is
exporting a draft. Every tool it names is one the server publishes, which a test holds
against the live catalog.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from pydantic import ConfigDict, Field

from ._models import EMPTY_MAP, FrozenMap, ItemCollection, Named, StatableModel, each_one
from .refusal import RefusalError, Remedy
from .scorecard import (
    CheckStatus,
    Direction,
    RepairHint,
    Scorecard,
    ScorecardEntry,
    written_value,
)

__all__ = [
    "JOURNEY_STAGES",
    "StageState",
    "JourneyState",
    "journey_state",
    "write_review_package",
    "package_standing",
    "NEXT_STEP_TOOLS",
    "NextStep",
    "NextSteps",
    "next_steps",
    "steps_after_refusal",
    "steps_after_build",
    "ADVISORY_ARGUMENTS",
]

#: Every tool a step may name. A test holds each against the server's published catalog.
NEXT_STEP_TOOLS = (
    "run_validation",
    "build_combination",
    "build_part",
    "run_fea_validation",
    "export_artifact",
)

# The tools a result is re-checked with, and the export each result's subject supports.
_RECHECK_TOOLS = ("run_validation", "build_combination")
_EXPORTS = ("review_package", "step")

# A tier the card reports as an entry of its own when the document demands it and it did
# not run, and the tool that runs it.
_TIER_TOOLS = {"T0 geometry": "build_part", "T3 FEA": "run_fea_validation"}


class _JourneyInputError(RefusalError, ValueError):
    """A next-step input that cannot be used without correction."""


#: The argument names a step uses for an EDIT the caller makes to the document, which no
#: tool takes as an argument of its own. Every other key a step carries is a real argument
#: of the tool it names, passed as it stands. The two can never be confused, because a test
#: holds these names against every published tool's input schema and fails if one collides.
ADVISORY_ARGUMENTS = frozenset({"set", "to", "change", "declare"})


class NextStep(StatableModel):
    """One step: the tool to call, what to pass it beyond the subject, and why.

    ``arguments`` is either the tool's own arguments, passed as they stand, or the edit to
    make to the document first, under one of :data:`ADVISORY_ARGUMENTS`. The distinction is
    load-bearing, so the values are JSON values and not only strings: the export step used
    to read ``draft="true"``, and an agent that passed the step's arguments to the tool
    they name -- the one thing the typed steps exist for -- was refused with
    ``-32602 export_artifact.draft must be a JSON boolean; got str``. The only step whose
    arguments were literally passable was the only one that could not be passed.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    tool: Named
    arguments: FrozenMap[str, str | bool] = Field(default_factory=lambda: EMPTY_MAP)
    reason: Named

    def __str__(self) -> str:
        passed = ", ".join(f"{k}={v}" for k, v in self.arguments.items())
        return f"{self.tool}({passed}): {self.reason}"


class NextSteps(ItemCollection, StatableModel):
    """The ordered steps a result names, first the one that matters most."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    steps: tuple[NextStep, ...] = Field(min_length=1)


#: Significant figures a step's value is written to. Four is what a person acts on; the
#: solve's own 28.65188969577009 mm is not a number anybody cuts metal to.
_FIGURES = 4

#: Where a Design Spec keeps the parameters a screen names, in the order a lever is looked
#: for. The lever itself is tried first, for a document that holds it at the top.
_SPEC_SECTIONS = ("element_params", "constraints", "acceptance")


def _rounded(value: float, direction: Direction) -> float:
    """``value`` as a step writes it: four significant figures, on the safe side.

    One definition, in `scorecard.written_value`. This rounding was written here first,
    because a step is the line an agent applies literally, and for a while the journey was
    the only surface that did it -- the report, the evidence bundle and `anvilate check`
    printed the same hint rounded to the NEAREST four figures, which is below the solve half
    the time. The hint now rounds its own renderings the same way, and a step that rounded
    differently from the page beside it would be a second answer to one question.
    """
    return written_value(value, direction)


def _value(value: float, unit: str | None, direction: Direction) -> str:
    moved = _rounded(value, direction)
    written = f"{int(moved)}" if moved == int(moved) else f"{moved:.{_FIGURES}g}"
    return f"{written} {unit}".strip() if unit else written


def _lever_path(document: Any, lever: str) -> str:
    """Where ``lever`` sits in ``document``, or ``lever`` itself when it sits nowhere.

    A hint names the lever as the SCREEN's parameter -- `diameter` -- because that is the
    argument of the analysis function the screen calls. The caller edits a document, which
    holds it at `element_params.diameter`, and a step that says `set: diameter` leaves them
    to guess which section. Where the document is in hand, the step names the path.
    """
    if not isinstance(document, Mapping):
        return lever
    for candidate in (lever, *(f"{section}.{lever}" for section in _SPEC_SECTIONS)):
        node: Any = document
        for part in candidate.split("."):
            if not isinstance(node, Mapping) or part not in node:
                node = None
                break
            node = node[part]
        if node is not None:
            return candidate
    return lever


def steps_after_refusal(tool: str, remedies: Sequence[str]) -> tuple[NextStep, ...]:
    """The steps a REFUSED call names: call it again, each time with one correction.

    A refusal already travels with what to write instead. Until this, it travelled as
    prose in the error, beside a result whose steps were typed — so the one answer an
    agent is most likely to act on blindly was the one it had to parse.

    ``tool`` is whichever tool was called, and it is NOT held against
    :data:`NEXT_STEP_TOOLS`. That list is the tools a step DERIVED FROM A CARD may name —
    five of them — and a refusal is a call of any kind that did not happen, so every tool
    the server publishes can raise one. Holding a refusal to the derived list turned a
    clean refusal of `describe_part` into an exception out of this module, which is the
    opposite of what a refusal path is for. What the name is held to lives where the
    catalog does: the agent-surface test refuses every published tool in turn and reads
    the steps back.

    A refusal with no remedy of its own produces no step rather than an invented one — the
    caller is told what was wrong and this has nothing to add to it.
    """
    if not isinstance(tool, str) or not tool.strip():
        raise _JourneyInputError(
            f"tool is the name of the call that was refused; got {tool!r}",
            remedies=(Remedy(action="replace", subject="tool", source="the tool result"),),
        )
    return tuple(
        NextStep(tool=tool, reason=f"the call was refused: {remedy}")
        for remedy in dict.fromkeys(each_one(remedies, str, named="remedies"))
    )


def steps_after_build() -> tuple[NextStep, ...]:
    """The step a BUILT PART names: validate it.

    ``build_part`` answers with a B-Rep summary and no scorecard, so there is nothing for
    :func:`next_steps` to read. That is not the same as nothing to do. A solid that exists
    states no verdict about itself, and an agent holding one has a reason to believe the
    design is further along than it is -- the one failure mode this module exists to close.
    """
    return (
        NextStep(
            tool="run_validation",
            reason="the part is built; geometry is not a verdict, so run the tiers the "
            "document asks for",
        ),
    )


def _why(hint: RepairHint | None) -> str:
    """The hint's own provenance, as a clause on the step that carries out the hint.

    The provenance is why the value is the value, and it was reaching the caller in the
    structured card and nowhere in the step they act on. Two of them now name what a
    catalogue lists beside a solved value -- *ISO 54:1996 series I lists 5 mm next* for a
    module, *ISO 261 lists M27 next* for a bolt -- and a step reading only "set module =
    4.505 mm" is the one place that cannot be seen. A directional hint's provenance says
    why no single value exists at all, which is the whole content of that step.
    """
    if hint is None or not hint.provenance:
        return ""
    return f" -- {hint.provenance}"


def next_steps(
    card: Scorecard,
    *,
    remedies: Sequence[str] = (),
    tool: str = "run_validation",
    export_format: str = "review_package",
    just_ran: str | None = None,
    document: Mapping[str, Any] | None = None,
) -> tuple[NextStep, ...]:
    """The steps ``card`` calls for, by the precedence in this module's docstring.

    ``tool`` is the call that produced the card and re-checks it once changed:
    ``run_validation`` for a spec, ``build_combination`` for a combination. ``remedies`` are
    a refusal's own remedies, when that call was refused; each becomes a step re-calling
    ``tool`` with that correction, ahead of everything else. ``export_format`` is what the
    result's subject exports as when nothing holds it back: ``review_package`` for a
    screening (``draft`` when a check has no verdict nothing here can supply), ``step`` for
    a combination. ``just_ran`` is the tool whose result this card IS, when that tool runs a
    tier of its own: no step names it, because calling it again is the call that just
    returned. ``document`` is the Design Spec the card was read from, as data, when the
    caller has it: each lever is then named by the path that document holds it at, which is
    what the caller edits.
    """
    if export_format not in _EXPORTS:
        raise _JourneyInputError(
            f"export_format {export_format!r} is not one a step may name ({list(_EXPORTS)})",
            remedies=(Remedy(action="replace", subject="export_format", source="the tool result"),),
        )
    if not isinstance(card, Scorecard):
        raise _JourneyInputError(
            "card must be a Scorecard",
            remedies=(Remedy(action="replace", subject="card", source="the tool result"),),
        )
    if tool not in _RECHECK_TOOLS:
        raise _JourneyInputError(
            f"tool {tool!r} is not one a step may name to re-check ({list(_RECHECK_TOOLS)})",
            remedies=(Remedy(action="replace", subject="tool", source="the tool result"),),
        )
    if just_ran is not None and just_ran not in NEXT_STEP_TOOLS:
        raise _JourneyInputError(
            f"just_ran {just_ran!r} is not a tool a step may name ({list(NEXT_STEP_TOOLS)})",
            remedies=(Remedy(action="replace", subject="just_ran", source="the tool result"),),
        )
    remedies = each_one(remedies, str, named="remedies")
    steps = [NextStep(tool=tool, reason=f"the call was refused: {remedy}") for remedy in remedies]
    failed = [e for e in card.entries if e.status is CheckStatus.FAIL]
    # ONE STEP PER LEVER, not per check. Two checks on one element can name the same
    # parameter with different values -- a 10 mm cover plate failing bending and flatness
    # asked for 28.6 mm and 13.2 mm of the same thickness -- and this emitted a `set` step
    # for each, in card order. An agent that applied them in order kept whichever came
    # last, which was the SMALLER value in eleven of the twenty-four (pair, required
    # factor) cases the corpus holds -- five of its ten contested pairs -- and the
    # check it had just repaired was failing again. `governing_repairs` collapses them to
    # the value that satisfies both and names a parameter no value can satisfy.
    governing, contested = card.governing_repairs()
    claimants: dict[str, list[ScorecardEntry]] = {}
    for entry in failed:
        if entry.repair_hint is not None:
            claimants.setdefault(entry.repair_hint.parameter, []).append(entry)
    for hint in governing:
        owners = claimants.get(hint.parameter)
        if not owners or hint.corrective_value is None:
            continue
        named = next((e for e in owners if e.repair_hint == hint), owners[0])
        value = _value(hint.corrective_value, hint.unit, hint.direction)
        lever = _lever_path(document, hint.parameter)
        # What the others asked of the same lever, as a fact about the card rather than a
        # promise about the result: the governing value is the one that satisfies all of
        # them, and saying so is a claim the caller cannot check from the step.
        others = [
            f"{e.name} asks {_value(h.corrective_value, h.unit, h.direction)}"
            for e in owners
            if e is not named and (h := e.repair_hint).corrective_value is not None
        ]
        beside = f" ({'; '.join(others)})" if others else ""
        steps.append(NextStep(
            tool=tool, arguments={"set": lever, "to": value},
            reason=f"{named.name} fails; its inverse solves {lever} = {value}{beside}"
                   f"{_why(named.repair_hint)}",
        ))  # fmt: skip
    solved = {hint.parameter for hint in governing if hint.corrective_value is not None}
    for entry in failed:
        hint = entry.repair_hint
        if hint is not None and (hint.parameter in solved or hint.parameter in contested):
            continue
        if hint is None or hint.corrective_value is None:
            move = (f"{hint.direction.value} {_lever_path(document, hint.parameter)}"
                    if hint is not None else "revise the design")  # fmt: skip
            reason = f"{entry.name} fails; {move}, then re-validate{_why(hint)}"
            steps.append(NextStep(tool=tool, arguments={"change": move}, reason=reason))
    # A lever two checks pull APART has no value to set, and emitting one of them would be
    # telling the caller to undo the other. The step names both checks and asks for the
    # change that is not a repair.
    for parameter in contested:
        owners = claimants.get(parameter, ())
        lever = _lever_path(document, parameter)
        pulling = " and ".join(
            f"{e.name} wants it {e.repair_hint.direction.value}d" for e in owners
        )
        steps.append(NextStep(
            tool=tool, arguments={"change": f"resolve {lever}"},
            reason=f"{owners[0].name} fails; {pulling}, so no value of {lever} satisfies "
            "both and the design has to change elsewhere",
        ))  # fmt: skip
    unrun = [e for e in card.entries if e.status is CheckStatus.NOT_EVALUATED]
    for entry in unrun:
        if entry.name in _TIER_TOOLS and not entry.needs and _TIER_TOOLS[entry.name] != just_ran:
            steps.append(NextStep(tool=_TIER_TOOLS[entry.name],
                                  reason=f"the document demands {entry.name}, which did not "
                                         "run"))  # fmt: skip
    declared: dict[str, list[str]] = {}
    for entry in unrun:
        for need in entry.needs:
            declared.setdefault(need.declaration, []).append(entry.name)
    first = {}
    for entry in unrun:
        for need in entry.needs:
            first.setdefault(need.declaration, need.takes)
    for declaration, held in declared.items():
        steps.append(NextStep(
            tool=tool, arguments={"declare": declaration},
            reason=f"declare {declaration} ({first[declaration]}); it holds back "
                   f"{', '.join(dict.fromkeys(held))}",
        ))  # fmt: skip
    if not steps:
        silent = [e.name for e in unrun]
        reason = ("every check has a verdict; write the review package" if not silent
                  else f"nothing here can supply what {', '.join(silent)} need; write the "
                       "review package as a draft, those checks marked not evaluated")  # fmt: skip
        arguments: dict[str, str | bool] = {"format": export_format}
        if silent and export_format == "review_package":
            arguments["draft"] = True
        steps.append(NextStep(tool="export_artifact", arguments=arguments, reason=reason))
    return tuple(steps)


#: The stages a design passes through, in order.
JOURNEY_STAGES = ("described", "screened", "simulated", "optimized", "review_ready")


class StageState(StatableModel):
    """One stage: reached, not reached (with the gaps that hold it back), or not applicable."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    stage: Named
    state: str = Field(pattern=r"^(reached|not_reached|not_applicable)$")
    gaps: tuple[Named, ...] = ()

    def __str__(self) -> str:
        held = f": {'; '.join(self.gaps)}" if self.gaps else ""
        return f"{self.stage} {self.state.replace('_', ' ')}{held}"


class JourneyState(StatableModel):
    """The furthest stage a result has reached, and each stage's state.

    ``stage`` is the last stage reached with every applicable stage before it reached too:
    a stage that does not apply is passed over, never counted as reached.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    stage: Named
    stages: tuple[StageState, ...] = Field(min_length=len(JOURNEY_STAGES))

    def __str__(self) -> str:
        return "\n".join([f"journey: {self.stage}", *(f"  {s}" for s in self.stages)])


def journey_state(
    card: Scorecard, *, package_written: bool = False, changed_since: Sequence[str] = ()
) -> JourneyState:
    """How far ``card``'s design has come, and what holds back each later stage.

    ``described``: the document parsed into a card. ``screened``: every check but the FEA
    tier has a verdict; the gaps name those that do not. ``simulated``: the FEA tier the
    document demands has a verdict; not applicable when it demands none. ``optimized``: not
    applicable until a study is declared, which this release cannot run. ``review_ready``:
    every check has a verdict and the review package has been written for this content
    (``package_written``, which only the export that wrote it can say). A package written
    for earlier content no longer counts: ``changed_since`` names the spec fields that
    moved since, and the stage falls back, saying so.
    """
    if not isinstance(card, Scorecard):
        raise _JourneyInputError(
            "card must be a Scorecard",
            remedies=(Remedy(action="replace", subject="card", source="the tool result"),),
        )
    changed_since = each_one(changed_since, str, named="changed_since")
    open_ = [e.name for e in card.entries if e.status is CheckStatus.NOT_EVALUATED]
    fea = [e for e in card.entries if e.name == "T3 FEA"]
    unscreened = [n for n in open_ if n != "T3 FEA"]
    stages = [StageState(stage="described", state="reached")]
    stages.append(StageState(stage="screened", state="not_reached" if unscreened else "reached",
                             gaps=tuple(f"{n} has no verdict" for n in unscreened)))  # fmt: skip
    if not fea:
        stages.append(StageState(stage="simulated", state="not_applicable",
                                 gaps=("the document demands no FEA",)))  # fmt: skip
    elif fea[0].status is CheckStatus.NOT_EVALUATED:
        stages.append(StageState(stage="simulated", state="not_reached",
                                 gaps=("T3 FEA has not run",)))  # fmt: skip
    else:
        stages.append(StageState(stage="simulated", state="reached"))
    stages.append(StageState(stage="optimized", state="not_applicable",
                             gaps=("no study is declared",)))  # fmt: skip
    if changed_since:
        package_gap: tuple[str, ...] = (
            "the review package was written for earlier content; changed since: "
            + ", ".join(changed_since),
        )
    elif package_written:
        package_gap = ()
    else:
        package_gap = ("the review package is not written for this content",)
    ready_gaps = tuple(f"{n} has no verdict" for n in open_) + package_gap
    stages.append(StageState(stage="review_ready",
                             state="not_reached" if ready_gaps else "reached",
                             gaps=ready_gaps))  # fmt: skip
    furthest = "described"
    for state in stages:
        if state.state == "not_reached":
            break
        if state.state == "reached":
            furthest = state.stage
    return JourneyState(stage=furthest, stages=tuple(stages))


def write_review_package(
    spec: Any,
    card: Scorecard,
    sections: Any,
    *,
    stem: str,
    draft: bool,
    toolchain: str,
    write: Callable[[str, bytes], dict[str, Any]],
) -> dict[str, Any]:
    """The review package for one content digest: the bundle, the dossier and a manifest.

    Refused while a check has no verdict, unless ``draft``; a draft is marked draft in every
    file it writes (its file names, the bundle's ``draft`` key, the dossier's first line and
    the manifest). Writing it records no review: the dossier still reads "not yet reviewed"
    until a named reviewer records one, and the manifest says so. ``write(name, data)``
    writes one file and returns where it went (``path``, ``bytes``, ``sha256``).

    **A design a search chose says so here too.** ``apply_search_diff`` records each applied
    study on the spec as ``study_derived`` — which study, its seed, the digest of its full
    record and the paths it moved — so the package reads it off the spec rather than being
    handed it. It goes in the manifest whole, and in the dossier's opening lines, because a
    reviewer deciding what to check should know which numbers nobody chose by hand. Without
    it the only trace was one digest among the per-field digests, which says a field exists
    and nothing about what it says.
    """
    import json

    from .attestation import canonical_json, sha256_hex
    from .review import build_dossier

    unrun = [e.name for e in card.entries if e.status is CheckStatus.NOT_EVALUATED]
    if unrun and not draft:
        raise _JourneyInputError(
            f"a review package is written once every check has a verdict, and "
            f"{', '.join(unrun)} have none. Supply what they need, or ask for a draft, "
            "written marked as one in every file",
            remedies=(Remedy(action="add", subject="draft", source="the export request"),),
        )  # fmt: skip
    digest = sha256_hex(canonical_json(
        {"spec": spec.model_dump(mode="json"), "scorecard": card.model_dump(mode="json")}
    ).encode("utf-8"))  # fmt: skip
    mark = "draft." if draft else ""
    bundle = sections.model_copy(update={"draft": True}) if draft else sections
    dossier = build_dossier(card, toolchain=toolchain)
    head = (f"DRAFT: not review-ready; no verdict for {', '.join(unrun)}" if draft
            else f"Review-ready for content sha256:{digest}")  # fmt: skip
    derived = _study_derivations(spec)
    chosen = [
        f"Study '{record['study']}' (seed {record['seed']}, record "
        f"sha256:{record['record_sha256']}) chose {', '.join(record['changed'])}"
        for record in derived
    ]
    lines = [head, _RECORDS_NO_REVIEW, "",
             *([*chosen, ""] if chosen else []),
             dossier.summary(), "",
             *(item.headline for item in dossier.items)]  # fmt: skip
    files = [
        write(f"{stem}.review.{mark}bundle.json",
              canonical_json(bundle.to_document_dict()).encode("utf-8")),
        write(f"{stem}.review.{mark}dossier.txt", ("\n".join(lines) + "\n").encode("utf-8")),
    ]  # fmt: skip
    state = journey_state(card, package_written=not draft)
    manifest = {
        "package": "anvilate review package",
        "content_sha256": digest,
        "spec_fields": _field_digests(spec),
        "draft": draft,
        "records_review": False,
        "statement": _RECORDS_NO_REVIEW,
        "journey": state.model_dump(mode="json"),
        "study_derived": derived,
        "files": [{"name": _name(f["path"]), "sha256": f["sha256"]} for f in files],
    }
    listed = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    files.append(write(f"{stem}.review.{mark}manifest.json", listed.encode("utf-8")))
    return {"files": tuple(files), "draft": draft, "journey": state.model_dump(mode="json"),
            "content_sha256": digest}  # fmt: skip


_RECORDS_NO_REVIEW = "Writing this package records no review, approval or sign-off."


def _name(path: str) -> str:
    from pathlib import PurePath

    return PurePath(path).name


def _study_derivations(spec: Any) -> list[dict[str, Any]]:
    """Each study the spec says chose part of it, as the spec itself records them.

    Read from the document rather than taken as an argument: a design that came out of a
    search carries that on its face, and a package that had to be TOLD could be written
    without it by a caller who did not know to.
    """
    records = getattr(spec, "study_derived", ()) or ()
    return [
        {"study": str(record.study), "seed": int(record.seed),
         "record_sha256": str(record.record_sha256),
         "changed": [str(path) for path in record.changed]}
        for record in records
    ]  # fmt: skip


def _field_digests(spec: Any) -> dict[str, str]:
    from .attestation import canonical_json, sha256_hex

    return {key: sha256_hex(canonical_json(value).encode("utf-8"))
            for key, value in spec.model_dump(mode="json").items()}  # fmt: skip


def package_standing(manifest: Any, spec: Any, card: Scorecard) -> tuple[bool, tuple[str, ...]]:
    """Whether a written review package still covers this content, and what changed if not.

    Returns ``(written, changed)``: ``written`` is true only for a non-draft package whose
    content digest is this spec and card's; otherwise ``changed`` names the spec fields that
    differ from the ones the package was written for, or the card itself when the spec is
    unchanged and the verdicts moved (a new release screening differently).
    """
    from .attestation import canonical_json, sha256_hex

    if not isinstance(manifest, dict) or manifest.get("draft") is not False:
        return False, ()
    digest = sha256_hex(canonical_json(
        {"spec": spec.model_dump(mode="json"), "scorecard": card.model_dump(mode="json")}
    ).encode("utf-8"))  # fmt: skip
    if manifest.get("content_sha256") == digest:
        return True, ()
    then = manifest.get("spec_fields") or {}
    now = _field_digests(spec)
    changed = tuple(sorted(k for k in {*then, *now} if then.get(k) != now.get(k)))
    return False, changed or ("the scorecard",)
