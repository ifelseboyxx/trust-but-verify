# Upstream Engineering Lenses (Live Local Skills + Built-In Baselines)

Resolve each requested upstream Lens from standard local skill directories first. When a matching skill exists, read it live, strip write or interactive steps, and inject its review criteria into the Brief so external **Reviewers** apply that standard read-only. When absent, use the built-in offline baseline below and record `Lens Fallback` in the Final Report's Provenance section. When the match comes from the reviewed repository, record its path there too.

For each selected Lens, include its **Shared checks** with either source. Apply them only to the named scenario. Record a missing decisive check as `Uncovered`.

## Standard Local Skill Resolution Order (First Match Wins)

Check the user's own directories first, then the reviewed repository. A repository must not replace criteria that the user installed.

1. `~/.agents/skills/<path>`
2. `~/.claude/skills/<path>`
3. `~/.codex/skills/<path>`
4. `~/.gemini/config/skills/<path>`
5. `./.agents/skills/<path>`
6. `./.claude/skills/<path>`
7. `./.codex/skills/<path>`

---

## `code-review` — Dual-Axis Standards & Spec Review

- **Shared checks** only for CLI contracts. Trace a successful invocation and a material failure through the caller. Compare flags, defaults, exit status and machine output with the documented contract. Check stdout separately from stderr, including progress messages. For each error, can the caller choose the correct recovery? Cite the producer and consumer, the triggering input and the observed or traced outcome.
- For streamed or asynchronous CLI and API results, identify what proves completion for this run. Trace how the caller handles a failed or missing final status and a truncated stream after plausible output. Credit success only when the contract allows it. Cite the event and the caller's decision.
- **Local skill path**: `code-review/SKILL.md` (e.g., Matt Pocock's `code-review` skill)
- **Live trimming rule**: Extract the **Standards axis** (repository coding standards first + Fowler 12-smell baseline) and **Spec axis** (missing, out-of-scope, or misimplemented requirements). Require the Reviewer to emit `#### Standards` and `#### Spec` as separate sections with independent rankings.
- **Built-in offline baseline**:
  - **Standards axis**: Check repository standards first (`AGENTS.md`, `CODING_STANDARDS.md`, `CONTRIBUTING.md`, etc.), then apply Fowler's 12 smells (Mysterious Name, Duplicated Code, Feature Envy, Data Clumps, Primitive Obsession, Repeated Switches, Shotgun Surgery, Divergent Change, Speculative Generality, Message Chains, Middle Man, Refused Bequest) as `P3` judgment calls. Repository standards override defaults; skip checks already enforced by linters/formatters.
  - **Spec axis**: Locate the referenced spec, issue, PR description, or `docs/`/`specs/` document and quote requirements verbatim to identify missing behavior, scope creep, or wrong implementations. State `No spec available` when none exists.
  - In `Review evidence`, give separate per-axis counts and the top finding for `Standards` and `Spec`.

## `security` — Trust Boundaries, STRIDE, and Full-Stack Hardening

- **Shared checks** for delegated reads. Compare the intended files or records with the effective grant for each worker or turn, including sibling inputs and reused sessions. Check independent access controls before claiming exposure. Distinguish an excessive grant from an observed read.
- **Local skill path**: `security-and-hardening/SKILL.md`
- **Live trimming rule**: Inject threat modeling (Trust Boundaries + STRIDE + Abuse Cases), boundary classification, and full-stack hardening controls; restrict output to strictly read-only vulnerability findings and positive hardening targets.
- **Built-in offline baseline**:
  - Map Trust Boundaries (trust depends on who controls the write: network requests, files, env vars, LLM outputs, derived paths) and key assets; walk STRIDE across each boundary with concrete Abuse Cases.
  - Audit every touched control surface: SQL/NoSQL/Shell parameterization and XSS escaping; per-endpoint per-resource authorization (IDOR prevention); strong password hashing and secure cookie flags; shared-store rate limiting; security headers and explicit CORS allowlists; no secret or stack-trace leaks; input schema and upload validation; SSRF protection (full DNS + redirect blocking against private ranges); destructive derived-path operations (symlink resolution + allowlisted root + minimum depth + ownership check); credential isolation; lockfile/install-script supply-chain risks; PII minimization; OWASP LLM Top 10 (untrusted model output, code-side permission boundaries, context/tenant isolation). Mark untouched domains `N/A`.

## `web-ui` — Web Interface Guidelines Audit

- **Shared checks** for Web UI. Check DOM semantics, browser history and URL state where affected. Inside a WebView, follow the page up to its handoff to the host. Check CSS and media queries such as `prefers-reduced-motion` where applicable.
- Trace the affected task at the narrowest supported width with realistic extremes such as unbroken identifiers, translated labels, missing fields and large values. Check whether late data or fonts move an action under the pointer. Distinguish expected expansion from an unexpected shift and identify what displaced the element.
- Follow keyboard entry, activation, dismissal and focus return as applicable. Check accessible names, roles and changing states. Cite the failing step, component and source or supplied trace. A still image cannot establish keyboard behavior, timing or screen reader announcements. Use `Pass` only for verified checks.
- **Local skill path**: `web-design-guidelines/SKILL.md` **and** `web-design-guidelines/references/command.md` (e.g., Vercel's `web-design-guidelines`)
- **Live trimming rule**: **Always read `references/command.md` as well** when present (it contains the full checklist). Require `file:line` findings per affected UI file.
- **Built-in offline baseline**:
  - Audit affected UI files across 8 surfaces: semantic HTML & accessibility (`<button>`/`<a>`, `aria-label`, `alt`, `aria-live`, keyboard access, heading hierarchy); `:focus-visible` visibility without overlay occlusion; form semantics (never block paste, inline errors, focus first invalid field, unsaved-changes guard); compositor motion (`transform`/`opacity`, explicit transition properties, `prefers-reduced-motion`, interruptibility); typography truncation and overflow (`min-w-0`, `tabular-nums`, empty states, long UGC); explicit image dimensions (CLS) and virtualization for lists >50 items; URL state sync and touch layout (`touch-action`, `overscroll-behavior`, `env(safe-area-inset-*)`, never disable zoom, keyboard/mouse parity for gestures); dark theme (`color-scheme: dark`), `Intl.*` formatting, and hydration safety. Mark clean inspected files `Pass`.

## `architecture` — Deep Modules & Seam Audit

- **Local skill path**: `improve-codebase-architecture/SKILL.md` **and** `codebase-design/SKILL.md`
- **Live trimming rule**: Extract the Deep Modules vocabulary (`codebase-design`) and deepening opportunity criteria (`improve-codebase-architecture`) combined with `GLOSSARY.md` and `docs/adr/`. Strip HTML generation, browser launching, and interactive grilling; emit a strictly read-only deepening list with before/after ASCII sketches, `Strong / Worth exploring / Speculative` ratings, and one Top Recommendation.
- **Built-in offline baseline**:
  - Apply Deep Modules vocabulary (`Module`, `Interface`, `Implementation`, `Adapter`, `Depth`, `Seam`, `Leverage`, `Locality`) alongside `GLOSSARY.md` and `docs/adr/` to scan changed hotspots for shallow pass-throughs, fragmented hops, test-induced locality splits, and leaky seams.
  - Filter candidates with the `Deletion Test`, "interface as test seam", and "one adapter is a speculative seam; two adapters prove a real seam". Flag ADR friction explicitly as `Contradicts ADR-XXXX`. Include touched files, before/after structure sketches, concrete benefit, rating (`Strong` / `Worth exploring` / `Speculative`), and a single Top Recommendation.
