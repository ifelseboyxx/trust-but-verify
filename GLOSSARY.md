# trust-but-verify

A user-invoked agent skill for strictly read-only, 19-lens code reviews backed by a SHA-256 Zero-write baseline. It runs out of the box in Local mode inside the Host agent and offers Multi-agent cross-CLI verification with Host-grounding when other Reviewer CLIs are available.

## Language

These canonical terms govern English engineering docs, specs, and tests; localized user-facing guides (such as `*.zh-CN.md`) use natural local equivalents while preserving fixed English machine status tokens.

### Roles

**Host agent**:
The agent that runs this skill and performs **Host-grounding** on what **Reviewers** return.
_Avoid_: main agent, 主 Agent

**Reviewer**:
An external agent CLI dispatched in Multi-agent mode to review one **Batch** in one session.
_Avoid_: external CLI, external agent, route, 端, 路由

### Review shape

**Execution mode**:
How a review executes: **Local mode** (`local-subagent` or `local-inline` inside the **Host agent**, requiring zero external CLIs) or **Multi-agent mode** (`cross-agent`, dispatching external **Reviewers** in parallel via `audit_runner.py run`).
_Avoid_: fallback mode, degraded mode

**Lens**:
A named review perspective with its own criteria file.
_Avoid_: 透镜, perspective, angle

**Batch**:
A set of **Lenses** sent to a single **Reviewer** in one dispatch.
_Avoid_: job, chunk

**Lens budget**:
The maximum number of **Lenses** allowed in one **Batch**.
_Avoid_: lens-budget (as prose), lens limit

**Slow reviewer**:
A **Reviewer** whose **Lens budget** is capped at two because its sessions run slowly.
_Avoid_: slow route, 慢路由

**Review depth**:
How hard the user asks a **Reviewer** to think on one dispatch: light, standard or deep. It changes only the **Reviewer**'s reasoning effort, never which model reviews.
_Avoid_: 强度词, intensity, review level

**Cold review**:
A review round run in a fresh **Reviewer** session so earlier rounds cannot anchor it.
_Avoid_: fresh review, clean session

**Follow-up**:
A question about an earlier finding on an unchanged workspace. The **Host agent** answers one about a local finding from source. One about an external finding uses the same **Reviewer** session when available or a targeted Brief otherwise.
_Avoid_: 同轮追问, resume review

### Output

**Output language**:
The language the user-facing output of one turn is written in: the report's headings and prose and the dispatch lines, plus what **Reviewers** are told to reply in. It is the main language of the user message that triggered the turn, unless the user named a language earlier in the conversation; fixed tokens such as severities and verification labels never change with it.
_Avoid_: conversation language, 对话语言, locale

### Verification

**Host-grounding**:
The **Host agent** checking each **Reviewer** claim against local source or read-only commands; "host" always means the **Host agent**, never the machine.
_Avoid_: verification pass, fact-check

**Inconclusive**:
A checked claim that cannot yet be confirmed or disproved. Record the missing evidence separately from unchecked `External-Unverified` claims and confirmed findings.

**Refuted claim**:
A **Reviewer** claim disproved by **Host-grounding**, archived separately with a one-line counter-evidence.
_Avoid_: false positive, hallucination (as a label)

**Zero-write baseline**:
The SHA-256 snapshot of covered repository state taken before dispatch and compared after, verifying no persisted post-run changes remain (see `SECURITY.md` for explicit exclusions).
_Avoid_: SHA-256 基线, integrity check
