/**
 * 摆渡任务的新制品类型展示辅助。
 *
 * 旧镜像任务（image_sync / image_repo_sync / kind 缺省）继续使用原有
 * TaskTypeBadge 与检查器元数据；只有 model_pull / model_verify /
 * image_bundle_export 走这里的中文类型与进度文案。
 */

import { TaskTypeBadge } from '@/components/StatusBadge';
import type { SyncTask } from '@/types';

const KIND_LABELS: Record<string, string> = {
  model_pull: '模型下载',
  model_verify: '完整性校验',
  image_bundle_export: '离线镜像导出',
};

const RUNNING_LABELS: Record<string, string> = {
  model_pull: '下载中',
  model_verify: '校验中',
  image_bundle_export: '导出中',
};

const PHASE_LABELS: Record<string, string> = {
  queued: '排队中',
  starting: '准备中',
  metadata: '读取元数据',
  downloading: '下载中',
  manifest: '写入清单',
  finalizing: '收尾中',
  verify: '校验中',
  pulling: '拉取镜像',
  inspecting: '检查镜像清单',
  packaging: '打包离线包',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

type KindTask = Pick<SyncTask, 'kind' | 'task_type' | 'parent_id'>;

export type TaskKindBadgeVariant = 'text' | 'tag';

export function taskKindLabel(kind?: string | null): string | null {
  return kind ? (KIND_LABELS[kind] ?? null) : null;
}

export function isArtifactTask(task: Pick<SyncTask, 'kind'>): boolean {
  return taskKindLabel(task.kind) !== null;
}

/** 运行中的旧任务仍返回 undefined，保持「同步中」文案不变。 */
export function taskRunningLabel(kind?: string | null): string | undefined {
  return kind ? RUNNING_LABELS[kind] : undefined;
}

export function taskPhaseLabel(phase?: string | null): string | null {
  return phase ? (PHASE_LABELS[phase] ?? phase) : null;
}

/**
 * 阶段展示：排队/运行中的 last_status 优先，避免队列刚建立或任务刚启动时
 * 读到上一轮遗留的 completed/failed 等终态 phase。
 */
export function taskDisplayPhase(task: Pick<SyncTask, 'kind' | 'phase' | 'last_status'>): string | null {
  if (task.last_status === 'queued') return '排队中';
  const raw = taskPhaseLabel(task.phase);
  if (
    task.last_status === 'running' &&
    (!raw || ['排队中', '已完成', '失败', '已取消'].includes(raw))
  ) {
    return taskRunningLabel(task.kind) ?? raw;
  }
  return raw;
}

export interface TaskRouteInfo {
  sourceLabel: string;
  targetLabel: string;
  copyValue: string;
  copyLabel: string;
  copyToast: string;
}

/** 任务路由的展示与复制语义；旧镜像任务保持原「源 / 目标 / 复制目标镜像地址」。 */
export function taskRouteInfo(task: SyncTask): TaskRouteInfo {
  const src = task.source_repo || task.source_image || '';
  const dst = task.target_repo || task.target_image || '';
  if (task.kind === 'model_pull') {
    return {
      sourceLabel: '模型',
      targetLabel: '目录',
      copyValue: dst || src,
      copyLabel: '复制模型目录',
      copyToast: '模型目录已复制',
    };
  }
  if (task.kind === 'model_verify') {
    return {
      sourceLabel: '模型',
      targetLabel: '校验',
      copyValue: src,
      copyLabel: '复制模型地址',
      copyToast: '模型地址已复制',
    };
  }
  if (task.kind === 'image_bundle_export') {
    return {
      sourceLabel: '镜像',
      targetLabel: '离线包',
      copyValue: dst || src,
      copyLabel: '复制离线包地址',
      copyToast: '离线包地址已复制',
    };
  }
  return {
    sourceLabel: '源',
    targetLabel: '目标',
    copyValue: dst,
    copyLabel: '复制目标镜像地址',
    copyToast: '目标镜像地址已复制',
  };
}

export interface TaskRunAction {
  label: string;
  title: string;
  toast: string;
}

/** 新制品任务检查器的运行按钮语义；旧镜像/离线导出返回 null。 */
export function taskRunAction(task: Pick<SyncTask, 'kind' | 'last_status'>): TaskRunAction | null {
  if (task.kind === 'model_pull') {
    const label = task.last_status === 'failed'
      ? '重新下载模型'
      : task.last_status === 'success'
        ? '再次下载模型'
        : '下载模型';
    return { label, title: label, toast: '模型下载已重新入队' };
  }
  if (task.kind === 'model_verify') {
    return { label: '重新校验模型', title: '重新校验模型', toast: '完整性校验已重新入队' };
  }
  return null;
}

/** 取消确认文案：旧镜像任务保留原文，新制品任务按实际执行器说明。 */
export function taskCancelDescription(task: Pick<SyncTask, 'kind'>): string {
  if (task.kind === 'model_pull') {
    return '正在运行的模型下载 worker 会被终止，排队任务会从队列移除；临时 Token 会被清理，已下载文件与执行日志保留，可在任务台账重新下载。';
  }
  if (task.kind === 'model_verify') {
    return '正在运行的完整性校验 worker 会被终止，排队任务会从队列移除；临时 Token 会被清理，已保留的执行日志不会删除。';
  }
  if (task.kind === 'image_bundle_export') {
    return '正在运行的离线镜像导出 skopeo 子进程会被终止，排队任务会从队列移除；临时目录与执行日志保留，可在核实后重试或删除任务。';
  }
  return '正在运行的同步及其 skopeo 子进程会被终止；排队任务会从队列移除。';
}

export function TaskKindBadge({
  task,
  variant = 'text',
}: {
  task: KindTask;
  variant?: TaskKindBadgeVariant;
}) {
  const label = taskKindLabel(task.kind);
  if (label === null) {
    return <TaskTypeBadge taskType={task.task_type} isChild={!!task.parent_id} variant={variant} />;
  }
  if (variant === 'tag') {
    return (
      <span className="inline-flex items-center whitespace-nowrap rounded-sm border border-input px-2 py-px text-xs font-normal text-muted-foreground">
        {label}
      </span>
    );
  }
  return (
    <span className="truncate text-xs font-normal text-muted-foreground" title={label}>
      {label}
    </span>
  );
}

function fmtAmount(value: number): string {
  if (!Number.isFinite(value) || value <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
  let amount = value;
  let unit = 0;
  while (amount >= 1024 && unit < units.length - 1) {
    amount /= 1024;
    unit += 1;
  }
  const digits = unit === 0 || amount >= 10 ? 0 : 1;
  return `${amount.toFixed(digits)} ${units[unit]}`;
}

function fmtEta(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  if (total < 60) return `${total} 秒`;
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  if (minutes < 60) return rest > 0 ? `${minutes} 分 ${rest} 秒` : `${minutes} 分`;
  const hours = Math.floor(minutes / 60);
  const remainMinutes = minutes % 60;
  return remainMinutes > 0 ? `${hours} 小时 ${remainMinutes} 分` : `${hours} 小时`;
}

export interface TaskProgressInfo {
  /** 台账 / 检查器中最短的一行进度，例如 42%、7/17 文件、拉取镜像、等待执行 */
  short: string;
  /** 检查器里补充的阶段 / 总量 / 速度 / ETA 文案；可为空 */
  detail: string;
}

/**
 * 仅为新制品任务且 queued/running 时返回进度摘要。
 * 旧镜像任务不返回任何内容，保持现有状态列布局与文案。
 */
export function taskProgressInfo(task: SyncTask): TaskProgressInfo | null {
  if (!isArtifactTask(task)) return null;
  if (task.last_status !== 'queued' && task.last_status !== 'running') return null;

  if (task.last_status === 'queued') {
    return {
      short: '等待执行',
      detail: '排队中',
    };
  }

  const phase = taskDisplayPhase(task);
  const current = Math.max(0, Number(task.progress_current) || 0);
  const total = Math.max(0, Number(task.progress_total) || 0);
  const unit = task.progress_unit || '';
  const extras: string[] = [];
  if (typeof task.speed_bps === 'number' && task.speed_bps > 0) {
    extras.push(`${fmtAmount(task.speed_bps)}/s`);
  }
  if (typeof task.eta_seconds === 'number' && task.eta_seconds >= 0) {
    extras.push(`预计 ${fmtEta(task.eta_seconds)}`);
  }

  if (total > 0) {
    const percent = Math.min(100, Math.max(0, Math.round((current / total) * 100)));
    if (unit === 'files') {
      return {
        short: `${current}/${total} 文件`,
        detail: [`${phase ?? '校验中'} · ${percent}%`, ...extras].join(' · '),
      };
    }
    if (unit === 'bytes') {
      return {
        short: `${percent}%`,
        detail: [`${phase ?? '进行中'} · ${fmtAmount(current)} / ${fmtAmount(total)}`, ...extras].join(' · '),
      };
    }
    if (unit === 'stages') {
      return {
        short: `${current}/${total} 步`,
        detail: [phase ?? '进行中', `${percent}%`, ...extras].join(' · '),
      };
    }
    return {
      short: `${current}/${total}`,
      detail: [phase ?? `${percent}%`, ...extras].join(' · '),
    };
  }

  return {
    short: phase ?? '进行中',
    detail: extras.join(' · '),
  };
}
