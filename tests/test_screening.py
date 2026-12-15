"""Screening a Design Spec on its own terms, and the tier it has to name rather than run.

The load-bearing property here is not that the passing checks pass. It is that a tier the
spec *demanded* always produces an entry — including when the document carries nothing to
run it against — because a demanded tier that quietly produced no entries would leave
`Scorecard.passed` green on the strength of whatever checks happened to exist.
"""

from __future__ import annotations

import pytest

from anvilate.scorecard import CheckStatus
from anvilate.screening import screen_spec
from anvilate.spec import (
    AcceptanceCriteria,
    ChainLink,
    Constraints,
    DesignSpec,
    DimensionChain,
    LoadCase,
    LoadKind,
    Manufacturing,
    ManufacturingProcess,
    MaterialRef,
    Provenanced,
    StandardComponentInterface,
    ToleranceDimension,
    ValidationTier,
    load_spec_yaml,
)
from anvilate.tolerance import SymmetricTolerance
from anvilate.units import Quantity, UnitSystem


def _q(text: str) -> Quantity:
    return Quantity.parse(text)


def _spec(**overrides) -> DesignSpec:
    base = {
        "name": "deck_plate",
        "description": "A mezzanine deck plate.",
        "units": Provenanced.stated(UnitSystem.SI),
        "material": MaterialRef(ref="ASTM-A36"),
        "manufacturing": Manufacturing(process=ManufacturingProcess.CNC_MILLING),
        "acceptance": AcceptanceCriteria(tiers=[ValidationTier.T2_DFM]),
    }
    base.update(overrides)
    return DesignSpec(**base)


def _dimension(tag: str, nominal: str, band: str) -> ToleranceDimension:
    return ToleranceDimension(
        tag=tag, nominal=_q(nominal), tolerance=SymmetricTolerance(plus_minus=_q(band))
    )


def _by_name(spec: DesignSpec) -> dict[str, CheckStatus]:
    return {entry.name: entry.status for entry in screen_spec(spec).entries}


# ------------------------------------------------------------------ the demanded tiers


@pytest.mark.parametrize(
    ("tier", "name"),
    [
        (ValidationTier.T0_GEOMETRY, "T0 geometry"),
        (ValidationTier.T1_ANALYTICAL, "T1 analytical"),
        (ValidationTier.T3_FEA, "T3 FEA"),
    ],
)
def test_a_demanded_tier_this_screen_cannot_run_is_named_not_dropped(tier, name):
    card = screen_spec(_spec(acceptance=AcceptanceCriteria(tiers=[tier])))
    # The material entry is not tier-gated: a spec declares a material whatever tiers it
    # asks for, so it rides alongside every one of these.
    assert [entry.name for entry in card.entries] == [name, "material resolution"]
    assert card.status is CheckStatus.NOT_EVALUATED
    assert not card.passed


def test_the_analytical_gap_says_what_is_missing_from_the_document():
    """Not "unimplemented" — the reason is a field the IR does not have.

    Anyone reading this scorecard has to be able to tell an unbuilt feature from a spec
    that cannot express what the screen needs, because only one of those is fixed by
    writing more analysis code.
    """
    card = screen_spec(_spec(acceptance=AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL])))
    detail = next(e for e in card.entries if e.name == "T1 analytical").detail
    assert "declares no structural element type" in detail
    assert "discipline-pack" in detail


def test_a_tier_the_spec_does_not_demand_produces_nothing():
    """The acceptance criteria are the contract for which tiers must run."""
    card = screen_spec(_spec(acceptance=AcceptanceCriteria(tiers=[ValidationTier.T2_DFM])))
    assert not any(entry.name.startswith("T1") for entry in card.entries)


# ----------------------------------------------------------------------------- T2 DFM


def test_a_tolerance_the_process_cannot_hold_fails_with_its_source():
    card = screen_spec(_spec(dimensions=[_dimension("bore", "25 mm", "0.001 mm")]))
    entry = card.entries[0]  # the T2 entries come first, before the document-level ones
    assert entry.status is CheckStatus.FAIL
    assert "UNACHIEVABLE" in entry.detail
    # A screening floor stated without its source reads as a hard limit.
    assert entry.reference


def test_a_tolerance_the_process_can_hold_passes():
    card = screen_spec(_spec(dimensions=[_dimension("bore", "25 mm", "0.5 mm")]))
    assert card.entries[0].status is CheckStatus.PASS
    assert card.passed


def test_a_demanded_dfm_tier_with_nothing_toleranced_is_a_gap_not_a_pass():
    """The case the whole module is shaped around.

    A spec that demands T2 and declares no toleranced dimension has asked a question the
    document cannot answer. Returning an empty card here would make `passed` True — a part
    green on zero checks.
    """
    card = screen_spec(_spec())
    assert [entry.name for entry in card.entries] == [
        "tolerance achievability",
        "material resolution",
    ]
    assert card.entries[0].status is CheckStatus.NOT_EVALUATED
    assert "nothing to screen" in card.entries[0].detail
    assert not card.passed


def test_every_declared_process_has_a_capability_record():
    """The ratchet that keeps the gap branch below unreachable.

    A new ``ManufacturingProcess`` with no capability record would not crash anything — it
    would turn every T2 verdict for that process into NOT_EVALUATED, quietly, for as long
    as nobody read one. This fails instead.
    """
    from anvilate.tolerance.process import process_capability

    for process in ManufacturingProcess:
        assert process_capability(process.value).finest_tolerance.magnitude > 0


def test_a_process_with_no_capability_record_is_a_gap_naming_it(monkeypatch):
    """The unreachable branch, exercised anyway.

    No process reaches it today — the ratchet above is why — but a guard nothing ever runs
    is one whose behavior is a guess, and the whole point of this branch is that one
    missing table row must not take the tolerance and load verdicts down with it.
    """
    from anvilate import screening
    from anvilate.tolerance.general import ToleranceRangeError

    def absent(process, width):
        raise ToleranceRangeError(f"no tolerance-capability record for process {process!r}")

    monkeypatch.setattr(screening, "tolerance_is_achievable", absent)
    spec = _spec(
        dimensions=[_dimension("bore", "25 mm", "0.5 mm")],
        load_cases=[_load(nature=None)],
    )
    statuses = _by_name(spec)
    assert statuses["tolerance achievability: bore"] is CheckStatus.NOT_EVALUATED
    assert "cnc_milling" in screen_spec(spec).entries[0].detail
    # The other layers still reported.
    assert "load classification" in statuses


# ------------------------------------------------------------------------ stack-up chains


def _chained_spec(required_min: str, required_max: str, **overrides) -> DesignSpec:
    return _spec(
        dimensions=[
            _dimension("shaft", "20 mm", "0.05 mm"),
            _dimension("bore", "20.2 mm", "0.05 mm"),
        ],
        chains=[
            DimensionChain(
                name="running clearance",
                links=[ChainLink(dimension="bore"), ChainLink(dimension="shaft", direction=-1)],
                required_min=_q(required_min),
                required_max=_q(required_max),
            )
        ],
        **overrides,
    )


def test_a_chain_is_judged_on_its_worst_case():
    tight = _chained_spec("0.19 mm", "0.21 mm")
    loose = _chained_spec("0.0 mm", "1.0 mm")
    assert _by_name(tight)["stack-up: running clearance"] is CheckStatus.FAIL
    assert _by_name(loose)["stack-up: running clearance"] is CheckStatus.PASS


def test_the_worst_case_is_the_gate_and_not_the_statistical_spread():
    """The band where the two answers differ, which is the only place the rule is testable.

    Two +/-0.05 mm dimensions on a 0.2 mm nominal gap: worst case spans 0.1..0.3 mm, RSS
    spans about 0.129..0.271 mm. A required band of 0.12..0.28 mm therefore *passes* on
    RSS and *fails* on the worst case — and a part that can be built out of tolerance is
    one that will be. Without this case, judging the chain on `rss_passes` passed every
    other test in this file.
    """
    spec = _chained_spec("0.12 mm", "0.28 mm")
    analysis = spec.analyze_chains()[0]
    assert analysis.rss_passes
    assert not analysis.worst_case_passes
    assert _by_name(spec)["stack-up: running clearance"] is CheckStatus.FAIL


def test_a_chain_naming_an_undeclared_dimension_is_a_gap_in_one_layer_only():
    """Refusing the whole screen would lose the tolerance verdicts with it."""
    spec = _spec(
        dimensions=[_dimension("bore", "25 mm", "0.5 mm")],
        chains=[
            DimensionChain(
                name="broken",
                links=[ChainLink(dimension="nonexistent")],
                required_min=_q("0 mm"),
                required_max=_q("1 mm"),
            )
        ],
    )
    statuses = _by_name(spec)
    assert statuses["stack-up chains"] is CheckStatus.NOT_EVALUATED
    assert statuses["tolerance achievability: bore"] is CheckStatus.PASS


def test_chains_are_screened_whatever_tiers_the_spec_names():
    """A declared chain is the document asking for it, not a tier flag."""
    spec = _chained_spec(
        "0.0 mm", "1.0 mm", acceptance=AcceptanceCriteria(tiers=[ValidationTier.T0_GEOMETRY])
    )
    assert "stack-up: running clearance" in _by_name(spec)


# ------------------------------------------------------------------- load classification


def _load(nature=None) -> LoadCase:
    return LoadCase(
        name="deck live", kind=LoadKind.STATIC, applied_to="top", force=_q("50 kN"), nature=nature
    )


def test_an_unclassified_load_case_is_a_gap_naming_it():
    card = screen_spec(_spec(load_cases=[_load()]))
    entry = next(e for e in card.entries if e.name == "load classification")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "deck live" in entry.detail
    # The reason matters more than the flag: a combination reads an unsupplied nature as
    # zero, so the demand silently omits the load rather than refusing to run.
    assert "as zero" in entry.detail


def test_a_thousand_unclassified_cases_are_named_and_counted_not_a_crash():
    """A document may declare 1,024 load cases, with names up to 1,024 characters each, and
    the entry named every unclassified one: past about 700 cases its detail outgrew the
    4,096-character bound and the screen raised on a spec inside every bound it has. It
    names what fits, then counts the rest."""
    many = [_load().model_copy(update={"name": f"case {i:04d}"}) for i in range(1_024)]
    entry = next(e for e in screen_spec(_spec(load_cases=many)).entries
                 if e.name == "load classification")  # fmt: skip
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert entry.detail.startswith("1024 of 1024 load cases carry a force")
    assert "case 0000, case 0001" in entry.detail
    shown = entry.detail.count("case 0")
    assert f"and {1_024 - shown} more" in entry.detail
    long = [_load().model_copy(update={"name": f"{i}" + "x" * 1_000}) for i in range(8)]
    entry = next(e for e in screen_spec(_spec(load_cases=long)).entries
                 if e.name == "load classification")  # fmt: skip
    assert len(entry.detail) < 4_096 and "…" in entry.detail and "more" in entry.detail


def test_a_spec_with_no_load_cases_says_nothing_about_them():
    """An entry here would be noise: there is nothing to classify, not a gap."""
    assert "load classification" not in _by_name(_spec())


def test_every_classified_case_passes():
    from anvilate.loads import LoadNature

    card = screen_spec(_spec(load_cases=[_load(nature=LoadNature.LIVE)]))
    entry = next(e for e in card.entries if e.name == "load classification")
    assert entry.status is CheckStatus.PASS


# --------------------------------------------------------------------- over the MCP wire


def _call(name: str, arguments: dict) -> dict:
    from anvilate.mcp import handle_request

    return handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )


def test_run_validation_returns_the_same_card_the_library_computes():
    spec = _spec(dimensions=[_dimension("bore", "25 mm", "0.5 mm")])
    result = _call("run_validation", {"spec": spec.model_dump(mode="json")})["result"]
    assert result["isError"] is False
    assert result["structuredContent"]["scorecard"] == screen_spec(spec).model_dump(mode="json")


def test_run_validation_lets_the_caller_ask_for_a_tier_the_spec_did_not_demand():
    """``tiers`` replaces rather than intersects — a caller asking is asking a question."""
    spec = _spec(acceptance=AcceptanceCriteria(tiers=[ValidationTier.T2_DFM]))
    result = _call(
        "run_validation",
        {"spec": spec.model_dump(mode="json"), "tiers": [ValidationTier.T1_ANALYTICAL.value]},
    )["result"]
    names = [entry["name"] for entry in result["structuredContent"]["scorecard"]["entries"]]
    assert names == ["T1 analytical", "material resolution"]


def test_a_document_that_is_not_a_design_spec_is_a_malformed_request_here():
    """Unlike the removed ``compile_spec``, whose input property was "a candidate document".

    This tool's input property is declared as the published Design Spec schema, so a
    document that does not match it fails the contract the client was handed — and
    INVALID_PARAMS with the paths is where a client should look.
    """
    error = _call("run_validation", {"spec": {"name": "nameless"}})["error"]
    assert error["code"] == -32602
    assert "spec.material" in error["message"]


def test_a_failing_screen_is_a_result_and_not_a_transport_error():
    """A part that does not pass is the answer, not a protocol problem."""
    spec = _spec(dimensions=[_dimension("bore", "25 mm", "0.001 mm")])
    result = _call("run_validation", {"spec": spec.model_dump(mode="json")})["result"]
    assert result["isError"] is False
    assert result["structuredContent"]["scorecard"]["entries"][0]["status"] == "fail"


# ------------------------------------------------------ the page that argues from numbers


def test_the_docs_page_quotes_the_bounds_this_module_actually_computes():
    """`docs/spec-screening.md` argues the worst-case rule from four numbers. Here they are.

    The page is where a reader learns that the worst case is the gate, and it earns that
    with a band where the two answers differ. Those bounds are computed here from the same
    chain the page describes — built from the page's *inputs*, never from its outputs — so
    a digit that drifts in the prose fails rather than being read for years.
    """
    import re
    from pathlib import Path

    page = (Path(__file__).resolve().parent.parent / "docs" / "spec-screening.md").read_text()
    quoted = " ".join(page.splitlines())
    # The requirement band is read *out of the page* rather than restated here. Quoting
    # the computed bounds back at the page catches a drifting result; only building the
    # chain from the page's own input catches a drifting illustration — and the property
    # asserted at the end is what that input exists to demonstrate.
    stated = re.search(r"two ±([\d.]+) mm\s+dimensions on a ([\d.]+) mm nominal gap", quoted)
    required = re.search(r"requirement of ([\d.]+)\.\.([\d.]+) mm", quoted)
    assert stated, "the page no longer states the dimensions its argument is built from"
    assert required, "the page no longer states the requirement band its argument turns on"
    tolerance, gap = stated.group(1), float(stated.group(2))
    spec = _spec(
        dimensions=[
            _dimension("shaft", "20 mm", f"{tolerance} mm"),
            _dimension("bore", f"{20 + gap} mm", f"{tolerance} mm"),
        ],
        chains=[
            DimensionChain(
                name="running clearance",
                links=[ChainLink(dimension="bore"), ChainLink(dimension="shaft", direction=-1)],
                required_min=_q(f"{required.group(1)} mm"),
                required_max=_q(f"{required.group(2)} mm"),
            )
        ],
    )
    analysis = spec.analyze_chains()[0]
    worst = analysis.worst_case
    rss = analysis.rss

    for value in (
        worst.lower.to("mm").magnitude,
        worst.upper.to("mm").magnitude,
    ):
        assert f"{value:g}" in quoted, f"the page does not quote the worst-case bound {value:g}"
    for value in (rss.lower.to("mm").magnitude, rss.upper.to("mm").magnitude):
        assert f"{value:.3f}" in quoted, f"the page does not quote the RSS bound {value:.3f}"
    # And the property the illustration exists to show, so the numbers cannot be swapped
    # for a pair where the rule does not bite.
    assert analysis.rss_passes and not analysis.worst_case_passes


# ------------------------------------------------------- references resolve, or they fail


def test_a_material_the_databases_do_not_carry_fails_and_names_the_near_misses():
    """The retrieval rule, on the path a user actually takes.

    `validate_references` could always check this and nothing on any shipped path called
    it: a spec naming `NOT-A-REAL-ALLOY` screened *identically* to one naming `ASTM-A36`,
    all the way through `anvilate check`. The two halves — the spec layer's
    `ReferenceResolver` protocol and `anvilate.standards.StandardsResolver`, which was
    written to satisfy it — were wired to nothing.

    The near misses are the half that matters. "Unknown material" invites the reader to
    supply a remembered number, which is the one thing this library exists to stop.
    """
    card = screen_spec(_spec(material=MaterialRef(ref="ASTM-A366")))
    entry = next(e for e in card.entries if e.name == "material resolution")
    assert entry.status is CheckStatus.FAIL
    assert "ASTM-A36" in entry.detail and "did you mean" in entry.detail
    assert not card.passed
    assert card.governing().name == "material resolution"


