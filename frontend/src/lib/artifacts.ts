/** Shared helpers for the model / image artifact views. */
import type { ModelIntegrityStatusKey, Provider } from '@/types';

export const FAMILY_ICON_MAP: Record<string, string> = {
  Qwen: 'qwen.svg',
  DeepSeek: 'deepseek.svg',
  GLM: 'glm.svg',
  Llama: 'llama.svg',
  Kimi: 'kimi.svg',
  MiniMax: 'minimax.svg',
  Hunyuan: 'hunyuan.svg',
  Gemma: 'gemma.svg',
  Mistral: 'mistral.svg',
  OpenAI: 'openai.svg',
  NVIDIA: 'nvidia.svg',
  Step: 'step.svg',
  Yi: 'yi.svg',
};

export const PROVIDERS: Record<Provider, { label: string; icon: string }> = {
  huggingface: { label: 'Hugging Face', icon: '/brands/huggingface.svg' },
  modelscope: { label: 'ModelScope', icon: '/brands/modelscope.svg' },
};

export function familyIcon(family: string | null | undefined): string | null {
  const file = FAMILY_ICON_MAP[family || ''];
  return file ? `/families/${file}` : null;
}

export function providerIcon(provider: Provider | string): string {
  return PROVIDERS[provider as Provider]?.icon ?? PROVIDERS.huggingface.icon;
}

export function providerLabel(provider: Provider | string): string {
  return PROVIDERS[provider as Provider]?.label ?? provider;
}

export function guessFamily(name: string): string {
  const upper = (name || '').toUpperCase();
  if (upper.includes('DEEPSEEK')) return 'DeepSeek';
  if (upper.includes('QWEN')) return 'Qwen';
  if (upper.includes('GLM')) return 'GLM';
  if (upper.includes('LLAMA')) return 'Llama';
  if (upper.includes('KIMI')) return 'Kimi';
  if (upper.includes('MINIMAX')) return 'MiniMax';
  if (upper.includes('HUNYUAN')) return 'Hunyuan';
  if (upper.includes('GEMMA')) return 'Gemma';
  if (upper.includes('MISTRAL')) return 'Mistral';
  if (upper.includes('GPT-OSS')) return 'OpenAI';
  return '其他';
}

export function formatBytes(value: number | null | undefined): string {
  const bytes = Number(value || 0);
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let size = bytes;
  let index = 0;
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index += 1;
  }
  return `${size >= 100 || index === 0 ? size.toFixed(0) : size.toFixed(1)} ${units[index]}`;
}

export function formatCount(value: number | null | undefined): string {
  const n = Number(value || 0);
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return String(n);
}

/**
 * Parse API timestamps deterministically.
 * Legacy bundle rows stored UTC without an offset; `new Date("...T01:05:23")`
 * would treat that as local time and show "8 hours ago" for a 09:05 task in
 * UTC+8. Naive timestamps without an explicit zone are UTC by contract.
 */
function parseApiDate(value: string): Date {
  const text = value.trim().replace(/^(\d{4}-\d{2}-\d{2}) /, '$1T');
  const hasExplicitZone = /(?:[zZ]|[+-]\d{2}:?\d{2})$/.test(text);
  const isDateOnly = /^\d{4}-\d{2}-\d{2}$/.test(text);
  return new Date(!hasExplicitZone && !isDateOnly ? `${text}Z` : text);
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—';
  const date = parseApiDate(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString('zh-CN', { hour12: false });
}

export function formatRelative(value: string | null | undefined): string {
  if (!value) return '—';
  const date = parseApiDate(value);
  if (Number.isNaN(date.getTime())) return String(value);
  const diff = Math.max(0, Date.now() - date.getTime());
  const minutes = Math.floor(diff / 60000);
  if (minutes < 1) return '刚刚';
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days} 天前`;
  return date.toLocaleDateString('zh-CN');
}

export function shortHash(value: string | null | undefined): string {
  if (!value) return '—';
  const text = String(value);
  return text.length > 16 ? `${text.slice(0, 10)}…${text.slice(-4)}` : text;
}

export const MODEL_STATUS_META: Record<ModelIntegrityStatusKey, { label: string; cls: string }> = {
  consistent: { label: '一致', cls: 'is-success' },
  upstream_changed: { label: '上游已更新', cls: 'is-warning' },
  mismatch: { label: '存在差异', cls: 'is-danger' },
  pending: { label: '待校验', cls: 'is-muted' },
  unbound: { label: '未绑定上游', cls: 'is-muted' },
  verifying: { label: '校验中', cls: 'is-info' },
};

export function modelStatusMeta(status: string | null | undefined) {
  return MODEL_STATUS_META[(status || 'unbound') as ModelIntegrityStatusKey] ?? MODEL_STATUS_META.unbound;
}

export const KIND_LABELS: Record<string, string> = {
  image_sync: '镜像同步',
  image_repo_sync: '仓库同步',
  image_bundle_export: '离线导出',
  model_pull: '模型下载',
  model_verify: '完整性校验',
};

export function kindLabel(kind: string | null | undefined): string {
  return KIND_LABELS[kind || 'image_sync'] ?? kind ?? '镜像同步';
}

export function readTaskSpec(task: { result?: Record<string, unknown> | null } | null | undefined): Record<string, unknown> {
  return (task?.result && typeof task.result === 'object' ? task.result : {}) as Record<string, unknown>;
}
