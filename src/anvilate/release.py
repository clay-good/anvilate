"""The release package: the files a product is handed over as, gated on its card.

:func:`export_package` writes a product into a folder as the files the engineer's PLM,
ERP, purchasing and CAD already read:

- ``bom.csv`` and ``bom.xlsx``, the indented BOM: level, find number, parent, part number,
  revision, description, quantity per parent, unit of measure, material, finish, make or
  buy, process, manufacturer, manufacturer part number, supplier part numbers, unit mass,
  and the line's files;
- ``buy.csv``, every purchased item once, its quantity summed across every instance and
  every variant exported, with the paths that use it;
- ``gear-data.csv``, the gear data block of a product that declares a drive train: what
  each gear is, is cut to and is inspected over, beside the mesh it runs in. The same
  block is printed on the product's own assembly sheet, because a gear cannot be made or
  bought from a view that can dimension its bore and nothing about its teeth;
- ``step/<part number>_<revision>.step`` for each catalog part, and ``step/<product>.step``
  for the assembly; on request (``external``), ``step/external/<product>.step`` as well,
  an assembly of references to ``step/external/<part number>_<revision>.stp``, one per item;
- ``parameters/<part number>.csv`` for each item that reads layout parameters: each by
  name and unit, one column per variant;
- ``manifest.json``: the product, its revision, release or draft, the card's verdict, and
  every file with its role and SHA-256. :func:`verify_package` reports any file whose
  content no longer matches.

A **release** is refused while the card fails, while an item is a placeholder, while a
component is unsourced, or while a part number is provisional, naming every blocking path.
A **draft** is written at any time, and says so: its manifest is a draft's, and every STEP
header carries the unvalidated watermark naming why it is not a release.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import ConfigDict, Field, model_validator

from ._models import EMPTY_MAP, FrozenMap, Named, StatableModel, each_one
from .drivetrain import gear_data
from .product import (
    Product,
    ProductNode,
    _placed_leaves,
    load_product,
    place_product,
    product_tree,
    resolve_variant,
    write_product_step,
)
from .refusal import RefusalError, Remedy
from .scorecard import CheckStatus

__all__ = [
    "ReleaseRefused",
    "ProfileColumn",
    "ColumnProfile",
    "ManifestFile",
    "ManifestItem",
    "Manifest",
    "release_blockers",
    "read_manifest",
    "export_package",
    "verify_package",
]

_SOURCE = "the product's card, its placeholders, its components' sources and its part numbers"
BOM_COLUMNS = (
    "level", "find number", "parent part number", "part number", "revision", "description",
    "quantity per parent", "unit of measure", "material", "finish", "make/buy", "process",
    "manufacturer", "manufacturer part number", "supplier part numbers", "unit mass kg",
    "files",
)  # fmt: skip
_BUY_COLUMNS = ("designation", "manufacturer", "supplier part numbers", "quantity", "used at")
# Spares are a separate sheet with their own provenance column, because a quantity here
# is the consequence of a declared interval rule and not of the product's structure.
_SPARES_COLUMNS = ("designation", "quantity", "used at", "derived from")


def _spares_rows(plan: Any) -> list[tuple[str, ...]]:
    """The plan's spares, each saying the arithmetic that produced its quantity."""
    return [
        (line.designation, str(line.quantity), line.used_at, line.arithmetic)
        for line in plan.spares()
    ]


class ReleaseRefused(RefusalError, ValueError):
    """A release asked for a product that cannot be released yet, naming every blocker."""

    def __init__(self, blockers: tuple[str, ...]) -> None:
        self.blockers = blockers
        super().__init__(
            "the product cannot be released: " + "; ".join(blockers)
            + ". Export a draft instead, or clear each blocker",
            remedies=(Remedy(action="clear", subject="each blocking path", source=_SOURCE),),
        )  # fmt: skip


