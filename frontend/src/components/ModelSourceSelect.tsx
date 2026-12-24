/** Shared source picker for model search (Hugging Face / ModelScope). */
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { cn } from '@/lib/utils';

export type ModelSearchProvider = 'all' | 'huggingface' | 'modelscope';

export const MODEL_SOURCE_OPTIONS: ReadonlyArray<{
  value: ModelSearchProvider;
  label: string;
}> = [
  { value: 'all', label: '全部来源' },
  { value: 'huggingface', label: 'Hugging Face' },
  { value: 'modelscope', label: 'ModelScope' },
];

export interface ModelSourceSelectProps {
  value: ModelSearchProvider;
  onChange: (value: ModelSearchProvider) => void;
  className?: string;
}

/**
 * Compact shadcn/Radix Select used next to the global search box and inside
 * ModelSearchDialog. The trigger is 36px tall (h-9) to line up with CommandBar's
 * search input and primary action buttons.
 */
export function ModelSourceSelect({ value, onChange, className }: ModelSourceSelectProps) {
  return (
    <Select
      value={value}
      onValueChange={(next) => onChange(next as ModelSearchProvider)}
    >
      <SelectTrigger
        size="default"
        aria-label="选择模型搜索来源"
        className={cn(
          'artifact-source-select h-9! min-w-[132px] rounded-lg border-border bg-card px-3 text-sm font-medium text-foreground shadow-none transition-colors hover:bg-muted/60 dark:border-input dark:bg-input/30',
          className,
        )}
      >
        <SelectValue placeholder="选择来源" />
      </SelectTrigger>
      <SelectContent
        position="popper"
        align="start"
        sideOffset={4}
        className="artifact-select-content"
      >
        {MODEL_SOURCE_OPTIONS.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