def test_a_material_with_no_near_miss_says_how_many_it_looked_through():
    """A refusal with no suggestion must still say what it searched, or it reads as a bug."""
    card = screen_spec(_spec(material=MaterialRef(ref="ZZZZZZZZ")))
    entry = next(e for e in card.entries if e.name == "material resolution")
    assert entry.status is CheckStatus.FAIL
    assert "known identifiers" in entry.detail


def test_a_resolvable_material_passes_naming_what_it_resolved():
    card = screen_spec(_spec())
    entry = next(e for e in card.entries if e.name == "material resolution")
    assert entry.status is CheckStatus.PASS
    assert "ASTM-A36" in entry.detail


def test_a_spec_with_no_standard_component_gets_no_interface_entry():
    """Nothing to resolve is not a check that ran, and an entry saying so reads as one."""
    card = screen_spec(_spec())
    assert not any(e.name.startswith("interface resolution") for e in card.entries)


def test_each_standard_component_interface_resolves_on_its_own_tag():
    """One entry per interface, named by tag — two bad refs must not collapse into one."""
    spec = _spec(
        interfaces=[
            StandardComponentInterface(ref="NEMA23", tag="motor_face"),
            StandardComponentInterface(ref="EXT-9999", tag="rail"),
        ]
    )
    card = screen_spec(spec)
    by_name = {e.name: e for e in card.entries}
    assert by_name["interface resolution: motor_face"].status is CheckStatus.PASS
    bad = by_name["interface resolution: rail"]
    assert bad.status is CheckStatus.FAIL
    assert "EXT-9999" in bad.detail


def test_an_injected_resolver_screens_a_team_local_material():
    """A house alloy is an extended database, not a reason to skip the check.

    This is the escape hatch that makes the FAIL above safe to ship: a team whose material
    is not one of the bundled records passes their own resolver rather than losing the
    check, and the check is the same check.
    """

    class _Extended:
        def has_material(self, ref):
            return ref == "HOUSE-ALLOY-1"

        def has_component(self, ref):
            return False

        def known_materials(self):
            return ["HOUSE-ALLOY-1"]

        def known_components(self):
            return []

    spec = _spec(material=MaterialRef(ref="HOUSE-ALLOY-1"))
    entry = next(
        e
        for e in screen_spec(spec, resolver=_Extended()).entries
        if e.name == "material resolution"
    )
    assert entry.status is CheckStatus.PASS
    # And the same spec against the bundled databases is a FAIL, so the injection is what
    # made the difference rather than the identifier happening to be acceptable.
    assert (
        next(e for e in screen_spec(spec).entries if e.name == "material resolution").status
        is CheckStatus.FAIL
    )


# --- The tier a document can now reach ----------------------------------------------------
#
# Until `element_type` landed, T1 reported NOT_EVALUATED on **every** spec and would have
# gone on doing so however much analysis was written: 236 closed-form modules unreachable
# from the front door, because the IR had no way to say what kind of element the part was.


def _lug_spec(**overrides) -> DesignSpec:
    """A spec that names its element — the whole point of the field."""
    params = {
        "name": "padeye",
        "material": "ASTM-A36",
        "width": _q("120 mm"),
        "hole_diameter": _q("40 mm"),
        "thickness": _q("20 mm"),
        "load": _q("60 kN"),
    }
    base = {
        "element_type": "lifting_lug",
        "element_params": params,
        "constraints": Constraints(min_safety_factor=Provenanced.stated(2.0)),
        "acceptance": AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL]),
    }
    base.update(overrides)
    return _spec(**base)


def _base_plate_spec(**overrides) -> DesignSpec:
    """A column base plate: a rectangular prism with a material, and nothing else declared."""
    base = {
        "element_type": "base_plate",
        "element_params": {
            "name": "bp1",
            "width": _q("300 mm"),
            "depth": _q("300 mm"),
            "plate_thickness": _q("25 mm"),
            "plate_material": "ASTM-A36",
            "axial_load": _q("200 kN"),
            "concrete_strength": _q("25 MPa"),
        },
        "acceptance": AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL]),
    }
    base.update(overrides)
    return _spec(**base)


def _cover_plate_spec(*, circular: bool, element_params_override=None, **overrides) -> DesignSpec:
    """An access cover, given either a plan rectangle or a diameter — the two shapes are
    the same element type and only one of them is a solid this library can weigh."""
    params = {
        "name": "c1",
        "pressure": _q("50 kPa"),
        "thickness": _q("10 mm"),
        "material": "ASTM-A36",
    }
    params.update(
        {"diameter": _q("400 mm")} if circular else {"length": _q("400 mm"), "width": _q("250 mm")}
    )
    params.update(element_params_override or {})
    base = {
        "element_type": "cover_plate",
        "element_params": params,
        "acceptance": AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL]),
    }
    base.update(overrides)
    return _spec(**base)


def test_a_spec_that_names_its_element_reaches_the_pack_that_screens_it():
    """The main path, end to end from a document.

    Two ASME BTH-1 checks, selected from the tag, judged against the safety factor the
    document itself states — and no `T1 analytical` gap entry, because there is no longer a
    gap to name.
    """
    card = screen_spec(_lug_spec())
    names = [entry.name for entry in card.entries]
    assert "T1 analytical" not in names, "the gap is still reported on a spec that closes it"
    assert "padeye net tension" in names and "padeye pin bearing" in names
    for entry in card.entries:
        if entry.name.startswith("padeye"):
            assert entry.status is CheckStatus.PASS
            assert "required minimum 2.00" in entry.detail
    assert card.status is CheckStatus.PASS


def test_the_required_safety_factor_comes_from_the_document_and_is_never_invented():
    """A screen judged against a number nobody stated is the assumption least worth making.

    Thirteen of the twenty-four screens take a required safety factor and have no
    default. The spec already states one, so it is read from there — and a spec that states
    none reports NOT_EVALUATED saying so rather than screening against a house figure.
    """
    stated = screen_spec(_lug_spec())
    assert all(
        "required minimum 2.00" in entry.detail
        for entry in stated.entries
        if entry.name.startswith("padeye")
    )

    # The same element, judged against a different declared minimum, moves the verdict.
    tight = screen_spec(
        _lug_spec(constraints=Constraints(min_safety_factor=Provenanced.stated(5.0)))
    )
    bearing = next(e for e in tight.entries if e.name == "padeye pin bearing")
    assert bearing.status is CheckStatus.FAIL, bearing.detail
    assert "required minimum 5.00" in bearing.detail

    # And with none stated at all, the tier is named rather than run.
    silent = screen_spec(_lug_spec(constraints=Constraints()))
    gap = next(e for e in silent.entries if e.name == "T1 analytical")
    assert gap.status is CheckStatus.NOT_EVALUATED
    assert "states none" in gap.detail and "min_safety_factor" in gap.detail


def test_an_element_type_no_pack_screens_is_named_rather_than_ignored():
    """An unknown tag is a document that asked for a screen this library does not have. The
    refusal counts the elements it does have and suggests the near miss, because the
    likeliest cause is a spelling."""
    card = screen_spec(_lug_spec(element_type="lifting_lugs"))
    gap = next(e for e in card.entries if e.name == "T1 analytical")
    assert gap.status is CheckStatus.NOT_EVALUATED
    assert "'lifting_lugs' is not one of the" in gap.detail
    assert "did you mean 'lifting_lug'?" in gap.detail


@pytest.mark.parametrize(
    "written", ["shaft", "pin_connected_plate", "timber_joist", "bolted_joint", "padeye"]
)
def test_an_element_type_that_names_another_thing_gets_the_list_not_a_guess(written):
    """A remedy is an instruction an agent follows. Difflib's default cutoff turned `shaft`
    into `shaft_key` and `pin_connected_plate` into `cover_plate`; a different element is a
    different physics, so these get the names to choose from and no remedy."""
    card = screen_spec(_lug_spec(element_type=written))
    gap = next(e for e in card.entries if e.name == "T1 analytical")
    assert gap.status is CheckStatus.NOT_EVALUATED
    assert f"'{written}' is not one of the" in gap.detail
    assert "did you mean" not in gap.detail


@pytest.mark.parametrize("written", ["Lifting_Lug", "lifting-lug", "liftinglug", "lifting_lgu"])
def test_an_element_type_spelling_slip_still_gets_its_remedy(written):
    """compile_spec turned these into a structured remedy until it was removed; the card's
    T1 entry offers the one element they are a slip for."""
    card = screen_spec(_lug_spec(element_type=written))
    gap = next(e for e in card.entries if e.name == "T1 analytical")
    assert gap.status is CheckStatus.NOT_EVALUATED
    assert gap.detail.endswith("did you mean 'lifting_lug'?"), gap.detail


def test_element_params_the_pack_refuses_are_reported_as_the_gap_they_are():
    """The cost of a tag-and-map rather than a typed union is that a malformed element is
    caught at screening rather than at parse. It is paid here: the pack model's own refusal
    is quoted, naming the field, so the answer is as specific as a parse error would be."""
    broken = dict(_lug_spec().element_params)
    del broken["hole_diameter"]
    card = screen_spec(_lug_spec(element_params=broken))
    gap = next(e for e in card.entries if e.name == "T1 analytical")
    assert gap.status is CheckStatus.NOT_EVALUATED
    assert "do not build a LiftingLug" in gap.detail
    assert "hole_diameter" in gap.detail

    # A field of the right name and the wrong dimension is the pack's own message too.
    wrong = dict(_lug_spec().element_params)
    wrong["load"] = _q("60 mm")
    detail = next(
        e for e in screen_spec(_lug_spec(element_params=wrong)).entries if e.name == "T1 analytical"
    ).detail
    assert "load" in detail


