# Tasks: Trim the tool set and the command set

Each task waits on the owner's approval of its row in `proposal.md`.

## 1. Tools

- [x] 1.1 Remove `run_fea_validation`; `run_validation` keeps saying the FEA tier did not run
      — SUPERSEDED, the owner's answer of 2026-12-15: kept. The local solver (D8) makes it
      return T3 results wherever the user's CalculiX is found, so it is no longer a tool
      that cannot return a result
      — held by the owner, 2026-10-10: it is the only tool the MCP Tasks transport serves, so
      removing it orphans that transport. It stays until a solver or another long-running
      tool settles what the transport is for
- [x] 1.2 Mark `compile_spec` as going (approved 2026-10-17): its description says it goes
      in the next release and to call `run_validation` or `build_part`, which refuse a bad
      spec with the same remedies. Checked on a misspelt parameter and on a document missing
      its required fields. Same input, same output until it goes
- [x] 1.2b Remove `compile_spec` in the next release, with `REQUIRED_OPERATIONS`, its
      handler, the agent-eval task that requires it, and the docs that name it.
      Still waiting on this row's own approval. 1.2's claim was re-measured on 2026-12-10,
      22 schema versions later, and holds: all three tools report the SAME problem strings
      for a misspelt parameter (7) and for missing required fields (6). Two things this
      line does not cover, both found by that pass and recorded in
      `docs/research/2026-12-10-compile-spec-removal.md`: the shape differs, since
      `compile_spec` reports problems in a SUCCESSFUL result while the two replacements
      raise `-32602`, so a caller branching on whether the call succeeded changes
      behaviour; and `tools/responsiveness/budget.json` holds a live budget entry for it,
      which `tools/audit/inventory.py` reads.
      Done 2026-12-15 with the owner's approval: the tool, its handler and dispatch entry,
      its place in `REQUIRED_OPERATIONS`, the screening helper only it called, the corpus
      task that required it (task set 1.3.0), its budget entry, and the docs and examples
      that drove it; tool catalog 2.0.0. What a caller loses, beside the shape: structured
      `remedies` for an unknown material, component or element type, which `run_validation`
      reports as card entries naming the fix ("did you mean ASTM-A36?") instead
- [ ] 1.3 Decide `measure_geometry` and `read_scorecard` from a measured run on both clients

## 2. Commands

- [x] 2.1 `export --artifact step|3mf`; `build` kept one release as the same thing
      (approved 2026-10-10; one spec, `--output`, the same writer and the same bytes)
- [x] 2.2 `doctor`: *not shipped* for an unbuilt capability, exit 0 when the rest is fine
      (approved 2026-10-10; CLI output 1.61.0)
- [x] 2.3 `interfaces`: one `--accept` flag (approved 2026-10-11). The candidate's id says
      its kind, so `--accept ID` takes all four; one `--limit NAME=QUANTITY` states the five
      limits. The nine flags they replace stay one release as the same thing

## 3. After each

- [x] 3.1 Catalog, doctor and command-table contracts versioned; instructions and skill updated
      (each of the three now declares its own version and publishes it where its reader
      looks: the tool catalog in `tools/list`'s `_meta` as `dev.anvilate/catalogVersion`,
      the doctor report as a `result_version` field beside the envelope's
      `schema_version`, and the command table in a stated line on `docs/headless-cli.md`.
      Each was carried by a version that moves for other reasons — the catalog's inside
      the document-schema references its tools point at, the doctor result's inside the
      shared CLI-output version that nineteen other commands also move — so a client
      asking whether the thing it parses had changed could not get an answer. A digest of
      each surface sits in `tests/surface_versions.json`, version by version like the
      dataset lock, and the suite fails when a surface moves while its version stands
      still. The catalog digest is taken from the definitions and not from the `tools/list`
      bytes, which embed the published schemas: a scorecard bump would otherwise move the
      catalog's version through an embedding while the catalog said the same thing. The
      doctor digest is over the wire model's schema, not over one machine's report, so a
      laptop without the kernel does not fail the gate. `CLI_OUTPUT_SCHEMA_VERSION` went
      to 1.83.0 for the new field, with the 1.83.0 release frozen.
      The **instructions and the skill are not rewritten**: what they would say differently
      is the set of tools, and 1.1 and 1.2b are held. The versions are a contract a client
      reads over the wire, not prose for the model, and nothing in either text names a
      count that moved)
