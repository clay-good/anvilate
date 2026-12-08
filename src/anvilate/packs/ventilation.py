"""The ventilation pack: declare a zone's outdoor air, get an ASHRAE 62.1 adequacy scorecard.

Completing the facility trio with :mod:`anvilate.packs.noise_exposure` and
:mod:`anvilate.packs.lighting`, this pack screens what an occupied space breathes. A
:class:`VentilationZone` declares the ASHRAE 62.1 demand (per-person and per-area outdoor-air rates,
occupancy, floor area, and the zone air distribution effectiveness), the outdoor airflow actually
delivered, the room volume, and the minimum air-change rate the application calls for.
:func:`screen_ventilation` computes the required outdoor air and the delivered air-change rate, and
rolls both into a cited PASS/FAIL scorecard — a zone can meet the outdoor-air rate yet fall short on
air changes in a large-volume space, or the reverse. The rates and the air-change minimum are the
caller's cited values; the arithmetic is the pack's.
"""

from __future__ import annotations

from pydantic import ConfigDict

from ..analysis import (
    air_changes_per_hour,
    airflow_for_air_changes,
    breathing_zone_outdoor_airflow,
)
from ..derivation import Derivation, SymbolValue
from ..scorecard import (
    CheckStatus,
    Direction,
    Need,
    RepairHint,
    Scorecard,
    ScorecardEntry,
    ValueSource,
)
from ..units import Quantity
from ._guarded import GuardedInputs

__all__ = [
    "VentilationZone",
    "screen_ventilation",
]

_OUTDOOR_AIR_REFERENCE = "ASHRAE 62.1 ventilation-rate procedure (Voz)"
_AIR_CHANGE_REFERENCE = "application minimum air changes per hour"


