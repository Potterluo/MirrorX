/** Brand/source marks for image search providers.
 *
 * Docker, GitHub and Harbor paths are from Simple Icons (CC0 1.0):
 * https://github.com/simple-icons/simple-icons
 * Quay has no Simple Icons entry, so it uses a small monochrome Q mark.
 * All icons use currentColor so they follow active tabs, badges and themes.
 */
import type { ReactNode } from 'react';
import { GlobeIcon, PackageIcon, RadarIcon, ServerIcon } from 'lucide-react';

import { cn } from '@/lib/utils';
import type { ImageSourceInfo, ImageSourceKind } from '@/types';

const DOCKER_PATH =
  'M13.983 11.078h2.119a.186.186 0 00.186-.185V9.006a.186.186 0 00-.186-.186h-2.119a.185.185 0 00-.185.185v1.888c0 .102.083.185.185.185m-2.954-5.43h2.118a.186.186 0 00.186-.186V3.574a.186.186 0 00-.186-.185h-2.118a.185.185 0 00-.185.185v1.888c0 .102.082.185.185.185m0 2.716h2.118a.187.187 0 00.186-.186V6.29a.186.186 0 00-.186-.185h-2.118a.185.185 0 00-.185.185v1.887c0 .102.082.185.185.186m-2.93 0h2.12a.186.186 0 00.184-.186V6.29a.185.185 0 00-.185-.185H8.1a.185.185 0 00-.185.185v1.887c0 .102.083.185.185.186m-2.964 0h2.119a.186.186 0 00.185-.186V6.29a.185.185 0 00-.185-.185H5.136a.186.186 0 00-.186.185v1.887c0 .102.084.185.186.186m5.893 2.715h2.118a.186.186 0 00.186-.185V9.006a.186.186 0 00-.186-.186h-2.118a.185.185 0 00-.185.185v1.888c0 .102.082.185.185.185m-2.93 0h2.12a.185.185 0 00.184-.185V9.006a.185.185 0 00-.184-.186h-2.12a.185.185 0 00-.184.185v1.888c0 .102.083.185.185.185m-2.964 0h2.119a.185.185 0 00.185-.185V9.006a.185.185 0 00-.184-.186h-2.12a.186.186 0 00-.186.186v1.887c0 .102.084.185.186.185m-2.92 0h2.12a.185.185 0 00.184-.185V9.006a.185.185 0 00-.184-.186h-2.12a.185.185 0 00-.184.185v1.888c0 .102.082.185.185.185M23.763 9.89c-.065-.051-.672-.51-1.954-.51-.338.001-.676.03-1.01.087-.248-1.7-1.653-2.53-1.716-2.566l-.344-.199-.226.327c-.284.438-.49.922-.612 1.43-.23.97-.09 1.882.403 2.661-.595.332-1.55.413-1.744.42H.751a.751.751 0 00-.75.748 11.376 11.376 0 00.692 4.062c.545 1.428 1.355 2.48 2.41 3.124 1.18.723 3.1 1.137 5.275 1.137.983.003 1.963-.086 2.93-.266a12.248 12.248 0 003.823-1.389c.98-.567 1.86-1.288 2.61-2.136 1.252-1.418 1.998-2.997 2.553-4.4h.221c1.372 0 2.215-.549 2.68-1.009.309-.293.55-.65.707-1.046l.098-.288Z';
const GITHUB_PATH =
  'M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12';
const HARBOR_PATH =
  'm7.006 15.751 4.256 1.876.066.805-4.388-1.934.066-.747zm.304-3.435h-.605V11.21h.381V8.95h-.381v-.649l2.118-2.073v-.146c0-.11.09-.2.2-.2.11 0 .2.09.2.2v.146l2.12 2.073v.65h-.382v2.259h.381v1.106h-.514l.27 3.313L7.17 13.9l.14-1.583zm.39-1.106h.628v-.965c0-.383.313-.696.695-.696s.696.313.696.696v.965h.628V8.95H7.7v2.26zM6.89 17.05l-.066.747 4.618 2.035-.066-.805-4.486-1.977zm.23-2.6-.066.747 4.158 1.832-.065-.805-4.026-1.774zM24 12c0 6.617-5.383 12-12 12S0 18.617 0 12 5.383 0 12 0s12 5.383 12 12zm-2.43-.715a9.682 9.682 0 0 0-.223-1.523l-9.751.332 8.801-2.828-.019-.037A9.802 9.802 0 0 0 19.23 5.59l-7.786 4.03 5.712-5.941a9.675 9.675 0 0 0-5.14-1.474c-5.371 0-9.74 4.369-9.74 9.74 0 3.38 1.73 6.362 4.35 8.11l.151-1.704 4.715 2.078.102 1.246c.14.006.28.01.422.01 4.646 0 8.54-3.27 9.507-7.63l-10.08-3.497 10.128.727';

function SourceMark({ kind, children }: { kind: string; children: ReactNode }) {
  return (
    <span data-source-icon={kind} className="inline-flex shrink-0 items-center justify-center">
      {children}
    </span>
  );
}

function SvgMark({ kind, path, className }: { kind: string; path: string; className?: string }) {
  return (
    <SourceMark kind={kind}>
      <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" className={cn('size-3.5 shrink-0', className)}>
        <path d={path} />
      </svg>
    </SourceMark>
  );
}

export function ImageSourceIcon({
  source,
  sourceId,
  registry,
  name,
  className,
}: {
  source?: ImageSourceInfo;
  sourceId?: string;
  registry?: string;
  name?: string;
  className?: string;
}) {
  const id = (sourceId ?? source?.id ?? '').toLowerCase();
  const kind: ImageSourceKind | undefined = source?.kind;
  const host = (registry ?? source?.registry ?? '').toLowerCase();
  const label = (name ?? source?.name ?? '').toLowerCase();
  const iconClass = cn('size-3.5 shrink-0', className);

  if (kind === 'dockerhub' || id === 'dockerhub' || id.includes('dockerhub')) {
    return <SvgMark kind="docker" path={DOCKER_PATH} className={iconClass} />;
  }
  if (kind === 'ghcr' || id === 'ghcr' || id.includes('ghcr')) {
    return <SvgMark kind="github" path={GITHUB_PATH} className={iconClass} />;
  }
  if (kind === 'quay' || id === 'quay' || id.includes('quay')) {
    return (
      <SourceMark kind="quay">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true" className={iconClass}>
          <circle cx="10.5" cy="10.5" r="6.5" />
          <path d="m15.4 15.4 5.1 5.1" />
          <path d="M8 10.5h5" />
        </svg>
      </SourceMark>
    );
  }
  if (kind === 'registry' || id.startsWith('registry-')) {
    if (host.includes('harbor') || id.includes('harbor') || label.includes('harbor')) {
      return <SvgMark kind="harbor" path={HARBOR_PATH} className={iconClass} />;
    }
    return (
      <SourceMark kind="registry">
        <ServerIcon className={iconClass} aria-hidden="true" />
      </SourceMark>
    );
  }
  if (kind === 'proxy' || id.startsWith('proxy-')) {
    return (
      <SourceMark kind="proxy">
        <GlobeIcon className={iconClass} aria-hidden="true" />
      </SourceMark>
    );
  }
  if (kind === 'aityp') {
    return (
      <SourceMark kind="aityp">
        <RadarIcon className={iconClass} aria-hidden="true" />
      </SourceMark>
    );
  }
  return (
    <SourceMark kind="package">
      <PackageIcon className={iconClass} aria-hidden="true" />
    </SourceMark>
  );
}
