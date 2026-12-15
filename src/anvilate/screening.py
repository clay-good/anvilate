"""A Design Spec screened on its own terms: the checks the document itself supports.

Every discipline pack screens a *typed element* — a :class:`~anvilate.packs.structural.LiftingLug`,
a ``PipeRun``, a ``ShallowFooting`` — built by hand. Nothing screened a
:class:`~anvilate.spec.DesignSpec`, so the pipeline the specs describe had a hole in the
middle of it: a spec document compiled to the IR and stopped there, and the scorecard came
from a separate object a caller assembled themselves.

This closes the part of that hole the IR can support today, and is explicit about the part
it cannot.

**What the spec carries, this screens.** Explicit tolerances against the declared
manufacturing process's achievable floor; every declared stack-up chain against its own
required clearance band; and the load cases against the classification the ASCE 7
combination generators need. All three are already implemented elsewhere — this is the
dispatcher, not new analysis.

**A reference the databases do not carry is a verdict, not an exception.** A spec names its
material and its standard components as *identifiers* — `AA-6061-T6`, `NEMA23` — and the
whole retrieval doctrine rests on those resolving to a record with a citation behind it.
`anvilate.spec.validate_references` has always been able to check that, and nothing on any
shipped path called it: a spec naming `NOT-A-REAL-ALLOY` screened exactly like one naming
`AA-6061-T6`, because the two halves of the resolution — the spec layer's
`ReferenceResolver` protocol and `anvilate.standards.StandardsResolver`, which satisfies it
— were built to meet and never wired together. They are wired here, and the answer is a
scorecard entry rather than a raised exception, because "this document names a material the
library cannot retrieve" is a fact about the part, and the card is where facts about the
part go. The refusal names the near misses, which is the whole of the retrieval rule.

Pass ``resolver=`` to screen against extended databases — a team's own alloy is a
`MaterialsDatabase.extended` overlay, not a reason to skip the check.

**What the spec does not carry is named, not skipped.** A ``DesignSpec`` states a
material, a process, interfaces, dimensions, tolerances and loads. It does *not* state what
kind of structural element the part is, so no pack screen can be selected from it, and the
T1 analytical tier is reported ``NOT_EVALUATED`` with that reason on every spec. That is a
gap in the IR rather than in this module, and giving the IR an element declaration is a
change to a published schema — so it is stated here rather than guessed at by matching on a
part's name.

**A demanded tier always produces an entry.** If ``acceptance.tiers`` names a tier, this
returns a verdict for it — including ``NOT_EVALUATED`` when the tier was demanded and there
was nothing in the document to run it against. A tier that produced no entries at all would
be a tier the caller asked for and the scorecard silently dropped, and
:attr:`~anvilate.scorecard.Scorecard.passed` would go green on the strength of the checks
that happened to exist.
"""

from __future__ import annotations

import difflib
import importlib
import inspect
import pkgutil
import re
from collections.abc import Callable, Mapping, Sequence
from functools import cache
from math import sqrt
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ._models import (
    EMPTY_MAP,
    FrozenMap,
    ItemCollection,
    RevalidatedModel,
    _is_shorthand_for,
    _near_identifiers,
    _near_materials,
    _reason,
    _refusal_line,
    _withheld_grades,
    rebuilt_quantities,
)
from .analysis.embodied_carbon import EmbodiedCarbonEstimate
from .derivation import Derivation, DerivationAbsence, SymbolValue, Underived
from .loads import combination_derivation
from .scorecard import (
    CheckStatus,
    LifeKind,
    LifeQuantity,
    Need,
    Scorecard,
    ScorecardEntry,
    ValueSource,
)
from .spec import DesignSpec, ReferenceResolver, ScreeningDepth, ValidationTier
from .spec.provenance import Origin, Provenanced
from .spec.validate import _element_reasons, _remedy
from .standards import default_standards_resolver
from .standards.materials import (
    MaterialPropertyUnavailable,
    UnknownMaterialError,
    default_materials_db,
)
from .tolerance.general import ToleranceClass, ToleranceRangeError, resolve_class
from .tolerance.process import tolerance_is_achievable
from .topology import ConstraintTally, tally
from .units import Quantity, spoken

__all__ = [
    "CITED_SOURCES_CHECK",
    "DEPTH_ORDER",
    "SOURCE_CONFIRMATION_CHECK",
    "Structure",
    "StructureMember",
    "carbon_estimate_for",
    "element_registry",
    "screen_spec",
    "screen_structure_element",
]

# Why T1 cannot run when a spec declares no element. Written once because it is quoted in
# the scorecard entry, in the docs page, and in the test that pins it — three places that
# must not drift.
# What a check says it needed, for the consolidated report in `anvilate.needs`. Declared here
# beside the refusals that carry them, so the report is built from what a screen states and
# never from a parse of its detail line.
_NEEDS_AN_ELEMENT = (
    Need(
        declaration="element_type",
        takes="the discipline-pack element this part is, as a tag the element registry carries",
        sources=(ValueSource.USER,),
    ),
    Need(
        declaration="element_params",
        takes="the element's own fields — the dimensions, material and loads its screen reads",
        sources=(ValueSource.USER, ValueSource.DATABASE, ValueSource.MEASUREMENT),
    ),
)
_NEEDS_A_SAFETY_FACTOR = Need(
    declaration="constraints.min_safety_factor",
    takes="the minimum safety factor every judged screen is measured against",
    dimension="dimensionless",
    sources=(ValueSource.STANDARD, ValueSource.USER),
)


def _element_param_needs(refused: ValidationError, model: type[BaseModel]) -> tuple[Need, ...]:
    """The fields a refused element never received, for the consolidated needs report.

    An element missing a required field stopped the whole tier, and its entry named no need,
    so `anvilate check`'s report of what to declare next was empty for it. Only a missing
    field is a need: a quantity typed as a string or a value out of range is a correction of
    something the document did say, which a need would misdescribe as a value nobody
    supplied (docs/declaration-needs.md).
    """
    return tuple(
        Need(
            declaration="element_params." + ".".join(str(part) for part in error["loc"]),
            takes=f"the {model.__name__}'s required `{error['loc'][-1]}`",
            sources=(ValueSource.USER,),
        )
        for error in refused.errors()
        if error.get("type") == "missing" and error.get("loc")
    )


_NEEDS_A_TOLERANCED_DIMENSION = Need(
    declaration="dimensions",
    takes="at least one explicitly toleranced dimension, with its nominal and band",
    sources=(ValueSource.USER, ValueSource.STANDARD),
)
_NEEDS_THE_CHAINS_DIMENSION = Need(
    declaration="dimensions",
    takes="the dimension a declared chain links, with its nominal and band",
    sources=(ValueSource.USER, ValueSource.STANDARD),
)
_NEEDS_A_SEISMIC_BASIS = Need(
    declaration="combination_basis",
    takes=(
        "asce7_lrfd_seismic or asce7_asd_seismic, the basis that reads the seismic "
        "parameters this document already states"
    ),
    sources=(ValueSource.STANDARD, ValueSource.USER),
)
#: The entry a card carries while a value an agent read from a file is unconfirmed, and the
#: entry that holds each cited file to the digest the document recorded. Named, because the
#: export surfaces read the first to tell a draft from a failure.
SOURCE_CONFIRMATION_CHECK = "source confirmation"
CITED_SOURCES_CHECK = "cited sources"

_NEEDS_A_CONFIRMATION = Need(
    declaration="sources[].confirmed_by",
    takes=(
        "the name of the person who checked each agent-read value against its source file, "
        "with sources[].confirmed_on, the date they did. Over MCP it arrives through the form "
        "the client shows the person, `anvilate confirm` typed at a terminal, or a "
        "confirmation file in the output folder, never from the agent"
    ),
    sources=(ValueSource.USER,),
)
_A_DIGEST_MATCHES_OR_IT_DOES_NOT = Underived(
    kind=DerivationAbsence.LOOKUP,
    reason="each cited file is hashed and compared with the SHA-256 the document recorded",
)

_NEEDS_THE_T1_TIER = Need(
    declaration="acceptance.tiers",
    takes="T1_analytical among the demanded tiers, so the element's pack screen runs",
    sources=(ValueSource.USER,),
)
_NEEDS_THE_T2_TIER = Need(
    declaration="acceptance.tiers",
    takes="T2_dfm among the demanded tiers, so the declared bands meet the process floor",
    sources=(ValueSource.USER,),
)
_NEEDS_THE_T3_TIER = Need(
    declaration="acceptance.tiers",
    takes="T3_fea among the demanded tiers, so the declared supports hold the part in a solve",
    sources=(ValueSource.USER,),
)
_NEEDS_THE_T3_MODES = Need(
    declaration="acceptance.tiers",
    takes="T3_fea among the demanded tiers, so the part's first natural frequency is solved",
    sources=(ValueSource.USER,),
)
_NEEDS_A_DECLARED_WALL = Need(
    declaration="element_params.thickness",
    takes="a wall thickness on the declared element, for min_wall to be compared against",
    dimension="[length]",
    units=("mm", "in"),
    sources=(ValueSource.USER, ValueSource.MEASUREMENT),
)
_NEEDS_A_CARBON_BUDGET = Need(
    declaration="carbon.budget",
    takes="the embodied carbon the part may carry, in kg CO2e over the estimate's scope",
    dimension="[mass]",
    units=("kg", "t"),
    sources=(ValueSource.USER, ValueSource.STANDARD),
)
_NEEDS_A_LOAD_NATURE = Need(
    declaration="load_cases[].nature",
    takes="what kind of load each force-carrying case is — dead, live, wind, seismic",
    sources=(ValueSource.STANDARD, ValueSource.USER),
)


_NO_ELEMENT_REASON = (
    "the Design Spec declares no structural element type, so no discipline-pack screen can "
    "be selected from it; declare element_type and element_params, or build the pack's "
    "element and screen that"
)


class StructureMember(RevalidatedModel):
    """One member of a structure, named the same way a spec names a single element.

    The nesting is deliberate rather than a second vocabulary: a member is written with the
    ``element_type``/``element_params`` pair a reader already knows from the document's top
    level, so moving a part into a structure is a change of indentation rather than a
    rewrite.
    """

    model_config = ConfigDict(frozen=True)

    element_type: str
    element_params: FrozenMap[str, Any] = Field(default_factory=lambda: EMPTY_MAP)

    _a_quantity_survives_a_round_trip = field_validator("element_params", mode="before")(
        # A member's parameters are the same `Any`-typed map a top-level element declares,
        # and `DesignSpec`'s own repair does not reach them: it rebuilds the two-key shape
        # one level down, and a member's quantities are two levels down, inside a list. So a
        # structure written to disk came back with every member's dimensions as mappings and
        # every member refused by its own pack model.
        staticmethod(rebuilt_quantities)
    )


class Structure(ItemCollection, BaseModel):
    """Several elements screened into one card, so a document can describe a whole assembly.

    `screen_structure` in the structural pack takes a *list* of members, so no single tag
    addressed it and a spec describing a frame could name only one of its members. This is
    the element that closes that: ``element_type: structure`` with the members underneath.

    Each member is dispatched through the same registry a top-level element goes through, so
    a member reaches exactly the screen it would have reached on its own — including the
    refusals. A member that cannot be screened is NOT_EVALUATED naming itself, and the
    other members still run: a frame is not un-screened because one brace was misspelt.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    # A tuple, not a list, and `frozen=True` is the reason. Frozen refuses attribute
    # *assignment*; it says nothing about the value. As a list, `structure.members.append(...)`
    # and `.clear()` both worked on a frozen model — and `.clear()` walks straight through the
    # `min_length=1` below, leaving a Structure with no members, a state the constructor
    # refuses. Worse than the empty case: a structure screened and then appended to carries a
    # scorecard computed over members it no longer has.
    members: tuple[StructureMember, ...] = Field(min_length=1)


def _tag(name: str) -> str:
    """``LiftingLug`` as ``lifting_lug`` — the tag a document writes."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


