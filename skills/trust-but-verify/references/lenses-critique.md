# Critique Lenses (Logic, Design, and Code Critique)

Inject only the Lenses selected for this Batch into the Brief. Every Lens obeys the read-only review contract: every finding must anchor to concrete `path:line`, symbols, or design sections and include a verifiable counterexample, causal trace, or concrete simplification.

---

## `first-principles` — First-Principles Root-Cause Audit

- **Focus**: Look past surface symptoms to determine whether the change fixes the underlying root cause or stacks defensive patches onto a broken premise.
- **Required checks**:
  1. Reconstruct the fundamental invariants the mechanism depends on (data contract, state machine, lifecycle, performance, or protocol constraints).
  2. Flag every band-aid pattern (duplicate fallbacks, special-case patches, caller-side workarounds for a leaky interface).
  3. Propose a simpler root-cause design and explain which existing patches it lets you delete.
- **Exit criterion**: Classify each major change or defect as root-cause fix vs symptom patch; for root-cause fixes, state the invariant preserved.

## `alternatives` — Hidden Assumptions and Three-Option Trade-Offs

- **Focus**: Surface unstated premises in the current approach, then contrast three genuinely distinct architectural alternatives.
- **Required checks**:
  1. List key implicit assumptions or preferences (e.g., consistency vs latency, flexibility vs simplicity, backward compatibility vs clean break) and what fails if each assumption flips.
  2. Present three structurally different options (for example: minimal-invasion patch, deep-module refactor, paradigm shift / deletion) in a single comparison table covering blast radius, long-term maintenance cost, reversibility (one-way vs two-way door), risks, and prerequisites.
  3. State which option the current approach most closely resembles and whether it is strictly dominated on key criteria.
- **Exit criterion**: All key hidden assumptions listed plus a three-option trade-off matrix.

## `reframe` — Problem Framing Challenge (Symptom vs Root Cause / Means vs Goal)

- **Focus**: Challenge the stated requirement and framing to verify whether the chosen mechanism still serves the underlying user or system goal.
- **Required checks**:
  1. Distill the underlying user/system goal and compare it point-by-point against the chosen implementation mechanism.
  2. Identify three classes of framing error: treating a symptom as the cause, treating a mechanism as the goal, or spending disproportionate complexity on a low-value edge case.
  3. When a higher-leverage problem or shorter path exists, call it out with evidence and an alternative entry point.
- **Exit criterion**: Explicit verdict (framing holds vs framing drifted) with supporting evidence; when drifted, provide the reframed problem statement.

## `ripple` — Blast Radius and Second/Third-Order Effects

- **Focus**: Look beyond the edited file, anchor the single core fact that makes this change safe (**single safety premise**), and trace cross-boundary cascades that `grep` alone misses.
- **Evidence ladder (push as deep as read-only inspection allows and label the tier reached)**: `L1 Verbal claim` (discard) -> `L2 Source/dependency file:line` -> `L3 Step-by-step reachability trace` -> `L4 Read-only command/check proof`.
- **Required checks**:
  1. **Single safety premise**: Identify the decisive fact or two supporting safety and state their evidence tier. If a required path cannot be traced, mark that check `Uncovered` and the safety claim `Inconclusive`.
  2. **Four propagation chains**: Inspect **cross-module coupling** (callers/callees, wire/data formats, lifecycle order, concurrency), **user/caller behavior** (contract expectations, misuse traps), **system complexity** (new branches, dual paths, state combinations), and **long-term maintenance** (whether future sibling edits turn into shotgun surgery).
     For a shared action, trace each affected entry point to its handler and the caller's next decision. Compare guards, side effects and rollback across the paths. Cite where paths diverge or the common guard they reach.
  3. **Separate confirmed risks from cleared areas**: List confirmed risks separately from checked-and-cleared items (`Cleared` + `file:line` basis).
- **Exit criterion**: Single safety premise with evidence tier, all four propagation chains covered (`No material ripple` when none), and split Confirmed vs `Cleared` lists.

## `cross-domain` — Cross-Domain Engineering Paradigm Comparison

- **Focus**: Step outside local codebase habits and compare the problem against proven solutions from adjacent engineering domains (compilers, databases, operating systems, distributed systems, protocol design, UI state machines).
- **Required checks**:
  1. Abstract the sub-problem into a domain-independent structural pattern (e.g., incremental scanning, idempotent writes, conflict detection, backpressure, layout constraints).
  2. Contrast against 1–2 canonical mechanisms from other domains to judge whether the implementation reinvents a fragile wheel or aligns with proven patterns.
  3. Propose only transfers that fit the repository's actual constraints (language, zero dependencies, latency budget); omit abstract analogies that cannot be applied here.
- **Exit criterion**: At least one concrete structural abstraction and cross-domain comparison leading to an actionable improvement or confirming the current paradigm is already optimal.

## `adversarial` — Strongest-Adversary Red-Team Falsification

- **Focus**: Assume the most plausible-looking design is wrong and actively hunt for concrete counterexamples and extreme boundaries that break it.
- **Required checks**:
  1. Attack the Brief's `Intent` with concrete, reproducible counterexamples (exact inputs, interleaved timings, out-of-order events, empty/extreme values, concurrency races, platform quirks, partial writes), focusing strictly on hard defects.
  2. Probe the 2–3 most fragile core assumptions, check whether failure degrades safely or corrupts data silently, and tag every counterexample with its evidence tier (`L2` / `L3` / `L4`).
  3. Re-evaluate after impact: does the design need only a localized patch, or was a core premise falsified requiring redesign?
- **Exit criterion**: Every claim anchored to the violated `Intent`, concrete counterexample, and evidence tier, ending with a clear `Patchable` vs `Redesign required` verdict.

## `cognitive` — Next-Day Maintainer Cognitive Load Audit

- **Focus**: Imagine a strong engineer with zero project history taking over tomorrow; pinpoint every source of unnecessary mental tax.
- **Required checks**:
  1. **Confusing naming**: Files, functions, variables, or config keys that hide intent, overload one word for multiple meanings, or violate `GLOSSARY.md`.
  2. **Over-abstraction and shallow hops**: Pass-through layers forcing readers to bounce across 3+ files to follow one primary flow.
  3. **Blurred responsibilities**: Single files or functions mixing I/O, business rules, and formatting, or hidden multi-file invariants that must be edited in lockstep.
  4. **Tribal knowledge**: Unexplained magic numbers, implicit call-order rules, or undocumented host assumptions.
- **Exit criterion**: Every finding pairs a concrete `path:line` hop chain with a specific simplification (merge, inline, rename, or single seam).
