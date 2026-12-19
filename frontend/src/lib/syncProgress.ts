import type { SyncProgress } from '@/types';

/**
 * Progress after applying the UI's layer-count fallback.
 *
 * `backend` means the server's byte-weighted percent was usable. `layers`
 * means the server could not produce a positive percentage (for example its
 * output digests did not join with the inspect metadata) and the client
 * derived the estimate from layers_done / layers_total instead.
 */
export interface EffectiveSyncProgress extends SyncProgress {
  percentSource: 'backend' | 'layers';
}

/** Layer ratio as a 0–99 estimate; null when the layer counts are unusable. */
export function layerPercent(
  progress: Pick<SyncProgress, 'layers_done' | 'layers_total'>,
): number | null {
  const done = Number(progress.layers_done);
  const total = Number(progress.layers_total);
  if (!Number.isFinite(done) || !Number.isFinite(total) || total <= 0 || done < 0) {
    return null;
  }
  return Math.min(99, Math.round((Math.min(done, total) / total) * 100));
}

/**
 * Resolve the percentage the UI should display.
 *
 * The backend's byte-weighted percent wins when it is a positive number.
 * A zero/missing percent with valid layer counts falls back to the layer
 * ratio, so a running sync never looks stuck at 0% while layers are being
 * copied. Progress without usable counts or percent is discarded (the
 * indeterminate "同步中" state remains).
 */
export function resolveSyncProgress(
  progress: SyncProgress | null | undefined,
): EffectiveSyncProgress | undefined {
  if (!progress || typeof progress !== 'object') return undefined;

  const backendPercent = Number(progress.percent);
  if (Number.isFinite(backendPercent) && backendPercent > 0) {
    return {
      ...progress,
      percent: Math.min(100, Math.round(backendPercent)),
      percentSource: 'backend',
    };
  }

  const layerFallback = layerPercent(progress);
  if (layerFallback === null) return undefined;
  return { ...progress, percent: layerFallback, percentSource: 'layers' };
}
