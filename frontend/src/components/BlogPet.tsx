/**
 * 左下角看板娘：keriko-blog 的 BlogPet（透明视频动画版，非 Live2D）。
 *
 * 运行时移植自 https://github.com/Potterluo/keriko-blog
 * （src/components/ui/BlogPet.astro，MIT）；素材来自 dsh-pet，见
 * public/pet/README.md（CC BY-NC-SA 4.0，禁止商用）。
 *
 * 交互：单击回应 / 双击睡觉 / 拖拽抛掷 / 悬停时 S 睡觉、B 吃白饭、Esc 唤醒。
 * enabled 由 App 持有（页脚按钮 / Shift+L 切换）；关闭即卸载并执行 cleanup。
 */

import { useEffect, useRef } from 'react';

import { initBlogPet } from '@/lib/blogPetRuntime';

export function BlogPet({ enabled = true }: { enabled?: boolean }) {
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const root = rootRef.current;
    if (!enabled || !root) return;
    return initBlogPet(root);
  }, [enabled]);

  if (!enabled) return null;

  return (
    <div
      ref={rootRef}
      className="pointer-events-none fixed bottom-10 left-0 z-30 hidden select-none md:block"
      style={{ willChange: 'transform' }}
      data-pet=""
      data-pet-ready=""
    >
      {/* 气泡绝对定位在根节点上方：出现与消失不改变舞台位置，角色不会跟着上下跳 */}
      <div
        className="absolute bottom-full left-0 mb-2 flex items-end gap-2"
        data-pet-speech=""
        hidden
      >
        <div className="max-w-48 rounded-2xl border border-border bg-popover px-3 py-2 text-xs leading-relaxed text-popover-foreground shadow-sm">
          <span data-pet-bubble-text="" />
        </div>
        <img
          className="mb-1 size-20 shrink-0 rounded-xl border border-border bg-popover object-cover shadow-sm"
          data-pet-meme=""
          alt=""
          width={80}
          height={80}
          hidden
        />
      </div>

      {/*
        舞台就是命中区，固定成角色大小（240×252）。所有片段共用同一缩放与锚点，
        换片时角色不跳；宽道具（烟花、蝴蝶）会外溢到页面上，视频本身不接收指针事件。
        两个 video 轮流出镜：正面在播，背面预载下一段。
      */}
      <div className="pointer-events-auto relative w-[240px]" data-pet-stage="">
        <div
          className="relative h-[252px] w-full"
          style={{ transformOrigin: '50% 100%' }}
          data-pet-window=""
        >
          <video
            className="pointer-events-none absolute left-0 top-0 max-w-none opacity-0"
            data-pet-video=""
            muted
            playsInline
            preload="auto"
            disablePictureInPicture
            disableRemotePlayback
            aria-hidden="true"
          />
          <video
            className="pointer-events-none absolute left-0 top-0 max-w-none opacity-0"
            data-pet-video=""
            muted
            playsInline
            preload="auto"
            disablePictureInPicture
            disableRemotePlayback
            aria-hidden="true"
          />
        </div>

        <a
          className="mt-1 block text-center text-[10px] text-muted-foreground no-underline transition-colors hover:text-info"
          href="https://github.com/PC2005-cloud/dsh-pet"
          target="_blank"
          rel="noreferrer"
        >
          pet by dsh-pet
        </a>
      </div>
    </div>
  );
}

export default BlogPet;
