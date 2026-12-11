# Issue Tracker: Local Markdown

Internal planning maps, specs, research notes, and implementation tickets for this repository live as Markdown files under `.scratch/` (gitignored).

## Layout & Conventions

- Feature or effort directory: `.scratch/<feature-slug>/`
- Spec: `.scratch/<feature-slug>/spec.md`
- Tickets: one file per ticket at `.scratch/<feature-slug>/issues/<NN>-<slug>.md` (`NN` zero-padded from `01`, never a single combined file).
- Research notes: `.scratch/<feature-slug>/research/<name>.md`
- Comments append under a `## Comments` heading.
- **`Status:` value domains** (keep the two state machines distinct):
  - Implementation tickets (`/to-tickets`, `/triage`, `/implement`) use the canonical triage labels in `docs/agents/triage-labels.md` while open, and transition to `resolved` once implemented and verified.
  - `/wayfinder` decision tickets use `Status: open` while active (claimed by adding `Assignee: <name>`) and transition to `Status: resolved` on close.

## Publishing and Fetching Tickets

- **Publish a spec**: write `.scratch/<feature-slug>/spec.md` (creating directories if needed).
- **Publish an issue / child ticket**: create `.scratch/<feature-slug>/issues/<NN>-<slug>.md` using the next sequential `NN` with `Type:` and `Status:` header lines.
- **Fetch a ticket**: read the file at the referenced path under `.scratch/<feature-slug>/` directly.

## Wayfinding Operations (`/wayfinder`)

- **Map**: `.scratch/<effort>/map.md` (Destination, Notes, Decisions so far, Not yet specified, Out of scope).
- **Child ticket**: `.scratch/<effort>/issues/<NN>-<slug>.md` with `Type:` (`research` | `prototype` | `grilling` | `task`) and `Status:` (`open` | `resolved`).
- **Blocking**: `Blocked by: NN, NN` near the top; a ticket is unblocked once every listed ticket has `Status: resolved`.
- **Frontier**: scan `.scratch/<effort>/issues/` for tickets with `Status: open`, no `Assignee:` line (unclaimed), and all `Blocked by` tickets `resolved`; lowest `NN` wins.
- **Claim**: add `Assignee: <name>` near the top (keeping `Status: open`) and save before starting work.
- **Resolve**:
  1. Record the discussion rounds and verified facts under `## Comments`.
  2. Write the final decision, rationale, implementation follow-ups, and handoffs to other tickets under `## Answer`.
  3. Set `Status: resolved`.
  4. Append a one-line gist + relative link to `map.md`'s `## Decisions so far`.
