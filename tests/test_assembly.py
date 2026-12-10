"""Assembly order: an order the parts can go in, or every part that blocks one."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from anvilate.assembly import AssemblyOrder, InsertionDirection, Part, assembly_order
from anvilate.scorecard import CheckStatus

D = InsertionDirection


def _cell_and_retainer(*, retainer_first: bool) -> AssemblyOrder:
    housing = Part(name="housing", insertion=D.MINUS_Z, occupies=("shell",))
    cell = Part(name="lens cell", insertion=D.MINUS_Z, occupies=("bore",), sweeps=("mouth",))
    retainer = Part(name="retainer", insertion=D.MINUS_Z, occupies=("mouth",))
    parts = (housing, retainer, cell) if retainer_first else (housing, cell, retainer)
    return assembly_order(parts)


def test_a_valid_order_is_reported_as_a_result() -> None:
    order = _cell_and_retainer(retainer_first=False)
    assert order.feasible
    entry = order.entry()
    assert entry.status is CheckStatus.PASS
    assert entry.detail == "a valid order exists: housing -> lens cell -> retainer"


def test_the_order_follows_the_blocking_and_not_the_declaration() -> None:
    # Declared retainer-first, and the cell still has to go in before the retainer that
    # occupies the mouth it passes through.
    assert _cell_and_retainer(retainer_first=True).order == ("housing", "lens cell", "retainer")


def _three_way() -> list[Part]:
    return [
        Part(name="bracket", insertion=D.PLUS_X, occupies=("slot a",), sweeps=("slot b",)),
        Part(name="clip", insertion=D.PLUS_Y, occupies=("slot b",), sweeps=("slot c",)),
        Part(name="cover", insertion=D.PLUS_Z, occupies=("slot c",), sweeps=("slot a",)),
    ]


def test_three_parts_that_each_block_another_fail_naming_all_three() -> None:
    """Task 4.3: no valid order is a finding naming the whole cycle, never a silence."""
    order = assembly_order(_three_way())
    assert order.cycles == (("bracket", "clip", "cover"),)
    assert order.order == ()
    entry = order.entry()
    assert entry.status is CheckStatus.FAIL
    assert "no order exists for bracket, clip, cover" in entry.detail
    assert "bracket sweeps slot b, which clip occupies" in entry.detail
    assert "cover sweeps slot a, which bracket occupies" in entry.detail


def test_rerouting_one_insertion_breaks_the_cycle() -> None:
    """The verdict is computed from the declaration: change a path and it moves."""
    parts = _three_way()
    parts[2] = parts[2].model_copy(update={"sweeps": ()})
    order = assembly_order(parts)
    assert order.feasible
    assert order.order == ("bracket", "clip", "cover")


def test_a_part_with_no_insertion_direction_is_not_evaluated_and_named() -> None:
    """Task 4.5: never treated as insertable from anywhere."""
    parts = [*_three_way()[:2], Part(name="gasket", occupies=("groove",))]
    entry = assembly_order(parts).entry()
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "gasket declares no insertion direction" in entry.detail


def test_two_parts_occupying_one_feature_is_an_interference_no_order_resolves() -> None:
    order = assembly_order(
        [
            Part(name="shim", insertion=D.PLUS_Z, occupies=("seat",)),
            Part(name="washer", insertion=D.PLUS_Z, occupies=("seat",)),
        ]
    )
    assert not order.feasible
    assert "shim and washer both occupy seat" in order.entry().detail


def test_an_ambiguous_declaration_is_refused() -> None:
    with pytest.raises(ValueError, match="two parts share a name"):
        assembly_order([Part(name="pin", insertion=D.PLUS_X), Part(name="pin", insertion=D.PLUS_Y)])
    with pytest.raises(ValidationError, match="names one feature twice"):
        Part(name="pin", insertion=D.PLUS_X, occupies=("bore", "bore"))
    assert str(Part(name="pin", insertion=D.PLUS_X)) == "pin (inserted +x)"
    assert "no insertion direction" in str(Part(name="pin"))
    assert str(_cell_and_retainer(retainer_first=False)).startswith("[PASS] assembly order")


def _sealed_housing(*, adjustment_state: str, access: tuple[str, ...] = ("top opening",)):
    from anvilate.assembly import Adjustment, AssemblyState, screen_adjustment_access

    parts = [
        Part(name="housing", insertion=D.MINUS_Z, occupies=("shell",)),
        Part(name="lens cell", insertion=D.MINUS_Z, occupies=("bore",)),
        Part(name="cover", insertion=D.MINUS_Z, occupies=("top opening",)),
    ]
    states = [
        AssemblyState(name="open", installs=("housing", "lens cell")),
        AssemblyState(name="closed", installs=("cover",)),
    ]
    adjustment = Adjustment(feature="focus screw", performed_in=adjustment_state, access=access)
    (entry,) = screen_adjustment_access(states, parts, [adjustment])
    return entry


def test_an_adjustment_reachable_open_is_unreachable_closed_naming_the_state() -> None:
    """Task 4.2: the opto-mechanical case — set focus, close the housing, find it sealed."""
    open_ = _sealed_housing(adjustment_state="open")
    assert open_.status is CheckStatus.PASS
    assert open_.detail == "focus screw is reachable in open via top opening"
    closed = _sealed_housing(adjustment_state="closed")
    assert closed.status is CheckStatus.FAIL
    assert closed.name == "access: focus screw in closed"
    assert "cover (installed in closed) occupies top opening" in closed.detail


def test_a_declared_port_makes_a_post_closure_adjustment_reachable() -> None:
    entry = _sealed_housing(adjustment_state="closed", access=("side port",))
    assert entry.status is CheckStatus.PASS


def test_an_adjustment_with_no_access_route_is_not_evaluated() -> None:
    entry = _sealed_housing(adjustment_state="closed", access=())
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "declares no access route" in entry.detail


def test_an_adjustment_in_a_state_the_build_never_defines_is_refused() -> None:
    with pytest.raises(ValueError, match="names the state 'potted'"):
        _sealed_housing(adjustment_state="potted")


def test_a_state_list_that_contradicts_itself_is_refused() -> None:
    from anvilate.assembly import Adjustment, AssemblyState, screen_adjustment_access

    part = Part(name="cover", insertion=D.MINUS_Z, occupies=("top opening",))
    with pytest.raises(ValueError, match="installed in both"):
        screen_adjustment_access(
            [
                AssemblyState(name="a", installs=("cover",)),
                AssemblyState(name="b", installs=("cover",)),
            ],
            [part],
            [],
        )
    with pytest.raises(ValueError, match="no declared part"):
        screen_adjustment_access([AssemblyState(name="a", installs=("lid",))], [part], [])
    assert str(AssemblyState(name="a")) == "a: installs nothing new"
    assert (
        str(Adjustment(feature="screw", performed_in="a"))
        == "adjust screw in a with no access route"
    )


_HOUSING_PARTS = (
    Part(name="housing", insertion=InsertionDirection.MINUS_Z, occupies=("housing bore",)),
    Part(name="lens cell", insertion=InsertionDirection.MINUS_Z, occupies=("cell seat",)),
    Part(name="cover", insertion=InsertionDirection.MINUS_Z, occupies=("top opening",)),
)


def _housing_states():  # type: ignore[no-untyped-def]
    from anvilate.assembly import AssemblyState

    return (
        AssemblyState(name="open", installs=("housing", "lens cell")),
        AssemblyState(name="closed", installs=("cover",)),
    )


def test_a_tolerance_measurable_in_no_state_is_reported_with_the_states_examined() -> None:
    """Assembly 2.6: a control nobody can verify on the built article is a drawing note."""
    from anvilate.assembly import Inspection, screen_inspectability

    entries = screen_inspectability(
        _housing_states(),
        _HOUSING_PARTS,
        [
            Inspection(
                dimension="cell seat height", method="height gauge", access=("top opening",)
            ),
            Inspection(dimension="bore roundness", method="bore gauge", access=("housing bore",)),
            Inspection(dimension="flange flatness", method="surface plate"),
        ],
    )
    summary, seat, bore, flange = entries
    assert (
        summary.detail == "3 toleranced dimensions examined across 2 states; 1 measurable in none"
    )
    assert summary.status is CheckStatus.FAIL
    assert seat.status is CheckStatus.PASS and "measurable by height gauge in open" in seat.detail
    assert bore.status is CheckStatus.FAIL
    assert "any of the 2 states examined (open, closed)" in bore.detail
    assert flange.status is CheckStatus.NOT_EVALUATED


def test_a_service_action_is_screened_as_an_adjustment_in_its_state() -> None:
    """Assembly 2.5: servicing a part after closure is the adjustment case, and says so."""
    from anvilate.assembly import Adjustment, screen_adjustment_access

    (through_top,) = screen_adjustment_access(
        _housing_states(),
        _HOUSING_PARTS,
        [Adjustment(feature="desiccant cartridge", performed_in="closed", access=("top opening",))],
    )
    assert through_top.status is CheckStatus.FAIL and "cover" in through_top.detail
    (through_port,) = screen_adjustment_access(
        _housing_states(),
        _HOUSING_PARTS,
        [
            Adjustment(
                feature="desiccant cartridge", performed_in="closed", access=("service port",)
            )
        ],
    )
    assert through_port.status is CheckStatus.PASS


def test_an_inspectability_summary_with_nothing_to_examine_asks_for_inspections() -> None:
    # With findings, a gap is stated on the finding that has it; with none, the summary is the
    # only entry, and what it lacks is anything to examine.
    from anvilate.assembly import screen_inspectability

    (summary,) = screen_inspectability([], [], [])
    assert summary.status is CheckStatus.NOT_EVALUATED
    assert [need.declaration for need in summary.needs] == ["assembly.inspections"]


def _q(text: str):  # type: ignore[no-untyped-def]
    from anvilate.units import Quantity

    return Quantity.parse(text)


@pytest.mark.parametrize("bad", ["nan mm", "inf mm"])
@pytest.mark.parametrize("field", ["handle_length", "handle_width", "handle_thickness", "height"])
def test_a_wrench_swing_with_a_non_finite_dimension_is_refused(field: str, bad: str) -> None:
    """`<= 0` is False for NaN, so a NaN handle reached the swing screen and hung its kernel
    sweep, and a NaN or infinite height screened to "swings 360° free": PASS."""
    from anvilate.assembly import SwingRequirement

    declared = {
        "feature": "M8 nut",
        "face": "top",
        "handle_length": _q("80 mm"),
        "handle_width": _q("10 mm"),
        "handle_thickness": _q("8 mm"),
        "height": _q("15 mm"),
        "required_arc": _q("60 deg"),
        "source": "the workshop's tool catalogue",
        field: _q(bad),
    }
    with pytest.raises(ValidationError, match=field):
        SwingRequirement(**declared)


def test_a_tool_access_declaration_refuses_what_its_keepout_would() -> None:
    """An infinite reach passed `> 0`; a clearance margin in kilograms, or negative, was
    accepted and surfaced later as the generated Keepout's ValidationError, mid-screen."""
    from anvilate.assembly import AccessRequirement, ToolEnvelope

    def tool(reach: str = "50 mm") -> ToolEnvelope:
        return ToolEnvelope(
            tool="13 mm socket", body_diameter=_q("20 mm"), reach=_q(reach), source="catalogue"
        )

    with pytest.raises(ValidationError, match="reach"):
        tool("inf mm")
    for margin in ("5 kg", "-1 mm"):
        with pytest.raises(ValidationError, match="clearance_margin must be a length"):
            AccessRequirement(
                feature="M8 cap screw", face="top", tool=tool(), clearance_margin=_q(margin)
            )
    with pytest.raises(ValidationError, match="clearance_margin"):
        AccessRequirement(
            feature="M8 cap screw", face="top", tool=tool(), clearance_margin=_q("nan mm")
        )
    assert AccessRequirement(feature="M8 cap screw", face="top", tool=tool()).keepout()