class VentilationZone(GuardedInputs):
    """An occupied zone's ventilation demand and what it is actually given.

    ``people_outdoor_rate`` R_p (airflow per person) and ``occupancy`` P_z set the people demand;
    ``area_outdoor_rate`` R_a (airflow per floor area) and ``floor_area`` A_z set the area demand;
    ``zone_air_distribution_effectiveness`` E_z discounts for imperfect delivery.
    ``provided_outdoor_airflow`` is the outdoor air actually supplied, ``room_volume`` the space it
    serves, and ``required_air_changes`` the minimum ACH the application needs. All caller-supplied.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    people_outdoor_rate: Quantity
    occupancy: float
    area_outdoor_rate: Quantity
    floor_area: Quantity
    zone_air_distribution_effectiveness: float
    provided_outdoor_airflow: Quantity
    room_volume: Quantity
    required_air_changes: float


# What a check here could not run without, for the report in `anvilate.needs`.
_NEEDS_OUTDOOR_AIR = Need(
    declaration="element_params.occupancy",
    takes=("the zone's occupancy and floor area, with the ASHRAE 62.1 Table 6-1 rates for each"),
    sources=(ValueSource.STANDARD, ValueSource.USER),
)
_NEEDS_AIR_CHANGES = Need(
    declaration="element_params.required_air_changes",
    takes="the air changes per hour the space requires",
    sources=(ValueSource.STANDARD, ValueSource.USER),
)


def screen_ventilation(
    zone: VentilationZone,
    *,
    required_safety_factor: float = 1.0,
) -> Scorecard:
    """Screen a :class:`VentilationZone` for outdoor air and air changes; return its scorecard.

    Screens the delivered outdoor airflow against the ASHRAE 62.1 required V_oz (safety factor
    provided/required, PASS when the zone gets enough outdoor air) and the delivered air-change rate
    against the application minimum (safety factor ACH/ACH_required), each against
    ``required_safety_factor`` (1.0 — the rates carry their own margins). Returns a
    :class:`~anvilate.scorecard.Scorecard` with a cited PASS/FAIL entry for each.
    """
    required = breathing_zone_outdoor_airflow(
        people_outdoor_rate=zone.people_outdoor_rate,
        occupancy=zone.occupancy,
        area_outdoor_rate=zone.area_outdoor_rate,
        floor_area=zone.floor_area,
        zone_air_distribution_effectiveness=zone.zone_air_distribution_effectiveness,
    )
    provided = zone.provided_outdoor_airflow.to("L/s").magnitude
    required_ls = required.to("L/s").magnitude
    oa_sf = provided / required_ls if required_ls > 0 else None
    oa_derivation = Derivation(
        symbolic="V_oz = (R_p · P_z + R_a · A_z) / E_z",
        inputs=(
            # The four units of this sum are required rather than preferred, because they
            # only add up together: L/s per person, L/s per square metre, and an area in
            # square metres. A declared system used to convert the area alone and leave the
            # rates where they were — `5.00 ft³/min · 50 + 0.0600 ft/min · 464515200.00 mm²`,
            # three units in one sum and no reader able to add it.
            #
            # `UnitSystem` has a volumetric flow and a velocity now, and the pin still has
            # to stay: those live in the metre/foot family (ft³/s, ft/s) while an area is
            # `area_unit`, in². ft/s · in² is not ft³/s — it is out by 144 — so converting
            # this sum would trade three units for three that compose no better. The unit
            # a sum adds up in is a fact about the sum, which is why these say it.
            SymbolValue(
                symbol="R_p",
                description="outdoor airflow required per person",
                value=zone.people_outdoor_rate,
                unit="L/s",
                unit_is_required=True,
            ),
            SymbolValue(symbol="P_z", description="zone occupancy", value=zone.occupancy),
            SymbolValue(
                symbol="R_a",
                description="outdoor airflow required per unit of floor area",
                value=zone.area_outdoor_rate,
                unit="L/s/m**2",
                unit_is_required=True,
            ),
            SymbolValue(
                symbol="A_z",
                description="zone floor area",
                value=zone.floor_area,
                unit="m**2",
                unit_is_required=True,
            ),
            SymbolValue(
                symbol="E_z",
                description="zone air distribution effectiveness — 1.0 for good mixing, less "
                "where supply air short-circuits to the return",
                value=zone.zone_air_distribution_effectiveness,
            ),
        ),
        result=SymbolValue(
            symbol="V_oz",
            description="outdoor airflow the zone must be supplied",
            value=required,
            unit="L/s",
            unit_is_required=True,
        ),
        citation=_OUTDOOR_AIR_REFERENCE,
    )
    oa_entry = ScorecardEntry.from_safety_factor(
        "outdoor air",
        computed=oa_sf,
        required=required_safety_factor,
        unavailable=(
            "the zone requires no outdoor air, so there is no rate to judge the supply against; "
            "declare `occupancy`, `people_outdoor_rate`, `floor_area` and `area_outdoor_rate` from"
            " ASHRAE 62.1 Table 6-1"
        ),
        needs=(_NEEDS_OUTDOOR_AIR,),
    ).model_copy(update={"reference": _OUTDOOR_AIR_REFERENCE, "derivation": oa_derivation})
    if oa_entry.status is CheckStatus.FAIL:
        # Both checks in this card are levered by the same knob — the air actually
        # delivered — and they ask different amounts of it. The card carries both numbers
        # rather than one: the zone needs whichever is larger, and a reader who is told
        # only the governing one cannot see how far apart the two demands are.
        oa_entry = oa_entry.model_copy(
            update={
                "repair_hint": RepairHint.solved(
                    "provided_outdoor_airflow",
                    direction=Direction.INCREASE,
                    value=required_ls * required_safety_factor,
                    unit="L/s",
                    provenance="ASHRAE 62.1 breathing-zone airflow at the required margin",
                )
            }
        )

    ach = air_changes_per_hour(airflow=zone.provided_outdoor_airflow, room_volume=zone.room_volume)
    ach_sf = ach / zone.required_air_changes if zone.required_air_changes > 0 else None
    ach_derivation = Derivation(
        symbolic="ACH = Q / V",
        inputs=(
            SymbolValue(
                symbol="Q",
                description="outdoor airflow delivered to the zone",
                value=zone.provided_outdoor_airflow,
                unit="m**3/hour",
                # Both halves keep their unit under every system, because the pair has to
                # divide to a per-hour rate. `UnitSystem` has a volumetric flow now, in
                # ft³/s, and it does not help: a volume has the dimensionality of a section
                # modulus and converts to mm³, and ft³/s divided by mm³ is not a per-hour
                # rate of anything.
                unit_is_required=True,
            ),
            SymbolValue(
                symbol="V",
                description="room volume",
                value=zone.room_volume,
                unit="m**3",
                unit_is_required=True,
            ),
        ),
        result=SymbolValue(
            symbol="ACH",
            description="air changes per hour the delivered airflow achieves",
            # A rate, with its unit, because that is what Q/V comes to. It was a bare
            # 0.94 while the line above it divided a flow by a volume and gave 0.94 per
            # hour — a reviewer doing the division on the page arrives at a rate and reads
            # a pure number, and only the gloss said which.
            value=Quantity(magnitude=ach, unit="1/hour"),
            unit="1/hour",
            unit_is_required=True,
        ),
        citation=_AIR_CHANGE_REFERENCE,
    )
    ach_entry = ScorecardEntry.from_safety_factor(
        "air changes per hour",
        computed=ach_sf,
        required=required_safety_factor,
        unavailable=(
            "required_air_changes is zero, so there is no rate to judge against; declare "
            "`required_air_changes` for the space"
        ),
        needs=(_NEEDS_AIR_CHANGES,),
    ).model_copy(update={"reference": _AIR_CHANGE_REFERENCE, "derivation": ach_derivation})
    if ach_entry.status is CheckStatus.FAIL:
        ach_entry = ach_entry.model_copy(
            update={
                "repair_hint": RepairHint.solved(
                    "provided_outdoor_airflow",
                    direction=Direction.INCREASE,
                    value=airflow_for_air_changes(
                        air_changes_per_hour=zone.required_air_changes * required_safety_factor,
                        room_volume=zone.room_volume,
                    )
                    .to("L/s")
                    .magnitude,
                    unit="L/s",
                    provenance="airflow_for_air_changes at the required margin",
                )
            }
        )
    return Scorecard(entries=(oa_entry, ach_entry))
