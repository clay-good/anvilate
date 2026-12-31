"""Search: the best design found under a stated budget, checked against a published benchmark.

The speed reducer is re-implemented from its published definition: Cagnina, Esquivel and
Coello Coello, "Solving Engineering Optimization Problems with the Simple Constrained
Particle Swarm Optimizer", Informatica 32 (2008) 319-326, problem E03 (after Golinski),
with x3 (pinion teeth) an integer and 7.8 <= x5 <= 8.3. Its best known design is
x* = (3.5, 0.7, 17, 7.3, 7.8, 3.350214, 5.286683), weight 2,996.348165.
"""

from __future__ import annotations

import re
from math import pi, sqrt

import pytest

from anvilate.explore import StudyEvaluation
from anvilate.refusal import RefusalError
from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry
from anvilate.search import (
    BEST_FOUND,
    SearchStrategy,
    SearchStudy,
    SearchVariable,
    VariableKind,
    run_search,
    study_from_document,
    summarize,
    violation,
)

_PUBLISHED_BEST = 2996.348165
_NAMES = ("x1", "x2", "x3", "x4", "x5", "x6", "x7")
_BOUNDS = ((2.6, 3.6), (0.7, 0.8), (17, 28), (7.3, 8.3), (7.8, 8.3), (2.9, 3.9), (5.0, 5.5))
#: The published best design itself, for a search that needs a feasible point in hand.
_BEST = (3.5, 0.7, 17, 7.3, 7.8, 3.350214, 5.286683)
_BEST_DESIGN = dict(zip(_NAMES, _BEST, strict=True))


def _weight(x1, x2, x3, x4, x5, x6, x7):
    return (0.7854 * x1 * x2**2 * (3.3333 * x3**2 + 14.9334 * x3 - 43.0934)
            - 1.508 * x1 * (x6**2 + x7**2) + 7.4777 * (x6**3 + x7**3)
            + 0.7854 * (x4 * x6**2 + x5 * x7**2))  # fmt: skip


def _constraints(x1, x2, x3, x4, x5, x6, x7):
    """The eleven constraints, each as g <= 0, in the source's normalized form."""
    return (
        27 / (x1 * x2**2 * x3) - 1,
        397.5 / (x1 * x2**2 * x3**2) - 1,
        1.93 * x4**3 / (x2 * x3 * x6**4) - 1,
        1.93 * x5**3 / (x2 * x3 * x7**4) - 1,
        sqrt((745 * x4 / (x2 * x3)) ** 2 + 16.9e6) / (110 * x6**3) - 1,
        sqrt((745 * x5 / (x2 * x3)) ** 2 + 157.5e6) / (85 * x7**3) - 1,
        x2 * x3 / 40 - 1,
        5 * x2 / x1 - 1,
        x1 / (12 * x2) - 1,
        (1.5 * x6 + 1.9) / x4 - 1,
        (1.1 * x7 + 1.9) / x5 - 1,
    )


def _evaluate(design):
    """Each constraint g <= 0 is a check whose safety factor is 1 / (1 + g)."""
    x = [design[n] for n in _NAMES]
    entries = tuple(ScorecardEntry.from_safety_factor(f"g{i}", computed=1 / (1 + g), required=1.0)
                    for i, g in enumerate(_constraints(*x), start=1))  # fmt: skip
    return StudyEvaluation(objectives={"weight": _weight(*x)}, scorecard=Scorecard(entries=entries))


def _reducer(**overrides) -> SearchStudy:
    variables = tuple(
        SearchVariable(name=n, low=a, high=b,
                       kind=VariableKind.INTEGER if n == "x3" else VariableKind.CONTINUOUS)
        for n, (a, b) in zip(_NAMES, _BOUNDS, strict=True)
    )  # fmt: skip
    return SearchStudy(**{"name": "speed reducer", "variables": variables,
                          "objective": "weight", "seed": 7, "evaluations": 4000,
                          "population": 30, **overrides})  # fmt: skip


def test_the_benchmark_as_written_reproduces_its_published_best():
    x_star = _BEST
    assert _weight(*x_star) == pytest.approx(_PUBLISHED_BEST, abs=1e-3)
    assert max(_constraints(*x_star)) < 1e-5  # active to the source's printed precision


def test_the_speed_reducer_search_lands_on_the_published_best_and_every_feasible_point_is():
    result = run_search(_reducer(), _evaluate)
    best = result.points[result.best]
    assert best.objective == pytest.approx(_PUBLISHED_BEST, rel=5e-4)
    assert best.objective >= _PUBLISHED_BEST - 0.01  # never better than the published best
    assert best.values["x3"] == 17.0 and float(best.values["x3"]).is_integer()
    feasible = [p for p in result.points if p.feasible]
    assert len(feasible) > 100
    for point in feasible:
        x = [point.values[n] for n in _NAMES]
        assert max(_constraints(*x)) <= 1e-12, point.index
        assert all(low <= v <= high for v, (low, high) in zip(x, _BOUNDS, strict=True))
    assert len(result.history) == 4000 and result.exhausted


def test_a_search_reruns_identically_on_one_worker_or_four():
    one = run_search(_reducer(evaluations=400), _evaluate)
    four = run_search(_reducer(evaluations=400), _evaluate, workers=4)
    assert one.points == four.points and one.best == four.best
    other_seed = run_search(_reducer(evaluations=400, seed=8), _evaluate)
    assert other_seed.points != one.points


