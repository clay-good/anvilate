"""The electrical pack: declare a feeder, get an NEC voltage-drop-and-ampacity scorecard.

Alongside the facility packs, this pack screens the wire between a panel and a load. A
:class:`Feeder` declares the load it serves (power, power factor, voltage), the conductor run
(resistivity, one-way length, cross-section, optional reactance), and the two limits it must satisfy
— the ampacity of the chosen conductor and the acceptable voltage-drop percentage.
:func:`screen_feeder` finds the load current, the drop that current makes along the run, and rolls
both checks into a cited PASS/FAIL scorecard. The two governing conditions trade off with conductor
size: a wire fat enough to carry the current can still drop too much voltage over a long run, so the
length, not the current, often sizes the cable. The ampacity and drop limit are the caller's
code-derived values; the arithmetic is the pack's.
"""

from __future__ import annotations

from pydantic import ConfigDict

from ..analysis import (
    conductor_resistance,
    line_current_for_power,
    voltage_drop_three_phase,
)
from ..derivation import Derivation, SymbolValue
from ..scorecard import CheckStatus, Direction, RepairHint, Scorecard, ScorecardEntry
from ..units import Quantity
from ._guarded import GuardedInputs

__all__ = [
    "Feeder",
    "screen_feeder",
]

_DROP_REFERENCE = "NEC 210.19(A)/215.2 informational note — feeder voltage drop"
_AMPACITY_REFERENCE = "NEC 310.16 — conductor ampacity"


