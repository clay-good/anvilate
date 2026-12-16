"""Performance budgets: an allocated limit, itemized contributors, and a declared rule.

Every check on a card can pass while the part still fails: five alignment errors each inside
their own tolerance, summed, miss the line-of-sight requirement. No per-check screen can see
that, because the requirement belongs to the combination. A :class:`Budget` is that
requirement stated as data.

A budget names its quantity, its allocated limit and where the limit came from, its
contributors, and its :class:`CombinationRule` — which has **no default**, because
worst-case, root-sum-square and the hybrid rule give different answers and choosing one for
the author is choosing the verdict. :meth:`Budget.evaluate` returns a :class:`BudgetResult`:
the total and margin, each contributor's share, the governing contributor found by
re-evaluating the rule without each one (ties kept), and each contributor's headroom — the
value it could grow to, the others held, before the limit is spent.

What is refused at construction, because each is a number computed from a mistake:

- a contributor whose dimension differs from the limit's, named with both dimensions;
- root-sum-square over contributors sharing a correlation group, which understates them;
- two contributors bound to the same check, which counts one quantity twice;
- a negative value not declared compensating, and a compensating term under a quadrature
  rule, where its sign is squared away;
- an offset temperature unit, whose sums are not sums of the quantity.

What is NOT_EVALUATED rather than computed: a budget with no declared rule, and a budget with
any contributor that did not resolve. A missing term is never zero.

Screening only. Angles are dimensionless to the unit layer, so a milliradian budget cannot
tell an angle from a strain; the contributor's name and source are what distinguish them.
"""

from __future__ import annotations

from enum import StrEnum
from math import isclose, isfinite, sqrt
from typing import Self

from pydantic import ConfigDict, Field, model_validator

from ._models import Named, Provenance, StatableModel
from .derivation import DerivationAbsence, Underived
from .margin import MarginAction, MarginEntry, MarginKind, MarginLedger
from .refusal import RefusalError, Remedy
from .scorecard import CheckStatus, Comparison, LimitSense, Scorecard, ScorecardEntry
from .units import Quantity, spoken

_ALLOCATION_SOURCE = "the requirement flowdown that allocates the budget's limit and rule"
_CONTRIBUTOR_SOURCE = "the contributor's test record, calculation, or estimate"
_GROWTH_SOURCE = "the program's growth-allowance policy for each contributor basis"


class _BudgetInputError(RefusalError, ValueError):
    """A performance-budget input that cannot be used without correction."""


def _budget_refusal(message: str, *, subject: str, source: str) -> _BudgetInputError:
    return _BudgetInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


__all__ = [
    "CombinationRule",
    "ContributorBasis",
    "LimitBasis",
    "GrowthAllowance",
    "Contributor",
    "Budget",
    "ContributorResult",
    "BudgetResult",
]


class CombinationRule(StrEnum):
    """How contributors combine. Declared by the author; there is no default."""

    WORST_CASE = "worst_case"
    RSS = "rss"
    HYBRID = "hybrid"


class ContributorBasis(StrEnum):
    """How a contributor's value is known — an estimate grows, a measurement does not."""

    MEASURED = "measured"
    CALCULATED = "calculated"
    ESTIMATED = "estimated"


class LimitBasis(StrEnum):
    """Where an allocated limit came from."""

    REQUIREMENT = "requirement"
    DERIVED = "derived_allocation"
    ASSUMPTION = "working_assumption"


