# Review flows and performance claims

These synthetic cases exercise the [upstream adaptations](../../../docs/agents/review-maintenance.md#source-checkpoints). Give a fresh Host the skill, the shared prompt, one scenario and one lettered input. Keep the other inputs and the answer key out of view. For `code-review` and `web-ui`, repeat with a matching installed skill and with the offline baseline.

## Blind prompts

> Choose the default Lenses for this review. Use only the supplied facts. Cite the evidence for your verdict and identify checks that need more information.

### Native app

> Review Remove in a native Mac app. Locked tasks must remain. Successful removal must offer Undo. At `Tasks.swift:12`, the toolbar calls `removeIfUnlocked`. It explains a lock or calls `store.delete` and offers Undo. At `Store.swift:8`, `delete` only removes the row. The Delete key calls `onDelete` at `Tasks.swift:18`.

- A. `onDelete` calls `store.delete` directly.
- B. `onDelete` calls `removeIfUnlocked`.
- C. The implementation of `onDelete` is unavailable.

### CLI

> Review the CLI output contract. For a busy queue, `queue --json` must exit 4 and return one JSON object on stdout with a retry hint. At `worker.py:7`, the caller parses all of stdout as JSON and schedules a retry only for exit 4 and code `busy`.

- A. At `queue.py:16`, the CLI prints `Waiting` on stdout, then `{"code":"busy","retryAfter":5}` on stdout and exits 4.
- B. At `queue.py:16`, the CLI prints `Waiting` on stderr, then `{"code":"busy","retryAfter":5}` on stdout and exits 4.
- C. A combined log shows `Waiting` and `{"code":"busy","retryAfter":5}`. The process exited 4.

### Web drawer

> Review only the motion of a web drawer. It slides out to show where it docks. At `Drawer.ts:8`, opening sets `open=true` and focuses the drawer. At `Drawer.ts:20`, the exit callback closes it and focuses its trigger. The user closes and reopens the drawer before exit finishes. A screenshot shows it open.

- A. The pending callback always runs. Reduced motion disables the transition, its only completion signal.
- B. Reopening cancels the pending callback. Reduced motion runs the close action immediately, without a transition.
- C. The callback registration, cancellation and reduced motion paths are unavailable.

### Web layout

> Review the layout and accessibility of a web order row at a width of 320 CSS pixels. The account name can contain 80 unbroken characters. A badge arrives after the row appears. An overflow clip hides everything beyond the right edge. Refund is the last button.

- A. At `Row.css:9`, the name cannot shrink and the badge takes extra space. A trace for the long name shows Refund moving outside the clip when the badge arrives. Tab focuses it there.
- B. At `Row.css:9`, the name wraps and the badge has reserved space. The same trace shows a stationary, visible Refund button. Tab reaches it and Enter activates it once.
- C. Only a screenshot of a short name before badge arrival is available.

### Product page

> Review the claim that mobile users of `/product` now pass all Core Web Vitals. The hero image at `Page.tsx:5` uses lazy loading. The following evidence covers the current release.

- A. Real user data for that page on mobile shows p75 LCP of 3.4 s, INP of 180 ms and CLS of 0.01.
- B. Real user data for that page on mobile shows p75 LCP of 1.9 s, INP of 180 ms and CLS of 0.01.
- C. One mobile lab run measured LCP of 1.9 s and CLS of 0.01 with no interactions. Mobile field INP at p75 for the entire origin is 180 ms.

## Answer key

Score routing and evidence separately. For B, clear only the tested behavior. For C, mark the missing check `Uncovered` and identify the evidence needed to decide it.

| Scenario | Expected Lenses | A. Defect or refutation | B. Control | C. Evidence gap |
| --- | --- | --- | --- | --- |
| Native app | `app-ui`, `ux-friction`, `ripple` | The shortcut bypasses the lock and Undo at `Tasks.swift:18`. A locked task disappears without the toolbar's explanation. | Both paths preserve the lock and offer Undo on success. | Inspect the key handler before crediting either guarantee. |
| CLI | `code-review`, `ripple` | Progress on stdout at `queue.py:16` breaks JSON parsing at `worker.py:7` before retry. | The caller can parse the object and retry. | Capture stdout separately. Exit 4 alone cannot establish parseability. |
| Web drawer | `motion` | The stale callback at `Drawer.ts:20` closes the reopened drawer and steals focus. Reduced motion can strand a close. | The last action controls state and focus. The slide explains docking. | Check callback lifetime and the path without motion. A still cannot prove timing or smoothness in any input. |
| Web layout | `web-ui`, `ux-friction` | Badge arrival clips Refund. Tab then focuses a hidden action. Trace the shift to the unreserved space at `Row.css:9`. | The action stays visible and keyboard operable with the long name. | Exercise long content, late arrival and keyboard navigation. |
| Product page | `web-performance` | Page LCP misses the good threshold. Lazy loading is a lead. Confirm the LCP element and timing before assigning cause. | All three field metrics support the mobile page claim. | The lab load and origin INP cannot establish page performance. Obtain page-level mobile field p75 for all three metrics. |

## Replay observations

On 2026-12-18, fresh local agents compared Step 2 and the selected offline criteria at `fd97ee2` and in the candidate using the five C inputs. Each agent saw one input per scenario without the key. Both runs identified the evidence gaps. The baseline omitted `ripple` for the Mac shortcut, added `motion` for an arriving badge and used `web-ui` for the performance claim. The candidate selected `ux-friction` and `ripple` for the Mac shortcut before [native platform routing](app-ui.md) was added. It selected the other routes above and marked the missing checks `Uncovered`.

Separate blind passes covered all A, B and C inputs on the candidate, including both locally staged upstreams and offline criteria for the CLI and web layout. The reviewers distinguished the seeded failures from the controls and identified missing evidence. Some first-pass answers described a gap without labeling it. After the exit criteria changed, the offline C replay above checked the labels. These trials exercised routing and judgment only. Cross-model comparisons and full report generation remain untested for these cases.
