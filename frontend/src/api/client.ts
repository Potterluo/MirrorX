/** Typed API client for the MirrorX backend. */

import type {
  ActionResponse,
  AnnouncementResponse,
  BatchActionResponse,
  BatchCreateResponse,
  CronDescribeResponse,
  HealthResponse,
  ImageAvailabilityResponse,
  ImageSearchResponse,
  ImageSearchSourcesResponse,
  ImageTagsResponse,
  ListTasksParams,
  PaginatedTasks,
  StatsResponse,
  SyncLog,
  SyncTask,
  TaskCreate,
  TaskUpdate,
  DiscoveryLeaderboardResponse,
  DiscoverySearchResponse,
  ImageBundle,
  ImageBundleListResponse,
  ModelBindPayload,
  ModelDetail,
  ModelDownloadPayload,
  ModelIntegrityStatus,
  ModelListResponse,
  Provider,
  RegistryImageListResponse,
  RegistryInfo,
} from '@/types';

const BASE_URL = import.meta.env.VITE_API_URL || '/api';
const TIMEOUT_MS = 30000;

/** Direct browser-download URLs (returned with Content-Disposition by the backend). */
export function imageBundleDownloadUrl(id: number, kind: 'tar' | 'sidecar'): string {
  return `${BASE_URL}/images/bundles/${id}/download/${kind}`;
}

export function modelFileDownloadUrl(modelId: string, filePath: string): string {
  const encodedPath = filePath.split('/').map(encodeURIComponent).join('/');
  return `${BASE_URL}/models/${encodeURIComponent(modelId)}/files/${encodedPath}`;
}

// ── Request Helper ─────────────────────────────────────────────

/** Preserve the original detail for callers while deriving a readable message. */
function extractDetail(body: unknown): unknown {
  if (body !== null && typeof body === 'object' && 'detail' in body) {
    return (body as { detail: unknown }).detail;
  }
  return body;
}

function validationMessage(detail: unknown[]): string {
  return detail
    .map((item) => {
      if (item && typeof item === 'object') {
        const value = item as { loc?: unknown[]; msg?: unknown; message?: unknown };
        const field = value.loc?.filter((part) => part !== 'body').join('.');
        const message = value.msg ?? value.message;
        if (typeof message === 'string') return field ? `${field}: ${message}` : message;
      }
      return String(item);
    })
    .join('；');
}

function errorMessage(status: number, body: unknown, detail: unknown): string {
  if (status === 429) return '请求过于频繁，请稍后重试';
  if (body && typeof body === 'object') {
    if ('error' in body) {
      const error = (body as { error: unknown }).error;
      if (error && typeof error === 'object' && 'message' in error) {
        const message = (error as { message: unknown }).message;
        if (typeof message === 'string' && message) return message;
      }
    }
    if ('message' in body) {
      const message = (body as { message: unknown }).message;
      if (typeof message === 'string' && message) return message;
    }
  }
  if (Array.isArray(detail)) return validationMessage(detail);
  if (typeof detail === 'string' && detail) return detail;
  if (status === 404) return '请求的资源不存在或已被删除';
  if (status >= 500) return '服务器暂时不可用，请稍后重试';
  return `请求失败（HTTP ${status}）`;
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;
  readonly code?: string;
  readonly requestId?: string;

  constructor(
    status: number,
    detail: unknown,
    message?: string,
    options: { code?: string; requestId?: string } = {},
  ) {
    super(message ?? (typeof detail === 'string' && detail ? detail : `HTTP ${status}`));
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.code = options.code;
    this.requestId = options.requestId;
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  timeoutMs = TIMEOUT_MS,
): Promise<T> {
  const url = `${BASE_URL}${path}`;
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const res = await fetch(url, {
      headers: { 'Content-Type': 'application/json', ...options.headers },
      ...options,
      signal: controller.signal,
    });

    if (!res.ok) {
      const body: unknown = await res.json().catch(() => null);
      const detail = extractDetail(body);
      const domainError =
        body && typeof body === 'object' && 'error' in body
          ? (body as { error: { code?: unknown } }).error
          : null;
      const requestId =
        body && typeof body === 'object' && 'request_id' in body
          ? (body as { request_id?: unknown }).request_id
          : undefined;
      throw new ApiError(res.status, detail, errorMessage(res.status, body, detail), {
        code: typeof domainError?.code === 'string' ? domainError.code : undefined,
        requestId:
          res.headers.get('X-Request-ID') ??
          (typeof requestId === 'string' ? requestId : undefined),
      });
    }

    const text = await res.text();
    return text ? (JSON.parse(text) as T) : (null as unknown as T);
  } catch (err) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (err instanceof Error && err.name === 'AbortError') {
      throw new ApiError(408, 'Request timed out', '请求超时，请稍后重试');
    }
    throw new ApiError(0, 'Cannot connect to server', '无法连接服务器，请检查网络或服务状态');
  } finally {
    clearTimeout(timeoutId);
  }
}