def test_the_result_is_never_called_optimal_and_a_better_neighbor_is_named():
    result = run_search(_reducer(evaluations=800), _evaluate)
    assert result.best is not None
    text = str(result) + result.label
    assert "optimal" not in text.lower() and BEST_FOUND in result.label
    if result.better_neighbor is not None:
        assert not result.confirmed and "not locally confirmed" in result.label
        assert "a feasible neighbor is better" in str(result)
    assert all(result.points[i].origin == "neighbor" for i in result.neighbors)


def test_a_start_is_evaluated_first_and_a_local_refinement_improves_on_it():
    start = {"x1": 3.6, "x2": 0.8, "x3": 20.0, "x4": 8.3, "x5": 8.3, "x6": 3.9, "x7": 5.5}
    continuous = tuple(v for v in _reducer().variables if v.name != "x3")
    fixed = {"x3": 17.0}

    def evaluate(design):
        return _evaluate({**design, **fixed})

    study = SearchStudy(name="refine", variables=continuous, objective="weight",
                        strategy=SearchStrategy.LOCAL, evaluations=600,
                        start={k: v for k, v in start.items() if k != "x3"})  # fmt: skip
    result = run_search(study, evaluate)
    assert result.points[0].origin == "start"
    assert result.points[result.best].objective < result.points[0].objective


def test_a_choice_needs_its_source_and_takes_only_its_values():
    with pytest.raises(ValueError, match="name no source"):
        SearchVariable(name="thickness", kind=VariableKind.CHOICE, choices=(6.0, 7.3, 8.0))
    plate = SearchVariable(name="thickness", kind=VariableKind.CHOICE, choices=(6.0, 8.0, 10.0),
                           source="mill stock list MS-2, rev 4")  # fmt: skip
    study = SearchStudy(name="plate", variables=(plate,), objective="mass", evaluations=20,
                        population=4)  # fmt: skip

    def evaluate(design):
        t = design["thickness"]
        card = Scorecard(entries=(ScorecardEntry.from_safety_factor(
            "bending", computed=t / 7.0, required=1.0),))  # fmt: skip
        return StudyEvaluation(objectives={"mass": t}, scorecard=card)

    result = run_search(study, evaluate)
    assert {p.values["thickness"] for p in result.points} <= {6.0, 8.0, 10.0}
    assert result.points[result.best].values["thickness"] == 8.0 and result.confirmed


@pytest.mark.parametrize(("kwargs", "said"), [
    ({"strategy": SearchStrategy.LOCAL}, "give start"),
    ({"start": {"x1": 3.0}}, "every variable"),
    ({"strategy": SearchStrategy.SWEEP}, "give no step"),
])  # fmt: skip
def test_an_incoherent_study_is_refused(kwargs, said):
    with pytest.raises(ValueError, match=said):
        _reducer(**kwargs)


def test_no_feasible_design_is_said_plainly():
    def never(design):
        card = Scorecard(entries=(ScorecardEntry.from_safety_factor("g", computed=0.5,
                                                                    required=1.0),))  # fmt: skip
        return StudyEvaluation(objectives={"weight": 1.0}, scorecard=card)

    result = run_search(_reducer(evaluations=40), never)
    assert result.best is None and result.label == "no feasible design found in 40 evaluations"
    assert result.neighbors == ()


def test_an_evaluator_that_omits_the_objective_or_returns_nan_is_refused():
    def nan(design):
        return StudyEvaluation(objectives={"weight": float("nan")},
                               scorecard=Scorecard(entries=()))  # fmt: skip

    with pytest.raises(RefusalError, match="finite number"):
        run_search(_reducer(evaluations=10), nan)

    def silent(design):
        return StudyEvaluation(objectives={}, scorecard=Scorecard(entries=()))

    with pytest.raises(RefusalError, match="no value for the objective"):
        run_search(_reducer(evaluations=10), silent)


def test_violation_measures_how_far_a_card_is_from_passing():
    passing = Scorecard(entries=(ScorecardEntry.from_safety_factor("a", computed=2, required=1),))
    short = Scorecard(entries=(ScorecardEntry.from_safety_factor("a", computed=0.5, required=1),
                               ScorecardEntry(name="b", status=CheckStatus.NOT_EVALUATED,
                                              detail="did not run")))  # fmt: skip
    assert violation(passing) == 0 and violation(short) == pytest.approx(1.5)


def test_the_seeded_stream_is_pinned_so_a_recorded_search_replays_on_any_interpreter():
    """The search draws from its own SplitMix64 stream rather than `random`, whose sampling
    algorithms change between Python releases. Pinned here: a change to the stream moves
    every recorded search, and must be a deliberate one."""
    from anvilate.search import _Stream

    stream = _Stream(7)
    assert [stream._next() for _ in range(3)] == [
        7191089600892374487,
        309689372594955804,
        16616101746815609346,
    ]
    picks = _Stream(7).distinct(range(10), 3)
    assert len(set(picks)) == 3 and all(0 <= p < 10 for p in picks)


# The pressure vessel, the same paper's problem E02 (after Sandgren): shell and head plate
# thicknesses are integer multiples of 0.0625 in from 1x to 99x, a sourced choice, and
# 10 <= x3, x4 <= 200. Best known x* = (0.8125, 0.4375, 42.098446, 176.636596), cost
# 6,059.714335.
_VESSEL_BEST = 6059.714335
_PLATE = tuple(k * 0.0625 for k in range(1, 100))
_PLATE_SOURCE = "Cagnina et al., Informatica 32 (2008), E02: integer multiples of 0.0625 in"


def _vessel_cost(x1, x2, x3, x4):
    return 0.6224 * x1 * x3 * x4 + 1.7781 * x2 * x3**2 + 3.1661 * x1**2 * x4 + 19.84 * x1**2 * x3


