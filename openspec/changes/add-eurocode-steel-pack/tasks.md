# Tasks: Eurocode 3 steel pack

Depends on `add-standards-effectivity` (design basis and edition) and
`expand-open-design-data` (European profile geometry). Reuses the structural pack in
`src/anvilate/packs/structural.py` where limit states are shared.

## 1. Basis and data

- [ ] 1.1 Read EN 1993-1-1:2005+A1:2014 and EN 1993-1-1:2022; record each clause the pack
      cites with its edition ("anchor before implementing")
      (the 2005+A1:2014 generation is read, from the European Commission JRC report that
      reproduces Table 5.2 with its clause numbers; see design.md. **EN 1993-1-1:2022 could
      not be read from here**, so nothing claims to answer it and 2.5 waits with it)
- [x] 1.2 Nationally determined parameters as typed inputs with bundled recommended values
      and cited user override
      (`NationalParameter`, `NationallyDeterminedParameter` and `NationalAnnex` in
      `en1993_resistance`; `recommended_annex()` bundles γ_M0 = 1,00, γ_M1 = 1,00,
      γ_M2 = 1,25, λ_LT,0 ≤ 0,40 and β ≥ 0,75 with the citation they were read from, and
      `national_annex` overrides any of them with a member state's, each needing its own
      clause. A γ below 1 is refused; a value outside a recommended bound is reported by
      `outside_recommendation` rather than refused, since an annex may choose outside.
      Nothing defaults to an annex: the resistances still take their factors explicitly)
