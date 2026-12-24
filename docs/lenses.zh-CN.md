# `trust-but-verify` 到底审查什么：19 个具名审查透镜

[返回 README](../README.zh-CN.md) | [English](lenses.md) | 简体中文

`trust-but-verify` 从 **4 大类、19 个具名审查透镜**审视代码改动、设计方案、Agent 指令、Web 与原生应用和仓库演进历史。每个透镜在 `skills/trust-but-verify/references/lenses-*.md` 中都有独立的检查准则和验收标准，按本轮命中的范围按需读取。

![trust-but-verify 到底审查什么：19 个具名审查透镜](../assets/lenses.zh-CN.svg)

## 基础工程审查（5 种）

`code-review`、`security`、`web-ui` 和 `architecture` 支持 **实时组合本机上游 Skill**。当标准本地目录中已安装对应专业 Skill 时，宿主 Agent 会实时读取并裁掉写入和交互步骤，把检查规则注入审查 Brief；未安装时自动回退内置离线基线，并在溯源区如实标出 `Lens Fallback`。`agent-docs` 始终使用内置检查。

| 透镜 | 审查重点 |
| :--- | :--- |
| `code-review` | 检查逻辑与边界条件。对照 CLI 输出契约，核实成功和失败时的标准输出、标准错误和退出码，追踪调用方如何解析和处理结果。对流式或异步调用，检查调用方收到部分输出后如何判断最终任务状态。按 `Standards` 和 `Spec` 分别报告 |
| `security` | 用 STRIDE 检查权限控制、输入校验、敏感数据和信任边界。按执行方或对话轮次核对文件和记录的授权范围，区分可读权限与实际读取。 |
| `web-ui` | DOM 语义、键盘操作、浏览器历史、焦点恢复，以及长文本和延迟加载下的布局，也适用于 WebView 内的 H5 页面 |
| `architecture` | 模块边界、依赖方向、深模块接缝与架构合理性（对照 `GLOSSARY.md` 与 ADR 检查） |
| `agent-docs` | 检查 `SKILL.md`、`AGENTS.md` 等由 Agent 加载并执行的文本。在每个目标宿主上能否按预期加载，每一步是否有看得见的完成条件，每次都要遵守的规则是否写进步骤，重复出现的规则是否彼此一致，并与脚本和 CI 相符 |

### 标准本地 Skill 查找顺序

按先后顺序查找，命中首个即采用。优先用你本机的 Skill。本机没有时才用被审仓库自带的，并在报告里写明路径。

1. `~/.agents/skills/<path>`
2. `~/.claude/skills/<path>`
3. `~/.codex/skills/<path>`
4. `~/.gemini/config/skills/<path>`
5. `./.agents/skills/<path>`
6. `./.claude/skills/<path>`
7. `./.codex/skills/<path>`

## 批判性思维（7 种）

| 透镜 | 审查重点 |
| :--- | :--- |
| `first-principles` | 第一性原理，审视基础假设，区分根因修复与表面补丁 |
| `alternatives` | 挖出隐含前提，对比三种结构不同的技术路径与权衡 |
| `reframe` | 重新定义问题，判断当前方案是否偏离真实目标或把手段当目的 |
| `ripple` | 追踪跨模块影响。对比按钮、快捷键、API 调用、定时任务等入口，检查同一操作的保护措施与副作用是否一致 |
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

## 产品体验（4 种）

| 透镜 | 审查重点 |
| :--- | :--- |
| `ux-friction` | Web 与原生应用流程中的多余操作、隐藏默认值、出错后的恢复与撤销 |
| `motion` | 检查打断或反向播放过渡动画后的最终状态、键盘焦点与减少动态效果偏好 |
| `app-ui` | 原生控件、导航、系统权限、生命周期与状态恢复、窗口焦点、系统辅助功能设置和系统集成回调 |
| `web-performance` | 按目标 URL 和设备类型核实加载速度、交互响应与布局稳定性结论 |

例如，核查“手机端结账页加载更快了”时，代码差异能指出可能的原因，实验室跟踪记录能说明该次测试的表现。要判断真实用户是否受益，需要比较该 URL 在手机端改动前后的实测数据。只有全站数据时，结账页的结论仍待核实。

## 按场景自动路由规则

你可以明确限定范围，例如“只看 motion”。未点名透镜时，宿主按审查目标选择。多个目标命中同一透镜时只审查一次。未提交的改动里既有代码又有 `SKILL.md` 时，只说“审查这批改动”也会在代码透镜之外加上 `agent-docs`，报告单独用一行列出指令的问题。

按具体行为区分平台。只问某一层的专属行为时，只用该层的透镜。例如，混合应用的编辑器中，`web-ui` 检查页面返回链接和浏览器历史，`app-ui` 检查宿主如何处理系统返回。两层都涉及时，合并下表两组透镜。`ripple` 比较两条路径是否都保护了未保存的内容，`ux-friction` 检查用户能否取消离开、继续编辑。同一缺陷只计一次。

| 审查场景 | 默认透镜 | 按需追加 |
| :--- | :--- | :--- |
| 代码或分支 diff、CLI 或 API 契约 | `code-review`、`ripple` | 涉及输入解析、鉴权、文件/路径操作、外部集成或敏感数据时追加 `security` |
| 设计、规格或重构 | `reframe`、`adversarial`、`ripple` | 涉及核心模块边界时加 `architecture`；需要方案权衡时加 `alternatives` |
| Skill、`AGENTS.md` 等 Agent 指令，单独审查或混在一批改动里 | `agent-docs`、`ripple` | 授予工具权限、加载时执行命令或根据不可信输入执行操作时追加 `security` |
| Web / H5 | `web-ui`、`ux-friction` | 涉及过渡动画或动效反馈时追加 `motion`，同一操作有多个入口时追加 `ripple` |
| 原生应用交互 | `app-ui`、`ux-friction`、`ripple` | 涉及过渡动画或动效反馈时追加 `motion` |
| 网页速度、Core Web Vitals 或 Web 性能结论 | `web-performance` | 同时要求审查交互时才追加对应的界面透镜 |
| 仓库健康与工程复盘 | `cognitive`、`archaeology`、`rework-retro` | 给定时间窗且仓库有 GitHub PR 时追加 `pr-velocity` |
