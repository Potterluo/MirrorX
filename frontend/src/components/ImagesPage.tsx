/** Image artifact management: offline export bundles and read-only registry browser. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  AlertTriangleIcon,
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
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { taskKeys } from '@/hooks/useTasks';
import type { ImageBundle, RegistryImage, RegistryInfo, SyncTask } from '@/types';
import { formatBytes, formatDateTime, formatRelative, kindLabel } from '@/lib/artifacts';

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

const STATE_META: Record<string, { label: string; cls: string }> = {
  exported: { label: '已导出', cls: 'is-success' },
  exporting: { label: '导出中', cls: 'is-info' },
  failed: { label: '失败', cls: 'is-danger' },
};

function registrySourceMeta(item: RegistryInfo): {
  label: string;
  variant: 'success' | 'soft' | 'outline';
} {
  const source = item.source ?? (item.configured ? (item.count > 0 ? 'configured+known' : 'configured') : 'known');
  if (source === 'configured+known') return { label: '配置 + 引用', variant: 'success' };
  if (source === 'configured') return { label: '配置', variant: 'soft' };
  return { label: '任务引用', variant: 'outline' };
}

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
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="sync-dialog-title">
        <div className="modal-head">
          <div><h2 id="sync-dialog-title">新建镜像摆渡任务</h2><p>保留 MirrorX 现有 Registry → Registry 同步能力；任务会出现在摆渡任务台账中。</p></div>
          <Button type="button" variant="ghost" size="icon-sm" aria-label="关闭同步对话框" onClick={onClose}><XIcon size={17} /></Button>
        </div>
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
      </div>
    </div>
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
    apiClient.listRegistryImages(registry, search)
      .then((data) => { if (active) setRegistryImages(data.items); })
      .catch((error) => { if (active) setRegistryError(messageOf(error, '加载 Registry 镜像失败。')); })
      .finally(() => { if (active) setRegistryLoading(false); });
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

  // These dialogs/drawer are local to ImagesPage; App's global Escape handler
  // skips keys inside [role="dialog"], so close the topmost local overlay here.
  useEffect(() => {
    if (!syncInitial && !selectedBundle) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      if (syncInitial) {
        setSyncInitial(null);
        return;
      }
      setSelectedBundle(null);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [syncInitial, selectedBundle]);

  const refreshRegistryCache = async () => {
    setRefreshingRegistry(true);
    setRegistryNotice('');
    try {
      const result = await apiClient.refreshRegistries(registry);
      const checked = result.registries_checked;
      const discovered = result.discovered_repositories;
      const parts: string[] = [];
      if (typeof checked === 'number') parts.push(`已检查 ${checked} 个受管 Registry`);
      if (typeof discovered === 'number') parts.push(`发现 ${discovered} 个仓库`);
      parts.push(`更新 ${result.refreshed} 个标签`);
      let notice = parts.join('，');
      if ((checked ?? 0) === 0) {
        notice += '。当前 Registry 未加入 MANAGED_REGISTRIES，仅刷新已知引用的标签；加入受管列表后才支持 _catalog 目录发现。';
      } else if (result.errors.length) {
        const first = result.errors[0];
        const scope = first.registry || first.repository || '';
        notice += `；${result.errors.length} 项失败${scope ? `（${scope}：${first.error}）` : `（${first.error}）`}`;
        if ((discovered ?? 0) === 0) {
          notice += '。未发现可枚举的仓库：当前 Registry 可能不支持 v2 _catalog 或鉴权失败，仅显示已知任务 / 离线包引用。';
        }
      } else if ((discovered ?? 0) === 0) {
        notice += '。未发现可枚举的仓库，仅显示已知引用。';
      }
      if ((result.skipped_known_repositories ?? 0) > 0) {
        notice += `；已知引用较多，本次每个 Registry 仅逐个刷新最新 8 个仓库的标签（另有 ${result.skipped_known_repositories} 个使用缓存）。`;
      }
      setRegistryNotice(notice);
      if (result.errors.length) toast.error(`部分 Registry 刷新失败：${result.errors[0].error}`);
      else toast.success('Registry 目录与标签已刷新');
      setReloadTick((value) => value + 1);
    } catch (error) {
      toast.error(messageOf(error, '刷新 Registry 缓存失败。'));
    } finally {
      setRefreshingRegistry(false);
    }
  };

  const currentRegistry = registries.find((item) => item.id === registry) ?? null;
  const selectedTaskId = selectedBundle?.task_id ?? null;

  return (
    <div className="view">
      <div className="page-head">
        <div>
          <h1 className="page-title">镜像</h1>
        </div>
      </div>
      <div className="subtabs" role="tablist" aria-label="镜像视图">
        <button type="button" role="tab" aria-selected={activeTab === 'search'} className={`subtab ${activeTab === 'search' ? 'is-active' : ''}`} onClick={() => onTabChange('search')}>镜像搜索</button>
        <button type="button" role="tab" aria-selected={activeTab === 'registry'} className={`subtab ${activeTab === 'registry' ? 'is-active' : ''}`} onClick={() => onTabChange('registry')}>Registry 浏览</button>
        <button type="button" role="tab" aria-selected={activeTab === 'local'} className={`subtab ${activeTab === 'local' ? 'is-active' : ''}`} onClick={() => onTabChange('local')}>本地镜像包 <span className="subtab-count" aria-hidden="true">{bundles.length}</span></button>
      </div>

      {activeTab === 'search' ? (
        <div className="space-y-3 pt-3">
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
          <div className="toolbar">
            <span className="toolbar-label">
              由镜像搜索导出，保存在 {storePath || '未配置'}。仅支持导出。
            </span>
            <span style={{ flex: 1 }} />
            <Button type="button" size="sm" variant="outline" disabled={bundlesLoading} onClick={() => setReloadTick((value) => value + 1)}><RefreshCwIcon size={13} className={bundlesLoading ? 'spin' : ''} />刷新</Button>
          </div>
          {bundlesError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{bundlesError}</span></div> : null}
          {bundlesLoading && bundles.length === 0 ? (
            <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在读取离线镜像包…</strong></div>
          ) : bundles.length ? (
            <div className="table-wrap">
              <table className="ledger" style={{ minWidth: 1080 }}>
                <thead><tr><th>镜像包</th><th>来源 / 引用</th><th>Manifest digest</th><th>平台</th><th>大小</th><th>状态</th><th>创建</th><th style={{ width: 116 }}>操作</th></tr></thead>
                <tbody>
                  {bundles.map((bundle) => {
                    const meta = STATE_META[bundle.state] || STATE_META.exporting;
                    const taskId = bundle.task_id;
                    return (
                      <tr key={bundle.id} style={{ cursor: 'pointer' }} onClick={() => setSelectedBundle(bundle)}>
                        <td>
                          <div className="bundle-ref">
                            <span className="bundle-icon"><PackageIcon size={15} /></span>
                            <div><div className="bundle-name">{bundle.bundle_name}</div><div className="bundle-source">OCI layout · 本地镜像仓</div></div>
                          </div>
                        </td>
                        <td><div className="cell-main mono" style={{ fontSize: 10 }}>{bundle.source_ref}</div><div className="cell-sub">{bundle.blobs} blobs{bundle.error ? ` · ${bundle.error}` : ''}</div></td>
                        <td><span className="digest">{bundle.manifest_digest ? `${bundle.manifest_digest.slice(0, 22)}…` : '—'}</span></td>
                        <td><div className="platform-pills">{bundle.platforms.slice(0, 3).map((item) => <span key={item} className="platform">{item.replace('linux/', '')}</span>)}</div></td>
                        <td className="mono-nowrap">{formatBytes(bundle.size_bytes)}</td>
                        <td><span className={`status ${meta.cls}`}>{meta.label}</span>{bundle.state === 'exporting' && taskId !== null ? <div className="cell-sub">摆渡任务 #{taskId}</div> : null}</td>
                        <td className="dim-cell">{formatDateTime(bundle.created_at)}</td>
                        <td>
                          <div className="row-actions" onClick={(event) => event.stopPropagation()}>
                            {onViewTask && taskId !== null ? (
                              <Button type="button" size="xs" variant="outline" onClick={() => onViewTask(taskId, bundle.source_ref)}><PlayIcon size={11} />查看任务</Button>
                            ) : (
                              <span className="faint">—</span>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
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
            <span className="stat"><b>{registries.length}</b>已知 Registry</span><span className="divider">·</span>
            <span className="stat"><b>{registries.reduce((sum, item) => sum + item.count, 0)}</b>已知镜像引用</span>
            <span className="chip chip-outline"><ServerIcon size={11} />已知引用只读视图</span>
          </div>
          <p className="panel-note mb-3">
            只读展示 MirrorX 已知引用与标签缓存；在线搜索请用「镜像搜索」的上游搜索 API，不在此页。刷新会尝试从 <code className="font-mono">MANAGED_REGISTRIES</code> 各受管 Registry 的 v2 <code className="font-mono">_catalog</code> 发现仓库并更新 tags；不支持 catalog 的 Registry（如 Docker Hub）仍只显示已知任务 / 离线包引用，不是全量枚举所有远端。<code className="font-mono">auth.json</code>（<code className="font-mono">REGISTRY_AUTH_FILE</code>）仅用于鉴权。
          </p>
          {registryNotice ? <p className="panel-note" style={{ marginBottom: 8 }}>{registryNotice}</p> : null}
          {registryError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{registryError}</span></div> : null}
          <div className="toolbar">
            <span className="toolbar-label">当前已知 Registry</span>
            <span className="chip chip-blue"><ServerIcon size={11} />{registry || '—'}</span>
            <span style={{ flex: 1 }} />
            <Button type="button" size="sm" variant="outline" disabled={refreshingRegistry || !registry} title="尝试从 MANAGED_REGISTRIES 各受管 Registry 的 v2 _catalog 发现仓库并更新 tags；不支持目录接口的 Registry 仅显示已知引用，不是全量枚举所有远端" onClick={() => void refreshRegistryCache()}><RefreshCwIcon size={13} className={refreshingRegistry ? 'spin' : ''} />刷新 Registry 目录与标签</Button>
          </div>
          {registries.length === 0 ? (
            <div className="empty"><span className="empty-icon"><ServerIcon size={17} /></span><strong>还没有已知 Registry</strong><p>配置 MANAGED_REGISTRIES 或创建镜像任务后，这里会显示已知引用。</p></div>
          ) : (
            <div className="registry-layout">
              <aside className="registry-list" aria-label="Registry 列表">
                <div className="registry-list-head">已知 Registry</div>
                {registries.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`registry-item ${registry === item.id ? 'is-active' : ''}`}
                    style={{ alignItems: 'flex-start' }}
                    onClick={() => { if (item.id !== registry) { setRegistry(item.id); setRegistryImages([]); } }}
                  >
                    <span className="dot" style={{ marginTop: 5 }} />
                    <span className="flex min-w-0 flex-1 flex-col items-start gap-1">
                      <span className="registry-item-name">{item.label}</span>
                      <span className="flex flex-wrap items-center gap-1.5">
                        {(() => {
                          const meta = registrySourceMeta(item);
                          return <Badge variant={meta.variant} className="h-4 px-1.5 text-[10px]">{meta.label}</Badge>;
                        })()}
                        <span className="count">{item.count} 个引用</span>
                      </span>
                    </span>
                  </button>
                ))}
              </aside>
              <div>
                {registryLoading && registryImages.length === 0 ? (
                  <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在读取 Registry 镜像…</strong></div>
                ) : registryImages.length ? (
                  <div className="table-wrap">
                    <table className="ledger" style={{ minWidth: 820 }}>
                      <thead><tr><th>仓库 / 标签</th><th>Digest</th><th>平台</th><th>大小</th><th>操作</th></tr></thead>
                      <tbody>
                        {registryImages.map((image) => (
                          <tr key={image.id}>
                            <td><div className="cell-main mono">{image.repository}</div><div className="cell-sub"><span className="tag-chip is-hot">{image.tag}</span></div></td>
                            <td><span className="digest">{image.digest || '缓存中暂无 digest'}</span></td>
                            <td><div className="platform-pills">{image.platforms.length ? image.platforms.slice(0, 3).map((item) => <span key={item} className="platform">{item.replace('linux/', '')}</span>) : <span className="faint">—</span>}</div></td>
                            <td className="mono-nowrap">{image.size_bytes ? formatBytes(image.size_bytes) : '—'}</td>
                            <td><div className="row-actions">
                              <Button type="button" size="xs" variant="outline" onClick={() => setSyncInitial(`${image.registry}/${image.repository}:${image.tag}`)}><PlayIcon size={11} />同步</Button>
                            </div></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  currentRegistry?.configured && currentRegistry.count === 0 ? (
                    <div className="empty"><span className="empty-icon"><ServerIcon size={17} /></span><strong>已配置的 Registry 还没有镜像引用</strong><p>已配置受管 Registry，但 MirrorX 还没有它的镜像引用；刷新 Registry 目录或创建镜像同步 / 离线导出任务后会出现在已知引用里。</p></div>
                  ) : (
                    <div className="empty"><span className="empty-icon"><SearchIcon size={17} /></span><strong>这个 Registry 下没有匹配的已知引用</strong><p>调整搜索关键词或切换到其他 Registry；刷新会尝试从受管 Registry 的 v2 _catalog 发现仓库并更新标签，不支持 catalog 的 Registry 仅显示已知引用。</p></div>
                  )
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {selectedBundle ? (
        <div className="drawer-backdrop" onClick={(event) => { if (event.target === event.currentTarget) setSelectedBundle(null); }}>
          <aside className="drawer" role="dialog" aria-modal="true" aria-label="离线镜像包详情">
            <div className="drawer-top">
              <div className="drawer-overline">IMAGE BUNDLE<i /><span className="muted">离线镜像包</span></div>
              <Button type="button" variant="ghost" size="icon-sm" aria-label="关闭详情" onClick={() => setSelectedBundle(null)}><XIcon size={17} /></Button>
            </div>
            <div className="drawer-scroll">
              <div className="drawer-hero">
                <span className="model-mark xl" style={{ background: 'var(--primary-soft)', color: 'var(--primary)' }}><PackageIcon size={25} /></span>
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
                  <span className="provider-mark-light" style={{ color: 'var(--primary)' }}><LayersIcon size={15} /></span>
                  <div className="provider-copy"><div className="provider-repo">manifest {selectedBundle.manifest_digest || '—'}</div><div className="provider-meta">{selectedBundle.blobs} 个 blob · 保留原始 digest · 多架构</div></div>
                </div>
                <p className="panel-note">离线包由 OCI layout 与 bundle.json 组成；导出的 tar 与 sidecar 保存在 IMAGE_STORE_PATH/exports 下。本期只做导出，不提供导入或推送到 Registry。</p>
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
            <div className="drawer-footer justify-end">
              <Button type="button" onClick={() => setSelectedBundle(null)}>关闭</Button>
            </div>
          </aside>
        </div>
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
