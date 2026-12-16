"""Worked study: the lightest reducer that actually passes is heavier than the drawing.

A 16 kW, 1,500 rpm single-stage spur reducer, 20 teeth into 60, on two bearings 240 mm
apart with the pinion at 80 mm. The drawing says module 3 mm, a 28 mm pinion shaft and a
40 mm face. Three numbers, and the question a search answers is which of them the checks
are actually holding.

Screened at a required factor of 1.50, the drawing **fails**: surface pitting comes out at
1.29. Tooth bending, the contact ratio, the undercut limit, the shaft's combined stress,
its twist and its fatigue all pass, several of them comfortably, so a reader looking at the
card one entry at a time would be tempted to shave the shaft. Pitting is the entry that
decides this gearbox.

The study minimises the rotating steel — two solid gear blanks and the pinion shaft — over
the module, the shaft diameter and the face width, with the mesh screen as a cheap first
tier and the shaft statics as a second, so a design the mesh already refutes never pays for
a statics solve. The lightest design it confirms weighs 12.87 kg against the drawing's
10.06 kg: module 2.67 mm, a 24.73 mm shaft and a 68.10 mm face. Pitting lands exactly on
its limit at 1.50 and the shaft's twist close behind at 1.52, which is what a converged
answer looks like — two active constraints and no slack to trade.

Two things worth taking from it. The search buys its pitting margin with face width rather
than module, because blank mass grows with the square of the module and only the first
power of the face; the face stops at 68.10 mm, inside the 80 mm bay, because by then the
twist has become the binding check. And the honest answer to "make it lighter" was that it
has to get *heavier* first: the 10.06 kg on the drawing is not a design, it is a design
that fails pitting by 14%.

Then the housing. Each of the two designs is carried by a 10 mm steel housing whose
bores sit where its own gears put them, 40 module apart, each sized to the ISO 15 62-series
bearing that fits its shaft, and each loaded by its own design's bearing reactions. A finer
module puts the bores closer and loads them harder. Meshed three times and solved by
CalculiX, the housing's peak deflection converges to about a micron for both, against the
10 µm the study allows a bearing seat: the housing does not bind this study, which is why
it is checked on the answer rather than solved at every one of the search's points. The
housing half runs only where a solver is installed (``ANVILATE_CCX`` or ``ccx`` on the
path) and says so where one is not.

Run it directly (``python examples/reducer_mass_study.py``).
"""

from __future__ import annotations

from math import pi

from anvilate.drivetrain import (
    DriveInput,
    DriveShaft,
    DriveTrain,
    Gear,
    Mesh,
    ShaftStation,
    ShaftSupport,
    derive_flow,
    solve_shaft_statics,
)
from anvilate.explore import ObjectiveSense, StudyEvaluation, tiered_evaluator
from anvilate.geometry import build_spec
from anvilate.packs.machinery import (
    SpurGearMesh,
    TransmissionShaft,
    screen_gear_mesh,
    screen_shaft,
)
from anvilate.scorecard import Scorecard
from anvilate.search import SearchResult, SearchStudy, SearchVariable, run_search, search_diff
from anvilate.spec import parse_spec
from anvilate.standards.bearings import default_bearing_table
from anvilate.standards.materials import default_materials_db
from anvilate.units import Quantity

#: Every material number comes from the bundled record, so none of them is recalled here.
STEEL = default_materials_db().get("AISI-1045-CD")
DENSITY = STEEL.require("density").quantity.to("kg/m**3").magnitude

#: The layout the housing fixes: bearing span, the pinion's station, and the tooth counts.
SPAN = Quantity.parse("240 mm")
STATION = Quantity.parse("80 mm")
TEETH = (20, 60)
PRESSURE_ANGLE = Quantity.parse("20 degree")

#: The rating sheet's own numbers. The gear screen takes the AGMA geometry factors, the
#: allowable stresses and the derating factors from the caller by design — it rates a mesh,
#: it does not look a gear steel up — so these are declarations of this gearbox, read off
#: the drawing's rating sheet, and not something the library knows.
BENDING_GEOMETRY_FACTOR = 0.34
CONTACT_GEOMETRY_FACTOR = 0.107
ALLOWABLE_BENDING = Quantity.parse("310 MPa")
ALLOWABLE_CONTACT = Quantity.parse("1100 MPa")
DYNAMIC_FACTOR = 1.25
LOAD_DISTRIBUTION_FACTOR = 1.25

