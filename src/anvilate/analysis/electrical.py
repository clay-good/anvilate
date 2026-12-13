"""T1 analytical electrical power-distribution checks (power, current, drop, fault, ground).

The industrial and plant engineers this library serves size motor feeders and heater circuits, and
that comes down to a few crisp relations. Three-phase real power is P = √3·V_LL·I·cosφ, so the line
current a load draws is I = P/(√3·V_LL·cosφ). A conductor's resistance is R = ρ·L/A (copper's
resistivity ρ ≈ 1.68e-8 Ω·m), and the voltage it drops carrying that current is, for a three-phase
run, ΔV = √3·I·(R·cosφ + X·sinφ) — the resistive part plus, on longer AC runs, a reactive part. The
usual acceptance check is that the drop stays under a few percent of the nominal voltage, so a motor
at the end of a long feeder still sees enough voltage to start and run.

Beyond sizing the feeder, the module also gives the transformer full-load and available fault
current that set downstream interrupting ratings, the ideal-transformer voltage/current/impedance
transformation (V_s = V_p/n, I_s = I_p·n, Z_p = n²·Z_s), and the Dwight earthing resistance of a
driven ground rod (and rods in parallel). These are first-cut design values, not a full protection-
coordination or arc-flash study. Resistivity, reactance, power factor, and the grounding combining
factor are the caller's; inputs and outputs are dimension-checked
:class:`~anvilate.units.Quantity` values.

Sources: IEEE Std 141 (Red Book) and NFPA 70 (NEC) for the feeder, ampacity and
voltage-drop conventions; standard three-phase and transformer relations as given in
any power-systems text.
"""

from __future__ import annotations

from math import acos, log, pi, sqrt, tan

from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_count, require_finite
from ..units.rotation import count_rate_per_second, revolutions_per_minute

_SYSTEM_SOURCE = "the one-line diagram's system voltage, frequency, and load schedule"
_NAMEPLATE_SOURCE = "the motor or transformer nameplate and factory test report"
_CABLE_SOURCE = "the cable schedule and the conductor manufacturer's datasheet"
_CODE_SOURCE = "the NEC article or table that sets the sizing factor"
_GROUND_SOURCE = "the site soil resistivity test record and the grounding plan drawing"


class _ElectricalInputError(RefusalError, ValueError):
    """An electrical power-distribution input that cannot be used without correction."""


def _electrical_refusal(message: str, *, subject: str, source: str) -> _ElectricalInputError:
    return _ElectricalInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _electrical_input_source(name: str) -> str:
    if name in {
        "apparent_power",
        "code_kva_per_hp",
        "copper_loss",
        "core_loss",
        "efficiency",
        "full_load_current",
        "full_load_voltage",
        "impedance_percent",
        "no_load_voltage",
        "output_power",
        "poles",
        "rated_copper_loss",
        "rated_power",
        "rotor_speed",
        "slip",
        "synchronous_speed",
        "turns_ratio",
    }:
        return _NAMEPLATE_SOURCE
    if name in {
        "cross_section_area",
        "length",
        "reactance",
        "relative_permeability",
        "resistance",
        "resistivity",
    }:
        return _CABLE_SOURCE
    if name == "sizing_factor":
        return _CODE_SOURCE
    if name in {
        "arrangement_efficiency",
        "rod_count",
        "rod_length",
        "rod_radius",
        "single_rod_resistance",
        "soil_resistivity",
    }:
        return _GROUND_SOURCE
    return _SYSTEM_SOURCE


__all__ = [
    "apparent_power_three_phase",
    "conductor_resistance",
    "ground_rod_resistance",
    "line_current_for_power",
    "motor_full_load_current",
    "motor_branch_circuit_ampacity",
    "motor_synchronous_speed",
    "motor_slip",
    "motor_slip_frequency",
    "motor_locked_rotor_current",
    "capacitance_for_reactive_power",
    "parallel_ground_electrodes_resistance",
    "power_factor_correction_kvar",
    "skin_depth",
    "three_phase_power",
    "transformer_available_fault_current",
    "transformer_full_load_current",
    "transformer_secondary_voltage",
    "transformer_secondary_current",
    "transformer_reflected_impedance",
    "transformer_efficiency",
    "transformer_maximum_efficiency_load_fraction",
    "transformer_voltage_regulation",
    "voltage_drop_single_phase",
    "voltage_drop_three_phase",
]

_SQRT3 = sqrt(3.0)
_VACUUM_PERMEABILITY = 4.0e-7 * pi  # H/m (μ₀)


def three_phase_power(
    *,
    line_voltage: Quantity,
    line_current: Quantity,
    power_factor: float,
) -> Quantity:
    """The real power of a balanced three-phase load, P = √3·V_LL·I·cosφ.

    The active power a three-phase load actually consumes: P = √3·V_LL·I·cosφ, from the
    ``line_voltage`` V_LL (line-to-line), the ``line_current`` I, and the ``power_factor`` cosφ
    (0 to 1 — the fraction of the apparent power that does real work). Returns the real power in kW.
    """
    require_finite(power_factor, name="power_factor")
    _check(line_voltage, "[electric_potential]", "line_voltage")
    _check(line_current, "[current]", "line_current")
    v = line_voltage.to("V").magnitude
    i = line_current.to("A").magnitude
    for subject, magnitude in (("line_voltage", v), ("line_current", i)):
        if magnitude <= 0:
            raise _electrical_refusal(
                "line_voltage and line_current must be positive",
                subject=subject,
                source=_SYSTEM_SOURCE,
            )
    if not 0.0 < power_factor <= 1.0:
        raise _electrical_refusal(
            f"power_factor must be in (0, 1]; got {power_factor}",
            subject="power_factor",
            source=_SYSTEM_SOURCE,
        )
    return Quantity(magnitude=_SQRT3 * v * i * power_factor / 1000.0, unit="kW")


