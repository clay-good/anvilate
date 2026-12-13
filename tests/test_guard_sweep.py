"""Push every argument of every public analysis function out of range, one at a time.

The front-door probe binds every argument to ``1.0`` and so reaches only the first type
check. This sweep builds a call that *succeeds* — each Quantity argument in the SI unit of
the dimension its function checks it against, read from the function's own
``_check``/``_require`` calls, and each plain number a small positive value — and then
moves one argument at a time to -1, 0, NaN and infinity.

Whatever the function does with that is allowed except three things:

- raising anything that is not a structured refusal (a ``ZeroDivisionError``, a
  ``math domain error``, a complex number handed to a Quantity);
- refusing with a remedy whose subject names none of the function's parameters;
- accepting a NaN or an infinity, or refusing one without naming the argument.

Its first run found sixteen crashes and 164 NaN arguments answered with a NaN result. A
second, once :func:`_discovered` let the sweep reach functions whose Quantities go through a
helper, found 69 more non-finite arguments accepted (Quantities this time, checked for
dimension by helpers that never called `require_finite`), three zero divisions and five
remedies naming a shared helper's own parameter instead of the caller's.
"""

from __future__ import annotations

import ast
import inspect
import math
import re
from collections import Counter
from pathlib import Path

from anvilate import analysis
from anvilate.refusal import RefusalError
from anvilate.units import Quantity
from conftest import parsed_source
from test_remedy_subject_leaks import _is_unreconciled, _phantom_subject_names

_ANALYSIS = Path(__file__).parents[1] / "src/anvilate/analysis"


_SI = {
    "[length]": "m",
    "[time]": "s",
    "[mass]": "kg",
    "[temperature]": "K",
    "[current]": "A",
    "[substance]": "mol",
    "[luminosity]": "cd",
    "[force]": "N",
    "[pressure]": "Pa",
    "[energy]": "J",
    "[power]": "W",
    "[area]": "m**2",
    "[volume]": "m**3",
    "[frequency]": "Hz",
    "[velocity]": "m/s",
    "[speed]": "m/s",
    "[acceleration]": "m/s**2",
    "[density]": "kg/m**3",
    "[torque]": "N*m",
    "[charge]": "C",
    "[electric_potential]": "V",
    "[resistance]": "ohm",
    "[capacitance]": "F",
    "[inductance]": "H",
    "[magnetic_flux]": "Wb",
    "[magnetic_field]": "T",
    "[magnetic_flux_density]": "T",
    "[viscosity]": "Pa*s",
    "[kinematic_viscosity]": "m**2/s",
    "[angle]": "rad",
    "[luminous_flux]": "lm",
    "[illuminance]": "lx",
}
_PLAIN = {"float": 0.5, "int": 2, "bool": False, "str": "probe"}


def _quantity(dimension: str, magnitude: float) -> Quantity | None:
    unit = dimension
    for token in sorted(_SI, key=len, reverse=True):
        unit = unit.replace(token, f"({_SI[token]})")
    if "[" in unit:
        return None
    try:
        value = Quantity(magnitude=magnitude, unit=unit or "dimensionless")
    except ValueError:
        return None
    return value if value.has_dimension(dimension) else None


def _checked_dimensions() -> dict[str, dict[str, str]]:
    """Each public function's ``param -> dimension``, from its own dimension checks."""
    found: dict[str, dict[str, str]] = {}
    for path in sorted(_ANALYSIS.glob("*.py")):
        for function in parsed_source(path).body:
            if not isinstance(function, ast.FunctionDef) or function.name.startswith("_"):
                continue
            arguments = {a.arg for a in function.args.args + function.args.kwonlyargs}
            dimensions: dict[str, str] = {}
            for call in ast.walk(function):
                if not isinstance(call, ast.Call):
                    continue
                names = [a.id for a in call.args if isinstance(a, ast.Name) and a.id in arguments]
                texts = [
                    a.value
                    for a in call.args
                    if isinstance(a, ast.Constant) and isinstance(a.value, str) and "[" in a.value
                ]
                if len(names) == 1 and len(texts) == 1:
                    dimensions[names[0]] = texts[0]
            found[function.name] = dimensions
    return found


