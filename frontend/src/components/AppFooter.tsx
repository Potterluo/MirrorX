/** Single-line workspace footer: keyboard help, pet toggle, and product metadata. */

import { FishIcon } from 'lucide-react';

import { Button } from '@/components/ui/button';

export function AppFooter({
  version,
  petOn,
  onTogglePet,
}: {
  version?: string;
  petOn: boolean;
  onTogglePet: () => void;
}) {
  return (
    <footer className="flex min-h-8 shrink-0 items-center justify-between gap-3 border-t bg-background px-4 py-1.5 text-[11px] text-muted-foreground sm:px-6">
      <div className="flex items-center gap-1.5">
        <PetToggle petOn={petOn} onTogglePet={onTogglePet} />
        <div className="hidden items-center gap-1.5 lg:flex" aria-label="键盘快捷键">
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">j</kbd>
        <span>/</span>
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">k</kbd>
        <span>切换任务</span>
        <span className="text-border">·</span>
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">enter</kbd>
        <span>打开详情</span>
        <span className="text-border">·</span>
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">esc</kbd>
        <span>关闭</span>
        <span className="text-border">·</span>
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">⇧L</kbd>
        <span>看板娘</span>
        <span className="text-border">·</span>
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">⌘K</kbd>
        <span>搜索</span>
        </div>
      </div>
      <div className="flex w-full items-center justify-center gap-1.5 lg:w-auto lg:justify-end">
        <span className="font-medium text-foreground">MirrorX</span>
        {version ? <span className="font-mono tabular-nums">v{version}</span> : null}
        <span className="text-border">·</span>
        <span>powered by skopeo</span>
      </div>
    </footer>
  );
}

/** 页脚左侧的看板娘开关（所有断点可见）。 */
export function PetToggle({
  petOn,
  onTogglePet,
}: {
  petOn: boolean;
  onTogglePet: () => void;
}) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      aria-label={petOn ? '隐藏看板娘' : '显示看板娘'}
      title={petOn ? '隐藏看板娘（Shift+L）' : '显示看板娘（Shift+L）'}
      onClick={onTogglePet}
      className="mr-2 size-6 shrink-0 rounded-md lg:mr-3"
    >
      <FishIcon className={petOn ? 'size-4 text-info' : 'size-4 text-muted-foreground'} />
    </Button>
  );
}
