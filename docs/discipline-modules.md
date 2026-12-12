# What a discipline module declares

Discipline packs sit on a foundation that knows nothing about steel, timber or piping:
units, the Spec IR, the scorecard, the citation doctrine, the evidence bundle. That is why
another domain is possible at all. What was missing was the contract: adding a domain meant
editing a shared specification that enumerated the packs one by one, and it never had to
answer what a module declares about itself.

A `ModuleManifest` is those answers as data.

```python
from anvilate.modules import MODULE_MANIFESTS, manifest_for

manifest_for("machinery").screens    # the screen_* functions the pack exports
manifest_for("machinery").standards  # ("AGMA",) — the bodies its checks cite
manifest_for("machinery").tiers      # the pipeline tiers it touches
manifest_for("machinery").namespace  # the reserved prefix for stable check ids
print(MODULE_MANIFESTS)              # every module this build ships
```

| Field | What it states |
| --- | --- |
| `id`, `version` | The stable name a document, a dependency or a bug report uses, and the version of the module's own contract. |
| `namespace` | The prefix reserved for the module's stable scorecard check ids. Exact and prefix-overlapping namespaces are refused. |
| `unit_default` | The system the module's figures are written in. |
| `standards` | The standards bodies its checks cite. Each must be one the [effectivity layer](standards-effectivity.md) recognises, so an edition can be pinned to it. |
| `material_properties` | The property sets its screens need from a material record. |
| `tiers` | The pipeline tiers it touches. |
| `depends_on` | Other modules it composes with. A dependency this build does not carry is refused, and so is a module depending on itself. |
| `screens` | The `screen_*` functions the element registry selects. |
| `covers` | The `element_type` tags a document may declare and have this module screen. Derived from the registry and gated against it, and named in the refusal a document gets for a tag nothing covers — so a missing module is a reported gap rather than a screen that quietly did not run. |
| `summary` | What the module is for, in a sentence. |
| `deprecated` | When it goes, and what to use instead — rendered wherever the manifest is. |

## The manifest is held to the pack, not trusted

`tests/test_modules.py` derives each pack's screens from the package the same way
`element_registry` does, and fails a manifest that names a different set, a pack with no
manifest, a manifest for no pack, two modules claiming one id or an overlapping namespace,
and a standard no body matches. It carries a floor on the number of screens it is reading,
so a refactor cannot turn the gate green by emptying it. Both mutations — dropping a screen
from a manifest and deleting a manifest — were run against it.

## Choosing which modules a run uses

```python
from anvilate.modules import load_modules

run = load_modules()                              # every shipped module
run = load_modules(["structural", "industrial"])  # or a named subset
run.screens()                                     # what a document can reach in this run
run.disabled                                      # and what it cannot, recorded
module = run.load("structural")                   # imported here, not at declaration
```

Nothing is imported when the registry is read: a caller that wants one discipline does not
pay for the other nine, and a test proves it in a subprocess, because a suite that has
already imported every pack cannot see the claim. Two refusals, both about a set that would
screen less than it looks like it does: a name no manifest carries, because a typo that
silently enabled nothing would screen a document against a subset nobody chose; and a
module whose dependency is not in the set, named with what it needs. The enabled set is
carried as data because two builds of one document that enabled different modules screened
different things, and a verdict alone cannot say so.

## Every declared screen has to run

A screen a module declares and nothing exercises is a check that ships and has never
produced a verdict. At the end of a clean full run the suite reports the fraction of
declared screens that ran, against the population it measured, and fails on any that did
not. All 29 run today.

The record comes off the call stack of each scorecard entry, not from wrapping the screen
functions: a test that writes `from anvilate.packs.structural import screen_base_plate`
binds the original at import time, and a wrapper installed on the module would record
nothing for it — the gate would then report a screen nobody runs. It records **every**
screen frame on the stack rather than the nearest one, because `screen_structure`
dispatches to member screens and builds no entry of its own; with a nearest-frame detector
the one screen that composes the others was the single screen reported as unexercised.

## What a module claims it can screen

`covers` is the set of `element_type` tags a module's screens are selected by, held to the
element registry the same way its screens are. A document naming a tag nothing covers is
refused with the modules and their tags listed — the next move is choosing an element, not
guessing at the list — and the near-miss suggestion still comes last, where a reader looks
for it. One tag belongs to no module: `structure`, which the screening layer registers
itself, because a structure's members can come from any discipline.

## A declared standard is one its own checks cite

The standards a manifest declares are held to what its screens write, in both directions.
A body a check cites and the manifest omits is a dependency nobody can pin an edition to; a
body a manifest declares and no entry of that module cites is a claim its own output does
not support. The record is attributed to the innermost pack frame — the screen that wrote
the citation — because a member's clause belongs to the member's pack, not to whatever
composed it, and it is taken on `model_copy` as well as on construction: a pack builds an
entry through `from_safety_factor`, which knows no clause, and attaches the reference
afterwards. Reading only `__init__` saw one standard in the whole library.