def test_neither_half_of_an_element_declaration_stands_alone():
    """A tag with no fields screens nothing, and fields with no tag belong to no element."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="no element_params"):
        _spec(element_type="lifting_lug")
    with pytest.raises(ValidationError, match="no element_type"):
        _spec(element_params={"name": "padeye"})
    with pytest.raises(ValidationError, match="an empty string is not one"):
        _spec(element_type="  ", element_params={"name": "padeye"})


def test_the_element_registry_covers_every_pack_screen_that_takes_one_element():
    """The registry is derived from the packs, so a new pack element registers by existing.

    Held the other way round here: every `screen_*` a pack exports whose first parameter is
    a model must be reachable by a tag, or a pack ships an element no document can name and
    nothing says so. `screen_structure` takes a *list* and is excluded by that rule rather
    than by name; `structure` is registered by the screening module itself in its place, and
    is the one tag the packs do not supply.
    """
    import importlib
    import inspect
    import pkgutil

    from pydantic import BaseModel

    from anvilate import packs
    from anvilate.screening import element_registry

    registry = element_registry()
    reachable = {model for model, _screen in registry.values()}
    missing, total = [], 0
    for info in pkgutil.iter_modules(packs.__path__, "anvilate.packs."):
        module = importlib.import_module(info.name)
        for name in sorted(getattr(module, "__all__", ())):
            if not name.startswith("screen_"):
                continue
            first = next(iter(inspect.signature(getattr(module, name)).parameters.values()), None)
            annotation = first.annotation if first is not None else None
            if isinstance(annotation, str):
                annotation = getattr(module, annotation, None)
            if not (isinstance(annotation, type) and issubclass(annotation, BaseModel)):
                continue
            total += 1
            if annotation not in reachable:
                missing.append(f"{info.name}.{name} screens {annotation.__name__}")

    assert total > 20, f"only {total} single-element pack screens were found"
    assert not missing, "pack elements no document can name:\n  " + "\n  ".join(missing)
    from anvilate.screening import Structure

    assert registry["structure"][0] is Structure
    assert len(registry) == total + 1, (
        f"the registry holds {len(registry)} tags for {total} pack elements plus the one "
        "composite; anything else in it is unaccounted for"
    )
    # And the tags are distinct, or a document naming one would screen the other.
    assert len(set(registry)) == len(registry)


def test_an_element_declaration_survives_being_written_down():
    """A spec is a *document*, so the element it declares has to come back off disk as the
    element it was. `element_params` is typed `Any`, which pydantic cannot rebuild from, so
    a quantity in it went out as `{"magnitude", "unit"}` and came back as a dictionary the
    pack model refuses."""
    from anvilate.spec import dump_spec_yaml, load_spec_yaml

    spec = _lug_spec()
    reloaded = load_spec_yaml(dump_spec_yaml(spec))
    assert reloaded.element_type == "lifting_lug"
    assert isinstance(reloaded.element_params["load"], Quantity)
    assert reloaded.element_params["load"].to("kN").magnitude == pytest.approx(60.0)
    # And it screens to the same card, which is the property that actually matters.
    assert [(e.name, e.status) for e in screen_spec(reloaded).entries] == [
        (e.name, e.status) for e in screen_spec(spec).entries
    ]


def _docs_page_element_blocks() -> list[dict]:
    """Every YAML block on the screening page that a reader would paste into a document."""
    import re
    from pathlib import Path

    import yaml

    page = (Path(__file__).resolve().parent.parent / "docs" / "spec-screening.md").read_text()
    blocks = re.findall(r"```yaml\n(element_type:.*?)```", page, re.S)
    assert len(blocks) >= 2, f"the element blocks on spec-screening.md have moved: {len(blocks)}"
    return [yaml.safe_load(block) for block in blocks]


@pytest.mark.parametrize("shown", _docs_page_element_blocks())
def test_the_docs_page_element_blocks_are_documents_that_screen(shown):
    """The page prints what a reader copies. Every such block is loaded and screened rather
    than read, because a block nobody runs is prose that looks like code — and the second one
    was written with `...` in it, which is prose that looks like code and is not even YAML.

    Parametrised over the blocks the page actually carries, so a third one is gated by
    existing rather than by somebody remembering to add a test.
    """
    assert set(shown) == {"element_type", "element_params", "constraints"}, shown

    card = screen_spec(
        _spec(
            element_type=shown["element_type"],
            element_params=shown["element_params"],
            constraints=Constraints(
                min_safety_factor=Provenanced.stated(
                    shown["constraints"]["min_safety_factor"]["value"]
                )
            ),
            acceptance=AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL]),
        )
    )
    screened = [entry for entry in card.entries if entry.name != "material resolution"]
    assert screened, f"the page's element screened nothing: {[e.name for e in card.entries]}"
    assert "T1 analytical" not in [entry.name for entry in card.entries]
    # Every check the page's own document produces cites the clause it came from.
    for entry in screened:
        assert entry.reference, f"{entry.name} came back with no citation"


def test_the_docs_page_lug_block_returns_the_two_checks_the_page_claims():
    """The page says two cited ASME BTH-1 checks come back from the lug; that is the claim,
    so it is held on the lug block specifically rather than on whichever block comes first."""
    shown = next(b for b in _docs_page_element_blocks() if b["element_type"] == "lifting_lug")
    card = screen_spec(
        _spec(
            element_type=shown["element_type"],
            element_params=shown["element_params"],
            constraints=Constraints(min_safety_factor=Provenanced.stated(2.0)),
            acceptance=AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL]),
        )
    )
    named = [entry for entry in card.entries if entry.name.startswith("padeye")]
    assert len(named) == 2
    for entry in named:
        assert entry.reference and "BTH-1" in entry.reference, entry.reference


def _structure_spec(members, **overrides) -> DesignSpec:
    """A spec whose element is a whole structure rather than one part."""
    return _lug_spec(element_type="structure", element_params={"members": members}, **overrides)


def _lug_member(name: str) -> dict:
    return {
        "element_type": "lifting_lug",
        "element_params": {**_lug_spec().element_params, "name": name},
    }


def test_a_spec_can_name_a_whole_structure_and_every_member_is_screened():
    """The gap this element closes: `screen_structure` takes a *list*, so no single tag
    addressed it and a document describing a frame could name only one of its members.

    Every member reaches the screen it would have reached on its own, and the entries carry
    the member that produced them — two lugs in one frame otherwise contribute two checks
    called the same thing and a reader cannot tell which one failed.
    """
    card = screen_spec(_structure_spec([_lug_member("first"), _lug_member("second")]))
    named = [entry.name for entry in card.entries if entry.name.startswith("member")]
    assert named == [
        "member 1 (lifting_lug): first net tension",
        "member 1 (lifting_lug): first pin bearing",
        "member 2 (lifting_lug): second net tension",
        "member 2 (lifting_lug): second pin bearing",
    ]
    assert "T1 analytical" not in [entry.name for entry in card.entries]
    assert card.status is CheckStatus.PASS
    # The citation survives the prefixing, or the member entries are checks with no clause.
    for entry in card.entries:
        if entry.name.startswith("member"):
            assert entry.reference and "BTH-1" in entry.reference


def test_one_unscreenable_member_does_not_un_screen_the_others():
    """A report naming one bad member and one good one is worth more than one naming nothing,
    and NOT_EVALUATED is already what the roll-up refuses to treat as a pass."""
    card = screen_spec(
        _structure_spec(
            [
                _lug_member("first"),
                {"element_type": "lifting_lugg", "element_params": {}},
                {"element_type": "lifting_lug", "element_params": {"name": "bare"}},
            ]
        )
    )
    by_name = {entry.name: entry for entry in card.entries}
    assert by_name["member 1 (lifting_lug): first net tension"].status is CheckStatus.PASS

    unknown = by_name["member 2 (lifting_lugg): T1 analytical"]
    assert unknown.status is CheckStatus.NOT_EVALUATED
    assert "did you mean 'lifting_lug'" in unknown.detail

    refused = by_name["member 3 (lifting_lug): T1 analytical"]
    assert refused.status is CheckStatus.NOT_EVALUATED
    assert "do not build a LiftingLug" in refused.detail
    assert card.status is CheckStatus.NOT_EVALUATED


def test_a_structure_is_not_a_member_of_a_structure():
    """Not a depth limit dressed up as a rule — a nested structure carries nothing the flat
    list does not — but it is also what keeps the member loop from reaching itself."""
    card = screen_spec(
        _structure_spec([{"element_type": "structure", "element_params": {"members": []}}])
    )
    entry = card.entries[0]
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "a structure cannot be a member of a structure" in entry.detail


def test_a_structure_needs_the_safety_factor_its_members_are_judged_against():
    """The composite is judged by the same rule as the elements inside it: a screen that
    needs a required safety factor and is given none is NOT_EVALUATED, never screened
    against a figure this library made up."""
    card = screen_spec(_structure_spec([_lug_member("first")], constraints=Constraints()))
    assert card.entries[0].status is CheckStatus.NOT_EVALUATED
    assert "the structure screen is judged against a required safety factor" in (
        card.entries[0].detail
    )


def test_a_structure_survives_being_written_down():
    """A member's quantities sit one level deeper than the spec's own round-trip repair
    reaches — inside a list — so a frame written to disk is screened after a reload, not
    only in memory."""
    from anvilate.spec import dump_spec_yaml, load_spec_yaml

    spec = _structure_spec([_lug_member("first"), _lug_member("second")])
    reloaded = load_spec_yaml(dump_spec_yaml(spec))
    assert [(e.name, e.status) for e in screen_spec(reloaded).entries] == [
        (e.name, e.status) for e in screen_spec(spec).entries
    ]


def test_a_declared_element_no_tier_screens_is_reported_rather_than_dropped():
    """The silent green the element tag made reachable.

    A spec that names its element, its material and its load — and demands only T2 — screened
    to PASS on a tolerance band, with nothing on the card saying the lug had never been
    looked at. The acceptance criteria are the contract for which tiers run, so this is not a
    FAIL and T1 is not forced; but a part screened on none of the checks it describes must
    not be indistinguishable from a part that passed them.
    """
    spec = _lug_spec(
        acceptance=AcceptanceCriteria(tiers=[ValidationTier.T2_DFM]),
        dimensions=[_dimension("w", "120 mm", "0.2 mm")],
    )
    card = screen_spec(spec)
    gap = next(entry for entry in card.entries if entry.name == "T1 analytical")
    assert gap.status is CheckStatus.NOT_EVALUATED
    assert "lifting_lug" in gap.detail and "T1_analytical" in gap.detail
    assert card.status is CheckStatus.NOT_EVALUATED, "the card passed with the element unscreened"
    # And the tier that was demanded still ran, so this does not swallow the rest of the card.
    assert any(entry.name.startswith("tolerance achievability") for entry in card.entries)


def test_a_spec_with_no_element_and_no_t1_says_nothing_about_elements():
    """The other side: the entry is about a declaration the document made. A spec that
    declares no element and demands no T1 has nothing unscreened, and an entry there would
    be a gap reported against a part that never claimed to be one."""
    card = screen_spec(
        _spec(
            acceptance=AcceptanceCriteria(tiers=[ValidationTier.T2_DFM]),
            dimensions=[_dimension("w", "120 mm", "0.2 mm")],
        )
    )
    assert "T1 analytical" not in [entry.name for entry in card.entries]
    assert card.status is CheckStatus.PASS


def test_a_declared_tolerance_no_tier_screens_is_reported_rather_than_dropped():
    """The same hole as the element's, one field over, and it bites harder.

    The band here — ±0.0001 mm — is achievable on no process this library knows. Demanding
    only T1, the spec screened to PASS: the dimension the document states was never compared
    to anything, and the card said so nowhere.
    """
    card = screen_spec(
        _lug_spec(
            acceptance=AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL]),
            dimensions=[_dimension("w", "120 mm", "0.0001 mm")],
        )
    )
    gap = next(entry for entry in card.entries if entry.name == "tolerance achievability")
    assert gap.status is CheckStatus.NOT_EVALUATED
    assert "T2_dfm" in gap.detail and "1 toleranced dimension" in gap.detail
    assert card.status is CheckStatus.NOT_EVALUATED
    # The tier that was demanded still ran.
    assert any(entry.name.startswith("padeye") for entry in card.entries)


def test_a_spec_with_no_dimensions_and_no_t2_says_nothing_about_tolerances():
    """The entry is about a declaration the document made; a spec with no toleranced
    dimension has none to answer for."""
    card = screen_spec(
        _lug_spec(acceptance=AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL]))
    )
    assert "tolerance achievability" not in [entry.name for entry in card.entries]
    assert card.status is CheckStatus.PASS


def test_a_declared_bound_nothing_screens_is_reported():
    """A constraint is the plainest declaration a spec makes: it is the requirement, written
    down by the person the card is for.

    Three of the four were read by nothing. A spec stating `max_mass: 150 g` screened to PASS
    with the mass never computed and never mentioned — and the golden bracket spec in this
    repository declares exactly that.
    """
    from anvilate.units import Quantity

    spec = _lug_spec(
        constraints=Constraints(
            min_safety_factor=Provenanced.stated(2.0),
            max_mass=Provenanced.stated(Quantity.parse("150 g")),
            max_cost=Provenanced.stated(40.0),
        )
    )
    card = screen_spec(spec)
    reported = {e.name: e for e in card.entries if e.name.startswith("constraint ")}
    assert set(reported) == {"constraint max_mass", "constraint max_cost"}
    assert all(e.status is CheckStatus.NOT_EVALUATED for e in reported.values())
    assert "150 g" in reported["constraint max_mass"].detail
    # A lifting lug declares a width, a hole and a thickness and no second plan dimension,
    # so there is no solid to weigh — and the reason says what is missing about *this*
    # document rather than that no geometry is generated from a spec.
    assert "a mass is the mass of a whole part" in reported["constraint max_mass"].detail
    assert "weighs" not in reported["constraint max_mass"].detail
    assert card.status is CheckStatus.NOT_EVALUATED, "the card passed with the bounds unchecked"
    # The one constraint this library does consume is not reported as unscreened: it is the
    # figure the pack screen was judged against, two entries up the same card.
    assert "constraint min_safety_factor" not in reported


def test_the_mass_of_the_solid_a_document_declares_is_stated_and_not_compared():
    """`max_mass` said "a mass is a property of a built solid, and no geometry is generated
    from a spec today". The second half is true and the first is not.

    A `base_plate` declares a width, a depth, a plate thickness and a plate material: that
    is a rectangular prism with a density, and `anvilate.export.dxf.plate_mass` is in this
    package to weigh one. The card said nothing about a number it could compute — which is
    the silence `_constraint_entries` was written to break, in its own words: the mass was
    "never computed and never mentioned".

    **It is still NOT_EVALUATED, and that is not a hedge.** The prism is what the document
    declares, not what the part is made of — no anchor holes, no stiffeners, no welds — so
    it is neither an upper nor a lower bound on the finished mass, and a PASS against
    `max_mass` would be a verdict on a part nobody described. Stated beside the bound, a
    reader can act on it; compared to the bound, it is a silent green.
    """
    from anvilate.units import Quantity

    spec = _base_plate_spec(
        constraints=Constraints(max_mass=Provenanced.stated(Quantity.parse("20 kg")))
    )
    entry = next(e for e in screen_spec(spec).entries if e.name == "constraint max_mass")
    assert entry.status is CheckStatus.NOT_EVALUATED
    # 300 x 300 x 25 mm of A36 at 7.85 g/cm3 = 17.6625 kg, and the figure is the library's.
    assert "17.66 kg" in entry.detail
    assert "7.85 g/cm" in entry.detail, "the density it used is not shown"
    assert "20 kg" in entry.detail
    # The words that would make it a verdict are the ones that must not appear.
    assert "is not compared to the bound" in entry.detail
    assert "PASS" not in entry.detail


def test_a_document_with_no_solid_to_weigh_says_so_and_states_no_mass():
    """The other half of the same rule: a circular cover declares a diameter and no plan
    rectangle, so `plate_mass` has nothing to weigh and the entry invents nothing.

    A mass appearing for an element whose outline the document does not give would be worse
    than the silence — it would be a number a reader could not trace to anything.
    """
    from anvilate.units import Quantity

    spec = _cover_plate_spec(
        circular=True,
        constraints=Constraints(max_mass=Provenanced.stated(Quantity.parse("20 kg"))),
    )
    entry = next(e for e in screen_spec(spec).entries if e.name == "constraint max_mass")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "weighs" not in entry.detail

    # And the rectangular one, from the same element type, does state it — so the difference
    # is the document's dimensions and not the element's name.
    rectangular = _cover_plate_spec(
        circular=False,
        constraints=Constraints(max_mass=Provenanced.stated(Quantity.parse("20 kg"))),
    )
    stated = next(e for e in screen_spec(rectangular).entries if e.name == "constraint max_mass")
    assert "weighs" in stated.detail


def _control(**overrides):
    from anvilate.spec.ir import GeometricCharacteristic, GeometricTolerance

    fields = {
        "characteristic": GeometricCharacteristic.POSITION,
        "tolerance": _q("0.2 mm"),
        "feature": "hole_a",
        "datums": ["A", "B", "C"],
    }
    fields.update(overrides)
    return GeometricTolerance(**fields)


def test_a_declared_control_the_gdt_layer_calls_illegal_is_a_failure():
    """The entry said "a declared control is not bound to the semantic GD&T layer that could
    check it", and the binding was the missing half rather than an excuse.

    A spec's `GeometricTolerance` validates a positive tolerance, the form/datum rules and
    duplicate letters. `anvilate.gdt.FeatureControlFrame` — in this package, on the same
    characteristics — also refuses more than three datum references, because three constrain
    six degrees of freedom. `position 0.2 mm to A|B|C|D` parsed, screened, and was carried
    into the evidence record with nothing said about it.
    """
    spec = _lug_spec(geometric_tolerances=[_control(datums=["A", "B", "C", "D"])])
    entry = next(e for e in screen_spec(spec).entries if e.name == "geometric tolerance")
    assert entry.status is CheckStatus.FAIL
    assert "at most three references" in entry.detail
    assert "A|B|C|D" in entry.detail, "the entry does not say which control is illegal"
    # pydantic's tail repeats the whole input dict; a card is not the place for it.
    assert "[type=value_error" not in entry.detail


def test_a_legal_control_is_still_not_screened_and_says_what_is_missing():
    """Three datums and a Ø zone is a legal frame. What is left needs the tagged feature's
    *type* — which decides whether Ⓜ and a Ø zone are legal on it — and built geometry."""
    spec = _lug_spec(geometric_tolerances=[_control(diametral=True)])
    entry = next(e for e in screen_spec(spec).entries if e.name == "geometric tolerance")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "each is a legal feature control frame" in entry.detail
    assert "feature of size" in entry.detail


def test_frames_are_offered_as_a_feature_of_size_so_a_refusal_holds_for_any_feature():
    """The permissive assumption, and the reason a finding here needs no feature type.

    Every rule that turns on feature type — Ⓜ, a projected zone, a Ø zone — *requires* a
    feature of size, so a frame refused under that assumption is refused under every one. If
    this offered a surface instead, a Ø position control on a hole would be reported as
    illegal, which is a verdict against a document that is right.
    """
    from anvilate.gdt import (
        Characteristic,
        DatumReference,
        FeatureControlFrame,
        FeatureType,
        FrameModifier,
    )

    datums = tuple(DatumReference(letter=letter) for letter in "ABC")
    with pytest.raises(ValueError, match="surface has no"):
        FeatureControlFrame(
            characteristic=Characteristic.POSITION,
            tolerance=_q("0.2 mm"),
            feature_type=FeatureType.SURFACE,
            datums=datums,
            modifiers=(FrameModifier.DIAMETER,),
        )
    # And the screen does not report that document, because it does not assume a surface.
    spec = _lug_spec(geometric_tolerances=[_control(diametral=True)])
    entry = next(e for e in screen_spec(spec).entries if e.name == "geometric tolerance")
    assert entry.status is not CheckStatus.FAIL


def test_every_characteristic_a_spec_can_declare_reaches_the_semantic_layer():
    """The conversion is by name, so a characteristic the two enums spell differently would
    be skipped in silence — and skipping is the behaviour that was being fixed."""
    from anvilate.gdt import Characteristic
    from anvilate.spec.ir import GeometricCharacteristic

    unmapped = [
        member.value
        for member in GeometricCharacteristic
        if member.value.replace("_", " ") not in {c.value for c in Characteristic}
    ]
    assert unmapped == [], f"these declare a control the legality check cannot read: {unmapped}"


def _beam_member_params(**overrides) -> dict:
    from anvilate.analysis import CrossSection

    params = {
        "name": "joist",
        "section": CrossSection.rectangular(width=_q("100 mm"), height=_q("200 mm")),
        "length": _q("4 m"),
        "support": "simply_supported",
        "load": _q("8 kN"),
        "load_type": "point",
        "material": "ASTM-A36",
    }
    params.update(overrides)
    return params


def _beam_spec(*, bound: str, deflection_limit: str | None = "2 mm", **overrides) -> DesignSpec:
    params = _beam_member_params()
    if deflection_limit is not None:
        params["deflection_limit"] = _q(deflection_limit)
    return _lug_spec(
        element_type="beam_member",
        element_params=params,
        acceptance=AcceptanceCriteria(
            tiers=[ValidationTier.T1_ANALYTICAL], max_displacement=_q(bound)
        ),
        **overrides,
    )


def test_a_deflection_over_the_declared_acceptance_bound_is_a_failure():
    """`acceptance.max_displacement` came back "nothing screened it" while the deflection
    was printed one line above on the same card.

    The old reason was accurate about the wiring — "the screens take their limit from the
    element itself, not from the acceptance criteria" — and wrong about the card: when the
    element declares its own limit, the screen computes a deflection, and this bound had a
    number to be compared to all along. A beam clearing its own 2 mm limit at 0.8 mm and
    breaking the document's 0.5 mm acceptance criterion screened as a gap.
    """
    card = screen_spec(_beam_spec(bound="0.5 mm"))
    entry = next(e for e in card.entries if e.name == "displacement limit")
    assert entry.status is CheckStatus.FAIL
    assert "0.5 mm" in entry.detail and "0.8 mm" in entry.detail
    assert card.status is CheckStatus.FAIL
    # And the element's own check still passes — the two limits are different questions.
    own = next(e for e in card.entries if e.name.endswith("deflection"))
    assert own.status is CheckStatus.PASS


def test_a_deflection_under_the_bound_passes_for_a_single_element_document():
    """The element is the part, the screen computed its deflection under the declared load,
    and that is the document's own question answered."""
    card = screen_spec(_beam_spec(bound="5 mm"))
    entry = next(e for e in card.entries if e.name == "displacement limit")
    assert entry.status is CheckStatus.PASS
    assert "0.8 mm" in entry.detail


def test_the_bound_is_read_from_the_comparison_and_not_from_the_sentence():
    """The rendered sentence is written in whatever unit system the reader asked for, so
    reading it would make this check disagree with itself between two reports. The value
    comes off the entry's structured `Comparison`, and this is the floor under that: the
    label the screens attach has to still be the one this looks for."""
    from anvilate.screening import _DEFLECTION_LABEL

    card = screen_spec(_beam_spec(bound="5 mm"))
    comparisons = [e.comparison for e in card.entries if e.comparison is not None]
    assert comparisons, "no check on this card carries a comparison; the fixture proves nothing"
    assert any(c.measured_label == _DEFLECTION_LABEL for c in comparisons), (
        f"no screen labels a comparison {_DEFLECTION_LABEL!r} any more"
    )


def test_a_card_that_computed_no_deflection_says_what_would_produce_one():
    """A reason a reader can act on: declare the element's own `deflection_limit`."""
    card = screen_spec(_beam_spec(bound="5 mm", deflection_limit=None))
    entry = next(e for e in card.entries if e.name == "displacement limit")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "no check on this card computed a deflection" in entry.detail
    assert "`deflection_limit`" in entry.detail