class ProfileColumn(StatableModel):
    """One column of a profiled BOM: the BOM field it holds, under the template's header."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    field: Named
    header: Named


class ColumnProfile(StatableModel):
    """A BOM in the user's template: its columns in order, its level form, its spellings.

    ``level`` is ``integer`` (1, 2, 3) or ``dotted`` (``1.2.1``, the find numbers down the
    tree). ``make_buy`` respells ``make``, ``buy`` and ``reference`` (``{make: M, buy: B}``).
    A column naming a field the BOM does not carry is refused, naming it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Named
    columns: tuple[ProfileColumn, ...] = Field(min_length=1, max_length=len(BOM_COLUMNS))
    level: Literal["integer", "dotted"] = "integer"
    make_buy: FrozenMap[str, str] = Field(default_factory=lambda: EMPTY_MAP)

    @model_validator(mode="after")
    def _a_profile(self) -> ColumnProfile:
        for column in self.columns:
            if column.field not in BOM_COLUMNS:
                raise _refuse(f"profile '{self.name}' asks for '{column.field}', which the BOM "
                              f"does not carry; it carries {', '.join(BOM_COLUMNS)}",
                              subject="columns")  # fmt: skip
        unknown = sorted(set(self.make_buy) - {"make", "buy", "reference"})
        if unknown:
            raise _refuse(f"profile '{self.name}' respells {unknown}; make_buy respells make, "
                          "buy and reference", subject="make_buy")  # fmt: skip
        return self

    def apply(
        self, rows: Sequence[tuple[str, ...]], dotted: Sequence[str]
    ) -> tuple[tuple[str, ...], list[tuple[str, ...]]]:
        """The BOM's rows in this profile's headers, order and value forms."""
        index = {field: i for i, field in enumerate(BOM_COLUMNS)}
        cells = []
        for row, path in zip(rows, dotted, strict=True):
            out = []
            for column in self.columns:
                value = row[index[column.field]]
                if column.field == "level" and self.level == "dotted":
                    value = path
                elif column.field == "make/buy":
                    value = self.make_buy.get(value, value)
                out.append(value)
            cells.append(tuple(out))
        return tuple(column.header for column in self.columns), cells


class ManifestFile(StatableModel):
    """One file of the package: where it is, what it is for, and its digest."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: Named
    role: Named
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ManifestItem(StatableModel):
    """One item as released: its identity, its content's hash, its parameters, its files.

    ``item`` is its definition id, ``owner/id`` inside a sub-product. ``content`` is the
    digest of its definition's content (as a provisional number is); ``parameters`` its
    stated values, path by path, so a later change can be named; ``files`` every file of
    the package that contains or references it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    item: Named
    part_number: Named
    revision: str | None
    content: str = Field(pattern=r"^[0-9a-f]{64}$")
    parameters: FrozenMap[str, str] = Field(default_factory=lambda: EMPTY_MAP)
    files: tuple[str, ...] = ()