def _baseline(function, dimensions: dict[str, str]) -> dict[str, object] | None:
    kwargs: dict[str, object] = {}
    for parameter in inspect.signature(function).parameters.values():
        if parameter.default is not inspect.Parameter.empty:
            continue
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            return None
        if parameter.name in dimensions:
            value = _quantity(dimensions[parameter.name], 1.0)
            if value is None:
                return None
            kwargs[parameter.name] = value
        elif parameter.annotation in _PLAIN:
            kwargs[parameter.name] = _PLAIN[parameter.annotation]
        else:
            return None
    return kwargs


_SCALES = (1.0, 0.1, 10.0, 0.01, 100.0, 1e-3, 1e3, 1e-6, 1e6)
_PLAIN_TRIES = (0.5, 0.1, 0.9, 2.0, 1.5, 10.0, 0.3)


def _succeeding(function, kwargs: dict[str, object], dimensions: dict[str, str]):
    """``kwargs`` if the call succeeds, else a seeded search over magnitudes for one that does.

    Ones everywhere put many functions outside a regime limit (a Reynolds number, a
    slenderness, a duty), and a function the sweep cannot call successfully is a function
    whose guards it never reaches. The seed keeps the population the same run to run.
    """
    import random

    candidates = [kwargs]
    rng = random.Random(f"guard-sweep:{function.__name__}")
    for _ in range(120):
        trial = dict(kwargs)
        for key in kwargs:
            if key in dimensions:
                trial[key] = _quantity(dimensions[key], rng.choice(_SCALES))
            elif isinstance(kwargs[key], float):
                trial[key] = rng.choice(_PLAIN_TRIES)
        candidates.append(trial)
    for candidate in candidates:
        try:
            function(**candidate)
        except Exception:  # noqa: BLE001 - a candidate the function refuses is not a baseline
            continue
        return candidate
    return None


_CANDIDATE_UNITS = (
    "m",
    "Pa",
    "N",
    "kg",
    "s",
    "K",
    "W",
    "J",
    "m**2",
    "m**3",
    "m/s",
    "Hz",
    "N*m",
    "kg/m**3",
    "Pa*s",
    "m**2/s",
    "V",
    "A",
    "ohm",
    "m**4",
    "N/m",
    "kg/s",
    "m**3/s",
    "mol",
    "J/(kg*K)",
    "W/(m*K)",
    "W/(m**2*K)",
    "F",
    "H",
    "T",
    "C",
    "lm",
    "cd",
    "mol/m**3",
    "J/mol",
    "rad/s",
    "m/s**2",
    "kg*m**2",
    "W/m**2",
    "1/m",
    "1/s",
    "Pa/m",
    "dimensionless",
)


def _discovered(function) -> dict[str, object] | None:
    """A succeeding call found by asking the function what each Quantity should be.

    Many functions hand a Quantity to a helper (or to another public function) rather than
    naming its dimension in a `_check` call the AST can read. Every refusal now names its
    parameter, so the function answers the question itself: bind each Quantity to a metre,
    and while a refusal names exactly one parameter as the wrong kind of quantity, try that
    parameter's next candidate unit.
    """
    kwargs: dict[str, object] = {}
    quantities: list[str] = []
    for parameter in inspect.signature(function).parameters.values():
        if parameter.default is not inspect.Parameter.empty:
            continue
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            return None
        if parameter.annotation in ("Quantity", "Quantity | None"):
            quantities.append(parameter.name)
            kwargs[parameter.name] = Quantity(magnitude=1.0, unit="m")
        elif parameter.annotation in _PLAIN:
            kwargs[parameter.name] = _PLAIN[parameter.annotation]
        else:
            return None
    tried = dict.fromkeys(quantities, 0)
    for _ in range(len(quantities) * len(_CANDIDATE_UNITS) + 1):
        try:
            function(**kwargs)
        except RefusalError as refusal:
            named = re.findall(r"\w+", " ".join(r.subject for r in refusal.remedies))
            if len(named) != 1 or named[0] not in tried:
                return None
            if not re.search(r"quantity|dimension|\[", str(refusal)):
                return None
            tried[named[0]] += 1
            if tried[named[0]] >= len(_CANDIDATE_UNITS):
                return None
            unit = _CANDIDATE_UNITS[tried[named[0]]]
            kwargs[named[0]] = Quantity(magnitude=1.0, unit=unit)
        except Exception:  # noqa: BLE001 - a function this cannot satisfy is left unswept
            return None
        else:
            return kwargs
    return None


