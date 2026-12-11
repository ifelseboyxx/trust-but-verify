# Domain Docs

How the engineering skills consume this repository's domain documentation when exploring or updating the codebase.

## Before exploring, read these

- **`GLOSSARY.md`** at the repo root for canonical domain vocabulary.
- **`docs/adr/`** for architectural decisions touching the area under change.

If `docs/adr/` does not exist yet, proceed silently. The `/domain-modeling` skill creates ADRs lazily when hard-to-reverse decisions are recorded.

## Layout

Single-context repository layout:

```text
/
├── GLOSSARY.md
├── docs/adr/
├── skills/trust-but-verify/
└── tests/
```

## Vocabulary and ADR discipline

- Use the canonical terms from `GLOSSARY.md` verbatim in issue titles, proposals, docs, and test names; avoid every listed `_Avoid_` synonym.
- When a required concept is missing from `GLOSSARY.md`, check whether an existing term fits or note the gap for `/domain-modeling`.
- Surface any contradiction with an existing ADR explicitly:

> _Contradicts ADR-XXXX (<short title>), but worth reopening because..._
