# MirrorX 统一制品平台 · 交互原型

这是配套 [`docs/ARTIFACT_HUB_DESIGN.md`](../ARTIFACT_HUB_DESIGN.md) 的高保真交互原型，仅用于评审产品形态与信息架构，**不连接后端、不执行真实同步 / 下载 / 校验**。

## 打开方式

直接双击 `index.html` 即可；或在仓库根目录启动静态服务：

```bash
python -m http.server 9010 --bind 127.0.0.1 --directory docs/prototype
# http://127.0.0.1:9010
```

原型使用原生 HTML / CSS / JavaScript，无构建步骤、无外部 CDN 依赖。

## 可体验的流程

- **摆渡任务**（`#/tasks`）：保留 MirrorX 镜像摆渡任务台账；统一展示镜像同步、仓库同步、离线镜像包、模型下载、模型完整性校验；点击行打开任务详情与日志。
- **镜像**（`#/images`）：
  - 本地镜像包：状态筛选、搜索、点击打开包详情；推送 / 导出 / 校验 / 删除按钮；导出会创建排队任务；
  - Registry 浏览：切换 Registry、搜索、同步 / 导出入口（创建一个排队任务）。
- **模型 → 模型库**（`#/models`）：
  - 搜索与家族 / 上游状态筛选；
  - 点击模型行打开详情抽屉：只读说明、隐藏清单、上游来源、上次校验结果、差异明细、文件列表；
  - 「校验完整性」模拟异步校验；未绑定模型可填写上游并模拟绑定 + 校验；`Kimi-K2-Instruct` 展示差异明细，`DeepSeek-V3.2` 展示上游 commit 漂移，`Llama-3.3-70B-Instruct` 展示待校验。
- **模型 → 在线发现**（`#/models/discover`）：
  - 双平台热榜（Hugging Face Trending / ModelScope 官方趋势）；
  - 顶部搜索框输入关键词进入双平台搜索结果，可切换平台、排序；
  - 「下载到模型库」预填下载对话框；提交后新增一个模型下载排队任务，切到「摆渡任务」可见；与 ModelDock 保持一致：只预填，不直接写盘。
- **搜索共存**：顶部搜索框会按当前页面 / 子页签切换搜索对象和作用域：
  - 摆渡任务：搜索任务 / 源目标镜像名（保留 MirrorX 原有任务检索）；
  - 镜像：搜索本地镜像包或当前 Registry 仓库 / 标签；
  - 模型库：搜索本地模型、家族、仓库；
  - 在线发现：搜索 Hugging Face / ModelScope 模型。
- **主题**：右上角切换深色 / 浅色（默认 MirrorX 暗夜台账）。

## 截图

`screenshots/` 下是原型渲染截图，包括：

- `01-tasks.png` 摆渡任务台账
- `02-task-drawer.png` 任务详情与终端日志
- `03-images-local.png` 本地镜像包
- `04-images-registry.png` Registry 浏览
- `05-models-library.png` 模型库
- `06-model-drawer.png` 模型详情 / 完整性抽屉
- `07-model-mismatch.png` 差异明细
- `08-model-bind.png` 未绑定上游的绑定表单
- `09-model-bound.png` 绑定并校验完成
- `10-discover-hot.png` 双平台热榜
- `11-discover-search.png` 双平台搜索
- `12-download-modal.png` 下载模型对话框
- `13-import-modal.png` 导入离线镜像包对话框
- `14-models-light.png` 浅色主题
- `15-mobile-models.png` 移动端模型库
- `16-mobile-discover.png` 移动端在线发现

截图由 Chrome 无头浏览器生成；交互测试同时验证了模型校验、绑定、下载预填、任务创建、镜像包 / Registry 操作与移动端无页面横向溢出，控制台无错误。

## 与设计文档对应的产品决策

- **镜像摆渡**就是 MirrorX 现有的 Registry → Registry 同步能力，原型中的摆渡任务台账延续这一核心；离线镜像包是新增扩展页面。
- **模型热榜与搜索**纳入第一版，与任务检索通过上下文搜索共存，不做混合全局搜索。
- **模型域命名**使用 MirrorX 原生 `.mirrorx.json` / `.mirrorx-integrity.json`；因为 ModelDock 尚未上线，原型不保留旧品牌 / 旧文件名兼容层。
- **默认全量镜像**：正式实现默认 `mirrorx:latest` 含模型能力，可选 `mirrorx:lite`。

## 资产来源

`assets/` 中的模型家族和 Provider 图标复制自 ModelDock 的本地静态资产，原始来源为 LobeHub Icons（MIT），见 `assets/LICENSE.lobehub.txt`。品牌名称与商标归各自所有者，仅用于识别模型 / 平台。其余界面图标为原型内联 SVG。

## 尚未在原型中实现的内容

- 数据集下载 / 管理（明确不在本期）；
- 真实后端 API、模拟数据替换、权限与审计；
- 镜像在线发现（公网镜像搜索）——设计文档中预留为镜像域后续子页签；
- 原型中的按钮会给出 toast 或新增模拟任务，不会调用任何真实服务。
