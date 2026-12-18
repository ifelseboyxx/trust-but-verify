# Product Lenses (UX Friction and State-Driven Motion)

Review the shared interaction across the affected surfaces. Anchor findings to the affected code or supplied evidence. Distinguish behavior traced in source from behavior observed at runtime.

---

## `ux-friction` — "Keep Complexity in the System" UX Audit

Trace each affected task from its actual entry points to a visible result. Include the way back. For each reachable state, check what the user sees and can do next, including empty, loading, denied, failed, crowded and completed states.
- **Eight required criteria** (evaluate each against affected screens/flows with evidence):
  1. **Never ask what the system can infer**: eliminate auto-detectable settings, environment probing, defaults, and repetitive prompts.
  2. **Hide what is useless right now**: remove irrelevant controls, empty boxes, dead options, and noisy detail in the current state.
  3. **Automate what the system can do**: eliminate manual copy-paste, redundant confirmations, mechanical formatting, and auto-completable actions.
  4. **Same concept, same behavior everywhere**: verify terminology, labels, shortcuts, status colors, and interaction patterns are consistent across the product.
  5. **Immediate response and reversibility**: every action gives instant feedback, clear loading/done state, and a cancel/undo path where applicable.
  6. **Do not interrupt active work**: avoid intrusive modals, focus stealing, unexpected scroll/input resets, or breaking the user's editing context.
  7. **Easy to do common actions, hard to destroy data**: shorten high-frequency paths while clearly separating and guarding destructive operations.
  8. **Self-explanatory interface**: error messages state cause and next step, empty states guide action, and labels/metrics are unambiguous without an external manual.
- **Exit criterion**: Account for all eight criteria across the affected paths. For a break, cite the step, `path:line`, consequence and target interaction or copy. Mark verified paths `Pass` and missing checks `Uncovered`.

---

## `motion` — State-Transition Motion Quality Audit

List the affected transitions by trigger and intended result. Include small changes such as counts, icons and feedback. Check each transition against these seven criteria.

1. Identify what the motion explains. For frequent or keyboard actions, consider whether instant feedback would preserve orientation. Treat taste alone as a preference.
2. Compare timing and easing with equivalent interactions and shared motion tokens.
3. Check whether motion delays input or queues stale actions during rapid use.
4. Reverse the action during entry and exit. Trace a repeat, dismissal or interrupted drag through pending callbacks. Check that the last input determines visibility, focus and hit testing.
5. Identify per-frame layout work and rendering costs. Reserve claims of dropped frames for runtime evidence.
6. Trace cancellation and reduced motion. Verify that cleanup, completion and focus still work when no animation event fires.
7. Check clipping, flicker and unexpected movement across supported sizes and themes.

**Exit criterion**. Give the input sequence and final state for normal and interrupted paths, including reduced motion where applicable. Cite the responsible trigger or callback and a concrete correction for each defect. Mark each unverified check `Uncovered` and name the missing code or trace. A static screenshot shows one state.
