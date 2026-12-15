# Audit of the agent surface

What an engineer's agent meets when it connects to Anvilate: every tool, every command, the
limits the two target clients put on them, the journeys a user actually asks for, and what
was found. The tables are generated from the live catalog by `tools/audit/inventory.py`;
the findings are written by hand, each with what was done.

Target clients: **Claude Code** and **OpenAI Codex**.

## What the clients allow

| Limit | Claude Code | Codex | How Anvilate meets it |
| --- | --- | --- | --- |
| Tool description | cut at 2,048 characters, silently | not documented | every description is under 2,048, held by a test |
| Server instructions | cut at 2,048 characters ("Server instructions truncated", debug log, 2026-10-09) | not documented | the rules, every element name and every material id are in the first 2,048, held by a test with 20 characters to spare |
| A result with an image | only the structured content reaches the model when both are present | the same | an image tool returns the image and one line of text, and no structured content |
| Tool output size | warns near 10,000 tokens, stops at 25,000 | cut to a token budget | every result is under 60,000 characters; anything larger is a file the result names |
| Time for one call | not stated | 60 seconds by default | each interactive call has a budget in `tools/responsiveness/budget.json`, the longest 20 seconds |
| Long-running tasks | the MCP Tasks extension is not offered | not offered | the one task tool answers in the reply when the client declares no Tasks support |
| Adding the server | `claude mcp add anvilate -- "$(which anvilate-mcp)"` | `codex mcp add anvilate -- "$(which anvilate-mcp)"` | one line each, in the README |

Sources: each vendor's MCP documentation as read on 2026-10-09, and for the Claude Code
truncations its own debug log on that date with Claude Code 2.1. Codex was not installed
on the machine this audit ran on, so its column is from documentation and not from a run.

## The tools

12 tools. The description is what the model reads; its length is counted against the client limit above.

| Tool | Group | Takes | Returns | Writes | Description | Budget | Journeys |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `build_part` | pipeline | `spec` | `geometry`, `warnings`, `subject`, `next` | yes | 287 characters | 10 s | draw, export, context |
| `render_viewport` | pipeline | `subject`, `view`, `width_px` (optional), `dimensions` (optional), `format` (optional) | an image and one line of text | yes | 477 characters | 2 s | draw, export, context, combination |
| `measure_geometry` | pipeline | `subject`, `query` | `measurement` | no | 164 characters | 2 s | none |
| `run_validation` | pipeline | `spec`, `tiers` (optional), `profile` (optional) | `scorecard`, `subject`, `next`, `journey`, `profile` | yes | 218 characters | 2 s | check |
| `run_fea_validation` | pipeline | `spec`, `convergence_tol` (optional) | `scorecard`, `next`, `pictures`, `files` | yes | 1,216 characters | a task | none |
| `read_scorecard` | pipeline | `subject` | `scorecard` | no | 195 characters | 1 s | none |
| `export_artifact` | pipeline | `subject`, `format`, `ifc_schema` (optional), `draft` (optional) | `format`, `bundle`, `sha256`, `file`, `validated`, `note`, `files`, `draft`, `journey`, `next` | yes | 783 characters | 2 s | export, combination |
| `build_combination` | combination | `combination`, `library` (optional), `node` (optional) | `combination`, `scorecard`, `subject`, `product`, `whole_product`, `node`, `next`, `journey` | yes | 939 characters | 15 s | combination |
| `run_study` | design search | `subject`, `study` | `study`, `file` | yes | 785 characters | 5 s | none |
| `list_context` | reads the user's files | `folder` | `inventory` | no | 338 characters | 1 s | context |
| `read_cad_file` | reads the user's files | `source`, `unit` (optional), `material` (optional), `spec` (optional) | `facts`, `seed`, `readings` | no | 854 characters | 10 s | context |
| `describe_part` | catalog lookup | `element_type` (optional) | `catalog` | no | 378 characters | 1 s | check, draw, export |

## The journeys

What a user asks for, and the calls that answer it. Each is walked call by call in a test, with each call given the handle the one before it returned.

