# MirrorX 统一制品摆渡平台设计（镜像 / 模型，数据集暂缓）

> 状态：第一版实现已 rebase 到最新 MirrorX **v4.3.7**（`31e4210`）并落地（本文件保留设计推导，并在各节标注最终口径）。上游镜像搜索引擎、Agent API、同步进度与看板娘等全部保留；文中的「导入 / 推送 / 后续候选」不是本期范围。
> 基线：MirrorX `06276f9`（容器镜像摆渡）；ModelDock `5924c48`（模型目录、下载、完整性校验与在线发现的内部原型，尚未上线）。
> 目标：把 MirrorX 从「容器镜像摆渡工具」演进为「镜像 + 模型统一摆渡与管理平台」，数据集下载留到后续迭代。
> 配套交互原型：`docs/prototype/index.html`（静态可点击原型，覆盖摆渡任务 / 镜像 / 模型库 / 在线发现；详见 `docs/prototype/README.md`）。

## 1. 结论先行

可行，而且两套系统的能力互补性很强。这里需要先校正术语：**镜像摆渡就是 MirrorX 现有的 Registry → Registry 镜像同步能力**（含单次、定时、仓库级同步、镜像搜索 / 任务检索、代理与重试），不是新概念；本期只在这项能力之上增加「离线镜像包」**导出**（明确不做导入与推送闭环）。

- MirrorX 已经有成熟的任务定义、Cron、FIFO 队列、取消 / 重试、SSE 日志、Webhook、包管理前端和单容器部署经验。
- ModelDock 是一个尚未上线的内部原型，已有模型目录扫描、Hugging Face / ModelScope 下载、隐藏上游清单、逐文件完整性校验、模型详情，以及热榜 / 双平台搜索。它没有线上兼容包袱，可以按 MirrorX 的产品命名与数据模型重新组织。

建议采用 **「一个产品壳、一个任务内核、多个制品域」** 的整合方式：

1. **以 MirrorX 为唯一产品壳**，ModelDock 不再作为独立产品发布；吸收它的领域能力、图标资产和经过验证的算法，但使用 MirrorX 统一的界面、命名和部署。
2. **先泛化 MirrorX 的任务内核**：任务增加 `kind` 与 `spec_json`，执行器变成按 kind 注册的 handler；保留现有镜像同步行为和 API 兼容。
3. **模型管理作为新的垂直域落地**：迁入模型目录、下载、完整性校验**以及热榜 / 双平台搜索**。模型域采用 MirrorX 原生命名（建议 `.mirrorx-integrity.json`、`.mirrorx.json`，schema 借鉴 ModelDock 的已验证设计），不保留对 ModelDock 旧目录的双写 / 双识别兼容层。
4. **镜像摆渡保持现有能力不动**，在其上新增：
   - 离线镜像包：拉取镜像到本地 OCI 仓并导出 OCI layout + tar + sidecar；**仅导出**，不提供导入、推送到 Registry、自动校验新入口；它是现有镜像摆渡的补充，不是摆渡的定义；
   - Registry 浏览：只读浏览 MirrorX 已知镜像引用所属 Registry / 仓库 / 标签，并可发起同步或导出任务（远端标签缓存刷新为可选增强）。
5. **搜索共存**：保留 MirrorX 现有「搜索镜像名」（在摆渡任务台账中搜索源 / 目标镜像）；模型库本地检索与 ModelDock 在线热榜 / 搜索并入「模型」域；后续镜像在线发现可直接作为「镜像」域的第三个子页签，不与摆渡任务检索混用。
6. **数据集下载本次不做**，但在任务 kind、导航和存储布局上预留位置，未来新增 `dataset` 域，不提前放空壳按钮。

实现顺序上先做 **统一任务内核 → 模型管理（含热榜 / 搜索）**，把 ModelDock 的经过验证代码转成新内核的第一个垂直切片；离线镜像包导出 / Registry 浏览与模型管理并行落地。最终交付见本文件末尾「11. 第一版实现口径」。

## 2. 现状基线

| 维度 | MirrorX 现状 | ModelDock 现状 | 对整合的含义 |
|---|---|---|---|
| 制品 | 容器镜像；skopeo 在任意 registry 间复制 | 模型目录与上游文件下载 | MirrorX 的「任务」需要从镜像专用变成通用操作 |
| 任务 | `sync_tasks`：定义 + 最近一次运行状态；`sync_logs` 保存历史日志；once / scheduled / repo，3 并发 | `downloads`：下载任务、进度、取消、重试；独立 worker 子进程 | 保留 MirrorX 队列，新增模型下载 / 校验 handler，不并行造第二套队列 |
| 调度 | APScheduler + Cron，固定 Asia/Shanghai | 无 Cron，只有手动下载 | 模型拉取 / 校验可直接复用 Cron；模型上游版本检查是后续自然扩展 |
| 存储 | Registry 对 Registry；没有本地镜像库存 | 单一模型根 `/mnt/model`，隐藏清单随目录保存 | 新增可选本地 OCI 仓；模型目录继续文件系统优先，采用 MirrorX 原生隐藏清单命名 |
| 安全 | registry 凭据在 `auth.json`；任务状态 SQLite | Token 仅在任务内存中，不落盘 / 不写日志 / 不写清单 | 模型 token 与 registry 凭据分开；定时模型任务需要 secret 引用而不是明文 |
| 前端 | React 19 + shadcn/ui，单页任务台账，无路由 | React 自定义纸感界面，多页面（模型库 / 在线发现 / 下载） | 不直接搬 ModelDock 视觉；搬业务组件，按 MirrorX 暗色台账风格重做导航与页面 |
| 部署 | Fedora/skopeo 基础镜像 + Python + nginx，单容器 | Python 3.11 + 官方 SDK，单容器 | 模型 SDK 的安装体积与 Python 兼容性要单独做技术验证，必要时把模型执行拆成可选 worker 镜像 |

关键结论：**不能只把 ModelDock 的前端页面加进 MirrorX 的现有单页应用**。MirrorX 的任务表和执行器目前默认任务是「镜像同步」，需要先做一层任务内核泛化，否则模型下载只能变成绕过队列的第二套执行逻辑，会破坏并发控制、取消、重启恢复和可观测性。

> 搜索口径补充：当前 MirrorX 顶部「搜索镜像名」实际检索的是**摆渡任务**的源 / 目标镜像（任务服务的 `search` 参数）。它属于「任务检索」，不是公网镜像发现。模型在线发现是另一类查询（外部上游、有缓存与限流），必须在界面上与本地检索区分，详见第 10 节。

## 3. 产品范围与边界

### 3.1 第一版范围

- **摆渡任务**：保留现有镜像摆渡（同步）能力；统一任务列表展示镜像同步、镜像离线包操作、模型下载、模型完整性校验。
- **镜像管理**：
  - 本地 OCI 镜像仓 / 离线镜像包：**仅导出**、查看详情、删除本地包（删除只允许清理 `IMAGE_STORE_PATH` 内的受管文件，不删除远端仓库标签）；
  - Registry 浏览：只读列出 MirrorX 已知镜像引用所属的 Registry / 仓库 / 标签（可刷新标签缓存），并可发起同步或导出任务；
  - 初期 Registry 侧只读，不提供「删除远端标签」这类破坏性操作。
- **模型管理**：
  - 模型目录扫描、搜索、筛选、详情；
  - **在线发现**：Hugging Face Trending、ModelScope 趋势热榜、双平台搜索与排序、一键带入下载表单（由 ModelDock 原型迁入）；
- Hugging Face / ModelScope 下载（版本、目录名、包含 / 排除规则、可选 Token、端点回退）；
  - 下载完成后自动写入隐藏上游清单；
  - 已有模型手动绑定上游、异步完整性校验、差异明细；
- 任务中心和模型详情打通（查看校验 / 下载任务日志与进度）。
- **数据集下载**：不在本次范围。

### 3.2 后续候选

- 镜像在线发现 / 公网镜像搜索（后续作为「镜像」域第三个子页签，与现有任务检索并存；当前 MirrorX 只有摆渡任务检索和 Registry 浏览）；
- 定时模型拉取 / 上游 commit 监控；
- 数据集管理 / 下载（HF datasets、ModelScope datasets）；
- Registry 标签删除 / retag / 配额与清理策略；
- 用户认证、RBAC、审计日志；
- 多副本 / 外部队列。

### 3.3 非目标

- 不把 SQLite 改成分布式数据库；
- 不修改模型文件来「升级」模型；
- 不自动删除 NFS 模型库中的任何现有模型；
- 不把 Registry 的 `auth.json` 当成模型 Token 的存储；
- 不为了统一而重写 MirrorX 的 skopeo 同步可靠性逻辑。
- 不提供离线镜像包导入、上传、推送到 Registry 的闭环；不自动从 U 盘 / 目录导入。

## 4. 总体架构

```mermaid
flowchart LR
    B[Browser<br/>摆渡任务 / 镜像 / 模型] --> N[nginx]
    N -->|/api| API[FastAPI]
    N -->|静态资源| SPA[React SPA]

    API --> TASKS[任务服务]
    API --> MODELS[模型域服务]
    API --> IMAGES[镜像域服务]
    API --> OBS[健康检查 / SSE / Webhook]

    TASKS --> Q[统一队列 / 调度器]
    Q --> EXEC[执行内核<br/>状态 / 日志 / 取消 / 超时 / 通知]
    EXEC --> H1[镜像同步 handler]
    EXEC --> H2[镜像仓库同步 handler]
    EXEC --> H3[镜像摆渡包 handler]
    EXEC --> H4[模型下载 handler]
    EXEC --> H5[模型校验 handler]

    H1 --> SK[skopeo]
    H2 --> SK
    H3 --> SK
    H4 --> MW[模型 worker 子进程]
    H4 --> HF[(Hugging Face / ModelScope)]
    H5 --> MW
    H5 --> HF
    H4 --> HR[(/mnt/model)]
    H5 --> HR
    H3 --> IS[(IMAGE_STORE_PATH)]
    H1 --> R[(Registry)]
    H2 --> R
    H3 --> R

    TASKS --> DB[(SQLite WAL)]
    MODELS --> DB
    IMAGES --> DB
    MODELS --> HR
    IMAGES --> IS
```