class GrowthAllowance(StatableModel):
    """A factor applied to every spending contributor of one basis, and its authority.

    Established practice: an estimated quantity is expected to grow more than a measured one.
    A compensating term is left as stated: a larger credit would lower the total, and an
    allowance only ever raises it.
    The allowance is applied to the contributor's value AND recorded as a margin-ledger entry
    of kind contingency-or-growth, so it is visible as conservatism rather than absorbed into
    a number that then looks like a measurement.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    basis: ContributorBasis
    factor: float
    authority: Provenance

    @model_validator(mode="after")
    def _an_allowance(self) -> Self:
        if not isfinite(self.factor) or self.factor < 1.0:
            raise _budget_refusal(
                f"the {self.basis.value} growth allowance is {self.factor}; an allowance is a "
                "finite factor of at least 1, and one below 1 shrinks the term it is meant to "
                "protect",
                subject="factor",
                source=_GROWTH_SOURCE,
            )
        return self


class Contributor(StatableModel):
    """One term in a budget.

    ``value`` is ``None`` when the term's source produced nothing — its check did not run, its
    measurement was not supplied — and ``unresolved`` then says why. ``check`` is the id of
    the scorecard check the value came from, when it came from one; it is the identity double
    counting is detected on. ``compensating`` declares a deliberate term of opposite sign.

    ``sub_budget`` makes the term another budget, evaluated under its OWN rule and entering
    this one as a single value — the way a system allocation decomposes into subsystem
    allocations. A term states exactly one of the three: a value, a reason it has none, or a
    sub-budget.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # A budget is a requirement, so its numbers are finite, as a Design Spec's already were:
    # built in Python, an infinite limit evaluated to PASS and a NaN one to "fail".
    states_requirements = True

    name: Named
    value: Quantity | None
    source: Provenance
    basis: ContributorBasis
    check: Named | None = None
    correlation_group: Named | None = None
    compensating: bool = False
    unresolved: Provenance | None = None
    sub_budget: Budget | None = None

    @model_validator(mode="after")
    def _a_term(self) -> Self:
        stated = [
            field
            for field, value in (
                ("value", self.value),
                ("unresolved", self.unresolved),
                ("sub_budget", self.sub_budget),
            )
            if value is not None
        ]
        if len(stated) != 1:
            raise _budget_refusal(
                f"contributor '{self.name}' states a value, the reason it has none, or a "
                f"sub-budget — exactly one, and this one states {stated or ['nothing']}: a "
                "missing value with no reason reads as an oversight, and two of the three "
                "contradict each other",
                subject="value, unresolved, and sub_budget",
                source=_CONTRIBUTOR_SOURCE,
            )
        if self.sub_budget is not None:
            if self.compensating:
                raise _budget_refusal(
                    f"contributor '{self.name}' is a sub-budget declared compensating; a "
                    "budget's total is what it spends, and a sub-budget cannot hand back "
                    "allocation to its parent",
                    subject="sub_budget and compensating",
                    source=_ALLOCATION_SOURCE,
                )
            return self
        if self.value is None:
            return self
        if not self.value.pint._is_multiplicative:
            raise _budget_refusal(
                f"contributor '{self.name}' is in {self.value.unit}, an offset temperature "
                "scale; a budget adds its terms, so state a temperature difference "
                "(delta_degC, K) instead",
                subject="value",
                source=_CONTRIBUTOR_SOURCE,
            )
        if self.value.magnitude < 0 and not self.compensating:
            raise _budget_refusal(
                f"contributor '{self.name}' is negative ({self.value}) and not declared "
                "compensating; a term that reduces the total is declared as one, so the budget "
                "can report the total with and without it",
                subject="value and compensating",
                source=_CONTRIBUTOR_SOURCE,
            )
        if self.compensating and self.value.magnitude > 0:
            raise _budget_refusal(
                f"contributor '{self.name}' is declared compensating with a positive value "
                f"({self.value}); a compensating term reduces the total and is negative",
                subject="value and compensating",
                source=_CONTRIBUTOR_SOURCE,
            )
        return self