@cache
def element_registry() -> Mapping[str, tuple[type[BaseModel], Callable[..., Scorecard]]]:
    """Every pack element a spec can name, mapped to its model and its screen.

    **Derived from the packs, not typed here.** Each `anvilate.packs.*` module exports its
    screens as ``screen_*``, and each takes the element it screens as its first parameter;
    the tag is that model's own name in snake case. So a pack that ships a new element
    registers it by existing, and a registry written as a list would be a list that goes
    stale silently — which is the failure mode this module already documents for the tier
    it could not run.

    `screen_structure` in the structural pack takes a *list* of members rather than one
    element, so it is skipped by the same rule that selects the others rather than by name.
    What a document needs from it is here instead, as the one entry this function adds to
    what the packs give it: :class:`Structure`, under the tag ``structure``, which dispatches
    each member back through this same registry. It is registered here rather than in a pack
    because it belongs to no discipline — a structure's members can come from any of them.

    The mapping is read-only: it is cached, so every caller holds the same one.
    """
    from . import packs

    found: dict[str, tuple[type[BaseModel], Callable[..., Scorecard]]] = {}
    for info in pkgutil.iter_modules(packs.__path__, "anvilate.packs."):
        module = importlib.import_module(info.name)
        for name in sorted(getattr(module, "__all__", ())):
            if not name.startswith("screen_"):
                continue
            screen = getattr(module, name)
            first = next(iter(inspect.signature(screen).parameters.values()), None)
            annotation = first.annotation if first is not None else None
            if isinstance(annotation, str):
                annotation = getattr(module, annotation, None)
            if not (isinstance(annotation, type) and issubclass(annotation, BaseModel)):
                continue
            tag = _tag(annotation.__name__)
            if tag in found:  # pragma: no cover - the pack tags are distinct today
                raise RuntimeError(
                    f"two pack elements answer to {tag!r}: {found[tag][0].__name__} and "
                    f"{annotation.__name__}; a document naming it would screen the wrong one"
                )
            found[tag] = (annotation, screen)
    found[_tag(Structure.__name__)] = (Structure, screen_structure_element)
    # Read-only, because the cache hands every caller this same object: a `pop` on a
    # plain dict would unregister the element for the rest of the process.
    return MappingProxyType(found)


@cache
def _screen_parameters(screen: Callable[..., Scorecard]) -> Mapping[str, inspect.Parameter]:
    """``screen``'s parameters, derived once per pack function.

    `_screen_element` asks which optional keywords a pack screen accepts, and re-derived the
    whole signature on every call to do it — 14% of the time to screen one lifting lug, and
    a merge gate runs this over every spec in a repository. A function's signature does not
    change, and the registry hands back the same function objects every time, so the map is
    memoised on the function itself.
    """
    return inspect.signature(screen).parameters


def _screen_element(
    tag: str,
    params: Mapping[str, Any],
    min_safety_factor: float | None,
    max_safety_factor: float | None = None,
) -> list[ScorecardEntry]:
    """The entries one declared element produces, or one saying why there are none.

    Every failure to reach the pack is reported as NOT_EVALUATED naming what went wrong: an
    unknown tag, or parameters the element's own model refuses. A screen that could not be
    selected is not a screen that passed, and this is the tier where that matters most.

    Taken as a tag and a parameter map rather than as a spec, because a structure's members
    are declared the same way and must reach the packs down the same path. A second dispatch
    written beside this one would be a second set of refusals to keep in step.
    """
    registry = element_registry()
    entry = registry.get(tag)
    if entry is None:
        meant = _element_spelling(tag, sorted(registry))
        suggestion = f"; did you mean {meant!r}?" if meant else ""
        return [
            ScorecardEntry(
                name="T1 analytical",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"element_type {tag!r} is not one of the "
                    f"{len(registry)}, by module: "
                    f"{_modules_that_cover()}{suggestion}"
                ),
            )
        ]
    model, screen = entry
    try:
        element = model.model_validate(dict(params))
    except ValidationError as refused:
        # With what to do about each, as a spec's own fields get: `hole_dia` is told it
        # nearly names `hole_diameter`, and `load: 60 kN` is shown as a quantity.
        reasons = _element_reasons(refused, model, tag)
        return [
            ScorecardEntry(
                name="T1 analytical",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"element_params do not build a {model.__name__} for element_type "
                    f"{tag!r} — {reasons}"
                ),
                needs=_element_param_needs(refused, model),
            )
        ]
    # Every pack screen takes the element and, for thirteen of the twenty-four, a required
    # safety factor. That is the one thing outside the element the document already states,
    # so it comes from `constraints.min_safety_factor` -- and when the screen requires one
    # and the spec declares none, the tier is NOT_EVALUATED rather than screened against a
    # number this library made up. A safety factor nobody stated is the assumption most
    # worth refusing to make.
    parameters = _screen_parameters(screen)
    wanted = parameters.get("required_safety_factor")
    keywords: dict[str, object] = {}
    if wanted is not None:
        if min_safety_factor is not None:
            keywords["required_safety_factor"] = min_safety_factor
        elif wanted.default is inspect.Parameter.empty:
            return [
                ScorecardEntry(
                    name="T1 analytical",
                    status=CheckStatus.NOT_EVALUATED,
                    detail=(
                        f"the {tag} screen is judged against a required safety "
                        "factor and the spec states none; declare "
                        "constraints.min_safety_factor"
                    ),
                    needs=(_NEEDS_A_SAFETY_FACTOR,),
                )
            ]
    # The band's top, where the screen takes one. `OVER_MARGIN` has been first-class in the
    # scorecard, the exit codes and the QIF export since they were written, and reachable
    # only from a `target_safety_factor` argument no document could set. A spec that states
    # the band and an element whose screen cannot use it is the silent-drop shape this module
    # spends its length refusing, so it is an entry rather than a quietly ignored field.
    if max_safety_factor is not None and "target_safety_factor" in parameters:
        keywords["target_safety_factor"] = max_safety_factor
    try:
        card = screen(element, **keywords)
    except (ValueError, LookupError) as refused:
        # A pack screen's own refusals are facts about the document: an identifier the
        # databases do not carry, a quantity outside the standard's range, a guard the
        # element trips. They were uncaught, so `element_params` naming an alloy the
        # database does not have raised out of `screen_spec` and `anvilate check` printed a
        # traceback where it owed a card — the material entry that says exactly what is
        # wrong was two lines further down the same call.
        #
        # `ValueError` and `LookupError` only: a TypeError or an AttributeError out of a
        # screen is this library's bug, not the document's, and must not be reported as a
        # tri-state result.
        # The refusal's own sentence. It was printed as `UnknownMaterialError: "unknown
        # material 'ASTM-A63'; did you mean ASTM-A36?"`: a class name the reader did not ask
        # for, and a KeyError's repr quotes around a sentence that has its own.
        reason = _reason(refused)
        return [
            ScorecardEntry(
                name="T1 analytical",
                status=CheckStatus.NOT_EVALUATED,
                detail=f"the {tag} screen refused the element it was given: {reason}",
            )
        ]
    # No screen returns an empty card today -- a test calls all 53 with their own examples
    # and asserts it -- and this is what happens if one ever does, which is why it is not
    # excused from coverage: an element that vanished from the scorecard would be silently
    # unscreened, so the empty card becomes an unscreened tier the reader can see.
    if not card.entries:
        return [
            ScorecardEntry(
                name="T1 analytical",
                status=CheckStatus.NOT_EVALUATED,
                detail=f"the {tag} screen produced no checks",
            )
        ]
    entries = list(card.entries)
    # This may be a core orchestration screen: its members already came through this function
    # and carry their owning modules' ids. Core entries and member refusals stay un-namespaced
    # rather than being attributed to a module that does not own them.
    if not screen.__module__.startswith("anvilate.packs."):
        return entries
    module = screen.__module__.rsplit(".", 1)[-1]
    qualified_screen = f"{module}.{screen.__name__}"
    from .limit_states import DEFAULT_LIMIT_STATES
    from .modules import manifest_for

    manifest = manifest_for(module)
    identified: list[ScorecardEntry] = []
    for produced in entries:
        state = DEFAULT_LIMIT_STATES.identify(qualified_screen, produced.name)
        if state is None:
            raise RuntimeError(
                f"{qualified_screen} emitted check {produced.name!r} with no registered "
                "limit state; register it before the module can publish a stable check id"
            )
        identified.append(
            produced.model_copy(update={"check_id": manifest.check_id(str(state.id))})
        )
    entries = identified
    if max_safety_factor is not None:
        # Every safety-factor check is judged against the band the document declared, not
        # only the checks whose screen happens to take a `target_safety_factor` argument.
        # One of the twenty-four did when the field shipped, and a spec asking to be told
        # where it is over-engineered was answered "this screen cannot" for the other
        # twenty-three. The entry carries both numbers the judgement needs, so the band is
        # applied there — and a screen that took the argument itself has already produced
        # the same verdict, which re-judging leaves untouched.
        entries = [entry.with_upper_band(max_safety_factor) for entry in entries]
    return entries


def screen_structure_element(structure: Structure, *, required_safety_factor: float) -> Scorecard:
    """Screen every member of a declared structure into one card.

    The members go back through the same dispatch a top-level element goes through, so a
    member is screened by exactly the screen it would have reached on its own, refusals
    included. Each entry is prefixed with the member that produced it, because two beams in
    one frame otherwise contribute two checks called the same thing and a reader cannot tell
    which one failed.

    **A member that cannot be screened does not stop the others.** It contributes its own
    NOT_EVALUATED entry, which the roll-up already refuses to treat as a pass, and the rest
    of the frame is still screened — a report naming one bad member and nine good ones is
    worth more than one naming nothing.
    """
    entries: list[ScorecardEntry] = []
    for index, member in enumerate(structure.members, start=1):
        label = f"member {index} ({member.element_type})"
        if member.element_type == _tag(Structure.__name__):
            # Not a depth limit dressed up as a rule: a structure inside a structure has no
            # meaning the flat list does not already carry, and allowing it would make this
            # loop reachable from itself.
            produced = [
                ScorecardEntry(
                    name="T1 analytical",
                    status=CheckStatus.NOT_EVALUATED,
                    detail=(
                        "a structure cannot be a member of a structure; list its members "
                        "alongside the others"
                    ),
                )
            ]
        else:
            produced = _screen_element(
                member.element_type, member.element_params, required_safety_factor
            )
        entries.extend(
            entry.model_copy(update={"name": f"{label}: {entry.name}"}) for entry in produced
        )
    return Scorecard(entries=tuple(entries))


def _element_entries(spec: DesignSpec, modules: Sequence[Any] = ()) -> list[ScorecardEntry]:
    """The T1 entries for the element a spec declares, or one saying why there are none.

    ``modules`` are the third-party modules the caller enabled by name. One of them screens
    the element only when it covers the tag; the registry's own elements are never handed
    to one, since :func:`~anvilate.thirdparty.enable_module` refuses a module that covers them.
    """
    if spec.element_type is None:
        return [
            ScorecardEntry(
                name="T1 analytical",
                status=CheckStatus.NOT_EVALUATED,
                detail=_NO_ELEMENT_REASON,
                needs=_NEEDS_AN_ELEMENT,
            )
        ]
    stated = spec.constraints.min_safety_factor
    band = spec.constraints.max_safety_factor
    covering = next((module for module in modules if module.covers(spec.element_type)), None)
    if covering is not None:
        params = spec.model_dump(mode="json").get("element_params") or {}
        required = None if stated is None else stated.value
        entries = covering.screen(spec.element_type, params, required)
        return [_attributed(entry, stated, band) for entry in entries]
    entries = _screen_element(
        spec.element_type,
        spec.element_params,
        None if stated is None else stated.value,
        None if band is None else band.value,
    )
    return [_attributed(entry, stated, band) for entry in entries]


