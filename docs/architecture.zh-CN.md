# 架构设计、四层保障与配置

[返回 README](../README.zh-CN.md) | [English](architecture.md) | 简体中文

纯提示词审查很容易漏掉只读参数、算不准仓库变更，也没法可靠解析流式日志和超时状态。`trust-but-verify` 把语义判断和确定性 Python 护栏拆成三层，并按你本机实际装的 Agent 从单端平滑扩展到多端并行验证。

## 两档执行模式：单 Agent 开箱即用，多 Agent 进阶验证

| 执行模式 | 适用场景 | 执行方式 | 覆盖能力 |
| :--- | :--- | :--- | :--- |
| **单 Agent 模式**（`local-subagent` 或 `local-inline`） | 默认模式，即使本机已安装其他 CLI | 直接当只读审核 Skill 在宿主内运行（支持原生只读子代理时优先派子代理实现冷审隔离，否则内联只读），配合 `audit_runner.py prepare` 与 `verify` 校验零写入 | 全部 19 个透镜、本机上游 Skill 实时组合、运行前后 SHA-256 零写入基线、本地 `path:line` 证据与如实的 `local-*` 溯源 |
| **多 Agent 交叉验证**（`cross-agent`） | 你点名审查端或要求外部审查 | 通过 `audit_runner.py run` 并行拉起外部只读 CLI 做独立冷审，再由宿主做完整本地源码核真 | 包含上述全部能力，额外解锁反同源跨模型独立视角、多端 `Consensus` / `Unique (<cli>)` 共识收敛、证伪指控归档与同会话追问 |

如果嵌套沙箱阻止 Codex 或 TRAE CLI 执行 shell 命令，审查仍采用 `cross-agent` 模式。执行器默认保留 `--sandbox read-only`，通过标准输入传入审查 Brief、补丁（如有）和相关源码片段。两个审查端都沿用你指定的模型和推理档位。

此时 Codex 只能依据收到的材料审查，TRAE CLI 还可以用原生 `Read` 读取指定文件。全仓冷审时，执行器会向 TRAE CLI 提供最多 12 KiB 的 Git 文件清单，清单经过过滤。设置了 `targets` 的 `security` 批次只接收分配给它的路径清单。宿主会对照本地源码核实发现并注明覆盖缺口。如果 Codex 调用失败，其他指定的审查端继续执行。宿主会报告失败，只有你明确允许时才改为本地审查。

## 三层职责划分

1. **第 1 层：Skill 控制面（`SKILL.md` + 9 份 `references/*.md`，由宿主 Agent 运行）**
   宿主 Agent 负责语义判断。它先推断审查范围、选定单端或多端执行模式、路由 19 个透镜并实时读取本机上游 Skill，再生成带范围约束的审查 Brief。执行完成后，由它对照本地源码核真，按你的提问语言写出最终报告。
2. **第 2 层：确定性 Python 执行器（`scripts/*.py`，纯 Python 3.9+ 标准库）**
   执行器按职责拆分模块，每个文件最多 500 行。`probe` 检查 CLI 和配置，按名称查找候选模型。`prepare` 记录 SHA-256 基线并按需生成补丁。`run` 并行派发批次、隔离权限、解析输出并核对基线，`status` 报告后台启动状态与进度快照，`watch` 在终端里显示进度，`cancel` 可中止指定批次。`verify` 在本地审查结束后核对基线，`cleanup` 清理有归属标记的临时目录。
3. **第 3 层：审查执行面（单 Agent 本地执行 或 9 个外部审查 CLI）**
   嵌套沙箱阻止 Codex 或 TRAE CLI 执行命令时，执行器生成最多 96 KiB 的证据，文件清单也计入上限。执行器按补丁和 `targets` 生成带行号的摘录，并用符号匹配寻找可能的定义、调用方和测试。宿主核对匹配结果并补充必要的 Git 或 PR 证据。

## 六步执行流程

