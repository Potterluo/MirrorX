/** API type definitions for MirrorX frontend. */

// ── Enums ─────────────────────────────────────────────────────

export type TaskStatus = 'active' | 'paused' | 'completed';
export type TaskType = 'scheduled' | 'once' | 'repo';
export type LogStatus = 'running' | 'success' | 'failed';

export interface ChildrenStats {
  queued: number;
  running: number;
  success: number;
  failed: number;
  cancelled: number;
  total: number;
}

/** Best-effort layer progress for a running sync (estimate, not byte-accurate). */
export interface SyncProgress {
  percent: number;
  layers_total: number;
  layers_done: number;
  size_bytes: number;
  architectures: string[];
  /** Sliding-window download-rate estimate (bytes/s); null when unknown. */
  rate_bytes_per_sec?: number | null;
}

// ── Stats ─────────────────────────────────────────────────────

export interface ConcurrencyInfo {
  max_concurrent: number;
  currently_running: number;
  running_task_ids?: number[];
  slots_available: number;
}

/** Deployment-wide NIC throughput (real bytes/s; null when unavailable). */
export interface NetworkRate {
  rx_bps?: number | null;
  tx_bps?: number | null;
}

/** Response of GET /api/tasks/stats. */
export interface StatsResponse {
  total: number;
  active: number;
  queued: number;
  paused: number;
  completed: number;
  success: number;
  failed: number;
  running: number;
  children_total: number;
  model_tasks?: number;
  concurrency: ConcurrencyInfo;
  network?: NetworkRate | null;
}

// ── Task Types ────────────────────────────────────────────────

