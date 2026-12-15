# The MCP tool surface: eight operations, two dispatch modes

**An agent driving Anvilate over MCP gets typed documents, not prose — and knows before it
calls whether an answer can arrive in the reply at all.**

This page describes the tool *contracts*, which were pinned before the server existed — the
cheapest moment to change a tool surface is before a client has integrated against it. **The
server is built now**: `anvilate-mcp` runs it on stdio, answers the three core methods plus
`tasks/get`, `tasks/update` and `tasks/cancel`, and all eight operations are backed.

```python
from anvilate.mcp import catalog_issues, tool_catalog, wire_definitions
```

`tool_catalog()` returns the typed definitions; `wire_definitions()` returns the
`tools/list` payload a client receives; `catalog_issues()` is the gate, and CI asserts it
is empty. The worked table is
[`examples/mcp_tool_catalog.py`](../examples/mcp_tool_catalog.py).

## The surface

| Tool | Dispatch | Gates inherited | Backed today by |
| --- | --- | --- | --- |
| `compile_spec` | synchronous | — | `anvilate.spec:parse_spec` |
| `build_part` | synchronous | — | `anvilate.geometry:build_spec` |
| `render_viewport` | synchronous | — | `anvilate.geometry:render_viewport` |
| `measure_geometry` | synchronous | — | `anvilate.geometry:measure_geometry` |
| `run_validation` | synchronous | — | `anvilate.screening:screen_spec` |
| `run_fea_validation` | task | — | `anvilate.screening:screen_spec` |
| `read_scorecard` | synchronous | — | `anvilate.store:SubjectStore` |
| `export_artifact` | synchronous | validation, watermark | `anvilate.bundle:BundleSections` |
| `build_combination` | synchronous | — | `anvilate.combination:build_combination` |
| `run_study` | synchronous | — | `anvilate.search:run_search` |
| `list_context` | synchronous | — | `anvilate.context:inventory` |
| `read_cad_file` | synchronous | — | `anvilate.context:read_cad_file` |
| `describe_part` | synchronous | — | `anvilate.patterns:describe_part` |

All thirteen run today: the eight pipeline operations; `build_combination`, which places
several parts by the features they share, or a product document's tree; `run_study`, which
searches a screened spec for the best design found under a budget and proposes the edit; `describe_part`, which looks up what an agent
can declare and draw; and `list_context` and `read_cad_file`, which read the user's own
files inside the folders the server was started with. Each backed tool names a dotted path CI resolves against
the live importable surface — so a rename fails the build instead of shipping as a promise.
Resolving is not enough on its own: `run_validation` named the bundle assembler for as long
as nothing was wired and went on resolving after it was dispatched to the screen, so each
backed tool's named symbol is also *replaced* in a test and the call has to raise through it.
This table is checked against `tool_catalog()` row by row.

## Referenced, not paraphrased

A tool that consumes a spec does not describe a spec. It `$ref`s
`urn:anvilate:schema:design-spec:1.25.0`, the artifact
[published as JSON Schema 2020-12](published-contracts.md); a tool that returns a scorecard
`$ref`s the scorecard at its version. `build_part` returns the standalone geometry-summary
contract, `render_viewport` returns the viewport-image contract, and `measure_geometry`
returns the geometry-measurement contract rather than bare objects.
The tool contract an agent reads and the
structured-output constraint a compiler is decoded under therefore resolve to one document,
which is the "one schema, two enforcement points" requirement made mechanical.

**The reference is written out as a literal, and that is deliberate.** Computing it from
`anvilate.contracts` would make the check that compares them vacuous — a reference derived
from the same call it is compared against agrees with itself at every version, including
the one where the tool surface should have moved and did not. Spelled out, bumping a schema
version fails `catalog_issues()` until someone re-reads the tool schemas and decides what a
client pinned to the old version is owed.

Input schemas are closed (`additionalProperties: false`). A tool schema is also the shape a
constrained decoder is held to, and a permissive schema there means a model can emit a
misspelled field name and be told it was accepted.

## What decides a task

One rule, stated once and enforced, rather than assigned tool by tool:

- **Bounded cost** — the work is a function of the input's size, and finishes at
  interactive latency. Synchronous.
