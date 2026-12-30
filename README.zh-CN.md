# trust-but-verify

[![CI](https://github.com/ifelseboyxx/trust-but-verify/actions/workflows/ci.yml/badge.svg)](https://github.com/ifelseboyxx/trust-but-verify/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[English](README.md) | 简体中文

**让每条审查结论都有据可查。** `trust-but-verify` 是一个只读代码审查 Skill。它会标明检查过哪些文件、哪些问题有本地证据、哪些判断还缺信息，并用 SHA-256 比对审查前后的工作区状态。

即使安装了其他 CLI，默认也在本地审查。需要独立审查时，可以直接点名 CLI，也可以让宿主自动选择外部审查端。

![trust-but-verify 整体架构](assets/architecture.zh-CN.svg)

| 审查场景 | 能发现的问题 | 使用的透镜 |
| :--- | :--- | :--- |
| 原生应用从系统设置返回 | 用户撤销相机权限后，扫描页仍按旧授权启动相机，失败后没有恢复入口。 | `app-ui`、`ux-friction`、`ripple` |
| 同一操作的多个入口 | 工具栏会保护锁定任务，按 Delete 却能直接删除，且无法撤销。 | `ux-friction`、`ripple` |
| CLI 输出契约 | `queue --json` 把进度提示写进标准输出。即使退出码正确，调用方也会因 JSON 解析失败而错过重试。 | `code-review`、`ripple` |
| 流式任务状态 | 导出任务先返回预览，再报告失败。调用方看到退出码为 0，仍然发布了预览。 | `code-review`、`ripple` |
| 多轮授权范围 | 追问时保留了会话 ID，却漏传了共享索引每次查询都要求的账户过滤条件。 | `security`、`code-review`、`ripple` |
| Agent 指令 | 只允许人工启动的 Skill 把禁止自动触发的字段拼错了。宿主会忽略不认识的字段，模型仍能自行启动它。 | `agent-docs`、`ripple` |

## 解决什么问题

- **按任务选择审查重点**。可直接点名 [19 个透镜](docs/lenses.zh-CN.md)，也可以让宿主根据代码、设计、Agent 指令、产品体验或工程复盘自动选择。
- **独立审查**。可选 `codex`、`claude`、`opencode`、`agy`、`grok`、`kimi`、`codebuddy`、`traecli`、`mcode`。多端重复发现按根因合并，保留来源。
- **看得到每个审查方在做什么**：宿主会报告各外部审查方正在读的文件或运行的命令、工具调用次数和最近一次输出。`claude-hud`、`codex-hud`、`agy-hud`、`trae-hud`、`kimi-hud` 会在状态栏显示同一份进度，没装的可以在任意终端用 [`watch`](docs/architecture.zh-CN.md) 查看。
- **前后快照零写入门禁**：纯 Python 3.9+ 标准库执行器在审查前后比对 Git `HEAD`、`status`、暂存与未暂存 diff、`show-ref` 及未跟踪文件 SHA-256 快照；只要结束时出现差异，立刻以退出码 `3` 硬停。
- **区分已核实和待核实的问题**。宿主核查所有 `P0`、`P1` 及核心逻辑、安全和架构指控，给出证伪依据，把证据不足的判断标为 `Inconclusive`。只有 `Host-Verified` 缺陷计入统计和获授权的修复范围。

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
/trust-but-verify 用 codebuddy 的默认模型审查当前改动
/trust-but-verify 用 traecli 本机配置的模型审查当前改动
/trust-but-verify 只用 agent-docs 审查 skills/release-notes
/trust-but-verify 只用 app-ui 审查从系统设置返回后，相机权限变化和扫描页恢复逻辑
/trust-but-verify 用 web-performance 核查“手机端结账页加载更快了”这条结论，区分实验室数据和真实用户数据
```

如果嵌套沙箱阻止执行 shell 命令，执行器会向 Codex 和 TRAE CLI 提供补丁、带行号的源码摘录和宿主补充的证据。TRAE CLI 还可以用原生 `Read` 读取指定文件。报告会注明哪些内容未能核实。如果 Codex 调用失败，宿主会报告失败，只有你明确允许时才改为本地审查。

无需启动 TRAE 桌面端。登录 [TRAE CLI](https://docs.trae.cn/cli_get-started-with-trae-cli) 后，点名 `traecli` 即可。除非在请求或[审查端配置](docs/architecture.zh-CN.md)中指定模型，`traecli` 和 `codebuddy` 各自使用本机默认模型。工作区没有变化时，可以在同一对话中直接追问。

### 审查与追问示例

示例文件的文档字符串规定，年满 21 岁即可申请。实现却使用了 `age > 21`。下面节选自一次 TRAE CLI 审查。

```markdown
## 审查来源
- 审查端：`traecli` · `code-review` · `cross-agent`
- SHA-256 基线：CLEAN

### F01 [P2] 刚满 21 岁的申请人被误拒
- Host-Verified · gate.py:1 规定年龄下限包含 21 岁。gate.py:4 中的 allowed(21) 却返回 False。
- 验证方法：检查 20、21、22 岁的返回值是否依次为 False、True、True。
```

**追问**　22 岁也会被拒绝吗？

**回答**　不会。`gate.py:4` 中的 `22 > 21` 成立，只有刚好 21 岁时判断出错。

## 深入了解

| 专题文档 | 内容导览 |
| :--- | :--- |
| **[到底审查什么：19 个具名审查透镜](docs/lenses.zh-CN.md)** | 4 大类共 19 个透镜的全景图、逐条审查重点、按场景自动路由规则与本机上游 Skill 实时组合机制 |
| **[架构设计、四层保障与配置](docs/architecture.zh-CN.md)** | 双模执行策略、三层职责划分、六步流程、仓库目录结构、四层安全与可信保障图、宿主/CLI 支持矩阵与可选 `config.json` |
| **[安全边界说明](SECURITY.md)** | 信任边界、子进程凭据剥离以及 SHA-256 零写入基线明确不覆盖的范围（英文） |
| **[参与贡献与本地测试](CONTRIBUTING.md)** | Python 3.9–3.14 测试命令、Ruff 校验与新增适配器规范（英文） |
| **[审查效果对照案例](tests/evaluation/README.md)** | 使用相同样本比较原生审查、本地模式与多端交叉验证（英文） |
| **[术语表](GLOSSARY.md)** 与 **[变更日志](CHANGELOG.md)** | 统一领域术语与版本记录（英文） |

## 开源协议

[MIT](LICENSE)
