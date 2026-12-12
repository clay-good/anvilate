"""T1 analytical resistance temperature-sensor characteristics (closed-form).

A resistance thermometer turns temperature into a resistance a bridge or divider can read. Two kinds
dominate: the platinum RTD, whose resistance rises almost linearly with temperature, and the NTC
thermistor, whose resistance falls steeply and exponentially. This module gives their forward and
inverse characteristics — the resistance-side companion to the strain gauge of
:mod:`anvilate.analysis.strain_gauge` and the thermocouple Seebeck voltage of
:mod:`anvilate.analysis.thermoelectric`.

A platinum RTD (Pt100 reads 100 Ω at 0 °C) follows R = R₀·[1 + α·(T − T₀)] over its working range,
with the temperature coefficient α ≈ 0.00385 /K for industrial platinum — nearly linear, which is
why RTDs are the accurate, stable choice. Inverting it reads temperature straight off the measured
resistance. An NTC thermistor is far more sensitive but exponential: R = R₀·exp[β·(1/T − 1/T₀)] by
the β-parameter model, the same 1/T law as an Arrhenius rate, so its resistance can swing by orders
of magnitude across a modest span. Temperatures must be absolute; the coefficient α is a plain float
(per kelvin) and β a temperature. Inputs and outputs are dimension-checked
:class:`~anvilate.units.Quantity` values.

Sources: IEC 60751 (the Callendar-Van Dusen platinum RTD relation)
and ASTM E230 for the thermocouple reference tables.
"""

from __future__ import annotations

from math import exp, log

from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_finite

_SENSOR_SOURCE = "the sensor datasheet (R0, alpha, beta, or Seebeck coefficient)"
_CALIBRATION_SOURCE = "the sensor's calibration certificate points"
_MEASUREMENT_SOURCE = "the measurement record (reading and junction temperatures)"


class _TemperatureSensorInputError(RefusalError, ValueError):
    """A temperature-sensor input that cannot be used without correction."""


def _temperature_sensor_refusal(
    message: str, *, subject: str, source: str
) -> _TemperatureSensorInputError:
    return _TemperatureSensorInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _temperature_sensor_input_source(name: str) -> str:
    if name in {"measured_temperature", "resistance", "temperature", "thermocouple_voltage"}:
        return _MEASUREMENT_SOURCE
    if name in {"first_resistance", "first_temperature", "second_resistance", "second_temperature"}:
        return _CALIBRATION_SOURCE
    return _SENSOR_SOURCE


__all__ = [
    "rtd_resistance",
    "rtd_temperature",
    "thermistor_beta_constant",
    "thermistor_resistance",
    "thermistor_temperature",
    "thermocouple_voltage",
    "thermocouple_temperature_from_voltage",
]


def rtd_resistance(
    *,
    reference_resistance: Quantity,
    temperature_coefficient: float,
    temperature: Quantity,
    reference_temperature: Quantity,
) -> Quantity:
    """An RTD's resistance, R = R₀·[1 + α·(T − T₀)].

    The (near-linear) resistance of a platinum RTD at ``temperature`` T, from its
    ``reference_resistance`` R₀ at ``reference_temperature`` T₀ (100 Ω at 0 °C for a Pt100) and the
    ``temperature_coefficient`` α (≈ 0.00385 /K for industrial platinum): R = R₀·[1 + α·(T − T₀)].
    The temperatures must be absolute (their difference is what matters). Returns the resistance in
    the units of ``reference_resistance``.
    """
    require_finite(temperature_coefficient, name="temperature_coefficient")
    _check(reference_resistance, "[resistance]", "reference_resistance")
    _absolute(temperature, "[temperature]", "temperature")
    _absolute(reference_temperature, "[temperature]", "reference_temperature")
    r0 = reference_resistance.to("ohm").magnitude
    t = temperature.to("K").magnitude
    t0 = reference_temperature.to("K").magnitude
    if r0 <= 0:
        raise _temperature_sensor_refusal(
            "reference_resistance must be positive",
            subject="reference_resistance",
            source=_SENSOR_SOURCE,
        )
    for subject, magnitude in (("temperature", t), ("reference_temperature", t0)):
        if magnitude <= 0:
            raise _temperature_sensor_refusal(
                "temperatures must be positive absolute (kelvin) values",
                subject=subject,
                source=_temperature_sensor_input_source(subject),
            )
    r = r0 * (1.0 + temperature_coefficient * (t - t0))
    if r <= 0:
        raise _temperature_sensor_refusal(
            "computed resistance is non-positive (temperature below the sensor range)",
            subject="temperature_coefficient, temperature, and reference_temperature",
            source=_SENSOR_SOURCE,
        )
    return Quantity(magnitude=r, unit="ohm")