- **Unbounded cost** — the work is a function of a convergence criterion or of code the
  caller supplied. Task: handle, progress, cancellation.

The audited plate and solid-shaft primitives are bounded by their declared dimensions and
execute no caller code, so `build_part` replies synchronously. That is also why the validation tier
splits into two tools rather than one with a flag.
`run_validation` covers T0 geometry, T1 analytical and T2 manufacturability — all
closed-form or a table lookup — and returns the scorecard in the reply. `run_fea_validation`
covers T3, whose stopping condition is a convergence tolerance, and returns a handle. A
client declaring `io.modelcontextprotocol/tasks` polls that durable handle with `tasks/get`.
The task solves the spec on the user's CalculiX 2.24 when one is installed (see
[the FEA tier](fea.md)) and otherwise completes with a typed `not_evaluated` T3 row naming
the install command. Each case's von Mises contour picture comes back as an image block
and under `pictures`; with an output folder, the picture, deck and result files are written
there and listed under `files`. Cancellation sends SIGTERM to the worker process group, including any solver
it started, then SIGKILL after a 2-second grace for anything that ignored it. It completes
with the same
domain verdict, explicitly naming cancellation, never as passing.

Task responses carry namespaced structured progress in
`_meta["dev.anvilate/progress"]`: the current activity, completed and total units, and an
explicit `indeterminate` flag. No total is guessed while work is queued; once the T3 run
starts it counts its eight steps (a mesh and a solve at each of three sizes, the
convergence judgment, the pictures);
terminal success is `1/1`, and failure or cancellation is `0/1` rather than a claim that
the work completed.

Expected handler refusals survive the subprocess boundary with their meaning intact. A
task whose Design Spec is invalid ends `failed` with `-32602`, an unavailable operation
uses `-32000`, and only an unexpected worker or handler failure uses `-32603`.

The durable record includes the original spec arguments and final result. It is stored under
`ANVILATE_TASK_STORE` when configured, otherwise in Anvilate's local cache, and advertises
`ttlMs: null`: this release performs no automatic eviction. Task IDs are 256-bit bearer
handles and cannot be listed through MCP; storage permissions and retention remain an
operator responsibility. Every read-modify-write transition is serialized by a per-task
lock, so worker completion cannot be replaced by a stale launcher or cancellation write.

The failure this avoids has two symmetric halves, and both are real: expose everything as a
task "for consistency" and an agent polls for a result that was ready before the first poll;
expose everything synchronously and the client times out on the one call that mattered. So
the classification is checked in the constructor — a tool covering T3 that declares bounded
cost is refused, and so is one that executes caller-supplied code, because nothing bounds
the runtime of code this library did not write.

## The gates are inherited, not re-implemented

The MCP surface grants no bypass. That claim has to be visible in the definitions or it is
only a sentence in a spec, so the gates are **derived from what an operation does**:
executing caller-supplied code carries the sandbox, emitting an artifact carries the
validation gate and the watermark. `build_part` does not claim the sandbox gate: it selects
library-owned audited primitives and executes no code supplied in the document. The sandbox
gate remains part of the contract for any future tool that does execute caller code.

Two of the three gates now have code behind the declaration, and the parity is tested rather
than described. `export_artifact` declares validation and watermark, and the parity is asked
**per published format**, because its three formats discharge the gate differently: `dxf` and
`qif` are the CAD artifacts `artifact-export` gates on the checks passing, they are not served
here, and the exporters that will serve them each take a mandatory `authorization`;
`evidence_bundle` is served whatever the verdict and carries the screening disclaimer
unconditionally — see [the export gate](export-gating.md). The **spelling differs from the
shell's on purpose**: `anvilate export --artifact evidence-bundle` is kebab-case because a
shell flag is, and `{"format": "evidence_bundle"}` is snake_case because a JSON enum member
is. The two vocabularies name the same artifacts and a parity test in
`tests/test_surface_parity.py` compares them with the separator normalised away, so an
artifact reachable from one door and not the other is a failure and not a discovery. A
client that sends the shell's spelling gets `-32602` naming the three valid values. A single
`backing` symbol used to answer for all three, which stopped being a question with one answer.

## Still open