def line_current_for_power(
    *,
    real_power: Quantity,
    line_voltage: Quantity,
    power_factor: float,
) -> Quantity:
    """The line current a three-phase load draws, I = P/(√3·V_LL·cosφ) (the sizing inverse).

    The inverse of :func:`three_phase_power`: the current a load of ``real_power`` P pulls at a
    ``line_voltage`` V_LL and ``power_factor`` cosφ, I = P/(√3·V_LL·cosφ). This is the current a
    conductor and its breaker must be sized to carry. A poor power factor raises the current for the
    same real power, which is why plants correct it. Returns the current in amperes.
    """
    require_finite(power_factor, name="power_factor")
    _check(real_power, "[power]", "real_power")
    _check(line_voltage, "[electric_potential]", "line_voltage")
    p = real_power.to("W").magnitude
    v = line_voltage.to("V").magnitude
    for subject, magnitude in (("real_power", p), ("line_voltage", v)):
        if magnitude <= 0:
            raise _electrical_refusal(
                "real_power and line_voltage must be positive",
                subject=subject,
                source=_SYSTEM_SOURCE,
            )
    if not 0.0 < power_factor <= 1.0:
        raise _electrical_refusal(
            f"power_factor must be in (0, 1]; got {power_factor}",
            subject="power_factor",
            source=_SYSTEM_SOURCE,
        )
    return Quantity(magnitude=p / (_SQRT3 * v * power_factor), unit="A")


def motor_full_load_current(
    *,
    output_power: Quantity,
    line_voltage: Quantity,
    power_factor: float,
    efficiency: float,
) -> Quantity:
    """The full-load current of a three-phase motor, I = P_out/(√3·V·cosφ·η).

    A motor is rated by its *mechanical output*, but the line has to supply the larger electrical
    *input* — the output over the efficiency — so its full-load current is
    I = ``output_power``/(√3·``line_voltage``·``power_factor``·``efficiency``). This is why a motor
    draws more current than :func:`line_current_for_power` would give for the same nameplate kW:
    that function takes the electrical power directly, whereas a motor's kW is shaft power and the
    losses add to the draw. ``power_factor`` cosφ and ``efficiency`` η are the motor's nameplate
    values (both in (0, 1]). Size the branch circuit off this with
    :func:`motor_branch_circuit_ampacity`. Returns the full-load current in amperes.
    """
    require_finite(power_factor, name="power_factor")
    require_finite(efficiency, name="efficiency")
    _check(output_power, "[power]", "output_power")
    _check(line_voltage, "[electric_potential]", "line_voltage")
    p = output_power.to("W").magnitude
    v = line_voltage.to("V").magnitude
    for subject, magnitude in (("output_power", p), ("line_voltage", v)):
        if magnitude <= 0:
            raise _electrical_refusal(
                "output_power and line_voltage must be positive",
                subject=subject,
                source=_electrical_input_source(subject),
            )
    if not 0.0 < power_factor <= 1.0:
        raise _electrical_refusal(
            f"power_factor must be in (0, 1]; got {power_factor}",
            subject="power_factor",
            source=_SYSTEM_SOURCE,
        )
    if not 0.0 < efficiency <= 1.0:
        raise _electrical_refusal(
            f"efficiency must be in (0, 1]; got {efficiency}",
            subject="efficiency",
            source=_NAMEPLATE_SOURCE,
        )
    return Quantity(magnitude=p / (_SQRT3 * v * power_factor * efficiency), unit="A")


def motor_synchronous_speed(*, line_frequency: Quantity, poles: int) -> Quantity:
    """The synchronous speed of an AC motor, Ns = 120·f/p.

    The speed at which the stator's rotating magnetic field turns, set entirely by the supply
    ``line_frequency`` f and the number of ``poles`` p: Ns = 120·f/p (in rpm, with f in Hz). An
    induction motor runs a little below this and a synchronous motor exactly at it. The pole count
    is even (2, 4, 6, …), so a 60 Hz motor turns at 3600, 1800, 1200, … rpm. Returns the synchronous
    speed in rpm.
    """
    _check(line_frequency, "1/[time]", "line_frequency")
    f = count_rate_per_second(line_frequency, name="line_frequency")
    if f <= 0:
        raise _electrical_refusal(
            "line_frequency must be positive", subject="line_frequency", source=_SYSTEM_SOURCE
        )
    if poles <= 0 or poles % 2 != 0:
        raise _electrical_refusal(
            f"poles must be a positive even integer; got {poles}",
            subject="poles",
            source=_NAMEPLATE_SOURCE,
        )
    return Quantity(magnitude=120.0 * f / poles, unit="rpm")


