# What `trust-but-verify` Verifies: 19 Named Lenses

[Back to README](../README.md) | English | [简体中文](lenses.zh-CN.md)

`trust-but-verify` inspects code diffs, design docs, agent instructions, web and native apps, and repository history across **4 categories and 19 named Lenses**. Each Lens lives in `skills/trust-but-verify/references/lenses-*.md` with its own checklist and exit criterion, loaded on demand only when active in the current turn.

![What trust-but-verify verifies: 19 Named Lenses](../assets/lenses.svg)

## Core Engineering (5)

`code-review`, `security`, `web-ui` and `architecture` support **live upstream skill composition**. When matching third-party skills exist in standard local skill directories, the **Host agent** reads them live, strips write and interactive steps, and injects their review criteria into the Brief. When absent, built-in offline baselines take over automatically and Provenance notes `Lens Fallback`. `agent-docs` always uses its built-in checks.

| Lens | Focus |
| :--- | :--- |
| `code-review` | Check logic and edge cases. Verify the CLI output contract on success and failure. Trace stdout, stderr and exit codes through the caller. For streaming or asynchronous results, check how the caller determines final task status after partial output. Report `Standards` and `Spec` separately. |
| `security` | Check authorization, input validation, sensitive data and trust boundaries using STRIDE. Compare each worker’s or turn’s access scope with the intended files or records. Distinguish a grant from an actual read. |
| `web-ui` | DOM semantics, keyboard access, browser history, focus recovery and layout with long or late content, including H5 pages inside a WebView |
| `architecture` | Module boundaries, dependency direction, deep-module seams, and structural soundness checked against `GLOSSARY.md` and ADRs |
| `agent-docs` | Check a `SKILL.md`, `AGENTS.md` or other text that an agent follows. Does it load when intended on every target Host? Does each step end in a condition the agent can observe? Do the steps contain every rule that all runs need? Do repeated rules match each other and the scripts and CI they describe? |

### Standard Local Skill Resolution Order

Checked in order (first match wins). Your own skills come first. A skill in the reviewed repository is used only when you have none installed, and the report names its path.

1. `~/.agents/skills/<path>`
2. `~/.claude/skills/<path>`
3. `~/.codex/skills/<path>`
4. `~/.gemini/config/skills/<path>`
5. `./.agents/skills/<path>`
6. `./.claude/skills/<path>`
7. `./.codex/skills/<path>`

## Critical Thinking (7)

| Lens | Focus |
| :--- | :--- |
| `first-principles` | First-principles root-cause audit challenging foundational assumptions and exposing band-aid patches |
| `alternatives` | Surfaces hidden premises and contrasts three structurally distinct architectural trade-offs |
| `reframe` | Challenges problem framing to verify whether the chosen mechanism drifted away from the real goal |
| `ripple` | Trace effects across modules. Compare guards and side effects across entry points such as buttons, shortcuts, API calls and scheduled tasks. |
| `cross-domain` | Compares the sub-problem against proven mechanisms from adjacent engineering domains |
| `adversarial` | Red-team falsification hunting concrete counterexamples, concurrency races, and extreme failure modes |
| `cognitive` | Next-day maintainer cognitive load audit spotting confusing names, shallow hops, and tribal knowledge |

## Engineering Governance & Retro (3)

| Lens | Focus |
| :--- | :--- |
| `archaeology` | Git history evolution triage separating intentional design constraints from safely removable legacy debt |
| `pr-velocity` | PR cycle time and collaboration bottleneck analysis across a Git or GitHub PR time window |
| `rework-retro` | Clusters recurring fixes, reverts, and churn hotspots to harden prevention at architecture, type/CI, or test layers |

After capturing the baseline, the Host gathers Git or PR evidence for the selected window and includes the same sample in relevant Briefs. When PR data is unavailable, local merges are labeled as a proxy. Checks without sufficient data are reported as uncovered.

## Product Experience (4)

| Lens | Focus |
| :--- | :--- |
| `ux-friction` | Unnecessary steps, hidden defaults, undo and error recovery across web and native app flows |
| `motion` | Interrupt or reverse a transition and check the final state, keyboard focus and reduced-motion behavior |
| `app-ui` | Native controls, navigation, OS permissions, lifecycle and state restoration, window focus, system accessibility settings and integration callbacks |
| `web-performance` | Check loading, responsiveness and layout stability claims against the available evidence for the target URL and device class |

For a claim that mobile checkout loads faster, a diff can suggest a cause and a lab trace can show what happened in one test. To assess the impact on users, compare before-and-after field data for the checkout URL on mobile. Origin-wide data alone leaves the checkout claim unverified.

## Scenario Auto-Routing

You can name specific Lenses or say “motion only”. Otherwise the Host selects Lenses by review goal and counts each Lens once across matching scenarios. When uncommitted changes contain both code and a `SKILL.md`, a plain “review my changes” adds `agent-docs` to the code Lenses. The report lists the instruction defects in their own row.

Choose by the behavior being reviewed. For a platform-specific question, use only its Lens. In a hybrid editor, `web-ui` checks the page's back link and browser history. `app-ui` checks how the host handles system Back. If both are in scope, combine the two rows. `ripple` compares the two paths for unsaved edits, and `ux-friction` checks whether users can cancel and continue editing. Count any shared defect once.

| Review scenario | Default Lenses | Conditional additions |
| :--- | :--- | :--- |
| Code or branch diff, CLI or API contract | `code-review`, `ripple` | Add `security` when touching input parsing, auth, file/path operations, external integrations, or sensitive data |
| Design, spec, or refactor | `reframe`, `adversarial`, `ripple` | Add `architecture` for core module boundaries; add `alternatives` when option trade-offs matter |
| Skills, `AGENTS.md` or other agent instructions, alone or inside a larger change | `agent-docs`, `ripple` | Add `security` when they grant tools, run commands on load or act on untrusted input |
| Web / H5 | `web-ui`, `ux-friction` | Add `motion` for animated feedback or transitions and `ripple` for shared entry points |
| Native app interaction | `app-ui`, `ux-friction`, `ripple` | Add `motion` for transitions or animated feedback |
| Web speed, Core Web Vitals or a web performance claim | `web-performance` | Add UI Lenses only for separate interaction concerns |
| Repo health or retrospective | `cognitive`, `archaeology`, `rework-retro` | Add `pr-velocity` when given a time window and GitHub PRs exist |
