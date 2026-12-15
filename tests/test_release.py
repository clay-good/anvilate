"""The release package: gated on the card, a draft marked, every file hashed in a manifest."""

from __future__ import annotations

import copy
import csv
import io
import json
from pathlib import Path

import pytest

pytest.importorskip("build123d")

from anvilate._models import parse_yaml  # noqa: E402
from anvilate.drivetrain import GEAR_DATA_COLUMNS, NOT_DECLARED  # noqa: E402
from anvilate.product import Product, parse_product  # noqa: E402
from anvilate.release import ReleaseRefused, export_package, verify_package  # noqa: E402
from test_components import _record  # noqa: E402
from test_product_cards import _box, _definition, _seat  # noqa: E402

_ROOT = Path(__file__).resolve().parents[1]
_STAGE = _ROOT / "examples" / "products" / "linear_stage.product.yaml"


def _rows(path: Path) -> list[dict]:
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))


def test_a_placeholder_blocks_release_and_a_draft_is_written_marked(tmp_path):
    with pytest.raises(ReleaseRefused) as refused:
        export_package(_STAGE, tmp_path / "release", release=True)
    blockers = refused.value.blockers
    assert "linear-stage/base is a placeholder" in blockers
    assert any(b.startswith("linear-stage has the provisional part number PROV-") for b in blockers)
    assert not (tmp_path / "release").exists()
    manifest = export_package(_STAGE, tmp_path / "draft", release=False)
    assert manifest.kind == "draft" and manifest.blockers == blockers
    step = (tmp_path / "draft" / "step" / "linear-stage.step").read_text()
    assert "ANVILATE_EXPORT_STATUS=UNVALIDATED" in step and "is a placeholder" in step
    (drawing,) = [f.path for f in manifest.files if f.role == "part drawing"]
    sheet = (tmp_path / "draft" / drawing).read_text()
    assert '<meta name="ANVILATE_EXPORT_STATUS" content="UNVALIDATED">' in sheet
    assert '<p class="watermark"' in sheet and ">UNVALIDATED EXPORT" in sheet
    assert "is a placeholder" in sheet
    roles = {f.path: f.role for f in manifest.files}
    assert roles["bom.csv"] == "bom" and roles["buy.csv"] == "buy list"
    assert roles["step/linear-stage.step"] == "assembly step"


def test_the_indented_bom_carries_level_parent_and_quantity(tmp_path):
    export_package(_STAGE, tmp_path, release=False)
    rows = _rows(tmp_path / "bom.csv")
    assert list(rows[0]) == ["level", "find number", "parent part number", "part number",
                             "revision", "description", "quantity per parent",
                             "unit of measure", "material", "finish", "make/buy", "process",
                             "manufacturer", "manufacturer part number",
                             "supplier part numbers", "unit mass kg", "files"]  # fmt: skip
    rail = next(r for r in rows if r["description"] == "linear guide rail, 15 mm")
    assert (rail["level"], rail["find number"], rail["quantity per parent"]) == ("1", "2", "2")
    assert rail["make/buy"] == "buy" and rail["parent part number"].startswith("PROV-")
    plate = next(r for r in rows if r["description"] == "carriage plate")
    assert plate["material"] == "ASTM-A36" and plate["process"] == "cnc_milling"
    assert plate["files"].startswith("machined/PROV-") and plate["files"].endswith("_-.step")
    assert (tmp_path / "bom.xlsx").read_bytes()[:2] == b"PK"


def test_a_parameter_table_has_a_column_per_variant(tmp_path):
    manifest = export_package(_STAGE, tmp_path, release=False)
    assert manifest.variants == ("linear-stage-long",)
    (table,) = [f.path for f in manifest.files if f.role == "parameters"]
    rows = _rows(tmp_path / table)
    assert rows == [{"parameter": "rail_length", "unit": "mm", "linear-stage": "450",
                     "linear-stage-long": "520"}]  # fmt: skip