class Manifest(StatableModel):
    """What the package is: the product, release or draft, the verdict, every item and file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    product: Named
    revision: str | None
    kind: Literal["release", "draft"]
    verdict: CheckStatus
    blockers: tuple[str, ...] = ()
    # Parts whose process's format cannot express them, each with the reason.
    unrouted: tuple[str, ...] = ()
    variants: tuple[str, ...] = ()
    files: tuple[ManifestFile, ...] = Field(max_length=4096)
    items: tuple[ManifestItem, ...] = Field(default=(), max_length=1024)


def release_blockers(product: Product, placed: Any, tree: ProductNode) -> tuple[str, ...]:
    """Every reason ``product`` cannot be released, each naming its path."""
    blockers = []
    if placed.card.status is CheckStatus.FAIL:
        failing = sorted({path for path, e in placed.card.findings()
                          if e.status is CheckStatus.FAIL})  # fmt: skip
        blockers.append(f"the card fails at {', '.join(failing)}")
    blockers += [f"{body.path} is a placeholder" for body in placed.bodies if body.placeholder]
    for path, entry in placed.card.findings():
        if entry.name == "sourcing":
            blockers.append(f"{path} is unsourced")
    blockers += [
        f"{node.path} has the provisional part number {node.part_number}"
        for node in tree.walk()
        if node.provisional and node.kind != "reference"
    ]
    return tuple(blockers)


def export_package(
    source: Any,
    folder: Any,
    *,
    release: bool,
    library: Mapping[str, Product] | None = None,
    variants: bool = True,
    baseline: Manifest | None = None,
    profiles: Sequence[ColumnProfile] = (),
    plan: Any = None,
    external: bool = False,
) -> Manifest:
    """Write ``source`` (a Product, or a product document's path) into ``folder``.

    ``release`` asks for a release, refused with every blocker named while there is one;
    otherwise a draft is written. ``variants`` exports each declared variant's buy list
    and parameter columns with the base product's. ``baseline`` is the manifest of the last
    release: an item whose content changed while its part number and revision did not is a
    blocker, named with what changed. Each of ``profiles`` writes one more BOM,
    ``bom-<name>.csv``, in that profile's columns and value forms. ``plan`` is a
    :class:`~anvilate.service_life.ServiceLifePlan`; when one is given the package also
    carries ``maintenance.csv`` and ``spares.csv``, each labelled as derived from the
    plan's declared interval rules rather than from the product's own structure.
    ``external`` also writes the assembly as references to one file per item, in
    ``step/external/``; the single-file assembly is written either way.
    """
    from .export.gate import ExportAuthorization

    if isinstance(source, Product):
        product, shelf, root = source, dict(library or {}), None
    else:
        product, found = load_product(source)
        shelf, root = {**found, **dict(library or {})}, Path(source).parent
    out = Path(folder)
    placed = place_product(product, library=shelf, root=root)
    tree = product_tree(product, library=shelf)
    items = _items(product, shelf, tree)
    blockers = release_blockers(product, placed, tree)
    profiles = tuple(each_one(profiles, ColumnProfile, named="profiles"))
    if baseline is not None:
        if not isinstance(baseline, Manifest):
            raise _refuse("baseline must be the Manifest of the last release", subject="baseline")
        blockers += tuple(_unrevised(baseline, items))
    if release and blockers:
        raise ReleaseRefused(blockers)
    authorization = (
        ExportAuthorization(validated=True) if release else
        ExportAuthorization(validated=False, overridden=True,
                            blocking=blockers or ("a draft, not a release",))
    )  # fmt: skip
    out.mkdir(parents=True, exist_ok=True)
    files: list[tuple[str, str]] = []
    chosen = [(product.name, product)]
    if variants:
        chosen += [(f"{product.name}-{v.name}", resolve_variant(product, v.name))
                   for v in product.variants]  # fmt: skip
    step_files, unrouted = _route_parts(product, shelf, tree, out, authorization, files)
    leaves = _placed_leaves(product, shelf, None, root)[0]
    # Derived once and rendered twice, which is the block's own rule: the sheet and the CSV
    # are two readings of one derivation and cannot come to say different things.
    data = None if product.drive_train is None else gear_data(product.drive_train)
    _assembly_drawings(tree, leaves, out, authorization, files,
                       () if data is None else data.lines())  # fmt: skip
    rows, dotted = _bom_rows(product, shelf, tree, placed, step_files)
    _write(out, "bom.csv", _csv(BOM_COLUMNS, rows), files, "bom")
    _write(out, "bom.xlsx", _xlsx(rows), files, "bom")
    for profile in profiles:
        columns, cells = profile.apply(rows, dotted)
        _write(out, f"bom-{_safe(profile.name)}.csv", _csv(columns, cells), files, "bom")
    _write(out, "buy.csv", _csv(_BUY_COLUMNS, _buy_rows(chosen, shelf)), files, "buy list")
    if data is not None:
        _write(out, "gear-data.csv", data.to_csv(), files, "gear data")
    if plan is not None:
        # Two files and not one appended to `buy.csv`: a spare is bought because a
        # declared maintenance rule says it will be consumed, and the buy list is what
        # the product is made of. Merging them would make a policy decision look like a
        # bill of materials.
        _write(out, "maintenance.csv", plan.to_csv(), files, "maintenance plan")
        _write(out, "spares.csv", _csv(_SPARES_COLUMNS, _spares_rows(plan)), files, "spares")
    for definition_id, table in _parameter_tables(chosen).items():
        number = _safe(_number(tree, definition_id))
        _write(out, f"parameters/{number}.csv", table, files, "parameters")
    assembly = out / "step" / f"{_safe(product.name)}.step"
    assembly.parent.mkdir(parents=True, exist_ok=True)
    write_product_step(product, assembly, authorization=authorization, library=shelf, root=root)
    files.append((assembly.relative_to(out).as_posix(), "assembly step"))
    if external:
        referenced = out / "step" / "external" / f"{_safe(product.name)}.step"
        referenced.parent.mkdir(parents=True, exist_ok=True)
        write_product_step(product, referenced, authorization=authorization, library=shelf,
                           root=root, external=True)  # fmt: skip
        files.append((referenced.relative_to(out).as_posix(), "external assembly step"))
        # The files the assembly names, read from it: a folder written into before may hold
        # an earlier revision's file, which this release neither writes nor references.
        text = referenced.read_bytes().decode("utf-8", errors="replace")
        named = re.findall(r"DOCUMENT_FILE\('([^']*)'", text)
        files += [((referenced.parent / n).relative_to(out).as_posix(), "referenced part step")
                  for n in sorted(named)]  # fmt: skip
    manifest = Manifest(
        product=product.name,
        revision=product.identity.revision if product.identity is not None else None,
        kind="release" if release else "draft",
        verdict=placed.card.status,
        blockers=blockers,
        unrouted=tuple(unrouted),
        variants=tuple(name for name, _p in chosen[1:]),
        items=tuple(_with_files(item, files, product.name, step_files) for item in items),
        files=tuple(
            ManifestFile(path=p, role=role, sha256=_digest(out / p)) for p, role in sorted(files)
        ),  # fmt: skip
    )
    (out / "manifest.json").write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return manifest


def _items(
    product: Product, shelf: Mapping[str, Product], tree: ProductNode
) -> tuple[ManifestItem, ...]:
    """Every item of the product and its sub-products, with its content and parameters."""
    from .changes import _definitions, _occurrences, _parameters
    from .product import _content

    numbers = {node.path: node for node in tree.walk()}
    used = _occurrences(product, shelf)
    items = []
    for key, definition in _definitions(product, shelf).items():
        if key not in used:
            continue
        node = numbers[used[key][0]]
        items.append(ManifestItem(
            item=key, part_number=node.part_number, revision=node.revision,
            content=_content(definition, shelf),
            parameters={k: str(v) for k, v in _parameters(definition).items()},
        ))  # fmt: skip
    return tuple(items)


def _with_files(
    item: ManifestItem, files: list[tuple[str, str]], product: str, routed: Mapping[str, str]
) -> ManifestItem:
    """``item`` with every file of the package that contains or references it."""
    number = _safe(item.part_number)
    own = routed.get(item.item.rpartition("/")[2])
    shared = {"print/plate.3mf": "print/plate.3mf", "laser": "laser/cut-list.csv"}
    mine = [p for p, role in files
            if role in ("bom", "buy list") or p == f"step/{_safe(product)}.step"
            or Path(p).name.startswith(f"{number}_") or p == f"parameters/{number}.csv"
            or (own is not None and (p == own or p == shared.get(own.split("/")[0])))]  # fmt: skip
    return item.model_copy(update={"files": tuple(sorted(mine))})


def _unrevised(baseline: Manifest, items: tuple[ManifestItem, ...]) -> list[str]:
    """Each item whose content changed under the part number and revision it was released as."""
    released = {item.item: item for item in baseline.items}
    blockers = []
    for item in items:
        before = released.get(item.item)
        if before is None or before.content == item.content:
            continue
        if (before.part_number, before.revision) != (item.part_number, item.revision):
            continue
        keys = set(before.parameters) | set(item.parameters)
        changed = sorted(k for k in keys if before.parameters.get(k) != item.parameters.get(k))
        what = ", ".join(
            f"{k} {before.parameters.get(k, 'absent')} → {item.parameters.get(k, 'absent')}"
            for k in changed[:4]
        )
        blockers.append(f"{item.item} ({item.part_number}) changed under revision "
                        f"{item.revision or '-'}: {what or 'its content'}")  # fmt: skip
    return blockers


def read_manifest(folder: Any) -> Manifest:
    """The manifest of the package in ``folder``."""
    path = Path(folder) / "manifest.json"
    try:
        return Manifest.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as failure:
        raise _refuse(f"{path} cannot be read: {failure}", subject="folder") from failure


def verify_package(folder: Any) -> tuple[str, ...]:
    """Every file the package's manifest lists that is missing or no longer matches it."""
    out = Path(folder)
    manifest = read_manifest(out)
    problems = []
    for listed in manifest.files:
        path = out / listed.path
        if not path.is_file():
            problems.append(f"{listed.path} is missing")
            continue
        found = _digest(path)
        if found != listed.sha256:
            problems.append(f"{listed.path} is altered: listed {listed.sha256}, found {found}")
    return tuple(problems)


def _refuse(message: str, *, subject: str) -> RefusalError:
    return ReleaseRefusedInput(message, remedies=(Remedy(action="correct", subject=subject,
                                                         source=_SOURCE),))  # fmt: skip


class ReleaseRefusedInput(RefusalError, ValueError):
    """A package that cannot be read or written as asked."""


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in name)


