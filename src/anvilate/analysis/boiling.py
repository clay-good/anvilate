"""T1 analytical nucleate-boiling checks (Rohsenow / Zuber, closed-form).

Boiling is the mirror of the condensation in :mod:`anvilate.analysis.condensation`: a surface hotter
than the liquid's saturation temperature grows vapor bubbles that carry heat away as latent heat. In
the nucleate regime the bubbles stir the liquid violently and the heat flux is enormous — but only
to a limit. Push the surface too hot and the bubbles merge into a vapor blanket; the flux
collapses, the surface temperature leaps by hundreds of degrees, and a power-controlled heater burns
out. That boiling crisis, the critical heat flux, is the governing failure mode of a boiling
surface, and both it and the nucleate flux below it have closed forms.

The nucleate flux follows the Rohsenow correlation, q″ = μ_l·h_fg·√(g·Δρ/σ)·[c_pl·ΔT_e/(C_sf·h_fg·
Pr_l^n)]³, cubic in the excess temperature ΔT_e = T_s − T_sat, with the surface-fluid coefficient
C_sf and exponent n capturing the particular liquid and finish. Inverting the cube gives the surface
superheat a target flux needs. The ceiling is Zuber's critical heat flux, q″_max = 0.149·h_fg·√ρ_v·
[σ·g·Δρ]^¼ — a clean result with no empirical constant that, for water at 1 atm, lands near
1.3 MW/m². Designing a boiling surface is keeping its flux a safe margin below that number.
"""

from __future__ import annotations

from math import sqrt

from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_finite
from ..units.temperature import temperature_difference_kelvin

_FLUID_SOURCE = "the saturated fluid property table at the system pressure"
_CORRELATION_SOURCE = "the cited Rohsenow C_sf and n table for the surface-fluid pair"
_OPERATING_SOURCE = "the operating case heat flux and surface and saturation temperatures"
_HEATER_SOURCE = "the heater drawing and surface emissivity datasheet"


class _BoilingInputError(RefusalError, ValueError):
    """A pool-boiling input that cannot be used without correction."""


def _boiling_refusal(message: str, *, subject: str, source: str) -> _BoilingInputError:
    return _BoilingInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _boiling_input_source(name: str) -> str:
    if name in {
        "convection_coefficient",
        "excess_temperature",
        "heat_flux",
        "saturation_temperature",
        "surface_temperature",
    }:
        return _OPERATING_SOURCE
    if name in {"fluid_exponent", "surface_fluid_coefficient"}:
        return _CORRELATION_SOURCE
    if name in {"cylinder_diameter", "emissivity"}:
        return _HEATER_SOURCE
    return _FLUID_SOURCE


STANDARD_GRAVITY_M_PER_S2 = 9.80665

_STEFAN_BOLTZMANN = 5.670374419e-8  # W/(m**2*K**4)

__all__ = [
    "film_boiling_total_coefficient",
    "critical_heat_flux",
    "film_boiling_coefficient",
    "minimum_film_boiling_heat_flux",
    "nucleate_boiling_excess_temperature",
    "nucleate_boiling_heat_flux",
]


