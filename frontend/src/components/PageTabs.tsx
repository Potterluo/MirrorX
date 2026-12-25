import type { ReactNode } from 'react';

import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { cn } from '@/lib/utils';

export interface PageTabItem {
  value: string;
  label: ReactNode;
  count?: number;
}

/** Shared pill tab header used by the task, image and model pages. */
export function PageTabs({
  value,
  onValueChange,
  tabs,
  ariaLabel,
  className,
}: {
  value: string;
  onValueChange: (value: string) => void;
  tabs: PageTabItem[];
  ariaLabel?: string;
  className?: string;
}) {
  return (
    <Tabs value={value} onValueChange={onValueChange} className={cn('gap-0', className)}>
      <TabsList aria-label={ariaLabel} className="h-9 w-fit flex-none justify-start gap-1 rounded-lg bg-secondary/70 p-1">
        {tabs.map((tab) => (
          <TabsTrigger
            key={tab.value}
            value={tab.value}
            className="h-7 flex-none gap-1.5 rounded-md border-0 bg-transparent px-3 text-xs font-medium text-muted-foreground shadow-none after:hidden hover:bg-background/60 hover:text-foreground data-active:bg-card data-active:text-foreground data-active:shadow-sm dark:data-active:bg-card"
          >
            {tab.label}
            {tab.count !== undefined ? (
              <span className="font-mono text-[11px] text-muted-foreground tabular-nums">{tab.count}</span>
            ) : null}
          </TabsTrigger>
        ))}
      </TabsList>
    </Tabs>
  );
}