def _topology(spec: DesignSpec) -> ConstraintTally:
    declared = spec.constraint_topology
    assert declared is not None
    return tally(spec.name, declared.frame, declared.constraints, intended=declared.intended)


def _assembly_entries(spec: DesignSpec) -> list[ScorecardEntry]:
    """The build the document declares: its order, each adjustment's reach, each measurement.

    Read from the document alone, so a revision that moves an operation to another state
    changes the card as well as the diff.
    """
    from .assembly import assembly_order, screen_adjustment_access, screen_inspectability

    declared = spec.assembly
    if declared is None:
        return []
    entries = [assembly_order(declared.parts).entry()]
    if declared.adjustments:
        entries.extend(
            screen_adjustment_access(declared.states, declared.parts, declared.adjustments)
        )
    if declared.inspections:
        entries.extend(screen_inspectability(declared.states, declared.parts, declared.inspections))
    return entries


def carbon_estimate_for(spec: DesignSpec) -> EmbodiedCarbonEstimate | None:
    """The EN 15978 cradle-to-gate estimate over the document's carbon lines, or ``None``.

    Public because the evidence bundle carries the same estimate the card judged: one
    function, so the two cannot be computed from the document two ways.
    """
    from .analysis.embodied_carbon import carbon_contribution, embodied_carbon_estimate

    if spec.carbon is None:
        return None
    return embodied_carbon_estimate(
        [
            carbon_contribution(label=line.label, mass=line.mass, factor=line.factor)
            for line in spec.carbon.lines
        ]
    )


def _carbon_entries(spec: DesignSpec) -> list[ScorecardEntry]:
    """One entry for the document's embodied carbon, judged against its budget if declared."""
    from .analysis.embodied_carbon import embodied_carbon_scorecard

    estimate = carbon_estimate_for(spec)
    if estimate is None:
        return []
    assert spec.carbon is not None
    entry = embodied_carbon_scorecard(
        "embodied carbon", estimate=estimate, budget=spec.carbon.budget
    )
    if entry.needs:
        # The library names its argument; a document writes the budget under `carbon`.
        entry = entry.model_copy(update={"needs": (_NEEDS_A_CARBON_BUDGET,)})
    return [entry]


_DUTY_CLAUSE = "ASTM E1049-85"
# A declared duty life is a time, a distance or a count of cycles — `DutyLife` refuses
# anything else — so this map is TOTAL over what can reach it.
_DUTY_LIFE_KINDS = {
    "[time]": LifeKind.HOURS,
    "[length]": LifeKind.DISTANCE,
    "dimensionless": LifeKind.CYCLES,
}


def _duty_cycle_entries(spec: DesignSpec) -> list[ScorecardEntry]:
    """One entry for the declared duty cycle: damage per life by Miner's rule, by event.

    It passes while the total damage over one declared life is at most 1, and names each
    event's share and the event that drives it.
    """
    if spec.duty_cycle is None:
        return []
    declared = spec.duty_cycle
    damage = declared.damage()
    life = declared.life.value
    correction = damage.correction.value.replace("_", " ")
    shares = "; ".join(f"{e.event} {e.damage_per_life:.3g} ({e.share:.0%})" for e in damage.events)
    detail = (
        f"damage {damage.total_damage:.4g} per life of {life} ({declared.life.source}); "
        f"{damage.governing_event} drives it. By event: {shares}. Palmgren-Miner with "
        f"{correction} mean-stress correction on the S-N curve of {damage.curve_source}; "
        "histories counted by rainflow"
    )
    if damage.total_damage == 0:
        return [ScorecardEntry(
            name="duty-cycle fatigue", status=CheckStatus.PASS, reference=_DUTY_CLAUSE,
            detail=f"no counted cycle reaches a damaging amplitude; {detail}",
            underived=Underived(kind=DerivationAbsence.LOOKUP,
                                reason="no cycle damages the part, so there is no sum to show"),
        )]  # fmt: skip
    entry = ScorecardEntry.from_safety_factor(
        "duty-cycle fatigue", computed=damage.lives, required=1.0
    ).model_copy(
        update={
            # The fatigue life itself, typed: the declared life multiplied by the number
            # of them Miner's sum says the part survives. `anvilate.service_life` reads
            # this to schedule a replacement or an inspection; the declared life's own
            # kind decides whether that is hours, a distance or cycles.
            "life": LifeQuantity(
                kind=_DUTY_LIFE_KINDS[str(life.pint.dimensionality)],
                value=Quantity(magnitude=life.magnitude * damage.lives, unit=life.unit),
                basis=(
                    f"Palmgren-Miner over the declared duty cycle, {damage.lives:.4g} "
                    f"lives of {life} ({declared.life.source})"
                ),
            )
        }
    )
    derivation = Derivation(
        symbolic="D = " + " + ".join(f"d_{i}" for i in range(1, len(damage.events) + 1)),
        inputs=tuple(
            SymbolValue(
                symbol=f"d_{i}",
                description=(
                    f"{e.event}: {e.damage_per_pass:.4g} per pass by Miner over its "
                    f"{e.count.total_cycles:g} cycles, times its occurrences per life"
                ),
                value=e.damage_per_life,
            )
            for i, e in enumerate(damage.events, start=1)
        ),
        result=SymbolValue(
            symbol="D", description="Miner's damage per declared life", value=damage.total_damage
        ),
        citation=_DUTY_CLAUSE,
    )
    return [entry.model_copy(update={"detail": detail, "reference": _DUTY_CLAUSE,
                                     "derivation": derivation})]  # fmt: skip


def _keepout_entries(spec: DesignSpec) -> list[ScorecardEntry]:
    """One not-evaluated entry per declared keepout, until intrusion is checked on geometry.

    A keepout is checked by intersecting it with the built part, which screening a document
    does not do. So each declared keepout says it was not checked, naming it, its reason and
    what it is anchored to, and the card cannot pass on a volume nobody measured. An anchor
    the document no longer carries is named too: a keepout that lost its feature protects
    nothing in particular.
    """
    tags = {
        *(interface.tag for interface in spec.interfaces),
        *(dimension.tag for dimension in spec.dimensions),
        *(tolerance.feature for tolerance in spec.geometric_tolerances),
    }
    entries = []
    for keepout in spec.keepouts:
        anchored = (
            f"anchored to '{keepout.anchor}'"
            if keepout.anchor in tags
            else f"anchored to '{keepout.anchor}', which this document no longer tags"
        )
        entries.append(
            ScorecardEntry(
                name=f"keepout {keepout.tag}",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"keepout '{keepout.tag}' ({keepout.reason}; a {keepout.rule.rule} with a "
                    f"{keepout.clearance_margin} clearance margin, {anchored}, declared by "
                    f"{keepout.owner}) was not checked: intrusion is measured against the "
                    "built part's geometry, which screening a document does not generate"
                ),
            )
        )
    return entries


def _on_the_declared_load_path(
    spec: DesignSpec, entries: list[ScorecardEntry]
) -> list[ScorecardEntry]:
    """The element's checks, each carrying the indeterminacy when the part is over-constrained.

    Every strength and deflection check the element's screen runs rests on how the part is
    held. When the document's own constraint count says that load division is indeterminate,
    a clean number with a citation would be the confident answer this library refuses to
    give, so each check that ran says what it rests on.
    """
    if spec.constraint_topology is None:
        return entries
    counted = _topology(spec)
    return [counted.qualify(entry) for entry in entries]


def _unconfirmed(spec: DesignSpec) -> list[Any]:
    """The sources an agent read and no person has confirmed."""
    return [source for source in spec.sources if not source.confirmed]


def _resting_on_readings(spec: DesignSpec, entries: list[ScorecardEntry]) -> list[ScorecardEntry]:
    """The element's checks, each saying so when an input is an unconfirmed reading.

    A check computed from a width an agent read off a sketch is a check of that reading. The
    number is real and the verdict is kept, and the entry says what it rests on, in the
    sentence every surface prints.
    """
    read = [
        source.field.removeprefix("element_params.")
        for source in _unconfirmed(spec)
        if source.field.startswith("element_params.")
    ]
    if not read:
        return entries
    note = (
        f"rests on {len(read)} unconfirmed reading{'s' if len(read) != 1 else ''} "
        f"({', '.join(read)}): an agent read "
        f"{'them' if len(read) != 1 else 'it'} from a file and no person has confirmed "
        f"{'them' if len(read) != 1 else 'it'}"
    )
    return [entry.model_copy(update={"detail": f"{entry.detail} — {note}"}) for entry in entries]


def _source_entries(spec: DesignSpec, roots: Sequence[Any]) -> list[ScorecardEntry]:
    """What the card says about the files the document's values cite.

    An unconfirmed agent reading is a draft: one not-evaluated entry counts them and names
    each with its file, so the card cannot pass and nothing exports as validated until a
    person confirms them. And where a cited file can be found under ``roots``, it is hashed:
    a file that has changed since the value was taken from it fails, naming the value.
    """
    import hashlib
    from pathlib import Path

    entries = []
    waiting = _unconfirmed(spec)
    if waiting:
        listed = "; ".join(
            f"{source.field} from {source.file}"
            + (f" ({source.locator})" if source.locator else "")
            for source in waiting
        )
        entries.append(
            ScorecardEntry(
                name=SOURCE_CONFIRMATION_CHECK,
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"{len(waiting)} value{'s were' if len(waiting) != 1 else ' was'} read "
                    f"by an agent from a file and no person has confirmed "
                    f"{'them' if len(waiting) != 1 else 'it'}: {listed}. The part is drawn "
                    "and screened as a first look, and exports only as unvalidated"
                ),
                needs=(_NEEDS_A_CONFIRMATION,),
            )
        )
    found, changed = 0, []
    for source in spec.sources:
        located = next(
            (Path(root) / source.file for root in roots if (Path(root) / source.file).is_file()),
            None,
        )
        if located is None:
            continue
        found += 1
        digest = hashlib.sha256(located.read_bytes()).hexdigest()
        if digest != source.sha256:
            changed.append(
                f"{source.file} has changed since {source.field} was taken from it "
                f"(recorded {source.sha256[:12]}, now {digest[:12]})"
            )
    if changed:
        entries.append(
            ScorecardEntry(
                name=CITED_SOURCES_CHECK,
                status=CheckStatus.FAIL,
                detail="; ".join(changed)
                + ". Read the file again and update the value and its sha256",
                underived=_A_DIGEST_MATCHES_OR_IT_DOES_NOT,
            )
        )
    elif found:
        missing = len(spec.sources) - found
        entries.append(
            ScorecardEntry(
                name=CITED_SOURCES_CHECK,
                status=CheckStatus.PASS,
                detail=(
                    f"{found} cited file{'s match' if found != 1 else ' matches'} the SHA-256 "
                    "the document recorded"
                    + (f"; {missing} could not be found to check" if missing else "")
                ),
                underived=_A_DIGEST_MATCHES_OR_IT_DOES_NOT,
            )
        )
    return entries