def _drives():
    motor = _record("motor", {"rated_torque": {"magnitude": 1.26, "unit": "N*m"}})
    bought = {"id": "motor", "identity": {"description": "motor", "source": "buy",
                                          "part_number": "M-1"},
              "component": motor.model_dump(mode="json")}  # fmt: skip
    drive = parse_product({
        "name": "drive",
        "definitions": [_definition("plate", placeholder=_box(80, 60, 8, 0.6)), bought],
        "instances": [{"name": "plate", "item": "plate"}, {"name": "motor", "item": "motor"}],
        "ground": "plate", "mates": _seat("motor", "plate"),
    })  # fmt: skip
    stage = parse_product({
        "name": "stage",
        "definitions": [_definition("base", placeholder=_box(900, 100, 10, 3.0)),
                        _definition("drive", product="drive"), copy.deepcopy(bought)],
        "instances": [{"name": "base", "item": "base"},
                      {"name": "drive", "item": "drive",
                       "pattern": {"kind": "linear", "count": 4, "direction": "x",
                                   "spacing": {"magnitude": 200, "unit": "mm"}}},
                      {"name": "spare", "item": "motor"}],
        "ground": "base",
        "mates": [*_seat("drive", "base"), *_seat("spare", "base")],
    })  # fmt: skip
    return stage, drive


def test_a_purchased_motor_is_summed_across_every_drive(tmp_path):
    stage, drive = _drives()
    export_package(stage, tmp_path, release=False, library={"drive": drive})
    (line,) = _rows(tmp_path / "buy.csv")
    assert line["designation"] == "Acme motor-1" and line["quantity"] == "5"
    assert line["supplier part numbers"] == "Distributor D-1"
    assert "stage/drive[4]/motor" in line["used at"] and "stage/spare" in line["used at"]


def test_a_released_product_is_marked_validated_and_each_part_is_named_by_number(tmp_path):
    plate = parse_yaml((_ROOT / "examples" / "parts" / "mounting_plate.spec.yaml").read_text())
    part = {"id": "plate", "spec": plate,
            "identity": {"description": "plate", "source": "make", "part_number": "100-1",
                         "revision": "B"}}  # fmt: skip
    top = {**copy.deepcopy(part), "id": "top"}
    top["identity"] = {**part["identity"], "part_number": "100-2"}
    product = parse_product({
        "name": "pair", "identity": {"description": "pair", "source": "make",
                                     "part_number": "200-1", "revision": "A"},
        "definitions": [part, top],
        "instances": [{"name": "plate", "item": "plate"}, {"name": "top", "item": "top"}],
        "ground": "plate", "mates": _seat("top", "plate"),
    })  # fmt: skip
    manifest = export_package(product, tmp_path, release=True)
    assert manifest.kind == "release" and manifest.blockers == () and manifest.revision == "A"
    paths = {f.path for f in manifest.files}
    assert {"machined/100-1_B.step", "machined/100-2_B.step", "step/pair.step"} <= paths
    # One spec under two part numbers is two products in the assembly: the top plate opened
    # in CAD as part 100-1 while the two were folded into one by their shape alone.
    import re

    assembly = (tmp_path / "step" / "pair.step").read_text(encoding="utf-8")
    assert re.findall(r"PRODUCT\('([^']*)'", assembly) == ["pair", "100-1 plate", "100-2 plate"]
    assert (
        "ANVILATE_EXPORT_STATUS=VALIDATED" in (tmp_path / "machined" / "100-1_B.step").read_text()
    )
    sheet = (tmp_path / "machined" / "100-1_B.html").read_text()
    assert '<meta name="ANVILATE_EXPORT_STATUS" content="VALIDATED">' in sheet
    assert "UNVALIDATED" not in sheet and '<p class="watermark"' in sheet


def test_a_file_edited_after_export_is_reported_by_path_and_both_hashes(tmp_path):
    manifest = export_package(_STAGE, tmp_path, release=False)
    assert verify_package(tmp_path) == ()
    listed = next(f for f in manifest.files if f.path == "bom.csv")
    (tmp_path / "bom.csv").write_text("edited\n", encoding="utf-8")
    (tmp_path / "buy.csv").unlink()
    problems = verify_package(tmp_path)
    assert f"bom.csv is altered: listed {listed.sha256}, found " in problems[0]
    assert problems[1] == "buy.csv is missing"
    assert json.loads((tmp_path / "manifest.json").read_text())["kind"] == "draft"