def _vessel(design):
    """g1..g4 of E02 as safety factors: each requirement over what it is held against."""
    x1, x2, x3, x4 = (design[n] for n in ("x1", "x2", "x3", "x4"))
    factors = {
        "shell thickness": x1 / (0.0193 * x3),
        "head thickness": x2 / (0.00954 * x3),
        "volume": (pi * x3**2 * x4 + 4 / 3 * pi * x3**3) / 1_296_000,
        "length": 240 / x4,
    }
    card = Scorecard(entries=tuple(ScorecardEntry.from_safety_factor(name, computed=f,
                                                                     required=1.0)
                                   for name, f in factors.items()))  # fmt: skip
    return StudyEvaluation(objectives={"cost": _vessel_cost(x1, x2, x3, x4)}, scorecard=card)


def test_the_pressure_vessel_takes_only_stocked_plate_and_lands_on_the_published_best():
    """The second mixed-variable benchmark: two choices from a sourced list, two continuous."""
    published = _vessel_cost(0.8125, 0.4375, 42.098446, 176.636596)
    assert published == pytest.approx(_VESSEL_BEST, abs=1e-3)
    plate = {"kind": VariableKind.CHOICE, "choices": _PLATE, "source": _PLATE_SOURCE}
    study = SearchStudy(
        name="pressure vessel", objective="cost", seed=7, evaluations=3000, population=30,
        variables=(SearchVariable(name="x1", **plate), SearchVariable(name="x2", **plate),
                   SearchVariable(name="x3", low=10, high=200),
                   SearchVariable(name="x4", low=10, high=200)),
    )  # fmt: skip
    result = run_search(study, _vessel)
    best = result.points[result.best]
    assert best.objective == pytest.approx(_VESSEL_BEST, rel=1e-4)
    assert (best.values["x1"], best.values["x2"]) == (0.8125, 0.4375)
    assert all(p.values["x1"] in _PLATE and p.values["x2"] in _PLATE for p in result.points)


def test_a_result_is_a_proposed_edit_and_applying_it_records_the_study():
    """Design optimization 1.6: the base document does not change until the diff is
    applied, and the applied edit says which study, seed and record chose the values."""
    from pathlib import Path

    from anvilate.search import apply_search_diff, search_diff
    from anvilate.spec import load_spec_yaml, parse_spec

    base = load_spec_yaml((Path(__file__).parents[1] / "examples" / "padeye.spec.yaml")
                          .read_text()).model_dump(mode="json")  # fmt: skip
    path = "element_params.thickness"
    thickness = SearchVariable(name=path, kind=VariableKind.CHOICE,
                               choices=(16.0, 20.0, 25.0, 30.0),
                               source="mill plate list MP-1, rev 2")  # fmt: skip
    study = SearchStudy(name="lighter lug", variables=(thickness,), objective="thickness",
                        evaluations=12, population=4)  # fmt: skip

    def evaluate(design):
        t = design[path]
        card = Scorecard(entries=(ScorecardEntry.from_safety_factor(
            "bearing", computed=t / 22.0, required=1.0),))  # fmt: skip
        return StudyEvaluation(objectives={"thickness": t}, scorecard=card)

    result = run_search(study, evaluate)
    diff = search_diff(result, {path: base["element_params"]["thickness"]["magnitude"]})
    assert diff.changes == ((path, 20.0, 25.0),)  # the lightest stocked plate that passes
    lighter = diff
    edited = apply_search_diff(base, lighter)
    assert base["element_params"]["thickness"] == {"magnitude": 20.0, "unit": "mm"}  # unchanged
    assert edited["element_params"]["thickness"] == {"magnitude": 25.0, "unit": "mm"}
    (record,) = edited["study_derived"]
    assert record == {"study": "lighter lug", "seed": 0, "record_sha256": diff.record_sha256,
                      "changed": [path]}  # fmt: skip
    assert parse_spec(edited).study_derived[0].changed == (path,)
    assert "proposes element_params.thickness: 20 -> 25" in str(lighter)
    with pytest.raises(RefusalError, match="holds no value at element_params.flange"):
        apply_search_diff(base, lighter.model_copy(
            update={"changes": (("element_params.flange", 1.0, 2.0),)}))  # fmt: skip


def test_a_search_with_no_feasible_design_proposes_no_edit():
    from anvilate.search import search_diff

    def never(design):
        card = Scorecard(entries=(ScorecardEntry.from_safety_factor("g", computed=0.5,
                                                                    required=1.0),))  # fmt: skip
        return StudyEvaluation(objectives={"weight": 1.0}, scorecard=card)

    with pytest.raises(RefusalError, match="proposes no edit"):
        search_diff(run_search(_reducer(evaluations=20), never), {})


def test_a_choice_bound_to_a_bundled_table_takes_only_its_values_and_cites_the_row():
    """Design optimization 1.2: a shaft seat searched over the bundled ISO 15 bores; every
    candidate is a tabulated bore, and the result names the bearings that have it."""
    from anvilate.search import table_choice

    bore = table_choice("bore", table="bearings", field="bore")
    assert "ISO 15" in bore.source and "bearings.yaml" in bore.source
    study = SearchStudy(name="shaft seat", variables=(bore,), objective="bore",
                        evaluations=80, population=8)  # fmt: skip

    def evaluate(design):
        d = design["bore"]
        card = Scorecard(entries=(ScorecardEntry.from_safety_factor(
            "shaft torsion", computed=(d / 22.0) ** 3, required=1.0),))  # fmt: skip
        return StudyEvaluation(objectives={"bore": d}, scorecard=card)

    result = run_search(study, evaluate)
    assert {p.values["bore"] for p in result.points} <= set(bore.choices)
    assert result.confirmed  # 20 mm fails, so 25 mm has no better neighbor
    (cited,) = result.cited(result.best)
    assert cited.startswith("bore = 25: ") and "6205" in cited and "ISO 15" in cited
    assert cited in str(result)