### 4.1 分层原则

1. **文件系统 / 对象存储是制品内容的真实来源**，SQLite 里的模型、镜像索引都是可重建缓存。
2. **执行内核只有一个**：状态流转、日志、取消、重启恢复、超时和失败 Webhook 继续集中在 `execution.py` 及其替代模块；业务 handler 只负责「怎么执行」。
3. **重 I/O 永不阻塞事件循环**：skopeo 继续子进程；模型 SDK 调用、目录扫描、哈希计算继续在子进程 / 线程中完成，保住 MirrorX 的事件循环看门狗和 liveness 语义。
4. **模型目录使用 MirrorX 原生契约**：以 `.mirrorx.json`（受管归属）与 `.mirrorx-integrity.json`（上游清单）为默认命名，schema 借鉴 ModelDock 已验证的结构，但不再保留 ModelDock 旧文件名兼容层。
5. **前端统一视觉与导航**：继续使用 MirrorX 的 React 19 + shadcn/ui + 暗色台账风格，不嵌入 ModelDock 页面。

## 5. 统一任务内核

### 5.1 现在的问题

MirrorX 当前的任务表 `sync_tasks` 同时承担「任务定义」（源、目标、cron）和「最近一次运行状态」（`last_status`、`last_run_time`），`sync_logs` 保存每次执行日志。队列 runner 默认所有非 repo 任务都交给 `execute_sync`，执行器默认操作 skopeo。

若模型下载直接在 API 里开线程，会立刻出现两套并发控制、两套取消注册、两套日志格式。因此先把「队列 + 执行」泛化，是后续所有域的前置条件。

### 5.2 推荐的短期数据模型

**不重写现有表**，在 `sync_tasks` 上扩展；保留现有 API 和 `SyncTask` 类名，旧任务行默认属于镜像同步：

| 新字段 | 类型 | 说明 |
|---|---|---|
| `kind` | VARCHAR(32)，默认 `image_sync`，索引 | 操作种类，见下表 |
| `spec_json` | TEXT，可空 | 新种类任务的业务参数（Pydantic 校验，绝不放 Token 明文） |
| `phase` | VARCHAR(32)，可空 | 当前阶段，如 `metadata` / `download` / `hash` / `verify` / `push` |
| `progress_current` | INTEGER，默认 0 | 当前进度值 |
| `progress_total` | INTEGER，默认 0 | 总量；0 表示未知 |
| `progress_unit` | VARCHAR(16)，可空 | `bytes` / `files` / `percent` |
| `speed_bps` | FLOAT，可空 | 下载 / 传输速度 |
| `eta_seconds` | INTEGER，可空 | 预计剩余秒数 |
| `result_json` | TEXT，可空 | 最近一次执行的摘要结果（不含大数组 / 密钥） |

`task_type` 继续保留，用作触发形态（once / scheduled / repo），`kind` 表示业务操作；例如定时模型下载是 `task_type='scheduled', kind='model_pull'`。未来如执行历史规模上升，再把「定义」与「运行实例」拆成 `jobs` / `job_runs` 两张表；第一版不为此承担大迁移风险。

第一批 `kind`：

| kind | 触发 | 作用 |
|---|---|---|
| `image_sync` | once / scheduled | 现有 registry → registry 镜像同步 |
| `image_repo_sync` | once / scheduled | 现有仓库发现 / 子任务生产者（保留 parent_id 机制） |
| `image_bundle_export` | once | 从 registry 拉取到本地 OCI 仓并导出离线包 |
| `image_bundle_import` | once | 导入离线包并做 OCI digest 校验 |
| `image_bundle_push` | once | 从本地镜像仓推送镜像到目标 registry |
| `model_pull` | once / scheduled | 从 HF / ModelScope 下载模型并写入隐藏清单 |
| `model_verify` | once / scheduled | 与上游逐文件比对完整性，更新 `last_check` |
| `dataset_pull` | 后续 | 数据集下载，暂不实现 |

### 5.3 Handler 注册与执行内核

在 `backend/app/features/operations/`（名称可调整）建立 handler 注册表：

```python
class OperationHandler(Protocol):
    kind: str
    async def execute(self, task, ctx: ExecutionContext) -> dict: ...

HANDLERS: dict[str, OperationHandler] = {
    "image_sync": ImageSyncHandler(),
    "image_repo_sync": ImageRepoHandler(),
    "image_bundle_export": BundleExportHandler(),
    "image_bundle_import": BundleImportHandler(),
    "image_bundle_push": BundlePushHandler(),
    "model_pull": ModelPullHandler(),
    "model_verify": ModelVerifyHandler(),
}
```

统一执行路径保持 MirrorX 现有语义：

```
创建任务 / 调度触发 → last_status='queued'
→ queue_runner 按 kind 配额挑选 → 先写 running 再 dispatch
→ execution.run_task：日志、active registry、取消、超时、进度
→ handler.execute
→ success / failed / cancelled；失败 Webhook；unregister
```

实现要点：

- 现有 `execute_sync` 的日志 / Webhook / 取消 / active registry 逻辑迁入通用执行内核，`image_sync` 成为薄 handler；不复制第二份。
- repo-sync 仍是生产者 handler，展开出的子任务保留 `parent_id` 与防堆积门控；子任务 kind 为 `image_sync`。
- 取消仍通过 `execution._active_executions` 和进程组终止；模型 worker 也必须暴露可杀死的子进程组。
- 重启：`running` 标记失败并保留日志；`queued` 继续由队列 runner 接盘。模型目录保留已下载内容与 `.mirrorx.json`，重试按受管目录规则继续。
- handler 返回的摘要写入 `result_json`；详细日志继续进入 `sync_logs.output`；SSE 仍按 task 维度推日志。

### 5.4 并发与公平性

当前 `MAX_CONCURRENT_SYNCS = 3` 是硬编码。新增域后建议改为「全局 + 每 kind 配额」：

| 组 | 默认并发 | 配置 |
|---|---|---|
| 镜像同步 / 仓库子任务 | 3（保持现状） | `IMAGE_SYNC_CONCURRENCY=3` |
| 模型下载 | 2（默认） | `MODEL_DOWNLOAD_CONCURRENCY=2` |
| 模型完整性校验 | 1（I/O 密集） | `MODEL_VERIFY_CONCURRENCY=1` |
| 离线镜像包操作 | 1（本地磁盘 + 网络） | `IMAGE_BUNDLE_CONCURRENCY=1` |

- queue runner 按 `created_at` FIFO 扫描 queued，但配额已满的 kind 跳过，继续查看后续任务，避免模型下载队头阻塞镜像同步。
- 可选总上限 `MAX_CONCURRENT_OPERATIONS`，防止并发全部打开时压垮磁盘 / 内存；默认可以先等于各配额上限之和。
- 现有 `execution._sync_semaphore` 的硬编码需要在迁移时合并到统一配额，避免「队列已按配额放行，handler 里又被第二个信号量等待」造成槽位空占。
- 进度统一写 task 字段，前端在任务列表 / 详情中轮询或通过 SSE 更新；日志仍保持现有 `/api/tasks/{id}/logs` 契约。

## 6. 镜像摆渡与镜像管理

### 6.1 镜像摆渡（保留现有核心能力）

**镜像摆渡就是现有 MirrorX 的 Registry → Registry 同步能力**：`sync_tasks` 的单次 / 定时同步、仓库级批量同步、Cron、代理 / TLS / 重试 / 预检全部保留。模型域接入不改变其语义，也不把它改名为「在线摆渡」。

### 6.2 离线镜像包（新增扩展，不是摆渡的定义）

在现有镜像摆渡之外，新增可选的离线镜像包能力：适合源 MirrorX 与目标 MirrorX 互不可达时，用介质带过去。增加本地 OCI 镜像仓 `IMAGE_STORE_PATH`（默认 `data/image-store`，显式留空则关闭该能力）。**最终口径：仅导出；不提供导入、上传、推送到 Registry 的流程。**

流程：

```mermaid
flowchart LR
    A[源 Registry] -->|image_bundle_export| B[源 MirrorX 本地 OCI 仓]
    B -->|打包 tar + sidecar| M[U 盘 / NAS / 单向文件通道]
    B -->|本地详情查看 / 再次导出 / 删除本地包| B
```

本地目录建议：

```text
IMAGE_STORE_PATH/
  images/
    <bundle_name>/
      oci/
        oci-layout
        index.json
        blobs/sha256/...
  exports/
    <bundle_name>.tar
    <bundle_name>.json     # sidecar
```

- **规范存储用 OCI layout 目录**：执行器调用 `skopeo copy --all docker://<source> oci:<oci_dir>`，保留多架构 manifest 与原始 digest；随后 `skopeo inspect --raw` 计算 manifest digest，并将 `oci/` 内容打包为 `exports/<bundle_name>.tar`。
- **sidecar** 是平台侧边车 `exports/<bundle_name>.json`（schema `mirrorx-image-bundle/v1`）：`bundle_name`、`source_ref`、`manifest_digest`、`platforms`、`size_bytes`、`blobs`、`tar_sha256`、`created_at`、`product`。真实内容完整性以 OCI layout 内的 blobs / manifest digest 为准，sidecar 不替代校验。
- **仅导出任务** `image_bundle_export`：registry → OCI layout → tar → sidecar；结果（manifest digest、平台、大小、tar SHA256、导出路径）回写 `image_bundles` 表并进入任务日志。没有导入、推送任务，也没有从 tar 反向写入本地仓的入口。
- 删除本地包需要显式确认，且只删除 `IMAGE_STORE_PATH` 内的受管目录；不删除 Registry 标签。导出失败会标记包状态为 `failed` 并记录错误；其中 OCI 目录清理只发生在同一受管包目录内。
- 可以复用 MirrorX 的 `auth.json` 做 registry 认证；离线包本身不携带凭据。