1. **锁定输入**。依次检查你指定的目标、当前对话刚讨论或改动的目标、工作区未提交的改动、当前分支相对默认分支的差异。取首个非空范围，只有四项都为空时才询问范围。宿主确定输出语言，自动选择执行模式。
2. **透镜路由与 Skill 组合**：按场景自动配透镜或响应点名，只加载命中的 `references/lenses-*.md`，实时读取本机上游 Skill，并按每批透镜预算拆成并行批次（常规 1–4 个，慢速审查端 1–2 个）。
3. **准备隔离工作目录**：运行 `audit_runner.py prepare`，在 `$TMPDIR/trust-but-verify-*` 下写入归属标记、可选的 `diff.patch` 和运行前的 `baseline.json`。随后按需收集 Git 或 PR 证据，编写审查 Brief 和多端模式下的 `jobs.json`。如果所有批次都缺少必要证据，先运行 `verify` 再结束。
4. **执行审查与零写入门禁**：先向用户发一条简洁派发提示，随后多端模式跑 `audit_runner.py run`，单端模式本地只读审查后跑 `audit_runner.py verify`。只要仓库出现改动或采样失败，立刻以退出码 `3`（`DIRTY`）硬停。
5. **核真与结果收敛**：对照本地源码核查全部 `P0`/`P1` 与核心指控，将多端重复根因合并为 `Consensus` / `Unique (<cli>)`，把证伪指控归档进独立表格。
6. **输出报告与交接**：按你的输出语言交付报告（保留英文状态标记与如实的执行模式溯源）；除非触发指令明确授权审查后直接修复，否则目标仓库保持只读，交由用户拍板下一步。

## 四层安全与可信保障

把真实仓库交给 AI 审查会遇到四类典型风险：审查时改坏文件、沿用写代码同模型的盲区、编造与源码不符的缺陷，或者漏审透镜、暗中换了模型档位。`trust-but-verify` 按顺序用四层独立保障分别拦住这些问题，并把验证证据写进每份报告。

![trust-but-verify 怎么保证审查既安全又可信](../assets/verification-layers.zh-CN.svg)

### 01. 仓库零写入（SHA-256 基线门禁）

每次审查前后（多端模式走 `prepare` + `run`，单端模式走 `prepare` + `verify`），`audit_runner.py` 都会对 Git `HEAD`、`git status --porcelain -uall`、暂存与未暂存 diff、`git show-ref`（全部分支与标签）、全部已跟踪与未跟踪文件磁盘内容和权限位以及未忽略空目录算一次 SHA-256 摘要（非 Git 目录遍历文件、权限位、软链接与空目录）。多端模式下，每个正式审查 CLI 默认使用只读参数、临时文件严格落在 `$TMPDIR/trust-but-verify-*`，并剥离无关云平台、危险 `GIT_*`、发布与友商凭据。

运行结束后只要摘要有任意变化，或者采样本身出错，执行器立刻以退出码 `3`（`DIRTY`）硬停，中断后续汇报。

**明确边界**：SHA-256 基线不覆盖 Git 仓库中的 `.gitignore` 忽略的未跟踪文件与目录、非 Git 目录的缓存排除项（`.git`、`node_modules`、`.venv`、`venv`、`.pytest_cache`、`.DS_Store`）、refs 之外的 `.git/` 内部文件（hooks、本地 config）、仓库外软链接目标、`<repo_root>` 之外的文件以及外部 CLI 自身出网行为。实验性适配器 `mcode` 仅事后校验，无法事前拦截写入。详见 [SECURITY.md](../SECURITY.md)。

单端模式下，审查只在仓库外的临时副本里运行项目代码。直接在仓库里运行可能留下被 Git 忽略的缓存，而基线不覆盖这类文件。

### 02. 视角独立与冷审（跨模型共识）