class Budget(StatableModel):
    """An allocated limit on one quantity, and the terms that spend it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    states_requirements = True

    name: Named
    quantity: Named
    limit: Quantity
    limit_basis: LimitBasis
    limit_source: Provenance
    rule: CombinationRule | None
    contributors: tuple[Contributor, ...] = Field(min_length=1)
    # Per-basis growth allowances. At most one per basis, because two allowances on one basis
    # is a question about which applies rather than an instruction to multiply both.
    growth: tuple[GrowthAllowance, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not self.limit.pint._is_multiplicative:
            raise _budget_refusal(
                f"budget '{self.name}' is allocated in {self.limit.unit}, an offset "
                "temperature scale; allocate a temperature difference (delta_degC, K) instead",
                subject="limit",
                source=_ALLOCATION_SOURCE,
            )
        if self.limit.magnitude <= 0:
            raise _budget_refusal(
                f"budget '{self.name}' allocates {self.limit}; a limit is positive",
                subject="limit",
                source=_ALLOCATION_SOURCE,
            )
        expected = self.limit.pint.dimensionality
        for term in self.contributors:
            declared = term.value if term.sub_budget is None else term.sub_budget.limit
            if declared is not None and declared.pint.dimensionality != expected:
                raise _budget_refusal(
                    f"budget '{self.name}' is allocated in {self.limit.dimensionality} and "
                    f"contributor '{term.name}' is {declared.dimensionality}; a total "
                    "across two dimensions is not a quantity",
                    subject="limit and contributors",
                    source=_ALLOCATION_SOURCE,
                )
        _refuse_unbounded_nesting(self, ())
        bound: dict[str, str] = {}
        for term in self.contributors:
            if term.check is None:
                continue
            if term.check in bound:
                raise _budget_refusal(
                    f"budget '{self.name}' binds contributors '{bound[term.check]}' and "
                    f"'{term.name}' to the same check '{term.check}'; one quantity counted "
                    "twice under two names",
                    subject="contributors",
                    source=_CONTRIBUTOR_SOURCE,
                )
            bound[term.check] = term.name
        names = [term.name for term in self.contributors]
        if len(set(names)) != len(names):
            raise _budget_refusal(
                f"budget '{self.name}' names a contributor twice: {names}",
                subject="contributors",
                source=_ALLOCATION_SOURCE,
            )
        bases = [allowance.basis for allowance in self.growth]
        if len(set(bases)) != len(bases):
            raise _budget_refusal(
                f"budget '{self.name}' declares two growth allowances for one basis: "
                f"{[b.value for b in bases]}",
                subject="growth",
                source=_GROWTH_SOURCE,
            )
        if self.rule in (CombinationRule.RSS, CombinationRule.HYBRID):
            compensating = [t.name for t in self.contributors if t.compensating]
            if compensating:
                raise _budget_refusal(
                    f"budget '{self.name}' combines in quadrature and declares compensating "
                    f"{compensating}; squaring a term discards its sign, so compensation only "
                    "nets under worst_case",
                    subject="rule and contributors",
                    source=_ALLOCATION_SOURCE,
                )
        if self.rule is CombinationRule.RSS:
            for group, members in _groups(self.contributors).items():
                if len(members) > 1:
                    raise _budget_refusal(
                        f"budget '{self.name}' combines by rss and contributors "
                        f"{[m.name for m in members]} share correlation group '{group}'; "
                        "quadrature understates correlated terms — declare the hybrid rule, "
                        "which sums each group before combining",
                        subject="rule and contributors",
                        source=_ALLOCATION_SOURCE,
                    )
        return self

    def bind(self, card: Scorecard) -> Budget:
        """This budget with every check-bound contributor's value read from ``card``.

        A contributor naming a ``check`` takes that entry's measured quantity, so the total
        follows the screens that produced it and cannot carry a superseded value. A check that
        is not on the card, is on it twice, did not run, or measured nothing leaves the
        contributor unresolved with that reason — and the budget not evaluated — rather than
        keeping whatever value it was declared with. Contributors with no ``check`` are kept.
        """
        bound = []
        for term in self.contributors:
            if term.check is None:
                bound.append(term)
                continue
            value, unresolved = _read_check(card, term.check)
            if value is not None:
                magnitude = abs(value.magnitude)
                value = Quantity(
                    magnitude=-magnitude if term.compensating else magnitude, unit=value.unit
                )
            bound.append(
                Contributor.model_validate({**dict(term), "value": value, "unresolved": unresolved})
            )
        return Budget.model_validate({**dict(self), "contributors": tuple(bound)})

    def evaluate(self) -> BudgetResult:
        """The total, the margin, and what each contributor is responsible for."""
        unit = self.limit.unit
        limit = self.limit.magnitude
        if self.rule is None:
            return BudgetResult(
                budget=self,
                status=CheckStatus.NOT_EVALUATED,
                reason=(
                    "no combination rule is declared; worst case, root-sum-square and hybrid "
                    "give different totals, and none is assumed"
                ),
            )
        # A sub-budget is evaluated first, under its own rule, and enters as one value. One
        # that could not be evaluated leaves this budget not evaluated too, naming it: an
        # allocation whose subsystem is unknown is not an allocation with room.
        resolved: dict[str, Quantity] = {}
        waiting = []
        for term in self.contributors:
            if term.sub_budget is None:
                if term.value is None:
                    waiting.append(f"contributor '{term.name}' has no value: {term.unresolved}")
                else:
                    resolved[term.name] = term.value
                continue
            inner = term.sub_budget.evaluate()
            if inner.total is None:
                waiting.append(
                    f"contributor '{term.name}' is sub-budget '{term.sub_budget.name}', "
                    f"which was not evaluated: {inner.reason}"
                )
                continue
            resolved[term.name] = Quantity(magnitude=inner.total, unit=term.sub_budget.limit.unit)
        if waiting:
            return BudgetResult(
                budget=self, status=CheckStatus.NOT_EVALUATED, reason="; ".join(waiting)
            )
        allowed = {allowance.basis: allowance for allowance in self.growth}
        values = {}
        margins = []
        for term in self.contributors:
            magnitude = resolved[term.name].to(unit).magnitude
            # An allowance is for a term that may grow and spend more. A compensating term
            # reduces the total, so growing it would hand back allocation nobody showed.
            allowance = None if term.compensating else allowed.get(term.basis)
            if allowance is None or allowance.factor == 1.0:
                values[term.name] = magnitude
                continue
            values[term.name] = magnitude * allowance.factor
            margins.append(
                MarginEntry(
                    label=f"{term.basis.value} growth allowance on {term.name}",
                    kind=MarginKind.CONTINGENCY,
                    value=allowance.factor,
                    quantity=self.quantity,
                    action=MarginAction.RAISES_DEMAND,
                    origin=f"budget {self.name}: {term.name}",
                    authority=allowance.authority,
                )
            )
        rule = self.rule
        total = _combine(rule, self.contributors, values)
        uncompensated = _combine(
            rule, self.contributors, {n: (v if v > 0 else 0.0) for n, v in values.items()}
        )

        recoveries = {
            term.name: total - _combine(rule, self.contributors, {**values, term.name: 0.0})
            for term in self.contributors
        }
        best = max(recoveries.values())
        governing = (
            tuple(n for n, r in recoveries.items() if isclose(r, best, rel_tol=1e-9))
            if best > 0
            else ()
        )

        terms = []
        for term in self.contributors:
            headroom, why = _headroom(rule, self.contributors, values, term, total, limit)
            terms.append(
                ContributorResult(
                    name=term.name,
                    value=values[term.name],
                    share=_share(rule, self.contributors, values, term, total),
                    headroom=headroom,
                    headroom_unavailable=why,
                )
            )
        group_sums = tuple(
            (group, sum(values[m.name] for m in members))
            for group, members in _groups(self.contributors).items()
        )
        return BudgetResult(
            budget=self,
            status=CheckStatus.PASS if abs(total) <= limit else CheckStatus.FAIL,
            total=total,
            total_without_compensation=uncompensated,
            margin=limit - abs(total),
            group_sums=group_sums if rule is CombinationRule.HYBRID else (),
            contributors=tuple(terms),
            governing=governing,
            margins=tuple(margins),
        )


#: How deep a budget may decompose. An allocation tree this deep is a modelling mistake, and
#: the bound is what makes the recursion below terminate on any document, however assembled.
_MAX_NESTING = 8


def _refuse_unbounded_nesting(budget: Budget, ancestors: tuple[str, ...]) -> None:
    """Refuse a budget that reaches itself, or nests deeper than :data:`_MAX_NESTING`.

    A budget's contributors are frozen models, so a literal object cycle cannot be built —
    what *can* be built is a sub-budget that carries an ancestor's name, which reads to every
    surface as the same allocation accounting for itself. Both are refused naming the chain,
    rather than evaluated until something stops the recursion.
    """
    if budget.name in ancestors:
        chain = " -> ".join((*ancestors, budget.name))
        raise _budget_refusal(
            f"budget '{budget.name}' reaches itself through its contributors: {chain}; an "
            "allocation cannot be one of the terms that spend it",
            subject="name and sub_budget",
            source=_ALLOCATION_SOURCE,
        )
    path = (*ancestors, budget.name)
    if len(path) > _MAX_NESTING:
        raise _budget_refusal(
            f"budget '{budget.name}' nests {len(path)} deep and {_MAX_NESTING} is the bound: "
            f"{' -> '.join(path)}",
            subject="sub_budget",
            source=_ALLOCATION_SOURCE,
        )
    for term in budget.contributors:
        if term.sub_budget is not None:
            _refuse_unbounded_nesting(term.sub_budget, path)


def _read_check(card: Scorecard, check: str) -> tuple[Quantity | None, str | None]:
    matches = [entry for entry in card.entries if entry.name == check]
    if not matches:
        return None, f"check '{check}' is not on the scorecard"
    if len(matches) > 1:
        return None, f"the scorecard carries {len(matches)} checks named '{check}'"
    (entry,) = matches
    if entry.status is CheckStatus.NOT_EVALUATED:
        return None, f"check '{check}' was not evaluated: {entry.detail}"
    if entry.comparison is None:
        return None, f"check '{check}' carries no measured quantity to bind"
    measured = entry.comparison.measured
    if not isfinite(measured.magnitude):
        # A term is a requirement's input and has to be finite; binding this one would
        # refuse the whole budget mid-screen rather than say which term had no number.
        return None, f"check '{check}' measured {measured}, which a budget cannot sum"
    return measured, None


def _groups(contributors: tuple[Contributor, ...]) -> dict[str, list[Contributor]]:
    groups: dict[str, list[Contributor]] = {}
    for term in contributors:
        if term.correlation_group is not None:
            groups.setdefault(term.correlation_group, []).append(term)
    return groups


def _combine(
    rule: CombinationRule, contributors: tuple[Contributor, ...], values: dict[str, float]
) -> float:
    if rule is CombinationRule.WORST_CASE:
        return sum(values[t.name] for t in contributors)
    if rule is CombinationRule.RSS:
        return sqrt(sum(values[t.name] ** 2 for t in contributors))
    if rule is CombinationRule.HYBRID:
        grouped = sum(
            sum(values[m.name] for m in members) ** 2 for members in _groups(contributors).values()
        )
        independent = sum(values[t.name] ** 2 for t in contributors if t.correlation_group is None)
        return sqrt(grouped + independent)
    raise AssertionError(f"unhandled combination rule {rule!r}")


def _share(
    rule: CombinationRule,
    contributors: tuple[Contributor, ...],
    values: dict[str, float],
    term: Contributor,
    total: float,
) -> float | None:
    """The term's fraction of the total under the rule; the shares sum to one.

    Worst case shares linearly; quadrature shares the SQUARE of the total, and a correlated
    term takes its fraction of its group's square in proportion to its value.
    """
    if total == 0:
        return None
    value = values[term.name]
    if rule is CombinationRule.WORST_CASE:
        return value / total
    if rule is CombinationRule.RSS or term.correlation_group is None:
        return value**2 / total**2
    group = sum(values[m.name] for m in _groups(contributors)[term.correlation_group])
    return (group**2 / total**2) * (value / group) if group else 0.0


def _headroom(
    rule: CombinationRule,
    contributors: tuple[Contributor, ...],
    values: dict[str, float],
    term: Contributor,
    total: float,
    limit: float,
) -> tuple[float | None, str | None]:
    """The value this term could reach, the others held, with the limit exactly spent."""
    if abs(total) > limit:
        # The overrun itself is the result's (negative) margin, which every renderer states
        # in the limit's own unit; a bare number in this sentence had no unit on it.
        return None, "the budget is already spent: the total is over the limit"
    if term.compensating:
        return None, "a compensating term spends no budget; its loss is the total without it"
    value = values[term.name]
    if rule is CombinationRule.WORST_CASE:
        return limit - (total - value), None
    if rule is CombinationRule.RSS or term.correlation_group is None:
        return sqrt(limit**2 - (total**2 - value**2)), None
    group = sum(values[m.name] for m in _groups(contributors)[term.correlation_group])
    return sqrt(limit**2 - (total**2 - group**2)) - (group - value), None


class ContributorResult(StatableModel):
    """One term evaluated: its value in the limit's unit, share, and headroom."""

    model_config = ConfigDict(frozen=True)

    name: Named
    value: float
    share: float | None
    headroom: float | None
    headroom_unavailable: str | None = None


