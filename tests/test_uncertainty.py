"""Uncertainty-aware margins: Monte Carlo propagation, sensitivity, determinism."""

from __future__ import annotations

from math import sqrt
from statistics import NormalDist

import pytest
from pydantic import ValidationError

from anvilate.uncertainty import (
    MarginUncertainty,
    Normal,
    Sensitivity,
    Symmetric,
    Uniform,
    sample_margin,
)

# -- distribution vocabulary ---------------------------------------------------


def test_normal_rejects_negative_std():
    with pytest.raises(ValueError, match="std must be non-negative"):
        Normal(mean=1.0, std=-0.1)


def test_uniform_mean_and_std_match_the_closed_form():
    u = Uniform(low=2.0, high=8.0)
    assert u.mean == pytest.approx(5.0)
    assert u.std == pytest.approx(6.0 / sqrt(12.0))


def test_uniform_rejects_reversed_bounds():
    with pytest.raises(ValueError, match="must not exceed high"):
        Uniform(low=9.0, high=1.0)


def test_symmetric_reads_half_width_as_three_sigma_by_default():
    s = Symmetric(nominal=100.0, half_width=6.0)
    assert s.mean == 100.0
    assert s.std == pytest.approx(2.0)  # 6 / 3σ
    flat = Symmetric(nominal=100.0, half_width=6.0, distribution="uniform")
    assert flat.std == pytest.approx(6.0 / sqrt(3.0))


def test_symmetric_actually_draws_from_the_distribution_it_names():
    # Only Symmetric's .std was ever exercised. Neither sampling branch ran, so a Monte Carlo
    # over a Symmetric input was entirely unpinned -- inflating the drawn variance 3x left the
    # whole suite green. Seeded draws pin the branch AND the spread it uses.
    import random

    normal = Symmetric(nominal=100.0, half_width=9.0, distribution="normal", sigma_level=3.0)
    assert normal.std == pytest.approx(3.0)
    assert normal.sample(random.Random(0)) == pytest.approx(102.825146214042, rel=1e-12)

    uniform = Symmetric(nominal=100.0, half_width=9.0, distribution="uniform")
    assert uniform.std == pytest.approx(5.196152422706632, rel=1e-12)
    assert uniform.sample(random.Random(0)) == pytest.approx(106.19959332745087, rel=1e-12)
    # The two branches must not coincide -- that is what distinguishes them.
    assert normal.sample(random.Random(0)) != uniform.sample(random.Random(0))

    # A uniform draw is hard-bounded by the half width; a normal one is not.
    draws = [uniform.sample(random.Random(seed)) for seed in range(200)]
    assert all(91.0 <= value <= 109.0 for value in draws)

    # Zero spread collapses to the nominal on both branches, exactly.
    for distribution in ("normal", "uniform"):
        assert (
            Symmetric(nominal=100.0, half_width=0.0, distribution=distribution).sample(
                random.Random(0)
            )
            == 100.0
        )


def test_zero_spread_inputs_sample_their_center():
    import random

    rng = random.Random(0)
    assert Normal(mean=4.0, std=0.0).sample(rng) == 4.0
    assert Symmetric(nominal=7.0, half_width=0.0).sample(rng) == 7.0
    assert Uniform(low=3.0, high=3.0).sample(rng) == 3.0


# -- Monte Carlo propagation ---------------------------------------------------


def _linear(values):
    # f = 2*a - b: a linear response with a known closed-form distribution.
    return 2.0 * values["a"] - values["b"]


def test_linear_normal_inputs_match_closed_form_propagation():
    # a ~ N(10, 1), b ~ N(5, 0.5): f = 2a - b ~ N(15, sqrt(4 + 0.25)).
    inputs = {"a": Normal(mean=10.0, std=1.0), "b": Normal(mean=5.0, std=0.5)}
    result = sample_margin(_linear, inputs, required=12.0, seed=7, samples=40000)

    exact = NormalDist(15.0, sqrt(4.0 + 0.25))
    assert result.mean == pytest.approx(exact.mean, abs=0.05)
    assert result.std == pytest.approx(exact.stdev, abs=0.05)
    # Shortfall P(f < 12) matches the normal CDF within Monte Carlo error.
    assert result.shortfall_probability == pytest.approx(exact.cdf(12.0), abs=0.01)