def rtd_temperature(
    *,
    resistance: Quantity,
    reference_resistance: Quantity,
    temperature_coefficient: float,
    reference_temperature: Quantity,
) -> Quantity:
    """The temperature an RTD reads, T = T₀ + (R/R₀ − 1)/α.

    The measurement inverse of :func:`rtd_resistance`: the temperature a platinum RTD reads, from
    measured ``resistance`` R, its ``reference_resistance`` R₀ at ``reference_temperature`` T₀, and
    the ``temperature_coefficient`` α: T = T₀ + (R/R₀ − 1)/α. This is what a data-acquisition system
    computes from the four-wire resistance reading. α must be non-zero and T₀ absolute. Returns the
    temperature in kelvin.
    """
    require_finite(temperature_coefficient, name="temperature_coefficient")
    _check(resistance, "[resistance]", "resistance")
    _check(reference_resistance, "[resistance]", "reference_resistance")
    _absolute(reference_temperature, "[temperature]", "reference_temperature")
    r = resistance.to("ohm").magnitude
    r0 = reference_resistance.to("ohm").magnitude
    t0 = reference_temperature.to("K").magnitude
    for subject, magnitude in (("resistance", r), ("reference_resistance", r0)):
        if magnitude <= 0:
            raise _temperature_sensor_refusal(
                "resistance and reference_resistance must be positive",
                subject=subject,
                source=_temperature_sensor_input_source(subject),
            )
    if t0 <= 0:
        raise _temperature_sensor_refusal(
            "reference_temperature must be positive absolute (kelvin)",
            subject="reference_temperature",
            source=_SENSOR_SOURCE,
        )
    if temperature_coefficient == 0:
        raise _temperature_sensor_refusal(
            "temperature_coefficient must be non-zero",
            subject="temperature_coefficient",
            source=_SENSOR_SOURCE,
        )
    t = t0 + (r / r0 - 1.0) / temperature_coefficient
    if t <= 0:
        raise _temperature_sensor_refusal(
            "computed temperature is non-positive (check the resistance and inputs)",
            subject=(
                "resistance, reference_resistance, temperature_coefficient, and "
                "reference_temperature"
            ),
            source=_SENSOR_SOURCE,
        )
    return Quantity(magnitude=t, unit="K")


def thermistor_resistance(
    *,
    reference_resistance: Quantity,
    beta_constant: Quantity,
    temperature: Quantity,
    reference_temperature: Quantity,
) -> Quantity:
    """An NTC thermistor's resistance, R = R₀·exp[β·(1/T − 1/T₀)].

    The exponentially falling resistance of an NTC thermistor at ``temperature`` T, by the
    β-parameter model: R = R₀·exp[β·(1/T − 1/T₀)], from the ``reference_resistance`` R₀ at
    ``reference_temperature`` T₀ (often 10 kΩ at 25 °C) and the material ``beta_constant`` β (a
    temperature, ≈ 3000–4000 K). Because it depends on 1/T (an Arrhenius law), the resistance is
    sensitive — it can drop by half over ~15 K — giving a thermistor fine resolution over a narrow
    band. Temperatures must be absolute. Returns the resistance in the units of
    ``reference_resistance``.
    """
    _check(reference_resistance, "[resistance]", "reference_resistance")
    _check(beta_constant, "[temperature]", "beta_constant")
    _absolute(temperature, "[temperature]", "temperature")
    _absolute(reference_temperature, "[temperature]", "reference_temperature")
    r0 = reference_resistance.to("ohm").magnitude
    beta = beta_constant.to("K").magnitude
    t = temperature.to("K").magnitude
    t0 = reference_temperature.to("K").magnitude
    if r0 <= 0:
        raise _temperature_sensor_refusal(
            "reference_resistance must be positive",
            subject="reference_resistance",
            source=_SENSOR_SOURCE,
        )
    if beta <= 0:
        raise _temperature_sensor_refusal(
            "beta_constant must be positive", subject="beta_constant", source=_SENSOR_SOURCE
        )
    for subject, magnitude in (("temperature", t), ("reference_temperature", t0)):
        if magnitude <= 0:
            raise _temperature_sensor_refusal(
                "temperatures must be positive absolute (kelvin) values",
                subject=subject,
                source=_temperature_sensor_input_source(subject),
            )
    # R0·exp(β(1/T − 1/T0)) overflows a float64 once ln(R0) + the exponent passes
    # ln(max_float) ≈ 709, which temperature T → 0 K drives it to (the positive-temperature
    # guard admits the sliver just above absolute zero). Refuse there naming the temperature
    # rather than raise OverflowError.
    exponent = beta * (1.0 / t - 1.0 / t0)
    if log(r0) + exponent > 709.0:
        raise _temperature_sensor_refusal(
            f"temperature = {t} K drives the thermistor resistance R0·exp(β(1/T − 1/T0)) past "
            f"the representable range (the exponent {exponent:g} exceeds ~709); a temperature "
            f"this far below the reference is outside the range the β model describes",
            subject="temperature",
            source=_temperature_sensor_input_source("temperature"),
        )
    return Quantity(magnitude=r0 * exp(exponent), unit="ohm")