class Feeder(GuardedInputs):
    """A three-phase feeder run and the two limits its screen checks.

    ``load_power`` P, ``power_factor`` cosφ, and ``line_voltage`` V_LL describe the load; the run is
    a conductor of ``resistivity`` ρ, ``one_way_length`` L, and ``conductor_area`` A, with optional
    ``reactance`` X. ``conductor_ampacity`` is the chosen conductor's rated current and
    ``drop_limit_percent`` the acceptable drop as a percent of nominal (3.0 by the NEC note). All
    are the caller's values.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)
    # A reactance is signed in the general case -- capacitive one way, inductive the other
    # -- but not in this one: the voltage-drop relation here is written for an inductive
    # feeder and `electrical` refuses a negative reactance outright. Declaring the field
    # signed only exempted it from this model's guard so the refusal could come from two
    # layers down, out of a screen that had already accepted the feeder.
    signed_fields = ()
    positive_fields = ("load_power", "conductor_area", "one_way_length")

    load_power: Quantity
    power_factor: float
    line_voltage: Quantity
    resistivity: Quantity
    one_way_length: Quantity
    conductor_area: Quantity
    conductor_ampacity: Quantity
    drop_limit_percent: float = 3.0
    reactance: Quantity | None = None


def screen_feeder(
    feeder: Feeder,
    *,
    required_safety_factor: float = 1.0,
) -> Scorecard:
    """Screen a :class:`Feeder` for voltage drop and ampacity, and return its scorecard.

    Finds the load current, the voltage drop it makes along the run, and screens the drop percent
    against the limit (safety factor limit/drop) and the load current against the conductor ampacity
    (safety factor ampacity/current), each against ``required_safety_factor`` (1.0 — the limits
    carry their own margins). Returns a :class:`~anvilate.scorecard.Scorecard` with a cited
    PASS/FAIL entry for each; a long run can pass ampacity yet fail on voltage drop.
    """
    current = line_current_for_power(
        real_power=feeder.load_power,
        line_voltage=feeder.line_voltage,
        power_factor=feeder.power_factor,
    )
    resistance = conductor_resistance(
        resistivity=feeder.resistivity,
        length=feeder.one_way_length,
        cross_section_area=feeder.conductor_area,
    )
    drop = voltage_drop_three_phase(
        line_current=current,
        resistance=resistance,
        power_factor=feeder.power_factor,
        reactance=feeder.reactance,
    )
    drop_percent = drop.to("V").magnitude / feeder.line_voltage.to("V").magnitude * 100.0
    drop_sf = feeder.drop_limit_percent / drop_percent if drop_percent > 0 else None
    # cosφ and sinφ are declared rather than written as functions of the power factor: the
    # substituter resolves symbols, not calls, so `cos φ` would render with a bare `cos`
    # where a number belongs. The reactive term is present even on a resistance-only run,
    # where X is zero — a term shown as zero is read; a term left out is not.
    reactance = (
        feeder.reactance if feeder.reactance is not None else Quantity(magnitude=0.0, unit="ohm")
    )
    sin_phi = (1.0 - feeder.power_factor**2) ** 0.5
    drop_derivation = Derivation(
        symbolic="ΔV = √(3) · I · (R · cosφ + X · sinφ)",
        inputs=(
            SymbolValue(symbol="I", description="line current", value=current, unit="A"),
            SymbolValue(
                symbol="R",
                description="conductor resistance over the one-way run, ρ · L / A",
                value=resistance,
                unit="ohm",
            ),
            SymbolValue(
                symbol="cosφ",
                description="load power factor",
                value=feeder.power_factor,
            ),
            SymbolValue(
                symbol="X",
                description="conductor reactance over the run",
                value=reactance,
                unit="ohm",
            ),
            SymbolValue(
                symbol="sinφ",
                description="reactive component of the load, √(1 − cos²φ)",
                value=sin_phi,
            ),
        ),
        result=SymbolValue(
            symbol="ΔV",
            description=(
                f"line-to-line voltage drop over the run — {drop_percent:.3g}% of the "
                f"{feeder.line_voltage.to('V').magnitude:.0f} V supply"
            ),
            value=drop,
            unit="V",
        ),
        citation=_DROP_REFERENCE,
    )
    drop_entry = ScorecardEntry.from_safety_factor(
        "voltage drop", computed=drop_sf, required=required_safety_factor
    ).model_copy(update={"reference": _DROP_REFERENCE, "derivation": drop_derivation})

    amps = current.to("A").magnitude
    ampacity = feeder.conductor_ampacity.to("A").magnitude
    ampacity_sf = ampacity / amps if amps > 0 else None
    # The ampacity itself is the caller's, off NEC 310.16 for their conductor and
    # installation; the current it is screened against is the part this pack computes.
    ampacity_derivation = Derivation(
        symbolic="I = P / (√(3) · V_L · cosφ)",
        inputs=(
            SymbolValue(
                symbol="P",
                description="three-phase load power",
                value=feeder.load_power,
                unit="kW",
            ),
            SymbolValue(
                symbol="V_L",
                description="line-to-line voltage",
                value=feeder.line_voltage,
                unit="V",
            ),
            SymbolValue(symbol="cosφ", description="load power factor", value=feeder.power_factor),
        ),
        result=SymbolValue(
            symbol="I",
            description="line current the conductor must carry",
            value=current,
            unit="A",
        ),
        citation=_AMPACITY_REFERENCE,
    )
    ampacity_entry = ScorecardEntry.from_safety_factor(
        "conductor ampacity", computed=ampacity_sf, required=required_safety_factor
    ).model_copy(update={"reference": _AMPACITY_REFERENCE, "derivation": ampacity_derivation})
    if ampacity_entry.status is CheckStatus.FAIL:
        ampacity_entry = ampacity_entry.model_copy(
            update={
                "repair_hint": RepairHint.solved(
                    "conductor_ampacity",
                    direction=Direction.INCREASE,
                    value=amps * required_safety_factor,
                    unit="A",
                    provenance="line current the run carries, at the required margin",
                )
            }
        )
    if drop_entry.status is CheckStatus.FAIL:
        drop_entry = _area_for_drop(
            drop_entry,
            feeder=feeder,
            current=current,
            drop=drop,
            resistance=resistance,
            reactance=reactance,
            required=required_safety_factor,
        )
    return Scorecard(entries=(drop_entry, ampacity_entry))


def _area_for_drop(
    entry: ScorecardEntry,
    *,
    feeder: Feeder,
    current: Quantity,
    drop: Quantity,
    resistance: Quantity,
    reactance: Quantity,
    required: float,
) -> ScorecardEntry:
    """The conductor area that brings the drop inside the limit — where one exists.

    Only the resistive half of the drop moves with the conductor: R = ρ·L/A, while the
    reactance is the run's geometry. ΔV(R) = k·R + c is affine in R, so the split is read
    off two legal points — the drop the screen already computed, and the same call at half
    the resistance. Asking for it at R = 0 would be one call instead of two, and
    :func:`voltage_drop_three_phase` refuses that, rightly: a conductor has a resistance.

    **The reactive half can eat the whole budget.** On a long run at a poor power factor
    the √3·I·X·sinφ term alone can exceed the allowance, and then no conductor size
    reaches it — the fix is a different route, power-factor correction, or a higher
    distribution voltage, none of which is this parameter. The check keeps its FAIL and
    offers NO hint, because a lever that cannot reach is worse than silence.
    """
    total = drop.to("V").magnitude
    halved = (
        voltage_drop_three_phase(
            line_current=current,
            resistance=Quantity(magnitude=resistance.to("ohm").magnitude / 2.0, unit="ohm"),
            power_factor=feeder.power_factor,
            reactance=reactance,
        )
        .to("V")
        .magnitude
    )
    reactive = 2.0 * halved - total
    allowance = feeder.line_voltage.to("V").magnitude * feeder.drop_limit_percent / 100.0 / required
    resistive = total - reactive
    if allowance - reactive <= 0.0 or resistive <= 0.0:
        return entry
    return entry.model_copy(
        update={
            "repair_hint": RepairHint.solved(
                "conductor_area",
                direction=Direction.INCREASE,
                value=feeder.conductor_area.to("mm**2").magnitude
                * resistive
                / (allowance - reactive),
                unit="mm**2",
                provenance="resistive half of the drop, which scales as 1/A",
            )
        }
    )
