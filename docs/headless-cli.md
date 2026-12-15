# `anvilate` on the command line

All four commands `headless-automation` names are backed; `verify` from
`evidence-attestation`, mating-STEP inspection from `input-ingestion`, the environment
self-check `doctor`, and consented dataset download `fetch` are backed too. Geometry is pattern-limited: `base_plate`,
`cover_plate`, `transmission_shaft` and `timber_beam` build today, and an element whose audited pattern
has not shipped exits 4 naming that gap.

| Command | Takes | Flags | 0 means |
| --- | --- | --- | --- |
| `check` | one or more specs, or a directory; or one product document | `--format`, `--show-work`, `--module`, `--node`, `--profile`, `--item-class`, `--sarif`, `--sarif-category`, `--junit`, `--baseline`, `--write-baseline`, `--summary` | every check passed, or passed with margin to spare |
| `export` | one or more specs, or a directory; one spec for `step`, `3mf` or `ifc` | `--artifact`, `--format`, `--module`; for `step`, `3mf` and `ifc`: `--output`, `--unvalidated`, `--force`; `--ap214` for `step`, `--ifc-schema` for `ifc`; for `review-package`: `--output` (a folder), `--draft`, `--force` | the bundle rolled up clean; for `step`, `3mf` or `ifc`, the file was written |
| `verify` | a DSSE envelope | `--artifact`, `--hmac-key-file`, `--format` | signature, digests and predicate all checked clean |
| `diff` | two specs | `--format`, `--module` | nothing got worse |
| `build` | a spec | `--output`, `--force`, `--format`, `--unvalidated`, `--ap214`, `--module` | a valid, watermarked STEP artifact was written |
| `interfaces` | a mating STEP | `--format`, `--solid`, `--accept`, `--limit`, `--fit`, `--requirement`, `--locator`, `--name`, `--mating-plane`, `--confirmed-by`; kept one release as the same thing: `--accept-contact`, `--accept-gap`, `--accept-mate`, `--basic-size`, `--min-contact-area`, `--min-engagement`, `--min-gap`, `--max-gap` | candidates were measured, any requested artifact was explicitly confirmed, and any requested interface check passed |
| `doctor` | no arguments | `--format` | nothing you can change is wrong (a missing optional extra or an uninstalled FEA solver is listed as optional) |
| `fetch` | a dataset name, or none to list them | `--consent`, `--format` | the dataset is cached and its digest verified (listing always exits 0) |
| `confirm` | the subject handle an MCP result returned | none | every value an agent read was confirmed at this interactive terminal |
| `view` | a spec | `--output`, `--no-open`, `--force`, `--module` | the part sheet was written, whatever its verdict |
| `study` | a study document naming the spec it varies | `--format`, `--output` (a folder for the full record) | a feasible design was found; the spec itself is not changed |
| `combine` | a combination document, or a product document | `--output`, `--picture`, `--exploded`, `--unvalidated`, `--force`, `--ifc-schema` | the combination's or product's card passes |
| `read` | a CAD file, or a folder | `--against`, `--material`, `--unit` | the file was measured, or the folder listed |
| `parts` | an element type, or none to list them | none | the catalog, or that element's fields and example, was printed |

The table above is held to the parser both ways: a flag it names that no command takes,
and a flag a command takes that it omits, each fail the build. So is every command line on
any page of these docs — each one in a shell block is handed to the real parser, so a
renamed command, a dropped flag or a choice that no longer exists cannot ship as
instructions. So is every command the library names in a message: `anvilate <command>` and
the flags it uses have to exist, which is how `anvilate --format json` was caught in the
contract for every `--format json` result, naming a flag that belongs to the subcommands.

Each command's `--help` states its own exit rule, because what counts as failure differs
between them — `diff` returns 0 on a run where every check fails, as long as none of them
got worse. It also ends with one copyable example for that command; a parser-derived gate
requires every command to have one and parses each example exactly as printed.

```bash
anvilate check part.yaml
anvilate check parts/            # every spec under a directory, recursively
anvilate check a.yaml b.yaml
anvilate check stage.product.yaml                        # a product's summary tree
anvilate check stage.product.yaml --node stage/drive[2]  # one node's full card
```

```text
deck_plate: NOT_EVALUATED
  not_evaluated  T1 analytical
                 the Design Spec declares no structural element type, so no discipline-pack screen can be selected from it; build the pack's element and screen that
  governing:     T1 analytical (not_evaluated)
```

**Each check prints the clause it cites**, in brackets under its detail. It is the thing
that separates a scorecard from a spreadsheet, and a check with no clause — a material
resolving, a tier gap — grows no line.

**A failing check prints its repair hint under it**, marked with `→`. Where a design
inverse exists the hint is the value that lands exactly on the required margin — `→ increase
thickness to 12 mm` — so the shell answers "what do I change?" as well as "what failed?". A
check that carries no hint grows no line.

**The governing check is named last because it is what a reviewer reads first.** It is the
check closest to — or furthest past — its limit, and blocking status outranks utilization,
so a check that could not run governs over one at 99% and the card says which. A card with
nothing to govern says *that*: `governing()` is None when nothing blocks and no check
carries a margin, which is an ordinary card of passing deflection checks rather than an
error, and a missing line and a card with nothing to govern must not look the same.

**A directory is searched; a file you name is taken at your word.** The difference
matters. A document *found* by searching that is not a Design Spec is some other YAML file —
a CI config, a lockfile — and is skipped, with a line saying so rather than silently. One you
*named* is an error: you said it was a spec and it is not. An empty search is a bad request
rather than a pass, because "nothing found, nothing failed, exit 0" is the silent green this
command exists to avoid.