# Results that are infinite by the function's own documented contract, not by accident.
_DOCUMENTED_INFINITE = {
    # The far limit of the depth of field runs to infinity when the focus reaches the
    # hyperfocal distance, and the docstring says it returns ``inf`` there.
    "depth_of_field_far_limit",
}


def _non_finite(result: object, depth: int = 0) -> bool:
    """Whether a returned value carries a NaN or an infinity anywhere a reader would see it."""
    from pydantic import BaseModel

    if depth > 4 or isinstance(result, bool):
        return False
    if isinstance(result, float):
        return not math.isfinite(result)
    if isinstance(result, Quantity):
        return not math.isfinite(result.magnitude)
    if isinstance(result, tuple | list):
        return any(_non_finite(item, depth + 1) for item in result)
    if isinstance(result, dict):
        return any(_non_finite(item, depth + 1) for item in result.values())
    if isinstance(result, BaseModel):
        return any(_non_finite(getattr(result, f), depth + 1) for f in type(result).model_fields)
    return False


def _moved(value: object, dimension: str | None, magnitude: float) -> object | None:
    if isinstance(value, Quantity):
        return Quantity(magnitude=magnitude, unit=value.unit)
    if isinstance(value, bool | str):
        return None
    if isinstance(value, int):
        return None if not math.isfinite(magnitude) else int(magnitude)
    return magnitude


def test_every_out_of_range_argument_meets_a_structured_refusal_or_a_number() -> None:
    dimensions = _checked_dimensions()
    tally: Counter[str] = Counter()
    failures: list[str] = []
    for name in sorted(analysis.__all__):
        function = getattr(analysis, name)
        if not inspect.isfunction(function) or name not in dimensions:
            continue
        kwargs = _baseline(function, dimensions[name])
        if kwargs is not None:
            kwargs = _succeeding(function, kwargs, dimensions[name])
        if kwargs is None:
            kwargs = _discovered(function)
        if kwargs is None:
            tally["baseline refused"] += 1
            continue
        tally["swept"] += 1
        parameters = set(inspect.signature(function).parameters)
        # Note `parameters` comes from the SIGNATURE, not from the arguments the binder
        # bound: a parameter with a default is absent from the call and present in the
        # function, and reading the call instead reported eight functions as naming a
        # keyword they do have.
        for argument, value in kwargs.items():
            for magnitude in (-1.0, 0.0, math.nan, math.inf):
                moved = _moved(value, dimensions[name].get(argument), magnitude)
                if moved is None:
                    continue
                label = f"{name}({argument}={magnitude})"
                try:
                    result = function(**{**kwargs, argument: moved})
                except RefusalError as refusal:
                    tally["refused"] += 1
                    named = set(re.findall(r"\w+", " ".join(r.subject for r in refusal.remedies)))
                    if not named & parameters:
                        failures.append(f"{label}: remedy names no parameter: {named}")
                    elif not math.isfinite(magnitude) and argument not in named:
                        failures.append(f"{label}: NaN refused without naming {argument}")
                    # `named & parameters` is satisfied by one right name, so three right
                    # ones hide a fourth the caller cannot pass. Every name in a list-style
                    # subject has to belong to the signature that was CALLED.
                    stray = _phantom_subject_names(refusal, parameters)
                    # Keyed as `module.function`, like the ledger: `analysis.__all__` is a
                    # flat namespace, and a bare function name there can collide.
                    qualified = f"{function.__module__.rsplit('.', 1)[-1]}.{name}"
                    if _is_unreconciled(qualified, stray):
                        failures.append(
                            f"{label}: remedy names {stray}, which {name} has no parameter "
                            f"for; a caller cannot act on a keyword that is not there"
                        )

                except Exception as slip:  # noqa: BLE001 - the class is the thing under test
                    failures.append(f"{label}: {type(slip).__name__}: {str(slip)[:80]}")
                else:
                    tally["accepted"] += 1
                    if math.isfinite(magnitude) and name not in _DOCUMENTED_INFINITE:
                        # The other half of a silent result: a finite input the function
                        # accepts and answers with NaN or infinity. A compressive mean
                        # gave Goodman an infinite safety factor this way.
                        if _non_finite(result):
                            failures.append(f"{label}: accepted, gave {result!r:.70}")
                    if not math.isfinite(magnitude):
                        failures.append(f"{label}: non-finite accepted, gave {result!r:.70}")

    # The floor goes first: a binder that stopped building calls would pass with nothing swept.
    assert tally["swept"] > 1_400, tally
    assert tally["refused"] > 10_000, tally
    assert not failures, f"{len(failures)} of {sum(tally.values())}:\n" + "\n".join(failures)


