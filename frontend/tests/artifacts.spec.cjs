// @ts-check
const { test, expect } = require("@playwright/test");

const now = "2026-12-24T08:00:00Z";

function makeTask(overrides = {}) {
  return {
    id: 1, source_image: "docker.io/library/nginx:latest", target_image: "harbor.local/demo/nginx:latest",
    schedule: "", task_type: "once", status: "active", src_tls_verify: true, dest_tls_verify: true,
    last_run_time: null, last_status: "success", created_at: now, updated_at: now,
    kind: "image_sync", phase: "completed", progress_current: 0, progress_total: 0, ...overrides,
  };
}

const MODEL = {
  id: "public:Qwen3-Demo", name: "Qwen3-Demo", root: "public", root_id: "public", root_label: "模型库",
  path: "/mnt/model/Qwen3-Demo", kind: "model", kind_label: "文本生成模型", family: "Qwen",
  formats: ["safetensors", "transformers"], capabilities: ["chat"], size_bytes: 2_500_000_000, file_count: 12,
  modified_at: now, metadata: { architecture: "Qwen3ForCausalLM", architecture_label: "Qwen3ForCausalLM", context_length: "32768" },
  top_dirs: [], manifest: null, last_check: null, bound: false, status: "unbound",
};

const MANIFEST = {
  provider: "huggingface", repo_id: "Qwen/Qwen3-Demo", revision: "main", commit: "abcdef1234567890",
  generated_at: now, source: "bind", file_count: 12, total_bytes: 2_500_000_000, manifest_file: ".mirrorx-integrity.json",
};

const CONSISTENT = {
  status: "consistent", checked_at: now, upstream_commit: "abcdef1234567890", commit_changed: false,
  manifest_commit: "abcdef1234567890", counts: { expected_files: 12, local_files: 12, verified: 12, missing: 0, extra: 0, modified: 0, size_mismatch: 0, unreadable: 0 }, issues: [],
};

function discoveryItem(provider) {
  const label = provider === "huggingface" ? "Hugging Face" : "ModelScope";
  return {
    id: "Qwen/Qwen3-Demo", provider, provider_label: label, author: "Qwen", name: "Qwen3-Demo",
    url: `https://example.test/${provider}/Qwen/Qwen3-Demo`, downloads: 120000, likes: provider === "huggingface" ? 800 : null,
    stars: provider === "modelscope" ? 900 : null, trending_score: null, task: "text-generation", task_label: "文本生成",
    tags: ["safetensors"], gated: false, description: "小而强的示例模型。", updated_at: now,
  };
}