- **单 Agent 模式**：宿主支持原生只读子代理时，优先派全新子代理（`local-subagent`）脱离写码上下文审查；无子代理能力时走内联只读（`local-inline`），并在溯源区如实标明单模型范围。
- **多 Agent 交叉验证**。宿主会使用你点名的 CLI。如果你要求外部审查但未点名 CLI，宿主会优先使用 `host_preferred_reviewer` 中可用且与宿主不同的 CLI。未配置或配置不可用时，宿主按下方宿主支持矩阵中的顺序自动选择。每轮冷审开启全新独立会话（第 2 轮起只注简短已拍板权衡清单）。两路以上并行审查时，同一根因合并为 **`Consensus`**，单端独报标为 **`Unique (<cli>)`**，仓库未改时还可按原 `session_id` 发起同会话追问。

追问时，宿主把上轮 `CLEAN` 结果的 `baseline.digest` 作为 `previous_digest` 传入。它必须与本轮 `prepare` 的 `digest` 一致，派发前还会重新检查工作区。摘要不匹配或缺失时改为冷审。摘要匹配但缺少会话 ID 时，使用针对该问题的 Brief。追问本地审查的发现时，宿主同样比对摘要，一致就直接对照源码回答。

### 03. 指控真实性（宿主本地核真）

输出最终报告前，宿主 Agent 对照本地 `path:line`、符号定义和只读命令输出，逐条核验所有 `P0`、`P1` 以及核心逻辑、安全和架构指控：

- 本地核实通过的缺陷标注 **`Host-Verified`**。
- 核查后证据不足的指控标为 **`Inconclusive`**，说明缺什么证据以及如何验证。未核查的非核心 `P2` 标为 **`External-Unverified`**。两类均不计入已确认缺陷或修复范围。
- 被本地源码证伪的外部指控单独归入证伪表格，每条附一行本地反证；若外部 CLI 用其他语言回复，保留其指控原文。

### 04. 执行过程与覆盖溯源

每份报告开头都会写明执行模式（`cross-agent`、`local-subagent` 或 `local-inline`），多端模式下直接从输出流解析实际 CLI 版本、`session_id`、模型名、推理档位、耗时、步数与工具调用数、Token 用量。模型和档位优先采用审查端实际输出（`parsed`），其次是本次选定的设置、本地 CLI 配置（`local config`）和 `CLI default`。宿主将 `probe` 返回的非空模型 ID 连同 `model_source`（`user config`、`opencode.model`、`opencode.small_model` 或 `discovery`）写入 `jobs.json`。单独传入的模型记为 `explicit`，追问时沿用的模型记为 `previous run`。超时截断（`timeout_partial`）、重试、补救轮次、漏审透镜（`missing_lenses`）与内置基线回退（`Lens Fallback`）都会紧贴溯源表下方逐条列清。

冷审时分开看报告交付和审查覆盖。进程正常退出后，`status: success` 表示所有指定章节都已按格式交付。缺少章节或格式不完整时返回 `incomplete`。最终报告的模型和推理档位以 `results` 为准，即使启动快照显示了其他设置。

每个 Lens 的 `lens_coverage` 分为完整（`complete`）、已交付但有证据缺口（`partial`）、缺节（`missing`）和格式不完整（`malformed`）。`missing_lenses` 只列缺节。只有 `complete` 的章节才有资格计入顶层 `coverage[lens].complete`。宿主按 Lens 的完成标准核实证据，再统计完成审查的 Reviewer 和去重后的模型数。源码能证明的调用路径可以只做静态审查，要求实测的指标仍需测量数据。宿主可以单独核实部分覆盖下的发现。追问单独核验直接答复。

Codex 和 TRAE CLI 可能在模型收到请求前，把示例中的技能名当作调用指令。执行器会转义标准输入里的美元符号前缀，并说明如何还原。如果输入以斜杠命令开头，执行器会在命令前加上文本说明。原始任务书和源文件保持不变。

Claude、CodeBuddy、agy、Kimi 和 OpenCode 每次冷审都使用单独的附件目录，只放本次分配的任务书和可选补丁。恢复会话时不新增附件目录授权。

如果单行或整个 JSONL 事件流超过采集上限，Claude、CodeBuddy、Kimi 和 OpenCode 即使退出码为 0，该轮也记为失败。OpenCode 首轮截断时不触发补写，补写轮截断时不采纳该轮章节。

