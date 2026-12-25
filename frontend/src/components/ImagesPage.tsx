/** Image artifact management: offline export bundles and read-only registry browser. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  AlertTriangleIcon,
  ChevronRightIcon,
  ClockIcon,
  CopyIcon,
  DownloadIcon,
  FolderIcon,
  LayersIcon,
  LoaderCircleIcon,
  PackageIcon,
  PlayIcon,
  RefreshCwIcon,
  SearchIcon,
  ServerIcon,
  ShieldCheckIcon,
  XIcon,
} from 'lucide-react';

import { apiClient, imageBundleDownloadUrl } from '@/api/client';
import { ImageSearchPanel } from '@/components/ImageSearchPanel';
import { PageTabs } from '@/components/PageTabs';
import { TablePagination } from '@/components/TablePagination';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Sheet, SheetContent, SheetTitle } from '@/components/ui/sheet';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { taskKeys } from '@/hooks/useTasks';
import type { ImageBundle, RegistryImage, RegistryInfo, SyncTask } from '@/types';
import { formatBytes, formatDateTime, formatRelative, kindLabel } from '@/lib/artifacts';
import { copyText } from '@/lib/clipboard';

export type ImagesTab = 'search' | 'local' | 'registry';

interface ImagesPageProps {
  search: string;
  tab: ImagesTab;
  onTabChange: (tab: ImagesTab) => void;
  onSearchChange?: (value: string) => void;
  openExportTick?: number;
  /** Open the task ledger on the export task created for a bundle. */
  onViewTask?: (taskId: number, sourceRef: string) => void;
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

type RegistryRepoGroup = { repository: string; images: RegistryImage[] };

function groupRegistryImages(images: RegistryImage[]): RegistryRepoGroup[] {
  const groups = new Map<string, RegistryImage[]>();
  for (const image of images) {
    const existing = groups.get(image.repository);
    if (existing) existing.push(image);
    else groups.set(image.repository, [image]);
  }
  return Array.from(groups.entries())
    .map(([repository, list]) => ({
      repository,
      images: [...list].sort((a, b) => a.tag.localeCompare(b.tag)),
    }))
    .sort((a, b) => a.repository.localeCompare(b.repository));
}

function RegistryRepoTable({
  groups,
  onOpenRepo,
}: {
  groups: RegistryRepoGroup[];
  onOpenRepo: (repository: string) => void;
}) {
  return (
    <Table className="border-collapse text-left text-[13px]">
      <TableHeader>
        <TableRow className="bg-secondary/40 text-[11px] text-muted-foreground">
            <TableHead className="h-9 px-3 font-medium">仓库</TableHead>
            <TableHead className="h-9 px-3 font-medium">标签</TableHead>
            <TableHead className="h-9 px-3 font-medium">最近更新</TableHead>
            <TableHead className="h-9 px-3 text-right font-medium">操作</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
          {groups.map((group) => {
            const latest = group.images
              .map((image) => image.last_seen_at || image.updated_at || '')
              .filter(Boolean)
              .sort()
              .pop();
            return (
              <TableRow
                key={group.repository}
                data-registry-repo={group.repository}
                tabIndex={0}
                onClick={() => onOpenRepo(group.repository)}
                onKeyDown={(event) => {
                  if (event.target !== event.currentTarget) return;
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    onOpenRepo(group.repository);
                  }
                }}
                className="cursor-pointer border-t border-border/60 outline-none transition-colors hover:bg-secondary/40 focus-visible:bg-secondary/50"
              >
                <TableCell className="px-3 py-2.5">
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span className="inline-flex size-7 shrink-0 items-center justify-center rounded-lg bg-secondary text-muted-foreground">
                      <PackageIcon className="size-3.5" />
                    </span>
                    <span className="min-w-0 truncate font-mono text-[12.5px] font-medium text-foreground" title={group.repository}>{group.repository}</span>
                  </div>
                </TableCell>
                <TableCell className="whitespace-nowrap px-3 py-2.5">
                  <span className="inline-flex h-5 items-center rounded-full bg-secondary px-2 text-[11px] font-medium text-muted-foreground">{group.images.length} 个标签</span>
                </TableCell>
                <TableCell className="whitespace-nowrap px-3 py-2.5 text-[11px] text-muted-foreground">{latest ? formatRelative(latest) : '—'}</TableCell>
                <TableCell className="whitespace-nowrap px-3 py-2.5 text-right">
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    className="h-auto gap-1 px-1.5 py-1 text-[11px] text-muted-foreground"
                    onClick={(event) => { event.stopPropagation(); onOpenRepo(group.repository); }}
                  >
                    <span>查看</span>
                    <ChevronRightIcon className="size-3.5" />
                  </Button>
                </TableCell>
              </TableRow>
            );
          })}
      </TableBody>
    </Table>
  );
}