def test_anvilate_verify_reads_a_package_folder(tmp_path):
    from anvilate.cli import EXIT_FAILED, EXIT_OK
    from cli_output import run_cli

    export_package(_STAGE, tmp_path, release=False)
    code, out, _err = run_cli("verify", str(tmp_path))
    assert code == EXIT_OK and "every file matches the manifest" in out
    (tmp_path / "bom.csv").write_text("edited\n", encoding="utf-8")
    code, out, _err = run_cli("verify", str(tmp_path))
    assert code == EXIT_FAILED and "bom.csv is altered" in out
    code, out, _err = run_cli("verify", str(tmp_path), "--format", "json")
    document = json.loads(out)
    assert code == EXIT_FAILED and document["intact"] is False
    assert document["problems"][0].startswith("bom.csv is altered")


def _volume_and_components(path: Path) -> tuple[float, int]:
    """The assembly at ``path`` as a CAD package reads it: total solid volume and how many
    components its one root holds, each referenced file loaded from beside it."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDF import TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    document = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    XCAFApp_Application.GetApplication_s().InitDocument(document)
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.ReadFile(str(path))
    assert reader.Transfer(document)
    tool = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    roots, children = TDF_LabelSequence(), TDF_LabelSequence()
    tool.GetFreeShapes(roots)
    tool.GetComponents_s(roots.Value(1), children, False)
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(tool.GetShape_s(roots.Value(1)), props)
    return props.Mass(), children.Length()


def test_an_external_reference_assembly_is_written_on_request_and_reads_as_the_assembly(
    tmp_path, monkeypatch
):
    """With ``external``, the package also carries the assembly as references to one file
    per item, named by part number and revision: read back from another folder it is the
    same two plates as the single-file assembly, every file is watermarked, two writes are
    byte for byte the same, and nothing lands in the working directory."""
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    manifest = export_package(_pair(), tmp_path / "one", release=True, external=True)
    roles = {f.path: f.role for f in manifest.files}
    assert roles["step/external/pair.step"] == "external assembly step"
    assert {p for p, r in roles.items() if r == "referenced part step"} == {
        "step/external/100-1_B.stp", "step/external/100-2_B.stp"}  # fmt: skip
    external = tmp_path / "one" / "step" / "external"
    assert sorted(f.name for f in external.iterdir()) == ["100-1_B.stp", "100-2_B.stp",
                                                          "pair.step"]  # fmt: skip
    assert list(elsewhere.iterdir()) == []
    single = _volume_and_components(tmp_path / "one" / "step" / "pair.step")
    assert _volume_and_components(external / "pair.step") == pytest.approx(single)
    assert single[1] == 2
    for file in external.iterdir():
        assert "ANVILATE_EXPORT_STATUS=VALIDATED" in file.read_text(encoding="utf-8"), file
    again = export_package(_pair(), tmp_path / "two", release=True, external=True)
    assert [(f.path, f.sha256) for f in manifest.files] == [(f.path, f.sha256)
                                                            for f in again.files]  # fmt: skip
    assert "step/external/pair.step" not in {
        f.path for f in export_package(_pair(), tmp_path / "three", release=True).files
    }
    # Written again into the same folder at a new revision, the manifest lists the files the
    # assembly names, not the earlier revision's file still beside them.
    revised = export_package(_pair(revision="C"), tmp_path / "one", release=True, external=True)
    assert {f.path for f in revised.files if f.role == "referenced part step"} == {
        "step/external/100-1_C.stp", "step/external/100-2_B.stp"}  # fmt: skip


def test_two_items_that_would_share_a_referenced_file_are_refused(tmp_path):
    """Part numbers ``100/1`` and ``100_1`` are two numbers, and both would be written to
    ``100_1_B.stp``: the external write refuses rather than let one overwrite the other."""
    product = _pair(hole_x=5.0)
    first, second = product.definitions
    clash = product.model_copy(update={"definitions": (
        first.model_copy(update={"identity": first.identity.model_copy(
            update={"part_number": "100/1"})}),
        second.model_copy(update={"identity": second.identity.model_copy(
            update={"part_number": "100_1"})}),
    )})  # fmt: skip
    from anvilate.export.gate import ExportAuthorization
    from anvilate.product import write_product_step

    def renumbered(first_number: str, second_number: str):
        return product.model_copy(update={"definitions": (
            first.model_copy(update={"identity": first.identity.model_copy(
                update={"part_number": first_number})}),
            second.model_copy(update={"identity": second.identity.model_copy(
                update={"part_number": second_number})}),
        )})  # fmt: skip

    allowed = ExportAuthorization(validated=True)
    with pytest.raises(Exception, match="both named '100_1_B' once"):
        write_product_step(clash, tmp_path / "clash.step", external=True, authorization=allowed)
    # One letter's case apart is one file on macOS and Windows: refused the same way.
    with pytest.raises(Exception, match="both named 'AB-1_B' once"):
        write_product_step(renumbered("ab-1", "AB-1"), tmp_path / "case.step", external=True,
                           authorization=allowed)  # fmt: skip
    # A letter outside ASCII becomes `_`, as the file-name rule says, and writes.
    write_product_step(renumbered("Ä-1", "B-2"), tmp_path / "umlaut.step", external=True,
                       authorization=allowed)  # fmt: skip
    assert (tmp_path / "_-1_B.stp").exists()


def test_the_docs_page_names_every_file_the_package_writes(tmp_path):
    import re

    manifest = export_package(_STAGE, tmp_path, release=False)
    page = (_ROOT / "docs" / "release-package.md").read_text()
    first_cells = re.findall(r"^\| (`[^|]+`) \|", page, re.M)
    named = {name for cell in first_cells for name in re.findall(r"`([^`]+)`", cell)}
    shapes = {"bom.csv", "bom.xlsx", "buy.csv", "gear-data.csv", "manifest.json",
              "bom-<profile>.csv",
              "machined/<part number>_<revision>.step", ".html",
              "laser/<part number>_<revision>.dxf", "laser/cut-list.csv", "print/plate.3mf",
              "step/<part number>_<revision>.step", "step/<product>.step",
              "step/external/<product>.step", "step/external/<part number>_<revision>.stp",
              "parameters/<part number>.csv", "drawings/<part number>_<revision>.svg",
              "drawings/<part number>_<revision>-exploded.svg", "drawings/package.pdf"}  # fmt: skip
    assert named == shapes
    written = {f.path for f in manifest.files} | {"manifest.json"}
    assert {"bom.csv", "bom.xlsx", "buy.csv", "manifest.json"} <= written
    assert any(p.startswith("parameters/") for p in written)
    assert any(p.startswith("drawings/") and p.endswith(".svg") for p in written)


def _pair(hole_x: float = 0.0, revision: str = "B"):
    plate = parse_yaml((_ROOT / "examples" / "parts" / "mounting_plate.spec.yaml").read_text())
    plate["element_params"]["holes"][0]["x"] = {"magnitude": hole_x, "unit": "mm"}
    part = {"id": "plate", "spec": plate,
            "identity": {"description": "plate", "source": "make", "part_number": "100-1",
                         "revision": revision}}  # fmt: skip
    top = {
        **copy.deepcopy(part),
        "id": "top",
        "spec": parse_yaml((_ROOT / "examples" / "parts" / "mounting_plate.spec.yaml").read_text()),
    }
    top["identity"] = {**part["identity"], "part_number": "100-2", "revision": "B"}
    return parse_product({
        "name": "pair", "identity": {"description": "pair", "source": "make",
                                     "part_number": "200-1", "revision": "A"},
        "definitions": [part, top],
        "instances": [{"name": "plate", "item": "plate"}, {"name": "top", "item": "top"}],
        "ground": "plate", "mates": _seat("top", "plate"),
    })  # fmt: skip


def test_a_silent_change_cannot_be_released_under_its_old_revision(tmp_path):
    baseline = export_package(_pair(), tmp_path / "rev-a", release=True)
    plate = next(item for item in baseline.items if item.item == "plate")
    assert plate.revision == "B" and "machined/100-1_B.step" in plate.files
    with pytest.raises(ReleaseRefused) as refused:
        export_package(_pair(hole_x=5.0), tmp_path / "rev-b", release=True, baseline=baseline)
    (blocker,) = refused.value.blockers
    assert blocker == ("plate (100-1) changed under revision B: "
                       "element_params.holes[0].x.magnitude 0.0 → 5.0")  # fmt: skip
    revised = export_package(_pair(hole_x=5.0, revision="C"), tmp_path / "rev-c", release=True,
                             baseline=baseline)  # fmt: skip
    assert revised.kind == "release" and "machined/100-1_C.step" in {f.path for f in revised.files}


def test_unchanged_content_regenerates_identical_files(tmp_path):
    first = export_package(_pair(), tmp_path / "one", release=True)
    second = export_package(_pair(), tmp_path / "two", release=True, baseline=first)
    assert [(f.path, f.sha256) for f in first.files] == [(f.path, f.sha256) for f in second.files]
    assert (tmp_path / "one" / "manifest.json").read_bytes() == (
        tmp_path / "two" / "manifest.json"
    ).read_bytes()


def test_a_product_is_compared_with_its_last_release(tmp_path):
    from anvilate.changes import compare_products, compare_to_release

    baseline = export_package(_pair(), tmp_path, release=True)
    record = compare_to_release(_pair(hole_x=5.0), baseline)
    items = {item.item: item for item in record.items}
    plate = items["plate"]
    assert plate.status == "changed" and plate.changes[0].startswith("element_params.holes[0].x")
    assert plate.evidence == ("content changed under part number 100-1 revision B, as released",)
    assert "machined/100-1_B.step" in plate.affected_files and "bom.csv" in plate.affected_files
    assert items["top"].status == "unchanged" and record.mass_before_kg is None
    assert "the release records none to compare" in record.to_markdown()
    classified = compare_products(_pair(), _pair(hole_x=5.0), baseline=baseline)
    assert "machined/100-1_B.step" in {i.item: i for i in classified.items}["plate"].affected_files


def _routed_product() -> Product:
    def spec(path: str, process: str) -> dict:
        document = parse_yaml((_ROOT / path).read_text())
        document["manufacturing"] = {"process": process}
        return document

    def part(id_: str, document: dict, number: str) -> dict:
        return {"id": id_, "spec": document,
                "identity": {"description": id_, "source": "make", "part_number": number,
                             "revision": "A"}}  # fmt: skip

    return parse_product({
        "name": "routed",
        "definitions": [part("base", spec("examples/base_plate.spec.yaml", "sheet_metal"), "300-1"),
                        part("spacer", spec("examples/parts/spacer.spec.yaml", "fdm"), "300-2"),
                        part("bracket", spec("examples/parts/sheet_metal_bracket.spec.yaml",
                                             "sheet_metal"), "300-3")],
        "instances": [{"name": "base", "item": "base"},
                      {"name": "spacer", "item": "spacer",
                       "pattern": {"kind": "linear", "count": 2, "direction": "x",
                                   "spacing": {"magnitude": 40, "unit": "mm"}}},
                      {"name": "bracket", "item": "bracket"}],
        "ground": "base",
        "mates": [*_seat("spacer", "base"), *_seat("bracket", "base")],
    })  # fmt: skip


def test_made_parts_are_routed_by_their_process(tmp_path):
    import zipfile

    manifest = export_package(_routed_product(), tmp_path, release=False)
    roles = {f.path: f.role for f in manifest.files}
    assert roles["laser/300-1_A.dxf"] == "profile dxf"
    assert roles["laser/cut-list.csv"] == "cut list"
    assert roles["print/plate.3mf"] == "print plate"
    cut = {row["part number"]: row for row in _rows(tmp_path / "laser" / "cut-list.csv")}
    assert (cut["300-1"]["quantity"], cut["300-1"]["file"]) == ("1", "laser/300-1_A.dxf")
    assert cut["300-1"]["thickness mm"] == "25" and cut["300-3"]["thickness mm"] == "2"
    with zipfile.ZipFile(tmp_path / "print" / "plate.3mf") as plate:
        model = plate.read("3D/3dmodel.model").decode()
    assert model.count("<object ") == 1 and model.count('<item objectid="1"') == 2
    assert roles["laser/300-3_A.dxf"] == "profile dxf" and manifest.unrouted == ()


def test_a_part_its_process_format_cannot_express_is_named_not_dropped(tmp_path):
    product = _routed_product()
    # an angle bracket declared laser-cut has no flat profile: its STEP goes out, and it is named
    angle = parse_yaml((_ROOT / "examples" / "parts" / "angle_bracket.spec.yaml").read_text())
    angle["manufacturing"] = {"process": "sheet_metal"}
    document = product.model_dump(mode="json")
    document["definitions"][2]["spec"] = angle
    manifest = export_package(parse_product(document), tmp_path, release=False)
    assert {f.path: f.role for f in manifest.files}["step/300-3_A.step"] == "part step"
    assert manifest.unrouted[0].startswith("300-3: no profile DXF for its angle_bracket/1 pattern")


def test_a_column_profile_writes_dotted_levels_and_its_own_spellings(tmp_path):
    from anvilate.release import ColumnProfile

    profile = ColumnProfile.model_validate({
        "name": "erp", "level": "dotted", "make_buy": {"make": "M", "buy": "B"},
        "columns": [{"field": "level", "header": "LVL"},
                    {"field": "part number", "header": "ITEM"},
                    {"field": "make/buy", "header": "SRC"},
                    {"field": "quantity per parent", "header": "QTY"}],
    })  # fmt: skip
    export_package(_STAGE, tmp_path, release=False, profiles=[profile])
    profiled = _rows(tmp_path / "bom-erp.csv")
    assert list(profiled[0]) == ["LVL", "ITEM", "SRC", "QTY"]
    assert [(r["LVL"], r["SRC"]) for r in profiled] == [
        ("1", "M"),
        ("2", "B"),
        ("3", "M"),
        ("4", "B"),
    ]
    assert _rows(tmp_path / "bom.csv")[1]["make/buy"] == "buy"  # the default BOM is unchanged


def test_a_profile_naming_a_field_the_bom_does_not_carry_is_refused():
    from anvilate.release import ColumnProfile

    with pytest.raises(ValueError, match="asks for 'colour', which the BOM does not carry"):
        ColumnProfile.model_validate({"name": "x", "columns": [{"field": "colour", "header": "C"}]})


def test_each_product_node_has_a_drawing_whose_balloons_are_the_boms_find_numbers(tmp_path):
    """release-package 5.1: a drawing per product and sub-product, a sub-product one balloon
    on its parent's sheet, and every balloon a find number of the BOM at that level."""
    import re

    stage, drive = _drives()
    manifest = export_package(stage, tmp_path, release=False, library={"drive": drive})
    drawings = sorted(f.path for f in manifest.files if f.role == "assembly drawing")
    assert len(drawings) == 2  # the stage and its drive
    rows = _rows(tmp_path / "bom.csv")
    by_parent: dict[str, set[str]] = {}
    for row in rows:
        by_parent.setdefault(row["parent part number"], set()).add(row["find number"])
    for path in drawings:
        number = path.removeprefix("drawings/").rsplit("_", 1)[0]
        for sheet in (path, path.replace(".svg", "-exploded.svg")):
            svg = (tmp_path / sheet).read_text(encoding="utf-8")
            balloons = set(re.findall(r'data-balloon="([^"]+)"', svg))
            assert balloons == by_parent[number], sheet
    top = next(p for p in drawings if p.startswith(f"drawings/{rows[0]['parent part number']}_"))
    assert set(re.findall(r'data-balloon="([^"]+)"', (tmp_path / top).read_text())) == {
        "1",
        "2",
        "3",
    }