def _attributed(
    entry: ScorecardEntry,
    stated: Provenanced[float] | None,
    band: Provenanced[float] | None,
) -> ScorecardEntry:
    """``entry`` saying so when a bound it was judged against came from a profile, or when
    the document's declared minimum did not reach it.

    The required factor decides the verdict, and a profile supplied it rather than the
    engineer. That is said in the entry's own detail — the sentence every surface prints, the
    calculation report included — and not only in the document's metadata, where a reader of
    the verdict would never look.

    The second note is the same principle on the document's own `min_safety_factor`. That
    bound reaches a check by being passed to a screen that takes one, and thirteen of the
    twenty-four screens do. A unity check does not: a Eurocode member and an NDS joist are
    judged at 1.0 because the code's partial and adjustment factors already carry the
    margin, and raising that to a declared 2.0 would count the margin twice. So the
    document's number is CORRECTLY not applied — and saying nothing leaves a reader who
    declared `min_safety_factor: 2.0` reading a PASS judged at 1.0 with no sign that their
    own bound was not the one used. The comment above `target_safety_factor` calls that the
    silent-drop shape this module spends its length refusing; this is its sibling.
    """
    notes = [
        f"the {what} was supplied by {bound.rationale}"
        for what, bound, used in (
            ("required minimum", stated, entry.required_safety_factor),
            ("upper band", band, entry.upper_safety_factor),
        )
        if bound is not None and bound.origin is Origin.PROFILE_SUPPLIED and used is not None
    ]
    required = entry.required_safety_factor
    if stated is not None and required is not None and required < stated.value:
        # Only BELOW the declared minimum. A check whose own factor is higher has met the
        # document's bound and then some, and a note there would read as a warning about a
        # check that is stricter than asked.
        because = (
            f"this check takes its factor from {str(entry.reference).strip()}, not from the "
            "document"
            if str(entry.reference or "").strip()
            else "this check's screen does not take a required factor"
        )
        notes.append(
            f"judged against {required:g}, not the {stated.value:g} that "
            f"constraints.min_safety_factor declares: {because}"
        )
    if not notes:
        return entry
    return entry.model_copy(update={"detail": f"{entry.detail} — {'; '.join(notes)}"})


def _dfm_entries(spec: DesignSpec) -> list[ScorecardEntry]:
    """One entry per explicitly toleranced dimension, plus the empty case.

    The process floor is a screening estimate that varies by machine and setup, which the
    capability record says in its own note — so a demanded band tighter than the floor is a
    FAIL that carries the source, never a hard limit stated without one.
    """
    process = spec.manufacturing.process.value
    # A noun phrase in a sentence: "nothing to screen against the cnc milling floor".
    named_process = spoken(process, joined_by=" ")
    if not spec.dimensions:
        return [
            ScorecardEntry(
                name="tolerance achievability",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"T2 was demanded and the spec declares no explicitly toleranced "
                    f"dimension, so there is nothing to screen against the {named_process} floor"
                ),
                needs=(_NEEDS_A_TOLERANCED_DIMENSION,),
            )
        ]
    entries: list[ScorecardEntry] = []
    for dimension in spec.dimensions:
        try:
            # Resolving is where a fit designation is looked up, and it was outside the
            # try below — so a dimension declaring `H77` raised out of `screen_spec` and
            # took the whole card with it, including the checks that had nothing to do
            # with tolerances. A designation the table does not carry is a fact about the
            # document, which is an entry.
            band = dimension.resolve().width
        except ToleranceRangeError as unknown:
            entries.append(
                ScorecardEntry(
                    name=f"tolerance achievability: {dimension.tag}",
                    status=CheckStatus.NOT_EVALUATED,
                    detail=f"the declared tolerance does not resolve — {unknown}",
                )
            )
            continue
        try:
            check = tolerance_is_achievable(process, band)
        except ToleranceRangeError as unknown:
            # A process the capability table has no record for is a gap, not a pass. The
            # message names the process rather than the table, because the spec is what a
            # caller can change.
            entries.append(
                ScorecardEntry(
                    name=f"tolerance achievability: {dimension.tag}",
                    status=CheckStatus.NOT_EVALUATED,
                    detail=str(unknown),
                )
            )
            continue
        entries.append(
            ScorecardEntry(
                name=f"tolerance achievability: {dimension.tag}",
                status=CheckStatus.PASS if check.achievable else CheckStatus.FAIL,
                detail=str(check),
                reference=check.source,
                underived=Underived(
                    kind=DerivationAbsence.LOOKUP,
                    reason=(
                        "the demanded tolerance band is compared with the floor the "
                        "process-capability table records for this process. The table is "
                        "the whole check; there is no formula between the two numbers"
                    ),
                ),
            )
        )
    return entries


def _chain_entries(spec: DesignSpec) -> list[ScorecardEntry]:
    """One entry per declared stack-up chain, judged on its worst case.

    The worst case is the gate rather than the RSS spread, which is the chain analysis's
    own rule: a statistical range that fits while the worst case does not is a part that
    can be built out of tolerance.
    """
    if not spec.chains:
        return []
    try:
        analyses = spec.analyze_chains()
    except KeyError as unknown:
        # A chain naming a dimension the spec does not declare. Refusing the whole screen
        # would lose the tolerance and load verdicts with it; this is a gap in one layer.
        return [
            ScorecardEntry(
                name="stack-up chains",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"a declared chain references an undeclared dimension tag: {_reason(unknown)}"
                ),
                needs=(_NEEDS_THE_CHAINS_DIMENSION,),
            )
        ]
    except ToleranceRangeError as unresolved:
        # The same reasoning one layer along: analysing a chain resolves the dimensions it
        # links, so a fit designation the table does not carry raised out of here too.
        return [
            ScorecardEntry(
                name="stack-up chains",
                status=CheckStatus.NOT_EVALUATED,
                detail=f"a linked dimension's tolerance does not resolve — {unresolved}",
            )
        ]
    return [
        ScorecardEntry(
            name=f"stack-up: {analysis.name}",
            status=CheckStatus.PASS if analysis.passes else CheckStatus.FAIL,
            detail=str(analysis),
            underived=Underived(
                kind=DerivationAbsence.NUMERIC_RESULT,
                reason=(
                    "the arithmetic is the stack-up itself — a sum or a root-sum-square "
                    "over the chain's links, one term per link — and a single substituted "
                    "line over a chain of arbitrary length is not one a reader can check"
                ),
            ),
        )
        for analysis in analyses
    ]


# What a declared bound would take to check, said once because the entry quotes it and the
# test pins it. `min_safety_factor` is absent on purpose: it is the one constraint this
# module already consumes, and it is consumed by the pack screen the element selects.
#
# **`max_mass` and `envelope` used to say a mass and a bounding box are properties of a
# built solid, "and no geometry is generated from a spec today".** The second half is true
# and the first is not, and the pair of them read as one claim that was false for the
# elements below: a `base_plate` declares a width, a depth, a plate thickness and a plate
# material, which is a rectangular prism with a density — `anvilate.export.dxf.plate_mass`
# is in this package to weigh exactly that, and it needs no kernel. The reason a card gives
# for not reaching a verdict has to be true of the document in front of it.
_UNSCREENED_CONSTRAINTS = {
    "max_mass": (
        "a mass is the mass of a whole part, and a spec declares the element its checks "
        "need rather than everything the part is made of"
    ),
    "envelope": (
        "an envelope bounds a whole part, and a spec declares the element its checks need "
        "rather than everything the part is made of"
    ),
    "max_cost": (
        "a cost needs a cost model — process, setup, material and quantity — and this "
        "library ships none"
    ),
}

# The elements whose declared parameters are a complete rectangular prism: plan dimensions,
# a thickness and a material with a density. `(width field, depth field, thickness field,
# material field)`. A mass computed from these is the mass of *what the document declares*,
# which is why it is reported as evidence and never as a verdict — see `_declared_mass`.
_PRISM_ELEMENTS: dict[str, tuple[str, str, str, str]] = {
    "base_plate": ("width", "depth", "plate_thickness", "plate_material"),
    "cover_plate": ("length", "width", "thickness", "material"),
}


def _declared_extents(spec: DesignSpec) -> tuple[Quantity, Quantity, Quantity] | None:
    """The three edge lengths of the prism this document declares, or ``None``.

    ``None`` when the element is not one of :data:`_PRISM_ELEMENTS`, or when it leaves one
    of its plan dimensions unstated — a circular cover declares a ``diameter`` and no
    ``length``, and this returns the extents of a rectangular prism or nothing.

    `isinstance` and not `Quantity.model_validate`: `load_spec_yaml` has already turned
    every dimension into a `Quantity`, so validating again would be a second front door onto
    content this one already bounded — and `element_params` is typed `Mapping[str, Any]`, so
    a caller who assembled a spec by hand and left a raw dict there gets nothing rather than
    a parse of whatever they put in it.

    **The dimension is checked, not only the type.** This function's own first line promises
    edge *lengths*, and `element_params` is untyped until a pack model is built from it — so
    a document writing `width: 300 kg` reached `_envelope_entry`, which converted it to
    millimetres and took the whole card down with a `DimensionalityError`. The module's rule
    is that a refusal is an entry and never a traceback; the wrong dimension is something the
    element's own screen reports, and this one says nothing rather than crashing beside it.
    """
    fields = _PRISM_ELEMENTS.get(spec.element_type or "")
    if fields is None or spec.element_params is None:
        return None
    values = [spec.element_params.get(name) for name in fields[:3]]
    if not all(isinstance(value, Quantity) and value.has_dimension("[length]") for value in values):
        return None
    return (values[0], values[1], values[2])


def _declared_mass(spec: DesignSpec) -> tuple[Quantity, str] | None:
    """The mass of the solid this document declares, and how it was arrived at.

    ``None`` when the element is not one of :data:`_PRISM_ELEMENTS`, when it leaves one of
    its plan dimensions unstated (a circular cover declares a ``diameter`` and no
    ``length``), or when the material does not resolve to a density.

    **This is evidence, not a verdict, and the difference is the whole design.** The number
    is exact for the prism the document describes and says nothing about anchor holes,
    stiffeners, welds or a nameplate, because the document does not mention them — so it is
    neither an upper nor a lower bound on the finished part, and comparing it to `max_mass`
    would be a PASS on a part nobody described. What it is good for is the thing the
    docstring below says was missing: a spec declaring `max_mass: 150 g` used to screen with
    the mass "never computed and never mentioned", and a reader can do something with a
    stated 17.66 kg beside a 20 kg bound that they cannot do with silence.
    """
    extents = _declared_extents(spec)
    if extents is None:
        return None
    from .export.dxf import plate_mass

    width, depth, thickness = extents
    material_field = _PRISM_ELEMENTS[spec.element_type or ""][3]
    reference = (spec.element_params or {}).get(material_field)
    if not isinstance(reference, str):
        return None
    try:
        material = default_materials_db().get(reference)
        mass = plate_mass(
            width=width, height=depth, thickness=thickness, density=material.density.quantity
        )
    except (ValueError, TypeError, KeyError, UnknownMaterialError, MaterialPropertyUnavailable):
        # A density this build cannot resolve, or a dimension that is not a length, is a
        # reason to say nothing about the mass — not a reason to fail the screen. Every
        # other check on this card has its own opinion about those inputs and says so.
        return None
    # This library's `Quantity` refuses pint's format specs on purpose — they describe a
    # number and this is a number with a unit — so every figure here is its own rendering.
    return mass.to("kg"), (
        f"{width} x {depth} x {thickness} of {reference} at {material.density.quantity}"
    )


def _constraint_entries(spec: DesignSpec) -> list[ScorecardEntry]:
    """One entry per bound the document declares and nothing screens.

    A constraint is the plainest declaration a spec makes: it is the requirement, written
    down by the person the card is for. `max_mass`, `envelope` and `max_cost` were read by
    nothing anywhere in the library — a spec stating `max_mass: 150 g` screened to PASS with
    the mass never computed and never mentioned, which is the same silence the tier gaps
    above exist to break. (Named rather than counted, because the count moved the moment
    `max_safety_factor` was added.)

    They are NOT_EVALUATED rather than absent, and each says what checking it would take.
    """
    entries = []
    for field, reason in _UNSCREENED_CONSTRAINTS.items():
        declared = getattr(spec.constraints, field)
        if declared is None:
            continue
        stated = getattr(declared, "value", declared)
        if field == "envelope":
            entries.append(_envelope_entry(spec))
            continue
        detail = f"the spec declares {field} {stated}, and nothing screened it: {reason}"
        # Computed here and not above the loop: `_declared_mass` weighs a plate through
        # `plate_mass`, which is real pint arithmetic and a materials lookup, and it was
        # running on every screen in the library — including the specs that declare no
        # `max_mass` at all, which is most of them, and once per member of a structure.
        declared_mass = _declared_mass(spec) if field == "max_mass" else None
        if declared_mass is not None:
            mass, how = declared_mass
            # Stated, not compared. The status stays NOT_EVALUATED because this is the mass
            # of the declared solid and not of the part — putting a verdict on it is the
            # silent green the whole card exists to refuse.
            detail += (
                f". The solid this document does declare weighs {mass.magnitude:.4g} kg "
                f"({how}), which is not the finished part and is not compared to the bound"
            )
        entries.append(
            ScorecardEntry(
                name=f"constraint {field}",
                status=CheckStatus.NOT_EVALUATED,
                detail=detail,
            )
        )
    return entries