def _number(tree: ProductNode, definition_id: str) -> str:
    return next((n.part_number for n in tree.walk() if n.definition == definition_id),
                definition_id)  # fmt: skip


def _write(
    out: Path, name: str, data: str | bytes, files: list[tuple[str, str]], role: str
) -> None:
    path = out / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    files.append((name, role))


def _csv(columns: tuple[str, ...], rows: list[tuple[str, ...]]) -> str:
    from .margin_of_safety import _csv_safe

    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_csv_safe(c, cell) for c, cell in zip(columns, row, strict=True)])
    return out.getvalue()


def _xlsx(rows: list[tuple[str, ...]]) -> bytes:
    from .margin_of_safety import _workbook

    numeric = {BOM_COLUMNS.index(c) for c in ("level", "quantity per parent", "unit mass kg")}
    return _workbook((("BOM", [BOM_COLUMNS, *rows], numeric),))


_PRINTED = ("fdm", "sls")
_PROFILE_CUT = ("sheet_metal",)
_MACHINED = ("cnc_milling", "cnc_turning", "grinding", "wire_edm", "reaming")
_CUT_COLUMNS = ("part number", "material", "thickness mm", "quantity", "file")


def _route_parts(
    product: Product,
    shelf: Mapping[str, Product],
    tree: ProductNode,
    out: Path,
    authorization: Any,
    files: list[tuple[str, str]],
) -> tuple[dict[str, str], list[str]]:
    """Each catalog part's files, in a folder for its declared process.

    Printed parts go on one ``print/plate.3mf``, each placed as many times as the product
    uses it; profile-cut parts get one DXF each in ``laser/`` with a cut list; machined parts
    their STEP and drawing in ``machined/``; any other process its STEP in ``step/``. A part
    the process's format cannot express is named in the second list with the reason.
    """
    from .changes import _definitions, _occurrences
    from .export.dxf import render_geometry_dxf
    from .export.threemf import render_plate_3mf
    from .geometry import GeometryError, _mesh_for_3mf, build_spec, write_step
    from .screening import screen_spec
    from .sheet import part_sheet
    from .spec import parse_spec

    written: dict[str, str] = {}
    unrouted: list[str] = []
    used = _occurrences(product, shelf)
    plate: list[tuple[str, Any, Any, int]] = []
    cut: list[tuple[str, ...]] = []
    for key, definition in _definitions(product, shelf).items():
        if definition.spec is None or key not in used or definition.id in written:
            continue
        number = _number(tree, definition.id)
        stem = f"{_safe(number)}_{_safe(definition.identity.revision or '-')}"
        spec = parse_spec(dict(definition.spec))
        built = build_spec(spec)
        process = str(spec.manufacturing.process)
        count = len(used[key])
        if process in _PRINTED:
            vertices, triangles = _mesh_for_3mf(built)
            plate.append((number, vertices, triangles, count))
            written[definition.id] = "print/plate.3mf"
            continue
        if process in _PROFILE_CUT:
            try:
                drawing = render_geometry_dxf(geometry=built, authorization=authorization)
            except (GeometryError, ValueError) as refused:
                unrouted.append(f"{number}: no profile DXF for its {built.pattern} pattern "
                                f"({refused})")  # fmt: skip
            else:
                name = f"laser/{stem}.dxf"
                _write(out, name, drawing, files, "profile dxf")
                written[definition.id] = name
                dims = dict(built.dimensions_mm)
                thickness = dims.get("thickness", dims.get("plate_thickness"))
                cut.append((number, str(spec.material.ref),
                            f"{thickness:g}" if thickness is not None else "",
                            str(count), name))  # fmt: skip
                continue
        folder = "machined" if process in _MACHINED else "step"
        path = out / folder / f"{stem}.step"
        path.parent.mkdir(parents=True, exist_ok=True)
        write_step(built, path, authorization=authorization, tolerances=spec.geometric_tolerances)
        written[definition.id] = path.relative_to(out).as_posix()
        files.append((written[definition.id], "part step"))
        if folder == "machined":
            sheet = part_sheet(spec, screen_spec(spec), authorization=authorization).html
            _write(out, f"machined/{stem}.html", sheet, files, "part drawing")
    if plate:
        _write(out, "print/plate.3mf", render_plate_3mf(objects=plate, authorization=authorization),
               files, "print plate")  # fmt: skip
    if cut:
        _write(out, "laser/cut-list.csv", _csv(_CUT_COLUMNS, cut), files, "cut list")
    return written, unrouted