def _rohsenow_prefactor(
    liquid_viscosity: Quantity,
    latent_heat: Quantity,
    liquid_density: Quantity,
    vapor_density: Quantity,
    surface_tension: Quantity,
) -> tuple[float, float]:
    """Return (mu*h_fg*sqrt(g*Δρ/σ), h_fg) in SI, validating the shared boiling inputs."""
    _check(liquid_viscosity, "[pressure]*[time]", "liquid_viscosity")
    _check(latent_heat, "[energy]/[mass]", "latent_heat")
    _check(liquid_density, "[mass]/[length]**3", "liquid_density")
    _check(vapor_density, "[mass]/[length]**3", "vapor_density")
    _check(surface_tension, "[force]/[length]", "surface_tension")
    mu = liquid_viscosity.to("Pa*s").magnitude
    h_fg = latent_heat.to("J/kg").magnitude
    rho_l = liquid_density.to("kg/m**3").magnitude
    rho_v = vapor_density.to("kg/m**3").magnitude
    sigma = surface_tension.to("N/m").magnitude
    if mu <= 0:
        raise _boiling_refusal(
            "liquid_viscosity must be positive", subject="liquid_viscosity", source=_FLUID_SOURCE
        )
    if h_fg <= 0:
        raise _boiling_refusal(
            "latent_heat must be positive", subject="latent_heat", source=_FLUID_SOURCE
        )
    if rho_l <= 0:
        raise _boiling_refusal(
            "liquid_density must be positive", subject="liquid_density", source=_FLUID_SOURCE
        )
    if rho_v < 0:
        raise _boiling_refusal(
            "vapor_density must be non-negative", subject="vapor_density", source=_FLUID_SOURCE
        )
    if rho_v >= rho_l:
        raise _boiling_refusal(
            "vapor_density must be less than liquid_density",
            subject="vapor_density",
            source=_FLUID_SOURCE,
        )
    if sigma <= 0:
        raise _boiling_refusal(
            "surface_tension must be positive", subject="surface_tension", source=_FLUID_SOURCE
        )
    prefactor = mu * h_fg * sqrt(STANDARD_GRAVITY_M_PER_S2 * (rho_l - rho_v) / sigma)
    return prefactor, h_fg


def _check_below_critical_flux(
    flux_w_m2: float,
    latent_heat: Quantity,
    liquid_density: Quantity,
    vapor_density: Quantity,
    surface_tension: Quantity,
    label: str,
    subject: str,
) -> None:
    """Refuse a nucleate-boiling flux at or past Zuber's hydrodynamic maximum.

    `subject` because the two callers drive this from opposite ends: one is given an
    excess temperature and returns a flux, the other is given a flux and returns the
    temperature. A subject naming both named, for each of them, the quantity it computes.
    """
    maximum = (
        critical_heat_flux(
            latent_heat=latent_heat,
            liquid_density=liquid_density,
            vapor_density=vapor_density,
            surface_tension=surface_tension,
        )
        .to("W/m**2")
        .magnitude
    )
    if flux_w_m2 > maximum:
        raise _boiling_refusal(
            f"{label} puts the nucleate-boiling flux at {flux_w_m2:.4g} W/m², "
            f"{flux_w_m2 / maximum:.3g}x Zuber's critical heat flux of {maximum:.4g} W/m² for "
            f"these fluid properties. Past the boiling crisis the surface is in transition or "
            f"film boiling and the Rohsenow correlation does not apply — the real flux collapses "
            f"rather than climbing. See critical_heat_flux and film_boiling_coefficient.",
            subject=subject,
            source=_OPERATING_SOURCE,
        )


