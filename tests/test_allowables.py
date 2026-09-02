"""The MIL-HDBK-5J design-allowables pack (openspec: standards-data, task 2.1).

The pack's values were read off the scanned handbook pages, not out of the OCR text
layer, because the design-property tables are printed sideways with a five-deep column
header and OCR interleaves the columns — an A-basis and a B-basis cell come back
adjacent in the same line and nothing marks which was which. So the transcription is
what these tests are about. Three independent things check it:

- **The physics of the table's own rows.** Yield sits below ultimate, ultimate shear
  below tensile ultimate, and both bearing allowables above the direct ones. A row read
  off by one line breaks at least one of those, and no plausible mistranscription of a
  strength value into a strength value survives all four.
- **The ordering of the basis columns.** B-basis is the *weaker* claim — 90% of the
  population exceeds it against A-basis's 99% — so it is never the lower number. Two
  adjacent columns transposed is the likeliest transcription error on a sideways table
  and this is the only check that sees it.
- **A second source.** Every A- or S-basis tensile ultimate must sit below the value the
  bundled materials database carries for the same alloy from a different publication. A
  lower tolerance bound above a handbook typical value is not a lower tolerance bound.

The coverage gate is the fourth: every bundled material either has a record or a written
reason why the handbook has nothing for it, so a material added to the database cannot
quietly acquire "no allowables" as its answer.
"""

from __future__ import annotations

import pytest

from anvilate.packs._guarded import design_allowable
from anvilate.standards import (
    AllowableBasis,
    InsufficientBasis,
    default_materials_db,
    require_basis,
)
from anvilate.standards.allowables import (
    Allowable,
    AllowableProperty,
    AllowableUnavailable,
    GrainDirection,
    ThicknessRange,
    UnknownAllowableRecordError,
    default_allowables_db,
)
from anvilate.units import Quantity


def _ksi(value: float) -> Quantity:
    return Quantity(magnitude=value, unit="ksi")


def _records():
    db = default_allowables_db()
    return [db.get(rid) for rid in db.record_ids()]


def test_the_pack_carries_the_slice_it_claims_to():
    db = default_allowables_db()
    assert len(db) == 6, "the curated slice changed size; the docs and this test both say six"
    assert db.covered_materials() == [
        "AA-2024-T3",
        "AA-6061-T6",
        "AA-7075-T6",
        "SS-304",
        "SS-316",
        "Ti-6Al-4V",
    ]
    for record in _records():
        assert record.table and record.page, f"{record.id} is not traceable to a printed page"
        assert record.edition == "MIL-HDBK-5J"
        assert record.allowables, f"{record.id} carries no values"
        for row in record.allowables:
            assert row.quantity.has_dimension("[pressure]")
            assert row.quantity.unit == "ksi", "the handbook tabulates in ksi; keep its units"


def test_every_bundled_material_is_covered_or_excused():
    """No material acquires "the handbook has nothing" without somebody writing it down.

    The omission reasons are not filler. Three of them are findings: 4140's only
    MIL-HDBK-5J table states in its own footnote that no statistical *or* specification
    basis supports it; 4340's records are a different heat-treat condition from this
    database's annealed one; and A356.0's casting allowables are indexed by a strength
    class the designer negotiates with the foundry, so there is no single value to attach.
    """
    db = default_allowables_db()
    covered = set(db.covered_materials())
    omitted = set(db.omitted_materials())

    assert not covered & omitted, (
        f"these materials are both covered and excused: {sorted(covered & omitted)}"
    )
    known = set(default_materials_db().known_materials())
    assert covered | omitted == known, (
        f"unaccounted materials: {sorted(known - (covered | omitted))}; "
        f"records or reasons for materials that no longer exist: "
        f"{sorted((covered | omitted) - known)}"
    )
    for material in sorted(omitted):
        reason = db.omission(material)
        assert reason and len(reason.split()) >= 8, (
            f"the reason MIL-HDBK-5J covers no {material} is {reason!r}, which tells a "
            f"reader nothing they could act on"
        )
    assert db.omission("AA-2024-T3") is None, "a covered material has no omission reason"


