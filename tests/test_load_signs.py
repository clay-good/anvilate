"""What every public analysis function does with a negated argument, held as a census.

A load has a sign and often a meaning for it — a compressive axial force, a reversed torque,
an attractive charge — so there is no single right answer to "negate one argument", and this
is deliberately a census rather than a rule. Three findings came out of measuring it once
(seventeen material properties that accepted a negative value, eight torsion stress functions
that reported a signed peak, and a reversed-torque twist angle that was right to keep its
sign), and then the measurement had nothing holding it: the next change to a formula could
move an argument from `refused` to `signed` and no test would notice.

`docs/api/load-sign-response.txt` is that measurement, committed, and this is its gate.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent

#: The five responses the census can record. A sixth means the tool learned a new answer
#: and the page's own legend has to say what it is.
_RESPONSES = frozenset({"refused", "magnitude", "signed", "other", "shape"})

#: The floor. The binder reaches what it can reach, so a harness that broke would write a
#: short file and agree with itself; this is the only thing standing between that and a pass.
_REACHED = 3_000


def _tool():
    spec = importlib.util.spec_from_file_location(
        "audit_load_signs", _REPO / "tools" / "audit" / "load_signs.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _rows() -> dict[tuple[str, str], str]:
    page = (_REPO / "docs" / "api" / "load-sign-response.txt").read_text(encoding="utf-8")
    rows: dict[tuple[str, str], str] = {}
    for line in page.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        where, argument, response = (field.strip() for field in stripped.split("|", 2))
        rows[(where, argument)] = response
    return rows


def test_the_load_sign_census_is_what_the_library_does_today() -> None:
    """The gate. A formula whose answer starts reading a sign differently fails by name."""
    tool = _tool()
    assert tool.PAGE == _REPO / "docs" / "api" / "load-sign-response.txt"
    assert tool.PAGE.read_text(encoding="utf-8") == tool.page()
    assert tool.main(["--check"]) == 0

    rows = _rows()
    assert len(rows) >= _REACHED, (
        f"the census reached {len(rows)} arguments, under the {_REACHED} it held before; "
        "the binder has stopped reaching functions and the file is agreeing with itself"
    )
    assert set(rows.values()) <= _RESPONSES, sorted(set(rows.values()) - _RESPONSES)
    # Every response has to occur, or a kind the legend explains is a kind nothing records.
    assert _RESPONSES - {"shape"} <= set(rows.values()), sorted(
        _RESPONSES - {"shape"} - set(rows.values())
    )


def test_the_census_pins_the_answers_it_was_written_for() -> None:
    """The rows that are the reason it exists, named rather than left in a count.

    A census of 3,111 lines passes whatever it says, so the ones that carry a judgement are
    asserted here: where a sign is the answer, where it is a size, and where it is not an
    input at all. These are read off the committed page, so moving one without a reason
    fails here as well as in the regeneration above.
    """
    rows = _rows()

    # The sign IS the answer: an attractive force, a reversed twist, a negative supply.
    assert rows[("electrostatics.coulomb_force", "charge1")] == "signed"
    assert rows[("torsion.shaft_twist_angle", "torque")] == "signed"

    # The sign is a size: a peak shear stress, and a torque that squares out of a combined
    # stress. A peak of -18.9 MPa is not a stress; this is the fix that made it a magnitude.
    for function in (
        "torsion.shaft_torsional_stress",
        "torsion.rectangular_bar_torsional_stress",
        "torsion.triangular_bar_torsional_stress",
        "torsion.elliptical_bar_torsional_stress",
        "torsion.thin_closed_tube_torsional_stress",
    ):
        assert rows[(function, "torque")] == "magnitude", function
    assert rows[("torsion.shaft_von_mises_stress", "torque")] == "magnitude"

    # And the sign is not an input: a material property has no sign convention.
    for function, argument in (
        ("column.euler_critical_stress", "elastic_modulus"),
        ("column.euler_buckling_load", "elastic_modulus"),
        ("fracture.critical_crack_length", "fracture_toughness"),
        ("pressure_vessel.cylinder_axial_buckling_stress", "elastic_modulus"),
        ("gas_transport.sutherland_viscosity", "reference_viscosity"),
        ("plate.plate_buckling_stress", "elastic_modulus"),
        ("spring.leaf_spring_rate", "elastic_modulus"),
    ):
        assert rows[(function, argument)] == "refused", (function, argument)


def test_every_row_names_a_public_function_and_one_of_its_parameters() -> None:
    """A line nothing can act on is worse than no line: both halves have to resolve."""
    import inspect

    from anvilate import analysis

    public = {}
    for name in analysis.__all__:
        value = getattr(analysis, name)
        if inspect.isfunction(value):
            module = inspect.getmodule(value).__name__.split(".")[-1]
            public[f"{module}.{name}"] = set(inspect.signature(value).parameters)
    for where, argument in _rows():
        assert where in public, f"{where} is listed and is not a public analysis function"
        assert argument in public[where], f"{where} takes no {argument}"