Registry publication remains release work. The official MCP conformance suite runs weekly in CI through `tools/mcp-conformance/stdio_bridge.py`, which relays its HTTP requests to the real stdio server; every scenario it fails is named, with its reason, in `tools/mcp-conformance/expected-failures.yaml`. Viewport
image attachments, B-Rep measurement, and the Tasks extension are live; tasks use
durable local records plus fixed subprocess workers, with no server-initiated sampling.

## Every tool names what it acts on

The contracts were published before the server so that a mistake in the tool surface would
be cheap to fix. Writing the request handler found one, and it was not small: **four tools
named nothing in their input to act on.** `read_scorecard` took no arguments at all and
returned a scorecard; `export_artifact` took a format and a destination and exported — what?
Each was asking the server to remember what the last call produced. That is a session, and
the headless-automation spec describes a **stateless** skeleton.

The decision is made and shipped: **content-addressed handles**. A tool returns a `subject`
— `sha256:` and the digest of the document it produced — and a later tool takes that handle
as its own subject, resolving it from
[`anvilate.store`](../src/anvilate/store.py). The protocol surface stays stateless in the
sense the spec means (any instance serves any call; a reconnect loses nothing) and whole
payloads stay off the wire. The cost is a dependency rather than a detail — the store has to
exist, be reachable by every instance, and have a retention policy — and that module states
all three rather than assuming them.

`ToolDefinition` declares the `subject`: the required input property carrying the thing the
operation acts on. The constructor refuses a subject that is not a property of the input
schema, and refuses one the schema does not require — an optional subject is server-side
state for exactly the calls that omit it. `stateless_gaps()` is derived from those
declarations rather than listed, which is why it emptied itself as the subjects landed
instead of needing an edit.

| Tool | Subject | Servable statelessly |
| --- | --- | --- |
| `compile_spec` | `document` | yes, and dispatched |
| `build_part` | `spec` | yes, and dispatched synchronously |
| `run_validation` | `spec` | yes, and dispatched |
| `run_fea_validation` | `spec` | yes (task-dispatched) |
| `render_viewport` | `subject` | yes, and dispatched for built geometry |
| `measure_geometry` | `subject` | yes, and dispatched for built geometry |
| `read_scorecard` | `subject` | yes, and dispatched |
| `export_artifact` | `subject` | yes, and dispatched for every format it publishes |
| `build_combination` | `combination` | yes, and dispatched; its handle is rendered and exported by the tools a single part uses |
| `run_study` | `subject` | yes, and dispatched; the subject is a `run_validation` handle, and the edit it proposes is applied only as an ordinary spec edit |
| `list_context` | `folder` | yes, and dispatched when the server was started with `--context` |
| `read_cad_file` | `source` | yes, and dispatched when the server was started with `--context` |
| `describe_part` | `none` | yes, and dispatched: it reads only the shipped element catalog, which no call changes |

**The documents land on disk, and that is worth knowing.** Publishing a handle writes the
document it names — a compiled spec, a screened scorecard — under the store root. A spec is
somebody's design, so "the server remembers nothing between calls" is a claim about the
protocol and not about the filesystem. Nothing leaves the machine.

**Where the directory is**, because "delete the directory to clear them" is not an
instruction anyone can follow without it:

| | |
| --- | --- |
| `$ANVILATE_SUBJECT_STORE` | used as-is when set — point it somewhere deliberate |
| else `$ANVILATE_DATA_HOME` | `<that>/subjects` |
| else | `~/.cache/anvilate/datasets/subjects` |

Or ask, rather than reconstruct it:

```bash
python -c "from anvilate.store import subject_store_root; print(subject_store_root())"
```

Deleting it, whole or in part, is safe at any time: nothing evicts anything, and a handle
that no longer resolves is refused by name rather than answered wrongly.

**Editing it is not, and now it says so.** A handle is the digest of its own record, and
`resolve` checked everything about a stored entry except that. Present, decodable, readable
JSON, the right kind — every guard reasoning, in its own comment, from "this is a file
something outside this library wrote" — and none of them asked whether the bytes still hash
to the handle they are filed under. So a stored scorecard whose verdict was edited from
`fail` to `pass` resolved under the handle it was published as, and every reader served the
edit: `read_scorecard` returns the record's document as stored rather than a re-serialisation
of it, and an exported evidence bundle is built from the same record. The invariant was in
`publish`'s docstring — "a store whose files change under a handle is not content-addressed"
— and held on the writing side only.

