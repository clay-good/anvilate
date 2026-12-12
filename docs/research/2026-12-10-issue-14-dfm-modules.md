# Issue #14: what the module contract already answers, and the two decisions it needed

Local working note for issue #14, which asks three questions about packaging a
manufacturability (DFM/DFA) corpus as a discipline module. Two of the three are the owner's
to answer, and this note decided neither: the owner did, and its last section records how.
It records what is measurable today so the answer does not have to be assembled from
scratch, and so the measurable part is not answered from memory.

## Q2, interface stability: visible and gated, and now something to pin

Answerable from the repository, and the honest answer had two halves. The second one has
since been closed -- see **What closing it took**, below.

| | What holds it | What a third party can pin |
| --- | --- | --- |
| the module contract -- `modules.ModuleManifest`, `modules.ModuleRegistry`, `modules.load_modules` | all three are in the published public surface, `docs/api/core-public-surface.txt` (1,015 entries), held by a gate in `tests/test_contract.py`: a change to the contract shows up as a diff in a committed file | at the time of writing, **nothing**: there was no module-contract version and no frozen release of it. `MODULE_CONTRACT_VERSION` is now that number |
| the document, scorecard, bundle and 26 other wire schemas | 37 declared schema versions in `src/`, and 271 frozen files across 29 families under `docs/api/schemas/released/` | the version, and the frozen copy of it |
| the tool catalog, doctor result and command table | a digest per surface in `tests/surface_versions.json`, and the suite fails when a surface moves while its version stands still | `dev.anvilate/catalogVersion` (1.1.0), the doctor's `result_version` (1.0.0), the command table's stated line (1.0.0) |

So: a change to the manifest or the loader cannot pass unnoticed, because the surface file is
committed and gated. But the module contract is not itself a versioned wire schema, so there
is no number a module author can declare compatibility against the way a client declares it
against the catalog. **If modules from outside are meant to be a supported crossing, that gap
is the thing to close, and closing it is cheap:** the three surfaces above show the pattern --
a version beside the contract, a digest in `surface_versions.json`, and a frozen copy per
release.

### What closing it took

The surface pattern, not the schema one: `MODULE_CONTRACT_VERSION` with a digest in
`tests/surface_versions.json`, which is how the catalog, the doctor report and the command
table are held. The frozen-copy pattern was the alternative and was not used -- a frozen
release is for a document a consumer validates an instance against, and the module contract
is not one document. It is four things at once, so the digest covers all four: the manifest's
validation schema, the keys that cross to a screen, the reply and entry vocabularies, and the
confinement budget.

Two things turned out to matter more than the version itself.

**The digest must read the enforcing code, not a copy of it.** Two of the four were literals
inside `ThirdPartyModule.screen` -- the request dict and the allowed entry fields -- so
publishing their shape meant either restating them in `contracts.py` or naming them where
they already lived. They are now `thirdparty.module_screen_request` and `thirdparty.ENTRY_FIELDS`,
one definition with two readers. A published description assembled from second copies is a
description that can disagree with what crosses.

**One of the four cannot share a definition, and that is held rather than trusted.**
`_sandbox_child.py` runs as `python -I` and imports nothing from this library on purpose, so
`thirdparty.REPLY_KEYS` is necessarily a copy of what that file writes. The gate parses the
child's own source, collects every JSON object it hands back, and requires the declared tuple
to be exactly that set -- both directions, so a new key in the child and a dead declared key
both fail.

And the gate attacks itself in the direction a composite surface needs: the doctor digest's
lesson was an *exclusion* proved by making the excluded thing move, and this one is the
inverse -- each of the four parts is mutated in turn and the digest has to move, because a
version that quietly stopped covering a part would be worse than no version. Six mutations,
six caught.

What this does **not** answer is Q1 or Q3. It makes the crossing's stability a measured fact
instead of a judgement, which is what the question asked; it says nothing about whether a
geometry-reading crossing should exist.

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

## The two decisions, taken

Both were taken by the owner on 2026-12-12 and are recorded as
[design decision D6](../design-decisions.md#d6-manufacturability-is-screened-in-the-library-on-the-built-solid-a-module-never-sees-geometry).

- **Q1, scope.** Manufacturability is in scope and stays in `anvilate.dfm`, on the solid the
  library built. No geometry crossing is added to `--module`.
- **Q3, exchange format.** The shape the issue proposed: a cited rule, a violating and a
  passing part, and the expected findings. A maintainer ports the measurement; the parts
  become its test. Every bundled rule was put in that shape when this was decided, and
  `tests/test_dfm.py` holds it there.