def motor_slip(*, synchronous_speed: Quantity, rotor_speed: Quantity) -> float:
    """The slip of an induction motor, s = (Ns − N)/Ns.

    An induction motor's rotor must turn slightly slower than the field to induce the current that
    makes its torque, and the fractional lag is the slip: s = (``synchronous_speed`` −
    ``rotor_speed``)/``synchronous_speed``. It is near zero at no load and rises to a few percent at
    full load (the rotor frequency is s·f). A slip of 1 is a locked (stalled) rotor. Returns the
    dimensionless slip.
    """
    _check(synchronous_speed, "1/[time]", "synchronous_speed")
    _check(rotor_speed, "1/[time]", "rotor_speed")
    ns = revolutions_per_minute(synchronous_speed, name="synchronous_speed")
    n = revolutions_per_minute(rotor_speed, name="rotor_speed")
    if ns <= 0:
        raise _electrical_refusal(
            "synchronous_speed must be positive",
            subject="synchronous_speed",
            source=_NAMEPLATE_SOURCE,
        )
    if n < 0:
        raise _electrical_refusal(
            "rotor_speed must be non-negative", subject="rotor_speed", source=_NAMEPLATE_SOURCE
        )
    if n > ns:
        raise _electrical_refusal(
            "rotor_speed cannot exceed synchronous_speed for a motor",
            subject="synchronous_speed and rotor_speed",
            source=_NAMEPLATE_SOURCE,
        )
    return (ns - n) / ns


def motor_slip_frequency(*, slip: float, line_frequency: Quantity) -> Quantity:
    """The rotor (slip) frequency of an induction motor, f_r = s·f.

    The frequency of the currents induced in the rotor bars: the ``slip`` s (from
    :func:`motor_slip`) times the supply ``line_frequency`` f, f_r = s·f. Near synchronous speed the
    rotor sees an almost DC field (a few Hz at full load), so rotor iron loss is small; at a locked
    rotor (s = 1) it sees
    the full line frequency. It is the quantity a slip-frequency-controlled or field-oriented drive
    commands to set torque. The slip is a fraction in [0, 1]. Returns the rotor frequency in Hz.
    """
    require_finite(slip, name="slip")
    _check(line_frequency, "1/[time]", "line_frequency")
    if not 0.0 <= slip <= 1.0:
        raise _electrical_refusal(
            f"slip must be in [0, 1]; got {slip}", subject="slip", source=_NAMEPLATE_SOURCE
        )
    f = count_rate_per_second(line_frequency, name="line_frequency")
    if f <= 0:
        raise _electrical_refusal(
            "line_frequency must be positive", subject="line_frequency", source=_SYSTEM_SOURCE
        )
    return Quantity(magnitude=slip * f, unit="Hz")


def motor_locked_rotor_current(
    *,
    rated_power: Quantity,
    line_voltage: Quantity,
    code_kva_per_hp: float,
) -> Quantity:
    """The locked-rotor (starting) current of a motor, I_LR = kVA/hp·hp·1000/(√3·V) (NEC 430.7).

    At the instant a motor starts, its rotor is still and it behaves like a short-circuited
    transformer, drawing a large inrush — typically five to eight times the running current. The
    NEC reads that current off the motor's NEMA code letter, which gives the locked-rotor apparent
    power per horsepower: I_LR = ``code_kva_per_hp``·P·1000/(√3·``line_voltage``), with the
    ``rated_power`` P taken in horsepower. ``code_kva_per_hp`` is the table value for the code
    letter (about 3.15 for a low-inrush 'B' motor up to ~10 for a high-inrush 'V'). This current
    sizes the starting protection and drives the voltage dip the rest of the plant sees at start.
    Returns the locked-rotor current in amperes.
    """
    require_finite(code_kva_per_hp, name="code_kva_per_hp")
    _check(rated_power, "[power]", "rated_power")
    _check(line_voltage, "[electric_potential]", "line_voltage")
    hp = rated_power.to("hp").magnitude
    v = line_voltage.to("V").magnitude
    for subject, magnitude in (("rated_power", hp), ("line_voltage", v)):
        if magnitude <= 0:
            raise _electrical_refusal(
                "rated_power and line_voltage must be positive",
                subject=subject,
                source=_electrical_input_source(subject),
            )
    if code_kva_per_hp <= 0:
        raise _electrical_refusal(
            "code_kva_per_hp must be positive", subject="code_kva_per_hp", source=_NAMEPLATE_SOURCE
        )
    return Quantity(magnitude=code_kva_per_hp * hp * 1000.0 / (_SQRT3 * v), unit="A")


def motor_branch_circuit_ampacity(
    *,
    full_load_current: Quantity,
    sizing_factor: float = 1.25,
) -> Quantity:
    """The minimum branch-circuit ampacity for a motor, 1.25·I_FLC (NEC 430.22).

    A motor runs continuously and rides through starting surges, so the NEC sizes its branch-circuit
    conductors for 125% of the full-load current, not 100%: the ``full_load_current`` I_FLC (from
    :func:`motor_full_load_current`) times the ``sizing_factor`` (1.25 for a continuous-duty motor).
    Pick a conductor whose ampacity is at least this. Returns the required ampacity in amperes.
    """
    require_finite(sizing_factor, name="sizing_factor")
    _check(full_load_current, "[current]", "full_load_current")
    i = full_load_current.to("A").magnitude
    if i <= 0:
        raise _electrical_refusal(
            "full_load_current must be positive",
            subject="full_load_current",
            source=_NAMEPLATE_SOURCE,
        )
    if sizing_factor < 1.0:
        raise _electrical_refusal(
            "sizing_factor must be at least 1.0", subject="sizing_factor", source=_CODE_SOURCE
        )
    return Quantity(magnitude=i * sizing_factor, unit="A")