@pytest.mark.parametrize(("table", "field", "said"), [
    ("preferred_modules", "module", "no bundled table"),
    ("bearings", "dynamic_load_rating", "no numeric field"),
])  # fmt: skip
def test_a_table_or_field_that_does_not_exist_is_refused(table, field, said):
    from anvilate.search import table_choice

    with pytest.raises(RefusalError, match=said):
        table_choice("x", table=table, field=field)


def test_rows_must_name_one_row_per_choice():
    with pytest.raises(ValueError, match="one per choice"):
        SearchVariable(name="x", kind=VariableKind.CHOICE, choices=(1.0, 2.0), source="t",
                       rows=("a",))  # fmt: skip


def test_run_study_searches_a_screened_spec_and_returns_a_bounded_summary(monkeypatch, tmp_path):
    """Design optimization 2.3 over MCP: the subject's spec is searched by the checks
    run_validation runs; the reply is a summary, and the record is a file."""
    from pathlib import Path

    from anvilate.mcp import _InvalidArguments, _run_study, _run_validation
    from anvilate.search import StudySummary
    from anvilate.spec import load_spec_yaml

    monkeypatch.setenv("ANVILATE_OUT", str(tmp_path))
    spec = load_spec_yaml((Path(__file__).parents[1] / "examples" / "padeye.spec.yaml")
                          .read_text())  # fmt: skip
    handle = _run_validation({"spec": spec.model_dump(mode="json")})["subject"]
    study = {"name": "lighter lug", "objective": "element_params.thickness", "seed": 7,
             "evaluations": 40, "population": 8,
             "variables": [{"name": "element_params.thickness", "low": 8, "high": 30}]}  # fmt: skip
    result = _run_study({"subject": handle, "study": study})
    summary = StudySummary.model_validate(result["study"])
    assert summary.best is not None and summary.evaluations == 40
    (change,) = summary.changes
    assert change.path == "element_params.thickness" and change.found < change.base == 20.0
    assert Path(result["file"]["path"]).name == "lighter-lug.study-record.json"
    with pytest.raises(_InvalidArguments, match="over the 2000"):
        _run_study({"subject": handle, "study": {**study, "evaluations": 5000}})
    with pytest.raises(_InvalidArguments, match="leave `spec` out"):
        _run_study({"subject": handle, "study": {**study, "spec": "x.yaml"}})


def _unity(value: float) -> Scorecard:
    """One blocking check whose factor is ``value``: feasible at 1.0 and above."""
    return Scorecard(entries=(ScorecardEntry.from_safety_factor(
        "bending", computed=value, required=1.0),))  # fmt: skip


def _plate(design):
    """A plate that passes once thickness x count carries 30."""
    t, n = design["thickness"], design["count"]
    return StudyEvaluation(objectives={"thickness": t}, scorecard=_unity(t * n / 30))


def _sweep(**overrides) -> SearchStudy:
    return SearchStudy(**{
        "name": "plate sweep", "objective": "thickness", "strategy": SearchStrategy.SWEEP,
        "evaluations": 200, "variables": (
            SearchVariable(name="thickness", low=8, high=14, step=2),
            SearchVariable(name="count", kind=VariableKind.INTEGER, low=2, high=4)),
        **overrides})  # fmt: skip


def test_a_sweep_visits_every_declared_point_once_in_declared_order():
    """The grid is the product of the declared steps, first variable slowest.

    A sweep is the one strategy whose points are a function of the study alone -- no seed,
    no draw -- so they can be written down. That is the whole claim of the strategy, and
    the order matters as much as the set: a record read against this list is a record a
    reader can check by hand.
    """
    result = run_search(_sweep(), _plate)
    swept = [(p.values["thickness"], p.values["count"]) for p in result.points
             if p.origin == "grid"]  # fmt: skip
    assert swept == [(t, n) for t in (8.0, 10.0, 12.0, 14.0) for n in (2.0, 3.0, 4.0)]
    assert [p.values for p in run_search(_sweep(), _plate).points] == [
        p.values for p in result.points
    ]


def test_a_sweep_that_covers_its_grid_says_so_on_both_surfaces():
    """``exhaustive`` in the payload, and the same claim in the label a reader sees.

    The label is prose and a structured reader branches on a field, so a sweep that could
    only say it in one of the two would be a claim half its consumers cannot act on.
    """
    result = run_search(_sweep(), _plate)
    assert result.exhaustive and not result.exhausted
    assert "the whole declared grid was evaluated" in result.label
    assert summarize(result, None).exhaustive is True


def test_a_sweep_cut_short_by_its_budget_claims_no_grid():
    """Twelve points declared and four evaluated is a search, and says only that.

    This used to assert the label never says "grid" at all, which was the same thing while
    the label's one grid sentence WAS the exhaustiveness claim. It is not any more: a sweep
    the budget cuts short says so in terms of the grid it did not reach. So the assertion
    is on the claim itself, which is the thing that must not be made.
    """
    result = run_search(_sweep(evaluations=4), _plate)
    assert len(result.history) == 4
    assert result.exhausted and not result.exhaustive
    assert "the whole declared grid was evaluated" not in result.label
    assert "before the end of the grid" in result.label
    assert summarize(result, None).exhaustive is False