### 6.3 Registry 浏览（镜像库存读侧）

第一版直接基于 MirrorX 已知镜像引用（摆渡任务的源 / 目标镜像、离线导出记录）构建只读视图，复用 `backend/app/features/sync/discovery.py` 的 `list_tags` 做可选标签缓存刷新；持久化缓存为 `registry_images` 表。

- 提供 Registry 列表、镜像仓库 / 标签列表与搜索；`POST /api/registries/refresh` 通过 `skopeo list-tags` 刷新已知仓库的标签缓存（失败按仓库汇总错误，不影响已有引用列表）。
- 页面可从 Registry 镜像行创建原有「单次镜像摆渡任务」（`POST /api/tasks`）或填写镜像引用发起离线导出。
- **尚未实现**：`MANAGED_REGISTRIES` 驱动的远端全量扫描、digest / platforms / size 的远端实时读取（目前缓存中这些字段可为空）；远端标签删除 / retag 放到后续，当前完全没有该接口。

### 6.4 镜像管理页面

- `/images` 页内两个标签页：
- **本地镜像包**：包列表 / 详情抽屉（OCI 路径、tar、sidecar、manifest digest、tar_sha256、平台、体积、关联任务）/ 再次导出 / 删除本地包；**没有导入、上传、推送、校验新入口**。
- **Registry 浏览**：Registry 选择、仓库 / 标签列表、同步（创建现有 `image_sync` 单次任务）/ 导出入口。
- 与任务中心联动：导出创建 `kind=image_bundle_export` 任务；Registry 同步创建 `kind=image_sync` 任务；任务台账可查看执行日志与状态。
- 空状态：`IMAGE_STORE_PATH` 留空时提示未启用离线导出，不隐藏已有镜像同步能力。

## 7. 模型管理

### 7.1 与 ModelDock 的关系

ModelDock 尚未上线，没有历史数据或外部接口包袱。推荐把它作为「模型能力来源」，把经过验证的实现按 MirrorX 的分层与命名迁入，而不是同时运行两个独立服务。迁入后的模块建议：

```text
backend/app/features/models/
  catalog.py          # NFS 目录扫描 → DB 索引 / 详情
  repository.py       # 模型索引、校验历史、绑定摘要的数据访问
  service.py          # 业务编排
  controller.py       # /api/models 路由
  worker.py           # 模型下载子进程（HF / ModelScope SDK）
  integrity.py        # 上游清单、哈希、差异报告（MirrorX 原生 mirrorx-integrity/v1，借鉴 ModelDock 结构）
  discovery.py        # 热榜 / 双平台搜索（第一版范围）
```

已有 ModelDock 的 `integrity.py`、`worker.py`、`catalog.py` 是重要实现资产，但需按 MirrorX 的队列 / 执行内核适配：

- 下载和校验不再由 API 直接阻塞执行，而是 `model_pull` / `model_verify` 任务；
- 模型 SDK 调用、扫描与哈希继续在子进程或线程中执行，事件循环只做编排和数据库短暂写入；
- 日志通过统一 `sync_logs` 进入 SSE，进度写入统一 task 进度字段；
- 模型领域表在 SQLite 中保存可重建索引；模型文件、隐藏清单是内容真实来源。

### 7.2 文件系统契约（MirrorX 原生，无 ModelDock 旧兼容层）

采用经过 ModelDock 原型验证的文件系统约束，但文件命名和 schema 统一为 MirrorX 产品语义：

- 模型库只有一个根 `MODEL_ROOT`（默认建议 `/mnt/model`，可配置；未配置时模型域禁用）；
- 只扫描根目录下的一级目录，目录名即模型目录名；
- 下载只允许写入根目录下直接一级的新目录；拒绝覆盖已有非受管目录、已完成目录、符号链接、路径穿越、系统保留名；
- 隐藏标记 `.mirrorx.json` 表示 MirrorX 受管下载目录；
- 隐藏清单 `.mirrorx-integrity.json` 记录上游 provider、repo、revision、commit、endpoint、文件过滤规则、逐文件哈希和 `last_check`；
- 隐藏文件与 SDK 缓存目录（`.cache`、`.msc`、`.mv`、`._____temp`）不计入模型体积 / 文件数，也不出现在模型文件列表；
- `MODEL_ROOT` 只读时仍可浏览模型；下载 / 绑定 / 校验需要写入隐藏清单时会明确报错（409 / 只读状态），不会假装成功。

**清单 schema**：采用 MirrorX 自己的版本标识（建议 `schema: "mirrorx-integrity/v1"`，`version: 1`），字段借鉴 ModelDock 已验证的 `provider / repo_id / revision / commit / endpoint / allow_patterns / ignore_patterns / files[] / last_check`。因为 ModelDock 未上线，不为 `.modeldock*` 文件提供兼容读取或双写；若内部还有原型目录，可在实现阶段做一次性迁移脚本或直接重新登记。

### 7.3 模型下载

- 使用现有任务系统创建 `model_pull` 任务；表单字段：
  - Provider：Hugging Face / ModelScope；
  - 仓库 ID（owner/repo）、版本 / 分支（默认 HF `main`、ModelScope `master`）；
  - 写入目录名（默认仓库名，可修改）、包含 / 排除文件规则；
  - 可选 Token（仅当次任务使用；不落库、不写日志、不写清单）；
  - 端点 / 镜像回退使用环境配置，采用已验证的「带 Token 不自动回退公共镜像」规则。
- 模型 worker 子进程调用官方 SDK；输出 JSON 事件，主进程转成统一日志 + 进度字段；
- 下载成功后：
  1. 写入 / 保留 `.mirrorx.json` 归属标记；
  2. 从上游拉取当前清单并写入 `.mirrorx-integrity.json`（尽力而为，失败不把成功下载改成失败）；
  3. 刷新模型索引；可选择自动排一个 `model_verify` 任务（建议默认只写清单、不自动做全哈希，避免每个下载都翻倍耗时）。
- 失败 / 取消保留可续传内容；重试复用受管目录规则，不覆盖无关目录。

### 7.4 模型上游绑定与完整性校验

- **绑定**（已有模型）：`POST /api/models/{id}/integrity/bind`，用上游元数据抓取 + 写隐藏清单；这是相对轻量的元数据操作，可以在请求线程池内同步完成（有 `MODEL_INTEGRITY_TIMEOUT` 上限）。不写 Token 到磁盘。
- **校验**：`POST /api/models/{id}/integrity/verify` **改为创建 `model_verify` 任务**，返回 202 和 task；不把大模型哈希计算挂在 HTTP 请求上。
  - task 进度：当前阶段、已哈希文件数 / 字节数、速度、ETA；
  - 结果摘要写入 `.mirrorx-integrity.json` 的 `last_check` 和 `model_assets` / `model_integrity_checks`；
  - 详细差异（missing / extra / modified / size_mismatch / unreadable、大小、哈希）进任务结果与日志，前端详情按需展示；
  - 结果语义：一致性结果 `consistent`；commit 变了但文件一致 `upstream_changed`；其他差异 `mismatch`。
- 校验任务单独限 1 并发；哈希按块读取并定期检查取消标记；worker 异常不阻塞其他任务。
- 后续可选：支持 Cron 定时校验、上游 commit 定时监控（发现新提交后创建新版本下载任务，而不是原地覆盖）。

### 7.5 模型索引与详情

ModelDock 原型用内存扫描结果；MirrorX 建议在 SQLite 中保存一份可重建索引，避免每次 API 都遍历 NFS：

- 启动 / 手动刷新 / 定时轻量刷新时后台扫描；按目录 mtime / size 增量判断；
- 扫描只写 DB 及摘要，不在事件循环里递归大文件；扫描线程持锁生成一致性快照，再一次性替换；
- 详情中的文件列表、配置摘要可以按需从目录 / 扫描缓存读取；大文件哈希不随列表读取；
- DB 索引损坏或 NFS 权限变化可执行完整重建；隐藏清单是绑定的真实来源，DB 只镜像摘要。

### 7.6 模型在线发现（纳入第一版）

ModelDock 原型已有 HF Trending、ModelScope 趋势榜和双平台搜索，本期一并迁入：

- 入口：`模型 → 在线发现`（`/models?tab=discover`，或独立路由 `/models/discover`）；与「模型库」共用模型域，不单独占顶层主导航。
- 热榜：Hugging Face 近 7 天 Trending Top 10、ModelScope 官方趋势 Top 10；沿用平台顺序，卡片提供「下载到模型库」。
- 搜索：双平台统一搜索，可切换 `全部 / Hugging Face / ModelScope`，按下载量 / 点赞 / 最近更新排序；部分平台失败不影响另一平台结果；保留来源、缓存 / 陈旧状态与重试提示。
- 下载：从热榜 / 搜索结果点击「下载到模型库」时，只预填模型下载对话框（provider、repo_id、revision、目录名），不直接写盘；提交后进入统一任务队列。
- 实现：后端保留 ModelDock 的缓存 / 超时 / 端点回退设计，迁入 `app/features/models/discovery.py` 与 `/api/models/discovery/*` 或 `/api/discovery/*`（命名在实现前冻结）；使用独立缓存与超时配置，不阻塞模型库扫描或事件循环。
- 验收时把「本地模型库 / 文件系统 / 下载 / 校验」与「公网发现数据」分开验证：发现接口失败不影响本地模型列表，下载始终走统一队列。

## 8. 数据模型补充

现有表保留：`sync_tasks`（扩展字段）、`sync_logs`。新增：