def test_percentile_band_brackets_the_central_coverage():
    inputs = {"a": Normal(mean=10.0, std=1.0), "b": Normal(mean=5.0, std=0.5)}
    result = sample_margin(_linear, inputs, required=12.0, seed=7, samples=40000, coverage=0.90)
    exact = NormalDist(15.0, sqrt(4.25))
    assert result.lower == pytest.approx(exact.inv_cdf(0.05), abs=0.1)
    assert result.upper == pytest.approx(exact.inv_cdf(0.95), abs=0.1)
    assert result.lower < result.mean < result.upper


def test_first_order_sensitivity_shares_match_the_linear_weights():
    # For f = 2a - b, variance contributions are (2*σ_a)^2 = 4 and (σ_b)^2 = 0.25;
    # a drives 4/4.25 = 94.1% of the variance, b the rest.
    inputs = {"a": Normal(mean=10.0, std=1.0), "b": Normal(mean=5.0, std=0.5)}
    result = sample_margin(_linear, inputs, required=12.0, seed=7, samples=2000)
    assert [s.name for s in result.sensitivities] == ["a", "b"]  # ranked, largest first
    assert result.sensitivities[0].variance_share == pytest.approx(4.0 / 4.25, abs=1e-9)
    assert result.sensitivities[1].variance_share == pytest.approx(0.25 / 4.25, abs=1e-9)
    assert result.dominant().name == "a"


@pytest.mark.parametrize("scale", [1e200, 1e-200])
def test_rescaling_a_finite_response_preserves_statistics_and_sensitivity(scale):
    inputs = {"a": Normal(mean=10.0, std=1.0), "b": Normal(mean=5.0, std=0.5)}
    baseline = sample_margin(_linear, inputs, required=12.0, seed=7, samples=200)
    scaled = sample_margin(
        lambda values: scale * _linear(values),
        inputs,
        required=12.0 * scale,
        seed=7,
        samples=200,
    )
    for field in ("mean", "std", "lower", "upper"):
        assert getattr(scaled, field) / scale == pytest.approx(getattr(baseline, field))
    assert scaled.shortfall_probability == baseline.shortfall_probability
    assert [s.name for s in scaled.sensitivities] == ["a", "b"]
    assert [s.variance_share for s in scaled.sensitivities] == pytest.approx(
        [4 / 4.25, 0.25 / 4.25]
    )


def test_large_constant_responses_keep_a_finite_mean_and_zero_scatter():
    result = sample_margin(
        lambda values: values["x"],
        {"x": Normal(mean=1e308, std=0.0)},
        required=1.0,
        seed=0,
        samples=20,
    )
    assert result.mean == 1e308
    assert result.std == 0.0
    assert result.lower == result.upper == 1e308
    assert result.sensitivities[0].variance_share == 0.0


# -- determinism ---------------------------------------------------------------


def test_identical_seed_gives_identical_statistics():
    inputs = {"a": Normal(mean=10.0, std=1.0), "b": Normal(mean=5.0, std=0.5)}
    first = sample_margin(_linear, inputs, required=12.0, seed=42, samples=5000)
    second = sample_margin(_linear, inputs, required=12.0, seed=42, samples=5000)
    assert first == second


def test_result_is_independent_of_input_mapping_order():
    # Names are drawn in sorted order, so a differently-built mapping is identical.
    forward = {"a": Normal(mean=10.0, std=1.0), "b": Normal(mean=5.0, std=0.5)}
    reversed_ = {"b": Normal(mean=5.0, std=0.5), "a": Normal(mean=10.0, std=1.0)}
    assert sample_margin(_linear, forward, required=12.0, seed=3, samples=5000) == sample_margin(
        _linear, reversed_, required=12.0, seed=3, samples=5000
    )


def test_different_seed_shifts_the_estimate_slightly():
    inputs = {"a": Normal(mean=10.0, std=1.0), "b": Normal(mean=5.0, std=0.5)}
    a = sample_margin(_linear, inputs, required=12.0, seed=1, samples=5000)
    b = sample_margin(_linear, inputs, required=12.0, seed=2, samples=5000)
    assert a.mean != b.mean  # different draws
    assert a.mean == pytest.approx(b.mean, abs=0.1)  # but converging on the same truth


# -- fragility warning and guards ----------------------------------------------


