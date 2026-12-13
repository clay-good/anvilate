"""T1 analytical corrosion / asset-integrity checks (metal-loss rates, closed-form).

Where :mod:`anvilate.analysis.wear` handles mechanical metal loss, this module handles
electrochemical loss — the wall thinning that governs the life of tanks, pipe, and pressure vessels.
Two measurements feed a rate, and the rate feeds a remaining life.

A coupon exposed and weighed gives the mass-loss rate directly: the uniform penetration rate is
CR = ΔW/(ρ·A·t), the lost volume (mass over density) spread over the exposed area and the exposure
time — a thickness lost per unit time (the ASTM G1 method, here computed in clean units with no
tabulated constant).

An electrochemical measurement gives a corrosion current density instead, which Faraday's law turns
into the same penetration rate: CR = 3.27×10⁻³·i_corr·EW/ρ (mm/yr), with i_corr in µA/cm², the
equivalent weight EW in grams per equivalent, and ρ in g/cm³ — the constant folds in Faraday's
number and the unit conversions.

Either rate, against the wall a component has left above its retirement thickness, gives the
remaining life a fitness-for-service assessment reports. Equivalent weight and density are the
caller's material values; the assessment belongs to the integrity engineer.
"""

from __future__ import annotations

from math import log10

from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_finite

_CORROSION_COUPON_SOURCE = "the corrosion coupon report or verified exposure record"
_CORROSION_ELECTROCHEMICAL_SOURCE = (
    "the calibrated electrochemical test report or polarization record"
)
_CORROSION_MATERIAL_SOURCE = "the material certificate or cited corrosion-property record"
_CORROSION_INTEGRITY_SOURCE = (
    "the integrity inspection record and approved retirement-thickness assessment"
)
_CORROSION_COMPOSITION_SOURCE = "the alloy certificate or verified chemical analysis"
_CORROSION_PROTECTION_SOURCE = "the approved cathodic-protection design or anode datasheet"


class _CorrosionInputError(RefusalError, ValueError):
    """A corrosion or asset-integrity input that cannot be used without correction."""


def _corrosion_refusal(message: str, *, subject: str, source: str) -> _CorrosionInputError:
    return _CorrosionInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _corrosion_input_source(name: str) -> str:
    if name in {"mass_loss", "exposed_area", "exposure_time"}:
        return _CORROSION_COUPON_SOURCE
    if name in {
        "corrosion_current_density",
        "current_density",
        "exchange_current_density",
        "tafel_slope",
        "polarization_resistance",
        "anodic_tafel_slope",
        "cathodic_tafel_slope",
    }:
        return _CORROSION_ELECTROCHEMICAL_SOURCE
    if name in {"current_thickness", "minimum_thickness", "corrosion_rate"}:
        return _CORROSION_INTEGRITY_SOURCE
    if name in {"anode_mass", "anode_capacity", "protection_current"}:
        return _CORROSION_PROTECTION_SOURCE
    return _CORROSION_MATERIAL_SOURCE


__all__ = [
    "corrosion_penetration_rate",
    "faraday_corrosion_rate",
    "remaining_wall_life",
    "tafel_overpotential",
    "stern_geary_corrosion_current",
    "pitting_resistance_equivalent",
    "sacrificial_anode_life",
]


def corrosion_penetration_rate(
    *,
    mass_loss: Quantity,
    exposed_area: Quantity,
    exposure_time: Quantity,
    density: Quantity,
) -> Quantity:
    """The uniform corrosion penetration rate from a weight-loss coupon, CR = ΔW/(ρ·A·t).

    The ASTM G1 weight-loss method: a coupon of known ``exposed_area`` A and material ``density`` ρ
    loses ``mass_loss`` ΔW over ``exposure_time`` t, and the wall thins at CR = ΔW/(ρ·A·t) — the
    lost volume ΔW/ρ spread over the area and the time. Returns the penetration rate as a velocity
    (thickness per time) in mm/yr.
    """
    _check(mass_loss, "[mass]", "mass_loss")
    _check(exposed_area, "[length]**2", "exposed_area")
    _check(exposure_time, "[time]", "exposure_time")
    _check(density, "[mass]/[length]**3", "density")
    if mass_loss.to("kg").magnitude < 0:
        raise _corrosion_refusal(
            "mass_loss must be non-negative", subject="mass_loss", source=_CORROSION_COUPON_SOURCE
        )
    if exposed_area.to("m**2").magnitude <= 0:
        raise _corrosion_refusal(
            "exposed_area must be positive",
            subject="exposed_area",
            source=_CORROSION_COUPON_SOURCE,
        )
    if exposure_time.to("s").magnitude <= 0:
        raise _corrosion_refusal(
            "exposure_time must be positive",
            subject="exposure_time",
            source=_CORROSION_COUPON_SOURCE,
        )
    if density.to("kg/m**3").magnitude <= 0:
        raise _corrosion_refusal(
            "density must be positive", subject="density", source=_CORROSION_MATERIAL_SOURCE
        )
    rate = mass_loss.pint / (density.pint * exposed_area.pint * exposure_time.pint)
    return Quantity(magnitude=float(rate.to("mm/year").magnitude), unit="mm/year")


