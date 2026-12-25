/**
 * Shared "download a model into the local library" dialog.
 *
 * The fields, validation, request and cache invalidation live in the shared
 * `ModelDownloadForm` (also embedded in the "模型下载" tab of `TaskFormDialog`).
 * This file only owns the shadcn Dialog shell, header organisation mark and
 * the post-create close contract.
 */
import { useEffect, useState } from 'react';
import { DownloadIcon } from 'lucide-react';

import {
  ModelDownloadForm,
  notifyModelDownloadCreated,
  type ModelDownloadInitial,
} from '@/components/ModelDownloadForm';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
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
  const initialRepo = initial?.repo_id ?? '';
  const [repoPreview, setRepoPreview] = useState(initialRepo);
  useEffect(() => {
    if (!open) return;
    setRepoPreview(initialRepo);
  }, [open, initialRepo]);

  // Parent-owned completion when `onCreated` is supplied; otherwise this dialog
  // closes itself and shows the built-in success toast.
  const handleCreated = (task: SyncTask, dirName: string) => {
    if (onCreated) {
      onCreated(task, dirName);
      return;
    }
    notifyModelDownloadCreated(task, dirName);
    onClose();
  };

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onClose(); }}>
      <DialogContent className="artifact-root gap-0 overflow-hidden p-0 sm:max-w-[640px]">
        <DialogHeader className="modal-head flex-row items-center gap-3 border-b px-5 py-4 pr-12 text-left">
          <DownloadOrgMark repo={repoPreview} />
          <div className="min-w-0 flex-1">
            <DialogTitle>下载模型到模型库</DialogTitle>
            <DialogDescription className="mt-1 text-xs">
              下载进入统一任务队列；完成后自动登记模型库并写入隐藏上游清单。
            </DialogDescription>
          </div>
        </DialogHeader>
        <ModelDownloadForm
          initial={initial}
          onRepoChange={setRepoPreview}
          onCancel={onClose}
          onCreated={handleCreated}
          submitLabel="开始下载"
          autoFocus
        />
      </DialogContent>
    </Dialog>
  );
}