def _envelope_entry(spec: DesignSpec) -> ScorecardEntry:
    """`constraints.envelope` against the prism this document declares.

    **Only what is true in every orientation is a failure.** The obvious test — sort both
    triples and compare pairwise — answers whether the solid fits *axis-aligned*, and that
    is not the same question: a 300 x 300 x 25 mm plate does not fit a 250 x 250 x 400 mm
    box on any axis and slides in diagonally, tilted. Reporting that as a FAIL would be a
    verdict against a part that fits, which is the mirror of a silent green and just as
    wrong. So the axis-aligned comparison is stated as evidence, and only two conditions
    are called failures, because a rigid body cannot escape either by turning:

    * its volume exceeds the envelope's, or
    * its **longest** edge exceeds the envelope's **space diagonal** — the longest straight
      line the box contains, so nothing longer fits in it at any angle.

    The obvious second condition, "its shortest edge exceeds the envelope's longest", is
    **unreachable** and was written here before that was noticed: if `s0 > l2` then, since
    `s0 <= s1 <= s2` and `l0 <= l1 <= l2`, `s0*s1*s2 > l2**3 >= l0*l1*l2` — the volume test
    has already fired. The diagonal is independent of volume and catches what volume cannot:
    a 1 x 1 x 1000 mm rod has exactly the volume of a 10 mm cube and no way into it.

    Clearing both is not a pass either, for the reason `max_mass` is not one: the prism is
    what the document declares, not what the part is made of.
    """
    envelope = spec.constraints.envelope
    box = f"{envelope.x} x {envelope.y} x {envelope.z}"
    extents = _declared_extents(spec)
    if extents is None:
        return ScorecardEntry(
            name="constraint envelope",
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                f"the spec declares envelope {box}, and nothing screened it: "
                f"{_UNSCREENED_CONSTRAINTS['envelope']}"
            ),
        )

    # One unit, named once, because `Quantity` refuses comparison between two quantities
    # and is right to: this is where the unit being compared in gets written down.
    solid = sorted(value.to("mm").magnitude for value in extents)
    limits = sorted(value.to("mm").magnitude for value in (envelope.x, envelope.y, envelope.z))
    declared = " x ".join(str(value) for value in extents)

    solid_volume = solid[0] * solid[1] * solid[2]
    limit_volume = limits[0] * limits[1] * limits[2]
    if solid_volume > limit_volume:
        return ScorecardEntry(
            name="constraint envelope",
            status=CheckStatus.FAIL,
            detail=(
                f"the spec declares envelope {box} and a solid larger than it: {declared} "
                f"is {solid_volume / limit_volume:.3g} times the envelope's volume, so it "
                f"does not fit in any orientation"
            ),
        )
    diagonal = sqrt(limits[0] ** 2 + limits[1] ** 2 + limits[2] ** 2)
    if solid[2] > diagonal:
        return ScorecardEntry(
            name="constraint envelope",
            status=CheckStatus.FAIL,
            detail=(
                f"the spec declares envelope {box} and a solid longer than it: the longest "
                f"edge of {declared} is over the envelope's {diagonal:.4g} mm space "
                f"diagonal, so it does not fit in any orientation"
            ),
        )

    fits = all(edge <= limit for edge, limit in zip(solid, limits, strict=True))
    aligned = (
        "and it fits axis-aligned"
        if fits
        else (
            "and it does not fit axis-aligned — whether it goes in tilted is not screened, "
            "which is a real placement and not a technicality for a thin plate"
        )
    )
    return ScorecardEntry(
        name="constraint envelope",
        status=CheckStatus.NOT_EVALUATED,
        detail=(
            f"the spec declares envelope {box}, the solid this document does declare is "
            f"{declared} {aligned}. Not a pass either way: a document declares the element "
            f"its checks need, not everything the part is made of"
        ),
    )


def _combination_entry(spec: DesignSpec) -> ScorecardEntry | None:
    """The combination the declared basis makes govern, or why none can be named.

    ``None`` when the spec declares no ``combination_basis`` — there is nothing to resolve.

    The machinery for this was complete and joined to nothing: `DesignSpec.combination_set`
    resolves the basis, `DesignSpec.combination_evidence` selects the governing combination
    with the same rule `combination_scorecard` screens by, and both were reachable only from
    a caller who already knew to call them. A document declaring `asce7_lrfd` screened as
    though it had said nothing.

    A seismic basis needs S_DS and refuses without it. That refusal is a fact about the
    document, so it lands on the card rather than out of the call: a spec that asks for the
    seismic set and does not say what to factor it against is not a spec that screened.
    """
    if spec.combination_basis is None:
        return None
    try:
        evidence = spec.combination_evidence()
    except ValueError as refused:
        return ScorecardEntry(
            name="load combination",
            status=CheckStatus.NOT_EVALUATED,
            detail=f"the {spec.combination_basis} basis could not be resolved — {refused}",
        )
    if evidence is None:  # pragma: no cover - the basis dispatch is total, and gated
        return None
    if evidence.status is not CheckStatus.PASS:
        return ScorecardEntry(
            name="load combination",
            status=evidence.status,
            detail=evidence.detail(),
        )
    # The factored sum behind the name. Without it this entry cited §2.3.1 and showed a
    # combination's title with no arithmetic under it, while `combination_scorecard` — the
    # other check on the same clause — wrote the sum out in full. One clause rendered two
    # ways, and the half that named the combination was the half a reviewer would have
    # asked to see worked.
    combinations = spec.combination_set()
    assert combinations is not None  # a basis that resolved to evidence resolves to a set
    return ScorecardEntry(
        name="load combination",
        status=evidence.status,
        detail=evidence.detail(),
        reference=evidence.citation,
        derivation=combination_derivation(combinations, spec.combination_loads()),
    )


def _illegal_frames(spec: DesignSpec) -> list[str]:
    """Declared controls that are not legal feature control frames whatever they are on.

    The reason this entry used to give was that "a declared control is not bound to the
    semantic GD&T layer that could check it", and the binding was the missing half: a spec's
    `GeometricTolerance` validates a positive tolerance, the form/datum rules and duplicate
    letters, and `anvilate.gdt.FeatureControlFrame` — in this package, on the same
    characteristics — additionally refuses **more than three datum references**, because
    three constrain six degrees of freedom and a fourth is over-constraint. A document could
    declare `position 0.2 mm to A|B|C|D` and screen with nothing said about it.

    **Every frame is offered as a feature of size, which is the permissive assumption.** The
    rules that turn on feature type — Ⓜ, a projected zone, a Ø zone — all *require* one, so
    a frame the layer refuses even under that assumption is refused under every one, and the
    finding holds without the document ever saying what the tagged feature is. Which is the
    same discipline the envelope check follows: only what is true in every case is a failure.
    """
    from .gdt import Characteristic, DatumReference, FeatureControlFrame, FeatureType, FrameModifier

    illegal = []
    for control in spec.geometric_tolerances:
        try:
            characteristic = Characteristic(control.characteristic.value.replace("_", " "))
        except ValueError:
            # A characteristic the semantic layer does not carry is not an illegal frame,
            # it is one this check cannot speak about. The entry's reason covers it.
            continue
        try:
            FeatureControlFrame(
                characteristic=characteristic,
                tolerance=control.tolerance,
                feature_type=FeatureType.FEATURE_OF_SIZE,
                datums=tuple(DatumReference(letter=letter) for letter in control.datums),
                modifiers=(FrameModifier.DIAMETER,) if control.diametral else (),
            )
        except ValueError as refused:
            # pydantic wraps the validator's sentence in a header and a tail that repeats
            # the whole input dict. The sentence is the part written for a reader; the tail
            # would put the frame's own fields on the card twice.
            reason = str(refused).partition("Value error, ")[2] or str(refused)
            illegal.append(f"{control}: {reason.partition(' [type=')[0].splitlines()[0].strip()}")
    return illegal


def _geometric_tolerance_entry(spec: DesignSpec) -> ScorecardEntry | None:
    """The declared GD&T frames: their legality, and the part nothing screens yet.

    ``None`` when the spec declares none. A frame the semantic layer refuses is a FAIL — see
    :func:`_illegal_frames`. Otherwise NOT_EVALUATED, because what is left needs two things
    a document does not give: the tagged feature's *type*, which decides whether Ⓜ and a Ø
    zone are legal on it, and built geometry, which is what a tolerance zone is checked
    against. Counting the controls in the provenance roll-up is not looking at them.
    """
    if not spec.geometric_tolerances:
        return None
    controls = ", ".join(
        sorted({control.characteristic.value for control in spec.geometric_tolerances})
    )
    illegal = _illegal_frames(spec)
    if illegal:
        return ScorecardEntry(
            name="geometric tolerance",
            status=CheckStatus.FAIL,
            detail=(
                f"the spec declares {len(spec.geometric_tolerances)} geometric tolerance(s) "
                f"({controls}), and {len(illegal)} of them is not a legal feature control "
                f"frame whatever it is applied to: " + "; ".join(illegal)
            ),
        )
    return ScorecardEntry(
        name="geometric tolerance",
        status=CheckStatus.NOT_EVALUATED,
        detail=(
            f"the spec declares {len(spec.geometric_tolerances)} geometric tolerance(s) "
            f"({controls}); each is a legal feature control frame, and nothing screened the "
            "rest: whether Ⓜ or a Ø zone is legal turns on the tagged feature being a "
            "feature of size, which the document does not say, and a zone is checked "
            "against built geometry this package does not generate"
        ),
    )


# The label a screen puts on a computed displacement. Two `measured_label` values exist in
# the whole package — this and `"fundamental"` — so reading the structured `Comparison`
# rather than the rendered sentence is exact, and a test asserts the label is still in use.
_DEFLECTION_LABEL = "deflection"


def _displacement_entry(spec: DesignSpec, screened: Sequence[ScorecardEntry]) -> ScorecardEntry:
    """`acceptance.max_displacement` against the deflections this card already computed.

    The old reason was accurate about the wiring and wrong about the card: "the screens take
    their limit from the element itself (a beam member's `deflection_limit`), not from the
    acceptance criteria". True — and when the element *does* declare one, the screen computes
    a deflection, prints it one line above, and this entry still said nothing screened the
    bound. The number was on the same card.

    It is read out of the entry's structured :class:`~anvilate.scorecard.Comparison` and not
    out of its sentence, because the sentence is rendered in whatever unit system the reader
    asked for.

    **A computed deflection over the bound is a FAIL**; every one of them under it is a PASS
    for a single-element document, where the element is the part. For a `structure` it stays
    NOT_EVALUATED with the count, because only the members that declare a `deflection_limit`
    contribute one and the quiet members are exactly what a card cannot see.
    """
    limit = spec.acceptance.max_displacement
    deflections = [
        (entry.name, entry.comparison.measured)
        for entry in screened
        if entry.comparison is not None
        and entry.comparison.measured_label == _DEFLECTION_LABEL
        # A displacement is a length. `Comparison` requires its two sides to agree with each
        # other and not to be any particular dimension, so a screen labelling something else
        # "deflection" would otherwise be converted to millimetres and take the card with it.
        and entry.comparison.measured.has_dimension("[length]")
    ]
    if not deflections:
        return ScorecardEntry(
            name="displacement limit",
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                f"the spec declares acceptance.max_displacement {limit}, and nothing "
                f"screened it: no check on this card computed a deflection. The element "
                f"screens compute one when the element declares its own limit — a beam "
                f"member's `deflection_limit` — so declaring that is what produces the "
                f"number this bound would be compared to"
            ),
        )

    # One unit, named once: `Quantity` refuses comparison between two quantities and is
    # right to, and this is where the unit being compared in gets written down.
    ceiling = limit.to("mm").magnitude
    over = [(name, value) for name, value in deflections if value.to("mm").magnitude > ceiling]
    named = ", ".join(f"{name} {value}" for name, value in deflections)
    if over:
        return ScorecardEntry(
            name="displacement limit",
            status=CheckStatus.FAIL,
            detail=(
                f"the spec declares acceptance.max_displacement {limit} and this card "
                f"computed more: {', '.join(f'{name} {value}' for name, value in over)}"
            ),
        )
    if spec.element_type == "structure":
        return ScorecardEntry(
            name="displacement limit",
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                f"the spec declares acceptance.max_displacement {limit}, and the "
                f"{len(deflections)} deflection(s) this card computed are all under it "
                f"({named}) — which is not a pass: only a member declaring its own "
                f"`deflection_limit` computes one, so the quiet members are unscreened"
            ),
        )
    return ScorecardEntry(
        name="displacement limit",
        status=CheckStatus.PASS,
        detail=(
            f"the deflection this card computed is under "
            f"acceptance.max_displacement {limit}: {named}"
        ),
    )