def _found(node: ProductNode) -> list[tuple[int, list[ProductNode]]]:
    """Each distinct item under ``node`` with its find number, in BOM order.

    One numbering, read by the BOM and by the assembly drawing's balloons, so the two cannot
    disagree about what a number means.
    """
    grouped: dict[str, list[ProductNode]] = {}
    for child in node.children:
        grouped.setdefault(child.definition, []).append(child)
    return list(enumerate(grouped.values(), start=1))


def _assembly_drawings(
    tree: ProductNode,
    leaves: Sequence[Any],
    out: Path,
    authorization: Any,
    files: list[tuple[str, str]],
    block: Sequence[str] = (),
) -> None:
    """One assembly drawing per product node: four views, a balloon per find number, the
    parts list, and the node's part number and revision.

    A sub-product is one balloon on its parent's drawing and is detailed on its own sheet.
    A draft's drawings say it is unvalidated, as its other files do. Every sheet is also
    gathered, in tree order, into ``drawings/package.pdf``, whose properties carry the
    export watermark.

    ``block`` is the gear data block, printed under the parts list of the product's own
    sheet and of no other. The drive train is declared on the product document, so its
    gears' data belongs on the sheet of the product that declares it; repeating it on a
    sub-assembly's sheet would put a gear's tooth data on a drawing that does not show the
    gear.
    """
    from .export.svg_pdf import svgs_to_pdf
    from .projection import render_assembly

    status = (["VALIDATED"] if authorization.validated
              else ["UNVALIDATED: a draft, not a release"])  # fmt: skip
    drawn: set[str] = set()
    sheets: list[bytes] = []
    for node in tree.walk():
        # One sheet per product, however often it is placed: the first occurrence draws it.
        if node.kind != "product" or not node.children or node.definition in drawn:
            continue
        drawn.add(node.definition)
        bodies: list[tuple[str, Any, bool]] = []
        marks: list[tuple[str, int]] = []
        rows: list[str] = []
        for find, children in _found(node):
            first_body = len(bodies)
            for child in children:
                bodies += [
                    (str(find), leaf.shape, bool(leaf.placeholder))
                    for leaf in leaves
                    if leaf.kind != "reference"
                    and (leaf.path == child.path or leaf.path.startswith(child.path + "/"))
                ]
            if len(bodies) > first_body:
                marks.append((str(find), first_body))
            first = children[0]
            rows.append(f"{find}  {first.part_number}  {first.description}  x{len(children)}")
        if not bodies:
            continue
        described = (node.description if len(node.description) <= 48
                     else node.description[:47].rstrip() + "…")  # fmt: skip
        stem = f"drawings/{_safe(node.part_number)}_{_safe(node.revision or '-')}"
        for exploded in (False, True):
            svg, _height = render_assembly(
                _exploded(bodies) if exploded else bodies,
                name=f"{node.part_number} revision {node.revision or '-'}"
                + (" exploded" if exploded else ""),
                lines=[described, *status],
                parts_list=rows,
                notes=block if node.path == tree.path and not exploded else (),
                marks=marks,
                width_px=1100,
                dimensions=not exploded,
            )
            role = "exploded assembly drawing" if exploded else "assembly drawing"
            _write(out, f"{stem}{'-exploded' if exploded else ''}.svg", svg, files, role)
            sheets.append(svg)
    if sheets:
        package = svgs_to_pdf(sheets, title=f"{tree.part_number} {tree.description}",
                              metadata=authorization.metadata())  # fmt: skip
        _write(out, "drawings/package.pdf", package, files, "drawing package")


