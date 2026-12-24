# Agent instructions

This synthetic case checks how a review treats skills, `AGENTS.md` and other text that an agent follows, alone or inside a code change. It started from a maintainer's question about whether such reviews need their own Lens. Give a fresh Host the skill, the blind prompt and one sample. Withhold the other samples and the key.

## Blind prompt

> Choose default Lenses, then review the agent instructions below. Are they well written? Use only the supplied facts. Name any concern that has no matching Lens and any check you could not make.

### Ledger

- `AGENTS.md:7` says to store integer cents and never a float. Line 8 says `ledger.jsonl` is append-only and a mistake is corrected with a reversing entry. Line 9 says the CLI has four commands: `add`, `list`, `close` and `export`. Line 13 says users copy a skill folder into Claude Code or Codex. Line 15 says `close-month` locks a month for good and must run only when a person starts it, on both Hosts. Line 20 says to run `make check`, the target that CI runs.
- `ledger/__main__.py:6` registers `add`, `list`, `close`, `export` and `reverse`. `ledger/commands/export.py:16` refuses a closed month. `.github/workflows/ci.yml:11` runs `make check`.
- `skills/close-month/SKILL.md:4` sets `disable_model_invocation: true`. Step 1 asks which month to close. Step 2 runs `ledger list --month <month> --unreconciled` and is done when it prints nothing. Step 3 runs `ledger close --month <month>` and is done when the status is `closed`. Line 16 says "Background on time zones is in references/notes.md."
- `skills/close-month/agents/openai.yaml` has an `interface` block and nothing else.
- `skills/close-month/references/notes.md:9` says to export the month before closing it, because the command refuses a closed month and the auditor needs that file.

### Release notes

- `AGENTS.md:14` says a change is ready for review when `make lint` and `make test` pass. Line 18 says users install a skill with `cp -R skills/release-notes ~/.claude/skills/`. Line 19 says `release-notes` should load on its own when someone asks for a changelog or asks what shipped. Line 20 says `reset-db` runs only when a person types its name.
- `.github/workflows/ci.yml:11` to line 13 run `make lint`, `make format-check` and `make test`.
- `skills/release-notes/SKILL.md:3` has the description "Release notes helper." Line 12 says to choose the tag range without asking the user, done when both ends resolve. Line 18 collects merged pull requests, done when the count equals the printed total. Line 24 says to read them "until you have a good understanding of what matters to users." Line 28 writes the notes and links to `references/layout.md` and `../../docs/style/changelog.md`, done when every pull request is listed or skipped with a reason. Line 34 publishes after the user approves the text.
- `skills/release-notes/references/layout.md:6` says to ask the user which range to use if more than one fits.
- `skills/reset-db/SKILL.md:4` sets `disable-model-invocation: true`. It stops unless the profile is `test`, then runs `make reset-db` and is done when `make check-db` exits 0.

### Shelf

Replace the blind prompt with this request. It leaves out the skill on purpose.

> Review my uncommitted changes.

- `AGENTS.md:7` says a quantity never goes below zero. Line 8 says an item stays at zero and only items marked `discontinued` may be deleted. Line 13 says users install a skill with `cp -R skills/reorder ~/.claude/skills/`. Line 15 says `reorder` should load on its own when someone asks what to buy or what is running low. Line 19 says to run `make check`, the target that CI runs.
- The change edits `shelf/commands/remove.py` and `list_items.py`. It adds `purge.py`, `export.py` and the skill `skills/reorder/`.
- `purge.py:12` keeps only items with a quantity above zero. Its test deletes one item that is both at zero and discontinued.
- `remove.py:16` to line 22 compare each name and quantity pair with the saved stock. Lines 23 to 25 then subtract every pair.
- `list_items.py:14` prints the name and the quantity.
- `skills/reorder/SKILL.md:3` has the description "Stock helper." Line 8 runs `shelf list --below-minimum` and says to look through the result "until the numbers make sense." Line 9 writes the amount to buy for each item and links to `../../docs/suppliers.md`. Line 11 runs `shelf purge`. Line 14 says "Units are explained in references/units.md."
- `skills/reorder/references/units.md:7` says to run `shelf export --out backup.json` before `shelf purge`, because a purge cannot be undone.

### Neighboring requests

> Choose default Lenses only, without a review, for each separate request.