def test_a_structure_clearing_the_bound_is_not_a_pass():
    """Only a member declaring its own `deflection_limit` computes one, so the quiet members
    are exactly what the card cannot see. A violation among the ones it did compute is still
    certain; all of them clearing it is not."""
    members = [
        {
            "element_type": "beam_member",
            "element_params": _beam_member_params(name=name, deflection_limit=_q("2 mm")),
        }
        for name in ("first", "second")
    ]
    spec = _structure_spec(
        members,
        acceptance=AcceptanceCriteria(
            tiers=[ValidationTier.T1_ANALYTICAL], max_displacement=_q("5 mm")
        ),
    )
    entry = next(e for e in screen_spec(spec).entries if e.name == "displacement limit")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "which is not a pass" in entry.detail
    assert "2 deflection(s)" in entry.detail


def _envelope(x: str, y: str, z: str):
    from anvilate.spec import Envelope

    return Envelope(x=_q(x), y=_q(y), z=_q(z))


def test_the_declared_mass_is_not_weighed_when_no_bound_asks_for_it():
    """`_declared_mass` goes through `plate_mass` — real pint arithmetic and a materials
    lookup — and it was being called at the top of `_constraint_entries`, before anything
    asked whether the document declares a `max_mass` at all. Most do not, and a structure
    pays it once per member.

    Counted rather than timed. A timing assertion measures the machine it runs on; what is
    true regardless is that the plate is weighed exactly when a bound wants to know.
    """
    import anvilate.export.dxf as dxf_module

    calls = []
    real = dxf_module.plate_mass

    def counting(**kwargs):
        calls.append(kwargs)
        return real(**kwargs)

    from anvilate.spec import Envelope

    dxf_module.plate_mass = counting
    try:
        # A document with no constraints at all is the weak case — the loop body never runs
        # for it, so it passes against the eager version too. This one declares a *different*
        # bound, so the entries are built and only the mass must not be.
        screen_spec(
            _base_plate_spec(
                constraints=Constraints(
                    envelope=Envelope(x=_q("1 m"), y=_q("1 m"), z=_q("1 m")),
                    max_cost=Provenanced.stated(40.0),
                )
            )
        )
        assert calls == [], "the plate was weighed for a document that declares no max_mass"

        screen_spec(
            _base_plate_spec(constraints=Constraints(max_mass=Provenanced.stated(_q("20 kg"))))
        )
        assert len(calls) == 1, f"declaring max_mass weighed the plate {len(calls)} times"
    finally:
        dxf_module.plate_mass = real


def test_a_comparison_labelled_deflection_that_is_not_a_length_is_left_alone():
    """`Comparison` requires its two sides to agree with *each other*, not to be a length.

    So the only thing standing between `_displacement_entry` and a `DimensionalityError` is
    that today exactly one screen labels a comparison "deflection" and it is a beam's. The
    guard is asserted here rather than through `screen_spec`, because a screen that produced
    the wrong thing is what the guard is for and no screen does it yet — an unexercised guard
    is a claim, and this is the claim being made.
    """
    from anvilate.scorecard import Comparison, LimitSense, ScorecardEntry
    from anvilate.screening import _DEFLECTION_LABEL, _displacement_entry

    frequency = ScorecardEntry(
        name="misfiled",
        status=CheckStatus.PASS,
        detail="a frequency wearing a displacement's label",
        comparison=Comparison(
            measured=_q("12 Hz"),
            limit=_q("20 Hz"),
            sense=LimitSense.AT_LEAST,
            measured_label=_DEFLECTION_LABEL,
            limit_label="minimum",
        ),
    )
    spec = _beam_spec(bound="5 mm", deflection_limit=None)
    entry = _displacement_entry(spec, [frequency])
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "no check on this card computed a deflection" in entry.detail


def test_no_declared_bound_turns_a_wrong_unit_into_a_traceback():
    """The module's own rule: "A refusal is an entry, never a traceback."

    `element_params` is typed `Mapping[str, Any]` and is only validated when a pack model is
    built from it — which produces a NOT_EVALUATED entry rather than raising. So every check
    that reads a parameter directly reads a value nothing has type-checked, and a document
    writing `width: 300 kg` took the whole card down from `_envelope_entry` with pint's
    `DimensionalityError`. `anvilate check` printed a traceback for an ordinary unit slip.

    Every element field these bounds read, given a mass where a length belongs.
    """
    from anvilate.spec import Envelope

    envelope = Constraints(envelope=Envelope(x=_q("1 m"), y=_q("1 m"), z=_q("1 m")))
    cases = {
        "base_plate width": _base_plate_spec(
            element_params={
                **_base_plate_spec().element_params,
                "width": _q("300 kg"),
            },
            constraints=envelope,
        ),
        "base_plate plate_thickness": _base_plate_spec(
            element_params={
                **_base_plate_spec().element_params,
                "plate_thickness": _q("25 kg"),
            },
            constraints=Constraints(max_mass=Provenanced.stated(_q("20 kg"))),
        ),
        "lifting_lug thickness": _lug_spec(
            element_params={**_lug_spec().element_params, "thickness": _q("20 kg")},
            manufacturing=Manufacturing(
                process=ManufacturingProcess.SHEET_METAL, min_wall=_q("3 mm")
            ),
        ),
    }
    for label, spec in cases.items():
        card = screen_spec(spec)  # the assertion is that this line returns at all
        assert card.status is not CheckStatus.PASS, label
        # And the problem is reported by the screen whose parameter it is, rather than by
        # the bound that happened to read it. Which refusal the pack model reaches first is
        # its business — a grouped-field rule can fire before the dimension one — so what is
        # pinned is that the element check is the one that speaks.
        tier = next(e for e in card.entries if e.name == "T1 analytical")
        assert tier.status is CheckStatus.NOT_EVALUATED, label
        assert "element_params do not build" in tier.detail, (label, tier.detail)


def test_a_solid_bigger_than_its_envelope_by_volume_cannot_fit_in_any_orientation():
    """`constraint envelope` said "an envelope is checked against a built solid's bounding
    box, and no geometry is generated from a spec today", and a `base_plate` declares its
    bounding box: a width, a depth and a plate thickness.

    Volume is the condition a rigid body cannot escape by turning, so exceeding it is a
    FAIL rather than a gap.
    """
    spec = _base_plate_spec(
        constraints=Constraints(envelope=_envelope("100 mm", "100 mm", "100 mm"))
    )
    entry = next(e for e in screen_spec(spec).entries if e.name == "constraint envelope")
    assert entry.status is CheckStatus.FAIL
    assert "2.25 times the envelope's volume" in entry.detail
    assert "does not fit in any orientation" in entry.detail


def test_a_solid_longer_than_the_envelopes_space_diagonal_cannot_fit_either():
    """The condition volume cannot see: a 1000 x 1 x 1 mm strip has exactly the volume of a
    10 mm cube and no way into it. The longest straight line a box contains is its space
    diagonal, so nothing longer goes in at any angle.

    This branch is here because the *obvious* second condition — shortest edge over the
    envelope's longest — is unreachable: if `s0 > l2` then `s0*s1*s2 > l2**3 >= l0*l1*l2`
    and the volume test has already fired. It was written that way first.
    """
    spec = _cover_plate_spec(
        circular=False,
        element_params_override={
            "length": _q("1000 mm"),
            "width": _q("1 mm"),
            "thickness": _q("1 mm"),
        },
        constraints=Constraints(envelope=_envelope("10 mm", "10 mm", "10 mm")),
    )
    entry = next(e for e in screen_spec(spec).entries if e.name == "constraint envelope")
    assert entry.status is CheckStatus.FAIL
    assert "17.32 mm space diagonal" in entry.detail
    # And the volume test really did not fire — the two conditions are independent.
    assert "times the envelope's volume" not in entry.detail


def test_a_solid_that_misses_axis_aligned_but_tilts_in_is_not_called_a_failure():
    """The mirror of a silent green, and just as wrong.

    A 300 x 300 x 25 mm plate does not fit a 250 x 250 x 400 mm box on any axis and slides
    in diagonally. Sorting both triples and comparing pairwise — the obvious test — answers
    whether it fits *axis-aligned*, which is a different question, and reporting that as a
    FAIL is a verdict against a part that fits.
    """
    spec = _base_plate_spec(
        constraints=Constraints(envelope=_envelope("250 mm", "250 mm", "400 mm"))
    )
    entry = next(e for e in screen_spec(spec).entries if e.name == "constraint envelope")
    assert entry.status is not CheckStatus.FAIL
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "does not fit axis-aligned" in entry.detail
    assert "tilted is not screened" in entry.detail


def test_fitting_the_envelope_axis_aligned_is_not_a_pass_either():
    """Same reason `max_mass` is not one: the prism is what the document declares, not what
    the part is made of."""
    spec = _base_plate_spec(
        constraints=Constraints(envelope=_envelope("400 mm", "400 mm", "100 mm"))
    )
    entry = next(e for e in screen_spec(spec).entries if e.name == "constraint envelope")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "it fits axis-aligned" in entry.detail
    assert "Not a pass either way" in entry.detail


def test_an_envelope_on_an_element_with_no_prism_says_so():
    """A lifting lug declares a width, a hole and a thickness and no second plan dimension,
    so the document states no box to compare."""
    spec = _lug_spec(constraints=Constraints(envelope=_envelope("10 mm", "10 mm", "10 mm")))
    entry = next(e for e in screen_spec(spec).entries if e.name == "constraint envelope")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "nothing screened it" in entry.detail
    assert "geometry" not in entry.detail


def test_a_declared_wall_under_the_process_minimum_is_a_failure_and_not_a_gap():
    """`min_wall` said "a wall thickness is measured on a built solid, and no geometry is
    generated from a spec today", and nothing was measured: a lifting lug declaring
    `thickness: 20 mm` beside a `min_wall` of 25 mm is a document stating its own violation,
    with both numbers on the page.

    A wall under the process minimum is certain — the part as described cannot be made — so
    it is a FAIL, and the card goes with it.
    """

    spec = _lug_spec(
        manufacturing=Manufacturing(process=ManufacturingProcess.SHEET_METAL, min_wall=_q("25 mm"))
    )
    entry = next(e for e in screen_spec(spec).entries if e.name == "minimum wall")
    assert entry.status is CheckStatus.FAIL
    assert "25 mm" in entry.detail and "thickness 20 mm" in entry.detail
    assert screen_spec(spec).status is CheckStatus.FAIL


def test_every_declared_wall_clearing_the_minimum_is_still_not_a_pass():
    """The direction is not symmetric and the entry may not pretend it is.

    A document names the walls its checks need, not every wall of the part, so a thinner
    feature nobody declared is exactly what a screening card cannot see. One wall under the
    minimum is certain; all of them over it is not.
    """
    spec = _lug_spec(
        manufacturing=Manufacturing(process=ManufacturingProcess.SHEET_METAL, min_wall=_q("3 mm"))
    )
    entry = next(e for e in screen_spec(spec).entries if e.name == "minimum wall")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "which is not a pass" in entry.detail
    # And it says which wall it did look at, so the gap is one a reader can size.
    assert "thickness 20 mm" in entry.detail


def test_the_minimum_wall_comparison_is_made_in_a_named_unit():
    """`Quantity` refuses `<` on purpose — "convert both to one unit and compare the
    magnitudes, which is where the unit you are comparing in gets written down".

    The first draft of this check compared the quantities directly and swallowed the
    resulting `ValueError` into the branch that says the element declares no thickness,
    which is a false sentence about a document that declares one. A test asserting only
    NOT_EVALUATED would have passed it.
    """
    spec = _lug_spec(
        manufacturing=Manufacturing(process=ManufacturingProcess.SHEET_METAL, min_wall=_q("2.5 cm"))
    )
    entry = next(e for e in screen_spec(spec).entries if e.name == "minimum wall")
    assert entry.status is CheckStatus.FAIL, entry.detail
    assert "could not be compared" not in entry.detail
    assert "declares no thickness" not in entry.detail


def test_an_element_that_declares_no_wall_says_that_and_not_something_else():
    """A gusset plate is given as areas and a load; there is no thickness in the document.
    The reason has to be about this element rather than about geometry generation."""
    spec = _spec(
        element_type="gusset_plate",
        element_params={
            "name": "g1",
            "net_shear_area": _q("2400 mm^2"),
            "net_tension_area": _q("1800 mm^2"),
            "load": _q("120 kN"),
            "material": "ASTM-A36",
        },
        manufacturing=Manufacturing(process=ManufacturingProcess.SHEET_METAL, min_wall=_q("3 mm")),
        acceptance=AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL]),
    )
    entry = next(e for e in screen_spec(spec).entries if e.name == "minimum wall")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "declares no thickness" in entry.detail
    assert "no geometry is generated" not in entry.detail


def test_no_unscreened_constraint_claims_a_missing_geometry_kernel():
    """The reason a card gives has to be true of the document in front of it.

    Two of these three said a spec generates no geometry, which is true and was doing the
    work of a claim that is false — that the number cannot be had. `max_cost` is the one
    that really is waiting on something this library does not ship, and it still says so.
    """
    from anvilate.screening import _UNSCREENED_CONSTRAINTS

    assert set(_UNSCREENED_CONSTRAINTS) == {"max_mass", "envelope", "max_cost"}
    for field, reason in _UNSCREENED_CONSTRAINTS.items():
        if field == "max_cost":
            assert "this library ships none" in reason
            continue
        assert "geometry" not in reason, field
        assert "built solid" not in reason, field


def test_every_constraint_is_either_screened_or_named_as_unscreened():
    """The census, so a fifth bound cannot land and be silently ignored.

    `min_safety_factor` is the one exemption and it is a real one: it is consumed, by the
    pack screen the element selects. Every other field of `Constraints` must appear in the
    unscreened table with a reason, or it is a requirement a user states and nothing answers.
    """
    from anvilate.screening import _UNSCREENED_CONSTRAINTS

    declared = set(Constraints.model_fields)
    assert len(declared) >= 4, f"the census is looking at {len(declared)} constraint fields"
    # The two the screen consumes: the floor every judged screen is measured against, and the
    # top of the band, which reaches the screens that take one and is *reported* on the
    # elements that do not.
    consumed = {"min_safety_factor", "max_safety_factor"}
    # Not a bound at all: `margins` records conservatism already applied, and is read by
    # `anvilate.margin.MarginLedger`. It asks nothing of the part, so there is no verdict
    # for the card to withhold, and a NOT_EVALUATED entry for it would block a sound card.
    recorded = {"margins"}
    unaccounted = declared - set(_UNSCREENED_CONSTRAINTS) - consumed - recorded
    assert not unaccounted, (
        f"these bounds are declared by a spec and neither screened nor reported: "
        f"{sorted(unaccounted)}"
    )
    stale = set(_UNSCREENED_CONSTRAINTS) - declared
    assert not stale, f"the unscreened table names fields Constraints does not have: {stale}"
    for field, reason in _UNSCREENED_CONSTRAINTS.items():
        assert reason.strip(), f"{field} is listed as unscreened with no reason"


def _classified_cases():
    from anvilate.loads import LoadNature

    return [
        LoadCase(
            name="self weight",
            kind=LoadKind.STATIC,
            applied_to="top",
            force=_q("10 kN"),
            nature=LoadNature.DEAD,
        ),
        LoadCase(
            name="hook load",
            kind=LoadKind.STATIC,
            applied_to="top",
            force=_q("60 kN"),
            nature=LoadNature.LIVE,
        ),
    ]


def test_a_declared_combination_basis_names_its_governing_combination():
    """The machinery was complete and joined to nothing.

    `DesignSpec.combination_set` resolves the basis and `DesignSpec.combination_evidence`
    selects the governing combination by the same rule `combination_scorecard` screens with —
    and both were reachable only from a caller who already knew to call them, so a document
    declaring `asce7_lrfd` screened as though it had said nothing.
    """
    card = screen_spec(_lug_spec(load_cases=_classified_cases(), combination_basis="asce7_lrfd"))
    entry = next(e for e in card.entries if e.name == "load combination")
    assert entry.status is CheckStatus.PASS
    assert "governs under ASCE 7-22 LRFD" in entry.detail
    assert entry.reference == "ASCE 7-22 §2.3.1"
    # The demand is the factored one, not a load read off a case: 1.2 x 10 + 1.6 x 60 kN.
    assert "108000 N" in entry.detail


def test_a_seismic_basis_with_no_acceleration_lands_on_the_card_rather_than_raising():
    """A spec that asks for the seismic set and does not say what to factor it against is a
    fact about the document, so it is a NOT_EVALUATED entry — not an exception out of
    `screen_spec`, which would take the rest of the card with it."""
    card = screen_spec(
        _lug_spec(load_cases=_classified_cases(), combination_basis="asce7_lrfd_seismic")
    )
    entry = next(e for e in card.entries if e.name == "load combination")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "seismic_design_acceleration" in entry.detail
    assert any(e.name.startswith("padeye") for e in card.entries), "the rest of the card ran"


