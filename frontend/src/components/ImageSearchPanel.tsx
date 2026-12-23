/** Image search panel embedded in the new-task dialog.
 *
 * Search catalogs live on upstream providers (Docker Hub / Quay / GHCR /
 * configured registries). Proxy mirrors usually do not expose a search API,
 * so the right-hand panel probes each configured mirror for the chosen tag and
 * lets the user pick whichever source should be used for the sync task.
 */

import { useEffect, useRef, useState } from 'react';
import {
  ArrowRightIcon,
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  DownloadIcon,
  ExternalLinkIcon,
  GlobeIcon,
  InfoIcon,
  LoaderCircleIcon,
  PackageIcon,
  RadarIcon,
  RefreshCwIcon,
  SearchIcon,
  StarIcon,
  TriangleAlertIcon,
} from 'lucide-react';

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
import {
  useImageAvailability,
  useImageSearch,
  useImageSources,
  useImageTags,
} from '@/hooks/useImageSearch';
import { cn } from '@/lib/utils';
import type { ImageAvailabilitySource, ImageSearchItem } from '@/types';

const PAGE_SIZE = 10;
const QUICK_QUERIES = ['nginx', 'redis', 'postgres', 'prometheus', 'grafana', 'ubuntu'];
const TAG_RE = /^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$/;
const UNKNOWN_LATENCY = Number.POSITIVE_INFINITY;