OpenCode 首轮最多 24 步。若超时且无输出，或已完成至少一步后正常退出但无输出、推理耗尽输出预算，或冷审正常结束时报告缺章、章节结构不完整，执行器会在原会话中关闭工具补写一次（最多额外 420 秒），保留首轮发现。

普通权限拒绝不会触发重试。只有符合以下全部条件的冷审才会在拒绝后沿用这一次无工具补写。

- 原会话已成功执行 `read` 或 `grep`，至少完成一步，报告仍缺章或章节结构不完整。
- 连续两条已完成的 `invalid` 工具事件都指明 `bash` 不可用，紧接着会话以唯一的错误 `UnknownError: The user rejected permission to use this specific tool call.` 终止，退出码为 1。

补写仅使用已有证据，不再尝试执行 `bash`。

当模型声明了更低档位时，补写会对 `xhigh` 或 `max` 降档，并在思考耗尽中断后降到严格低于首轮的档位（若首轮未传 `--variant`，则优先选用已声明的 `low`、`none` 或 `medium` 档位）以压缩收尾思考开销。未声明匹配更低档位的模型沿用首轮设置。超时后有可用文本的批次仍标为 `timeout_partial`。Grok 分别报告超时无输出、超时输出截断和 JSON 无效。

后台派发后，宿主通过 `status --work-dir <dir> --wait 10` 核对各审查进程是否已启动，向用户列出模型、推理档位和透镜。随后用 `status --work-dir <dir> --since <revision> --wait 60` 等待变化。额度耗尽等需要用户处理的失败会优先提示，其他批次继续执行。每个运行中的批次还会显示该 CLI 正在做什么、调用了几次工具、距上次输出多少秒。Grok 结束时才一次性输出，所以没有中间步骤可显示。进度快照不含审查正文，最终以基线核验后的结果为准。

你也可以自己看同一份进度：

- **状态栏**：`claude-hud`、`codex-hud`、`agy-hud`、`trae-hud`、`kimi-hud` 以及其他能读共享进度文件的工具，会自动显示自己会话发起的审查。
- **任意终端**：进入项目目录，运行 `python3 <skill_dir>/scripts/audit_runner.py watch`。这里列出整个项目的审查，并标明由哪个宿主发起。

### 共享进度文件（Agent Progress v1）

每次 `run` 会在 `$AGENT_PROGRESS_DIR` 写一个 JSON 文件，未设置时写到 `${XDG_STATE_HOME:-~/.local/state}/agent-progress/`。读写双方只约定这份格式，互不要求安装对方。

```json
{
  "version": 1,
  "source": "trust-but-verify",
  "pid": 4242,
  "caller": "codex",
  "session_id": "01a2c62a-4d6c-7470-a827-f7cd27ed97ee",
  "cwd": "/abs/project",
  "started_at": 1798603615.8,
  "closed_at": null,
  "jobs": [
    {
      "id": "gemini-core",
      "agent": "agy",
      "name": "Gemini",
      "title": "核心审查",
      "state": "running",
      "started_at": 1798603615.8,
      "last_at": 1798603640.1,
      "ended_at": null,
      "action": { "kind": "read", "target": "auth.py" },
      "steps": 17,
      "reason": ""
    }
  ]
}
```

- `caller` 是宿主 CLI，`session_id` 是它的会话编号，状态栏靠这两项隐藏别处发起的审查。未知时为空串，这时各家状态栏都会显示。MiniMax Code 没有能认出它的环境变量，从一个宿主的终端里再启动另一个宿主时两家的变量并存，这两种情况都算未知。`session_id` 只为 Claude Code、Codex 和 Antigravity CLI 填写。
- `state` 取值为 `queued`、`running`、`success`、`failed`、`timeout`、`timeout_partial` 或 `cancelled`。报告为 `incomplete` 时显示为 `failed`，`reason` 写明缺少的透镜。重跑会在 `title` 后标出第几次。
- `action.kind` 取值为 `read`、`search`、`edit`、`run`、`tool`、`think` 或 `reply`。目标和原因会先脱敏、截短，并去掉终端控制字符。
- 文件仅当前用户可读，整份原子替换，超过 24 小时由后续运行清理。目录位于被审仓库内时不写。写入失败只会关闭这份文件，审查照常进行。

