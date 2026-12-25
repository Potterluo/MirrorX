import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { MegaphoneIcon } from 'lucide-react';

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { formatDateTime } from '@/lib/artifacts';
import type { AnnouncementResponse } from '@/types';

export function AnnouncementDialog({
  open,
  onOpenChange,
  announcement,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  announcement?: AnnouncementResponse;
}) {
  const content = announcement?.content ?? '';
  const title = announcement?.title || '公告与教程';
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[85vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-3xl">
        <DialogHeader className="shrink-0 border-b px-6 py-4 pr-12 text-left">
          <DialogTitle className="flex items-center gap-2 text-base">
            <MegaphoneIcon className="size-4 shrink-0 text-primary" aria-hidden="true" />
            <span className="truncate">{title}</span>
          </DialogTitle>
          <DialogDescription className="text-xs">
            {announcement?.updated_at ? `更新于 ${formatDateTime(announcement.updated_at)}` : '公告与使用教程'}
          </DialogDescription>
        </DialogHeader>
        <div className="announcement-markdown min-h-0 flex-1 overflow-y-auto px-6 py-5">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            skipHtml
            components={{
              a: ({ href, children }) => (
                <a href={href} target="_blank" rel="noreferrer">
                  {children}
                </a>
              ),
            }}
          >
            {content}
          </ReactMarkdown>
        </div>
      </DialogContent>
    </Dialog>
  );
}
