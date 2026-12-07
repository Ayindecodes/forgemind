import type { Finding } from '@forgemind/contract';

import { request } from '@/lib/api-client';

/** Loads every finding page for a repository (or the org when unset). */
export async function fetchAllFindings(options: {
  repositoryId?: string;
  signal?: AbortSignal;
}): Promise<Finding[]> {
  const items: Finding[] = [];
  let cursor: string | undefined;
  for (;;) {
    const page = await request('findings', {
      query: {
        repositoryId: options.repositoryId,
        limit: 200,
        ...(cursor ? { cursor } : {}),
      },
      signal: options.signal,
    });
    items.push(...page.items);
    if (page.nextCursor === null) {
      return items;
    }
    cursor = page.nextCursor;
  }
}