def test_a_sweep_stays_inside_the_box_when_the_step_does_not_divide_it():
    """8 to 15 by 2 is 8, 10, 12, 14: the last whole step below the bound, never past it.

    A sweep that rounded the last point up to 16 would evaluate a design the study's own
    bounds refuse, and the result would propose it.
    """
    study = _sweep(variables=(SearchVariable(name="thickness", low=8, high=15, step=2),
                              SearchVariable(name="count", kind=VariableKind.INTEGER,
                                             low=3, high=3 + 1)))  # fmt: skip
    swept = sorted({p.values["thickness"] for p in run_search(study, _plate).points
                    if p.origin == "grid"})  # fmt: skip
    assert swept == [8.0, 10.0, 12.0, 14.0]


def test_a_study_document_can_ask_for_a_sweep():
    """The strategy is a word in the document, so a sweep needs no second document shape."""
    study, base = study_from_document(
        {"anvilate_study": 1, "name": "doc sweep", "objective": "element_params.thickness",
         "strategy": "sweep", "evaluations": 20,
         "variables": [{"name": "element_params.thickness", "low": 8, "high": 20, "step": 4}]},
        spec_document={"element_params": {"thickness": {"magnitude": 12, "unit": "mm"}}},
    )  # fmt: skip
    assert study.strategy is SearchStrategy.SWEEP and base == {"element_params.thickness": 12.0}


@pytest.mark.parametrize(("declared", "said"), [
    ({"low": 8, "high": 30, "steps": 5}, "not how many there are"),
    ({"low": 8, "high": 30, "stp": 2}, "did you mean step?"),
    ({"low": 8, "hgh": 30, "step": 2}, "did you mean high?"),
    ({"low": 8, "high": 30, "zzz": 1}, "a variable takes choices, high, kind"),
    ({"table": "bearings", "fild": "bore"}, "did you mean field?"),
])  # fmt: skip
def test_a_key_a_variable_does_not_take_is_refused_in_the_librarys_own_words(declared, said):
    """The table branch said this and the plain branch left it to pydantic.

    A mistyped key was answered with "Extra inputs are not permitted", which names neither
    the keys a variable takes nor the one the reader probably meant. The Design Spec's own
    front door has translated that message for a long time; the study document had not.

    `steps` is the one worth a sentence rather than a spelling: `anvilate.explore` has a
    `steps` that counts the values a grid takes, and a search variable's `step` is the size
    of one. Both are documented on the same page.
    """
    document = {"anvilate_study": 1, "name": "s", "objective": "element_params.thickness",
                "strategy": "sweep", "evaluations": 20,
                "variables": [{"name": "element_params.thickness", **declared}]}  # fmt: skip
    with pytest.raises(RefusalError, match=re.escape(said)):
        study_from_document(
            document,
            spec_document={"element_params": {"thickness": {"magnitude": 12, "unit": "mm"}}},
        )


@pytest.mark.parametrize(("key", "said"), [
    ("evaluation", "did you mean evaluations?"),
    ("variable", "did you mean variables?"),
    ("qqq", "this reader does not know"),
])  # fmt: skip
def test_a_key_the_study_document_does_not_hold_names_the_one_meant(key, said):
    """The top-level refusal listed the keys it did not know and not the one next to it."""
    document = {"anvilate_study": 1, "name": "s", "objective": "element_params.thickness",
                "strategy": "sweep", "evaluations": 20, key: 1,
                "variables": [{"name": "element_params.thickness", "low": 8, "high": 30,
                               "step": 2}]}  # fmt: skip
    with pytest.raises(RefusalError, match=re.escape(said)):
        study_from_document(
            document,
            spec_document={"element_params": {"thickness": {"magnitude": 12, "unit": "mm"}}},
        )


class _Ticking:
    """A clock that advances a fixed step every time it is read.

    A wall-clock budget asserted against the real clock is a test of the machine: it would
    pass or fail on how fast this computer evaluates a design, and it could never say WHERE
    the search stopped. Driven by this, the stopping point is exact.
    """

    def __init__(self, step: float) -> None:
        self.step, self.now, self.reads = step, 0.0, 0

    def __call__(self) -> float:
        value, self.now, self.reads = self.now, self.now + self.step, self.reads + 1
        return value


def _refusing_clock() -> float:
    raise AssertionError("a study with no wall-clock budget must not read the clock")


def test_a_wall_clock_budget_stops_the_search_short_and_the_label_says_which_budget_did():
    """The point of the budget: fewer evaluations than asked, and the result says so."""
    study = _reducer(seconds=5.0)
    clock = _Ticking(1.0)
    result = run_search(study, _evaluate, clock=clock)
    assert result.timed_out is True
    assert result.exhausted is False
    # Four generations: the deadline is read once at 0.0 for 5.0, and the fifth reading is
    # 5.0 itself. 30 seeded + four populations of 30.
    assert len(result.history) == 150, len(result.history)
    assert len(result.history) < study.evaluations
    assert "stopped by its wall-clock budget" in result.label
    assert "evaluation budget" not in result.label
    # 150 evaluations of this problem find nothing feasible, and the result says BOTH
    # things: a budget too small to look is not evidence about the design space.
    assert result.best is None
    assert result.label.startswith("no feasible design found in 150 evaluations, stopped by")


def test_a_study_with_no_wall_clock_budget_never_reads_the_clock():
    """Not an optimization: a clock read is a behavior change for every existing study."""
    result = run_search(_reducer(evaluations=200), _evaluate, clock=_refusing_clock)
    assert result.timed_out is False
    assert result.exhausted is True
    assert len(result.history) == 200