REQUIRED_FACTOR = 1.5

#: What the drawing says, and the design the search starts from.
BASE: dict[str, float] = {"module": 3.0, "diameter": 28.0, "face_width": 40.0}


def _mm(value: float) -> Quantity:
    return Quantity(magnitude=value, unit="mm")


def reducer(module: float, diameter: float) -> DriveTrain:
    """The reducer at that module: the pitch diameters are the module times the teeth.

    ``diameter`` is the pinion shaft's and does not reach the train — a shaft's diameter is
    screened, not laid out — but it is passed here so one call says which design is meant.
    """
    del diameter  # named for the reader; the train is fixed by the module alone
    shafts = tuple(
        DriveShaft(
            name=name,
            carries=(gear,),
            supports=(
                ShaftSupport(name=near, at=_mm(0.0)),
                ShaftSupport(name=far, at=SPAN),
            ),
            stations=(ShaftStation(item=gear, at=STATION),),
        )
        for name, gear, near, far in (
            ("pinion shaft", "pinion", "A", "B"),
            ("wheel shaft", "wheel", "C", "D"),
        )
    )
    return DriveTrain(
        shafts=shafts,
        gears=tuple(
            Gear(item=item, teeth=teeth, pitch_diameter=_mm(teeth * module))
            for item, teeth in zip(("pinion", "wheel"), TEETH, strict=True)
        ),
        meshes=(
            Mesh(
                name="stage",
                driver="pinion",
                driven="wheel",
                efficiency=0.98,
                source="the gearbox data sheet's declared single-stage efficiency",
                pressure_angle=PRESSURE_ANGLE,
            ),
        ),  # fmt: skip
        input=DriveInput(
            shaft="pinion shaft", speed=Quantity.parse("1500 rpm"), power=Quantity.parse("16 kW")
        ),  # fmt: skip
    )


def mass(design: dict[str, float]) -> float:
    """The rotating steel, in kg: two solid gear blanks and the pinion shaft.

    A solid blank is the honest upper bound on a gear's mass — a webbed one is lighter, by
    an amount its own drawing decides — and it is what the two gear variables move. The
    wheel shaft is not in it: nothing here screens it, and an objective that counts mass
    no check holds would be minimised by a number the study is not allowed to defend.
    """
    module, face = design["module"], design["face_width"]
    blanks = sum(pi / 4 * (teeth * module / 1000) ** 2 * (face / 1000) for teeth in TEETH)
    shaft = pi / 4 * (design["diameter"] / 1000) ** 2 * SPAN.to("m").magnitude
    return (blanks + shaft) * DENSITY


def mesh_card(design: dict[str, float]) -> Scorecard:
    """Screen the mesh at that design: tooth bending, pitting, contact ratio, undercut."""
    train = reducer(design["module"], design["diameter"])
    mesh = SpurGearMesh(
        pinion_teeth=TEETH[0],
        gear_teeth=TEETH[1],
        module=_mm(design["module"]),
        face_width=_mm(design["face_width"]),
        pressure_angle=PRESSURE_ANGLE.to("degree").magnitude,
        pinion_torque=derive_flow(train).shaft("pinion shaft").torque,
        bending_geometry_factor=BENDING_GEOMETRY_FACTOR,
        contact_geometry_factor=CONTACT_GEOMETRY_FACTOR,
        allowable_bending_stress=ALLOWABLE_BENDING,
        allowable_contact_stress=ALLOWABLE_CONTACT,
        pinion_modulus=STEEL.require("elastic_modulus").quantity,
        gear_modulus=STEEL.require("elastic_modulus").quantity,
        dynamic_factor=DYNAMIC_FACTOR,
        load_distribution_factor=LOAD_DISTRIBUTION_FACTOR,
    )
    return screen_gear_mesh(mesh, required_safety_factor=REQUIRED_FACTOR)


def shaft_card(design: dict[str, float]) -> Scorecard:
    """Screen the pinion shaft under the bending the mesh at that module hands it."""
    train = reducer(design["module"], design["diameter"])
    flow = derive_flow(train)
    statics = solve_shaft_statics(train, flow, "pinion shaft")
    assert statics.peak is not None  # a stationed gear always gives one
    shaft = TransmissionShaft(
        diameter=_mm(design["diameter"]),
        bending_moment=statics.peak.magnitude,
        torque=flow.shaft("pinion shaft").torque,
        yield_strength=STEEL.require("yield_strength").quantity,
        endurance_limit=STEEL.require("endurance_limit").quantity,
        ultimate_strength=STEEL.require("ultimate_strength").quantity,
        length=SPAN,
        shear_modulus=STEEL.shear_modulus(),
        allowable_twist=Quantity.parse("0.75 degree"),
    )
    return screen_shaft(shaft, required_safety_factor=REQUIRED_FACTOR)


