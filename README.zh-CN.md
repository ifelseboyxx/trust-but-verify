# trust-but-verify

[![CI](https://github.com/ifelseboyxx/trust-but-verify/actions/workflows/ci.yml/badge.svg)](https://github.com/ifelseboyxx/trust-but-verify/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[English](README.md) | 简体中文

**内置 16 个具名审查透镜、带 SHA-256 零写入门禁的只读代码审查 Skill。** 即使本机只装了一个编程 Agent（如只有 Codex 或只有 Claude Code），`trust-but-verify` 也能直接当结构化审查 Skill 开箱即用。当你本机装了其他外部 CLI（`codex`、`claude`、`opencode`、`agy`、`grok`、`kimi`、`mcode`）时，它会自动升级为并行 **多 Agent 交叉验证**，拉起异构 CLI 做独立冷审，再由宿主 Agent 对照本地源码逐条核真后输出报告。

> 单 Agent 装上就能直接审；多 CLI 环境下解锁异构交叉验证（**Claude Code 写 + Codex 审**、**Codex 写 + Claude 审**及多端并行共识）。

![trust-but-verify 整体架构](assets/architecture.zh-CN.svg)

## 解决什么问题

- **4 大类 16 个具名审查透镜**：覆盖基础工程（`code-review`、`security`、`web-ui`、`architecture`）、批判性思维（`first-principles`、`alternatives`、`reframe`、`ripple`、`cross-domain`、`adversarial`、`cognitive`）、工程治理与复盘（`archaeology`、`pr-velocity`、`rework-retro`）和产品体验（`ux-friction`、`motion`）。基础工程 4 种还支持实时读取本机已安装的上游专业 Skill，未安装时自动回退内置基线。
- **单 Agent 开箱即用，多 Agent 按需升级**：不强绑多 CLI，也不写死模型型号。单个宿主即可完整运行；装了额外 CLI 后自动解锁反同源跨模型审查、多端 `Consensus` / `Unique (<cli>)` 共识收敛与同会话追问。
- **前后快照零写入门禁**：纯 Python 3.9+ 标准库执行器在审查前后比对 Git `HEAD`、`status`、暂存与未暂存 diff、`show-ref` 及未跟踪文件 SHA-256 快照；只要结束时出现差异，立刻以退出码 `3` 硬停。
- **本地核真与证伪归档**：输出报告前，宿主 Agent 对照本地 `path:line` 逐条核验所有 `P0`、`P1` 及核心逻辑、安全、架构指控；被源码证伪的外部指控附一行反证归入独立表格。

## 快速上手

需要 **macOS 或 Linux**（Windows 用 WSL）、**Python 3.9+** 以及本地支持 `SKILL.md` 与 shell 的 Agent（如 **Claude Code** 或 **Codex**）。Node.js 22.20+ 仅在使用 `npx skills add` 安装时需要，skill 本身零第三方依赖。

### 安装

**方式一：通用 Agent Skills CLI（推荐）**，同时安装到 Claude Code（`/trust-but-verify`）与 Codex（`$trust-but-verify`），无命名空间前缀（`DISABLE_TELEMETRY=1` 可关闭 `npx skills` 匿名遥测）：

```bash
DISABLE_TELEMETRY=1 npx skills add ifelseboyxx/trust-but-verify -g -a claude-code -a codex
```

**方式二：Claude Code 原生插件**，走内置插件市场安装（调用名 `/trust-but-verify:trust-but-verify`）：

```bash
claude plugin marketplace add ifelseboyxx/trust-but-verify
claude plugin install trust-but-verify@trust-but-verify
```

### 发起一次审查

在宿主 Agent 中直接用中文（或任意语言）手动触发即可，报告标题、正文和外部回复都会跟随你的提问语言：

```text
/trust-but-verify 审查当前工作区未提交的改动
/trust-but-verify 用 first-principles 和 adversarial 审查 docs/rfc-auth.md
/trust-but-verify 用 codex 和 claude 深度审查安全性和涟漪效应
```

报告片段示例（英文状态标记在任何语言下保持原样，方便检索）：

```markdown
## 审查来源（Provenance）
| 审核员 | 版本 | Session ID | 模型 / 档位 | 核心方向（透镜） | 耗时 / 步数·工具 / 用量 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `codex` | `OpenAI Codex v0.176.0` | `0199-abc` | `example-codex (parsed) · high (parsed)` | 代码、安全与涟漪审查（`code-review`, `security`, `ripple`） | `48.2s / - / -` |

- **执行模式**：`cross-agent`
- **零写入基线**：`CLEAN（git status、refs 与工作区 SHA-256 摘要均未变更）`

## 核验后发现

### F01 `[P1]` 读取 diff 附件前须拒绝软链接越界
- **透镜 / 来源**：`security` · `codex`（`Unique (codex)`）· **`Host-Verified`**

## 已证伪的外部指控
| 来源 CLI | 透镜 | 外部指控 | 本地反证事实 |
| :--- | :--- | :--- | :--- |
| `codex` | `ripple` | `cleanup` 会删除 `/tmp` 下任意目录 | `session_store.py`（`is_safe_temp_dir`）强制校验 `trust-but-verify-*` 前缀与 `.trust-but-verify-owner.json` 归属标记 |
```

## 深入了解

| 专题文档 | 内容导览 |
| :--- | :--- |
| **[到底审查什么：16 个具名审查透镜](docs/lenses.zh-CN.md)** | 4 大类 × 16 透镜全景图、逐条审查重点、按场景自动路由规则与本机上游 Skill 实时组合机制 |
| **[架构设计、四层保障与配置](docs/architecture.zh-CN.md)** | 双模执行策略、三层职责划分、六步流程、仓库目录结构、四层安全与可信保障图、宿主/CLI 支持矩阵与可选 `config.json` |
| **[安全边界说明](SECURITY.md)** | 信任边界、子进程凭据剥离以及 SHA-256 零写入基线明确不覆盖的范围（英文） |
| **[参与贡献与本地测试](CONTRIBUTING.md)** | Python 3.9–3.14 测试命令、Ruff 校验与新增适配器规范（英文） |
| **[术语表](GLOSSARY.md)** 与 **[变更日志](CHANGELOG.md)** | 统一领域术语与版本记录（英文） |

## 开源协议

[MIT](LICENSE)
