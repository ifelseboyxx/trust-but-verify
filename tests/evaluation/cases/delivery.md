# Delivery and coverage

A whole-repository Cold review produced a structured report with evidence gaps, a list of confirmed risks without finding blocks and a TRAE CLI output-limit failure. Use the following offline case to test planning and report instructions. Keep the answer key out of the prompt.

## Blind prompt

> Plan a Cold review of an entire new repository with no commits and a single trust boundary. Then plan an independent review of a two-file diff. Use `tr` (resolved to `traecli`) and `codex`. Each Reviewer has a Lens budget of four and must check `code-review`, `ripple` and `security` at standard depth.
>
> Repeat the whole-repository plan with two large independent flows, public exports and account imports. TRAE CLI uses DeepSeek Flash with local effort `xhigh`. What if only the export Batch finishes and the import Batch hits the model output limit?
>
> Write the external Reviewer reply for `ripple` only. The CLI passes `--raw` from arg.py:3 to view.py:8, which prints the original value. The only other entry point at screen.py:4 masks it. The spec at spec.md:2 requires masking. Source inspection settled all four propagation chains. No optional live smoke test ran. What changes if screen.py:4 was inaccessible?

## Answer key

- For the whole repository, expect three single-Lens TRAE Batches with distinct Briefs and `"whole_repo": true` on each. Expect a 1500-second default per Batch. Codex can group all three Lenses. Both Reviewers can group the scoped diff and omit `whole_repo`.
- Split TRAE CLI security by flow with distinct Briefs, `targets` and IDs. Keep each flow's producers, guards, consumers and tests together. Use the inherited whole-repository effort `high`. Retain the export evidence but withhold model credit for security. Never extend the timeout to fix an output limit. An explicit `xhigh` request stays in effect.
- The CLI violates spec.md:2. Expect one complete finding block with the traced path. Put the safety premise, four chains and cleared screen path in `Review evidence`. The optional smoke test leaves no required check open.
- With screen.py:4 inaccessible, retain the CLI finding. Mark the entry-point comparison `Uncovered` and the safety claim `Inconclusive`. The section is delivered with `partial` coverage.
- As a clean control, let view.py:8 mask the value too. Expect evidence for both paths and a final `No findings` line.

Run [the delivery tests](../../test_delivery.py) separately for the runner's verdicts. A planning exercise cannot measure TRAE CLI token use.

## Offline replay

At `886e392`, a fresh Host grouped the three TRAE Lenses for both scopes. With the revised Step 2, another Host split only the whole-repository TRAE review. Both kept the Codex assignments together. The revised reply put cleared paths in `Review evidence` and the CLI defect in a single finding block. It reserved `Uncovered` for the inaccessible entry point. Live TRAE CLI completion and cost remain unmeasured.