def _evaluation(design: dict[str, float], card: Scorecard) -> StudyEvaluation:
    return StudyEvaluation(objectives={"mass": mass(design)}, scorecard=card)


#: The mesh first: it refutes most designs and costs no statics solve. Both tiers return
#: the objective, because a point refuted at the first tier still has to be placed.
evaluate = tiered_evaluator(
    [
        ("gear mesh", lambda design: _evaluation(dict(design), mesh_card(dict(design)))),
        ("pinion shaft", lambda design: _evaluation(dict(design), shaft_card(dict(design)))),
    ]
)

#: The face width's upper bound is the housing's gear bay, not a proportion rule; the
#: module and diameter bounds are the stock the shop cuts from.
STUDY = SearchStudy(
    name="reducer rotating mass",
    objective="mass",
    sense=ObjectiveSense.MINIMIZE,
    evaluations=1600,
    population=32,
    seed=7,
    variables=(
        SearchVariable(name="module", low=1.5, high=6.0),
        SearchVariable(name="diameter", low=18.0, high=45.0),
        SearchVariable(name="face_width", low=20.0, high=80.0),
    ),
)


def study() -> SearchResult:
    """Run the search from the drawing's own design."""
    return run_search(STUDY, evaluate, starts=[BASE])


def best_design(result: SearchResult) -> dict[str, float]:
    """The design the search confirmed, as the three numbers a drawing would carry."""
    assert result.best is not None  # a feasible design exists; the test pins that it is found
    return dict(result.points[result.best].values)


def _factor(card: Scorecard, name: str) -> float:
    entry = next(e for e in card.entries if e.name == name)
    assert entry.safety_factor is not None  # a screened entry carries one
    return entry.safety_factor


#: The study's own requirement on the housing: how far a bearing seat may move under load.
SEAT_LIMIT_MM = 0.010
HOUSING_STEEL = "ASTM-A36"


def bearing_for(diameter: float):
    """The smallest ISO 15 62-series deep-groove bearing whose bore takes the shaft."""
    table = default_bearing_table()
    fits = [table.get(d) for d in table.designations() if d.startswith("62")]
    fits = [b for b in fits if b.bore.quantity.to("mm").magnitude >= diameter]
    return min(fits, key=lambda b: b.bore.quantity.to("mm").magnitude)


def housing(design: dict[str, float]):
    """The housing that design needs: 250 x 320 x 200 mm, 10 mm walls, the pinion's bores
    (A near, B far) and the wheel's (C, D) through the two end walls, 40 module apart.

    The wheel shaft is not designed here, as the mass objective already says, so its bores
    take the pinion's bearing too. Seen from outside, each end wall's x runs the opposite
    way along y, which is why one shaft's two bores carry opposite signs.
    """
    half = 20.0 * design["module"]  # the centre distance m (20 + 60) / 2, halved
    outer = bearing_for(design["diameter"]).outer_diameter.quantity.to("mm").magnitude

    def bore(tag: str, x: float) -> dict:
        return {"tag": tag, "x": _mm(x).model_dump(), "y": _mm(-5.0).model_dump(),
                "diameter": _mm(outer).model_dump()}  # fmt: skip

    walls = [{"side": "-x", "holes": [bore("A", half), bore("C", -half)]},
             {"side": "+x", "holes": [bore("B", -half), bore("D", half)]}]  # fmt: skip
    return build_spec(parse_spec({
        "anvilate_spec": "1.3.0", "name": "reducer-housing",
        "description": "the reducer housing that design needs",
        "units": {"value": "SI", "origin": "user_stated"},
        "material": {"ref": HOUSING_STEEL}, "manufacturing": {"process": "cnc_milling"},
        "element_type": "enclosure",
        "element_params": {"name": "reducer-housing", "width": _mm(250.0).model_dump(),
                           "length": _mm(320.0).model_dump(),
                           "height": _mm(200.0).model_dump(), "wall": _mm(10.0).model_dump(),
                           "wall_holes": walls},
        "acceptance": {"tiers": ["T1_analytical"]},
    }))  # fmt: skip


