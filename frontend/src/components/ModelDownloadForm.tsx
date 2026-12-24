/**
 * Shared "create a model download task" form.
 *
 * Used by:
 * - `ModelDownloadDialog` (portal modal opened from the models page / app level)
 * - The "模型下载" tab of `TaskFormDialog` (the new-task dialog on the tasks page)
 *
 * The form owns all field state, validation, payload construction, the
 * `/api/models/download` request and React Query invalidation. It is
 * intentionally controlled from the outside only through `initial` / `resetKey`
 * so both entry points share exactly one implementation.
 *
 * Token handling: the access token lives only in component state for the
 * lifetime of this form instance. It is never persisted, and unmounting the
 * form (closing the dialog or switching tabs) drops it.
 *
 * Post-create contract:
 * - When `onCreated` is provided, the parent owns closing the container and
 *   showing the success toast.
 * - When `onCreated` is omitted, the form shows a built-in success toast and
 *   calls `onCancel` (if provided) to dismiss itself.
 */
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { AlertTriangleIcon, DownloadIcon, LoaderCircleIcon } from 'lucide-react';

import { apiClient } from '@/api/client';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { taskKeys } from '@/hooks/useTasks';
import { providerIcon, providerLabel } from '@/lib/artifacts';
import { cn } from '@/lib/utils';
import type { ModelDownloadPayload, Provider, SyncTask } from '@/types';

export interface ModelDownloadInitial {
  provider?: Provider;
  repo_id?: string;
  revision?: string;
  dir_name?: string;
}

export interface ModelDownloadFormProps {
  /** Optional prefill. Changing these values while mounted resets the form (and clears the token). */
  initial?: ModelDownloadInitial;
  /** Called after the task was created and the task cache invalidated. Parent owns closing + toast. */
  onCreated?: (task: SyncTask, dirName: string) => void;
  /** Cancel / dismiss handler. Also used by the built-in success path when `onCreated` is omitted. */
  onCancel?: () => void;
  /** Reports the current repository id so a surrounding modal can render its organisation mark. */
  onRepoChange?: (repo: string) => void;
  submitLabel?: string;
  cancelLabel?: string;
  autoFocus?: boolean;
  /** Render without the modal body/footer wrappers so the form can live inside another dialog. */
  embedded?: boolean;
  /** Bump to force a full reset to `initial` (clears token, patterns and transient errors). */
  resetKey?: string | number;
  className?: string;
}

const PROVIDER_ORDER: Provider[] = ['huggingface', 'modelscope'];
const DEFAULT_REVISION = (provider: Provider) => (provider === 'huggingface' ? 'main' : 'master');
const REPO_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]*\/[A-Za-z0-9][A-Za-z0-9_.-]*$/;
// Mirrors the backend `DIR_RE` / `RESERVED_DIRS` rules for the root-level directory name.
const DIR_NAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$/;
const RESERVED_DIR_NAMES = new Set([
  'con', 'prn', 'aux', 'nul',
  'com1', 'com2', 'com3', 'com4', 'com5', 'com6', 'com7', 'com8', 'com9',
  'lpt1', 'lpt2', 'lpt3', 'lpt4', 'lpt5', 'lpt6', 'lpt7', 'lpt8', 'lpt9',
]);
const DIR_ERROR_MESSAGE =
  '目录名只能包含字母、数字、点、下划线和短横线，不能以点开头，且不能超过 120 个字符或使用系统保留名。';

type FormErrorField = 'repo' | 'dir' | 'form';

interface FormError {
  field: FormErrorField;
  message: string;
}

