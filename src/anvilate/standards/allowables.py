"""MIL-HDBK-5J design allowables: basis-tagged strengths with table citations.

The materials database carries one strength per material — enough to screen with,
but a *typical* or specification-minimum value, and one that says nothing about
the product form it was measured on. A design allowable is a different object: it
belongs to a named table, a product form, a thickness range and a grain
direction, and it carries a statistical claim about the population — A-basis (99%
of the population exceeds it, at 95% confidence) or B-basis (90%, at 95%
confidence). Aerospace primary structure is sized on those, not on handbook means.

This pack is a curated slice of MIL-HDBK-5J's "Design Mechanical and Physical
Properties" tables covering the alloys the bundled materials database already
carries. It is deliberately not a transcription of the handbook: what is here is
the room-temperature strength allowables for one canonical product form per alloy,
each cell traceable to a table number and a page.

**MIL-HDBK-5J is superseded.** It was the last edition, it is public domain, and
the allowables are maintained today in the paid MMPDS. That note is not left to a
docstring: :meth:`AllowableRecord.citation` folds it into the ``source`` string of
every citation the pack produces, so a value cannot reach a provenance roll-up or
a report without carrying the supersession with it.

The lookup refuses rather than substitutes, in three places that matter:

- an allowable the table does not tabulate (a ``...`` cell) raises
  :class:`AllowableUnavailable`, it does not fall back to a neighbouring cell;
- a material the handbook does not cover has a written reason in the pack's
  ``omitted`` block, so "no record" is a decision somebody made rather than a gap;
- ``basis`` is never optional on a row. There is no unclassified allowable here.
"""

from __future__ import annotations

import difflib
from enum import StrEnum
from functools import cache

import yaml
from pydantic import ConfigDict, model_validator

from .._models import Named, Provenance, RevalidatedModel
from ..units import Quantity
from .records import AllowableBasis, PropertyCitation, QuantityProperty

__all__ = [
    "Allowable",
    "AllowableProperty",
    "AllowableRecord",
    "AllowableUnavailable",
    "AllowablesDatabase",
    "GrainDirection",
    "UnknownAllowableRecordError",
    "default_allowables_db",
]