interface SearchCriteria {
  q: string;
  source: string;
  page: number;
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
      {row.error ? (
        <p className="break-words text-[11px] leading-4 text-destructive/90">{row.error}</p>
      ) : null}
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
  active,
  onSelect,
}: {
  item: ImageSearchItem;
  active: boolean;
  onSelect: () => void;
}) {
  const pulls = formatCount(item.pulls);
  const stars = formatCount(item.stars);
  const updated = formatDate(item.updated_at);
  return (
    <div
      className={cn(
        'rounded-lg border bg-background/60 transition-colors hover:border-primary/40 hover:bg-muted/40',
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

export function ImageSearchPanel({ onPick }: { onPick: (image: string) => void }) {
  const sourcesQuery = useImageSources();
  const [input, setInput] = useState('');
  const [source, setSource] = useState('all');
  const [queryError, setQueryError] = useState<string | null>(null);
  const [criteria, setCriteria] = useState<SearchCriteria | null>(null);
  const [selected, setSelected] = useState<ImageSearchItem | null>(null);
  const [tag, setTag] = useState('latest');
  const [tagFilter, setTagFilter] = useState('');
  const [chosenSourceId, setChosenSourceId] = useState<string | null>(null);
  const checkRequestRef = useRef(0);
  const autoTagAppliedRef = useRef<string | null>(null);
  const tagEditedRef = useRef(false);
  const setupBodyRef = useRef<HTMLDivElement | null>(null);
  const availabilityRef = useRef<HTMLDivElement | null>(null);

  const searchQuery = useImageSearch(
    criteria
      ? {
          q: criteria.q,
          source: criteria.source,
          page: criteria.page,
          pageSize: PAGE_SIZE,
        }
      : null,
  );
  const tagsQuery = useImageTags(selected?.reference ?? null);
  const checkMutation = useImageAvailability();

  const sources = sourcesQuery.data?.sources ?? [];
  const searchData = searchQuery.data;
  const results = searchData?.results ?? [];
  const page = criteria?.page ?? 1;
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
  const canPick = !!selected && isTagValid;

  function clearSelection(nextSource?: string) {
    checkRequestRef.current += 1;
    setSelected(null);
    setChosenSourceId(null);
    setTag('latest');
    setTagFilter('');
    autoTagAppliedRef.current = null;
    tagEditedRef.current = false;
    checkMutation.reset();
    if (nextSource !== undefined) setSource(nextSource);
  }

  function runSearch(rawQuery?: string, nextSource?: string, nextPage = 1) {
    const text = (rawQuery ?? input).trim();
    if (!text) {
      setQueryError('请输入镜像名、组织名或仓库关键词');
      return;
    }
    setQueryError(null);
    setInput(text);
    setCriteria({ q: text, source: nextSource ?? source, page: nextPage });
    clearSelection(nextSource);
  }

  function selectItem(item: ImageSearchItem) {
    checkRequestRef.current += 1;
    setSelected(item);
    setChosenSourceId(null);
    setTag(item.latest_tag ?? 'latest');
    setTagFilter('');
    autoTagAppliedRef.current = null;
    tagEditedRef.current = false;
    checkMutation.reset();
  }

  function updateTag(nextTag: string, options?: { user?: boolean }) {
    if (options?.user) tagEditedRef.current = true;
    checkRequestRef.current += 1;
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
    // Keep the current tag (and any in-flight availability probe for it)
    // when the auto-selected default already matches it.
    if (preferred !== tag.trim()) updateTag(preferred);
    // updateTag / selected.latest_tag are intentionally read from this render;
    // the ref above gates the one-time application per selected reference.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tagsQuery.data, selected, tag]);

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
    const requestId = ++checkRequestRef.current;
    setChosenSourceId(null);
    checkMutation.mutate(
      { reference, tag: currentTag },
      {
        onSuccess: (data) => {
          if (checkRequestRef.current !== requestId) return;
          const best = data.results
            .filter((row) => row.available === true)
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

  if (sourcesQuery.isLoading) {
    return (
      <div className="space-y-3 py-2" aria-label="加载镜像搜索配置">
        <Skeleton className="h-10 w-full" />
        <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_18rem]">
          <Skeleton className="h-56 w-full" />
          <Skeleton className="h-56 w-full" />
        </div>
      </div>
    );
  }

  if (sourcesQuery.isError) {
    return (
      <div className="flex flex-col items-center gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-8 text-center">
        <TriangleAlertIcon className="size-6 text-destructive" />
        <div className="text-sm font-medium">镜像搜索配置加载失败</div>
        <p className="text-xs text-muted-foreground">
          {sourcesQuery.error instanceof Error
            ? sourcesQuery.error.message
            : '无法连接后端服务，请稍后重试'}
        </p>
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

  const errors =
    searchData?.sources.filter((status) => status.status === 'error') ?? [];
  const hasSearched = !!criteria;
  const isInitialLoading = searchQuery.isLoading && !searchData;
  const allFailed =
    hasSearched &&
    !searchQuery.isFetching &&
    !searchQuery.isError &&
    !!searchData &&
    searchData.sources.length > 0 &&
    searchData.sources.every((status) => status.status === 'error');

  return (
    <div className="flex flex-col gap-3">
      <div className="rounded-lg border border-info/25 bg-info/5 px-3 py-2 text-xs leading-5 text-muted-foreground">
        <div className="flex items-start gap-2">
          <InfoIcon className="mt-0.5 size-3.5 shrink-0 text-info" />
          <p>
            搜索目录来自 Docker Hub、Quay、GHCR、1ms / 轩辕 / 渡渡鸟等镜像站及配置的 Registry v2；普通代理站通常不提供目录搜索。
            选中镜像和标签后点击
            <strong className="font-medium text-foreground">「检测镜像源」</strong>
            ，即可查看官方源与该上游已配置的代理站是否已有该标签，并选用可用来源填入任务。
          </p>
        </div>
      </div>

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
        <Select
          value={source}
          onValueChange={(value) => {
            setSource(value);
            if (criteria) runSearch(criteria.q, value, 1);
          }}
        >
          <SelectTrigger size="lg" className="w-full sm:w-48" aria-label="镜像搜索来源">
            <GlobeIcon className="size-4 text-muted-foreground" />
            <SelectValue placeholder="全部来源" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部来源</SelectItem>
            {sources.map((item) => (
              <SelectItem key={item.id} value={item.id}>
                {item.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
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

      <div className="grid min-h-0 gap-3 md:h-[min(60vh,38rem)] md:grid-cols-[minmax(0,1fr)_19rem]">
        <div
          data-testid="image-search-results-column"
          className="flex min-h-0 min-w-0 flex-col gap-2"
        >
          {hasSearched && searchData ? (
            <div className="flex flex-wrap items-center gap-1.5">
              {searchData.sources.map((status) => (
                <Badge
                  key={status.id}
                  variant={status.status === 'ok' ? 'muted' : 'destructive'}
                  className="font-normal"
                  title={status.error ?? `${status.elapsed_ms} ms`}
                >
                  {status.status === 'ok' ? (
                    <span>
                      {status.name} · {status.count}
                    </span>
                  ) : (
                    <span>{status.name} · 失败</span>
                  )}
                </Badge>
              ))}
              <span className="ml-auto text-[11px] text-muted-foreground">
                第 {page} 页 · 本页 {results.length} 条
              </span>
            </div>
          ) : null}

          {isInitialLoading ? (
            <div className="min-h-0 flex-1 space-y-2 overflow-y-auto" aria-label="正在搜索镜像">
              {[0, 1, 2].map((index) => (
                <div key={index} className="rounded-lg border p-3">
                  <Skeleton className="h-4 w-2/5" />
                  <Skeleton className="mt-2 h-3 w-3/4" />
                  <Skeleton className="mt-2 h-3 w-11/12" />
                </div>
              ))}
            </div>
          ) : searchQuery.isError ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-10 text-center">
              <TriangleAlertIcon className="size-6 text-destructive" />
              <div className="text-sm font-medium">搜索请求失败</div>
              <p className="max-w-md text-xs leading-5 text-muted-foreground">
                {searchQuery.error instanceof Error
                  ? searchQuery.error.message
                  : '无法完成搜索，请稍后重试'}
              </p>
              <Button type="button" size="sm" variant="outline" onClick={() => void searchQuery.refetch()}>
                <RefreshCwIcon />
                重新搜索
              </Button>
            </div>
          ) : hasSearched && allFailed ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-10 text-center">
              <TriangleAlertIcon className="size-6 text-destructive" />
              <div className="text-sm font-medium">所有搜索来源均不可用</div>
              <div className="space-y-1 text-xs leading-5 text-muted-foreground">
                {errors.map((status) => (
                  <p key={status.id}>
                    {status.name}：{status.error ?? '请求失败'}
                  </p>
                ))}
              </div>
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
                <code className="rounded bg-muted px-1">owner:组织名 镜像名</code>。
              </p>
            </div>
          ) : hasSearched ? (
            <>
              <div
                className={cn(
                  'flex max-h-[48vh] min-h-0 flex-1 flex-col gap-2 overflow-y-auto overscroll-contain pr-1 md:max-h-none',
                  searchQuery.isFetching && 'opacity-60',
                )}
              >
                {results.map((item) => (
                  <ResultCard
                    key={`${item.source}:${item.reference}`}
                    item={item}
                    active={
                      selected?.source === item.source &&
                      selected.reference === item.reference
                    }
                    onSelect={() => selectItem(item)}
                  />
                ))}
              </div>
              {errors.length > 0 ? (
                <p className="text-[11px] leading-4 text-destructive">
                  部分来源失败：
                  {errors
                    .map((status) => `${status.name}（${status.error ?? '请求失败'}）`)
                    .join('；')}
                </p>
              ) : null}
              <div className="flex items-center justify-between gap-2 border-t pt-2">
                <span className="text-[11px] text-muted-foreground">
                  {criteria?.source === 'all' ? '各来源独立分页' : '按来源分页'}
                  {searchQuery.isFetching ? ' · 刷新中…' : ''}
                </span>
                <div className="flex gap-1">
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    disabled={page <= 1 || searchQuery.isFetching}
                    onClick={() => {
                      if (criteria) {
                        setCriteria({ ...criteria, page: criteria.page - 1 });
                        clearSelection();
                      }
                    }}
                  >
                    <ChevronLeftIcon />
                    上一页
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    disabled={!searchData?.has_more || searchQuery.isFetching}
                    onClick={() => {
                      if (criteria) {
                        setCriteria({ ...criteria, page: criteria.page + 1 });
                        clearSelection();
                      }
                    }}
                  >
                    下一页
                    <ChevronRightIcon />
                  </Button>
                </div>
              </div>
            </>
          ) : (
            <div className="flex flex-1 flex-col items-center justify-center rounded-lg border border-dashed px-4 py-10 text-center">
              <PackageIcon className="size-8 text-muted-foreground/60" />
              <div className="mt-2 text-sm font-medium">搜索公共镜像目录</div>
              <p className="mt-1 max-w-md text-xs leading-5 text-muted-foreground">
                输入镜像或组织名并回车；可选择 Docker Hub、Quay、GHCR、1ms /
                轩辕 / 渡渡鸟镜像站搜索或已配置的自定义 Registry 来源。找到镜像后即可检测代理站可用性并带入同步任务。
              </p>
              <div className="mt-4 flex flex-wrap justify-center gap-1.5">
                {QUICK_QUERIES.map((quick) => (
                  <Button
                    key={quick}
                    type="button"
                    variant="outline"
                    size="xs"
                    onClick={() => runSearch(quick)}
                  >
                    {quick}
                  </Button>
                ))}
              </div>
            </div>
          )}
        </div>

        <aside
          data-testid="image-search-setup-column"
          className="flex min-h-0 min-w-0 flex-col gap-3 rounded-lg border bg-muted/25 p-3"
        >
          <div className="flex shrink-0 items-center gap-1.5 text-sm font-semibold">
            <ArrowRightIcon className="size-4 text-primary" />
            准备同步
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
                className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto overscroll-contain pr-1"
              >
              <div className="space-y-1">
                <div className="text-[11px] uppercase tracking-wide text-muted-foreground">
                  已选镜像
                </div>
                <code className="block break-all rounded-md bg-background px-2 py-1.5 font-mono text-xs">
                  {selected.reference}
                </code>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge variant="outline" className="font-normal">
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
                                : 'border-border bg-background hover:bg-muted',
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
                  {checkMutation.error instanceof Error
                    ? checkMutation.error.message
                    : '镜像源检测失败'}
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
                填入后可继续调整目标、Cron 与 TLS 选项。
              </p>
              </div>
            </>
          )}
        </aside>
      </div>
    </div>
  );
}