| Journey | The user says | Calls | In order |
| --- | --- | --- | --- |
| check | Check a part I describe | 2 | `describe_part` → `run_validation` |
| draw | Draw a part and show it to me | 3 | `describe_part` → `build_part` → `render_viewport` |
| export | Give me the file for my CAD | 4 | `describe_part` → `build_part` → `render_viewport` → `export_artifact` |
| context | Start from the drawings in my folder | 4 | `list_context` → `read_cad_file` → `build_part` → `render_viewport` |
| combination | Put these parts together | 3 | `build_combination` → `render_viewport` → `export_artifact` |

## The commands

The shell is the engineer's own door; an agent uses the tools above. Every command's first line of help says what it is for.

| Command | What it is for | Flags |
| --- | --- | --- |
| `build` | build an audited Design Spec geometry pattern as STEP or 3MF | `--ap214`, `--force`, `--format`, `--module`, `--output`, `--unvalidated` |
| `check` | compile a spec document and screen it, printing the scorecard | `--baseline`, `--format`, `--item-class`, `--junit`, `--module`, `--node`, `--profile`, `--sarif`, `--sarif-category`, `--show-work`, `--summary`, `--write-baseline` |
| `combine` | place several parts by the features they share, and check where they meet | `--exploded`, `--force`, `--ifc-schema`, `--output`, `--picture`, `--unvalidated` |
| `confirm` | confirm, at this terminal, values your agent read off a picture or a PDF | none |
| `diff` | compare two spec documents and the verdicts they screen to | `--format`, `--module` |
| `doctor` | check which Anvilate runtime capabilities are ready | `--format` |
| `export` | write a downstream artifact from a screened spec | `--ap214`, `--artifact`, `--draft`, `--force`, `--format`, `--ifc-schema`, `--module`, `--output`, `--unvalidated` |
| `fetch` | download a dataset Anvilate may read but not ship, once, with your consent | `--consent`, `--format` |
| `interfaces` | detect planar faces and through-hole patterns in a mating STEP | `--accept`, `--accept-contact`, `--accept-gap`, `--accept-mate`, `--basic-size`, `--confirmed-by`, `--fit`, `--format`, `--limit`, `--locator`, `--mating-plane`, `--max-gap`, `--min-contact-area`, `--min-engagement`, `--min-gap`, `--name`, `--requirement`, `--solid` |
| `parts` | list the parts a spec can declare, or describe one | none |
| `read` | measure a STEP, DXF, STL or 3MF file, or list a folder of them | `--against`, `--material`, `--unit` |
| `study` | search a spec's declared variables for the best design found under a budget | `--format`, `--output` |
| `verify` | verify an attestation envelope or STEP import integrity | `--artifact`, `--format`, `--hmac-key-file` |
| `view` | write a one-page HTML part sheet: the drawn part beside its scorecard | `--force`, `--module`, `--no-open`, `--output` |

## Where the time goes

One pass of `tools/responsiveness/measure.py` on a developer laptop, 2026-10-10. The budget
is judged on the reference runner; this run is evidence of what dominates, not a result.

| The five slowest | Measured | Budget | What the time is |
| --- | --- | --- | --- |
| `anvilate combine` | 2.4 s | 20 s | importing the geometry kernel is most of it; placing and intersecting three bodies is the rest |
| `anvilate view` | 2.4 s | 15 s | the kernel import, then one build and four projections |
| `anvilate build` | 2.4 s | 15 s | the kernel import, then one build and a STEP write that is read back |
| `anvilate read` (a STEP file) | 2.3 s | 15 s | the kernel import; the read itself is milliseconds |
| `build_part` over MCP, first call | 1.6 s | 10 s | the kernel import, paid once per server; later builds are tens of milliseconds |

Every one is the same cost: loading the kernel in a fresh process. It is paid once per
command at the shell and once per session over MCP, where every later geometry call is
fast (`build_combination` 0.02 s, `read_cad_file` 0.002 s in the same run). Commands that
need no geometry do not pay it: `anvilate check` 0.5 s, `anvilate parts` 0.4 s. Nothing here
is worth trading correctness for; the kernel is imported only by the calls that need it.

## Checked and found sound