def test_an_unclassified_case_makes_the_combination_not_evaluated():
    """The demand was summed from part of the declared loads, so the combination that
    'governs' governs over a subset — which is the one way this entry could mislead."""
    unclassified = LoadCase(
        name="hook", kind=LoadKind.STATIC, applied_to="top", force=_q("60 kN"), nature=None
    )
    card = screen_spec(_lug_spec(load_cases=[unclassified], combination_basis="asce7_lrfd"))
    entry = next(e for e in card.entries if e.name == "load combination")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "summed from part of the declared loads" in entry.detail
    assert entry.reference is None, "a demand summed from part of the loads cites no clause"


def test_a_spec_with_no_combination_basis_gets_no_combination_entry():
    card = screen_spec(_lug_spec(load_cases=_classified_cases()))
    assert "load combination" not in [e.name for e in card.entries]


def test_a_declared_geometric_tolerance_is_reported_as_unscreened():
    """Counting them in the provenance roll-up is not looking at them.

    A spec's `GeometricTolerance` is a different type from `anvilate.gdt.FeatureControlFrame`
    — the semantic layer that could check it — and nothing converts one to the other. So a
    declared position control was carried into the evidence record and screened by nothing.
    """
    from anvilate.spec import GeometricCharacteristic, GeometricTolerance

    control = GeometricTolerance(
        characteristic=GeometricCharacteristic.POSITION,
        tolerance=_q("0.1 mm"),
        feature="bore",
        datums=["A"],
        diametral=True,
    )
    card = screen_spec(_lug_spec(geometric_tolerances=[control]))
    entry = next(e for e in card.entries if e.name == "geometric tolerance")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "position" in entry.detail
    assert card.status is CheckStatus.NOT_EVALUATED
    assert "geometric tolerance" not in [e.name for e in screen_spec(_lug_spec()).entries]


def test_an_imported_interface_is_not_evaluated_rather_than_skipped():
    """It names another spec's published contract, and a screen of one document cannot fetch
    another — so it was skipped by a `continue` and a spec whose geometry is designed against
    a contract nobody read screened exactly like one that imports nothing."""
    from anvilate.spec.ir import ImportedInterface

    imported = ImportedInterface(source_spec="gearbox", contract="mounting_face", tag="pilot")
    card = screen_spec(_lug_spec(interfaces=[imported]))
    entry = next(e for e in card.entries if e.name == "interface resolution: pilot")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "mounting_face" in entry.detail and "gearbox" in entry.detail
    assert card.status is CheckStatus.NOT_EVALUATED


# Every field a spec can declare, and what answers it. The point of the census below is that
# a field added to `DesignSpec` cannot land and be quietly ignored — the failure this file has
# now found five times in one form or another.
_ANSWERED_BY_A_CHECK = {
    "material": "material resolution",
    "interfaces": "interface resolution",
    "dimensions": "tolerance achievability",
    "chains": "stack-up",
    "geometric_tolerances": "geometric tolerance",
    "load_cases": "load classification",
    "combination_basis": "load combination",
    "seismic_design_acceleration": "read by combination_set for a seismic basis",
    "seismic_redundancy_factor": "read by combination_set for a seismic basis",
    "element_type": "the pack screen it selects, or the T1 gap naming it",
    "element_params": "the pack screen it selects, or the T1 gap naming it",
    "constraints": ("min_safety_factor and max_safety_factor are consumed; the rest are reported"),
    "manufacturing": (
        "the process picks the tolerance floor, the class resolves, min_wall is reported"
    ),
    "acceptance": "the tiers it demands are what produce the entries",
    "budgets": "one budget entry each, evaluated against the checks its contributors bind to",
    "environment": (
        "read by the failure-mode catalogue, whose coverage `anvilate check` states beside the "
        "verdict"
    ),
    "constraint_topology": "constraint topology, and the qualifier on every element check",
    "keepouts": "one keepout entry each, not evaluated until intrusion is measured on geometry",
    "assembly": "the build order, each adjustment's reach in its state, and inspectability",
    "carbon": "one embodied carbon entry, judged against the declared budget",
    "supports": "the T3 FEA run, or an FEA supports entry when no T3 tier was requested",
    "duty_cycle": "one duty-cycle fatigue entry, Miner's damage per life by event",
    "sources": (
        "an unconfirmed agent reading is one entry and a note on each check that used it; a "
        "cited file that is found is held to its recorded digest"
    ),
}
_NOT_A_CLAIM_ABOUT_THE_PART = {
    "anvilate_spec": "the schema version the document was written against",
    "name": "an identifier for the part",
    "description": "prose for a reader",
    "units": "the system the quantities are rendered in",
    "exports": "contracts this part publishes for others, not a property of this one",
    "item_class": "which of a bound profile's rules apply; the profile puts them on the card",
    "study_derived": "a record of which search chose which values, not a claim about the part",
}


def test_every_field_a_spec_declares_is_answered_or_named():
    """The census. A field that is neither screened nor reported is a claim the document
    makes and the card is silent about — which is how `max_mass`, a declared element under
    the wrong tier, an unscreened tolerance band, an imported interface and a combination
    basis all came to be missing at once."""
    declared = set(DesignSpec.model_fields)
    assert len(declared) >= 15, f"the census is looking at {len(declared)} spec fields"
    unaccounted = declared - set(_ANSWERED_BY_A_CHECK) - set(_NOT_A_CLAIM_ABOUT_THE_PART)
    assert not unaccounted, (
        f"these are declarable and neither answered on the card nor listed as not being a "
        f"claim about the part: {sorted(unaccounted)}"
    )
    stale = (set(_ANSWERED_BY_A_CHECK) | set(_NOT_A_CLAIM_ABOUT_THE_PART)) - declared
    assert not stale, f"the census names fields DesignSpec does not have: {sorted(stale)}"


def _manufactured(**fields):
    from anvilate.spec import Manufacturing, ManufacturingProcess

    return _lug_spec(
        manufacturing=Manufacturing(process=ManufacturingProcess.CNC_MILLING, **fields)
    )


def test_a_general_tolerance_class_written_the_way_a_drawing_writes_it_is_a_verdict():
    """`tolerance_class` is a reference, and it was resolved only when the evidence bundle
    was assembled.

    So a document writing the class the way a drawing writes it — `ISO2768-m` — screened to
    PASS, and then raised `'iso2768-m' is not a valid ToleranceClass` out of the bundle. Two
    surfaces disagreeing about the same document, and the one a user runs first said nothing.
    """
    card = screen_spec(_manufactured(tolerance_class="ISO2768-m"))
    entry = next(e for e in card.entries if e.name == "general tolerance class")
    assert entry.status is CheckStatus.FAIL
    assert "ISO2768-m" in entry.detail
    assert card.status is CheckStatus.FAIL

    resolved = screen_spec(_manufactured(tolerance_class="medium"))
    good = next(e for e in resolved.entries if e.name == "general tolerance class")
    assert good.status is CheckStatus.PASS and "ISO 2768 medium" in good.detail
    # A near miss is named, which is the whole of the retrieval rule.
    typo = screen_spec(_manufactured(tolerance_class="mediun"))
    assert (
        "did you mean medium"
        in next(e for e in typo.entries if e.name == "general tolerance class").detail
    )


def test_a_declared_min_wall_is_reported_and_never_silently_dropped():
    """A bound `Manufacturing` said in its own docstring was checked, and nothing read.

    The entry always exists when the field does. What it *says* is now about the walls the
    document declares rather than about a missing geometry kernel — see the three tests
    above — but the property this one holds is the original one: declaring a `min_wall` can
    never leave the card silent about it.
    """
    card = screen_spec(_manufactured(min_wall=_q("2 mm")))
    entry = next(e for e in card.entries if e.name == "minimum wall")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "2 mm" in entry.detail
    assert "no geometry is generated" not in entry.detail, (
        "the reason has to be true of the document in front of it"
    )
    # And a spec that declares neither gets neither entry.
    plain = [e.name for e in screen_spec(_lug_spec()).entries]
    assert "minimum wall" not in plain and "general tolerance class" not in plain


def test_the_card_and_the_evidence_bundle_agree_about_a_tolerance_class():
    """The two surfaces that disagreed. The screen now refuses what the bundle refuses, and
    the bundle still builds for what the screen accepts."""
    from anvilate.evidence import collect_provenance
    from anvilate.standards import default_components_db, default_materials_db

    good = _manufactured(tolerance_class="medium")
    collect_provenance(good, materials=default_materials_db(), components=default_components_db())

    bad = _manufactured(tolerance_class="ISO2768-m")
    assert screen_spec(bad).status is CheckStatus.FAIL
    with pytest.raises(ValueError, match="not a valid ToleranceClass"):
        collect_provenance(
            bad, materials=default_materials_db(), components=default_components_db()
        )


def test_a_declared_displacement_limit_is_reported_and_says_where_it_belongs():
    """`acceptance.max_displacement` is a limit the user states, read by nothing.

    The pack screens take their deflection limit from the element itself — a beam member's
    `deflection_limit` — so the one written on the acceptance criteria reached nothing. The
    entry says that rather than only reporting a gap, because the reader's next question is
    where to put it.
    """
    from anvilate.units import Quantity

    card = screen_spec(
        _lug_spec(
            acceptance=AcceptanceCriteria(
                tiers=[ValidationTier.T1_ANALYTICAL], max_displacement=Quantity.parse("5 mm")
            )
        )
    )
    entry = next(e for e in card.entries if e.name == "displacement limit")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "5 mm" in entry.detail and "deflection_limit" in entry.detail
    assert card.status is CheckStatus.NOT_EVALUATED
    assert "displacement limit" not in [e.name for e in screen_spec(_lug_spec()).entries]


# The two sub-models that carry bounds of their own. `Constraints` has its own census above;
# these are the other places a document states a number that something has to answer for.
_ACCEPTANCE_FIELDS = {
    "tiers": "the tiers it demands are what produce the entries",
    "max_displacement": "reported as unscreened, naming where the limit does belong",
    "fea_convergence_tol": "answered by the T3 gap entry, which names the convergence criterion",
    "min_frequency": (
        "judged by a T3 run against the first natural frequency, or reported unjudged when no "
        "T3 tier was requested"
    ),
    "depth": (
        "gates which families run; the ones it defers are out-of-depth entries naming what "
        "would have driven them and the depth that would screen them"
    ),
}
_MANUFACTURING_FIELDS = {
    "process": "selects the achievable-tolerance floor a T2 screen compares against",
    "tolerance_class": "resolved on the card, near misses named",
    "min_wall": "reported as unscreened; a wall is measured on built geometry",
}


def test_every_bound_a_document_states_outside_constraints_is_accounted_for():
    """The same census as `Constraints`, one level down, where `max_displacement`,
    `tolerance_class` and `min_wall` were all sitting unread at once."""
    from anvilate.spec import AcceptanceCriteria as Acceptance
    from anvilate.spec import Manufacturing

    for model, accounted in (
        (Acceptance, _ACCEPTANCE_FIELDS),
        (Manufacturing, _MANUFACTURING_FIELDS),
    ):
        declared = set(model.model_fields)
        assert declared, f"{model.__name__} declares no fields; the census is looking at nothing"
        assert declared == set(accounted), (
            f"{model.__name__}: unaccounted {sorted(declared - set(accounted))}, "
            f"named but gone {sorted(set(accounted) - declared)}"
        )
        for field, reason in accounted.items():
            assert reason.strip(), f"{model.__name__}.{field} is accounted for with no reason"


def _bad_fit_dimension():
    from anvilate.tolerance.explicit import FitTolerance

    return ToleranceDimension(
        tag="bore", nominal=_q("35 mm"), tolerance=FitTolerance(designation="H77")
    )


def test_a_fit_designation_the_table_does_not_carry_is_an_entry_not_a_crash():
    """`dimension.resolve()` is where a fit designation is looked up, and it sat outside the
    try that catches exactly this error two lines below it.

    So a spec declaring `H77` raised `ToleranceRangeError` out of `screen_spec` and took the
    whole card with it — the material check, the element's verdicts, everything. A
    designation the table does not carry is a fact about the document.
    """
    card = screen_spec(
        _lug_spec(
            dimensions=[_bad_fit_dimension()],
            acceptance=AcceptanceCriteria(tiers=[ValidationTier.T2_DFM]),
        )
    )
    entry = next(e for e in card.entries if e.name == "tolerance achievability: bore")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "IT77" in entry.detail
    # The rest of the card survived, which is the whole point of catching it here.
    assert any(e.name == "material resolution" for e in card.entries)


def test_a_chain_over_an_unresolvable_dimension_is_an_entry_not_a_crash():
    """The same error one layer along: analysing a chain resolves the dimensions it links."""
    from anvilate.spec.ir import ChainLink, DimensionChain

    chain = DimensionChain(
        name="gap",
        links=[ChainLink(dimension="bore", direction=1)],
        required_min=_q("0.1 mm"),
        required_max=_q("0.3 mm"),
    )
    card = screen_spec(
        _lug_spec(
            dimensions=[_bad_fit_dimension()],
            chains=[chain],
            acceptance=AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL]),
        )
    )
    entry = next(e for e in card.entries if e.name == "stack-up chains")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "IT77" in entry.detail
    assert any(e.name.startswith("padeye") for e in card.entries), "the element still screened"


def _adversarial_specs() -> dict[str, DesignSpec]:
    """Documents that are valid per the schema and hostile to the screen.

    Every one of these is something a person can write down and hand to `anvilate check`.
    Two of them raised out of `screen_spec` before this file caught them, and a traceback
    where a scorecard was owed is the one answer the command must never give.
    """
    from anvilate.spec.ir import (
        ChainLink,
        DimensionChain,
        ImportedInterface,
        StandardComponentInterface,
    )
    from anvilate.tolerance.explicit import FitTolerance

    bad_fit = ToleranceDimension(
        tag="bore", nominal=_q("35 mm"), tolerance=FitTolerance(designation="H77")
    )
    oversize = ToleranceDimension(
        tag="bore", nominal=_q("10 m"), tolerance=FitTolerance(designation="H7")
    )
    t2 = AcceptanceCriteria(tiers=[ValidationTier.T2_DFM])
    return {
        "a fit designation the table does not carry": _lug_spec(
            dimensions=[bad_fit], acceptance=t2
        ),
        "a nominal past the end of the ISO 286 table": _lug_spec(
            dimensions=[oversize], acceptance=t2
        ),
        "a chain over an unresolvable dimension": _lug_spec(
            dimensions=[bad_fit],
            chains=[
                DimensionChain(
                    name="gap",
                    links=[ChainLink(dimension="bore", direction=1)],
                    required_min=_q("0.1 mm"),
                    required_max=_q("0.3 mm"),
                )
            ],
        ),
        "a chain naming a dimension nobody declared": _lug_spec(
            chains=[
                DimensionChain(
                    name="gap",
                    links=[ChainLink(dimension="absent", direction=1)],
                    required_min=_q("0.1 mm"),
                    required_max=_q("0.3 mm"),
                )
            ]
        ),
        "a seismic basis with no acceleration": _lug_spec(
            load_cases=_classified_cases(), combination_basis="asce7_lrfd_seismic"
        ),
        "an unknown material": _lug_spec(material=MaterialRef(ref="NOT-A-REAL-ALLOY")),
        "an unknown standard component": _lug_spec(
            interfaces=[StandardComponentInterface(ref="NEMA-999", tag="pilot")]
        ),
        "an imported contract nobody can fetch": _lug_spec(
            interfaces=[ImportedInterface(source_spec="other", contract="face", tag="pilot")]
        ),
        "an element tag no pack registers": _lug_spec(element_type="lifting_lugg"),
        "element params the pack model refuses": _lug_spec(
            element_type="lifting_lug", element_params={"name": "bare"}
        ),
        "a structure whose member is unknown": _lug_spec(
            element_type="structure",
            element_params={"members": [{"element_type": "nope", "element_params": {}}]},
        ),
        "a general tolerance class nobody can resolve": _manufactured(tolerance_class="ISO2768-m"),
        # The document a person actually writes: the alloy is named twice, once for the spec
        # and once inside the element, and both are the same wrong string. The first version
        # of this corpus changed only the spec's, and missed the crash the command hit on
        # its first run.
        "an alloy the database does not carry, named in the element too": _lug_spec(
            material=MaterialRef(ref="NOT-A-REAL-ALLOY"),
            element_params={**_lug_spec().element_params, "material": "NOT-A-REAL-ALLOY"},
        ),
    }