def _declared_bound_entries(
    spec: DesignSpec, screened: Sequence[ScorecardEntry] = ()
) -> list[ScorecardEntry]:
    """The bounds a document states outside `constraints`, and what answers them.

    Its docstring said exactly that and neither field was read on any screening path.

    ``tolerance_class`` is a *reference*: the general-tolerance class the drawing states, and
    `anvilate.tolerance.resolve_class` — whose own docstring says it resolves "a spec's
    optional tolerance_class" — was called only when the evidence bundle was assembled. So a
    document writing the class the way a drawing writes it, ``ISO2768-m``, screened to PASS
    and then raised `'iso2768-m' is not a valid ToleranceClass` out of `anvilate export`. It
    is a verdict here, with the near misses named, for the same reason an unknown material
    is.

    ``min_wall`` and ``acceptance.max_displacement`` are bounds nothing screens, so they are
    reported unscreened rather than dropped, like the bounds in `constraints`. The
    displacement one says where the limit does belong: the pack screens take it from the
    element (`BeamMember.deflection_limit`), which is why the one on the acceptance criteria
    was reaching nothing.
    """
    entries: list[ScorecardEntry] = []
    declared = spec.manufacturing.tolerance_class
    if declared is not None:
        try:
            resolved = resolve_class(declared)
        except ValueError:
            known = [member.value for member in ToleranceClass]
            entries.append(
                ScorecardEntry(
                    name="general tolerance class",
                    status=CheckStatus.FAIL,
                    detail=(
                        f"unknown general tolerance class {declared!r} — "
                        f"{_near_misses(declared, known)} The class governs every dimension "
                        "the drawing does not tolerance individually."
                    ),
                    underived=_A_CLASS_IS_ONE_OF_THE_TABLES_OR_IT_IS_NOT,
                )
            )
        else:
            entries.append(
                ScorecardEntry(
                    name="general tolerance class",
                    status=CheckStatus.PASS,
                    detail=(
                        f"{declared!r} resolves to ISO 2768 {resolved.value}, the class "
                        "governing every dimension not toleranced individually"
                    ),
                    underived=_A_CLASS_IS_ONE_OF_THE_TABLES_OR_IT_IS_NOT,
                )
            )
    if spec.acceptance.max_displacement is not None:
        entries.append(_displacement_entry(spec, screened))
    # The seismic pair, when no seismic basis reads them. S_DS and rho are parameters *of*
    # the ASCE 7 seismic combination sets — `DesignSpec.combination_set` reads them only for
    # `asce7_lrfd_seismic` and `asce7_asd_seismic` — so a document that states them without
    # declaring the basis has stated a seismic design and had it dropped. Which is the same
    # silent green as `max_displacement`, and was reachable the same way: through a field the
    # published schema advertises.
    seismic_basis = (spec.combination_basis or "").endswith("_seismic")
    stated_seismic = [
        f"seismic_design_acceleration {spec.seismic_design_acceleration}"
        if spec.seismic_design_acceleration is not None
        else "",
        f"seismic_redundancy_factor {spec.seismic_redundancy_factor}"
        if spec.seismic_redundancy_factor != 1.0
        else "",
    ]
    stated_seismic = [part for part in stated_seismic if part]
    if stated_seismic and not seismic_basis:
        entries.append(
            ScorecardEntry(
                name="seismic parameters",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"the spec declares {' and '.join(stated_seismic)}, and nothing screened "
                    f"{'them' if len(stated_seismic) > 1 else 'it'}: S_DS and rho are read by "
                    "the ASCE 7 seismic combination sets, so they need "
                    "combination_basis: asce7_lrfd_seismic or asce7_asd_seismic to reach "
                    "anything. Declared without one, a seismic design is stated and not applied"
                ),
                needs=(_NEEDS_A_SEISMIC_BASIS,),
            )
        )
    # The FEA convergence tolerance, when the tier that would consume it was not requested.
    # Asking for T3_fea already reports the tier unbuilt; declaring the tolerance and *not*
    # asking for the tier said nothing at all.
    if spec.acceptance.fea_convergence_tol is not None and ValidationTier.T3_FEA not in (
        spec.acceptance.tiers
    ):
        entries.append(
            ScorecardEntry(
                name="FEA convergence tolerance",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"the spec declares acceptance.fea_convergence_tol "
                    f"{spec.acceptance.fea_convergence_tol}, and nothing screened it: the "
                    "tolerance bounds a T3 FEA run, and no T3_fea tier was requested. Add "
                    "T3_fea to acceptance.tiers to hear what that tier reports"
                ),
            )
        )
    # The supports a T3 run holds the part by, when no T3 tier was requested: nothing else
    # reads them, so declaring them without the tier would say nothing at all.
    if spec.supports and ValidationTier.T3_FEA not in spec.acceptance.tiers:
        held = ", ".join(support.tag for support in spec.supports)
        entries.append(
            ScorecardEntry(
                name="FEA supports",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"the spec declares supports on {held}, and nothing read them: they hold "
                    "the part for a T3 FEA run, and no T3_fea tier was requested. Add T3_fea "
                    "to acceptance.tiers and run run_fea_validation to hear what it reports"
                ),
                needs=(_NEEDS_THE_T3_TIER,),
            )
        )
    # The natural-frequency floor, when no T3 tier was requested: only a T3 run solves the
    # part's modes, so declaring the floor without the tier would say nothing at all.
    if (
        spec.acceptance.min_frequency is not None
        and ValidationTier.T3_FEA not in spec.acceptance.tiers
    ):
        entries.append(
            ScorecardEntry(
                name="natural frequency limit",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"the spec declares acceptance.min_frequency "
                    f"{spec.acceptance.min_frequency}, and nothing judged it: the part's "
                    "first natural frequency is solved by a T3 FEA run, and no T3_fea tier was "
                    "requested. Add T3_fea to acceptance.tiers and run run_fea_validation to "
                    "hear what it reports"
                ),
                needs=(_NEEDS_THE_T3_MODES,),
            )
        )
    # A published interface contract. `exports` says "this part offers this mating plane with
    # this hole pattern", which is a claim a downstream part is meant to design against — and
    # the only `.exports` anything in `src/` reads is `BundleSections.exports`, a different
    # field holding records of artifacts already emitted. So a document could publish a
    # contract, have it validated, appear in the published schema, and reach no screen at all.
    if spec.exports:
        published = ", ".join(contract.name for contract in spec.exports)
        entries.append(
            ScorecardEntry(
                name="published interface contracts",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"the spec publishes {len(spec.exports)} interface contract(s) "
                    f"({published}), and nothing screened them: a contract states a mating "
                    "plane and a hole pattern a downstream part designs against, and checking "
                    "that the part actually offers them is measured on built geometry, which "
                    "no spec generates today"
                ),
            )
        )
    if spec.manufacturing.min_wall is not None:
        entries.append(_min_wall_entry(spec))
    return entries


# The element fields that are a wall the document states outright. Four of the twenty-four
# element types declare one; the rest describe their part by section, area or diameter and
# name no thickness at all.
_DECLARED_WALLS: dict[str, tuple[str, ...]] = {
    "base_plate": ("plate_thickness",),
    "bolted_connection": ("plate_thickness",),
    "cover_plate": ("thickness",),
    "lifting_lug": ("thickness",),
}


def _min_wall_entry(spec: DesignSpec) -> ScorecardEntry:
    """`manufacturing.min_wall` against the walls the document declares.

    This said "a wall thickness is measured on a built solid, and no geometry is generated
    from a spec today", and a `lifting_lug` declaring `thickness: 2 mm` beside a `min_wall`
    of 3 mm is a document that states its own violation. Nothing measured anything; the two
    numbers were both on the page.

    **A thickness under the minimum is a FAIL, and every thickness over it is not a pass.**
    The direction is not symmetric and the entry does not pretend it is: the document names
    the walls its checks need, not every wall of the part, so a thinner feature nobody
    declared is exactly what a screening card cannot see. One declared wall below the
    process minimum is certain — the part as described cannot be made — and that certainty
    does not run the other way.
    """
    minimum = spec.manufacturing.min_wall
    walls = [
        (field, value)
        for field in _DECLARED_WALLS.get(spec.element_type or "", ())
        if isinstance(value := (spec.element_params or {}).get(field), Quantity)
    ]
    try:
        # `Quantity` refuses `<` on purpose — "convert both to one unit and compare the
        # magnitudes, which is where the unit you are comparing in gets written down". So
        # the unit is written down here, once, and both sides are read in it.
        floor = minimum.to("mm").magnitude
        thin = [(field, value) for field, value in walls if value.to("mm").magnitude < floor]
    except (ValueError, TypeError) as incomparable:
        # A `min_wall` or a thickness that is not a length. Every other check on this card
        # has its own opinion about that input; this one says what stopped it rather than
        # falling through to a branch whose sentence would be about something else.
        return ScorecardEntry(
            name="minimum wall",
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                f"the spec declares min_wall {minimum}, and it could not be compared to "
                f"the walls this element declares: {incomparable}"
            ),
        )

    if thin:
        named = ", ".join(f"{field} {value}" for field, value in thin)
        return ScorecardEntry(
            name="minimum wall",
            status=CheckStatus.FAIL,
            detail=(
                f"the spec declares min_wall {minimum} and a wall under it: {named}. "
                f"The part as described cannot be made by a process with this minimum"
            ),
        )
    if walls:
        named = ", ".join(f"{field} {value}" for field, value in walls)
        return ScorecardEntry(
            name="minimum wall",
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                f"the spec declares min_wall {minimum}, and every wall it does declare is "
                f"over it ({named}) — which is not a pass: a document names the walls its "
                f"checks need, not every wall of the part"
            ),
        )
    return ScorecardEntry(
        name="minimum wall",
        status=CheckStatus.NOT_EVALUATED,
        detail=(
            f"the spec declares min_wall {minimum}, and nothing screened it: this element "
            f"declares no thickness, so the document states no wall to compare it against"
        ),
        needs=(_NEEDS_A_DECLARED_WALL,),
    )


