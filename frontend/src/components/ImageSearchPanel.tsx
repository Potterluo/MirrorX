/** Image search panel embedded in the new-task dialog.
 *
 * Search catalogs live on upstream providers (Docker Hub / Quay / GHCR /
 * configured registries). Proxy mirrors usually do not expose a search API,
 * so the right-hand panel probes each configured mirror for the chosen tag and
 * lets the user pick whichever source should be used for the sync task.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRightIcon,
  CheckIcon,
  DownloadIcon,
  ExternalLinkIcon,
  LayersIcon,
  LoaderCircleIcon,
  PackageIcon,
  RadarIcon,
  RefreshCwIcon,
  SearchIcon,
  StarIcon,
} from 'lucide-react';
import { toast } from 'sonner';

import { apiClient } from '@/api/client';
import { ImageSourceIcon } from '@/components/ImageSourceIcon';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Switch } from '@/components/ui/switch';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import {
  useImageAvailability,
  useImageSearch,
  useImageSources,
  useImageTags,
  useRegistryTlsDefaults,
} from '@/hooks/useImageSearch';
import { cn } from '@/lib/utils';
import type { ImageAvailabilitySource, ImageSearchItem, ImageSourceInfo, SyncTask } from '@/types';

// One backend request fetches the largest page supported by the API. The Web
// UI then filters the loaded results by source locally; it never paginates.
const RESULT_BATCH_SIZE = 50;
const QUICK_QUERIES = ['vllm-ascend', 'vllm', 'sglang', 'cann', 'torch', 'python'];
const EXTERNAL_SEARCH_DEBOUNCE_MS = 350;
const TAG_RE = /^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$/;
const UNKNOWN_LATENCY = Number.POSITIVE_INFINITY;
const ALL_PLATFORMS = '__all__';
const UPSTREAM_SOURCE = '__upstream__';
const PRIVATE_HOST_SUFFIXES = [
  '.local',
  '.localhost',
  '.internal',
  '.lan',
  '.home',
  '.home.arpa',
  '.localdomain',
  '.test',
];

/**
 * Default TLS verification for an export image: configured registries follow
 * their /api/registries tls_verify hint; otherwise mirror the backend's local
 * registry heuristic (private/loopback/single-label hosts default to false,
 * public hosts keep verification on).
 */
function defaultTlsVerifyForImage(image: string, configured: Record<string, boolean>): boolean {
  const value = image.trim().toLowerCase();
  if (!value || !value.includes('/')) return true;
  let host = value.slice(0, value.indexOf('/'));
  if (!host.includes('.') && !host.includes(':') && host !== 'localhost') return true; // Docker Hub short reference
  host = host.replace(/:\d+$/, '');
  if (Object.prototype.hasOwnProperty.call(configured, host)) return configured[host] !== false;
  if (host === 'localhost' || host === 'host.docker.internal' || host.startsWith('[')) return false;
  if (PRIVATE_HOST_SUFFIXES.some((suffix) => host.endsWith(suffix))) return false;
  if (!host.includes('.')) return false;
  if (/^(10\.|127\.|169\.254\.|192\.168\.|172\.(1[6-9]|2\d|3[0-1])\.)/.test(host)) return false;
  return true;
}

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === 'string' && error) return error;
  return fallback;
}

function formatCount(value: number | null): string | null {
  if (value === null || !Number.isFinite(value)) return null;
  return new Intl.NumberFormat('zh-CN', {
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(value);
}

function formatDate(value: string | null): string | null {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleDateString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  });
}

function AvailabilityRow({
  row,
  selected,
  onSelect,
}: {
  row: ImageAvailabilitySource;
  selected: boolean;
  onSelect: () => void;
}) {
  const badge =
    row.status === 'available'
      ? { label: '可用', variant: 'success' as const }
      : row.status === 'unavailable'
        ? { label: '不可用', variant: 'destructive' as const }
        : { label: '检测失败', variant: 'warning' as const };

  return (
    <div
      data-availability-id={row.id}
      className={cn(
        'flex flex-col gap-1 rounded-md border bg-background/60 px-2.5 py-2 text-xs transition-colors',
        selected && 'border-primary bg-primary/5 ring-1 ring-primary/25',
      )}
    >
      <div className="flex items-center gap-1.5">
        <span className="min-w-0 flex-1 truncate font-medium" title={row.name}>
          {row.name}
        </span>
        <Badge variant="outline" className="h-4 shrink-0 px-1.5 text-[10px]">
          {row.kind === 'upstream' ? '上游' : '镜像站'}
        </Badge>
        {row.auto_select === false ? (
          <Badge variant="outline" className="h-4 shrink-0 px-1.5 text-[10px]">
            手动
          </Badge>
        ) : null}
        <Badge variant={badge.variant} className="h-4 shrink-0 px-1.5 text-[10px]">
          {badge.label}
        </Badge>
      </div>
      <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
        <code className="min-w-0 truncate font-mono" title={row.image}>
          {row.registry}
        </code>
        {row.available === true && row.latency_ms !== null ? (
          <span className="shrink-0 tabular-nums">{row.latency_ms} ms</span>
        ) : null}
      </div>
      <div className="flex justify-end">
        <Button
          type="button"
          size="xs"
          variant={selected ? 'default' : 'outline'}
          className="h-6 px-2 text-[11px]"
          disabled={row.available !== true}
          onClick={onSelect}
        >
          {selected ? <CheckIcon /> : null}
          {selected ? '已选用' : '选用此源'}
        </Button>
      </div>
    </div>
  );
}

