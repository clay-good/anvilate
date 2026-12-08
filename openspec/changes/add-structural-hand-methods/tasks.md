# Tasks: Structural hand methods

Each screen ships under the analysis-library contract: unit-typed, cited by clause,
anchored to a worked example from a public-domain source, with a runnable example.

## 1. Joints and fittings

- [x] 1.1 Preloaded joints to NASA-STD-5020B: preload bounds, separation, slip, fitting
      factor, separation before rupture
- [x] 1.2 Lugs: axial, transverse, oblique interaction, bushing bearing; curve ranges
      enforced; curves only from public-domain sources — `anvilate.analysis.lugs`, by
      AFFDL-TR-69-42 §9.3/§9.7 with the interaction rule from NASA TM X-73305 §B2.3.0,
      anchored to §9.6's own worked lug (28,557.6 lb and 57,897.6 lb). The curves
      themselves are NOT digitized: each coefficient is declared with the figure, the
      abscissa it was read at and the span that curve covers, the screen refuses one read
      at another lug's ratio, and a ratio past the end of the curve — or D/t above 5, or
      an elongation below 5% — is not evaluated with the limit named
- [x] 1.3 Fastener groups: stiffness distribution, shear-tension interaction, pull-through

## 2. Thin-walled structure

- [x] 2.1 Crippling by element; plasticity-corrected column and plate buckling
- [x] 2.2 Thin-cylinder knockdown from NASA-SP-8007

## 3. Composites

- [x] 3.1 ABD matrix, ply stresses and strains, first-ply failure (max stress, max strain,
      Tsai-Wu), with strength basis
- [x] 3.2 Sandwich: wrinkling, dimpling, core shear, insert pull-out

## 4. Dynamics and fracture

- [x] 4.1 Random vibration: PSD integration, Miles response, 3σ, quasi-static combination
      (consolidating the copy inside opto-mechanics)
- [x] 4.2 Fracture-control classification helper with engineer acceptance

## 5. Sources

- [x] 5.1 Each bundled constant or curve verified against its primary public document and
      recorded with how it was checked; textbook curves never digitized