def test_is_fragile_flags_a_material_shortfall_probability():
    # A nominal pass (SF 1.5 on the mean load) that a wide load scatter drags below
    # 1.0 often: P(load > 150) = 1 - Φ(50/40) ≈ 10.6%.
    inputs = {"load": Normal(mean=100.0, std=40.0)}
    # SF = capacity / load, capacity fixed at 150.
    result = sample_margin(
        lambda v: 150.0 / v["load"], inputs, required=1.0, seed=11, samples=20000
    )
    assert result.mean > 1.0  # nominally passing on the mean load
    assert result.shortfall_probability == pytest.approx(0.106, abs=0.02)
    assert result.is_fragile(threshold=0.05)  # yet fails materially often
    assert not result.is_fragile(threshold=0.9)  # not above a 90% bar


@pytest.mark.parametrize(
    "threshold", [5, 5.0, 1.0, -0.01, float("nan"), float("inf"), "0.05", True]
)
def test_a_fragility_threshold_is_a_probability(threshold):
    """5 meant as 5%, or NaN, compared false with every shortfall probability, so a check
    failing one time in ten read as not fragile, and so did the whole card."""
    from anvilate.refusal import RefusalError
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    result = sample_margin(lambda v: 150.0 / v["load"], {"load": Normal(mean=100.0, std=40.0)},
                           required=1.0, seed=11, samples=2000)  # fmt: skip
    entry = ScorecardEntry(name="lug", status=CheckStatus.PASS, detail="SF 1.5", uncertainty=result)
    for call in (result.is_fragile, entry.is_fragile, Scorecard(entries=(entry,)).fragile,
                 Scorecard(entries=()).fragile):  # fmt: skip
        with pytest.raises(RefusalError, match="threshold"):
            call(threshold)
    assert entry.is_fragile(0.0) and Scorecard(entries=(entry,)).fragile(0.05) == (entry,)


def test_sample_margin_guards_bad_arguments():
    inputs = {"a": Normal(mean=1.0, std=0.1)}
    with pytest.raises(ValueError, match="at least 2 samples"):
        sample_margin(lambda v: v["a"], inputs, required=1.0, seed=0, samples=1)
    with pytest.raises(ValueError, match="coverage must be between"):
        sample_margin(lambda v: v["a"], inputs, required=1.0, seed=0, coverage=1.0)
    with pytest.raises(ValueError, match="at least one input"):
        sample_margin(lambda v: 1.0, {}, required=1.0, seed=0)


def test_margin_uncertainty_is_frozen_and_renders():
    result = MarginUncertainty(
        samples=100,
        seed=0,
        required=1.5,
        mean=2.0,
        std=0.3,
        shortfall_probability=0.04,
        lower=1.6,
        upper=2.5,
        coverage=0.9,
        sensitivities=(Sensitivity(name="load", variance_share=1.0),),
    )
    assert "P(below 1.50) = 4.0%" in str(result)
    assert result.dominant().name == "load"
    with pytest.raises(ValidationError, match="For further information visit https"):
        result.mean = 3.0  # frozen


def test_sample_margin_refuses_a_non_finite_response() -> None:
    """NaN samples were counted as passes -- NaN compares False against everything.

    ``below = sum(1 for r in responses if r < required)`` silently put every NaN on the
    passing side, so a response going non-finite over part of its input range reported a
    confident low shortfall probability while its mean and coverage band came back NaN.
    This is the same trap the scorecard already guards in ``from_safety_factor``.
    """

    def goes_nan(x):
        t = x["t"]
        return sqrt(t) * 10.0 / x["P"] if t >= 0 else float("nan")

    with pytest.raises(ValueError, match="non-finite"):
        sample_margin(
            goes_nan,
            {"t": Normal(mean=0.5, std=0.5), "P": Normal(mean=2.0, std=0.1)},
            required=1.5,
            seed=7,
            samples=2000,
        )

    def goes_inf(x):
        return float("inf") if x["P"] > 0 else 1.0

    with pytest.raises(ValueError, match="non-finite"):
        sample_margin(goes_inf, {"P": Normal(mean=2.0, std=0.1)}, required=1.5, seed=3, samples=100)

    # A response that stays finite over the sampled range is unaffected.
    ok = sample_margin(
        lambda x: 10.0 / x["P"],
        {"P": Normal(mean=2.0, std=0.1)},
        required=1.5,
        seed=7,
        samples=2000,
    )
    assert ok.shortfall_probability == 0.0
    assert ok.mean == pytest.approx(5.0, rel=0.02)


