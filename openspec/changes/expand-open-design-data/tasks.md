# Tasks: Expand open design data

## 1. Schema

- [x] 1.1 Basis field (typical / A / B / spec-minimum) on strength properties, rendered
      in reports
- [x] 1.2 Fatigue-record schema (curve parameters, conditions, specimen metadata,
      dataset provenance) — `anvilate.standards.fatigue`. Four required parts, two
      refusals, and the schema anchored against a curve the library already computes
      from the standard independently

## 2. Data packs & importers

- [x] 2.1 MIL-HDBK-5J-seeded allowables pack (curated slice; table citations;
      superseded note) — `anvilate.standards.allowables`, shipped 2026-09-02. Six records,
      106 cells, each traceable to a table number and a printed page; and eleven materials
      with a written reason the handbook has nothing for them
- [ ] 2.2 NIMS MatNavi fetch-on-first-use importer with documented registration step
- [ ] 2.3 CC-licensed fatigue dataset pack(s) with DOI provenance and license records
- [ ] 2.4 AISC shapes fetch-on-first-use importer (checksum, provenance, never bundled)
- [ ] 2.5 Bundled EN-profile open data with citations

## 3. Dataset publication

- [ ] 3.1 Standalone dataset repo/schema, versioning, contribution process
- [ ] 3.2 Anvilate consumes by pinned version; provenance records the pin

## 4. Tests & docs

- [x] 4.1 License gate: every ingested source carries a recorded compatible license or
      fetch recipe — BOTH halves now (2026-08-27). The bundled half:: every dataset under
      `standards/data` and `tolerance/data` declares name, version, source, an SPDX
      identifier on a redistributable allow-list, and an ISO retrieval date, enforced by
      `test_every_bundled_dataset_records_a_redistributable_license` with an adversary
      test beside it. The fetch half: `anvilate.fetch` implements the standards-data
      requirement the importers in 2.2/2.4 were waiting on — a `DatasetRecipe` carrying
      the URL, digest, SPDX licence and whether it is redistributable at all; consent as
      an argument rather than a default; the digest verified on download *and* on every
      read; a provenance sidecar the cache is self-describing from; and the retrieval date
      stated by the caller, since nothing in the package may read the clock. The transport
      is injectable, so the whole flow is tested offline.
- [ ] 4.2 Named-section resolution tests (offline post-fetch; bundled EN data)
- [x] 4.3 Docs: where each data class comes from, its basis, and its legal status —
      `docs/citations.md`, completed 2026-08-28. The three classes are each answered on
      that page: the **bundled** tables now by name rather than by count, in a table whose
      every cell (source, version, SPDX identifier, retrieval date) is read back out of the
      dataset blocks by `test_the_dataset_table_is_the_datasets_own_metadata` — in both
      directions, since a row for a file that no longer ships is as wrong as a shipped file
      with no row; the **fetched** class by the `anvilate.fetch` section, which states that
      what ships is the recipe and the digest and never the payload; and the **basis** by
      the allowable-basis and fatigue-survival sections, which say what a value covers and
      what refusing to answer looks like. A count was the weakest true thing the page could
      say about seventeen files — it survives a version bump, a changed licence, and one
      dataset swapped for another.

## Partially shipped 2026-08-22 — task 1.1

`AllowableBasis` (typical / specification minimum / B-basis / A-basis) on
`PropertyCitation`, `PropertyCitation.meets_basis`, `require_basis` raising
`InsufficientBasis`, the basis rendered in the provenance roll-up, and every bundled
strength classified from its own cited source with a gate that fails on a new record
without one. 8 of 17 materials carry specification minima, 9 carry typical values.

**The distinction was already in the database — as prose.** Some source strings said
"specified minimum" and some did not, so nothing could read it and a reviewer had to know
which handbook table was a mean and which was a minimum. Classifying per record rather
than in bulk found that two records citing the same book differ: Shigley's Table A-20 is
"Deterministic ASTM *Minimum* Tensile and Yield Strengths" and Table A-21 is "*Mean*
Mechanical Properties of Some Heat-Treated Steels". The classifying script was written to
FAIL on any source it could not justify, which is how the EN 755-2 record got read rather
than defaulted.

**Unclassified is not typical.** `None` satisfies no requirement, including the weakest,
so a record added without a basis fails a check that demands a minimum instead of passing
as though somebody had classified it.

2.2-2.5 need external datasets (NIMS, the AISC xlsx) with fetch recipes and license
review, and 3.x needs a separate published repo.

## Shipped 2026-08-25 — task 1.2

`FatigueRecord` carries four parts and refuses to be built without any of them: the curve,
its survival level, the specimen it was measured on, and the dataset it came from.

**`CurveSurvival` is the fatigue analogue of `AllowableBasis`, and it bites harder.**
Design curves are drawn a stated number of standard deviations of log N below the mean, so
reading the mean as the design curve hands back exactly the margin that offset was there to
provide. A mean curve asked for a design answer returns `None` rather than the mean value
with a caveat somewhere.