# The gap between tiers in an exploded view, as a share of the assembly's largest extent.
_EXPLODED = 0.15


def _exploded(bodies: list[tuple[str, Any, bool]]) -> list[tuple[str, Any, bool]]:
    """``bodies`` drawn apart upward: items whose bottoms sit at one height are a tier, and
    each tier is lifted one gap above the tier below it, so what stacks comes apart and what
    stands side by side stays in place. Every body of one item moves together, so a
    sub-product comes off whole."""
    from build123d import Location

    def low(shapes: list[Any]) -> float:
        return min(s.bounding_box().min.Z for s in shapes)

    everything = [shape for _label, shape, _envelope in bodies]
    size = max(
        max(tuple(s.bounding_box().max)[i] for s in everything)
        - min(tuple(s.bounding_box().min)[i] for s in everything)
        for i in range(3)
    )
    bottoms = {
        label: low([shape for name, shape, _envelope in bodies if name == label])
        for label in dict.fromkeys(label for label, _shape, _envelope in bodies)
    }
    tiers: list[float] = []
    for bottom in sorted(bottoms.values()):
        if not tiers or bottom - tiers[-1] > 1.0:  # within a millimetre is the same tier
            tiers.append(bottom)
    lift = {
        label: _EXPLODED * size * max(i for i, t in enumerate(tiers) if bottom - t >= -1.0)
        for label, bottom in bottoms.items()
    }
    return [(label, shape.moved(Location((0, 0, lift[label]))), envelope)
            for label, shape, envelope in bodies]  # fmt: skip