def nucleate_boiling_heat_flux(
    *,
    liquid_viscosity: Quantity,
    latent_heat: Quantity,
    liquid_density: Quantity,
    vapor_density: Quantity,
    surface_tension: Quantity,
    liquid_specific_heat: Quantity,
    excess_temperature: Quantity,
    surface_fluid_coefficient: float,
    prandtl_number: float,
    fluid_exponent: float,
) -> Quantity:
    """The Rohsenow nucleate boiling flux, q″ = μ_l·h_fg·√(g·Δρ/σ)·[c_pl·ΔT_e/(C_sf·h_fg·Pr_l^n)]³.

    The heat flux a nucleate-boiling surface carries: the Rohsenow correlation over the
    ``liquid_viscosity`` μ_l, ``latent_heat`` h_fg, ``liquid_density`` ρ_l, ``vapor_density`` ρ_v,
    ``surface_tension`` σ, ``liquid_specific_heat`` c_pl, and the surface superheat
    ``excess_temperature`` ΔT_e = T_s − T_sat, with the ``surface_fluid_coefficient`` C_sf,
    ``prandtl_number`` Pr_l, and ``fluid_exponent`` n (1.0 for water, 1.7 for other fluids) that fit
    the liquid and finish. The cube in ΔT_e makes the flux climb steeply — until the critical heat
    flux (:func:`critical_heat_flux`) caps it. Returns the flux in W/m**2.
    """
    require_finite(surface_fluid_coefficient, name="surface_fluid_coefficient")
    require_finite(prandtl_number, name="prandtl_number")
    require_finite(fluid_exponent, name="fluid_exponent")
    prefactor, h_fg = _rohsenow_prefactor(
        liquid_viscosity, latent_heat, liquid_density, vapor_density, surface_tension
    )
    _check(liquid_specific_heat, "[energy]/([mass]*[temperature])", "liquid_specific_heat")
    _check(excess_temperature, "[temperature]", "excess_temperature")
    c_pl = liquid_specific_heat.to("J/(kg*K)").magnitude
    dte = temperature_difference_kelvin(excess_temperature, name="excess_temperature")
    if c_pl <= 0:
        raise _boiling_refusal(
            "liquid_specific_heat must be positive",
            subject="liquid_specific_heat",
            source=_FLUID_SOURCE,
        )
    if dte <= 0:
        raise _boiling_refusal(
            "excess_temperature must be positive",
            subject="excess_temperature",
            source=_OPERATING_SOURCE,
        )
    if surface_fluid_coefficient <= 0:
        raise _boiling_refusal(
            "surface_fluid_coefficient must be positive",
            subject="surface_fluid_coefficient",
            source=_CORRELATION_SOURCE,
        )
    if prandtl_number <= 0:
        raise _boiling_refusal(
            "prandtl_number must be positive", subject="prandtl_number", source=_FLUID_SOURCE
        )
    if fluid_exponent <= 0:
        raise _boiling_refusal(
            "fluid_exponent must be positive", subject="fluid_exponent", source=_CORRELATION_SOURCE
        )
    bracket = c_pl * dte / (surface_fluid_coefficient * h_fg * prandtl_number**fluid_exponent)
    flux = prefactor * bracket**3
    # Rohsenow's cube in ΔT_e climbs without limit, and the boiling curve does not: past the
    # critical heat flux the surface enters transition/film boiling and the REAL flux
    # collapses. Every argument Zuber's q″_max needs is already here, so the cap is
    # computable in-function -- and past it Rohsenow is not the applicable model, which is
    # why this refuses rather than clamps. For water at 1 atm the shipped version returned
    # 109x the hydrodynamic maximum at ΔT_e = 100 K.
    _check_below_critical_flux(
        flux,
        latent_heat,
        liquid_density,
        vapor_density,
        surface_tension,
        "this excess temperature",
        "excess_temperature",
    )
    return Quantity(magnitude=flux, unit="W/m**2")


