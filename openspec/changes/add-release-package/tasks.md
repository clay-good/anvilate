# Tasks: Release package

Depends on `add-product-structure`, `add-purchased-components`, `add-product-screening`.

## 1. Gate

- [x] 1.1 Release refusal naming every blocking path (failing card, placeholder,
      unsourced, provisional number); draft marking in all file metadata and drawings
      (part drawing sheets carry the watermark; assembly drawings take it in 5.1)

## 2. STEP

- [ ] 2.1 XCAF writer: hierarchy, product names = part numbers, unique instance names
      from paths, color per part, user-defined attributes, validation properties
      (names, instance names from paths, a color per part and validation properties are
      built; user-defined attributes are not: the bundled OCCT writer has no metadata mode)
- [x] 2.2 Per-part files `<pn>_<rev>.step`; optional external-reference assembly
      (the per-part files are built. 2026-12-15: `export_package(..., external=True)` and
      `write_product_step(..., external=True)` also write the assembly as references to one
      `<pn>_<rev>.stp` per item in `step/external/`, staged in a private folder because OCCT
      places the referenced files beside the assembly only when its path is absolute; every
      file is watermarked and the assembly is read back through its references. Two fixes
      came with it: one spec under two part numbers was ONE product in the assembly, so the
      second opened in CAD as the first; and a multi-product assembly was never byte-stable,
      because OCCT emits its per-product color and validation blocks in an order that
      changes between runs. They are now sorted by the solid each describes and renumbered)
- [ ] 2.3 Import matrix in CI on the free CAD tiers: tree depth, names, colors survive

## 3. BOM

- [x] 3.1 Indented BOM CSV and XLSX with the field list; find numbers shared with
      drawings
- [x] 3.2 Column profiles; profile schema; refusal of unknown fields
- [x] 3.3 Buy list summed across instances and exported variants

## 4. Routed outputs

- [x] 4.1 Profile-cut DXFs to shop conventions with cut list
- [x] 4.2 3MF print plate with quantities
- [x] 4.3 Machined parts: STEP and part drawing
- [x] 4.4 Driving-parameter CSVs, one column per variant

## 5. Drawings and manifest

- [x] 5.1 Assembly drawing per product node: views, exploded view, balloons, parts list
      (the exploded view lifts tiers upward; it does not follow each mate's direction)
- [x] 5.2 One PDF package
      (every assembly drawing, as vectors; machined part sheets stay HTML beside it)
- [x] 5.3 Manifest with hashes; `anvilate verify` reports altered files
- [x] 5.4 A docs page for the release package: what lands where and which tool reads it