def test_feasible_is_true_exactly_when_the_entry_passes():
    """The cheap answer and the real one, over every shape an order can have.

    `feasible` is a public property nothing inside this package reads, and `entry()` is the
    same question as a scorecard check. They disagreed on three of the five shapes below.

    `feasible` read `order`, `cycles` and `interferences`, and `entry()` reads `undirected`
    first of all -- and the solver puts a part that declares no insertion direction into the
    order anyway, by declaration sequence, because no constraint mentions it. So an assembly
    holding one came back `feasible=True` with that part sitting in an order nothing can
    carry out, while `entry()` said `not_evaluated` and named the part. Two undirected parts
    out of two did the same.

    In the other direction, an assembly of no parts reported `entry()` PASS -- "a valid
    order exists" over nothing at all -- where `feasible` was already False. That is the
    rule `Scorecard.status` keeps for a card with no entries and `DraftSpec.release` keeps
    for an empty draft, and this one surface did not keep it.

    Holding the agreement rather than the five cases means a sixth condition added to either
    one alone fails here.
    """
    from anvilate._assembly_declarations import InsertionDirection

    up = InsertionDirection.PLUS_Z
    shapes = {
        "no parts at all": assembly_order(()),
        "every part undirected": assembly_order((Part(name="a"), Part(name="b"))),
        "one undirected among directed": assembly_order(
            (Part(name="housing", insertion=up), Part(name="shim"))
        ),
        "all directed, nothing blocking": assembly_order(
            (Part(name="housing", insertion=up), Part(name="cover", insertion=up))
        ),
        "two parts on one feature": assembly_order(
            (
                Part(name="housing", insertion=up, occupies=("bore",)),
                Part(name="cover", insertion=up, occupies=("bore",)),
            )
        ),
    }

    disagreed = [
        f"{label}: feasible={order.feasible} entry={order.entry().status.value}"
        for label, order in shapes.items()
        if order.feasible is not (order.entry().status is CheckStatus.PASS)
    ]
    assert not disagreed, disagreed

    # The premise: these shapes must reach both answers, or the loop holds nothing. One
    # passes; the other four do not, and between them they trip every branch of `entry()`.
    passing = [label for label, o in shapes.items() if o.feasible]
    assert passing == ["all directed, nothing blocking"], passing
    assert {shapes[label].entry().status for label in shapes} == {
        CheckStatus.PASS,
        CheckStatus.NOT_EVALUATED,
        CheckStatus.FAIL,
    }

    # The part that cannot be placed is still named, not merely counted.
    mixed = shapes["one undirected among directed"]
    assert "shim" in mixed.entry().detail
    assert "shim" in mixed.order, "the solver still orders it; that is why feasible had to look"