def faraday_corrosion_rate(
    *,
    corrosion_current_density: Quantity,
    equivalent_weight: float,
    density: Quantity,
) -> Quantity:
    """The penetration rate from a corrosion current density by Faraday's law, CR = 3.27e-3·i·EW/ρ.

    An electrochemical test (linear polarization, Tafel) yields a ``corrosion_current_density``
    i_corr rather than a weight loss; Faraday's law converts it to the same uniform penetration
    rate, CR = 3.27×10⁻³·i_corr·EW/ρ in mm/yr, with i_corr in µA/cm², the ``equivalent_weight`` EW
    (atomic weight over electrons transferred, g/equiv) as a plain number, and ``density`` ρ in
    g/cm³.
    The constant embeds Faraday's number and the unit conversions. Returns the penetration rate in
    mm/yr.
    """
    require_finite(equivalent_weight, name="equivalent_weight")
    _check(corrosion_current_density, "[current]/[length]**2", "corrosion_current_density")
    _check(density, "[mass]/[length]**3", "density")
    if equivalent_weight <= 0:
        raise _corrosion_refusal(
            "equivalent_weight must be positive",
            subject="equivalent_weight",
            source=_CORROSION_MATERIAL_SOURCE,
        )
    rho = density.to("g/cm**3").magnitude
    if rho <= 0:
        raise _corrosion_refusal(
            "density must be positive", subject="density", source=_CORROSION_MATERIAL_SOURCE
        )
    i_corr = corrosion_current_density.to("uA/cm**2").magnitude
    if i_corr < 0:
        raise _corrosion_refusal(
            "corrosion_current_density must be non-negative",
            subject="corrosion_current_density",
            source=_CORROSION_ELECTROCHEMICAL_SOURCE,
        )
    cr = 3.27e-3 * i_corr * equivalent_weight / rho
    return Quantity(magnitude=cr, unit="mm/year")


def remaining_wall_life(
    *,
    current_thickness: Quantity,
    minimum_thickness: Quantity,
    corrosion_rate: Quantity,
) -> Quantity:
    """The remaining life before a wall reaches its retirement thickness, t = (t_c − t_min)/CR.

    A fitness-for-service estimate: a wall now at ``current_thickness`` t_c, thinning at a uniform
    ``corrosion_rate`` CR, reaches its ``minimum_thickness`` t_min (the retirement limit) in
    t = (t_c − t_min)/CR. Raises if the wall is already at or below the minimum. Returns the
    remaining life as a time in years.
    """
    _check(current_thickness, "[length]", "current_thickness")
    _check(minimum_thickness, "[length]", "minimum_thickness")
    if minimum_thickness.magnitude < 0:
        raise _corrosion_refusal(
            f"minimum_thickness must be zero or positive; got {minimum_thickness}",
            subject="minimum_thickness",
            source=_CORROSION_INTEGRITY_SOURCE,
        )
    _check(corrosion_rate, "[length]/[time]", "corrosion_rate")
    remaining = current_thickness.to("mm").magnitude - minimum_thickness.to("mm").magnitude
    if remaining <= 0:
        raise _corrosion_refusal(
            "current_thickness must exceed minimum_thickness (wall already retired)",
            subject="current_thickness and minimum_thickness",
            source=_CORROSION_INTEGRITY_SOURCE,
        )
    rate = corrosion_rate.to("mm/year").magnitude
    if rate <= 0:
        raise _corrosion_refusal(
            "corrosion_rate must be positive",
            subject="corrosion_rate",
            source=_CORROSION_INTEGRITY_SOURCE,
        )
    life = (current_thickness.pint - minimum_thickness.pint) / corrosion_rate.pint
    return Quantity(magnitude=float(life.to("year").magnitude), unit="year")