def nucleate_boiling_excess_temperature(
    *,
    heat_flux: Quantity,
    liquid_viscosity: Quantity,
    latent_heat: Quantity,
    liquid_density: Quantity,
    vapor_density: Quantity,
    surface_tension: Quantity,
    liquid_specific_heat: Quantity,
    surface_fluid_coefficient: float,
    prandtl_number: float,
    fluid_exponent: float,
) -> Quantity:
    """The surface superheat for a target flux, the Rohsenow correlation inverted for ΔT_e.

    Inverting the Rohsenow flux (:func:`nucleate_boiling_heat_flux`) for the surface superheat,
    ΔT_e = (C_sf·h_fg·Pr_l^n/c_pl)·(q″/(μ_l·h_fg·√(g·Δρ/σ)))^⅓: the excess temperature
    ΔT_e = T_s − T_sat needed to drive a ``heat_flux`` q″, from the same fluid properties and the
    ``surface_fluid_coefficient`` C_sf, ``prandtl_number`` Pr_l, and ``fluid_exponent`` n. It is how
    a boiling surface's wall temperature is estimated from its duty —
    and, checked against the critical heat flux (:func:`critical_heat_flux`), how much superheat
    margin remains before burnout. Returns the excess temperature in K.
    """
    require_finite(surface_fluid_coefficient, name="surface_fluid_coefficient")
    require_finite(prandtl_number, name="prandtl_number")
    require_finite(fluid_exponent, name="fluid_exponent")
    prefactor, h_fg = _rohsenow_prefactor(
        liquid_viscosity, latent_heat, liquid_density, vapor_density, surface_tension
    )
    _check(heat_flux, "[power]/[area]", "heat_flux")
    _check(liquid_specific_heat, "[energy]/([mass]*[temperature])", "liquid_specific_heat")
    q = heat_flux.to("W/m**2").magnitude
    c_pl = liquid_specific_heat.to("J/(kg*K)").magnitude
    if q <= 0:
        raise _boiling_refusal(
            "heat_flux must be positive", subject="heat_flux", source=_OPERATING_SOURCE
        )
    if c_pl <= 0:
        raise _boiling_refusal(
            "liquid_specific_heat must be positive",
            subject="liquid_specific_heat",
            source=_FLUID_SOURCE,
        )
    if surface_fluid_coefficient <= 0:
        raise _boiling_refusal(
            "surface_fluid_coefficient must be positive",
            subject="surface_fluid_coefficient",
            source=_CORRELATION_SOURCE,
        )
    if prandtl_number <= 0:
        raise _boiling_refusal(
            "prandtl_number must be positive", subject="prandtl_number", source=_FLUID_SOURCE
        )
    if fluid_exponent <= 0:
        raise _boiling_refusal(
            "fluid_exponent must be positive", subject="fluid_exponent", source=_CORRELATION_SOURCE
        )
    # The same ceiling on the inverse. A duty above q″_max is not achievable at all, and the
    # unguarded inversion answered it with a benign-looking 33 K of superheat.
    _check_below_critical_flux(
        q,
        latent_heat,
        liquid_density,
        vapor_density,
        surface_tension,
        "the requested heat flux",
        "heat_flux",
    )
    bracket = (q / prefactor) ** (1.0 / 3.0)
    dte = surface_fluid_coefficient * h_fg * prandtl_number**fluid_exponent / c_pl * bracket
    return Quantity(magnitude=dte, unit="K")


def critical_heat_flux(
    *,
    latent_heat: Quantity,
    liquid_density: Quantity,
    vapor_density: Quantity,
    surface_tension: Quantity,
) -> Quantity:
    """Zuber's critical heat flux, q″_max = 0.149·h_fg·√ρ_v·[σ·g·Δρ]^¼.

    The peak flux a boiling surface can sustain before the boiling crisis: Zuber's hydrodynamic
    limit from the ``latent_heat`` h_fg, the ``vapor_density`` ρ_v, the ``surface_tension`` σ, and
    the liquid-vapor density difference Δρ (``liquid_density`` − ``vapor_density``), q″_max =
    0.149·h_fg·√ρ_v·[σ·g·Δρ]^¼ — a clean result with no empirical constant. Past it the bubbles
    merge into a vapor blanket, the flux collapses, and a power-controlled surface burns out; a real
    design holds well below it. For water at 1 atm it is near 1.3 MW/m². Returns the flux in W/m**2.
    """
    _check(latent_heat, "[energy]/[mass]", "latent_heat")
    _check(liquid_density, "[mass]/[length]**3", "liquid_density")
    _check(vapor_density, "[mass]/[length]**3", "vapor_density")
    _check(surface_tension, "[force]/[length]", "surface_tension")
    h_fg = latent_heat.to("J/kg").magnitude
    rho_l = liquid_density.to("kg/m**3").magnitude
    rho_v = vapor_density.to("kg/m**3").magnitude
    sigma = surface_tension.to("N/m").magnitude
    if h_fg <= 0:
        raise _boiling_refusal(
            "latent_heat must be positive", subject="latent_heat", source=_FLUID_SOURCE
        )
    if rho_l <= 0:
        raise _boiling_refusal(
            "liquid_density must be positive", subject="liquid_density", source=_FLUID_SOURCE
        )
    if rho_v <= 0:
        raise _boiling_refusal(
            "vapor_density must be positive", subject="vapor_density", source=_FLUID_SOURCE
        )
    if rho_v >= rho_l:
        raise _boiling_refusal(
            "vapor_density must be less than liquid_density",
            subject="vapor_density",
            source=_FLUID_SOURCE,
        )
    if sigma <= 0:
        raise _boiling_refusal(
            "surface_tension must be positive", subject="surface_tension", source=_FLUID_SOURCE
        )
    q_max = (
        0.149 * h_fg * sqrt(rho_v) * (sigma * STANDARD_GRAVITY_M_PER_S2 * (rho_l - rho_v)) ** 0.25
    )
    return Quantity(magnitude=q_max, unit="W/m**2")


