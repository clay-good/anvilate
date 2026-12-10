# `compile_spec` removal: the claim re-verified, and two things its inventory misses

Local working note. `trim-agent-tool-set` 1.2 was approved on 2026-10-17: `compile_spec`'s
description now says it goes in the next release and tells a caller to use `run_validation`
or `build_part`, "which refuse a bad spec with the same remedies". 1.2b — the removal
itself — is still open and still needs its own approval. **This note decides nothing.** It
re-measures the claim 1.2 rests on and lists what removal touches, so the decision can be
made from current facts rather than October's.

## The equivalence still holds

`CLI_OUTPUT_SCHEMA_VERSION` has moved from 1.61.0 to 1.83.0 since the approval, so the
check was worth repeating. Both cases 1.2 names, measured today through `handle_request`:

| Document | `compile_spec` | `run_validation` | `build_part` | Same problems? |
| --- | --- | --- | --- | --- |
| a misspelt parameter (`thicknes`) | 7 | 7 | 7 | yes |
| missing required fields | 6 | 6 | 6 | yes |

The problem **strings** are identical across all three, once `run_validation`'s and
`build_part`'s `spec.` prefix is dropped. The remedies a caller is handed are the same, as
1.2 says.

## What is not the same: the shape, not the content

The three do not report those problems the same way, and the removal note does not say so:

- `compile_spec` returns a **successful** `tools/call` result whose text payload carries
  `{"errors": [...]}`.
- `run_validation` and `build_part` return a **JSON-RPC error**, `-32602`, with the problems
  in `message` and `data.issues` and the fixes in `data.remedies`.

So a caller that branches on whether the call succeeded sees success-with-errors today and a
protocol error afterwards. An agent reading the remedies is unaffected; an agent testing for
an error is. That is a migration note the removal should carry, and it is cheap to carry.

## Two things 1.2b's inventory misses

1.2b lists `REQUIRED_OPERATIONS`, the handler, the agent-eval task, and the docs. Also
naming `compile_spec`:

| Place | What it is | What removal owes it |
| --- | --- | --- |
| `tools/responsiveness/budget.json` | a real budget entry: `"mcp compile_spec": {"seconds": 1.0, "why": "First validation of a document."}` | the entry goes, or it budgets a tool that cannot be called. `tools/audit/inventory.py` reads this file |
| `src/anvilate/screening.py:1859`, `src/anvilate/_models.py:491` | prose: a docstring and a comment that name the tool to explain a behaviour | reword, or two modules describe a tool the server does not serve |

The agent-eval prelude in `examples/agent_driving_eval.py` is the "agent-eval task" the list
already means. `tools/agent-skill-measurement/results/*.json` name it too and should keep
doing so: those are dated records of runs that happened.

## What this does not touch

1.1 (`run_fea_validation`) is held for its own reason, and that reason is unchanged: it is
the only tool the MCP Tasks transport serves, so removing it orphans the transport. 1.3
wants a measured run on both clients, and Codex is not installed here.
