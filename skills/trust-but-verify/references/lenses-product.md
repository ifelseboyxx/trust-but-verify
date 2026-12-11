# Product Lenses (UX Friction and State-Driven Motion)

Two strictly read-only product review Lenses for web UIs, GUIs, and interactive CLIs. Every finding must anchor to concrete `path:line`, component, or copy with a specific target replacement.

---

## `ux-friction` — "Keep Complexity in the System" UX Audit

- **Core principle**: Absorb complexity in the system rather than pushing it onto the user; inspect affected flows jointly across design, copy, and interaction.
- **Eight required criteria** (evaluate each against affected screens/flows with evidence):
  1. **Never ask what the system can infer**: eliminate auto-detectable settings, environment probing, defaults, and repetitive prompts.
  2. **Hide what is useless right now**: remove irrelevant controls, empty boxes, dead options, and noisy detail in the current state.
  3. **Automate what the system can do**: eliminate manual copy-paste, redundant confirmations, mechanical formatting, and auto-completable actions.
  4. **Same concept, same behavior everywhere**: verify terminology, labels, shortcuts, status colors, and interaction patterns are consistent across the product.
  5. **Immediate response and reversibility**: every action gives instant feedback, clear loading/done state, and a cancel/undo path where applicable.
  6. **Do not interrupt active work**: avoid intrusive modals, focus stealing, unexpected scroll/input resets, or breaking the user's editing context.
  7. **Easy to do common actions, hard to destroy data**: shorten high-frequency paths while clearly separating and guarding destructive operations.
  8. **Self-explanatory interface**: error messages state cause and next step, empty states guide action, and labels/metrics are unambiguous without an external manual.
- **Exit criterion**: All 8 criteria evaluated; list `path:line` + target interaction/copy for defects, or mark `Pass` explicitly.

---

## `motion` — State-Transition Motion Quality Audit

- **Inventory method**: **Enumerate every state transition** (not static components)—for every element appearing, disappearing, moving, resizing, swapping content/icons, updating numbers, pressing, hovering, loading, succeeding, or failing, ask whether the transition explains spatial and causal continuity instead of snapping abruptly. Cover page-level transitions down to individual icons, numbers, and checkmarks.
- **Seven motion standards** (audit every item):
  1. **Explain causality**: motion shows where an element came from, where it goes, and what triggered it; remove purely decorative animation.
  2. **Unified motion vocabulary**: equivalent transitions share consistent easing curves, duration steps, and rhythm tokens rather than scattered hardcoded timings.
  3. **Restrained and faster on repeat**: light, brisk, non-blocking; high-frequency interactions use shorter durations.
  4. **Responsive and interruptible**: drags/resizes track input directly; re-triggering mid-transition redirects smoothly without stalls or snaps.
  5. **Zero layout cost**: animate compositor-friendly properties (`transform`, `opacity`) only; avoid layout thrashing and jank on long lists or large containers.
  6. **Zero side effects**: no flicker, jitter, layout shift (CLS), or clipped overflow; strictly honor `prefers-reduced-motion`.
  7. **Consistent across viewports and themes**: verify mobile, narrow, wide, and dark/light themes remain coherent.
- **Exit criterion**: State-transition-indexed motion gap inventory (`path:line` + current snap/defect + target property/easing/trigger + `prefers-reduced-motion` handling), calling out missing shared motion tokens or unguarded reduced-motion paths.
