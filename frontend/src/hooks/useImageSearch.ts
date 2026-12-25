/** React Query hooks for image search, tags, and mirror availability. */

import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query';

import { apiClient } from '@/api/client';
import type {
  ImageAvailabilityResponse,
  ImageSearchResponse,
  ImageTagsResponse,
} from '@/types';

export interface ImageSearchQuery {
  q: string;
  source?: string;
  page?: number;
  pageSize?: number;
  dedupe?: boolean;
}

export const imageKeys = {
  all: ['images'] as const,
  sources: () => [...imageKeys.all, 'sources'] as const,
  registryTlsDefaults: () => [...imageKeys.all, 'registry-tls-defaults'] as const,
  search: (params: ImageSearchQuery) => [...imageKeys.all, 'search', params] as const,
  tags: (reference: string) => [...imageKeys.all, 'tags', reference] as const,
};

export function useImageSources(enabled = true) {
  return useQuery({
    queryKey: imageKeys.sources(),
    queryFn: () => apiClient.listImageSources(),
    enabled,
    staleTime: 5 * 60_000,
    retry: false,
  });
}

/** Configured registry host -> TLS verification default (from /registries). */
export function useRegistryTlsDefaults(enabled = true) {
  return useQuery<Record<string, boolean>>({
    queryKey: imageKeys.registryTlsDefaults(),
    queryFn: async () => {
      const data = await apiClient.listRegistries();
      return Object.fromEntries(data.items.map((item) => [item.id, item.tls_verify !== false]));
    },
    enabled,
    staleTime: 60_000,
    retry: false,
  });
}

export function useImageSearch(params: ImageSearchQuery | null) {
  return useQuery<ImageSearchResponse>({
    queryKey: imageKeys.search(params ?? { q: '' }),
    queryFn: () => apiClient.searchImages(params as ImageSearchQuery),
    enabled: !!params?.q.trim(),
    placeholderData: keepPreviousData,
    retry: false,
  });
}

export function useImageTags(reference: string | null) {
  return useQuery<ImageTagsResponse>({
    queryKey: imageKeys.tags(reference ?? ''),
    queryFn: () => apiClient.getImageTags(reference as string),
    enabled: !!reference,
    staleTime: 60_000,
    retry: false,
  });
}

export function useImageAvailability() {
  return useMutation<ImageAvailabilityResponse, Error, { reference: string; tag: string }>({
    mutationFn: ({ reference, tag }) => apiClient.checkImageAvailability(reference, tag),
  });
}
