# MirrorX

[![CI](https://github.com/ucm-system/mirrorx/actions/workflows/ci.yml/badge.svg)](https://github.com/ucm-system/mirrorx/actions/workflows/ci.yml)
[![Release image](https://github.com/ucm-system/mirrorx/actions/workflows/release.yml/badge.svg)](https://github.com/ucm-system/mirrorx/actions/workflows/release.yml)

基于 **skopeo** 的统一制品摆渡平台：保留把镜像在任意 Registry 之间定时或手动同步的完整能力，
并新增模型制品库、上游一致性校验、双平台模型发现与只导出的离线镜像包。
内置 cron 调度、多任务队列、仓库级批量同步（增量对比）、SSE 实时日志与 Web 控制台。
单容器 All-in-one 部署，发布 **linux/amd64 + linux/arm64** 双架构镜像。

## 功能

- **三种任务类型**：单次同步 / cron 定时同步 / 仓库同步（按标签或命名空间自动发现、与目标侧增量对比、逐标签展开子任务）
- **任务队列**：3 并发、FIFO 排队、批量运行/删除/取消、防堆积门控、重启自动恢复
- **慢链接可靠**：单次 attempt 总超时、可选不活动超时、推送前预检（秒级鉴权失败）、skopeo 断点续传、进程组级取消、多网卡出口代理（`--src-proxy`/`--dest-proxy`）
- **可观测**：SSE 实时日志流、最近执行历史、事件循环看门狗、`/api/ready` 暴露 skopeo 版本、失败 Webhook 通知
- **镜像搜索**：聚合搜索 Docker Hub / Quay / GHCR、1ms / 轩辕 / 渡渡鸟镜像站及已配置的 Registry v2；一次搜索加载全部来源，结果区通过「全部来源 / 各来源」标签纯前端切换筛选，无分页；分页拉取完整标签列表（安全上限 3000），按标签并发探测官方源与代理镜像站是否已有镜像，选用可用来源后一键带入同步任务
- **Web 控制台**：单页任务台账与抽屉式检查器（元数据、历史执行、实时终端）、仓库子任务视图、批量操作、暗/亮主题及 `j/k`、`Enter`、`Esc` 键盘导航；React 19 + TypeScript + shadcn/ui
- **统一制品平台**：顶层「摆渡任务 / 镜像 / 模型」。摆渡任务顶栏统一「新任务」，新任务弹窗固定为「单个任务 / 批量导入 / 模型下载」三页签。镜像域三个页签为「镜像搜索 / Registry 浏览 / 本地镜像包」：顶部搜索框直接驱动上游搜索 API，选中镜像并选择标签/镜像源后可探测架构并导出离线包（tar + OCI layout + sidecar，**仅导出**，不提供导入/推送）；Registry 浏览只读展示 **MANAGED_REGISTRIES 中受管 Registry** 的目录与标签缓存，不再合并任务/离线包的已知引用；点击「刷新 Registry 目录与标签」会从当前受管 Registry 发现镜像（Registry v2 `_catalog` 或 Harbor API v2.0 的项目/仓库/Artifacts）。每个镜像行可直接「导出离线包」，无需先同步；导出完成后在「本地镜像包」下载 tar/sidecar。模型域三个页签为「在线搜索 / 热榜 / 本地模型库」；热榜每平台最多 30 条（Hugging Face 超出官方 Top 10 的部分按 trendingScore 补足；ModelScope 官方趋势固定 Top 10，其余按下载量补足并注明）；模型详情文件列表与本地镜像包详情支持浏览器直接下载（tar / sidecar / 模型文件，带安全路径校验与 Range）。模型库提供隐藏上游清单绑定与异步完整性校验（Token 仅驻留内存）。
- **制品任务内核**：制品任务统一进入任务队列并共享日志/取消/Webhook；模型下载、完整性校验、镜像离线导出分别受独立并发槽位限制，不会挤占原有 3 槽镜像同步通道。

## 架构

```mermaid
flowchart LR
    B[Browser] --> N[nginx :80]
    N -->|/api| API[FastAPI :8000]
    API --> DB[(SQLite WAL)]
    API --> Q[Queue Runner<br/>3 并发]
    Q --> S[skopeo copy<br/>子进程]
    Q --> M[Model worker<br/>下载 / 校验]
    Q --> X[skopeo copy --all<br/>离线镜像包导出]
    S --> SRC[(源 Registry)]
    S --> DST[(目标 Registry)]
    CRON[APScheduler] -->|仅写入 queued| DB
```

## 快速开始

```bash
docker run -d --name mirrorx -p 8080:80 \
  -v mirrorx-data:/app/data \
  -v ./auth.json:/etc/skopeo/auth.json:ro \
  ghcr.io/ucm-system/mirrorx:latest
```

打开 `http://localhost:8080`，`auth.json` 为 docker 风格凭据文件（模板见
[`auth.json.example`](auth.json.example)），镜像同步能力由容器内的 skopeo 提供。

**Docker Compose**：`docker compose up -d`（见 [`docker-compose.yml`](docker-compose.yml)）

**Kubernetes**：`kubectl apply -f k8s/allinone-deployment.yaml`（单副本 + `Recreate`，
SQLite 单写者约束，hostPath 数据持久化；不要水平扩容）。manifest 把数据库单独挂载到
`/app/db`（`DB_PATH=/app/db/sync.db`，应使用节点本地盘），大文件与离线镜像包挂载到
`/app/data`（可以是 NFS/CephFS 等共享存储）。

> **SQLite 存储卷注意**：SQLite WAL 数据库必须放在容器可写的**节点本地盘 / Docker 命名卷**上，不要放在 NFS/NFSv4、CephFS、SMB/CIFS（也包括 Linux 上的共享存储挂载、Windows/macOS 的宿主机 bind mount）。WAL 的 `-shm` 文件/字节锁在共享文件系统上不可靠，高并发读写时可能间歇性报 `disk I/O error` 或 `unable to open database file`，表现为任务列表、Registry、模型库随机 500。本机部署使用 `-v mirrorx-db:/app/db -e DB_PATH=/app/db/sync.db`；`backend/data` 的宿主机 bind mount 只放镜像包文件、模型文件和备份。K8s 请把 `DB_PATH` 指向本地盘目录、把 `IMAGE_STORE_PATH` 放在共享存储，并把旧的 `sync.db`（含 `-wal`/`-shm`，建议先停 Pod 或使用 `sqlite3 .backup`）迁到本地盘；服务启动时如检测到数据库位于网络文件系统会打印 `SQLITE NETWORK STORAGE WARNING` 警告。迁移/备份时先停容器再复制 `/app/db/sync.db`（可用 `docker cp mirrorx:/app/db/sync.db ...`），或使用 `sqlite3 .backup`。

### PostgreSQL（可选）

MirrorX 默认仍使用 SQLite；设置 `DATABASE_URL` 即切换到 PostgreSQL（驱动为 psycopg 3，已包含在 `requirements.txt` 中；`postgres://` 和 `postgresql://` 都会被规范化为 `postgresql+psycopg://`）：

```bash
docker run -d --name mirrorx -p 8080:80 \
  -e DATABASE_URL='postgresql://mirrorx:mirrorx@postgres:5432/mirrorx' \
  -e STATE_DIR=/app/data \
  -v mirrorx-models:/mnt/model \
  -v mirrorx-image-store:/app/data/image-store \
  -v ./auth.json:/etc/skopeo/auth.json:ro \
  ghcr.io/ucm-system/mirrorx:latest
```

也可以直接使用仓库里的示例（包含 PostgreSQL 16 和健康检查）：

```bash
docker compose -f docker-compose.postgres.yml up -d --build
```

- **初始化**：全新 PostgreSQL 数据库由 `backend/app/sql/postgresql_schema.sql` 的原生 PostgreSQL DDL 创建（`SERIAL` 主键、`TIMESTAMP WITH TIME ZONE`、`CREATE INDEX`），随后由 Alembic stamp 到 head；已有 `alembic_version` 的数据库会自动跑 Alembic 迁移，从空库执行 `alembic upgrade head` 也可以完成全量升级（初始迁移可自举）。
- **切换后端**：健康接口 `GET /api/health` 返回 `database: "sqlite" | "postgresql"`，`/api/ready` 的 `checks.database.backend` 同样给出当前后端；使用 PostgreSQL 时 `DB_PATH`/`SQLITE NETWORK STORAGE WARNING` 不再参与数据库存储（`DB_PATH` 仅用于 SQLite）。`STATE_DIR` 是模型任务配置和本地日志目录，默认 `data`，与数据库后端无关。
- **迁移/连接池**：设置 `DATABASE_URL` 后可用 `cd backend && alembic upgrade head` 手动迁移；连接池参数见 `DATABASE_POOL_SIZE` / `DATABASE_MAX_OVERFLOW` / `DATABASE_POOL_TIMEOUT` / `DATABASE_POOL_RECYCLE` / `DATABASE_CONNECT_TIMEOUT`。PostgreSQL 会话时区固定为 UTC，时间列使用 `timestamptz`。
- **从 SQLite 迁移数据**：支持新库自动建表；如果已有大量 SQLite 数据需要搬到 PostgreSQL，请先停写入，使用 `sqlite3 db.sqlite .dump`/ETL 工具按表导入（保留原 `id` 后调整各 `SERIAL` 序列到 `MAX(id)`）；不要在两者混写。

## API 与 Agent 快速开始

All-in-one 示例中服务源为 `http://localhost:8080`；直接启动后端开发服务器时改用
`http://localhost:8000`。先通过服务发现定位当前实例的接口文档：

```bash
export MIRRORX_URL=http://localhost:8080
curl -sS "$MIRRORX_URL/api"
# OpenAPI / Swagger / ReDoc：/openapi.json、/docs、/redoc
```

创建两个一次性任务并分别入队一次（请将目标前缀替换为实际仓库）：

```bash
curl -sS -X POST "$MIRRORX_URL/api/agent/import" \
  -H "Content-Type: application/json" \
  -H "X-Request-ID: quickstart-import-1" \
  -d '{
    "images": ["docker.io/library/nginx:latest", "docker.io/library/redis:7-alpine"],
    "target_registry": "harbor.example.com/mirror",
    "execute": true
  }'
```

逐项检查响应中的 `success`、`queued` 和 `task_id`；批处理允许部分成功。然后轮询每个任务，
直到 `last_status` 不再是 `queued` / `running`：

```bash
curl -sS "$MIRRORX_URL/api/agent/status/41"       # 替换为实际 task_id
curl -sS "$MIRRORX_URL/api/tasks/41/logs?limit=50"
```

`success=true` 只表示该项任务创建成功，`queued=true` 只表示已异步入队，**都不代表镜像同步完成**。
`execute=false` 会创建 active 但未入队的任务，可稍后调用 `POST /api/tasks/{id}/run`。
每次导入最多 100 个镜像；省略目标时使用的 `registry.example.com/your-project` 只是占位值。
Agent 导入默认跳过源/目标 TLS 验证，生产环境应优先通过常规任务 API 显式启用 TLS 验证。

完整的任务类型、轮询终态、日志/SSE、取消、仓库子任务、批处理、错误格式、限流和部署约束见
**唯一完整 Agent 指南** [`frontend/public/llms-full.txt`](frontend/public/llms-full.txt)
（Web 部署路径 `/llms-full.txt`）；短导航为 `/llms.txt`。

> **安全边界**：管理 API（含 Agent API）当前没有用户认证。请通过可信网关、Ingress 和网络策略限制访问。
> `auth.json` 仅用于出站 Registry 鉴权，不会保护管理 API。默认管理接口限流为每客户端 IP 600 请求/分钟。

### 列表分页约定

- 所有列表接口使用规范参数 `page`（从 1 开始）与 `page_size`；旧参数 `skip` / `limit` 仍作为别名接受。
  `models`、`tasks`、`registry images` 都支持两种写法；同时传入且互相冲突，或越界（每页 1–1000）返回 `422`，不再静默忽略。
- 默认每页 50 条，最大 1000 条；`total` 始终是过滤后的总数。任务响应同时保留 `skip`/`limit` 并新增 `page`/`page_size`；模型与 Registry 图片响应包含 `page`/`page_size`/`pages`。
- Registry 图片接口的 `q` 已下推到 SQL 过滤，`GET /api/registries/{registry}/images?page=1&page_size=50&q=vllm` 返回分页结果和过滤后总数。

## 配置（环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `SYNC_TIMEOUT` | `3600` | 单次同步 attempt 总超时（秒） |
| `SYNC_INACTIVITY_TIMEOUT` | `0` | 逐行不活动超时（秒）；`0`=禁用（慢链接下长静默是合法的） |
| `SYNC_PREFLIGHT` | `1` | 传输前 `--dry-run` 预检源/目的鉴权，秒级失败 |
| `SKOPEO_DEBUG` | `0` | skopeo 全局 `--debug`（排障用，输出量大） |
| `SKOPEO_SRC_PROXY` / `SKOPEO_DEST_PROXY` | 空 | 源/目的分别通过 skopeo `--src-proxy` / `--dest-proxy` 走指定代理 |
| `DEFAULT_TARGET_REGISTRY` | `registry.example.com/your-project` | 默认目标仓库前缀（新建任务表单与 Agent API 兜底，经 `/api/health` 下发到 UI） |
| `DEFAULT_RETRY_COUNT` | `3` | 应用层重试次数（skopeo 1.15+ 另有内置重试） |
| `REGISTRY_AUTH_FILE` | `/etc/skopeo/auth.json` | Registry 凭据文件（auth.json），仅用于 skopeo 同步与镜像搜索鉴权，不是 Registry 列表配置 |
| `IMAGE_SEARCH_ENABLED` | `true` | 启用镜像搜索 API 与 Web 搜索入口 |
| `IMAGE_SEARCH_PUBLIC_SOURCES` | `true` | 是否包含内置公网来源（Docker Hub / Quay / GHCR / 渡渡鸟）。内网可设 `false`，仅使用配置的代理搜索与自定义 Registry |
| `IMAGE_SEARCH_TLS_VERIFY` | `true` | 是否校验镜像搜索的 HTTPS 证书。内网 TLS 拦截/自签环境优先安装企业根证书并设置 `SSL_CERT_FILE`；仅在无法信任证书时设为 `false`（不影响 skopeo 同步 TLS 设置） |
| `IMAGE_SEARCH_TIMEOUT` | `8` | 单次搜索 / 标签分页 / 镜像源探测请求的超时（秒，各源并发；标签页由前端允许最长 90 秒） |
| `IMAGE_SEARCH_MIRRORS` | 空 | 空=内置公共代理站列表（不含轩辕下载镜像源，但搜索源保留轩辕镜像搜索；包含 gh-proxy.org 主站/v4/v6/CDN 的 `/docker` 路径前缀代理，默认 `auto_select=false` 仅手动选用）；`none`=关闭代理站探测及代理搜索；或 JSON 数组覆盖（`id`、`name`、`upstream`、`registry`，可选 `scheme`=`http`/`https`，同时控制 `/v1/search` 代理搜索协议；路径前缀代理可设 `prefix`，如 `"docker"`；可选 `auto_select` 默认 `true`，设为 `false` 后不允许自动选择、仅可手动选用；Docker Hub 镜像站可用 `search`、`search_registry`、`search_name` 开启代理搜索） |
| `IMAGE_SEARCH_REGISTRIES` | 空 | JSON 数组，追加可通过 `/_catalog` 搜索的 Registry v2（`id`、`name`、`registry`，可选 `scheme`、`tls_verify`、`description`） |
| `MANAGED_REGISTRIES` | 空 | 「镜像 → Registry 浏览」的受管 Registry 列表：逗号分隔主机名（如 `docker.io,quay.io,harbor.example.com`）或 JSON 数组；Registry 浏览只显示这些受管 Registry，不再合并任务/离线包引用。刷新时从受管 Registry 发现镜像：支持 Registry v2 `_catalog`，不支持时自动探测 Harbor API v2.0（projects → repositories → artifacts）；`auth.json` 只提供凭据（Harbor 私有项目需配置用户名密码），不用于发现 Registry |
| `REGISTRY_CATALOG_TLS_VERIFY` / `REGISTRY_CATALOG_INSECURE` | `true` / `false` | Registry 目录发现 HTTP 客户端 TLS 校验 / 是否允许对非本地主机使用明文 HTTP 并发送凭据（本地/私网默认自动回退 HTTP；公网仍建议 HTTPS） |
| `REGISTRY_CATALOG_MAX_REPOSITORIES` / `REGISTRY_CATALOG_MAX_TAGS` / `REGISTRY_CATALOG_MAX_TAG_REPOSITORIES` | `500` / `2000` / `0` | 单个受管 Registry 每次目录发现的最大仓库数 / 每仓库最大 tag 数 / **额外**限制单次刷新最多给多少个仓库拉取 tags；`0`（默认）= 不额外限制（仍受最大仓库数约束）。设置为正数时仓库按名称排序后截断，刷新响应返回 `tag_scanned_repositories`、`tag_skipped_repositories`、`tag_truncated` 并打印 warning；被截断 tag 的仓库不会出现在 Registry 浏览页。目录发现只对 `MANAGED_REGISTRIES` 执行，不再爬取或合并任务/离线包的已知引用；Harbor 的 tags 通过 artifacts?with_tag=true 获取，并同样受每仓库 tags 与单次刷新仓库数上限约束 |
| `REGISTRY_CATALOG_EXCLUDE_REPOSITORIES` | `*/cache` | 目录浏览中要隐藏的仓库名 glob（逗号/空白分隔，`*` 可跨 `/`，`?` 匹配单字符，大小写不敏感；设为空串关闭）。参考 Argus：默认隐藏 Harbor/buildkit 构建缓存仓库 `.../cache`，其 64 位 sha256 标签不是可拉取版本；被过滤仓库不占仓库/标签上限，也不出现在刷新与浏览结果中 |
| `WEBHOOK_URL` | 空 | 同步失败 Webhook 通知 |
| `RATE_LIMIT_REQUESTS_PER_MINUTE` | `600` | 每客户端 IP 的进程内滑动窗口限流 |
| `LOG_LEVEL` / `DB_PATH` / `CORS_ORIGINS` | INFO / `data/sync.db` / `*` | 常规配置；`DB_PATH` 仅在 SQLite 模式（未设置 `DATABASE_URL`）下作为数据库文件路径 |
| `DATABASE_URL` | 空 | 空 = 使用 `DB_PATH` 的 SQLite；设置 PostgreSQL DSN 即切换 PostgreSQL（如 `postgresql://mirrorx:password@postgres:5432/mirrorx`；`postgres://`/`postgresql://` 自动使用 psycopg 3 驱动） |
| `DATABASE_POOL_SIZE` / `DATABASE_MAX_OVERFLOW` / `DATABASE_POOL_TIMEOUT` / `DATABASE_POOL_RECYCLE` / `DATABASE_CONNECT_TIMEOUT` | `5` / `10` / `30` / `1800` / `10` | PostgreSQL 连接池大小、溢出连接数、获取连接超时（秒）、连接回收秒数与连接超时（秒）；SQLite 模式忽略 |
| `STATE_DIR` | `data` | 模型任务临时配置/本地日志目录（与数据库后端无关；容器中通常是 `/app/data`，建议持久化或可写） |
| `ANNOUNCEMENT_PATH` | 空 | 可选 Markdown 公告/教程文件路径（容器内路径；推荐挂载目录，见下方「公告文件挂载」）。每次请求直接读取容器内文件，不做进程内缓存；配置且文件可读时，顶栏显示「公告」按钮，弹窗用 Markdown 渲染（支持 GFM 表格/任务列表/代码块，原始 HTML 不执行）；为空、缺失或超过 2MB 时不显示 |
| `MODEL_ROOT` | 空（禁用） | 本地模型库根目录；需可读，下载任务还需可写。生产建议挂载到 `/mnt/model` |
| `MODEL_HF_ENDPOINT` / `MODEL_HF_FALLBACK_ENDPOINTS` / `MODEL_MODELSCOPE_ENDPOINT` | 空（官方端点） | **模型下载**的上游端点 / 镜像回退端点；未设置下方发现专用端点时，在线发现会回落到这些值（保持兼容）。`MODEL_HF_FALLBACK_ENDPOINTS=none` 可显式关闭回退 |
| `MODEL_HF_DISCOVERY_ENDPOINT` / `MODEL_MODELSCOPE_DISCOVERY_ENDPOINT` | 空 | 在线热榜/搜索专用端点，与下载端点分开配置；为空时回落下载端点配置。HF 支持逗号分隔多个发现端点并并发择优；可让“内网镜像下载 + 官方站发现”同时成立。若发现接口返回 401/403，错误会提示该端点可能是不支持发现 API 的镜像站，而不是让用户去找 Token。内部/集群内发现端点若经企业 HTTP 代理访问，请在 `NO_PROXY` 中使用完全限定域名（如 `ms-router.namespace.svc.cluster.local`） |
| `MODEL_HF_DISABLE_XET` | `true` | 默认禁用 `huggingface_hub` 1.x 的 Xet 下载协议（下游进程设置 `HF_HUB_DISABLE_XET=1`），适配不支持 Xet 的 HF 镜像（如 hf-mirror.com）；仅当上游明确支持 Xet 时才设为 `false`。下载错误若检测到 Xet 会给出对应提示 |
| `MODEL_DOWNLOAD_CONCURRENCY` / `MODEL_VERIFY_CONCURRENCY` | `2` / `1` | 模型下载、完整性校验各自独立并发槽位 |
| `MODEL_DISCOVERY_CACHE_TTL` / `MODEL_DISCOVERY_TIMEOUT` / `MODEL_INTEGRITY_TIMEOUT` | `300` / `8` / `20` | 发现缓存 TTL（秒）、发现与校验的上游超时（秒） |
| `IMAGE_STORE_PATH` | `data/image-store` | 离线镜像包导出存储目录（OCI layout / exports / sidecar）；留空则禁用导出 |
| `IMAGE_BUNDLE_CONCURRENCY` / `IMAGE_SYNC_CONCURRENCY` | `1` / `3` | 离线导出并发 / 镜像同步并发槽位（默认与原 3 并发保持一致） |

完整列表见 [`backend/app/config.py`](backend/app/config.py)；网络路径调优
（hostAliases、出口代理）见 [`docs/RELIABILITY.md`](docs/RELIABILITY.md)。

### 模型下载日志

- **进度心跳**：下载进度在百分比跨越 10% 里程碑之外，至少每 10 秒输出一条（慢链路也会稳定显示进度/字节数）；上游元数据到达后输出「开始下载 N 个文件」，每个新完成的文件输出文件名、大小与耗时。
- **worker 原始日志**：SDK 的 stderr 仍在 `STATE_DIR/logs/model-<task_id>.log`，新增 `GET /api/tasks/{task_id}/logs/file` 直接下载该文件（文本附件，`mirrorx-task-<id>-worker.log`）；模型下载任务详情 Drawer 的日志面板提供「下载日志」按钮。普通执行输出仍通过 `GET /api/tasks/{task_id}/logs` / SSE 获取。
- **日志持久化失败可见**：运行日志镜像写入数据库失败不再静默，会打印 warning；失败次数计入任务 `result.log_persistence_failures` 并附带 `result.log_warning` 提醒日志可能不完整。

### 离线镜像包导出 TLS

- 镜像搜索的「离线导出」面板新增「校验 TLS 证书」开关；默认值：受管 registry 跟随 `/api/registries` 的 `tls_verify`，未配置的主机按本地/私网/单标签名默认关闭、公网默认开启。切换开关会清空旧架构列表并自动按新设置重新探测。
- 架构探测 `GET /api/images/bundle-platforms` 与导出 `POST /api/images/bundles/export` 都使用该开关的 `tls_verify`；导出的任务记录 `src_tls_verify` / `dest_tls_verify` 反映实际值（不再恒为 `true`）。
- 探测架构或导出遇到 `x509:` / 证书不受信任错误时，错误信息会提示该 registry 可能使用自签证书，可在导出选项中关闭 TLS 校验（`tls_verify=false`）后重试。关闭校验仅建议在受信网络或自签环境使用。

### 公告文件挂载（Kubernetes）

公告接口每次请求都会重新读取 `ANNOUNCEMENT_PATH`，但 **`hostPath: type: File` 单文件 bind mount + NFS 时，宿主机侧更新文件后容器内可能因 NFS 属性缓存仍看到旧内容**（这是挂载层行为，不是接口缓存）。这种挂载方式下更新公告后需要 `kubectl rollout restart deployment/mirrorx -n mirrorx`。

推荐把公告文件放进 ConfigMap 并**挂载目录**（kubelet 会以原子符号链接更新，仍可能有分钟级延迟）：

```bash
kubectl create configmap mirrorx-announcement -n mirrorx \
  --from-file=announcement.md=docs/ANNOUNCEMENT.md
```

在 Deployment 的 `env` 中使用 `ANNOUNCEMENT_PATH=/app/announcement/announcement.md`，并添加目录挂载：

```yaml
volumeMounts:
- name: announcement
  mountPath: /app/announcement
  readOnly: true
volumes:
- name: announcement
  configMap:
    name: mirrorx-announcement
    items:
    - key: announcement.md
      path: announcement.md
```

`k8s/allinone-deployment.yaml` 中已预留对应的注释示例；不要用 `hostPath: type: File` 直接挂载 NFS 上的单个公告文件。

镜像搜索来源包括：官方目录搜索（Docker Hub / Quay / GHCR）、**1ms 镜像搜索**、**轩辕镜像搜索**
（两者的 Docker Search 兼容 `/v1/search` 接口）、**渡渡鸟同步站**（`docker.aityp.com` 公共缓存索引 API）
以及自定义 Registry v2 目录。API 默认按规范引用跨来源去重；Web 端一次请求全部来源
（`page=1&page_size=50&dedupe=false`），在「全部来源」标签中对已加载结果去重，单独来源标签保留
该来源自己的结果，切换标签不会再次请求后端，也没有分页。代理搜索在官方 Docker Hub 接口
不可达时仍可提供结果。`gh-proxy.com/docker` 只提供拉取路径前缀代理，没有搜索接口，因此未作为搜索源。

默认下载/探测镜像源包含 1ms、DaoCloud、gh-proxy 主站 / v4 / v6 / CDN（Docker Hub）、
南京大学 / DaoCloud（GHCR、Quay）。
轩辕镜像（`docker.xuanyuan.me`）的下载接口目前返回 403，已从默认下载/探测镜像源中移除，
但**默认搜索源仍保留「轩辕镜像搜索」**（搜索主机 `docker.xuanyuan.run`）。如仍希望把轩辕
作为下载镜像源，可通过 `IMAGE_SEARCH_MIRRORS` 自定义显式加入；从 `GET /api/images/availability`
和 `/api/images/sources` 的 `mirrors` 列表中不会再看到默认的轩辕下载源。

`docker.1panel.top` 实测匿名请求返回上游 Docker Hub 的 `TOOMANYREQUESTS`（HTTP 429，未登录拉取限流），
因此未加入默认镜像源；账号有可用额度时可通过 `IMAGE_SEARCH_MIRRORS` 自行显式加入。
带路径前缀的代理（例如 `gh-proxy.org/docker/nginx:latest`）在自定义配置中使用 `"prefix": "docker"`，
生成的拉取引用为 `gh-proxy.org/docker/library/nginx:latest`；可用性探测和标签请求也会自动带上该前缀。
四个 gh-proxy 默认源标记为 `"auto_select": false`（可用性列表显示「手动」），
自动选择源不会选它们；自动选择仅考虑 `auto_select != false` 且 manifest 校验通过的可用源，按延迟选择最快的安全源。

未实现搜索接口的代理站仍可用于**镜像源可用性探测**：选中镜像和标签后，MirrorX 并发发起 manifest
GET 探测并校验响应是有效的 JSON manifest/index（HTTP 200 但返回 HTML 的代理会被标记为检测失败，不会自动选中），展示官方源与已配置代理站的可用性和延迟。内置代理站列表会随公共站点变化而调整；
代理站由服务端环境变量配置（不接受 API 传入任意地址，避免 SSRF），可通过 `IMAGE_SEARCH_MIRRORS`
覆盖为自己的稳定代理站并可选开启代理搜索，例如：

```bash
# 空=内置列表；none=关闭代理站探测；JSON 数组=完全自定义
export IMAGE_SEARCH_MIRRORS='[{"id":"my-hub","name":"内部 Docker Hub 代理","upstream":"dockerhub","registry":"mirror.internal:5000","search":true,"search_registry":"search.internal:5000","search_name":"内部镜像搜索"}]'
# 路径前缀代理示例（gh-proxy.org 主站/v4/v6/CDN 已内置，可按需自定义）
export IMAGE_SEARCH_MIRRORS='[{"id":"my-gh-proxy","name":"My gh-proxy","upstream":"dockerhub","registry":"gh-proxy.org","prefix":"docker"}]'
# 额外的可搜索 Registry v2（如 Harbor）；凭据从 REGISTRY_AUTH_FILE 读取
export IMAGE_SEARCH_REGISTRIES='[{"id":"harbor","name":"内部 Harbor","registry":"harbor.example.com","tls_verify":true}]'
```

`upstream` 仅支持 `dockerhub`、`quay`、`ghcr`；镜像站探测会并发请求官方源与该 upstream 下的全部
代理站。标签列表通过 Registry v2 / Docker Hub 标签 API 分页拉取到完整（最多 3000 个），
前端可滚动查看与筛选全部已加载标签。接口与自动化语义见 [`frontend/public/llms-full.txt`](frontend/public/llms-full.txt) 的
“Image search and mirror probing” 一节。

### 内网 / 自签名证书环境

这些公开镜像站与目录接口默认都走 **HTTPS**（不是 HTTP）；直接改成 HTTP 通常会被重定向回 HTTPS 或失败。
如果内网通过代理网关访问公网并出现
`CERTIFICATE_VERIFY_FAILED: self-signed certificate`，通常是代理替换了证书或使用了企业自签 CA：

1. **推荐**：把企业的根 CA 证书挂载进容器，并通过 `SSL_CERT_FILE=/etc/ssl/certs/corporate-ca.crt`
   指定（或安装到系统信任库）；aiohttp 的证书校验会使用它。
2. **临时绕过**：设置 `IMAGE_SEARCH_TLS_VERIFY=false`，仅跳过镜像搜索/标签/可用性探测的证书校验；
   不会修改 skopeo 同步任务的 TLS 设置。生产环境应优先使用 CA。
3. **纯内网部署**：设置 `IMAGE_SEARCH_PUBLIC_SOURCES=false` 关闭 Docker Hub / Quay / GHCR / 渡渡鸟
   公网来源；内网镜像站若使用 HTTP，可在 `IMAGE_SEARCH_MIRRORS` / `IMAGE_SEARCH_REGISTRIES` 中
   设置 `"scheme": "http"`（Docker Hub 镜像站可加 `"search": true` 使用其 `/v1/search` 代理搜索）。
   关闭公网来源后，如未配置任何代理搜索或自定义 Registry，搜索接口会返回 `IMAGE_SEARCH_NO_SOURCES`。

```bash
# 纯内网示例：只使用内部 Docker Hub 代理（HTTP）及其搜索接口 + 内部 Harbor
export IMAGE_SEARCH_PUBLIC_SOURCES=false
# 仅当内网 HTTPS 镜像站使用自签证书且无法安装 CA 时才建议关闭
export IMAGE_SEARCH_TLS_VERIFY=false
export IMAGE_SEARCH_MIRRORS='[{"id":"intranet-hub","name":"内网 Docker 代理","upstream":"dockerhub","registry":"mirror.intranet:5000","scheme":"http","search":true,"search_registry":"search.intranet:5000","search_name":"内网镜像搜索"}]'
export IMAGE_SEARCH_REGISTRIES='[{"id":"harbor","name":"内网 Harbor","registry":"harbor.intranet","scheme":"http"}]'
```

## 开发

以下命令从仓库根目录开始执行。Windows 可在根目录运行 `start.bat`（后端 `:8000`、前端 `:3000`），
`stop.bat` 停止两者；实际镜像同步仍需 Linux/WSL 中可用的 skopeo。

```bash
# 后端（Python 3.11+）
cd backend
pip install -r requirements.txt -r requirements-dev.txt
python -m uvicorn app.main:app --reload  # :8000
python -m pytest tests/ -v               # 398 用例：in-memory SQLite，mock skopeo/scheduler/上游模型 SDK

# 默认 full 镜像会安装模型 SDK；本地开发若要跑真实模型下载/校验可额外安装：
# pip install -r requirements-models.txt

# 前端（另一个终端，从仓库根目录进入；Node 20+，React 19 + Tailwind v4 + shadcn/ui）
cd frontend
npm ci
npm run dev                         # :3000，/api 代理到 :8000
npm run typecheck && npm run build  # tsc 先行，类型错误即构建失败
npx playwright test                 # 61 passed / 9 skipped：制品台 9 条 + 上游其余 52 条；9 条旧弹窗内镜像搜索用例已随入口迁移退役，API 全 mock
```

架构规则与敏感区域说明见 [`AGENTS.md`](AGENTS.md)；文档入口见 [`docs/README.md`](docs/README.md)。

## CI / 发版

- **CI 门禁**：所有 PR 与 main 直推自动跑 backend pytest、frontend typecheck/build/Playwright
- **发版**：`git tag v1.1.0 && git push ucm-system v1.1.0` → x86_64（`ubuntu-latest`）与
  arm64（`ubuntu-24.04-arm` 原生 runner）并行构建 → GHCR 多架构 manifest
  （`ghcr.io/ucm-system/mirrorx:v1.1.0` + `:latest`）

## 文档

- [`docs/README.md`](docs/README.md) — 文档导航与当前/历史资料边界
- [`docs/DESIGN.md`](docs/DESIGN.md) — 系统设计（选型、架构、数据模型、API）
- [`docs/RELIABILITY.md`](docs/RELIABILITY.md) — 可靠性加固记录与慢链接调优
- [`docs/requirements.md`](docs/requirements.md) — 历史需求基线（非当前实现规范）
- [`frontend/public/llms.txt`](frontend/public/llms.txt) — Agent 短导航
- [`frontend/public/llms-full.txt`](frontend/public/llms-full.txt) — 唯一完整 Agent/API 操作指南
- [`docs/ARTIFACT_HUB_DESIGN.md`](docs/ARTIFACT_HUB_DESIGN.md) — 统一制品平台设计与边界（镜像摆渡兼容、离线镜像包仅导出、模型域）
- [`docs/prototype/`](docs/prototype/) — 可点击视觉原型与验收截图（生产实现复用其视觉语言，不含导入/推送）
- [`examples/`](examples/) — curl 与本地启停脚本示例