@pytest.mark.parametrize("record", _records(), ids=lambda r: r.id)
def test_the_rows_obey_the_orderings_a_misread_line_would_break(record):
    """Four laws every column of a design-property table satisfies.

    Read a line off by one on a sideways table and a tensile yield becomes a compressive
    yield, or a bearing allowable lands on the shear row. At least one of these fails.
    """
    for basis in record.bases():
        for direction in (GrainDirection.L, GrainDirection.LT):
            ftu = record.find(AllowableProperty.F_TU, basis=basis, direction=direction)
            fty = record.find(AllowableProperty.F_TY, basis=basis, direction=direction)
            assert fty.quantity.pint <= ftu.quantity.pint, (
                f"{record.id} {basis.value} {direction.value}: yield {fty.quantity} is "
                f"above ultimate {ftu.quantity}"
            )
        ftu_l = record.find(AllowableProperty.F_TU, basis=basis, direction=GrainDirection.L)
        fty_l = record.find(AllowableProperty.F_TY, basis=basis, direction=GrainDirection.L)
        fsu = record.find(AllowableProperty.F_SU, basis=basis)
        assert fsu.quantity.pint < ftu_l.quantity.pint, (
            f"{record.id} {basis.value}: ultimate shear {fsu.quantity} is not below "
            f"tensile ultimate {ftu_l.quantity}"
        )
        fbru = record.find(AllowableProperty.F_BRU, basis=basis, edge_ratio=2.0)
        fbry = record.find(AllowableProperty.F_BRY, basis=basis, edge_ratio=2.0)
        assert fbru.quantity.pint > ftu_l.quantity.pint
        assert fbry.quantity.pint > fty_l.quantity.pint


@pytest.mark.parametrize("record", _records(), ids=lambda r: r.id)
def test_the_weaker_basis_is_never_the_lower_number(record):
    """B-basis against A-basis, cell by cell — the transposed-column check.

    The record's own validator enforces this at load; asserting it here as well is
    deliberate, because the validator is what a future edit would relax.
    """
    by_key = {(*row.key(), row.basis): row for row in record.allowables}
    compared = 0
    for (*key, basis), row in by_key.items():
        if basis is not AllowableBasis.B_BASIS:
            continue
        a_row = by_key.get((*key, AllowableBasis.A_BASIS))
        if a_row is None:
            continue
        compared += 1
        assert row.quantity.pint >= a_row.quantity.pint
    if AllowableBasis.B_BASIS in record.bases():
        assert compared == 11, f"{record.id} compared {compared} cells, not the tabulated 11"


def test_an_a_basis_allowable_sits_below_the_other_publication_s_value():
    """The cross-source anchor: a lower tolerance bound is below a handbook typical value.

    The materials database's strengths come from ASM and from the alloy specifications —
    not from MIL-HDBK-5J — so this compares two independent readings of the same alloy. A
    digit slipped upward while transcribing lands the "allowable" above the typical value
    it is supposed to bound, and nothing inside the pack could see that.
    """
    materials = default_materials_db()
    checked = 0
    for record in _records():
        strongest = record.bases()[-1]
        pack = record.find(
            AllowableProperty.F_TU, basis=strongest, direction=GrainDirection.L
        ).quantity
        published = materials.get(record.material).ultimate_strength.quantity
        assert pack.pint < published.pint, (
            f"{record.id} tabulates a {strongest.value} tensile ultimate of {pack}, at or "
            f"above the {published} the materials database carries for {record.material}"
        )
        checked += 1
    assert checked == 6


def test_an_untabulated_cell_refuses_and_says_what_is_there():
    """A `...` in the handbook is an absence, and the neighbouring cell is not it."""
    record = default_allowables_db().get("MH5J-304-annealed-sheet")
    # The annealed stainless column tabulates bearing at e/D = 2.0 only.
    assert record.find(
        AllowableProperty.F_BRU, basis=AllowableBasis.SPECIFICATION_MINIMUM, edge_ratio=2.0
    ).quantity == _ksi(162)
    with pytest.raises(AllowableUnavailable) as refusal:
        record.find(
            AllowableProperty.F_BRU,
            basis=AllowableBasis.SPECIFICATION_MINIMUM,
            edge_ratio=1.5,
        )
    assert "e/D = 1.5" in str(refusal.value)
    assert "e/D = 2.0" in str(refusal.value), "the refusal does not say what is available"

    # And an A-basis reading of an S-basis-only table is absent, not the S value.
    with pytest.raises(AllowableUnavailable):
        record.find(
            AllowableProperty.F_TU, basis=AllowableBasis.A_BASIS, direction=GrainDirection.L
        )