def conductor_resistance(
    *,
    resistivity: Quantity,
    length: Quantity,
    cross_section_area: Quantity,
) -> Quantity:
    """The DC resistance of a conductor, R = ρ·L/A.

    A wire's resistance grows with its length and shrinks with its cross-section: R = ρ·L/A, from
    the material ``resistivity`` ρ (~1.68e-8 Ω·m for copper, ~2.82e-8 for aluminum), the run
    ``length`` L (one-way), and the conductor ``cross_section_area`` A. Feed it to
    :func:`voltage_drop_three_phase`. Returns the resistance in ohms.
    """
    _check(resistivity, "[resistance]*[length]", "resistivity")
    _check(length, "[length]", "length")
    _check(cross_section_area, "[area]", "cross_section_area")
    rho = resistivity.to("ohm*m").magnitude
    lo = length.to("m").magnitude
    a = cross_section_area.to("m**2").magnitude
    for subject, magnitude in (("resistivity", rho), ("length", lo), ("cross_section_area", a)):
        if magnitude <= 0:
            raise _electrical_refusal(
                "resistivity, length, and cross_section_area must be positive",
                subject=subject,
                source=_CABLE_SOURCE,
            )
    return Quantity(magnitude=rho * lo / a, unit="ohm")


def voltage_drop_three_phase(
    *,
    line_current: Quantity,
    resistance: Quantity,
    power_factor: float,
    reactance: Quantity | None = None,
) -> Quantity:
    """The voltage drop along a three-phase feeder, ΔV = √3·I·(R·cosφ + X·sinφ).

    The voltage a feeder loses carrying its current: ΔV = √3·I·(R·cosφ + X·sinφ), from the
    ``line_current`` I, the one-way conductor ``resistance`` R (from :func:`conductor_resistance`),
    the ``power_factor`` cosφ, and any conductor ``reactance`` X (often negligible on small or DC
    runs, significant on long AC feeders). Kept under ~3% of the nominal voltage, it ensures a motor
    at the far end still starts and runs. Returns the line-to-line voltage drop in volts.
    """
    require_finite(power_factor, name="power_factor")
    _check(line_current, "[current]", "line_current")
    _check(resistance, "[resistance]", "resistance")
    i = line_current.to("A").magnitude
    r = resistance.to("ohm").magnitude
    for subject, magnitude in (("line_current", i), ("resistance", r)):
        if magnitude <= 0:
            raise _electrical_refusal(
                "line_current and resistance must be positive",
                subject=subject,
                source=_electrical_input_source(subject),
            )
    if not 0.0 < power_factor <= 1.0:
        raise _electrical_refusal(
            f"power_factor must be in (0, 1]; got {power_factor}",
            subject="power_factor",
            source=_SYSTEM_SOURCE,
        )
    x = 0.0
    if reactance is not None:
        _check(reactance, "[resistance]", "reactance")
        x = reactance.to("ohm").magnitude
        if x < 0:
            raise _electrical_refusal(
                "reactance must be non-negative", subject="reactance", source=_CABLE_SOURCE
            )
    cos_phi = power_factor
    sin_phi = sqrt(max(0.0, 1.0 - power_factor**2))
    return Quantity(magnitude=_SQRT3 * i * (r * cos_phi + x * sin_phi), unit="V")


def voltage_drop_single_phase(
    *,
    load_current: Quantity,
    resistance: Quantity,
    power_factor: float = 1.0,
    reactance: Quantity | None = None,
) -> Quantity:
    """The voltage drop along a single-phase or DC two-wire run, ΔV = 2·I·(R·cosφ + X·sinφ).

    The sibling of :func:`voltage_drop_three_phase` for a two-wire circuit — a single-phase branch,
    a split-phase load, or a DC feeder. Here the current flows out and returns over the *same* run
    length, so the drop is twice the one-way conductor loss, ΔV = 2·I·(R·cosφ + X·sinφ), not the
    √3 of a balanced three-phase line. ``load_current`` I, the one-way conductor ``resistance`` R
    (from :func:`conductor_resistance`), the ``power_factor`` cosφ (1 for DC or a resistive load),
    and any conductor ``reactance`` X. Kept under ~3% of nominal, it keeps the load's terminal
    voltage in tolerance. Returns the voltage drop in volts.
    """
    require_finite(power_factor, name="power_factor")
    _check(load_current, "[current]", "load_current")
    _check(resistance, "[resistance]", "resistance")
    i = load_current.to("A").magnitude
    r = resistance.to("ohm").magnitude
    for subject, magnitude in (("load_current", i), ("resistance", r)):
        if magnitude <= 0:
            raise _electrical_refusal(
                "load_current and resistance must be positive",
                subject=subject,
                source=_electrical_input_source(subject),
            )
    if not 0.0 < power_factor <= 1.0:
        raise _electrical_refusal(
            f"power_factor must be in (0, 1]; got {power_factor}",
            subject="power_factor",
            source=_SYSTEM_SOURCE,
        )
    x = 0.0
    if reactance is not None:
        _check(reactance, "[resistance]", "reactance")
        x = reactance.to("ohm").magnitude
        if x < 0:
            raise _electrical_refusal(
                "reactance must be non-negative", subject="reactance", source=_CABLE_SOURCE
            )
    cos_phi = power_factor
    sin_phi = sqrt(max(0.0, 1.0 - power_factor**2))
    return Quantity(magnitude=2.0 * i * (r * cos_phi + x * sin_phi), unit="V")