This gate found its first drift before it shipped: `industrial` declared AISC because the
pack's docstring calls its members "AISC-flavored", and no entry it builds cites AISC at
all. The declaration was removed.

A manifest's **check-id namespace** is separate from the check's display name. The name
remains about the element instance that produced it (`col_base plate bending`); the stable
`check_id` is the registered limit-state id placed inside the module's reserved namespace
(`structural.steel.base_plate_bending`). The document screening path refuses a module entry
that cannot resolve through the limit-state registry, so the namespace is an enforced
contract rather than a label. Composite structure checks retain the member module's id.

## Writing a module

A tenth domain is a pack plus a manifest. The order that works, and what holds you to each
step:

1. **Write the screens.** A `screen_*` function per element, taking the element's model and
   returning a `Scorecard`. [Contributing analysis](contributing-analysis.md) is the
   contract for the checks themselves — cited formulas, dimensioned quantities, an anchored
   number, a runnable example.
2. **Export them.** The element registry derives the tags from each pack's `__all__`, so a
   screen that is not exported is a screen no document can reach.
3. **Add the manifest** to `MODULE_MANIFESTS`: id, namespace, version, unit default, the
   standards its checks cite, the material properties it needs, the tiers it touches, its
   dependencies, its screens, its coverage, and a sentence saying what it is for.
   Then register each limit state its checks evaluate in
   `anvilate.limit_states.DEFAULT_LIMIT_STATES`: an id, what the limit state is, and the
   (screen, check) pairs that evaluate it.
4. **Run the suite.** The gates will disagree with you if the manifest and the pack do not
   match: the screens it names against the pack's exports, the tags it covers against the
   registry, the standards it declares against the citations its own entries write, the
   exercise floor over every screen it declares, every emitted check against the limit-state
   registry, and the registry's own refusal of a duplicate id, overlapping namespace or
   unresolvable dependency.
5. **Write the capability spec** for the domain under `openspec/changes/`, not as an
   appendix to `discipline-packs`. A domain that needs the shared contract changed is
   telling you the contract is wrong, which is a different change.

Composition over duplication: a module reuses an existing screen where one exists rather
than shipping a second implementation of the same limit state. A check's name can't show
this, because it is named after its element instance, and one name can cover two limit
states: the base plate's `concrete bearing` is AISC §J8 unconfined, while the pedestal's is
ACI 318 §22.8.3 with confinement. So identity is a registry id (`anvilate.limit_states`),
and three gates key on it:

| Gate | Fails when |
| --- | --- |
| Registry | An id is registered twice (naming both implementations), a check is bound to two ids, or two screens share an id without naming the one implementation they call. |
| Composition (`tests/test_limit_states.py`) | A screen evaluating a shared limit state does not call its named implementation. The check reads the screen's own call graph and the symbol's identity, so a same-named local function does not count. |
| Emission (`tests/conftest.py`) | A module check the suite built resolves to no registered limit state. On a full run, it also fails when a registered check was never emitted. |
| Pairing (`tests/test_limit_states.py`) | A phenomenon only one limit state names, or one whose limit states all come from a single screen — neither is two codes answering one failure — or a stale [`docs/api/shared-limit-states.txt`](api/shared-limit-states.txt). |

### Two codes answering one failure

A design code is a method, not a failure. AISC §F2 and EN 1993-1-1 §6.2.5 both answer *a
flexural member reaching its bending resistance*, by different equations with different
partial factors — so they are two limit states by the rule above, and they have to stay
two: one entry naming both screens would be one entry with two implementations, which is
what `implementation` exists to refuse.

The pairing is recorded beside that rule instead. Each entry may name the code-independent
`phenomenon` it answers, and `DEFAULT_LIMIT_STATES.phenomena()` reads them out:

```python
from anvilate.limit_states import DEFAULT_LIMIT_STATES as registry

registry.phenomena()["member_bending_resistance"]
# ('eurocode.beam_bending', 'eurocode.hollow_bending', 'steel.beam_bending')
registry.one_sided("steel.", "eurocode.")   # the gap: screened in one code, not the other
```

Both halves are the answer, and the second is the one a reader comparing packs is after.
`one_sided` is not declared anywhere — it is every limit state that names no phenomenon —
so the map cannot claim coverage the registry does not hold. It is a statement about this
library and never about the codes: both have a lateral-torsional buckling clause, and only
the Eurocode beam screen implements one. [`docs/api/shared-limit-states.txt`](api/shared-limit-states.txt)
is the page, written by `tools/audit/limit_states.py` and held exact.

## Third-party modules

A module from outside this repository is one Python file, enabled only by naming it:

```bash
anvilate check rod.yaml --module examples/third_party_module/hanger_rod.py
```