An entry whose content no longer hashes to its handle is refused by name, saying what it
hashes to instead and that the fix is to delete it and publish again. Restoring the bytes
restores the handle: the check is on the content, not a flag.

**What a client pinned to the old surface is owed.** The four schemas gained a *required*
property, and `compile_spec` and `run_validation` gained one in their output, so this is a
breaking change to the tool surface — which is exactly why the contracts shipped before the
server. No client has integrated; that is what makes it cheap, and that fact has a shelf
life. A client written against the old shapes gets `-32602` naming the missing `subject`
rather than a silent misread, because `additionalProperties` is false on every schema and
`required` is enforced at both ends.

## The request handler

`handle_request()` is a pure function from a decoded JSON-RPC request to the object to
encode back, so a stdio loop, an HTTP handler and a test drive the same code. It serves
`initialize`, `tools/list`, `tools/call`, `tasks/get`, `tasks/update` and `tasks/cancel`, and returns `None` for a notification, which
the protocol says takes no response — including no error response.

**Seven operations are synchronous and `run_fea_validation` is task-dispatched.** Every
catalog operation is backed; partial export-format refusals remain explicit rather than
being answered with plausible-looking placeholders.

`compile_spec` answers with a spec or with the paths that stopped it. A document that does
not validate comes back as a **result**, not a transport error: the output schema requires
`errors` and makes `spec` optional for exactly that, because a JSON-RPC error would tell the
client its *request* was malformed when it was the document. `isError` rides on `errors`
being non-empty, so a client reading only the protocol flag and one reading the structured
content reach the same verdict.

`run_validation` answers with a scorecard — see [screening a spec](spec-screening.md) for
what a Design Spec can and cannot be screened on — and with `next`, the ordered steps the
card calls for ([next-steps 1.1.0](api/schemas/next-steps.schema.json)). Each step names a
tool, what to pass it beside the subject, and why, by one precedence: failed checks whose
inverse solved a value (re-validate at it), other failures (move the named parameter), tiers
the document demands that did not run (`build_part`, `run_fea_validation`), each
declaration a check is waiting on, and, when nothing holds the card back,
`export_artifact` with `review_package`.

**The review package is the finish line.** `export_artifact` with `review_package` writes,
for one content digest, the evidence bundle, the reviewer dossier as text and a manifest
listing both with their digests, into the output folder. It is refused while a check has no
verdict unless `draft: true` is passed; a draft is marked draft in every file (the names,
the bundle's `draft` key, the dossier's first line, the manifest). Writing it records no
review: the dossier still reads "not yet reviewed" and the manifest says `records_review:
false`. Its result's `journey` reads `review_ready` once a non-draft package is written, and
`run_validation` reads the package's manifest from the output folder afterwards: the same
content stays `review_ready`, and a changed design falls back, naming the spec fields that
moved since the package was written.
`anvilate export SPEC --artifact review-package --output DIR [--draft]` writes the same
files at the shell. The same card gives the same steps, and the list
is never empty. Beside it, `journey` ([journey-state 1.0.0](api/schemas/journey-state.schema.json))
states the furthest stage reached (`described`, `screened`, `simulated`, `optimized`,
`review_ready`) and names what holds back each later one. `build_combination` returns the
same pair for a combination, re-checking with `build_combination` itself and ending at
`export_artifact` with `step`; a stage the document does not
call for (no FEA demanded, no study declared) is *not applicable*, never reached.

**A step that solves a value is one you can act on verbatim.** `set` names the path in the
document the caller edits — `element_params.diameter`, resolved from the screen's own
parameter name, which is what the hint carries — and `to` is the solved value at four
significant figures, rounded to the side the lever needs. Rounding to the nearest figure
published the shaft's solved 28.65188969577009 mm as `28.65 mm`, below the solve, so doing
exactly what the step said returned the same FAIL. A sweep over the examples now provokes
each failure, acts on each solved step and requires the check it names to pass.