def apparent_power_three_phase(*, line_voltage: Quantity, line_current: Quantity) -> Quantity:
    """The apparent power of a three-phase load, S = √3·V_LL·I.

    The total volt-amperes a load presents, independent of power factor: S = √3·V_LL·I from the
    ``line_voltage`` V_LL and ``line_current`` I. Transformers and generators are rated in kVA
    because they must carry this full current whether or not it does real work — so apparent power,
    not real power, sizes the supply. It relates to the real power by S = P/cosφ. Returns the
    apparent power in kVA.
    """
    _check(line_voltage, "[electric_potential]", "line_voltage")
    _check(line_current, "[current]", "line_current")
    v = line_voltage.to("V").magnitude
    i = line_current.to("A").magnitude
    for subject, magnitude in (("line_voltage", v), ("line_current", i)):
        if magnitude <= 0:
            raise _electrical_refusal(
                "line_voltage and line_current must be positive",
                subject=subject,
                source=_SYSTEM_SOURCE,
            )
    return Quantity(magnitude=_SQRT3 * v * i / 1000.0, unit="kVA")


def power_factor_correction_kvar(
    *,
    real_power: Quantity,
    initial_power_factor: float,
    target_power_factor: float,
) -> Quantity:
    """The capacitor reactive power to raise a load's power factor, Q_c = P·(tanφ₁ − tanφ₂).

    A poor power factor makes a load draw more current (and pay demand penalties) than its real
    power warrants; a capacitor bank supplies the reactive power locally to fix it. The rating
    needed to raise the factor from ``initial_power_factor`` cosφ₁ to ``target_power_factor`` cosφ₂
    is Q_c = P·(tanφ₁ − tanφ₂), from the load's ``real_power`` P. The target must be higher than the
    initial (you correct *up* toward unity). Returns the reactive capacitor rating — numerically in
    kVAR — as a kVA-dimensioned quantity (reactive power shares the volt-ampere dimension).
    """
    require_finite(initial_power_factor, name="initial_power_factor")
    require_finite(target_power_factor, name="target_power_factor")
    _check(real_power, "[power]", "real_power")
    p = real_power.to("kW").magnitude
    if p <= 0:
        raise _electrical_refusal(
            "real_power must be positive", subject="real_power", source=_SYSTEM_SOURCE
        )
    if not 0.0 < initial_power_factor <= 1.0:
        raise _electrical_refusal(
            f"initial_power_factor must be in (0, 1]; got {initial_power_factor}",
            subject="initial_power_factor",
            source=_SYSTEM_SOURCE,
        )
    if not 0.0 < target_power_factor <= 1.0:
        raise _electrical_refusal(
            f"target_power_factor must be in (0, 1]; got {target_power_factor}",
            subject="target_power_factor",
            source=_SYSTEM_SOURCE,
        )
    if target_power_factor <= initial_power_factor:
        raise _electrical_refusal(
            "target_power_factor must exceed initial_power_factor (correcting upward)",
            subject="initial_power_factor and target_power_factor",
            source=_SYSTEM_SOURCE,
        )
    q_c = p * (tan(acos(initial_power_factor)) - tan(acos(target_power_factor)))
    return Quantity(magnitude=q_c, unit="kVA")


def capacitance_for_reactive_power(
    *,
    reactive_power: Quantity,
    voltage: Quantity,
    frequency: Quantity,
) -> Quantity:
    """The capacitance that supplies a given reactive power, C = Q_c/(2π·f·V²).

    Sizes the actual capacitor behind a reactive-power rating: a capacitor across a voltage draws
    Q_c = V²/X_c = V²·(2π·f·C), so C = Q_c/(2π·f·V²), from the ``reactive_power`` Q_c, the
    ``voltage`` V across it, and the supply ``frequency`` f. It is the physical follow-on to
    :func:`power_factor_correction_kvar`, which gives the Q_c a correction bank must deliver but not
    the microfarads to order — here they are, for a single-phase capacitor (or one leg of a bank, at
    that leg's voltage). Returns the capacitance in farads.
    """
    _check(reactive_power, "[power]", "reactive_power")
    _check(voltage, "[electric_potential]", "voltage")
    _check(frequency, "1/[time]", "frequency")
    q_c = reactive_power.to("VA").magnitude
    v = voltage.to("V").magnitude
    f = count_rate_per_second(frequency, name="frequency")
    if q_c <= 0:
        raise _electrical_refusal(
            "reactive_power must be positive", subject="reactive_power", source=_SYSTEM_SOURCE
        )
    if v <= 0:
        raise _electrical_refusal(
            "voltage must be positive", subject="voltage", source=_SYSTEM_SOURCE
        )
    if f <= 0:
        raise _electrical_refusal(
            "frequency must be positive", subject="frequency", source=_SYSTEM_SOURCE
        )
    return Quantity(magnitude=q_c / (2.0 * pi * f * v**2), unit="F")