function repoBase(repo: string): string {
  return repo.split('/').pop() || '';
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

function isValidDirName(dir: string): boolean {
  return DIR_NAME_PATTERN.test(dir) && !RESERVED_DIR_NAMES.has(dir.toLowerCase());
}

/** Built-in success notification shared by the standalone dialog and the task dialog tab. */
export function notifyModelDownloadCreated(task: SyncTask, dirName: string): void {
  toast.success(`模型下载任务 #${task.id} 已进入摆渡任务队列（目录：${dirName}）`, {
    description: '可前往「摆渡任务」查看进度与日志；下载完成后会自动登记到模型库。',
  });
}

export function ModelDownloadForm({
  initial,
  onCreated,
  onCancel,
  onRepoChange,
  submitLabel = '开始下载',
  cancelLabel = '取消',
  autoFocus = true,
  embedded = false,
  resetKey,
  className,
}: ModelDownloadFormProps) {
  const queryClient = useQueryClient();

  const initialProvider: Provider = initial?.provider === 'modelscope' ? 'modelscope' : 'huggingface';
  const initialRepo = initial?.repo_id ?? '';
  const initialRevision = initial?.revision ?? '';
  const initialDir = initial?.dir_name ?? '';

  const [provider, setProvider] = useState<Provider>(initialProvider);
  const [repo, setRepo] = useState(initialRepo);
  const [revision, setRevision] = useState(initialRevision || DEFAULT_REVISION(initialProvider));
  const [dirName, setDirName] = useState(() => initialDir || repoBase(initialRepo));
  const [allow, setAllow] = useState('');
  const [ignore, setIgnore] = useState('');
  const [token, setToken] = useState('');
  const [error, setError] = useState<FormError | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // True until the user edits the target directory by hand. While true the
  // directory name follows the repository name; once edited it is never
  // overwritten automatically.
  const autoDir = useRef(true);
  const repoInputRef = useRef<HTMLInputElement>(null);
  const dirInputRef = useRef<HTMLInputElement>(null);
  const onCancelRef = useRef(onCancel);
  const onCreatedRef = useRef(onCreated);
  const onRepoChangeRef = useRef(onRepoChange);
  onCancelRef.current = onCancel;
  onCreatedRef.current = onCreated;
  onRepoChangeRef.current = onRepoChange;

  // Reset the entire form when the container reopens (remount) or when the
  // prefill / reset generation changes while mounted. The token, pattern rules
  // and transient errors are always cleared; only `initial` survives.
  useEffect(() => {
    const nextDir = initialDir || repoBase(initialRepo);
    setProvider(initialProvider);
    setRepo(initialRepo);
    setRevision(initialRevision || DEFAULT_REVISION(initialProvider));
    setDirName(nextDir);
    setAllow('');
    setIgnore('');
    setToken('');
    setError(null);
    setSubmitting(false);
    autoDir.current = !initialDir || initialDir === repoBase(initialRepo);
    onRepoChangeRef.current?.(initialRepo);
  }, [initialProvider, initialRepo, initialRevision, initialDir, resetKey]);

  // Focus the repository input on mount (tab switch or dialog open).
  useEffect(() => {
    if (!autoFocus) return;
    const timer = window.setTimeout(() => {
      // A fast user (or automated fill) may already be typing in another field.
      // Never move focus away from an editable control that took focus first.
      const active = document.activeElement as HTMLElement | null;
      if (
        active &&
        (active.tagName === 'INPUT' ||
          active.tagName === 'TEXTAREA' ||
          active.tagName === 'SELECT' ||
          active.isContentEditable)
      ) {
        return;
      }
      repoInputRef.current?.focus({ preventScroll: true });
    }, 30);
    return () => window.clearTimeout(timer);
  }, [autoFocus, resetKey]);

  const switchProvider = (next: Provider) => {
    if (next === provider) return;
    const oldDefault = DEFAULT_REVISION(provider);
    setProvider(next);
    if (!revision.trim() || revision.trim() === oldDefault) {
      setRevision(DEFAULT_REVISION(next));
    }
    setError(null);
  };

  const handleRepoChange = (nextRepo: string) => {
    setRepo(nextRepo);
    setError(null);
    onRepoChangeRef.current?.(nextRepo);
    const nextBase = repoBase(nextRepo);
    if (autoDir.current || !dirName || dirName === repoBase(repo)) {
      setDirName(nextBase);
    }
  };

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;
    const repoId = repo.trim();
    if (!REPO_ID_PATTERN.test(repoId)) {
      setError({ field: 'repo', message: '仓库 ID 格式应为 owner/repository，例如 Qwen/Qwen3-8B。' });
      repoInputRef.current?.focus();
      return;
    }
    const dir = dirName.trim() || repoBase(repoId);
    if (!isValidDirName(dir)) {
      setError({ field: 'dir', message: DIR_ERROR_MESSAGE });
      dirInputRef.current?.focus();
      return;
    }
    const payload: ModelDownloadPayload = {
      provider,
      repo_id: repoId,
      revision: revision.trim() || null,
      dir_name: dir,
      allow_patterns: allow.split(/[,\n]/).map((item) => item.trim()).filter(Boolean),
      ignore_patterns: ignore.split(/[,\n]/).map((item) => item.trim()).filter(Boolean),
      token: token.trim() || null,
    };
    setSubmitting(true);
    setError(null);
    try {
      const task = await apiClient.downloadModel(payload);
      // Let the tasks page / stats / active-work polling see the queued model
      // download without a page refresh. Do not invalidate model lists.
      await queryClient.invalidateQueries({ queryKey: taskKeys.all });
      if (onCreatedRef.current) {
        onCreatedRef.current(task, dir);
      } else {
        notifyModelDownloadCreated(task, dir);
        onCancelRef.current?.();
      }
    } catch (err) {
      setError({
        field: 'form',
        message: messageOf(err, '创建模型下载任务失败，请检查仓库 ID、来源与网络后重试。'),
      });
    } finally {
      setSubmitting(false);
    }
  };

  const fields = (
    <>
      <div className="flex flex-col gap-1.5">
        <Label id="dl-provider-label">模型来源</Label>
        <RadioGroup
          value={provider}
          onValueChange={(value) => switchProvider(value as Provider)}
          aria-labelledby="dl-provider-label"
          className="grid grid-cols-1 gap-2 sm:grid-cols-2"
        >
          {PROVIDER_ORDER.map((item) => (
            <Label
              key={item}
              htmlFor={`dl-provider-${item}`}
              className={cn(
                'flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm font-medium transition-colors hover:bg-secondary',
                provider === item ? 'border-primary bg-primary/10' : 'border-input',
              )}
            >
              <RadioGroupItem id={`dl-provider-${item}`} value={item} disabled={submitting} />
              <img
                src={providerIcon(item)}
                alt=""
                aria-hidden="true"
                className="size-4 shrink-0 object-contain"
              />
              {providerLabel(item)}
            </Label>
          ))}
        </RadioGroup>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <Label htmlFor="dl-repo">上游仓库 ID</Label>
          <Input
            ref={repoInputRef}
            id="dl-repo"
            type="text"
            value={repo}
            placeholder="owner/repository"
            autoComplete="off"
            spellCheck={false}
            disabled={submitting}
            aria-required="true"
            aria-invalid={error?.field === 'repo'}
            aria-describedby={error?.field === 'repo' ? 'dl-error' : undefined}
            onChange={(event) => handleRepoChange(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="dl-revision">版本 / 分支</Label>
          <Input
            id="dl-revision"
            type="text"
            value={revision}
            placeholder={DEFAULT_REVISION(provider)}
            autoComplete="off"
            spellCheck={false}
            disabled={submitting}
            onChange={(event) => {
              setRevision(event.target.value);
              setError(null);
            }}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="dl-dir">写入目录名</Label>
          <Input
            ref={dirInputRef}
            id="dl-dir"
            type="text"
            value={dirName}
            placeholder="默认取仓库名"
            autoComplete="off"
            spellCheck={false}
            disabled={submitting}
            aria-invalid={error?.field === 'dir'}
            aria-describedby={error?.field === 'dir' ? 'dl-error' : undefined}
            onChange={(event) => {
              autoDir.current = false;
              setDirName(event.target.value);
              setError(null);
            }}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="dl-allow">包含文件规则（可选）</Label>
          <Input
            id="dl-allow"
            type="text"
            value={allow}
            placeholder="例如 *.safetensors, *.json"
            autoComplete="off"
            spellCheck={false}
            disabled={submitting}
            onChange={(event) => {
              setAllow(event.target.value);
              setError(null);
            }}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="dl-ignore">排除文件规则（可选）</Label>
          <Input
            id="dl-ignore"
            type="text"
            value={ignore}
            placeholder="例如 *.h5, *.msgpack"
            autoComplete="off"
            spellCheck={false}
            disabled={submitting}
            onChange={(event) => {
              setIgnore(event.target.value);
              setError(null);
            }}
          />
        </div>
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <Label htmlFor="dl-token">访问令牌（可选）</Label>
          <Input
            id="dl-token"
            type="password"
            value={token}
            placeholder="仅用于受限 / 需授权仓库，不保存"
            autoComplete="new-password"
            spellCheck={false}
            disabled={submitting}
            onChange={(event) => {
              setToken(event.target.value);
              setError(null);
            }}
          />
        </div>
      </div>

      {error ? (
        <div
          id="dl-error"
          role="alert"
          className="flex items-start gap-2 rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-sm font-medium text-destructive"
        >
          <AlertTriangleIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span className="break-words">{error.message}</span>
        </div>
      ) : null}

      <p className="rounded-md border bg-secondary/50 px-3 py-2 text-xs leading-5 text-muted-foreground">
        只写入模型库根目录下的一级新目录，不覆盖已有目录；Token 不保存。
      </p>
    </>
  );

  const footer = (
    <div
      className={
        embedded
          ? 'sticky bottom-0 z-10 -mx-4 -mb-4 mt-2 flex flex-col-reverse gap-2 rounded-b-xl border-t bg-popover p-4 sm:flex-row sm:justify-end'
          : 'modal-foot'
      }
    >
      {onCancel ? (
        <Button
          type="button"
          variant={embedded ? 'ghost' : 'outline'}
          className={embedded ? undefined : 'hover:bg-secondary dark:hover:bg-secondary'}
          onClick={() => onCancelRef.current?.()}
          disabled={submitting}
        >
          {cancelLabel}
        </Button>
      ) : null}
      <Button type="submit" disabled={submitting}>
        {submitting ? (
          <LoaderCircleIcon className="animate-spin" data-icon="inline-start" aria-hidden="true" />
        ) : (
          <DownloadIcon data-icon="inline-start" aria-hidden="true" />
        )}
        {submitLabel}
      </Button>
    </div>
  );

  const formClassName = cn('model-download-form flex flex-col gap-4', className);

  if (embedded) {
    return (
      <form className={formClassName} onSubmit={(event) => void submit(event)} noValidate>
        {fields}
        {footer}
      </form>
    );
  }

  return (
    <form className={formClassName} onSubmit={(event) => void submit(event)} noValidate>
      <div className="modal-body flex flex-col gap-4">{fields}</div>
      {footer}
    </form>
  );
}