def test_the_supersession_travels_with_every_value():
    """`standards-data`: the provenance record carries the note that a newer edition exists.

    It is folded into the citation `source`, which is the string the provenance roll-up
    renders — not a field beside it that a report would have to know to look for.
    """
    seen = 0
    for record in _records():
        for row in record.allowables:
            citation = record.citation(row)
            assert "MIL-HDBK-5J" in citation.source
            assert f"Table {record.table}" in citation.source
            assert "superseded" in citation.source
            assert "MMPDS" in citation.source, (
                "the note says a newer edition exists but not where to source values"
            )
            assert citation.basis is row.basis
            seen += 1
    assert seen == 106, f"the sweep saw {seen} citations, not the pack's 106 cells"


def test_the_supersession_survives_the_provenance_roll_up():
    """The note has to reach a reader, and `_distinct_sources` is what a reader sees."""
    from anvilate.evidence import _distinct_sources

    record = default_allowables_db().get("MH5J-7075-T6-sheet")
    prop = record.allowable(
        AllowableProperty.F_TY, basis=AllowableBasis.B_BASIS, direction=GrainDirection.L
    )
    (rendered,) = _distinct_sources({"yield_strength": prop.citation})
    assert "Table 3.7.6.0(b1)" in rendered
    assert "MMPDS" in rendered
    assert rendered.endswith("(b basis)")


def test_a_pack_allowable_passes_the_basis_gate_the_packs_already_run():
    """The pack is consumable by the gate that exists, not by one written for it.

    `require_basis` and `packs._guarded.design_allowable` take a `QuantityProperty`;
    `AllowableRecord.allowable` returns one. So a screen demanding B-basis gets the
    7075 B-basis yield, and the same demand against the S-basis-only stainless record
    is refused with the reason — rather than quietly served the specification minimum.
    """
    db = default_allowables_db()
    b_basis = db.get("MH5J-7075-T6-sheet").allowable(
        AllowableProperty.F_TY, basis=AllowableBasis.B_BASIS, direction=GrainDirection.L
    )
    assert require_basis(
        b_basis, AllowableBasis.B_BASIS, material_id="AA-7075-T6", name="yield_strength"
    ) == _ksi(72)

    spec_min = db.get("MH5J-304-annealed-sheet").allowable(
        AllowableProperty.F_TY,
        basis=AllowableBasis.SPECIFICATION_MINIMUM,
        direction=GrainDirection.L,
    )
    with pytest.raises(InsufficientBasis):
        require_basis(spec_min, AllowableBasis.B_BASIS, material_id="SS-304", name="yield_strength")

    class _Record:  # what a pack screen reads a strength off
        yield_strength = spec_min

    refused = design_allowable(
        _Record(), "yield_strength", material_id="SS-304", basis=AllowableBasis.B_BASIS
    )
    assert refused.quantity is None
    assert "requires at least b_basis" in refused.note


def test_a_row_whose_conditions_do_not_match_its_property_is_refused():
    """The four ways a cell can be mislabelled, each tried."""
    good = {
        "property": AllowableProperty.F_TU,
        "basis": AllowableBasis.A_BASIS,
        "quantity": _ksi(64),
    }
    Allowable(**good, direction=GrainDirection.L)  # the shape the validator is written for

    with pytest.raises(ValueError, match="tabulated per grain direction"):
        Allowable(**good)
    with pytest.raises(ValueError, match="not a bearing allowable"):
        Allowable(**good, direction=GrainDirection.L, edge_ratio=2.0)

    shear = {
        "property": AllowableProperty.F_SU,
        "basis": AllowableBasis.A_BASIS,
        "quantity": _ksi(39),
    }
    Allowable(**shear)
    with pytest.raises(ValueError, match="tabulated undirected"):
        Allowable(**shear, direction=GrainDirection.L)

    bearing = {
        "property": AllowableProperty.F_BRU,
        "basis": AllowableBasis.A_BASIS,
        "quantity": _ksi(104),
    }
    Allowable(**bearing, edge_ratio=1.5)
    with pytest.raises(ValueError, match="edge-distance ratio"):
        Allowable(**bearing)
    with pytest.raises(ValueError, match="must be positive"):
        Allowable(**bearing, edge_ratio=0.0)