const STATE_META: Record<string, { label: string; cls: string }> = {
  exported: { label: '已导出', cls: 'is-success' },
  exporting: { label: '导出中', cls: 'is-info' },
  failed: { label: '失败', cls: 'is-danger' },
};

function SyncDialog({
  initialSource,
  onClose,
  onCreated,
}: {
  initialSource: string;
  onClose: () => void;
  onCreated: (task: SyncTask) => void;
}) {
  const [source, setSource] = useState(initialSource);
  const [target, setTarget] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const submit = async () => {
    if (!source.trim() || !target.trim()) {
      setError('请填写源镜像与目标镜像。');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      const task = await apiClient.createTask({
        source_image: source.trim(),
        target_image: target.trim(),
        schedule: '',
        task_type: 'once',
        status: 'active',
        src_tls_verify: true,
        dest_tls_verify: true,
      });
      toast.success(`已创建镜像摆渡任务 #${task.id}`);
      onCreated(task);
    } catch (err) {
      setError(messageOf(err, '创建镜像摆渡任务失败。'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open onOpenChange={(next) => { if (!next) onClose(); }}>
      <DialogContent className="artifact-root gap-0 overflow-hidden p-0 sm:max-w-[560px]">
        <DialogHeader className="modal-head flex-row items-center gap-3 border-b px-5 py-4 pr-12 text-left">
          <div className="min-w-0 flex-1">
            <DialogTitle>新建镜像摆渡任务</DialogTitle>
            <DialogDescription className="mt-1 text-xs">保留 MirrorX 现有 Registry → Registry 同步能力；任务会出现在摆渡任务台账中。</DialogDescription>
          </div>
        </DialogHeader>
        <div className="modal-body">
          <div className="form-grid one">
            <div className="field"><label htmlFor="sync-source">源镜像</label><Input id="sync-source" type="text" value={source} onChange={(event) => setSource(event.target.value)} autoComplete="off" spellCheck={false} autoFocus /></div>
            <div className="field"><label htmlFor="sync-target">目标镜像</label><Input id="sync-target" type="text" value={target} placeholder="harbor.local/your-project/nginx:latest" onChange={(event) => setTarget(event.target.value)} autoComplete="off" spellCheck={false} /></div>
          </div>
          {error ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{error}</span></div> : null}
          <p className="form-note">这里只创建单次镜像同步任务；定时任务、仓库级同步与批量任务继续使用原有「新任务」入口。</p>
        </div>
        <div className="modal-foot">
          <Button type="button" variant="outline" onClick={onClose}>取消</Button>
          <Button type="button" disabled={submitting} onClick={() => void submit()}>
            {submitting ? <LoaderCircleIcon size={14} className="spin" /> : <PlayIcon size={14} />}开始同步
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function ImagesPage({ search, tab, onTabChange, onSearchChange, openExportTick, onViewTask }: ImagesPageProps) {
  const queryClient = useQueryClient();
  const activeTab: ImagesTab = tab === 'local' || tab === 'registry' ? tab : 'search';
  const bundleQuery = activeTab === 'local' ? search : '';
  const [bundles, setBundles] = useState<ImageBundle[]>([]);
  const [storeEnabled, setStoreEnabled] = useState(true);
  const [storePath, setStorePath] = useState('');
  const [bundlesLoading, setBundlesLoading] = useState(true);
  const [bundlesError, setBundlesError] = useState('');
  const [bundlesPage, setBundlesPage] = useState(1);
  const [bundlesPageSize, setBundlesPageSize] = useState(20);
  const [reloadTick, setReloadTick] = useState(0);
  const [selectedBundle, setSelectedBundle] = useState<ImageBundle | null>(null);
  const [syncInitial, setSyncInitial] = useState<string | null>(null);
  const lastOpenExportTick = useRef(openExportTick ?? 0);

  const [registries, setRegistries] = useState<RegistryInfo[]>([]);
  const [registry, setRegistry] = useState('');
  const [registryImages, setRegistryImages] = useState<RegistryImage[]>([]);
  const [registryLoading, setRegistryLoading] = useState(false);
  const [registryError, setRegistryError] = useState('');
  const [refreshingRegistry, setRefreshingRegistry] = useState(false);
  const [registryNotice, setRegistryNotice] = useState('');
  const [selectedRegistryRepo, setSelectedRegistryRepo] = useState<string | null>(null);
  const [exportTarget, setExportTarget] = useState<RegistryImage | null>(null);
  const [exportPlatform, setExportPlatform] = useState('__all__');
  const [exportingRegistryImage, setExportingRegistryImage] = useState(false);
  const [lastRegistryExport, setLastRegistryExport] = useState<{ taskId: number; source: string } | null>(null);

  const loadBundles = useCallback(() => {
    setBundlesLoading(true);
    setBundlesError('');
    apiClient.listImageBundles(bundleQuery)
      .then((data) => {
        setBundles(data.items);
        setStoreEnabled(data.store_enabled);
        setStorePath(data.store_path);
      })
      .catch((error) => setBundlesError(messageOf(error, '加载离线镜像包失败。')))
      .finally(() => setBundlesLoading(false));
  }, [bundleQuery]);

  useEffect(() => { loadBundles(); }, [loadBundles, reloadTick]);
  useEffect(() => { setBundlesPage(1); }, [bundleQuery, reloadTick]);

  // Export tasks run in the shared task queue. While any bundle is still
  // exporting, poll the bundle list so it moves to exported/failed by itself.
  useEffect(() => {
    if (!bundles.some((bundle) => bundle.state === 'exporting')) return;
    const timer = window.setInterval(() => {
      setReloadTick((value) => value + 1);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [bundles]);

  const loadRegistries = useCallback(() => {
    apiClient.listRegistries()
      .then((data) => {
        setRegistries(data.items);
      setRegistry((current) => {
        if (data.items.some((item) => item.id === current)) return current;
        const preferred =
          data.items.find((item) => /^(host\.docker\.internal|localhost|127\.)/.test(item.id))
          || data.items.find((item) => item.configured)
          || data.items[0];
        return preferred?.id || '';
      });
      })
      .catch((error) => setRegistryError(messageOf(error, '加载 Registry 列表失败。')));
  }, []);

  useEffect(() => { loadRegistries(); }, [loadRegistries, reloadTick]);

  useEffect(() => {
    if (activeTab !== 'registry' || !registry) return;
    let active = true;
    setRegistryLoading(true);
    setRegistryError('');
    (async () => {
      try {
        const pageSize = 1000;
        const collected: RegistryImage[] = [];
        let page = 1;
        let pages = 1;
        do {
          const data = await apiClient.listRegistryImages(registry, search, page, pageSize);
          collected.push(...data.items);
          pages = data.pages ?? Math.max(1, Math.ceil((data.total || collected.length) / pageSize));
          if (!data.items.length) break;
          page += 1;
        } while (page <= pages && page <= 100);
        if (active) setRegistryImages(collected);
      } catch (error) {
        if (active) setRegistryError(messageOf(error, '加载 Registry 镜像失败。'));
      } finally {
        if (active) setRegistryLoading(false);
      }
    })();
    return () => { active = false; };
  }, [activeTab, registry, search, reloadTick]);

  useEffect(() => {
    const nextTick = openExportTick ?? 0;
    if (nextTick > lastOpenExportTick.current) {
      lastOpenExportTick.current = nextTick;
      if (activeTab !== 'search') onTabChange('search');
      toast.info('请在「镜像搜索」中选择镜像、探测架构后导出离线包。');
    }
  }, [openExportTick, activeTab, onTabChange]);

  const refreshRegistryCache = async () => {
    setRefreshingRegistry(true);
    setRegistryNotice('');
    try {
      const result = await apiClient.refreshRegistries(registry);
      const checked = result.registries_checked;
      const discovered = result.discovered_repositories;
      const repoCount = typeof discovered === 'number' ? discovered : 0;
      let notice = `刷新完成：发现 ${repoCount} 个仓库，更新 ${result.refreshed} 个标签。`;
      if ((checked ?? 0) === 0) {
        notice = '当前 Registry 不在 MANAGED_REGISTRIES 中。';
      } else if (result.errors.length) {
        const first = result.errors[0];
        notice += `刷新出错：${first.error}`;
        if (repoCount === 0) notice += ' 请检查地址、网络或账号。';
      } else if (repoCount === 0) {
        notice = '刷新完成，没有找到镜像。';
      }
      if ((result.excluded_repositories ?? 0) > 0) {
        notice += ` 已隐藏 ${result.excluded_repositories} 个缓存仓库。`;
      }
      if ((result.tag_skipped_repositories ?? 0) > 0) {
        notice += ` 标签抓取覆盖 ${result.tag_scanned_repositories ?? 0} 个仓库，另有 ${result.tag_skipped_repositories} 个仓库因上限未读取（REGISTRY_CATALOG_MAX_TAG_REPOSITORIES）。`;
      }
      setRegistryNotice(notice);
      if (result.errors.length) toast.error(`刷新失败：${result.errors[0].error}`);
      else toast.success('已刷新');
      setReloadTick((value) => value + 1);
    } catch (error) {
      toast.error(messageOf(error, '刷新 Registry 缓存失败。'));
    } finally {
      setRefreshingRegistry(false);
    }
  };

  const currentRegistry = registries.find((item) => item.id === registry) ?? null;
  const selectedTaskId = selectedBundle?.task_id ?? null;
  const exportImageRef = exportTarget ? `${exportTarget.registry}/${exportTarget.repository}:${exportTarget.tag}` : '';

  const exportRegistryImage = async () => {
    if (!exportTarget || exportingRegistryImage) return;
    setExportingRegistryImage(true);
    try {
      const source = `${exportTarget.registry}/${exportTarget.repository}:${exportTarget.tag}`;
      const result = await apiClient.exportImageBundle({
        source_image: source,
        tls_verify: currentRegistry?.tls_verify ?? true,
        platform: exportPlatform === '__all__' ? null : exportPlatform,
      });
      void queryClient.invalidateQueries({ queryKey: taskKeys.all });
      void queryClient.invalidateQueries({ queryKey: taskKeys.stats() });
      setReloadTick((value) => value + 1);
      setLastRegistryExport({ taskId: result.task.id, source });
      setExportTarget(null);
      setSelectedRegistryRepo(null);
      setExportPlatform('__all__');
      toast.success(`已创建离线导出任务 #${result.task.id}，完成后可在本地镜像包下载。`);
    } catch (error) {
      toast.error(`导出离线包失败：${messageOf(error, '未知错误')}`);
    } finally {
      setExportingRegistryImage(false);
    }
  };

  const registryRepoGroups = useMemo(() => groupRegistryImages(registryImages), [registryImages]);
  const selectedRegistryRepoGroup = registryRepoGroups.find((group) => group.repository === selectedRegistryRepo) ?? null;

  useEffect(() => {
    if (selectedRegistryRepo && !registryRepoGroups.some((group) => group.repository === selectedRegistryRepo)) {
      setSelectedRegistryRepo(null);
    }
  }, [registryRepoGroups, selectedRegistryRepo]);

  const bundleTotalPages = Math.max(1, Math.ceil(bundles.length / bundlesPageSize));
  const bundlePage = Math.min(bundlesPage, bundleTotalPages);
  const pagedBundles = bundles.slice((bundlePage - 1) * bundlesPageSize, bundlePage * bundlesPageSize);

  async function copyRegistryReference(image: RegistryImage) {
    const reference = `${image.registry}/${image.repository}:${image.tag}`;
    try {
      await copyText(reference);
      toast.success(`已复制 ${reference}`);
    } catch {
      toast.error('复制失败，请检查浏览器剪贴板权限');
    }
  }

  return (
    <div className="view">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3">
        <PageTabs
          value={activeTab}
          onValueChange={(value) => onTabChange(value as ImagesTab)}
          ariaLabel="镜像视图"
          tabs={[
            { value: 'search', label: '镜像搜索' },
            { value: 'registry', label: 'Registry 浏览' },
            { value: 'local', label: '本地镜像包', count: bundles.length },
          ]}
        />
        <div className="flex items-center gap-2">
          {activeTab === 'registry' ? (
            <Button type="button" size="sm" variant="outline" disabled={refreshingRegistry || !registry} title="读取当前 Registry 的仓库和标签" onClick={() => void refreshRegistryCache()}>
              <RefreshCwIcon size={13} className={refreshingRegistry ? 'spin' : ''} />刷新目录
            </Button>
          ) : null}
          {activeTab === 'local' ? (
            <Button type="button" size="sm" variant="outline" disabled={bundlesLoading} onClick={() => setReloadTick((value) => value + 1)}>
              <RefreshCwIcon size={13} className={bundlesLoading ? 'spin' : ''} />刷新
            </Button>
          ) : null}
        </div>
      </div>

      {activeTab === 'search' ? (
        <div className="space-y-3">
          <ImageSearchPanel
            externalQuery={search}
            hideSearchBar
            layout="page"
            enableExport
            exportDisabled={!storeEnabled}
            onQueryChange={onSearchChange}
            onExport={() => {
              void queryClient.invalidateQueries({ queryKey: taskKeys.all });
              void queryClient.invalidateQueries({ queryKey: taskKeys.stats() });
              setReloadTick((value) => value + 1);
            }}
            onPick={(image) => setSyncInitial(image)}
          />
        </div>
      ) : activeTab === 'local' ? (
        <div>
          <div className="stat-line">
            <span className="stat"><b>{bundles.length}</b>本地镜像包</span><span className="divider">·</span>
            <span className="stat"><b className="c-success">{bundles.filter((item) => item.state === 'exported').length}</b>已导出</span><span className="divider">·</span>
            <span className="stat"><b>{formatBytes(bundles.reduce((sum, item) => sum + item.size_bytes, 0))}</b>占用</span>
            <span className="chip chip-outline" title="由环境变量 IMAGE_STORE_PATH 控制；后台相对路径以服务进程工作目录解析">
              <FolderIcon size={11} />IMAGE_STORE_PATH · {storePath || '未配置'}
            </span>
          </div>
          {!storeEnabled ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>IMAGE_STORE_PATH 未配置或为空，暂不能导出离线镜像包；原有镜像摆渡任务仍然可用。</span></div> : null}
          {bundlesError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{bundlesError}</span></div> : null}
          {bundlesLoading && bundles.length === 0 ? (
            <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在读取离线镜像包…</strong></div>
          ) : bundles.length ? (
            <div className="overflow-hidden rounded-xl border border-border bg-card shadow-sm">
              <div className="max-h-[calc(100dvh-300px)] overflow-auto">
              <Table className="ledger" style={{ minWidth: 1080 }}>
                <TableHeader><TableRow><TableHead>镜像包</TableHead><TableHead>来源 / 引用</TableHead><TableHead>Manifest digest</TableHead><TableHead>平台</TableHead><TableHead>大小</TableHead><TableHead>状态</TableHead><TableHead>创建</TableHead><TableHead style={{ width: 116 }}>操作</TableHead></TableRow></TableHeader>
                <TableBody>
                  {pagedBundles.map((bundle) => {
                    const meta = STATE_META[bundle.state] || STATE_META.exporting;
                    const taskId = bundle.task_id;
                    return (
                      <TableRow key={bundle.id} style={{ cursor: 'pointer' }} onClick={() => setSelectedBundle(bundle)}>
                        <TableCell>
                          <div className="bundle-ref">
                            <span className="bundle-icon"><PackageIcon size={15} /></span>
                            <div><div className="bundle-name">{bundle.bundle_name}</div><div className="bundle-source">OCI layout · 本地镜像仓</div></div>
                          </div>
                        </TableCell>
                        <TableCell><div className="cell-main mono" style={{ fontSize: 10 }}>{bundle.source_ref}</div><div className="cell-sub">{bundle.blobs} blobs{bundle.error ? ` · ${bundle.error}` : ''}</div></TableCell>
                        <TableCell><span className="digest">{bundle.manifest_digest ? `${bundle.manifest_digest.slice(0, 22)}…` : '—'}</span></TableCell>
                        <TableCell><div className="platform-pills">{bundle.platforms.slice(0, 3).map((item) => <span key={item} className="platform">{item.replace('linux/', '')}</span>)}</div></TableCell>
                        <TableCell className="mono-nowrap">{formatBytes(bundle.size_bytes)}</TableCell>
                        <TableCell><span className={`status ${meta.cls}`}>{meta.label}</span>{bundle.state === 'exporting' && taskId !== null ? <div className="cell-sub">摆渡任务 #{taskId}</div> : null}</TableCell>
                        <TableCell className="dim-cell">{formatDateTime(bundle.created_at)}</TableCell>
                        <TableCell>
                          <div className="row-actions" onClick={(event) => event.stopPropagation()}>
                            {onViewTask && taskId !== null ? (
                              <Button type="button" size="xs" variant="outline" onClick={() => onViewTask(taskId, bundle.source_ref)}><PlayIcon size={11} />查看任务</Button>
                            ) : (
                              <span className="faint">—</span>
                            )}
                          </div>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
              </div>
              <TablePagination
                page={bundlePage}
                totalPages={bundleTotalPages}
                total={bundles.length}
                startItem={bundles.length ? (bundlePage - 1) * bundlesPageSize + 1 : 0}
                endItem={Math.min(bundles.length, bundlePage * bundlesPageSize)}
                pageSize={bundlesPageSize}
                pageSizes={[20, 50, 100]}
                onPageChange={setBundlesPage}
                onPageSizeChange={(size) => { setBundlesPageSize(size); setBundlesPage(1); }}
              />
            </div>
          ) : (
            <div className="empty">
              <span className="empty-icon"><PackageIcon size={17} /></span>
              <strong>还没有离线镜像包</strong>
              <p>在「镜像搜索」中选择镜像并导出，生成的离线包会显示在这里。</p>
            </div>
          )}
        </div>
      ) : (
        <div>
          <div className="stat-line">
            <span className="stat"><b>{registries.length}</b> 个 Registry</span><span className="divider">·</span>
            <span className="stat"><b>{registries.reduce((sum, item) => sum + item.count, 0)}</b> 个镜像</span>
          </div>
          {registryNotice ? <p className="panel-note" style={{ marginBottom: 8 }}>{registryNotice}</p> : null}
          {lastRegistryExport ? (
            <div className="panel-note mb-2 flex flex-wrap items-center justify-between gap-2">
              <span>已创建离线导出任务 #{lastRegistryExport.taskId}（<code className="font-mono">{lastRegistryExport.source}</code>），正在后台导出。</span>
              <Button type="button" size="xs" variant="outline" onClick={() => { setLastRegistryExport(null); onTabChange('local'); }}>前往本地镜像包下载</Button>
            </div>
          ) : null}
          {registryError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{registryError}</span></div> : null}
          {registries.length === 0 ? (
            <div className="empty"><span className="empty-icon"><ServerIcon size={17} /></span><strong>还没有配置 Registry</strong><p>在 <code className="font-mono">MANAGED_REGISTRIES</code> 里添加要浏览的地址。</p></div>
          ) : (
            <div className="registry-layout">
              <aside className="registry-list" aria-label="Registry 列表">
                <div className="registry-list-head">Registry</div>
                {registries.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`registry-item ${registry === item.id ? 'is-active' : ''}`}
                    onClick={() => { if (item.id !== registry) { setRegistry(item.id); setRegistryImages([]); setSelectedRegistryRepo(null); } }}
                  >
                    <span className="dot" />
                    <span className="registry-item-name">{item.label}</span>
                    <span className="count">{item.count} 个镜像</span>
                  </button>
                ))}
              </aside>
              <div>
                {registryLoading && registryImages.length === 0 ? (
                  <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在读取镜像…</strong></div>
                ) : registryImages.length ? (
                  <div className="overflow-hidden rounded-xl border border-border bg-card shadow-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/70 px-3 py-2 text-[11px] text-muted-foreground">
                      <span>{new Set(registryImages.map((image) => image.repository)).size} 个仓库 · {registryImages.length} 个标签</span>
                    </div>
                    <div className="p-2">
                      <RegistryRepoTable
                        key={registry}
                        groups={registryRepoGroups}
                        onOpenRepo={setSelectedRegistryRepo}
                      />
                    </div>
                  </div>
                ) : (
                  currentRegistry?.configured && currentRegistry.count === 0 ? (
                    <div className="empty"><span className="empty-icon"><ServerIcon size={17} /></span><strong>还没有镜像</strong><p>点「刷新目录」读取。</p></div>
                  ) : (
                    <div className="empty"><span className="empty-icon"><SearchIcon size={17} /></span><strong>没有匹配的镜像</strong><p>换个关键词或其他 Registry。</p></div>
                  )
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {selectedRegistryRepoGroup ? (
        <Sheet open onOpenChange={(next) => { if (!next) setSelectedRegistryRepo(null); }}>
          <SheetContent aria-label="仓库详情" showCloseButton={false} className="artifact-root">
            <SheetTitle className="sr-only">仓库详情</SheetTitle>
            <div className="drawer-top">
              <div className="drawer-overline">REGISTRY<i /><span className="muted">仓库详情</span></div>
              <Button type="button" variant="ghost" size="icon-sm" aria-label="关闭仓库详情" onClick={() => setSelectedRegistryRepo(null)}>
                <XIcon size={17} />
              </Button>
            </div>
            <div className="drawer-scroll">
              <div className="drawer-hero">
                <span className="model-mark xl" style={{ background: 'var(--artifact-primary-soft)', color: 'var(--artifact-primary)' }}>
                  <PackageIcon size={25} />
                </span>
                <div className="drawer-hero-copy">
                  <div className="drawer-overline">
                    <span className="chip chip-blue"><ServerIcon size={11} />{registry}</span>
                  </div>
                  <h2 style={{ wordBreak: 'break-all' }}>{selectedRegistryRepoGroup.repository}</h2>
                  <p className="sub">{selectedRegistryRepoGroup.images.length} 个标签</p>
                </div>
              </div>
              <div className="drawer-section">
                <div className="section-head">
                  <h3>标签</h3>
                  <span className="meta">{selectedRegistryRepoGroup.images.length} 个</span>
                </div>
                <div className="space-y-2">
                  {selectedRegistryRepoGroup.images.map((image) => (
                    <div key={image.id} data-registry-tag={image.tag} className="rounded-lg border border-border/70 bg-background/60 p-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="tag-chip is-hot">{image.tag}</span>
                        {image.platforms.length ? (
                          <span className="inline-flex flex-wrap gap-1">
                            {image.platforms.map((platform) => (
                              <span key={platform} className="platform">{platform.replace('linux/', '')}</span>
                            ))}
                          </span>
                        ) : null}
                        {image.size_bytes ? <span className="font-mono text-[10.5px] text-muted-foreground">{formatBytes(image.size_bytes)}</span> : null}
                        <span className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-1.5">
                          <code className="min-w-0 break-all font-mono text-[11px] text-muted-foreground" title={`${image.registry}/${image.repository}:${image.tag}`}>
                            {image.repository}:{image.tag}
                          </code>
                          <Button
                            type="button"
                            size="icon-xs"
                            variant="ghost"
                            className="shrink-0"
                            aria-label="复制镜像名:标签"
                            title="复制镜像名:标签"
                            onClick={() => void copyRegistryReference(image)}
                          >
                            <CopyIcon size={12} />
                          </Button>
                          <Button type="button" size="xs" variant="outline" onClick={() => { setExportPlatform('__all__'); setExportTarget(image); }}>
                            <DownloadIcon size={11} />导出离线包
                          </Button>
                        </span>
                      </div>
                      {image.digest || image.last_seen_at || image.updated_at ? (
                        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                          {image.digest ? <span className="min-w-0 break-all font-mono text-[10.5px]" title={image.digest}>{image.digest}</span> : null}
                          {image.last_seen_at || image.updated_at ? (
                            <span>更新于 {formatRelative(image.last_seen_at || image.updated_at)}</span>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </SheetContent>
        </Sheet>
      ) : null}

      {selectedBundle ? (
        <Sheet open onOpenChange={(next) => { if (!next) setSelectedBundle(null); }}>
          <SheetContent aria-label="离线镜像包详情" showCloseButton={false} className="artifact-root">
            <SheetTitle className="sr-only">离线镜像包详情</SheetTitle>
            <div className="drawer-top">
              <div className="drawer-overline">IMAGE BUNDLE<i /><span className="muted">离线镜像包</span></div>
              <Button type="button" variant="ghost" size="icon-sm" aria-label="关闭详情" onClick={() => setSelectedBundle(null)}><XIcon size={17} /></Button>
            </div>
            <div className="drawer-scroll">
              <div className="drawer-hero">
                <span className="model-mark xl" style={{ background: 'var(--artifact-primary-soft)', color: 'var(--artifact-primary)' }}><PackageIcon size={25} /></span>
                <div className="drawer-hero-copy">
                  <div className="drawer-overline"><span className="chip chip-blue">{STATE_META[selectedBundle.state]?.label || selectedBundle.state}</span><span>镜像仓 / 离线包</span></div>
                  <h2>{selectedBundle.bundle_name}</h2>
                  <p className="sub">{selectedBundle.source_ref}</p>
                  {selectedTaskId !== null ? (
                    <p className="sub">摆渡任务 #{selectedTaskId}{selectedBundle.state === 'exporting' ? ' · 导出中' : ''}</p>
                  ) : null}
                </div>
              </div>
              <div className="path-block">
                <div className="path-head"><span>OCI layout / 导出文件</span><Button type="button" variant="ghost" size="xs" onClick={() => { void navigator.clipboard?.writeText(selectedBundle.export_path || selectedBundle.oci_path || ''); toast.success('已复制路径'); }}><CopyIcon size={11} />复制</Button></div>
                <code>{selectedBundle.export_path || selectedBundle.oci_path || '—'}</code>
              </div>
              <div className="mb-3 flex flex-wrap items-center gap-2">
                {selectedBundle.state === 'exported' && selectedBundle.export_path ? (
                  <Button asChild size="sm" variant="outline">
                    <a href={imageBundleDownloadUrl(selectedBundle.id, 'tar')} download aria-label="下载 tar">
                      <DownloadIcon size={14} />下载 tar
                    </a>
                  </Button>
                ) : null}
                {selectedBundle.state === 'exported' && selectedBundle.sidecar_path ? (
                  <Button asChild size="sm" variant="outline">
                    <a href={imageBundleDownloadUrl(selectedBundle.id, 'sidecar')} download aria-label="下载 sidecar">
                      <DownloadIcon size={14} />下载 sidecar
                    </a>
                  </Button>
                ) : null}
                {onViewTask && selectedTaskId !== null ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      onViewTask(selectedTaskId, selectedBundle.source_ref);
                      setSelectedBundle(null);
                    }}
                  >
                    <PlayIcon size={14} />查看导出任务 #{selectedTaskId}
                  </Button>
                ) : null}
              </div>
              {selectedBundle.state !== 'exported' ? (
                <p className="panel-note mb-3">
                  {selectedBundle.state === 'exporting'
                    ? `导出进行中${selectedTaskId !== null ? `：摆渡任务 #${selectedTaskId}` : ''}。完成后可在此下载 tar 与 sidecar。`
                    : '导出失败或未完成，暂不可下载 tar 与 sidecar。'}
                </p>
              ) : !selectedBundle.export_path && !selectedBundle.sidecar_path ? (
                <p className="panel-note mb-3">导出记录已完成，但导出文件路径缺失，暂不可下载。</p>
              ) : !selectedBundle.export_path || !selectedBundle.sidecar_path ? (
                <p className="panel-note mb-3">部分导出文件缺失，仅提供已生成文件的下载。</p>
              ) : null}
              <div className="integrity-panel" style={{ marginTop: 0 }}>
                <div className="integrity-head">
                  <div className="integrity-title"><span className="integrity-icon"><ShieldCheckIcon size={15} /></span><div><h3>OCI 完整性信息</h3><p>manifest digest、blob 与 tar 校验摘要</p></div></div>
                  <span className={`integrity-badge ${selectedBundle.state === 'exported' ? 'is-success' : selectedBundle.state === 'failed' ? 'is-danger' : 'is-info'}`}>{STATE_META[selectedBundle.state]?.label || selectedBundle.state}</span>
                </div>
                <div className="provider-row">
                  <span className="provider-mark-light" style={{ color: 'var(--artifact-primary)' }}><LayersIcon size={15} /></span>
                  <div className="provider-copy"><div className="provider-repo">manifest {selectedBundle.manifest_digest || '—'}</div><div className="provider-meta">{selectedBundle.blobs} 个 blob · 保留原始 digest · 多架构</div></div>
                </div>
                {selectedBundle.error ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{selectedBundle.error}</span></div> : null}
              </div>
              <div className="metric-grid">
                <div className="metric"><div className="metric-label"><DownloadIcon size={12} /> 体积</div><div className="metric-value">{formatBytes(selectedBundle.size_bytes)}</div></div>
                <div className="metric"><div className="metric-label"><LayersIcon size={12} /> 平台</div><div className="metric-value" style={{ fontSize: 10 }}>{selectedBundle.platforms.join(' + ') || '—'}</div></div>
                <div className="metric"><div className="metric-label"><ClockIcon size={12} /> 创建</div><div className="metric-value" style={{ fontSize: 10.5 }}>{formatRelative(selectedBundle.created_at)}</div></div>
              </div>
              <div className="drawer-section">
                <div className="section-head"><h3>tar / sidecar</h3><span className="meta">完整性摘要</span></div>
                <div className="config-grid">
                  <div className="config-item"><div className="config-label">tar_sha256</div><div className="config-value">{selectedBundle.tar_sha256 || '—'}</div></div>
                  <div className="config-item"><div className="config-label">摆渡任务</div><div className="config-value">{selectedTaskId !== null ? `#${selectedTaskId} · ${kindLabel('image_bundle_export')}` : '—'}</div></div>
                  <div className="config-item"><div className="config-label">sidecar</div><div className="config-value">{selectedBundle.sidecar_path || '—'}</div></div>
                  <div className="config-item"><div className="config-label">OCI layout</div><div className="config-value">{selectedBundle.oci_path || '—'}</div></div>
                </div>
              </div>
            </div>
          </SheetContent>
        </Sheet>
      ) : null}

      {exportTarget ? (
        <Dialog
          open
          onOpenChange={(open) => {
            if (!open && !exportingRegistryImage) {
              setExportTarget(null);
              setExportPlatform('__all__');
            }
          }}
        >
          <DialogContent className="sm:max-w-lg">
            <DialogHeader>
              <DialogTitle>导出离线镜像包</DialogTitle>
              <DialogDescription>直接从受管 Registry 拉取镜像并打包，无需先创建同步任务。</DialogDescription>
            </DialogHeader>
            <div className="space-y-4 py-1">
              <div className="space-y-1.5">
                <Label>镜像引用</Label>
                <code className="block break-all rounded-md border border-border bg-secondary/50 px-2.5 py-2 font-mono text-xs text-foreground">{exportImageRef}</code>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="registry-export-platform">导出架构</Label>
                <Select value={exportPlatform} onValueChange={setExportPlatform} disabled={exportingRegistryImage}>
                  <SelectTrigger id="registry-export-platform" className="w-full" aria-label="导出架构">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="__all__">全部架构（镜像索引包含的所有平台）</SelectItem>
                    <SelectItem value="linux/amd64">linux/amd64</SelectItem>
                    <SelectItem value="linux/arm64">linux/arm64</SelectItem>
                    <SelectItem value="linux/arm/v7">linux/arm/v7</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <p className="text-xs leading-5 text-muted-foreground">导出会在后台任务队列执行；完成后到「本地镜像包」下载 tar 与 sidecar，无需再同步到其他 Registry。</p>
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" disabled={exportingRegistryImage} onClick={() => { setExportTarget(null); setExportPlatform('__all__'); }}>取消</Button>
              <Button type="button" disabled={exportingRegistryImage} onClick={() => void exportRegistryImage()}>
                {exportingRegistryImage ? <LoaderCircleIcon size={14} className="spin" /> : <DownloadIcon size={14} />}
                {exportingRegistryImage ? '正在创建导出任务…' : '开始导出'}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      ) : null}

      {syncInitial ? (
        <SyncDialog
          key={syncInitial}
          initialSource={syncInitial}
          onClose={() => setSyncInitial(null)}
          onCreated={() => setSyncInitial(null)}
        />
      ) : null}
    </div>
  );
}