def tafel_overpotential(
    *,
    current_density: Quantity,
    exchange_current_density: Quantity,
    tafel_slope: Quantity,
) -> Quantity:
    """The activation overpotential by the Tafel equation, η = b·log₁₀(i/i₀).

    How far an electrode must be driven from equilibrium to sustain a net current: η =
    ``tafel_slope`` b · log₁₀(``current_density`` i / ``exchange_current_density`` i₀). The
    ``tafel_slope`` b (volts per decade of current) is the electrode-kinetics steepness, and i₀ the
    exchange current density at equilibrium. Every tenfold rise in current costs one more Tafel
    slope of overpotential — a fast electrode (large i₀, small b) needs little. The current must be
    at least the exchange current. Returns the overpotential in volts.
    """
    _check(current_density, "[current]/[length]**2", "current_density")
    _check(exchange_current_density, "[current]/[length]**2", "exchange_current_density")
    _check(tafel_slope, "[electric_potential]", "tafel_slope")
    i = current_density.to("A/m**2").magnitude
    i0 = exchange_current_density.to("A/m**2").magnitude
    b = tafel_slope.to("V").magnitude
    if i0 <= 0:
        raise _corrosion_refusal(
            "exchange_current_density must be positive",
            subject="exchange_current_density",
            source=_CORROSION_ELECTROCHEMICAL_SOURCE,
        )
    if i < i0:
        raise _corrosion_refusal(
            "current_density must be at least the exchange_current_density",
            subject="current_density and exchange_current_density",
            source=_CORROSION_ELECTROCHEMICAL_SOURCE,
        )
    if b <= 0:
        raise _corrosion_refusal(
            "tafel_slope must be positive",
            subject="tafel_slope",
            source=_CORROSION_ELECTROCHEMICAL_SOURCE,
        )
    return Quantity(magnitude=b * log10(i / i0), unit="V")


def stern_geary_corrosion_current(
    *,
    polarization_resistance: Quantity,
    anodic_tafel_slope: Quantity,
    cathodic_tafel_slope: Quantity,
) -> Quantity:
    """The corrosion current from linear polarization, i_corr = B/R_p (Stern-Geary).

    The corrosion current density an LPR (linear polarization resistance) test yields:
    i_corr = B/``polarization_resistance``, with the Stern-Geary coefficient B =
    b_a·b_c/(2.303·(b_a + b_c)) from the ``anodic_tafel_slope`` and ``cathodic_tafel_slope``.
    The ``polarization_resistance`` R_p is the area-specific slope of potential over current near
    the corrosion potential (Ω·m²) — a large R_p means a slow-corroding, protected surface. Feed the
    result to :func:`faraday_corrosion_rate` for the penetration rate. Returns i_corr in A/m².
    """
    _check(
        polarization_resistance,
        "[electric_potential] * [length]**2 / [current]",
        "polarization_resistance",
    )
    _check(anodic_tafel_slope, "[electric_potential]", "anodic_tafel_slope")
    _check(cathodic_tafel_slope, "[electric_potential]", "cathodic_tafel_slope")
    r_p = polarization_resistance.to("ohm*m**2").magnitude
    b_a = anodic_tafel_slope.to("V").magnitude
    b_c = cathodic_tafel_slope.to("V").magnitude
    if r_p <= 0:
        raise _corrosion_refusal(
            "polarization_resistance must be positive",
            subject="polarization_resistance",
            source=_CORROSION_ELECTROCHEMICAL_SOURCE,
        )
    if b_a <= 0 or b_c <= 0:
        raise _corrosion_refusal(
            "Tafel slopes must be positive",
            subject="anodic_tafel_slope and cathodic_tafel_slope",
            source=_CORROSION_ELECTROCHEMICAL_SOURCE,
        )
    b_stern_geary = b_a * b_c / (2.303 * (b_a + b_c))
    return Quantity(magnitude=b_stern_geary / r_p, unit="A/m**2")