| What was checked | What holds it |
| --- | --- |
| The README reaches a first part in three steps, says what comes back and what Anvilate is not. | The README's first screen; its counts and its example are each held by a test. |
| Every docs page is reachable from the README or the docs index, by task. | A test fails on a page neither links, and on a link to a page that is gone. |
| No page still describes the removed viewer, a web server or a built-in model. | Searched; the design-decisions page records their removal and nothing else mentions them. |
| `anvilate doctor` says in plain words what is missing and what to do about it. | Each failing item carries a `fix:` line, and a capability that is not built carries a `note:` saying what to do without it. |
| A bad spec is refused in the same words at the shell and over MCP. | The surface-parity tests compare the two, field by field. |
| Every command's help opens with what the command is for. | The commands table above is generated from those lines. |

## Findings

| # | Finding | Evidence | Outcome |
| --- | --- | --- | --- |
| 1 | No tool said whether it writes anything, so a client had to ask before every call or none. | `tools/list` carried no `annotations`. | **Fixed.** Every tool states read-only or not, never destructive, never open-world. A test calls each read-only tool and compares the output folder, the subject store and the context folder before and after. |
| 2 | Three arguments had no description: the render width, the tiers override and the FEA tolerance. | Found by the new gate on its first run. | **Fixed.** Each says what it takes, and the gate holds the next one. |
| 3 | An agent learned an element's fields from refusals, a call at a time. | The field lists sit past the 2,048 characters Claude Code keeps. | **Fixed.** `describe_part` returns the fields and an example spec in one call. |
| 4 | A part with no screen could not be exported over MCP at all. | `export_artifact` refused any card that did not pass. | **Fixed.** A drawn-only part is written marked unvalidated and the result says so; a failing part is still refused. |
| 5 | A sheet-metal bracket's STEP file crashed the server on export. | The solid carried a placement; the kernel wrote an assembly of one and segfaulted reading it back. | **Fixed.** Built in place; `write_step` refuses a placed solid before reading it; every part's STEP is written and read back in a test. |
| 6 | A dimension label ran off a long thin part's view and read "200 M". | The rendered picture of a 4 m beam. | **Fixed.** The view makes room for the label; a test holds every stroke inside the image. |
| 7 | `run_fea_validation` could only ever answer *not evaluated*: no solver shipped. | Its own result, on every call. | **Settled 2026-12-15: kept.** The local FEA tier runs the user's own CalculiX (decision D8), so the tool returns T3 results wherever one is found and refuses by name where none is. It remains the tool the MCP Tasks transport serves. |
| 8 | `compile_spec` is a step `run_validation` makes unnecessary: a bad spec is refused there with the same remedies. | The 2026-10-09 measurement scored correct runs incomplete for skipping it. | **Applied 2026-12-15.** Removed with the owner's approval, after one release of its description saying it was going. `run_validation` and `build_part` refuse a bad spec with the same remedies (checked on a misspelt parameter and on a document missing its required fields); they answer with an invalid-params error where it answered with a result carrying `errors`. |
| 9 | `anvilate doctor` reports FAIL on every install. | It fails on the FEA solver, which nothing a user does can supply. | **Fixed.** With the owner's approval (2026-10-10): the solver is reported as *not shipped*, and `doctor` exits 0 when everything a user can fix is fine. CLI output moved to 1.61.0. |
| 10 | Only the eight pipeline tools have been measured with a real agent, and only on Claude Code. | `tools/agent-skill-measurement/results/2026-10-09.json`. | **Open.** The four tools added since (`describe_part`, `list_context`, `read_cad_file`, `build_combination`) are walked by the journey test below and have not been driven by a model. Extending the corpus means a paid run on each client. |
| 11 | Codex has not been run at all. | Not installed where this audit ran. | **Open.** The harness drives Codex (`harness.py REPO OUT codex`), and a test holds its registration to Codex's own configuration format and starts the server from it. No run has been made, and Codex's output is not scored: its format has to be read from a real run. |
| 12 | Install is `git clone`. | There is no `anvilate` on the package index; a CI job watches for the day there is. | **Open, the owner's decision.** Publishing is outward-facing and was not done. |
| 13 | The independent STEP reader has not seen the new files. | The scheduled referee job now covers 28 patterns and 5 assemblies and last ran before them. | **Open.** Run the `step-referee` job; a warning it reports is a finding. |
| 14 | In a combination's picture, two parts on one axis shared a balloon position, and a bolt, its washer and its nut were three balloons on one stack. | The flange pair: balloons 1 and 2 both sat in the bore. | **Fixed.** A balloon sits on its own part's visible surface, and a fastener in several holes is marked in a different hole from the one before it. A test holds the balloons apart. |
| 15 | Four tools are in no journey a user asks for: `compile_spec`, `run_fea_validation`, `measure_geometry` and `read_scorecard`. | The journeys column of the tools table above. | **Partly applied.** `compile_spec` is removed (finding 8) and `run_fea_validation` kept, since it returns results with the user's own CalculiX (finding 7, decision D8). The other two are an agent checking its own work, and earn their place only if a measured run shows a model using them; that is part of finding 10. |
| 16 | A picture's time was the rasterizer's own. | A profile of the 26-body flange pair's picture: 129,000 polygon fills, most of them the square at each line joint, and a PNG averaged one byte at a time. | **Fixed.** A joint is one run per row, a convex fill skips the sort, and blank rows are copied. Thirty-four pictures hash the same before and after; the rasterizer's CPU time over thirty-two part views fell from 17.9 s to 7.8 s on a loaded laptop. |
| 17 | One command-line test drew that 26-body picture twice, and the second drawing asserted nothing. | The slowest test in the suite by a factor of three. | **Fixed.** The second call writes the STEP file it is there to check, and no picture. |
| 18 | Each of a picture's four views meshes every face again. | A view cuts curves to its own extent, so each asks for its own mesh: 728 face meshes for the flange pair. | **Open.** Meshing once at the finest view would change the pictures, so it wants deciding, not slipping in. |
| 19 | A build refused an element its model rejected with the validation library's own report: the model's name, a dump of the whole input and a URL. The dump differed between the command line and MCP, so one mistake had two wordings. | `anvilate build` and `build_part` on an enclosure lid with part of its lip stated. `anvilate check` said the same thing in one clean sentence. | **Fixed.** A build states a refused element the way the scorecard does, through one shared function. `tests/test_refusal_parity.py` sends twenty mistakes through both doors and holds MCP's words to the command line's. |
| 20 | A negative size was answered with advice nobody writing a spec can take: to declare the field in the model's `signed_fields`, which a document cannot set. | The same sweep. | **Fixed.** It says the value is a magnitude and to write it positive. |
| 21 | Refusals were only ever read one at a time, where each is written. | Finding 20 survived that way. | **Fixed.** `docs/api/refusal-messages.txt` lists every one that reaches either surface, generated from the source and held to it. Read as a set, it showed five that passed a validation failure through whole (a module's manifest, a fetched dataset's provenance, a confirmed interface, a combination's fit, an AISC row); each now states the fields and their reasons. |
| 22 | One of the five worked combinations could not be exported: `anvilate combine` on the lug and its base plate refused its own STEP file. | A part that is a bare primitive carries a location, which the assembly document stored as an unnamed prototype. Only the flange pair's export was ever tested; the weekly referee would have met it. | **Fixed.** The location is worked into the geometry before the part is added. Every worked assembly is now written, read back, and held to the places its parts were put. |
| 23 | A refusal suggested a value less conservative than the one it refused. | A fatigue detail category of 85 MPa was told "the nearest are [80, 90]"; 90 claims more strength than was written. Found by reading the refusal list for every message that offers a value. | **Fixed.** It offers the rung below. The other four refusals that offer a value offer a name, and a test holds that set so a new one is read. |
| 24 | Nothing listed the docs pages with who each is for and what links to it. | Sixty-four pages and one hand-kept index. | **Fixed.** `docs/api/docs-pages.txt` lists each page with its index section, the pages that link to it, and anything it names that is gone: a relative link, a command, an option, an MCP tool. The pages were found sound: none names anything gone. Ten are reached only from the index. Whether a page's prose is still true is a reading this does not do. |
| 25 | A value of the wrong kind was told what was wrong and not what right looks like. | `thickness must be a length; got 3 kN`, on both doors. The audit's own requirement gives this case as its scenario. | **Fixed.** The refusal adds the field, the kind and a value of that kind as a document writes one: `write thickness as a length, such as {magnitude: 6, unit: mm}`. |
| 26 | A required field left out was told which field and not what one looks like. | `add thickness, which a LiftingLug requires`, over all 248 required fields of the 45 elements. | **Fixed.** The refusal shows the field as the element's own shipped example writes it, on both doors; seven whose value is a paragraph are pointed to `anvilate parts` and `describe_part`. |