def test_the_neighborhood_check_runs_after_the_clock_has_run_out():
    """The budget bounds the search. The check is what makes the answer a labeled answer,
    and skipping it would report "not locally confirmed" -- a claim about the DESIGN -- for
    what is only a clock."""
    # Seeded with the published best, so there IS a feasible design to check.
    timed = run_search(_reducer(seconds=5.0), _evaluate, starts=[_BEST_DESIGN],
                       clock=_Ticking(1.0))  # fmt: skip
    assert timed.timed_out is True
    assert timed.best is not None
    # One neighbor per variable, or two where both sides are inside the declared box: a
    # design outside the study's own bounds is not one it asked about.
    variables = len(timed.study.variables)
    assert variables <= len(timed.neighbors) <= 2 * variables
    assert timed.neighbors == tuple(range(len(timed.history), len(timed.points)))
    assert timed.confirmed is (timed.better_neighbor is None)
    # Those evaluations are not in the history, so the budget did not pay for them.
    assert len(timed.points) == len(timed.history) + len(timed.neighbors)


def test_a_timed_sweep_stops_part_way_through_its_grid_and_does_not_claim_the_grid():
    """`exhaustive` is a claim about covering the declared grid, and a clock that stops a
    sweep must not be able to leave that claim standing."""
    variables = (
        SearchVariable(name="x1", low=2.6, high=3.6, step=0.05),
        SearchVariable(name="x2", low=0.7, high=0.8, step=0.005),
    )
    base = _BEST_DESIGN
    study = SearchStudy(name="grid", variables=variables, objective="weight",
                        strategy=SearchStrategy.SWEEP, evaluations=1000, seconds=5.0)  # fmt: skip
    result = run_search(study, lambda d: _evaluate({**base, **d}), clock=_Ticking(1.0))
    assert result.timed_out is True
    assert result.exhaustive is False
    assert len(result.history) == 4 * 64, len(result.history)
    assert "stopped by its wall-clock budget" in result.label
    assert "the whole declared grid" not in result.label


def test_the_evaluation_budget_is_rendered_only_where_the_search_had_more_to_do():
    """An evolutionary search spending its whole budget is that search working as asked.
    A sweep cut off mid-grid and a refinement still taking steps are not."""
    evolutionary = run_search(_reducer(evaluations=200), _evaluate)
    assert evolutionary.exhausted is True
    assert "stopped by" not in evolutionary.label

    variables = (SearchVariable(name="x1", low=2.6, high=3.6, step=0.001),)
    base = _BEST_DESIGN
    sweep = run_search(
        SearchStudy(name="grid", variables=variables, objective="weight",
                    strategy=SearchStrategy.SWEEP, evaluations=100),
        lambda d: _evaluate({**base, **d}),
    )  # fmt: skip
    assert sweep.exhaustive is False
    assert "stopped by its evaluation budget before the end of the grid" in sweep.label

    refinement = run_search(
        SearchStudy(name="refine", variables=variables, objective="weight",
                    strategy=SearchStrategy.LOCAL, evaluations=10, start={"x1": 3.0}),
        lambda d: _evaluate({**base, **d}),
    )  # fmt: skip
    assert refinement.exhausted is True
    assert "stopped by its evaluation budget while still refining" in refinement.label


def test_a_timed_local_refinement_stops_on_the_clock_rather_than_on_its_step_floor():
    variables = (SearchVariable(name="x1", low=2.6, high=3.6),)
    base = _BEST_DESIGN
    study = SearchStudy(name="refine", variables=variables, objective="weight",
                        strategy=SearchStrategy.LOCAL, evaluations=400, start={"x1": 3.0},
                        seconds=3.0)  # fmt: skip
    result = run_search(study, lambda d: _evaluate({**base, **d}), clock=_Ticking(1.0))
    assert result.timed_out is True
    assert len(result.history) < 400
    assert "stopped by its wall-clock budget" in result.label


@pytest.mark.parametrize(
    ("seconds", "said"),
    [
        (0.0, "greater than 0"),
        (-1.0, "greater than 0"),
        (86_400.1, "less than or equal to 86400"),
        (1e9, "less than or equal to 86400"),
    ],
)
def test_a_wall_clock_budget_outside_its_bounds_is_refused(seconds, said):
    """Each bound named, so the test can tell which end refused: a study bounded at a day
    and one bounded at an hour both refuse 1e9, and only the message says which."""
    with pytest.raises(ValueError, match=said):
        _reducer(seconds=seconds)
    # And the open end is open: the smallest positive budget is a budget.
    assert _reducer(seconds=1e-6).seconds == 1e-6
    assert _reducer(seconds=86_400.0).seconds == 86_400.0


def test_the_summary_carries_both_budget_flags_beside_the_sentence():
    """A caller that raises a budget and runs again branches on a field, not on prose."""
    timed = summarize(run_search(_reducer(seconds=5.0), _evaluate, clock=_Ticking(1.0)), None)
    assert (timed.timed_out, timed.exhausted) == (True, False)
    assert "wall-clock" in timed.label

    spent = summarize(run_search(_reducer(evaluations=200), _evaluate), None)
    assert (spent.timed_out, spent.exhausted) == (False, True)


def test_a_budget_the_clock_never_reaches_leaves_the_search_exactly_as_it_was():
    """The field is inert until it bites: same points, same history, same verdict."""
    without = run_search(_reducer(evaluations=200), _evaluate)
    within = run_search(_reducer(evaluations=200, seconds=86_400.0), _evaluate,
                        clock=_Ticking(1.0))  # fmt: skip
    assert within.timed_out is False
    assert [p.values for p in within.points] == [p.values for p in without.points]
    assert within.history == without.history
    assert within.label == without.label