# An int slot that is not a count of parts: a ratio or an estimate that takes a fraction.
_FRACTIONAL_BY_NATURE = {
    # The flange width over the rope diameter; a drum rarely holds a whole number of wraps.
    ("drum_rope_capacity", "wraps_per_layer"),
    # A solar position partway through a day is the ordinary case.
    ("solar_declination", "day_of_year"),
    # A design-life estimate, often written 2.5e5; only its class boundaries matter.
    ("service_class_for_cycles", "load_cycles"),
}


def test_every_count_the_binder_can_call_refuses_a_fraction() -> None:
    """An int annotation enforces nothing, and 2.5 bolts passes every range guard while the
    formula interpolates between two real designs. Thirty-four count slots answered a
    fraction until units.require_count refused it; this keeps a new one from joining them.
    A count passes 2.5 only if it is listed above with the reason it is not a count."""
    accepting, probed = [], 0
    dimensions = _checked_dimensions()
    for name in sorted(analysis.__all__):
        function = getattr(analysis, name)
        if not inspect.isfunction(function):
            continue
        counts = [
            p.name
            for p in inspect.signature(function).parameters.values()
            if p.annotation in ("int", "int | None")
        ]
        if not counts:
            continue
        kwargs = None
        if name in dimensions:
            kwargs = _baseline(function, dimensions[name])
            if kwargs is not None:
                kwargs = _succeeding(function, kwargs, dimensions[name])
        if kwargs is None:
            kwargs = _discovered(function)
        if kwargs is None:
            continue
        for count in counts:
            if count not in kwargs or (name, count) in _FRACTIONAL_BY_NATURE:
                continue
            probed += 1
            try:
                function(**{**kwargs, count: 2.5})
            except ValueError:
                continue
            except Exception as crashed:  # noqa: BLE001 - reported, not swallowed
                # range(2.5) or comb(2.5, k): Python's complaint, not this library's refusal.
                accepting.append(f"{name}({count}=2.5) raised {type(crashed).__name__}")
                continue
            accepting.append(f"{name}({count}=2.5)")
    assert probed >= 60, f"only {probed} count slots were probed; the binder broke"
    assert accepting == [], f"these take a fractional count: {accepting}"


# One alternate spelling per dimension, chosen to differ from the SI the binder passes by
# a factor no rounding can hide (1000, 6.9e3, 25.4) rather than by a power of ten alone.
_ALTERNATE_UNITS = (
    "mm", "lbf", "psi", "lb", "ms", "degR", "kW", "kJ", "lbf*ft", "mm**2", "L",
    "kHz", "km/h", "g/cm**3", "inch**3", "inch**4", "mA", "kV", "kohm",
)  # fmt: skip


def _in_another_unit(value: Quantity) -> Quantity | None:
    for unit in _ALTERNATE_UNITS:
        try:
            moved = value.to(unit)
        except Exception:  # noqa: BLE001 - a unit of another dimension is simply skipped
            continue
        if str(moved.unit) != str(value.unit):
            return moved
    return None