@pytest.mark.parametrize("label", sorted(_adversarial_specs()))
def test_the_screen_answers_a_hostile_document_rather_than_raising(label):
    """The rule this corpus exists for: `screen_spec` returns a card for anything the schema
    accepts. A fact about the document belongs on the card, where a reader sees it and the
    exit code carries it — not in a traceback that loses every other check with it."""
    card = screen_spec(_adversarial_specs()[label])
    assert card.entries, f"{label}: the screen returned an empty card"
    assert card.status is not CheckStatus.PASS, f"{label}: this document must not pass"
    # Whatever went wrong, the checks that had nothing to do with it still ran.
    assert any(e.name == "material resolution" for e in card.entries), label


def test_a_pack_screen_that_refuses_the_document_lands_on_the_card():
    """A pack screen's own refusals are facts about the document, and they were uncaught.

    `element_params` naming an alloy the database does not carry raised `UnknownMaterialError`
    out of `screen_spec`, so `anvilate check` printed a traceback where it owed a card — and
    the material entry that says exactly what is wrong, with the near misses, was two lines
    further down the same call.
    """
    spec = _lug_spec(
        material=MaterialRef(ref="NOT-A-REAL-ALLOY"),
        element_params={**_lug_spec().element_params, "material": "NOT-A-REAL-ALLOY"},
    )
    card = screen_spec(spec)
    refused = next(e for e in card.entries if e.name == "T1 analytical")
    assert refused.status is CheckStatus.NOT_EVALUATED
    # The refusal's own sentence, not the exception's class name and repr.
    assert "unknown material 'NOT-A-REAL-ALLOY'" in refused.detail
    assert "UnknownMaterialError" not in refused.detail
    resolution = next(e for e in card.entries if e.name == "material resolution")
    assert resolution.status is CheckStatus.FAIL
    assert "did you mean" in resolution.detail or "nothing among" in resolution.detail


def test_a_screen_that_is_simply_broken_still_raises(monkeypatch):
    """The other half of that catch, and the reason it names two exception types rather than
    catching everything: a TypeError out of a pack screen is this library's bug, not the
    document's, and reporting it as a tri-state result would file our own defect under
    'not evaluated' on the user's card."""
    from anvilate import screening

    model, _screen = screening.element_registry()["lifting_lug"]

    def broken(element, **keywords):
        raise TypeError("screen_lifting_lug() got an unexpected keyword argument")

    registry = {**screening.element_registry(), "lifting_lug": (model, broken)}
    monkeypatch.setattr(screening, "element_registry", lambda: registry)
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        screen_spec(_lug_spec())


def test_every_pack_screen_returns_at_least_one_check_for_its_own_example():
    """The claim the empty-card fallback rests on, measured over all 53 registered screens.

    `screen_one` ends with `if not card.entries`, excused as "every pack screen returns at
    least one check". That fallback is itself an entry -- "the <tag> screen produced no
    checks", NOT_EVALUATED -- so a screen that regressed to returning nothing would be
    reported as an unscreened tier, and `screen_spec(spec).entries` stays truthy either way.
    The catalogue test that screens every example asserts exactly that truthiness, so it
    cannot see the difference: the fallback rescues the card it is measuring.

    This calls each screen directly, with the example `element_examples.json` holds for it,
    and asks the only question the fallback's reason makes a claim about.
    """
    import inspect
    import json
    from pathlib import Path

    from anvilate.screening import element_registry

    examples = json.loads(
        (
            Path(__file__).resolve().parents[1]
            / "src"
            / "anvilate"
            / "packs"
            / "element_examples.json"
        ).read_text(encoding="utf-8")
    )
    registry = element_registry()
    assert set(examples) == set(registry), sorted(set(examples) ^ set(registry))
    assert len(registry) >= 50, f"the registry holds {len(registry)} screens"
    empty = []
    for tag, document in sorted(examples.items()):
        model, screen = registry[tag]
        parameters = inspect.signature(screen).parameters
        keywords = {"required_safety_factor": 2.0} if "required_safety_factor" in parameters else {}
        card = screen(model.model_validate(document), **keywords)
        if not card.entries:
            empty.append(tag)
    assert not empty, f"these screens returned no checks for their own example: {empty}"


def test_a_screen_that_returns_nothing_is_reported_rather_than_dropped():
    """And the fallback the test above makes a claim about still works.

    Both halves matter: the claim is that no screen returns an empty card, and the fallback
    is what happens if one ever does. A card with no entries must not vanish from the
    scorecard -- the element would be silently unscreened, which is the shape this module
    spends its length refusing.
    """
    from anvilate import screening
    from anvilate.scorecard import Scorecard

    model, _screen = screening.element_registry()["lifting_lug"]
    registry = {**screening.element_registry(), "lifting_lug": (model, lambda e, **k: Scorecard())}
    monkeypatched = pytest.MonkeyPatch()
    try:
        monkeypatched.setattr(screening, "element_registry", lambda: registry)
        card = screen_spec(_lug_spec())
    finally:
        monkeypatched.undo()
    entry = next(e for e in card.entries if "produced no checks" in e.detail)
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "lifting_lug" in entry.detail


def test_a_declared_band_makes_an_over_engineered_check_say_so():
    """`OVER_MARGIN` has been first-class in the scorecard, the exit codes and the QIF export
    since they were written, and reachable only from a `target_safety_factor` argument no
    document could set. `constraints.max_safety_factor` is how a document asks for it."""
    band = Constraints(
        min_safety_factor=Provenanced.stated(2.0), max_safety_factor=Provenanced.stated(3.0)
    )
    card = screen_spec(_lug_spec(constraints=band))
    tension = next(e for e in card.entries if e.name == "padeye net tension")
    assert tension.status is CheckStatus.OVER_MARGIN
    assert "over-engineered" in tension.detail
    assert tension.upper_safety_factor == 3.0
    # Over margin is passing, not blocking: the exit code a caller branches on stays 0.
    assert card.passed

    # And the same lug with no band declared screens exactly as it did before.
    plain = screen_spec(_lug_spec())
    assert next(e for e in plain.entries if e.name == "padeye net tension").status is (
        CheckStatus.PASS
    )


def test_the_band_reaches_an_element_whose_screen_takes_no_such_argument():
    """One of the twenty-four screens takes a `target_safety_factor`. A document asking to be
    told where it is over-engineered must not be answered "this screen cannot" for the other
    twenty-three.

    The band is applied to the *entry*, which every screen produces and which carries both
    numbers the judgement needs — so it reaches a bolted connection exactly as it reaches the
    lug whose screen takes the argument itself.
    """
    band = Constraints(
        min_safety_factor=Provenanced.stated(2.0), max_safety_factor=Provenanced.stated(3.0)
    )
    card = screen_spec(
        _lug_spec(
            element_type="bolted_connection",
            element_params={
                "name": "splice",
                "bolt_diameter": _q("20 mm"),
                "plate_thickness": _q("10 mm"),
                "load": _q("15 kN"),
                "bolt_material": "ASTM-A36",
                "plate_material": "ASTM-A36",
            },
            constraints=band,
        )
    )
    bearing = next(e for e in card.entries if e.name == "splice plate bearing")
    assert bearing.status is CheckStatus.OVER_MARGIN
    assert bearing.upper_safety_factor == 3.0
    assert "exceeds target band 2.00–3.00" in bearing.detail
    assert card.status is CheckStatus.OVER_MARGIN
    # A check that is not a safety-factor check is left alone by the band.
    material = next(e for e in card.entries if e.name == "material resolution")
    assert material.status is CheckStatus.PASS
    assert material.upper_safety_factor is None


def test_the_screening_pages_table_is_the_models_own_fields():
    """The page answers the document field by field, in a table. A table is exactly the shape
    that goes stale: a field renamed or a bound added leaves a row describing a spec nobody
    can write.

    So every name the table quotes must be a field some spec model has, and every bound the
    module reports as unscreened must appear in the row that lists them.

    **And the table is held in the other direction too**, which is the half that was missing.
    The dotted names were resolved against their models and the *bare* ones — `chains`,
    `dimensions`, `element_type`, half the names on the page — were not looked at, so a
    renamed top-level field would have gone on being documented under its old spelling. Nor
    did anything require a field the census calls answered to appear here at all:
    `load_cases` and the two seismic fields were screened, entered on the card, and absent
    from the table a reader consults to find out what their document gets back. A census that
    lives in a Python dict is not the documentation; this table is.
    """
    import re
    from pathlib import Path

    from anvilate.screening import _UNSCREENED_CONSTRAINTS
    from anvilate.spec import AcceptanceCriteria, Manufacturing

    page = (Path(__file__).resolve().parent.parent / "docs" / "spec-screening.md").read_text()
    start = page.index("| The document says |")
    table = page[start : page.index("A census test holds that table")]
    assert table.count("\n|") >= 10, "the field-by-field table on spec-screening.md has shrunk"

    models = {
        "constraints": Constraints,
        "acceptance": AcceptanceCriteria,
        "manufacturing": Manufacturing,
    }
    unknown = []
    quoted = sorted(set(re.findall(r"`([a-z_]+(?:\.[a-z_]+)?)`", table)))
    assert len(quoted) >= 15, f"the table quotes {len(quoted)} names; it has lost most of them"
    for name in quoted:
        root, dot, leaf = name.partition(".")
        if dot:
            model = models.get(root)
            if model is None or leaf not in model.model_fields:
                unknown.append(name)
        # A bare name is a top-level field of the document, and the row for one of the three
        # container fields quotes it dotted — so a bare name that `DesignSpec` does not carry
        # is prose that reads exactly like a field, which is how `interface` sat in this table
        # for a field actually spelled `interfaces`.
        elif root not in DesignSpec.model_fields:
            unknown.append(name)
    assert not unknown, f"the table names fields no spec model has: {unknown}"

    # Every field the census calls answered has a row here. `constraints`, `manufacturing`
    # and `acceptance` are the containers, quoted dotted rather than bare.
    containers = set(models) - {"constraints"} | {"constraints"}
    for field in _ANSWERED_BY_A_CHECK:
        if field in containers:
            assert f"`{field}." in table, f"{field} is answered and no row quotes any of it"
        else:
            assert f"`{field}`" in table, (
                f"{field} is answered on the card and the page's field-by-field table does "
                f"not mention it, so a reader cannot find out what their document gets back"
            )

    for field in _UNSCREENED_CONSTRAINTS:
        assert f"`constraints.{field}`" in table or f"`{field}`" in table, (
            f"{field} is reported as unscreened and the page's table does not mention it"
        )


def test_every_screened_card_serialises_to_strict_json():
    """The payload `anvilate check --format json` and the MCP result are made of.

    Both surfaces serialise a scorecard with `model_dump(mode="json")`, and that keeps a
    non-finite float as the bare token `Infinity` or `NaN`. Neither is in the JSON grammar:
    Python writes and reads them, and a JavaScript, Go or schema-validating consumer rejects
    the whole payload.

    The calculation report already solved this for its own surface — `report/document.py`
    spells non-finite floats as `__nonfinite:inf__` tokens that round-trip, and
    `test_the_calc_record_is_strict_json_even_with_an_infinite_safety_factor` says why
    nulling them instead was rejected: it made the archived evidence for exactly the
    strongest-passing checks unloadable.

    The scorecard payload has the same exposure and no such encoding. **What keeps the two
    machine surfaces parseable is that no pack screen produces a non-finite safety factor.**
    An infinite one is reachable through the public `weld_fatigue_scorecard` and the three
    Goodman-family helpers — a weld range below the fatigue cutoff does no damage, so its
    factor is genuinely infinite — and no pack calls them. That is a property, not a
    guarantee, so it is held here over every spec the suite can hand the screen. The day a
    pack screens fatigue this fails, and the fix is to give the payload the report's token
    encoding, not to drop the value.
    """
    import json

    specs = dict(_adversarial_specs())
    specs["the ordinary golden spec"] = _spec()
    unparseable = []
    for label, spec in sorted(specs.items()):
        payload = screen_spec(spec).model_dump(mode="json")
        try:
            json.dumps(payload, allow_nan=False)
        except ValueError as error:
            unparseable.append(f"{label}: {error}")
    assert len(specs) >= 10, f"only {len(specs)} specs were screened; the corpus shrank"
    assert not unparseable, (
        "these screened cards serialise to a payload that is not strict JSON, so the CLI's "
        "`--format json` and the MCP result are unreadable to a consumer that is not "
        "Python:\n  " + "\n  ".join(unparseable)
    )


def test_seismic_parameters_declared_without_a_seismic_basis_are_reported():
    """S_DS and rho are parameters *of* the ASCE 7 seismic combination sets.

    `DesignSpec.combination_set` reads them only for `asce7_lrfd_seismic` and
    `asce7_asd_seismic`, so a document that states them without declaring the basis has
    stated a seismic design and had it dropped — a clean PASS with no mention. That is the
    same silent green `acceptance.max_displacement` and `manufacturing.min_wall` already
    report, reachable through a field the published schema advertises.

    Found by asking which published spec fields no example demonstrates: five, of which
    `max_cost` and `max_displacement` were already answered and these were not.
    """
    for override, quoted in (
        ({"seismic_design_acceleration": 0.4}, "seismic_design_acceleration 0.4"),
        ({"seismic_redundancy_factor": 1.3}, "seismic_redundancy_factor 1.3"),
    ):
        card = screen_spec(_lug_spec(**override))
        entry = next(e for e in card.entries if e.name == "seismic parameters")
        assert entry.status is CheckStatus.NOT_EVALUATED
        assert quoted in entry.detail
        assert "asce7_lrfd_seismic" in entry.detail, "the detail does not say what would read it"
        assert not card.passed, "a declared seismic parameter nothing read is not a pass"

    # Both at once are one entry, not two.
    both = screen_spec(_lug_spec(seismic_design_acceleration=0.4, seismic_redundancy_factor=1.3))
    seismic = [e for e in both.entries if e.name == "seismic parameters"]
    assert len(seismic) == 1
    assert "and seismic_redundancy_factor 1.3" in seismic[0].detail

    # And declaring the basis that reads them takes the entry away.
    applied = screen_spec(
        _lug_spec(
            combination_basis="asce7_lrfd_seismic",
            seismic_design_acceleration=0.4,
            seismic_redundancy_factor=1.3,
        )
    )
    assert not [e for e in applied.entries if e.name == "seismic parameters"]

    # The default rho is not a declaration.
    plain = screen_spec(_lug_spec())
    assert not [e for e in plain.entries if e.name == "seismic parameters"]


def test_an_fea_tolerance_without_the_tier_that_consumes_it_is_reported():
    """Asking for `T3_fea` already reports the tier unbuilt. Declaring the tolerance and
    *not* asking for the tier said nothing at all."""
    declared = screen_spec(
        _lug_spec(
            acceptance=AcceptanceCriteria(
                tiers=[ValidationTier.T1_ANALYTICAL], fea_convergence_tol=0.01
            )
        )
    )
    entry = next(e for e in declared.entries if e.name == "FEA convergence tolerance")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "fea_convergence_tol 0.01" in entry.detail
    assert "T3_fea" in entry.detail, "the detail does not say what to add to hear about it"

    # With the tier requested, the tier's own entry covers it and this one steps aside.
    requested = screen_spec(
        _lug_spec(
            acceptance=AcceptanceCriteria(
                tiers=[ValidationTier.T1_ANALYTICAL, ValidationTier.T3_FEA],
                fea_convergence_tol=0.01,
            )
        )
    )
    assert not [e for e in requested.entries if e.name == "FEA convergence tolerance"]
    assert [e for e in requested.entries if e.name.startswith("T3")]


def test_supports_without_the_tier_that_reads_them_are_reported():
    """`supports` hold the part for a T3 run and nothing else reads them, so declaring them
    without asking for T3 is reported, like the convergence tolerance above."""
    from anvilate.spec import Support

    held = (Support(tag="pin_bore"),)
    entry = next(e for e in screen_spec(_lug_spec(supports=held)).entries
                 if e.name == "FEA supports")  # fmt: skip
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "pin_bore" in entry.detail and "T3_fea" in entry.detail
    requested = screen_spec(_lug_spec(supports=held, acceptance=AcceptanceCriteria(
        tiers=[ValidationTier.T1_ANALYTICAL, ValidationTier.T3_FEA])))  # fmt: skip
    assert not [e for e in requested.entries if e.name == "FEA supports"]
    assert not [e for e in screen_spec(_lug_spec()).entries if e.name == "FEA supports"]