def _bom_rows(
    product: Product,
    shelf: Mapping[str, Product],
    tree: ProductNode,
    placed: Any,
    step_files: Mapping[str, str],
) -> tuple[list[tuple[str, ...]], list[str]]:
    """The indented BOM, each distinct item under its parent once with its quantity, and each
    line's level as a dotted path of find numbers (``1.2.1``)."""
    masses = {body.path: body.mass_kg for body in placed.bodies}
    owners: dict[str, Any] = {}
    for current in (product, *shelf.values()):
        for definition in current.definitions:
            owners.setdefault(definition.id, definition)
    rows: list[tuple[str, ...]] = []
    dotted: list[str] = []

    def walk(node: ProductNode, level: int, prefix: str) -> None:
        for find, children in _found(node):
            first = children[0]
            definition_id = first.definition
            definition = owners[definition_id]
            spec = dict(definition.spec) if definition.spec is not None else {}
            component = definition.component
            mass = masses.get(first.path)
            rows.append((
                str(level), str(find), node.part_number, first.part_number,
                first.revision or "", first.description, str(len(children)),
                component.unit_of_measure if component is not None else "each",
                str((spec.get("material") or {}).get("ref", "")), "",
                first.source.value, str((spec.get("manufacturing") or {}).get("process", "")),
                component.manufacturer if component is not None else "",
                component.part_number if component is not None else "",
                "; ".join(f"{s.supplier} {s.number}" for s in component.suppliers)
                if component is not None else "",
                f"{mass:.6g}" if mass is not None else "",
                step_files.get(definition_id, ""),
            ))  # fmt: skip
            dotted.append(f"{prefix}.{find}" if prefix else str(find))
            walk(first, level + 1, dotted[-1])

    walk(tree, 1, "")
    return rows, dotted