- [x] 1.3 Steel grade records S235 to S460 by thickness range, cited to the product standard
      (`anvilate.standards.steel_grades`: `SteelGrade` and `default_steel_grade_table` over a
      bundled `en_steel_grades.yaml` of EN 1993-1-1 Table 3.1's nominal f_y/f_u for the
      hot-rolled structural grades S235-S460 (EN 10025-2/-3/-4), each with its two thickness
      bands (≤40 mm and 40-80 mm). `grade.strength(thickness)` returns the (f_y, f_u) of the
      band the element falls in — a 60 mm S355 yields at 335 MPa, not 355 — and refuses a
      thickness beyond 80 mm (Table 3.1's range) rather than guessing. `S355`, `s355nl` and
      `S460 ML` all resolve (the L sub-grades share the strengths). Read from
      eurocodeapplied.com's reproduction of Table 3.1; a test holds every grade to both bands.
      Not carried: weathering (W), quenched (Q) and hollow-section (H) grades, which Table 3.1
      also lists but members rarely take; and the wiring that would have the beam screen read
      the table from a declared grade rather than taking f_y as an argument)
- [x] 1.4 European profiles through the open-geometry importer; properties computed
      (IPE, HEA, HEB and HEM — 90 profiles — resolve offline from the bundled table at
      dataset v0.2.0, with properties computed and the root fillets included in W_pl. HEB and
      HEM were read 2026-12-01 from eurocodeapplied.com's EN 10365 table, the same
      tabulation the pack already cites for IPE; each row's computed A and I_y land within
      0.03% of the tabulation's own, which the property gate in `test_profiles.py` holds them
      to. `HE 300 B`/`HE 300 M` resolve to `HEB 300`/`HEM 300`, and every I-shape exports as
      `IfcIShapeProfileDef`. The beam card records the table's source and version via
      `ProfileTable.source_note()`, stated on the section-class entry.
      Hollow sections DO resolve: CHS, SHS and RHS come from `en_hollow_sections.yaml` at
      dataset v0.3.0 (`RHS 150x100x6.3`, the designation the table prints).
      UPE 120-400 and UPN 100-400 now carry their published single-channel properties --
      both second moments, both elastic moduli, A_vz, I_t, I_w and the centroid offset,
      read 2026-12-08 from Stahlwerk Thueringen's Verkaufsprogramm Edition 12 (2026) and
      checked against three identities the tables themselves do not store. Two printed UPN
      figures disagree with their own rows and are recorded with the arithmetic and a second
      publisher's agreement, not averaged away. The tabulated radius is the manufacturer's,
      which its own footnote says EN 10365 does not specify, so it carries that condition. They still do not `resolve_profile`, and
      that is deliberate: `EnChannel.section` refuses, because a moment in the plane of a
      channel's centroid twists it and a section object built from these properties would
      be screened for bending alone. The source says the same from the other end -- its
      plastic modulus is a PAIRED section's, so none is bundled. What is left for a channel
      screen is the torsion, not the properties.
      EVERY CHANNEL SIZE NOW CARRIES PROPERTIES, at dataset v0.4.0. Stahlwerk tabulates
      UPE 120-400 and UPN 100-400 except UPN 380, a size EN 10365 lists and it does not
      roll; the six it misses -- UPE 80, UPE 100, UPN 50, UPN 65, UPN 80, UPN 380 -- read
      theirs 2026-12-09 from ArcelorMittal's Orange Book UPE and UPN tables (2023-11-08 and
      2023-11-09) and cite the table of their own family. They carry six properties, not
      nine, under one rule: a column comes only if the sizes both publications tabulate
      confirm it. 200 of 220 shared UPN cells agree within 1% and 162 of 168 shared UPE
      cells, and in BOTH families the cells that disagree are the same two columns. W_el.z
      is printed to whole cm^3 and its own I_z denies it by up to 6%. The "Distance e0"
      column is NOT the centroid offset: it runs 8-19% above the other publisher's centroid,
      the arithmetic picks the other publisher, and the source's footnote says it is the
      distance from the CENTRE of the web to the shear centre. So e0 is carried as the new
      `shear_centre_offset` field on all 32 sizes it covers -- the input a channel's torsion
      needs -- with its own datum stated in its citation. A_vz stays absent for those six.
      Channels still do not `resolve_profile`, which is the deliberate decision recorded
      above, so 1.4's remaining work was the DATA, and the data is complete.
      EQUAL ANGLES DO RESOLVE: `en_equal_angles.yaml` v0.1.0 bundles 192 rolled sizes,
      L 25x25x3 to L 300x300x35, read 2026-12-09 from ArcelorMittal's Orange Book equal-leg
      angle table (Eurocode 3 - UK National Annex, dated 2023-11-07), every property
      published -- both radii, A, c, I_y, I_u, I_v, W_el.y and I_T -- because a sharp-cornered
      model of these sections reads the geometric second moment 0.5% to 4.7% HIGH on all 192.
      `L 200x200x16` is read from British Steel's EA datasheet instead: the Orange Book's
      I_y = 2,430 cm^4 contradicts its own i_y, W_el.y and principal moments, which all give
      ~2,345, and British Steel prints a self-consistent 2,342. Three identities gate every
      row (I_u + I_v = 2*I_y, W_el.y = I_y/(h - c), i = sqrt(I/A)); two printed masses
      disagree with their own areas and are named.
      UNEQUAL ANGLES DO RESOLVE TOO: `en_unequal_angles.yaml` v0.1.0 bundles 35 rolled
      sizes, L 100x65x7 to L 250x90x16 -- 32 from the Orange Book's unequal-leg table
      (2023-11-08) plus L 200x150x12/15/18, which only British Steel rolls and which cite it
      in their own rows. The published tan(alpha) is the point: an unequal angle's principal
      axes are neither leg nor diagonal, and a sharp-cornered model reads tan(alpha) up to
      3.1% high and I_v up to 4.4% high on 34 of the 35 while holding I_y to 1.1%. All 45
      cells the two publishers both print agree within 0.6%. No radius of gyration is
      bundled: 47 of 128 printed i cells miss sqrt(I/A) by more than their printed precision
      allows, so the section computes them. Back-to-back pairs are an assembly, not here.
      The British universal sections DO resolve now, at dataset v0.2.0 for both tables: 83
      of 91 UB and 33 of 41 UC sizes carry the root radius EN 10365 does not specify, read
      2026-12-08 from British Steel's own dimensions-and-properties datasheet of 2026-07-20
      and cited to it. The bundled dimensions plus that radius reproduce the datasheet's own
      I_y and I_z to the last digit it prints in 225 of 232 comparisons, the other seven
      being the two deepest UB families, where the two publishers' depths differ by 0.1 to
      0.3 mm. A universal section carries its TABULATED area, not the geometry's: for a
      dozen sizes the nominal dimensions plus four fillets come out up to 2.2% heavy
      (UC 254x254x73: 95.2 against 93.1 cm^2) and there the geometry disagrees with the
      mass, so `RolledProfile.tabulated_area` overrides it and the continental profiles,
      which carry none, are untouched. `UB 457x191x82` and `UC 254x254x73` screen as
      `eurocode_beam` and `eurocode_column`; the 16 sizes with no bundled radius refuse
      naming `element_params.profile` rather than guess a fillet.)