def _load_entry(spec: DesignSpec) -> ScorecardEntry | None:
    """Whether every force-carrying load case declares the nature a combination needs.

    ``None`` when the spec declares no load cases at all — there is nothing to classify,
    and an entry saying so would be noise rather than a gap. An *unclassified* case is a
    different matter: a combination generator treats a nature nobody supplied as zero, so
    the demand silently omits the load.
    """
    if not spec.load_cases:
        return None
    unclassified = spec.unclassified_force_cases()
    if unclassified:
        # Named until about 1,500 characters, then counted: a document may hold 1,024 cases
        # with names of 1,024 characters, and an entry's detail is bounded at 4,096, so
        # naming all of them crashed the screen on a spec inside every bound it has.
        named: list[str] = []
        for case in unclassified:
            if named and sum(len(n) + 2 for n in named) + len(case) > 1_500:
                break
            named.append(case if len(case) <= 200 else case[:200] + "…")
        rest = len(unclassified) - len(named)
        listed = ", ".join(named) + (f" and {rest} more" if rest else "")
        return ScorecardEntry(
            name="load classification",
            status=CheckStatus.NOT_EVALUATED,
            detail=(
                f"{len(unclassified)} of {len(spec.load_cases)} load cases carry a force "
                f"and no declared nature ({listed}); a combination treats "
                f"an unsupplied nature as zero, so the demand would never see them"
            ),
            needs=(_NEEDS_A_LOAD_NATURE,),
        )
    return ScorecardEntry(
        name="load classification",
        status=CheckStatus.PASS,
        detail=f"{len(spec.load_cases)} load cases, every force-carrying one classified",
        underived=Underived(
            kind=DerivationAbsence.LOOKUP,
            reason="each load case is read for a declared nature and counted",
        ),
    )


#: Why the general-tolerance-class check shows no worked calculation.
#:
#: Written once because both arms of the check said it, in the same words, twice — which is
#: the shape this repository keeps finding wherever a sentence is composed by hand at each
#: site rather than named at one.
_A_CLASS_IS_ONE_OF_THE_TABLES_OR_IT_IS_NOT = Underived(
    kind=DerivationAbsence.LOOKUP,
    reason="the declared class is looked up in the ISO 2768 classes this library carries",
)


#: Why a resolution check shows no worked calculation.
#:
#: Three checks share it — the material, and each interface — because they share the whole
#: of their arithmetic, which is none: an identifier is looked for in a table and is either
#: there or it is not. `Underived` exists to say exactly that, and `tolerance achievability`
#: in this same file has said it since the vocabulary was written; the checks around it,
#: which are the ones on every card a user reads, said nothing at all.
_A_RECORD_IS_FOUND_OR_IT_IS_NOT = Underived(
    kind=DerivationAbsence.LOOKUP,
    # Short on purpose. A card carries one of these per interface as well as one for the
    # material, so the sentence is read three or ten times on one page rather than once —
    # which a property test cannot see and reading the rendered card can.
    reason="the identifier is looked for in the databases this screen resolves through",
)


_DEFAULT_RESOLVER: ReferenceResolver | None = None


def _default_resolver() -> ReferenceResolver:
    """The standards-backed resolver, built once.

    Building it reads nine bundled tables. A repo-wide ``anvilate check`` screens every spec
    it finds, and rebuilding the databases per document is work nobody asked for.
    """
    global _DEFAULT_RESOLVER
    if _DEFAULT_RESOLVER is None:
        _DEFAULT_RESOLVER = default_standards_resolver()
    return _DEFAULT_RESOLVER


def _near_misses(ref: str, known: list[str], near=_near_identifiers) -> str:
    """The closest identifiers to ``ref``, said the way the retrieval rule requires.

    A refusal that only says "unknown" invites the reader to supply a remembered number
    instead, which is the one thing this library is built to stop.
    """
    close = near(ref, known)
    if close:
        return f"did you mean {', '.join(close)}?"
    if near is _near_materials and (withheld := _withheld_grades(ref, known)):
        return withheld
    return f"nothing among the {len(known)} known identifiers is close to it."


def _element_spelling(tag: str, names: Sequence[str]) -> str | None:
    """The one element ``tag`` misspells, or None when it names a different thing.

    An element type is a choice of physics, not a spelling, so a near miss is offered only
    for a slip that cannot change which element is meant: case, separators, a plural, or a
    one-letter typo. Difflib's default cutoff read `shaft` as `shaft_key` and
    `pin_connected_plate` as `cover_plate`, and an agent follows the remedy it is handed
    (one did, measured 2026-10-09).
    """

    def key(name: str) -> str:
        return re.sub(r"[\s_\-]", "", name.lower())

    wanted = key(tag)
    exact = [n for n in names if key(n) in (wanted, wanted.removesuffix("s"))]
    if len(exact) == 1:
        return exact[0]
    keyed = {key(n): n for n in names}
    near = difflib.get_close_matches(wanted, list(keyed), n=2, cutoff=0.9)
    return keyed[near[0]] if len(near) == 1 else None


def _sole_shorthand(written: str, offered: list[str], known: list[str]) -> str | None:
    """The one record ``written`` is shorthand for, if it is offered, else None.

    A remedy is an instruction an agent will follow, so it names a record only when the
    match is certain: an edit-distance neighbour can be another size, and `M8` is shorthand
    for a bolt, a nut and a cap screw alike.
    """
    matches = [candidate for candidate in known if _is_shorthand_for(written, candidate)]
    return matches[0] if len(matches) == 1 and matches[0] in offered else None


def _element_material(spec: DesignSpec) -> str | None:
    """The material an element's own records state, for one that carries them, or None.

    A timber beam's NDS reference values name their species and grade, and no bundled table
    carries wood, so the document's `material.ref` is resolved against those records.
    """
    entry = element_registry().get(spec.element_type or "")
    if entry is None:
        return None
    try:
        element = entry[0].model_validate(dict(spec.element_params))
    except ValueError:
        return None
    declared = getattr(element, "declared_material", None)
    return declared if isinstance(declared, str) else None


def _compile_findings(spec: DesignSpec, modules: Sequence[Any] = ()) -> tuple[list[str], list[str]]:
    """What a screen of ``spec`` would refuse before computing anything, as refusal lines
    and remedies: an unknown material (the document's or an element's) or standard
    component, an element type no pack screens, and element parameters the element's own
    model refuses.

    For MCP's `compile_spec`, whose description promises it resolves references and reports
    every refusal. It returned no errors for `material: {ref: A36}`, `element_type:
    base-plate` and a `width: 300` with no unit, and the agent learned otherwise only from
    a card of NOT_EVALUATED entries a call later. The screen itself still answers each of
    these as an entry, since a card must say what it could not run.
    """
    resolver = _default_resolver()
    problems: list[str] = []
    remedies: list[str] = []
    ref = spec.material.ref
    stated = _element_material(spec)
    if stated is not None and ref != stated:
        problems.append(
            _refusal_line(
                "material.ref",
                f"{ref!r} is not the material the element's records are for, {stated!r}",
            )
        )
        remedies.append(f"write `material.ref` as `{stated}`")
    elif stated is None and not resolver.has_material(ref):
        known = resolver.known_materials()
        problems.append(
            _refusal_line(
                "material.ref",
                f"unknown material {ref!r} — {_near_misses(ref, known, _near_materials)}",
            )
        )
        if meant := _sole_shorthand(ref, _near_materials(ref, known), known):
            remedies.append(f"write `material.ref` as `{meant}`")
    for index, interface in enumerate(spec.interfaces):
        if interface.type == "standard_component" and not resolver.has_component(interface.ref):
            known = resolver.known_components()
            problems.append(
                _refusal_line(
                    f"interfaces.{index}.ref",
                    f"unknown component {interface.ref!r} — {_near_misses(interface.ref, known)}",
                )
            )
            if meant := _sole_shorthand(
                interface.ref, _near_identifiers(interface.ref, known), known
            ):
                remedies.append(f"write `interfaces.{index}.ref` as `{meant}`")
    if spec.element_type is None:
        return problems, remedies
    registry = element_registry()
    if any(module.covers(spec.element_type) for module in modules):
        return problems, remedies
    if spec.element_type not in registry:
        meant = _element_spelling(spec.element_type, sorted(registry))
        # The names, not just their count: without them an agent holding "padeye" guessed
        # `lug`, `pad_eye` and `pin_connected_plate` before reaching `lifting_lug`.
        problems.append(
            _refusal_line(
                "element_type",
                f"{spec.element_type!r} is not one of the {len(registry)} elements this library "
                "screens"
                + (
                    f"; did you mean {meant!r}?"
                    if meant
                    else f", which are {', '.join(sorted(registry))}"
                ),
            )
        )
        if meant:
            remedies.append(f"write `element_type` as `{meant}`")
        return problems, remedies
    model = registry[spec.element_type][0]
    try:
        model.model_validate(dict(spec.element_params))
    except ValidationError as refused:
        for error in refused.errors():
            location = ".".join(str(part) for part in error["loc"])
            remedy = _remedy(error, model)
            problems.append(
                _refusal_line(
                    f"element_params.{location}" if location else "element_params",
                    error["msg"] + (f" — {remedy}" if remedy else ""),
                )
            )
            if remedy:
                # The element's remedy names its field from inside the element; the document
                # spells it from the top.
                remedies.append(remedy.replace("`", "`element_params.", 1) if location else remedy)
        return problems, remedies
    # An element's `*material` fields are database ids, resolved by the screen as
    # `material.ref` is above. Unchecked here, `plate_material: A36` compiled clean.
    for name in model.model_fields:
        value = spec.element_params.get(name)
        if not name.endswith("material") or not isinstance(value, str):
            continue
        if resolver.has_material(value):
            continue
        known = resolver.known_materials()
        problems.append(
            _refusal_line(
                f"element_params.{name}",
                f"unknown material {value!r} — {_near_misses(value, known, _near_materials)}",
            )
        )
        if meant := _sole_shorthand(value, _near_materials(value, known), known):
            remedies.append(f"write `element_params.{name}` as `{meant}`")
    return problems, remedies


def _reference_entries(spec: DesignSpec, resolver: ReferenceResolver) -> list[ScorecardEntry]:
    """One entry for the material, one per declared interface.

    A spec with no interfaces gets no interface entry — there is nothing to resolve, and an
    entry saying so would read as a check that ran. The material is different: every spec
    declares one, so its entry is always present.

    An *imported* interface is NOT_EVALUATED rather than skipped: resolving it needs the
    document it names, which a screen of one spec does not have.
    """
    # Where the record came from, not just that it exists. `standards-data` requires
    # extension records to be "distinguishable from bundled records in every report", and the
    # `ReferenceResolver` protocol answers existence only — so this line asserted "resolves in
    # the bundled materials database" for a team-local alloy, on the very path `screen_spec`'s
    # docstring recommends for one. A resolver that cannot say gets the neutral sentence
    # rather than the unverifiable claim.
    bundled = getattr(resolver, "material_is_bundled", None)
    provenance = bundled(spec.material.ref) if callable(bundled) else None
    if provenance is True:
        where = "resolves in the bundled materials database"
    elif provenance is False:
        where = (
            "resolves as a team-local extension record, which overrides bundled data of the "
            "same identifier — its properties are the team's, not this library's"
        )
    else:
        where = "resolves in the materials database"
    entries = [
        ScorecardEntry(
            name="material resolution",
            status=CheckStatus.PASS,
            detail=f"{spec.material.ref} {where}",
            underived=_A_RECORD_IS_FOUND_OR_IT_IS_NOT,
        )
        if resolver.has_material(spec.material.ref)
        else ScorecardEntry(
            name="material resolution",
            status=CheckStatus.FAIL,
            detail=(
                f"unknown material {spec.material.ref!r} — "
                f"{_near_misses(spec.material.ref, resolver.known_materials(), _near_materials)} "
                f"Every property the screens use is retrieved from this identifier, so "
                f"nothing downstream can run on it."
            ),
            underived=_A_RECORD_IS_FOUND_OR_IT_IS_NOT,
        )
    ]
    stated = _element_material(spec)
    if stated is not None:
        # The element's records are the material, and the database is not consulted: a
        # document naming ASTM-A36 for a Douglas Fir joist resolved, and its entry passed.
        entries[0] = ScorecardEntry(
            name="material resolution",
            status=CheckStatus.PASS if spec.material.ref == stated else CheckStatus.FAIL,
            detail=(
                f"{stated} is the species and grade the {spec.element_type}'s reference "
                "values are declared for, and every property its screen uses comes from "
                "those records rather than the materials database"
                if spec.material.ref == stated
                else f"the document names {spec.material.ref!r} and the {spec.element_type}'s "
                f"reference values are for {stated!r}; name the one material the part is "
                "made of"
            ),
            underived=_A_RECORD_IS_FOUND_OR_IT_IS_NOT,
        )
    for interface in spec.interfaces:
        if interface.type == "imported":
            # An imported interface names another spec's published contract, and resolving
            # it needs that document — which a single-document screen does not have. It was
            # skipped silently, so a spec whose geometry is designed against a contract
            # nobody fetched screened exactly like one that imports nothing.
            entries.append(
                ScorecardEntry(
                    name=f"interface resolution: {interface.tag}",
                    status=CheckStatus.NOT_EVALUATED,
                    detail=(
                        f"{interface.tag} imports contract {interface.contract!r} from spec "
                        f"{interface.source_spec!r}, and a screen of one document cannot "
                        "fetch another; the contract it designs against was not checked"
                    ),
                )
            )
            continue
        resolved = resolver.has_component(interface.ref)
        # The same provenance question the material entry asks, for the same reason: two of
        # the eight tables behind `has_component` take extension records, and this line
        # claimed "bundled" for anything any of them could find.
        answer = getattr(resolver, "component_is_bundled", None)
        source = answer(interface.ref) if callable(answer) else None
        if source is True:
            found = "resolves in the bundled component tables"
        elif source is False:
            found = (
                "resolves as a team-local extension record, which overrides bundled data of "
                "the same identifier — its dimensions are the team's, not this library's"
            )
        else:
            found = "resolves in the component tables"
        entries.append(
            ScorecardEntry(
                name=f"interface resolution: {interface.tag}",
                status=CheckStatus.PASS if resolved else CheckStatus.FAIL,
                detail=(
                    f"{interface.ref} {found}"
                    if resolved
                    else f"unknown standard component {interface.ref!r} — "
                    f"{_near_misses(interface.ref, resolver.known_components())}"
                ),
                underived=_A_RECORD_IS_FOUND_OR_IT_IS_NOT,
            )
        )
    return entries


