import { ChevronLeftIcon, ChevronRightIcon } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';

/** Shared table footer so task, bundle and model tables paginate identically. */
export function TablePagination({
  page,
  totalPages,
  total,
  startItem,
  endItem,
  pageSize,
  pageSizes,
  onPageChange,
  onPageSizeChange,
}: {
  page: number;
  totalPages: number;
  total: number;
  startItem: number;
  endItem: number;
  pageSize: number;
  pageSizes: number[];
  onPageChange: (page: number) => void;
  onPageSizeChange: (size: number) => void;
}) {
  return (
    <div className="flex min-h-11 shrink-0 flex-wrap items-center justify-between gap-2 border-t border-border bg-secondary/40 px-3 py-1.5 text-xs text-muted-foreground sm:px-4">
      <span className="font-mono tabular-nums">{startItem}–{endItem} / {total}</span>
      {total > 0 ? (
        <div className="flex items-center gap-1.5">
          {totalPages > 1 ? (
            <>
              <Button variant="ghost" size="icon-xs" aria-label="上一页" title="上一页" disabled={page <= 1} onClick={() => onPageChange(page - 1)}>
                <ChevronLeftIcon />
              </Button>
              <span className="font-mono tabular-nums">{page}/{totalPages}</span>
              <Button variant="ghost" size="icon-xs" aria-label="下一页" title="下一页" disabled={page >= totalPages} onClick={() => onPageChange(page + 1)}>
                <ChevronRightIcon />
              </Button>
            </>
          ) : null}
          <Select value={String(pageSize)} onValueChange={(value) => onPageSizeChange(Number(value))}>
            <SelectTrigger aria-label="每页数量" size="sm" className="ml-1 shrink-0">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {pageSizes.map((size) => <SelectItem key={size} value={String(size)}>{size} 条/页</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
      ) : null}
    </div>
  );
}
