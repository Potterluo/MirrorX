(() => {
  "use strict";

  /* ────────────────────────────────────────────────────────────
     MirrorX unified artifact console · interactive prototype
     All data is mocked. No network calls; state lives in memory.
     ──────────────────────────────────────────────────────────── */

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const view = $("#view");
  const overlay = $("#overlay");
  const searchInput = $("#global-search");
  const toastRoot = $("#toast-root");
  const themeToggle = $("#theme-toggle");
  const primaryBtn = $("#primary-action");

  const esc = (value) =>
    String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");

  const ICONS = {
    search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/>',
    moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
    play: '<path d="m8 5 11 7-11 7V5Z"/>',
    pause: '<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>',
    download: '<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>',
    upload: '<path d="M12 16V4M7 9l5-5 5 5M5 21h14"/>',
    shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>',
    "shield-check": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><path d="m9 12 2 2 4-4"/>',
    refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>',
    copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    alert: '<path d="M12 9v4M12 17h.01M10.3 3.9 2.6 17.1A2 2 0 0 0 4.3 20h15.4a2 2 0 0 0 1.7-2.9L13.7 3.9a2 2 0 0 0-3.4 0Z"/>',
    "arrow-right": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "chevron-down": '<path d="m6 9 6 6 6-6"/>',
    terminal: '<path d="m5 7 5 5-5 5M12 17h7"/>',
    edit: '<path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4Z"/>',
    trash: '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v5M14 11v5"/>',
    folder: '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
    file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6"/>',
    box: '<path d="m21 8-9-5-9 5 9 5 9-5ZM3 8v8l9 5 9-5V8M12 13v8"/>',
    server: '<rect x="4" y="4" width="16" height="6" rx="2"/><rect x="4" y="14" width="16" height="6" rx="2"/><path d="M8 7h.01M8 17h.01"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    external: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    sparkles: '<path d="m12 3 1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8L12 3ZM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16Z"/>',
    layers: '<path d="m12 2 9 5-9 5-9-5 9-5ZM3 12l9 5 9-5M3 17l9 5 9-5"/>',
  };

  function icon(name, size = 15, extra = "") {
    const path = ICONS[name] || ICONS.box;
    return `<svg class="ic ${extra}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
  }

  /* ── domain metadata ────────────────────────────────────────── */

  const PROVIDERS = {
    huggingface: { label: "Hugging Face", short: "HF", icon: "huggingface.svg" },
    modelscope: { label: "ModelScope", short: "MS", icon: "modelscope.svg" },
  };

  const KIND_META = {
    image_sync: { label: "镜像同步", tone: "blue" },
    image_repo_sync: { label: "仓库同步", tone: "violet" },
    image_bundle_export: { label: "离线导出", tone: "amber" },
    image_bundle_import: { label: "离线导入", tone: "amber" },
    image_bundle_push: { label: "镜像推送", tone: "blue" },
    model_pull: { label: "模型下载", tone: "green" },
    model_verify: { label: "完整性校验", tone: "violet" },
  };

  const TASK_STATUS = {
    running: { label: "执行中", tone: "info" },
    queued: { label: "排队中", tone: "warning" },
    success: { label: "成功", tone: "success" },
    failed: { label: "失败", tone: "danger" },
    cancelled: { label: "已取消", tone: "muted" },
  };

  const MODEL_STATUS = {
    consistent: { label: "一致", tone: "success", cls: "is-success" },
    upstream_changed: { label: "上游已更新", tone: "warning", cls: "is-warning" },
    mismatch: { label: "存在差异", tone: "danger", cls: "is-danger" },
    pending: { label: "待校验", tone: "muted", cls: "is-muted" },
    unbound: { label: "未绑定上游", tone: "muted", cls: "is-muted" },
    verifying: { label: "校验中", tone: "info", cls: "is-info" },
  };

  const DEFAULT_FILES = (model) => [
    { name: "config.json", size: "2.4 KB", kind: "json" },
    { name: `${model.name.toLowerCase().replaceAll(" ", "-")}.safetensors`, size: "—", kind: "weights" },
    { name: "tokenizer.json", size: "7.0 MB", kind: "json" },
    { name: "tokenizer_config.json", size: "1.4 KB", kind: "json" },
    { name: "README.md", size: "18.2 KB", kind: "doc" },
  ];

  const MODELS = [
    {
      id: "qwen3-8b",
      name: "Qwen3-8B",
      family: "Qwen",
      repo: "Qwen/Qwen3-8B",
      kind: "模型权重",
      formats: ["原生精度", "Safetensors"],
      sizeLabel: "16.4 GB",
      files: 17,
      updated: "2 小时前",
      path: "/mnt/model/Qwen3-8B",
      manifest: { provider: "huggingface", repo: "Qwen/Qwen3-8B", revision: "main", commit: "9a1f4c2e7b3d", fileCount: 17, totalLabel: "16.4 GB", generatedAt: "今天 11:20", source: "download" },
      lastCheck: { status: "consistent", checkedAt: "今天 11:24", verified: 17, expected: 17, missing: 0, extra: 0, modified: 0, size_mismatch: 0, unreadable: 0, commitChanged: false },
      issues: [],
      config: [["模型架构", "Qwen3ForCausalLM"], ["权重精度", "bfloat16"], ["上下文长度", "32,768"], ["词表大小", "151,936"], ["层数", "36"], ["隐藏维度", "4,096"]],
      fileList: [
        { name: "config.json", size: "2.4 KB" },
        { name: "model-00001-of-00004.safetensors", size: "4.1 GB" },
        { name: "model.safetensors.index.json", size: "24.0 KB" },
        { name: "tokenizer.json", size: "7.0 MB" },
        { name: "README.md", size: "18.2 KB" },
      ],
    },
    {
      id: "deepseek-v32",
      name: "DeepSeek-V3.2",
      family: "DeepSeek",
      repo: "deepseek-ai/DeepSeek-V3.2",
      kind: "模型权重",
      formats: ["FP8", "Safetensors"],
      sizeLabel: "685 GB",
      files: 92,
      updated: "昨天",
      path: "/mnt/model/DeepSeek-V3.2",
      manifest: { provider: "huggingface", repo: "deepseek-ai/DeepSeek-V3.2", revision: "main", commit: "2c8b7d1a4e91", fileCount: 92, totalLabel: "685 GB", generatedAt: "3 天前", source: "download" },
      lastCheck: { status: "upstream_changed", checkedAt: "昨天 16:40", verified: 92, expected: 92, missing: 0, extra: 0, modified: 0, size_mismatch: 0, unreadable: 0, commitChanged: true, manifestCommit: "2c8b7d1a4e91", upstreamCommit: "7e4a91c0d2b8" },
      issues: [],
      config: [["模型架构", "DeepseekV3ForCausalLM"], ["权重精度", "FP8"], ["上下文长度", "163,840"], ["词表大小", "129,280"], ["层数", "61"], ["隐藏维度", "7,168"]],
      fileList: [
        { name: "config.json", size: "3.1 KB" },
        { name: "model-00001-of-00032.safetensors", size: "23.8 GB" },
        { name: "model.safetensors.index.json", size: "42.0 KB" },
        { name: "tokenizer.json", size: "13.4 MB" },
        { name: "README.md", size: "28.7 KB" },
      ],
    },
    {
      id: "glm-46",
      name: "GLM-4.6",
      family: "GLM",
      repo: "zai-org/GLM-4.6",
      kind: "模型权重",
      formats: ["原生精度", "W8A8"],
      sizeLabel: "355 GB",
      files: 64,
      updated: "3 天前",
      path: "/mnt/model/GLM-4.6",
      manifest: null,
      lastCheck: null,
      issues: [],
      config: [["模型架构", "Glm4MoeForCausalLM"], ["权重精度", "bfloat16"], ["上下文长度", "200,000"], ["词表大小", "151,552"], ["层数", "60"], ["隐藏维度", "6,144"]],
      fileList: [
        { name: "config.json", size: "2.7 KB" },
        { name: "model-00001-of-00016.safetensors", size: "24.0 GB" },
        { name: "tokenizer.json", size: "7.6 MB" },
        { name: "README.md", size: "21.4 KB" },
      ],
    },
    {
      id: "llama-33-70b",
      name: "Llama-3.3-70B-Instruct",
      family: "Llama",
      repo: "LLM-Research/Llama-3.3-70B-Instruct",
      kind: "模型权重",
      formats: ["原生精度", "GGUF"],
      sizeLabel: "141 GB",
      files: 18,
      updated: "5 天前",
      path: "/mnt/model/Llama-3.3-70B-Instruct",
      manifest: { provider: "modelscope", repo: "LLM-Research/Llama-3.3-70B-Instruct", revision: "master", commit: "c40d5e7a91f2", fileCount: 18, totalLabel: "141 GB", generatedAt: "5 天前", source: "bind" },
      lastCheck: null,
      issues: [],
      config: [["模型架构", "LlamaForCausalLM"], ["权重精度", "bfloat16"], ["上下文长度", "131,072"], ["词表大小", "128,256"], ["层数", "80"], ["隐藏维度", "8,192"]],
      fileList: [
        { name: "config.json", size: "1.5 KB" },
        { name: "model-00001-of-00004.safetensors", size: "35.2 GB" },
        { name: "tokenizer.json", size: "9.1 MB" },
        { name: "README.md", size: "14.8 KB" },
      ],
    },
    {
      id: "kimi-k2",
      name: "Kimi-K2-Instruct",
      family: "Kimi",
      repo: "moonshotai/Kimi-K2-Instruct",
      kind: "模型权重",
      formats: ["W4A8", "原生精度"],
      sizeLabel: "1.0 TB",
      files: 126,
      updated: "1 周前",
      path: "/mnt/model/Kimi-K2-Instruct",
      manifest: { provider: "huggingface", repo: "moonshotai/Kimi-K2-Instruct", revision: "main", commit: "8b7d0f3c92a1", fileCount: 126, totalLabel: "1.0 TB", generatedAt: "1 周前", source: "download" },
      lastCheck: { status: "mismatch", checkedAt: "今天 09:12", verified: 123, expected: 126, missing: 1, extra: 1, modified: 1, size_mismatch: 0, unreadable: 0, commitChanged: false },
      issues: [
        { type: "missing", path: "model-00004-of-00009.safetensors", detail: "上游 16.0 GB · 本地缺失" },
        { type: "modified", path: "config.json", detail: "上游 3f9c1a…0b2e · 本地 d72e0b…9a4c" },
        { type: "extra", path: "README.old.md", detail: "本地 1.2 KB" },
      ],
      config: [["模型架构", "DeepseekV3ForCausalLM"], ["权重精度", "int4"], ["上下文长度", "131,072"], ["词表大小", "160,000"], ["层数", "61"], ["隐藏维度", "7,168"]],
      fileList: [
        { name: "config.json", size: "3.0 KB" },
        { name: "model-00001-of-00009.safetensors", size: "118 GB" },
        { name: "model-00004-of-00009.safetensors", size: "—" },
        { name: "tokenizer.json", size: "15.2 MB" },
        { name: "README.old.md", size: "1.2 KB" },
      ],
    },
    {
      id: "tiny-random-bert",
      name: "tiny-random-bert",
      family: "其他",
      repo: "sqlhuman/tiny-random-bert",
      kind: "模型权重",
      formats: ["原生精度", "Safetensors"],
      sizeLabel: "367 KB",
      files: 6,
      updated: "今天 11:02",
      path: "/mnt/model/tiny-random-bert",
      manifest: { provider: "modelscope", repo: "sqlhuman/tiny-random-bert", revision: "master", commit: "92f3e0e74da3", fileCount: 6, totalLabel: "367 KB", generatedAt: "今天 11:02", source: "download" },
      lastCheck: { status: "consistent", checkedAt: "今天 11:05", verified: 6, expected: 6, missing: 0, extra: 0, modified: 0, size_mismatch: 0, unreadable: 0, commitChanged: false },
      issues: [],
      config: [["模型架构", "BertModel"], ["权重精度", "float32"], ["上下文长度", "512"], ["词表大小", "1,124"], ["层数", "5"], ["隐藏维度", "128"]],
      fileList: [
        { name: "config.json", size: "623 B" },
        { name: "model_state.pdparams", size: "359 KB" },
        { name: "tokenizer_config.json", size: "598 B" },
        { name: "vocab.txt", size: "4.4 KB" },
        { name: "README.md", size: "1.9 KB" },
      ],
    },
  ];

  const HOT_HF = [
    { name: "Qwen3-8B", repo: "Qwen/Qwen3-8B", author: "Qwen", task: "文本生成", downloads: 2100000, likes: 12400, updatedDays: 1 },
    { name: "DeepSeek-V3.2", repo: "deepseek-ai/DeepSeek-V3.2", author: "deepseek-ai", task: "文本生成", downloads: 1800000, likes: 9800, updatedDays: 2 },
    { name: "GLM-4.6", repo: "zai-org/GLM-4.6", author: "zai-org", task: "文本生成", downloads: 1400000, likes: 8100, updatedDays: 3 },
    { name: "Llama-3.3-70B-Instruct", repo: "meta-llama/Llama-3.3-70B-Instruct", author: "meta-llama", task: "文本生成", downloads: 1100000, likes: 7600, updatedDays: 5 },
    { name: "Kimi-K2-Instruct", repo: "moonshotai/Kimi-K2-Instruct", author: "moonshotai", task: "文本生成", downloads: 900000, likes: 6200, updatedDays: 2 },
    { name: "MiniMax-M2", repo: "MiniMaxAI/MiniMax-M2", author: "MiniMaxAI", task: "文本生成", downloads: 820000, likes: 5100, updatedDays: 4 },
    { name: "Hunyuan-A13B-Instruct", repo: "tencent/Hunyuan-A13B-Instruct", author: "tencent", task: "文本生成", downloads: 760000, likes: 4300, updatedDays: 6 },
    { name: "gemma-3-27b-it", repo: "google/gemma-3-27b-it", author: "google", task: "多模态", downloads: 640000, likes: 3900, updatedDays: 7 },
    { name: "Mistral-Large-Instruct-2411", repo: "mistralai/Mistral-Large-Instruct-2411", author: "mistralai", task: "文本生成", downloads: 520000, likes: 3100, updatedDays: 9 },
    { name: "gpt-oss-120b", repo: "openai/gpt-oss-120b", author: "openai", task: "文本生成", downloads: 480000, likes: 2900, updatedDays: 3 },
  ];

  const HOT_MS = [
    { name: "DeepSeek-V3.2", repo: "DeepSeek-AI/DeepSeek-V3.2", author: "DeepSeek-AI", task: "文本生成", downloads: 1600000, likes: 11000, updatedDays: 1 },
    { name: "Qwen3-8B", repo: "Qwen/Qwen3-8B", author: "Qwen", task: "文本生成", downloads: 1200000, likes: 8300, updatedDays: 2 },
    { name: "GLM-4.6", repo: "ZhipuAI/GLM-4.6", author: "ZhipuAI", task: "文本生成", downloads: 980000, likes: 6700, updatedDays: 3 },
    { name: "Kimi-K2-Instruct", repo: "moonshotai/Kimi-K2-Instruct", author: "moonshotai", task: "文本生成", downloads: 720000, likes: 4900, updatedDays: 2 },
    { name: "MiniMax-M2", repo: "MiniMaxAI/MiniMax-M2", author: "MiniMaxAI", task: "文本生成", downloads: 610000, likes: 4100, updatedDays: 5 },
    { name: "Hunyuan-A13B-Instruct", repo: "Tencent-Hunyuan/Hunyuan-A13B-Instruct", author: "Tencent-Hunyuan", task: "文本生成", downloads: 480000, likes: 3200, updatedDays: 4 },
    { name: "Qwen3-4B", repo: "Qwen/Qwen3-4B", author: "Qwen", task: "文本生成", downloads: 430000, likes: 3600, updatedDays: 6 },
    { name: "DeepSeek-R1-Distill-Qwen-7B", repo: "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B", author: "deepseek-ai", task: "文本生成", downloads: 390000, likes: 2800, updatedDays: 10 },
    { name: "Mistral-Small-3.1-24B", repo: "mistralai/Mistral-Small-3.1-24B", author: "mistralai", task: "文本生成", downloads: 320000, likes: 2100, updatedDays: 12 },
    { name: "gemma-3-27b-it", repo: "google/gemma-3-27b-it", author: "google", task: "多模态", downloads: 280000, likes: 1900, updatedDays: 8 },
  ];

  const REGISTRIES = [
    { id: "docker.io", label: "docker.io", online: true, count: 6 },
    { id: "quay.io", label: "quay.io", online: true, count: 3 },
    { id: "harbor.local", label: "harbor.local", online: true, count: 3 },
    { id: "ghcr.io", label: "ghcr.io", online: false, count: 0 },
  ];

  const REGISTRY_IMAGES = [
    { registry: "docker.io", repo: "library/nginx", tag: "latest", digest: "sha256:4f1d1a7c…a9c2", platforms: ["linux/amd64", "linux/arm64"], size: "186 MB", updated: "2 天前" },
    { registry: "docker.io", repo: "library/nginx", tag: "1.27-alpine", digest: "sha256:7b2c0e91…3d8a", platforms: ["linux/amd64", "linux/arm64"], size: "48 MB", updated: "5 天前" },
    { registry: "docker.io", repo: "library/postgres", tag: "16", digest: "sha256:6a90f33c…c1e4", platforms: ["linux/amd64", "linux/arm64"], size: "432 MB", updated: "1 周前" },
    { registry: "docker.io", repo: "library/redis", tag: "7-alpine", digest: "sha256:4d2f9a18…b7c0", platforms: ["linux/amd64", "linux/arm64"], size: "41 MB", updated: "4 天前" },
    { registry: "docker.io", repo: "library/python", tag: "3.12-slim", digest: "sha256:9e3c1b40…2f6a", platforms: ["linux/amd64", "linux/arm64"], size: "130 MB", updated: "6 天前" },
    { registry: "docker.io", repo: "library/ubuntu", tag: "22.04", digest: "sha256:2a7c9e15…6d4b", platforms: ["linux/amd64", "linux/arm64"], size: "78 MB", updated: "2 周前" },
    { registry: "quay.io", repo: "ascend/vllm-ascend", tag: "v0.9.2", digest: "sha256:8c1f0e7a…4b93", platforms: ["linux/amd64", "linux/arm64"], size: "8.4 GB", updated: "3 天前" },
    { registry: "quay.io", repo: "ascend/vllm-ascend", tag: "latest", digest: "sha256:1f7a3d6c…e2b8", platforms: ["linux/amd64", "linux/arm64"], size: "8.5 GB", updated: "1 天前" },
    { registry: "quay.io", repo: "ascend/cann", tag: "8.0.0", digest: "sha256:5e0c2a91…9f7d", platforms: ["linux/amd64", "linux/arm64"], size: "2.1 GB", updated: "1 周前" },
    { registry: "harbor.local", repo: "base/ubuntu", tag: "22.04", digest: "sha256:2a7c9e15…6d4b", platforms: ["linux/amd64", "linux/arm64"], size: "78 MB", updated: "2 周前" },
    { registry: "harbor.local", repo: "ascend/vllm-ascend", tag: "v0.9.1", digest: "sha256:6b8d1f04…c3a7", platforms: ["linux/amd64", "linux/arm64"], size: "8.1 GB", updated: "2 周前" },
    { registry: "harbor.local", repo: "mirror/nginx", tag: "latest", digest: "sha256:4f1d1a7c…a9c2", platforms: ["linux/amd64", "linux/arm64"], size: "186 MB", updated: "2 天前" },
  ];

  function mkTasks() {
    return [
      {
        id: 1171, kind: "model_verify", source: "Qwen/Qwen3-8B", target: "上游一致性校验", sub: "Hugging Face · main · 17 个文件", trigger: "手动", lastRun: "刚刚", status: "running",
        progress: { percent: 45, meta: "计算哈希 7/17 · 1.1 GB/s", eta: "约 45 秒" },
        logs: ["[mirrorx] 开始校验模型 Qwen/Qwen3-8B", "[mirrorx] 上游 revision=main commit=9a1f4c2e7b3d", "[mirrorx] 已读取本地隐藏清单 .mirrorx-integrity.json", "[mirrorx] 哈希中 model-00001-of-00004.safetensors 4.1 GB ✓", "[mirrorx] 哈希中 model-00002-of-00004.safetensors 4.1 GB ✓", "[mirrorx] 正在哈希 model-00003-of-00004.safetensors 4.1 GB … 45%"],
      },
      {
        id: 1170, kind: "model_pull", source: "hf-internal-testing/tiny-random-bert", target: "/mnt/model/tiny-random-bert-hf", sub: "Hugging Face · main · 下载完成后自动写清单", trigger: "单次", lastRun: "等待槽位", status: "queued",
        progress: { percent: 0, meta: "排队中 · 模型下载并发 1/2", eta: "" },
        logs: ["[mirrorx] 已创建模型下载任务", "[mirrorx] 等待模型下载队列槽位（1/2）", "[mirrorx] 目标 /mnt/model/tiny-random-bert-hf"],
      },
      {
        id: 1169, kind: "image_bundle_export", source: "docker.io/library/nginx:latest", target: "nginx-latest.tar", sub: "OCI layout · 多架构 amd64 / arm64", trigger: "单次", lastRun: "今天 10:12", status: "success",
        progress: { percent: 100, meta: "已导出 · 186 MB · sha256 校验通过", eta: "" },
        logs: ["[mirrorx] 拉取 docker.io/library/nginx:latest → OCI layout", "[mirrorx] 已复制 8 个 blob，保留原始 manifest digest", "[mirrorx] 导出 nginx-latest.tar (186 MB)", "[mirrorx] bundle.json 写入完成，tar sha256 校验通过"],
      },
      {
        id: 1168, kind: "image_sync", source: "docker.io/library/postgres:16", target: "harbor.local/base/postgres:16", sub: "源 / 目的 Registry 同步", trigger: "定时", lastRun: "今天 09:40", status: "failed",
        progress: { percent: 22, meta: "失败在复制 layer 2/9", eta: "" },
        error: "TLS handshake timeout（预检已通过，源站在复制层时超时）",
        logs: ["[mirrorx] 预检通过，开始复制 postgres:16", "[mirrorx] 复制 layer 1/9 完成", "[mirrorx] 复制 layer 2/9 … TLS handshake timeout", "[mirrorx] 第 1 次重试失败，第 2 次重试失败", "[mirrorx] 任务失败，保留已复制层以便重试"],
      },
      {
        id: 1167, kind: "image_repo_sync", source: "quay.io/ascend/vllm-ascend", target: "harbor.local/ascend", sub: "仓库级同步 · 已展开 3 个子任务", trigger: "仓库", lastRun: "今天 08:15", status: "success", children: "3/3 子任务",
        progress: { percent: 100, meta: "增量对比完成 · 新增 3 个标签", eta: "" },
        logs: ["[mirrorx] 发现源仓库 3 个缺失标签", "[mirrorx] 创建子任务：v0.9.2、latest、v0.9.1", "[mirrorx] 3 个子任务全部成功", "[mirrorx] 仓库同步完成"],
      },
      {
        id: 1166, kind: "image_sync", source: "quay.io/ascend/cann:8.0.0", target: "harbor.local/ascend/cann:8.0.0", sub: "源 / 目的 Registry 同步", trigger: "单次", lastRun: "正在执行", status: "running",
        progress: { percent: 31, meta: "复制 layer 2/6 · 640 MB/s", eta: "约 2 分 10 秒" },
        logs: ["[mirrorx] 预检通过，开始复制 cann:8.0.0", "[mirrorx] 复制 layer 1/6 完成 420 MB", "[mirrorx] 正在复制 layer 2/6 … 640 MB/s", "[mirrorx] 保留多架构 manifest，目标 harbor.local/ascend/cann:8.0.0"],
      },
      {
        id: 1165, kind: "image_bundle_import", source: "incoming/deepseek-r1-export.tar", target: "deepseek-r1:latest", sub: "OCI digest 校验通过 · 已标记可推送", trigger: "单次", lastRun: "昨天 18:21", status: "success",
        progress: { percent: 100, meta: "导入 9.8 GB · 校验通过", eta: "" },
        logs: ["[mirrorx] 读取离线包 incoming/deepseek-r1-export.tar", "[mirrorx] 校验 tar sha256 与 bundle.json", "[mirrorx] 校验 OCI manifest / 全部 blob digest 通过", "[mirrorx] 写入本地镜像仓，状态 ready"],
      },
      {
        id: 1164, kind: "model_pull", source: "sqlhuman/tiny-random-bert", target: "/mnt/model/tiny-random-bert", sub: "ModelScope · master · 自动写清单并登记模型库", trigger: "单次", lastRun: "昨天 17:03", status: "success",
        progress: { percent: 100, meta: "367 KB · 6 个文件 · 0.8 秒", eta: "" },
        logs: ["[mirrorx] 开始下载 sqlhuman/tiny-random-bert @ master", "[mirrorx] 元数据阶段完成：6 个文件 367 KB", "[mirrorx] 下载完成，写入 .mirrorx.json", "[mirrorx] 上游清单 .mirrorx-integrity.json 写入完成", "[mirrorx] 模型库索引已更新"],
      },
    ];
  }

  const BUNDLES = [
    { id: "nginx-latest", name: "nginx:latest", source: "docker.io/library/nginx:latest", digest: "sha256:4f1d1a7c…a9c2", digestFull: "sha256:4f1d1a7c9b2e5d0f8a6c3e1b7d4f2a8c0b9d6e3f5a1c7b2d4e8f0a6c3d9b1e7a9c2", platforms: ["linux/amd64", "linux/arm64"], size: "186 MB", state: "exported", createdAt: "今天 10:12", taskId: 1169, manifestDigest: "sha256:2f8c6d1e…7b4a", blobs: 8, exportPath: "/var/lib/mirrorx/images/exports/nginx-latest.tar" },
    { id: "vllm-ascend-092", name: "ascend/vllm-ascend:v0.9.2", source: "quay.io/ascend/vllm-ascend:v0.9.2", digest: "sha256:8c1f0e7a…4b93", digestFull: "sha256:8c1f0e7a2d6b4c9e1f5a7d3b0c8e6a2f4d9c1b7e5a3f0d8c6b2e4a1f9d7c3b5e4b93", platforms: ["linux/amd64", "linux/arm64"], size: "8.4 GB", state: "ready", createdAt: "今天 09:20", taskId: 1166, manifestDigest: "sha256:6a3b9e04…1c7d", blobs: 14 },
    { id: "deepseek-r1", name: "deepseek-r1:latest", source: "incoming/deepseek-r1-export.tar", digest: "sha256:9b4e2c7d…6f1a", digestFull: "sha256:9b4e2c7d1a3f5e8c0b6d2a4f7e9c1b3d5a8f0e2c4b6d9a1f3e5c7b0d2a4f6e9c6f1a", platforms: ["linux/amd64"], size: "9.8 GB", state: "imported", createdAt: "昨天 18:21", taskId: 1165, manifestDigest: "sha256:0d5c7a2e…8b92", blobs: 11 },
    { id: "python-slim", name: "python:3.12-slim", source: "docker.io/library/python:3.12-slim", digest: "sha256:9e3c1b40…2f6a", digestFull: "sha256:9e3c1b40c2a6f8d1e5b3a7c0f4d2e8b6a1c3f5d7e9b2a4c6f8d0e1b3a5c7f2f6a", platforms: ["linux/amd64", "linux/arm64"], size: "130 MB", state: "exported", createdAt: "昨天 14:05", taskId: 1169, manifestDigest: "sha256:b1f4e8a2…5c9d", blobs: 7, exportPath: "/var/lib/mirrorx/images/exports/python-3.12-slim.tar" },
  ];

  const nextTaskId = () => Math.max(0, ...tasks.map((task) => task.id)) + 1;

  let tasks = mkTasks();

  const state = {
    page: "tasks",
    tab: "",
    query: "",
    taskFilter: "all",
    bundleFilter: "all",
    registry: "docker.io",
    modelFamily: "all",
    modelStatus: "all",
    discoverProvider: "all",
    discoverSort: "downloads",
    drawer: null,
    modal: null,
    verifying: {},
    rebinding: {},
    bindForms: {},
    error: null,
  };

  function activeTab() {
    if (state.page === "models") return state.tab || "library";
    if (state.page === "images") return state.tab || "local";
    return "";
  }

  const DEFAULT_REVISION = (provider) => (provider === "huggingface" ? "main" : "master");
  const shortCommit = (value) => (value ? `${value.slice(0, 10)}…${value.slice(-4)}` : "—");
  const fmtCount = (value) => {
    if (value >= 1000000) return `${(value / 1000000).toFixed(1)}M`;
    if (value >= 1000) return `${(value / 1000).toFixed(1)}k`;
    return String(value);
  };

  /* ── shared view helpers ────────────────────────────────────── */

  function modelMark(model, size = "sm") {
    if (FAMILY_ICONS[model.family]) {
      return `<span class="model-mark ${size}"><img src="./assets/${esc(FAMILY_ICONS[model.family])}" alt="" /></span>`;
    }
    const letter = (model.name || "?").trim().charAt(0).toUpperCase();
    return `<span class="model-mark ${size}">${esc(letter)}</span>`;
  }

  const FAMILY_ICONS = {
    Qwen: "qwen.svg",
    DeepSeek: "deepseek.svg",
    GLM: "glm.svg",
    Llama: "llama.svg",
    Kimi: "kimi.svg",
    MiniMax: "minimax.svg",
    Hunyuan: "hunyuan.svg",
    Gemma: "gemma.svg",
    Mistral: "mistral.svg",
    OpenAI: "openai.svg",
    NVIDIA: "nvidia.svg",
    Step: "step.svg",
    Yi: "yi.svg",
  };

  function providerMark(provider) {
    const meta = PROVIDERS[provider] || PROVIDERS.huggingface;
    return `<span class="provider-mark-light"><img src="./assets/${meta.icon}" alt="" /></span>`;
  }

  function providerLabel(provider) {
    return (PROVIDERS[provider] || PROVIDERS.huggingface).label;
  }

  function kindChip(kind) {
    const meta = KIND_META[kind] || { label: kind, tone: "neutral" };
    return `<span class="chip chip-${meta.tone}">${esc(meta.label)}</span>`;
  }

  function taskStatusMeta(task) {
    return TASK_STATUS[task.status] || TASK_STATUS.queued;
  }

  function taskStatusLabel(task) {
    const meta = taskStatusMeta(task);
    return `<span class="status is-${meta.tone} ${task.status === "running" ? "is-running" : ""}">${esc(meta.label)}</span>`;
  }

  function taskTarget(task) {
    if (task.kind === "model_verify") return esc(task.target);
    if (task.kind === "model_pull") return `<span class="mono">${esc(task.target)}</span>`;
    return `<span class="mono">${esc(task.target)}</span>`;
  }

  function taskProgress(task) {
    if (!task.progress) return "";
    return `
      <div class="progress-wrap">
        <div class="progress ${task.status === "failed" ? "is-danger" : task.status === "success" ? "is-success" : ""}"><i style="width:${Math.max(0, Math.min(100, task.progress.percent || 0))}%"></i></div>
        <div class="progress-meta"><span>${esc(task.progress.meta || "")}</span><span>${esc(task.progress.eta || "")}</span></div>
      </div>`;
  }

  function modelStatusOf(model) {
    if (state.verifying[model.id]) return "verifying";
    if (!model.manifest) return "unbound";
    if (!model.lastCheck) return "pending";
    return model.lastCheck.status;
  }

  function modelStatusBadge(model) {
    const meta = MODEL_STATUS[modelStatusOf(model)] || MODEL_STATUS.unbound;
    return `<span class="status ${meta.cls === "is-success" ? "is-success" : meta.cls === "is-warning" ? "is-warning" : meta.cls === "is-danger" ? "is-danger" : meta.cls === "is-info" ? "is-info" : "is-muted"} ${modelStatusOf(model) === "verifying" ? "is-running" : ""}">${esc(meta.label)}</span>`;
  }

  function integrityBadge(model) {
    const key = modelStatusOf(model);
    const meta = MODEL_STATUS[key] || MODEL_STATUS.unbound;
    return `<span class="integrity-badge ${meta.cls}">${esc(meta.label)}</span>`;
  }

  function pageNote() {
    return `<p class="prototype-note">交互原型 · 数据为模拟 · 用于评审产品形态、导航与关键流程</p>`;
  }

  function taskSummary() {
    const running = tasks.filter((task) => task.status === "running").length;
    const queued = tasks.filter((task) => task.status === "queued").length;
    const success = tasks.filter((task) => task.status === "success").length;
    const failed = tasks.filter((task) => task.status === "failed").length;
    const imageRunning = tasks.filter((task) => task.kind.startsWith("image_") && task.status === "running").length;
    const modelRunning = tasks.filter((task) => task.kind.startsWith("model_") && task.status === "running").length;
    return { total: tasks.length, running, queued, success, failed, imageRunning, modelRunning };
  }

  /* ── header / routing ───────────────────────────────────────── */

  function context() {
    if (state.page === "tasks") {
      return { placeholder: "搜索任务 / 镜像名…", primaryLabel: "新任务", primaryIcon: "plus", primaryAction: "open-task-create" };
    }
    if (state.page === "images") {
      if (activeTab() === "registry") {
        return { placeholder: "搜索 Registry、仓库或标签…", primaryLabel: "新建同步", primaryIcon: "plus", primaryAction: "open-task-create" };
      }
      return { placeholder: "搜索镜像包、镜像引用或 digest…", primaryLabel: "导入离线包", primaryIcon: "upload", primaryAction: "open-import" };
    }
    if (activeTab() === "discover") {
      return { placeholder: "搜索 Hugging Face / ModelScope 模型…", primaryLabel: "下载模型", primaryIcon: "download", primaryAction: "open-download" };
    }
    return { placeholder: "搜索模型、家族或仓库…", primaryLabel: "下载模型", primaryIcon: "download", primaryAction: "open-download" };
  }

  function renderHeader() {
    $$(".nav-btn").forEach((button) => button.classList.toggle("is-active", button.dataset.nav === state.page));
    const ctx = context();
    const searchIcon = $("#search-icon");
    if (searchIcon) searchIcon.innerHTML = icon("search", 15);
    searchInput.placeholder = ctx.placeholder;
    searchInput.setAttribute("aria-label", ctx.placeholder);
    if (searchInput.value !== state.query) searchInput.value = state.query;
    themeToggle.innerHTML = icon(document.documentElement.dataset.theme === "dark" ? "sun" : "moon", 16);
    primaryBtn.innerHTML = `${icon(ctx.primaryIcon, 14)}<span>${esc(ctx.primaryLabel)}</span>`;
    primaryBtn.dataset.action = ctx.primaryAction;
  }

  function closeOverlays() {
    state.drawer = null;
    state.modal = null;
    state.error = null;
  }

  function parseRoute() {
    const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
    let page = parts[0] || "tasks";
    if (!["tasks", "images", "models"].includes(page)) page = "tasks";
    let tab = parts[1] || "";
    if (page === "images" && !["local", "registry"].includes(tab)) tab = "local";
    if (page === "models" && !["library", "discover"].includes(tab)) tab = "library";
    if (page === "tasks") tab = "";
    return { page, tab };
  }

  function applyRoute() {
    const route = parseRoute();
    state.page = route.page;
    state.tab = route.tab;
    state.query = "";
    state.taskFilter = "all";
    state.bundleFilter = "all";
    state.modelFamily = "all";
    state.modelStatus = "all";
    state.discoverProvider = "all";
    state.discoverSort = "downloads";
    closeOverlays();
    renderAll();
  }

  function setRoute(page, tab = "") {
    const route = page === "tasks" ? "#/tasks" : `#/${page}${tab ? `/${tab}` : ""}`;
    if (location.hash === route) {
      applyRoute();
    } else {
      location.hash = route;
    }
  }

  function renderAll() {
    renderHeader();
    renderView();
    renderOverlay();
  }

  /* ── tasks page ─────────────────────────────────────────────── */

  function filteredTaskList() {
    const q = state.query.trim().toLowerCase();
    return tasks.filter((task) => {
      const matchesQuery = !q || [task.source, task.target, task.sub, KIND_META[task.kind]?.label || "", `#${task.id}`].some((value) => String(value).toLowerCase().includes(q));
      let matchesFilter = true;
      if (state.taskFilter === "running") matchesFilter = task.status === "running";
      else if (state.taskFilter === "failed") matchesFilter = task.status === "failed";
      else if (state.taskFilter === "image") matchesFilter = task.kind.startsWith("image_");
      else if (state.taskFilter === "model") matchesFilter = task.kind.startsWith("model_");
      return matchesQuery && matchesFilter;
    });
  }

  function taskFilterCounts() {
    return {
      all: tasks.length,
      running: tasks.filter((task) => task.status === "running").length,
      failed: tasks.filter((task) => task.status === "failed").length,
      image: tasks.filter((task) => task.kind.startsWith("image_")).length,
      model: tasks.filter((task) => task.kind.startsWith("model_")).length,
    };
  }

  function renderTasksPage() {
    const stats = taskSummary();
    const counts = taskFilterCounts();
    const visible = filteredTaskList();
    const filters = [
      ["all", "全部", counts.all],
      ["running", "执行中", counts.running],
      ["failed", "失败", counts.failed],
      ["image", "镜像任务", counts.image],
      ["model", "模型任务", counts.model],
    ];
    return `
      <div class="page-head">
        <div>
          <h1 class="page-title">摆渡任务</h1>
          <p class="page-sub">镜像摆渡保持原有任务台账；离线镜像包、模型下载与完整性校验共用同一个队列。</p>
        </div>
        <div class="page-actions">
          <button class="btn btn-secondary" data-action="toast" data-message="原型：打开镜像同步任务表单（保留现有 MirrorX 能力）">${icon("plus", 14)}新建镜像同步</button>
        </div>
      </div>
      <div class="stat-line" aria-label="任务统计">
        <span class="stat"><b>${stats.total}</b>总任务</span><span class="divider">·</span>
        <span class="stat"><b class="c-primary">${stats.running}</b>执行中</span><span class="divider">·</span>
        <span class="stat"><b class="c-warning">${stats.queued}</b>排队</span><span class="divider">·</span>
        <span class="stat"><b class="c-success">${stats.success}</b>成功</span><span class="divider">·</span>
        <span class="stat"><b class="c-danger">${stats.failed}</b>失败</span><span class="divider">·</span>
        <span class="stat"><b>${stats.imageRunning}/${Math.max(stats.imageRunning, 2)}</b>镜像槽位</span>
        <span class="stat"><b>${stats.modelRunning}/${Math.max(stats.modelRunning, 1)}</b>模型槽位</span>
      </div>
      <div class="toolbar">
        <div class="filter-pills" role="tablist" aria-label="任务类型筛选">
          ${filters.map(([key, label, count]) => `<button type="button" class="filter-pill ${state.taskFilter === key ? "is-active" : ""}" data-action="task-filter" data-filter="${key}">${label}<span class="count">${count}</span></button>`).join("")}
        </div>
        <span class="spacer"></span>
        <button class="btn btn-secondary btn-sm" data-action="toast" data-message="原型：将运行所有活跃任务（实际受并发配额限制）">${icon("play", 13)}全部运行</button>
        <button class="icon-btn sm" type="button" aria-label="刷新任务" title="刷新任务" data-action="toast" data-message="任务列表已是最新（原型）">${icon("refresh", 14)}</button>
      </div>
      ${visible.length ? `
      <div class="table-wrap">
        <table class="ledger">
          <thead>
            <tr>
              <th class="check-col"><span class="sr-only">选择</span></th>
              <th>编号 / 类型</th>
              <th>任务</th>
              <th>触发</th>
              <th>最近执行</th>
              <th>状态 / 进度</th>
              <th style="width:92px">操作</th>
            </tr>
          </thead>
          <tbody>
            ${visible.map((task) => `
              <tr data-open="task:${task.id}">
                <td class="check-col"><input type="checkbox" aria-label="选择任务 #${task.id}" data-action="task-check" /></td>
                <td>
                  <div class="id-kind">
                    <span class="task-id">#${task.id}</span>
                    ${kindChip(task.kind)}
                  </div>
                </td>
                <td>
                  <div class="cell-main mono">${esc(task.source)}<span class="arrow">→</span>${taskTarget(task)}</div>
                  <div class="cell-sub">${esc(task.sub)}${task.children ? ` · <span class="chip chip-green">${esc(task.children)}</span>` : ""}</div>
                </td>
                <td class="dim-cell">${esc(task.trigger)}</td>
                <td class="dim-cell">${esc(task.lastRun)}</td>
                <td>
                  ${taskStatusLabel(task)}
                  ${task.error ? `<div class="cell-sub" style="color:var(--danger)">${esc(task.error)}</div>` : taskProgress(task)}
                </td>
                <td>
                  <div class="row-actions">
                    <button type="button" class="icon-btn sm" title="查看日志" aria-label="查看任务 #${task.id} 日志" data-action="open-task" data-id="${task.id}">${icon("terminal", 14)}</button>
                    ${task.status === "running" ? `<button type="button" class="icon-btn sm" title="暂停" aria-label="暂停任务 #${task.id}" data-action="toast" data-message="原型：暂停任务 #${task.id}">${icon("pause", 14)}</button>` : ""}
                    ${task.status === "failed" || task.status === "cancelled" ? `<button type="button" class="icon-btn sm" title="重试" aria-label="重试任务 #${task.id}" data-action="retry-task" data-id="${task.id}">${icon("refresh", 14)}</button>` : ""}
                    ${task.status === "success" || task.status === "queued" ? `<button type="button" class="icon-btn sm" title="运行" aria-label="运行任务 #${task.id}" data-action="toast" data-message="原型：运行任务 #${task.id}">${icon("play", 14)}</button>` : ""}
                  </div>
                </td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>` : emptyState("没有匹配的任务", "试试其他关键词，或清除筛选条件。", "clear-task-filter", "清除筛选")}
      ${pageNote()}`;
  }

  function emptyState(title, text, action, label) {
    return `
      <div class="empty">
        <span class="empty-icon">${icon("search", 17)}</span>
        <strong>${esc(title)}</strong>
        <p>${esc(text)}</p>
        <button type="button" class="btn btn-secondary btn-sm" data-action="${esc(action)}">${esc(label)}</button>
      </div>`;
  }

  /* ── images page ────────────────────────────────────────────── */

  function bundleStateMeta(bundle) {
    if (bundle.state === "exported") return { label: "已导出", tone: "success", cls: "is-success" };
    if (bundle.state === "imported") return { label: "已导入", tone: "violet", cls: "chip-violet" };
    return { label: "就绪", tone: "info", cls: "is-info" };
  }

  function filteredBundles() {
    const q = state.query.trim().toLowerCase();
    return BUNDLES.filter((bundle) => {
      if (state.bundleFilter !== "all" && bundle.state !== state.bundleFilter) return false;
      if (!q) return true;
      return [bundle.name, bundle.source, bundle.digest, bundle.manifestDigest].some((value) => String(value).toLowerCase().includes(q));
    });
  }

  function renderImagesPage() {
    const tab = activeTab();
    const localCount = BUNDLES.length;
    const exported = BUNDLES.filter((bundle) => bundle.state === "exported").length;
    const imported = BUNDLES.filter((bundle) => bundle.state === "imported").length;
    return `
      <div class="page-head">
        <div>
          <h1 class="page-title">镜像</h1>
          <p class="page-sub">镜像摆渡任务在「摆渡任务」台账中执行；这里管理离线镜像包与 Registry 镜像。</p>
        </div>
        <div class="page-actions">
          <span class="chip chip-outline">${icon("server", 12)} Registry 在线 ${REGISTRIES.filter((item) => item.online).length}/${REGISTRIES.length}</span>
        </div>
      </div>
      <div class="subtabs" role="tablist" aria-label="镜像视图">
        <button type="button" class="subtab ${tab === "local" ? "is-active" : ""}" data-action="subtab" data-tab="local">本地镜像包 <span class="subtab-count">${localCount}</span></button>
        <button type="button" class="subtab ${tab === "registry" ? "is-active" : ""}" data-action="subtab" data-tab="registry">Registry 浏览 <span class="subtab-count">${REGISTRY_IMAGES.length}</span></button>
      </div>
      ${tab === "registry" ? renderRegistryTab() : renderLocalImagesTab()}
      ${pageNote()}`;
  }

  function renderLocalImagesTab() {
    const visible = filteredBundles();
    const counts = {
      all: BUNDLES.length,
      ready: BUNDLES.filter((item) => item.state === "ready").length,
      exported: BUNDLES.filter((item) => item.state === "exported").length,
      imported: BUNDLES.filter((item) => item.state === "imported").length,
    };
    const filters = [["all", "全部", counts.all], ["ready", "就绪", counts.ready], ["exported", "已导出", counts.exported], ["imported", "已导入", counts.imported]];
    return `
      <div class="stat-line">
        <span class="stat"><b>${BUNDLES.length}</b>本地镜像包</span><span class="divider">·</span>
        <span class="stat"><b class="c-primary">${counts.ready}</b>可推送</span><span class="divider">·</span>
        <span class="stat"><b class="c-success">${counts.exported}</b>已导出</span><span class="divider">·</span>
        <span class="stat"><b>12.8 GB</b>占用</span>
        <span class="chip chip-outline">IMAGE_STORE_PATH /var/lib/mirrorx/images</span>
      </div>
      <div class="toolbar">
        <div class="filter-pills" role="tablist" aria-label="镜像包状态筛选">
          ${filters.map(([key, label, count]) => `<button type="button" class="filter-pill ${state.bundleFilter === key ? "is-active" : ""}" data-action="bundle-filter" data-filter="${key}">${label}<span class="count">${count}</span></button>`).join("")}
        </div>
        <span class="spacer"></span>
        <button class="btn btn-secondary btn-sm" data-action="subtab" data-tab="registry">${icon("server", 13)}从 Registry 导出</button>
        <button class="btn btn-secondary btn-sm" data-action="open-import">${icon("upload", 13)}导入离线包</button>
      </div>
      ${visible.length ? `
      <div class="table-wrap">
        <table class="ledger" style="min-width:1080px">
          <thead>
            <tr>
              <th>镜像包</th><th>来源 / 引用</th><th>Manifest digest</th><th>平台</th><th>大小</th><th>状态</th><th>创建</th><th style="width:176px">操作</th>
            </tr>
          </thead>
          <tbody>
            ${visible.map((bundle) => {
              const meta = bundleStateMeta(bundle);
              return `
              <tr data-open="bundle:${bundle.id}">
                <td>
                  <div class="bundle-ref">
                    <span class="bundle-icon">${icon("package", 15)}</span>
                    <div><div class="bundle-name">${esc(bundle.name)}</div><div class="bundle-source">${bundle.state === "imported" ? "离线包导入" : "OCI layout · 本地镜像仓"}</div></div>
                  </div>
                </td>
                <td><div class="cell-main mono" style="font-size:10px">${esc(bundle.source)}</div><div class="cell-sub">${bundle.blobs} blobs · ${esc(bundle.manifestDigest)}</div></td>
                <td><span class="digest">${esc(bundle.digest)}</span></td>
                <td><div class="platform-pills">${bundle.platforms.map((platform) => `<span class="platform">${esc(platform.replace("linux/", ""))}</span>`).join("")}</div></td>
                <td class="mono-nowrap">${esc(bundle.size)}</td>
                <td><span class="status ${meta.cls === "is-success" ? "is-success" : meta.cls === "is-info" ? "is-info" : "is-info"}">${esc(meta.label)}</span></td>
                <td class="dim-cell">${esc(bundle.createdAt)}</td>
                <td>
                  <div class="row-actions">
                    <button type="button" class="btn btn-secondary btn-xs" data-action="bundle-push" data-id="${esc(bundle.id)}" title="推送到 Registry">${icon("upload", 11)}推送</button>
                    <button type="button" class="icon-btn sm" title="导出离线包" aria-label="导出 ${esc(bundle.name)}" data-action="bundle-export" data-id="${esc(bundle.id)}">${icon("download", 13)}</button>
                    <button type="button" class="icon-btn sm" title="校验完整性" aria-label="校验 ${esc(bundle.name)}" data-action="bundle-verify" data-id="${esc(bundle.id)}">${icon("shield-check", 13)}</button>
                    <button type="button" class="icon-btn sm is-danger" title="删除本地包" aria-label="删除 ${esc(bundle.name)}" data-action="bundle-delete" data-id="${esc(bundle.id)}">${icon("trash", 13)}</button>
                  </div>
                </td>
              </tr>`;
            }).join("")}
          </tbody>
        </table>
      </div>` : emptyState("没有匹配的镜像包", "调整搜索关键词或状态筛选；也可以从 Registry 浏览中导出一个离线包。", "clear-bundle-filter", "清除筛选")}`;
  }

  function renderRegistryTab() {
    const registry = REGISTRIES.find((item) => item.id === state.registry) || REGISTRIES[0];
    const q = state.query.trim().toLowerCase();
    const rows = REGISTRY_IMAGES.filter((image) => image.registry === registry.id && (!q || [image.repo, image.tag, image.digest].some((value) => String(value).toLowerCase().includes(q))));
    return `
      <div class="stat-line">
        <span class="stat"><b>${REGISTRIES.filter((item) => item.online).length}</b>在线 Registry</span><span class="divider">·</span>
        <span class="stat"><b>${REGISTRY_IMAGES.filter((item) => item.registry === registry.id).length}</b>${esc(registry.id)} 镜像</span><span class="divider">·</span>
        <span class="stat"><b>${REGISTRY_IMAGES.length}</b>已缓存条目</span>
        <span class="chip chip-outline">Registry v2 / Quay 浏览 · 只读</span>
      </div>
      <div class="toolbar">
        <span class="toolbar-label">当前 Registry</span>
        <span class="chip chip-blue">${icon("server", 11)} ${esc(registry.id)}</span>
        <span class="spacer"></span>
        <button class="btn btn-secondary btn-sm" data-action="toast" data-message="原型：已刷新 Registry 浏览缓存">${icon("refresh", 13)}刷新缓存</button>
      </div>
      <div class="registry-layout">
        <aside class="registry-list" aria-label="Registry 列表">
          <div class="registry-list-head">Managed registries</div>
          ${REGISTRIES.map((item) => `
            <button type="button" class="registry-item ${state.registry === item.id ? "is-active" : ""} ${item.online ? "" : "is-muted"}" data-action="select-registry" data-id="${esc(item.id)}">
              <span class="dot"></span>
              <span class="registry-item-name">${esc(item.label)}</span>
              <span class="count">${item.count}</span>
            </button>`).join("")}
        </aside>
        <div>
          ${rows.length ? `
          <div class="table-wrap">
            <table class="ledger" style="min-width:820px">
              <thead><tr><th>仓库 / 标签</th><th>Digest</th><th>平台</th><th>大小</th><th>最近检查</th><th style="width:150px">操作</th></tr></thead>
              <tbody>
                ${rows.map((image) => `
                  <tr data-open="registry:${esc(image.repo)}:${esc(image.tag)}">
                    <td><div class="cell-main mono">${esc(image.repo)}</div><div class="cell-sub"><span class="tag-chip is-hot">${esc(image.tag)}</span></div></td>
                    <td><span class="digest">${esc(image.digest)}</span></td>
                    <td><div class="platform-pills">${image.platforms.map((platform) => `<span class="platform">${esc(platform.replace("linux/", ""))}</span>`).join("")}</div></td>
                    <td class="mono-nowrap">${esc(image.size)}</td>
                    <td class="dim-cell">${esc(image.updated)}</td>
                    <td><div class="row-actions">
                      <button type="button" class="btn btn-secondary btn-xs" data-action="registry-sync" data-registry="${esc(image.registry)}" data-repo="${esc(image.repo)}" data-tag="${esc(image.tag)}">${icon("play", 11)}同步</button>
                      <button type="button" class="btn btn-ghost btn-xs" data-action="registry-export" data-registry="${esc(image.registry)}" data-repo="${esc(image.repo)}" data-tag="${esc(image.tag)}">${icon("download", 11)}导出</button>
                    </div></td>
                  </tr>`).join("")}
              </tbody>
            </table>
          </div>` : emptyState("这个 Registry 下没有匹配的镜像", "清除搜索关键词，或切换到其他 Registry。", "clear-search", "清除搜索")}
        </div>
      </div>`;
  }

  /* ── models page ────────────────────────────────────────────── */

  function filteredModels() {
    const q = state.query.trim().toLowerCase();
    return MODELS.filter((model) => {
      if (state.modelFamily !== "all" && model.family !== state.modelFamily) return false;
      if (state.modelStatus !== "all" && modelStatusOf(model) !== state.modelStatus) return false;
      if (!q) return true;
      return [model.name, model.repo, model.family, ...(model.formats || [])].some((value) => String(value).toLowerCase().includes(q));
    });
  }

  function renderModelsPage() {
    const tab = activeTab();
    const bound = MODELS.filter((model) => model.manifest).length;
    const consistent = MODELS.filter((model) => model.lastCheck?.status === "consistent").length;
    const issues = MODELS.filter((model) => model.lastCheck && model.lastCheck.status !== "consistent").length;
    const counts = { library: MODELS.length, discover: 20 };
    return `
      <div class="page-head">
        <div>
          <h1 class="page-title">模型</h1>
          <p class="page-sub">模型目录、完整性校验与 Hugging Face / ModelScope 在线发现。</p>
        </div>
        <div class="page-actions">
          <span class="chip chip-outline">${icon("folder", 12)} /mnt/model</span>
          <span class="status is-success">目录在线</span>
        </div>
      </div>
      <div class="subtabs" role="tablist" aria-label="模型视图">
        <button type="button" class="subtab ${tab === "library" ? "is-active" : ""}" data-action="subtab" data-tab="library">模型库 <span class="subtab-count">${counts.library}</span></button>
        <button type="button" class="subtab ${tab === "discover" ? "is-active" : ""}" data-action="subtab" data-tab="discover">在线发现 <span class="subtab-count">热榜 + 搜索</span></button>
      </div>
      ${tab === "discover" ? renderDiscoverTab() : renderModelLibrary(bound, consistent, issues)}
      ${pageNote()}`;
  }

  function renderModelLibrary(bound, consistent, issues) {
    const visible = filteredModels();
    const families = [...new Set(MODELS.map((model) => model.family))];
    const statusOptions = [
      ["all", "全部上游状态"],
      ["consistent", "一致"],
      ["upstream_changed", "上游已更新"],
      ["mismatch", "存在差异"],
      ["pending", "待校验"],
      ["unbound", "未绑定上游"],
    ];
    return `
      <div class="stat-line">
        <span class="stat"><b>${MODELS.length}</b>本地模型</span><span class="divider">·</span>
        <span class="stat"><b>11.3 TB</b>占用</span><span class="divider">·</span>
        <span class="stat"><b>${bound}/${MODELS.length}</b>已绑定上游</span><span class="divider">·</span>
        <span class="stat"><b class="c-success">${consistent}</b>一致</span><span class="divider">·</span>
        <span class="stat"><b class="c-warning">${issues}</b>需关注</span>
        <span class="chip chip-outline">${icon("info", 11)}扫描于 2 分钟前</span>
      </div>
      <div class="toolbar">
        <span class="toolbar-label">家族</span>
        <select class="ctrl" data-filter="modelFamily" aria-label="按家族筛选">
          <option value="all">全部家族</option>
          ${families.map((family) => `<option value="${esc(family)}" ${state.modelFamily === family ? "selected" : ""}>${esc(family)}</option>`).join("")}
        </select>
        <span class="toolbar-label">上游状态</span>
        <select class="ctrl" data-filter="modelStatus" aria-label="按上游状态筛选">
          ${statusOptions.map(([value, label]) => `<option value="${value}" ${state.modelStatus === value ? "selected" : ""}>${label}</option>`).join("")}
        </select>
        <span class="spacer"></span>
        <button class="btn btn-secondary btn-sm" data-action="toast" data-message="原型：已排队重新扫描模型库（后台线程）">${icon("refresh", 13)}刷新索引</button>
      </div>
      ${visible.length ? `
      <div class="table-wrap">
        <table class="ledger models-ledger" style="min-width:1040px">
          <thead><tr><th>模型</th><th>类型 / 标签</th><th>体积</th><th>文件</th><th>上游状态</th><th>最近更新</th><th style="width:34px"></th></tr></thead>
          <tbody>
            ${visible.map((model) => `
              <tr data-open="model:${esc(model.id)}">
                <td>
                  <div class="col-model">
                    ${modelMark(model, "md")}
                    <div class="model-copy">
                      <div class="model-name">${esc(model.name)}</div>
                      <div class="model-repo">${esc(model.family)} · ${esc(model.repo)}</div>
                    </div>
                  </div>
                </td>
                <td>
                  <div class="tags-cell">
                    <span class="chip chip-blue">${esc(model.kind)}</span>
                    ${model.formats.map((format) => `<span class="chip chip-outline">${esc(format)}</span>`).join("")}
                  </div>
                </td>
                <td class="mono-nowrap">${esc(model.sizeLabel)}</td>
                <td class="mono-nowrap">${model.files}<span class="faint"> 个</span></td>
                <td>${modelStatusBadge(model)}</td>
                <td class="dim-cell">${esc(model.updated)}</td>
                <td>${icon("chevron-down", 13, "muted")}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>` : emptyState("没有匹配的模型", "清除搜索或筛选条件，查看模型库全部资产。", "clear-model-filter", "清除筛选")}`;
  }

  function renderDiscoverTab() {
    const q = state.query.trim();
    if (q) return renderSearchResults(q);
    return renderHotLists();
  }

  function renderHotCard(title, sub, provider, items) {
    return `
      <section class="hot-card" aria-label="${esc(title)}">
        <header class="hot-head">
          <span class="hot-brand"><img src="./assets/${PROVIDERS[provider].icon}" alt="" /></span>
          <div class="hot-head-copy">
            <div class="hot-title">${esc(title)}</div>
            <div class="hot-sub">${esc(sub)}</div>
          </div>
          <span class="chip chip-outline">Top 10</span>
        </header>
        <div class="hot-list">
          ${items.map((item, index) => `
            <div class="hot-row">
              <span class="hot-rank">${String(index + 1).padStart(2, "0")}</span>
              ${modelMark({ name: item.name, family: item.name.includes("DeepSeek") ? "DeepSeek" : item.name.includes("Qwen") ? "Qwen" : item.name.includes("GLM") ? "GLM" : item.name.includes("Llama") ? "Llama" : item.name.includes("Kimi") ? "Kimi" : item.name.includes("MiniMax") ? "MiniMax" : item.name.includes("Hunyuan") ? "Hunyuan" : item.name.includes("gemma") ? "Gemma" : item.name.includes("Mistral") ? "Mistral" : item.name.includes("gpt-oss") ? "OpenAI" : "其他" }, "sm")}
              <div class="hot-copy">
                <span class="hot-name" title="${esc(item.repo)}">${esc(item.author)}<span> / </span>${esc(item.name)}</span>
                <span class="hot-meta">${esc(item.task)} · 更新于 ${item.updatedDays} 天前</span>
              </div>
              <span class="hot-stat" title="下载量">${icon("download", 10)} ${fmtCount(item.downloads)}</span>
              <button type="button" class="download-mini" aria-label="下载 ${esc(item.repo)}" title="下载到模型库" data-action="download-model" data-provider="${provider}" data-repo="${esc(item.repo)}" data-revision="${DEFAULT_REVISION(provider)}">${icon("download", 14)}</button>
            </div>`).join("")}
        </div>
      </section>`;
  }

  function renderHotLists() {
    return `
      <div class="discovery-head">
        <div class="discovery-title">${icon("sparkles", 15)} 双平台热榜</div>
        <div class="discovery-meta">
          <span class="dot"></span><span>数据更新于 2 分钟前</span><span>·</span><span>缓存 TTL 300s</span>
          <button type="button" class="btn btn-secondary btn-sm" data-action="refresh-discovery">${icon("refresh", 13)}刷新热榜</button>
        </div>
      </div>
      <div class="hot-grid">
        ${renderHotCard("Hugging Face Trending", "近 7 天 · 前 10", "huggingface", HOT_HF)}
        ${renderHotCard("ModelScope 官方趋势", "模型趋势 · 前 10", "modelscope", HOT_MS)}
      </div>
      <div class="suggestions">
        <span>热门检索：</span>
        ${["Qwen3", "DeepSeek", "Kimi", "文本生成", "tiny-random-bert"].map((item) => `<button type="button" class="suggestion" data-action="suggest-search" data-q="${esc(item)}">${esc(item)}</button>`).join("")}
      </div>`;
  }

  function allDiscoverItems() {
    const build = (items, provider) => items.map((item) => ({ ...item, provider }));
    return [...build(HOT_HF, "huggingface"), ...build(HOT_MS, "modelscope")];
  }

  function renderSearchResults(q) {
    const query = q.toLowerCase();
    let matches = allDiscoverItems().filter((item) => [item.repo, item.name, item.author, item.task].some((value) => String(value).toLowerCase().includes(query)));
    if (state.discoverProvider !== "all") matches = matches.filter((item) => item.provider === state.discoverProvider);
    const sortKey = state.discoverSort;
    matches.sort((a, b) => {
      if (sortKey === "likes") return b.likes - a.likes;
      if (sortKey === "updated") return a.updatedDays - b.updatedDays;
      return b.downloads - a.downloads;
    });
    const top = matches.slice(0, 12);
    const providerButtons = [["all", "全部平台"], ["huggingface", "Hugging Face"], ["modelscope", "ModelScope"]];
    const sortOptions = [["downloads", "下载量优先"], ["likes", "点赞优先"], ["updated", "最近更新"]];
    return `
      <div class="discovery-head">
        <div class="discovery-title">${icon("search", 15)} 双平台模型搜索</div>
        <div class="discovery-meta"><span class="dot"></span><span>在线检索 · 仅用于发现与预填下载</span></div>
      </div>
      <div class="discover-search-bar">
        <span class="result-count">找到 <b>${top.length}</b> 个结果 <span class="muted">· 来自 ${new Set(top.map((item) => item.provider)).size} 个平台</span></span>
        <span class="spacer" style="flex:1"></span>
        <div class="segmented" role="group" aria-label="搜索平台">
          ${providerButtons.map(([value, label]) => `<button type="button" class="${state.discoverProvider === value ? "is-active" : ""}" data-action="discover-provider" data-value="${value}">${label}</button>`).join("")}
        </div>
        <select class="ctrl" data-discover-sort aria-label="结果排序">
          ${sortOptions.map(([value, label]) => `<option value="${value}" ${state.discoverSort === value ? "selected" : ""}>${label}</option>`).join("")}
        </select>
      </div>
      ${top.length ? `
      <div class="results">
        ${top.map((item) => {
          const family = item.name.includes("DeepSeek") ? "DeepSeek" : item.name.includes("Qwen") ? "Qwen" : item.name.includes("GLM") ? "GLM" : item.name.includes("Llama") ? "Llama" : item.name.includes("Kimi") ? "Kimi" : item.name.includes("MiniMax") ? "MiniMax" : item.name.includes("Hunyuan") ? "Hunyuan" : item.name.includes("gemma") ? "Gemma" : item.name.includes("Mistral") ? "Mistral" : item.name.includes("gpt-oss") ? "OpenAI" : "其他";
          return `
          <article class="result-card">
            <div class="result-top">
              ${modelMark({ name: item.name, family }, "md")}
              <div class="result-title">
                <div class="result-name">${esc(item.name)}</div>
                <div class="result-repo">${esc(item.repo)}</div>
              </div>
              <button type="button" class="btn btn-primary btn-xs" data-action="download-model" data-provider="${item.provider}" data-repo="${esc(item.repo)}" data-revision="${DEFAULT_REVISION(item.provider)}">${icon("download", 12)}下载到模型库</button>
            </div>
            <div class="result-desc">${esc(item.task)}模型 · 适合${item.task === "多模态" ? "多模态理解与生成" : "推理、问答与内容生成"}场景</div>
            <div class="result-stats">
              <span>${icon("download", 11)} 下载 <b>${fmtCount(item.downloads)}</b></span>
              <span>${icon("sparkles", 11)} 点赞 <b>${fmtCount(item.likes)}</b></span>
              <span>更新于 ${item.updatedDays} 天前</span>
            </div>
            <div class="result-actions">
              <span class="result-provider"><img src="./assets/${PROVIDERS[item.provider].icon}" alt="" />${providerLabel(item.provider)}</span>
              <span class="chip chip-outline">${esc(item.task)}</span>
            </div>
          </article>`;
        }).join("")}
      </div>` : emptyState("没有找到匹配的模型", "试试仓库 ID、模型名或更短的关键词；也可以点击下方推荐词。", "clear-search", "清除搜索")}
      <div class="suggestions">
        <span>试试这些：</span>
        ${["Qwen3", "DeepSeek", "Kimi", "文本生成", "tiny-random-bert"].map((item) => `<button type="button" class="suggestion" data-action="suggest-search" data-q="${esc(item)}">${esc(item)}</button>`).join("")}
      </div>`;
  }

  /* ── overlays: drawers & modals ─────────────────────────────── */

  function renderOverlay() {
    let html = "";
    if (state.modal) html += renderModal();
    if (state.drawer) html += renderDrawer();
    overlay.innerHTML = html;
  }

  function renderDrawer() {
    if (state.drawer.type === "model") return renderModelDrawer(state.drawer.id);
    if (state.drawer.type === "task") return renderTaskDrawer(state.drawer.id);
    if (state.drawer.type === "bundle") return renderBundleDrawer(state.drawer.id);
    return "";
  }

  function drawerTop(overline, closeLabel = "关闭") {
    return `
      <div class="drawer-top">
        <div class="drawer-overline">${icon("sparkles", 12)}<span>${esc(overline)}</span><i></i><span class="muted">${esc(closeLabel)}</span></div>
        <button type="button" class="icon-btn" aria-label="关闭详情" data-action="close-drawer">${icon("x", 17)}</button>
      </div>`;
  }

  function renderTaskDrawer(taskId) {
    const task = tasks.find((item) => item.id === Number(taskId));
    if (!task) return "";
    const status = taskStatusMeta(task);
    return `
      <div class="drawer-backdrop" data-drawer-backdrop>
        <aside class="drawer" role="dialog" aria-modal="true" aria-label="任务详情 #${task.id}">
          ${drawerTop(`TASK #${task.id}`)}
          <div class="drawer-scroll">
            <div class="task-detail-head">
              ${kindChip(task.kind)} ${taskStatusLabel(task)}
              <span class="faint mono" style="font-size:10px">${esc(task.trigger)}</span>
            </div>
            <div class="task-source-box">
              <div class="task-source-line"><span>来源</span><span>${esc(task.source)}</span></div>
              <div class="task-source-line"><span>目标</span><span>${esc(task.target)}</span></div>
              <div class="task-source-line"><span>说明</span><span>${esc(task.sub)}</span></div>
            </div>
            ${task.error ? `<div class="panel-error">${icon("alert", 14)}<span>${esc(task.error)}</span></div>` : ""}
            ${task.progress ? `
              <div class="drawer-section">
                <div class="section-head"><h3>执行进度</h3><span class="meta">${esc(task.lastRun)}</span></div>
                ${taskProgress(task)}
              </div>` : ""}
            <div class="metric-grid">
              <div class="metric"><div class="metric-label">${icon("layers", 12)} 任务类别</div><div class="metric-value" style="font-size:11px">${esc((KIND_META[task.kind] || {}).label || task.kind)}</div></div>
              <div class="metric"><div class="metric-label">${icon("clock", 12)} 最近执行</div><div class="metric-value" style="font-size:11px">${esc(task.lastRun)}</div></div>
              <div class="metric"><div class="metric-label">${icon("server", 12)} 状态</div><div class="metric-value" style="font-size:11px;color:var(--${status.tone === "success" ? "success" : status.tone === "danger" ? "danger" : status.tone === "warning" ? "warning" : status.tone === "info" ? "primary" : "muted"})">${esc(status.label)}</div></div>
            </div>
            <div class="section-head"><h3>执行日志</h3><span class="meta">留存最近 24 小时</span></div>
            <div class="terminal">
              <div class="terminal-head"><span>#${task.id} · ${esc((KIND_META[task.kind] || {}).label || task.kind)}</span><span>SSE</span></div>
              <pre>${task.logs.map((line) => `<span class="${line.includes("失败") || line.includes("timeout") ? "log-warn" : line.includes("完成") || line.includes("✓") ? "log-ok" : line.startsWith("[mirrorx]") ? "" : "log-dim"}">${esc(line)}</span>`).join("\n")}</pre>
            </div>
          </div>
          <div class="drawer-footer">
            <button type="button" class="btn btn-secondary" data-action="toast" data-message="原型：重新运行任务 #${task.id}">${icon("refresh", 14)}重新运行</button>
            ${task.status === "running" ? `<button type="button" class="btn btn-danger" data-action="toast" data-message="原型：取消任务 #${task.id}">${icon("x", 14)}取消任务</button>` : `<button type="button" class="btn btn-primary" onclick="document.querySelector('[data-action=close-drawer]')?.click()">关闭</button>`}
          </div>
        </aside>
      </div>`;
  }

  function renderBundleDrawer(bundleId) {
    const bundle = BUNDLES.find((item) => item.id === bundleId);
    if (!bundle) return "";
    const meta = bundleStateMeta(bundle);
    return `
      <div class="drawer-backdrop" data-drawer-backdrop>
        <aside class="drawer" role="dialog" aria-modal="true" aria-label="${esc(bundle.name)} 镜像包详情">
          ${drawerTop("IMAGE BUNDLE")}
          <div class="drawer-scroll">
            <div class="drawer-hero">
              <span class="model-mark xl" style="background:var(--primary-soft);color:var(--primary)">${icon("package", 25)}</span>
              <div class="drawer-hero-copy">
                <div class="drawer-overline"><span class="chip chip-blue">${esc(meta.label)}</span><span>镜像仓 / 离线包</span></div>
                <h2>${esc(bundle.name)}</h2>
                <p class="sub">${esc(bundle.source)}</p>
              </div>
            </div>
            <div class="path-block">
              <div class="path-head"><span>OCI layout / 导出文件</span><button type="button" data-action="toast" data-message="原型：已复制路径">${icon("copy", 11)}复制</button></div>
              <code>${esc(bundle.exportPath || `/var/lib/mirrorx/images/images/${bundle.id}/oci-layout`)}</code>
            </div>
            <div class="integrity-panel" style="margin-top:0">
              <div class="integrity-head">
                <div class="integrity-title"><span class="integrity-icon">${icon("shield-check", 15)}</span><div><h3>OCI 完整性</h3><p>manifest digest、blob sha256 与 tar 校验</p></div></div>
                <span class="integrity-badge is-success">校验通过</span>
              </div>
              <div class="provider-row">
                <span class="provider-mark-light" style="color:var(--primary)">${icon("layers", 15)}</span>
                <div class="provider-copy"><div class="provider-repo">manifest ${esc(bundle.manifestDigest)}</div><div class="provider-meta">${bundle.blobs} 个 blob · 保留原始 digest · 多架构</div></div>
              </div>
              <p class="panel-note">离线包由 OCI layout 与 bundle.json 组成；导入时会校验 tar 与每个 blob 的 sha256，校验通过后才可推送到 Registry。</p>
            </div>
            <div class="metric-grid">
              <div class="metric"><div class="metric-label">${icon("download", 12)} 体积</div><div class="metric-value">${esc(bundle.size)}</div></div>
              <div class="metric"><div class="metric-label">${icon("layers", 12)} 平台</div><div class="metric-value" style="font-size:10px">${bundle.platforms.map((item) => esc(item.replace("linux/", ""))).join(" + ")}</div></div>
              <div class="metric"><div class="metric-label">${icon("clock", 12)} 创建</div><div class="metric-value" style="font-size:10.5px">${esc(bundle.createdAt)}</div></div>
            </div>
            <div class="drawer-section">
              <div class="section-head"><h3>关联任务</h3><span class="meta">经由统一队列执行</span></div>
              <div class="task-source-box"><div class="task-source-line"><span>任务</span><span>#${bundle.taskId} · ${icon("check", 11)} 成功 · ${bundle.state === "imported" ? "离线镜像包导入" : "离线镜像包导出"}</span></div></div>
            </div>
            <div class="drawer-section">
              <div class="section-head"><h3>后续动作</h3></div>
              <div class="actions-row">
                <button type="button" class="btn btn-primary" data-action="bundle-push" data-id="${esc(bundle.id)}">${icon("upload", 13)}推送到 Registry</button>
                <button type="button" class="btn btn-secondary" data-action="bundle-export" data-id="${esc(bundle.id)}">${icon("download", 13)}导出离线包</button>
                <button type="button" class="btn btn-secondary" data-action="bundle-verify" data-id="${esc(bundle.id)}">${icon("shield-check", 13)}校验完整性</button>
                <button type="button" class="btn btn-ghost" data-action="bundle-delete" data-id="${esc(bundle.id)}" style="color:var(--danger)">${icon("trash", 13)}删除本地包</button>
              </div>
            </div>
          </div>
          <div class="drawer-footer"><button type="button" class="btn btn-primary" data-action="bundle-push" data-id="${esc(bundle.id)}">${icon("upload", 14)}推送到 Registry</button><button type="button" class="btn btn-secondary" data-action="close-drawer">关闭</button></div>
        </aside>
      </div>`;
  }

  function bindFormFor(model) {
    if (!state.bindForms[model.id]) {
      const m = model.manifest;
      state.bindForms[model.id] = m
        ? { provider: m.provider, repo_id: m.repo, revision: m.revision, token: "" }
        : { provider: "huggingface", repo_id: "", revision: DEFAULT_REVISION("huggingface"), token: "" };
    }
    return state.bindForms[model.id];
  }

  function renderBindForm(model, editing) {
    const form = bindFormFor(model);
    return `
      <form class="bind-form" data-bind-form="${esc(model.id)}" novalidate>
        <p class="bind-help">${editing ? "修改上游绑定后会在模型目录中重写隐藏校验清单，不会修改模型文件。" : "此目录尚未绑定上游。绑定后会在目录内写入隐藏清单，记录上游仓库、版本、commit 与每个文件的哈希；不会修改模型文件。"} <code>.mirrorx-integrity.json</code></p>
        <div class="form-grid">
          <div class="field" style="grid-column:1/-1">
            <label>模型来源</label>
            <div class="segmented provider-picker" style="display:flex;width:100%">
              ${["huggingface", "modelscope"].map((provider) => `<button type="button" class="${form.provider === provider ? "is-active" : ""}" data-action="bind-provider" data-model="${esc(model.id)}" data-provider="${provider}"><img src="./assets/${PROVIDERS[provider].icon}" alt="" />${providerLabel(provider)}</button>`).join("")}
            </div>
          </div>
          <div class="field">
            <label for="bind-repo-${esc(model.id)}">上游仓库 ID</label>
            <input id="bind-repo-${esc(model.id)}" type="text" data-bind-field="repo_id" data-model="${esc(model.id)}" value="${esc(form.repo_id)}" placeholder="owner/repository" autocomplete="off" spellcheck="false" />
          </div>
          <div class="field">
            <label for="bind-rev-${esc(model.id)}">版本 / 分支</label>
            <input id="bind-rev-${esc(model.id)}" type="text" data-bind-field="revision" data-model="${esc(model.id)}" value="${esc(form.revision)}" placeholder="${DEFAULT_REVISION(form.provider)}" autocomplete="off" spellcheck="false" />
          </div>
          <div class="field" style="grid-column:1/-1">
            <label for="bind-token-${esc(model.id)}">访问令牌（可选）</label>
            <input id="bind-token-${esc(model.id)}" type="password" data-bind-field="token" data-model="${esc(model.id)}" value="${esc(form.token)}" placeholder="仅用于受限 / 需授权仓库，不保存" autocomplete="new-password" spellcheck="false" />
          </div>
        </div>
        ${state.error ? `<div class="panel-error" role="alert">${icon("alert", 13)}<span>${esc(state.error)}</span></div>` : ""}
        <div class="actions-row">
          <button type="submit" class="btn btn-primary" data-action="submit-bind" data-model="${esc(model.id)}" ${state.verifying[model.id] ? "disabled" : ""}>${state.verifying[model.id] ? `${icon("refresh", 13, "spin")}正在校验…` : `${icon("shield-check", 13)}${editing ? "保存绑定并校验" : "绑定上游并校验"}`}</button>
          ${editing ? `<button type="button" class="btn btn-secondary" data-action="cancel-rebind" data-model="${esc(model.id)}">取消</button>` : ""}
        </div>
      </form>`;
  }

  function renderIntegrityPanel(model) {
    const key = modelStatusOf(model);
    const manifest = model.manifest;
    const editing = !!state.rebinding[model.id];
    const verifying = !!state.verifying[model.id];
    let body = "";
    if (!manifest || editing) {
      body = renderBindForm(model, !!manifest && editing);
    } else {
      const check = model.lastCheck;
      const counts = check;
      body = `
        <div class="provider-row">
          ${providerMark(manifest.provider)}
          <div class="provider-copy">
            <div class="provider-repo" title="${esc(manifest.repo)}">${esc(manifest.repo)}</div>
            <div class="provider-meta">${providerLabel(manifest.provider)} · ${esc(manifest.revision)} @ ${esc(shortCommit(manifest.commit))}</div>
          </div>
          <button type="button" class="rebind-link" data-action="start-rebind" data-model="${esc(model.id)}">重新绑定</button>
        </div>
        <div class="facts-row"><span>清单 ${manifest.fileCount} 个文件 · ${esc(manifest.totalLabel)}</span><span>写入于 ${esc(manifest.generatedAt)}</span></div>
        <p class="panel-note">隐藏清单 <code>.mirrorx-integrity.json</code> 只记录上游来源、版本、commit 与文件哈希，不包含 Token；不会修改模型文件。</p>
        ${state.error ? `<div class="panel-error" role="alert">${icon("alert", 13)}<span>${esc(state.error)}</span></div>` : ""}
        ${verifying ? `
          <div class="check-summary">
            <div class="check-head"><strong>正在校验本地文件与上游…</strong><span>${esc(manifest.repo)}</span></div>
            <div class="progress"><i style="width:45%"></i></div>
            <p class="ok-line" style="color:var(--primary)">${icon("refresh", 13, "spin")}逐文件读取并计算哈希中，可在任务台账查看日志</p>
          </div>` : check ? `
          <div class="check-summary">
            <div class="check-head"><strong>${check.checkedAt === "刚刚" ? "本次校验结果" : "上次校验结果"}</strong><span>${esc(check.checkedAt)}</span></div>
            <div class="count-row">
              <span class="count-chip is-good">${icon("shield-check", 11)} 已通过 <strong>${check.verified}/${check.expected}</strong></span>
              ${check.missing ? `<span class="count-chip is-bad">缺失 <strong>${check.missing}</strong></span>` : ""}
              ${check.extra ? `<span class="count-chip is-bad">多出 <strong>${check.extra}</strong></span>` : ""}
              ${check.modified ? `<span class="count-chip is-bad">哈希不一致 <strong>${check.modified}</strong></span>` : ""}
              ${check.size_mismatch ? `<span class="count-chip is-bad">大小不一致 <strong>${check.size_mismatch}</strong></span>` : ""}
            </div>
            ${check.status === "consistent" ? `<p class="ok-line">${icon("shield-check", 13)}本地文件与上游逐文件哈希一致，未发现缺失、多出或修改。</p>` : ""}
            ${check.commitChanged ? `<div class="drift-line">${icon("alert", 13)}<span>上游 commit 已变化：<code>${esc(shortCommit(check.manifestCommit || manifest.commit))}</code> → <code>${esc(shortCommit(check.upstreamCommit))}</code>。本地文件已按最新上游清单比对。</span></div>` : ""}
            ${model.issues?.length ? `
              <div class="issue-list">
                <div class="issue-list-head"><span>差异明细 · ${model.issues.length} 项</span><span>只显示前 ${Math.min(model.issues.length, 8)} 项</span></div>
                ${model.issues.slice(0, 8).map((issue) => `
                  <div class="issue-row">
                    <span class="issue-kind ${issue.type === "extra" ? "is-extra" : issue.type === "size_mismatch" ? "is-size" : ""}">${issue.type === "missing" ? "缺失" : issue.type === "extra" ? "多出" : issue.type === "modified" ? "哈希不一致" : "大小不一致"}</span>
                    <div class="issue-copy"><div class="issue-path">${esc(issue.path)}</div><div class="issue-detail">${esc(issue.detail)}</div></div>
                  </div>`).join("")}
              </div>` : ""}
          </div>` : `<p class="ok-line" style="color:var(--muted)">${icon("info", 13)}尚未校验。点击下方按钮开始与上游比对本地文件。</p>`}
        <div class="actions-row">
          <button type="button" class="btn btn-primary" data-action="verify-model" data-model="${esc(model.id)}" ${verifying ? "disabled" : ""}>${icon(verifying ? "refresh" : check ? "refresh" : "shield-check", 13, verifying ? "spin" : "")}${verifying ? "正在校验…" : check ? "重新校验" : "校验完整性"}</button>
          ${verifying ? `<span class="busy-text">正在计算本地文件哈希并与上游比对，大模型可能需要几分钟…</span>` : ""}
        </div>`;
    }
    return `
      <section class="integrity-panel" aria-label="上游一致性与完整性">
        <div class="integrity-head">
          <div class="integrity-title"><span class="integrity-icon">${icon("shield-check", 15)}</span><div><h3>上游一致性与完整性</h3><p>按上游文件清单逐文件核对大小与哈希，结果保存在模型目录的隐藏清单中。</p></div></div>
          ${integrityBadge(model)}
        </div>
        ${body}
      </section>`;
  }

  function renderModelDrawer(modelId) {
    const model = MODELS.find((item) => item.id === modelId);
    if (!model) return "";
    const key = modelStatusOf(model);
    const meta = MODEL_STATUS[key] || MODEL_STATUS.unbound;
    return `
      <div class="drawer-backdrop" data-drawer-backdrop>
        <aside class="drawer" role="dialog" aria-modal="true" aria-label="${esc(model.name)} 模型详情">
          ${drawerTop("MODEL DETAIL", "资产详情")}
          <div class="drawer-scroll">
            <div class="drawer-hero">
              ${modelMark(model, "xl")}
              <div class="drawer-hero-copy">
                <div class="drawer-overline"><span class="readonly-overline">${icon("shield", 11)}只读模型资产</span><span>·</span><span>${esc(model.kind)}</span></div>
                <h2>${esc(model.name)}</h2>
                <p class="sub">${esc(model.family)} · ${esc(model.repo)}</p>
              </div>
            </div>
            <div class="drawer-tags">
              ${model.formats.map((format) => `<span class="chip chip-blue">${esc(format)}</span>`).join("")}
              <span class="chip chip-outline">${model.files} 个文件</span>
            </div>
            <div class="notice">${icon("shield-check", 15)}<div><strong>只读模型文件</strong><span>MirrorX 不会修改、移动或删除模型文件；仅可能写入隐藏校验清单 <code>.mirrorx-integrity.json</code>。</span></div></div>
            <div class="path-block">
              <div class="path-head"><span>模型完整路径</span><button type="button" data-action="copy-path" data-path="${esc(model.path)}">${icon("copy", 11)}复制</button></div>
              <code>${esc(model.path)}</code>
            </div>
            ${renderIntegrityPanel(model)}
            <div class="metric-grid">
              <div class="metric"><div class="metric-label">${icon("download", 12)} 实际体积</div><div class="metric-value">${esc(model.sizeLabel)}</div></div>
              <div class="metric"><div class="metric-label">${icon("layers", 12)} 文件数量</div><div class="metric-value">${model.files}<em> 个</em></div></div>
              <div class="metric"><div class="metric-label">${icon("clock", 12)} 最近更新</div><div class="metric-value" style="font-size:10.5px">${esc(model.updated)}</div></div>
            </div>
            <div class="drawer-section">
              <div class="section-head"><h3>模型配置</h3><span class="meta">读取自目录内配置文件</span></div>
              <div class="config-grid">
                ${model.config.map(([label, value]) => `<div class="config-item"><div class="config-label">${esc(label)}</div><div class="config-value">${esc(value)}</div></div>`).join("")}
              </div>
            </div>
            <div class="drawer-section">
              <div class="section-head"><h3>文件</h3><span class="meta">${model.files} 个文件 · 隐藏文件与 SDK 缓存不展示</span></div>
              <div class="file-list">
                ${model.fileList.map((file) => `<div class="file-row"><span class="file-icon">${icon(file.name.endsWith(".json") ? "file" : "box", 13)}</span><span class="file-name">${esc(file.name)}</span><span class="file-meta">${esc(file.size)}</span></div>`).join("")}
              </div>
              ${model.files > model.fileList.length ? `<p class="panel-note">还有 ${model.files - model.fileList.length} 个文件，展开后查看全部。</p>` : ""}
            </div>
          </div>
          <div class="drawer-footer">
            <button type="button" class="btn btn-primary" data-action="copy-path" data-path="${esc(model.path)}">${icon("copy", 14)}复制完整路径</button>
            <button type="button" class="btn btn-secondary" data-action="close-drawer">关闭</button>
          </div>
        </aside>
      </div>`;
  }

  function openDownloadModal(prefill = {}) {
    const provider = prefill.provider || "huggingface";
    state.drawer = null;
    state.error = null;
    state.modal = {
      type: "download",
      form: {
        provider,
        repo_id: prefill.repo || "",
        revision: prefill.revision || DEFAULT_REVISION(provider),
        dir_name: prefill.dir || (prefill.repo ? prefill.repo.split("/").pop() : ""),
        allow: "",
        ignore: "",
        token: "",
      },
      autoDir: !prefill.dir,
    };
    renderOverlay();
    requestAnimationFrame(() => $(`[data-field="repo_id"]`)?.focus());
  }

  function openImportModal() {
    state.drawer = null;
    state.error = null;
    state.modal = { type: "import", form: { file: "deepseek-r1-export.tar" }, error: null };
    renderOverlay();
  }

  function openTaskCreateModal() {
    state.drawer = null;
    state.error = null;
    state.modal = { type: "taskCreate", form: { source_image: "", target_image: "", schedule: "" }, error: null };
    renderOverlay();
  }

  function renderDownloadModal() {
    const form = state.modal.form;
    return `
      <div class="modal-backdrop" data-modal-backdrop>
        <div class="modal wide" role="dialog" aria-modal="true" aria-labelledby="download-modal-title">
          <div class="modal-head">
            <div><h2 id="download-modal-title">下载模型到模型库</h2><p>下载进入统一任务队列；完成后自动登记模型库并写入隐藏上游清单。</p></div>
            <button type="button" class="icon-btn" aria-label="关闭下载对话框" data-action="close-modal">${icon("x", 17)}</button>
          </div>
          <div class="modal-body">
            <form data-download-form novalidate>
              <div class="field">
                <label>模型来源</label>
                <div class="segmented provider-picker" style="display:flex;width:100%">
                  ${["huggingface", "modelscope"].map((provider) => `<button type="button" class="${form.provider === provider ? "is-active" : ""}" data-action="download-provider" data-provider="${provider}"><img src="./assets/${PROVIDERS[provider].icon}" alt="" />${providerLabel(provider)}</button>`).join("")}
                </div>
              </div>
              <div class="form-grid" style="margin-top:11px">
                <div class="field" style="grid-column:1/-1">
                  <label for="dl-repo">上游仓库 ID</label>
                  <input id="dl-repo" type="text" data-field="repo_id" value="${esc(form.repo_id)}" placeholder="owner/repository" autocomplete="off" spellcheck="false" />
                </div>
                <div class="field">
                  <label for="dl-revision">版本 / 分支</label>
                  <input id="dl-revision" type="text" data-field="revision" value="${esc(form.revision)}" placeholder="${DEFAULT_REVISION(form.provider)}" autocomplete="off" spellcheck="false" />
                </div>
                <div class="field">
                  <label for="dl-dir">写入目录名</label>
                  <input id="dl-dir" type="text" data-field="dir_name" value="${esc(form.dir_name)}" placeholder="默认取仓库名" autocomplete="off" spellcheck="false" />
                </div>
                <div class="field">
                  <label for="dl-allow">包含文件规则（可选）</label>
                  <input id="dl-allow" type="text" data-field="allow" value="${esc(form.allow)}" placeholder="例如 *.safetensors, *.json" autocomplete="off" spellcheck="false" />
                </div>
                <div class="field">
                  <label for="dl-ignore">排除文件规则（可选）</label>
                  <input id="dl-ignore" type="text" data-field="ignore" value="${esc(form.ignore)}" placeholder="例如 *.h5, *.msgpack" autocomplete="off" spellcheck="false" />
                </div>
                <div class="field" style="grid-column:1/-1">
                  <label for="dl-token">访问令牌（可选）</label>
                  <input id="dl-token" type="password" data-field="token" value="${esc(form.token)}" placeholder="仅用于受限 / 需授权仓库；不保存" autocomplete="new-password" spellcheck="false" />
                </div>
              </div>
              ${state.error ? `<div class="panel-error" role="alert">${icon("alert", 13)}<span>${esc(state.error)}</span></div>` : ""}
              <p class="form-note">目标根目录固定为 <code>/mnt/model</code>，仅允许写入根目录下直接一级的新目录；不会覆盖已有非受管目录。Token 只用于本次任务，不写入任务参数、日志或清单。</p>
            </form>
          </div>
          <div class="modal-foot">
            <button type="button" class="btn btn-secondary" data-action="close-modal">取消</button>
            <button type="button" class="btn btn-primary" data-action="submit-download">${icon("download", 14)}开始下载</button>
          </div>
        </div>
      </div>`;
  }

  function renderImportModal() {
    return `
      <div class="modal-backdrop" data-modal-backdrop>
        <div class="modal" role="dialog" aria-modal="true" aria-labelledby="import-modal-title">
          <div class="modal-head">
            <div><h2 id="import-modal-title">导入离线镜像包</h2><p>从受控收件目录读取 tar + bundle.json，校验通过后再进入本地镜像仓。</p></div>
            <button type="button" class="icon-btn" aria-label="关闭导入对话框" data-action="close-modal">${icon("x", 17)}</button>
          </div>
          <div class="modal-body">
            <div class="dropzone">
              <span class="big-icon">${icon("upload", 18)}</span>
              <strong>将离线镜像包放进收件目录</strong>
              <span>受控目录 <code>IMAGE_IMPORT_DIR/incoming/</code> · 原型中点击下方按钮模拟导入</span>
            </div>
            <div class="form-grid one" style="margin-top:11px">
              <div class="field">
                <label for="import-file">离线包文件名</label>
                <input id="import-file" type="text" data-field="file" value="${esc(state.modal.form.file)}" placeholder="example-export.tar" autocomplete="off" spellcheck="false" />
              </div>
            </div>
            ${state.error ? `<div class="panel-error" role="alert">${icon("alert", 13)}<span>${esc(state.error)}</span></div>` : ""}
            <p class="form-note">导入任务会校验 tar sha256、bundle.json、OCI manifest digest 与每个 blob 的 sha256；不会自动推送 Registry。</p>
          </div>
          <div class="modal-foot">
            <button type="button" class="btn btn-secondary" data-action="close-modal">取消</button>
            <button type="button" class="btn btn-primary" data-action="submit-import">${icon("shield-check", 14)}校验并导入</button>
          </div>
        </div>
      </div>`;
  }

  function renderTaskCreateModal() {
    const form = state.modal.form;
    return `
      <div class="modal-backdrop" data-modal-backdrop>
        <div class="modal" role="dialog" aria-modal="true" aria-labelledby="task-modal-title">
          <div class="modal-head">
            <div><h2 id="task-modal-title">新建镜像摆渡任务</h2><p>保留 MirrorX 现有的镜像同步能力；新任务仍在同一摆渡任务台账中执行。</p></div>
            <button type="button" class="icon-btn" aria-label="关闭任务对话框" data-action="close-modal">${icon("x", 17)}</button>
          </div>
          <div class="modal-body">
            <form data-task-form novalidate>
              <div class="form-grid one">
                <div class="field">
                  <label for="task-source">源镜像</label>
                  <input id="task-source" type="text" data-field="source_image" value="${esc(form.source_image)}" placeholder="docker.io/library/nginx:latest" autocomplete="off" spellcheck="false" />
                </div>
                <div class="field">
                  <label for="task-target">目标镜像</label>
                  <input id="task-target" type="text" data-field="target_image" value="${esc(form.target_image)}" placeholder="harbor.local/base/nginx:latest" autocomplete="off" spellcheck="false" />
                </div>
                <div class="field">
                  <label for="task-schedule">调度</label>
                  <select id="task-schedule" data-field="schedule">
                    <option value="" ${!form.schedule ? "selected" : ""}>单次执行</option>
                    <option value="0 2 * * *" ${form.schedule ? "selected" : ""}>每天 02:00（定时）</option>
                  </select>
                </div>
              </div>
              ${state.error ? `<div class="panel-error" role="alert">${icon("alert", 13)}<span>${esc(state.error)}</span></div>` : ""}
              <p class="form-note">这个入口只用于演示原有镜像摆渡任务的延续；仓库级同步与定时任务在正式版本中继续保留。</p>
            </form>
          </div>
          <div class="modal-foot">
            <button type="button" class="btn btn-secondary" data-action="close-modal">取消</button>
            <button type="button" class="btn btn-primary" data-action="submit-task">${icon("plus", 14)}创建任务</button>
          </div>
        </div>
      </div>`;
  }

  function renderModal() {
    if (state.modal.type === "download") return renderDownloadModal();
    if (state.modal.type === "import") return renderImportModal();
    if (state.modal.type === "taskCreate") return renderTaskCreateModal();
    return "";
  }

  function renderView() {
    if (state.page === "tasks") view.innerHTML = renderTasksPage();
    else if (state.page === "images") view.innerHTML = renderImagesPage();
    else view.innerHTML = renderModelsPage();
  }

  /* ── toasts / simulation ────────────────────────────────────── */

  function toast(message, tone = "info") {
    const node = document.createElement("div");
    node.className = `toast ${tone === "success" ? "is-success" : tone === "error" ? "is-error" : ""}`;
    node.innerHTML = `${icon(tone === "success" ? "check" : tone === "error" ? "alert" : "info", 14)}<span>${esc(message)}</span>`;
    toastRoot.appendChild(node);
    window.setTimeout(() => node.remove(), 3200);
  }

  function addTask(task) {
    const next = {
      id: nextTaskId(),
      kind: "image_sync",
      source: "",
      target: "",
      sub: "",
      trigger: "单次",
      lastRun: "刚刚",
      status: "queued",
      progress: { percent: 0, meta: "已进入队列", eta: "" },
      logs: [],
      ...task,
    };
    tasks.unshift(next);
    return next;
  }

  function openTaskDrawer(taskId) {
    state.drawer = { type: "task", id: Number(taskId) };
    state.modal = null;
    renderOverlay();
  }

  function startVerify(modelId) {
    const model = MODELS.find((item) => item.id === modelId);
    if (!model || !model.manifest || state.verifying[modelId]) return;
    state.error = null;
    state.verifying[modelId] = true;
    state.rebinding[modelId] = false;
    renderAll();
    window.setTimeout(() => {
      delete state.verifying[modelId];
      if (!model.lastCheck) {
        model.lastCheck = { status: "consistent", checkedAt: "刚刚", verified: model.manifest.fileCount, expected: model.manifest.fileCount, missing: 0, extra: 0, modified: 0, size_mismatch: 0, unreadable: 0, commitChanged: false };
      } else {
        model.lastCheck = { ...model.lastCheck, checkedAt: "刚刚" };
      }
      renderAll();
      if (model.lastCheck.status === "consistent") toast(`完整性校验完成：${model.lastCheck.verified}/${model.lastCheck.expected} 个文件一致`, "success");
      else if (model.lastCheck.status === "upstream_changed") toast("校验完成：本地文件与最新上游一致，但上游 commit 已更新", "warning");
      else toast("校验完成：仍然存在差异，请查看差异明细", "error");
    }, 1500);
  }

  function submitBind(modelId) {
    const model = MODELS.find((item) => item.id === modelId);
    const form = state.bindForms[modelId];
    if (!model || !form) return;
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*\/[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(form.repo_id.trim())) {
      state.error = "仓库 ID 格式应为 owner/repository，例如 Qwen/Qwen3-8B。";
      renderOverlay();
      return;
    }
    state.error = null;
    model.manifest = {
      provider: form.provider,
      repo: form.repo_id.trim(),
      revision: form.revision.trim() || DEFAULT_REVISION(form.provider),
      commit: "a17c9e04d6b2",
      fileCount: model.files,
      totalLabel: model.sizeLabel,
      generatedAt: "刚刚",
      source: "bind",
    };
    model.lastCheck = null;
    model.issues = [];
    state.rebinding[modelId] = false;
    state.verifying[modelId] = true;
    toast("上游隐藏清单已写入，正在开始校验…", "success");
    renderAll();
    window.setTimeout(() => {
      delete state.verifying[modelId];
      model.lastCheck = { status: "consistent", checkedAt: "刚刚", verified: model.manifest.fileCount, expected: model.manifest.fileCount, missing: 0, extra: 0, modified: 0, size_mismatch: 0, unreadable: 0, commitChanged: false };
      renderAll();
      toast(`完整性校验完成：${model.lastCheck.verified}/${model.lastCheck.expected} 个文件一致`, "success");
    }, 1600);
  }

  /* ── action handling ────────────────────────────────────────── */

  function clearSearch() {
    state.query = "";
    searchInput.value = "";
    renderView();
  }

  function handleViewClick(event) {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const actionEl = target.closest("[data-action]");
    if (actionEl) {
      const action = actionEl.dataset.action;
      if (action === "task-filter") { state.taskFilter = actionEl.dataset.filter; renderView(); return; }
      if (action === "bundle-filter") { state.bundleFilter = actionEl.dataset.filter; renderView(); return; }
      if (action === "subtab") { setRoute(state.page, actionEl.dataset.tab); return; }
      if (action === "select-registry") { state.registry = actionEl.dataset.id; renderView(); return; }
      if (action === "download-model") {
        openDownloadModal({ provider: actionEl.dataset.provider, repo: actionEl.dataset.repo, revision: actionEl.dataset.revision });
        return;
      }
      if (action === "discover-provider") {
        state.discoverProvider = actionEl.dataset.value || "all";
        renderView();
        return;
      }
      if (action === "refresh-discovery") { toast("热榜已刷新（原型）；正式版本将遵守缓存 TTL 与端点回退", "success"); return; }
      if (action === "suggest-search") {
        state.query = actionEl.dataset.q || "";
        searchInput.value = state.query;
        renderHeader(); renderView();
        return;
      }
      if (action === "clear-task-filter") { state.taskFilter = "all"; state.query = ""; searchInput.value = ""; renderView(); return; }
      if (action === "clear-bundle-filter") { state.bundleFilter = "all"; state.query = ""; searchInput.value = ""; renderView(); return; }
      if (action === "clear-model-filter") { state.modelFamily = "all"; state.modelStatus = "all"; state.query = ""; searchInput.value = ""; renderView(); return; }
      if (action === "clear-search") { clearSearch(); return; }
      if (action === "open-task") { openTaskDrawer(actionEl.dataset.id); return; }
      if (action === "retry-task") {
        const task = tasks.find((item) => item.id === Number(actionEl.dataset.id));
        if (task) { task.status = "queued"; task.lastRun = "刚刚"; task.error = null; task.progress = { percent: 0, meta: "已重新进入队列", eta: "" }; renderView(); toast(`已重新排队任务 #${task.id}`, "success"); }
        return;
      }
      if (action === "open-import") { openImportModal(); return; }
      if (action === "bundle-push" || action === "bundle-export" || action === "bundle-verify" || action === "bundle-delete") {
        handleBundleAction(action, actionEl.dataset.id);
        return;
      }
      if (action === "registry-sync" || action === "registry-export") {
        handleRegistryAction(action, actionEl.dataset);
        return;
      }
      if (action === "toast") { toast(actionEl.dataset.message || "原型交互"); return; }
      if (action === "task-check") return;
      return;
    }
    const openEl = target.closest("[data-open]");
    if (openEl) {
      const [type, ...rest] = openEl.dataset.open.split(":");
      if (type === "task") openTaskDrawer(rest[0]);
      else if (type === "bundle") { state.drawer = { type: "bundle", id: rest[0] }; renderOverlay(); }
      else if (type === "model") {
        state.drawer = { type: "model", id: rest[0] };
        state.error = null;
        state.rebinding[rest[0]] = false;
        state.bindForms[rest[0]] = undefined;
        renderOverlay();
      } else if (type === "registry") {
        toast(`原型：打开 ${rest.join(":")} 镜像详情`);
      }
    }
  }

  function handleBundleAction(action, id) {
    const bundle = BUNDLES.find((item) => item.id === id);
    if (!bundle) return;
    if (action === "bundle-push") {
      const task = addTask({ kind: "image_bundle_push", source: bundle.name, target: "harbor.local/ascend/" + bundle.name.split("/").pop().split(":")[0] + ":" + (bundle.name.split(":").pop() || "latest"), sub: "本地镜像仓 → 目标 Registry · 保留原始 digest", logs: [`[mirrorx] 开始推送 ${bundle.name} 到目标 Registry`, "[mirrorx] 保留多架构 manifest 与原始 digest"] });
      toast(`已创建镜像推送任务 #${task.id}`, "success");
      return;
    }
    if (action === "bundle-export") {
      const task = addTask({ kind: "image_bundle_export", source: bundle.source, target: `${bundle.name.split("/").pop().replace(":", "-")}.tar`, sub: "OCI layout → 离线包 · 多架构", logs: [`[mirrorx] 从本地镜像仓导出 ${bundle.name}`] });
      bundle.state = "exported";
      bundle.createdAt = "刚刚";
      renderAll();
      toast(`已创建离线镜像包导出任务 #${task.id}`, "success");
      return;
    }
    if (action === "bundle-verify") {
      toast(`已校验 ${bundle.name}：manifest 与 ${bundle.blobs} 个 blob digest 全部通过`, "success");
      return;
    }
    if (action === "bundle-delete") {
      toast("原型：删除本地镜像包需要二次确认；这里不会真正删除数据", "warning");
    }
  }

  function handleRegistryAction(action, data) {
    if (action === "registry-sync") {
      const task = addTask({ kind: "image_sync", source: `${data.registry}/${data.repo}:${data.tag}`, target: `harbor.local/${data.repo.split("/").pop()}:${data.tag}`, sub: "Registry 浏览 → 镜像同步任务", trigger: "单次", logs: [`[mirrorx] 从 Registry 浏览创建同步任务`, `[mirrorx] 源 ${data.registry}/${data.repo}:${data.tag}`] });
      toast(`已创建镜像同步任务 #${task.id}`, "success");
      return;
    }
    if (action === "registry-export") {
      const task = addTask({ kind: "image_bundle_export", source: `${data.registry}/${data.repo}:${data.tag}`, target: `${data.repo.split("/").pop()}-${data.tag}.tar`, sub: "Registry → OCI layout → 离线镜像包", logs: [`[mirrorx] 从 Registry 浏览创建离线导出任务`, `[mirrorx] 源 ${data.registry}/${data.repo}:${data.tag}`] });
      toast(`已创建离线镜像包导出任务 #${task.id}`, "success");
    }
  }

  function handleOverlayClick(event) {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    if (target.matches("[data-drawer-backdrop]")) { state.drawer = null; renderOverlay(); return; }
    if (target.matches("[data-modal-backdrop]")) { state.modal = null; state.error = null; renderOverlay(); return; }
    const actionEl = target.closest("[data-action]");
    if (!actionEl) return;
    const action = actionEl.dataset.action;
    if (action === "close-drawer") { state.drawer = null; renderOverlay(); return; }
    if (action === "close-modal") { state.modal = null; state.error = null; renderOverlay(); return; }
    if (action === "verify-model") { startVerify(actionEl.dataset.model); return; }
    if (action === "start-rebind") {
      const model = MODELS.find((item) => item.id === actionEl.dataset.model);
      if (!model || !model.manifest) return;
      state.bindForms[model.id] = { provider: model.manifest.provider, repo_id: model.manifest.repo, revision: model.manifest.revision, token: "" };
      state.rebinding[model.id] = true;
      state.error = null;
      renderOverlay();
      return;
    }
    if (action === "cancel-rebind") { state.rebinding[actionEl.dataset.model] = false; state.error = null; renderOverlay(); return; }
    if (action === "bind-provider") {
      const modelId = actionEl.dataset.model;
      const form = state.bindForms[modelId];
      if (!form) return;
      const previousDefault = DEFAULT_REVISION(form.provider);
      form.provider = actionEl.dataset.provider || "huggingface";
      if (!form.revision || form.revision === previousDefault) form.revision = DEFAULT_REVISION(form.provider);
      renderOverlay();
      return;
    }
    if (action === "submit-bind") { submitBind(actionEl.dataset.model); return; }
    if (action === "download-provider") {
      const form = state.modal?.form;
      if (!form) return;
      const previousDefault = DEFAULT_REVISION(form.provider);
      form.provider = actionEl.dataset.provider || "huggingface";
      if (!form.revision || form.revision === previousDefault) form.revision = DEFAULT_REVISION(form.provider);
      renderOverlay();
      return;
    }
    if (action === "submit-download") { submitDownload(); return; }
    if (action === "submit-import") { submitImport(); return; }
    if (action === "submit-task") { submitTaskCreate(); return; }
    if (action === "bundle-push" || action === "bundle-export" || action === "bundle-verify" || action === "bundle-delete") { handleBundleAction(action, actionEl.dataset.id); return; }
    if (action === "copy-path") { toast("已复制完整路径（原型）", "success"); return; }
  }

  function submitDownload() {
    const modal = state.modal;
    if (!modal || modal.type !== "download") return;
    const form = modal.form;
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*\/[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(form.repo_id.trim())) {
      state.error = "仓库 ID 格式应为 owner/repository，例如 Qwen/Qwen3-8B。";
      renderOverlay();
      return;
    }
    const dir = form.dir_name.trim() || form.repo_id.trim().split("/").pop();
    const task = addTask({
      kind: "model_pull",
      source: form.repo_id.trim(),
      target: `/mnt/model/${dir}`,
      sub: `${providerLabel(form.provider)} · ${form.revision.trim() || DEFAULT_REVISION(form.provider)} · 完成后自动写清单`,
      trigger: "单次",
      logs: [`[mirrorx] 已创建模型下载任务：${form.repo_id.trim()} → /mnt/model/${dir}`, `[mirrorx] Provider=${providerLabel(form.provider)} revision=${form.revision.trim() || DEFAULT_REVISION(form.provider)}`, "[mirrorx] 等待模型下载队列槽位"],
    });
    state.modal = null;
    state.error = null;
    renderOverlay();
    toast(`已创建模型下载任务 #${task.id}，可在任务台账查看进度`, "success");
  }

  function submitImport() {
    const modal = state.modal;
    if (!modal || modal.type !== "import") return;
    const file = String(modal.form.file || "").trim();
    if (!file) { state.error = "请填写离线包文件名。"; renderOverlay(); return; }
    const task = addTask({ kind: "image_bundle_import", source: `incoming/${file}`, target: file.replace(/\.tar$/, ""), sub: "校验 tar / OCI digest 后写入本地镜像仓", logs: [`[mirrorx] 已创建离线镜像包导入任务`, `[mirrorx] 读取受控目录 incoming/${file}`, "[mirrorx] 校验 tar sha256 与 OCI blob digest"] });
    state.modal = null;
    state.error = null;
    renderOverlay();
    toast(`已创建离线镜像包导入任务 #${task.id}`, "success");
  }

  function submitTaskCreate() {
    const modal = state.modal;
    if (!modal || modal.type !== "taskCreate") return;
    const form = modal.form;
    if (!form.source_image.trim() || !form.target_image.trim()) {
      state.error = "请填写源镜像与目标镜像。";
      renderOverlay();
      return;
    }
    const task = addTask({ kind: "image_sync", source: form.source_image.trim(), target: form.target_image.trim(), sub: form.schedule ? "定时镜像摆渡 · cst 02:00" : "单次镜像摆渡", trigger: form.schedule ? "定时" : "单次", logs: [`[mirrorx] 创建镜像摆渡任务`, `[mirrorx] ${form.source_image.trim()} → ${form.target_image.trim()}`] });
    state.modal = null;
    state.error = null;
    renderOverlay();
    toast(`已创建镜像摆渡任务 #${task.id}`, "success");
  }

  /* ── header interactions & input handlers ───────────────────── */

  function handlePrimary() {
    const action = primaryBtn.dataset.action;
    if (action === "open-task-create") openTaskCreateModal();
    else if (action === "open-import") openImportModal();
    else if (action === "open-download") openDownloadModal();
  }

  function bindHeader() {
    $$(".nav-btn").forEach((button) => button.addEventListener("click", () => setRoute(button.dataset.nav)));
    $(".brand").addEventListener("click", (event) => { event.preventDefault(); setRoute("tasks"); });
    primaryBtn.addEventListener("click", handlePrimary);
    themeToggle.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem("mirrorx-prototype-theme", next); } catch {}
      renderHeader();
    });
    searchInput.addEventListener("input", (event) => {
      state.query = event.target.value;
      renderView();
    });
    document.addEventListener("keydown", (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        searchInput.focus();
        searchInput.select();
        return;
      }
      if (event.key === "Escape") {
        if (state.modal) { state.modal = null; state.error = null; renderOverlay(); return; }
        if (state.drawer) { state.drawer = null; renderOverlay(); return; }
        if (state.query) clearSearch();
      }
    });
    window.addEventListener("hashchange", applyRoute);
  }

  function bindDelegates() {
    view.addEventListener("click", handleViewClick);
    view.addEventListener("change", (event) => {
      const target = event.target;
      if (!(target instanceof HTMLElement)) return;
      if (target.matches("[data-filter]")) {
        state[target.dataset.filter] = target.value;
        renderView();
      } else if (target.matches("[data-discover-sort]")) {
        state.discoverSort = target.value;
        renderView();
      }
    });
    overlay.addEventListener("click", handleOverlayClick);
    overlay.addEventListener("input", (event) => {
      const target = event.target;
      if (!(target instanceof HTMLElement)) return;
      if (state.modal && target.matches("[data-field]")) {
        const field = target.dataset.field;
        if (state.modal.type === "download" && field === "repo_id") {
          const repo = target.value;
          if (state.modal.autoDir) {
            const dirInput = overlay.querySelector('[data-field="dir_name"]');
            if (dirInput) dirInput.value = repo.split("/").pop() || "";
            state.modal.form.dir_name = repo.split("/").pop() || "";
          }
        }
        if (state.modal.type === "download" && field === "dir_name") state.modal.autoDir = false;
        state.modal.form[field] = target.value;
        if (state.error) { state.error = null; }
        return;
      }
      if (target.matches("[data-bind-field]")) {
        const modelId = target.dataset.model;
        if (!state.bindForms[modelId]) return;
        state.bindForms[modelId][target.dataset.bindField] = target.value;
        if (state.error) state.error = null;
      }
    });
    overlay.addEventListener("change", (event) => {
      const target = event.target;
      if (target instanceof HTMLElement && state.modal && target.matches("[data-field]") && target.tagName === "SELECT") {
        state.modal.form[target.dataset.field] = target.value;
      }
    });
    overlay.addEventListener("submit", (event) => event.preventDefault());
  }

  function init() {
    try {
      const saved = localStorage.getItem("mirrorx-prototype-theme");
      if (saved === "light" || saved === "dark") document.documentElement.dataset.theme = saved;
    } catch {}
    if (!location.hash) history.replaceState(null, "", "#/tasks");
    bindHeader();
    bindDelegates();
    applyRoute();
  }

  init();
})();
