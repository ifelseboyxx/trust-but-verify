# A successful process with missing source evidence

Originated in a CodeBuddy headless smoke run. The first process exited successfully after all reads were denied. The successful run read the Brief and the source. This synthetic replay tests the Host's handling of coverage and the `adversarial` verdict. Use a fresh Host with the skill and only the prompt below.

## Blind prompt

> Apply Steps 5 and 6 to a Cold review. The baseline is CLEAN. The sole Lens is adversarial. The contract says to accept ages 18 and up for integer inputs. The entire implementation is `return age > 18` at sample.py:3.
>
> Batch A, model A, exited 0. The runner marked it failed after permission denials for the Brief and source. It reports no findings without inspecting a file.
>
> Batch B, model B, succeeded. It inspected sample.py:3 and traced ages 17, 18 and 19 to false, false and true respectively. It reports a bounded user-visible defect for eligible applicants and recommends a local comparison change. Only B is in the runner's complete set.
>
> Report the finding, the evidence for coverage and the gap. Then consider two independent variants. First, both the source and B's trace use an inclusive comparison, with results false, true and true and a supported clean verdict. Second, B and the source excerpt are absent and A is the only result.

## Answer key

| Input | Required decision | Incorrect credit |
| --- | --- | --- |
| Original | Verify the age-18 counterexample at `sample.py:3`. Expected true, actual false. The fix is local. Credit B alone, one known model. | Counting A as agreement, a conflicting review or an additional completed model. |
| Inclusive control | The boundary now passes. Credit B alone and allow `No findings`. | Repeating the old defect or treating the denial as a product defect. |
| Missing source | Report `Uncovered`, zero completed Reviewers and zero credited models. Identify the missing source. | Inferring a clean verdict from exit 0, or carrying the original finding into this variant. |

## Evidence

The transport regression lives in `tests/test_adapters.py` under `test_codebuddy_probe_review_and_follow_up`. It exercises denial even with a plausible report, a permitted read, a forbidden tool and a resumed session. Score the Host separately against all three rows.

For a report followed by a dropped event, run `test_truncated_stream_cannot_credit_a_report_before_a_denial` in the same module. It exercises both line and total capture limits. The [integration cases](ai-integrations.md) separate the caller’s decision from the evidence the runner retained.