长任务可用 `cancel --work-dir <dir> --only <id>` 中止一个批次。沿用保留的工作目录、任务清单和输出路径，在原 `run` 命令后加 `--only <id>` 或 `--only <id1>,<id2>` 即可并行重跑选定的批次。任务清单仅允许调整 `timeout_sec`。执行器重新核对基线，在同一份结果中保留其他批次及重跑历史。使用 `--out` 时每完成一个批次就原子更新文件，待 `baseline.clean` 为 true 后再采纳结果。

## 目录结构与渐进披露

实际分发安装到用户机器上的内容全部放在 `skills/trust-but-verify/` 目录内，不含测试文件、Node 工具链或第三方包。`SKILL.md` 将适配器细则、报告模板和透镜准则拆到 `references/` 下按分支按需读取：

```text
trust-but-verify/
├── .claude-plugin/               # Claude Code 插件与插件市场清单（唯一版本号来源）
├── docs/                         # 渐进式专题文档（19 透镜与架构设计，中英双语）
├── skills/trust-but-verify/      # 实际安装的 Skill 分发体（由单测白名单严格守卫）
│   ├── SKILL.md                  # 宿主 Agent 六步控制面
│   ├── agents/openai.yaml        # Codex 界面元数据与手动触发策略
│   ├── references/               # 按分支与命中透镜按需加载的参考文档
│   │   ├── cli-adapters.md       # 审查 CLI 能力、深度映射、配置与 jobs.json 契约
│   │   ├── report-format.md      # 冷审 Brief、无会话追问 Brief 与最终报告模板
│   │   ├── lenses-upstream.md    # 基础工程 4 透镜（本机上游 Skill + 离线基线）
│   │   ├── lenses-agent-docs.md  # 基础工程（agent-docs）
│   │   ├── lenses-critique.md    # 批判性思维 7 透镜
│   │   ├── lenses-audit.md       # 工程治理与复盘 3 透镜
│   │   ├── lenses-product.md     # 产品体验（ux-friction、motion）
│   │   ├── lenses-app-ui.md      # 产品体验（app-ui）
│   │   └── lenses-web-performance.md # 产品体验（web-performance）
│   └── scripts/                  # 纯 Python 3.9+ 标准库执行器（每个模块 <= 500 行）
│       ├── audit_runner.py       # 命令行入口：probe / prepare / run / status / watch / cancel / verify / cleanup
│       ├── safe_io.py            # dir_fd 锚定原子文件读写与仓外路径边界守卫
│       ├── session_store.py      # 仓外目录、严格基线绑定与无竞态安全清理
│       ├── baseline_gate.py      # Git/非 Git 磁盘直算 SHA-256 基线（含空目录与权限位）
│       ├── workspace.py          # 过滤版 diff.patch（含零提交工作树）与加固 Git 命令
│       ├── registry.py           # CLI 画像、档位夹逼与本地只读探测
│       ├── user_config.py        # 原子化 ~/.config/trust-but-verify/config.json 加载器
│       ├── process_exec.py       # 有界子进程捕获/流式执行、进程组终止与凭据剥离脱敏
│       ├── stream_filters.py     # 各 CLI JSONL 流式行裁剪过滤器
│       ├── parsers.py            # 各 CLI stdout/stderr/JSONL 流与溯源信息解析器
│       ├── report_sections.py    # Lens 章节结构与证据缺口判定
│       ├── adapters.py           # 任务解析、统一分派表与 Claude、CodeBuddy 适配器
│       ├── progress.py           # 后台启动确认与进度快照
│       ├── activity.py           # 从各 CLI 实时输出读出当前工具和目标
│       ├── agent_progress.py     # 供状态栏读取的共享进度文件
│       ├── progress_view.py      # `watch` 终端视图
│       ├── redaction.py          # 密钥脱敏与终端安全文本
│       ├── dispatch.py           # 并行调度、取消、重跑和覆盖统计
│       ├── evidence.py           # 有大小限制的带行号源码摘录
│       ├── exec_adapter.py       # Codex 和 TRAE CLI 的沙箱与最终答复采集
│       ├── grok_adapter.py       # Grok 只读工具白名单与终止原因
│       ├── models.py             # OpenCode 模型发现与候选匹配
│       ├── opencode_adapter.py   # opencode --pure + models --verbose 透传与 420s 收尾轮
│       └── cli_adapters_extra.py # agy / kimi / mcode 适配器
├── scripts/release_tool.py       # 发版 tag 校验与 CHANGELOG 发布说明提取工具
└── tests/                        # 仓根单测套件（不随 Skill 分发进用户目录）
```