def test_a_study_document_may_declare_the_wall_clock_budget_and_a_typo_is_refused():
    """The field has to be reachable from the surface agents and the CLI use, or it is a
    parameter only a Python caller has. The reader forwards a fixed list of keys, so one it
    does not forward is not "ignored": it never arrives."""
    spec = {"anvilate_spec": "1.0.0", "element_params": {"thickness": 6.0, "width": 40.0}}
    document = {
        "name": "plate", "objective": "element_params.thickness", "evaluations": 8,
        "seconds": 30.0,
        "variables": [{"name": "element_params.thickness", "low": 4.0, "high": 8.0}],
    }  # fmt: skip
    study, base = study_from_document(document, spec_document=spec)
    assert study.seconds == 30.0
    assert base == {"element_params.thickness": 6.0}

    with pytest.raises(RefusalError, match="second"):
        study_from_document({**document, "second": 30.0}, spec_document=spec)

    # The wrong shape is refused in the reader's words too. Each of these escaped as a
    # TypeError, which the command line reports as an internal error, except the quoted
    # choices: those were read a character at a time, as the sizes 1, 2 and 3.
    name = "element_params.thickness"
    (bounds,) = document["variables"]
    for wrong, said in (
        ({"variables": 5}, "variables is a list, one entry per variable; got 5"),
        ({"variables": bounds}, "variables is a list, one entry per variable"),
        ({"variables": [{"name": name, "choices": 5, "source": "x"}]}, "a list of values; got 5"),
        ({"variables": [{"name": name, "choices": "123", "source": "x"}]}, "got '123'"),
        ({"variables": [{"name": name, "table": ["bearings"], "field": "bore"}]},
         "no bundled table is named ['bearings']"),
        ({"variables": [{**bounds, 3: 4, "zz": 1}]}, "got ['3', 'zz']"),
        ({3: 4, "zz": 1}, "has keys ['3', 'zz']"),
    ):  # fmt: skip
        with pytest.raises(RefusalError, match=re.escape(said)):
            study_from_document({**document, **wrong}, spec_document=spec)


def test_progress_is_reported_once_per_batch_and_counts_only_what_the_budget_counts():
    """What a caller needs to print a line: how far through the budget, and the best yet.

    `points` is larger than `evaluations` by the end, because the neighborhood check is
    work the caller waits through and is not budgeted — so its batch reports with
    `counted` False rather than silently, which would read as a search that hung.
    """
    steps = []
    result = run_search(
        _reducer(evaluations=200), _evaluate, starts=[_BEST_DESIGN], progress=steps.append
    )
    assert len(steps) >= 3, [step.evaluations for step in steps]
    assert all(step.budget == 200 for step in steps)
    # Monotone in both counters, and the evaluation count never passes the budget.
    assert [step.evaluations for step in steps] == sorted(step.evaluations for step in steps)
    assert [step.points for step in steps] == sorted(step.points for step in steps)
    assert steps[-1].evaluations <= 200
    counted = [step for step in steps if step.counted]
    assert counted[-1].evaluations == len(result.history)
    # The last batch is the neighborhood check, which the budget does not count.
    assert steps[-1].counted is False
    assert steps[-1].points == len(result.points) > steps[-1].evaluations
    # The best objective only improves, and it is the result's own by the end.
    bests = [step.best for step in steps if step.best is not None]
    assert bests == sorted(bests, reverse=True) or len(set(bests)) == 1
    assert steps[-1].best == pytest.approx(result.points[result.best].objective)


def test_a_search_with_no_progress_callback_asks_nothing_of_the_caller():
    """The hook is optional, and a study that passes none must not pay for it."""
    result = run_search(_reducer(evaluations=60), _evaluate)
    assert result.interrupted is False
    assert "stopped because the caller asked it to" not in result.label


def test_the_callers_stop_ends_the_search_between_batches_and_the_label_says_who_stopped_it():
    """A third reason beside the two budgets, and the one a person causes.

    The seeds and the first batch always run, on the same rule the clock follows: a search
    that returned before evaluating anything would report "no feasible design found", a
    claim about the design space, for what is only a caller changing its mind.
    """
    asked = {"stop": False}
    seen = []

    def stop() -> bool:
        seen.append(len(seen))
        return asked["stop"]

    def evaluate(design):
        result = _evaluate(design)
        if len(seen) >= 2:
            asked["stop"] = True
        return result

    result = run_search(_reducer(evaluations=4000), evaluate, stop=stop)
    assert result.interrupted is True
    assert result.timed_out is False, "a caller's stop is not a wall-clock budget"
    assert result.exhausted is False
    assert 0 < len(result.history) < 4000
    assert "stopped because the caller asked it to" in result.label
    assert "wall-clock" not in result.label and "evaluation budget" not in result.label


def test_a_stop_that_never_says_yes_leaves_the_search_exactly_as_it_was():
    """The hook is read, and reading it changes nothing: the same record either way."""
    reads = []
    with_hook = run_search(
        _reducer(evaluations=200), _evaluate, stop=lambda: bool(reads.append(1)) or False
    )
    without = run_search(_reducer(evaluations=200), _evaluate)
    assert reads, "the stop predicate was never read"
    assert with_hook.interrupted is False
    assert [point.values for point in with_hook.points] == [
        point.values for point in without.points
    ]
    assert with_hook.label == without.label


def _plate_study(**overrides) -> SearchStudy:
    """A study whose seed design is feasible, so a search stopped at once still has a best.

    The speed reducer's published design is NOT one: its constraints are active to the
    source's printed precision, and snapping it to the grid puts it the wrong side of them.
    An interrupt test needs a feasible point in hand before the first batch, which is what
    `start` is for.
    """
    plate = SearchVariable(
        name="thickness", kind=VariableKind.CHOICE, choices=(6.0, 8.0, 10.0),
        source="mill stock list MS-2, rev 4",
    )  # fmt: skip
    return SearchStudy(**{"name": "plate", "variables": (plate,), "objective": "mass",
                          "evaluations": 20, "population": 4,
                          "start": {"thickness": 8.0}, **overrides})  # fmt: skip


