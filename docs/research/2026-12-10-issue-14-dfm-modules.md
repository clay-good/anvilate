# Issue #14: what the module contract already answers, and the two decisions it does not

Local working note for issue #14, which asks three questions about packaging a
manufacturability (DFM/DFA) corpus as a discipline module. Two of the three are the owner's
to answer. **This note decides neither.** It records what is measurable today so the answer
does not have to be assembled from scratch, and so the measurable part is not answered from
memory.

## Q2, interface stability: visible and gated, but nothing to pin

Answerable from the repository, and the honest answer has two halves.

| | What holds it | What a third party can pin |
| --- | --- | --- |
| the module contract -- `modules.ModuleManifest`, `modules.ModuleRegistry`, `modules.load_modules` | all three are in the published public surface, `docs/api/core-public-surface.txt` (1,000 entries), held by a gate in `tests/test_contract.py`: a change to the contract shows up as a diff in a committed file | **nothing.** There is no module-contract version and no frozen release of it |
| the document, scorecard, bundle and 26 other wire schemas | 37 declared schema versions in `src/`, and 271 frozen files across 29 families under `docs/api/schemas/released/` | the version, and the frozen copy of it |
| the tool catalog, doctor result and command table | a digest per surface in `tests/surface_versions.json`, and the suite fails when a surface moves while its version stands still | `dev.anvilate/catalogVersion` (1.1.0), the doctor's `result_version` (1.0.0), the command table's stated line (1.0.0) |

So: a change to the manifest or the loader cannot pass unnoticed, because the surface file is
committed and gated. But the module contract is not itself a versioned wire schema, so there
is no number a module author can declare compatibility against the way a client declares it
against the catalog. **If modules from outside are meant to be a supported crossing, that gap
is the thing to close, and closing it is cheap:** the three surfaces above show the pattern --
a version beside the contract, a digest in `surface_versions.json`, and a frozen copy per
release.

## The fact that bears on Q1 and Q3 without deciding either

A screen is given the document's `element_params` as plain JSON and
`required_safety_factor`, and nothing else. Not the geometry, not a STEP file, not a path to
one; and the confinement refuses file access outside the module's own directory, the Python
installation and a scratch directory, so a path would not help.

A manufacturability check reads the solid. **So the `--module` crossing cannot carry one
today, whatever the scope decision turns out to be.** That is an interface fact, not a policy
one, and it is now written on `docs/discipline-modules.md` where a module author will meet
it.

It also bears on Q3. The issue proposes handing checks across as a rule plus a violating and
a passing sample part plus expected findings, rather than as code. For a geometry-reading
check that is the shape that *can* cross the boundary the module interface draws, since the
code form has no way to see its own evidence.

## The two decisions, left open

- **Q1, scope.** Whether manufacturability belongs in a discipline module at all. The
  interface fact above says the current crossing could not carry it; it does not say whether
  a crossing that could should exist. That is a direction call.
- **Q3, exchange format.** What shape an exchange would take, if there is to be one. The
  paragraph above says which shape the present boundary admits, not which one to adopt.

Both are in the same class as `trim-agent-tool-set` 1.2b: measurable parts measured, the
decision named and left to the owner.