export interface SyncTask {
  id: number;
  source_image: string;
  target_image: string;
  schedule: string;
  task_type: TaskType;
  status: TaskStatus;
  src_tls_verify: boolean;
  dest_tls_verify: boolean;
  last_run_time: string | null;
  last_status: string;
  source_repo?: string | null;
  target_repo?: string | null;
  repo_scope?: string | null;
  tag_filter?: string | null;
  parent_id?: number | null;
  children_stats?: ChildrenStats | null;
  /** Only present on running tasks whose inspect probe succeeded. */
  sync_progress?: SyncProgress | null;
  kind?: string;
  phase?: string | null;
  progress_current?: number;
  progress_total?: number;
  progress_unit?: string | null;
  speed_bps?: number | null;
  eta_seconds?: number | null;
  result?: Record<string, unknown> | null;
  spec?: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export interface TaskCreate {
  source_image?: string;
  target_image?: string;
  schedule?: string | null;
  task_type?: TaskType;
  status?: TaskStatus;
  src_tls_verify?: boolean;
  dest_tls_verify?: boolean;
  source_repo?: string | null;
  target_repo?: string | null;
  repo_scope?: string | null;
  tag_filter?: string | null;
}

export interface TaskUpdate {
  source_image?: string;
  target_image?: string;
  schedule?: string | null;
  task_type?: TaskType;
  status?: TaskStatus;
  src_tls_verify?: boolean;
  dest_tls_verify?: boolean;
  source_repo?: string | null;
  target_repo?: string | null;
  repo_scope?: string | null;
  tag_filter?: string | null;
}

// ── Log Types ─────────────────────────────────────────────────

export interface SyncLog {
  id: number;
  task_id: number;
  started_at: string;
  finished_at: string | null;
  status: LogStatus;
  output: string;
  error: string;
}

/** Query parameters of GET /api/tasks. */
export interface ListTasksParams {
  skip?: number;
  limit?: number;
  search?: string;
  last_status?: string;
  task_type?: string;
  parent_id?: number;
  kind?: string;
}

/** UI-side filter state (pre-mapping to ListTasksParams). */
export interface TaskFilters {
  search: string;
  result: string;
  taskType: string;
  parentId: string;
  kind?: string;
}

export interface BatchCreateFailure {
  index: number;
  error: string;
  task_data?: unknown;
}

/** Response of POST /api/tasks/batch. */
export interface BatchCreateResponse {
  created: SyncTask[];
  failed: BatchCreateFailure[];
  total_requested: number;
  total_created: number;
  total_failed: number;
}

// ── API Response Types ────────────────────────────────────────

export interface PaginatedTasks {
  items: SyncTask[];
  total: number;
  skip: number;
  limit: number;
}

export interface ActionResponse {
  message: string;
  task_id: number | null;
  log_id?: number | null;
}

export interface BatchActionResult {
  id: number;
  success: boolean;
  error: string | null;
}

export interface BatchActionResponse {
  total: number;
  succeeded: number;
  failed: number;
  results: BatchActionResult[];
}

export interface HealthResponse {
  status: string;
  version: string;
  /** Default target registry prefix (from DEFAULT_TARGET_REGISTRY env). */
  default_target_registry?: string;
  /** Active database backend: sqlite (default) or postgresql. */
  database?: 'sqlite' | 'postgresql' | string;
}

export interface CronDescribeResponse {
  expression: string;
  description: string;
}

// ── Image Search ──────────────────────────────────────────────

export type ImageSourceKind =
  | 'dockerhub'
  | 'quay'
  | 'ghcr'
  | 'registry'
  | 'aityp'
  | 'proxy';
export type ImageMirrorUpstream = 'dockerhub' | 'quay' | 'ghcr';

export interface ImageSourceInfo {
  id: string;
  name: string;
  kind: ImageSourceKind;
  registry: string;
  description: string;
  builtin: boolean;
  searchable: boolean;
}

export interface ImageMirrorInfo {
  id: string;
  name: string;
  upstream: ImageMirrorUpstream;
  registry: string;
  scheme: string;
  prefix?: string;
  auto_select?: boolean;
  description: string;
}

/** Response of GET /api/images/sources. */
export interface ImageSearchSourcesResponse {
  enabled: boolean;
  sources: ImageSourceInfo[];
  mirrors: ImageMirrorInfo[];
}

export interface ImageSearchItem {
  source: string;
  source_name: string;
  registry: string;
  repository: string;
  reference: string;
  name: string;
  description: string;
  url: string;
  official: boolean;
  stars: number | null;
  pulls: number | null;
  updated_at: string | null;
  latest_tag: string | null;
}

export interface ImageSearchSourceStatus {
  id: string;
  name: string;
  status: 'ok' | 'error';
  count: number;
  total: number | null;
  has_more: boolean;
  error: string | null;
  elapsed_ms: number;
}

/** Response of GET /api/images/search. */
export interface ImageSearchResponse {
  query: string;
  page: number;
  page_size: number;
  results: ImageSearchItem[];
  sources: ImageSearchSourceStatus[];
  has_more: boolean;
}

export interface ImageLocationInfo {
  id: string;
  name: string;
  kind: 'upstream' | 'mirror';
  registry: string;
  upstream: string;
  image: string;
}

/** Response of GET /api/images/tags. */
export interface ImageTagsResponse {
  reference: string;
  registry: string;
  repository: string;
  source: ImageLocationInfo;
  tags: string[];
  truncated: boolean;
}

export interface ImageAvailabilitySource {
  id: string;
  name: string;
  kind: 'upstream' | 'mirror';
  registry: string;
  upstream: string;
  available: boolean | null;
  status: 'available' | 'unavailable' | 'error';
  image: string;
  latency_ms: number | null;
  digest: string | null;
  auto_select?: boolean;
  error: string | null;
}

/** Response of GET /api/images/availability. */
export interface ImageAvailabilityResponse {
  reference: string;
  tag: string;
  results: ImageAvailabilitySource[];
}

export interface ApiErrorResponse {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
  };
  request_id?: string;
}

// ── API Error ─────────────────────────────────────────────────

export class ApiError extends Error {
  status: number;
  body: ApiErrorResponse | null;

