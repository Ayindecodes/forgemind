import { Finding, Repository, RepositoryAnalysis } from '@forgemind/contract';
import { describe, expect, it } from 'vitest';

import { analysisToMarkdown, isCoverageConcern } from './analysis-markdown';

const repository = Repository.parse({
  id: 'repo-1',
  organizationId: 'org-1',
  githubId: 1,
  fullName: 'forgemind/api',
  defaultBranch: 'main',
  private: false,
  url: 'https://github.com/forgemind/api',
  status: 'connected',
  statusMessage: null,
  languages: [{ name: 'TypeScript', share: 0.8 }],
  lastAnalyzedCommit: 'c0ffee1',
  lastAnalyzedAt: '2026-11-15T12:00:00.000Z',
  openFindings: 1,
  latestTaskId: null,
  pushedAt: '2026-11-15T11:00:00.000Z',
  connectedAt: '2026-11-01T00:00:00.000Z',
});

const analysis = RepositoryAnalysis.parse({
  repositoryId: 'repo-1',
  commit: 'c0ffee1',
  analyzedAt: '2026-11-15T12:00:00.000Z',
  summary: 'A small API service.',
  frameworks: ['Fastify'],
  entryPoints: [{ path: 'src/server.ts', kind: 'server' }],
  modules: [
    {
      name: 'http',
      path: 'src/http',
      description: 'Routes.',
      importance: 'core',
    },
  ],
  dependencies: [
    {
      name: 'lodash',
      version: '4.17.20',
      ecosystem: 'npm',
      declared: true,
      path: 'pnpm-lock.yaml',
      line: 36,
      vulnerable: true,
      advisoryUrl: 'https://github.com/advisories/GHSA-35jh-r3h4-6jhm',
    },
  ],
  testCommands: ['pnpm test'],
  buildCommands: ['pnpm build'],
  documentation: [{ path: 'README.md', title: 'Getting started' }],
  concerns: [
    {
      title: 'Retry budget resets on every revision',
      detail: 'The budget never runs out.',
      evidence: [{ path: 'src/retry.ts', line: 41 }],
    },
    {
      title: 'Some source files could not be parsed',
      detail: 'One file failed to parse.',
      evidence: [{ path: 'src/legacy/broken.ts', line: null }],
    },
  ],
  scanners: ['credential-scan', 'static-analysis', 'advisory-scan'],
  advisoriesDated: '2026-11-15T00:00:00.000Z',
});

const findings = [
  Finding.parse({
    id: 'finding-1',
    repositoryId: 'repo-1',
    runId: null,
    title: 'Ed25519 private key committed',
    severity: 'high',
    confidence: 'confirmed',
    category: 'exposed_credential',
    commit: 'c0ffee1',
    location: { path: 'deploy/staging.pem', line: 1 },
    evidence: 'A private key marker.',
    remediation: 'Rotate the key.',
    advisoryUrl: null,
    tool: 'credential-scan',
    status: 'open',
    fixedCommit: null,
    detectedAt: '2026-11-15T12:00:00.000Z',
    dismissedAt: null,
    dismissedById: null,
    dismissedByName: null,
    dismissReason: null,
    dismissUntil: null,
  }),
];

describe('analysisToMarkdown', () => {
  it('names the commit, scanners, advisory date and finding locations', () => {
    const markdown = analysisToMarkdown(repository, analysis, findings);
    expect(markdown).toContain('# Technical report: forgemind/api @ c0ffee1');
    expect(markdown).toContain('Analysed 2026-11-15T12:00:00.000Z.');
    expect(markdown).toContain(
      'Advisory database dated 2026-11-15T00:00:00.000Z.',
    );
    expect(markdown).toContain('- credential-scan');
    expect(markdown).toContain('- static-analysis');
    expect(markdown).toContain('- advisory-scan');
    expect(markdown).toContain('`deploy/staging.pem:1` @ `c0ffee1`');
    expect(markdown).toContain('`lodash@4.17.20`');
    expect(markdown).toContain('`pnpm-lock.yaml:36`');
    expect(markdown).toContain('## Not looked at');
    expect(markdown).toContain('Some source files could not be parsed');
    expect(markdown).toContain('## Concerns');
    expect(markdown).toContain('Retry budget resets on every revision');
  });

  it('separates coverage concerns from other concerns', () => {
    expect(
      isCoverageConcern({
        title: 'Some files were not scanned for credentials',
        detail: 'Two files were skipped.',
      }),
    ).toBe(true);
    expect(
      isCoverageConcern({
        title: 'Retry budget resets on every revision',
        detail: 'The budget never runs out.',
      }),
    ).toBe(false);
  });
});