async function mockApi(page) {
  const state = { bound: false, verifyCreated: false, verifyFinished: false, requests: [] };
  await page.route(/^https?:\/\/localhost:\d+\/api\//, async (route, request) => {
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();
    let body = null;
    try { body = request.postDataJSON(); } catch { /* no body */ }
    state.requests.push({ method, path, search: url.search, body });
    const json = (data, status = 200) => route.fulfill({ status, json: data });

    if (path === "/api/health") return json({ status: "ok", version: "1.0.0" });
    if (path === "/api/tasks/stats") return json({ total: 0, active: 0, paused: 0, completed: 0, queued: 0, success: 0, failed: 0, running: 0, children_total: 0, concurrency: { max_concurrent: 3, currently_running: 0, running_task_ids: [], slots_available: 3 } });
    if (path === "/api/tasks" && method === "GET") return json({ items: [], total: 0, skip: 0, limit: 50 });
    if (path === "/api/tasks" && method === "POST") return json(makeTask({ id: 900, source_image: body.source_image, target_image: body.target_image }), 201);
    if (path === "/api/tasks/cron/describe") return json({ expression: url.searchParams.get("expr") || "", description: "解析" });

    if (path === "/api/models" && method === "GET") {
      const list = [{ ...MODEL, bound: state.bound, manifest: state.bound ? MANIFEST : null, status: state.bound ? (state.verifyFinished ? "consistent" : "verifying") : "unbound" }];
      return json({ items: list, total: 1, page: 1, page_size: 20, pages: 1, facets: { families: ["Qwen"], formats: ["safetensors", "transformers"], kinds: ["model"], statuses: ["unbound"] }, stats: { models: 1, size_bytes: 2_500_000_000, bound: state.bound ? 1 : 0, status_counts: { unbound: state.bound ? 0 : 1, consistent: state.bound && state.verifyFinished ? 1 : 0 } }, root: { available: true, path: "/mnt/model", read_only: false } });
    }
    if (path === "/api/models/refresh" && method === "POST") return json({ available: true, count: 1 });
    if (path === "/api/models/discovery/leaderboard") {
      const provider = url.searchParams.get("provider");
      return json({ provider, items: [discoveryItem(provider)], limit: 10, cached: true, fetched_at: now });
    }
    if (path === "/api/models/discovery/search") {
      const q = url.searchParams.get("q") || "";
      const provider = url.searchParams.get("provider") || "all";
      const items = (provider === "modelscope" ? [discoveryItem("modelscope")] : provider === "huggingface" ? [discoveryItem("huggingface")] : [discoveryItem("huggingface"), discoveryItem("modelscope")]).map((item) => ({ ...item, id: `Qwen/${q}`, name: q, description: `搜索结果：${q}` }));
      return json({ query: q, provider, sort: url.searchParams.get("sort") || "downloads", limit: 12, items, errors: [], sources: [], fetched_at: now, cached: false });
    }
    if (path === "/api/models/download" && method === "POST") return json(makeTask({ id: 701, kind: "model_pull", last_status: "queued", source_image: body.repo_id }), 201);
    if (path === "/api/images/sources" && method === "GET") return json({ enabled: true, sources: [], mirrors: [] });
    if (path === "/api/models/public%3AQwen3-Demo" || path === "/api/models/public:Qwen3-Demo") {
      if (method === "GET") return json({ ...MODEL, bound: state.bound, manifest: state.bound ? MANIFEST : null, last_check: state.verifyFinished ? CONSISTENT : null, status: state.bound ? (state.verifyFinished ? "consistent" : "verifying") : "unbound", files: [{ path: "config.json", size: 900, kind: "json" }, { path: "model.safetensors", size: 2_500_000_000, kind: "weights" }], files_truncated: false });
    }
    if (path.endsWith("/integrity") && method === "GET") {
      const active = state.verifyCreated && !state.verifyFinished ? { id: 702, status: "running", progress_current: 3, progress_total: 12 } : null;
      if (state.verifyCreated && active) state.verifyFinished = true;
      return json({ model_id: MODEL.id, bound: state.bound, manifest: state.bound ? MANIFEST : null, last_check: state.verifyFinished ? CONSISTENT : null, active_task: active });
    }
    if (path.endsWith("/integrity/bind") && method === "POST") {
      state.bound = true;
      return json({ model_id: MODEL.id, bound: true, manifest: MANIFEST, last_check: null, active_task: null });
    }
    if (path.endsWith("/integrity/verify") && method === "POST") {
      state.verifyCreated = true;
      return json(makeTask({ id: 702, kind: "model_verify", last_status: "queued", source_image: "Qwen/Qwen3-Demo", target_image: "上游一致性校验" }), 202);
    }
    if (path === "/api/images/bundles" && method === "GET") {
      return json({ items: [{ id: 11, bundle_name: "vllm-ascend-v0.9.2", source_ref: "quay.io/ascend/vllm-ascend:v0.9.2", manifest_digest: "sha256:1111111111111111111111111111111111111111111111111111111111111111", platforms: ["linux/arm64", "linux/amd64"], size_bytes: 1_200_000_000, state: "exported", oci_path: "/data/image-store/images/vllm-ascend-v0.9.2/oci", export_path: "/data/image-store/exports/vllm-ascend-v0.9.2.tar", sidecar_path: "/data/image-store/exports/vllm-ascend-v0.9.2.json", tar_sha256: "sha256:abc", blobs: 8, task_id: 900, error: null, created_at: now, finished_at: now }], total: 1, store_enabled: true, store_path: "/data/image-store" });
    }
    if (path === "/api/images/bundles/export" && method === "POST") return json({ task: makeTask({ id: 901, kind: "image_bundle_export", last_status: "queued", source_image: body.source_image }), bundle_name: "vllm-ascend" }, 201);
    if (path === "/api/registries" && method === "GET") return json({ items: [{ id: "quay.io", label: "quay.io", online: true, count: 2 }], total: 1 });
    if (path === "/api/registries/quay.io/images" && method === "GET") return json({ items: [{ id: "quay.io/ascend/vllm-ascend:v0.9.2", registry: "quay.io", repository: "ascend/vllm-ascend", tag: "v0.9.2", digest: "", platforms: [], size_bytes: 0, updated_at: "" }], total: 1, registry: "quay.io" });
    if (path === "/api/images/bundles/11" && method === "DELETE") return json({ ok: true });
    return json({ detail: `Not mocked: ${method} ${path}` }, 404);
  });
  return state;
}