def test_a_typical_value_is_not_an_allowable():
    """The one basis this pack may never hold, and the one it holds by omission.

    An unclassified row cannot be built at all — `basis` is required — so the only way
    to smuggle a mean in here is to name it, and naming it is refused.
    """
    with pytest.raises(ValueError, match="not a design-allowable basis"):
        Allowable(
            property=AllowableProperty.F_SU,
            basis=AllowableBasis.TYPICAL,
            quantity=_ksi(39),
        )
    with pytest.raises(ValueError):  # pydantic: basis is required
        Allowable(property=AllowableProperty.F_SU, quantity=_ksi(39))


def test_a_non_stress_or_impossible_allowable_is_refused():
    for bad in (Quantity(magnitude=64.0, unit="mm"), _ksi(0.0), _ksi(-64.0)):
        with pytest.raises(ValueError):
            Allowable(property=AllowableProperty.F_SU, basis=AllowableBasis.A_BASIS, quantity=bad)


def test_a_transposed_basis_column_is_refused_at_load_and_on_a_copy():
    """The record's invariant, and the copy that would otherwise defeat it.

    `model_copy` runs no after-validator on a plain pydantic model, so a record rebuilt
    with swapped rows would keep the class's guarantee and none of its checking. The
    records inherit `RevalidatedModel` for exactly this.
    """
    record = default_allowables_db().get("MH5J-2024-T3-sheet")
    swapped = []
    for row in record.allowables:
        if row.key() == ("F_tu", "L", None):
            other = (
                AllowableBasis.A_BASIS
                if row.basis is AllowableBasis.B_BASIS
                else AllowableBasis.B_BASIS
            )
            swapped.append(row.model_copy(update={"basis": other}))
        else:
            swapped.append(row)
    with pytest.raises(ValueError, match="transposed"):
        record.model_copy(update={"allowables": tuple(swapped)})

    with pytest.raises(ValueError, match="twice"):
        record.model_copy(update={"allowables": record.allowables + record.allowables[:1]})
    with pytest.raises(ValueError, match="carries no allowables"):
        record.model_copy(update={"allowables": ()})


def test_a_thickness_range_answers_both_kinds_of_column():
    bounded = default_allowables_db().get("MH5J-2024-T3-sheet").thickness
    assert bounded.covers(Quantity(magnitude=0.064, unit="inch"))
    assert not bounded.covers(Quantity(magnitude=0.250, unit="inch"))
    assert not bounded.covers(Quantity(magnitude=0.005, unit="inch")), (
        "the 0.008-0.009 column of the same table is a different set of allowables"
    )

    open_ended = default_allowables_db().get("MH5J-Ti-6Al-4V-annealed-sheet").thickness
    assert open_ended.minimum is None
    assert open_ended.covers(Quantity(magnitude=0.001, unit="inch"))
    assert not open_ended.covers(Quantity(magnitude=0.25, unit="inch"))
    with pytest.raises(ValueError, match="must be a length"):
        open_ended.covers(_ksi(64))

    with pytest.raises(ValueError, match="runs backwards"):
        ThicknessRange(
            maximum=Quantity(magnitude=0.010, unit="inch"),
            minimum=Quantity(magnitude=0.128, unit="inch"),
        )


def test_the_record_renders_what_tells_it_apart_from_its_neighbours():
    """A 2024-T3 sheet record and a 2024-T3 plate record differ only in form and
    thickness; a rendering that drops either names two different tables the same way."""
    record = default_allowables_db().get("MH5J-6061-T6-sheet")
    rendered = str(record)
    for expected in ("6061", "T6", "sheet", "0.249", "3.6.2.0(b1)", "3-264", "a basis"):
        assert expected in rendered, f"the rendering omits {expected!r}: {rendered}"


def test_an_unknown_record_is_refused_with_near_misses():
    db = default_allowables_db()
    with pytest.raises(UnknownAllowableRecordError) as refusal:
        db.get("MH5J-7075-T6-shet")
    assert "MH5J-7075-T6-sheet" in str(refusal.value)
    assert db.for_material("AA-7075-T6") == (db.get("MH5J-7075-T6-sheet"),)
    assert db.for_material("ASTM-A36") == ()
    assert not db.has_record("MH5J-7075-T6-shet")