**A step's arguments are either the tool's own or an edit no tool takes.** Four names --
`set`, `to`, `change`, `declare` -- are the edit to make to the document before calling the
tool again, and a test holds them against every published tool's `inputSchema` so one can
never collide with a real argument name. Every other key is an argument of the tool the
step names, passed as it stands, and a test passes each one through the server's own
argument validation. It had to be written because the only step whose arguments were
literally passable was the only one that could not be passed: the draft export read
`draft: "true"`, a string, and the server refused its own step with `-32602
export_artifact.draft must be a JSON boolean; got str`.

**The results that carry no card say what to do next too.** `build_part` answers with a
B-Rep summary and no scorecard, and its one step is `run_validation`: a solid that exists
states no verdict about itself. `run_fea_validation` answers with a card, and its steps
never name `run_fea_validation` — the tool that runs a tier is also the tool whose result
reports it, so "run the FEA" would be the call that just returned; a T3 entry it could not
evaluate names what it lacks (supports, a load direction, the solver) instead. `export_artifact` with `review_package` carries `next`
only where the card still asks for something, which is to say only for a draft: a package
written whole is the end of the journey, and a step naming the export again would be a loop
with nothing at the end of it. Two of
its decisions differ from
`compile_spec`'s and the difference is the point:

- **A document that is not a Design Spec is a malformed request here.** Its input property
  is declared as the *published Design Spec schema*, not as "a candidate document", so a
  document that does not match it fails the contract the client was handed. `-32602` with
  the paths is where that client should look.
- **`tiers` replaces the spec's own acceptance tiers rather than intersecting them.** A
  caller asking for a tier the document did not demand is asking a question, and today's
  answer for T0 and T1 — a named gap — is more useful than a silent omission.

Everything else ends in a refusal, and the kinds are worth separating:

Every actionable `tools/call` refusal carries machine-readable repair data under
`error.data`. Invalid arguments include `issues` and `remedies`; other refusals include
`remedies`, alongside fields such as `requiredCapabilities`. Each remedy names the tool or
argument to change and the live contract to read, so a client does not have to parse the
human `message` back into an edit. Transport defects such as malformed JSON remain ordinary
JSON-RPC errors because there is no valid tool call to repair yet.

Handler-level argument refusals also carry `Remedy` records before serialization. Each record
requires an action, a concrete subject, and a source; synchronous calls and task workers render
the records to the existing strings at the wire boundary. That keeps the JSON-RPC contract
stable while preventing an internal raised refusal from existing with an empty repair.

- **`-32602`, a bad argument.** Checked against the published input schema — required
  properties present, no property outside `properties`, each value's type, and every
  `enum`, numeric bound and length the schema declares. Deliberately partial: the `$ref`s
  to the spec and scorecard schemas are **not** resolved and nested objects are not
  descended, so a structurally wrong spec passes here and is caught by the operation. A
  handler that reported "valid" after checking three keys would be claiming the schema had
  been applied — which is what the first draft did, letting a `view` of `"sideways"` and a
  `width_px` of 1 through a surface whose own schema names four views and a floor of 64.
  Array elements are held to their `items` schema, which the surface uses in exactly one
  place: `run_validation.tiers` names three tiers because the fourth is task-dispatched.
  Until that was enforced, `T3_fea` was accepted on the synchronous tool, and a misspelled
  tier reached the spec parser and came back as `spec.acceptance.tiers.0` — sending a client
  to look at its *document* for a problem in a different argument.
- **`-32021`, task capability missing.** No longer sent. A client that does not declare
  the Tasks extension gets `run_fea_validation`'s result in the reply, from the same
  handler a task runs (2026-10-09; Claude Code declares none).
- **`-32000`, stateless.** Empty today — every tool names its subject — and kept as the net
  for the next tool that stops declaring one.
- **`-32000`, not dispatched yet.** Empty today. The census remains in both directions: a
  future tool that is neither dispatched nor given a reason fails, and so does a reason left
  behind for a tool that has since been wired.
- **`-32000`, the export cannot be written.** No output folder, a card that does not pass
  (CAD and QIF files are gated, with no override here), or a part with no such artifact.
  Answering `-32602` would tell a client its argument was wrong, which invites a retry
  with a different one.