def test_the_drawings_are_gathered_into_one_pdf_marked_like_the_package(tmp_path):
    """release-package 5.2: every assembly drawing on its own page of one PDF, its
    properties carrying the export watermark."""
    from pdfminer.high_level import extract_pages
    from pdfminer.pdfdocument import PDFDocument
    from pdfminer.pdfparser import PDFParser

    stage, drive = _drives()
    manifest = export_package(stage, tmp_path, release=False, library={"drive": drive})
    roles = {f.path: f.role for f in manifest.files}
    assert roles["drawings/package.pdf"] == "drawing package"
    pdf = tmp_path / "drawings" / "package.pdf"
    sheets = [p for p, role in roles.items() if role == "assembly drawing"]
    # each node's assembled sheet and its exploded one
    assert sum(1 for _ in extract_pages(str(pdf))) == 2 * len(sheets) == 4
    with pdf.open("rb") as handle:
        (info,) = PDFDocument(PDFParser(handle)).info
    assert info["ANVILATE_EXPORT_STATUS"] == b"UNVALIDATED"
    again = export_package(stage, tmp_path / "again", release=False, library={"drive": drive})
    assert {f.path: f.sha256 for f in again.files}["drawings/package.pdf"] == {
        f.path: f.sha256 for f in manifest.files
    }["drawings/package.pdf"]


