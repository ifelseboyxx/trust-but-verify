# `trust-but-verify` 到底审查什么：16 个具名审查透镜

[返回 README](../README.zh-CN.md) | [English](lenses.md) | 简体中文

`trust-but-verify` 从 **4 大类、16 个具名审查透镜**审视代码改动、设计方案、前端界面和仓库演进历史。每个透镜在 `skills/trust-but-verify/references/lenses-*.md` 中都有独立的检查准则和验收标准，按本轮命中的范围按需读取。

![trust-but-verify 到底审查什么：16 个具名审查透镜](../assets/lenses.zh-CN.svg)

## 基础工程审查（4 种）

这 4 个透镜支持 **实时组合本机上游 Skill**。当标准本地目录中已安装对应专业 Skill 时，宿主 Agent 会实时读取并裁掉写入和交互步骤，把检查规则注入审查 Brief；未安装时自动回退内置离线基线，并在溯源区如实标出 `Lens Fallback`。

| 透镜 | 审查重点 |
| :--- | :--- |
| `code-review` | 逻辑错误、边界条件、代码质量与规格一致性（拆分为 `Standards` 与 `Spec` 双轴独立报告） |
| `security` | 权限控制、输入校验、敏感数据处理、信任边界、STRIDE 威胁建模与全栈安全漏洞 |
| `web-ui` | 前端界面质量、语义化 HTML、可访问性、焦点与表单规范、布局稳定性与交互标准 |
| `architecture` | 模块边界、依赖方向、深模块接缝与架构合理性（对照 `GLOSSARY.md` 与 ADR 检查） |

### 标准本地 Skill 查找顺序

按先后顺序查找，命中首个即采用：

1. `./.agents/skills/<path>`
2. `./.claude/skills/<path>`
3. `./.codex/skills/<path>`
4. `~/.agents/skills/<path>`
5. `~/.claude/skills/<path>`
6. `~/.codex/skills/<path>`
7. `~/.gemini/config/skills/<path>`

## 批判性思维（7 种）

| 透镜 | 审查重点 |
| :--- | :--- |
| `first-principles` | 第一性原理，审视基础假设，区分根因修复与表面补丁 |
| `alternatives` | 挖出隐含前提，对比三种结构不同的技术路径与权衡 |
| `reframe` | 重新定义问题，判断当前方案是否偏离真实目标或把手段当目的 |
| `ripple` | 涟漪效应，追踪跨模块耦合、调用方契约与二三阶连锁反应 |
| `cross-domain` | 跨领域思考，引入编译、数据库、系统或协议等领域的成熟解法做对照 |
| `adversarial` | 对抗性审查，以红队视角主动寻找反例、并发竞态与极端失败场景 |
| `cognitive` | 认知复杂度，从陌生接手者视角审视命名混淆、浅层跳转与长期维护成本 |

## 工程治理与复盘（3 种）

| 透镜 | 审查重点 |
| :--- | :--- |
| `archaeology` | 代码考古，结合 Git 演进区分刻意设计与可安全清理的历史包袱 |
| `pr-velocity` | PR 交付效率分析，按时间窗定位耗时最长的 PR 与协作结构瓶颈 |
| `rework-retro` | 返工分析与工程复盘，聚类高频修复与回滚，把防线推到架构、类型/CI 或测试层 |

宿主建立基线后，收集指定时间段内的 Git 或 PR 证据，再将同一份样本放进相关审查 Brief。无法取得 PR 数据时会标明本地合并记录仅供参考，缺少证据的检查会列为未覆盖。

## 产品体验（2 种）

| 透镜 | 审查重点 |
| :--- | :--- |
| `ux-friction` | 用户体验阻力与操作成本，按 8 条体验摩擦准则检查多余提问、报错清晰度与可逆性 |
| `motion` | 动效、状态切换与交互反馈审计，逐项核查因果连贯性、可打断性与 `prefers-reduced-motion` |

## 按场景自动路由规则

你可以在提问时直接点名任意透镜 ID，不点名则按场景自动组合：

| 审查场景 | 默认透镜 | 按需追加 |
| :--- | :--- | :--- |
| 代码或分支 diff | `code-review`、`ripple` | 涉及输入解析、鉴权、文件/路径操作、外部集成或敏感数据时追加 `security` |
| 设计、规格或重构 | `reframe`、`adversarial`、`ripple` | 涉及核心模块边界时加 `architecture`；需要方案权衡时加 `alternatives` |
| 前端界面与交互 | `web-ui`、`ux-friction` | 涉及过渡动效、弹窗、状态切换或操作反馈时追加 `motion` |
| 仓库健康与工程复盘 | `cognitive`、`archaeology`、`rework-retro` | 给定时间窗且仓库有 GitHub PR 时追加 `pr-velocity` |