def test_sample_margin_refuses_a_non_finite_requirement():
    # The response guard exists because a NaN sorts as neither above nor below `required`.
    # The same is true of a NaN `required` — every comparison goes False, and the shortfall
    # probability reads a confident 0.0% for a comparison that was never made.
    for bad in (float("nan"), float("inf")):
        with pytest.raises(ValueError, match="required must be a finite number"):
            sample_margin(
                lambda values: values["x"],
                {"x": Normal(mean=1.0, std=0.5)},
                required=bad,
                seed=1,
                samples=200,
            )


def _fragile_entry(shortfall: float = 0.21):
    from anvilate.scorecard import ScorecardEntry

    annotation = MarginUncertainty(
        samples=4096,
        seed=1,
        required=2.0,
        mean=2.4,
        std=0.5,
        shortfall_probability=shortfall,
        lower=1.5,
        upper=3.3,
        coverage=0.9,
        sensitivities=(Sensitivity(name="load", variance_share=0.8),),
    )
    return ScorecardEntry.from_safety_factor("bending", computed=2.4, required=2.0).model_copy(
        update={"uncertainty": annotation}
    )


def test_a_fragile_check_says_so_where_a_reader_reads_it():
    """The entry knew and the line did not say.

    `ScorecardEntry.is_fragile()` is public, the calculation report renders the annotation,
    and the entry's own one-line rendering — the thing `print(entry)` gives you, and the
    lazy path every caller takes — printed a check whose margin falls short in one sample in
    five exactly like one that never does.
    """
    from anvilate.scorecard import Scorecard

    entry = _fragile_entry()
    assert entry.is_fragile()
    assert "fragile: 21.0% of samples fall short" in str(entry)

    solid = _fragile_entry(shortfall=0.001)
    assert not solid.is_fragile()
    assert "fragile" not in str(solid)

    # And one level up: a card of passing checks, one of which fails under its own asserted
    # scatter, read as a clean card.
    card = Scorecard(entries=(entry, solid))
    assert "1 fragile" in str(card)
    assert "fragile" not in str(Scorecard(entries=(solid,)))


def test_a_distribution_mapping_whose_values_are_not_distributions_is_refused():
    """`{"width": "wide"}` answered `'str' object has no attribute 'sample'`.

    Python's sentence about this module's internals, raised from inside the sampling loop,
    for a caller's ordinary mistake — from a function that refuses a bad `samples`, a bad
    `coverage` and an empty mapping with sentences of its own, two lines above. `inputs` is
    the argument most likely to be assembled somewhere else and handed over.
    """
    with pytest.raises(ValueError, match="maps a name to an input distribution") as refused:
        sample_margin(lambda v: 1.0, {"width": "wide"}, required=1.0, seed=1, samples=10)
    message = str(refused.value)
    assert "'width'" in message, "the refusal does not name the key the caller got wrong"
    for kind in ("Normal", "Uniform", "Symmetric"):
        assert kind in message, f"the refusal does not name {kind}, which the caller needs"

    # The control, at the same call: a real distribution still samples.
    result = sample_margin(
        lambda v: v["width"],
        {"width": Normal(mean=2.0, std=0.1)},
        required=1.0,
        seed=1,
        samples=64,
    )
    assert result.mean == pytest.approx(2.0, abs=0.1)


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
@pytest.mark.parametrize(
    ("build", "field"),
    [
        (lambda v: Normal(mean=v, std=1.0), "mean"),
        (lambda v: Normal(mean=30.0, std=v), "std"),
        (lambda v: Uniform(low=v, high=40.0), "low"),
        (lambda v: Uniform(low=20.0, high=v), "high"),
        (lambda v: Symmetric(nominal=v, half_width=3.0), "nominal"),
        (lambda v: Symmetric(nominal=30.0, half_width=v), "half_width"),
        (lambda v: Symmetric(nominal=30.0, half_width=3.0, sigma_level=v), "sigma_level"),
    ],
)
def test_a_distribution_with_a_non_finite_parameter_is_refused(build, field, bad) -> None:
    """An infinite sigma_level read a ±3 half-width as zero scatter, and `sample_margin`
    reported a 0% shortfall; the rest were refused only after sampling, as "the response
    returned a non-finite value", naming no input."""
    with pytest.raises(ValidationError, match=f"{field} must be a finite number"):
        build(bad)