def _plate_evaluate(design):
    t = design["thickness"]
    card = Scorecard(entries=(ScorecardEntry.from_safety_factor(
        "bending", computed=t / 7.0, required=1.0),))  # fmt: skip
    return StudyEvaluation(objectives={"mass": t}, scorecard=card)


def test_a_stopped_search_still_checks_the_neighbors_of_the_best_it_found():
    """The check is not budgeted and not skipped: "not locally confirmed" is a claim about
    the design, not about why the search stopped."""
    result = run_search(_plate_study(), _plate_evaluate, stop=lambda: True)
    assert result.interrupted is True
    assert result.best is not None, "the seeded design was not evaluated before the stop"
    assert result.neighbors, "an interrupted search reported no neighborhood check"
    assert result.confirmed or result.better_neighbor is not None
    # And the stop did its work: the seed and the first batch -- here the initial
    # population of four, filled before the loop reads the stop -- out of a budget of 20.
    assert len(result.history) == 4
    assert len(result.history) < result.study.evaluations


def test_the_summary_carries_the_interrupt_beside_the_two_budgets():
    result = run_search(_plate_study(), _plate_evaluate, stop=lambda: True)
    summary = summarize(result, None)
    assert summary.interrupted is True
    assert summary.timed_out is False
    assert summary.exhausted is False
    assert "stopped because the caller asked it to" in summary.label


def _solving(runs: int):
    """`_plate_evaluate`, reporting ``runs`` external solves per design."""

    def evaluate(design):
        return _plate_evaluate(design).model_copy(update={"solver_runs": runs})

    return evaluate


def test_a_solver_run_budget_stops_the_search_between_batches():
    """add-design-optimization 1.1: a budget in solver runs, for a study with FEA in the
    loop. The evaluator says how many solves each design cost; the search reads the total
    between batches, as it reads the clock, so the seed and the initial population of four
    run whole (12 solves) and pass a budget of 10 by the batch's size, and the loop never
    starts. The neighborhood check still runs and is not counted."""
    result = run_search(_plate_study(solver_runs=10), _solving(3))
    assert result.out_of_solver_runs is True
    assert (result.exhausted, result.timed_out, result.interrupted) == (False, False, False)
    assert len(result.history) == 4
    counted = [p for p in result.points if p.origin != "neighbor"]
    assert sum(p.solver_runs for p in counted) == 12
    assert result.neighbors, "the neighborhood check was skipped"
    assert "stopped by its solver-run budget" in result.label
    summary = summarize(result, None)
    assert summary.out_of_solver_runs is True and summary.label == result.label


def test_a_study_without_a_solver_budget_and_a_solver_free_point_keep_their_record():
    """No budget, no change: the search spends its evaluations, and a point whose
    evaluation ran no solver writes no `solver_runs` into the record, so a record made
    before the field existed digests the same."""
    spent = run_search(_plate_study(), _solving(3))
    assert (spent.out_of_solver_runs, spent.exhausted) == (False, True)
    plain = run_search(_plate_study(), _plate_evaluate)
    assert all("solver_runs" not in p.model_dump() for p in plain.points)
    assert spent.points[0].model_dump()["solver_runs"] == 3
    with pytest.raises(ValueError, match=r"solver_runs\n  Input should be greater than or equal"):
        _plate_study(solver_runs=0)


def test_tiers_sum_their_solves_and_a_study_document_declares_the_budget():
    from anvilate.explore import tiered_evaluator

    both = tiered_evaluator([("hand", _solving(0)), ("fea", _solving(3))])
    assert both({"thickness": 8.0}).solver_runs == 3
    refuted = tiered_evaluator([("hand", _solving(0)), ("fea", _solving(3))])
    assert refuted({"thickness": 6.0}).solver_runs == 0, "a refuted design ran the solver"
    study, _base = study_from_document(
        {"name": "t", "objective": "element_params.thickness", "evaluations": 20,
         "solver_runs": 40,
         "variables": [{"name": "element_params.thickness", "low": 10, "high": 30}]},
        spec_document={"element_params": {"thickness": {"magnitude": 20, "unit": "mm"}}},
    )  # fmt: skip
    assert study.solver_runs == 40


def test_a_search_that_finished_is_not_blamed_on_a_spent_solver_budget():
    """The seed and the three-design grid spend exactly 4 solves against a budget of 4, and
    the sweep covered its grid: it finished, so the budget did not stop it, and the label
    must not say both. Neither budget field reaches a record that declares no budget, so a
    study run before the fields existed digests the same."""
    from anvilate.search import SearchStrategy

    swept = run_search(_plate_study(strategy=SearchStrategy.SWEEP, solver_runs=4), _solving(1))
    assert swept.exhaustive is True
    assert (swept.out_of_solver_runs, swept.timed_out) == (False, False)
    assert "solver-run budget" not in swept.label
    cut = run_search(_plate_study(strategy=SearchStrategy.SWEEP, solver_runs=2, start=None,
                                  evaluations=20), _solving(1))  # fmt: skip
    assert cut.out_of_solver_runs is (not cut.exhaustive)
    plain = run_search(_plate_study(), _plate_evaluate).model_dump(mode="json")
    assert "out_of_solver_runs" not in plain and "solver_runs" not in plain["study"]