function ResultCard({
  item,
  source,
  active,
  onSelect,
  layout = 'dialog',
}: {
  item: ImageSearchItem;
  source?: ImageSourceInfo;
  active: boolean;
  onSelect: () => void;
  layout?: 'dialog' | 'page';
}) {
  const pulls = formatCount(item.pulls);
  const stars = formatCount(item.stars);
  const updated = formatDate(item.updated_at);
  if (layout === 'page') {
    return (
      <article
        className={cn('result-card image-result-card', active && 'is-selected')}
        style={
          active
            ? {
                borderColor: 'var(--artifact-primary)',
                background: 'var(--artifact-primary-soft)',
                boxShadow: '0 0 0 1px var(--artifact-primary-line)',
              }
            : undefined
        }
      >
        <button
          type="button"
          data-image-ref={item.reference}
          aria-pressed={active}
          onClick={onSelect}
          className="flex w-full min-w-0 flex-1 flex-col gap-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
        >
          <div className="result-top">
            <span className="bundle-icon">
              <PackageIcon size={15} />
            </span>
            <div className="result-title">
              <div className="result-name" title={item.name}>{item.name}</div>
              <div className="result-repo" title={item.reference}>{item.reference}</div>
            </div>
            {item.official ? (
              <Badge variant="success" className="h-4 shrink-0 px-1.5 text-[10px]">
                官方
              </Badge>
            ) : null}
          </div>
          {item.description ? (
            <p className="result-desc line-clamp-2">{item.description}</p>
          ) : null}
          <div className="result-stats">
            {pulls ? (
              <span>
                <DownloadIcon className="size-3" />
                {pulls} 次拉取
              </span>
            ) : null}
            {stars ? (
              <span>
                <StarIcon className="size-3" />
                {stars}
              </span>
            ) : null}
            {updated ? <span>更新于 {updated}</span> : null}
          </div>
        </button>
        <div className="result-actions flex-wrap">
          <span className="result-provider">
            <Badge variant="outline" className="h-4 px-1.5 text-[10px] font-normal">
              <ImageSourceIcon source={source} sourceId={item.source} registry={item.registry} name={item.source_name} className="size-3" />
              {item.source_name}
            </Badge>
            {item.latest_tag ? (
              <span className="text-[10px] text-muted-foreground">最新 {item.latest_tag}</span>
            ) : null}
          </span>
          {item.url ? (
            <a
              href={item.url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-[10px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
              onClick={(event) => event.stopPropagation()}
            >
              上游页面
              <ExternalLinkIcon className="size-3" />
            </a>
          ) : null}
        </div>
      </article>
    );
  }
  return (
    <div
      className={cn(
        'rounded-lg border bg-background/60 transition-colors hover:border-primary/40 hover:bg-secondary',
        active && 'border-primary bg-primary/5 ring-1 ring-primary/25',
      )}
    >
      <button
        type="button"
        data-image-ref={item.reference}
        aria-pressed={active}
        onClick={onSelect}
        className="block w-full rounded-lg p-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
      >
        <div className="flex flex-wrap items-center gap-1.5">
          <PackageIcon className="size-4 shrink-0 text-muted-foreground" />
          <span className="min-w-0 flex-1 truncate font-mono text-sm font-semibold">
            {item.name}
          </span>
          {item.official ? (
            <Badge variant="success" className="shrink-0">
              官方
            </Badge>
          ) : null}
          <Badge variant="outline" className="shrink-0 font-normal">
            <ImageSourceIcon source={source} sourceId={item.source} registry={item.registry} name={item.source_name} className="size-3" />
            {item.source_name}
          </Badge>
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
          <span className="min-w-0 truncate font-mono">{item.reference}</span>
          {item.latest_tag ? (
            <span className="shrink-0 text-[11px]">最新标签 {item.latest_tag}</span>
          ) : null}
        </div>
        {item.description ? (
          <p className="mt-1.5 line-clamp-2 text-xs leading-5 text-muted-foreground">
            {item.description}
          </p>
        ) : null}
        <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
          {pulls ? (
            <span className="inline-flex items-center gap-1">
              <DownloadIcon className="size-3" />
              {pulls} 次拉取
            </span>
          ) : null}
          {stars ? (
            <span className="inline-flex items-center gap-1">
              <StarIcon className="size-3" />
              {stars}
            </span>
          ) : null}
          {updated ? <span>更新于 {updated}</span> : null}
        </div>
      </button>
      {item.url ? (
        <div className="-mt-1 flex justify-end px-3 pb-2">
          <a
            href={item.url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-[11px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
            onClick={(event) => event.stopPropagation()}
          >
            查看上游页面
            <ExternalLinkIcon className="size-3" />
          </a>
        </div>
      ) : null}
    </div>
  );
}

export function ImageSearchPanel({
  onPick,
  externalQuery,
  hideSearchBar = false,
  layout = 'dialog',
  enableExport = false,
  exportDisabled = false,
  onExport,
  onQueryChange,
}: {
  onPick: (image: string) => void;
  /** When defined, the parent's search input drives this panel. */
  externalQuery?: string;
  /** Embedded mode: hide the internal query bar (quick searches stay available). */
  hideSearchBar?: boolean;
  /** Embedded page mode: update the parent's top search input when a quick query is clicked. */
  onQueryChange?: (query: string) => void;
  /** `page` uses natural document flow and compact result cards; the default keeps the upstream task-dialog layout. */
  layout?: 'dialog' | 'page';
  /** Show the offline export section after an image is selected (ImagesPage only). */
  enableExport?: boolean;
  exportDisabled?: boolean;
  /** Called after an offline export task is created successfully. */
  onExport?: (result: { task: SyncTask; bundle_name: string; image: string }) => void;
}) {
  const sourcesQuery = useImageSources();
  const [input, setInput] = useState('');
  const [queryError, setQueryError] = useState<string | null>(null);
  const [submittedQuery, setSubmittedQuery] = useState<string | null>(null);
  const [resultSource, setResultSource] = useState('all');
  const [selected, setSelected] = useState<ImageSearchItem | null>(null);
  const [tag, setTag] = useState('latest');
  const [tagFilter, setTagFilter] = useState('');
  const [chosenSourceId, setChosenSourceId] = useState<string | null>(null);
  const [platforms, setPlatforms] = useState<string[]>([]);
  const [selectedPlatform, setSelectedPlatform] = useState(ALL_PLATFORMS);
  const [platformsError, setPlatformsError] = useState('');
  const [platformNotice, setPlatformNotice] = useState('');
  const [inspectingPlatforms, setInspectingPlatforms] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState('');
  const [tlsVerify, setTlsVerify] = useState(true);
  const checkRequestRef = useRef(0);
  const platformRequestRef = useRef(0);
  const autoTagAppliedRef = useRef<string | null>(null);
  const autoTagPreferredRef = useRef<string | null>(null);
  const autoCheckKeyRef = useRef<string | null>(null);
  const autoInspectKeyRef = useRef<string | null>(null);
  const tagEditedRef = useRef(false);
  const setupBodyRef = useRef<HTMLDivElement | null>(null);
  const availabilityRef = useRef<HTMLDivElement | null>(null);
  const runSearchRef = useRef<(rawQuery?: string) => void>(() => {});

  const searchQuery = useImageSearch(
    submittedQuery
      ? {
          q: submittedQuery,
          page: 1,
          pageSize: RESULT_BATCH_SIZE,
          dedupe: false,
        }
      : null,
  );
  const tagsQuery = useImageTags(selected?.reference ?? null);
  const checkMutation = useImageAvailability();
  const registryTlsQuery = useRegistryTlsDefaults(enableExport || onExport !== undefined);

  const sources = sourcesQuery.data?.sources ?? [];
  const sourceById = useMemo(() => new Map(sources.map((source) => [source.id, source])), [sources]);
  const searchData = searchQuery.data;
  const results = searchData?.results ?? [];
  const allResults = useMemo(() => {
    const seen = new Set<string>();
    return results.filter((item) => {
      if (seen.has(item.reference)) return false;
      seen.add(item.reference);
      return true;
    });
  }, [results]);
  const sourceTabs = useMemo(() => {
    const counts = new Map<string, { id: string; name: string; count: number }>();
    for (const item of results) {
      const existing = counts.get(item.source);
      if (existing) {
        existing.count += 1;
      } else {
        counts.set(item.source, {
          id: item.source,
          name: item.source_name,
          count: 1,
        });
      }
    }
    // Keep the provider ordering from the API for the sources that actually
    // contributed results. Each tab keeps its own provider bucket; only the
    // "all sources" tab is deduplicated.
    const ordered: { id: string; name: string; count: number }[] = [];
    for (const status of searchData?.sources ?? []) {
      const entry = counts.get(status.id);
      if (entry) {
        ordered.push(entry);
        counts.delete(status.id);
      }
    }
    for (const entry of counts.values()) ordered.push(entry);
    return [{ id: 'all', name: '全部来源', count: allResults.length }, ...ordered];
  }, [allResults.length, results, searchData]);
  const activeSource = sourceTabs.some((tab) => tab.id === resultSource)
    ? resultSource
    : 'all';
  const visibleResults = useMemo(
    () =>
      activeSource === 'all'
        ? allResults
        : results.filter((item) => item.source === activeSource),
    [results, allResults, activeSource],
  );
  const isTagValid = TAG_RE.test(tag.trim());
  const allTags = tagsQuery.data?.tags ?? [];
  const visibleTags = tagFilter.trim()
    ? allTags.filter((option) =>
        option.toLowerCase().includes(tagFilter.trim().toLowerCase()),
      )
    : allTags;
  const selectedAvailability =
    chosenSourceId && checkMutation.data
      ? checkMutation.data.results.find(
          (row) => row.id === chosenSourceId && row.available === true,
        ) ?? null
      : null;
  const effectiveImage = selected
    ? selectedAvailability?.image ?? `${selected.reference}:${tag.trim()}`
    : '';
  const availableMirrors = (checkMutation.data?.results ?? []).filter((row) => row.available === true);
  const exportSourceValue = selectedAvailability?.id ?? UPSTREAM_SOURCE;
  const canPick = !!selected && isTagValid;
  const exportAvailable = enableExport || onExport !== undefined;

  // Default the TLS switch per effective image/registry; the user can still
  // override it for the current selection (e.g. a public host with a private CA).
  useEffect(() => {
    if (!selected) return;
    const configured = registryTlsQuery.data ?? {};
    setTlsVerify(defaultTlsVerifyForImage(effectiveImage, configured));
  }, [effectiveImage, registryTlsQuery.data, selected]);

  function clearSelection() {
    checkRequestRef.current += 1;
    setSelected(null);
    setChosenSourceId(null);
    setTag('latest');
    setTagFilter('');
    autoTagAppliedRef.current = null;
    autoTagPreferredRef.current = null;
    autoCheckKeyRef.current = null;
    autoInspectKeyRef.current = null;
    tagEditedRef.current = false;
    checkMutation.reset();
  }

  function runSearch(rawQuery?: string) {
    const text = (rawQuery ?? input).trim();
    if (!text) {
      setQueryError('请输入镜像名、组织名或仓库关键词');
      return;
    }
    setQueryError(null);
    setInput(text);
    setResultSource('all');
    clearSelection();
    if (text === submittedQuery) {
      void searchQuery.refetch();
      return;
    }
    setSubmittedQuery(text);
  }
  runSearchRef.current = runSearch;

  function selectItem(item: ImageSearchItem) {
    checkRequestRef.current += 1;
    setSelected(item);
    setChosenSourceId(null);
    setTag(item.latest_tag ?? 'latest');
    setTagFilter('');
    autoTagAppliedRef.current = null;
    autoTagPreferredRef.current = null;
    autoCheckKeyRef.current = null;
    autoInspectKeyRef.current = null;
    tagEditedRef.current = false;
    checkMutation.reset();
  }

  function updateTag(nextTag: string, options?: { user?: boolean }) {
    if (options?.user) tagEditedRef.current = true;
    checkRequestRef.current += 1;
    autoCheckKeyRef.current = null;
    autoInspectKeyRef.current = null;
    setTag(nextTag);
    setChosenSourceId(null);
    checkMutation.reset();
  }

  // Once tags arrive for a newly selected repository, default to its known
  // latest tag (or "latest" / the first available tag) exactly once.
  useEffect(() => {
    if (!selected || !tagsQuery.data) return;
    if (autoTagAppliedRef.current === selected.reference) return;
    autoTagAppliedRef.current = selected.reference;
    if (tagEditedRef.current) return;
    const tags = tagsQuery.data.tags;
    const preferred =
      selected.latest_tag && tags.includes(selected.latest_tag)
        ? selected.latest_tag
        : tags.includes('latest')
          ? 'latest'
          : tags[0] ?? selected.latest_tag ?? 'latest';
    autoTagPreferredRef.current = preferred;
    // Keep the current tag (and any in-flight availability probe for it)
    // when the auto-selected default already matches it.
    if (preferred !== tag.trim()) updateTag(preferred);
    // updateTag / selected.latest_tag are intentionally read from this render;
    // the ref above gates the one-time application per selected reference.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tagsQuery.data, selected, tag]);

  // Once a repository and a valid tag are selected, probe the available
  // sources automatically. Debounce manual tag typing so intermediate input
  // values do not fire a request per keystroke. Waiting for the tag list also
  // prevents probing a provisional "latest" before the preferred tag arrives.
  useEffect(() => {
    if (!selected || !isTagValid) return;
    if (tagsQuery.isFetching) return;
    if (tagsQuery.data && !tagEditedRef.current) {
      const preferred = autoTagPreferredRef.current;
      if (preferred && tag.trim() !== preferred) return;
    }
    const key = `${selected.reference}:${tag.trim()}`;
    if (autoCheckKeyRef.current === key) return;
    const timer = window.setTimeout(() => {
      if (autoCheckKeyRef.current === key) return;
      handleCheckAvailability();
    }, 450);
    return () => window.clearTimeout(timer);
    // handleCheckAvailability is defined from this render's selected/tag; the
    // key and debounce above gate automatic execution to one request per tag.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, tag, isTagValid, tagsQuery.isFetching, tagsQuery.data]);

  // New selections start at the top of the setup panel; once a probe finishes,
  // bring the availability list into view inside the panel's own scroll area.
  useEffect(() => {
    setupBodyRef.current?.scrollTo({ top: 0 });
  }, [selected?.reference]);

  useEffect(() => {
    if (!checkMutation.data) return;
    const frame = requestAnimationFrame(() => {
      const body = setupBodyRef.current;
      if (!body) return;
      const target = availabilityRef.current;
      if (target) {
        const offset =
          target.getBoundingClientRect().top - body.getBoundingClientRect().top + body.scrollTop;
        body.scrollTo({ top: Math.max(0, offset - 6), behavior: 'smooth' });
      } else {
        body.scrollTo({ top: body.scrollHeight, behavior: 'smooth' });
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [checkMutation.data]);

  function handleCheckAvailability() {
    if (!selected || !isTagValid) return;
    const reference = selected.reference;
    const currentTag = tag.trim();
    autoCheckKeyRef.current = `${reference}:${currentTag}`;
    const requestId = ++checkRequestRef.current;
    setChosenSourceId(null);
    checkMutation.mutate(
      { reference, tag: currentTag },
      {
        onSuccess: (data) => {
          if (checkRequestRef.current !== requestId) return;
          const best = data.results
            .filter((row) => row.available === true && row.auto_select !== false)
            .sort(
              (left, right) =>
                (left.latency_ms ?? UNKNOWN_LATENCY) -
                (right.latency_ms ?? UNKNOWN_LATENCY),
            )[0];
          setChosenSourceId(best?.id ?? null);
        },
      },
    );
  }

  // Architecture probe results belong to the effective image (selected repo +
  // tag + chosen source). Any change invalidates the previous platform list.
  useEffect(() => {
    platformRequestRef.current += 1;
    autoInspectKeyRef.current = null;
    setPlatforms([]);
    setSelectedPlatform(ALL_PLATFORMS);
    setPlatformsError('');
    setPlatformNotice('');
    setExportError('');
    setInspectingPlatforms(false);
  }, [effectiveImage, tlsVerify]);

  // Architecture probing follows the selected tag and the chosen source.
  // Wait for the source probe to settle so we inspect the effective mirror
  // (or the upstream reference when no mirror is available), then re-run
  // automatically whenever the user switches the source.
  useEffect(() => {
    if (!exportAvailable || !selected || !isTagValid) return;
    if (inspectingPlatforms || checkMutation.isPending) return;
    if (!checkMutation.data && !checkMutation.isError) return;
    const inspectKey = `${effectiveImage}|tls=${tlsVerify ? '1' : '0'}`;
    if (!effectiveImage || autoInspectKeyRef.current === inspectKey) return;
    autoInspectKeyRef.current = inspectKey;
    void handleInspectPlatforms();
    // handleInspectPlatforms and effectiveImage are intentionally read from
    // this render; the ref above prevents duplicate auto inspections.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    exportAvailable,
    selected,
    isTagValid,
    inspectingPlatforms,
    checkMutation.isPending,
    checkMutation.data,
    checkMutation.isError,
    effectiveImage,
    tlsVerify,
  ]);

  async function handleInspectPlatforms() {
    if (!selected || !isTagValid || inspectingPlatforms) return;
    const requestId = ++platformRequestRef.current;
    setInspectingPlatforms(true);
    setPlatformsError('');
    setPlatformNotice('');
    setExportError('');
    try {
      const data = await apiClient.inspectImagePlatforms(effectiveImage, tlsVerify);
      if (platformRequestRef.current !== requestId) return;
      const nextPlatforms = Array.isArray(data.platforms)
        ? Array.from(new Set(data.platforms.filter(Boolean)))
        : [];
      setPlatforms(nextPlatforms);
      setSelectedPlatform(ALL_PLATFORMS);
      if (nextPlatforms.length === 0) {
        setPlatformNotice('未探测到可单独选择的架构，将按全部架构（未指定）导出。');
      }
    } catch (error) {
      if (platformRequestRef.current !== requestId) return;
      setPlatforms([]);
      setSelectedPlatform(ALL_PLATFORMS);
      const message = errorMessage(error, '请确认镜像引用有效，且后端已安装 skopeo。');
      setPlatformsError(`架构探测失败：${message}`);
      toast.error(`架构探测失败：${message}`);
    } finally {
      if (platformRequestRef.current === requestId) setInspectingPlatforms(false);
    }
  }

  async function handleExportBundle() {
    if (!selected || !isTagValid || exporting || inspectingPlatforms) return;
    if (exportDisabled) {
    setExportError('离线包存储目录未配置，暂不能导出。');
      return;
    }
    const image = effectiveImage;
    const platform = selectedPlatform === ALL_PLATFORMS ? null : selectedPlatform;
    setExporting(true);
    setExportError('');
    try {
      const result = await apiClient.exportImageBundle({
        source_image: image,
        platform,
        tls_verify: tlsVerify,
      });
      toast.success(
        `已创建离线镜像包导出任务 #${result.task.id}（${result.bundle_name}），可在「本地镜像包」查看进度`,
      );
      onExport?.({ task: result.task, bundle_name: result.bundle_name, image });
    } catch (error) {
      const message = errorMessage(error, '创建离线镜像包导出任务失败。');
      setExportError(`导出失败：${message}`);
      toast.error(`导出离线镜像包失败：${message}`);
    } finally {
      setExporting(false);
    }
  }

  // External search mode: keep the local input in sync, but let the top-level
  // query drive search. Effects depend on externalQuery only, so setInput /
  // setSubmittedQuery in runSearch cannot feed back into another search.
  useEffect(() => {
    if (externalQuery === undefined) return;
    setInput(externalQuery);
    setQueryError(null);
  }, [externalQuery]);

  useEffect(() => {
    if (externalQuery === undefined) return;
    const text = externalQuery.trim();
    if (!text) {
      setQueryError(null);
      setResultSource('all');
      setSubmittedQuery(null);
      clearSelection();
      return;
    }
    const timer = window.setTimeout(() => {
      runSearchRef.current(text);
    }, EXTERNAL_SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
    // clearSelection is a component-scoped reset helper; its setters/refs are
    // stable, and this effect must only rerun when the external query changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [externalQuery]);

  if (sourcesQuery.isLoading) {
    return (
      <div className="space-y-3 py-2" aria-label="加载镜像搜索配置">
        <Skeleton className="h-10 w-full bg-secondary" />
        <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_18rem]">
          <Skeleton className="h-56 w-full bg-secondary" />
          <Skeleton className="h-56 w-full bg-secondary" />
        </div>
      </div>
    );
  }

  if (sourcesQuery.isError) {
    return (
      <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed px-4 py-8 text-center">
        <PackageIcon className="size-6 text-muted-foreground/60" />
        <div className="text-sm font-medium">镜像搜索暂时不可用</div>
        <p className="text-xs text-muted-foreground">请稍后重试。</p>
        <Button type="button" size="sm" variant="outline" onClick={() => void sourcesQuery.refetch()}>
          <RefreshCwIcon />
          重试
        </Button>
      </div>
    );
  }

  if (sourcesQuery.data?.enabled === false) {
    return (
      <div className="rounded-lg border border-dashed px-4 py-8 text-center text-sm text-muted-foreground">
        当前实例已关闭镜像搜索（IMAGE_SEARCH_ENABLED=false）。
      </div>
    );
  }

  if (sourcesQuery.data?.enabled === true && sources.length === 0) {
    return (
      <div className="rounded-lg border border-dashed px-4 py-8 text-center text-sm leading-6 text-muted-foreground">
        <PackageIcon className="mx-auto mb-2 size-7 text-muted-foreground/60" />
        <div className="font-medium text-foreground">未配置可用的镜像搜索来源</div>
        <p className="mx-auto mt-1 max-w-lg text-xs leading-5">
          当前实例可能关闭了公网来源（IMAGE_SEARCH_PUBLIC_SOURCES=false）。请管理员在
          IMAGE_SEARCH_MIRRORS 的 Docker Hub 镜像站条目中开启 search，或通过
          IMAGE_SEARCH_REGISTRIES 配置内网 Registry v2 目录。
        </p>
      </div>
    );
  }

  const hasSearched = !!submittedQuery;
  const isInitialLoading = searchQuery.isLoading && !searchData;
  const allFailed =
    hasSearched &&
    !searchQuery.isFetching &&
    !searchQuery.isError &&
    !!searchData &&
    searchData.sources.length > 0 &&
    searchData.sources.every((status) => status.status === 'error');

  const embedded = externalQuery !== undefined || hideSearchBar;
  const isPage = layout === 'page';

  return (
    <div className="flex flex-col gap-3">
      {!hideSearchBar ? (
        <>
          <div className="flex flex-col gap-2 sm:flex-row">
            <div className="relative min-w-0 flex-1">
              <SearchIcon className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                id="image-search-query"
                type="search"
                aria-label="搜索镜像仓库"
                placeholder="搜索镜像仓库，如 nginx；GHCR 支持 owner:astral-sh"
                value={input}
                onChange={(event) => {
                  setInput(event.target.value);
                  if (queryError) setQueryError(null);
                }}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    event.preventDefault();
                    runSearch();
                  }
                }}
                className="h-10 pl-9"
                aria-invalid={!!queryError}
              />
            </div>
            <Button type="button" className="h-10 shrink-0 px-4" onClick={() => runSearch()}>
              <SearchIcon />
              搜索
            </Button>
          </div>
          {queryError ? (
            <p role="alert" className="text-xs font-medium text-destructive">
              {queryError}
            </p>
          ) : null}
        </>
      ) : null}

      <div
        className={cn(
          'grid gap-3',
          isPage
            ? selected
              ? 'items-start lg:grid-cols-[minmax(0,1fr)_21rem] xl:grid-cols-[minmax(0,1fr)_23rem]'
              : 'grid-cols-1'
            : 'min-h-0 md:h-[min(60vh,38rem)] md:grid-cols-[minmax(0,1fr)_19rem]',
        )}
      >
        <div
          data-testid="image-search-results-column"
          className="flex min-h-0 min-w-0 flex-col gap-2"
        >
          {hasSearched && searchData && results.length > 0 ? (
            <Tabs value={activeSource} onValueChange={setResultSource} className="gap-0">
              <TabsList
                aria-label="搜索结果来源"
                className="flex h-auto w-fit flex-wrap items-center justify-start gap-1.5 rounded-none bg-transparent p-0"
              >
                {sourceTabs.map((tab) => {
                  const active = activeSource === tab.id;
                  return (
                    <TabsTrigger
                      key={tab.id}
                      value={tab.id}
                      className={cn(
                        'h-7 flex-none gap-1.5 rounded-md border px-2.5 text-xs font-medium shadow-none after:hidden',
                        active
                          ? 'border-primary bg-primary text-primary-foreground data-active:bg-primary data-active:text-primary-foreground'
                          : 'border-border bg-background text-muted-foreground hover:bg-secondary hover:text-foreground data-active:bg-primary data-active:text-primary-foreground',
                      )}
                    >
                      {tab.id === 'all' ? (
                        <LayersIcon className="size-3.5 shrink-0" aria-hidden="true" />
                      ) : (
                        <ImageSourceIcon source={sourceById.get(tab.id)} sourceId={tab.id} name={tab.name} />
                      )}
                      {tab.name}
                      <span
                        className={cn(
                          'rounded px-1 font-mono text-[10px] leading-4 tabular-nums',
                          active
                            ? 'bg-primary-foreground/15'
                            : 'bg-secondary text-muted-foreground',
                        )}
                      >
                        {tab.count}
                      </span>
                    </TabsTrigger>
                  );
                })}
                <span className="ml-auto text-[11px] text-muted-foreground">
                  共 {visibleResults.length} 条
                </span>
              </TabsList>
            </Tabs>
          ) : null}

          {isInitialLoading ? (
            <div
              className={cn(
                isPage ? 'grid gap-2 sm:grid-cols-2' : 'min-h-0 flex-1 space-y-2 overflow-y-auto',
              )}
              aria-label="正在搜索镜像"
            >
              {[0, 1, 2].map((index) => (
                <div key={index} className="rounded-lg border p-3">
                  <Skeleton className="h-4 w-2/5 bg-secondary" />
                  <Skeleton className="mt-2 h-3 w-3/4 bg-secondary" />
                  <Skeleton className="mt-2 h-3 w-11/12 bg-secondary" />
                </div>
              ))}
            </div>
          ) : searchQuery.isError ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 rounded-lg border border-dashed px-4 py-10 text-center">
              <PackageIcon className="size-6 text-muted-foreground/60" />
              <div className="text-sm font-medium">搜索暂时不可用</div>
              <p className="max-w-md text-xs leading-5 text-muted-foreground">
                请稍后重试，或切换其他来源再试。
              </p>
              <Button type="button" size="sm" variant="outline" onClick={() => void searchQuery.refetch()}>
                <RefreshCwIcon />
                重新搜索
              </Button>
            </div>
          ) : hasSearched && allFailed ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 rounded-lg border border-dashed px-4 py-10 text-center">
              <PackageIcon className="size-6 text-muted-foreground/60" />
              <div className="text-sm font-medium">暂时没有可用的搜索结果</div>
              <p className="max-w-md text-xs leading-5 text-muted-foreground">
                搜索来源暂时不可用，请稍后重试或切换其他来源。
              </p>
              <Button type="button" size="sm" variant="outline" onClick={() => void searchQuery.refetch()}>
                <RefreshCwIcon />
                重试
              </Button>
            </div>
          ) : hasSearched && results.length === 0 && !searchQuery.isFetching ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-4 py-10 text-center">
              <PackageIcon className="size-7 text-muted-foreground/60" />
              <div className="text-sm font-medium">没有找到匹配的镜像</div>
              <p className="max-w-md text-xs leading-5 text-muted-foreground">
                换个更短的关键词，或切换到其他来源重试。GHCR 可尝试{' '}
                <code className="rounded bg-secondary px-1">owner:组织名 镜像名</code>。
              </p>
            </div>
          ) : hasSearched ? (
            <div
              className={cn(
                isPage
                  ? 'results'
                  : 'flex max-h-[48vh] min-h-0 flex-1 flex-col gap-2 overflow-y-auto overscroll-contain pr-1 md:max-h-none',
                searchQuery.isFetching && 'opacity-60',
              )}
            >
              {visibleResults.map((item) => (
                <ResultCard
                  key={`${item.source}:${item.reference}`}
                  item={item}
                  source={sourceById.get(item.source)}
                  layout={layout}
                  active={
                    selected?.source === item.source &&
                    selected.reference === item.reference
                  }
                  onSelect={() => selectItem(item)}
                />
              ))}
            </div>
          ) : (
            <div className="flex min-h-[220px] flex-1 flex-col items-center justify-center rounded-lg border border-dashed px-4 py-10 text-center">
              <PackageIcon className="size-8 text-muted-foreground/60" aria-hidden="true" />
              <div className="mt-2 text-sm font-medium">
                {hideSearchBar ? '搜索镜像' : '搜索公共镜像目录'}
              </div>
              <p className="mt-1 max-w-md text-xs leading-5 text-muted-foreground">输入镜像名或组织名，例如 nginx、pytorch。</p>
              <div className="mt-4 flex flex-wrap justify-center gap-1.5">
                {QUICK_QUERIES.map((quick) => (
                  <Button
                    key={quick}
                    type="button"
                    variant="outline"
                    size="xs"
                    title={`搜索 ${quick}`}
                    onClick={() => {
                      if (onQueryChange && externalQuery !== undefined) onQueryChange(quick);
                      else runSearch(quick);
                    }}
                  >
                    {quick}
                  </Button>
                ))}
              </div>
            </div>
          )}
        </div>

        {!isPage || selected ? (
          <aside
            data-testid="image-search-setup-column"
            className={cn(
              'flex min-w-0 flex-col gap-3',
              isPage
                ? 'order-first self-start rounded-xl border bg-card p-3.5 shadow-sm lg:order-none'
                : 'min-h-0 rounded-lg border bg-secondary/40 p-3',
            )}
          >
            <div className="flex shrink-0 items-center gap-1.5 text-sm font-semibold">
              <ArrowRightIcon className="size-4 text-primary" />
              {isPage ? '同步设置' : '准备同步'}
            </div>
          {!selected ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-2 rounded-md border border-dashed bg-background/50 px-3 py-8 text-center">
              <PackageIcon className="size-6 text-muted-foreground/60" />
              <p className="text-xs leading-5 text-muted-foreground">
                从左侧选择镜像仓库
                <br />
                再选择标签与可用镜像源
              </p>
            </div>
          ) : (
            <>
              <div
                ref={setupBodyRef}
                className={cn(
                  'flex flex-col gap-3',
                  !isPage && 'min-h-0 flex-1 overflow-y-auto overscroll-contain pr-1',
                )}
              >
              <div className="space-y-1">
                <div className="text-[11px] text-muted-foreground">
                  已选镜像
                </div>
                <code className="block break-all rounded-md bg-background px-2 py-1.5 font-mono text-xs">
                  {selected.reference}
                </code>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge variant="outline" className="font-normal">
                    <ImageSourceIcon source={sourceById.get(selected.source)} sourceId={selected.source} registry={selected.registry} name={selected.source_name} />
                    {selected.source_name}
                  </Badge>
                  {selected.official ? (
                    <Badge variant="success" className="font-normal">
                      官方
                    </Badge>
                  ) : null}
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <Label htmlFor="image-search-tag">标签</Label>
                  {tagsQuery.data ? (
                    <span className="text-[11px] tabular-nums text-muted-foreground">
                      共 {allTags.length} 个已加载
                    </span>
                  ) : null}
                </div>
                <Input
                  id="image-search-tag"
                  value={tag}
                  onChange={(event) => updateTag(event.target.value, { user: true })}
                  placeholder="latest"
                  aria-invalid={!isTagValid}
                  autoComplete="off"
                  className="h-9 font-mono"
                />
                {!isTagValid ? (
                  <p className="text-[11px] font-medium text-destructive">
                    标签只能包含字母、数字、_、.、-，且以字母、数字或 _ 开头。
                  </p>
                ) : tagsQuery.isLoading ? (
                  <p className="flex items-center gap-1 text-[11px] text-muted-foreground">
                    <LoaderCircleIcon className="size-3 animate-spin" />
                    正在加载标签列表…
                  </p>
                ) : tagsQuery.isError ? (
                  <p className="text-[11px] leading-4 text-muted-foreground">
                    标签列表暂时无法获取，可直接手动输入标签。
                  </p>
                ) : tagsQuery.data ? (
                  tagsQuery.data.truncated ? (
                    <p className="text-[11px] leading-4 text-warning">
                      已达单次安全上限，仅加载前 {allTags.length} 个标签（
                      {tagsQuery.data.source.name}）；仍可在上方手动输入其它标签。
                    </p>
                  ) : (
                    <p className="text-[11px] leading-4 text-muted-foreground">
                      已加载全部 {allTags.length} 个标签（{tagsQuery.data.source.name}）
                    </p>
                  )
                ) : null}
                {allTags.length > 0 ? (
                  <div className="space-y-1.5 rounded-md border bg-background/60 p-2">
                    <div className="relative">
                      <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
                      <Input
                        id="image-search-tag-filter"
                        type="search"
                        aria-label="筛选已加载标签"
                        placeholder="筛选已加载的全部标签…"
                        value={tagFilter}
                        onChange={(event) => setTagFilter(event.target.value)}
                        autoComplete="off"
                        className="h-8 bg-background pl-8 text-xs"
                      />
                    </div>
                    <div
                      role="listbox"
                      aria-label="已加载标签列表"
                      className="flex max-h-28 flex-wrap content-start gap-1 overflow-y-auto pr-1"
                    >
                      {visibleTags.length > 0 ? (
                        visibleTags.map((option) => (
                          <button
                            key={option}
                            type="button"
                            role="option"
                            aria-selected={tag === option}
                            data-tag-value={option}
                            title={option}
                            onClick={() => updateTag(option, { user: true })}
                            className={cn(
                              'h-6 max-w-full truncate rounded-md border px-2 font-mono text-[11px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                              tag === option
                                ? 'border-primary bg-primary text-primary-foreground'
                                 : 'border-border bg-background hover:bg-secondary',
                            )}
                          >
                            {option}
                          </button>
                        ))
                      ) : (
                        <p className="w-full py-2 text-center text-[11px] text-muted-foreground">
                          没有匹配“{tagFilter.trim()}”的已加载标签，可直接在上方手动输入或选用。
                        </p>
                      )}
                    </div>
                    {tagFilter.trim() ? (
                      <p className="text-[11px] text-muted-foreground">
                        匹配 {visibleTags.length} / 共 {allTags.length} 个标签
                      </p>
                    ) : null}
                  </div>
                ) : null}
              </div>

              <Button
                type="button"
                variant="outline"
                size="sm"
                className="w-full"
                disabled={!isTagValid || checkMutation.isPending}
                onClick={handleCheckAvailability}
              >
                {checkMutation.isPending ? (
                  <LoaderCircleIcon className="animate-spin" />
                ) : (
                  <RadarIcon />
                )}
                {checkMutation.isPending ? '正在检测镜像源…' : '检测镜像源'}
              </Button>

              {checkMutation.isError ? (
                <p role="alert" className="break-words text-[11px] leading-4 text-destructive">
                  镜像源检测暂时失败，请稍后重试。
                </p>
              ) : null}

              {checkMutation.data ? (
                <div ref={availabilityRef} className="space-y-1.5" aria-live="polite">
                  <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
                    <span>镜像源可用性</span>
                    <span className="font-mono">:{checkMutation.data.tag}</span>
                  </div>
                  {checkMutation.data.results.map((row) => (
                    <AvailabilityRow
                      key={row.id}
                      row={row}
                      selected={chosenSourceId === row.id}
                      onSelect={() => setChosenSourceId(row.id)}
                    />
                  ))}
                  {chosenSourceId ? (
                    <p className="text-[11px] leading-4 text-success">
                      已自动选用延迟最低的可用来源，可点击其他可用源切换。
                    </p>
                  ) : checkMutation.data.results.every((row) => row.available !== true) ? (
                    <p className="text-[11px] leading-4 text-warning">
                      没有检出的可用镜像源；仍可尝试填入上游引用，但同步可能失败。
                    </p>
                  ) : null}
                </div>
                ) : null}
                </div>

                {exportAvailable && selected ? (
                  <div className="space-y-2.5 rounded-lg border border-border/70 bg-background/50 p-2.5">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 text-xs font-medium">
                          <DownloadIcon className="size-3.5 text-primary" />
                          离线导出
                        </div>
                        <p className="mt-0.5 text-[11px] leading-4 text-muted-foreground">可选架构；不选则导出全部。</p>
                      </div>
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="image-export-source" className="text-[11px] text-muted-foreground">导出源</Label>
                      <Select
                        value={exportSourceValue}
                        onValueChange={(value) => setChosenSourceId(value === UPSTREAM_SOURCE ? null : value)}
                        disabled={!isTagValid || inspectingPlatforms || exporting || exportDisabled}
                      >
                        <SelectTrigger id="image-export-source" className="w-full" aria-label="导出源">
                          <SelectValue placeholder="上游引用" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value={UPSTREAM_SOURCE}>上游引用</SelectItem>
                          {availableMirrors.map((row) => (
                            <SelectItem key={row.id} value={row.id}>
                              {row.name} · {row.image}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <p className="text-[11px] leading-4 text-muted-foreground">
                        {selectedAvailability
                          ? `使用 ${selectedAvailability.name}：${effectiveImage}`
                          : availableMirrors.length
                            ? '当前使用上游引用；可切换已检测到的可用镜像源。'
                            : '当前使用上游引用；检测镜像源后可在此切换。'}
                      </p>
                    </div>
                    <div className="flex items-start justify-between gap-2 rounded-md border border-border/70 bg-background/60 p-2">
                      <div className="min-w-0">
                        <Label htmlFor="image-export-tls" className="text-[11px] text-muted-foreground">
                          校验 TLS 证书
                        </Label>
                        <p className="mt-0.5 text-[11px] leading-4 text-muted-foreground">
                          自签/内网 registry 可关闭；关闭后跳过证书校验，仅建议在受信网络使用。
                        </p>
                      </div>
                      <Switch
                        id="image-export-tls"
                        checked={tlsVerify}
                        onCheckedChange={setTlsVerify}
                        disabled={!isTagValid || inspectingPlatforms || exporting || exportDisabled}
                        aria-label="校验 TLS 证书"
                      />
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={!isTagValid || inspectingPlatforms || exporting}
                        onClick={() => void handleInspectPlatforms()}
                      >
                        {inspectingPlatforms ? (
                          <LoaderCircleIcon className="animate-spin" />
                        ) : (
                          <LayersIcon />
                        )}
                        {inspectingPlatforms ? '正在探测…' : '探测架构'}
                      </Button>
                      {platforms.length > 0 ? (
                        <span className="text-[11px] text-muted-foreground">
                          探测到 {platforms.length} 个架构
                        </span>
                      ) : null}
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="image-export-platform" className="text-[11px] text-muted-foreground">
                        导出架构
                      </Label>
                      <Select
                        value={selectedPlatform}
                        onValueChange={setSelectedPlatform}
                        disabled={!isTagValid || inspectingPlatforms || exporting || exportDisabled}
                      >
                        <SelectTrigger
                          id="image-export-platform"
                          className="w-full"
                          aria-label="导出架构"
                        >
                          <SelectValue placeholder="全部架构（未指定）" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value={ALL_PLATFORMS}>全部架构（未指定）</SelectItem>
                          {platforms.map((platform) => (
                            <SelectItem key={platform} value={platform}>
                              {platform}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                    {platformsError ? (
                      <p role="alert" className="break-words text-[11px] leading-4 text-destructive">
                        {platformsError}
                      </p>
                    ) : null}
                    {platformNotice ? (
                      <p role="status" className="text-[11px] leading-4 text-muted-foreground">
                        {platformNotice}
                      </p>
                    ) : null}
                    {exportDisabled ? (
                      <p role="status" className="text-[11px] leading-4 text-warning">
                        离线包存储目录未配置，暂不能导出。
                      </p>
                    ) : null}
                    {exportError ? (
                      <p role="alert" className="break-words text-[11px] leading-4 text-destructive">
                        {exportError}
                      </p>
                    ) : null}
                    <Button
                      type="button"
                      size="sm"
                      className="w-full"
                      disabled={!isTagValid || exporting || inspectingPlatforms || exportDisabled}
                      onClick={() => void handleExportBundle()}
                    >
                      {exporting ? (
                        <LoaderCircleIcon className="animate-spin" />
                      ) : (
                        <DownloadIcon />
                      )}
                      {exporting ? '正在创建导出任务…' : '导出离线包 tar'}
                    </Button>
                  </div>
                ) : null}

                <div className="shrink-0 space-y-2 border-t pt-2.5">
              <div className="space-y-1">
                <div className="text-[11px] text-muted-foreground">
                  {selectedAvailability ? '将使用所选来源' : '将使用上游引用'}
                </div>
                <code
                  data-testid="image-search-result-ref"
                  className="block break-all rounded-md bg-background px-2 py-1.5 font-mono text-[11px] leading-4"
                >
                  {effectiveImage || '—'}
                </code>
              </div>

              <Button
                type="button"
                size="sm"
                className="w-full"
                disabled={!canPick}
                onClick={() => {
                  if (canPick) onPick(effectiveImage);
                }}
              >
                <CheckIcon />
                填入任务表单
              </Button>
              <p className="text-[11px] leading-4 text-muted-foreground">
                {embedded
                  ? exportAvailable
                    ? '填入后可继续填写目标镜像并创建同步任务，或直接使用上方离线导出。'
                    : '填入后可继续填写目标镜像并创建同步任务。'
                  : '填入后可继续调整目标、Cron 与 TLS 选项。'}
              </p>
              </div>
            </>
          )}
          </aside>
        ) : null}
      </div>
    </div>
  );
}