class BudgetResult(StatableModel):
    """A budget evaluated, or the reason it could not be. Numbers are in the limit's unit."""

    model_config = ConfigDict(frozen=True)

    budget: Budget
    status: CheckStatus
    reason: str | None = None
    total: float | None = None
    total_without_compensation: float | None = None
    margin: float | None = None
    group_sums: tuple[tuple[str, float], ...] = ()
    contributors: tuple[ContributorResult, ...] = ()
    governing: tuple[str, ...] = ()
    # The growth allowances this evaluation applied, as margin-ledger entries: an allowance
    # is conservatism, and conservatism is recorded rather than folded into a value.
    margins: tuple[MarginEntry, ...] = ()

    @property
    def estimated_share(self) -> float | None:
        """The fraction of the total resting on estimated values."""
        if self.status is CheckStatus.NOT_EVALUATED:
            return None
        estimated = {
            t.name for t in self.budget.contributors if t.basis is ContributorBasis.ESTIMATED
        }
        shares = [c.share for c in self.contributors if c.name in estimated]
        if any(share is None for share in shares):
            return None
        return sum(share for share in shares if share is not None)

    def ledger(self) -> MarginLedger:
        """The allowances this evaluation applied, as a margin ledger."""
        return MarginLedger(entries=self.margins)

    def to_entry(self) -> ScorecardEntry:
        """The budget as a scorecard entry: total against limit, governing term named."""
        budget = self.budget
        name = f"budget {budget.name}"
        assumed = (
            " (limit is a working assumption)"
            if budget.limit_basis is LimitBasis.ASSUMPTION
            else ""
        )
        if self.status is CheckStatus.NOT_EVALUATED:
            return ScorecardEntry(
                name=name,
                status=CheckStatus.NOT_EVALUATED,
                detail=f"{budget.quantity}: {self.reason}{assumed}",
            )
        assert self.total is not None and budget.rule is not None
        unit = budget.limit.unit
        governing = " and ".join(self.governing) if self.governing else "none"
        tie = " (tied)" if len(self.governing) > 1 else ""
        return ScorecardEntry(
            name=name,
            status=self.status,
            detail=(
                f"{budget.quantity} by {spoken(budget.rule, joined_by=' ')}: "
                f"total {self.total:.4g} {unit} "
                f"against {budget.limit}{assumed}; governing{tie}: {governing}"
            ),
            reference=budget.limit_source,
            underived=Underived(
                kind=DerivationAbsence.NUMERIC_RESULT,
                reason=(
                    "the arithmetic is the combination rule over every contributor — a sum, "
                    "a root-sum-square, or group sums in quadrature — and a single substituted "
                    "line over a list of arbitrary length is not one a reader can check; the "
                    "result itemizes each term, its share and its headroom instead"
                ),
            ),
            comparison=Comparison(
                measured=Quantity(magnitude=self.total, unit=unit),
                limit=budget.limit,
                sense=LimitSense.AT_MOST,
                measured_label=f"{budget.quantity} total",
                limit_label="allocated",
            ),
        )

    def __str__(self) -> str:
        budget = self.budget
        if self.status is CheckStatus.NOT_EVALUATED:
            return f"budget {budget.name}: not evaluated — {self.reason}"
        unit = budget.limit.unit
        lines = [str(self.to_entry().detail)]
        lines += [f"  {group}: sum {total:.4g} {unit}" for group, total in self.group_sums]
        sub = {
            term.name: term.sub_budget
            for term in budget.contributors
            if term.sub_budget is not None
        }
        for term in self.contributors:
            share = "—" if term.share is None else f"{term.share:.1%}"
            room = (
                f"headroom {term.headroom:.4g} {unit}"
                if term.headroom is not None
                else f"no headroom: {term.headroom_unavailable}"
            )
            nested = sub.get(term.name)
            # Both rules shown: a subsystem total computed under its own rule, entering a
            # parent that combines differently, is two decisions and not one.
            under = (
                ""
                if nested is None or nested.rule is None
                else f", sub-budget by {spoken(nested.rule, joined_by=' ')}"
            )
            lines.append(f"  {term.name}: {term.value:.4g} {unit}, {share} of total, {room}{under}")
        return "\n".join(lines)