def pitting_resistance_equivalent(
    *,
    chromium_percent: float,
    molybdenum_percent: float = 0.0,
    nitrogen_percent: float = 0.0,
) -> float:
    """The pitting resistance equivalent number, PREN = %Cr + 3.3·%Mo + 16·%N.

    A single composition index ranking a stainless steel's resistance to chloride pitting: the
    weighted sum of the alloying elements that stabilize the passive film — the ``chromium_percent``
    %Cr, the ``molybdenum_percent`` %Mo (3.3× as effective), and the ``nitrogen_percent`` %N (16×),
    PREN = %Cr + 3.3·%Mo + 16·%N. Higher is better: a 304 (~19) pits in mild chlorides, a 316 (~25)
    resists more, and a super-duplex (> 40) survives seawater. It is a screening rank, not a
    guaranteed threshold. Percentages are mass fractions in percent and must be non-negative.
    Returns the dimensionless PREN.
    """
    require_finite(chromium_percent, name="chromium_percent")
    require_finite(molybdenum_percent, name="molybdenum_percent")
    require_finite(nitrogen_percent, name="nitrogen_percent")
    if chromium_percent < 0 or molybdenum_percent < 0 or nitrogen_percent < 0:
        raise _corrosion_refusal(
            "element percentages must be non-negative",
            subject="chromium_percent, molybdenum_percent, and nitrogen_percent",
            source=_CORROSION_COMPOSITION_SOURCE,
        )
    if chromium_percent <= 0:
        raise _corrosion_refusal(
            "chromium_percent must be positive (a stainless steel needs chromium)",
            subject="chromium_percent",
            source=_CORROSION_COMPOSITION_SOURCE,
        )
    total = chromium_percent + molybdenum_percent + nitrogen_percent
    if total > 100.0:
        raise _corrosion_refusal(
            f"chromium, molybdenum and nitrogen add up to {total:g}% of the alloy, past 100%; "
            "these are mass percentages of one composition",
            subject="chromium_percent, molybdenum_percent, and nitrogen_percent",
            source=_CORROSION_COMPOSITION_SOURCE,
        )
    return chromium_percent + 3.3 * molybdenum_percent + 16.0 * nitrogen_percent


def sacrificial_anode_life(
    *,
    anode_mass: Quantity,
    anode_capacity: Quantity,
    protection_current: Quantity,
    utilization_factor: float = 0.85,
) -> Quantity:
    """The service life of a sacrificial anode, t = m·Q·u/I.

    How long a galvanic anode protects a structure before it is consumed: its ``anode_mass`` m times
    its electrochemical ``anode_capacity`` Q (charge delivered per unit mass — about 780 A·h/kg for
    zinc, 2000 for aluminium) and its ``utilization_factor`` u (the fraction usable before the anode
    breaks up, ~0.85), divided by the ``protection_current`` I the cathodic-protection system draws:
    t = m·Q·u/I. It sizes the anode mass a design life demands, the core of a cathodic-protection
    calculation. ``utilization_factor`` is in (0, 1]. Returns the anode life in years.
    """
    require_finite(utilization_factor, name="utilization_factor")
    _check(anode_mass, "[mass]", "anode_mass")
    _check(anode_capacity, "[current]*[time]/[mass]", "anode_capacity")
    _check(protection_current, "[current]", "protection_current")
    m = anode_mass.to("kg").magnitude
    q = anode_capacity.to("A*hour/kg").magnitude
    i = protection_current.to("A").magnitude
    if m <= 0:
        raise _corrosion_refusal(
            "anode_mass must be positive",
            subject="anode_mass",
            source=_CORROSION_PROTECTION_SOURCE,
        )
    if q <= 0:
        raise _corrosion_refusal(
            "anode_capacity must be positive",
            subject="anode_capacity",
            source=_CORROSION_PROTECTION_SOURCE,
        )
    if i <= 0:
        raise _corrosion_refusal(
            "protection_current must be positive",
            subject="protection_current",
            source=_CORROSION_PROTECTION_SOURCE,
        )
    if not 0.0 < utilization_factor <= 1.0:
        raise _corrosion_refusal(
            "utilization_factor must be in (0, 1]",
            subject="utilization_factor",
            source=_CORROSION_PROTECTION_SOURCE,
        )
    life_hours = m * q * utilization_factor / i
    return Quantity(magnitude=life_hours / 8766.0, unit="year")


def _check(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _corrosion_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_corrosion_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _corrosion_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_corrosion_input_source(name),
        )
    # The dimension is the easy half. Every comparison with NaN is False, so a NaN walks
    # past whatever `<= 0` guard follows; an infinity passes it too and then divides to
    # zero or overflows an `int()`. The `_require` helper in forty-eight sibling modules
    # has called this since it was written and this one, in a hundred and sixty-four, did
    # not — the same helper in two generations.
    require_finite(value, name=name)