def test_a_frequency_floor_without_the_tier_that_judges_it_is_reported():
    """`acceptance.min_frequency` is judged only by a T3 run, which solves the modes, so a
    floor declared without asking for T3 is reported, like `supports` above."""
    from anvilate.units import Quantity

    floor = Quantity.parse("150 Hz")
    alone = _lug_spec(acceptance=AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL],
                                                    min_frequency=floor))  # fmt: skip
    entry = next(e for e in screen_spec(alone).entries if e.name == "natural frequency limit")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "150 Hz" in entry.detail and "T3_fea" in entry.detail
    assert [n.declaration for n in entry.needs] == ["acceptance.tiers"]
    both = [ValidationTier.T1_ANALYTICAL, ValidationTier.T3_FEA]
    asked = AcceptanceCriteria(tiers=both, min_frequency=floor)
    requested = screen_spec(_lug_spec(acceptance=asked))
    assert not [e for e in requested.entries if e.name == "natural frequency limit"]


def test_a_published_interface_contract_is_reported_rather_than_dropped():
    """`exports` is a claim a downstream part designs against, and no screen read it.

    `validation-gauntlet` requires that "a screen SHALL further answer **every claim the
    document makes**". `DesignSpec.exports` publishes a mating plane and a hole pattern for
    another part to mate to; it is validated, it is in the published JSON schema, and the
    only `.exports` anything in `src/` reads is `BundleSections.exports` — a different field
    holding records of artifacts already emitted. So a document could publish a contract and
    have it reach no screen at all.

    Found by taking the requirement literally: every `DesignSpec` field, declared in turn,
    against what the card says about it.
    """
    from anvilate.spec.ir import HolePattern, InterfaceContract

    contract = InterfaceContract(
        name="mount_pattern",
        mating_plane="face_a",
        pattern=HolePattern(diameter=_q("40 mm"), hole_count=4, hole_size=_q("5 mm")),
    )
    plain = screen_spec(_lug_spec())
    assert not [e for e in plain.entries if e.name == "published interface contracts"]

    published = screen_spec(_lug_spec(exports=[contract]))
    entry = next(e for e in published.entries if e.name == "published interface contracts")
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "mount_pattern" in entry.detail, "the entry does not name what was published"
    assert "built geometry" in entry.detail, "the entry does not say what checking it takes"
    assert not published.passed, "a contract nobody screened is not a pass"

    # Two contracts are one entry naming both, like the seismic pair.
    second = contract.model_copy(update={"name": "pilot_bore"})
    both = screen_spec(_lug_spec(exports=[contract, second]))
    entries = [e for e in both.entries if e.name == "published interface contracts"]
    assert len(entries) == 1
    assert "mount_pattern" in entries[0].detail and "pilot_bore" in entries[0].detail


# Every `DesignSpec` field, and what answers it. `validation-gauntlet` requires that "a screen
# SHALL further answer every claim the document makes", which makes this an enumeration rather
# than a judgement: a field is either screened, reported unscreened, or metadata with nothing
# to screen — and the third needs a reason.
#
# Three fields reached nothing before this census was written: both seismic parameters (read
# only by a seismic combination basis) and `acceptance.fea_convergence_tol` (read only by the
# unbuilt T3 tier). A fourth, `exports`, was found by the census itself — its only reader in
# `src/` was `BundleSections.exports`, a different field.
_NOTHING_TO_SCREEN = {
    "anvilate_spec": "the schema version is a fact about the document, not a claim about the part",
    "name": "an identifier; there is no engineering claim in a name",
    "description": "prose for a human reader, with nothing to check it against",
    "units": "the system every rendered figure is stated in, applied rather than screened",
    "combination_basis": "resolved into a combination set, whose own entry reports the result",
    "item_class": (
        "the class an industry profile screens the part as; with a profile bound, its "
        "required checks for that class reach the card, and without one it says nothing"
    ),
    "study_derived": (
        "provenance: which applied search chose which values, with its seed and record "
        "digest; the values themselves are screened where they sit"
    ),
}


def test_every_spec_field_is_screened_reported_or_reasoned_metadata():
    """The requirement is a universal, so this is an enumeration and not a judgement.

    A field added to `DesignSpec` and read by nothing produces a clean PASS over a document
    that stated something — the silent green this library exists to refuse. It happened three
    times before this census existed and once more while it was being written.

    A new field fails here until somebody either screens it, reports it unscreened, or says
    why there is nothing in it to screen.
    """
    from anvilate.spec.ir import DesignSpec

    fields = set(DesignSpec.model_fields)
    unreasoned = sorted(set(_NOTHING_TO_SCREEN) - fields)
    assert not unreasoned, f"_NOTHING_TO_SCREEN names fields DesignSpec no longer has: {unreasoned}"
    for field, reason in _NOTHING_TO_SCREEN.items():
        assert len(reason.split()) >= 8, f"{field} is excused without a stated reason"

    # Everything else has to reach the card. The probes are the values a document would
    # actually carry; a field with no probe here is the finding.
    probed = {
        "material",
        "manufacturing",
        "acceptance",
        "constraints",
        "interfaces",
        "dimensions",
        "chains",
        "geometric_tolerances",
        "load_cases",
        "element_type",
        "element_params",
        "exports",
        "seismic_design_acceleration",
        "seismic_redundancy_factor",
        "budgets",
        "environment",
        "constraint_topology",
        "keepouts",
        "assembly",
        "carbon",
        "duty_cycle",
        "sources",
        "supports",
    }
    missing = sorted(fields - probed - set(_NOTHING_TO_SCREEN))
    assert not missing, (
        f"these DesignSpec fields are neither probed for an answer nor excused as metadata: "
        f"{missing}. A field read by nothing screens to a clean PASS over a document that "
        f"stated something, which is the silent green `validation-gauntlet` forbids."
    )
    assert probed | set(_NOTHING_TO_SCREEN) == fields


def test_a_team_local_material_is_not_reported_as_bundled_data():
    """`standards-data` requires extension records "distinguishable from bundled records in
    every report", and this report said the opposite.

    The `ReferenceResolver` protocol answers whether a reference *exists*, so the material
    entry asserted `"{ref} resolves in the bundled materials database"` for every material it
    could find — including a team-local alloy overriding a bundled record. That is the one
    provenance claim the screen had no way to check, on the very path `screen_spec`'s own
    docstring recommends: "pass one built from `MaterialsDatabase.extended` to screen a spec
    that names a team-local alloy".

    In a library whose thesis is that every number says where it came from, a card asserting
    the wrong source is worse than one that says nothing.
    """
    import yaml

    from anvilate.standards import default_materials_db
    from anvilate.standards.resolver import StandardsResolver, default_standards_resolver

    database = default_materials_db()
    record = database.get("ASTM-A36").model_dump(mode="json")
    for derived in ("id", "bundled"):
        record.pop(derived, None)
    record["name"] = "Acme local plate"
    extended = database.extended(
        yaml.safe_dump({"materials": {"ACME-LOCAL-1": record}}, sort_keys=False)
    )
    assert extended.get("ACME-LOCAL-1").bundled is False
    assert extended.get("ASTM-A36").bundled is True

    base = default_standards_resolver()
    resolver = StandardsResolver(
        extended,
        base._components,
        base._bearings,
        base._dowels,
        base._cap_screws,
        base._washers,
        base._hex_nuts,
        base._hex_bolts,
        base._extrusions,
        base._extra_components,
    )

    def material_line(ref: str, using) -> str:
        spec = _spec(material=MaterialRef(ref=ref))
        card = screen_spec(spec, resolver=using) if using is not None else screen_spec(spec)
        return next(e for e in card.entries if e.name == "material resolution").detail

    local = material_line("ACME-LOCAL-1", resolver)
    assert "team-local extension record" in local, local
    assert "bundled materials database" not in local, local

    bundled = material_line("ASTM-A36", resolver)
    assert "resolves in the bundled materials database" == bundled.split("ASTM-A36 ")[1]

    # A resolver that cannot answer provenance gets the neutral sentence, not a guess — the
    # protocol is unchanged, so a third-party resolver keeps working.
    class Blind:
        def has_material(self, ref: str) -> bool:
            return True

        def has_component(self, ref: str) -> bool:
            return True

        def known_materials(self):
            return ("X",)

        def known_components(self):
            return ()

    blind = material_line("WHATEVER", Blind())
    assert blind.endswith("resolves in the materials database"), blind
    assert "bundled" not in blind, blind


def test_a_team_local_component_is_not_reported_as_bundled_data_either():
    """The same false claim, one entry along, across eight tables.

    `has_component` searches the components database, the bearing table and six others, and
    the interface entry claimed "resolves in the bundled component tables" for anything any
    of them could find. Two of the eight take extension records; the other six have no
    extension mechanism, so a hit there is bundled by construction.
    """
    import yaml

    from anvilate.spec.ir import StandardComponentInterface
    from anvilate.standards.components import default_components_db
    from anvilate.standards.resolver import StandardsResolver, default_standards_resolver

    database = default_components_db()
    record = database.get("NEMA23").model_dump(mode="json")
    for derived in ("id", "bundled"):
        record.pop(derived, None)
    extended = database.extended(
        yaml.safe_dump({"frames": {"ACME-INSERT-1": record}}, sort_keys=False)
    )
    base = default_standards_resolver()
    resolver = StandardsResolver(
        base._materials,
        extended,
        base._bearings,
        base._dowels,
        base._cap_screws,
        base._washers,
        base._hex_nuts,
        base._hex_bolts,
        base._extrusions,
        base._extra_components,
    )

    # The question itself, over the three answers it has.
    assert resolver.component_is_bundled("ACME-INSERT-1") is False
    assert resolver.component_is_bundled("NEMA23") is True
    assert resolver.component_is_bundled("6205") is True, "a bearing has no extension mechanism"
    assert resolver.component_is_bundled("NOT-A-THING") is None

    def interface_line(ref: str) -> str:
        spec = _spec(
            interfaces=[StandardComponentInterface(tag="motor", ref=ref)],
        )
        card = screen_spec(spec, resolver=resolver)
        return next(e for e in card.entries if e.name.startswith("interface resolution")).detail

    local = interface_line("ACME-INSERT-1")
    assert "team-local extension record" in local, local
    assert "bundled component tables" not in local, local
    assert "resolves in the bundled component tables" in interface_line("NEMA23")


def test_a_misspelled_element_parameter_is_refused_rather_than_dropped():
    """A check that was asked for and did not run, reported as a pass.

    `element_params` is an untyped map, so whatever a document writes reaches the pack model
    as keyword arguments. The models did not forbid unknown fields, so a misspelled *optional*
    parameter was silently ignored and its default used instead — and for a beam that means
    the declared deflection limit vanishes, **the deflection check disappears from the card
    altogether**, and the card still says PASS.

    A misspelled *required* parameter was always caught, because the field it should have
    filled comes back missing. That asymmetry is what kept this hidden: the obvious typo is
    refused and the quiet one is not.
    """
    from anvilate.analysis import CrossSection
    from anvilate.packs.structural import BeamMember

    beam = {
        "name": "joist",
        "section": CrossSection.rectangular(width=_q("100 mm"), height=_q("200 mm")),
        "length": _q("4 m"),
        "support": "simply_supported",
        "load": _q("8 kN"),
        "load_type": "point",
        "material": "ASTM-A36",
    }
    declared = _lug_spec(
        element_type="beam_member", element_params={**beam, "deflection_limit": _q("2 mm")}
    )
    card = screen_spec(declared)
    assert any("deflection" in entry.name for entry in card.entries), (
        "the declared limit did not produce a deflection check, so this fixture proves nothing"
    )

    # One letter dropped. It used to screen clean, without the check.
    with pytest.raises(ValueError, match="deflection_limt"):
        BeamMember(**beam, deflection_limt=_q("2 mm"))

    typo = _lug_spec(
        element_type="beam_member", element_params={**beam, "deflection_limt": _q("2 mm")}
    )
    card = screen_spec(typo)
    tier = next(e for e in card.entries if e.name == "T1 analytical")
    assert tier.status is CheckStatus.NOT_EVALUATED, (
        "a document the pack model refuses must not screen as though it were understood"
    )
    assert "deflection_limt" in tier.detail, tier.detail
    assert not card.passed, "a misspelled parameter still produced a passing card"


def test_every_element_a_document_can_name_refuses_a_field_it_does_not_declare():
    """The rule over the registry rather than over one example.

    A new pack element inherits this by being registered, and a permissive one fails here by
    name. The GD&T models carry it for the same reason: a `DatumReference` took a
    `material_condition=` that it has no such field for — its modifier is `boundary` — and
    silently gave back a datum at RMB, so the drawing said something the caller did not.
    """
    from anvilate.gdt import DatumReference, FeatureControlFrame
    from anvilate.screening import element_registry

    permissive = sorted(
        f"{model.__module__}.{model.__qualname__}"
        for _tag, (model, _screen) in element_registry().items()
        if model.model_config.get("extra") != "forbid"
    )
    assert not permissive, (
        "a document naming these elements can misspell an optional parameter and be screened "
        f"without it: {permissive}"
    )
    assert len(element_registry()) >= 24, "the registry walk found too little to prove anything"

    for model in (DatumReference, FeatureControlFrame):
        assert model.model_config.get("extra") == "forbid", model

    with pytest.raises(ValueError, match="material_condition"):
        DatumReference(letter="B", material_condition="MMC")


def test_every_check_that_reaches_a_verdict_says_where_its_answer_came_from():
    """A card's checks either show their work or say why there is none. Eight did neither.

    `Underived` exists to be that statement — its docstring says it rides on the entry "so it
    travels into the evidence bundle and the JSON alongside the verdict it explains" — and
    `tolerance achievability`, in this same module, has carried one since the vocabulary was
    written. The checks beside it, which are the ones on every card a reader actually sees,
    carried nothing: material resolution, both interface-resolution outcomes, both general
    tolerance-class outcomes, load classification and the stack-up.

    ``NOT_EVALUATED`` is deliberately outside the rule. A check that could not run is a
    *gap*, and :class:`DerivationAbsence` refuses to make debt declarable on purpose — its
    own docstring says why. Its `detail` line is where it says what stopped it.

    This also pins the wiring rather than the function. `combination_derivation` is called at
    exactly one place, and making it return `None` — dropping the worked calculation from the
    only check on the card that has one — passed the entire suite before this test existed.
    """
    from pathlib import Path

    from anvilate.scorecard import CheckStatus as _Status
    from anvilate.spec import load_spec_yaml

    shipped = Path(__file__).resolve().parent.parent / "examples" / "nema23_bracket.spec.yaml"
    milled = ManufacturingProcess.CNC_MILLING
    corpus = {
        # Every judged branch this module has, because the property is about the branch and
        # not about the check: an entry that declares on its passing arm and not on its
        # failing one is the shape the census in this file's history keeps finding.
        "a shipped spec, with interfaces": load_spec_yaml(shipped.read_text(encoding="utf-8")),
        "an unknown material": _spec(material=MaterialRef(ref="AA-NOT-A-MATERIAL")),
        "an unknown standard component": _spec(
            interfaces=[StandardComponentInterface(ref="NOT-A-COMPONENT", tag="mount")]
        ),
        "a known tolerance class": _spec(
            manufacturing=Manufacturing(process=milled, tolerance_class="medium")
        ),
        "an unknown tolerance class": _spec(
            manufacturing=Manufacturing(process=milled, tolerance_class="iso2768-m")
        ),
        "a stack-up that passes": _chained_spec("0.0 mm", "1.0 mm"),
        "a stack-up that fails": _chained_spec("0.19 mm", "0.21 mm"),
        "a declared combination basis": _lug_spec(
            load_cases=_classified_cases(), combination_basis="asce7_lrfd"
        ),
    }

    silent, reached, judged = [], set(), 0
    for where, spec in corpus.items():
        for entry in screen_spec(spec).entries:
            if entry.status is _Status.NOT_EVALUATED:
                continue
            judged += 1
            reached.add(entry.name)
            if entry.derivation is None and entry.underived is None:
                silent.append(f"{where}: {entry.name} [{entry.status.value}]")

    # A floor on the branches, not just the count: a corpus that stops reaching one of these
    # would let its declaration be deleted silently, which is how this gap opened.
    assert judged >= 20, f"the corpus reached only {judged} judged checks; it proves little"
    for required in (
        "material resolution",
        "interface resolution",
        "general tolerance class",
        "load classification",
        "load combination",
        "stack-up",
        "tolerance achievability",
    ):
        assert any(required in name for name in reached), (
            f"the corpus no longer reaches a judged {required!r} check, so this property is "
            f"no longer stated about it"
        )
    assert not silent, (
        "these reach a verdict and neither show their work nor say why there is none, which "
        f"is the silence `Underived` was written to replace: {sorted(silent)}"
    )


_CARBON = """
carbon:
  lines:
    - label: plate
      mass: {magnitude: 12.0, unit: kg}
      factor:
        material: ASTM-A36
        value: 1.9
        scope: A1-A3 (cradle to gate)
        source: "openEPD ec3synthetic: example plate, TRACI 2.1 GWP A1A2A3"
        band_low: 0.9
        band_high: 1.1
        dataset_id: ec3synthetic
"""