- **`-32000`, no geometry runtime.** `build_part`, `render_viewport` and
  `measure_geometry` without the `anvilate[geometry]` extra. Until 2026-10-08 this
  arrived as `-32602` "invalid element_params" (or, for a handle, "call `build_part`
  again"), because the missing-extra refusal is a `ValueError` and was re-worded by the
  handler that catches bad parameters. The CLI's `EXIT_UNBUILT` (4) is the same fact.

`export_artifact` writes what the engineer takes away into the server's output folder and
names each file's path, size and SHA-256. From a `run_validation` handle it produces the
evidence bundle (also returned as `{format, bundle, sha256}`, the digest over the bundle's
canonical JSON), QIF results and the part sheet. From a `build_part` handle it produces
STEP, 3MF and, for a flat part, DXF. The tool publishes no `destination` and names no
path: the folder is chosen once, by whoever starts the server.

Three things about it are decisions rather than details:

- **The subject is a screening-result handle, not a spec handle.** What `run_validation`
  publishes is `{spec, scorecard}` — the document and the verdicts it produced — and the
  bundle is built from both, so it carries the inputs a reviewer needs to re-run it.
  Re-screening from a spec handle instead would be a second answer to a question the client
  already holds an answer to, and against tables that have moved it can disagree with the
  card in hand. A spec handle is refused by name — the store carries each record's kind
  precisely so that mistake is caught at the door — and so is a handle from a build before
  the record became a pair, with what changed rather than only that the kinds differ.
- **A card that does not pass still gets a bundle.** `artifact-export` gates the CAD
  artifacts — a DXF somebody cuts from. The evidence bundle is the evidence, including the
  evidence that a part failed, and it carries the screening disclaimer and its own status in
  every case. `anvilate export` does the same at the shell; a surface that refused here
  would be the one that will not tell you.
- **`dxf` and `qif` are refused per format, from the CLI's own tables.** The handler imports
  them rather than restating them, so the two surfaces cannot report different reasons for
  the same gap. It is two tables because the two surfaces do not refuse the same set and
  never did: `_NEEDS_GEOMETRY` is what neither can produce — a DXF — and `_NOT_YET_OVER_MCP`
  is what the shell serves and this tool cannot yet carry. QIF was in the first for a while,
  on the reasoning that it "carries measured characteristics against a built part", which is
  not true of a document the export layer builds from a `BundleSections`. A test asserts the
  MCP refusal for `qif` does not claim geometry — one surface inheriting the other's excuse
  is how that shipped.

## The result is held to the same contract as the request

A published `outputSchema` is a promise about what comes back, and until `result_issues()`
existed the server made that promise and checked nothing. Now a call is checked at both
ends against the same document the client was handed: arguments in, `structuredContent`
out.

**A non-conforming result is refused, not sent.** It comes back as `-32603` naming the
offending property. A client that validates against the published `outputSchema` — which is
the entire point of publishing one — would reject the payload anyway, and it would reject it
without knowing whether the server was wrong or its own pin was.

Both dispatched handlers already conformed when the gate was written, which is the only
state in which a gate like this can be added and stay green. The evidence that it can say
no is three mutated handlers, one per shape the schema forbids: an extra property, a missing
required one, and a value of the wrong type.

The in-process check stops at the envelope, for the same reason the argument check does: it
does not resolve the `$ref`s to the spec and scorecard schemas, so a scorecard that had
drifted from the published document would cross it untouched. That half runs in CI, where
`jsonschema` resolves both references against the **released artifacts** under
`docs/api/schemas/released/` — not against `spec_json_schema()`, which is the same code that
produced the result and would agree by construction — and validates a real result of every
dispatched tool whole.

Writing the gate found a hole it was not looking for, and then the hole turned out to be
the *gate's own shape*. `export_artifact` publishes a `pattern` on its sha256 digest that
the constraint checker did not know, so `"deadbeef"` would have passed as a 64-hex digest.
The check that was supposed to catch that — "every constraint the published schemas declare
is one the check knows" — was a comparison between two **sets of keyword names**, and
adding `"pattern"` to the known set satisfied it while nothing enforced a pattern. `items`
had been sitting in that set unenforced the whole time for the same reason.

So the coverage gate is now a table of probes rather than a set of names: each keyword
carries a schema, a value that schema accepts, and every value it must refuse, and a
keyword with no probe fails. Two more mutations died on the way in — an element check that
skipped the element's *type* passes if the probe's element also declares an enum, because
the enum catches the wrong value first. `pattern` is enforced with `re.search` rather than
`re.fullmatch`, because JSON Schema's `pattern` is an unanchored match and the one pattern
in the surface anchors itself.

### A backing symbol that resolves is not a handler that calls it

`ToolDefinition.backing` names the symbol implementing an operation, and CI has always
imported it. That check cannot see the difference between a symbol a handler calls and one
it does not: `run_validation` declared `anvilate.bundle:assemble_evidence_bundle` for as
long as nothing was dispatched, and went on resolving perfectly well after the handler was
wired to `anvilate.screening:screen_spec`. The declaration is corrected, and what holds it
now is a test that replaces the named symbol with one that raises and requires the call to
raise through it.


## The transport

`serve_stdio()` is the whole of it: newline-delimited JSON in, one line out per request,
flushed each time so a client blocked on a read is not waiting on a buffer. It holds no
state, so restarting it loses nothing.

Two behaviours a client depends on:

- **A notification produces no line at all.** A client waiting for one response per request
  stalls if a notification produces one.
- **A line that is not JSON does not take the stream down.** A stream is not a session: one
  client sending rubbish must not stop the server answering the message after it. The bad
  line gets a `-32700` with a null id and the loop continues.
- **Nor does a defect in a handler.** That rule used to cover only the JSON parse, which is
  the failure it was written about. Anything a handler did not anticipate escaped
  `handle_request`, ended the read loop, and **stopped the server** — with no reply to the
  request that raised and every message queued behind it lost, so a client reading one
  response per request waited forever. Strictly worse than rubbish JSON, which at least gets
  an answer. Such a failure is now a `-32603` naming the exception type, because every firing
  of it is a bug in Anvilate and a guard that hid which one would trade a dead server for an
  undiagnosable one. It never reports the call as having succeeded.

  A malformed record in the subject store reached it: `export_artifact` rebuilt the scorecard
  and spec from what a handle resolved to, and an entry an older release published — the store
  is a directory that outlives a release — failed validation outside any guard. That one is a
  `-32602` naming the handle and what to do about it, because the handle is the thing that is
  wrong; the last-resort guard is what catches whatever nobody has thought of yet.

**`export_artifact` describes what it returns.** Its `bundle` property was
`{"type": "object"}` — the one thing the tool exists to hand a client was the one thing its
published schema said nothing about, because there was no bundle contract to `$ref`. It now
points at [`evidence-bundle/1.0.0`](api/schemas/evidence-bundle.schema.json), so every
dispatched tool's result is a document with a published contract, and the CI check that
resolves those references validates a real result of each one.

**A record that resolves is not yet a record this build can read**, and the two tools that take
a screening handle both check now, in the one reader they share. `read_scorecard` was the worse
of the two and it did not crash: it returned the stored document verbatim, so a card written by
an older release crossed as a **successful** result — `isError` false — carrying three
violations of the versioned scorecard contract its own `outputSchema` `$ref`s. A client that
validates against the published schema, which is the point of publishing one, then rejects the
payload without being able to tell whether the server or its own pin is wrong. The runtime
result check cannot see this: it stops at the envelope, deliberately, because resolving those
references is network-shaped work that does not belong on a path a caller waits on.

[The headless CLI](headless-cli.md) follows the same rule at the shell — one backed command, three refused by name — and its exit codes are the interface a CI job reads.

[Driving Anvilate from a coding agent](agent-mcp-integration.md) is the operator's half of this page: the two-call loop that works today, the two steps of the obvious four-step loop that are not callable, and how to tell the three refusals apart.

## Running it

```bash
anvilate-mcp
```

or `python -m anvilate.mcp`. There is nothing to configure: the surface is the published
catalog, the transport is stdin and stdout, and there is no state to lose, so a client that
restarts the process is exactly where it was.

[`examples/mcp_server_session.py`](../examples/mcp_server_session.py) is the only example in
the repository that does not import the library. It starts the server as a subprocess the
way a client does and holds a short session with it — initialize, list, one real compile,
one document that fails as a *result*, and the three different things the server refuses.

A boolean is not a number, and `isinstance(True, int)` is True in Python — so `width_px:
true` would have been accepted as a pixel count by the obvious type check. Both `number`
and `integer` carry the exception.