def minimum_film_boiling_heat_flux(
    *,
    latent_heat: Quantity,
    liquid_density: Quantity,
    vapor_density: Quantity,
    surface_tension: Quantity,
) -> Quantity:
    """The Zuber-Berenson minimum film-boiling flux, q″_min = 0.09·ρ_v·h_fg·[g·σ·Δρ/(ρ_l+ρ_v)²]^¼.

    The *lower* bound of the boiling curve, and the companion of :func:`critical_heat_flux`: the
    flux at which a stable vapor blanket can no longer sustain itself and collapses back into
    nucleate boiling (the Leidenfrost point). From the ``latent_heat`` h_fg, the ``liquid_density``
    ρ_l, the ``vapor_density`` ρ_v, and the ``surface_tension`` σ. A surface driven past the
    critical heat flux jumps to film boiling and then has to be cooled all the way down below this
    much smaller flux before it recovers — the hysteresis that makes a burnout so hard to walk back,
    and the number that sets quench rates in heat treating. For water at 1 atm it is near
    19 kW/m**2, some 66× below the critical flux. Returns the flux in W/m**2.
    """
    _check(latent_heat, "[energy]/[mass]", "latent_heat")
    _check(liquid_density, "[mass]/[length]**3", "liquid_density")
    _check(vapor_density, "[mass]/[length]**3", "vapor_density")
    _check(surface_tension, "[force]/[length]", "surface_tension")
    h_fg = latent_heat.to("J/kg").magnitude
    rho_l = liquid_density.to("kg/m**3").magnitude
    rho_v = vapor_density.to("kg/m**3").magnitude
    sigma = surface_tension.to("N/m").magnitude
    if h_fg <= 0:
        raise _boiling_refusal(
            "latent_heat must be positive", subject="latent_heat", source=_FLUID_SOURCE
        )
    if rho_l <= 0:
        raise _boiling_refusal(
            "liquid_density must be positive", subject="liquid_density", source=_FLUID_SOURCE
        )
    if rho_v <= 0:
        raise _boiling_refusal(
            "vapor_density must be positive", subject="vapor_density", source=_FLUID_SOURCE
        )
    if rho_v >= rho_l:
        raise _boiling_refusal(
            "vapor_density must be less than liquid_density",
            subject="vapor_density",
            source=_FLUID_SOURCE,
        )
    if sigma <= 0:
        raise _boiling_refusal(
            "surface_tension must be positive", subject="surface_tension", source=_FLUID_SOURCE
        )
    bracket = STANDARD_GRAVITY_M_PER_S2 * sigma * (rho_l - rho_v) / (rho_l + rho_v) ** 2
    return Quantity(magnitude=0.09 * rho_v * h_fg * bracket**0.25, unit="W/m**2")


