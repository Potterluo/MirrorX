import { useQuery } from '@tanstack/react-query';

import { apiClient } from '@/api/client';

export const announcementKeys = {
  all: ['announcement'] as const,
};

/** Optional announcement/tutorial Markdown configured by ANNOUNCEMENT_PATH. */
export function useAnnouncement() {
  return useQuery({
    queryKey: announcementKeys.all,
    queryFn: () => apiClient.getAnnouncement(),
    staleTime: 60_000,
    retry: false,
  });
}
