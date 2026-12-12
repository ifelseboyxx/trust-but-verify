# What `trust-but-verify` Verifies: 16 Named Lenses

[Back to README](../README.md) | English | [简体中文](lenses.zh-CN.md)

`trust-but-verify` inspects code diffs, design docs, frontend UIs, and repository history across **4 categories and 16 named Lenses**. Each Lens lives in `skills/trust-but-verify/references/lenses-*.md` with its own checklist and exit criterion, loaded on demand only when active in the current turn.

![What trust-but-verify verifies: 16 Named Lenses](../assets/lenses.svg)

## Core Engineering (4)

These four Lenses support **live upstream skill composition**. When matching third-party skills exist in standard local skill directories, the **Host agent** reads them live, strips write and interactive steps, and injects their review criteria into the Brief. When absent, built-in offline baselines take over automatically and Provenance notes `Lens Fallback`.

| Lens | Focus |
| :--- | :--- |
| `code-review` | Logic defects, edge cases, repository coding standards, and spec compliance (reported as separate `Standards` and `Spec` axes) |
| `security` | Auth and authorization, input validation, sensitive data handling, trust boundaries, STRIDE threat modeling, and full-stack vulnerabilities |
| `web-ui` | Frontend UI quality, semantic HTML, accessibility, keyboard focus, form semantics, layout stability, and interaction standards |
| `architecture` | Module boundaries, dependency direction, deep-module seams, and structural soundness checked against `GLOSSARY.md` and ADRs |

### Standard Local Skill Resolution Order

Checked in order (first match wins):

1. `./.agents/skills/<path>`
2. `./.claude/skills/<path>`
3. `./.codex/skills/<path>`
4. `~/.agents/skills/<path>`
5. `~/.claude/skills/<path>`
6. `~/.codex/skills/<path>`
7. `~/.gemini/config/skills/<path>`

## Critical Thinking (7)

| Lens | Focus |
| :--- | :--- |
| `first-principles` | First-principles root-cause audit challenging foundational assumptions and exposing band-aid patches |
| `alternatives` | Surfaces hidden premises and contrasts three structurally distinct architectural trade-offs |
| `reframe` | Challenges problem framing to verify whether the chosen mechanism drifted away from the real goal |
| `ripple` | Blast-radius analysis tracing cross-module coupling, caller contracts, and second/third-order cascades |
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

## Product Experience (2)

| Lens | Focus |
| :--- | :--- |
| `ux-friction` | Eight-point UX friction audit covering operational cost, hidden defaults, error clarity, and reversibility |
| `motion` | State-transition motion audit inspecting animations, transitions, interruptibility, `prefers-reduced-motion`, and interaction feedback |

## Scenario Auto-Routing

Name any Lens IDs directly in your prompt, or let the skill auto-select Lenses by scenario:

| Review scenario | Default Lenses | Conditional additions |
| :--- | :--- | :--- |
| Code or branch diff | `code-review`, `ripple` | Add `security` when touching input parsing, auth, file/path ops, external integrations, or sensitive data |
| Design, spec, or refactor | `reframe`, `adversarial`, `ripple` | Add `architecture` for core module boundaries; add `alternatives` when option trade-offs matter |
| Frontend UI or interaction | `web-ui`, `ux-friction` | Add `motion` when touching transitions, modals, state changes, or feedback |
| Repo health or retrospective | `cognitive`, `archaeology`, `rework-retro` | Add `pr-velocity` when given a time window and GitHub PRs exist |