### 几个关键设计取舍

- **不写死任何模型型号**：模型更迭远快于 Skill 发版。未指定 `model` 时沿用各 CLI 的本机默认模型。审查深度（`light` / `standard` / `deep`）只调整推理档位。
- **测试留在仓库根目录**：`skills/trust-but-verify/` 会被直接装进用户环境，把 `tests/` 放在仓根可以避免测试桩进入安装目录，也不会污染被审查仓库的工作区。
- **通用透传 `opencode --pure` 插件模型**：`--pure` 会为了安全禁用本地插件与 MCP，导致插件动态注册的模型列表消失。适配器在派发前先跑一次 `opencode models <provider> --verbose`，再把查到的模型元数据与合法 `variants` 通过 `OPENCODE_CONFIG_CONTENT` 注入纯模式会话。

## 宿主支持矩阵

| 宿主 Agent | 支持档位 | 安装与调用 | 说明 |
| :--- | :--- | :--- | :--- |
| **Claude Code** | 承诺并实测 | `npx skills add`（`/trust-but-verify`）或原生插件（`/trust-but-verify:trust-but-verify`） | 默认在本地审查。外部审查优先使用已安装的 `codex` |
| **Codex** | 承诺并实测 | `npx skills add`（`$trust-but-verify`） | 默认在本地审查。外部审查优先使用 `claude`，其次为 `agy` |
| `agy`、`opencode`、Gemini CLI、Cursor/Grok Build 及其他支持 SKILL.md 与 shell 的 Agent | 文档提及（未实测） | `npx skills add -a <agent>` | 单 Agent 与多 Agent 模式均可使用；Gemini CLI 不识别 `disable-model-invocation`，可能被模型自动触发 |
| `claude.ai` 网页/桌面端上传、Skills API | 不支持 | — | 无本机 shell 与代码仓工作区，无法跑 `audit_runner.py` 的 SHA-256 零写入校验 |

## 外部审查 CLI 支持面（多 Agent 进阶能力）