## 2. Members (EN 1993-1-1)

- [x] 2.1 Cross-section classification
      (`anvilate.analysis.en1993_classification`: Table 5.2 in full — internal parts,
      outstand flanges, angles and tubular sections, the combined branches on α and ψ, and
      a rolled I-section's web and flange under clause 5.5.2(6). α, ψ and k_σ are refused
      rather than defaulted, and an outstand has no bending-only column because the table
      gives it none. Anchored on the report's two worked classifications down to their
      intermediate ratios)
- [x] 2.2 Cross-section resistance: tension, compression, bending, shear, interactions
      (`anvilate.analysis.en1993_resistance`: §6.2.3 to §6.2.6 plus the §6.2.8 shear
      reduction, §6.2.9.1's axial reduction with its a ≤ 0,5 cap and §6.2.9's biaxial sum.
      Partial factors are arguments with no default until 1.2 types them. Anchored on four
      published results, with the source's own Eq. (1.27) typo recorded and recovered from
      its Eq. (1.28). §6.2.9.1(4)'s second condition is not implemented: the source does not
      state it)
- [x] 2.3 Flexural buckling by the cited curves; lateral-torsional buckling
      (`anvilate.analysis.en1993_buckling`: the five curves and their α, λ̄, χ, N_b,Rd, both
      lateral-torsional methods and both curve-selection tables, and the alternative
      method's second cap at 1/λ̄_LT². N_cr reuses `column.euler_buckling_load`; M_cr is
      declared because EN 1993-1-1 does not give it. Anchored on a worked column and the
      same beam worked at two critical moments)
- [x] 2.4 Bending and axial interaction by the declared method
      (`en1993_interaction`: §6.3.3's two inequalities (Eqs. 6.61 and 6.62) and Annex B
      (Method 2)'s factors for them. `InteractionMethod` is a required argument with no
      default — Annex A and Annex B are alternatives that disagree, so Method 1 refuses
      rather than answering under its own name with the other's numbers. So is
      `TorsionalSusceptibility`, which turns on restraint rather than on the section.
      k_yy's bound is a **ceiling** and k_zy's a **floor**; they coincide at a slenderness
      of 1,0. Refuses a minor-axis moment (k_yz and k_zz not carried, and dropping the term
      would make both sides smaller), classes 3 and 4, and k_zy below λ̄_z = 0,4 where
      Table B.2 branches and the source never prints it. Both of the report's worked
      beam-columns replay exactly, one on each Annex B table, and they are governed about
      **different axes** — the column about z, the hollow section about y.
      One figure of the source's does not reproduce and is recorded rather than matched:
      it prints k_zy's unbounded value as 0,966 and its floor as 0,947, where its own
      printed inputs give 0,9646 and 0,9660. The governing k_zy is 0,966 either way, so
      the example's conclusion stands; the two intermediates are asserted nowhere.
      **Extended since:** the minor-axis factors k_zz and k_yz are now carried for class 1/2
      (SCI P364 Example 11, a biaxial member), so a minor-axis moment no longer refuses there.
      And k_yy and k_zy are now carried for **classes 3 and 4** — Annex B's elastic column,
      `k_yy = C_my·[1 + 0,6·λ̄_y·n_y] ≤ C_my·(1 + 0,6·n_y)` and k_zy with half the numerator —
      read from SCI P364 Example 12 (a class 3 member) and held to its printed k_yy = 0,99,
      k_zy = 0,93, with the two inequalities closing at 0,70 and 0,88. Still refused:
      k_zz/k_yz for class 3/4 (no biaxial class-3 example), and k_zy below λ̄_z = 0,4. The
      **pack's §6.3.3 screen now carries class 3** major-axis beam-columns, taking M_y,Rk on
      the elastic modulus W_el,y (§6.2.5(2)); a class 3 member with a minor-axis moment, and
      any class 4 member, are reported not evaluated)