def test_a_declared_carbon_block_is_judged_against_its_budget_and_names_its_epd():
    """Design Spec 1.18.0. The factor is written into the document whole, so the card names the
    declaration it came from, and a missing budget is a gap the needs report names by the
    document's own path."""
    from pathlib import Path

    from anvilate.needs import needs_report
    from anvilate.screening import carbon_estimate_for

    base = (Path(__file__).parents[1] / "examples" / "base_plate.spec.yaml").read_text()
    unbudgeted = load_spec_yaml(base + _CARBON)
    card = screen_spec(unbudgeted)
    entry = {e.name: e for e in card.entries}["embodied carbon"]
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "22.8 kgCO2e" in entry.detail
    assert "carbon.budget" in [item.need.declaration for item in needs_report(card).items]
    estimate = carbon_estimate_for(unbudgeted)
    assert estimate.dominant.factor.dataset_id == "ec3synthetic"

    for budget, status in (("30", CheckStatus.PASS), ("20", CheckStatus.FAIL)):
        judged = screen_spec(
            load_spec_yaml(base + _CARBON + f"  budget: {{magnitude: {budget}, unit: kg}}\n")
        )
        assert {e.name: e for e in judged.entries}["embodied carbon"].status is status

    assert carbon_estimate_for(load_spec_yaml(base)) is None
    assert "embodied carbon" not in {e.name for e in screen_spec(load_spec_yaml(base)).entries}


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (("mass: {magnitude: 12.0, unit: kg}", "mass: {magnitude: 12.0, unit: mm}"), "mass"),
        (("mass: {magnitude: 12.0, unit: kg}", "mass: {magnitude: 0, unit: kg}"), "positive"),
        (('source: "openEPD', 'source: "   "\n        #'), "source"),
    ],
)
def test_a_carbon_block_that_says_nothing_true_is_refused(change, match):
    from pathlib import Path

    from anvilate.spec import SpecValidationError

    base = (Path(__file__).parents[1] / "examples" / "base_plate.spec.yaml").read_text()
    before, after = change
    assert before in _CARBON
    with pytest.raises(SpecValidationError, match=match):
        load_spec_yaml(base + _CARBON.replace(before, after, 1))


def test_a_screen_s_refusal_reads_as_its_own_sentence_not_a_python_repr():
    """An unknown alloy in `element_params` used to print as `UnknownMaterialError:
    "unknown material 'ASTM-A63'; did you mean ASTM-A36, ASTM-A992?"`."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    text = (root / "examples" / "padeye.spec.yaml").read_text().replace("ASTM-A36", "ASTM-A63")
    card = screen_spec(load_spec_yaml(text))
    detail = next(e for e in card.entries if e.name == "T1 analytical").detail
    assert detail == (
        "the lifting_lug screen refused the element it was given: unknown material "
        "'ASTM-A63'; did you mean ASTM-A36, ASTM-A992?"
    )


def _padeye_with(old: str, new: str) -> str:
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    text = (root / "examples" / "padeye.spec.yaml").read_text()
    assert old in text
    t1 = next(
        e
        for e in screen_spec(load_spec_yaml(text.replace(old, new))).entries
        if e.name == "T1 analytical"
    )
    return t1.detail


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (
            "  hole_diameter:",
            "  hole_dia:",
            "remove `hole_dia`, which a LiftingLug does not have (did you mean `hole_diameter`?)",
        ),
        ("  hole_diameter:", "  hole_dia:", "add `hole_diameter`, which a LiftingLug requires"),
        (
            "  load: {magnitude: 60.0, unit: kN}",
            "  load: 60 kN",
            "write `load` as `{magnitude: 60, unit: kN}` rather than the string '60 kN'",
        ),
        ("unit: mm}\n  hole", "unit: milimeter}\n  hole", "(did you mean 'millimeter'?)"),
        (
            "  load: {magnitude: 60.0, unit: kN}",
            "  load: 60",
            "write `load` as `{magnitude: 60, unit: ...}` with the unit the 60 is in",
        ),
        (
            "  material: ASTM-A36",
            "  material: A36",
            "unknown material 'A36'; did you mean ASTM-A36?",
        ),
    ],
)
def test_element_params_that_do_not_build_say_what_to_write(old, new, expected):
    """The ordinary mistakes in an element's parameters, each told its fix, not only its
    fault: a near-miss field name, a quantity typed as a string, a misspelled unit."""
    detail = _padeye_with(old, new)
    assert expected in detail, detail


@pytest.mark.parametrize(
    ("old", "new", "declarations"),
    [
        ("  hole_diameter:", "  hole_dia:", ["element_params.hole_diameter"]),
        ("  load: {magnitude: 60.0, unit: kN}", "  load: 60 kN", []),
        ("unit: mm}\n  hole", "unit: kg}\n  hole", []),
    ],
)
def test_element_params_that_do_not_build_state_what_the_build_needs(old, new, declarations):
    """interaction-quality 2.1: an element missing a required field stopped its tier with no
    need named, so the consolidated report of what to declare next was empty for it. The
    unknown `hole_dia` is not a need, since its fix is removal, and neither is a quantity
    typed as a string or in the wrong unit: those are corrections of something the document
    did say, and their remedies are in the entry's detail."""
    from pathlib import Path

    from anvilate.needs import needs_report

    root = Path(__file__).resolve().parent.parent
    text = (root / "examples" / "padeye.spec.yaml").read_text()
    assert old in text
    card = screen_spec(load_spec_yaml(text.replace(old, new)))
    t1 = next(e for e in card.entries if e.name == "T1 analytical")
    assert [need.declaration for need in t1.needs] == declarations
    reported = [item.need.declaration for item in needs_report(card).items]
    assert set(declarations) <= set(reported)


@pytest.mark.parametrize(
    ("written", "meant"),
    [
        ("A36", ["ASTM-A36"]),
        ("a992", ["ASTM-A992"]),
        ("4140", ["AISI-4140"]),
        ("304", ["SS-304"]),
        ("6061-T6", ["AA-6061-T6"]),
        ("7075-T6", ["AA-7075-T6", "MIL5J-7075-T6-SHEET-A", "MIL5J-7075-T6-SHEET-B"]),
    ],
)
def test_a_material_written_without_its_prefix_is_told_the_identifier(written, meant):
    """`A36` for `ASTM-A36` is the shorthand a person writes, and no edit distance bridges a
    dropped `ASTM-`: the material entry said nothing among 25 identifiers was close."""
    from anvilate._models import _near_identifiers as near_identifiers
    from anvilate.standards import default_materials_db

    known = default_materials_db().known_materials()
    assert near_identifiers(written, known)[: len(meant)] == meant
    # A misspelling still reaches difflib, and nothing is invented for a stranger.
    assert near_identifiers("ASTM-A63", known)[0] == "ASTM-A36"
    assert near_identifiers("PLA", known) == []


@pytest.mark.parametrize(
    ("written", "withheld"),
    [("316L", "SS-316"), ("304L", "SS-304"), ("Ti-6Al-4V ELI", "Ti-6Al-4V")],
)
def test_a_material_that_qualifies_a_grade_is_not_offered_the_unqualified_one(written, withheld):
    """`316L` is the low-carbon grade, with a lower yield than 316: the remedy "write
    `material.ref` as `SS-316`" asked an agent to screen the weaker material against the
    stronger one's allowables. The refusal says why nothing is offered instead."""
    from pathlib import Path

    import yaml

    from anvilate import mcp
    from anvilate._models import _near_identifiers, _near_materials
    from anvilate.standards import default_materials_db
    from anvilate.standards.materials import UnknownMaterialError

    known = default_materials_db().known_materials()
    assert withheld in _near_identifiers(written, known)
    assert withheld not in _near_materials(written, known)
    with pytest.raises(UnknownMaterialError) as refused:
        default_materials_db().get(written)
    assert withheld not in refused.value.suggestions
    # The refusal explains it, not "unknown material" alone, and so does the card over MCP.
    assert f"qualifies the grade of {withheld}" in str(refused.value)

    shipped = Path(__file__).parents[1] / "examples" / "base_plate.spec.yaml"
    document = yaml.safe_load(shipped.read_text(encoding="utf-8"))
    document["material"] = {"ref": written}
    answer = mcp.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "run_validation", "arguments": {"spec": document}},
        }
    )["result"]["structuredContent"]
    entries = answer["scorecard"]["entries"]
    resolution = next(e for e in entries if e["name"] == "material resolution")
    assert resolution["status"] == "fail"
    assert f"qualifies the grade of {withheld}" in resolution["detail"]
    assert "did you mean" not in resolution["detail"] and "none is offered" in resolution["detail"]


@pytest.mark.parametrize(
    ("written", "offered"), [("316", "SS-316"), ("SS304", "SS-304"), ("6061-T6", "AA-6061-T6")]
)
def test_a_grade_written_without_a_qualifier_is_still_offered(written, offered):
    from anvilate._models import _near_materials
    from anvilate.standards import default_materials_db

    assert _near_materials(written, default_materials_db().known_materials())[0] == offered


def _document_path(document: dict, lever: str) -> str | None:
    """Where ``lever`` lives in ``document``, if it lives there.

    A repair hint names the lever as the *screen's* parameter -- `diameter`, not
    `element_params.diameter` -- because the same name is the argument of the analysis
    function the screen calls. A caller holding a document has to find it, and this is the
    whole of that search: the lever as written, then under the three sections a spec puts
    parameters in.
    """

    def held(path: str) -> bool:
        node: object = document
        for part in path.split("."):
            if not isinstance(node, dict) or part not in node:
                return False
            node = node[part]
        return True

    for candidate in (lever, *(f"{section}.{lever}" for section in
                               ("element_params", "constraints", "acceptance"))):  # fmt: skip
        if held(candidate):
            return candidate
    return None


def test_every_repair_a_failing_card_offers_is_one_that_makes_the_check_pass():
    """The repair loop closes on the document, not only inside the inverse.

    `test_design_inverses.py` round-trips each inverse through its own forward check, which
    is the arithmetic. This is the other half, and nothing held it: take a document that
    fails, read the corrective value off the card, set it, screen again, and require the
    check that failed to stop failing. That is the loop the whole repair surface promises
    an agent -- `next_steps` turns these hints into `run_validation(set=..., to=...)` -- and
    between the solve and the verdict sit the screen's own unit conversions, its margin, its
    rounding and whichever other checks read the same parameter.

    The failures are provoked rather than found: every example passes as shipped, so each
    numeric element parameter is scaled in turn until the card fails. A scaling that makes
    the document unscreenable is skipped, not counted -- `not_evaluated` is not a repair.
    """
    import copy
    from pathlib import Path

    from anvilate.spec import parse_spec

    examples = sorted((Path(__file__).resolve().parents[1] / "examples").glob("*.spec.yaml"))
    assert len(examples) >= 5, f"only {len(examples)} example specs found"
    applied, unrepaired = 0, []
    for example in examples:
        base = load_spec_yaml(example.read_text()).model_dump(mode="json")
        documents = [base]
        for name, value in list((base.get("element_params") or {}).items()):
            for factor in (0.2, 0.4, 3.0):
                if isinstance(value, dict) and "magnitude" in value:
                    moved = {**value, "magnitude": value["magnitude"] * factor}
                elif isinstance(value, (int, float)) and not isinstance(value, bool):
                    moved = value * factor
                else:
                    continue
                shifted = copy.deepcopy(base)
                shifted["element_params"][name] = moved
                documents.append(shifted)
        for document in documents:
            try:
                card = screen_spec(parse_spec(document))
            except Exception:  # noqa: BLE001 - a scaling the document refuses is not a case
                continue
            for entry in card.entries:
                hint = entry.repair_hint
                if entry.status is not CheckStatus.FAIL or hint is None:
                    continue
                if hint.corrective_value is None:
                    continue
                where = _document_path(document, hint.parameter)
                if where is None:
                    unrepaired.append(
                        f"{example.name} {entry.name}: the hint names {hint.parameter!r}, "
                        "which this document holds nowhere a caller could set it"
                    )
                    continue
                repaired = copy.deepcopy(document)
                node = repaired
                *parents, leaf = where.split(".")
                for part in parents:
                    node = node[part]
                if isinstance(node[leaf], dict) and "magnitude" in node[leaf]:
                    node[leaf] = {**node[leaf], "magnitude": hint.corrective_value}
                else:
                    node[leaf] = hint.corrective_value
                applied += 1
                again = [e for e in screen_spec(parse_spec(repaired)).entries
                         if e.name == entry.name]  # fmt: skip
                if not again:
                    unrepaired.append(
                        f"{example.name} {entry.name}: setting {where} = "
                        f"{hint.corrective_value} left the check with no entry at all"
                    )
                elif again[0].status is CheckStatus.FAIL:
                    unrepaired.append(
                        f"{example.name} {entry.name}: still fails after setting {where} = "
                        f"{hint.corrective_value} {hint.unit or ''}".rstrip()
                    )
    # A floor, not a count: a sweep that provokes no failure agrees with everything.
    assert applied >= 25, f"only {applied} repairs were applied; the sweep stopped provoking"
    assert not unrepaired, "repairs that did not repair:\n  " + "\n  ".join(sorted(unrepaired))


_DECLARED_MINIMUM_NOT_USED = (
    ("eurocode_beam", "EN 1993-1-1"),
    ("timber_joist", "NDS 2018"),
)


@pytest.mark.parametrize(("example", "code"), _DECLARED_MINIMUM_NOT_USED)
def test_a_declared_minimum_a_unity_check_cannot_use_says_so(example: str, code: str) -> None:
    """A document declares `min_safety_factor` and a limit-state check does not use it.

    The bound reaches a check by being passed to a screen that takes one, and thirteen of
    the twenty-four screens do. A unity check does not: a Eurocode member and an NDS joist
    are judged at 1.0 because the code's partial and adjustment factors already carry the
    margin, and raising that to a declared 2.0 would count the margin twice. The number is
    CORRECTLY not applied.

    What was missing is saying so. A reader who writes `min_safety_factor: 2.0` on a
    Eurocode spec got a PASS judged at 1.0 with nothing on the card to show their own bound
    was not the one used — and the comment above `target_safety_factor` in `screening.py`
    calls that the silent-drop shape the module spends its length refusing. This is its
    sibling, and the note goes in the entry's own detail, which is the sentence every
    surface prints.
    """
    import pathlib

    import yaml

    from anvilate.spec.validate import parse_spec

    path = pathlib.Path(__file__).resolve().parent.parent / "examples" / f"{example}.spec.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document.setdefault("constraints", {})["min_safety_factor"] = {
        "value": 2.0,
        "origin": "user_stated",
    }
    card = screen_spec(parse_spec(document))

    judged = [e for e in card.entries if e.required_safety_factor is not None]
    assert judged, f"{example} judges nothing against a required factor"
    for entry in judged:
        assert entry.required_safety_factor < 2.0, (
            f"{example} / {entry.name} now uses the declared 2.0, so this example no longer "
            "has the shape this gate is about — find another unity-check example"
        )
        assert entry.detail is not None and "constraints.min_safety_factor" in entry.detail, (
            f"{example} / {entry.name} was judged against "
            f"{entry.required_safety_factor:g} while the document declares 2.0, and its "
            "detail does not say so. That is a PASS a reader will read as meeting their "
            "own bound"
        )
        assert "judged against 1, not the 2" in entry.detail
        assert code in entry.detail, (
            f"{example} / {entry.name} says the declared minimum was not used and not where "
            "its own factor came from, which is the half a reader can act on"
        )

    # The note is only for a factor BELOW the declared one. A check whose own factor is
    # higher has met the document's bound and then some.
    document["constraints"]["min_safety_factor"] = {"value": 0.5, "origin": "user_stated"}
    relaxed = screen_spec(parse_spec(document))
    assert not [
        e for e in relaxed.entries if "constraints.min_safety_factor" in (e.detail or "")
    ], "a check stricter than the declared minimum is not a silent drop and needs no note"


def test_a_screen_that_uses_the_declared_minimum_says_nothing_about_it() -> None:
    """The other side: no note where the document's number IS the one judged against.

    `lifting_lug`'s screen takes a required safety factor, so the declared 2.0 is what the
    verdict used. A note there would tell a reader their bound was dropped when it was not —
    and this is the assertion that keeps the rule from being "say it everywhere".
    """
    import pathlib

    import yaml

    from anvilate.spec.validate import parse_spec

    path = pathlib.Path(__file__).resolve().parent.parent / "examples" / "padeye.spec.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["constraints"]["min_safety_factor"] = {"value": 2.0, "origin": "user_stated"}
    card = screen_spec(parse_spec(document))
    judged = [e for e in card.entries if e.required_safety_factor is not None]
    assert judged and all(e.required_safety_factor == 2.0 for e in judged)
    assert not [e for e in card.entries if "constraints.min_safety_factor" in (e.detail or "")]