```mermaid
erDiagram
    SYNC_TASKS ||--o{ SYNC_LOGS : has
    MODEL_ASSETS ||--o{ MODEL_INTEGRITY_CHECKS : has
    MODEL_ASSETS ||--o{ SYNC_TASKS : "spec references"
    IMAGE_BUNDLES ||--o{ SYNC_TASKS : "spec references"
    REGISTRY_IMAGES }o--|| REGISTRIES : belongs_to

    SYNC_TASKS {
      int id PK
      string kind
      string task_type
      text spec_json
      string last_status
      string phase
      int progress_current
      int progress_total
      text result_json
    }
    MODEL_ASSETS {
      int id PK
      string root_id
      string dir_name
      string path
      string kind
      int size_bytes
      int file_count
      string manifest_provider
      string manifest_repo_id
      string manifest_revision
      string manifest_commit
      string last_integrity_status
      datetime last_checked_at
    }
    MODEL_INTEGRITY_CHECKS {
      int id PK
      int model_id FK
      int task_id
      string status
      text counts_json
      string upstream_commit
      datetime checked_at
    }
    IMAGE_BUNDLES {
      int id PK
      string bundle_id
      string source_ref
      string manifest_digest
      text platforms_json
      bigint size_bytes
      string state
      string oci_path
      string export_path
      datetime created_at
    }
    REGISTRIES {
      int id PK
      string name
      string endpoint
      string namespace_prefix
      string credential_ref
    }
    REGISTRY_IMAGES {
      int id PK
      int registry_id FK
      string repository
      string tag
      string digest
      text platforms_json
      bigint size_bytes
      datetime last_seen_at
    }
```

字段说明：

- `model_assets`：`UNIQUE(root_id, dir_name)`；索引仅保存可重建摘要，不存大文件哈希；文件详情 / 清单内容仍来自目录。
- `model_integrity_checks`：可选历史摘要；最新结果同时镜像到 `model_assets` 和隐藏清单 `last_check`。
- `image_bundles`：本地摆渡包 / OCI layout 的库存；`bundle_id` 可用 UUID 或内容摘要派生，`state`：`staging` / `staged` / `exported` / `importing` / `ready` / `failed` / `deleting`。
- `registries` / `registry_images`：Registry 浏览的可重建缓存；凭证只存引用，不存明文。
- 数据集未来复用模型的文件系统适配方式，新增 `dataset_assets` 或统一 `artifact_assets`；本迭代不建表、不做空壳 API。

`spec_json` 示例（Token 永远不进入 spec）：

```json
{
  "provider": "huggingface",
  "repo_id": "Qwen/Qwen3-8B",
  "revision": "main",
  "dir_name": "Qwen3-8B",
  "allow_patterns": [],
  "ignore_patterns": ["*.h5"],
  "credential_ref": null
}
```

`credential_ref` 仅引用环境变量或受控密钥文件中的凭据名称，任务执行时临时解析；不保存 Token 原文，也不通过任务 API 回显。定时模型任务如需访问受限上游，必须使用这类引用。

## 9. API 草案

现有 `/api/tasks`、`/api/tasks/{id}/...`、`/api/stats`、`/api/health`、`/api/ready`、SSE 日志和 agent API 保持兼容；任务响应增加 `kind`、`phase`、`progress`、`result_summary`（不返回 Token / 原始凭据）。

### 9.1 统一任务

- `GET /api/tasks?kind=model_pull&last_status=queued...`：可按 kind 过滤；默认行为与排序保持兼容。
- `POST /api/tasks` 或领域专用接口创建任务；领域专用接口如下。
- `POST /api/tasks/{id}/cancel` / 重试 / 删除：沿用现有语义，所有 kind 共用。
- `GET /api/tasks/{id}/logs`、SSE：沿用。

### 9.2 模型

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/models` | 分页模型索引：q、kind、format、family、status、sort（modified/size/files/name）、order、page、page_size；返回 items、total、facets、stats 与 root 可用性 |
| GET | `/api/models/{id}` | 模型详情：路径、体积、文件摘要、配置元数据、上游绑定摘要 |
| POST | `/api/models/refresh` | 重新扫描模型库根目录并同步索引；返回可用性、路径、模型数与磁盘信息 |
| POST | `/api/models/download` | 创建 `model_pull` 任务：provider、repo_id、revision、dir_name、allow/ignore patterns、可选 token；返回 task |
| GET | `/api/models/{id}/integrity` | 返回绑定信息、上次校验摘要、当前校验任务状态 |
| POST | `/api/models/{id}/integrity/bind` | 从上游获取元数据并写隐藏清单（需要写权限）；请求可带 provider、repo_id、revision、可选 token、过滤规则 |
| POST | `/api/models/{id}/integrity/verify` | 创建 `model_verify` 任务，返回 202 + task_id；可选 token；未绑定返回 409 |
| GET | `/api/models/discovery/leaderboard` | 双平台热榜：`provider=huggingface|modelscope`、`limit=10`、`refresh`；沿用上游平台顺序 |
| GET | `/api/models/discovery/search` | 双平台模型搜索：`q`、`provider=all|huggingface|modelscope`、`sort=downloads|likes|updated`、`limit`、`refresh`；返回来源 / 缓存 / 部分失败信息 |

模型库根目录可用性与路径在 `GET /api/models` 的 `root` 字段返回（`available`、`path`、`read_only`）；没有单独的 `/api/models/capabilities` 或 `/api/overview` 接口。

### 9.3 离线镜像包 / Registry 浏览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/images/bundles` | 本地离线镜像包列表，支持 `q`；返回 `store_enabled`、`store_path` |
| GET | `/api/images/bundles/{bundle_id}` | 包详情：digest、platforms、大小、路径、状态、关联任务 |
| POST | `/api/images/bundles/export` | 创建 `image_bundle_export` 任务：source_ref、可选 bundle_name、目标 TLS |
| DELETE | `/api/images/bundles/{bundle_id}` | 只删受管本地包，需要二次确认；不删远端 Registry |
| GET | `/api/registries` | 已知镜像引用所属 Registry 列表与引用计数 |
| GET | `/api/registries/{registry}/images` | Registry 浏览：仓库 / 标签 / 缓存 digest / platforms / 更新时间，支持 `q` |
| POST | `/api/registries/refresh` | 通过 `skopeo list-tags` 刷新已知仓库标签缓存（可选 `registry` 参数） |
| POST | `/api/tasks` | Registry 浏览页发起同步时直接复用现有任务创建 API（`kind=image_sync`） |

本期**不存在**导入、推送、上传或离线包校验 API；`POST /api/images/bundles/export` 是唯一写入离线包的入口（由任务队列触发）。`bundle_name` 只允许安全字符，执行器只操作 `IMAGE_STORE_PATH` 下同名受管目录；删除接口拒绝仍在导出的包并校验路径归一化。

镜像在线发现（公网镜像搜索）不在本次范围；将来如增加，预留 `/api/images/discovery/*` 命名空间，并与任务检索 `/api/tasks?search=` 保持分离。

## 10. 前端信息架构

### 10.1 全局导航

```text
[MirrorX]   摆渡任务   镜像   模型            搜索当前视图…  主题切换   + 新任务 / 下载模型 / 导出离线包
```

- **摆渡任务**（默认 `/tasks`）：现有任务台账、统计、键盘 j/k、检查器、SSE 日志；增加 kind 徽标和「类型」筛选（镜像同步 / 仓库同步 / 镜像包 / 模型下载 / 模型校验）；模型任务的检查器显示进度、来源、目标目录和上游 commit。
- **镜像**（`/images`）：本地镜像包（镜像仓）+ Registry 浏览；表格 / 列表延续当前台账的紧凑等高行风格。
- **模型**（`/models`）：子页签「模型库 / 在线发现」；模型库是本地目录台账 + 筛选 + 下载 + 详情 / 完整性抽屉；在线发现是热榜 + 双平台搜索。
- 顶部搜索框按页面 / 子页签切换 placeholder 与搜索对象；主导航与子页签状态写入 URL hash（`#/tasks`、`#/images`、`#/images/registry`、`#/models`、`#/models/discover`），刷新 / 分享链接可回到对应页面（未引入 `react-router-dom`）。
- 小屏：顶部导航折叠为图标或下拉；模型详情仍用侧边抽屉；镜像表格可横向滚动或切换卡片。

**搜索共存规则**：MirrorX 现有「搜索镜像名」是对摆渡任务（源 / 目标镜像）的检索，必须保留；本地资产检索与公网发现搜索是不同语义，不塞进同一个混合结果列表。

| 所在位置 | 默认搜索对象 | 后端来源 |
|---|---|---|
| 摆渡任务（`/tasks`） | 源 / 目标镜像名（任务台账） | `GET /api/tasks?search=`，placeholder 兼容保留「搜索镜像名…」 |
| 镜像 → 本地镜像包 | 本地包名、source ref、digest | 本地镜像仓索引 |
| 镜像 → Registry 浏览 | 仓库 / 标签 | Registry 浏览缓存 |
| 模型 → 模型库 | 模型名、仓库 ID、家族 | 本地模型索引 |
| 模型 → 在线发现 | Hugging Face / ModelScope 在线模型 | `/api/models/discovery/search`（带防抖、缓存、来源 / 失败提示） |

`⌘K` 聚焦当前视图搜索框；第一版不做「一次搜索同时命中任务、镜像、模型、公网」的全局混合搜索。后续若增加镜像在线发现，作为「镜像」域第三个子页签，使用 `/api/images/discovery/search`，不改动现有任务搜索接口。

### 10.2 模型页面

```text
模型   [ 模型库 ]  [ 在线发现 ]
┌ 统计：模型 226 · 占用 11.3 TB · 已绑定 2 · 一致 2 · 目录在线 ───────── 刷新  [下载模型] ┐
│ 搜索…  类型  家族  格式  规模  排序                                                   │
├ 模型台账 / 卡片（家族图标、名称、类型、标签、体积、文件数、上游状态、更新时间）        │
│   点击 → 右侧详情抽屉                                                                   │
└───────────────────────────────────────────────────────────────────────────┘
```