- [x] 2.5 Edition differences registered where the two generations diverge
      (nine entries at dataset v0.2.0, covering every clause the pack pins except one. No
      publisher issues a clause-by-clause comparison of EN 1993-1-1:2005+A1:2014 and
      EN 1993-1-1:2022 -- the standard's own foreword lists ten changes and names no
      clause, and the sub-clause mapping below 8.3 is only in the paid document -- so each
      entry stands on two free legs: the 2022 clause number from the standard's own
      contents list, in the publisher's free preview, and the renumbering that moves it,
      which is not arithmetic on a guess (sections 2 and 3 were inserted, "leading to a
      renumbering of the following sections by 2", and the contents list then shows each
      sub-clause under its old title at the new number). 5.5.2->7.5.2, 6.2.3->8.2.3,
      6.2.5->8.2.5, 6.2.6->8.2.6, 6.3.1->8.3.1, 6.3.2->8.3.2 with 6.3.2.2 and 6.3.2.3
      their own rows, 6.3.3->8.3.3. Every row is `revised` and none is `renumbered`: that
      kind carries the publisher's statement that the text came across unchanged, and
      nothing free says that here. Where a row carries a figure it names the document that
      printed it, and for the classification limits (33/38/42 -> 28/34/38 epsilon in
      uniform compression) that document is prEN 1993-1-1:2020, the DRAFT, which the entry
      says. 6.2.4 is pinned by the pack and registered nowhere, because nothing free says
      anything about it, so it gets the registry's own answer. Two mechanisms were as wide
      as one publisher and are not now: the clause grammar wanted a chapter letter, so
      every Eurocode citation was told no difference is registered, and the key and
      rendering hardcoded AISC's hyphen where a Eurocode's edition is a colon suffix.
      1.1's note stands: the 2022 text itself is still not read, so no check answers it)

## 3. Joints (EN 1993-1-8)

- [ ] 3.1 Read EN 1993-1-8:2005 and EN 1993-1-8:2024; record clauses and editions
- [x] 3.2 Bolted connections by category; slip resistance from a declared slip factor
      (`en1993_bolts`: Table 3.2's five categories with the different set of checks each
      requires, both strength tables (3.1 and 3.4), shear/bearing/tension/punching with the
      asymmetric combined check, and slip resistance from a declared μ — the friction
      SURFACE's class, not the bolt's — with k_s by hole type and the 0,8 tension relief.
      `BoltCategory` has no default: a connection has no resistance until its category is
      named, and category C does not require the shear check that B does.
      Three internal contradictions in the source are recorded rather than smoothed: it
      takes α_v = 0,6 for a class 6.8 bolt where its own Table 3.4 gives 0,5 (this pack
      follows the table, so 117,6 kN against the example's 141,1); it prints α_b's
      denominator as 360 while computing with 510; and its inner-bolt k_1 differs between
      its table and its example by a factor of five, so **inner-bolt k_1 refuses** rather
      than guessing. α_b and k_1 themselves replay exactly: 0,606, 0,811 and 2,5.
      Not carried: the group-of-fasteners rule and the long-joint reduction, which need a
      bolt layout this module does not model)
- [x] 3.3 Fillet welds by the directional and simplified methods, declared
      (`en1993_welds`: `FilletWeldMethod` has no default, and an undeclared method refuses
      naming both. Both methods read the same three throat stresses. β_w is Table 4.1's, and
      grades above it refuse. The 0,9 that stopped this task is settled by two sources that
      print it, one of them naming the clause; see design.md. Gresnigt's Table 1 replays for
      every grade up to S460 except S420's full-strength throat, which does not follow from
      its own column and is recorded. No source works a number through the 0,9 inequality.
      Not carried, because no source for them has been read: minimum throat, minimum and
      effective length, and β_Lw. The card-level half of the spec, a weld entry that is not
      evaluated when no method is declared, belongs to 4.3's screens)

## 4. Proof

- [x] 4.1 Golden tests from published worked examples, re-derived, per edition
      (`tests/test_en1993_golden.py`: 32 published figures from the JRC report, each row
      naming its section and held to the number of decimals that section prints — the band
      is derived from the printed precision, not written down, so it cannot be widened to
      make a row pass. A meta-test exercises that. Covers all three modules, with a floor
      per module. **One edition only**: every row is the 2005 edition, because the 2022
      edition is behind 1.1's blocker — the JRC report predates it and no public document
      reproduces its clauses. The per-edition half of this task is open with 1.1.
      Also records what the corpus does *not* prove: two decimals of χ cannot resolve the
      imperfection factor to the two decimals its own table publishes, so the curve
      constants are pinned by value separately. Found by mutating the table and watching
      every worked row go on passing.)
- [x] 4.2 Shared limit states registered once with both code implementations
      (as a `phenomenon` on each entry, not as one entry with two implementations: the two
      codes are different methods, so merging them would be the duplicate-implementation
      case `LimitState.implementation` exists to refuse. `phenomena()` reads the pairings
      out — five are answered in both codes — and `one_sided()` reads the other half off
      the registry, every entry that names no phenomenon, so the gap cannot be misdeclared.
      `docs/api/shared-limit-states.txt`, written by `tools/audit/limit_states.py` and held
      exact, is the page; the gates refuse a phenomenon only one entry names and one whose
      entries are all from a single screen. The asymmetry it exposes is pinned by name:
      this pack screens lateral-torsional buckling and the AISC beam screen does not)
- [ ] 4.3 Sample specs: a base plate, a gusset and a beam under a Eurocode design basis
      (the **beam's screen** is built: `packs.eurocode.screen_eurocode_beam`, the
      `eurocode_beam` element, with class, shear, bending and the general lateral-torsional
      method. γ_M0 and γ_M1 are the recommended values or cited overrides, and the card says
      which. It is anchored on the JRC report's IPE 400. **The beam sample spec is now
      shipped**: `examples/eurocode_beam.spec.yaml`, an IPE 400 in S355 (f_y read from the
      grade at the flange, so it exercises 1.3's grade table), on the examples "Start here"
      index and run by `anvilate check`. Still open: the screen does not read a design basis,
      and there is no base plate or gusset screen, so those two specs cannot be written yet)
- [ ] 4.4 A docs page for the Eurocode 3 pack: declaring the design basis and the annex
      (`docs/eurocode-steel.md` covers the three modules that exist — which numbers are the
      engineer's, where it refuses, and three things worth knowing before using it. The
      design-basis and annex half waits on `add-standards-effectivity` wiring and on 1.2's
      typed nationally determined parameters, so the edition is a fact the page states
      rather than something a spec declares and the pack enforces)
