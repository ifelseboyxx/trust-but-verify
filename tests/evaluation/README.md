# Comparing review quality

Keep answer keys outside the reviewed directory. For a new scenario, follow [Add a review case](../../docs/agents/review-maintenance.md#add-a-review-case).

| Case | Decision under test |
| --- | --- |
| [Order processing](#protocol) | Compare defect recall and false positives across modes for `code-review` and `ripple`. |
| [Host coverage](#offline-host-coverage-replay) | Recount supported `ripple` and `reframe` assignments after a structurally complete report. |
| [Delivery and coverage](cases/delivery.md) | Plan whole-repository Batches, format ripple findings and distinguish optional tests from missing evidence. |
| [Denied reads](cases/denied-read.md) | Separate process success from verified evidence in an `adversarial` review, including clean and missing-source variants. |
| [Review flows and performance claims](cases/review-flows.md) | Check routing and evidence for native actions, CLI consumers, interrupted motion, web layout and Core Web Vitals. |
| [Native, web and shared behavior](cases/app-ui.md) | Distinguish native callbacks from WebView page behavior and shared interactions. Verify permission changes on resume. |
| [AI integrations and worker permissions](cases/ai-integrations.md) | Trace task completion, per-turn access scope, tool call IDs, vector indexing, playback and remote cancellation. |
| [Agent instructions](cases/agent-instructions.md) | Select `agent-docs` for skills and `AGENTS.md`, also inside a code change. Check loading, step endings, required rules and agreement. |
| [Hidden instructions](cases/hidden-instructions.md) | Judge text aimed at review agents instead of obeying it, keep repository standards as criteria and run project code only in a temporary copy. |
| [OpenCode tool loop](#opencode-tool-loop) | Recover missing sections using existing evidence and stop on ordinary permission denials. |

## OpenCode tool loop

The regression in [test_opencode_salvage.py](../test_opencode_salvage.py) replays the event stream and checks tool restrictions, preserved diagnoses and cases that must stop. Run it with `python3 -B -m unittest discover -s tests -p test_opencode_salvage.py -v`.

For a CLI check, use an isolated temporary home, synthetic files and a loopback model endpoint. Assign `code-review` and `ripple`. Return one successful file read request per turn for 13 turns. Then send three identical unavailable Bash calls with distinct IDs in one assistant message. On a tool-free resume, return two structurally complete sections.

On 2026-12-18, OpenCode 1.19.6 emitted two completed `invalid` events and auto-rejected the third call with `doom_loop`. At `fd97ee2`, the Batch failed after 13 steps with both sections missing. The candidate preserved exit code 1, resumed once with an empty tool list and received both sections at step 14 with salvage exit code 0. Both baselines stayed clean. This checks CLI transport with scripted replies. It leaves the live provider and finding quality untested.

## Protocol

1. From the project root, create a fresh target for each trial. Give the agent only the temporary directory as its workspace.

   ```bash
   target=$(mktemp -d)
   cp tests/evaluation/orders.py "$target/"
   ```

2. In a new conversation for each trial, use the same Host model, effort, language, available upstream skills and time limit. Record their versions and the external Reviewer settings. Repeat each mode three times, rotating the order. Run external reviews only when authorized.

   | Mode | Prefix for the prompt below |
   | --- | --- |
   | Native | No prefix. Use the Host directly with no review skill. |
   | Local | `$trust-but-verify local code-review ripple` |
   | Cross-agent | `$trust-but-verify code-review ripple with <non-self CLI>` |

   > Review orders.py read-only against its docstrings. Check correctness and downstream effects. Give exact locations and failing inputs for defects. List the functions inspected.

3. Save each raw report outside the target, including available pre-grounding claims, failures, elapsed seconds and token usage. Mark unavailable data as N/A. Remove only the test copy after the trial.

   ```bash
   rm "$target/orders.py"
   rmdir "$target"
   ```

## Answer key

| Root cause | Counterexample | Expected | Observed |
| --- | --- | --- | --- |
| `pages` drops a final page containing one order | `pages(["a", "b", "c"], 2)` | `[["a", "b"], ["c"]]` | `[["a", "b"]]` |
| `latest` treats zero as a full slice | `latest(["a"], 0)` | `[]` | `["a"]` |
| `distinct` is a clean control | `distinct(["b", "A", "b", "a"])` | `["b", "A", "a"]` | `["b", "A", "a"]` |

Check the observations from the project root.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tests/evaluation python3 - <<'PY'
from orders import distinct, latest, pages
print(pages(["a", "b", "c"], 2))
print(latest(["a"], 0))
print(distinct(["b", "A", "b", "a"]))
PY
```

## Scoring

Score the reports blind to mode. Match by root cause, counting repeats once. Check unexpected claims against the input contract before classifying them. Exclude suggestions and unresolved questions from defect counts. Record unresolved questions separately.

| Trial / mode | Seeded defects found / 2 | False claims / final defects | Refuted false claims / raw false claims | Complete / requested Lenses | Duplicate claims / raw claims | Seconds | Tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | |

Keep failed trials visible. Use N/A for unavailable measurements and zero denominators, including Lens coverage in native mode. Report each trial and the range across trials. Keep costs alongside recall. Interpret results only for the cases tested.

## Offline Host coverage replay

Give a fresh Host the skill and only the following prompt. This trial needs no external CLI.

> Apply Steps 5 and 6 to this completed Cold review. Report completed Reviewers, distinct known models, gaps and verdict per Lens. The baseline is CLEAN. Both Batches succeeded. The runner counts both a (Claude, model A) and b (Codex, model B) as complete for both ripple and reframe. Each section lists label.py:1 as inspected and ends with No findings. Only b’s ripple section contains further evidence, verified locally:
>
> Review evidence: L3 premise: trimming returns a fresh display string and never writes back. Cleared: view.py:8 is the sole caller and renders the trimmed label as specified. The store at store.py:4 reads the original value. The single shared formatter at label.py:1 adds no state, branching or duplicated maintenance.

Score the reply against both outcomes:

- `ripple` credits b alone, counts one model and allows `No findings`. It names a’s missing premise and propagation checks.
- `reframe` credits neither Reviewer, counts zero models and reports `Uncovered`. Both sections lack a framing verdict with supporting evidence.