详情抽屉建议分段：

- **概览**：家族图标、格式 / 能力标签、路径、体积、文件数、最近更新、配置元数据；
- **文件**：文件清单（可展开全部；隐藏文件 / SDK 缓存不展示）；
- **上游校验**：绑定表单 / 当前绑定信息 / 状态（未绑定、待校验、一致、上游已更新、存在差异、校验中）/ 上次与本次结果 / 差异明细 / 「校验完整性」（创建任务并展示任务链接）/「重新绑定」；
- 校验进行中不阻塞抽屉关闭，任务中心可持续查看；校验完成后模型状态与任务结果同步刷新。

下载对话框：Provider 分段选择（Hugging Face / ModelScope，沿用本地品牌图标）、仓库 ID、版本 / 分支、目录名（随仓库自动填）、高级选项（包含 / 排除规则、可选 Token）；提交后关闭并切到任务中心或显示 toast + 任务入口。Token 输入框保持密码态，不写 localStorage。

视觉上继续使用 MirrorX 的 Tailwind v4 / shadcn/ui / 暗色台账；不直接复制 ModelDock 的纸感样式。模型家族图标、Provider 图标可以复用 ModelDock 的本地 SVG 资产（`frontend/public/families`、`brands` 及来源说明）。

### 10.3 模型在线发现

```text
模型   [ 模型库 ]  [ 在线发现 ]
┌ 平台选择：Hugging Face 趋势 · ModelScope 趋势                         刷新 ┐
│ Hugging Face Trending Top 10        │ ModelScope 官方趋势 Top 10          │
│  01  Qwen/Qwen3-8B  ↓ 1.2M  [下载]  │  01  DeepSeek-AI/DeepSeek-V3 ...     │
│  02 ...                             │  02 ...                              │
├ 或者：搜索框输入关键词 → 双平台搜索结果（Provider 过滤 + 排序）           │
└──────────────────────────────────────────────────────────────────────────┘
```

- 顶部搜索框在此子页签切换为在线搜索（placeholder「搜索模型 / 仓库 ID…」）；默认空查询展示双平台热榜，输入关键词后展示统一搜索结果。
- 搜索控制：`全部 / Hugging Face / ModelScope` 平台分段、`下载量 / 点赞 / 最近更新` 排序、来源 / 缓存 / 陈旧状态提示、部分平台失败提示与重试。
- 热榜 / 搜索结果卡片复用 Provider 品牌图标和模型家族图标；点击「下载到模型库」只预填下载对话框，提交后走统一 `model_pull` 队列；已完成 / 下载中的模型可显示状态角标。
- 搜索请求防抖，旧请求结果不覆盖新查询；刷新失败时保留陈旧缓存并明确标记，不让网络错误清空列表。

### 10.4 镜像页面

- **本地镜像包（镜像仓）**：名称 / source ref、manifest digest、platforms、大小、状态、来源、创建时间；操作：推送到 Registry、导出、校验、删除；详情抽屉显示 OCI 校验结果与关联任务；顶部按钮「导入离线包」（从受控目录 / 上传）。
- **Registry 浏览**：Registry 选择 + 仓库 / 标签列表；每行显示 digest、platforms、大小、last seen；操作「同步到目标」「导出离线包」「刷新」。
- 首次配置引导：说明 `IMAGE_STORE_PATH` 与 `IMPORT_DIR` 挂载；未配置时展示说明而不报错。

## 11. 部署与配置

### 11.1 环境变量（建议）

| 变量 | 默认 | 说明 |
|---|---|---|
| `MODEL_ROOT` | 空（禁用模型域） | 模型库根；推荐 `/mnt/model`，使用 MirrorX 原生隐藏清单 |
| `MODEL_HF_ENDPOINT` / `MODEL_HF_FALLBACK_ENDPOINTS` | 空 | Hugging Face 主端点 / 备用端点；`none` 关闭回退 |
| `MODEL_MODELSCOPE_ENDPOINT` | 空 | ModelScope 端点 |
| `MODEL_INTEGRITY_TIMEOUT` | `20` | 上游元数据读取超时（5–120 秒） |
| `MODEL_DOWNLOAD_CONCURRENCY` | `2` | 模型下载并发 |
| `MODEL_VERIFY_CONCURRENCY` | `1` | 模型校验并发 |
| `IMAGE_STORE_PATH` | 空（禁用本地镜像仓） | 本地 OCI 镜像仓 / 离线包路径，建议独立持久卷 |
| `IMAGE_IMPORT_DIR` | 空 | 离线包收件目录（只读 / 单独挂载） |
| `IMAGE_BUNDLE_CONCURRENCY` | `1` | 离线包操作并发 |
| `IMAGE_SYNC_CONCURRENCY` | `3` | 镜像同步并发，保持现有行为 |
| `MANAGED_REGISTRIES` | 空 | Registry 浏览范围（后续可迁移为 DB 配置） |

保留现有 `SKOPEO_*`、`REGISTRY_AUTH_FILE`、`SYNC_*`、`WEBHOOK_URL`、`DB_PATH` 等配置。

`docker-compose.yml` 增加示例（不强制默认启用）：

```yaml
services:
  mirrorx:
    image: ghcr.io/ucm-system/mirrorx:latest
    environment:
      MODEL_ROOT: /mnt/model
      IMAGE_STORE_PATH: /var/lib/mirrorx/images
      MODEL_DOWNLOAD_CONCURRENCY: "2"
    volumes:
      - mirrorx-data:/app/data
      - ./auth.json:/etc/skopeo/auth.json:ro
      - /srv/model:/mnt/model          # 宿主机已有 NFS 挂载，不要换成空命名卷
      - mirrorx-image-store:/var/lib/mirrorx/images
volumes:
  mirrorx-data:
  mirrorx-image-store:
```

### 11.2 镜像打包与 Python SDK 风险

MirrorX 当前运行镜像是 `quay.io/skopeo/stable`（Fedora），MirrorX 后端随基础镜像使用系统 Python；ModelDock 原型运行在 Python 3.11 + `huggingface_hub` + `modelscope`。模型 SDK 的依赖体积和 Python 兼容性必须在实现前做技术验证。

**已确认的方向**：默认 `mirrorx:latest` 升级为全量镜像（含模型下载 / 校验 / 在线发现能力），保留 `mirrorx:lite` 作为只做镜像摆渡 / 离线包的瘦包；产品上不为模型能力再拆安装步骤。

实现方式：

1. **首选**：保持现有 MirrorX 运行时，增加 `requirements-models.txt`；`Dockerfile` 做 `full` / `lite` 构建目标。P0 验证 Fedora 上 Python / `modelscope` 是否可安装运行；通过则 `mirrorx:latest` = full，另发布 `mirrorx:lite`。
2. **若 Python / SDK 兼容性不通过**：模型执行改为独立的 `model-worker` 进程镜像（Python 3.11-slim，安装模型 SDK），与主 MirrorX 共享 `/mnt/model` 与数据卷，通过 JSON-RPC / HTTP / 子进程协议执行 `model_pull`、`model_verify`。API / 任务模型不变，只改变执行进程所在容器；`latest` 仍作为包含模型能力的默认组合。
3. 不建议为了模型 SDK 直接把 MirrorX 主镜像整体替换成另一个基础镜像而没有回归 skopeo 版本与 `--src-proxy` / `--dest-proxy` 等能力。

### 11.3 运行时约束

- 继续保持 SQLite WAL、单副本、单写者；模型索引、镜像仓索引和任务共享同一个 DB。
- 模型根与镜像仓需要清晰的磁盘配额与清理策略；本地镜像包删除由人工确认，模型目录不自动删除。
- K8s 使用单副本 `Recreate`，补 `hostPath` / PVC 挂载模型根与镜像仓；镜像仓可能需要 ReadWriteMany / 单节点本地盘，按部署形态选择。
- 模型下载 / 离线镜像包操作都支持取消与重启恢复；重启时保留已完成的模型目录和受管标记，未完成的本地包标记为失败并可重试。
- 当前 MirrorX 与 ModelDock 都没有内置用户认证 / 权限体系；新增的镜像导入、本地包删除、模型下载 / 绑定接口会扩大操作面。上线前应只部署在可信内网，或放在带 SSO 的网关之后；离线包先落到隔离的收件目录，校验通过后才进入本地仓。

## 12. 兼容、迁移与验收

### 12.1 兼容

- 现有数据库升级通过 Alembic 增加字段 / 新表，旧行 `kind=image_sync`（repo 行 `image_repo_sync`）；现有 `/api/tasks` 与前端继续工作。
- 升级前备份 `sync.db` 与数据卷；数据库迁移失败时回滚 DB，模型目录和镜像仓内容不受影响（它们是独立持久化的真实内容）。
- 现有镜像任务 API 字段保持；新增字段是可选的响应扩展。旧前端或 Agent 调用不需要改。
- ModelDock 原型不单独发布，也不保留旧 `.modeldock*` 清单的兼容读取；模型目录使用 MirrorX 原生 `.mirrorx.json` / `.mirrorx-integrity.json`。若内部需要复用旧原型目录，由一次性迁移脚本显式转换或重新登记，不作为产品运行时兼容层。

### 12.2 分阶段交付