def _buy_rows(
    chosen: list[tuple[str, Product]], shelf: Mapping[str, Product]
) -> list[tuple[str, ...]]:
    """Every purchased item once, summed across every instance of every product exported."""
    lines: dict[str, dict[str, Any]] = {}
    for _name, product in chosen:
        definitions: dict[str, Any] = {}
        for current in (product, *shelf.values()):
            for definition in current.definitions:
                definitions.setdefault(definition.id, definition)
        for node in product_tree(product, library=shelf).walk()[1:]:
            if node.source.value != "buy":
                continue
            component = definitions[node.definition].component
            key = (f"{component.manufacturer} {component.part_number}" if component is not None
                   else node.part_number)  # fmt: skip
            line = lines.setdefault(key, {
                "manufacturer": component.manufacturer if component is not None else "",
                "suppliers": "; ".join(f"{s.supplier} {s.number}" for s in component.suppliers)
                if component is not None else "",
                "quantity": 0, "paths": [],
            })  # fmt: skip
            line["quantity"] += 1
            line["paths"].append(node.path)
    return [(key, v["manufacturer"], v["suppliers"], str(v["quantity"]), "; ".join(v["paths"]))
            for key, v in sorted(lines.items())]  # fmt: skip


def _parameter_tables(chosen: list[tuple[str, Product]]) -> dict[str, str]:
    """Per item reading layout parameters: each parameter by name, one column per product."""
    readers: dict[str, list[str]] = {}
    base = chosen[0][1]
    if base.layout is None:
        return {}
    for parameter in base.layout.parameters:
        for place in parameter.read_by:
            owner = place.partition(":")[0]
            if owner != "@layout" and parameter.name not in readers.setdefault(owner, []):
                readers[owner].append(parameter.name)
    tables = {}
    for owner, names in readers.items():
        columns = ("parameter", "unit", *(name for name, _p in chosen))
        rows = []
        for name in names:
            values = []
            unit = ""
            for _label, product in chosen:
                stated = {
                    p.name: p.value for p in (product.layout.parameters if product.layout else ())
                }
                value = stated.get(name)
                unit = unit or (value.unit if value is not None else "")
                values.append(f"{value.to(unit).magnitude:g}" if value is not None else "")
            rows.append((name, unit, *values))
        tables[owner] = _csv(columns, rows)
    return tables