# What each detailed-depth family of checks is, and why it belongs to the drawing rather than
# to the concept. A TOTAL statement about the families a concept screen defers: keyed on the
# entry-name prefix each producer writes, with the declaration whose presence means the
# document would have produced it.
_DEEPER_THAN_CONCEPT: dict[str, tuple[str, str]] = {
    "tolerance achievability": (
        "dimensions",
        "a toleranced dimension is judged against a manufacturing process floor, which is a "
        "question about the drawing and not about the concept",
    ),
    "stack-up": (
        "chains",
        "a stack-up adds up the tolerances of a chain, which exists once the dimensions do",
    ),
    "geometric tolerance": (
        "geometric_tolerances",
        "a feature control frame is checked against the tagged feature and its zone, which "
        "the drawing states",
    ),
    "published interface contracts": (
        "exports",
        "a published contract states a mating geometry for another part to build against",
    ),
}


#: The depths from shallowest to deepest. An order rather than a comparison on the enum: a
#: `StrEnum` compares alphabetically, which puts `concept` above `detailed` and would have
#: read a raise as a lowering.
DEPTH_ORDER: tuple[ScreeningDepth, ...] = (ScreeningDepth.CONCEPT, ScreeningDepth.DETAILED)


def _deferred_by_depth(spec: DesignSpec) -> list[ScorecardEntry]:
    """One entry per detailed-depth family this document declares work for.

    Produced instead of the checks themselves, not by discarding them afterwards: a concept
    screen that computed every stack-up and then threw the results away would cost what the
    depth declaration exists to save. The entry names the family, the declaration that would
    have driven it, and the depth that would run it — a deferral a reader can act on by
    raising `acceptance.depth`.
    """
    deferred = []
    for family, (declaration, reason) in _DEEPER_THAN_CONCEPT.items():
        declared = getattr(spec, declaration, None)
        if not declared:
            continue
        deferred.append(
            ScorecardEntry(
                name=family,
                status=CheckStatus.OUT_OF_DEPTH,
                detail=(
                    f"the spec declares {len(declared)} {declaration} and "
                    f"acceptance.depth is {ScreeningDepth.CONCEPT.value}: {reason}. Declare "
                    f"acceptance.depth: {ScreeningDepth.DETAILED.value} to screen "
                    f"{'it' if len(declared) == 1 else 'them'}"
                ),
            )
        )
    return deferred


def _modules_that_cover() -> str:
    """The discipline modules and what each of them screens, for a refusal to name.

    A document naming a tag nothing covers is told which modules exist and what they take,
    so the next move is choosing an element rather than guessing at the list. Read off the
    manifests, which the module gate holds to the registry this function just searched.
    """
    from .modules import MODULE_MANIFESTS

    return ", ".join(
        f"{manifest.id} ({', '.join(manifest.covers)})"
        for manifest in sorted(MODULE_MANIFESTS.manifests, key=lambda m: m.id)
    )


def _budget_entries(spec: DesignSpec, entries: list[ScorecardEntry]) -> list[ScorecardEntry]:
    """One entry per declared budget, evaluated against the checks that just ran.

    Last, because a budget's contributors bind to those checks by name. A budget the
    document declares is always an entry: one this screen could not evaluate is NOT_EVALUATED
    naming it, never absent from the card — a budget in the document and missing from the
    verdict is the silent green everything else here refuses.

    `bind` refuses a contributor whose bound check measured another dimension, and a refusal
    about the document is an entry rather than a traceback out of `screen_spec`.
    """
    card = Scorecard(entries=tuple(entries))
    produced = []
    for budget in spec.budgets:
        try:
            produced.append(budget.bind(card).evaluate().to_entry())
        except ValidationError as refused:
            reasons = "; ".join(
                _refusal_line(".".join(str(part) for part in error["loc"]), error["msg"])
                for error in refused.errors()
            )
            produced.append(
                ScorecardEntry(
                    name=f"budget {budget.name}",
                    status=CheckStatus.NOT_EVALUATED,
                    detail=(
                        f"the budget could not be evaluated against the checks it binds to "
                        f"— {reasons}"
                    ),
                )
            )
    return produced


def screen_spec(
    spec: DesignSpec,
    *,
    resolver: ReferenceResolver | None = None,
    modules: Sequence[Any] = (),
    source_roots: Sequence[Any] = (),
) -> Scorecard:
    """Screen ``spec`` on the tiers its acceptance criteria demand.

    Returns a :class:`~anvilate.scorecard.Scorecard` carrying one entry per check the
    document supports, and one ``NOT_EVALUATED`` entry per demanded tier this screen cannot
    run. The card is never empty: every spec declares at least one tier, and every tier
    produces at least one entry.

    **A declaration that no demanded tier screens is reported, not dropped.** A spec naming
    its element and demanding only T2 would otherwise pass on a tolerance band with nothing
    saying the part itself was never screened, and a spec declaring a tolerance band and
    demanding only T1 would pass with the band unlooked at.

    ``resolver`` is where the material and component identifiers are looked up; the default
    is the bundled standards databases. Pass one built from
    :meth:`~anvilate.standards.MaterialsDatabase.extended` to screen a spec that names a
    team-local alloy.

    ``modules`` are third-party modules enabled by name through
    :func:`anvilate.thirdparty.enable_module`. One screens the element when it covers the
    declared tag, confined, and every entry it contributes is marked unverified-origin.

    ``source_roots`` are folders to look in for the files the document's ``sources`` cite.
    A cited file found there is hashed and held to the digest the document recorded; with
    no folder given, or a file not found, nothing is said about it.

    See the module docstring for what is and is not screened, and why the T1 analytical
    tier reports a gap on every spec.
    """
    entries: list[ScorecardEntry] = []
    tiers = tuple(spec.acceptance.tiers)

    if ValidationTier.T0_GEOMETRY in tiers:
        entries.append(
            ScorecardEntry(
                name="T0 geometry",
                status=CheckStatus.NOT_EVALUATED,
                # It said "no geometry is generated from a spec today" after `build` and
                # `build_part` shipped. Screening a document still builds nothing, so T0
                # stays open here; the entry says where the solid is checked instead.
                detail=(
                    "T0 checks a built solid — watertightness, self-intersection, minimum "
                    "wall — and screening a document builds none; `anvilate build` or MCP "
                    "build_part builds an audited pattern and refuses an invalid solid"
                ),
            )
        )
    if ValidationTier.T1_ANALYTICAL in tiers:
        entries.extend(
            _resting_on_readings(
                spec, _on_the_declared_load_path(spec, _element_entries(spec, modules))
            )
        )
    elif spec.element_type is not None:
        # An element is a declaration the *document* makes, like a reference or a chain, and
        # the note below says what this library does with those. Before the tag existed this
        # case could not arise; with it, a spec that states its element and its load and
        # demands only T2 screened to PASS on a tolerance band, with nothing anywhere saying
        # the lug had not been looked at. A part screened on none of the checks it asked for
        # must not be indistinguishable from a part that passed them.
        entries.append(
            ScorecardEntry(
                name="T1 analytical",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"the spec declares element_type {spec.element_type!r} and "
                    f"acceptance.tiers does not demand {ValidationTier.T1_ANALYTICAL.value}, "
                    "so no pack screen ran against it"
                ),
                needs=(_NEEDS_THE_T1_TIER,),
            )
        )
    concept = spec.acceptance.depth is ScreeningDepth.CONCEPT
    if ValidationTier.T2_DFM in tiers:
        # Nested rather than `and not concept`, because the `elif` below says the tier was
        # not demanded — which is false for a document that demanded it and deferred it by
        # depth. A deferral is reported by `_deferred_by_depth`, in its own words.
        if not concept:
            entries.extend(_dfm_entries(spec))
    elif spec.dimensions:
        # The same shape as the element above, and it bites harder: a spec declaring a
        # ±0.0001 mm band — achievable on no process this library knows — and demanding only
        # T1 screened to PASS, because the band nobody asked to check is a band nobody
        # checked. The document states it; the card answers it or says it did not.
        entries.append(
            ScorecardEntry(
                name="tolerance achievability",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    f"the spec declares {len(spec.dimensions)} toleranced dimension(s) and "
                    f"acceptance.tiers does not demand {ValidationTier.T2_DFM.value}, so "
                    "none was screened against the process floor"
                ),
                needs=(_NEEDS_THE_T2_TIER,),
            )
        )
    if ValidationTier.T3_FEA in tiers:
        entries.append(
            ScorecardEntry(
                name="T3 FEA",
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    "T3 is bounded by a convergence criterion rather than by the size of "
                    "the input; it is not part of a synchronous screen. The run_fea_validation "
                    "task solves it on the local CalculiX"
                ),
            )
        )

    # Not gated on a tier: a reference, a chain and a load case are things the *document*
    # declares, and a spec that declares them has asked for them to be looked at whatever
    # tiers it names.
    entries.extend(_reference_entries(spec, resolver or _default_resolver()))
    entries.extend(_constraint_entries(spec))
    if spec.constraint_topology is not None:
        entries.append(_topology(spec).entry())
    entries.extend(_keepout_entries(spec))
    entries.extend(_assembly_entries(spec))
    entries.extend(_carbon_entries(spec))
    entries.extend(_duty_cycle_entries(spec))
    entries.extend(_source_entries(spec, source_roots))
    entries.extend(_declared_bound_entries(spec, entries))
    geometric = None if concept else _geometric_tolerance_entry(spec)
    if geometric is not None:
        entries.append(geometric)
    if not concept:
        entries.extend(_chain_entries(spec))
    load = _load_entry(spec)
    if load is not None:
        entries.append(load)
    combination = _combination_entry(spec)
    if combination is not None:
        entries.append(combination)
    entries.extend(_budget_entries(spec, entries))
    if concept:
        entries.extend(_deferred_by_depth(spec))
    return Scorecard(entries=tuple(entries))