def transformer_full_load_current(*, apparent_power: Quantity, line_voltage: Quantity) -> Quantity:
    """The rated secondary current of a three-phase transformer, I_FLA = S/(√3·V_LL).

    A transformer's full-load current is set by its apparent-power rating, not the load's power
    factor: I_FLA = S/(√3·V_LL), from the ``apparent_power`` S (its kVA nameplate) and the secondary
    ``line_voltage`` V_LL. It is the base the overcurrent protection is sized around and the number
    the available fault current scales from. Returns the full-load current in amperes.
    """
    _check(apparent_power, "[power]", "apparent_power")
    _check(line_voltage, "[electric_potential]", "line_voltage")
    s = apparent_power.to("VA").magnitude
    v = line_voltage.to("V").magnitude
    for subject, magnitude in (("apparent_power", s), ("line_voltage", v)):
        if magnitude <= 0:
            raise _electrical_refusal(
                "apparent_power and line_voltage must be positive",
                subject=subject,
                source=_electrical_input_source(subject),
            )
    return Quantity(magnitude=s / (_SQRT3 * v), unit="A")


def transformer_available_fault_current(
    *, full_load_current: Quantity, impedance_percent: float
) -> Quantity:
    """The bolted fault current at a transformer secondary, I_sc = I_FLA·(100/%Z).

    Assuming an infinite (stiff) primary source, the worst-case bolted three-phase fault current a
    transformer can deliver is set by its own impedance: I_sc = I_FLA·(100/%Z), from the
    ``full_load_current`` I_FLA and the nameplate ``impedance_percent`` %Z. This is the available
    fault current downstream equipment must be rated to interrupt — the AIC/withstand number — so a
    lower-impedance transformer (stiffer supply) drives it higher. Ignoring the source and cable
    impedance makes it conservative (an upper bound). Returns the available fault current in amps.
    """
    require_finite(impedance_percent, name="impedance_percent")
    _check(full_load_current, "[current]", "full_load_current")
    i_fla = full_load_current.to("A").magnitude
    if i_fla <= 0:
        raise _electrical_refusal(
            "full_load_current must be positive",
            subject="full_load_current",
            source=_NAMEPLATE_SOURCE,
        )
    if impedance_percent <= 0:
        raise _electrical_refusal(
            "impedance_percent must be positive",
            subject="impedance_percent",
            source=_NAMEPLATE_SOURCE,
        )
    return Quantity(magnitude=i_fla * 100.0 / impedance_percent, unit="A")


def transformer_secondary_voltage(*, primary_voltage: Quantity, turns_ratio: float) -> Quantity:
    """The ideal-transformer secondary voltage, V_s = V_p/n.

    An ideal transformer scales voltage by its ``turns_ratio`` n = N_p/N_s: the secondary sees
    V_s = V_p/n from the ``primary_voltage`` V_p. A step-down transformer (n > 1) lowers the
    voltage; n < 1 steps it up. This is the ratio behind every power adapter and distribution
    transformer, distinct from the kVA-based full-load sizing of
    :func:`transformer_full_load_current`. Returns the secondary voltage in V.
    """
    require_finite(turns_ratio, name="turns_ratio")
    _check(primary_voltage, "[electric_potential]", "primary_voltage")
    v_p = primary_voltage.to("V").magnitude
    if turns_ratio <= 0:
        raise _electrical_refusal(
            "turns_ratio must be positive", subject="turns_ratio", source=_NAMEPLATE_SOURCE
        )
    return Quantity(magnitude=v_p / turns_ratio, unit="V")


def transformer_secondary_current(*, primary_current: Quantity, turns_ratio: float) -> Quantity:
    """The ideal-transformer secondary current, I_s = I_p·n.

    Current transforms inversely to voltage in an ideal (loss-free) transformer, so the secondary
    carries I_s = I_p·n from the ``primary_current`` I_p and ``turns_ratio`` n = N_p/N_s. A
    step-down transformer (n > 1) that lowers voltage raises current in proportion, conserving V·I —
    the reason a low-voltage secondary needs heavier conductors. Returns the secondary current in A.
    """
    require_finite(turns_ratio, name="turns_ratio")
    _check(primary_current, "[current]", "primary_current")
    i_p = primary_current.to("A").magnitude
    if turns_ratio <= 0:
        raise _electrical_refusal(
            "turns_ratio must be positive", subject="turns_ratio", source=_NAMEPLATE_SOURCE
        )
    return Quantity(magnitude=i_p * turns_ratio, unit="A")


def transformer_reflected_impedance(
    *, secondary_impedance: Quantity, turns_ratio: float
) -> Quantity:
    """The impedance reflected to the primary, Z_p = n²·Z_s.

    A load impedance on the secondary appears from the primary side scaled by the square of the
    ``turns_ratio`` n = N_p/N_s: Z_p = n²·Z_s, from the ``secondary_impedance`` Z_s. This is how a
    transformer matches a load to a source (impedance matching), and why a step-down transformer
    makes a low load impedance look large to the source. Returns the reflected impedance in ohm.
    """
    require_finite(turns_ratio, name="turns_ratio")
    _check(secondary_impedance, "[electric_potential]/[current]", "secondary_impedance")
    z_s = secondary_impedance.to("ohm").magnitude
    if z_s <= 0:
        raise _electrical_refusal(
            "secondary_impedance must be positive",
            subject="secondary_impedance",
            source=_SYSTEM_SOURCE,
        )
    if turns_ratio <= 0:
        raise _electrical_refusal(
            "turns_ratio must be positive", subject="turns_ratio", source=_NAMEPLATE_SOURCE
        )
    return Quantity(magnitude=turns_ratio * turns_ratio * z_s, unit="ohm")