def _same_answer(first: object, second: object) -> bool:
    if isinstance(first, Quantity) and isinstance(second, Quantity):
        first, second = first.magnitude, second.to(str(first.unit)).magnitude
    if isinstance(first, bool) or isinstance(second, bool):
        return first == second
    if isinstance(first, (int, float)) and isinstance(second, (int, float)):
        return math.isclose(first, second, rel_tol=1e-4, abs_tol=1e-12)
    return True  # a record: its fields are checked by the function-level tests


def test_every_answer_is_the_same_in_any_unit_of_the_same_quantity() -> None:
    """A unit is a spelling. shear_buckling_check_needed took h_w/t_w from raw magnitudes
    and answered False for a 1 m web over 10 mm and True for the same web in mm. This
    re-spells each quantity the binder passes in another unit of its dimension and requires
    the same answer. An argument whose re-spelled call refuses is skipped: the probe values
    sit on some functions' boundaries, where a conversion's last digit decides the side."""
    differing, compared = [], 0
    dimensions = _checked_dimensions()
    for name in sorted(analysis.__all__):
        function = getattr(analysis, name)
        if not inspect.isfunction(function):
            continue
        kwargs = None
        if name in dimensions:
            kwargs = _baseline(function, dimensions[name])
            if kwargs is not None:
                kwargs = _succeeding(function, kwargs, dimensions[name])
        if kwargs is None:
            kwargs = _discovered(function)
        if kwargs is None:
            continue
        try:
            answer = function(**kwargs)
        except ValueError:
            continue
        for argument, value in kwargs.items():
            if not isinstance(value, Quantity) or (moved := _in_another_unit(value)) is None:
                continue
            try:
                again = function(**{**kwargs, argument: moved})
            except ValueError:
                continue
            compared += 1
            if not _same_answer(answer, again):
                differing.append(f"{name}({argument}: {value} vs {moved}): {answer} vs {again}")
    assert compared >= 2000, f"only {compared} re-spelled calls compared; the binder broke"
    assert differing == [], f"these answer differently in another unit: {differing}"


def test_no_analysis_function_hands_back_a_parameters_raw_magnitude() -> None:
    """``return value.magnitude`` is in whatever unit the caller chose. Three module helpers
    did it, two of them under a docstring saying SI, and their callers compared the number
    with a threshold in MPa or divided it by another in mm: S355 written in Pa took the S460
    buckling row. The unit-invariance sweep above cannot see a threshold its probe values
    never reach, so the shape itself is refused, and so is ``return require_finite(value)``
    on a quantity, which hands back the same unconverted number. Convert first:
    ``value.to(unit)``."""
    import ast

    offenders = []
    # The whole package, not analysis/ alone: a pack, an element model or a reader that
    # handed back an unconverted number would mislead its caller the same way.
    for path in sorted(_ANALYSIS.parent.rglob("*.py")):
        for function in ast.walk(parsed_source(path)):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            arguments = function.args
            every = arguments.args + arguments.kwonlyargs + arguments.posonlyargs
            parameters = {a.arg for a in every}
            # require_finite(q) also hands back q's magnitude in q's own unit; on a float
            # parameter that is the float itself, which is fine.
            quantities = {
                a.arg
                for a in every
                if a.annotation is None
                or ast.unparse(a.annotation) not in ("float", "int", "float | None")
            }
            for node in ast.walk(function):
                if not isinstance(node, ast.Return) or node.value is None:
                    continue
                value = node.value
                if (
                    isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                    and value.func.id == "float"
                    and value.args
                ):
                    value = value.args[0]
                if (
                    isinstance(value, ast.Attribute)
                    and value.attr == "magnitude"
                    and isinstance(value.value, ast.Name)
                    and value.value.id in parameters
                ) or (
                    isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                    and value.func.id == "require_finite"
                    and value.args
                    and isinstance(value.args[0], ast.Name)
                    and value.args[0].id in quantities
                ):
                    where = path.relative_to(_ANALYSIS.parent)
                    offenders.append(f"{where}:{node.lineno} {function.name}")
    assert offenders == [], f"these return a parameter's unconverted magnitude: {offenders}"
