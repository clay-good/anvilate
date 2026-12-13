"""T1 analytical communication-channel-capacity checks (closed-form, information theory).

How much data a link can carry is set by its bandwidth and its signal-to-noise ratio. The
Shannon-Hartley theorem gives the hard ceiling — no coding scheme can beat it — while the Nyquist
relation gives the rate a noiseless channel achieves with a chosen number of signal levels. Together
they size a radio or wireline link: the Shannon limit says whether the target throughput is even
possible over the available band and SNR, and Nyquist says how many levels a clean channel needs to
reach a rate. This completes the RF link work of :mod:`anvilate.analysis.antenna` — the antenna sets
the received SNR, and this sets the bits that SNR carries.

The Shannon capacity is C = B * log2(1 + SNR), from the bandwidth B and the linear signal-to-noise
ratio SNR (a power ratio, not dB). Inverting it gives the bandwidth a target capacity needs at a
given SNR, B = C / log2(1 + SNR). The noiseless Nyquist capacity of an M-level channel is
C = 2 * B * log2(M) — more levels pack more bits per symbol, but need a higher SNR to keep them
distinct, which is where the Shannon limit reasserts itself.

Capacities are counts of bits per second, returned (and taken) as plain floats.

Sources: Proakis & Salehi, *Communication Systems Engineering* (channel capacity) — the Shannon-
Hartley capacity C = B·log2(1 + S/N) and the bandwidth it inverts to, the Nyquist capacity of a
noiseless channel with M levels, spectral efficiency, and the minimum E_b/N_0 the Shannon limit
sets.
"""

from __future__ import annotations

from math import log2

from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_count, require_finite
from ..units.rotation import count_rate_per_second

_CHANNEL_SOURCE = "the channel's allocated bandwidth"
_LINK_BUDGET_SOURCE = "the link budget's signal-to-noise ratio (linear, not dB)"
_REQUIREMENT_SOURCE = "the link's required data rate or spectral efficiency"
_MODULATION_SOURCE = "the modulation scheme's number of signal levels"


class _ChannelCapacityInputError(RefusalError, ValueError):
    """A channel-capacity input that cannot be used without correction."""


def _channel_capacity_refusal(
    message: str, *, subject: str, source: str
) -> _ChannelCapacityInputError:
    return _ChannelCapacityInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _channel_capacity_input_source(name: str) -> str:
    if name == "signal_to_noise_ratio":
        return _LINK_BUDGET_SOURCE
    if name in {"capacity", "spectral_efficiency"}:
        return _REQUIREMENT_SOURCE
    if name == "signal_levels":
        return _MODULATION_SOURCE
    return _CHANNEL_SOURCE


__all__ = [
    "nyquist_channel_capacity",
    "shannon_capacity",
    "shannon_minimum_eb_n0",
    "shannon_required_bandwidth",
    "spectral_efficiency",
]


def shannon_capacity(*, bandwidth: Quantity, signal_to_noise_ratio: float) -> float:
    """The Shannon-Hartley channel capacity, C = B * log2(1 + SNR).

    The maximum error-free data rate a channel of ``bandwidth`` B can carry at a linear
    ``signal_to_noise_ratio`` SNR (a power ratio, not dB): C = B * log2(1 + SNR). No modulation or
    coding can exceed it. Doubling the bandwidth doubles it, but raising SNR only adds capacity
    logarithmically. Returns the capacity as a plain float in bit/s.
    """
    require_finite(signal_to_noise_ratio, name="signal_to_noise_ratio")
    _check(bandwidth, "1/[time]", "bandwidth")
    b = count_rate_per_second(bandwidth, name="bandwidth")
    if b < 0:
        raise _channel_capacity_refusal(
            "bandwidth must be non-negative", subject="bandwidth", source=_CHANNEL_SOURCE
        )
    if signal_to_noise_ratio < 0:
        raise _channel_capacity_refusal(
            "signal_to_noise_ratio must be non-negative",
            subject="signal_to_noise_ratio",
            source=_LINK_BUDGET_SOURCE,
        )
    return b * log2(1.0 + signal_to_noise_ratio)