class _Base(RevalidatedModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GrainDirection(StrEnum):
    """The grain direction an allowable was measured in.

    Rolled product is anisotropic and the handbook tabulates the directions
    separately: for 2024-T3 sheet the long-transverse tensile ultimate is a full
    ksi below the longitudinal. A check that reads "the" strength of a sheet has
    silently picked one.
    """

    L = "L"  # longitudinal — parallel to the rolling direction
    LT = "LT"  # long transverse — across the width
    ST = "ST"  # short transverse — through the thickness


class AllowableProperty(StrEnum):
    """The strength allowables MIL-HDBK-5J's design-property tables tabulate."""

    F_TU = "F_tu"  # tensile ultimate
    F_TY = "F_ty"  # tensile yield
    F_CY = "F_cy"  # compressive yield
    F_SU = "F_su"  # ultimate shear
    F_BRU = "F_bru"  # ultimate bearing
    F_BRY = "F_bry"  # bearing yield


# The tables give F_tu, F_ty and F_cy per grain direction and the rest undirected.
# Which is which is a fact about the source, so it is written down once and both
# halves of the rule are enforced: a directional property without a direction is
# as wrong as an undirected one carrying a spurious L.
_DIRECTIONAL = frozenset({AllowableProperty.F_TU, AllowableProperty.F_TY, AllowableProperty.F_CY})

# Bearing allowables are tabulated at two edge-distance ratios (e/D = 1.5 and 2.0)
# and mean nothing without one; every other property is a single column.
_BEARING = frozenset({AllowableProperty.F_BRU, AllowableProperty.F_BRY})

_PROPERTY_LABELS = {
    AllowableProperty.F_TU: "tensile ultimate",
    AllowableProperty.F_TY: "tensile yield",
    AllowableProperty.F_CY: "compressive yield",
    AllowableProperty.F_SU: "ultimate shear",
    AllowableProperty.F_BRU: "ultimate bearing",
    AllowableProperty.F_BRY: "bearing yield",
}

# A design allowable carries a population claim by definition. `AllowableBasis`
# also spells TYPICAL, which is the one thing this pack must never hold: a mean
# tagged as an allowable is the exact confusion the basis field exists to end.
_ALLOWABLE_BASES = frozenset(
    {
        AllowableBasis.SPECIFICATION_MINIMUM,
        AllowableBasis.B_BASIS,
        AllowableBasis.A_BASIS,
    }
)


class AllowableUnavailable(KeyError):
    """The record does not tabulate the requested allowable.

    Raised rather than returning a neighbouring cell, because the neighbours are
    the wrong answer in a specific way: the ST allowable of a sheet is not its L
    allowable, and an e/D = 1.5 bearing allowable is roughly three-quarters of the
    e/D = 2.0 one.
    """

    def __init__(self, record_id: str, wanted: str, available: list[str]) -> None:
        self.record_id = record_id
        self.wanted = wanted
        self.available = available
        super().__init__(f"{record_id} tabulates no {wanted}. It carries: {', '.join(available)}")


class UnknownAllowableRecordError(KeyError):
    """A requested allowables record ID is not in the pack."""

    def __init__(self, record_id: str, suggestions: list[str]) -> None:
        self.record_id = record_id
        self.suggestions = suggestions
        hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
        super().__init__(f"no allowables record {record_id!r}{hint}")


class Allowable(_Base):
    """One cell of a design-property table: a strength, its basis, its conditions."""

    property: AllowableProperty
    basis: AllowableBasis
    quantity: Quantity
    direction: GrainDirection | None = None
    edge_ratio: float | None = None  # e/D, for the bearing allowables only

    @model_validator(mode="after")
    def _conditions_match_the_property(self) -> Allowable:
        directional = self.property in _DIRECTIONAL
        if directional and self.direction is None:
            raise ValueError(
                f"{self.property.value} is tabulated per grain direction and this row "
                f"names none; rolled product is anisotropic, so an undirected value here "
                f"would be one of L/LT/ST picked silently"
            )
        if not directional and self.direction is not None:
            raise ValueError(
                f"{self.property.value} is tabulated undirected and this row claims "
                f"{self.direction.value}; a direction the source does not distinguish "
                f"reads as evidence it does"
            )
        bearing = self.property in _BEARING
        if bearing and self.edge_ratio is None:
            raise ValueError(
                f"{self.property.value} is tabulated per edge-distance ratio and this row "
                f"names none; at e/D = 1.5 the allowable is roughly three-quarters of the "
                f"e/D = 2.0 value, so the ratio is not a detail"
            )
        if not bearing and self.edge_ratio is not None:
            raise ValueError(
                f"{self.property.value} is not a bearing allowable and takes no edge ratio"
            )
        if self.edge_ratio is not None and self.edge_ratio <= 0:
            raise ValueError(f"edge ratio must be positive; got {self.edge_ratio}")
        if self.basis not in _ALLOWABLE_BASES:
            raise ValueError(
                f"{self.basis.value} is not a design-allowable basis. A typical value is "
                f"the middle of the scatter, so roughly half the material is weaker than "
                f"it; it belongs in the materials database, not in an allowables pack"
            )
        if not self.quantity.has_dimension("[pressure]"):
            raise ValueError(
                f"an allowable is a stress; got {self.quantity.dimensionality} ({self.quantity})"
            )
        if self.quantity.magnitude <= 0:
            raise ValueError(f"an allowable must be positive; got {self.quantity}")
        return self

    def key(self) -> tuple[str, str | None, float | None]:
        """What this row is an allowable *for*, ignoring its basis.

        Two rows sharing a key are the A- and B-basis readings of one table cell,
        which is what lets the record check that B is never below A.
        """
        return (
            self.property.value,
            self.direction.value if self.direction else None,
            self.edge_ratio,
        )

    def describe(self) -> str:
        """The cell in words: ``"tensile ultimate (L), B-basis"``."""
        parts = [_PROPERTY_LABELS[self.property]]
        if self.direction is not None:
            parts.append(f"({self.direction.value})")
        if self.edge_ratio is not None:
            parts.append(f"(e/D = {self.edge_ratio})")
        parts.append(f"{self.basis.value.replace('_', ' ')}")
        return " ".join(parts)


class ThicknessRange(_Base):
    """The product thickness the tabulated column applies to.

    ``minimum`` is absent where the handbook writes an open-ended "≤ t" column.
    """

    maximum: Quantity
    minimum: Quantity | None = None

    @model_validator(mode="after")
    def _ordered_lengths(self) -> ThicknessRange:
        for name, value in (("maximum", self.maximum), ("minimum", self.minimum)):
            if value is not None and not value.has_dimension("[length]"):
                raise ValueError(f"thickness {name} must be a length; got {value}")
            if value is not None and value.magnitude <= 0:
                raise ValueError(f"thickness {name} must be positive; got {value}")
        if self.minimum is not None and self.minimum.pint > self.maximum.pint:
            raise ValueError(f"thickness range runs backwards: {self.minimum} to {self.maximum}")
        return self

    def covers(self, thickness: Quantity) -> bool:
        """Whether a product thickness falls in this column."""
        if not thickness.has_dimension("[length]"):
            raise ValueError(f"thickness must be a length; got {thickness}")
        if thickness.pint > self.maximum.pint:
            return False
        return self.minimum is None or thickness.pint >= self.minimum.pint

    def __str__(self) -> str:
        if self.minimum is None:
            return f"up to {self.maximum}"
        return f"{self.minimum} to {self.maximum}"


class AllowableRecord(_Base):
    """One column-group of one MIL-HDBK-5J design-property table.

    A record is an (alloy, temper, product form, thickness range) and the strength
    allowables tabulated for it. The handbook's identity of the values — the table
    number and the page — is carried on the record rather than reconstructed, so a
    reviewer can open the scan at the page and read the same cells back.
    """

    id: str
    material: str  # the bundled materials-database ID this record is an allowable for
    alloy: Named
    temper: Named
    form: Named
    specification: Provenance
    table: Provenance  # e.g. "3.2.3.0(b1)"
    page: Provenance  # the handbook page the table is printed on, e.g. "3-71"
    thickness: ThicknessRange
    allowables: tuple[Allowable, ...]
    notes: tuple[str, ...] = ()
    edition: Provenance
    superseded_by: Provenance
    license: Provenance
    retrieved: str  # ISO date the values were read from the scan

    @model_validator(mode="after")
    def _rows_are_distinct_and_ordered(self) -> AllowableRecord:
        if not self.allowables:
            raise ValueError(
                f"{self.id} carries no allowables. An empty record reads as 'the handbook "
                f"covers this and found nothing', which is not what an absent table means"
            )
        seen: dict[tuple, Allowable] = {}
        for row in self.allowables:
            signature = (*row.key(), row.basis.value)
            if signature in seen:
                raise ValueError(f"{self.id} tabulates {row.describe()} twice")
            seen[signature] = row
        # A B-basis allowable is the weaker claim — 90% of the population exceeds it
        # against A-basis's 99% — so it is never *below* the A-basis value for the same
        # cell. Two adjacent columns transposed while transcribing breaks this and
        # nothing else would notice: both values are plausible strengths.
        for row in self.allowables:
            if row.basis is not AllowableBasis.B_BASIS:
                continue
            a_row = seen.get((*row.key(), AllowableBasis.A_BASIS.value))
            if a_row is not None and row.quantity.pint < a_row.quantity.pint:
                raise ValueError(
                    f"{self.id} has a B-basis {row.describe()} of {row.quantity} below its "
                    f"A-basis {a_row.quantity}. B-basis is the weaker claim (90% of the "
                    f"population exceeds it, against A-basis's 99%), so it cannot be the "
                    f"lower number — the two columns look transposed"
                )
        if not any(note for note in self.notes) and self.notes:
            raise ValueError(f"{self.id} carries a blank note")
        return self

    def source(self) -> str:
        """The citation source string: the table, the page, and the supersession.

        The supersession is *in* the source rather than beside it, because the
        provenance roll-up (:func:`anvilate.evidence.collect_provenance`) renders
        sources and would otherwise render a MIL-HDBK-5J allowable indistinguishably
        from a current one.
        """
        return (
            f"{self.edition} Table {self.table}, p. {self.page} [superseded — {self.superseded_by}]"
        )

    def condition(self, row: Allowable) -> str:
        """The conditions one allowable applies under, as a citation condition."""
        parts = [
            f"{self.alloy} {self.temper}",
            str(self.form),
            f"{self.thickness} thick",
            self.specification,
        ]
        if row.direction is not None:
            parts.append(f"{row.direction.value} grain")
        if row.edge_ratio is not None:
            parts.append(f"e/D = {row.edge_ratio}")
        parts.append("room temperature")
        return ", ".join(parts)

    def citation(self, row: Allowable) -> PropertyCitation:
        """The full provenance of one allowable — source, condition, basis, licence."""
        return PropertyCitation(
            source=self.source(),
            condition=self.condition(row),
            license=self.license,
            retrieved=self.retrieved,
            basis=row.basis,
        )

    def find(
        self,
        prop: AllowableProperty,
        *,
        basis: AllowableBasis,
        direction: GrainDirection | None = None,
        edge_ratio: float | None = None,
    ) -> Allowable:
        """The tabulated row, or :class:`AllowableUnavailable` naming what is here."""
        wanted = (
            prop.value,
            direction.value if direction else None,
            edge_ratio,
            basis.value,
        )
        for row in self.allowables:
            if (*row.key(), row.basis.value) == wanted:
                return row
        raise AllowableUnavailable(
            self.id,
            Allowable.model_construct(
                property=prop, basis=basis, direction=direction, edge_ratio=edge_ratio
            ).describe(),
            sorted({row.describe() for row in self.allowables}),
        )

    def allowable(
        self,
        prop: AllowableProperty,
        *,
        basis: AllowableBasis,
        direction: GrainDirection | None = None,
        edge_ratio: float | None = None,
    ) -> QuantityProperty:
        """One allowable as a cited property, ready for the basis gate.

        The return is the same :class:`~anvilate.standards.QuantityProperty` the
        materials database yields, so ``require_basis`` and the packs' design-allowable
        gate consume a MIL-HDBK-5J value with no new machinery — and refuse it when a
        check demands a basis this cell does not carry.
        """
        row = self.find(prop, basis=basis, direction=direction, edge_ratio=edge_ratio)
        return QuantityProperty(quantity=row.quantity, citation=self.citation(row))

    def bases(self) -> tuple[AllowableBasis, ...]:
        """The bases this record tabulates, strongest claim last."""
        present = {row.basis for row in self.allowables}
        return tuple(
            b
            for b in (
                AllowableBasis.SPECIFICATION_MINIMUM,
                AllowableBasis.B_BASIS,
                AllowableBasis.A_BASIS,
            )
            if b in present
        )

    def __str__(self) -> str:
        bases = ", ".join(b.value.replace("_", " ") for b in self.bases())
        return (
            f"{self.alloy} {self.temper} {self.form}, {self.thickness} "
            f"({self.specification}) — {len(self.allowables)} allowables on {bases}, "
            f"{self.edition} Table {self.table} p. {self.page}"
        )


class AllowablesDatabase:
    """The bundled design-allowables pack, plus the reasons for what it omits.

    ``omitted`` is half the database. A material with no allowables record either
    has a written reason here or the coverage gate fails, so "MIL-HDBK-5J has
    nothing for this" is a recorded finding rather than the absence of one.
    """

    def __init__(self, records: dict[str, AllowableRecord], omitted: dict[str, str]) -> None:
        self._records = records
        self._omitted = omitted

    def has_record(self, record_id: str) -> bool:
        return record_id in self._records

    def record_ids(self) -> list[str]:
        return sorted(self._records)

    def get(self, record_id: str) -> AllowableRecord:
        """The record, or :class:`UnknownAllowableRecordError` with near-misses."""
        try:
            return self._records[record_id]
        except KeyError:
            raise UnknownAllowableRecordError(
                record_id, difflib.get_close_matches(record_id, self._records, n=3)
            ) from None

    def for_material(self, material_id: str) -> tuple[AllowableRecord, ...]:
        """Every record covering a materials-database ID, by record ID."""
        return tuple(
            self._records[rid]
            for rid in sorted(self._records)
            if self._records[rid].material == material_id
        )

    def omission(self, material_id: str) -> str | None:
        """Why this pack carries no allowable for a material, if that is recorded."""
        return self._omitted.get(material_id)

    def omitted_materials(self) -> list[str]:
        return sorted(self._omitted)

    def covered_materials(self) -> list[str]:
        return sorted({record.material for record in self._records.values()})

    def __len__(self) -> int:
        return len(self._records)


def _load_records(text: str) -> AllowablesDatabase:
    """Parse the pack's YAML into records, filling each row's shared provenance."""
    doc = yaml.safe_load(text)
    dataset = doc["dataset"]
    records: dict[str, AllowableRecord] = {}
    for record_id, row in doc["records"].items():
        thickness = row["thickness"]
        unit = thickness["unit"]
        records[record_id] = AllowableRecord.model_validate(
            {
                "id": record_id,
                "material": row["material"],
                "alloy": row["alloy"],
                "temper": row["temper"],
                "form": row["form"],
                "specification": row["specification"],
                "table": row["table"],
                "page": row["page"],
                "thickness": {
                    "maximum": {"magnitude": float(thickness["max"]), "unit": unit},
                    **(
                        {"minimum": {"magnitude": float(thickness["min"]), "unit": unit}}
                        if "min" in thickness
                        else {}
                    ),
                },
                "allowables": [
                    {
                        "property": cell["property"],
                        "basis": cell["basis"],
                        "quantity": {"magnitude": float(cell["ksi"]), "unit": "ksi"},
                        "direction": cell.get("direction"),
                        "edge_ratio": cell.get("edge_ratio"),
                    }
                    for cell in row["allowables"]
                ],
                "notes": tuple(row.get("notes", ())),
                "edition": dataset["source"].split(",")[0],
                "superseded_by": " ".join(dataset["superseded_by"].split()),
                "license": dataset["license"],
                "retrieved": dataset["retrieved"],
            }
        )
    omitted = {
        material: " ".join(str(reason).split()) for material, reason in doc["omitted"].items()
    }
    return AllowablesDatabase(records, omitted)


@cache
def default_allowables_db() -> AllowablesDatabase:
    """The bundled MIL-HDBK-5J design-allowables pack."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "mil_hdbk_5j_allowables.yaml").read_text(
        encoding="utf-8"
    )
    return _load_records(text)