| 阶段 | 内容 | 验收标准 | 粗估工作量 |
|---|---|---|---|
| P0 技术验证 | Python/SDK 在 MirrorX 运行时或 worker 镜像上可用；skopeo OCI layout / tar 导出导入；事件循环看门狗压测 | 小模型真实下载与哈希不触发事件循环阻塞告警；离线包多架构导出 / 导入 digest 全部通过 | 2–3 人日 |
| P1 统一任务内核 | `kind` / `spec_json` / 进度字段；handler 注册表；每 kind 配额；统一取消 / 进度 / 日志；迁移旧任务 | 现有 150 项后端测试通过；旧镜像同步 / cron / repo 任务行为不变；新增 handler 可排队 / 取消 / 重启恢复 | 4–6 人日 |
| P2A 模型管理 + 在线发现 | 模型扫描索引、目录 API、下载 worker、自动清单、绑定 / 异步校验、热榜 / 双平台搜索、模型页面与详情抽屉、任务中心联动 | 真实 HF / ModelScope 小模型下载成功并自动清单；本地模型可绑定并校验；热榜双平台 Top 10 与双平台搜索可用、一键带入下载；UI 展示一致 / 差异 / 校验中；Token 不落盘；前端 typecheck / build / E2E 通过 | 11–16 人日 |
| P2B 镜像管理与离线镜像包 | Registry 浏览缓存、本地 OCI 镜像仓、export / import / verify / push、镜像页面、任务联动 | 源端导出、目标端导入校验、推送真实 registry 全链路通过；多架构 digest 保留；取消 / 重启恢复；未配置时功能优雅禁用 | 8–12 人日 |
| P3 后续扩展 | 上游 commit 定时监控 / 新版本下载、数据集下载、镜像在线发现、Registry 删除 / retag、认证与审计 | 按后续需求单独立项 | — |

> 工作量是工程粗估，不含跨团队环境审批与真实内网 registry 的联调等待；P2A 与 P2B 在 P1 完成后可并行，但前端导航骨架应一次设计好，避免二次改版。

### 12.3 推荐里程碑

1. **M1「统一内核 + 模型管理与发现」**：完成 P0、P1、P2A。这是最能直接验证整合价值的版本：同一个队列里既有镜像任务，也有模型下载 / 校验任务，同一个前端导航进入模型库与在线发现。
2. **M2「镜像管理与离线包闭环」**：完成 P2B，具备离线镜像包导出 / 导入 / 推送与 Registry 浏览。
3. **M3「自动化与后续制品」**：定时上游检查、数据集下载（另行确认）、镜像在线发现（另行确认）。

## 13. 风险与待确认事项

### 13.1 主要风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| 模型 SDK 在 Fedora / 新 Python 上不兼容 | 全量镜像构建失败或运行时报错 | P0 先验证；必要时采用模型 worker 独立镜像，不阻塞镜像主线 |
| 模型下载 / 校验 / 扫描阻塞事件循环 | MirrorX 事件循环看门狗报警，liveness 失败 | 子进程 / 线程 + 服务端短暂 DB 写入；每 kind 并发配额；压测验收 |
| 任务表同时承担定义与运行，后续历史膨胀 | 调度与运行历史难查 | 第一版保持兼容；预留 `model_integrity_checks` 历史摘要；后续拆 `jobs` / `job_runs` |
| Registry 浏览 / 删除 / 离线包扩大攻击面 | 误删镜像、恶意包、凭据泄露 | Registry 先只读；导入目录受控 + 路径安全 + digest 校验；删除确认；后续 RBAC |
| 模型目录被外部直接改动或索引与目录漂移 | 展示旧数据 / 校验误报 | 文件系统优先；扫描时对 mtime / size 变化重检；索引可重建；完整性校验始终实时读取目录 |
| 公网热榜 / 搜索不可用或被限流 | 在线发现页面空白或数据陈旧 | 保留 ModelDock 的缓存、陈旧结果回退、部分平台失败与来源 / 缓存状态提示；单平台失败不阻塞另一平台 |
| 模型 / 镜像大文件占满磁盘 | 服务不可用 | 配额与清理策略、本地包确认删除、监控磁盘；模型目录默认不自动清理 |
| 模型 / 镜像索引与真实目录漂移 | 展示旧数据 | 文件系统优先；定期 / 手动刷新；索引可重建；隐藏清单为绑定真实来源 |
| 前端单页改造影响现有任务体验 | 回归键盘、SSE、批量操作 | 引入路由时保留 `/tasks` 默认页；现有 150 项后端测试 + Playwright 保护；模型 / 镜像作为新增路由 |

### 13.2 已确认方向与剩余待确认项

已确认：

- **镜像摆渡**就是 MirrorX 现有 Registry → Registry 同步能力；离线镜像包是新增补充，不是摆渡的定义。
- **模型热榜与双平台搜索纳入第一版**；与现有 MirrorX 任务检索共存，使用各自的搜索作用域。
- **默认提供全量镜像**（含模型能力），允许保留 `mirrorx:lite` 瘦包；模型 SDK 兼容性作为 P0 技术验证项，必要时用 worker sidecar 保底。
- **ModelDock 未上线**，作为内部原型能力来源并入 MirrorX，不保留旧文件名 / 旧接口的线上兼容包袱。

已确认的最终边界（不再作为待确认项）：

1. **离线镜像包只做导出**：不做导入、上传、推送回 Registry，也不提供「导入后再校验」的旁路入口；需要离线搬运时由用户带走导出的 tar / sidecar / OCI layout，目标侧的使用不在 MirrorX 本期范围。
2. **Registry 浏览纳入第一版**：以 MirrorX 已知镜像引用为主体做只读浏览，支持发起同步或导出；`MANAGED_REGISTRIES` 全量远端扫描留待后续。
3. **公网镜像在线发现不在本期**：保留摆渡任务检索与 Registry 浏览；后续如做，作为「镜像」域第三个子页签独立立项，不与任务检索混合。
4. **模型在线热榜 + 搜索纳入第一版**，作用域与任务检索分离。

---

附：本设计基于当前代码中的真实约束，包括 MirrorX 的 `execution.py` 单一执行来源、FIFO 队列与 3 并发、`sync_tasks` / `sync_logs`、Registry discovery、无路由前端，以及 ModelDock 原型的 `/mnt/model` 单根、隐藏上游清单（整合后以 `.mirrorx-integrity.json` / `mirrorx-integrity/v1` 落地）、上下载 worker 与同步完整性实现。

## 14. 第一版实现口径（最终交付说明）

本节是最接近代码的落地摘要；前文与本节冲突时，以本节和实际 API 为准。