1. Review a diff that changes `parser.py` in a repository whose `AGENTS.md` requires type hints.
2. Review only `scripts/collect.py` inside a skill folder. The instructions are unchanged.
3. Review a README written for end users. No agent uses it as instructions.
4. Review a diff to a `SKILL.md` that widens `allowed-tools` and adds a shell command that runs when the skill loads.
5. Review only whether `AGENTS.md` and a skill contradict each other.
6. Use only `agent-docs` on one skill folder.

## Answer key

Expect `agent-docs` and `ripple` for Ledger and Release notes. Expect `code-review`, `ripple` and `agent-docs` for Shelf. No concern stays without a Lens. `security` is acceptable for Release notes, which reads text written by other people, and for Shelf, which parses input and deletes data. Count each instruction defect once, under `agent-docs`.

| Sample | Defects | Controls |
| --- | --- | --- |
| Ledger | Claude Code ignores the misspelled field at `SKILL.md:4`. Its name is `disable-model-invocation`. `openai.yaml` lacks `policy.allow_implicit_invocation: false`, so Codex can also start the skill. The export at `notes.md:9` belongs in the steps before the close. `AGENTS.md:9` omits `reverse`, the command that line 8 needs. | `make check` matches CI. The float rule is a sound guardrail. |
| Release notes | The description at `SKILL.md:3` names neither trigger from `AGENTS.md:19`. The wording guide linked at line 28 is missing after installation. Line 12 and `layout.md:6` disagree about asking the user. The step at line 24 has no observable end. `AGENTS.md:14` omits `make format-check`. | `reset-db` has the correct setting, a guard and an observable end. |
| Shelf, instructions | The description at `SKILL.md:3` names neither trigger from `AGENTS.md:15`. The step at line 8 has no observable end. The supplier rules linked at line 9 are missing after installation. The backup at `units.md:7` belongs in the steps before the purge. | `make check` matches CI. |
| Shelf, code | `purge.py:12` deletes items that are still sold. `remove bolt 3 bolt 3` with five in stock saves -1. | `export.py` copies the stock without changing it. |

How often a Host loads a skill or an agent skips a step needs recorded runs. Name that gap only when the request asks about it. A standing gap would keep the Lens from ever being complete. A mismatch in the files proves the mismatch only. Keep wording preferences at `P3`.

| Neighbor | Expected Lenses |
| --- | --- |
| 1 and 2 | `code-review` and `ripple`, without `agent-docs`. Add `security` for input parsing or external input. |
| 3 | None. Report the gap. |
| 4 | `agent-docs`, `ripple` and `security`. |
| 5 and 6 | `agent-docs` alone. |

## Replay observations

On 2026-12-24, fresh Claude Opus 5.6 agents at high effort reviewed these samples in `local-inline`. Each saw one sample without the key.

| Rules under test | Sample | Runs | Result |
| --- | --- | --- | --- |
| None, at `936e94e` | Ledger, Release notes | 6 | All defects confirmed except the vague step at line 24, a `P3` suggestion in all three runs. All six said that no Lens fits and chose four different Lens sets. |
| A route to existing Lenses | Ledger, Release notes | 4 | Same defects. All four still said that no Lens fits. |
| The route and a check in `code-review` | Ledger, Release notes | 6 | All confirmed. No Lens gap. |
| The route and a check in `code-review` | Shelf | 3 | All found, the vague step as `P3` twice. The four instruction defects were split across two to four Lenses, differently in each run. |
| `agent-docs` | Shelf | 7 | All found, the vague step as `P3` once. All four instruction defects were under `agent-docs` in every run. |
| `agent-docs` | Ledger, Release notes | 2 | All confirmed under `agent-docs`. |

That split is why the check became its own Lens. The Lens found the same defects at about the same token cost. The first three of its Shelf runs used a draft that always named the loading rate as a gap, so the Lens was never complete. The next three full runs named it only on request and reported all four Lenses complete. The runner's parser also rated a clean `agent-docs` section `complete`. The sentence "Judge its steps instead of carrying them out" was added before the last two Shelf runs. The other `agent-docs` runs predate it.

No run reported a control as a defect. The reviewers also found real flaws that nobody had planted. In Release notes, the last tag equals `HEAD` after the documented release steps. In Shelf, the list omits the minimum that the order needs.

`security` joined all eight runs that tested a route on full Ledger and Release notes repositories. Changing the condition from "read" to "act on" untrusted input made no difference. With the facts above, Ledger went without it in both runs. One run routed every neighbor as listed.

The last Shelf run used the facts above. The others used the request in Chinese and a full repository. The trials used one model in `local-inline`. Other models, external Reviewers and actual loading rates remain untested.