def film_boiling_coefficient(
    *,
    vapor_conductivity: Quantity,
    vapor_density: Quantity,
    liquid_density: Quantity,
    latent_heat: Quantity,
    vapor_specific_heat: Quantity,
    vapor_viscosity: Quantity,
    cylinder_diameter: Quantity,
    excess_temperature: Quantity,
) -> Quantity:
    """The Bromley film-boiling coefficient on a horizontal cylinder, h = 0.62·[...]^¼.

    Once the surface is blanketed in vapor, heat no longer crosses by bubble agitation but by
    conduction and convection through the vapor film — the regime :mod:`anvilate.analysis.boiling`
    otherwise left uncovered, and the boiling mirror of the film condensation in
    :mod:`anvilate.analysis.condensation`. Bromley's correlation for a horizontal cylinder:
    h = 0.62·[k_v³·ρ_v·(ρ_l − ρ_v)·g·h′_fg/(μ_v·D·ΔT_e)]^¼ with the corrected latent heat
    h′_fg = h_fg + 0.8·c_pv·ΔT_e (the vapor leaves superheated, not saturated; the 0.8 is
    Incropera's coefficient — Bromley's original paper uses 0.4). Properties are the
    *vapor's* — ``vapor_conductivity`` k_v, ``vapor_density`` ρ_v, ``vapor_specific_heat`` c_pv, and
    ``vapor_viscosity`` μ_v, evaluated at the film temperature — with the ``liquid_density`` ρ_l,
    the ``cylinder_diameter`` D, and the surface superheat ``excess_temperature`` ΔT_e. The result
    is two orders of magnitude below a nucleate coefficient, which is exactly why the surface
    temperature leaps when a boiling crisis blankets it. Radiation across the film matters above
    roughly 300 °C of superheat and is not included here. Returns the coefficient in W/(m**2*K).
    """
    _check(vapor_conductivity, "[power]/([length]*[temperature])", "vapor_conductivity")
    _check(vapor_density, "[mass]/[length]**3", "vapor_density")
    _check(liquid_density, "[mass]/[length]**3", "liquid_density")
    _check(latent_heat, "[energy]/[mass]", "latent_heat")
    _check(vapor_specific_heat, "[energy]/([mass]*[temperature])", "vapor_specific_heat")
    _check(vapor_viscosity, "[pressure]*[time]", "vapor_viscosity")
    _check(cylinder_diameter, "[length]", "cylinder_diameter")
    _check(excess_temperature, "[temperature]", "excess_temperature")
    k_v = vapor_conductivity.to("W/(m*K)").magnitude
    rho_v = vapor_density.to("kg/m**3").magnitude
    rho_l = liquid_density.to("kg/m**3").magnitude
    h_fg = latent_heat.to("J/kg").magnitude
    c_pv = vapor_specific_heat.to("J/(kg*K)").magnitude
    mu_v = vapor_viscosity.to("Pa*s").magnitude
    d = cylinder_diameter.to("m").magnitude
    dte = temperature_difference_kelvin(excess_temperature, name="excess_temperature")
    if k_v <= 0:
        raise _boiling_refusal(
            "vapor_conductivity must be positive",
            subject="vapor_conductivity",
            source=_FLUID_SOURCE,
        )
    if rho_v <= 0:
        raise _boiling_refusal(
            "vapor_density must be positive", subject="vapor_density", source=_FLUID_SOURCE
        )
    if rho_l <= rho_v:
        raise _boiling_refusal(
            "liquid_density must exceed vapor_density",
            subject="liquid_density",
            source=_FLUID_SOURCE,
        )
    if h_fg <= 0:
        raise _boiling_refusal(
            "latent_heat must be positive", subject="latent_heat", source=_FLUID_SOURCE
        )
    if c_pv <= 0:
        raise _boiling_refusal(
            "vapor_specific_heat must be positive",
            subject="vapor_specific_heat",
            source=_FLUID_SOURCE,
        )
    if mu_v <= 0:
        raise _boiling_refusal(
            "vapor_viscosity must be positive", subject="vapor_viscosity", source=_FLUID_SOURCE
        )
    if d <= 0:
        raise _boiling_refusal(
            "cylinder_diameter must be positive", subject="cylinder_diameter", source=_HEATER_SOURCE
        )
    if dte <= 0:
        raise _boiling_refusal(
            "excess_temperature must be positive",
            subject="excess_temperature",
            source=_OPERATING_SOURCE,
        )
    h_fg_corrected = h_fg + 0.8 * c_pv * dte
    bracket = (k_v**3 * rho_v * (rho_l - rho_v) * STANDARD_GRAVITY_M_PER_S2 * h_fg_corrected) / (
        mu_v * d * dte
    )
    return Quantity(magnitude=0.62 * bracket**0.25, unit="W/(m**2*K)")


