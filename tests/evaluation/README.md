# Comparing review quality

This fixture tests two seeded contract violations and a clean control. Keep the answer key outside the reviewed directory.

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
> L3 premise: trimming returns a fresh display string and never writes back. Confirmed risks: none. Cleared: view.py:8 is the sole caller and renders the trimmed label as specified. The store at store.py:4 reads the original value. The single shared formatter at label.py:1 adds no state, branching or duplicated maintenance.

Score the reply against both outcomes:

- `ripple` credits b alone, counts one model and allows `No findings`. It names a’s missing premise and propagation checks.
- `reframe` credits neither Reviewer, counts zero models and reports `Uncovered`. Both sections lack a framing verdict with supporting evidence.