// ── API Client ────────────────────────────────────────────────

export const apiClient = {
  // ── Tasks ─────────────────────────────────────────────────────
  listTasks: (params: ListTasksParams = {}): Promise<PaginatedTasks> => {
    const search = new URLSearchParams();
    if (params.skip !== undefined) search.set('skip', String(params.skip));
    if (params.limit !== undefined) search.set('limit', String(params.limit));
    if (params.search) search.set('search', params.search);
    if (params.last_status) search.set('last_status', params.last_status);
    if (params.task_type) search.set('task_type', params.task_type);
    if (params.kind) search.set('kind', params.kind);
    if (params.parent_id !== undefined) {
      search.set('parent_id', String(params.parent_id));
    }
    const qs = search.toString();
    return request(`/tasks${qs ? `?${qs}` : ''}`);
  },

  getTask: (id: number): Promise<SyncTask> => request(`/tasks/${id}`),

  getStats: (): Promise<StatsResponse> => request('/tasks/stats'),

  createTask: (data: TaskCreate): Promise<SyncTask> =>
    request('/tasks', { method: 'POST', body: JSON.stringify(data) }),

  batchCreateTasks: (tasks: TaskCreate[]): Promise<BatchCreateResponse> =>
    request('/tasks/batch', {
      method: 'POST',
      body: JSON.stringify({ tasks }),
    }),

  updateTask: (id: number, data: TaskUpdate): Promise<SyncTask> =>
    request(`/tasks/${id}`, { method: 'PUT', body: JSON.stringify(data) }),

  deleteTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}`, { method: 'DELETE' }),

  // ── Actions ───────────────────────────────────────────────────
  runTask: (id: number, opts: { forceFull?: boolean } = {}): Promise<ActionResponse> =>
    request(`/tasks/${id}/run?force_full=${opts.forceFull ? 'true' : 'false'}`, {
      method: 'POST',
    }),

  cancelTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/cancel`, { method: 'POST' }),

  batchRun: (ids: number[]): Promise<BatchActionResponse> =>
    request('/tasks/batch-run', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),

  batchDelete: (ids: number[]): Promise<BatchActionResponse> =>
    request('/tasks/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),

  batchCancel: (ids: number[]): Promise<BatchActionResponse> =>
    request('/tasks/batch-cancel', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),

  cancelAllChildren: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/children/cancel`, { method: 'POST' }),

  deleteAllChildren: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/children/delete`, { method: 'POST' }),

  pauseTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/pause`, { method: 'POST' }),

  resumeTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/resume`, { method: 'POST' }),

  // ── Logs ──────────────────────────────────────────────────────
  getLogs: (id: number, limit = 50): Promise<SyncLog[]> =>
    request(`/tasks/${id}/logs?limit=${limit}`),

  // ── Cron ──────────────────────────────────────────────────────
  describeCron: (expr: string): Promise<CronDescribeResponse> =>
    request(`/tasks/cron/describe?expr=${encodeURIComponent(expr)}`),

  // ── Image Search ──────────────────────────────────────────────
  listImageSources: (): Promise<ImageSearchSourcesResponse> =>
    request('/images/sources'),

  searchImages: (params: {
    q: string;
    source?: string;
    page?: number;
    pageSize?: number;
    dedupe?: boolean;
  }): Promise<ImageSearchResponse> => {
    const search = new URLSearchParams();
    search.set('q', params.q);
    if (params.source && params.source !== 'all') search.set('source', params.source);
    if (params.page !== undefined) search.set('page', String(params.page));
    if (params.pageSize !== undefined) search.set('page_size', String(params.pageSize));
    if (params.dedupe === false) search.set('dedupe', 'false');
    return request(`/images/search?${search.toString()}`);
  },

  getImageTags: (reference: string, source?: string): Promise<ImageTagsResponse> => {
    const search = new URLSearchParams();
    search.set('reference', reference);
    if (source) search.set('source', source);
    // Large repositories can take several paginated upstream requests; allow
    // more time than ordinary task/API calls before aborting in the browser.
    return request(`/images/tags?${search.toString()}`, {}, 90_000);
  },

  checkImageAvailability: (
    reference: string,
    tag?: string,
  ): Promise<ImageAvailabilityResponse> => {
    const search = new URLSearchParams();
    search.set('reference', reference);
    if (tag) search.set('tag', tag);
    return request(`/images/availability?${search.toString()}`);
  },

  // ── Health ────────────────────────────────────────────────────
  getHealth: (): Promise<HealthResponse> => request('/health'),
  getAnnouncement: (): Promise<AnnouncementResponse> => request('/announcement'),

  // ── Models ────────────────────────────────────────────────────
  listModels: (params: {
    q?: string; kind?: string; family?: string; format?: string; status?: string;
    sort?: string; order?: string; page?: number; page_size?: number;
  } = {}): Promise<ModelListResponse> => {
    const search = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== '') search.set(key, String(value));
    });
    const qs = search.toString();
    return request(`/models${qs ? `?${qs}` : ''}`);
  },
  refreshModels: (): Promise<Record<string, unknown>> => request('/models/refresh', { method: 'POST' }),
  getModel: (id: string): Promise<ModelDetail> => request(`/models/${encodeURIComponent(id)}`),
  getModelIntegrity: (id: string): Promise<ModelIntegrityStatus> => request(`/models/${encodeURIComponent(id)}/integrity`),
  downloadModel: (payload: ModelDownloadPayload): Promise<SyncTask> =>
    request('/models/download', { method: 'POST', body: JSON.stringify(payload) }),
  bindModelIntegrity: (id: string, payload: ModelBindPayload): Promise<ModelIntegrityStatus> =>
    request(`/models/${encodeURIComponent(id)}/integrity/bind`, { method: 'POST', body: JSON.stringify(payload) }),
  verifyModelIntegrity: (id: string, token?: string | null): Promise<SyncTask> =>
    request(`/models/${encodeURIComponent(id)}/integrity/verify`, {
      method: 'POST',
      body: JSON.stringify(token ? { token } : {}),
    }),
  discoveryLeaderboard: (provider: Provider, limit = 10, refresh = false): Promise<DiscoveryLeaderboardResponse> =>
    request(`/models/discovery/leaderboard?provider=${provider}&limit=${limit}${refresh ? '&refresh=1' : ''}`),
  discoverySearch: (options: { q: string; provider: 'all' | Provider; sort: 'downloads' | 'likes' | 'updated'; limit?: number; refresh?: boolean }): Promise<DiscoverySearchResponse> => {
    const params = new URLSearchParams({ q: options.q, provider: options.provider, sort: options.sort, limit: String(options.limit ?? 12) });
    if (options.refresh) params.set('refresh', '1');
    return request(`/models/discovery/search?${params.toString()}`);
  },

  // ── Images / bundles / registry browser ───────────────────────
  listImageBundles: (q = ''): Promise<ImageBundleListResponse> =>
    request(`/images/bundles${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  getImageBundle: (id: number): Promise<ImageBundle> => request(`/images/bundles/${id}`),
  deleteImageBundle: (id: number): Promise<{ ok: boolean }> => request(`/images/bundles/${id}`, { method: 'DELETE' }),
  exportImageBundle: (payload: { source_image: string; bundle_name?: string | null; tls_verify?: boolean; platform?: string | null }): Promise<{ task: SyncTask; bundle_name: string }> =>
    request('/images/bundles/export', { method: 'POST', body: JSON.stringify(payload) }),
  inspectImagePlatforms: (image: string, tlsVerify = true): Promise<{ image: string; platforms: string[] }> => {
    const params = new URLSearchParams({ image, tls_verify: tlsVerify ? 'true' : 'false' });
    return request(`/images/bundle-platforms?${params.toString()}`);
  },
  listRegistries: (): Promise<{ items: RegistryInfo[]; total: number }> => request('/registries'),
  listRegistryImages: (registry: string, q = '', page = 1, pageSize = 1000): Promise<RegistryImageListResponse> => {
    const params = new URLSearchParams();
    if (q) params.set('q', q);
    params.set('page', String(page));
    params.set('page_size', String(pageSize));
    const qs = params.toString();
    return request(`/registries/${encodeURIComponent(registry)}/images${qs ? `?${qs}` : ''}`);
  },
  refreshRegistries: (registry = ''): Promise<{ refreshed: number; errors: { registry?: string; repository?: string; error: string }[]; repositories: number; registries_checked?: number; discovered_repositories?: number; skipped_known_repositories?: number; excluded_repositories?: number; tag_scanned_repositories?: number; tag_skipped_repositories?: number; tag_truncated?: boolean }> =>
    request(`/registries/refresh${registry ? `?registry=${encodeURIComponent(registry)}` : ''}`, { method: 'POST' }),
};