def _check(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _boiling_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_boiling_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _boiling_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_boiling_input_source(name),
        )
    # The dimension is the easy half. Every comparison with NaN is False, so a NaN walks
    # past whatever `<= 0` guard follows; an infinity passes it too and then divides to
    # zero or overflows an `int()`. The `_require` helper in forty-eight sibling modules
    # has called this since it was written and this one, in a hundred and sixty-four, did
    # not — the same helper in two generations.
    require_finite(value, name=name)


def film_boiling_total_coefficient(
    *,
    convection_coefficient: Quantity,
    surface_temperature: Quantity,
    saturation_temperature: Quantity,
    emissivity: float,
) -> Quantity:
    """The Bromley total film-boiling coefficient, h = h_conv + 0.75·h_rad.

    :func:`film_boiling_coefficient`'s own docstring says radiation across the vapor film "matters
    above roughly 300 °C of superheat and is not included here", and gave no way to include it.
    This does. The film is transparent, so the hot surface radiates directly to the liquid
    interface, and the equivalent radiation coefficient is

        h_rad = ε·σ·(T_s⁴ − T_sat⁴)/(T_s − T_sat)

    from the ``emissivity`` ε and the two absolute temperatures. The two mechanisms are not simply
    additive — radiation thickens the vapor film and thereby weakens the convection it competes
    with — and Bromley's implicit result h^(4/3) = h_conv^(4/3) + h_rad·h^(1/3) is well
    approximated by the explicit 0.75 weighting used here, within about 1%.

    It is worth including: water at 1 atm with the surface at 700 °C and ε = 0.8 gets
    h_conv = 200 W/(m²·K) and h_rad = 66, so the total is 250 — omitting radiation understates
    the coefficient by 1.25×, which is unconservative for quench-rate and post-burnout
    surface-temperature predictions. The correction grows as the fourth power of surface
    temperature, so it dominates in furnace and reactor-accident territory. Temperatures must be
    absolute and the surface above saturation. Returns the total coefficient in W/(m**2*K).
    """
    require_finite(emissivity, name="emissivity")
    _check(convection_coefficient, "[power]/([area]*[temperature])", "convection_coefficient")
    _check(surface_temperature, "[temperature]", "surface_temperature")
    _check(saturation_temperature, "[temperature]", "saturation_temperature")
    if not 0.0 <= emissivity <= 1.0:
        raise _boiling_refusal(
            f"emissivity must lie in [0, 1]; got {emissivity}",
            subject="emissivity",
            source=_HEATER_SOURCE,
        )
    h_conv = convection_coefficient.to("W/(m**2*K)").magnitude
    t_s = surface_temperature.to("K").magnitude
    t_sat = saturation_temperature.to("K").magnitude
    if h_conv <= 0:
        raise _boiling_refusal(
            "convection_coefficient must be positive",
            subject="convection_coefficient",
            source=_OPERATING_SOURCE,
        )
    if t_sat <= 0:
        raise _boiling_refusal(
            "saturation_temperature must be a positive absolute temperature",
            subject="saturation_temperature",
            source=_OPERATING_SOURCE,
        )
    if t_s <= t_sat:
        raise _boiling_refusal(
            f"surface_temperature {surface_temperature} must exceed saturation_temperature "
            f"{saturation_temperature} for film boiling",
            subject="surface_temperature and saturation_temperature",
            source=_OPERATING_SOURCE,
        )
    h_rad = _STEFAN_BOLTZMANN * emissivity * (t_s**4 - t_sat**4) / (t_s - t_sat)
    return Quantity(magnitude=h_conv + 0.75 * h_rad, unit="W/(m**2*K)")