**The sweep asks the loader what a spec is**, and it used to ask the `anvilate_spec` key
instead. That key is optional on purpose — see [`anvilate_spec` is a record, not an
assertion](spec-screening.md#anvilate_spec-is-a-record-not-an-assertion) — so a spec written
without one screened when you named it and came back `not a Design Spec, skipped` when the
sweep found it. `examples/padeye.spec.yaml`, the document the README tells you to run, is one.
Over a directory of a passing, a failing and an unevaluated spec all written that way, the
sweep found one of the three and exited 2: a merge gate blocking on exit 1 would have let the
failed part through, and the failure was nowhere in the output.

Declaring `anvilate_spec` is still worth doing, and it is what makes a sweep's refusal
unconditional: a document that *claims* to be a spec is treated as one whatever state it is
in, while a **broken** spec that declares no version is indistinguishable from a stray file
and is skipped like one.

**`check` and `export` search a directory; `diff` and `verify` take a file**, and handing one
of the latter a directory used to answer `[Errno 21] Is a directory: 'specs'`. True, names the
path, and useless — least of all does it say the thing that explains the mistake, which is that
two of the commands *do* take a directory. The refusal names them:

```text
anvilate diff: specs is a directory, and diff takes a file. `anvilate check` and
`anvilate export` are the commands that search a directory for the specs in it.
```

**A file or directory the sweep cannot open is a bad request, not a stray file.** `skipped`
says "this is some other YAML file", and the sweep cannot know that about a file it never
read — so a `*.yaml` it has no permission to open, or a symlink whose target was deleted,
stops the run and names the reason:

```text
anvilate check: specs/bracket.spec.yaml: could not be read (Permission denied), so it was
not screened
anvilate check: specs/private: could not be searched (Permission denied), so the parts in it
were not screened
```

Both used to go green. The file read as a stray one and was reported as such, even when it
declared `anvilate_spec` — the raw-bytes probe cannot read a file it cannot open. The
directory was worse: the search swallowed the error, so a subdirectory of parts produced no
candidates and *no line anywhere in the output*, and from the outside a directory that is
empty and one that cannot be opened look the same. A `latest -> .` symlink is still fine: the
search does not follow directory symlinks, so one part reached twice is counted once.

**A file that will not parse is the third case, and it used to fall into the second.** A
document cannot be recognised by its keys if it cannot be read at all — parsing is what
reveals them — so a broken spec in a searched directory was reported as `not a Design Spec,
skipped` and the sweep carried on to exit 0, over a part nobody screened. The raw text still
tells them apart: one that *says* `anvilate_spec` and will not parse is somebody's broken
spec, and it is a bad request naming the file. A malformed YAML file that claims nothing is
still just a stray file and is still skipped.

**Every refused spec is named in one run, not the first.** The sweep used to stop at the first
broken file it met, alphabetically, so a branch with three broken parts took three runs to
learn about them. Now every candidate that cannot be read, decoded or parsed, and every found
spec that fails to load, is reported before the run exits 3, and a refused run still prints no
card. `diff` names both of its files the same way.

A file you **name** that will not parse is a bad request with the position in it —
`line 8, column 1: the document is not valid YAML — found character '\t' that cannot start
any token`. It used to be a stack trace through PyYAML and exit 1, the code that means a
part failed.

**A document that parses and does not say what it appears to is refused too, and that one
was silent.** A spec declaring the same key twice is a document PyYAML reads happily: it
keeps the last of the two and reports nothing. So a padeye declaring

```yaml
constraints: {min_safety_factor: {value: 10.0, origin: user_stated}}
constraints: {min_safety_factor: {value: 2.0, origin: user_stated}}
```

was screened against 2.0 and **passed**, with the 10.0 its author wrote absent from the card,
from the stderr lines and from the evidence bundle — a declaration the user made that nothing
answered, arriving through the document rather than through a field name. It is a bad request
now, and both marks are in it, because one of them is not enough to act on:

```text
anvilate check: line 9, column 1: the document is not valid YAML — the key 'constraints' was
already declared at line 8, column 1, a key declared twice silently discards the earlier
declaration, so the document does not say what it appears to
```

Refusing is what the YAML specification says to do — "it is an error for two equal keys to
appear in the same mapping node" — and it applies at any depth and in either syntax, since
the duplicate a generator writes is nested or inline rather than pasted at the top level.

**The other document that parses and means something else is a number.** PyYAML implements
YAML 1.1, whose resolver reads `020` as **16** and `1:20` as **80**. A thickness typed with a
leading zero — out of a padded column, a CAD export, or somebody lining a table up — was
silently a different thickness, and every check downstream was correct arithmetic on the
wrong number:

```text
anvilate check: line 15, column 16: the document is not valid YAML — '020' is read as 16, a
number written this way does not mean what its digits say — YAML 1.1 reads a leading zero as
octal and a colon as sexagesimal — so the document does not say what it appears to
```

A scalar YAML resolves to a number has to agree with the base-ten reading of the same text,
which leaves every number a spec is actually written with alone — `20`, `-3`, `+7`, `20.5`,
`.5`, `1.5E-3`, and `20_0`, since underscores group digits the same way in YAML and in
Python. `.inf` and `.nan` are refused for the other reason: nothing downstream has a defined
answer for a dimension that is not a finite number.

That second rule started out checking the *spelling*, which caught `.inf` and missed
`1.0e+400` — an overflow to infinity that agrees with its own base-ten reading and looks like
an ordinary number. It is on the value now. And the same claim is enforced a layer in, where
it belongs: the Design Spec's "no field of a document is an infinity or a NaN" rule walked
top-level fields only, so `element_params` — a free-form mapping, and where a screened
dimension actually lives — was exempt. A lifting lug `1e400` mm wide compiled at the shell and
answered `-32603 Internal error` over MCP, raised by the canonical-JSON writer at the far end
of the call with no field named. The walk goes into mappings and sequences now and names the
path it found: `element_params.width is inf`.

The same walk carries the other bound a free-form mapping needs. A document nested 400 levels
deep compiled too, and `canonical_json` answered it at the far end of the call with
`-32603 Internal error: compile_spec raised ValueError: Circular reference detected` — an
internal error for a client's own input, naming a circular reference that does not exist,
because that is what Python's JSON encoder says when it runs out of depth. A document that
nests past 32 levels is refused at validation now, naming the field. The deepest Design Spec
this repository ships is five levels, and a rule holds the bound comfortably clear of that.

The third bound on that walk is on the strings, and it is the one nothing carried at all. A
number has to be finite and a document has to nest inside 32 levels because something at the
far end of the call has to be able to answer it — and a string has the same far end.
`description` set to two megabytes of `A` was accepted here, cost 14.6 seconds at the front
door alone, and then travelled into every rendering, both exports and the signed attestation.
A document does not state a string longer than 4,096 characters now, values and mapping keys
alike, and the refusal names the path: `element_params.finish is 4,097 characters`. The
longest string any spec here states is a 64-character description.

Every one of those refusals is printed as a sentence rather than as a pydantic error. Two
things used to ride along with each. `Value error,` is the label pydantic puts on a message
one of this library's own validators wrote, and nobody reading `anvilate check` needs it; and
a rule that holds for the whole *document* has no field to name, so the obvious `loc: msg`
gave `anvilate check: : Value error, description is 5,000 characters` — a doubled colon with
nothing between. All four document-level rules land there. A field-level refusal still names
its field, because that is the part a reader acts on: `name: this field is 5,000 characters`.

Five surfaces composed that line by hand — the shell, two MCP tools, the attestation
verifier's problem list, and a screening scorecard's detail — which is why all five wore both
warts, and why one of them had already invented a local `<element>` to paper over the empty
location. One renderer now, and a census over the source holds the five to it.

Breadth is the fourth axis and the last one a document has. 500,000 `load_cases` were
accepted, and every one of them then went on to be screened, rendered, exported and signed. A
document does not state a collection of more than 1,024 items now, mappings and lists alike,
and the refusal names the field: `load_cases holds 1,025 items`. What the bound does not buy
is the reading — those load cases are 17.7 MB of YAML, and parsing them is 22 of the 23
seconds the front door spends, against 1.2 for building the models — so there is no earlier
place to put it that would help. It is about what happens after. The widest collection any
spec here states is eleven keys.

Those four bounds were the Design Spec's and nothing else's, and a spec is not the only
document this tool reads back. `anvilate verify` reads a **scorecard** out of a signed
attestation predicate, and two MCP tools read one back out of a subject store — content this
tool did not write, travelling into exactly the same renderings, exports and signatures. A
2 MB `detail` was accepted there, and 200,000 entries in 2.2 seconds. A scorecard is held to
the three size bounds now, and so is every model one holds: a derivation, a symbol value, an
uncertainty, a repair hint. The longest string a card this repository screens states is 282
characters and the widest collection is twelve entries.

The finite-number rule is deliberately **not** among the three. A requirement that is
infinite is not a requirement, which is why a spec is refused for stating one — but a check
with zero demand has an infinite safety factor, and this tool computes, records and reloads
one on purpose. An infinite requirement and an infinite result are different objects, and
only the first is refused.

The premise the walk rests on is that a sub-model has already run the rule on itself, and
that premise had never been checked. Asserting it over the annotation graph found eight
models under the **spec's own** front door that nothing bounded — `Provenanced` above all,
because the walk unwraps `.value` to reach the quantity a constraint states, which reads as
covering the wrapper and covers only its payload. `min_safety_factor.rationale` at two
megabytes compiled, exactly as `description` once did.

Each of those doors was found by remembering the last one, so the remembering is a gate now:
every `model_validate` in the library is resolved to the class it reads into and held to the
bound, or written down with the reason it is exempt — an envelope whose payload *is* the
document it signs, a model re-reading its own values, a YAML table this package ships. It
found three more the same afternoon. `SourceRecord.sources` comes out of a signed predicate
and accepted 500,000 of them, which its own `__str__` joined into 1.5 MB on one line. A
**calc record** loaded back by `report_from_record` turned a 2 MB title into 4 MB of HTML.
And `FetchProvenance` is read from a `.provenance.json` sidecar in a cache directory that is
an ordinary user-writable folder.

The other half of a front door is the shape of what arrives, and the same census run against
it found seven public functions answering an ordinary mistake with Python's own error. The
sharpest is `parse_spec`: the "spec must be a mapping" guard lived in `load_spec_yaml` **one
line above its call to it**, so the YAML path refused a top-level list with a sentence and
`parse_spec(json.load(handle))` — the way a caller loads a JSON spec — answered `'list'
object has no attribute 'get'`, which `anvilate` does not even catch. `report_from_record`
had two careful guards and indexed blind above and below them. And three functions taking a
sequence of models were called with **one** of them, which a pydantic model answers by
iterating its own field and value pairs, so a single verdict arrived as a two-item suite.
Every one of them refuses with a sentence now, and a gate holds the shape: an
`AttributeError`, a `KeyError` or an `IndexError` out of a public entry point is a traceback,
not a refusal.

Running a walk on every model a screen builds is not free, and the first version of it made
`screen_spec` — the library's hottest function — thirty times slower. Almost all of that was
two things that read as cheap and are not: `getattr(model, "value", model)` on a pydantic
model with no such field, which builds and raises an AttributeError at 14 microseconds a
call, and iterating `model_fields`, which is 11.7 microseconds under pydantic 2.13. Unwrapped
by declared field and with the names read once, the walk costs about 0.05 ms on the bracket
against 0.02 without it, on a command whose YAML parse alone is ten milliseconds.

The same range has an upper end on a **citation**, and for the same reason one end of it was
already refused. A citation that is present and blank is refused because it reads as filled in
every rendering and follows nowhere; a citation of a hundred thousand characters reads as
filled too, and it is what `parse_citation` scans — on a scorecard that arrives from the
subject store or out of an attestation envelope, neither of which this tool wrote. A citation
or a name is at most 1,024 characters, and a ratchet in the suite reports when the longest
citation the library builds reaches half of that — before the first real standard is refused.

A `<<:` merge key still works, and a key the document sets locally still overrides the merged
one. That is not an exception to the duplicate rule — the check runs over the keys as
authored, before the merge is flattened into them.

**A file that will not *decode* is the same case one layer earlier.** Every document these
commands read is UTF-8, and a file that is not gets a bad request naming what wrote it:

```text
anvilate check: bracket.spec.yaml: is UTF-16 (little-endian), not UTF-8 — every document
this tool reads is UTF-8. Re-save it as UTF-8 (in Notepad, 'UTF-8' rather than 'Unicode').
```

That is the ordinary way to arrive at one — Notepad's "Unicode" save writes UTF-16 with a
byte-order mark — so the refusal names the encoding and the remedy. Without a mark there is
nothing to name and it reports the offending byte and its offset instead, which is what a
binary file named by mistake gets. This too used to be a stack trace, through
`<frozen codecs>`, and exit 1: `UnicodeDecodeError` is raised on the way from bytes to text,
before any parser sees a character, and it descends from `ValueError` rather than from
`OSError` — so it fell through both the guard around the open and the guard around the parse.

In a searched directory the decision is the same as for a broken one, and it is taken on the
raw bytes: a file whose bytes say `anvilate_spec` in UTF-8 or UTF-16 is somebody's spec and
stops the run by name, and anything else is a stray file and is skipped. A thumbnail that
landed in a specs directory is not a part; a spec somebody saved from Notepad is.

**The last line says how much of the run was affected**, not just the worst verdict:
`60 specs: FAIL — 2 failed, 58 passed`. The `N specs: WORST` prefix is unchanged, because a
log filter greps for it, and the counts come after — `60 specs: FAIL` over a run where 58
passed reads as sixty parts that failed, and a reviewer scanning a CI log could not tell two
broken parts from sixty. Blocking counts appear only when non-zero, so an all-passing run
stays `4 specs: PASS — 4 passed` rather than three zeroes to read past. It is the same
argument `Scorecard.__str__` makes one level down about `scorecard FAIL (2 checks)`.

Over many specs each block carries its path as well as its name — two parts in a repository can share one, and a run that printed the name alone gave two identical blocks and no way to tell which was which. A single named spec keeps the bare name, since the caller supplied the path. Over many specs the exit code is the worst verdict found, so one failing part fails the
run — what a merge gate needs.

**Every blocking check goes to stderr**, with the spec it came from, which is what a CI log
shows:

```text
anvilate check: parts/deck.yaml: not_evaluated: T1 analytical — the Design Spec declares no structural element type...
```

A check that could not run is listed too and labelled as such. It blocks exactly as hard,
and calling it a failure would be a different claim. A passing card writes nothing to
stderr at all.

`--format json` prints a versioned document with `{"command": "check", "specs": [...]}` —
one object per spec with its path, its name and its whole scorecard. A list whatever the
count, because a shape that changes with the number of arguments is a shape every caller has
to branch on, and the branch is wrong the first time a directory happens to hold exactly one
spec. Every JSON-producing command also carries `schema` and `schema_version`; every
result shape is published at
[`cli-output.schema.json`](api/schemas/cli-output.schema.json).

### Check the environment before debugging a design

`anvilate doctor` checks the five runtime areas the onboarding contract names: FEA solver,
geometry kernel, MCP server, viewport prerequisites, and bundled database
integrity, then the optional DXF reader and writer, IFC writer, PDF reader and volume mesher. Each gets its own line,
and every failure carries a concrete next action. An optional extra that is not installed
reads `optional`, with the one command that installs it on this platform and through the
channel this copy came from (`pip`, `pipx` or `uv tool`); it does not fail the report, and
every tool that needs it refuses with the same sentence. An extra that is installed and
fails its probe does fail it. With the `geometry` extra installed, the kernel check builds a valid probe solid and
reports the build123d and OCCT binding versions, and the viewport check renders a probe
image. The FEA check looks for CalculiX exactly as the T3 run does (`ANVILATE_CCX`, the
active conda environment, then the path). An admitted 2.24 passes with its path and SHA-256;
none found reads `optional` with the conda install command and does not fail the report; one
that is configured and refused (another version, say) fails it, because the T3 run would
refuse it too. The
MCP server check builds the tool catalog in-process and confirms every tool schema carries
the schemas it references, so an agent can use it offline; it opens no connection. Anvilate
runs no language model of its own: your agent is the model. Database
integrity is proved by loading the bundled resolver and counting its material and component
designations, and by re-verifying every dataset `anvilate fetch` has cached: one that no
longer matches its published digest fails the item and names the fetch that replaces it. `--format json` emits the same report
under the published CLI output schema.

### Download a dataset Anvilate may read but not ship

Some reference data is free to download and not free to redistribute, such as AISC's
shapes workbook. Anvilate never bundles it and never downloads it on its own. `anvilate
fetch` is where you agree to download it:

```bash
anvilate fetch                          # list each dataset, its licence and whether it is cached
anvilate fetch aisc-shapes              # say what would be downloaded, download nothing, exit 3
anvilate fetch aisc-shapes --consent    # download, verify the SHA-256, cache with provenance
```

The download goes to `$ANVILATE_DATA_HOME` (default `~/.cache/anvilate/datasets`) with a
sidecar recording the source, URL, licence and today's date. Every later read is offline
and re-verifies the digest. A payload whose digest is not the published one is refused and
nothing is cached (exit 1). The recipe's URL must be https, and so must every redirect the
download follows: urllib's own handler would have followed one to `http` or `ftp`, and a
digest proves the bytes without saying anything about the transport that carried them. A refusal that needs a dataset, such as `section: W12x26`
without the AISC workbook, names this command. Agents cannot consent over MCP: the
download is your decision, so an agent should ask you to run it.

`anvilate --version` reports what is **installed**, not `anvilate.__version__`. A script
asking a tool its version is asking what it is running, and a module constant answers what
somebody last typed — the same defect as a hand-written bill of materials, one file over.
The two are kept equal by a gate over all three places the version is written:
`pyproject.toml`, the module constant, and the installed distribution.

### `--show-work` prints the formula behind the number

The text rendering shows a safety factor; `--show-work` shows where it came from — the
governing formula, the values put into it, the result, and a line per symbol:

```text
  pass           padeye net tension
                 safety factor 6.67 vs required minimum 2.00
                 [ASME BTH-1 §3-3]
                   σ_t = P / ((W − d) · t)
                   σ_t = 60.0 kN / ((120.00 mm − 40.00 mm) · 20.00 mm)
                   σ_t = 37.5 MPa
                 where:
                   P = 60.0 kN  (magnitude of the lifted load)
                   W = 120.00 mm  (lug width across the hole)
                   d = 40.00 mm  (pin hole diameter)
                   t = 20.00 mm  (lug plate thickness)
                   σ_t = 37.5 MPa  (net-section tensile stress)
```

It is the same block [the calculation report](calculation-reports.md) prints, through the
same renderer, so the two cannot drift — **and in the units the spec declares.** A document
saying `units: US` prints its work in kip, inches and ksi; one saying `SI` prints mm and
MPa. That line of the document says what its reader works in, and `check` used to read past
it. `--format json` has always carried the derivation;
this is the half a person reads. A check with no derivation prints
`[derivation not rendered]` rather than being left out — a check missing from the listing
reads as one whose formula was not worth showing, and those are different things. Where the
check declares *why* it has none, the whole declaration is the label:
`[no formula to render — a lookup, not a calculation: Service Class 0 is the standard's own
exemption from fatigue analysis…]`. Nothing is owed there, and the three words alone could
not say so — nor could them plus the reason, which still opened every finished absence with
"work is missing". The screen's own resolution, classification and stack-up checks all
declare, so a card carries these lines routinely rather than only in the lifter's case.

## The exit code is the interface

A CI job reads the code, not the text, so the code follows the scorecard's own rule rather
than collapsing to pass/fail:

| Code | Meaning |
| --- | --- |
| 0 | every check passed (or passed with margin to spare) |
| 1 | a check failed |
| 2 | the card could not be fully evaluated — **not a pass**, and not a failure |
| 3 | the request was wrong: a usage error, a missing file, a document that is not a spec |
| 4 | the operation is specified but unbuilt |
| 5 | Anvilate itself failed unexpectedly; retry once, then report the diagnostic as a bug |
| 130 | the run was cancelled (Ctrl-C). Its own outcome, never a verdict: stderr says how far it got, `--format json` writes `outcome: "cancelled"` with what it completed, and nothing is reported as a result. `study` is the one command that answers instead: a search ends at the next batch boundary and reports the best design it reached, with `interrupted` true, so the work is not thrown away — the exit code still says the study it was asked for did not finish |
| 6 | every check ran and met its limit, and one is inside a caution band its document declared, such as a keepout's clearance margin — **not a pass**, and not a failure |
| 141 | whoever was reading the output stopped before it was all written (`anvilate check … \| head`): 128 + SIGPIPE, the code `cat` and `grep` give in the same place. Not a verdict; run again without the early reader to get one |

### The JSON says what the text says

`--format json` used to carry the checks and nothing else — not the card's verdict, and not
the governing check. The verdict is recoverable from the exit code. **`governing` is not
recoverable at all**: it is the worst check by a specific ordering, and a consumer left to
work it out from `entries` is reimplementing `Scorecard.governing()` at every call site that
reads this output. Both are carried now, per spec and for the run:

```json
{"schema": "urn:anvilate:schema:cli-output:1.78.0",
 "schema_version": "1.67.0", "command": "check", "status": "fail",
 "specs": [{"name": "deck_plate", "path": "a.yaml", "status": "not_evaluated",
            "governing": {"name": "T0 geometry", "status": "not_evaluated"},
            "scorecard": {"entries": ["..."]}}]}
```

`verify --format json` was missing three of the report's conclusions for the same reason —
`status`, `attested`, and the toolchain the envelope records are computed rather than
stored, so a plain model dump left all three out. **`attested` is the consequential one.** A
consumer reading `signature_state: symmetric_verified` and nothing else concludes the
envelope is attested, which is exactly what the text headline exists to correct: a shared
secret proves the envelope was not altered and says nothing about who made it. All three are
carried, and one reader supplies the toolchain to both renderings.

`export` carries the same roll-up: `status` at the top of the payload, a
`N bundles: WORST` line at the end of the text, and the exit code — all three from one
computation, because three renderings of one run that can disagree eventually will.

`diff --format json` is the same rule taken one step earlier. The text rendering used to
**be** the comparison — the sections were assembled as strings, and the exit code was worked
out a second time, separately, from the two cards. A machine-readable diff written as a
second renderer would have been a second answer to "what moved", free to drift from the one
a human reviewer is shown. So the comparison is built once as data, and the text, the JSON
and the exit code are all read off it.

`governing` is `null` rather than absent on a card with nothing to govern — an ordinary card
of passing checks that carry no safety factor — because a missing key and a card with
nothing to govern must not look the same. That is the rule the text line already followed.

Each checked spec also carries `margins`: the conservatism the spec declares under
`constraints.margins`, with every entry, each quantity's cumulative and code-required
products and itemized multiplication, the dominant entries, and any same-kind factors from
two origins named as a possible double count. It is present with empty lists when the spec
declares none. The text rendering prints the same ledger under the card, only when there is
one, and the verdict and exit code never read it. See [the margin ledger](margin-ledger.md).

Each checked spec also carries `needs`: the count of checks that could not run, the
consolidated [needs report](declaration-needs.md) — one item per missing declaration with
what it takes, where a value may come from, how many checks it unblocks and which ones — and
the sentence stating that the order is leverage and not importance. The text rendering prints
the unevaluated count under the card in both directions, zero included, and the report
indented under it when there is one, so a directory run's one-blank-line-per-spec layout is
unchanged. Neither reads the verdict or the exit code.

Each checked spec also carries `failure_modes`: the catalogued
[failure modes](failure-mode-coverage.md) that apply to what the document declares, each
with its state — addressed by a check that ran, left to a physical test, or unaddressed —
its discovery stage and its citation, beside the size of the catalogue they were drawn from
and the caveats that the catalogue is a floor and that a document cannot yet state three of
the four applicability keys. The text rendering prints the same report under the card when a
mode applies. Neither reads the verdict or the exit code.

The published schema is a closed union: unknown fields and fields from the wrong command
variant do not validate. Evidence and QIF export documents additionally carry `artifact`,
so a script can select the variant without inspecting its payload. The schema is generated,
checked against real results from every backed JSON path, and frozen at each version. A
changed shape under the same version therefore fails CI.

A refusal requested with `--format json` is data too. The established diagnostic remains on
stderr, while stdout carries `outcome: "refused"`, the same diagnostic lines, exit code 3
or 4, and a remedy. A gated export retains verdict code 1 or 2 in the same form. This also
covers parser errors and unsupported build patterns, even though those paths stop before a
normal result exists. A completed build has its own result variant carrying the pattern,
dimensions, semantic face tags, kernel-computed volume, output path, and digest.
Scripts therefore never have to switch back to scraping prose precisely when an invocation
goes wrong.

The remedy is the refusal's own when it has one. A spec that fails validation says what to
do about each problem: a missing required field gets a line of YAML that validates, and an
unknown field gets the nearest real field name.

```json
"remedy": "Add `manufacturing` to the document, for example `manufacturing: {process: cnc_milling}`. Remove `material.rf`, which `material` does not have (did you mean `ref`?)."
```

The same remedies reach an element's parameters, on the card line that says they do not
build: `hole_dia` is told it nearly names `hole_diameter`; `load: 60 kN` is shown as
`{magnitude: 60, unit: kN}`; and `milimeter` is asked whether it meant `millimeter`. An
empty file is told it is empty, along with the six fields to start from.

A refusal that states no remedy of its own, such as a file that does not exist, gets a
generic one naming the command. An unexpected defect uses the sibling `outcome: "error"` variant and exit code
5, so a broken tool cannot be mistaken for a rejected input or a failing part.

### A missing geometry pattern is refused by name

`build` routes the spec's `element_type` through the audited pattern registry. A
`base_plate` produces STEP; a `lifting_lug` currently exits 4 and says that no audited
geometry pattern is registered for that tag. This keeps "the command is working" separate
from "this pattern has shipped," without executing arbitrary code from a document.

### A code 3 has to say what to write

The likeliest way to get one is a hand-written document, and the likeliest mistake in one is
writing a provenanced value bare:

```yaml
units: SI                 # what you would naturally write
```

```yaml
units:                    # what the IR asks for
  value: SI
  origin: user_stated
```

Every value in a compiled spec carries where it came from, so `units` is a wrapper rather
than a scalar. The first form used to be refused with `Input should be a valid dictionary or
instance of Provenanced[UnitSystem]` — pydantic's own message, naming a Python generic to
somebody holding a YAML file, on this command and on the MCP `compile_spec` surface alike.
It now names the shape to write, the three legal origins, and the one that also needs a
rationale.

A bare value is **not** taken as `user_stated`. Where a number came from is what the wrapper
records, and inventing an origin for one that states none is the same silent green the
scorecard refuses to give.

**Code 2 is the one that matters and No-silent-green settles it.** A screen that could not
run is not a screen that passed, so a merge gate on `anvilate check` must not go green on
it. Keeping it distinct from 1 lets a caller that genuinely wants "nothing failed" say so
deliberately, in one place, rather than getting it by accident everywhere:

```bash
anvilate check part.yaml || [ $? -eq 2 ]   # accept a not-evaluated card, on purpose
```

**What counts as failure differs per command, and each `--help` says so.** The program's
own description used to state `check`'s rule — "exit 0 only when every check passed" — as
though it were the program's, and it is false for `diff`, whose 0 means nothing got worse
and which returns it on a run where every check fails. The first thing a user reads was
contradicted by a command in the same help output.

**A usage error is a bad request, not a verdict.** `ArgumentParser.error` exits 2,
hardcoded — so for one commit `anvilate frobnicate`, `anvilate` with no command, and
`anvilate check` with no file all came back with the code the line above tells a CI job it
may accept, and a typo read as a screen that ran and could not conclude. Every usage error
is 3 now. `--help` still exits 0, because asking for help is not a failure.

The mapping is a total map over the four scorecard statuses, so a fifth status is a
decision somebody has to make rather than a silent zero.

### Shell completion

`anvilate --completion bash` (or `zsh`) prints a completion script and exits:

```bash
eval "$(anvilate --completion bash)"
```

The script is read off the command-line parser itself, so every command and every option it
completes is one the parser defines, and a flag added tomorrow completes without anyone
editing a list.

### Progress and width

Anything that can run past the two-second responsiveness threshold says what it is doing,
so a slow run is never mistaken for a hung one. `anvilate check` over a directory prints
`[i/n] screening <path>` to stderr as it goes, `anvilate export` prints `[i/n] assembling the
bundle for <path>`, and `anvilate build` names the geometry build it is running without a
count it does not have. `anvilate study` prints `[2000/4000] <study>: best 12.6` once per
batch of designs — the evaluations against the study's own budget, and the best objective so
far, or `nothing feasible yet` while nothing has passed. After the first spec finishes, a sweep adds the time left, estimated
from the specs already screened and labelled as an estimate; before that it gives none. A test holds every command that sweeps specs to the one progress
helper, so a new silent sweep fails, and a second one reads `tools/responsiveness/budget.json`
against the command list: every command is either timed there or carries the reason it is
not, and a command budgeted above the threshold must be able to print a progress line, which
is read from the source rather than claimed in prose. `doctor`, `read` and `combine` each
failed that when it was written -- `doctor` worst, since it probes the geometry kernel and
said nothing until all four probes had finished. It does this only when stderr is a terminal: piped
or redirected, the run prints no progress, and stdout is byte-identical either way. On a
terminal, text output is also wrapped to the terminal's width, each continuation indented
under its line and no word broken; a pipe, a file and `--format json` get the lines exactly as
written.

### On a terminal that cannot print Unicode

The text output carries clause signs, arrows, inequality signs and µ. On a stream that cannot
encode them — a dumb terminal, `LANG=C`, a CI log opened as ASCII — `anvilate` used to stop
with exit 5 and print nothing. Now each character the stream cannot take is spelled in ASCII
a reader can follow (`§` as `Sec.`, `→` as `->`, `≤` as `<=`, `µ` as `u`), and `?` stands in
for the rest. JSON is written with `\u` escapes, so on any stream it decodes to the same
document. A UTF-8 terminal sees exactly what it always did.

## `anvilate export`

```bash
anvilate export part.yaml              # the evidence bundle, rendered
anvilate export parts/ --format json   # one bundle per spec in the tree
```

`export` takes the same paths `check` does — a file, several files, or a directory searched recursively — because CI publishing bundles for a repository should not be a shell loop in a script nothing type-checks. The evidence bundle is assembled from a scorecard, so it needs no geometry — and the exit
code is the bundle's own roll-up, which is never better than its worst section.

**What comes out is the document, not the roll-up.** For a long time this command printed
`BundleSections.render()` — the layer summary, whose checks line says `3 run, 1 failing`
and names none of them. A reviewer holding that output could not tell which check failed,
at what margin, or against which clause. It prints `render_document()` now: the same
roll-up, then every check with its detail and its citation, then the spec those verdicts
were computed from, then the disclaimer. The spec block is the YAML you can paste back into
`anvilate check`: a reviewer holding only this output can re-run the analysis and get the
same card, which is the scenario `artifact-export` asks for and a test now performs. See
[the evidence bundle](evidence-bundle.md) for why the roll-up still exists.

**DXF builds before it draws.** For the audited `base_plate` and `cover_plate` patterns,
the command builds the B-Rep, reads the validated plan dimensions from the built result,
and emits a deterministic millimeter DXF to stdout:

```bash
anvilate export --artifact dxf validated-plate.yaml > validated-plate.dxf
```

Rectangles are centered closed polylines on `OUTLINE`. Circular and annular covers use an
`OUTLINE` circle and, where present, a concentric circle on `HOLES`. The DXF header carries
the export authorization metadata. A card that fails or cannot be evaluated produces no
drawing and points to the evidence bundle; an unsupported geometry pattern exits 4 naming
the missing audited pattern. So does a shaft or a timber beam, which builds but has no flat
cut profile: the refusal names the plate patterns DXF draws and points to `anvilate build`
for the part as STEP. Repeated exports of the same built geometry produce identical
bytes and SHA-256 digests. `--format json` carries those exact bytes as UTF-8 text plus the
digest.

**QIF results come out of the same command, and used to be refused beside the DXF.**

```bash
anvilate export --artifact qif part.yaml > part.qif
```

The reason given for refusing them was that "QIF results carry measured characteristics
against a built part", and that is not true: `export_qif_results` takes a `BundleSections`
and touches no geometry, which is what [`artifact-export`](../openspec/specs/artifact-export/spec.md)
asks of it, what [quality interchange](quality-interchange.md) is written about, and what
`examples/lug_scorecard_as_qif.py` has shipped since the module landed. The command was
refusing a capability the library already had — the same mistake, one level down, as
refusing `export` whole.

**The export gate applies here and does not apply to the bundle.** A QIF results file is a
CAD artifact in `artifact-export`'s sense: it is the document a quality system measures a
part against. The evidence bundle is the evidence *including* the evidence that a part
failed, which is why it prints for any verdict. So a card that does not pass gets no QIF,
in the gate's own words plus a remedy the shell has:

```text
anvilate export --artifact qif: bracket.yaml: export is gated on the acceptance checks
passing, and these did not: T1 analytical. …
anvilate export has no override: exporting past a failing card is a deliberate act by
somebody who has read it. `--artifact evidence-bundle` is served whatever the verdict and
carries the failure.
```

There is no `--override`. `authorize_export(card, override=True)` exists so that exporting
past a failing card is a deliberate act by somebody who read the card, and a flag on a
CI-facing command is the opposite of that.

The spec digest in the document's header is over the spec's own canonical JSON, not over the
file's bytes: two YAML files differing only in whitespace are one revision, and the MCP
surface holds the parsed document rather than the file it came from.

`export_artifact` over MCP produces the same artifacts, held equal by a test: the three
`export` names above, plus STEP and 3MF (which `build` writes here), IFC, and the part sheet
(which `view` writes). The two surfaces agree on the bundle by value: `export_artifact`
returns the same bundle document for the same spec, compared in
`tests/test_surface_parity.py`. Where a document goes differs. The CLI prints it or writes
the path you name. The MCP tool writes into the one output folder the server was started
with (`anvilate-mcp --out DIR`) and names the file in its reply, because a path an MCP
client names is a capability the server does not grant.

**Both gate the same way.** A CAD or QIF file is written only for a card that passes, at
either surface, and the MCP surface has no override. The bundle and the part sheet are
produced whatever the verdict.

**The bundle goes to stdout, and that is deliberate.** Every artifact-emitting entry point
in the package takes a mandatory `ExportAuthorization` ([export gating](export-gating.md)),
and there is no bundle *writer* behind that gate. Printing is not emitting — a caller
redirecting the output is doing their own act — and a file-writing path here would be the
first one outside `anvilate.export`, which is exactly the bypass the gate exists to prevent.
A test asserts the command creates no file anywhere.

## `anvilate interfaces`

`interfaces` imports one local mating-part STEP and deterministically lists planar faces
and regular equal-diameter through-hole patterns. It reads B-Rep geometry and shared edge
topology, not STEP mate metadata and not an LLM:

```bash
anvilate interfaces mating.step
anvilate interfaces mating.step --format json
anvilate interfaces assembly.step --solid solid-64934fb6edee
anvilate interfaces assembly.step --accept contact-8569e40e0840 \
  --name housing_to_plate --confirmed-by "R. Engineer" --format json
anvilate interfaces assembly.step --accept planar-gap-bff757cde0a6 \
  --name seal_gap --confirmed-by "R. Engineer" \
  --limit min-gap="0.5 mm" --limit max-gap="1.5 mm" \
  --requirement "Drawing A-101, note 7" --format json
anvilate interfaces shaft-assembly.step --accept cylindrical-mate-60dd2b4091cd \
  --name bearing_journal --confirmed-by "R. Engineer" \
  --fit H7/g6 --limit basic-size="10 mm" --format json
anvilate interfaces mating.step --accept pattern-d32fc45f9b2e \
  --locator locator-506abe765ff1 \
  --name motor_mount --mating-plane motor_mount_face \
  --confirmed-by "R. Engineer" --format json
```

One `--accept` takes any candidate, because its id says what it is: `pattern-`, `contact-`,
`cylindrical-mate-` or `planar-gap-`. One `--limit NAME=QUANTITY` states any limit:
`min-contact-area`, `min-engagement`, `basic-size`, `min-gap` or `max-gap`. The flag per
kind and per limit (`--accept-contact`, `--min-gap` and the rest, named below) stay one
release and mean the same; saying one thing both ways is refused.

```text
mating.step: 6 planar interface candidates
  plane-30576f1f0651  area 7685.84 mm²  center (0, 0, 0) mm  normal (0, 0, -1)
    pattern-d32fc45f9b2e  4 × ⌀10 mm on ⌀72.111 mm pitch circle
  note: candidates are measured suggestions only; confirm one before creating an interface contract
```

Face, pattern, and (for a multi-solid file) solid IDs are hashes of rounded measured
geometry, so re-importing unchanged geometry returns the same identities without depending
on kernel face or solid order. Every candidate from a multi-solid file names its `solid_id`,
and a confirmed result preserves it. The `solids` collection gives each ID's measured volume,
centroid, and axis-aligned minimum and maximum bounds, making opaque IDs recognizable without
trusting STEP labels. For different solids whose planar faces oppose in the exact same plane,
the kernel measures the common face and reports a contact candidate only when that overlap
has positive area. A gap, however small, is not contact. Separated opposing faces with
positive projected overlap are reported separately as a planar gap, carrying face and solid
IDs, separation, overlap area, and a directed axis.
The result does not impose a maximum acceptable gap. One inward bore cylinder and one
outward shaft cylinder on different solids become a cylindrical mating candidate only when
their axes coincide and their axial spans overlap. It carries both measured diameters, signed
diametral clearance (`bore - shaft`), and axial engagement. A single-solid result omits the
multi-solid collections and per-face field, preserving the existing JSON shape. The JSON
also carries the source file's SHA-256 digest and every hole center. A successful scan exits
0 even when it finds no regular pattern; that is a completed measurement, not a passing
engineering verdict.

Every distinguishable solid pair also undergoes an exact B-Rep common-volume operation.
Strictly positive overlap produces a stable `solid_interferences` candidate carrying both
solid IDs plus overlap volume, centroid, and bounds. The accompanying
`interference_scorecard` fails with the offending pair and measured volume; zero-volume face
contact and separated or disjoint solids pass. Any failing assembly interference makes the
command exit 1 even when no optional fit or gap-band check was requested.

For a multi-solid file, JSON also carries one top-level `assembly_scorecard`. It starts with
the interference entries and adds one cited entry for each requested ISO 286 feature check
and cited planar-gap band check. Its own tri-state roll-up and `governing()` result are the
single verdict used for the command's exit code. A single-solid discovery omits the card;
the roll-up is only produced when an assembly interference check has actually run.

A passing, explicitly confirmed ISO 286 interference fit changes one matching solid-pair
overlap from a raw collision failure to a passing declared-fit entry only when the measured
common volume is no greater than the annular overlap calculated from that mate's measured
diameters and axial engagement. The raw `interference_scorecard` remains in the candidate
artifact as measurement evidence. An unconfirmed fit, a failing fit, or any excess volume
still fails the assembly scorecard, so a press fit cannot conceal another collision between
the same solids.

For a large assembly, run the unfiltered command once to discover IDs, then pass one exact
ID with `--solid` to return its summary and list and accept candidates from that solid only.
An unknown ID is refused with the available IDs, and a single-solid input tells you to omit
the filter. A pattern belonging to another solid cannot be accepted through a filtered scan.

A contact candidate retains both solid IDs, both face candidate IDs, and measured overlap
area. It proves those imported faces overlap geometrically; it does not prove they were
intended to mate, carry load, or have acceptable clearance.

A planar gap candidate retains the same endpoints, plus the strictly positive face
separation and projected overlap after translating one face onto the other's plane. Skewed,
back-to-back, and projection-disjoint faces are excluded. It is geometric separation, not a
clearance verdict.

`--accept-gap` requires one exact gap ID, `--name`, and `--confirmed-by`. It emits a separate
`accepted_gap` artifact retaining the source digest, endpoints, separation, overlap, and
direction. It does not create an `InterfaceContract` or an allowable-clearance verdict.
When `--min-gap`, `--max-gap`, and `--requirement` are all supplied, the JSON also carries a
`gap_check` with normalized millimeter limits, margins to both bounds, pass/fail, and the
source clause. Limits are never inferred, partial or uncited bands are refused, and a valid
out-of-band result exits 1.

A cylindrical mating candidate similarly identifies both solids and both cylindrical
surfaces, but does not choose an ISO 286 fit or declare clearance/interference acceptable.
Positive clearance, zero line-to-line size, and negative interference remain measured inputs
for a later engineering decision.

`--accept-contact` requires one exact contact ID, `--name`, and `--confirmed-by`. It emits a
separate `accepted_contact` artifact retaining the source digest, endpoints, and overlap
area. It does not emit an `InterfaceContract`, because that contract requires a hole pattern
and inventing one would turn a truthful contact measurement into false interface geometry.
When `--min-contact-area` and `--requirement` are both supplied, JSON also carries a typed
`contact_check` with the normalized square-millimeter minimum, remaining area margin,
pass/fail status, and source clause. The check joins `assembly_scorecard` and drives the exit
code. A partial, uncited, negative, or non-area requirement is refused.

`--accept-mate` likewise requires one exact cylindrical mate ID, `--name`, and
`--confirmed-by`. Its separate `accepted_mate` artifact preserves the source digest, both
solid and surface IDs, diameters, signed clearance, axial engagement, and canonical axis.
Confirmation records design intent; it still does not choose an ISO 286 designation or
declare the measured fit acceptable. Pattern, contact, planar-gap, and cylindrical-mate
acceptance are mutually exclusive in one invocation.

An optional fit check requires both `--fit HOLE/SHAFT` and `--basic-size QUANTITY` beside
`--accept-mate`. Those values are caller decisions: Anvilate does not derive `H7/g6` or the
basic size from measured geometry. The result reports the permitted hole and shaft diameter
limits, whether each measurement lies inside its own zone, the design clearance range, the
measured clearance comparison, and the ISO 286 table citation. It passes only when both
features are in zone; an out-of-zone result remains valid JSON but exits 1 for CI.
An independent engagement check requires `--min-engagement` and `--requirement` beside the
same accepted mate. It reports the measured and required axial engagement, remaining margin,
status, and citation. It can run with or without the ISO fit check, joins
`assembly_scorecard`, and blocks the command when the confirmed engagement is too short.

Nothing in this command edits a spec. With no acceptance flags, it only discovers candidates.
Acceptance requires all four values: the exact pattern ID, the downstream contract name, a
semantic mating-plane tag, and the name of the person confirming the measurement. The JSON
then adds `accepted`, containing the source digest and face/pattern IDs, `confirmed_by`, and
the generated `InterfaceContract`; omitting any confirmation input exits 3 and emits no
contract. A concentric through or blind pilot bore, cylindrical boss, or counterbore is listed separately and is
included only when its exact ID is supplied with `--locator`; it is never inferred into the
contract. The contract includes a deterministic right-handed frame at the pattern center
and every hole's in-plane `(x, y)` center, so a rectangular or clocked pattern is not reduced
to diameter, count, and hole size. The frame's X axis is global +X projected onto the mating
plane (global +Y is the fallback when needed); Y completes the right-handed frame. This
detector handles valid positive-volume solids, planar faces, through holes whose
equal-diameter centers fit one pitch circle, concentric through or blind pilot bores,
cylindrical bosses, and counterbores that continue through the opposing exterior plane. A
counterbore carries its recess diameter, depth, and through diameter. Coincident solids with
identical measured geometry are refused because they cannot receive truthful distinct IDs.
Nested blind steps, nonconcentric locators, and free-form hole groups remain explicit limits
in the output.

## `anvilate verify`

`evidence-attestation` requires "a verification command that checks signature, subject
digests, and predicate schema". The library has done all three since the attestation layer
shipped; nothing at the shell called it.

```bash
anvilate verify attestation.json \
  --hmac-key-file key.bin \
  --artifact scorecard.json=out/scorecard.json \
  --artifact lug.dxf=out/lug.dxf
```

```text
PASS  attested=False
  signature   symmetric_verified
  bundle      46802dedaa2fe2a7ac0e3628221fb482b08da7f5d7b996a0ccfd8de975f3cf63
  predicate   urn:anvilate:attestation:screening:v1
  checked     scorecard.json, lug.dxf
  unchecked   none
  produced by anvilate 0.0.1
  toolchain   anvilate_materials 2026.03, ezdxf 1.4.4, pint 0.25.3, pydantic 2.13.5, pyyaml 6.0.3
  note        a symmetric key proves the envelope was not altered, not who made it — anyone holding the key could have, so this is not attestation
```

**A malformed envelope is refused, never a traceback.** An envelope arrives from somewhere
else, so it is untrusted input: a file that is not JSON, an object with none of the DSSE
fields, a payload that is not base64, and a payload that is valid base64 over bytes that are
not JSON all come back as a refusal with the reason. The last of those used to produce the
right report — "the envelope payload is not readable JSON" — and then raise on the way to
printing it, because both renderings re-parse the payload to read the attested toolchain.

The list stopped at the envelope, and "arrives from somewhere else" does not. A payload that
decodes, parses, and is a JSON **list** is a well-formed envelope carrying something that is
not a statement — the library was hardened for that case and reports it as
`the envelope payload is a JSON list, not a statement object`, and the shell then called
`.get` on the list while rendering that very report. The guard covered the exception
`statement()` raises and not the value it returns. A payload that is a JSON string, number or
null did the same thing.

**The toolchain is read out of the envelope, not out of the machine.** The requirement's
own scenario says an engineer running this "confirms the signature, that artifact digests
match, and reports the toolchain versions attested" — and a verifier on a different machine
with different versions installed must still be told what *produced* the artifact. An
envelope attesting no toolchain reads `none attested`, for the same reason the report's
headings never vanish.

The same command verifies a received STEP file by suffix:

```bash
anvilate verify received.step
```

```text
PASS  STEP integrity received.step
  volume       1.8e+06 mm³
  surface area 171000 mm²
  centroid     (0, 0, 12.5) mm
```

It reads the CAx-IF v4.6 part-level properties, independently imports the solid, and compares
the imported volume, total surface area, and centroid at the published industry example
thresholds. A missing or altered property exits 1 and names the mismatch. `--format json`
returns the same verdict and values under the published CLI output schema. The envelope-only
`--artifact` and `--hmac-key-file` options are refused for STEP rather than ignored.

For attestation envelopes, three things this command will not do are the reasons it exists:

- **A signature nobody could check is not a pass.** Without `--hmac-key-file` the state is
  `not_checked` and the exit code is 2. Reporting that as success is the single worst thing
  this command could do.
- **A subject with no file is reported unchecked, never assumed to match.** The `checked`
  and `unchecked` lists both always render, because a run that checked nothing and one
  whose subjects all matched must not look the same.
- **A symmetric signature is not attestation.** `attested` is True only for an
  authorship-establishing signature. A shared secret proves the envelope was not altered by
  anyone without the key and proves nothing about who made it, so a fully checked symmetric
  envelope reads PASS with `attested=False` — and the reason is printed, because that pair
  without it invites exactly the wrong conclusion.

Only local symmetric keys are supported: `LocalHmacSigner` is what this package ships.
Keyless and asymmetric verification are unimplemented, and the command says `not_checked`
rather than pretending otherwise.

## `anvilate diff`

```bash
anvilate diff before.yaml after.yaml
```

```text
deck_plate (before.yaml) → deck_plate (after.yaml)

SPEC
  -description: A mezzanine deck plate.
  +description: A mezzanine deck plate, revised.

VERDICT  pass → fail

CHECKS
  ! bending: pass → fail, safety factor 2.40 → 1.90
      the moment exceeds the section
  ~ bearing: pass, safety factor 3.33 → 2.00
      safety factor 2.00 vs required minimum 2.00
  (1 unchanged)

GEOMETRY
  not compared: mass, volume and centre-of-gravity deltas need two built parts. See openspec/specs/geometry-generation.
```

The requirement asks `diff` to compare "two builds of a part **(or a spec change)**", and
the parenthesis is the whole of what is possible without a geometry kernel — and the half a
merge gate reads, since the scenario is a commit that changes a shared pattern and makes a
downstream part fail.

**A check whose margin moved is not an unchanged check.** `diff` compared verdicts and
nothing else, so cutting a padeye's plate from 20 mm to 12 mm — which takes its pin bearing
from 3.33 to *exactly* its required 2.00 — was reported as `no verdict changed` over
`(3 unchanged)`. Both statements were true about the verdicts and false about the checks,
which is not what a command for telling an engineer what a revision did should say.

The comparison is made at the two decimals a safety factor is printed to, so the command
never reports a move a reader cannot see in the figures it shows them. **The exit code is
untouched**: it is a verdict contract a merge gate reads, and a margin that moved inside its
band has not regressed — failing every ordinary revision is not a useful gate. The movement
is reported, not graded, and `margin.worse` in the JSON says which way it went without a
reader having to compare two floats.

**The header names the files as well as the specs**, and the sample above is why. Two
revisions of one spec is what `diff` is *for*, and a spec keeps its name across a revision —
so the ordinary case read `deck_plate → deck_plate` and said nothing about which two
documents had been compared. The JSON payload has carried `path` for both sides since it was
published, for the same reason `check --format json` carries it. It is rendered
unconditionally rather than only when the names collide: a section that is sometimes absent
is a branch every reader has to make, and it is wrong the first time.

**The diff is of the spec, not of the file.** Two documents that differ textually and
compile to the same IR are *no change* — a reordered mapping, a comment, a requoted string
are edits to a file and not to a design, and a review comment that reports them buries the
change that matters. `git diff` is the tool for the other question.

**The exit code is about what got worse, not about the new card.** A part that was already
failing and still fails has not regressed, and a diff that failed the build for it would
fail every build until somebody fixed an unrelated part. So the code is the worst *new*
status among checks that moved for the worse, and 0 when none did — with a regression to
`not_evaluated` counting, because a check that used to run and now cannot has got worse.

A check present in only one card is reported as added or removed. A different set of checks
is not a worse set, and calling it either would be a guess.

**The card's own verdict is compared too, and that is not a guess.** A revision that renames
the element deletes every check by name and adds a not-evaluated gap in their place: nothing
"moved for the worse" under a name-by-name rule, and the part went from screened to
unscreened while `diff` exited 0. `VERDICT before → after` is on the card and counts toward
the exit code, because a different *verdict* is a worse verdict and `Scorecard.status` is
defined for exactly that comparison.

**And "worse" is not the order the card blocks in.** That comparison first used
`_BLOCKING_ORDER`, which sorts `fail` above `not_evaluated` because a failure is the thing to
look at first — so `fail → not_evaluated` read as an *improvement*, and `diff` exited 0 over a
change that deleted two failing checks. Delete the spec's `element_type`, or the `constraints`
the checks are judged against, and the failing part came back "nothing regressed" while the
rendering three lines above said `- padeye net tension: removed (was fail)`. Deleting the
thing being checked is how a failing gate gets silenced, so it is the one change a gate must
never call an improvement.

So **`fail` and `not_evaluated` are incomparable**, and moving either way is reported. One
loses the check, the other reveals a failure; neither is an improvement, and no single ranking
of the four statuses can say that. A genuine repair still exits 0: `fail → pass` is an
improvement and reads as one.

**The geometry half is named rather than omitted**, for the same reason the unbuilt command
is named rather than left unknown: a reader who sees no mass delta should be told there is
none to be had, not left wondering whether the mass was equal.

**`--format json` is what the merge gate reads.** `diff` is the command a CI job runs on a
commit that changes a shared pattern, and until it had a machine-readable rendering the job's
only options were the exit code — one integer for a whole comparison — or scraping the text.
The payload carries every section the text prints, with one key per section, present on every
run whether or not it has anything in it:

```json
{"before": {"path": "before.yaml", "name": "deck_plate", "status": "pass"},
 "after":  {"path": "after.yaml",  "name": "deck_plate", "status": "fail"},
 "spec": {"changed": true, "lines": ["-description: A mezzanine deck plate."]},
 "verdict": {"before": "pass", "after": "fail", "worse": true},
 "checks": {"moved": [{"name": "bending", "change": "moved", "before": "pass",
                       "after": "fail", "detail": "the moment exceeds the section",
                       "worse": true}],
            "unchanged": 2},
 "geometry": {"compared": false, "reason": "mass, volume and centre-of-gravity deltas..."},
 "regression": {"regressed": true, "status": "fail"}}
```

`regression` is the `governing` of this payload: **the one conclusion a consumer cannot
rebuild from the rest of it** without reimplementing which moves count as worse — including
the rule that `fail` and `not_evaluated` are incomparable, which no ordering of the four
statuses expresses. `status` there is what the exit code is computed from, so the two cannot
disagree.

`change` is `moved`, `added` or `removed`, and `worse` is `false` on both of the last two.
A different set of checks is not a worse set — the rule the exit code has always followed —
and what makes a deleted check visible instead is `verdict.worse`, which reads the card's own
roll-up and cannot be deleted by deleting the checks.

## Build a STEP solid

`anvilate export --artifact step --output part.step` and `--artifact 3mf --output part.3mf`
write the same files, from the one command that writes everything else a spec makes. The
flags below (`--unvalidated`, `--ap214`, `--force`) mean the same there. `anvilate build`
stays for one release as the same writer.

`anvilate export --artifact ifc --output part.ifc` writes a structural part as an IFC4
element (`pip install -e ".[geometry,ifc]"`): a beam, column, member or plate with its
material, mass, part card digest and the export watermark, and a member on a named section
as its profile and an extrusion. An element IFC has no class for is refused before it is
built, by name. `--ifc-schema IFC4X3_ADD2` writes IFC 4.3 instead (on `combine` too); see [export targets](export-targets.md#ifc-for-a-structural-part-in-a-building-model).
`build` does not write IFC.

Install the optional kernel and build either checked-in geometry spec. Both state a safety
factor and pass their screens, so each builds a validated STEP in one command:

```bash
pip install -e ".[geometry]"
anvilate build examples/base_plate.spec.yaml --output base_plate.step
anvilate build examples/cover_plate.spec.yaml --output cover_plate.step
```

The `base_plate/1` pattern creates a box centered on XY with its bottom at Z=0. The
`cover_plate/1` pattern creates a rectangular, circular, or annular plate from the existing
typed cover model. Both verify
that the kernel produced one valid positive-volume solid, and tags `top`, `bottom`, `north`,
`south`, `east`, and `west` for boxes or `top`, `bottom`, `perimeter`, and optional `bore`
for round covers. The text result reports the volume and digest. `--format json`
adds the declared dimensions, all semantic tags, and `authorization` as `validated` or
`unvalidated` under the published CLI output contract.

An `--output` ending in `.3mf` writes the same solid as a 3MF mesh instead: tessellated,
welded, held to the solid's volume, and written as the ISO/IEC 25422 core with the standard,
the writer and the export watermark in its metadata (see [export targets](export-targets.md)).
`--ap214` with a `.3mf` output is refused, since it chooses a STEP schema.

The writer emits the AP242 managed model-based 3D engineering schema and part-level volume,
surface-area, and centroid validation properties. It reads those properties back, imports the
solid, and checks them at the CAx-IF v4.6 industry example thresholds before releasing the
file. It refuses to replace an existing file unless `--force` is present. A `.step` or
`.stp` suffix is required, and a missing output directory is a bad request rather than a
part failure. Unsupported element types exit 4 and name the pattern that has not shipped.
AP242 is the default. `--ap214` is an explicit compatibility fallback for a legacy receiver;
it retains the same validation properties, watermark, deterministic header, and integrity
check.

STEP is a CAD artifact, so building one is validation-gated. A passing scorecard produces a
`VALIDATED` header, which is what the checked-in geometry examples above produce. A card
that fails or cannot be evaluated writes nothing unless `--unvalidated` is given; that file
carries `UNVALIDATED`, the screening notice, and its blocking checks in `FILE_DESCRIPTION`.
`--unvalidated` on a card that passes is refused, because an override that overrides
nothing means the caller expected a different card. AP242 here means exchangeable solid geometry,
not semantic PMI. The generated timestamp is normalized, so the same geometry and
authorization produce byte-identical STEP and the same digest.

## See the part: `anvilate view`

```bash
anvilate view examples/base_plate.spec.yaml
```

```text
bp1: pass (4 views) — wrote examples/base_plate.spec.html
```

One HTML file, opened in your browser from disk: no server to start or stop. The top of
the sheet states the verdict in the terms that decide it: a pass names its governing check
and margin; a failure says how many checks fail and quotes the governing one; a card that
could not be judged says how many checks did not run and leads with the declaration the
first of them needs; a card with no checks says it states no verdict. Below that, the part is drawn
iso, front, top and right from the built solid, with its dimensions as built, and then every
check follows with its formula, clause and margin, as in the calculation report. The
drawings are embedded, so the file prints, mails and archives on its own.

A part whose element has no geometry pattern yet (a lifting lug, say) still gets its sheet,
and the sheet says why the part is not drawn instead of leaving a gap. The browser opens
only when you run it at a terminal, or never with `--no-open`. Like `build`, it will not
replace an existing file without `--force`. Exit 0 means the sheet was written; the verdict
is on the sheet, and `anvilate check` is the command whose exit code is the verdict.

For the solid itself, `anvilate build` writes STEP, which opens in the CAD tools you
already use.

## Put parts together: `anvilate combine`

`anvilate combine FILE` builds a combination document: catalog parts placed by the features
they share, with the bolts, washers and nuts in them. It prints where each part landed, the
parts list, and the card. `--picture` writes the numbered drawing and `--output` the STEP
assembly, which is written only when the card passes unless `--unvalidated` is given. The
exit code is the card's, as it is for `check`. The [combinations guide](combinations.md)
has the document format and five worked examples.

```bash
anvilate combine examples/combinations/portal_frame.combination.yaml --picture frame.png --output frame.step
```

## Measure a CAD file: `anvilate read`

`anvilate read FILE` measures one STEP, DXF, STL or 3MF file and prints what it holds: its
size and volume, each solid's holes with their diameters and positions, a drawing's closed
profiles with the holes inside them and its dimensions, in millimetres, with the unit the
file was written in and its SHA-256. `anvilate read FOLDER` lists a folder's engineering
files and whose each is to read. Nothing is written.

```bash
anvilate read drawings/plate.dxf --unit mm
anvilate read models/bracket.step --material AA-6061-T6
anvilate read drawings/
```

`--material` names what a STEP file's solids are made of, by its id in the bundled
materials database, and adds each solid's mass: its volume at that material's density. A
STEP file states no material this reader trusts, so without the flag there is no mass.

`--against SPEC` holds the lengths that spec cites as read by an agent (`agent_read`)
against what the file measures for the same fields, prints each pair with its two sources,
and flags the ones that disagree.

A DXF that declares no unit is refused until `--unit` states one: a drawing in inches read
as millimetres is wrong by 25.4. One that declares a unit besides mm, cm, m, in and ft
(microns, yards) is read at it, and one declaring a unit with no size here (mils) is refused
by that name rather than taken as unitless. A STEP file's unit is read from the file, including one
defined there as a measure of another (a mil, a microinch), whose size the file itself
gives; an assembly's placements are converted at that size. DWG, IGES, Parasolid and native CAD files are refused by
name with what to export instead. These are the facts an agent gets from the MCP tools
`read_cad_file` and `list_context`; see
[pointing your agent at a folder](agent-mcp-integration.md#pointing-your-agent-at-a-folder).

## List the parts: `anvilate parts`

`anvilate parts` lists every element a Design Spec can declare, one line each, marking the
ones that are drawn and the ones that are drawn and not checked. `anvilate parts NAME`
prints that element's fields, which are required and what each takes, and an example spec
to copy and edit. It is the same catalog an agent reads with the MCP tool `describe_part`,
and the page [Parts you can ask for](parts-catalog.md) shows a picture of each.

```bash
anvilate parts
anvilate parts mounting_plate
```

A name the catalog does not carry exits 3 and names the closest ones.

## Running it in CI

`.github/actions/check` is a composite action that installs Anvilate and screens a whole
repository:

```yaml
- uses: anvilate/anvilate/.github/actions/check@main
  with:
    path: parts/
    report: anvilate-report.json
    bundles: anvilate-bundles.json
```

| Input | Default | What it does |
| --- | --- | --- |
| `path` | `.` | The file or directory to screen. A directory is searched recursively. |
| `python-version` | `3.11` | The Python to install Anvilate under. |
| `allow-not-evaluated` | `false` | Accept exit code 2 as a pass. |
| `report` | (none) | Where to write the JSON scorecard report. |
| `bundles` | (none) | Where to write the JSON evidence bundles. |
| `sarif` | (none) | Where to write the SARIF 2.1.0 log, for a code-scanning upload. |
| `sarif-category` | `anvilate` | The category the SARIF declares, one per spec set. |
| `junit` | (none) | Where to write the JUnit XML report. |
| `baseline` | (none) | A committed baseline of card digests to compare against. |

**The reports ride on the gate's own run.** `sarif`, `junit` and `baseline` are passed to
the same `anvilate check` whose exit code decides the job, not to a second invocation:
screening the repository twice could report one answer and gate on another. The action
writes the SARIF and says how many results it holds; **uploading it is your step**, because
an upload needs `security-events: write` and a composite action should not assume
permissions its caller did not grant. Above the 5,000 results GitHub accepts in one upload
the action warns and tells you to split by folder, one category each.

**`allow-not-evaluated` is off by default and that is the whole point.** A screen that
could not run is not a screen that passed, and a merge gate treating the two alike is the
silent green this tool exists to avoid. Turn it on only while a known gap is being closed,
and the action prints a warning annotation when it fires.

The report and the bundles are written *before* the verdict is decided, so a failing run
still leaves both — a CI job that fails and produces no artifact is a job somebody has to
re-run to understand. `headless-automation` asks CI to publish evidence bundles as outputs,
and the bundle roll-up is never better than its worst section, so it is the artifact a
reviewer reads when the run fails rather than a nicety.

The action's script is the least-tested code in most repositories: nothing imports it,
nothing type-checks it, and it runs for the first time on somebody else's pull request. So
`tests/test_ci_action.py` resolves it against the CLI — every flag it passes must exist,
every environment variable it reads must be bound, and the exit codes its comment documents
must be the ones `EXIT_CODES` can actually produce.

**The container image the requirement also names is not shipped.** Building one is not
something this repository can test: the suite runs with the socket layer closed, and a
`docker build` is a network operation whose result no offline gate can check. An image
published without a gate on what it contains is the kind of claim the rest of this project
refuses to make. Installing the package is what the action does, and it is what the
documentation recommends until an image can be held to something.

**And the install line had the same problem from the other side.** The action ran
`pip install anvilate`, which is what a published tool's action does — and there is no
`anvilate` on PyPI. The index answers 404 for it. Every flag the action passes was resolved
against the CLI and every exit code against `EXIT_CODES`, and the one line that runs before
any of them would have failed for every user of the action. Asking whether each part of an
instruction is right is not the same as asking whether the instruction is true.

So the action installs the repository — `anvilate @ git+https://github.com/clay-good/anvilate@<ref>`
— and takes a `ref` input so a caller can pin a tag instead of tracking `main`. It works
today, which is the whole of the argument for it. The scheduled `pypi-availability` job is
what will say when to change it back: it asks the index whether the distribution exists and
fails **either way round** — if `anvilate` is published while the action still installs from
git, and if the action names PyPI while the index has nothing. A gate that fired in only one
direction would leave this exact state sitting unnoticed a second time.

## Command table version 1.0.0

The table above is a published contract: a command's name, what its help says it is for,
and its long flags. This version moves when any of those move, and nothing else moves it —
`schema_version` in a command's JSON output is the whole CLI output contract's, which the
other nineteen commands move too. The digest behind this version lives in
`tests/surface_versions.json`, and the suite fails if the table changes while the version
stands still.
