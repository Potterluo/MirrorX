/**
 * Shared "download a model into the local library" dialog.
 *
 * Used by ModelsPage (controlled through open/initial) and reusable at App level
 * (for example on the ferry tasks page). It renders through a portal with its own
 * `.artifact-root` wrapper so its tokens work even when mounted outside the model
 * page, and it invalidates React Query's task cache after a task is created so
 * TaskLedger/TaskStats see the new model download immediately.
 *
 * The fields, validation, request and cache invalidation live in the shared
 * `ModelDownloadForm` (also embedded in the "模型下载" tab of `TaskFormDialog`).
 * This file only owns the modal shell: portal, `.artifact-root`, header with
 * the organisation mark, Escape/backdrop handling and the close contract.
 *
 * Post-create contract:
 * - When `onCreated` is provided, the parent owns closing the dialog and showing
 *   the success toast (ModelsPage does this, including its "进入摆渡任务队列" copy).
 * - When `onCreated` is omitted, the dialog closes itself and shows a built-in
 *   success toast so it can be used standalone with just `open` / `onClose`.
 */
import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent } from 'react';
import { createPortal } from 'react-dom';
import { DownloadIcon, XIcon } from 'lucide-react';

import {
  ModelDownloadForm,
  notifyModelDownloadCreated,
  type ModelDownloadInitial,
} from '@/components/ModelDownloadForm';
import { Button } from '@/components/ui/button';
import { familyIcon, guessFamily } from '@/lib/artifacts';
import { orgIcon, orgInitial } from '@/lib/orgIcons';
import type { SyncTask } from '@/types';

export type { ModelDownloadInitial };

export interface ModelDownloadDialogProps {
  open: boolean;
  initial?: ModelDownloadInitial;
  onClose: () => void;
  onCreated?: (task: SyncTask, dirName: string) => void;
}

/** Only the top-most artifact modal should react to Escape. */
function isTopArtifactModal(dialog: HTMLElement | null): boolean {
  if (!dialog) return false;
  const current = dialog.closest('[data-artifact-modal]');
  if (!current) return false;
  const modals = Array.from(document.querySelectorAll<HTMLElement>('[data-artifact-modal]'));
  return modals[modals.length - 1] === current;
}

function DownloadOrgMark({ repo }: { repo: string }) {
  const trimmed = repo.trim();
  const org = orgIcon(trimmed);
  if (org) {
    return <span className="model-mark md has-org" aria-hidden="true"><img src={org} alt="" /></span>;
  }
  if (!trimmed) {
    return <span className="model-mark md dl-mark-placeholder" aria-hidden="true"><DownloadIcon size={15} /></span>;
  }
  const base = trimmed.split('/').filter(Boolean).pop() || trimmed;
  const family = familyIcon(guessFamily(base));
  if (family) {
    return <span className="model-mark md" aria-hidden="true"><img src={family} alt="" /></span>;
  }
  return <span className="model-mark md" aria-hidden="true">{orgInitial(trimmed) ?? '?'}</span>;
}

export function ModelDownloadDialog({ open, initial, onClose, onCreated }: ModelDownloadDialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  const onCreatedRef = useRef(onCreated);
  onCloseRef.current = onClose;
  onCreatedRef.current = onCreated;

  // Header organisation mark follows the repository field through `onRepoChange`.
  // The form itself is unmounted while the dialog is closed, so every open
  // starts from `initial` with an empty token.
  const initialRepo = initial?.repo_id ?? '';
  const [repoPreview, setRepoPreview] = useState(initialRepo);
  useEffect(() => {
    if (!open) return;
    setRepoPreview(initialRepo);
  }, [open, initialRepo]);

  // Escape closes only this dialog (when it is the top-most artifact modal and
  // no Select dropdown is open above it); overlay clicks close it as well.
  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return;
      if (document.querySelector('[data-slot="select-content"][data-state="open"]')) return;
      if (!isTopArtifactModal(dialogRef.current)) return;
      event.preventDefault();
      onCloseRef.current();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open]);

  if (!open) return null;

  const handleBackdropClick = (event: ReactMouseEvent<HTMLDivElement>) => {
    if (event.target === event.currentTarget) onCloseRef.current();
  };

  // Parent-owned completion when `onCreated` is supplied; otherwise this dialog
  // closes itself and shows the built-in success toast.
  const handleCreated = (task: SyncTask, dirName: string) => {
    if (onCreatedRef.current) {
      onCreatedRef.current(task, dirName);
      return;
    }
    notifyModelDownloadCreated(task, dirName);
    onCloseRef.current();
  };

  return createPortal(
    <div className="artifact-root model-download-layer">
      <div className="modal-backdrop" data-artifact-modal="download" onClick={handleBackdropClick}>
        <div
          ref={dialogRef}
          className="modal wide"
          role="dialog"
          aria-modal="true"
          aria-labelledby="model-download-title"
          aria-describedby="model-download-desc"
        >
          <div className="modal-head">
            <div className="modal-head-main">
              <DownloadOrgMark repo={repoPreview} />
              <div>
                <h2 id="model-download-title">下载模型到模型库</h2>
                <p id="model-download-desc">下载进入统一任务队列；完成后自动登记模型库并写入隐藏上游清单。</p>
              </div>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="关闭下载对话框"
              onClick={() => onCloseRef.current()}
            >
              <XIcon />
            </Button>
          </div>
          <ModelDownloadForm
            initial={initial}
            onRepoChange={setRepoPreview}
            onCancel={() => onCloseRef.current()}
            onCreated={handleCreated}
            submitLabel="开始下载"
            autoFocus
          />
        </div>
      </div>
    </div>,
    document.body,
  );
}
