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
  ThumbsUpIcon,
  XIcon,
} from 'lucide-react';

import { apiClient, modelFileDownloadUrl } from '@/api/client';
import { ModelDownloadDialog, type ModelDownloadInitial } from '@/components/ModelDownloadDialog';
import type { ModelSearchProvider } from '@/components/ModelSourceSelect';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Sheet, SheetContent, SheetTitle } from '@/components/ui/sheet';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import type {
  DiscoveryLeaderboardResponse,
  DiscoveryModel,
  DiscoverySearchResponse,
  ModelBindPayload,
  ModelDetail,
  ModelIntegrityStatus,
  ModelItem,
  ModelLastCheck,
  ModelListResponse,
  Provider,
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
import { orgIcon, orgInitial } from '@/lib/orgIcons';

/** 模型页的三个子页签：在线搜索 / 热榜 / 本地模型库。 */
export type ModelsTab = 'library' | 'search' | 'hot';

export interface ModelsPageProps {
  /** 顶部搜索框的受控文本。library 用它过滤本地模型，search 用它在线检索，hot 用它本地过滤已加载热榜。 */
  search: string;
  /** 当前子页签；不传时默认 'search'。 */
  tab?: ModelsTab;
  onTabChange: (tab: ModelsTab) => void;
  openDownloadTick: number;
  /**
   * 可选：点击在线搜索页签的快捷词时回写顶部搜索框（App 侧更新 search 状态）。
   * 不传时快捷词仍会在 ModelsPage 内生效，但顶部输入框不会同步显示该词。
   */
  onSearchChange?: (value: string) => void;
  /**
   * 在线搜索的来源筛选（'all' | 'huggingface' | 'modelscope'）。
   * 传入时完全受控：值来自 App / CommandBar 顶层的 ModelSourceSelect；
   * 不传时使用内部默认值 'all'。library / hot 页签忽略该值。
   */
  discoverProvider?: ModelSearchProvider;
  onDiscoverProviderChange?: (value: ModelSearchProvider) => void;
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

const PROVIDER_ORDER: Provider[] = ['huggingface', 'modelscope'];
const DEFAULT_REVISION = (provider: Provider) => (provider === 'huggingface' ? 'main' : 'master');
/** Radix Select 不接受空字符串作为 value，用哨兵值表示「全部」。 */
const ALL_FILTER_VALUE = '__all__';
/** 在线搜索页签空关键词时的快捷词。 */
const QUICK_SEARCH_TERMS = ['Qwen', 'DeepSeek', 'Llama', 'Mistral', 'Gemma', 'GLM'] as const;

/**
 * 热榜页签的本地过滤：只在已加载的热榜条目上按名称 / 仓库 / 组织（author）/
 * 任务类型 / 标签等匹配，不触发任何在线搜索请求。多个关键词按 AND 匹配。
 */
function filterHotModels(items: DiscoveryModel[], query: string): DiscoveryModel[] {
  const tokens = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return items;
  return items.filter((item) => {
    const haystack = [
      item.id,
      item.name,
      item.author,
      item.task_label,
      item.task,
      item.provider_label,
      ...(item.tags || []),
    ]
      .filter(Boolean)
      .join(' ')
      .toLowerCase();
    return tokens.every((token) => haystack.includes(token));
  });
}

function directoryNameOf(path: string | null | undefined): string | null {
  if (!path) return null;
  const parts = path.split(/[\\/]+/).filter(Boolean);
  return parts.length ? parts[parts.length - 1] : null;
}

/**
 * 模型图标：组织图标（来自 public/orgs，自带浅色圆角底块）→ 家族图标 → 模型首字母。
 * orgCandidates 按优先级传入，例如在线发现用 [author, id, name]，本地库用
 * [manifest.repo_id, name, 目录名]。每项都只做精确 author / repo 匹配。
 */
function ModelMark({
  name,
  family,
  orgCandidates = [],
  size = 'md',
}: {
  name: string;
  family?: string | null;
  orgCandidates?: Array<string | null | undefined>;
  size?: 'sm' | 'md' | 'lg' | 'xl';
}) {
  let org: string | null = null;
  for (const candidate of orgCandidates) {
    org = orgIcon(candidate);
    if (org) break;
  }
  const icon = org ? null : familyIcon(family || guessFamily(name));
  const initial = orgInitial(name) ?? (name || '?').charAt(0).toUpperCase();
  return (
    <span className={`model-mark ${size}${org ? ' has-org' : ''}`} aria-hidden="true">
      {org ? <img src={org} alt="" /> : icon ? <img src={icon} alt="" /> : initial}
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

export function ModelsPage({
  search,
  tab = 'search',
  onTabChange,
  openDownloadTick,
  onSearchChange,
  discoverProvider: controlledDiscoverProvider,
}: ModelsPageProps) {
  // 快捷词覆盖值：只有在用户没有改动顶部搜索框时生效；受控 search 变化会立即让位。
  const [localSearch, setLocalSearch] = useState<string | null>(null);
  const activeSearch = tab === 'search' ? (localSearch ?? search) : search;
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

  const [download, setDownload] = useState<{ initial: ModelDownloadInitial; key: number } | null>(null);
  const downloadKey = useRef(0);
  const lastOpenDownloadTick = useRef(openDownloadTick);

  const [hotHf, setHotHf] = useState<DiscoveryLeaderboardResponse | null>(null);
  const [hotMs, setHotMs] = useState<DiscoveryLeaderboardResponse | null>(null);
  const [hotLoading, setHotLoading] = useState(false);
  const [hotError, setHotError] = useState('');
  const [hotTick, setHotTick] = useState(0);
  // 记住已请求过的 hotTick：只在首次进入热榜或点击刷新时加载，切换页签不会重复请求。
  const hotRequestedTickRef = useRef<number | null>(null);
  // 顶层 CommandBar 的来源选择通过 props 受控传入；未接线时内部默认 'all'。
  const [internalDiscoverProvider] = useState<ModelSearchProvider>('all');
  const discoverProvider = controlledDiscoverProvider ?? internalDiscoverProvider;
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
  // 顶部搜索框（受控 search）一旦变化，点击快捷词产生的本地覆盖即失效。
  useEffect(() => {
    setLocalSearch(null);
  }, [search]);
  useEffect(() => {
    setPage(1);
  }, [search, family, status, sort]);
  useEffect(() => {
    // 只有本地模型库页签读取本地索引；search / hot 页签不访问 /api/models。
    if (tab !== 'library') return;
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
  }, [tab, search, family, status, sort, page, reloadTick]);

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
    // 热榜只在 hot 页签激活时加载（首次进入或 hotTick 变化）；保留已加载 state，
    // 切换页签回来、或在顶部输入关键词做本地过滤时都不会重复请求。
    if (tab !== 'hot') return;
    if (hotRequestedTickRef.current === hotTick) return;
    hotRequestedTickRef.current = hotTick;
    let active = true;
    let settled = false;
    setHotLoading(true);
    setHotError('');
    Promise.allSettled([
      apiClient.discoveryLeaderboard('huggingface', 30, hotTick > 0),
      apiClient.discoveryLeaderboard('modelscope', 30, hotTick > 0),
    ]).then(([hfResult, msResult]) => {
      settled = true;
      if (!active) return;
      const errors: string[] = [];
      if (hfResult.status === 'fulfilled') setHotHf(hfResult.value);
      else errors.push(`Hugging Face 热榜暂时不可用：${messageOf(hfResult.reason, '请求失败')}`);
      if (msResult.status === 'fulfilled') setHotMs(msResult.value);
      else errors.push(`ModelScope 热榜暂时不可用：${messageOf(msResult.reason, '请求失败')}`);
      setHotError(errors.join('；'));
    }).finally(() => { if (active) setHotLoading(false); });
    return () => {
      active = false;
      // 若请求尚未完成就离开页签，允许下次进入时重新加载，避免停在 hotLoading。
      if (!settled) hotRequestedTickRef.current = null;
    };
  }, [tab, hotTick]);

  useEffect(() => {
    // 在线搜索只由 search 页签发起；library / hot 页签绝不调用 discoverySearch。
    if (tab !== 'search') {
      setSearchLoading(false);
      setSearchError('');
      return;
    }
    const query = activeSearch.trim();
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
  }, [tab, activeSearch, discoverProvider, discoverSort]);

  const openDownload = useCallback((initial: ModelDownloadInitial = {}) => {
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

  // ModelsPage 自己负责详情抽屉和绑定表单的 Esc。下载弹窗已抽成共享的
  // ModelDownloadDialog（portal 到 body），由它自己处理 Esc / 遮罩；
  // 这里在下载弹窗打开时直接忽略事件，既避免双关，也防止 Esc 穿透关掉下方抽屉。
  useEffect(() => {
    if (!selectedId) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (download) return;
      if (document.querySelector('[data-slot="select-content"][data-state="open"]')) return;
      event.preventDefault();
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
  // 热榜页签：对已加载的热榜数据做本地过滤（空 query 返回全部）。
  const hotQuery = search.trim();
  const hotHfItems = hotHf ? filterHotModels(hotHf.items, hotQuery) : [];
  const hotMsItems = hotMs ? filterHotModels(hotMs.items, hotQuery) : [];
  const hotTotalLoaded = (hotHf?.items.length ?? 0) + (hotMs?.items.length ?? 0);
  const hotFilteredCount = (hotHf ? hotHfItems.length : 0) + (hotMs ? hotMsItems.length : 0);
  const searchQuery = activeSearch.trim();
  const applyQuickSearch = (term: string) => {
    setLocalSearch(term);
    onSearchChange?.(term);
  };

  return (
    <div className="view">
      <div className="page-head" style={{ justifyContent: 'flex-end' }}>
        <div className="page-actions">
          {root ? (
            <>
              {root.path ? <span className="chip chip-outline"><FolderIcon size={12} /> {root.path}</span> : null}
              <span className={`status ${root.available ? 'is-success' : 'is-muted'}`}>{root.available ? '目录在线' : root.path ? '目录离线' : '模型库未配置'}</span>
            </>
          ) : null}
        </div>
      </div>
      <Tabs value={tab} onValueChange={(value) => onTabChange(value as ModelsTab)} className="gap-0">
        <TabsList className="subtabs h-auto w-fit justify-start rounded-none bg-transparent p-0" aria-label="模型视图">
          <TabsTrigger value="search" className={`subtab ${tab === 'search' ? 'is-active' : ''} h-[34px] flex-none rounded-none border-0 bg-transparent px-2.5 py-0 shadow-none data-active:bg-transparent data-active:text-inherit data-active:shadow-none`}>
            在线搜索 <span className="subtab-count">{searchResult?.items.length ?? 0}</span>
          </TabsTrigger>
          <TabsTrigger value="hot" className={`subtab ${tab === 'hot' ? 'is-active' : ''} h-[34px] flex-none rounded-none border-0 bg-transparent px-2.5 py-0 shadow-none data-active:bg-transparent data-active:text-inherit data-active:shadow-none`}>
            热榜 <span className="subtab-count">{hotTotalLoaded}</span>
          </TabsTrigger>
          <TabsTrigger value="library" className={`subtab ${tab === 'library' ? 'is-active' : ''} h-[34px] flex-none rounded-none border-0 bg-transparent px-2.5 py-0 shadow-none data-active:bg-transparent data-active:text-inherit data-active:shadow-none`}>
            本地模型库 <span className="subtab-count">{stats?.models ?? 0}</span>
          </TabsTrigger>
        </TabsList>
      </Tabs>

      {tab === 'search' ? (
        <div>
          {searchQuery ? (
            <div>
              <div className="discover-search-bar">
                <span className="result-count">
                  {searchLoading ? '正在搜索…' : searchResult ? <>找到 <b>{searchResult.items.length}</b> 个结果 <span className="muted">· 来自 {new Set(searchResult.items.map((item) => item.provider)).size} 个平台</span></> : '在线搜索'}
                </span>
                <span style={{ flex: 1 }} />
                {/* 来源选择由 App / CommandBar 顶层的共享 ModelSourceSelect 控制（同一 discoverProvider 状态），这里不再重复渲染平台切换按钮。 */}
                <span className="toolbar-label">排序</span>
                <Select value={discoverSort} onValueChange={(value) => setDiscoverSort(value as 'downloads' | 'likes' | 'updated')}>
                  <SelectTrigger size="default" aria-label="结果排序" className="artifact-select"><SelectValue /></SelectTrigger>
                  <SelectContent position="popper" align="end" sideOffset={4} className="artifact-select-content">
                    <SelectItem value="downloads">下载量优先</SelectItem>
                    <SelectItem value="likes">点赞优先</SelectItem>
                    <SelectItem value="updated">最近更新</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              {searchError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{searchError}</span></div> : null}
              {searchResult?.notice ? <p className="panel-note">{searchResult.notice}</p> : null}
              {searchResult?.errors?.length ? <p className="panel-note">{searchResult.errors.map((item) => `${item.provider}: ${item.message}`).join('；')}</p> : null}
              {searchLoading && !searchResult ? <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在搜索模型…</strong></div> : null}
              {!searchLoading && searchResult && searchResult.items.length === 0 ? (
                <div className="empty"><span className="empty-icon"><SearchIcon size={17} /></span><strong>没有找到匹配的模型</strong><p>试试仓库 ID、模型名或更短的关键词。</p></div>
              ) : null}
              {searchResult && searchResult.items.length > 0 ? (
                <div className="grid grid-cols-1 items-stretch gap-3 md:grid-cols-2">
                  {searchResult.items.map((item) => (
                    <DiscoveryCard key={`${item.provider}:${item.id}`} item={item} onDownload={() => openDownload({ provider: item.provider, repo_id: item.id, dir_name: item.name })} />
                  ))}
                </div>
              ) : null}
            </div>
          ) : (
            <div className="flex min-h-[220px] flex-1 flex-col items-center justify-center rounded-lg border border-dashed px-4 py-10 text-center">
              <SearchIcon className="size-8 text-muted-foreground/60" aria-hidden="true" />
              <div className="mt-2 text-sm font-medium">搜索 Hugging Face 与 ModelScope 模型</div>
              <p className="mt-1 max-w-md text-xs leading-5 text-muted-foreground">输入模型名、仓库 ID 或关键词开始搜索。</p>
              <div className="mt-4 flex flex-wrap justify-center gap-1.5">
                {QUICK_SEARCH_TERMS.map((term) => (
                  <Button
                    key={term}
                    type="button"
                    variant="outline"
                    size="xs"
                    title={`搜索 ${term}`}
                    onClick={() => applyQuickSearch(term)}
                  >
                    {term}
                  </Button>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : tab === 'hot' ? (
        <div>
          <div className="discovery-head">
            <div className="discovery-title">双平台热榜</div>
            <div className="discovery-meta">
              <span>Hugging Face 近 7 天 Trending · ModelScope 官方趋势</span>
              {hotQuery ? <span className="text-muted-foreground">· 本地筛选「{hotQuery}」：{hotFilteredCount} / {hotTotalLoaded} 条</span> : null}
              <Button type="button" variant="outline" size="sm" disabled={hotLoading} onClick={() => setHotTick((value) => value + 1)}>
                <RefreshCwIcon size={13} className={hotLoading ? 'spin' : ''} />刷新热榜
              </Button>
            </div>
          </div>
          {hotError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{hotError}</span></div> : null}
          {hotLoading && !hotHf && !hotMs ? <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在读取热榜…</strong></div> : null}
          <div className="hot-grid">
            {hotHf ? (
              <HotCard
                title="Hugging Face Trending"
                sub={`近 7 天 · ${hotHf.items.length} 条`}
                provider="huggingface"
                items={hotHfItems}
                total={hotHf.items.length}
                emptyText={hotQuery ? `Hugging Face 热榜中没有匹配「${hotQuery}」的模型` : 'Hugging Face 热榜暂无条目'}
                onDownload={(item) => openDownload({ provider: 'huggingface', repo_id: item.id, revision: 'main', dir_name: item.name })}
              />
            ) : null}
            {hotMs ? (
              <HotCard
                title="ModelScope 官方趋势"
                sub={`模型趋势 · ${hotMs.items.length} 条`}
                provider="modelscope"
                items={hotMsItems}
                total={hotMs.items.length}
                emptyText={hotQuery ? `ModelScope 热榜中没有匹配「${hotQuery}」的模型` : 'ModelScope 热榜暂无条目'}
                onDownload={(item) => openDownload({ provider: 'modelscope', repo_id: item.id, revision: 'master', dir_name: item.name })}
              />
            ) : null}
          </div>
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
            <Select value={family || ALL_FILTER_VALUE} onValueChange={(value) => setFamily(value === ALL_FILTER_VALUE ? '' : value)}>
              <SelectTrigger size="default" aria-label="按家族筛选" className="artifact-select"><SelectValue /></SelectTrigger>
              <SelectContent position="popper" align="start" sideOffset={4} className="artifact-select-content">
                <SelectItem value={ALL_FILTER_VALUE}>全部家族</SelectItem>
                {(listMeta?.facets.families || []).map((item) => <SelectItem key={item} value={item}>{item}</SelectItem>)}
              </SelectContent>
            </Select>
            <span className="toolbar-label">上游状态</span>
            <Select value={status || ALL_FILTER_VALUE} onValueChange={(value) => setStatus(value === ALL_FILTER_VALUE ? '' : value)}>
              <SelectTrigger size="default" aria-label="按上游状态筛选" className="artifact-select"><SelectValue /></SelectTrigger>
              <SelectContent position="popper" align="start" sideOffset={4} className="artifact-select-content">
                <SelectItem value={ALL_FILTER_VALUE}>全部上游状态</SelectItem>
                <SelectItem value="consistent">一致</SelectItem>
                <SelectItem value="upstream_changed">上游已更新</SelectItem>
                <SelectItem value="mismatch">存在差异</SelectItem>
                <SelectItem value="pending">待校验</SelectItem>
                <SelectItem value="verifying">校验中</SelectItem>
                <SelectItem value="unbound">未绑定上游</SelectItem>
              </SelectContent>
            </Select>
            <span className="toolbar-label">排序</span>
            <Select value={sort} onValueChange={setSort}>
              <SelectTrigger size="default" aria-label="模型排序" className="artifact-select"><SelectValue /></SelectTrigger>
              <SelectContent position="popper" align="start" sideOffset={4} className="artifact-select-content">
                <SelectItem value="modified">最近更新</SelectItem>
                <SelectItem value="size">体积最大</SelectItem>
                <SelectItem value="files">文件最多</SelectItem>
                <SelectItem value="name">名称</SelectItem>
              </SelectContent>
            </Select>
            <span style={{ flex: 1 }} />
            <Button type="button" variant="outline" size="sm" disabled={listLoading} onClick={() => void refreshLibrary()}>
              <RefreshCwIcon size={13} className={listLoading ? 'spin' : ''} />刷新索引
            </Button>
          </div>
          {listError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{listError}</span></div> : null}
          {listLoading && models.length === 0 ? (
            <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在读取模型库索引…</strong><p>首次打开会扫描模型库根目录，隐藏文件与 SDK 缓存不会计入统计。</p></div>
          ) : models.length ? (
            <>
              <div className="table-wrap">
                <Table className="ledger models-ledger" style={{ minWidth: 1040 }}>
                  <TableHeader><TableRow><TableHead>模型</TableHead><TableHead>类型 / 标签</TableHead><TableHead>体积</TableHead><TableHead>文件</TableHead><TableHead>上游状态</TableHead><TableHead>最近更新</TableHead><TableHead style={{ width: 34 }} /></TableRow></TableHeader>
                  <TableBody>
                    {models.map((model) => {
                      const meta = modelStatusMeta(model.status);
                      return (
                        <TableRow key={model.id} data-open="model" style={{ cursor: 'pointer' }} onClick={() => setSelectedId(model.id)}>
                          <TableCell>
                            <div className="col-model">
                              <ModelMark name={model.name} family={model.family} orgCandidates={[model.manifest?.repo_id, model.name, directoryNameOf(model.path)]} />
                              <div className="model-copy">
                                <div className="model-name">{model.name}</div>
                                <div className="model-repo">{model.family} · {model.manifest?.repo_id || model.path}</div>
                              </div>
                            </div>
                          </TableCell>
                          <TableCell>
                            <div className="tags-cell">
                              <span className="chip chip-blue">{model.kind_label}</span>
                              {model.formats.slice(0, 3).map((format) => <span key={format} className="chip chip-outline">{format}</span>)}
                            </div>
                          </TableCell>
                          <TableCell className="mono-nowrap">{formatBytes(model.size_bytes)}</TableCell>
                          <TableCell className="mono-nowrap">{model.file_count}<span className="faint"> 个</span></TableCell>
                          <TableCell><span className={`status ${meta.cls} ${model.status === 'verifying' ? 'is-running' : ''}`}>{meta.label}</span></TableCell>
                          <TableCell className="dim-cell">{formatRelative(model.modified_at)}</TableCell>
                          <TableCell><ChevronDownIcon size={13} className="muted" /></TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
              <div className="toolbar" style={{ paddingTop: 10 }}>
                <span className="toolbar-label">共 {listMeta?.total ?? models.length} 个模型</span>
                <span style={{ flex: 1 }} />
                <Button type="button" variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))}>上一页</Button>
                <span className="mono-nowrap">{page} / {listMeta?.pages ?? 1}</span>
                <Button type="button" variant="outline" size="sm" disabled={page >= (listMeta?.pages ?? 1)} onClick={() => setPage((value) => value + 1)}>下一页</Button>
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
        <Sheet open onOpenChange={(next) => { if (!next) closeDrawer(); }}>
          <SheetContent aria-label="模型详情" showCloseButton={false}>
            <SheetTitle className="sr-only">模型详情</SheetTitle>
            <div className="drawer-top">
              <div className="drawer-overline">MODEL DETAIL<i /><span className="muted">资产详情</span></div>
              <Button type="button" variant="ghost" size="icon-sm" aria-label="关闭详情" onClick={closeDrawer}><XIcon size={17} /></Button>
            </div>
            <div className="drawer-scroll">
              {detailError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{detailError}</span></div> : null}
              {detailLoading && !detail ? (
                <div className="empty"><LoaderCircleIcon size={18} className="spin" /><strong>正在读取模型详情…</strong></div>
              ) : detail ? (
                <>
                  <div className="drawer-hero">
                    <ModelMark name={detail.name} family={detail.family} orgCandidates={[detail.manifest?.repo_id, detail.name, directoryNameOf(detail.path)]} size="xl" />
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
                    <div className="path-head"><span>模型完整路径</span><Button type="button" variant="ghost" size="xs" className="h-auto px-1.5 py-0.5 text-[11px]" onClick={() => { void navigator.clipboard?.writeText(detail.path); toast.success('已复制完整路径'); }}><CopyIcon size={11} />复制</Button></div>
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
                                <Button key={item} type="button" variant="outline" size="sm" className={`flex-1 ${bindForm.provider === item ? 'border-primary bg-primary/10 text-primary' : ''}`} onClick={() => {
                                  const previousDefault = DEFAULT_REVISION(bindForm.provider);
                                  setBindForm((form) => ({
                                    ...form,
                                    provider: item,
                                    revision: !form.revision || form.revision === previousDefault ? DEFAULT_REVISION(item) : form.revision,
                                  }));
                                }}>
                                  <img src={providerIcon(item)} alt="" />{providerLabel(item)}
                                </Button>
                              ))}
                            </div>
                          </div>
                          <div className="field">
                            <label htmlFor="bind-repo">上游仓库 ID</label>
                            <Input id="bind-repo" type="text" value={bindForm.repo_id} placeholder="owner/repository" autoComplete="off" spellCheck={false} onChange={(event) => setBindForm((form) => ({ ...form, repo_id: event.target.value }))} />
                          </div>
                          <div className="field">
                            <label htmlFor="bind-revision">版本 / 分支</label>
                            <Input id="bind-revision" type="text" value={bindForm.revision || ''} placeholder={DEFAULT_REVISION(bindForm.provider)} autoComplete="off" spellCheck={false} onChange={(event) => setBindForm((form) => ({ ...form, revision: event.target.value }))} />
                          </div>
                          <div className="field" style={{ gridColumn: '1 / -1' }}>
                            <label htmlFor="bind-token">访问令牌（可选）</label>
                            <Input id="bind-token" type="password" value={bindForm.token || ''} placeholder="仅用于受限 / 需授权仓库，不保存" autoComplete="new-password" spellCheck={false} onChange={(event) => setBindForm((form) => ({ ...form, token: event.target.value }))} />
                          </div>
                        </div>
                        {bindError ? <div className="panel-error" role="alert"><AlertTriangleIcon size={13} /><span>{bindError}</span></div> : null}
                        <div className="actions-row">
                          <Button type="submit" size="sm" disabled={binding}>
                            {binding ? <LoaderCircleIcon size={13} className="spin" /> : <ShieldCheckIcon size={13} />}
                            {binding ? '正在写入并校验…' : integrity?.bound ? '保存绑定并校验' : '绑定上游并校验'}
                          </Button>
                          <Button type="button" variant="outline" size="sm" disabled={binding} onClick={() => { setBindOpen(false); setBindError(''); }}>取消</Button>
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
                          <Button type="button" variant="link" size="sm" className="h-auto p-0 text-xs" onClick={() => openBind(true)}>重新绑定</Button>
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
                          <Button type="button" size="sm" disabled={activeVerifying} onClick={() => void verify()}>
                            {activeVerifying ? <LoaderCircleIcon size={13} className="spin" /> : <ShieldCheckIcon size={13} />}
                            {activeVerifying ? '正在校验…' : lastCheck ? '重新校验' : '校验完整性'}
                          </Button>
                          {activeVerifying ? <span className="busy-text">校验在后台任务中执行，可关闭抽屉后在「摆渡任务」查看日志。</span> : null}
                        </div>
                      </>
                    ) : (
                      <>
                        <p className="bind-help">此目录尚未绑定上游。绑定后会在目录内写入隐藏清单，记录上游仓库、版本、commit 与每个文件的哈希；不会修改模型文件。</p>
                        <div className="actions-row">
                          <Button type="button" size="sm" onClick={() => openBind(false)}><ShieldCheckIcon size={13} />绑定上游</Button>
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
                    <div className="file-list" style={{ maxHeight: '18rem', overflowY: 'auto' }}>
                      {(detail.files || []).map((file) => (
                        <div className="file-row" key={file.path}>
                          <span className="file-icon" title={file.kind}>{file.kind === 'json' || file.kind === 'config' ? <FileTextIcon size={13} /> : <BoxIcon size={13} />}</span>
                          <span className="file-name" title={file.path}>{file.path}</span>
                          <span className="file-meta">{formatBytes(file.size)}</span>
                          <a
                            href={modelFileDownloadUrl(detail.id, file.path)}
                            download
                            aria-label={`下载 ${file.path}`}
                            title={`下载 ${file.path}`}
                            className="inline-flex h-6 shrink-0 items-center gap-1 rounded-md border border-transparent px-1.5 text-[11px] font-medium text-primary transition-colors hover:border-primary/30 hover:bg-primary/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30"
                          >
                            <DownloadIcon className="size-3" aria-hidden="true" /><span>下载</span>
                          </a>
                        </div>
                      ))}
                    </div>
                    {detail.files_truncated ? <p className="panel-note">仅返回部分文件：后端仅返回了部分文件清单（模型共 {detail.file_count} 个文件），完整文件清单请到模型目录 <code>{detail.path}</code> 查看。</p> : null}
                  </div>
                </>
              ) : null}
            </div>
            <div className="drawer-footer">
              <Button type="button" size="sm" onClick={() => { if (detail) { void navigator.clipboard?.writeText(detail.path); toast.success('已复制完整路径'); } }}><CopyIcon size={14} />复制完整路径</Button>
              <Button type="button" variant="outline" size="sm" onClick={closeDrawer}>关闭</Button>
            </div>
          </SheetContent>
        </Sheet>
      ) : null}

      {download ? (
        <ModelDownloadDialog
          key={download.key}
          open
          initial={download.initial}
          onClose={() => setDownload(null)}
          onCreated={(task, dirName) => {
            setDownload(null);
            toast.success(`模型下载任务 #${task.id} 已进入摆渡任务队列（目录：${dirName}）`, {
              description: '可前往「摆渡任务」查看下载进度与日志；下载完成后会自动登记到模型库。',
            });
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
  total,
  emptyText,
  onDownload,
}: {
  title: string;
  sub: string;
  provider: Provider;
  items: DiscoveryModel[];
  notice?: string;
  /** 未经本地筛选的原始条目数；仅在过滤时用于显示 "命中 / 总数"。 */
  total?: number;
  emptyText?: string;
  onDownload: (item: DiscoveryModel) => void;
}) {
  const totalCount = total ?? items.length;
  const filtered = totalCount !== items.length;
  return (
    <section className="hot-card" aria-label={title}>
      <header className="hot-head">
        <span className="hot-brand"><img src={providerIcon(provider)} alt="" /></span>
        <div className="hot-head-copy"><div className="hot-title">{title}</div><div className="hot-sub">{sub}</div></div>
        <span className="chip chip-outline">{filtered ? `${items.length} / ${totalCount}` : `Top ${items.length}`}</span>
      </header>
      {items.length > 0 ? (
        <div className="hot-list">
          {items.map((item, index) => (
            <div className="hot-row" key={item.id + index}>
              <span className="hot-rank">{String(index + 1).padStart(2, '0')}</span>
              <ModelMark name={item.name} family={guessFamily(item.name)} orgCandidates={[item.author, item.id, item.name]} size="sm" />
              <div className="hot-copy">
                <span className="hot-name" title={item.id}>{item.author}<span> / </span>{item.name}</span>
                <span className="hot-meta">{item.task_label || '模型'} · {item.updated_at ? `更新于 ${formatRelative(item.updated_at)}` : '热门模型'}</span>
              </div>
              <span className="hot-stat" title="下载量"><DownloadIcon size={10} /> {formatCount(item.downloads ?? item.stars ?? 0)}</span>
              <Button type="button" variant="outline" size="xs" className="download-mini" aria-label={`下载 ${item.id}`} title="下载到模型库" onClick={() => onDownload(item)}>
                <DownloadIcon size={12} aria-hidden="true" /><span>下载</span>
              </Button>
            </div>
          ))}
        </div>
      ) : (
        <div className="px-4 py-10 text-center text-xs leading-5 text-muted-foreground" role="status">{emptyText || '暂无热榜条目'}</div>
      )}
      {notice ? <p className="panel-note" style={{ padding: '0 12px 9px' }}>{notice}</p> : null}
    </section>
  );
}

function DiscoveryCard({ item, onDownload }: { item: DiscoveryModel; onDownload: () => void }) {
  const downloads = formatCount(item.downloads ?? 0);
  const likes = formatCount(item.likes ?? item.stars ?? 0);
  const description = item.description || `${item.task_label || '模型'}模型 · 来自 ${item.provider_label}`;
  const taskLabel = item.task_label || '模型';

  return (
    <article className="flex h-full min-w-0 flex-col rounded-xl border border-border bg-card p-4 text-card-foreground shadow-sm transition-[border-color,box-shadow] duration-150 hover:border-primary/35 hover:shadow-md">
      {/* 顶部：组织图标、名称 / 仓库、主操作按钮顶对齐 */}
      <div className="flex items-start gap-3">
        <ModelMark name={item.name} family={guessFamily(item.name)} orgCandidates={[item.author, item.id, item.name]} size="lg" />
        <div className="flex min-w-0 flex-1 items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <h3 className="truncate text-[13px] font-semibold leading-5 text-foreground" title={item.name}>{item.name}</h3>
            <p className="mt-0.5 truncate font-mono text-[11px] leading-4 text-muted-foreground" title={item.id}>{item.id}</p>
          </div>
          <Button
            type="button"
            size="sm"
            className="h-7 shrink-0 self-start gap-1.5 whitespace-nowrap rounded-lg px-2.5 text-xs! font-semibold!"
            title={`下载 ${item.id} 到模型库`}
            onClick={onDownload}
          >
            <DownloadIcon className="size-3.5" aria-hidden="true" />下载到模型库
          </Button>
        </div>
      </div>
      {/* 描述固定占两行高度，保证同一行卡片底部对齐 */}
      <p className="mb-3 mt-3 line-clamp-2 min-h-10 text-xs leading-5 text-muted-foreground" title={description}>{description}</p>
      {/* 统一 footer：左侧下载量 / 点赞（等宽数字同排），右侧来源 / 任务标签 */}
      <div className="mt-auto flex min-h-10 items-center justify-between gap-3 border-t border-border/70 pt-3">
        <div className="flex shrink-0 items-center gap-3 text-xs text-muted-foreground">
          <span className="inline-flex items-center gap-1" title={`下载量 ${downloads}`}>
            <DownloadIcon size={13} aria-hidden="true" className="shrink-0" />
            <span className="sr-only">下载量 </span>
            <span className="inline-block min-w-[6ch] font-mono text-xs font-medium leading-5 tabular-nums text-foreground">{downloads}</span>
          </span>
          <span className="inline-flex items-center gap-1" title={`点赞数 ${likes}`}>
            <ThumbsUpIcon size={13} aria-hidden="true" className="shrink-0" />
            <span className="sr-only">点赞数 </span>
            <span className="inline-block min-w-[6ch] font-mono text-xs font-medium leading-5 tabular-nums text-foreground">{likes}</span>
          </span>
        </div>
        <div className="flex min-w-0 items-center justify-end gap-1.5">
          <Badge variant="secondary" className="h-5 min-w-0 shrink gap-1 px-1.5 text-[11px] font-medium leading-none text-muted-foreground">
            <img src={providerIcon(item.provider)} alt="" className="size-3.5 shrink-0 object-contain" />
            <span className="min-w-0 truncate">{providerLabel(item.provider)}</span>
          </Badge>
          <Badge
            variant="outline"
            className="h-5 max-w-[8.5rem] shrink-0 px-1.5 text-[11px] font-medium leading-none text-muted-foreground"
            title={taskLabel}
          >
            <span className="min-w-0 truncate">{taskLabel}</span>
          </Badge>
        </div>
      </div>
    </article>
  );
}
