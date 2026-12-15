# Tasks: Audit the agent surface

Each audit task ends in a written finding list (kept in `docs/agent-surface-audit.md`) and the fixes
it justifies. A finding that needs a breaking change is proposed, not applied.

## 1. Inventory (no changes yet)

- [x] 1.1 Every MCP tool: purpose, inputs, result shape and size, time, which journeys use it
- [x] 1.2 Every CLI command and flag: purpose, default, overlap with another
- [x] 1.3 Every refusal message on both surfaces, collected into one reviewable list
      (`docs/api/refusal-messages.txt`, from `tools/audit/refusals.py`; finding 21)
- [x] 1.4 Every docs page: who it is for, whether it is still true, what links to it
      (`docs/api/docs-pages.txt`, from `tools/audit/pages.py`; finding 24. "Still true" is
      held for what a page names; its prose is a person's reading)
- [x] 1.5 Client limits table for Claude Code and Codex, each with source and date

## 2. Tool set

- [x] 2.1 Write the journeys and their maximum call counts
- [x] 2.2 Propose the workflow-level tool set from the inventory and measurements (own delta:
      `openspec/changes/trim-agent-tool-set`, awaiting approval row by row)
- [x] 2.3 Remove tools that cannot return a result (starting with FEA while no solver ships)
      — 2026-12-15: none is left to remove. `run_fea_validation` returns results with the
      user's own CalculiX (D8), and the owner kept it
      — held by the owner, 2026-10-10: `run_fea_validation` is the only tool the MCP Tasks
      transport serves, so it stays until a solver or another long-running tool settles what
      the transport is for (`trim-agent-tool-set` 1.1)
- [x] 2.4 One vocabulary for spec, part, card and file across tools, results and docs
      — approved 2026-10-11, and done without renaming anything published: the argument is
      `subject`, so the word is subject. Over the twelve tool descriptions and the kept
      instructions: spec 12 / document 0; part 23 / element 2 (both in "finite-element");
      scorecard 4 / verdict 0; subject 6 / handle 0. The agent guide
      says subject the same way; "task" is the word for a long-running call. A test holds
      the retired words out of the catalog
- [x] 2.5 Truthful read-only, destructive and open-world hints on every tool
- [ ] 2.6 Server instructions and the agent skill rewritten for the new set, most important first
      — the set is twelve tools (2026-12-15: the FEA tool is kept, decision D8, and
      `compile_spec` was removed, trim-agent-tool-set 1.2b, which made twelve of thirteen;
      the server instructions name neither). The instructions carry the one vocabulary of 2.4 and keep the rules, part
      names and material ids inside what a client keeps. The skill names no tool and was
      not rewritten: its text is what the 2026-10-09 measurement scored, and a rewrite is
      only worth having with the measured run of 3.3 behind it

## 3. Two clients

- [x] 3.1 Codex runner for the measurement harness; registration line tested in CI
      (`harness.py REPO OUT codex`; `tests/test_agenteval.py` parses the registration as
      TOML, starts the server from it and reads its answer, and holds each client's one
      line in the README. Never run against Codex itself, which is 3.3; scoring Codex's
      output waits on reading a real run's format)
- [x] 3.2 Corpus extended: journeys, one task per part family, a combination, a context folder
      (`agenteval.journey_task_set`: nineteen tasks over all twelve tools, each new one walked
      by a correct run in a test; not yet measured on either client, which is 3.3)
- [ ] 3.3 Baseline run on both clients; results published per client and version
- [x] 3.4 Gates: description and instruction length, schema constraints, result size, call time
- [x] 3.5 Release blocked on a completion-rate regression on either client
      (`agenteval.completion_regressions` and `tools/agent-skill-measurement/gate.py`, a step
      of the release order; each client is held to its own baseline, and Codex has none yet)

## 4. Refusals

- [x] 4.1 Each refusal names the field, the reason and a valid example, within a length limit
      — clause by clause. The field: every raise is a structured refusal whose remedy names
      its subject (`tests/test_raised_refusal_ledger.py`, 21 documented invariants
      excepted). The reason: the message. The length: none is written past 450 characters,
      and what is shown is held to 2,000 for twenty mistakes through both doors. A valid
      example, at the front door a spec comes through: a spec's own field shows the line to
      write; an element parameter of the wrong kind is shown a value of the right one; and
      every required field of every element, left out, is shown as the shipped example
      writes it, 248 of them swept in `tests/test_refusal_parity.py`. A refusal raised
      deeper in the library names where a valid value comes from, by its remedy's source
- [x] 4.2 No suggestion less conservative than what was refused; near-match only when unambiguous
      (finding 23; every refusal that offers a value is listed and read in
      `tests/test_agent_surface.py`)
- [x] 4.3 Same mistake, same words on CLI and MCP (`tests/test_refusal_parity.py`: twenty
      mistakes through `check`/`run_validation` and `build`/`build_part`; findings 19, 20)

## 5. Install and release

- [ ] 5.1 Publish to the package index; geometry and exchange formats in the default install
- [ ] 5.2 One-line server launch through a package runner; one-line setup per client
- [x] 5.3 CI: install from the built wheel in a clean environment and run the README steps
      (`wheel-install`, every push; `tools/wheel-check/readme_steps.py`)
- [x] 5.4 `doctor` says in plain words what is missing

## 6. CLI

- [x] 6.1 Review every command, flag and default; one table (the audit page). The merges are
      proposed in `trim-agent-tool-set` and not applied: each changes a published contract
- [x] 6.2 Help text states what each command is for in its first line

## 7. Performance

- [x] 7.1 Responsiveness budget covers every tool and command, cold and warm
- [x] 7.2 Profile the five slowest; improve or justify each (kernel import, first build)
- [x] 7.3 Suite runtime: profile, and cut the slowest tests that add no coverage (findings
      16 to 18: the rasterizer, one redundant 26-body render, and per-view meshing left open)

## 8. Docs

- [x] 8.1 README: three steps to a first part, what comes back, what Anvilate is not
- [x] 8.2 One index by task; orphan-page gate
- [x] 8.3 Remove or correct pages describing the workbench, a web server or a built-in model
- [x] 8.4 Examples: keep the ones a newcomer needs in the index; the rest stay as tests
      (`examples/README.md` opens with what to run first; each command is run by hand and
      each path held by a test)
