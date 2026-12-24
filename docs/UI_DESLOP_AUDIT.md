# MirrorX 前端 UI 体检（ui-deslop）与清理记录

依据：[`oxmumu3/ui-deslop` · `skills/ui-deslop/SKILL.md`](https://github.com/oxmumu3/ui-deslop/blob/main/skills/ui-deslop/SKILL.md) 及同仓库 `references/smells-catalog.md`、`references/report-template.md`。

## 体检范围

- **实时入口**：`frontend/package.json` → `src/main.tsx` → `src/App.tsx` → `CommandBar`、`TaskLedger` / `TaskInspector` / `TaskFormDialog` / `ModelDownloadForm`、`ModelsPage`、`ImagesPage` / `ImageSearchPanel`；样式只检查被引用的 `src/artifacts.css` 规则。
- **跳过**：`node_modules`、`dist`、`.tmp-build`、`tests`、历史原型 / 设计稿、`.codegraph` 与旧 `ModelSearchDialog` 等非实时入口。
- **设计系统上下文**：现有 MirrorX 蓝灰品牌色、亮 / 暗主题 token、shadcn 组件约定、`frontend/public/icon.svg`。不更换框架、不改业务逻辑、保留可访问名称与键盘操作。
- **检查方式**：源码逐项对照 catalog；浅色页面（任务台账、模型热榜 / 搜索、镜像搜索 / Registry / 本地包、新建任务弹窗）与暗色页面（任务台账、模型热榜 / 搜索、镜像搜索 / Registry）实际截图目检。无第三方依赖，未安装新包。

## 发现与已应用的最小修复

用户已明确要求“体检后进行修改、去除 AI 味”，因此以下项目在体检后直接按最小范围修复。

| # | Smell | 位置（修复前） | 当前模式 | 为什么多余 | 已应用的最小修复 |
| --- | --- | --- | --- | --- | --- |
| 1 | `C3` 同屏复读 / `S2` 实现说明进入界面 | `src/components/ImagesPage.tsx:249,263-272,296,340,351-368,378` | 镜像页同时出现 `page-sub`、搜索说明两行、Registry 嵌套说明卡（两枚 Badge + 两段文字）、本地包 toolbar 长段落、两个空态长解释；反复讲 “不是在线搜索 / IMAGE_STORE_PATH / auth.json / 仅导出” | 同一屏幕重复 4 次以上约束，主操作被说明文字挤出视线；术语像 PRD，而非当前任务 | 删除 `page-sub` 与搜索区说明；Registry 改为一行必要说明；本地包 toolbar / 空态各保留一句直接结果；保留 `IMAGE_STORE_PATH` / `auth.json` 的必要一次说明（见豁免） |
| 2 | `S5` / `C2` 嵌套卡片与假胶囊 | `src/components/ImagesPage.tsx:251-253,351-368` | page-actions 的“已知 Registry”胶囊与 Registry tab 里的圆角图标卡、两枚静态 Badge（“已知引用与标签缓存”“不是在线搜索”）叠在页面与表格之间 | 页面没有优先级；静态 Badge 是零熵假胶囊，重复 tab 名和唯一需要的约束 | 删除 page-actions 胶囊、整个嵌套说明卡与静态 Badge；信息收进一行 `panel-note` |
| 3 | `S6` 通用 sparkles 代替语义图标 | `src/components/ModelsPage.tsx:19,658,1107` | 点赞数用 `SparklesIcon`、热榜标题用 `SparklesIcon`、搜索头部有静态绿点 + “仅用于发现与预填下载” | sparkles 与“点赞”无关，易被读成 AI 功能；静态绿点无状态含义；标题重复 tab 名 | 点赞改为 `ThumbsUpIcon`；热榜标题去掉图标；删除搜索页重复的 `discovery-head` 静态点与说明 |
| 4 | `S1` 对中文使用 `uppercase` / 装饰性字母间距 | `src/components/ImageSearchPanel.tsx:946` | “已选镜像”加 `uppercase tracking-wide` | 对汉字没有大写效果，是模板复制残留 | 改为普通 `text-[11px] text-muted-foreground` |
| 5 | `S4` 无效 `backdrop-blur` | `src/components/CommandBar.tsx:82` | 顶栏在独立 flex 布局上方（内容在自身滚动容器内），仍套 `bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/90` | 没有内容会从 header 下方滚过，模糊是无效 GPU 开销，且半透明让文字略发灰 | 改为实底色 `bg-background`，保留 sticky/border |
| 6 | `S2` / `S7` / `C3` 防御式说明与实现细节 | `src/components/ModelDownloadForm.tsx:392`、`src/components/ImageSearchPanel.tsx:1120,1124,600,1186,886-892`、`src/components/ModelsPage.tsx:615,633-635,668` | 下载表单重复列出“不会覆盖已有非受管目录 / 不写入任务参数、数据库、日志或清单”；导出说明重复 “tar + sidecar”；镜像空态三行说明搜索来源、无需翻页、后续步骤；空态/加载文案反复推演网络、限流、“不会自动发起在线请求” | 防御性长句增加阅读负担；用户只需知道下一步和限制 | 下载提示压成一句（“只写入模型库根目录下的一级新目录，不覆盖已有目录；Token 不保存。”）；导出说明压成“可选架构；不选则导出全部。”并去掉重复 Badge；镜像空态压成“搜索镜像 / 输入镜像名或组织名，例如 nginx、pytorch。”；加载/空态/搜索引导只留直接文案；错误提示改为“离线包存储目录未配置，暂不能导出。” |
| 7 | `S2` 标题下功能清单式副标题 | `src/components/ModelsPage.tsx:565`、`src/components/ImagesPage.tsx:249` | 标题“模型 / 镜像”下方各有一行功能清单式 `page-sub` | 副标题只是把 tab 与功能再列一遍；tab 已经承担导航定向 | 删除两处 `page-sub` 及无引用样式 `.page-sub`；删除无引用静态点样式 `.discovery-meta .dot` |

## 同轮用户明确的界面一致性修正

- **顶栏主按钮统一**：`src/App.tsx` 始终只传 `onCreate` 打开新建任务弹窗，不再按页签切换“下载模型 / 导出离线包 / 新任务”；`CommandBar` 默认主按钮为“新任务”，所有页面打开同一个弹窗（单个任务 / 批量导入 / 模型下载）。`ModelsPage` 的卡片内下载按钮仍保留；`ImagesPage` 的导出仍在镜像搜索选中面板内。测试断言：见 `frontend/tests/artifacts.spec.cjs`。
- **组织图标默认统一**：`src/lib/orgIcons.ts` 把 `ZhipuAI`、`zai-org`、`Z.ai`、`GLM`、`ChatGLM`、`THUDM` 等统一映射到新 `public/orgs/zai.svg`（与本地 GLM 家族同一个 Z.ai glyph）；`Tencent-Hunyuan` / `TencentHunyuan` / `Hy` 等混元作者统一映射到 `public/orgs/hunyuan.svg`；移除旧的 `zhipu.svg` / `chatglm.svg`，同步 `SOURCES.md` 与 `scripts/verify-org-icons.mjs`。`node scripts/verify-org-icons.mjs` → 47 图标、245 别名、980 次别名回查通过。
- **顺手修掉的真实交互竞态**：`ModelDownloadForm` 打开后 30ms 的仓库输入框自动聚焦可能抢走用户已移到“访问令牌”等输入框的焦点，导致输入内容落进仓库 ID（回归测试偶发复现）。现在自动聚焦前检查 `document.activeElement`，若焦点已在 INPUT / TEXTAREA / SELECT / contentEditable 上则不再抢占；相关用例连续重复 3 次通过。

## Checked & Exempted（有意保留）

- `TaskLedger` 的实时进度、SSE 终端输出、`font-mono` 摘要 —— 真实遥测 / 终端内容，不属于装饰性等宽字体（`S1` / `S3` 豁免）。
- `ModelsPage` 的 `LoaderCircleIcon` 旋转、`ModelsPage` 目录在线/离线状态 —— 仅在真实请求进行或真实 API 状态返回时展示（`S3` 豁免）；空态里的 `目录在线` 来自 `/api/models/root`。
- `ModelRoot` 路径、`IMAGE_STORE_PATH`、`MANAGED_REGISTRIES`、`auth.json`、`REGISTRY_AUTH_FILE` 的一次性说明 —— 用户配置的存储与权限边界、故障排查所需；按 `S2` 豁免保留，但只各出现一次且不再放进宣传式卡片。
- 模型 / 镜像结果卡片里的来源 Badge、下载量、点赞数、更新时间、任务标签、平台架构、官方标记 —— 区分真实结果与选择状态（`C2` / `S6` 豁免）；`ThumbsUpIcon` 仅替换含义不匹配的 sparkles。
- 顶栏 `⌘K`、`j / k`、`Enter`、`Esc`、`⇧L` 快捷键徽标 —— 真实键盘操作提示（`C2` 豁免）。
- 蓝色主按钮、浅灰卡片、暗色 token、品牌图标浅色圆角底块 —— 现有 MirrorX 设计系统，不是未主题化模板紫（`S4` / `S8` 豁免）。
- `TaskFormDialog` 的 Token 仅本次使用声明与模型一级目录限制 —— 隐私/破坏性边界，已压缩为一句但未删除（`S2` / `C3` 豁免）。

## 验证

- `frontend: npm run typecheck` → 通过（exit 0）。
- `frontend: node scripts/verify-org-icons.mjs` → 47 个组织图标、245 个别名全部通过。
- `frontend: npx playwright test`（临时 3100 config，避免干扰 3000 容器）→ **61 passed / 9 skipped**；9 条为已随镜像搜索入口迁移退役的旧弹窗内搜索用例（与上一轮一致，无新增跳过）。
- `frontend: npm run build` → 通过（vite build）。
- 后端未改业务代码；`http://127.0.0.1:3000` 容器内已复核亮 / 暗主题、所有页签顶栏均为「新任务」、热榜中 `zai-org`、`ZhipuAI` 使用 `/orgs/zai.svg`、`Tencent-Hunyuan` 使用 `/orgs/hunyuan.svg`，页面无运行时错误。
