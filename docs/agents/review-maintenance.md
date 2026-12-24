# Maintaining review criteria

For a new review scenario, missed defect or false alarm, start with [a case](#add-a-review-case). For an upstream change, start with [the comparison](#compare-upstreams). Keep maintenance records and answer keys outside the installed skill.

## Compare upstreams

Check the affected source when a maintainer requests alignment, a local skill changes, or a case exposes drift. At the first release review each month, check the remaining sources. This is a maintainer task. Ordinary reviews use local files and offline baselines.

1. Resolve each selected repository's default branch to a commit. Compare the listed files at the checkpoint and that commit. Follow moved paths and changed checklist references. A new commit alone says nothing about the criteria.
2. For live skills, resolve the actual first match using [the lookup order](../../skills/trust-but-verify/references/lenses-upstream.md). Compare that file separately with upstream. Record missing, shadowed or locally modified files. A copy in a package manager's library may be invisible to the Host.
3. Compare each changed check with its Lens, including the offline baseline. Record what evidence the change would add or remove. Keep read-only checks, local evidence requirements and the existing report contract. Leave installation, editing, publishing and interactive steps upstream.
4. Decide per change. **Adopt** through a [case](#add-a-review-case). **Skip** when already covered, out of scope or incompatible, stating why. **Defer** when evidence or access is missing, naming the unresolved check. Keep unresolved checkpoints in place.
5. Update the table only for fully reviewed sources. Record the date, new commit, decision and case or rationale in that row. Use Git history for earlier comparisons. Report local resolution gaps separately from upstream changes.

Done when every requested path has a disposition, every adopted change has replay evidence, and deferred work can resume from the last checked revision.

## Source checkpoints

The [first public tree](https://github.com/ifelseboyxx/trust-but-verify/tree/9af163599c0fedf9f3fb6882093359ac53a92dff/skills/trust-but-verify/references) already contains all four Lens groups. The commits below identify comparison snapshots. The original import revisions are unknown. Runtime lookup remains unpinned.

| Source and revision | Files under the linked directory | Lens and retained behavior | Last check and decision |
| --- | --- | --- | --- |
| [mattpocock/skills](https://github.com/mattpocock/skills/tree/61703f8f71d668e40369940cc95e0d758d02e67b/skills/engineering) | `code-review/SKILL.md`, `codebase-design/SKILL.md`, `improve-codebase-architecture/SKILL.md` | Live `code-review` separates Standards and Spec. Live `architecture` combines module depth and seam criteria with ranked recommendations. | 2026-12-18 · Keep both mappings. The Host owns dispatch and report format. |
| [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills/tree/57d90c8b288b6d87787e6451f24af6e095ef4488/skills/security-and-hardening) | `SKILL.md` | Live `security` maps trust boundaries, STRIDE and abuse cases to controls. | 2026-12-18 · Keep inspection criteria. Implementation recipes stay upstream. |
| [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills/tree/18e8440f8e9eebe072fe1617bf19af957e942a97/skills/web-design-guidelines) | `SKILL.md`, `references/command.md` | Live `web-ui` uses the bundled checklist. | 2026-12-18 · Keep the pair. Verify the checklist against the digest in the upstream skill. |
| [backnotprop/pstack](https://github.com/backnotprop/pstack/tree/1f97edcf43e2d2543275c28e09700e85f2a3a941/skills) | `blast-radius/SKILL.md`, `principle-encode-lessons-in-structure/SKILL.md` | Distilled guidance. Check `ripple` for the safety premise, evidence levels and cleared risks, `adversarial` for intent and counterexamples, and `rework-retro` for structural prevention. | 2026-12-18 · Keep the read-only adaptation. The prevention hierarchy and Brief are maintained here. |
| [daveebbelaar/bama](https://github.com/daveebbelaar/bama/tree/22dc792ea040a35270c219c669f626594267aa1f/skills) | `design/ux-design/SKILL.md`, `code/agent-cli/rules.md`, `ship/build-and-verify/SKILL.md` | Compare entry points and recovery in `ux-friction` and `ripple`. Trace CLI contracts through consumers in `code-review`. | 2026-12-18 · Adopt [native flows](../../tests/evaluation/cases/review-flows.md#native-app) and [CLI checks](../../tests/evaluation/cases/review-flows.md#cli). Leave builds and installation upstream. |
| [emilkowalski/skills](https://github.com/emilkowalski/skills/tree/82d613b20ae1ef6e8c1951232d8f8edabf784f95/skills) | `interrupt-ui/SKILL.md`, `remove-animations/SKILL.md`, `break-ui/CATALOG.md`, `fix-layout-shift/SKILL.md` | Inspect interruption, focus and motion purpose in `motion`. Stress `web-ui` with extreme data and late content. | 2026-12-18 · Adopt [interruption](../../tests/evaluation/cases/review-flows.md#web-drawer) and [layout checks](../../tests/evaluation/cases/review-flows.md#web-layout). Keep timing preferences advisory. |
| [addyosmani/web-quality-skills](https://github.com/addyosmani/web-quality-skills/tree/afa8da942115f2961fdbfa80807ea0b232ff6c00/skills) | `core-web-vitals/SKILL.md`, `performance/references/MEASUREMENT.md`, `accessibility/SKILL.md` | Separate field, lab and source evidence in `web-performance`. Check keyboard paths in `web-ui`. | 2026-12-18 · Adopt [scoped performance evidence](../../tests/evaluation/cases/review-flows.md#product-page) and [keyboard checks](../../tests/evaluation/cases/review-flows.md#web-layout). Keep these criteria local because BAMA also ships a skill named `performance`. |
| [google-gemini/gemini-skills](https://github.com/google-gemini/gemini-skills/tree/5c22a93505d9e0722aad88fda71401067b39b8e4/skills) | `SKILL.md` in `gemini-api-cli`, `gemini-api-dev`, `gemini-embeddings-rag`, `gemini-live-api-dev`, `genie-4-live-world` and `gemini-omni-flash-api`, plus `gemini-embeddings-rag/references/file_search.md` | Check final task status in `code-review` and per-turn access scope in `security`. Use `ripple` to trace downstream effects. | 2026-12-18 · Adopt [contract cases](../../tests/evaluation/cases/ai-integrations.md). Keep call IDs, embedding compatibility, batch mapping and live session details in cases. Skip media recipes, model lists and SDK setup. |
| [mattpocock/skills](https://github.com/mattpocock/skills/tree/688f28b1fffc493a91d0d92f4a41ec1a8a853194/skills/productivity/writing-for-agents) | `SKILL.md`, `SKILL-MECHANICS.md` | Distilled guidance. Check loading, step endings, the placement of required rules and agreement between documents in `agent-docs`. | 2026-12-24 · Adopt [instruction checks](../../tests/evaluation/cases/agent-instructions.md) as a Lens. Keep word choice, negation and no-op advice at `P3`. |

The five live skill names are explicit in the distribution. The predecessor already had twelve built-in Lenses before the pstack refinements. The later adaptations above record changes to those Lenses and the addition of `web-performance` and `agent-docs`. For `first-principles`, `alternatives`, `reframe`, `cross-domain`, `cognitive`, `archaeology`, `pr-velocity`, `ux-friction` and `motion`, the original upstream mapping remains open. Require a source record or a traceable change before crediting a specific origin. A matching name or a packaging comparison is insufficient.

## Platform boundaries

The [native platform Lens](../../skills/trust-but-verify/references/lenses-app-ui.md) originated in a request to separate OS behavior from shared interaction checks. Its [routing cases](../../tests/evaluation/cases/app-ui.md) include a WebView with an unchanged host. When a new rule applies unchanged across platforms, keep it in one shared Lens. When it depends on an OS or browser contract, put it in the corresponding platform Lens and replay a neighboring case where it must stay inactive. Attribute each defect to the broken contract once.

## Add a review case

A user can supply a link, a diff, a report or a description of what a review should catch. Extract the trigger and the desired decision. Ask only for a missing fact that would change the verdict.

1. Find the closest [existing case](../../tests/evaluation/README.md) and Lens exit criterion. Extend a case when the root cause and decision match. Otherwise add a short file under `tests/evaluation/cases/` and link it from the evaluation index. Use [denied reads](../../tests/evaluation/cases/denied-read.md) as a worked example.
2. Record the origin, expected route and decision under test. Give the reviewer only a **blind prompt** and minimal sanitized inputs. In a separate **answer key**, identify the failing input, exact evidence and expected verdict, a near-identical clean control, and what to report if decisive evidence is unavailable.
3. Replay the current behavior first. Record the miss, false positive or coverage gap. If the existing rule already works, keep the case alone. Use the narrowest change that fixes a reproduced gap.

| Failure | Change |
| --- | --- |
| Wrong Lens selected | Adjust the scenario or condition in Step 2. Replay a neighboring scenario that should keep its route. |
| Correct Lens missed a judgment | Sharpen the owning checklist and exit criterion. For a live Lens, exercise both an installed source and the offline baseline. |
| Host credited unsupported evidence | Update the relevant grounding step or report rule. Replay a completed Batch alongside the gap. |
| Runner can decide from structured data | Add a failing test under `tests/` and fix the responsible module. |
| No existing Lens can express the decision | Define a distinct question, evidence and exit criterion. Add routing, reference, examples and synchronized Lens lists, counts, diagrams and tests. |

4. For a new or expanded Lens, compare the affected scenario with the [English](../lenses.md) and [Chinese](../lenses.zh-CN.md) guide tables and the corresponding captions in `assets/architecture*.svg` (README) and `assets/lenses*.svg` (guide). For each new public capability, extend `_check_lens_descriptions` in [the catalog test](../../tests/test_skill_structure.py) with its distinguishing terms in both languages. Confirm that the old captions fail, update the captions and affected examples, then render the diagrams to check fit.
5. Replay with the same inputs and settings. For model comparisons use the [evaluation protocol](../../tests/evaluation/README.md#protocol), changing only the rule under test. For deterministic checks run the regression test. Record baseline revision, candidate change, observed outcomes and any unrun trials. Keep private reports outside the repository.

Done when the case is discoverable, the failing and clean decisions have evidence, and the repository checks pass. Mark untested model behavior as pending. A passing parser test measures only the runner.
