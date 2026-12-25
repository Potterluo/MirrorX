// @ts-check
const { test, expect } = require("@playwright/test");

test.use({ timezoneId: "Asia/Shanghai" });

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
  const state = { bound: false, verifyCreated: false, verifyFinished: false, registryRefreshed: false, tasks: [], requests: [] };
  await page.route(/^https?:\/\/localhost:\d+\/api\//, async (route, request) => {
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();
    let body = null;
    try { body = request.postDataJSON(); } catch { /* no body */ }
    state.requests.push({ method, path, search: url.search, body });
    const json = (data, status = 200) => route.fulfill({ status, json: data });

    if (path === "/api/health") return json({ status: "ok", version: "1.0.0" });
    if (path === "/api/announcement" && method === "GET") return json({
      enabled: true,
      title: "MirrorX 使用说明",
      content: "这是一段 **教程**。\n\n- 第一项\n- 第二项\n\n[查看文档](https://example.com/docs)\n\n| 列 | 值 |\n| --- | --- |\n| A | B |\n\n<script>window.__announcementXss = 1</script>",
      updated_at: "2026-12-25T03:00:00+00:00",
    });
    if (path === "/api/tasks/stats") return json({ total: state.tasks.length, active: state.tasks.length, paused: 0, completed: 0, queued: 0, success: 0, failed: 1, running: 0, children_total: 0, model_tasks: state.tasks.filter((task) => ["model_pull", "model_verify"].includes(task.kind)).length, concurrency: { max_concurrent: 3, currently_running: 0, running_task_ids: [], slots_available: 3 } });
    const taskDetailMatch = path.match(/^\/api\/tasks\/(\d+)$/);
    if (taskDetailMatch && method === "GET") {
      const task = state.tasks.find((item) => item.id === Number(taskDetailMatch[1]));
      return task ? json(task) : json({ detail: "Task not found" }, 404);
    }
    const taskWorkerLogMatch = path.match(/^\/api\/tasks\/(\d+)\/logs\/file$/);
    if (taskWorkerLogMatch && method === "GET") {
      return route.fulfill({
        status: 200,
        headers: {
          "content-type": "text/plain; charset=utf-8",
          "content-disposition": `attachment; filename="mirrorx-task-${taskWorkerLogMatch[1]}-worker.log"`,
        },
        body: "SDK stderr line\nsecond line\n",
      });
    }
    const taskLogsMatch = path.match(/^\/api\/tasks\/(\d+)\/logs$/);
    if (taskLogsMatch && method === "GET") {
      return json([{
        id: 500 + Number(taskLogsMatch[1]),
        task_id: Number(taskLogsMatch[1]),
        started_at: now,
        finished_at: now,
        status: "failed",
        output: "[mirrorx] 开始任务\n[mirrorx] 下载错误：repo unreachable",
        error: "",
      }]);
    }
    if (path === "/api/tasks" && method === "GET") {
      let items = state.tasks;
      const kind = url.searchParams.get("kind");
      if (kind) items = items.filter((task) => kind.split(",").includes(task.kind || "image_sync"));
      const query = url.searchParams.get("search");
      if (query) items = items.filter((task) => JSON.stringify(task).toLowerCase().includes(query.toLowerCase()));
      return json({ items, total: items.length, skip: 0, limit: 50 });
    }
    if (path === "/api/tasks" && method === "POST") return json(makeTask({ id: 900, source_image: body.source_image, target_image: body.target_image }), 201);
    const runMatch = path.match(/^\/api\/tasks\/(\d+)\/run$/);
    if (runMatch && method === "POST") return json({ message: `Task ${runMatch[1]} queued`, task_id: Number(runMatch[1]) });
    if (path === "/api/tasks/cron/describe") return json({ expression: url.searchParams.get("expr") || "", description: "解析" });

    if (path === "/api/models" && method === "GET") {
      const list = [{ ...MODEL, bound: state.bound, manifest: state.bound ? MANIFEST : null, status: state.bound ? (state.verifyFinished ? "consistent" : "verifying") : "unbound" }];
      return json({ items: list, total: 1, page: 1, page_size: 20, pages: 1, facets: { families: ["Qwen"], formats: ["safetensors", "transformers"], kinds: ["model"], statuses: ["unbound"] }, stats: { models: 1, size_bytes: 2_500_000_000, bound: state.bound ? 1 : 0, status_counts: { unbound: state.bound ? 0 : 1, consistent: state.bound && state.verifyFinished ? 1 : 0 } }, root: { available: true, path: "/mnt/model", read_only: false } });
    }
    if (path === "/api/models/refresh" && method === "POST") return json({ available: true, count: 1 });
    if (path === "/api/models/discovery/leaderboard") {
      const provider = url.searchParams.get("provider");
      return json({ provider, items: [discoveryItem(provider)], limit: Number(url.searchParams.get("limit") || 10), cached: true, fetched_at: now });
    }
    if (path === "/api/models/discovery/search") {
      const q = url.searchParams.get("q") || "";
      const provider = url.searchParams.get("provider") || "all";
      const items = (provider === "modelscope" ? [discoveryItem("modelscope")] : provider === "huggingface" ? [discoveryItem("huggingface")] : [discoveryItem("huggingface"), discoveryItem("modelscope")]).map((item) => {
        if (q.toLowerCase().includes("meta")) return { ...item, id: "meta-llama/Llama-3.1-8B", author: "meta-llama", name: "Llama-3.1-8B", description: `搜索结果：${q}` };
        if (q.toLowerCase().includes("mistral")) return { ...item, id: "mistralai/Mistral-7B-v0.3", author: "mistralai", name: "Mistral-7B-v0.3", description: `搜索结果：${q}` };
        return { ...item, id: `Qwen/${q}`, author: "Qwen", name: q, description: `搜索结果：${q}` };
      });
      return json({ query: q, provider, sort: url.searchParams.get("sort") || "downloads", limit: 12, items, errors: [], sources: [], fetched_at: now, cached: false });
    }
    if (path === "/api/models/download" && method === "POST") return json(makeTask({ id: 701, kind: "model_pull", last_status: "queued", source_image: body.repo_id }), 201);
    if (path === "/api/images/sources" && method === "GET") return json({ enabled: true, sources: [{ id: "dockerhub", name: "Docker Hub", kind: "dockerhub", registry: "docker.io", description: "Docker Hub", builtin: true, searchable: true }], mirrors: [] });
    if (path === "/api/images/search" && method === "GET") {
      const q = url.searchParams.get("q") || "";
      return json({ query: q, page: 1, page_size: 50, results: [{ source: "dockerhub", source_name: "Docker Hub", registry: "docker.io", repository: `library/${q}`, reference: `docker.io/library/${q}`, name: q, description: "示例镜像", url: "", official: true, stars: null, pulls: 1000, updated_at: now, latest_tag: "latest" }], sources: [{ id: "dockerhub", name: "Docker Hub", status: "ok", count: 1, total: 1, has_more: false, error: null, elapsed_ms: 12 }], has_more: false });
    }
    if (path === "/api/images/tags" && method === "GET") return json({ reference: url.searchParams.get("reference") || "", registry: "docker.io", repository: "library/nginx", source: { id: "docker.io", name: "Docker Hub 官方", kind: "upstream", upstream: "dockerhub", registry: "docker.io", image: "docker.io/library/nginx" }, tags: ["latest"], truncated: false });
    if (path === "/api/images/availability" && method === "GET") return json({ reference: url.searchParams.get("reference") || "", tag: url.searchParams.get("tag") || "", results: [] });
    if (path === "/api/images/bundle-platforms" && method === "GET") return json({ image: url.searchParams.get("image") || "", platforms: ["linux/amd64", "linux/arm64"] });
    if (path === "/api/models/public%3AQwen3-Demo" || path === "/api/models/public:Qwen3-Demo") {
      if (method === "GET") return json({ ...MODEL, bound: state.bound, manifest: state.bound ? MANIFEST : null, last_check: state.verifyFinished ? CONSISTENT : null, status: state.bound ? (state.verifyFinished ? "consistent" : "verifying") : "unbound", files: [{ path: "config.json", size: 900, kind: "json" }, { path: "tokenizer.json", size: 125_000, kind: "json" }, { path: "model.safetensors", size: 2_500_000_000, kind: "weights" }], files_truncated: false });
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
      return json({ items: [{ id: 11, bundle_name: "vllm-ascend-v0.9.2", source_ref: "quay.io/ascend/vllm-ascend:v0.9.2", manifest_digest: "sha256:1111111111111111111111111111111111111111111111111111111111111111", platforms: ["linux/arm64", "linux/amd64"], size_bytes: 1_200_000_000, state: "exported", oci_path: "/data/image-store/images/vllm-ascend-v0.9.2/oci", export_path: "/data/image-store/exports/vllm-ascend-v0.9.2.tar", sidecar_path: "/data/image-store/exports/vllm-ascend-v0.9.2.json", tar_sha256: "sha256:abc", blobs: 8, task_id: 900, error: null, created_at: "2026-12-25T01:05:23.315432", finished_at: "2026-12-25T01:06:23.315432" }], total: 1, store_enabled: true, store_path: "/data/image-store" });
    }
    if (path === "/api/images/bundles/export" && method === "POST") return json({ task: makeTask({ id: 901, kind: "image_bundle_export", last_status: "queued", source_image: body.source_image }), bundle_name: "vllm-ascend" }, 201);
    if (path === "/api/registries/refresh" && method === "POST") {
      state.registryRefreshed = true;
      return json({ refreshed: 2, repositories: 2, registries_checked: 1, discovered_repositories: 1, errors: [], excluded_repositories: 1 });
    }
    if (path === "/api/registries" && method === "GET") return json({ items: [{ id: "quay.io", label: "quay.io", online: true, count: state.registryRefreshed ? 4 : 3, configured: true, source: "configured", tls_verify: true }, { id: "harbor.example.com", label: "harbor.example.com", online: true, count: 0, configured: true, source: "configured", tls_verify: true }], total: 2 });
    if (path === "/api/registries/harbor.example.com/images" && method === "GET") return json({ items: [], total: 0, registry: "harbor.example.com" });
    if (path === "/api/registries/quay.io/images" && method === "GET") {
      const items = [
        { id: "quay.io/ascend/vllm-ascend:v0.9.2", registry: "quay.io", repository: "ascend/vllm-ascend", tag: "v0.9.2", digest: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", platforms: ["linux/amd64", "linux/arm64"], size_bytes: 1200000, updated_at: "" },
        { id: "quay.io/ascend/vllm-ascend:v0.9.1", registry: "quay.io", repository: "ascend/vllm-ascend", tag: "v0.9.1", digest: "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", platforms: ["linux/amd64"], size_bytes: 1100000, updated_at: "" },
        { id: "quay.io/ascend/team/sub/app:latest", registry: "quay.io", repository: "ascend/team/sub/app", tag: "latest", digest: "", platforms: [], size_bytes: 0, updated_at: "" },
        ...(state.registryRefreshed ? [{ id: "quay.io/ascend/new-repo:latest", registry: "quay.io", repository: "ascend/new-repo", tag: "latest", digest: "", platforms: [], size_bytes: 0, updated_at: "" }] : []),
      ];
      return json({ items, total: items.length, registry: "quay.io" });
    }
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
    await expect(page.getByRole("tab", { name: /镜像搜索/ })).toBeVisible();
    await expect(page).toHaveURL(/#\/images$/);
    await page.getByRole("button", { name: "模型", exact: true }).click();
    await expect(page.getByRole("tab", { name: /在线搜索/ })).toBeVisible();
    await expect(page).toHaveURL(/#\/models$/);
    await page.getByRole("button", { name: "摆渡任务", exact: true }).click();
    const search = page.getByPlaceholder("搜索任务：镜像、模型或仓库…");
    await search.fill("nginx");
    await expect.poll(() => state.requests.some((req) => req.path === "/api/tasks" && req.search.includes("search=nginx"))).toBe(true);
  });

  test("announcement markdown renders safely in the header dialog", async ({ page }) => {
    await mockApi(page);
    await page.goto("/#/tasks");
    await page.getByRole("button", { name: "公告", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "MirrorX 使用说明" });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("heading", { name: "MirrorX 使用说明" })).toBeVisible();
    await expect(dialog.getByText("第一项", { exact: true })).toBeVisible();
    await expect(dialog.getByRole("link", { name: "查看文档" })).toHaveAttribute("href", "https://example.com/docs");
    await expect(dialog.locator("table")).toBeVisible();
    await expect(dialog.locator("script")).toHaveCount(0);
    expect(await page.evaluate(() => window.__announcementXss)).toBeUndefined();
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
  });

  test("model library drawer binds upstream and completes a verification task", async ({ page }) => {
    const state = await mockApi(page);
    await page.goto("/#/models/library");
    await expect(page.getByRole("tab", { name: /本地模型库/ })).toHaveAttribute("aria-selected", "true");
    const modelTabs = (await page.getByRole("tab").allInnerTexts()).map((name) => name.replace(/\d+/g, "").trim());
    expect(modelTabs).toEqual(["在线搜索", "热榜", "本地模型库"]);
    await expect(page.getByText("Qwen3-Demo").first()).toBeVisible();
    await expect(page.locator("tbody .status").filter({ hasText: "未绑定上游" })).toBeVisible();
    await page.locator("tr[data-open='model']").first().click();
    await expect(page.getByRole("dialog", { name: "模型详情" })).toBeVisible();
    await expect(page.getByText("只读模型资产")).toBeVisible();
    const tokenizerDownload = page.getByRole("link", { name: "下载 tokenizer.json" });
    await expect(tokenizerDownload).toBeVisible();
    await expect(tokenizerDownload).toHaveAttribute("href", /\/api\/models\/public%3AQwen3-Demo\/files\/tokenizer\.json$/);
    await expect(tokenizerDownload).toHaveAttribute("download", "");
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
    await page.goto("/#/models/hot");
    await expect.poll(() => state.requests.some((req) => req.path === "/api/models/discovery/leaderboard" && req.search.includes("limit=30"))).toBe(true);
    const hotTabs = (await page.getByRole("tab").allInnerTexts()).map((name) => name.replace(/\d+/g, "").trim());
    expect(hotTabs).toEqual(["在线搜索", "热榜", "本地模型库"]);
    await expect(page.getByText("双平台热榜", { exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "Hugging Face Trending" })).toBeVisible();
    await expect(page.getByRole("region", { name: "ModelScope 官方趋势" })).toBeVisible();
    await page.getByRole("tab", { name: /在线搜索/ }).click();
    await expect(page).toHaveURL(/#\/models\/search$/);
    await expect(page.getByRole("button", { name: "Qwen", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "vllm-ascend", exact: true })).toHaveCount(0);
    await page.getByPlaceholder("搜索在线模型：名称、组织或任务…").fill("qwen-search");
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

  test("images page exports only and registry browser groups repos, tags and direct exports", async ({ page }) => {
    const state = await mockApi(page);
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "clipboard", {
        configurable: true,
        value: { writeText: async (text) => { window.__copiedText = text; } },
      });
    });
    await page.goto("/#/images/local");
    await expect(page.getByText("vllm-ascend-v0.9.2").first()).toBeVisible();
    await expect(page.getByRole("button", { name: /导入|推送/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "导出离线包", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /删除/ })).toHaveCount(0);
    const tableText = await page.locator("table.ledger").innerText();
    expect(tableText).toContain("09:05:23");
    expect(tableText).not.toContain("01:05:23");
    expect(tableText).not.toContain("8 小时前");
    await expect(page.getByRole("button", { name: "查看任务", exact: true })).toBeVisible();
    await page.getByText("vllm-ascend-v0.9.2").first().click();
    const detail = page.getByRole("dialog", { name: "离线镜像包详情" });
    await expect(detail).toBeVisible();
    await expect(detail.getByRole("link", { name: "下载 tar" })).toHaveAttribute("href", /\/api\/images\/bundles\/11\/download\/tar$/);
    await expect(detail.getByRole("link", { name: "下载 sidecar" })).toHaveAttribute("href", /\/api\/images\/bundles\/11\/download\/sidecar$/);
    await expect(detail.getByRole("button", { name: /删除/ })).toHaveCount(0);
    await expect(detail.getByRole("button", { name: "查看导出任务 #900" })).toBeVisible();
    await detail.getByRole("button", { name: "关闭详情" }).click();
    await expect(detail).toBeHidden();

    await page.getByRole("tab", { name: /Registry 浏览/ }).click();
    await expect(page.locator("[data-registry-repo='ascend/vllm-ascend']")).toBeVisible();
    await expect(page.locator("[data-registry-repo='ascend/team/sub/app']")).toBeVisible();
    await expect(page.getByText("受管", { exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "同步", exact: true })).toHaveCount(0);
    await expect(page.getByText("ascend/vllm-ascend", { exact: true })).toHaveCount(1);
    await expect(page.getByText("2 个仓库 · 3 个标签", { exact: true })).toBeVisible();
    const viewButton = page.locator("[data-registry-repo='ascend/vllm-ascend']").getByRole("button", { name: "查看", exact: true });
    await viewButton.hover();
    await page.waitForTimeout(200);
    const hoverContrast = await viewButton.evaluate((el) => {
      const rgb = (value) => value.match(/\d+/g).slice(0, 3).map(Number);
      const lum = (value) => {
        const [r, g, b] = rgb(value).map((v) => {
          const n = v / 255;
          return n <= 0.03928 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      };
      const style = getComputedStyle(el);
      const a = lum(style.color);
      const b = lum(style.backgroundColor);
      return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    });
    expect(hoverContrast).toBeGreaterThan(4.5);
    await page.locator("[data-registry-repo='ascend/vllm-ascend']").click();
    const repoDrawer = page.getByRole("dialog", { name: "仓库详情" });
    await expect(repoDrawer).toBeVisible();
    await expect(repoDrawer.locator("[data-registry-tag='v0.9.2']")).toContainText("amd64");
    await expect(repoDrawer.locator("[data-registry-tag='v0.9.2']")).toContainText(/sha256:a{20,}/);
    await expect(repoDrawer.locator("[data-registry-tag='v0.9.2']")).toContainText("ascend/vllm-ascend:v0.9.2");
    await expect(repoDrawer.locator("[data-registry-tag='v0.9.1']")).toBeVisible();
    const copyReference = repoDrawer.locator("[data-registry-tag='v0.9.2']").getByRole("button", { name: "复制镜像名:标签", exact: true });
    const exportReference = repoDrawer.locator("[data-registry-tag='v0.9.2']").getByRole("button", { name: "导出离线包", exact: true });
    await expect(copyReference).toBeVisible();
    const [copyBox, exportBox] = await Promise.all([copyReference.boundingBox(), exportReference.boundingBox()]);
    expect(copyBox && exportBox && copyBox.x < exportBox.x).toBe(true);
    await copyReference.click();
    await expect.poll(() => page.evaluate(() => window.__copiedText)).toBe("quay.io/ascend/vllm-ascend:v0.9.2");
    await expect(page.getByText(/已复制 quay\.io\/ascend\/vllm-ascend:v0\.9\.2/).first()).toBeVisible();
    await repoDrawer.getByRole("button", { name: "关闭仓库详情" }).click();
    await expect(repoDrawer).toBeHidden();

    await page.getByRole("button", { name: "刷新目录", exact: true }).click();
    await expect.poll(() => state.requests.some((req) => req.method === "POST" && req.path === "/api/registries/refresh")).toBe(true);
    await expect(page.getByText(/刷新完成：发现 1 个仓库，更新 2 个标签/)).toBeVisible();
    await expect(page.getByText(/已隐藏 1 个缓存仓库/)).toBeVisible();
    await expect(page.locator("[data-registry-repo='ascend/new-repo']")).toBeVisible();
    await expect(page.getByText("3 个仓库 · 4 个标签", { exact: true })).toBeVisible();
    await page.locator("[data-registry-repo='ascend/vllm-ascend']").click();
    await expect(repoDrawer).toBeVisible();
    await expect(repoDrawer.locator("[data-registry-tag='v0.9.2']")).toBeVisible();

    await repoDrawer.locator("[data-registry-tag='v0.9.2']").getByRole("button", { name: "导出离线包", exact: true }).click();
    const exportDialog = page.getByRole("dialog", { name: "导出离线镜像包" });
    await expect(exportDialog).toBeVisible();
    await expect(exportDialog.getByText("quay.io/ascend/vllm-ascend:v0.9.2", { exact: true })).toBeVisible();
    await exportDialog.getByRole("button", { name: "开始导出", exact: true }).click();
    await expect.poll(() => state.requests.some((req) => req.method === "POST" && req.path === "/api/images/bundles/export" && req.body.source_image === "quay.io/ascend/vllm-ascend:v0.9.2")).toBe(true);
    const registryExport = state.requests.filter((req) => req.method === "POST" && req.path === "/api/images/bundles/export").pop();
    expect(registryExport.body.platform).toBeNull();
    expect(registryExport.body.tls_verify).toBe(true);
    await expect(exportDialog).toBeHidden();
    await expect(page.getByText(/已创建离线导出任务 #901（quay\.io/)).toBeVisible();
    await page.getByRole("button", { name: "前往本地镜像包下载", exact: true }).click();
    await expect(page).toHaveURL(/#\/images\/local$/);
  });

  test("one failing hot board does not hide the other platform", async ({ page }) => {
    await mockApi(page);
    await page.route(/\/api\/models\/discovery\/leaderboard\?provider=modelscope/, (route) =>
      route.fulfill({ status: 502, json: { detail: "ModelScope 不可达" } }),
    );
    await page.goto("/#/models/hot");
    await expect(page.getByRole("region", { name: "Hugging Face Trending" })).toBeVisible();
    await expect(page.getByText(/ModelScope 热榜暂时不可用/)).toBeVisible();
    await expect(page.getByRole("region", { name: "ModelScope 官方趋势" })).toHaveCount(0);
  });

  test("tasks page opens the new-task dialog directly with a model download tab and lists model tasks without a retry button", async ({ page }) => {
    const state = await mockApi(page);
    state.tasks = [
      makeTask({ id: 1, kind: "image_sync", task_type: "once", source_image: "docker.io/library/nginx:latest", target_image: "harbor.local/demo/nginx:latest" }),
      makeTask({ id: 4, kind: "image_bundle_export", source_image: "quay.io/ascend/vllm-ascend:v0.9.2", target_image: "vllm-ascend-v0.9.2.tar", last_status: "running", phase: "pulling", progress_current: 1, progress_total: 4, progress_unit: "stages" }),
      makeTask({ id: 2, kind: "model_pull", source_image: "Systran/faster-whisper-tiny", target_image: "/mnt/model/faster-whisper-tiny", last_status: "failed", phase: "failed", spec: { provider: "huggingface", repo_id: "Systran/faster-whisper-tiny", revision: "main", dir_name: "faster-whisper-tiny" } }),
      makeTask({ id: 3, kind: "model_verify", source_image: "Qwen/Qwen3-Demo", target_image: "上游一致性校验", last_status: "failed", phase: "failed", spec: { model_id: "public:Qwen3-Demo" } }),
    ];
    await page.goto("/#/tasks");
    await expect(page.getByRole("button", { name: "搜索镜像", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "搜索模型", exact: true })).toHaveCount(0);
    await expect(page.getByText("1/4 步").first()).toBeVisible();
    const typeStyle = async (taskId, label) => page.locator(`[data-task-id="${taskId}"]`).getByText(label, { exact: true }).first().evaluate((el) => {
      const style = getComputedStyle(el);
      return { fontSize: style.fontSize, fontWeight: style.fontWeight, color: style.color };
    });
    const originalTypeStyle = await typeStyle(1, "单次");
    expect(await typeStyle(4, "离线包")).toEqual(originalTypeStyle);
    expect(await typeStyle(2, "模型")).toEqual(originalTypeStyle);
    await page.getByRole("button", { name: "新任务", exact: true }).click();
    await expect(page.getByRole("heading", { name: "新建同步任务" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "单个任务" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "批量导入" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "模型下载" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "搜索镜像" })).toHaveCount(0);
    await page.getByRole("tab", { name: "模型下载" }).click();
    await expect(page.locator("#dl-repo")).toBeVisible();
    await page.getByRole("dialog").getByRole("button", { name: "取消", exact: true }).click();
    await expect(page.getByRole("heading", { name: "新建同步任务" })).toBeHidden();

    await expect(page.locator('[data-task-id="2"]').getByText("模型", { exact: true }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: "重新下载模型" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "重试下载" })).toHaveCount(0);
    await page.getByRole("tab", { name: /模型/ }).click();
    await expect.poll(() => state.requests.some((req) => req.path === "/api/tasks" && decodeURIComponent(req.search).includes("kind=model_pull,model_verify"))).toBe(true);
    await expect(page.locator('[role="row"]').filter({ hasText: "Systran/faster-whisper-tiny" }).first()).toBeVisible();
  });

  test("model search source selector switches provider and discovery uses organisation icons", async ({ page }) => {
    const state = await mockApi(page);
    await page.goto("/#/models/search");
    await expect(page.getByRole("button", { name: "新任务", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "下载模型", exact: true })).toHaveCount(0);
    const sourceSelect = page.getByRole("combobox", { name: "选择模型搜索来源" });
    await expect(sourceSelect).toBeVisible();
    await sourceSelect.click();
    await page.getByRole("option", { name: "Hugging Face" }).click();
    await page.getByPlaceholder("搜索在线模型：名称、组织或任务…").fill("meta");
    await expect(page.getByText("Llama-3.1-8B").first()).toBeVisible();
    await expect(page.locator('img[src="/orgs/meta.svg"]').first()).toBeVisible();
    await expect.poll(() => state.requests.some((req) => req.path === "/api/models/discovery/search" && req.search.includes("provider=huggingface"))).toBe(true);
  });

  test("model download task inspector downloads the raw worker log", async ({ page }) => {
    const state = await mockApi(page);
    state.tasks = [makeTask({
      id: 2,
      kind: "model_pull",
      source_image: "Systran/faster-whisper-tiny",
      target_image: "/mnt/model/faster-whisper-tiny",
      last_status: "failed",
      phase: "failed",
    })];
    await page.goto("/#/tasks");
    const row = page.locator('[role="row"][data-task-id="2"]');
    await row.waitFor();
    // Focus + Enter avoids clicking a copy button in the middle of the row.
    await row.focus();
    await page.keyboard.press("Enter");
    const downloadButton = page.getByRole("button", { name: "下载日志" });
    await expect(downloadButton).toBeVisible();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      downloadButton.click(),
    ]);
    expect(download.suggestedFilename()).toBe("mirrorx-task-2-worker.log");
  });

  test("image search tab is driven by the top search input and calls the live image search API", async ({ page }) => {
    const state = await mockApi(page);
    await page.goto("/#/images");
    await expect(page.getByRole("tab", { name: /镜像搜索/ })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("button", { name: "新任务", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "新任务", exact: true }).click();
    await expect(page.getByRole("heading", { name: "新建同步任务" })).toBeVisible();
    await page.getByRole("dialog").getByRole("button", { name: "取消", exact: true }).click();
    await expect(page.getByRole("tab", { name: "镜像搜索" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByLabel("搜索镜像仓库")).toHaveCount(0);
    for (const term of ["vllm-ascend", "vllm", "sglang", "cann", "torch", "python"]) {
      await expect(page.getByRole("button", { name: term, exact: true })).toBeVisible();
    }
    await page.getByRole("button", { name: "python", exact: true }).click();
    await expect.poll(() => state.requests.some((req) => req.path === "/api/images/search" && req.search.includes("q=python"))).toBe(true);
    await expect(page.getByPlaceholder("搜索镜像：Docker Hub、Quay、GHCR 或已配置来源…")).toHaveValue("python");
    await page.getByPlaceholder("搜索镜像：Docker Hub、Quay、GHCR 或已配置来源…").fill("nginx");
    await expect.poll(() => state.requests.some((req) => req.path === "/api/images/search" && req.search.includes("q=nginx"))).toBe(true);
    const result = page.locator('[data-image-ref="docker.io/library/nginx"]');
    await expect(result).toBeVisible();
    await expect(page.locator('[data-source-icon="docker"]').first()).toBeVisible();
    await result.click();
    await expect(page.getByTestId("image-search-result-ref")).toHaveText("docker.io/library/nginx:latest");
    await expect(page.locator('[data-source-icon="docker"]').first()).toBeVisible();
    await expect(page.getByRole("combobox", { name: "导出源" })).toBeVisible();
    await expect(page.getByRole("combobox", { name: "导出源" })).toContainText("上游引用");
    await page.getByRole("button", { name: "探测架构", exact: true }).click();
    await expect.poll(() => state.requests.some((req) => req.path === "/api/images/bundle-platforms" && req.search.includes("image="))).toBe(true);
    await page.getByRole("combobox", { name: "导出架构" }).click();
    await page.getByRole("option", { name: "linux/arm64" }).click();
    await page.getByRole("button", { name: "导出离线包 tar", exact: true }).click();
    await expect.poll(() => state.requests.some((req) => req.method === "POST" && req.path === "/api/images/bundles/export")).toBe(true);
    const exported = state.requests.find((req) => req.method === "POST" && req.path === "/api/images/bundles/export");
    expect(exported.body.source_image).toBe("docker.io/library/nginx:latest");
    expect(exported.body.platform).toBe("linux/arm64");
    const tabNames = (await page.getByRole("tab").allInnerTexts()).slice(0, 3).map((name) => name.replace(/\d+/g, "").trim());
    expect(tabNames).toEqual(["镜像搜索", "Registry 浏览", "本地镜像包"]);
    await page.getByRole("tab", { name: /本地镜像包/ }).click();
    await expect(page).toHaveURL(/#\/images\/local$/);
    await expect(page.getByText("IMAGE_STORE_PATH · /data/image-store").first()).toBeVisible();
    await page.getByRole("tab", { name: "Registry 浏览" }).click();
    await expect(page.getByLabel("Registry 列表")).toBeVisible();
    await expect(page.getByText("2 个仓库 · 3 个标签", { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollHeight <= window.innerHeight + 1)).toBe(true);
    await expect(page.locator("footer")).toBeVisible();
  });

  test("hash routing survives reload and keeps model sub-tabs addressable", async ({ page }) => {
    await mockApi(page);
    await page.goto("/#/models/hot");
    await expect(page.getByText("双平台热榜", { exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByText("双平台热榜", { exact: true })).toBeVisible();
    await page.getByRole("tab", { name: /模型库/ }).first().click();
    await expect(page).toHaveURL(/#\/models\/library$/);
    await expect(page.getByRole("tab", { name: /本地模型库/ })).toHaveAttribute("aria-selected", "true");
  });

  test("export TLS switch drives platform probing and bundle export on self-signed registries", async ({ page }) => {
    const state = await mockApi(page);
    await page.goto("/#/images");
    const search = page.getByPlaceholder("搜索镜像：Docker Hub、Quay、GHCR 或已配置来源…");
    await search.fill("nginx");
    const result = page.locator('[data-image-ref="docker.io/library/nginx"]');
    await expect(result).toBeVisible();
    await result.click();
    const tlsSwitch = page.getByRole("switch", { name: "校验 TLS 证书" });
    await expect(tlsSwitch).toBeChecked();
    await expect.poll(() => state.requests.some((req) => req.path === "/api/images/bundle-platforms" && req.search.includes("tls_verify=true"))).toBe(true);
    await tlsSwitch.click();
    await expect(tlsSwitch).not.toBeChecked();
    await expect.poll(() => state.requests.some((req) => req.path === "/api/images/bundle-platforms" && req.search.includes("tls_verify=false"))).toBe(true);
    await page.getByRole("button", { name: "导出离线包 tar", exact: true }).click();
    await expect.poll(() => state.requests.some((req) => req.method === "POST" && req.path === "/api/images/bundles/export")).toBe(true);
    const exported = state.requests.find((req) => req.method === "POST" && req.path === "/api/images/bundles/export");
    expect(exported.body.tls_verify).toBe(false);
  });

  test("selecting a tag automatically probes sources and then architectures", async ({ page }) => {
    const state = await mockApi(page);
    const availabilityTags = [];
    await page.route(/\/api\/images\/tags\?/, (route) => route.fulfill({
      status: 200,
      json: {
        reference: "docker.io/library/nginx",
        registry: "docker.io",
        repository: "library/nginx",
        source: { id: "docker.io", name: "Docker Hub 官方", kind: "upstream", upstream: "dockerhub", registry: "docker.io", image: "docker.io/library/nginx" },
        tags: ["latest", "v1.0"],
        truncated: false,
      },
    }));
    await page.route(/\/api\/images\/availability\?/, (route) => {
      const requestUrl = new URL(route.request().url());
      const requestedTag = requestUrl.searchParams.get("tag") || "latest";
      availabilityTags.push(requestedTag);
      return route.fulfill({
        status: 200,
        json: {
          reference: requestUrl.searchParams.get("reference") || "",
          tag: requestedTag,
          results: [{
            id: "docker-1ms",
            name: "1ms 镜像加速",
            kind: "mirror",
            registry: "docker.1ms.run",
            upstream: "dockerhub",
            available: true,
            status: "available",
            image: `docker.1ms.run/library/nginx:${requestedTag}`,
            latency_ms: 80,
            digest: "sha256:mirror",
            error: null,
            auto_select: true,
          }],
        },
      });
    });

    await page.goto("/#/images");
    await page.getByPlaceholder("搜索镜像：Docker Hub、Quay、GHCR 或已配置来源…").fill("nginx");
    const result = page.locator('[data-image-ref="docker.io/library/nginx"]');
    await expect(result).toBeVisible();
    await result.click();

    await expect.poll(() => availabilityTags.includes("latest")).toBe(true);
    await expect(page.locator('[data-availability-id="docker-1ms"]')).toContainText("已选用");
    await expect(page.getByTestId("image-search-result-ref")).toHaveText("docker.1ms.run/library/nginx:latest");
    await expect.poll(() => state.requests.some((req) => req.path === "/api/images/bundle-platforms" && req.search.includes("image=docker.1ms.run%2Flibrary%2Fnginx%3Alatest"))).toBe(true);

    await page.getByRole("option", { name: "v1.0", exact: true }).click();
    await expect.poll(() => availabilityTags.includes("v1.0")).toBe(true);
    await expect(page.getByTestId("image-search-result-ref")).toHaveText("docker.1ms.run/library/nginx:v1.0");
    await expect.poll(() => state.requests.some((req) => req.path === "/api/images/bundle-platforms" && req.search.includes("image=docker.1ms.run%2Flibrary%2Fnginx%3Av1.0"))).toBe(true);
  });
});