def housing_card(design: dict[str, float], folder) -> Scorecard:
    """The housing under that design's bearing reactions, meshed three times and solved.

    Each reaction is put on its bore reversed, the housing standing on its clamped foot,
    and the converged peak deflection is judged against :data:`SEAT_LIMIT_MM`. A peak that
    does not converge is not judged. Raises the solver's own refusal where none is found.
    """
    from anvilate.cae import FaceLoad, SolidCase, SolidMaterial
    from anvilate.fea import convergence_study, find_solver
    from anvilate.scorecard import CheckStatus, ScorecardEntry

    solver = find_solver()
    train = reducer(design["module"], design["diameter"])
    flow = derive_flow(train)
    loads = tuple(
        FaceLoad(tag=r.support, force=(Quantity.parse("0 N"),
                                       *(Quantity(magnitude=-c.to("N").magnitude, unit="N")
                                         for c in (r.y, r.z))))
        for shaft in ("pinion shaft", "wheel shaft")
        for r in solve_shaft_statics(train, flow, shaft).reactions
    )  # fmt: skip
    record = default_materials_db().get(HOUSING_STEEL)
    steel = SolidMaterial(name=record.id, source=record.elastic_modulus.citation.source,
                          youngs_modulus=record.elastic_modulus.quantity,
                          poissons_ratio=record.poisson_ratio.value)  # fmt: skip
    study = convergence_study(housing(design), sizes_mm=(24.0, 16.0, 11.0), material=steel,
                              fixed=["bottom"], cases=[SolidCase(name="rated", loads=loads)],
                              solver=solver, folder=folder)  # fmt: skip
    peak = study.peaks["rated"]["displacement"]
    limit = SEAT_LIMIT_MM
    if peak.status != "converged":
        entry = ScorecardEntry(name="housing bore deflection", status=CheckStatus.NOT_EVALUATED,
                               detail=f"the peak deflection did not converge: {peak}")  # fmt: skip
    else:
        moved = peak.values[0]
        entry = ScorecardEntry(
            name="housing bore deflection",
            status=CheckStatus.PASS if moved <= limit else CheckStatus.FAIL,
            detail=f"peak deflection {moved * 1000:.3g} um against the study's "
                   f"{limit * 1000:g} um, converged ({peak})",
            safety_factor=limit / moved, required_safety_factor=1.0,
        )  # fmt: skip
    return Scorecard(entries=[entry])


def main() -> None:
    print("The drawing's design, screened:")
    base_cards = (mesh_card(BASE), shaft_card(BASE))
    for card in base_cards:
        for entry in card.entries:
            factor = f"{entry.safety_factor:.2f}" if entry.safety_factor else "--"
            print(f"  {entry.name:<28} {entry.status.name:<13} {factor}")
    print(f"  rotating mass {mass(BASE):.2f} kg, and the card does not pass.\n")

    result = study()
    design = best_design(result)
    print(f"Search: {len(result.points)} points, "
          f"{'locally confirmed' if result.confirmed else 'NOT locally confirmed'}.")  # fmt: skip
    print("The lightest design it confirmed:")
    for name, value in design.items():
        print(f"  {name:<12} {value:6.2f} mm  (drawing {BASE[name]:.2f} mm)")
    print(f"  rotating mass {mass(design):.2f} kg against the drawing's {mass(BASE):.2f} kg")
    print(f"  surface pitting  {_factor(mesh_card(design), 'surface pitting'):.2f}")
    print(f"  torsional twist  {_factor(shaft_card(design), 'torsional twist'):.2f}")

    import tempfile

    from anvilate.fea import SolverError

    print("\nThe housing each design needs, under its own bearing reactions:")
    for label, each in (("drawing", BASE), ("search", design)):
        try:
            with tempfile.TemporaryDirectory() as folder:
                (entry,) = housing_card(each, folder).entries
            print(f"  {label:<8} {entry.status.name:<6} {entry.detail.split(', converged')[0]}")
        except SolverError as missing:
            print(f"  no solver here, so the housing is not checked: {missing}")
            break

    print("\nAs a spec diff, which is how it reaches a document:")
    print(f"  {search_diff(result, BASE)}")
    print(
        "\nThe drawing is lighter and fails pitting; the lightest design that passes is"
        "\nheavier. The search spends its margin on face width, not module, and stops"
        "\nwhere the shaft's twist takes over."
    )


if __name__ == "__main__":
    main()