# --- the gear data block -------------------------------------------------------------------

_REDUCER = _ROOT / "examples" / "products" / "gear_reducer.product.yaml"


def test_the_package_carries_the_gear_data_block_and_prints_it_on_the_products_sheet(tmp_path):
    """Drive trains 4.3. A gear cannot be made or bought from a view that can dimension its
    bore and nothing about its teeth, so the block goes in the package and on the sheet."""
    manifest = export_package(_REDUCER, tmp_path, release=False)
    assert {f.path for f in manifest.files if f.role == "gear data"} == {"gear-data.csv"}
    rows = _rows(tmp_path / "gear-data.csv")
    assert list(rows[0]) == list(GEAR_DATA_COLUMNS)
    assert [(r["item"], r["shaft"], r["mesh"], r["role"]) for r in rows] == [
        ("p1", "input", "first-stage", "driver"),
        ("w1", "counter", "first-stage", "driven"),
        ("p2", "counter", "second-stage", "driver"),
        ("w2", "output", "second-stage", "driven"),
    ]
    # Module 3 on 18 and 36 teeth, 20 degrees declared on both meshes, and a centre distance
    # of (54 + 108)/2 = 81 mm that no mesh declares, so the row says where it came from.
    assert rows[0]["module"] == "3 mm" and rows[1]["module"] == "3 mm"
    assert rows[0]["pitch diameter"] == "54 mm" and rows[1]["pitch diameter"] == "108 mm"
    assert rows[0]["pressure angle"] == "20 deg" and rows[0]["ratio"] == "18:36"
    assert rows[0]["center distance"] == "81 mm"
    assert rows[0]["center distance basis"] == "from the pitch radii"
    # The gears are bought as stock gears not yet chosen, so what they will be cut to is not
    # declared — and the block says that rather than filling it in.
    assert rows[0]["basic rack"] == rows[0]["accuracy class"] == NOT_DECLARED

    (sheet,) = [f.path for f in manifest.files if f.role == "assembly drawing"]
    drawing = (tmp_path / sheet).read_text(encoding="utf-8")
    # The sheet draws letters, digits and a little punctuation; a comma becomes a space.
    assert "GEAR DATA" in drawing
    assert "P1 ON INPUT  DRIVER IN FIRST-STAGE" in drawing
    assert "TEETH 18  MODULE 3 MM  PITCH DIAMETER 54 MM  PRESSURE ANGLE 20 DEG" in drawing
    # The ratio keeps its colon: "18 36" is two numbers a reader has to guess the relation
    # of, so the renderer's character set has the one punctuation mark that says it.
    assert "RATIO 18:36" in drawing
    # The gears are stock spur gears not yet chosen, so the sheet names what they do not
    # declare once, together, rather than printing "not declared" seven times for each.
    assert "NOT DECLARED: HELIX ANGLE  HAND  PROFILE SHIFT  BASIC RACK" in drawing
    # The exploded sheet is the same views pulled apart; the block belongs on one of them.
    (exploded,) = [f.path for f in manifest.files if f.role == "exploded assembly drawing"]
    assert "GEAR DATA" not in (tmp_path / exploded).read_text(encoding="utf-8")


def test_a_product_with_no_drive_train_writes_no_gear_data(tmp_path):
    manifest = export_package(_STAGE, tmp_path, release=False)
    assert not [f for f in manifest.files if f.role == "gear data"]
    assert not (tmp_path / "gear-data.csv").exists()
    (sheet,) = [f.path for f in manifest.files if f.role == "assembly drawing"]
    assert "GEAR DATA" not in (tmp_path / sheet).read_text(encoding="utf-8")