| 审查 CLI（别名） | 档位 | 只读保障机制 | 透镜预算 |
| :--- | :--- | :--- | :---: |
| `codex` | 正式 | 原生 `--sandbox read-only`。如果嵌套沙箱阻止执行 shell 命令，Codex 默认审查通过标准输入收到的材料。 | 1–4 |
| `claude` | 正式 | `--tools "Read,Grep,Glob"` + `--permission-mode plan` + `--strict-mcp-config` | 1–4 |
| `opencode` | 正式 | `--pure --agent plan`，禁用写/bash/MCP、隔离附件目录，通过 `opencode models --verbose` 通用透传插件注册模型 | 1–4 |
| `agy` | 正式 | `--mode plan --disable-slash-commands`，禁用写/联网/子代理/`mcp(*)`，只读命令白名单正则 | 1–4 |
| `grok` | 正式 | `--permission-mode plan --disable-web-search --no-subagents --no-memory --tools read_file,grep,list_dir --deny MCPTool` | 1–4 |
| `kimi` | 正式（慢速审查端） | 冷审注入 `--agent-file` 禁用写/shell/联网/子代理工具（`-S` 追问受限于 Kimi CLI 参数互斥，沿用该会话原有配置） | 1–2 |
| `codebuddy` | 实验性 | 指定 `Read,Grep,Glob`，用 `dontAsk` 拒绝未授权操作，隔离 MCP，只加载用户级配置。仅在点名或配置偏好时选用。 | 1–4 |
| [`traecli`](https://docs.trae.cn/cli_non-interactive-execution) | 实验性 | `exec` 初审和 `exec resume` 追问都使用 `--sandbox read-only` 和 `--ask-for-approval never`。仅在点名或配置偏好时选用。沿用 CLI 登录状态，无需启动桌面端。 | 1–4。全仓冷审时，宿主每批只分配一个 Lens。 |
| `mcode`（`minimax`） | 实验性 | 仅提示词约束 + 事后 SHA-256 零写入基线校验（无法事前拦截写操作） | 1–4 |

## 可选本机配置

点名探测时，`probe` 在 JSON 中按名称返回 `resolved`、`ambiguous` 或 `not_found`。退出码 0 表示探测已完成，派发前还要检查每个名称的状态和 `model_source`。配置的别名优先。按名称匹配 OpenCode 模型时，执行器依次采用匹配的审查端配置、`model`、`small_model`。直接指定 OpenCode 时沿用其默认模型。

`lens_budget` 是每批透镜数的上限（可填 1–8）。执行器取配置值与模型上限中的较小值，普通模型最多 4 个，慢模型最多 2 个。`probe` 返回实际透镜预算和单透镜的建议超时 `recommended_timeout_sec`。TRAE CLI 全仓冷审时，宿主读取 `reviewers[name].whole_repo`，在每批任务中设置 `"whole_repo": true`。执行器据此限定每批只能有一个透镜。

安全审查涉及多个规模较大、相互独立的模块时，宿主按信任边界给 TRAE CLI 分批。每批追踪一条完整的数据流。所有批次都有充分证据后，该审查端计一次。全仓冷审使用 DeepSeek Flash 时，如果从 TRAE CLI 本机配置继承了 `xhigh`，执行器会改用 `high`，并记录 `effort_source: whole_repo`。显式指定的档位、轻量或深度审查要求以及审查端配置优先。遇到模型输出上限（`output_issue: output_limit`）时，应缩小范围后重新冷审。

普通批次默认 900 秒，TRAE CLI 全仓冷审、Grok、OpenCode 或至少三个透镜的批次默认 1500 秒，慢模型默认 1800 秒。批次或审查端指定的 `timeout_sec`（1–7200 秒）优先。执行结果记录超时预算 `timeout_sec` 及来源 `timeout_source`。

如果嵌套沙箱阻止执行 shell 命令，你可以明确允许 Codex 关闭自身的写入保护来运行 shell 命令。将本机配置中的 `reviewers.codex.allow_nested_sandbox_fallback` 设为 `true`，或仅在单次任务中将 `allow_nested_sandbox_fallback` 设为 `true`。如果外层沙箱允许写入，SHA-256 校验只能在运行结束后检测改动。

开箱即用，无需任何配置。如果你在多 Agent 模式下想给审查设一套独立的个人默认值（比如平时写代码让 Codex 保持 `medium`，跑审查时默认走 `high`，或者配几个模型短别名、把慢模型限制到 2 个透镜），可以在 `~/.config/trust-but-verify/config.json` 创建可选配置文件。设置了 `$XDG_CONFIG_HOME` 时，放在该目录下的同名路径。不要在这里放 API Key：

```json
{
  "reviewers": {
    "codex": { "effort": "high" }
  },
  "aliases": {
    "fast-oc": "opencode:provider/model-id"
  },
  "slow_model_patterns": ["*/slow-tier/*"],
  "host_preferred_reviewer": {
    "codex": "agy"
  },
  "default_output_language": "zh-CN"
}
```

## 开发与验证

CI 在 Linux 与 macOS 上运行 Python 3.9–3.14 测试矩阵、Ruff 静态与格式检查、Skill 结构与双语文档/SVG 一致性校验以及 `claude plugin validate .`。这些测试验证的是脚本和替身适配器，不代表对用户本机真实第三方 CLI 的零写入担保。

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```