def transformer_efficiency(
    *,
    output_power: Quantity,
    copper_loss: Quantity,
    core_loss: Quantity,
) -> float:
    """A transformer's efficiency, η = P_out/(P_out + P_cu + P_fe).

    The fraction of throughput a transformer delivers after its two losses: η =
    ``output_power``/(``output_power`` + ``copper_loss`` + ``core_loss``). The ``copper_loss`` P_cu
    (I²R in the windings) grows with load, while the ``core_loss`` P_fe (hysteresis and eddy
    currents in the iron) is essentially constant once energized. Distribution transformers reach
    the high 90s%. Returns the efficiency as a fraction (multiply by 100 for percent).
    """
    _check(output_power, "[power]", "output_power")
    _check(copper_loss, "[power]", "copper_loss")
    _check(core_loss, "[power]", "core_loss")
    p_out = output_power.to("W").magnitude
    p_cu = copper_loss.to("W").magnitude
    p_fe = core_loss.to("W").magnitude
    if p_out <= 0:
        raise _electrical_refusal(
            "output_power must be positive", subject="output_power", source=_NAMEPLATE_SOURCE
        )
    for subject, magnitude in (("copper_loss", p_cu), ("core_loss", p_fe)):
        if magnitude < 0:
            raise _electrical_refusal(
                "copper_loss and core_loss must be non-negative",
                subject=subject,
                source=_NAMEPLATE_SOURCE,
            )
    return p_out / (p_out + p_cu + p_fe)


def transformer_maximum_efficiency_load_fraction(
    *,
    core_loss: Quantity,
    rated_copper_loss: Quantity,
) -> float:
    """The load at which a transformer is most efficient, x = √(P_fe/P_cu,rated).

    Efficiency peaks where the load-dependent copper loss equals the fixed core loss. Because the
    copper loss scales with the square of load, that happens at the fraction of rated load
    x = √(``core_loss``/``rated_copper_loss``), from the constant ``core_loss`` P_fe and the
    ``rated_copper_loss`` P_cu at full load. Transformers are deliberately designed so this falls
    near the typical operating load (often ~0.5–0.7 of rated). Returns the load fraction (0–1 for a
    transformer whose core loss is below its rated copper loss).
    """
    _check(core_loss, "[power]", "core_loss")
    _check(rated_copper_loss, "[power]", "rated_copper_loss")
    p_fe = core_loss.to("W").magnitude
    p_cu = rated_copper_loss.to("W").magnitude
    if p_fe < 0:
        raise _electrical_refusal(
            "core_loss must be non-negative", subject="core_loss", source=_NAMEPLATE_SOURCE
        )
    if p_cu <= 0:
        raise _electrical_refusal(
            "rated_copper_loss must be positive",
            subject="rated_copper_loss",
            source=_NAMEPLATE_SOURCE,
        )
    # sqrt(P_fe/P_cu) is a load FRACTION, and the docstring's own return range says 0-1
    # "for a transformer whose core loss is below its rated copper loss". Above it the
    # answer is a load past nameplate — 1.41 for a 2:1 loss ratio — handed back as "the
    # load at which this transformer is most efficient".
    if p_fe > p_cu:
        raise _electrical_refusal(
            f"core_loss ({p_fe:.4g} W) exceeds rated_copper_loss ({p_cu:.4g} W), so the "
            f"maximum-efficiency load fraction comes out at {(p_fe / p_cu) ** 0.5:.4g} — past "
            f"nameplate, which is not a load fraction. Such a transformer is most efficient "
            f"at full load; check whether the two losses are the right way round",
            subject="core_loss and rated_copper_loss",
            source=_NAMEPLATE_SOURCE,
        )
    return (p_fe / p_cu) ** 0.5


def transformer_voltage_regulation(
    *,
    no_load_voltage: Quantity,
    full_load_voltage: Quantity,
) -> float:
    """A transformer's voltage regulation, VR = (V_nl − V_fl)/V_fl.

    How much the secondary voltage sags from no load to full load, as a fraction of the full-load
    value: VR = (``no_load_voltage`` − ``full_load_voltage``)/``full_load_voltage``. It measures the
    drop across the winding impedance under load; a stiff (well-regulated) transformer keeps it to a
    few percent. The full-load voltage must be positive and normally below the no-load value.
    Returns the regulation as a fraction (multiply by 100 for percent).
    """
    _check(no_load_voltage, "[electric_potential]", "no_load_voltage")
    _check(full_load_voltage, "[electric_potential]", "full_load_voltage")
    v_nl = no_load_voltage.to("V").magnitude
    v_fl = full_load_voltage.to("V").magnitude
    for subject, magnitude in (("no_load_voltage", v_nl), ("full_load_voltage", v_fl)):
        if magnitude <= 0:
            raise _electrical_refusal(
                "no_load_voltage and full_load_voltage must be positive",
                subject=subject,
                source=_NAMEPLATE_SOURCE,
            )
    return (v_nl - v_fl) / v_fl


