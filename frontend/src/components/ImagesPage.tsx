/** Image artifact management: offline export bundles and read-only registry browser. */
import { useCallback, useEffect, useRef, useState } from 'react';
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
  Trash2Icon,
  XIcon,
} from 'lucide-react';

import { apiClient } from '@/api/client';
import type { ImageBundle, RegistryImage, RegistryInfo, SyncTask } from '@/types';
import { formatBytes, formatDateTime, formatRelative, kindLabel } from '@/lib/artifacts';

type ImagesTab = 'local' | 'registry';

interface ImagesPageProps {
  search: string;
  tab: ImagesTab;
  onTabChange: (tab: ImagesTab) => void;
  openExportTick: number;
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

const STATE_META: Record<string, { label: string; cls: string }> = {
  exported: { label: '已导出', cls: 'is-success' },
  exporting: { label: '导出中', cls: 'is-info' },
  failed: { label: '失败', cls: 'is-danger' },
};

function ExportDialog({ initialSource, onClose, onCreated }: { initialSource?: string; onClose: () => void; onCreated: () => void }) {
  const [source, setSource] = useState(initialSource || '');
  const [bundleName, setBundleName] = useState('');
  const [tlsVerify, setTlsVerify] = useState(true);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const submit = async () => {
    const value = source.trim();
    if (!value) {
      setError('请填写要导出的镜像引用，例如 docker.io/library/nginx:latest。');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      const result = await apiClient.exportImageBundle({ source_image: value, bundle_name: bundleName.trim() || null, tls_verify: tlsVerify });
      toast.success(`已创建离线镜像包导出任务 #${result.task.id}（${result.bundle_name}）`);
      onCreated();
    } catch (err) {
      setError(messageOf(err, '创建离线镜像包导出任务失败。'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="image-export-title">
        <div className="modal-head">
          <div>
            <h2 id="image-export-title">导出离线镜像包</h2>
            <p>拉取镜像到本地 OCI 镜像仓并导出 tar + sidecar，保留多架构与原始 digest。</p>
          </div>
          <button type="button" className="icon-btn" aria-label="关闭导出对话框" onClick={onClose}><XIcon size={17} /></button>
        </div>
        <div className="modal-body">
          <div className="form-grid one">
            <div className="field">
              <label htmlFor="export-source">镜像引用</label>
              <input id="export-source" type="text" value={source} placeholder="docker.io/library/nginx:latest" autoComplete="off" spellCheck={false} autoFocus onChange={(event) => setSource(event.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="export-name">离线包名称（可选）</label>
              <input id="export-name" type="text" value={bundleName} placeholder="默认由镜像名和标签生成" autoComplete="off" spellCheck={false} onChange={(event) => setBundleName(event.target.value)} />
            </div>
            <label className="flex items-center gap-2 text-xs text-muted-foreground" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <input type="checkbox" checked={tlsVerify} onChange={(event) => setTlsVerify(event.target.checked)} />
              校验源 Registry HTTPS 证书
            </label>
          </div>
          {error ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{error}</span></div> : null}
          <p className="form-note">导出任务会执行 <code>skopeo copy --all</code> 到本地 OCI layout，再打包为 tar 并生成 <code>bundle.json</code>；本期只做导出，不提供导入与推送回 Registry。Registry 认证沿用 MirrorX 的 authfile。</p>
        </div>
        <div className="modal-foot">
          <button type="button" className="btn btn-secondary" onClick={onClose}>取消</button>
          <button type="button" className="btn btn-primary" disabled={submitting} onClick={() => void submit()}>
            {submitting ? <LoaderCircleIcon size={14} className="spin" /> : <DownloadIcon size={14} />}创建导出任务
          </button>
        </div>
      </div>
    </div>
  );
}

function SyncDialog({ initialSource, onClose, onCreated }: { initialSource: string; onClose: () => void; onCreated: (task: SyncTask) => void }) {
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
          <button type="button" className="icon-btn" aria-label="关闭同步对话框" onClick={onClose}><XIcon size={17} /></button>
        </div>
        <div className="modal-body">
          <div className="form-grid one">
            <div className="field"><label htmlFor="sync-source">源镜像</label><input id="sync-source" type="text" value={source} onChange={(event) => setSource(event.target.value)} autoComplete="off" spellCheck={false} autoFocus /></div>
            <div className="field"><label htmlFor="sync-target">目标镜像</label><input id="sync-target" type="text" value={target} placeholder="harbor.local/your-project/nginx:latest" onChange={(event) => setTarget(event.target.value)} autoComplete="off" spellCheck={false} /></div>
          </div>
          {error ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{error}</span></div> : null}
          <p className="form-note">这里只创建单次镜像同步任务；定时任务、仓库级同步与批量任务继续使用原有「新任务」入口。</p>
        </div>
        <div className="modal-foot">
          <button type="button" className="btn btn-secondary" onClick={onClose}>取消</button>
          <button type="button" className="btn btn-primary" disabled={submitting} onClick={() => void submit()}>
            {submitting ? <LoaderCircleIcon size={14} className="spin" /> : <PlayIcon size={14} />}开始同步
          </button>
        </div>
      </div>
    </div>
  );
}

export function ImagesPage({ search, tab, onTabChange, openExportTick }: ImagesPageProps) {
  const [bundles, setBundles] = useState<ImageBundle[]>([]);
  const [storeEnabled, setStoreEnabled] = useState(true);
  const [storePath, setStorePath] = useState('');
  const [bundlesLoading, setBundlesLoading] = useState(true);
  const [bundlesError, setBundlesError] = useState('');
  const [reloadTick, setReloadTick] = useState(0);
  const [selectedBundle, setSelectedBundle] = useState<ImageBundle | null>(null);
  const [exportOpen, setExportOpen] = useState(false);
  const [exportInitial, setExportInitial] = useState<string | undefined>(undefined);
  const [syncInitial, setSyncInitial] = useState<string | null>(null);
  const [exportTick, setExportTick] = useState(0);
  const lastOpenExportTick = useRef(openExportTick);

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
    apiClient.listImageBundles(search)
      .then((data) => {
        setBundles(data.items);
        setStoreEnabled(data.store_enabled);
        setStorePath(data.store_path);
      })
      .catch((error) => setBundlesError(messageOf(error, '加载离线镜像包失败。')))
      .finally(() => setBundlesLoading(false));
  }, [search]);

  useEffect(() => { loadBundles(); }, [loadBundles, reloadTick]);

  const loadRegistries = useCallback(() => {
    apiClient.listRegistries()
      .then((data) => {
        setRegistries(data.items);
        setRegistry((current) => current || data.items[0]?.id || '');
      })
      .catch((error) => setRegistryError(messageOf(error, '加载 Registry 列表失败。')));
  }, []);

  useEffect(() => { loadRegistries(); }, [loadRegistries, reloadTick]);

  useEffect(() => {
    if (tab !== 'registry' || !registry) return;
    let active = true;
    setRegistryLoading(true);
    setRegistryError('');
    apiClient.listRegistryImages(registry, search)
      .then((data) => { if (active) setRegistryImages(data.items); })
      .catch((error) => { if (active) setRegistryError(messageOf(error, '加载 Registry 镜像失败。')); })
      .finally(() => { if (active) setRegistryLoading(false); });
    return () => { active = false; };
  }, [tab, registry, search, reloadTick]);

  useEffect(() => {
    if (openExportTick > lastOpenExportTick.current) {
      lastOpenExportTick.current = openExportTick;
      setExportInitial(undefined);
      setExportTick((value) => value + 1);
      setExportOpen(true);
    }
  }, [openExportTick]);

  // These dialogs/drawer are local to ImagesPage; App's global Escape handler
  // skips keys inside [role="dialog"], so close the topmost local overlay here.
  useEffect(() => {
    if (!exportOpen && !syncInitial && !selectedBundle) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      if (exportOpen) {
        setExportOpen(false);
        return;
      }
      if (syncInitial) {
        setSyncInitial(null);
        return;
      }
      setSelectedBundle(null);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [exportOpen, syncInitial, selectedBundle]);

  const openExport = (source?: string) => {
    setExportInitial(source);
    setExportTick((value) => value + 1);
    setExportOpen(true);
  };

  const refreshRegistryCache = async () => {
    setRefreshingRegistry(true);
    setRegistryNotice('');
    try {
      const result = await apiClient.refreshRegistries(registry);
      setRegistryNotice(`已从 skopeo 刷新 ${result.repositories} 个仓库、${result.refreshed} 个标签${result.errors.length ? `；${result.errors.length} 个仓库失败` : ''}`);
      if (result.errors.length) toast.error(`部分仓库刷新失败：${result.errors[0].error}`);
      else toast.success('Registry 标签缓存已刷新');
      setReloadTick((value) => value + 1);
    } catch (error) {
      toast.error(messageOf(error, '刷新 Registry 缓存失败。'));
    } finally {
      setRefreshingRegistry(false);
    }
  };

  const deleteBundle = async (bundle: ImageBundle) => {
    if (!window.confirm(`确定删除本地离线镜像包「${bundle.bundle_name}」？只删除本地导出文件，不影响远端 Registry。`)) return;
    try {
      await apiClient.deleteImageBundle(bundle.id);
      toast.success('本地离线镜像包已删除');
      setSelectedBundle(null);
      setReloadTick((value) => value + 1);
    } catch (error) {
      toast.error(messageOf(error, '删除离线镜像包失败。'));
    }
  };

  return (
    <div className="view">
      <div className="page-head">
        <div>
          <h1 className="page-title">镜像</h1>
          <p className="page-sub">镜像摆渡任务在「摆渡任务」台账中执行；这里管理离线镜像包与 Registry 镜像。</p>
        </div>
        <div className="page-actions">
          <span className="chip chip-outline"><ServerIcon size={12} /> Registry {registries.length || '—'}</span>
        </div>
      </div>
      <div className="subtabs" role="tablist" aria-label="镜像视图">
        <button type="button" className={`subtab ${tab === 'local' ? 'is-active' : ''}`} onClick={() => onTabChange('local')}>本地镜像包 <span className="subtab-count">{bundles.length}</span></button>
        <button type="button" className={`subtab ${tab === 'registry' ? 'is-active' : ''}`} onClick={() => onTabChange('registry')}>Registry 浏览</button>
      </div>

      {tab === 'local' ? (
        <div>
          <div className="stat-line">
            <span className="stat"><b>{bundles.length}</b>本地镜像包</span><span className="divider">·</span>
            <span className="stat"><b className="c-success">{bundles.filter((item) => item.state === 'exported').length}</b>已导出</span><span className="divider">·</span>
            <span className="stat"><b>{formatBytes(bundles.reduce((sum, item) => sum + item.size_bytes, 0))}</b>占用</span>
            {storePath ? <span className="chip chip-outline"><FolderIcon size={11} />{storePath}</span> : null}
          </div>
          {!storeEnabled ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>IMAGE_STORE_PATH 未配置，暂不能导出离线镜像包；原有镜像摆渡任务仍然可用。</span></div> : null}
          <div className="toolbar">
            <span className="toolbar-label">离线镜像包由导出任务生成，保留 OCI layout、tar 与 bundle.json sidecar。</span>
            <span style={{ flex: 1 }} />
            <button type="button" className="btn btn-secondary btn-sm" disabled={bundlesLoading} onClick={() => setReloadTick((value) => value + 1)}><RefreshCwIcon size={13} className={bundlesLoading ? 'spin' : ''} />刷新</button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => openExport()}><DownloadIcon size={13} />导出离线包</button>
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
                        <td><span className={`status ${meta.cls}`}>{meta.label}</span></td>
                        <td className="dim-cell">{formatDateTime(bundle.created_at)}</td>
                        <td>
                          <div className="row-actions" onClick={(event) => event.stopPropagation()}>
                            <button type="button" className="icon-btn sm" title="再次导出" aria-label={`导出 ${bundle.bundle_name}`} onClick={() => openExport(bundle.source_ref)}><DownloadIcon size={13} /></button>
                            <button type="button" className="icon-btn sm is-danger" title="删除本地包" aria-label={`删除 ${bundle.bundle_name}`} onClick={() => void deleteBundle(bundle)}><Trash2Icon size={13} /></button>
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
              <p>从 Registry 浏览选择镜像，或点击「导出离线包」填写镜像引用；导出任务由统一队列执行。</p>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => openExport()}><DownloadIcon size={13} />导出离线包</button>
            </div>
          )}
        </div>
      ) : (
        <div>
          <div className="stat-line">
            <span className="stat"><b>{registries.length}</b>已知 Registry</span><span className="divider">·</span>
            <span className="stat"><b>{registries.reduce((sum, item) => sum + item.count, 0)}</b>已知镜像引用</span>
            <span className="chip chip-outline"><ServerIcon size={11} />Registry v2 / 镜像引用浏览 · 只读</span>
          </div>
          {registryNotice ? <p className="panel-note" style={{ marginBottom: 8 }}>{registryNotice}</p> : null}
          {registryError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{registryError}</span></div> : null}
          <div className="toolbar">
            <span className="toolbar-label">当前 Registry</span>
            <span className="chip chip-blue"><ServerIcon size={11} />{registry || '—'}</span>
            <span style={{ flex: 1 }} />
            <button type="button" className="btn btn-secondary btn-sm" disabled={refreshingRegistry} onClick={() => void refreshRegistryCache()}><RefreshCwIcon size={13} className={refreshingRegistry ? 'spin' : ''} />刷新标签缓存</button>
          </div>
          {registries.length === 0 ? (
            <div className="empty"><span className="empty-icon"><ServerIcon size={17} /></span><strong>还没有可浏览的 Registry 镜像</strong><p>Registry 浏览会从已有的镜像摆渡任务与离线导出记录中提取镜像引用；创建一个镜像同步任务后再回来查看。</p></div>
          ) : (
            <div className="registry-layout">
              <aside className="registry-list" aria-label="Registry 列表">
                <div className="registry-list-head">Known registries</div>
                {registries.map((item) => (
                  <button key={item.id} type="button" className={`registry-item ${registry === item.id ? 'is-active' : ''}`} onClick={() => setRegistry(item.id)}>
                    <span className="dot" /><span className="registry-item-name">{item.label}</span><span className="count">{item.count}</span>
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
                              <button type="button" className="btn btn-secondary btn-xs" onClick={() => setSyncInitial(`${image.registry}/${image.repository}:${image.tag}`)}><PlayIcon size={11} />同步</button>
                              <button type="button" className="btn btn-ghost btn-xs" onClick={() => openExport(`${image.registry}/${image.repository}:${image.tag}`)}><DownloadIcon size={11} />导出</button>
                            </div></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="empty"><span className="empty-icon"><SearchIcon size={17} /></span><strong>这个 Registry 下没有匹配的镜像</strong><p>调整搜索关键词或切换到其他 Registry；也可以刷新标签缓存。</p></div>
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
              <button type="button" className="icon-btn" aria-label="关闭详情" onClick={() => setSelectedBundle(null)}><XIcon size={17} /></button>
            </div>
            <div className="drawer-scroll">
              <div className="drawer-hero">
                <span className="model-mark xl" style={{ background: 'var(--primary-soft)', color: 'var(--primary)' }}><PackageIcon size={25} /></span>
                <div className="drawer-hero-copy">
                  <div className="drawer-overline"><span className="chip chip-blue">{STATE_META[selectedBundle.state]?.label || selectedBundle.state}</span><span>镜像仓 / 离线包</span></div>
                  <h2>{selectedBundle.bundle_name}</h2>
                  <p className="sub">{selectedBundle.source_ref}</p>
                </div>
              </div>
              <div className="path-block">
                <div className="path-head"><span>OCI layout / 导出文件</span><button type="button" onClick={() => { void navigator.clipboard?.writeText(selectedBundle.export_path || selectedBundle.oci_path || ''); toast.success('已复制路径'); }}><CopyIcon size={11} />复制</button></div>
                <code>{selectedBundle.export_path || selectedBundle.oci_path || '—'}</code>
              </div>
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
                  <div className="config-item"><div className="config-label">关联任务</div><div className="config-value">{selectedBundle.task_id ? `#${selectedBundle.task_id} · ${kindLabel('image_bundle_export')}` : '—'}</div></div>
                  <div className="config-item"><div className="config-label">sidecar</div><div className="config-value">{selectedBundle.sidecar_path || '—'}</div></div>
                  <div className="config-item"><div className="config-label">OCI layout</div><div className="config-value">{selectedBundle.oci_path || '—'}</div></div>
                </div>
              </div>
            </div>
            <div className="drawer-footer">
              <button type="button" className="btn btn-secondary" onClick={() => openExport(selectedBundle.source_ref)}><DownloadIcon size={14} />再次导出</button>
              <button type="button" className="btn btn-secondary" disabled={selectedBundle.state === 'exporting'} onClick={() => void deleteBundle(selectedBundle)}><Trash2Icon size={14} />删除本地包</button>
              <button type="button" className="btn btn-primary" onClick={() => setSelectedBundle(null)}>关闭</button>
            </div>
          </aside>
        </div>
      ) : null}

      {exportOpen ? (
        <ExportDialog
          key={exportTick}
          initialSource={exportInitial}
          onClose={() => setExportOpen(false)}
          onCreated={() => {
            setExportOpen(false);
            if (tab === 'local') setReloadTick((value) => value + 1);
            else {
              setReloadTick((value) => value + 1);
              toast.info('可在「本地镜像包」查看导出结果');
            }
          }}
        />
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
