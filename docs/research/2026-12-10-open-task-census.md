# Open-task census — 2026-12-10

Companion to the capability-research notes. Every change under `openspec/changes/` read in
one pass, which is the thing the earlier triage did not do: it sampled five changes and
generalised. **56 changes carry a `tasks.md`; 18 hold open tasks; 68 tasks are open.** Local working notes.

The finding is not that the backlog is blocked. It is *what by*: no open task is waiting on
code somebody here could write. Each waits on a decision, a document, a program, or another
blocked change.

| Change | Open | Waits on |
| --- | --- | --- |
| add-local-fea | 20 | **Owner: licence.** Gmsh is GPL-2.0+ and the tasks read as its in-process API. A fourth, LGPL option is now recorded (`2026-12-10-mesher-licences.md`) |
| add-design-optimization | 6 | FEA (above) for 1.1/2.4; a topology library that installs for 3.2/3.3; 2.3 is a published-contract decision |
| audit-agent-surface | 5 | 2.3 removes published tools — a contract change; 3.3 needs both clients; 5.1/5.2 are a package-index publication |
| add-cae-handoff | 4 | Solid meshes wait on the mesher; native result files need an installed solver; 3.1 is now a doctrine question, below |
| add-drive-trains | 4 | ISO 21771-1, ISO 6336-1, ISO/TR 14179-1 — iso.org refuses automated fetch and gates on its terms |
| add-eurocode-steel-pack | 4 | EN 1993-1-1 and EN 1993-1-8, both editions, as primary text |
| add-geometric-dfm-rules | 3 | Weldment access criteria; tooling and piece-price estimates, which are vendor data |
| add-guided-design-journey | 3 | 2.1's release files are a product's and wait on add-release-package; 4.2/4.3 need both clients |
| add-release-package | 3 | A measured library limit: the bundled OCCT writer has no metadata mode. Plus an AP242 external-reference assembly and a CI matrix on free CAD tiers |
| expand-drawable-parts | 3 | A topology library whose install was declined here |
| trim-agent-tool-set | 3 | **Owner: approval.** Its own header says so; held since 2026-10-10 |
| add-material-compliance | 2 | Polymer records; and consent-gated fetchers, where the consent is the owner's |
| add-purchased-components | 2 | ISO 12090 has no usable preview; manufacturer catalogues are forbidden by the task as redistributed data |
| simplify-visual-output | 2 | 1.2's deltas **are written** and apply on archival, which waits on 2.3; 2.3 needs Codex, not installed here |
| add-agent-context-intake | 1 | A corpus of files written by SolidWorks, Fusion, Onshape and FreeCAD |
| add-ifc-structural-export | 1 | An import check in an open BIM viewer |
| add-part-combinations | 1 | Weld-symbol geometry, "not recorded here" — the task says so itself |
| add-person-confirmation | 1 | A recorded session per client, which needs the clients and a person |

## The one task whose blocker had gone, and why it still should not be done

`add-cae-handoff` 3.1 said the oblique lug pull "waits on add-structural-hand-methods 1.2".
That change shipped, so the dependency is satisfied and the note was stale. The useful part
is what re-reading it found.

`cae.py` screens an imported lug axially and reports an across-axis pull as
`evaluated=False`, naming the force. The imported lug is an ASME BTH-1 `LiftingLug`: width,
hole diameter, thickness, material yield. The oblique rule that shipped is AFFDL-TR-69-42
§9.10.1 with NASA TM X-73305 §B2.3.0, and it needs an axial and a transverse `LugAllowable`
built from coefficients **the caller reads off Figures 9-2, 9-4 and 9-8** and declares as
`LugChartValue`, plus the material's strengths across the grain. A CAE import carries none
of them.

Feeding BTH-1 allowables into the AFFDL interaction would put two codes over two populations
inside one limit state — against the doctrine in `docs/discipline-modules.md`, where a code
is a method and not a failure, so two are named beside each other and never merged — and it
would do it in a lifting screen. **So the current refusal is the right answer, not a gap.**
What is open is the owner's: whether an oblique pull on a lifting lug is screened here at
all, and under which code.

That is the shape of this census. Three of the eighteen rows are a stale note, a decision
nobody has been asked for, or work that would be wrong if done as written.

## What this is for

Eighteen task files each carry their own reason, and some carried none until this pass. One
table is what an owner needs to clear the four decisions that are theirs, and counted rather
than asserted:

| Decision | Unblocks |
| --- | --- |
| The mesher licence | add-local-fea 20, add-design-optimization 1.1 and 2.4, add-cae-handoff 1.1 and 1.2 — **24** |
| Removing published tools | audit-agent-surface 2.3 and 2.6, trim-agent-tool-set 3 — **5** |
| REACH fetch consent | add-material-compliance 2.1 — **1** |
| The oblique-lug code question | add-cae-handoff 3.1 — **1** |

**31 of the 68.** The rest want a document, a program or an artifact, and no decision here
reaches them.