  constructor(status: number, body: ApiErrorResponse | null) {
    super(body?.error?.message || `API error ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.body = body;
  }
}
// ── Artifact domains (models / images) ────────────────────────

export type Provider = 'huggingface' | 'modelscope';

export interface ModelManifestSummary {
  provider: Provider;
  repo_id: string;
  revision: string;
  commit: string | null;
  generated_at: string | null;
  source: string | null;
  file_count: number | null;
  total_bytes: number | null;
  manifest_file: string;
  allow_patterns?: string[];
  ignore_patterns?: string[];
}

export interface IntegrityCounts {
  expected_files: number;
  local_files: number;
  verified: number;
  missing: number;
  extra: number;
  modified: number;
  size_mismatch: number;
  unreadable: number;
}

export interface ModelLastCheck {
  status: 'consistent' | 'upstream_changed' | 'mismatch';
  checked_at: string;
  upstream_commit?: string | null;
  commit_changed?: boolean;
  manifest_commit?: string | null;
  counts: IntegrityCounts;
  issues?: { path: string; type: string; expected_size?: number; actual_size?: number; expected_hash?: string; actual_hash?: string }[];
  expected_bytes?: number;
  local_bytes?: number;
}

export type ModelIntegrityStatusKey = 'unbound' | 'pending' | 'verifying' | 'consistent' | 'upstream_changed' | 'mismatch';

export interface ModelItem {
  id: string;
  name: string;
  root: string;
  root_id?: string;
  root_label?: string;
  path: string;
  kind: string;
  kind_label: string;
  family: string;
  formats: string[];
  capabilities: string[];
  size_bytes: number;
  size_bucket?: string;
  file_count: number;
  modified_at: string;
  metadata: Record<string, string | number>;
  top_dirs?: string[];
  manifest: ModelManifestSummary | null;
  last_check: ModelLastCheck | null;
  bound: boolean;
  status: ModelIntegrityStatusKey;
}

export interface ModelFile {
  path: string;
  size: number;
  kind: string;
}

export interface ModelDetail extends ModelItem {
  files: ModelFile[];
  files_truncated: boolean;
}

export interface ModelListResponse {
  items: ModelItem[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
  facets: { families: string[]; formats: string[]; kinds: string[]; statuses: string[] };
  stats: { models: number; size_bytes: number; bound: number; status_counts: Record<string, number> };
  root: { available: boolean; path: string; read_only: boolean };
}

export interface ModelIntegrityStatus {
  model_id: string;
  bound: boolean;
  manifest: ModelManifestSummary | null;
  last_check: ModelLastCheck | null;
  active_task: { id: number; status: string; progress_current?: number; progress_total?: number } | null;
}

export interface ModelDownloadPayload {
  provider: Provider;
  repo_id: string;
  revision?: string | null;
  dir_name?: string | null;
  token?: string | null;
  allow_patterns?: string[];
  ignore_patterns?: string[];
}

export interface ModelBindPayload {
  provider: Provider;
  repo_id: string;
  revision?: string | null;
  token?: string | null;
  allow_patterns?: string[];
  ignore_patterns?: string[];
}

export interface DiscoveryModel {
  id: string;
  provider: Provider;
  provider_label: string;
  author: string;
  name: string;
  url: string;
  downloads: number | null;
  likes: number | null;
  stars?: number | null;
  trending_score?: number | null;
  task: string | null;
  task_label: string;
  tags: string[];
  gated: boolean;
  description: string;
  updated_at: string | null;
}

export interface DiscoveryLeaderboardResponse {
  provider: Provider;
  items: DiscoveryModel[];
  limit?: number;
  cached?: boolean;
  stale?: boolean;
  fetched_at?: string;
  notice?: string;
  source?: { endpoint?: string; fallback_used?: boolean };
}

export interface DiscoverySearchResponse {
  query: string;
  provider: string;
  sort: string;
  limit: number;
  items: DiscoveryModel[];
  errors: { provider: string; message: string }[];
  sources: { provider?: string; cached?: boolean; stale?: boolean; count?: number; endpoint?: string }[];
  fetched_at: string;
  cached?: boolean;
  stale?: boolean;
  notice?: string;
}

export type ImageBundleState = 'exporting' | 'exported' | 'failed';

export interface ImageBundle {
  id: number;
  bundle_name: string;
  source_ref: string;
  manifest_digest: string | null;
  platforms: string[];
  size_bytes: number;
  state: ImageBundleState;
  oci_path: string | null;
  export_path: string | null;
  sidecar_path: string | null;
  tar_sha256: string | null;
  blobs: number;
  task_id: number | null;
  error: string | null;
  created_at: string | null;
  finished_at: string | null;
}

export interface ImageBundleListResponse {
  items: ImageBundle[];
  total: number;
  store_enabled: boolean;
  store_path: string;
}

export interface RegistryInfo {
  id: string;
  label: string;
  online: boolean;
  count: number;
  configured?: boolean;
  source?: 'configured' | 'known' | 'configured+known';
  tls_verify?: boolean;
}

export interface RegistryImage {
  id: string;
  registry: string;
  repository: string;
  tag: string;
  digest: string;
  platforms: string[];
  size_bytes: number;
  updated_at: string;
  last_seen_at?: string;
}

export interface RegistryImageListResponse {
  items: RegistryImage[];
  total: number;
  registry: string;
  page?: number;
  page_size?: number;
  pages?: number;
}

export interface AnnouncementResponse {
  enabled: boolean;
  title?: string;
  content?: string;
  updated_at?: string | null;
}
