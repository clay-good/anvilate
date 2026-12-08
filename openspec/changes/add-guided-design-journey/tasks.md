# Tasks: The design journey

Depends on `add-product-structure` for the worked product. The `simulated` and
`optimized` stages are reported as not applicable until `add-local-fea` and
`add-design-optimization` ship; everything else can land first.

## 1. Next step and journey state

- [x] 1.1 `next` on every workflow result, derived from the card by the precedence rule;
      a test walks every rule against the live tool catalog
      (`anvilate.journey`, next-steps 1.0.0, on `run_validation`, `build_combination`, a
      **product** result — whose card is every item's checks and the whole product's as
      one — and a **refused** call over the wire, for EVERY published tool and not only
      the five a card-derived step may name: the error builder turns the refusal's own
      remedies into the same typed steps, naming the tool to call again, so the answer an
      agent is most likely to act on without reading is no longer the one whose next step
      arrived as prose. It is built in `_error` so a refusal added later cannot forget it.
      No step where there is no tool to call again — an unknown tool name, a malformed
      request, or an unavailable tool, whose remedy is about the capability. build_part
      names `run_validation`, because geometry is not a verdict; the FEA result derives
      its steps with `just_ran`, so rule 4 never names the call that just returned, which
      a release with no solver would otherwise repeat for ever; `export_artifact` with
      `review_package` carries steps only where the card still asks for something, which
      is to say only for a draft. The other export formats carry none: a STEP or QIF file
      written from a passing card is the end of that path)
- [x] 1.2 Journey stage and per-stage gaps on part, combination and product results
      (`journey_state`, journey-state 1.0.0, on `run_validation`, `build_combination` and
      a product result. The reducer reads `described` and not `screened`, because seven of
      its items are placeholders — which a journey over the whole-product checks alone
      would have called screened, since those all pass)
- [x] 1.3 Stage invalidated by content digest; a changed design falls back and says why

## 2. Finish line

- [ ] 2.1 `review_package` export format: bundle, dossier, release files, study record
      (bundle, dossier, manifest and the **study record**, over MCP and at the shell. The
      study is read off the spec's own `study_derived` — which `apply_search_diff` writes
      when a study's edit is applied — rather than passed in, so a package cannot be
      written without it by a caller who did not know to; it goes in the manifest whole and
      in the dossier's opening lines, where the reviewer reads. Release files are not in it
      yet: those are a product's, and this package is a part's)
- [x] 2.2 Draft marking in every file; refusal short of `review_ready` without `draft`
- [x] 2.3 The package records no review (held by a test against `responsible-charge-review`)

## 3. First product and optional pieces

- [x] 3.1 The gear reducer added to the gallery with a one-request journey, offline
      (`examples/gear_reducer_journey.py`: ONE `build_combination` request, handled in the
      same process, and everything else read out of the single reply — the item tree, the
      whole-product checks, the journey stage and the next step. What it teaches is the
      thing a reader would otherwise get wrong: every whole-product check passes and the
      design is still not screened, because seven items are placeholders. FEA is not
      applicable because the document demands none, and optimisation because no study is
      declared, so neither reads as a failure)
- [x] 3.2 `doctor` reports optional capabilities as not installed with a per-platform
      command, and exits 0 for them
- [x] 3.3 One remedy text shared by `doctor` and every tool that needs the capability

## 4. Measurement

- [x] 4.1 The *design a product* journey walked call by call in an offline test
      (`tests/test_mcp_product.py`: two `build_combination` calls through the server's own
      request handler in-process, where the second is the step the FIRST one named. A rig
      with one placeholder reads `described`, its `screened` gap names that placeholder and
      its first step says to declare `definitions[].spec`; doing exactly that and nothing
      else closes the gap, the stage reads `screened`, and the step moves on to writing the
      review package. The point is not that the stage advances but that an agent with only
      the result can tell what to do, do it, and see what it was told about close)
- [ ] 4.2 The journey added to the agent-driving corpus; measured on both target clients
- [ ] 4.3 The release gate holds the journey to the previous release's measurement
- [x] 4.4 README: the reducer request as a fourth "ask in plain English" example, once it
      runs end to end
      (the ask is the reducer in a user's words — two 18/36 stages, 1,500 rpm and 10 N·m in
      — and "What you get back" gained the row that ask needs: the next step. The row says
      what the example prints, which is the thing a reader would otherwise get wrong: every
      whole-machine check passes, the design is still not screened, and it says so, because
      seven items are placeholders. Verified by running
      `examples/gear_reducer_journey.py`: nine whole-product entries pass, the stage reads
      `described`, and the single next step names `definitions[].spec`)