def ground_rod_resistance(
    *,
    soil_resistivity: Quantity,
    rod_length: Quantity,
    rod_radius: Quantity,
) -> Quantity:
    """The earthing resistance of a driven ground rod, R = ρ/(2πL)·(ln(4L/a) − 1) (Dwight/IEEE 142).

    A single vertical rod's resistance to remote earth is set mostly by the soil, not the metal:
    R = ρ/(2πL)·(ln(4L/a) − 1), from the ``soil_resistivity`` ρ (Ω·m, the dominant and highly
    variable term — ~100 for moist loam, thousands for dry sand or rock), the ``rod_length`` L, and
    the ``rod_radius`` a. Driving a rod deeper helps roughly linearly; making it fatter barely helps
    (it is inside a logarithm), which is why grounding is improved by more or longer rods, not
    fatter ones. Returns the resistance in ohms.
    """
    _check(soil_resistivity, "[resistance]*[length]", "soil_resistivity")
    _check(rod_length, "[length]", "rod_length")
    _check(rod_radius, "[length]", "rod_radius")
    rho = soil_resistivity.to("ohm*m").magnitude
    length = rod_length.to("m").magnitude
    a = rod_radius.to("m").magnitude
    for subject, magnitude in (
        ("soil_resistivity", rho),
        ("rod_length", length),
        ("rod_radius", a),
    ):
        if magnitude <= 0:
            raise _electrical_refusal(
                "soil_resistivity, rod_length, and rod_radius must be positive",
                subject=subject,
                source=_electrical_input_source(subject),
            )
    if length <= a:
        raise _electrical_refusal(
            "rod_length must exceed rod_radius",
            subject="rod_length and rod_radius",
            source=_GROUND_SOURCE,
        )
    return Quantity(magnitude=rho / (2.0 * pi * length) * (log(4.0 * length / a) - 1.0), unit="ohm")


def parallel_ground_electrodes_resistance(
    *,
    single_rod_resistance: Quantity,
    rod_count: int,
    arrangement_efficiency: float,
) -> Quantity:
    """The resistance of several ground rods in parallel, R_N = R₁/(N·F).

    Rods driven near each other do not combine as cleanly as ideal parallel resistors, because their
    earth shells overlap and compete for the same soil: R_N = R₁/(N·F), from the
    ``single_rod_resistance`` R₁ (from :func:`ground_rod_resistance`), the ``rod_count`` N, and an
    ``arrangement_efficiency`` F in (0, 1] — the combining factor from IEEE 142 for the spacing and
    geometry (F → 1 only when the rods are spaced several rod-lengths apart). The result is always
    above the ideal R₁/N, which is why grounding grids gain less than proportionally from added
    rods. Returns the combined resistance in ohms.
    """
    rod_count = require_count(rod_count, name="rod_count")
    require_finite(arrangement_efficiency, name="arrangement_efficiency")
    _check(single_rod_resistance, "[resistance]", "single_rod_resistance")
    if rod_count <= 0:
        raise _electrical_refusal(
            "rod_count must be positive", subject="rod_count", source=_GROUND_SOURCE
        )
    if not 0.0 < arrangement_efficiency <= 1.0:
        raise _electrical_refusal(
            f"arrangement_efficiency must be in (0, 1]; got {arrangement_efficiency}",
            subject="arrangement_efficiency",
            source=_GROUND_SOURCE,
        )
    r1 = single_rod_resistance.to("ohm").magnitude
    if r1 <= 0:
        raise _electrical_refusal(
            "single_rod_resistance must be positive",
            subject="single_rod_resistance",
            source=_GROUND_SOURCE,
        )
    return Quantity(magnitude=r1 / (rod_count * arrangement_efficiency), unit="ohm")


def skin_depth(
    *,
    resistivity: Quantity,
    frequency: Quantity,
    relative_permeability: float = 1.0,
) -> Quantity:
    """The AC skin depth of a conductor, δ = √(ρ/(π·f·μ)).

    Alternating current does not use a conductor's full section — it crowds toward the surface, and
    the depth at which the current density has fallen to 1/e is δ = √(ρ/(π·f·μ)), from the material
    ``resistivity`` ρ, the ``frequency`` f, and the permeability μ = ``relative_permeability``·μ₀
    (μ_r = 1 for copper and aluminum, hundreds for steel). It shrinks with the square root of
    frequency: copper is ~8.5 mm deep at 60 Hz but only ~65 µm at 1 MHz, which is why high-frequency
    conductors are stranded (litz wire) or hollow, and why induction heating cooks only the surface.
    Returns the skin depth as a length.
    """
    require_finite(relative_permeability, name="relative_permeability")
    _check(resistivity, "[resistance]*[length]", "resistivity")
    _check(frequency, "1/[time]", "frequency")
    rho = resistivity.to("ohm*m").magnitude
    f = count_rate_per_second(frequency, name="frequency")
    if rho <= 0:
        raise _electrical_refusal(
            "resistivity must be positive", subject="resistivity", source=_CABLE_SOURCE
        )
    if f <= 0:
        raise _electrical_refusal(
            "frequency must be positive", subject="frequency", source=_SYSTEM_SOURCE
        )
    if relative_permeability <= 0:
        raise _electrical_refusal(
            "relative_permeability must be positive",
            subject="relative_permeability",
            source=_CABLE_SOURCE,
        )
    mu = relative_permeability * _VACUUM_PERMEABILITY
    return Quantity(magnitude=sqrt(rho / (pi * f * mu)), unit="m")


def _check(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _electrical_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_electrical_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _electrical_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_electrical_input_source(name),
        )
    # The dimension is the easy half. Every comparison with NaN is False, so a NaN walks
    # past whatever `<= 0` guard follows; an infinity passes it too and then divides to
    # zero or overflows an `int()`. The `_require` helper in forty-eight sibling modules
    # has called this since it was written and this one, in a hundred and sixty-four, did
    # not — the same helper in two generations.
    require_finite(value, name=name)
