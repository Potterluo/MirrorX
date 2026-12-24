/** Model artifact domain: local catalog, integrity, online discovery and download. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import {
  AlertTriangleIcon,
  BoxIcon,
  ChevronDownIcon,
  ClockIcon,
  CopyIcon,
  DownloadIcon,
  FileTextIcon,
  FolderIcon,
  InfoIcon,
  LayersIcon,
  LoaderCircleIcon,
  RefreshCwIcon,
  SearchIcon,
  ShieldCheckIcon,
  SparklesIcon,
  XIcon,
} from 'lucide-react';

import { apiClient } from '@/api/client';
import type {
  DiscoveryLeaderboardResponse,
  DiscoveryModel,
  DiscoverySearchResponse,
  ModelBindPayload,
  ModelDetail,
  ModelDownloadPayload,
  ModelIntegrityStatus,
  ModelItem,
  ModelLastCheck,
  ModelListResponse,
  Provider,
  SyncTask,
} from '@/types';
import {
  MODEL_STATUS_META,
  familyIcon,
  formatBytes,
  formatCount,
  formatDateTime,
  formatRelative,
  guessFamily,
  modelStatusMeta,
  providerIcon,
  providerLabel,
  shortHash,
} from '@/lib/artifacts';

type ModelsTab = 'library' | 'discover';

interface ModelsPageProps {
  search: string;
  tab: ModelsTab;
  onTabChange: (tab: ModelsTab) => void;
  openDownloadTick: number;
}

interface DownloadInitial {
  provider?: Provider;
  repo_id?: string;
  revision?: string;
  dir_name?: string;
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

const PROVIDER_ORDER: Provider[] = ['huggingface', 'modelscope'];
const DEFAULT_REVISION = (provider: Provider) => (provider === 'huggingface' ? 'main' : 'master');

function ModelMark({ name, family, size = 'md' }: { name: string; family?: string | null; size?: 'sm' | 'md' | 'lg' | 'xl' }) {
  const icon = familyIcon(family || guessFamily(name));
  return (
    <span className={`model-mark ${size}`}>
      {icon ? <img src={icon} alt="" /> : (name || '?').charAt(0).toUpperCase()}
    </span>
  );
}

function ProviderMark({ provider }: { provider: string }) {
  return (
    <span className="provider-mark-light">
      <img src={providerIcon(provider)} alt="" />
    </span>
  );
}

function DownloadDialog({
  initial,
  onClose,
  onCreated,
}: {
  initial: DownloadInitial;
  onClose: () => void;
  onCreated: (task: SyncTask, dirName: string) => void;
}) {
  const initialProvider = initial.provider || 'huggingface';
  const [provider, setProvider] = useState<Provider>(initialProvider);
  const [repo, setRepo] = useState(initial.repo_id || '');
  const [revision, setRevision] = useState(initial.revision || DEFAULT_REVISION(initialProvider));
  const [dirName, setDirName] = useState(initial.dir_name || '');
  const [allow, setAllow] = useState('');
  const [ignore, setIgnore] = useState('');
  const [token, setToken] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const autoDir = useRef(true);

  const switchProvider = (next: Provider) => {
    const oldDefault = DEFAULT_REVISION(provider);
    setProvider(next);
    if (!revision || revision === oldDefault) setRevision(DEFAULT_REVISION(next));
  };

  const submit = async () => {
    const repoId = repo.trim();
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*\/[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(repoId)) {
      setError('仓库 ID 格式应为 owner/repository，例如 Qwen/Qwen3-8B。');
      return;
    }
    const dir = dirName.trim() || repoId.split('/').pop() || '';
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
    setError('');
    try {
      const task = await apiClient.downloadModel(payload);
      onCreated(task, dir);
    } catch (err) {
      setError(messageOf(err, '创建模型下载任务失败。'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-modal="true" aria-labelledby="model-download-title">
        <div className="modal-head">
          <div>
            <h2 id="model-download-title">下载模型到模型库</h2>
            <p>下载进入统一任务队列；完成后自动登记模型库并写入隐藏上游清单。</p>
          </div>
          <button type="button" className="icon-btn" aria-label="关闭下载对话框" onClick={onClose}><XIcon size={17} /></button>
        </div>
        <div className="modal-body">
          <div className="field">
            <label>模型来源</label>
            <div className="segmented provider-picker" style={{ display: 'flex', width: '100%' }}>
              {PROVIDER_ORDER.map((item) => (
                <button key={item} type="button" className={provider === item ? 'is-active' : ''} onClick={() => switchProvider(item)}>
                  <img src={providerIcon(item)} alt="" />{providerLabel(item)}
                </button>
              ))}
            </div>
          </div>
          <div className="form-grid" style={{ marginTop: 11 }}>
            <div className="field" style={{ gridColumn: '1 / -1' }}>
              <label htmlFor="dl-repo">上游仓库 ID</label>
              <input id="dl-repo" type="text" value={repo} placeholder="owner/repository" autoComplete="off" spellCheck={false} autoFocus
                onChange={(event) => {
                  const nextRepo = event.target.value;
                  setRepo(nextRepo);
                  const nextBase = nextRepo.split('/').pop() || '';
                  if (autoDir.current || !dirName || dirName === repo.split('/').pop()) setDirName(nextBase);
                }} />
            </div>
            <div className="field">
              <label htmlFor="dl-revision">版本 / 分支</label>
              <input id="dl-revision" type="text" value={revision} placeholder={DEFAULT_REVISION(provider)} autoComplete="off" spellCheck={false} onChange={(event) => setRevision(event.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="dl-dir">写入目录名</label>
              <input id="dl-dir" type="text" value={dirName} placeholder="默认取仓库名" autoComplete="off" spellCheck={false}
                onChange={(event) => { autoDir.current = false; setDirName(event.target.value); }} />
            </div>
            <div className="field">
              <label htmlFor="dl-allow">包含文件规则（可选）</label>
              <input id="dl-allow" type="text" value={allow} placeholder="例如 *.safetensors, *.json" autoComplete="off" spellCheck={false} onChange={(event) => setAllow(event.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="dl-ignore">排除文件规则（可选）</label>
              <input id="dl-ignore" type="text" value={ignore} placeholder="例如 *.h5, *.msgpack" autoComplete="off" spellCheck={false} onChange={(event) => setIgnore(event.target.value)} />
            </div>
            <div className="field" style={{ gridColumn: '1 / -1' }}>
              <label htmlFor="dl-token">访问令牌（可选）</label>
              <input id="dl-token" type="password" value={token} placeholder="仅用于受限 / 需授权仓库，不保存" autoComplete="new-password" spellCheck={false} onChange={(event) => setToken(event.target.value)} />
            </div>
          </div>
          {error ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{error}</span></div> : null}
          <p className="form-note">目标根目录固定为模型库根目录，仅允许写入直接一级的新目录；不会覆盖已有非受管目录。Token 只用于本次任务，不写入任务参数、数据库、日志或清单。</p>
        </div>
        <div className="modal-foot">
          <button type="button" className="btn btn-secondary" onClick={onClose}>取消</button>
          <button type="button" className="btn btn-primary" disabled={submitting} onClick={() => void submit()}>
            {submitting ? <LoaderCircleIcon size={14} className="spin" /> : <DownloadIcon size={14} />}开始下载
          </button>
        </div>
      </div>
    </div>
  );
}

function lastCheckIssues(check: ModelLastCheck | null | undefined) {
  if (!check || !Array.isArray(check.issues)) return [];
  return check.issues.slice(0, 8);
}

function issueLabel(type: string): string {
  if (type === 'missing') return '缺失';
  if (type === 'extra') return '多出';
  if (type === 'modified') return '哈希不一致';
  if (type === 'size_mismatch') return '大小不一致';
  return '无法读取';
}

export function ModelsPage({ search, tab, onTabChange, openDownloadTick }: ModelsPageProps) {
  const [models, setModels] = useState<ModelItem[]>([]);
  const [listMeta, setListMeta] = useState<ModelListResponse | null>(null);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState('');
  const [family, setFamily] = useState('');
  const [status, setStatus] = useState('');
  const [sort, setSort] = useState('modified');
  const [page, setPage] = useState(1);
  const [reloadTick, setReloadTick] = useState(0);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ModelDetail | null>(null);
  const [integrity, setIntegrity] = useState<ModelIntegrityStatus | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');
  const [bindOpen, setBindOpen] = useState(false);
  const [binding, setBinding] = useState(false);
  const [bindError, setBindError] = useState('');
  const [bindForm, setBindForm] = useState<ModelBindPayload>({ provider: 'huggingface', repo_id: '', revision: 'main', token: '' });
  const [verifyingLocal, setVerifyingLocal] = useState(false);

  const [download, setDownload] = useState<{ initial: DownloadInitial; key: number } | null>(null);
  const downloadKey = useRef(0);
  const lastOpenDownloadTick = useRef(openDownloadTick);

  const [hotHf, setHotHf] = useState<DiscoveryLeaderboardResponse | null>(null);
  const [hotMs, setHotMs] = useState<DiscoveryLeaderboardResponse | null>(null);
  const [hotLoading, setHotLoading] = useState(false);
  const [hotError, setHotError] = useState('');
  const [hotTick, setHotTick] = useState(0);
  const [discoverProvider, setDiscoverProvider] = useState<'all' | Provider>('all');
  const [discoverSort, setDiscoverSort] = useState<'downloads' | 'likes' | 'updated'>('downloads');
  const [searchResult, setSearchResult] = useState<DiscoverySearchResponse | null>(null);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState('');

  const selectedRef = useRef<string | null>(null);
  const modelsRef = useRef<ModelItem[]>([]);
  const pollRef = useRef<number | null>(null);
  const refreshSelectedRef = useRef<(id: string, spinner?: boolean) => Promise<void>>(async () => {});
  const stopPolling = useCallback(() => {
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  const refreshSelected = useCallback(async (id: string, spinner = false) => {
    if (spinner) setDetailLoading(true);
    try {
      const [nextDetail, nextIntegrity] = await Promise.all([
        apiClient.getModel(id),
        apiClient.getModelIntegrity(id),
      ]);
      if (selectedRef.current !== id) return;
      setDetail(nextDetail);
      setIntegrity(nextIntegrity);
      setDetailError('');
    } catch (error) {
      if (selectedRef.current === id) setDetailError(messageOf(error, '无法读取模型详情。'));
    } finally {
      if (spinner) setDetailLoading(false);
    }
  }, []);
  refreshSelectedRef.current = refreshSelected;

  const startPolling = useCallback((id: string) => {
    stopPolling();
    let ticks = 0;
    pollRef.current = window.setInterval(() => {
      if (selectedRef.current !== id) {
        stopPolling();
        return;
      }
      ticks += 1;
      void (async () => {
        try {
          const next = await apiClient.getModelIntegrity(id);
          if (selectedRef.current !== id) return;
          setIntegrity(next);
          if (!next.active_task) {
            stopPolling();
            setVerifyingLocal(false);
            await refreshSelectedRef.current(id);
            setReloadTick((value) => value + 1);
            const item = modelsRef.current.find((model) => model.id === id);
            toast.success(item ? `模型「${item.name}」完整性校验任务完成` : '完整性校验任务完成');
          } else if (ticks > 600) {
            stopPolling();
            setVerifyingLocal(false);
          }
        } catch {
          if (ticks > 20) {
            stopPolling();
            setVerifyingLocal(false);
          }
        }
      })();
    }, 1600);
  }, [stopPolling]);

  // Keep the polling callback stable while still allowing the completion toast
  // to use the latest model name.
  modelsRef.current = models;

  useEffect(() => stopPolling, [stopPolling]);
  useEffect(() => {
    setPage(1);
  }, [search, family, status, sort]);
  useEffect(() => {
    let active = true;
    setListLoading(true);
    setListError('');
    apiClient.listModels({ q: search, family, status, sort, order: 'desc', page, page_size: 20 })
      .then((data) => {
        if (!active) return;
        setModels(data.items);
        setListMeta(data);
      })
      .catch((error) => { if (active) setListError(messageOf(error, '加载模型库失败。')); })
      .finally(() => { if (active) setListLoading(false); });
    return () => { active = false; };
  }, [search, family, status, sort, page, reloadTick]);

  useEffect(() => {
    selectedRef.current = selectedId;
    stopPolling();
    setVerifyingLocal(false);
    setBindOpen(false);
    setBindError('');
    setDetailError('');
    if (!selectedId) {
      setDetail(null);
      setIntegrity(null);
      return;
    }
    let active = true;
    setDetailLoading(true);
    void (async () => {
      try {
        const [nextDetail, nextIntegrity] = await Promise.all([apiClient.getModel(selectedId), apiClient.getModelIntegrity(selectedId)]);
        if (!active) return;
        setDetail(nextDetail);
        setIntegrity(nextIntegrity);
        if (nextIntegrity.active_task) startPolling(selectedId);
      } catch (error) {
        if (active) setDetailError(messageOf(error, '无法读取模型详情。'));
      } finally {
        if (active) setDetailLoading(false);
      }
    })();
    return () => { active = false; };
  }, [selectedId, startPolling, stopPolling]);

  useEffect(() => {
    if (tab !== 'discover') return;
    let active = true;
    setHotLoading(true);
    setHotError('');
    Promise.allSettled([
      apiClient.discoveryLeaderboard('huggingface', 10, hotTick > 0),
      apiClient.discoveryLeaderboard('modelscope', 10, hotTick > 0),
    ]).then(([hfResult, msResult]) => {
      if (!active) return;
      const errors: string[] = [];
      if (hfResult.status === 'fulfilled') setHotHf(hfResult.value);
      else errors.push(`Hugging Face 热榜暂时不可用：${messageOf(hfResult.reason, '请求失败')}`);
      if (msResult.status === 'fulfilled') setHotMs(msResult.value);
      else errors.push(`ModelScope 热榜暂时不可用：${messageOf(msResult.reason, '请求失败')}`);
      setHotError(errors.join('；'));
    }).finally(() => { if (active) setHotLoading(false); });
    return () => { active = false; };
  }, [tab, hotTick]);

  useEffect(() => {
    if (tab !== 'discover') return;
    const query = search.trim();
    if (!query) {
      setSearchResult(null);
      setSearchError('');
      setSearchLoading(false);
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      setSearchLoading(true);
      setSearchError('');
      apiClient.discoverySearch({ q: query, provider: discoverProvider, sort: discoverSort, limit: 12 })
        .then((result) => { if (active) setSearchResult(result); })
        .catch((error) => {
          if (!active) return;
          setSearchResult(null);
          setSearchError(messageOf(error, '在线搜索暂时不可用。'));
        })
        .finally(() => { if (active) setSearchLoading(false); });
    }, 280);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [tab, search, discoverProvider, discoverSort]);

  const openDownload = useCallback((initial: DownloadInitial = {}) => {
    downloadKey.current += 1;
    setDownload({ initial, key: downloadKey.current });
  }, []);

  useEffect(() => {
    if (openDownloadTick > lastOpenDownloadTick.current) {
      lastOpenDownloadTick.current = openDownloadTick;
      openDownload();
    }
  }, [openDownloadTick, openDownload]);

  const closeDrawer = () => {
    stopPolling();
    selectedRef.current = null;
    setSelectedId(null);
    setDetail(null);
    setIntegrity(null);
  };

  // ModelsPage owns its dialogs/drawer (they are not App-level dialogs), so it
  // must handle Escape itself. App's global shortcut handler intentionally
  // ignores key events inside [role="dialog"].
  useEffect(() => {
    if (!download && !selectedId) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      if (download) {
        setDownload(null);
        return;
      }
      if (bindOpen) {
        setBindOpen(false);
        setBindError('');
        return;
      }
      closeDrawer();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [download, selectedId, bindOpen, stopPolling]);

  const openBind = (editing: boolean) => {
    if (editing && detail?.manifest) {
      setBindForm({
        provider: detail.manifest.provider,
        repo_id: detail.manifest.repo_id,
        revision: detail.manifest.revision,
        token: '',
        allow_patterns: detail.manifest.allow_patterns || [],
        ignore_patterns: detail.manifest.ignore_patterns || [],
      });
    } else {
      setBindForm({ provider: 'huggingface', repo_id: '', revision: 'main', token: '' });
    }
    setBindError('');
    setBindOpen(true);
  };

  const submitBind = async () => {
    if (!selectedId) return;
    const repoId = (bindForm.repo_id || '').trim();
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*\/[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(repoId)) {
      setBindError('仓库 ID 格式应为 owner/repository，例如 Qwen/Qwen3-8B。');
      return;
    }
    setBinding(true);
    setBindError('');
    try {
      const payload: ModelBindPayload = {
        provider: bindForm.provider,
        repo_id: repoId,
        revision: (bindForm.revision || '').trim() || null,
        token: (bindForm.token || '').trim() || null,
        allow_patterns: bindForm.allow_patterns || [],
        ignore_patterns: bindForm.ignore_patterns || [],
      };
      const next = await apiClient.bindModelIntegrity(selectedId, payload);
      setIntegrity(next);
      setBindOpen(false);
      toast.success('上游隐藏清单已写入，开始校验…');
      try {
        const task = await apiClient.verifyModelIntegrity(selectedId);
        setVerifyingLocal(true);
        setReloadTick((value) => value + 1);
        toast.success(`已创建完整性校验任务 #${task.id}`);
        startPolling(selectedId);
        await refreshSelected(selectedId);
      } catch (verifyError) {
        toast.error(`上游清单已绑定，但创建校验任务失败：${messageOf(verifyError, '请稍后重试。')}`);
        await refreshSelected(selectedId);
      }
    } catch (error) {
      setBindError(messageOf(error, '绑定上游失败，请稍后重试。'));
    } finally {
      setBinding(false);
    }
  };

  const verify = async () => {
    if (!selectedId) return;
    try {
      const task = await apiClient.verifyModelIntegrity(selectedId);
      setVerifyingLocal(true);
      toast.success(`已创建完整性校验任务 #${task.id}`);
      setReloadTick((value) => value + 1);
      startPolling(selectedId);
    } catch (error) {
      toast.error(messageOf(error, '创建完整性校验任务失败。'));
    }
  };

  const refreshLibrary = async () => {
    setListLoading(true);
    setListError('');
    try {
      await apiClient.refreshModels();
      setReloadTick((value) => value + 1);
      toast.success('模型库索引已刷新');
    } catch (error) {
      setListError(messageOf(error, '刷新模型库失败。'));
    } finally {
      setListLoading(false);
    }
  };

  const stats = listMeta?.stats;
  const root = listMeta?.root;
  const activeVerifying = verifyingLocal || !!integrity?.active_task;
  const currentStatus: string = activeVerifying ? 'verifying' : integrity?.bound ? (integrity.last_check?.status || 'pending') : 'unbound';
  const currentStatusMeta = MODEL_STATUS_META[currentStatus as keyof typeof MODEL_STATUS_META] || MODEL_STATUS_META.unbound;
  const lastCheck = integrity?.last_check;
  const issues = lastCheckIssues(lastCheck);

  return (
    <div className="view">
      <div className="page-head">
        <div>
          <h1 className="page-title">模型</h1>
          <p className="page-sub">模型目录、完整性校验与 Hugging Face / ModelScope 在线发现。</p>
        </div>
        <div className="page-actions">
          {root?.path ? <span className="chip chip-outline"><FolderIcon size={12} /> {root.path}</span> : null}
          <span className={`status ${root?.available ? 'is-success' : 'is-muted'}`}>{root?.available ? '目录在线' : root?.path ? '目录离线' : '模型库未配置'}</span>
        </div>
      </div>
      <div className="subtabs" role="tablist" aria-label="模型视图">
        <button type="button" className={`subtab ${tab === 'library' ? 'is-active' : ''}`} onClick={() => onTabChange('library')}>
          模型库 <span className="subtab-count">{stats?.models ?? 0}</span>
        </button>
        <button type="button" className={`subtab ${tab === 'discover' ? 'is-active' : ''}`} onClick={() => onTabChange('discover')}>
          在线发现 <span className="subtab-count">热榜 + 搜索</span>
        </button>
      </div>

      {tab === 'discover' ? (
        <div>
          {search.trim() ? (
            <div>
              <div className="discovery-head">
                <div className="discovery-title"><SearchIcon size={15} /> 双平台模型搜索</div>
                <div className="discovery-meta"><span className="dot" /><span>在线检索 · 仅用于发现与预填下载</span></div>
              </div>
              <div className="discover-search-bar">
                <span className="result-count">
                  {searchLoading ? '正在搜索…' : searchResult ? <>找到 <b>{searchResult.items.length}</b> 个结果 <span className="muted">· 来自 {new Set(searchResult.items.map((item) => item.provider)).size} 个平台</span></> : '在线搜索'}
                </span>
                <span style={{ flex: 1 }} />
                <div className="segmented" role="group" aria-label="搜索平台">
                  {([['all', '全部平台'], ['huggingface', 'Hugging Face'], ['modelscope', 'ModelScope']] as const).map(([value, label]) => (
                    <button key={value} type="button" className={discoverProvider === value ? 'is-active' : ''} onClick={() => setDiscoverProvider(value)}>{label}</button>
                  ))}
                </div>
                <select className="ctrl" aria-label="结果排序" value={discoverSort} onChange={(event) => setDiscoverSort(event.target.value as 'downloads' | 'likes' | 'updated')}>
                  <option value="downloads">下载量优先</option>
                  <option value="likes">点赞优先</option>
                  <option value="updated">最近更新</option>
                </select>
              </div>
              {searchError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{searchError}</span></div> : null}
              {searchResult?.notice ? <p className="panel-note">{searchResult.notice}</p> : null}
              {searchResult?.errors?.length ? <p className="panel-note">{searchResult.errors.map((item) => `${item.provider}: ${item.message}`).join('；')}</p> : null}
              {searchLoading && !searchResult ? <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在搜索双平台模型…</strong><p>将并行查询 Hugging Face 与 ModelScope，部分平台失败也会返回另一平台结果。</p></div> : null}
              {!searchLoading && searchResult && searchResult.items.length === 0 ? (
                <div className="empty"><span className="empty-icon"><SearchIcon size={17} /></span><strong>没有找到匹配的模型</strong><p>试试仓库 ID、模型名或更短的关键词。</p></div>
              ) : null}
              {searchResult && searchResult.items.length > 0 ? (
                <div className="results">
                  {searchResult.items.map((item) => (
                    <DiscoveryCard key={`${item.provider}:${item.id}`} item={item} onDownload={() => openDownload({ provider: item.provider, repo_id: item.id, dir_name: item.name })} />
                  ))}
                </div>
              ) : null}
            </div>
          ) : (
            <div>
              <div className="discovery-head">
                <div className="discovery-title"><SparklesIcon size={15} /> 双平台热榜</div>
                <div className="discovery-meta">
                  <span className="dot" /><span>Hugging Face 近 7 天 Trending · ModelScope 官方趋势</span>
                  <button type="button" className="btn btn-secondary btn-sm" disabled={hotLoading} onClick={() => setHotTick((value) => value + 1)}>
                    <RefreshCwIcon size={13} className={hotLoading ? 'spin' : ''} />刷新热榜
                  </button>
                </div>
              </div>
              {hotError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{hotError}</span></div> : null}
              {hotLoading && !hotHf && !hotMs ? <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在读取双平台热榜…</strong><p>公网接口可能受网络与限流影响，仅影响在线发现，不影响本地模型库。</p></div> : null}
              <div className="hot-grid">
                {hotHf ? <HotCard title="Hugging Face Trending" sub="近 7 天 · 前 10" provider="huggingface" items={hotHf.items} notice={hotHf.notice} onDownload={(item) => openDownload({ provider: 'huggingface', repo_id: item.id, revision: 'main', dir_name: item.name })} /> : null}
                {hotMs ? <HotCard title="ModelScope 官方趋势" sub="模型趋势 · 前 10" provider="modelscope" items={hotMs.items} notice={hotMs.notice} onDownload={(item) => openDownload({ provider: 'modelscope', repo_id: item.id, revision: 'master', dir_name: item.name })} /> : null}
              </div>
            </div>
          )}
        </div>
      ) : (
        <div>
          <div className="stat-line">
            <span className="stat"><b>{stats?.models ?? 0}</b>本地模型</span><span className="divider">·</span>
            <span className="stat"><b>{formatBytes(stats?.size_bytes ?? 0)}</b>占用</span><span className="divider">·</span>
            <span className="stat"><b>{stats?.bound ?? 0}/{stats?.models ?? 0}</b>已绑定上游</span><span className="divider">·</span>
            <span className="stat"><b className="c-success">{stats?.status_counts?.consistent ?? 0}</b>一致</span><span className="divider">·</span>
            <span className="stat"><b className="c-warning">{(stats?.status_counts?.mismatch ?? 0) + (stats?.status_counts?.upstream_changed ?? 0)}</b>需关注</span>
          </div>
          <div className="toolbar">
            <span className="toolbar-label">家族</span>
            <select className="ctrl" aria-label="按家族筛选" value={family} onChange={(event) => setFamily(event.target.value)}>
              <option value="">全部家族</option>
              {(listMeta?.facets.families || []).map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
            <span className="toolbar-label">上游状态</span>
            <select className="ctrl" aria-label="按上游状态筛选" value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="">全部上游状态</option>
              <option value="consistent">一致</option>
              <option value="upstream_changed">上游已更新</option>
              <option value="mismatch">存在差异</option>
              <option value="pending">待校验</option>
              <option value="verifying">校验中</option>
              <option value="unbound">未绑定上游</option>
            </select>
            <span className="toolbar-label">排序</span>
            <select className="ctrl" aria-label="模型排序" value={sort} onChange={(event) => setSort(event.target.value)}>
              <option value="modified">最近更新</option>
              <option value="size">体积最大</option>
              <option value="files">文件最多</option>
              <option value="name">名称</option>
            </select>
            <span style={{ flex: 1 }} />
            <button type="button" className="btn btn-secondary btn-sm" disabled={listLoading} onClick={() => void refreshLibrary()}>
              <RefreshCwIcon size={13} className={listLoading ? 'spin' : ''} />刷新索引
            </button>
          </div>
          {listError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{listError}</span></div> : null}
          {listLoading && models.length === 0 ? (
            <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在读取模型库索引…</strong><p>首次打开会扫描模型库根目录，隐藏文件与 SDK 缓存不会计入统计。</p></div>
          ) : models.length ? (
            <>
              <div className="table-wrap">
                <table className="ledger models-ledger" style={{ minWidth: 1040 }}>
                  <thead><tr><th>模型</th><th>类型 / 标签</th><th>体积</th><th>文件</th><th>上游状态</th><th>最近更新</th><th style={{ width: 34 }} /></tr></thead>
                  <tbody>
                    {models.map((model) => {
                      const meta = modelStatusMeta(model.status);
                      return (
                        <tr key={model.id} data-open="model" style={{ cursor: 'pointer' }} onClick={() => setSelectedId(model.id)}>
                          <td>
                            <div className="col-model">
                              <ModelMark name={model.name} family={model.family} />
                              <div className="model-copy">
                                <div className="model-name">{model.name}</div>
                                <div className="model-repo">{model.family} · {model.manifest?.repo_id || model.path}</div>
                              </div>
                            </div>
                          </td>
                          <td>
                            <div className="tags-cell">
                              <span className="chip chip-blue">{model.kind_label}</span>
                              {model.formats.slice(0, 3).map((format) => <span key={format} className="chip chip-outline">{format}</span>)}
                            </div>
                          </td>
                          <td className="mono-nowrap">{formatBytes(model.size_bytes)}</td>
                          <td className="mono-nowrap">{model.file_count}<span className="faint"> 个</span></td>
                          <td><span className={`status ${meta.cls} ${model.status === 'verifying' ? 'is-running' : ''}`}>{meta.label}</span></td>
                          <td className="dim-cell">{formatRelative(model.modified_at)}</td>
                          <td><ChevronDownIcon size={13} className="muted" /></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <div className="toolbar" style={{ paddingTop: 10 }}>
                <span className="toolbar-label">共 {listMeta?.total ?? models.length} 个模型</span>
                <span style={{ flex: 1 }} />
                <button type="button" className="btn btn-secondary btn-sm" disabled={page <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))}>上一页</button>
                <span className="mono-nowrap">{page} / {listMeta?.pages ?? 1}</span>
                <button type="button" className="btn btn-secondary btn-sm" disabled={page >= (listMeta?.pages ?? 1)} onClick={() => setPage((value) => value + 1)}>下一页</button>
              </div>
            </>
          ) : listError ? null : (
            <div className="empty">
              <span className="empty-icon"><BoxIcon size={17} /></span>
              <strong>{root?.available ? '模型库里还没有模型' : '模型库未配置或挂载不可用'}</strong>
              <p>{root?.available ? '可以下载模型，或把已有模型放入模型库根目录后刷新索引。' : '请通过 MODEL_ROOT 配置模型库根目录并确保挂载可读；未配置时不影响镜像摆渡任务。'}</p>
            </div>
          )}
        </div>
      )}

      {selectedId ? (
        <div className="drawer-backdrop" onClick={(event) => { if (event.target === event.currentTarget) closeDrawer(); }}>
          <aside className="drawer" role="dialog" aria-modal="true" aria-label="模型详情">
            <div className="drawer-top">
              <div className="drawer-overline">MODEL DETAIL<i /><span className="muted">资产详情</span></div>
              <button type="button" className="icon-btn" aria-label="关闭详情" onClick={closeDrawer}><XIcon size={17} /></button>
            </div>
            <div className="drawer-scroll">
              {detailError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{detailError}</span></div> : null}
              {detailLoading && !detail ? (
                <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在读取模型详情…</strong></div>
              ) : detail ? (
                <>
                  <div className="drawer-hero">
                    <ModelMark name={detail.name} family={detail.family} size="xl" />
                    <div className="drawer-hero-copy">
                      <div className="drawer-overline">
                        <span className="readonly-overline"><ShieldCheckIcon size={11} />只读模型资产</span><span>·</span><span>{detail.kind_label}</span>
                      </div>
                      <h2>{detail.name}</h2>
                      <p className="sub">{detail.family} · {detail.manifest?.repo_id || detail.path}</p>
                    </div>
                  </div>
                  <div className="drawer-tags">
                    {detail.formats.map((format) => <span key={format} className="chip chip-blue">{format}</span>)}
                    <span className="chip chip-outline">{detail.file_count} 个文件</span>
                  </div>
                  <div className="notice">
                    <ShieldCheckIcon size={15} />
                    <div><strong>只读模型文件</strong><span>MirrorX 不会修改、移动或删除模型文件；仅可能写入隐藏校验清单 <code>.mirrorx-integrity.json</code>。</span></div>
                  </div>
                  <div className="path-block">
                    <div className="path-head"><span>模型完整路径</span><button type="button" onClick={() => { void navigator.clipboard?.writeText(detail.path); toast.success('已复制完整路径'); }}><CopyIcon size={11} />复制</button></div>
                    <code>{detail.path}</code>
                  </div>

                  <section className="integrity-panel" aria-label="上游一致性与完整性">
                    <div className="integrity-head">
                      <div className="integrity-title">
                        <span className="integrity-icon"><ShieldCheckIcon size={15} /></span>
                        <div><h3>上游一致性与完整性</h3><p>按上游文件清单逐文件核对大小与哈希，结果保存在模型目录的隐藏清单中。</p></div>
                      </div>
                      <span className={`integrity-badge ${currentStatusMeta.cls}`}>{currentStatusMeta.label}</span>
                    </div>

                    {bindOpen ? (
                      <form className="bind-form" onSubmit={(event) => { event.preventDefault(); void submitBind(); }} noValidate>
                        <p className="bind-help">{integrity?.bound ? '修改上游绑定后会在模型目录中重写隐藏校验清单，不会修改模型文件。' : '此目录尚未绑定上游。绑定后会在目录内写入隐藏清单，记录上游仓库、版本、commit 与每个文件的哈希；不会修改模型文件。'} <code>.mirrorx-integrity.json</code></p>
                        <div className="form-grid">
                          <div className="field" style={{ gridColumn: '1 / -1' }}>
                            <label>模型来源</label>
                            <div className="segmented provider-picker" style={{ display: 'flex', width: '100%' }}>
                              {PROVIDER_ORDER.map((item) => (
                                <button key={item} type="button" className={bindForm.provider === item ? 'is-active' : ''} onClick={() => {
                                  const previousDefault = DEFAULT_REVISION(bindForm.provider);
                                  setBindForm((form) => ({
                                    ...form,
                                    provider: item,
                                    revision: !form.revision || form.revision === previousDefault ? DEFAULT_REVISION(item) : form.revision,
                                  }));
                                }}>
                                  <img src={providerIcon(item)} alt="" />{providerLabel(item)}
                                </button>
                              ))}
                            </div>
                          </div>
                          <div className="field">
                            <label htmlFor="bind-repo">上游仓库 ID</label>
                            <input id="bind-repo" type="text" value={bindForm.repo_id} placeholder="owner/repository" autoComplete="off" spellCheck={false} onChange={(event) => setBindForm((form) => ({ ...form, repo_id: event.target.value }))} />
                          </div>
                          <div className="field">
                            <label htmlFor="bind-revision">版本 / 分支</label>
                            <input id="bind-revision" type="text" value={bindForm.revision || ''} placeholder={DEFAULT_REVISION(bindForm.provider)} autoComplete="off" spellCheck={false} onChange={(event) => setBindForm((form) => ({ ...form, revision: event.target.value }))} />
                          </div>
                          <div className="field" style={{ gridColumn: '1 / -1' }}>
                            <label htmlFor="bind-token">访问令牌（可选）</label>
                            <input id="bind-token" type="password" value={bindForm.token || ''} placeholder="仅用于受限 / 需授权仓库，不保存" autoComplete="new-password" spellCheck={false} onChange={(event) => setBindForm((form) => ({ ...form, token: event.target.value }))} />
                          </div>
                        </div>
                        {bindError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{bindError}</span></div> : null}
                        <div className="actions-row">
                          <button type="submit" className="btn btn-primary" disabled={binding}>
                            {binding ? <LoaderCircleIcon size={13} className="spin" /> : <ShieldCheckIcon size={13} />}
                            {binding ? '正在写入并校验…' : integrity?.bound ? '保存绑定并校验' : '绑定上游并校验'}
                          </button>
                          <button type="button" className="btn btn-secondary" disabled={binding} onClick={() => { setBindOpen(false); setBindError(''); }}>取消</button>
                        </div>
                      </form>
                    ) : integrity?.bound && integrity.manifest ? (
                      <>
                        <div className="provider-row">
                          <ProviderMark provider={integrity.manifest.provider} />
                          <div className="provider-copy">
                            <div className="provider-repo" title={integrity.manifest.repo_id}>{integrity.manifest.repo_id}</div>
                            <div className="provider-meta">{providerLabel(integrity.manifest.provider)} · {integrity.manifest.revision} @ {shortHash(integrity.manifest.commit)}</div>
                          </div>
                          <button type="button" className="rebind-link" onClick={() => openBind(true)}>重新绑定</button>
                        </div>
                        <div className="facts-row">
                          <span>清单 {integrity.manifest.file_count ?? '—'} 个文件 · {formatBytes(integrity.manifest.total_bytes)}</span>
                          <span>写入于 {formatDateTime(integrity.manifest.generated_at)}</span>
                        </div>
                        <p className="panel-note">隐藏清单 <code>.mirrorx-integrity.json</code> 只记录上游来源、版本、commit 与文件哈希，不包含 Token；不会修改模型文件。</p>
                        {activeVerifying ? (
                          <div className="check-summary">
                            <div className="check-head"><strong>正在校验本地文件与上游…</strong><span>后台任务</span></div>
                            <div className="progress"><i style={{ width: integrity?.active_task?.progress_total ? `${Math.min(100, Math.round((integrity.active_task.progress_current || 0) * 100 / integrity.active_task.progress_total))}%` : '35%' }} /></div>
                            <p className="ok-line" style={{ color: 'var(--primary)' }}><LoaderCircleIcon size={13} className="spin" />逐文件读取并计算哈希中，可在摆渡任务中查看日志</p>
                          </div>
                        ) : lastCheck ? (
                          <div className="check-summary">
                            <div className="check-head"><strong>上次校验结果</strong><span>{formatDateTime(lastCheck.checked_at)}</span></div>
                            <div className="count-row">
                              <span className="count-chip is-good"><ShieldCheckIcon size={11} /> 已通过 <strong>{lastCheck.counts?.verified ?? 0}/{lastCheck.counts?.expected_files ?? 0}</strong></span>
                              {(lastCheck.counts?.missing ?? 0) > 0 ? <span className="count-chip is-bad">缺失 <strong>{lastCheck.counts.missing}</strong></span> : null}
                              {(lastCheck.counts?.extra ?? 0) > 0 ? <span className="count-chip is-bad">多出 <strong>{lastCheck.counts.extra}</strong></span> : null}
                              {(lastCheck.counts?.modified ?? 0) > 0 ? <span className="count-chip is-bad">哈希不一致 <strong>{lastCheck.counts.modified}</strong></span> : null}
                              {(lastCheck.counts?.size_mismatch ?? 0) > 0 ? <span className="count-chip is-bad">大小不一致 <strong>{lastCheck.counts.size_mismatch}</strong></span> : null}
                              {(lastCheck.counts?.unreadable ?? 0) > 0 ? <span className="count-chip is-bad">无法读取 <strong>{lastCheck.counts.unreadable}</strong></span> : null}
                            </div>
                            {lastCheck.status === 'consistent' ? <p className="ok-line"><ShieldCheckIcon size={13} />本地文件与上游逐文件哈希一致，未发现缺失、多出或修改。</p> : null}
                            {lastCheck.commit_changed ? <div className="drift-line"><AlertTriangleIcon size={13} /><span>上游 commit 已变化：<code>{shortHash(lastCheck.manifest_commit || integrity.manifest.commit)}</code> → <code>{shortHash(lastCheck.upstream_commit)}</code>。本地文件已按最新上游清单比对。</span></div> : null}
                            {issues.length > 0 ? (
                              <div className="issue-list">
                                <div className="issue-list-head"><span>差异明细 · {lastCheck.issues?.length ?? issues.length} 项</span><span>前 {issues.length} 项</span></div>
                                {issues.map((issue, index) => (
                                  <div className="issue-row" key={`${issue.type}:${issue.path}:${index}`}>
                                    <span className="issue-kind">{issueLabel(issue.type)}</span>
                                    <div className="issue-copy">
                                      <div className="issue-path">{issue.path}</div>
                                      <div className="issue-detail">
                                        {issue.type === 'modified' ? `上游 ${shortHash(issue.expected_hash)} · 本地 ${shortHash(issue.actual_hash)}` : issue.type === 'missing' ? `上游 ${formatBytes(issue.expected_size)}` : issue.type === 'extra' ? `本地 ${formatBytes(issue.actual_size)}` : issue.type === 'size_mismatch' ? `上游 ${formatBytes(issue.expected_size)} · 本地 ${formatBytes(issue.actual_size)}` : '本地文件无法读取'}
                                      </div>
                                    </div>
                                  </div>
                                ))}
                              </div>
                            ) : null}
                          </div>
                        ) : (
                          <p className="ok-line" style={{ color: 'var(--muted)' }}><InfoIcon size={13} />尚未校验。点击下方按钮开始与上游比对本地文件。</p>
                        )}
                        <div className="actions-row">
                          <button type="button" className="btn btn-primary" disabled={activeVerifying} onClick={() => void verify()}>
                            {activeVerifying ? <LoaderCircleIcon size={13} className="spin" /> : <ShieldCheckIcon size={13} />}
                            {activeVerifying ? '正在校验…' : lastCheck ? '重新校验' : '校验完整性'}
                          </button>
                          {activeVerifying ? <span className="busy-text">校验在后台任务中执行，可关闭抽屉后在「摆渡任务」查看日志。</span> : null}
                        </div>
                      </>
                    ) : (
                      <>
                        <p className="bind-help">此目录尚未绑定上游。绑定后会在目录内写入隐藏清单，记录上游仓库、版本、commit 与每个文件的哈希；不会修改模型文件。</p>
                        <div className="actions-row">
                          <button type="button" className="btn btn-primary" onClick={() => openBind(false)}><ShieldCheckIcon size={13} />绑定上游</button>
                        </div>
                      </>
                    )}
                  </section>

                  <div className="metric-grid">
                    <div className="metric"><div className="metric-label"><DownloadIcon size={12} /> 实际体积</div><div className="metric-value">{formatBytes(detail.size_bytes)}</div></div>
                    <div className="metric"><div className="metric-label"><LayersIcon size={12} /> 文件数量</div><div className="metric-value">{detail.file_count}<em> 个</em></div></div>
                    <div className="metric"><div className="metric-label"><ClockIcon size={12} /> 最近更新</div><div className="metric-value" style={{ fontSize: 10.5 }}>{formatRelative(detail.modified_at)}</div></div>
                  </div>
                  <div className="drawer-section">
                    <div className="section-head"><h3>模型配置</h3><span className="meta">读取自目录内配置文件</span></div>
                    <div className="config-grid">
                      {Object.entries(detail.metadata || {}).slice(0, 8).map(([key, value]) => (
                        <div className="config-item" key={key}><div className="config-label">{key}</div><div className="config-value">{String(value)}</div></div>
                      ))}
                      {Object.keys(detail.metadata || {}).length === 0 ? <div className="config-item"><div className="config-label">配置</div><div className="config-value">目录内未发现可读取的模型配置</div></div> : null}
                    </div>
                  </div>
                  <div className="drawer-section">
                    <div className="section-head"><h3>文件</h3><span className="meta">{detail.file_count} 个文件 · 隐藏文件与 SDK 缓存不展示</span></div>
                    <div className="file-list">
                      {(detail.files || []).slice(0, 12).map((file) => (
                        <div className="file-row" key={file.path}>
                          <span className="file-icon">{file.kind === 'json' || file.kind === 'config' ? <FileTextIcon size={13} /> : <BoxIcon size={13} />}</span>
                          <span className="file-name">{file.path}</span>
                          <span className="file-meta">{formatBytes(file.size)}</span>
                        </div>
                      ))}
                    </div>
                    {detail.files_truncated || (detail.files?.length ?? 0) > 12 ? <p className="panel-note">这里仅展示前 12 个文件；完整文件清单请到模型目录 <code>{detail.path}</code> 查看。</p> : null}
                  </div>
                </>
              ) : null}
            </div>
            <div className="drawer-footer">
              <button type="button" className="btn btn-primary" onClick={() => { if (detail) { void navigator.clipboard?.writeText(detail.path); toast.success('已复制完整路径'); } }}><CopyIcon size={14} />复制完整路径</button>
              <button type="button" className="btn btn-secondary" onClick={closeDrawer}>关闭</button>
            </div>
          </aside>
        </div>
      ) : null}

      {download ? (
        <DownloadDialog
          key={download.key}
          initial={download.initial}
          onClose={() => setDownload(null)}
          onCreated={(task, dirName) => {
            setDownload(null);
            toast.success(`已创建模型下载任务 #${task.id}（目录 ${dirName}）`);
            setReloadTick((value) => value + 1);
          }}
        />
      ) : null}
    </div>
  );
}

function HotCard({
  title,
  sub,
  provider,
  items,
  notice,
  onDownload,
}: {
  title: string;
  sub: string;
  provider: Provider;
  items: DiscoveryModel[];
  notice?: string;
  onDownload: (item: DiscoveryModel) => void;
}) {
  return (
    <section className="hot-card" aria-label={title}>
      <header className="hot-head">
        <span className="hot-brand"><img src={providerIcon(provider)} alt="" /></span>
        <div className="hot-head-copy"><div className="hot-title">{title}</div><div className="hot-sub">{sub}</div></div>
        <span className="chip chip-outline">Top {items.length}</span>
      </header>
      <div className="hot-list">
        {items.map((item, index) => (
          <div className="hot-row" key={item.id + index}>
            <span className="hot-rank">{String(index + 1).padStart(2, '0')}</span>
            <ModelMark name={item.name} family={guessFamily(item.name)} size="sm" />
            <div className="hot-copy">
              <span className="hot-name" title={item.id}>{item.author}<span> / </span>{item.name}</span>
              <span className="hot-meta">{item.task_label || '模型'} · {item.updated_at ? `更新于 ${formatRelative(item.updated_at)}` : '热门模型'}</span>
            </div>
            <span className="hot-stat" title="下载量"><DownloadIcon size={10} /> {formatCount(item.downloads ?? item.stars ?? 0)}</span>
            <button type="button" className="download-mini" aria-label={`下载 ${item.id}`} title="下载到模型库" onClick={() => onDownload(item)}><DownloadIcon size={14} /></button>
          </div>
        ))}
      </div>
      {notice ? <p className="panel-note" style={{ padding: '0 12px 9px' }}>{notice}</p> : null}
    </section>
  );
}

function DiscoveryCard({ item, onDownload }: { item: DiscoveryModel; onDownload: () => void }) {
  return (
    <article className="result-card">
      <div className="result-top">
        <ModelMark name={item.name} family={guessFamily(item.name)} size="md" />
        <div className="result-title">
          <div className="result-name">{item.name}</div>
          <div className="result-repo">{item.id}</div>
        </div>
        <button type="button" className="btn btn-primary btn-xs" onClick={onDownload}><DownloadIcon size={12} />下载到模型库</button>
      </div>
      <div className="result-desc">{item.description || `${item.task_label || '模型'}模型 · 来自 ${item.provider_label}`}</div>
      <div className="result-stats">
        <span><DownloadIcon size={11} /> 下载 <b>{formatCount(item.downloads ?? 0)}</b></span>
        <span><SparklesIcon size={11} /> 点赞 <b>{formatCount(item.likes ?? item.stars ?? 0)}</b></span>
        {item.updated_at ? <span>更新于 {formatRelative(item.updated_at)}</span> : null}
      </div>
      <div className="result-actions">
        <span className="result-provider"><img src={providerIcon(item.provider)} alt="" />{providerLabel(item.provider)}</span>
        <span className="chip chip-outline">{item.task_label || '模型'}</span>
      </div>
    </article>
  );
}