The same `--module PATH` works on `diff`, `export`, `build` and `view`. For agents, add
it to the server's launch command in your MCP configuration (`anvilate-mcp --module
PATH`). A client cannot ask the server to load one. Nothing is discovered: an installed
module that is not named contributes nothing.

The file declares a `MANIFEST` (the fields of an in-tree manifest above) and one
`screen_<element_type>(params, required_safety_factor=None)` function per element type it
`covers`. The function receives the document's `element_params` as plain JSON and returns
a list of plain JSON entries: `name`, `status` (`pass`, `fail`, `not_evaluated`, ...),
`detail`, and optionally `reference`, `safety_factor` and `required_safety_factor`.
`examples/third_party_module/hanger_rod.py` is a complete one.

| Rule | What happens |
| --- | --- |
| It may add an element type, never replace one | A manifest covering an element this library screens, or claiming a shipped module's id or check namespace, is refused when enabled. |
| It runs confined | Each call runs in a separate isolated Python process with CPU, memory, file-size and descriptor limits, a 30 s timeout, and an audit hook installed before the module is imported. The hook refuses network access, starting processes, ctypes, and file access outside its own directory, the Python installation and a scratch directory. A violation, even one the module catches, a crash or a timeout makes its check *not evaluated*, with the reason. |
| What it returns is input from outside | An unknown status, an extra field or a malformed entry is refused and reported, never passed through. |
| Every result is marked | Each entry carries `origin`: the module, its version, its path and the SHA-256 of the source that ran. `check` prints it under the verdict and counts it; the part sheet and report print it; the evidence bundle embeds it. A module edited after it was enabled is not run. |
| It is never validation | A card that passes on a third-party entry exports only watermarked, the way a failing one does. Its word is evidence for a reader to weigh. |

### What a module is given, and what it cannot see

A screen receives the document's `element_params` as plain JSON and nothing else: the
declared quantities for that element, each a `{magnitude, unit}` pair, plus
`required_safety_factor`. `examples/third_party_module/hanger_rod.py` reads `diameter`,
`pitch`, `load` and `yield_strength` and has no other input.

It is not given the part's geometry, a STEP file, a path to one, or the rest of the Design
Spec, and the confinement above means it could not read a file it was handed anyway: file
access outside its own directory, the Python installation and a scratch directory is
refused. So a check whose evidence is the solid -- a wall thickness, a draft angle, a tool
reach, a feature interaction -- cannot be written as a discipline module today, whatever
its subject. That is decided, not pending: manufacturability is screened inside the
library by [`anvilate.dfm`](dfm-rules.md), and a rule from outside arrives as a cited rule
with a violating and a passing part rather than as a module
([design decision D6](design-decisions.md#d6-manufacturability-is-screened-in-the-library-on-the-built-solid-a-module-never-sees-geometry)).

**Confinement is not trust.** The audit hook stops a module's mistakes and ordinary
misbehaviour. A compiled extension can get around it. Enable only modules whose source you
have read, which is what the SHA-256 in the mark lets a reviewer check.

### What an outside author can pin

**Module contract version 1.0.0** (`anvilate.contracts.MODULE_CONTRACT_VERSION`).

Everything above is a contract somebody outside this repository writes against, so it is
published with a version of its own and held to it. The version covers the four things that
can break a correct module:

| | |
| --- | --- |
| the `MANIFEST` you declare | the validation schema of `ModuleManifest` -- every field, and what each will accept |
| what your screen is handed | the keys that cross the process boundary, `params` and `required_safety_factor` among them |
| what you may answer | the keys a reply may carry, the fields one entry may carry, and the `status` vocabulary |
| the budget you must finish inside | the wall-clock timeout, the CPU seconds and the memory ceiling |

`tests/test_surface_versions.py` takes a digest of all four and compares it against the one
recorded for this version in `tests/surface_versions.json`. Any of them moving while the
version stands still fails the suite, so the number is not a promise in prose: raising it is
the only way to change what it names. The same file then attacks every input in turn -- six
of them, since "what you may answer" is three -- and fails if a change to one does *not*
move the digest, because a version that quietly stopped covering a part of the contract
would be worse than no version.

Two things the version does not cover, said plainly rather than left to be discovered. A
screen has to be named `screen_<element_type>`; that prefix is enforced by a validator on
the manifest rather than described by its schema, so it is held by the manifest refusal and
not by this number. And the version says nothing about *what the library does with* your
entries: a result from an outside module is marked unverified-origin and never counts as
validation, and that is a property of this repository's export gate, not of the crossing.

## Status

This is the manifest contract, including reserved namespaces and stable emitted check ids,
the completeness and exercise gates (`openspec/changes/add-physical-domain-modules`, tasks
1.1, 1.3, 2.1, 3.1, 3.2 and 3.3), the loader (2.2), declared coverage (1.2), the authoring
page (5.1) and duplicate-limit-state detection by registry id (2.3):
101 limit states across the 132 checks the shipped modules emit, and third-party modules
enabled by path, confined and marked unverified-origin (4.1, 4.2).