test.describe("MirrorX artifact console", () => {
  test("top navigation preserves the task ledger and its mirror search", async ({ page }) => {
    const state = await mockApi(page);
    await page.goto("/#/tasks");
    await expect(page.getByRole("navigation", { name: "主导航" })).toBeVisible();
    await page.getByRole("button", { name: "镜像", exact: true }).click();
    await expect(page.getByRole("heading", { name: "镜像" })).toBeVisible();
    await expect(page).toHaveURL(/#\/images$/);
    await page.getByRole("button", { name: "模型", exact: true }).click();
    await expect(page.getByRole("heading", { name: "模型" })).toBeVisible();
    await expect(page).toHaveURL(/#\/models$/);
    await page.getByRole("button", { name: "摆渡任务", exact: true }).click();
    const search = page.getByPlaceholder("搜索源镜像、目标镜像或仓库…");
    await search.fill("nginx");
    await expect.poll(() => state.requests.some((req) => req.path === "/api/tasks" && req.search.includes("search=nginx"))).toBe(true);
  });

  test("model library drawer binds upstream and completes a verification task", async ({ page }) => {
    const state = await mockApi(page);
    await page.goto("/#/models");
    await expect(page.getByRole("heading", { name: "模型" })).toBeVisible();
    await expect(page.getByText("Qwen3-Demo").first()).toBeVisible();
    await expect(page.locator("tbody .status").filter({ hasText: "未绑定上游" })).toBeVisible();
    await page.locator("tr[data-open='model']").first().click();
    await expect(page.getByRole("dialog", { name: "模型详情" })).toBeVisible();
    await expect(page.getByText("只读模型资产")).toBeVisible();
    await page.getByRole("button", { name: "绑定上游", exact: true }).click();
    await page.locator("#bind-repo").fill("Qwen/Qwen3-Demo");
    await page.locator("#bind-token").fill("secret-token-for-test");
    await page.getByRole("button", { name: "绑定上游并校验", exact: true }).click();
    await expect.poll(() => state.requests.some((req) => req.path.endsWith("/integrity/bind"))).toBe(true);
    const bindRequest = state.requests.find((req) => req.path.endsWith("/integrity/bind"));
    expect(bindRequest.body.repo_id).toBe("Qwen/Qwen3-Demo");
    expect(bindRequest.body.token).toBe("secret-token-for-test");
    await expect(page.getByText("Qwen/Qwen3-Demo").first()).toBeVisible();
    await expect(page.locator(".integrity-badge")).toHaveText("一致", { timeout: 8000 });
    await expect(page.getByText("本地文件与上游逐文件哈希一致")).toBeVisible();
    expect(state.requests.some((req) => req.path.endsWith("/integrity/verify"))).toBe(true);
  });

  test("online discovery shows dual-platform hot boards, search and download prefill", async ({ page }) => {
    const state = await mockApi(page);
    await page.goto("/#/models/discover");
    await expect(page.getByText("双平台热榜", { exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "Hugging Face Trending" })).toBeVisible();
    await expect(page.getByRole("region", { name: "ModelScope 官方趋势" })).toBeVisible();
    await page.getByPlaceholder("搜索 Hugging Face / ModelScope 模型...").fill("qwen-search");
    await expect(page.getByText("双平台模型搜索")).toBeVisible();
    await expect(page.getByText("Qwen/qwen-search").first()).toBeVisible();
    await page.getByRole("button", { name: "下载到模型库" }).first().click();
    const dialog = page.getByRole("dialog", { name: "下载模型到模型库" });
    await expect(dialog).toBeVisible();
    await expect(dialog.locator("#dl-repo")).toHaveValue("Qwen/qwen-search");
    await dialog.locator("#dl-token").fill("download-secret");
    await dialog.getByRole("button", { name: "开始下载" }).click();
    await expect.poll(() => state.requests.some((req) => req.path === "/api/models/download")).toBe(true);
    const download = state.requests.find((req) => req.path === "/api/models/download");
    expect(download.body.provider).toBe("huggingface");
    expect(download.body.repo_id).toBe("Qwen/qwen-search");
    expect(download.body.dir_name).toBe("qwen-search");
    await expect(dialog).toBeHidden();
  });

  test("images page exports only and registry browser creates a normal sync task", async ({ page }) => {
    const state = await mockApi(page);
    await page.goto("/#/images");
    await expect(page.getByText("vllm-ascend-v0.9.2").first()).toBeVisible();
    await expect(page.getByRole("button", { name: /导入|推送/ })).toHaveCount(0);
    await page.getByRole("button", { name: "导出离线包", exact: true }).first().click();
    const exportDialog = page.getByRole("dialog", { name: "导出离线镜像包" });
    await expect(exportDialog).toBeVisible();
    await exportDialog.locator("#export-source").fill("docker.io/library/nginx:latest");
    await exportDialog.getByRole("button", { name: "创建导出任务" }).click();
    await expect.poll(() => state.requests.some((req) => req.path === "/api/images/bundles/export")).toBe(true);
    expect(state.requests.find((req) => req.path === "/api/images/bundles/export").body.source_image).toBe("docker.io/library/nginx:latest");
    await expect(exportDialog).toBeHidden();

    await page.getByRole("button", { name: /Registry 浏览/ }).click();
    await expect(page.getByText("ascend/vllm-ascend").first()).toBeVisible();
    await page.getByRole("button", { name: "同步", exact: true }).click();
    const syncDialog = page.getByRole("dialog", { name: "新建镜像摆渡任务" });
    await expect(syncDialog).toBeVisible();
    await syncDialog.locator("#sync-target").fill("harbor.local/demo/vllm-ascend:v0.9.2");
    await syncDialog.getByRole("button", { name: "开始同步" }).click();
    await expect.poll(() => state.requests.some((req) => req.method === "POST" && req.path === "/api/tasks")).toBe(true);
    const created = state.requests.find((req) => req.method === "POST" && req.path === "/api/tasks");
    expect(created.body.source_image).toBe("quay.io/ascend/vllm-ascend:v0.9.2");
    expect(created.body.target_image).toBe("harbor.local/demo/vllm-ascend:v0.9.2");
    expect(created.body.task_type).toBe("once");
    await expect(syncDialog).toBeHidden();
  });

  test("one failing hot board does not hide the other platform", async ({ page }) => {
    await mockApi(page);
    await page.route(/\/api\/models\/discovery\/leaderboard\?provider=modelscope/, (route) =>
      route.fulfill({ status: 502, json: { detail: "ModelScope 不可达" } }),
    );
    await page.goto("/#/models/discover");
    await expect(page.getByRole("region", { name: "Hugging Face Trending" })).toBeVisible();
    await expect(page.getByText(/ModelScope 热榜暂时不可用/)).toBeVisible();
    await expect(page.getByRole("region", { name: "ModelScope 官方趋势" })).toHaveCount(0);
  });

  test("hash routing survives reload and keeps model sub-tabs addressable", async ({ page }) => {
    await mockApi(page);
    await page.goto("/#/models/discover");
    await expect(page.getByText("双平台热榜", { exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByText("双平台热榜", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: /模型库/ }).first().click();
    await expect(page).toHaveURL(/#\/models$/);
    await expect(page.getByRole("heading", { name: "模型" })).toBeVisible();
  });
});
