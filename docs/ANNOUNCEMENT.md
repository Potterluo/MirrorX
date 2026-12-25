# MirrorX 使用说明

欢迎使用 MirrorX。镜像同步、离线包导出和模型下载都在「摆渡任务」里执行，可以在任务台账查看进度和日志。

## 镜像

- **镜像搜索**：搜索 Docker Hub、Quay、GHCR 等来源；选中镜像后可导出离线包或创建同步任务。
- **Registry 浏览**：只显示 `MANAGED_REGISTRIES` 中配置的 Registry。点「刷新目录」读取镜像；点「导出离线包」可直接导出，不需要先同步。
- **本地镜像包**：导出完成后在这里下载 tar 和 sidecar。

## 模型

- **在线搜索**：查找 Hugging Face、ModelScope 模型，点击「下载到模型库」开始下载。
- **热榜**：查看两个平台的热门模型。
- **本地模型库**：查看已下载的模型、绑定上游清单并校验完整性。

## 修改这则公告

管理员可以把 `ANNOUNCEMENT_PATH` 指向任意 Markdown 文件，例如：

```env
ANNOUNCEMENT_PATH=/app/announcement.md
```

保存后刷新页面即可看到新内容。支持标题、列表、代码块、表格、链接等常用 Markdown 语法；原始 HTML 不会被执行。