def shannon_required_bandwidth(*, capacity: float, signal_to_noise_ratio: float) -> Quantity:
    """The bandwidth a target capacity needs, B = C / log2(1 + SNR).

    The inverse of :func:`shannon_capacity`: the bandwidth required to carry a target ``capacity`` C
    (bit/s) at a linear ``signal_to_noise_ratio`` SNR, B = C / log2(1 + SNR). It is how a link
    budget checks whether the allotted spectrum can support a data rate, or how much SNR would trade
    bandwidth. Returns the required bandwidth in Hz.
    """
    require_finite(capacity, name="capacity")
    require_finite(signal_to_noise_ratio, name="signal_to_noise_ratio")
    if capacity < 0:
        raise _channel_capacity_refusal(
            "capacity must be non-negative", subject="capacity", source=_REQUIREMENT_SOURCE
        )
    if signal_to_noise_ratio <= 0:
        raise _channel_capacity_refusal(
            "signal_to_noise_ratio must be positive",
            subject="signal_to_noise_ratio",
            source=_LINK_BUDGET_SOURCE,
        )
    return Quantity(magnitude=capacity / log2(1.0 + signal_to_noise_ratio), unit="Hz")


def nyquist_channel_capacity(*, bandwidth: Quantity, signal_levels: int) -> float:
    """The noiseless Nyquist capacity, C = 2 * B * log2(M).

    The maximum symbol-limited data rate of a noiseless channel of ``bandwidth`` B using
    ``signal_levels`` M distinct amplitude/phase levels: C = 2 * B * log2(M). More levels pack more
    bits per symbol, but a real (noisy) channel caps how many the SNR can keep distinct — where the
    Shannon limit of :func:`shannon_capacity` takes over. Returns the capacity as a float in bit/s.
    """
    signal_levels = require_count(signal_levels, name="signal_levels")
    _check(bandwidth, "1/[time]", "bandwidth")
    b = count_rate_per_second(bandwidth, name="bandwidth")
    if b < 0:
        raise _channel_capacity_refusal(
            "bandwidth must be non-negative", subject="bandwidth", source=_CHANNEL_SOURCE
        )
    if signal_levels < 2:
        raise _channel_capacity_refusal(
            "signal_levels must be at least 2", subject="signal_levels", source=_MODULATION_SOURCE
        )
    return 2.0 * b * log2(signal_levels)


def spectral_efficiency(*, signal_to_noise_ratio: float) -> float:
    """The Shannon spectral efficiency, η = log2(1 + SNR).

    The bits per second each hertz of bandwidth can carry at the Shannon limit: η = C/B =
    log2(1 + ``signal_to_noise_ratio``), the capacity of :func:`shannon_capacity` normalized by
    bandwidth. It is the number a modulation scheme is measured against — a link needing 6 bit/s/Hz
    must run at least a 63:1 (18 dB) SNR — and it climbs only logarithmically with SNR, so squeezing
    more bits into a band costs exponentially more power. ``signal_to_noise_ratio`` is the linear
    power ratio (not dB) and must be non-negative. Returns the spectral efficiency in bit/s/Hz.
    """
    require_finite(signal_to_noise_ratio, name="signal_to_noise_ratio")
    if signal_to_noise_ratio < 0:
        raise _channel_capacity_refusal(
            "signal_to_noise_ratio must be non-negative",
            subject="signal_to_noise_ratio",
            source=_LINK_BUDGET_SOURCE,
        )
    return log2(1.0 + signal_to_noise_ratio)


def shannon_minimum_eb_n0(*, spectral_efficiency: float) -> float:
    """The minimum energy-per-bit to noise density, Eb/N0 = (2^η − 1)/η.

    The least energy per bit (relative to the noise power density) at which error-free communication
    is possible for a target ``spectral_efficiency`` η: Eb/N0 = (2^η − 1)/η. As the spectral
    efficiency falls toward zero it approaches the absolute Shannon limit ln2 ≈ 0.693 (−1.59 dB) —
    the floor below which no scheme, however much bandwidth it spends, can communicate reliably.
    Packing more bits per hertz (higher η) demands rapidly more energy per bit. The
    ``spectral_efficiency`` η must be positive. Returns Eb/N0 as a linear ratio (10·log10 for dB).
    """
    require_finite(spectral_efficiency, name="spectral_efficiency")
    if spectral_efficiency <= 0:
        raise _channel_capacity_refusal(
            "spectral_efficiency must be positive",
            subject="spectral_efficiency",
            source=_REQUIREMENT_SOURCE,
        )
    return (2.0**spectral_efficiency - 1.0) / spectral_efficiency


def _check(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _channel_capacity_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_channel_capacity_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _channel_capacity_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_channel_capacity_input_source(name),
        )
    # The dimension is the easy half. Every comparison with NaN is False, so a NaN walks
    # past whatever `<= 0` guard follows; an infinity passes it too and then divides to
    # zero or overflows an `int()`. The `_require` helper in forty-eight sibling modules
    # has called this since it was written and this one, in a hundred and sixty-four, did
    # not — the same helper in two generations.
    require_finite(value, name=name)