**The specimen is required, because that is the half tables drop.** A polished
rotating-beam curve and a welded-joint curve are both "steel fatigue data" and neither
substitutes for the other. The stress ratio R is required in particular: the difference
between R = 0 and R = −1 is the whole subject of mean-stress correction. A welded-joint
curve that is genuinely R-independent says so with a flag; declaring both a flag and an R
is refused, because guessing which was meant would put a mean-stress correction on a curve
that already includes one.

**The curve declines outside its method's scope rather than extrapolating.** The
EN 1993-1-9 curve in this schema returns nothing below 10,000 cycles, where the standard
sends you to a strain-based assessment — while the bare formula in
`anvilate.analysis.fatigue` evaluates there quite happily. That difference is asserted as
deliberate in the tests, not left to be discovered.

**The anchor is a curve computed independently.** `en1993_detail_category_curve` expresses
the standard's two branches in this schema; `weld_detail_allowable_stress_range` computes
them straight from the standard, sharing no code. They agree to 1e-12 at forty
(category, life) pairs, which is evidence a fixture written alongside the schema could
never be.

**`model_copy` is overridden**, because pydantic runs no after-validator on a copy and
`curve.model_copy(update={"segments": ...})` was one call away from building the
discontinuous curve the constructor refuses.

**Audited an hour after shipping: three silent holes in one optional field.** The cutoff
stress range was checked only for not sitting above the end of the curve. `cutoff > last`
is False for NaN, so a NaN cutoff validated and the curve then answered NaN past its last
segment — a stress range that compares False against every limit it meets, so the check
consuming it passes. Zero and negative validated for the same reason and are worse for
being plausible: a cutoff of zero says every stress range survives forever. All three are
refused now.

## Shipped 2026-09-02 — task 2.1

`mil_hdbk_5j_allowables.yaml` and `standards/allowables.py`: the room-temperature strength
allowables — F_tu, F_ty, F_cy, F_su, F_bru, F_bry — for one canonical product form of each
alloy the materials database carries that MIL-HDBK-5J covers. 2024-T3, 6061-T6, 7075-T6 and
Ti-6Al-4V annealed sheet on A- *and* B-basis; 304 and 316 annealed sheet on the
specification basis. Every cell names its table and its page.

**The values were read off the scanned pages, not out of the OCR.** The design-property
tables are printed sideways with a five-deep column header, and the text layer interleaves
the columns: an A-basis and a B-basis cell come back adjacent on one line with nothing
marking which was which. Transcribing from that would have been guessing with a citation
attached. So the transcription is what the tests are about, and three independent things
check it: the orderings a misread line breaks (yield below ultimate, ultimate shear below
tensile ultimate, both bearing allowables above the direct ones), the ordering of the basis
columns, and a second publication. Five targeted mutations were run against the gates —
including two that move A and B together so the basis-order validator cannot catch them —
and each is caught by a named test.

**B-basis is never the lower number, and that is the only check that sees a transposed
column.** Two adjacent columns swapped while reading a sideways table is the likeliest
error here, and both values are plausible strengths, so nothing else would notice. B-basis
is the weaker claim — 90% of the population exceeds it against A-basis's 99% — so it cannot
sit below the A-basis value for the same cell. The record refuses to be built that way, and
refuses on `model_copy` too.

**The second publication is the anchor.** Every A- or S-basis tensile ultimate in the pack
must sit below the value the materials database carries for the same alloy, which comes
from ASM and the alloy specifications rather than from MIL-HDBK-5J. A lower tolerance bound
above a handbook typical value is not a lower tolerance bound. A digit slipped upward is
invisible to every check inside the pack and fails this one.

**The supersession is in the citation source, not beside it.** MIL-HDBK-5J was the final
edition; the allowables are maintained today in the paid MMPDS. A `superseded_note` field
next to the value is a field a report has to know to look for. Folding it into the
`source` string means the existing provenance roll-up renders it without being taught to,
and a value cannot reach a reader without it: "MIL-HDBK-5J Table 3.7.6.0(b1), p. 3-371
[superseded — ... certification-grade work sources its values from the current MMPDS
edition] (b basis)".

**Omission is a record.** Eleven materials have no allowable here and each says why, gated
so that a material added to the database cannot quietly acquire "no allowables" as its
answer. Three of the reasons are findings rather than boilerplate. AISI 4140's only
MIL-HDBK-5J table is the heat-treat strength-level table 2.3.1.0(g2), whose own footnote d
states there is no statistical basis (T99 or T90) *or* specification basis behind its
values — the handbook offers no 4140 allowable at any basis. AISI 4340's records are
quenched-and-tempered CEVM bar at 260 ksi, a different material condition from this
database's annealed 4340. And A356.0-T6 casting allowables are indexed by a strength class
number that footnote a says is negotiated with the foundry, so there is no single value to
attach to the material and none is attached.

**The pack is consumable by the gate that already exists.** `AllowableRecord.allowable`
returns the same `QuantityProperty` the materials database yields, so `require_basis` and
`packs._guarded.design_allowable` take a MIL-HDBK-5J value with no new machinery — and
refuse the S-basis stainless record to a check demanding B-basis. What is *not* wired: no
pack screen selects an allowables record on its own. That needs a product form, a thickness
and a grain direction on the spec, which is a separate change.
