"""The worked products: each one builds, checks and exports, in CI.

They are templates an agent copies and changes, so each must place without a clash, leave
no layout parameter unread, check through the CLI, and write a STEP assembly that reads
back with one component per body. Every one rests on placeholders for what is bought or
not yet detailed, so each is not evaluated, and exports only marked unvalidated.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("build123d")

from anvilate._models import parse_yaml  # noqa: E402
from anvilate.cli import EXIT_NOT_EVALUATED  # noqa: E402
from anvilate.export.gate import ExportRefused, authorize_export  # noqa: E402
from anvilate.product import (  # noqa: E402
    parse_product,
    place_product,
    resolve_variant,
    write_product_step,
)
from anvilate.scorecard import CheckStatus  # noqa: E402
from cli_output import run_cli  # noqa: E402

_PRODUCTS = Path(__file__).resolve().parents[1] / "examples" / "products"
_NAMES = sorted(path.name for path in _PRODUCTS.glob("*.product.yaml"))


def test_the_four_the_spec_names_are_shipped():
    assert _NAMES == [
        "cart_frame.product.yaml",
        "enclosure.product.yaml",
        "gear_reducer.product.yaml",
        "linear_stage.product.yaml",
    ]


@pytest.mark.parametrize("name", _NAMES)
def test_a_worked_product_places_cleanly_and_reads_every_parameter(name):
    product = parse_product(parse_yaml((_PRODUCTS / name).read_text(encoding="utf-8")))
    placed = place_product(product)
    assert placed.interference.status is CheckStatus.PASS, placed.interference.detail
    assert placed.unused_parameters == ()
    assert placed.card.status is CheckStatus.NOT_EVALUATED  # it rests on placeholders
    assert placed.mass_rests_on and placed.center_of_mass_mm is not None


@pytest.mark.parametrize("name", _NAMES)
def test_a_worked_product_checks_at_the_shell(name):
    code, out, _err = run_cli("check", str(_PRODUCTS / name))
    assert code == EXIT_NOT_EVALUATED and ": not_evaluated" in out.splitlines()[0]


@pytest.mark.parametrize("name", _NAMES)
def test_a_worked_product_exports_one_component_per_body(name, tmp_path):
    product = parse_product(parse_yaml((_PRODUCTS / name).read_text(encoding="utf-8")))
    placed = place_product(product)
    with pytest.raises(ExportRefused):
        authorize_export(placed.card.flattened())  # placeholders are never released
    authorization = authorize_export(placed.card.flattened(), override=True)
    path = write_product_step(product, tmp_path / "product.step", authorization=authorization)
    text = path.read_text(encoding="utf-8")
    assert "ANVILATE_EXPORT_STATUS=UNVALIDATED" in text
    # one named product per item, however often it is placed, plus the assembly; the
    # writer reads the file back and refuses one whose components are not one per body
    items = {instance.item for instance in product.instances}
    assert text.count("PRODUCT('") == len(items) + 1


def test_each_occurrence_is_named_by_its_path_and_each_product_colored_apart(tmp_path):
    import re

    product = parse_product(
        parse_yaml((_PRODUCTS / "linear_stage.product.yaml").read_text(encoding="utf-8"))
    )
    placed = place_product(product)
    authorization = authorize_export(placed.card.flattened(), override=True)
    text = write_product_step(product, tmp_path / "s.step", authorization=authorization).read_text(
        encoding="utf-8"
    )
    occurrences = re.findall(r"NEXT_ASSEMBLY_USAGE_OCCURRENCE\('\d+',\s*'((?:[^']|'')*)'", text)
    where = sorted(o.rpartition(" @ ")[2] for o in occurrences)
    assert where == sorted(b.path.partition("/")[2].replace("/", ".") for b in placed.bodies)
    assert all("/" not in o for o in occurrences)
    colours = set(re.findall(r"COLOUR_RGB\('[^']*',([^)]*)\)", text))
    items = {instance.item for instance in product.instances}
    assert len(colours) == min(len(items), 8)


def test_each_products_volume_is_written_as_a_validation_property(tmp_path):
    """A CAD package reading the file can check it got the solid that was written: each
    product's volume, area and centroid go out as geometric validation properties, and the
    volumes agree with the solids read back from the same file."""
    import re

    from build123d import import_step

    product = parse_product(
        parse_yaml((_PRODUCTS / "linear_stage.product.yaml").read_text(encoding="utf-8"))
    )
    authorization = authorize_export(place_product(product).card.flattened(), override=True)
    path = write_product_step(product, tmp_path / "s.step", authorization=authorization)
    flat = re.sub(r"\s+", "", path.read_text(encoding="utf-8"))
    written = sorted(float(v) for v in re.findall(r"VOLUME_MEASURE\(([^)]*)\)", flat))
    items = {instance.item for instance in product.instances}
    assert len(written) == len(items)
    assert flat.count("'geometricvalidationproperty','centroid'") == len(items)
    read = {round(solid.volume, 1) for solid in import_step(str(path)).solids()}
    assert {round(v, 1) for v in written} == read


def test_the_long_stage_variant_still_clears_its_motor():
    stage = parse_product(parse_yaml((_PRODUCTS / "linear_stage.product.yaml").read_text()))
    placed = place_product(resolve_variant(stage, "long"))
    rail = next(b for b in placed.bodies if b.path.endswith("rail[1]"))
    assert rail.box_max_mm[0] == pytest.approx(-300 + 520)
    assert placed.interference.status is CheckStatus.PASS


def test_combine_writes_a_products_assembly_marked_unvalidated(tmp_path):
    out = tmp_path / "stage.step"
    name = str(_PRODUCTS / "linear_stage.product.yaml")
    code, _out, err = run_cli("combine", name, "--output", str(out))
    assert "Pass --unvalidated" in err and not out.exists()
    code, stdout, _err = run_cli("combine", name, "--output", str(out), "--unvalidated")
    assert code == EXIT_NOT_EVALUATED and out.exists()
    assert f"wrote {out} (UNVALIDATED)" in stdout


def test_the_reducer_is_checked_as_a_machine_and_not_as_a_pile_of_parts():
    """Drive trains 4.5. The worked reducer declares its drive train, so the numbers its
    parts are screened on are derived from one input rather than typed beside each part.

    18/36 twice is 4:1, so 1,500 rpm in is 375 rpm out — inside the 370 to 380 band the
    driven machine asks for — and 10 N·m in is 40 N·m out, which is what the output shaft's
    own spec is screened under. A different input would be refused against that spec.
    """
    from anvilate.drivetrain import derive_flow
    from anvilate.product_screening import product_screening

    product = parse_product(
        parse_yaml((_PRODUCTS / "gear_reducer.product.yaml").read_text(encoding="utf-8"))
    )
    train = product.drive_train
    assert train is not None
    flow = derive_flow(train)
    assert flow.shaft("output").speed.to("rpm").magnitude == pytest.approx(375.0)
    assert flow.shaft("output").torque.to("N*m").magnitude == pytest.approx(40.0)
    assert flow.shaft("counter").speed.to("rpm").magnitude == pytest.approx(750.0)
    # The output shaft part is screened under 40 N·m, and the train derives 40 N·m: a
    # document that disagreed with itself would not get this far.
    report = product_screening(product)
    entry = [e for e in report.entries if e.name == "output speed"]
    assert len(entry) == 1 and "375 rpm, inside" in entry[0].detail

    # And it is a real agreement, not an unread field: raise the input and the document is
    # refused, naming the value its own shaft spec would have to carry instead.
    document = parse_yaml((_PRODUCTS / "gear_reducer.product.yaml").read_text(encoding="utf-8"))
    document["drive_train"]["input"]["torque"]["magnitude"] = 12
    with pytest.raises(ValueError, match="typed with a torque of 40 N.m and the drive train"):
        product_screening(parse_product(document))


def test_the_enclosure_declares_its_hardware_and_the_screen_counts_the_tools():
    """The one worked product that names its fasteners, read end to end.

    Without this the fastener declaration would be exercised only by hand-built documents
    in the screening tests, and nothing would prove a real product file can carry it.
    """
    from anvilate.product_screening import product_screening

    path = _PRODUCTS / "enclosure.product.yaml"
    product = parse_product(parse_yaml(path.read_text(encoding="utf-8")))
    economy = product_screening(product).economy
    assert economy.fasteners == (
        ("ISO 4762 M4x12 A2-70", 8, "hex socket 3 mm"),
        ("ISO 4762 M4x20 A2-70", 4, "hex socket 3 mm"),
        ("ISO 7045 M3x6 A2-70", 4, "Phillips H1"),
    )
    # Three line items share two tools: the lid and the fan take the same hex key.
    assert economy.tools == ("Phillips H1", "hex socket 3 mm")
    assert economy.note == "16 fasteners placed, 3 distinct, taking 2 different tools"


def test_the_other_worked_products_declare_no_hardware_and_say_so():
    from anvilate.product_screening import product_screening

    for name in _NAMES:
        if name == "enclosure.product.yaml":
            continue
        product = parse_product(parse_yaml((_PRODUCTS / name).read_text(encoding="utf-8")))
        economy = product_screening(product).economy
        assert economy.fasteners == () and economy.tools == ()
        assert "no fastener hardware is declared" in economy.note