def thermistor_temperature(
    *,
    resistance: Quantity,
    reference_resistance: Quantity,
    beta_constant: Quantity,
    reference_temperature: Quantity,
) -> Quantity:
    """The temperature from an NTC thermistor's resistance, T = 1/(1/T₀ + ln(R/R₀)/β).

    The read-out inverse of :func:`thermistor_resistance`: solving R = R₀·exp[β·(1/T − 1/T₀)] for
    temperature gives T = 1/(1/T₀ + ln(R/R₀)/β), from the measured ``resistance`` R, the
    ``reference_resistance`` R₀ at ``reference_temperature`` T₀, and the material ``beta_constant``
    β. It
    is how a datalogger turns a thermistor's measured resistance back into a temperature — rising R
    reads colder (the negative temperature coefficient). Temperatures must be absolute. Returns the
    temperature in kelvin.
    """
    _check(resistance, "[resistance]", "resistance")
    _check(reference_resistance, "[resistance]", "reference_resistance")
    _check(beta_constant, "[temperature]", "beta_constant")
    _absolute(reference_temperature, "[temperature]", "reference_temperature")
    r = resistance.to("ohm").magnitude
    r0 = reference_resistance.to("ohm").magnitude
    beta = beta_constant.to("K").magnitude
    t0 = reference_temperature.to("K").magnitude
    for subject, magnitude in (("resistance", r), ("reference_resistance", r0)):
        if magnitude <= 0:
            raise _temperature_sensor_refusal(
                "resistance and reference_resistance must be positive",
                subject=subject,
                source=_temperature_sensor_input_source(subject),
            )
    if beta <= 0:
        raise _temperature_sensor_refusal(
            "beta_constant must be positive", subject="beta_constant", source=_SENSOR_SOURCE
        )
    if t0 <= 0:
        raise _temperature_sensor_refusal(
            "reference_temperature must be positive absolute (kelvin)",
            subject="reference_temperature",
            source=_SENSOR_SOURCE,
        )
    return Quantity(magnitude=1.0 / (1.0 / t0 + log(r / r0) / beta), unit="K")


def thermocouple_voltage(
    *,
    seebeck_coefficient: Quantity,
    measured_temperature: Quantity,
    reference_temperature: Quantity,
) -> Quantity:
    """A thermocouple's Seebeck EMF, V = S·(T − T_ref).

    A junction of two dissimilar metals develops a small voltage set by the temperature *difference*
    between the measuring and reference (cold) junctions: V = S·(``measured_temperature`` T −
    ``reference_temperature`` T_ref), with ``seebeck_coefficient`` S the pair's thermoelectric
    sensitivity (about 41 µV/K for a type-K couple). It is the third temperature sensor beside the
    RTD (:func:`rtd_resistance`) and thermistor (:func:`thermistor_resistance`) — no excitation
    current, wide range, but a tiny, cold-junction-referenced signal. Temperatures must be absolute
    (their difference is what matters); a hotter measuring junction raises the EMF. Returns the
    voltage in millivolts.
    """
    _check(seebeck_coefficient, "[electric_potential]/[temperature]", "seebeck_coefficient")
    _absolute(measured_temperature, "[temperature]", "measured_temperature")
    _absolute(reference_temperature, "[temperature]", "reference_temperature")
    s = seebeck_coefficient.to("V/K").magnitude
    t = measured_temperature.to("K").magnitude
    t_ref = reference_temperature.to("K").magnitude
    if s <= 0:
        raise _temperature_sensor_refusal(
            "seebeck_coefficient must be positive",
            subject="seebeck_coefficient",
            source=_SENSOR_SOURCE,
        )
    return Quantity(magnitude=s * (t - t_ref) * 1000.0, unit="mV")


