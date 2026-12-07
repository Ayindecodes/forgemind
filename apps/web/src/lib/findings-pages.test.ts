import { afterEach, describe, expect, it, vi } from 'vitest';

import { request } from '@/lib/api-client';

import { fetchAllFindings } from './findings-pages';

vi.mock('@/lib/api-client', () => ({
  request: vi.fn(),
}));

const finding = (id: string) =>
  ({
    id,
    repositoryId: 'repo-1',
    runId: null,
    title: id,
    severity: 'high',
    confidence: 'confirmed',
    category: 'other',
    commit: 'abc',
    location: { path: 'a.py', line: 1 },
    evidence: 'e',
    remediation: 'r',
    advisoryUrl: null,
    tool: 'static-analysis',
    status: 'open',
    fixedCommit: null,
    detectedAt: '2026-11-15T12:00:00.000Z',
    dismissedAt: null,
    dismissedById: null,
    dismissedByName: null,
    dismissReason: null,
    dismissUntil: null,
  }) as const;

afterEach(() => {
  vi.mocked(request).mockReset();
});

describe('fetchAllFindings', () => {
  it('follows nextCursor until the last page', async () => {
    vi.mocked(request)
      .mockResolvedValueOnce({
        items: [finding('a'), finding('b')],
        nextCursor: 'page-2',
      })
      .mockResolvedValueOnce({
        items: [finding('c')],
        nextCursor: null,
      });

    const items = await fetchAllFindings({ repositoryId: 'repo-1' });
    expect(items.map((item) => item.id)).toEqual(['a', 'b', 'c']);
    expect(request).toHaveBeenCalledTimes(2);
    expect(request).toHaveBeenNthCalledWith(
      1,
      'findings',
      expect.objectContaining({
        query: { repositoryId: 'repo-1', limit: 200 },
      }),
    );
    expect(request).toHaveBeenNthCalledWith(
      2,
      'findings',
      expect.objectContaining({
        query: { repositoryId: 'repo-1', limit: 200, cursor: 'page-2' },
      }),
    );
  });
});