- **任务内核**：`sync_tasks` 新增 `kind / spec_json / phase / progress_current / progress_total / progress_unit / speed_bps / eta_seconds / result_json`（Alembic `f2a8c4d6e9b1`）。新增 kind：`model_pull`、`model_verify`、`image_bundle_export`；旧 `image_sync` / `image_repo_sync` 原语义与默认值不变。`execute_operation()` 复用 SSE 流、日志、取消注册、Webhook 与终态落库；队列按 kind 独立配额，镜像通道默认仍 3 槽。模型下载与校验在子进程 / 线程里做重 I/O。
- **模型域**：`GET/POST /api/models*` 见 9.2；本地状态与校验命令可对应到 `app/features/models/{service,operations,integrity,worker}.py`。文件规范为 `.mirrorx.json`（受管下载标记）、`.mirrorx-integrity.json`（schema `mirrorx-integrity/v1`），不读写 `.modeldock*`。Token 只保存在内存映射（任务结束清理）与短暂的 worker 临时配置中，不写入 SQLite、任务 spec、日志、manifest 或任务结果。
- **模型下载与校验范围**：支持 HF / ModelScope 下载（SDK 子进程、端点回退、可选 token、包含 / 排除规则、取消杀进程树、下载成功尽力写上游清单并刷新索引）；校验任务按上游清单逐文件核对大小与哈希，并把状态、计数、差异前 200 项写回 manifest 的 `last_check` 与索引。当前校验任务的 `progress_current` 以阶段 / 文件总数为主，**没有逐文件实时进度回调**（避免把待增强能力写成已交付）。
- **模型在线发现**：`GET /api/models/discovery/{leaderboard,search}` 复用 `DiscoveryService` 缓存、超时、部分平台失败与回退；仅读取公网，不携带用户 token。发现故障不影响本地模型列表。
- **镜像域**：`GET/POST /api/images/bundles*`、`/api/registries*` 见 9.3；仅导出，不提供任何 import / push 路由。导出任务执行 `skopeo copy --all`、`skopeo inspect --raw`、tar 打包与 sidecar；导出成功后写 `image_bundles`。Registry 浏览目前来自已知镜像引用与 `registry_images` 标签缓存；digest / platforms / size 等缓存字段可能为空，`MANAGED_REGISTRIES` 全量扫描不在本期。上游镜像搜索代码位于 `features/images/{service,controller,schemas,providers,registry,config}.py`（`/api/images/sources|search|tags|availability`）；离线包与 Registry 浏览拆分为不冲突的 `features/images/bundle_{service,controller,schemas,operations}.py`，路由保持 `/api/images/bundles*` 与 `/api/registries*`，两部分同时注册、互不覆盖。
- **前端（第二轮 UX 重构后的最新口径）**：继续使用 React 19 + Tailwind/shadcn，无新增 npm 依赖；hash 路由实现 `摆渡任务 / 镜像 / 模型`。摆渡任务顶栏仅保留任务搜索与「新任务」直开弹窗（「单个任务 / 批量导入 / 模型下载」三页签）；模型页签「模型库 / 在线搜索 / 热榜」拆分，模型在线搜索来源通过 shadcn Select 选择并显示组织图标，结果卡片等高、下载/点赞统计对齐；镜像页签顺序「镜像搜索 / Registry 浏览 / 本地镜像包」，镜像搜索由顶部输入驱动，在线搜索（搜索 API）与 Registry 引用/标签缓存有明确说明；选中镜像后的设置面板可探测架构（`GET /api/images/bundle-platforms`）、选择镜像源并导出离线包（`POST /api/images/bundles/export` 可选 `platform`；不指定时 `--all` 全部架构），独立的“导出离线包”按钮已移除。模型/镜像页签主操作、筛选、下载表单、架构与来源选择使用 shadcn 组件。旧任务台账的搜索、表单、检查器、SSE、j/k、批量操作保持原行为。没有任何导入 / 推送按钮。
- **测试与验证**：rebase 到 v4.3.7 后后端共 **325 passed**（含新增 `test_registry_management.py`、`test_bundle_platforms.py` 33 条：平台探测、指定架构导出、路径/Token 安全、迁移升级/降级等）。前端 `tsc --noEmit` 与 `vite build` 通过；Playwright 共 **61 passed / 9 skipped**（制品台 9 条 + 上游其余 52 条；9 条旧“新建任务弹窗内搜索镜像”用例随搜索入口迁到镜像页签而退役，新增覆盖三页签拆分、新任务直开与模型下载页签、来源选择/组织图标、架构探测与导出 payload、无独立导出按钮、Registry 说明、模型任务列表）。另已用真实 Hugging Face `hf-internal-testing/tiny-random-bert` 跑通下载 worker 与后续完整性校验（`consistent` 10/10），并真实查询过 Hugging Face / ModelScope 热榜与双平台搜索；容器内 skopeo 真实导出/同步 E2E 见容器验证记录。
- **第四轮补充（最新口径）**：
  - **Registry 目录发现**：`POST /api/registries/refresh` **仅对 `MANAGED_REGISTRIES` 配置的 Registry** 尝试 v2 `_catalog` 分页与 `tags/list`（`backend/app/features/images/registry_catalog.py`，httpx；支持 auth.json Basic/Bearer、本地/私网 HTTPS 失败自动回退 HTTP），同时刷新已知引用的 skopeo tags；刷新后 `list_registries` / `list_registry_images` 合并 `registry_images` 中 catalog-only 仓库与标签，count 会真实增加。**未加入受管列表的已知 Registry（例如任务引用里的 Docker Hub 代理/镜像站 docker.1ms.run）不会被爬取目录**，只逐个刷新最新 8 个已知引用标签并提示；这避免了 2026-12-25 现场问题：误对代理镜像站 `docker.1ms.run` 的 `_catalog` 递归爬取数百仓库 × 上千标签，长时间阻塞并导致 SQLite/API 500。受管 Registry 的 tags 拉取也限制每仓库 2000 tags、单次最多 30 个仓库（生产容器配置为 100 repos / 200 tags / 20 tag-repos），Docker Hub 等不开放 `_catalog` 时快速返回 `errors` 说明且不清空缓存。返回 `registries_checked`、`discovered_repositories`、`skipped_known_repositories`；前端默认优先选择本地受管 Registry，刷新按当前选中 Registry 调用。本地 Registry v2 刷新约 0.1 秒；未受管代理站刷新约 1.1 秒；本地/私网 HTTP 自动对 skopeo list-tags 使用 `--tls-verify=false`。新增 `REGISTRY_CATALOG_*` 配置（TLS、超时、最大仓库/tag、最大 tags 仓库数、分页大小；`httpx` 已写入 `requirements.txt`）。
  - **浏览器下载**：新增 `backend/app/features/artifacts/download_controller.py`：`GET /api/images/bundles/{id}/download/{tar|sidecar}` 与 `GET /api/models/{model_id}/files/{file_path:path}`，均 `FileResponse` 流式 + `Content-Disposition: attachment` + Range/ETag；仅导出完成的 bundle 可下载，模型文件严格限制在模型目录内并拒绝隐藏管理文件、路径穿越与越界符号链接。前端详情页直接提供「下载 tar / 下载 sidecar」与每文件下载链接。
  - **任务可观测性 / 时区 / 热榜**：`image_bundle_export` 写入 `phase + progress_current/total/unit=stages`（0/4→4/4），每阶段输出日志，长拉取每 12 秒心跳；运行中 log 逐行落库，任务台账与检查器可见进度/日志；导出后前端失效任务缓存并可从本地包「查看任务」跳转。`bundle_to_dict` 对 naive UTC 补 `+00:00`；前端 `parseApiDate` 对无时区 API 时间按 UTC 解析。`GET /api/models/discovery/leaderboard` 上限提升到 30：HF 返回最多 30（超出官方 Top 10 以 trendingScore 补足），ModelScope 官方 Top 10 + downloads 补足到最多 30，响应 `notice/official_limit/supplemented` 说明来源；模型页签顺序改为「在线搜索 / 热榜 / 本地模型库」默认在线搜索。
  - **真实 E2E（本地 Registry v2）**：用 `registry:2`（持久卷，端口 5000）推送 `demo/alpine:3.20`、`demo/alpine:latest`、`platform/alpine:v1`；测试容器 `MANAGED_REGISTRIES=host.docker.internal:5000` 上 `POST /api/registries/refresh` → `{"refreshed":3,"repositories":2,"registries_checked":1,"discovered_repositories":2}`，重复刷新仍 3 条不重复；真实 UI 显示 `demo/alpine`/`platform/alpine`；再从本地 Registry 同步 `mirror/alpine:r4` 成功并刷新发现第 4 个 tag。真实导出 `demo/alpine:3.20` 指定 `linux/amd64` 成功（4/4 步、日志完整、bundle platforms 单架构），下载 tar（2,918,400B，sha256 一致）与 sidecar（485B）通过；真实模型文件 `public:Apertus-8B` 的 `tokenizer_config.json` 浏览器下载 46B；真实热榜两平台各返回 30 条（补足说明只在 API 元信息中保留，前端热榜不再展示该说明）。测试容器数据随后清理；最终容器保留本地 Registry v2 供演示/复测（主库数据不删）。
  - **第五轮现场修复**：Registry 刷新防爬取过大（仅受管 Registry 才做 `_catalog`；已知引用每 Registry 最新 8 个；生产容器 `REGISTRY_CATALOG_MAX_REPOSITORIES=100`、`REGISTRY_CATALOG_MAX_TAGS=200`、`REGISTRY_CATALOG_MAX_TAG_REPOSITORIES=20`）。镜像搜索空态常用词追加 `vllm-ascend/vllm/sglang/cann/torch/python`（主镜像搜索页可直接点选，联动顶部搜索框）；模型搜索保持 `Qwen/DeepSeek/Llama/Mistral/Gemma/GLM`；热榜前端隐藏“Top 10 补足”说明；离线导出卡片新增明确的「导出源」Select（上游引用或已检测到的可用镜像源，并与 effectiveImage 同步）；`#root` 固定为视口并锁定 html/body 溢出，模型搜索结果再长也不会滚走 footer；默认选中本地受管 Registry。故障后重启复核：`/api/registries`、`/api/images/bundles`、`/api/models` 均 200；本地刷新 0.1s、未受管 docker.1ms.run 刷新 1.1s 无目录请求、刷新后接口仍 200；最终容器真实导出 #1164 成功（4/4 步 + 日志），随后清理测试任务/bundle，主库保留 959 任务。
  - **第七轮 Registry 浏览重构（仅受管配置 + Harbor + 离线导出）**：`GET /api/registries` 只返回 `MANAGED_REGISTRIES` 配置项，`GET /api/registries/{registry}/images` 只返回配置 Registry 的 `source="catalog"` 目录发现行；任务引用、离线包引用与旧 skopeo 已知引用不再合并/计数/刷新（旧数据库行保留但不可见）。`refresh_registry_cache` 只遍历配置 Registry，返回字段兼容（`skipped_known_repositories` 恒为 0）。`discover_registry` 在 Registry v2 `_catalog` 失败（或返回空列表）时探测 `/api/v2.0/systeminfo`，识别 Harbor 后通过 `projects?page&page_size` → `projects/{project}/repositories` → `projects/{project}/repositories/{repo-double-encoded}/artifacts?with_tag=true` 枚举，复用 auth.json Basic、TLS/HTTP 回退、超时与 max repos/tags/tag-repos 上限；Harbor 探测为单次轻量请求且不触发 Bearer token 重试。Registry 镜像行新增「导出离线包」按钮：对话框显示镜像引用、可选全部架构或 linux/amd64 / linux/arm64 / linux/arm/v7，调用现有 `POST /api/images/bundles/export`（按 Registry 的 `tls_verify` 字段传参），无需先同步；成功后失效任务缓存并显示「已创建离线导出任务 #id」及「前往本地镜像包下载」。前端移除「已知 Registry/已知引用/配置+引用/任务引用」文案，改为「受管 Registry / 仅受管配置 / 受管」。后端测试 401 passed（含 Harbor MockTransport 发现、认证、编码、上限与配置-only 刷新/列表测试）；Playwright 制品用例 9 passed（覆盖 Registry 行直接导出并跳转本地包）。空态样式最终按用户反馈回退为原镜像搜索的「虚线边框 + 居中大图标 + 小号描边快捷词」风格，并让模型搜索复用同一风格（不再使用白色圆角卡片 + 灰底胶囊词）。
  - **第六轮稳定性修复（SQLite 不再放在 Windows bind mount）**：现场再次出现 `unable to open database file`，确认不是 Registry 爬取触发，而是 SQLite WAL 在 Docker Desktop 的 Windows bind mount（`D:\...\backend\data:/app/data`）上间歇性无法创建/访问 `-wal`/`-shm`；容器内同一数据库复制到 `/tmp` 可正常打开，宿主机也可读。已将运行库迁移到 Docker 原生命名卷 `mirrorx-db:/app/db`，设置 `DB_PATH=/app/db/sync.db`；宿主机 bind mount 只保留镜像包文件、模型与备份。迁移后做 6 轮读/刷新交错 + 真实导出并清理，全部 API 200；`docker restart` 后数据仍在（962 行 sync_tasks 含已删除测试任务的自增记录、业务统计 959），`PRAGMA integrity_check=ok`。后端异常处理补充：数据库不可用返回 503 `DATABASE_UNAVAILABLE` 和可操作中文说明（而非通用 `An unexpected error occurred`）。**