def thermocouple_temperature_from_voltage(
    *,
    thermocouple_voltage: Quantity,
    seebeck_coefficient: Quantity,
    reference_temperature: Quantity,
) -> Quantity:
    """The junction temperature from a thermocouple EMF, T = T_ref + V/S.

    The readback inverse of :func:`thermocouple_voltage`, with cold-junction compensation built in:
    a measured ``thermocouple_voltage`` V referenced to a known ``reference_temperature`` T_ref
    (the cold junction, itself measured by an RTD or thermistor at the terminal block) gives the hot
    junction's temperature T = T_ref + V/S, from the ``seebeck_coefficient`` S. This is exactly what
    a thermocouple instrument computes — the raw EMF plus the cold-junction temperature — so a wrong
    reference biases every reading. Returns the measured temperature in kelvin.
    """
    _check(thermocouple_voltage, "[electric_potential]", "thermocouple_voltage")
    _check(seebeck_coefficient, "[electric_potential]/[temperature]", "seebeck_coefficient")
    _absolute(reference_temperature, "[temperature]", "reference_temperature")
    v = thermocouple_voltage.to("V").magnitude
    s = seebeck_coefficient.to("V/K").magnitude
    t_ref = reference_temperature.to("K").magnitude
    if s <= 0:
        raise _temperature_sensor_refusal(
            "seebeck_coefficient must be positive",
            subject="seebeck_coefficient",
            source=_SENSOR_SOURCE,
        )
    return Quantity(magnitude=t_ref + v / s, unit="K")


def _absolute(value: Quantity, expected: str, name: str) -> None:
    """An absolute temperature: a temperature quantity strictly above 0 K.

    A Celsius reading typed with a kelvin unit (-10 K for -10 degC) is the ordinary way to get
    one wrong, and a formula that only subtracts temperatures carries it on without complaint.
    """
    _check(value, expected, name)
    if value.to("K").magnitude <= 0:
        raise _temperature_sensor_refusal(
            f"{name} must be above absolute zero; got {value}",
            subject=name,
            source=_temperature_sensor_input_source(name),
        )


def _check(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _temperature_sensor_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_temperature_sensor_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _temperature_sensor_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_temperature_sensor_input_source(name),
        )
    # The dimension is the easy half. Every comparison with NaN is False, so a NaN walks
    # past whatever `<= 0` guard follows; an infinity passes it too and then divides to
    # zero or overflows an `int()`. The `_require` helper in forty-eight sibling modules
    # has called this since it was written and this one, in a hundred and sixty-four, did
    # not — the same helper in two generations.
    require_finite(value, name=name)


def thermistor_beta_constant(
    *,
    first_resistance: Quantity,
    first_temperature: Quantity,
    second_resistance: Quantity,
    second_temperature: Quantity,
) -> Quantity:
    """An NTC thermistor's β from two calibration points, β = ln(R₁/R₂)/(1/T₁ − 1/T₂).

    Both :func:`thermistor_resistance` and :func:`thermistor_temperature` consume β and neither
    could produce it. It is not a quantity anyone measures directly — it is fitted, from the two
    (temperature, resistance) pairs an NTC datasheet quotes, usually 25 °C and 85 °C. Taking the
    ratio of the β-model at the two points cancels the reference resistance entirely and leaves
    β = ln(R₁/R₂)/(1/T₁ − 1/T₂), from the ``first_resistance`` R₁ at ``first_temperature`` T₁ and
    the ``second_resistance`` R₂ at ``second_temperature`` T₂.

    This completes the module's third sensor: the RTD and the thermocouple already ship both
    directions, and the thermistor had the forward and read-out but not the calibration leg. The
    two temperatures must differ and both be absolute; the sign works out either way round, since
    an NTC's resistance falls as temperature rises. Returns the β constant as a temperature in K.
    """
    _check(first_resistance, "[resistance]", "first_resistance")
    _check(second_resistance, "[resistance]", "second_resistance")
    _absolute(first_temperature, "[temperature]", "first_temperature")
    _absolute(second_temperature, "[temperature]", "second_temperature")
    r_1 = first_resistance.to("ohm").magnitude
    r_2 = second_resistance.to("ohm").magnitude
    t_1 = first_temperature.to("K").magnitude
    t_2 = second_temperature.to("K").magnitude
    for subject, magnitude in (("first_resistance", r_1), ("second_resistance", r_2)):
        if magnitude <= 0:
            raise _temperature_sensor_refusal(
                "resistances must be positive", subject=subject, source=_CALIBRATION_SOURCE
            )
    for subject, magnitude in (("first_temperature", t_1), ("second_temperature", t_2)):
        if magnitude <= 0:
            raise _temperature_sensor_refusal(
                "temperatures must be positive absolute (kelvin) values",
                subject=subject,
                source=_CALIBRATION_SOURCE,
            )
    if t_1 == t_2:
        raise _temperature_sensor_refusal(
            "the two calibration temperatures must differ to fit a beta constant",
            subject="first_temperature and second_temperature",
            source=_CALIBRATION_SOURCE,
        )
    return Quantity(magnitude=log(r_1 / r_2) / (1.0 / t_1 - 1.0 / t_2), unit="K")
