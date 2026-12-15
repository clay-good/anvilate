# Tasks: Material compliance

Depends on `add-product-structure` (BOM lines) and `add-interface-contracts`
(connections in contact).

## 1. Materials data

- [ ] 1.1 Polymer and elastomer records with property temperatures and creep durations,
      each value sourced
      (the MECHANISM ships, for both halves of the requirement. Creep durations were already
      there: `CreepModulusRecord` carries a curve at one temperature with its source, and
      `retention_after_creep` reads it, interpolating in log time between the points and
      refusing a temperature it does not state. Property temperatures now match it.
      `PermissibleStrainRecord` carries a resin's permissible fibre strain by temperature,
      one point per temperature the datasheet prints, and `snap_fit_strain_screen` screens a
      finger against the allowable at its declared service temperature. The spec's own
      scenario passes: a record stating 0.02 at 23 °C gives no verdict at 85 °C, and the
      result names the temperatures it does state.

      The strain is reported either way, because it is geometry and needs no material
      declaration; only the verdict waits on the record. Temperature is matched within half a
      kelvin, the same tolerance and the same reason as the creep record (296.15 K and 23 °C
      are one condition written two ways), and the two share nothing else: a temperature
      between two printed ones is NOT interpolated, where a time between two points is.
      Time under load has no transition in it; between 23 °C and 85 °C a resin can pass its
      glass transition, where the allowable drops by a step, and a straight line through the
      end points reports a value the material never has. That asymmetry is the one design
      decision here and it is written in the record's own docstring.

      **Open**: the DATA. "The materials database SHALL include records for common
      engineering plastics and elastomers" wants a bundled table, and every value in one has
      to come from a named datasheet at a named temperature. The carriers are built and the
      refusals are in place, so a grade added later is a table, not a mechanism; what it
      needs is a sourcing pass over manufacturer datasheets of the kind the bundled
      dimension tables got)
- [x] 1.2 Composite lamina records with strength basis
      (`Lamina` already carried all five strengths with a `strength_basis` required beside
      them, and `FirstPlyFailure` already printed it. What it did not do was say what the
      basis MEANT: the field was a free string, so `A`, `A-basis`, `mean`, `typical` and
      `our coupon tests` were all the same kind of thing, and a verdict reading "strengths
      on mean basis" left a reader to infer that a ratio of 1.2 was not 20% of margin.

      Now a basis is classified `A`, `B`, `mean` or `declared`, folded on case, hyphens and
      inner spaces so one declaration is one kind however a person writes it. A basis the
      vocabulary does not know is `declared`, never guessed at — reading `B-basis per NCAMP
      RP-123` as plain `B` would credit the strengths to a statistical bound nobody here has
      checked — and `declared` is never a design allowable. Only A and B are:
      `FirstPlyFailure.design_allowables` is true only where EVERY ply is on one, because the
      ratio is the minimum over the plies and the weak ply can be the one that governs, and
      `not_allowable_plies` names which ones are responsible.

      What A and B basis ARE is anchored rather than recalled: CMH-17-1G §8.3.5, read through
      NCAMP's free qualification report NCP-RP-2008-004 Rev B, whose Equations 7-8 build K_A
      on the normal deviate 2.3263 and K_B on 1.2816 — the one-sided 99th and 90th population
      percentiles. `CMH-17` was added to the citation vocabulary after checking it appears
      nowhere else in `src/`)
- [x] 1.3 Composition (CAS and fraction) and recycled fraction on material records

## 2. Substance lists

- [ ] 2.1 Consent-gated, digest-pinned fetchers for the REACH candidate list, REACH
      Annex XVII, RoHS Annex II, and the automotive declarable-substance list (terms
      recorded; nothing bundled)
      BLOCKED, 2026-12-15, with the owner's approval to download: no publisher serves
      these to a plain HTTPS client, which is what `anvilate.fetch` is. ECHA (the
      candidate list table, the restrictions page, chem.echa.europa.eu and its legal
      notice) answers 403 from an Azure WAF page that needs JavaScript; EUR-Lex answers
      202 with an empty body and `x-amzn-waf-action: challenge`; gadsl.org serves its
      Reference List (Excel) only after a registration form (name, email; valid two
      years), and its terms (gadsl.org/gadsl-terms-conditions, read that day) allow
      informational or personal use, forbid edits, and forbid selling or incorporating
      the materials into products for sale without an ACC licence. A fetcher would fail
      on first use, and a challenge is not something this library answers. What works
      today: the user downloads a list in a browser and `compliance.load_substance_list`
      reads it, pinning its SHA-256 on every hit. Open alternatives: ECHA or EUR-Lex
      opening a machine endpoint; or bundling RoHS Annex II's ten entries as cited data
      once EUR-Lex's reuse notice is read
- [x] 2.2 Per-line substance screen with article concentration and list version
      (a list is a CSV you load, pinned by its version and SHA-256; an item is one
      material, so its article and homogeneous-material concentrations are one fraction;
      CAS check digits are checked everywhere a number is matched)

## 3. Exports

- [x] 3.1 Per-part composition export; product recycled-content roll-up

## 4. Material needs and pairs

- [x] 4.1 Needs declarations (body contact, sterilization, vacuum, flammability,
      temperature) and attribute screens
- [x] 4.2 Galvanic compatibility table from public-release data, with provenance;
      environment severity; isolation clearing
      (MIL-STD-889C Table II ships with its citation; the three clause rules a separation
      alone misses are checked; 889C's Table I is a scanned image and is not transcribed,
      and which items of a product touch is still the caller's)
- [x] 4.3 A docs page for material compliance: what is screened, against which list
      version, and what remains the user's declaration