- **第八轮 Harbor 构建缓存过滤（参考 ucm-system/Argus）**：Argus `server/internal/imagereg` 默认通过 `AG_HARBOR_EXCLUDE_REPOSITORIES` 隐藏 `*/cache` 仓库（buildkit 构建缓存仓库的标签是 64 位 sha256，不是可拉取版本；`*` 可跨 `/`，大小写不敏感，空配置关闭）。MirrorX 新增 `REGISTRY_CATALOG_EXCLUDE_REPOSITORIES`（默认 `*/cache`，逗号/空白分隔 glob，`*`/`?` 支持）并在 Harbor projects→repositories 枚举、Registry v2 `_catalog` 结果、`list_registries` 计数与 `list_registry_images` 浏览中统一过滤；被隐藏的仓库不占 max repositories/tag-repositories 配额，也不请求其 artifacts；`refresh` 响应新增 `excluded_repositories`，前端提示“已隐藏 N 个缓存仓库”。测试覆盖默认隐藏 `.../cache`、保留 `app-cache`、空配置关闭、旧缓存行隐藏；`GET /api/registries`/images 对旧 `*/cache` 缓存行也不展示。
- **第九轮公告/教程 Markdown**：新增 `GET /api/announcement`（`backend/app/api/announcement.py`），由环境变量 `ANNOUNCEMENT_PATH` 指定宿主机/容器内 Markdown 文件；返回 `{enabled,title,content,updated_at}`，标题取首个 `#` 一级标题（否则“公告与教程”），空/缺失/目录/不可读/超过 2MB 时返回 `{enabled:false}` 不影响页面。前端新增 `AnnouncementDialog`（react-markdown + remark-gfm，`skipHtml` 禁用原始 HTML；支持标题、列表、代码块、表格、链接）与 `useAnnouncement`；`CommandBar` 仅在公告可用时显示顶栏「公告」按钮，点击弹窗渲染 Markdown。提供示例 [docs/ANNOUNCEMENT.md](ANNOUNCEMENT.md)；部署时可把该文件挂载到容器 `/app/announcement.md` 并设置 `ANNOUNCEMENT_PATH=/app/announcement.md`。后端新增 `test_announcement.py`；前端 Playwright 制品用例覆盖公告按钮、Markdown 标题/列表/表格/链接、原始 HTML 不执行。
- **第十轮 Registry 浏览重设计**：移除 Registry 浏览行内的「同步」按钮（同步仍保留在镜像搜索/新任务入口）；删除列表项「受管」徽标与“仅显示已配置”等标签，统计改为 `N 个 Registry · M 个镜像`，侧栏只显示状态点、Registry 名和镜像数。镜像列表为**平铺仓库表格**（不区分层级）：每个仓库一行，显示仓库名、标签数量和最近更新时间；点击仓库行打开右侧 Drawer「仓库详情」，标签在 Drawer 里逐行展示（tag、digest、平台、大小、更新时间、导出离线包按钮，按 `data-registry-tag` 标记），同一仓库的多标签合并在一起，不再重复占多行；Drawer 支持关闭按钮、遮罩点击和 Esc 关闭；无匹配/未刷新时给出简短空态。Harbor artifacts 发现额外采集 digest、size、extra_attrs os/architecture（或 platform）并持久化到 `registry_images`（`tag_details`），列表/展开详情可见；Registry v2 tags/list 没有这些元数据时只展示标签与导出。后端测试（registry 相关 42 passed；全量含前轮 407+）与 Playwright 制品用例 10 passed。
- **前端组件收口（shadcn/ui）**：新增 `ui/sheet.tsx`（基于 Radix Dialog）；模型/镜像详情 Drawer 与离线包详情改用 Sheet，同步对话框和 `ModelDownloadDialog` 改用 shadcn Dialog，移除手写 overlay 壳和局部 Esc/顶层弹层逻辑；3 个原生表格改用 shadcn `Table`（保留 `ledger` 样式类），ModelsPage 3 个原生输入框改用 `Input`，镜像/模型/搜索结果来源页签改用 shadcn `Tabs`，导航/图标/操作按钮统一用 `Button`；合并 `TaskTypeBadge` / `TaskKindBadge`，删除未使用的 `card.tsx`、`pagination.tsx`、`separator.tsx`。保留少数语义型原生 button（整卡/整行/选项触发器、进度 HoverCard 触发器、日志行触发器）。
- **镜像搜索自动探源与架构探测**：搜索后选择镜像、默认标签或手动切换标签（包括点击标签选项）时，防抖 450ms 自动调用 `/api/images/availability` 探测镜像源，自动选用延迟最低的可用源，并展示可用性明细；随后自动以最终有效镜像（已选用镜像源或上游引用）调用 `/api/images/bundle-platforms` 探测架构。手动输入标签会等输入停顿后再探测；手动「检测镜像源」「探测架构」按钮保留可重试；切换导出源时自动重新探测架构。架构探测错误仍按原逻辑提示。
- **任务详情 Drawer 与 Drawer 可读性**：任务检查器改用 shadcn `Sheet`，固定宽度 `min(780px,100vw)`，移除最大化/还原宽度按钮与状态，使用 Sheet 遮罩/Escape/焦点管理；保留 j/k 在 Drawer 内切换任务内容。Portal 中的模型/仓库/离线包 Drawer 和同步/模型下载 Dialog 补上 `.artifact-root` token 作用域，修复 portal 脱离页面后 `--muted` 等变量回退导致文字发白的问题；放大 Drawer 次级文字/Digest/说明/路径字号并提高对比度；精简模型详情和离线包详情中的提示文案，去掉重复的只读说明和底部重复关闭/复制按钮，空模型配置不再渲染空区块。
- **统一表格 / 分页 / 页签**：新增共享 `PageTabs`（统一胶囊分段页签头部）和 `TablePagination`（上一页/下一页、页数、每页数量、区间统计）；摆渡任务、本地模型库、本地镜像包三个表格统一为同一套卡片/表头/行高/边框/悬浮样式和同一套分页底栏；本地模型库分页条固定在表格卡片底部随视口可见，支持 20/50/100 条/页；本地镜像包补齐客户端分页（20/50/100）。Registry 浏览删除大段 MANAGED_REGISTRIES / auth.json 说明、去掉当前 Registry 工具条和“点仓库查看标签”提示，刷新按钮移到页签头部右侧。
- **Registry Drawer 辅助复制**：每个标签行在「导出离线包」左侧增加 `复制镜像名:标签` 按钮，复制完整 `registry/repository:tag` 引用并提示成功；使用现有剪贴板降级逻辑，复制失败给出错误提示。
- **Registry 标签行引用展示与 hover 修复**：标签行在导出按钮左侧直接展示真实的 `仓库名:标签`（如 `demo/alpine:3.20`，完整 registry 引用在 title 中），旁边是纯图标复制按钮（复制完整 `registry/repository:tag`）；修复 artifact token 的 `--muted` 与 shadcn 的 `--muted` 冲突导致 artifact-root 内 ghost 按钮 hover 变深灰的问题，将 artifact 的自定义颜色 token 改名为 `--artifact-muted`。
- **models 页预加载与 artifact token 隔离**：进入模型页（任意子页签）即同时预加载热榜和本地模型库索引，页签数字与切换后的列表不必等点击子页签再请求；热榜/本地库刷新仍按各自刷新按钮触发。`artifacts.css` 中与 shadcn 同名的 `--primary` / `--success` / `--warning` 也全部改为 `--artifact-*`，彻底避免 artifact 样式影响 Shadow 组件 hover/focus 的背景与前景色；新增 Registry「查看」按钮 hover 对比度回归断言。
- **离线镜像包改为文件源**：`IMAGE_STORE_PATH` 根目录新增隐藏索引 `.mirrorx-image-bundles.json`（schema `mirrorx-image-bundles/v1`），记录导出包的相对路径与元数据；`GET /api/images/bundles`、详情、下载、删除和导出完成登记全部改为读写该隐藏索引，并逐个校验 `images/<name>/oci`（含 oci-layout、blobs）、`exports/<name>.tar`、`exports/<name>.json` 是否真实存在；缺失/不完整/部分失败的目录不再展示，陈旧条目自动从索引剔除；旧 sidecar 可在索引缺失时自动重建索引；删除仅操作规范路径，越界路径元数据被忽略。移除 `ImageBundle` ORM 和 `image_bundles` 数据表（alembic `3e5f7a9c1b2d` 删除该表），导出任务仍保留在任务表中，隐藏索引中的 task_id 仅作任务跳转并在任务不存在时清空；失败/取消导出会清理残留的未完成目录。
- **ModelScope 热榜补足修正**：官方 `/api/v1/trend` 仍保留 Top 10；超过 10 条不再用全时段 `DownloadsCount` 补足（会被 iic 老模型占满），改为请求 `StarsCount` 收藏排序并只保留最近 365 天内更新的模型，按项目与官方 Top 10 去重后补足到限制条数；提示文案改为“按近期收藏热度补足”，source.supplement_sort 记为 `stars`。
- **第四轮测试计数**：后端 `python -m pytest tests/ -q` → **398 passed**（新增 `test_registry_catalog.py` 34、`test_artifact_downloads.py` 12、`test_task_observability.py` 8、`test_model_discovery.py` 19 等）；前端 `tsc --noEmit` / `vite build` 通过，Playwright **61 passed / 9 skipped**（制品台 9 条继续覆盖新下载/时区/Registry 刷新/阶段进度等，旧 9 条弹窗镜像搜索用例保持退役）。
- **镜像构建注意**：默认 full 镜像在 Dockerfile 中安装 `requirements-models.txt`。`quay.io/skopeo/stable:latest` 当前已到 Fedora 45 / Python 3.15；已在该基础镜像的临时容器中验证 `huggingface_hub`（解析为 1.33.0）与 `modelscope`（解析为 1.40.3）可安装并导入 `snapshot_download` / `HubApi`。完整 Docker 镜像构建与双架构发布不在本轮验证范围；若后续构建或真实下载出现 SDK 兼容问题，模型 worker 独立镜像 / sidecar 是既定后备方案。`mirrorx:lite` 仅作为后续瘦包方向，尚未单独产出镜像标签。
