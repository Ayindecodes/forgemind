import { z } from 'zod';

import { Id, Timestamp } from './common';

export const Severity = z.enum(['critical', 'high', 'medium', 'low', 'info']);

/** Confirmed findings have evidence; the rest are suspicions and say so. */
export const Confidence = z.enum(['confirmed', 'likely', 'suspected']);

export const FindingCategory = z.enum([
  'vulnerable_dependency',
  'exposed_credential',
  'injection',
  'deserialization',
  'xss',
  'access_control',
  'subprocess',
  'configuration',
  'missing_tests',
  'other',
]);

export const Finding = z.object({
  id: Id,
  repositoryId: Id,
  runId: Id.nullable(),
  title: z.string().min(1),
  severity: Severity,
  confidence: Confidence,
  category: FindingCategory,
  /** The commit the location is in: the last one it was found at. */
  commit: z.string().min(1),
  location: z.object({
    path: z.string().min(1),
    line: z.int().min(1).nullable(),
  }),
  evidence: z.string(),
  remediation: z.string(),
  advisoryUrl: z.url().nullable(),
  /** The scanner or agent that raised it. */
  tool: z.string().min(1),
  status: z.enum(['open', 'fixed', 'dismissed']),
  /**
   * The first commit indexed that no longer had it. Null while it is open,
   * and where no commit is known to have closed it.
   */
  fixedCommit: z.string().min(1).nullable(),
  detectedAt: Timestamp,
  /** Who dismissed it, when, why, and until when (null until = no expiry). */
  dismissedAt: Timestamp.nullable(),
  dismissedById: Id.nullable(),
  dismissedByName: z.string().min(1).nullable(),
  dismissReason: z.string().min(1).nullable(),
  dismissUntil: Timestamp.nullable(),
});

export const FindingQuery = z.object({
  repositoryId: Id.optional(),
  severity: Severity.optional(),
  status: Finding.shape.status.optional(),
});

/** Why a finding is set aside, and optionally when that ends. */
export const DismissFinding = z.object({
  reason: z.string().trim().min(1).max(500),
  until: Timestamp.nullable().optional(),
});

export type Severity = z.infer<typeof Severity>;
export type Confidence = z.infer<typeof Confidence>;
export type Finding = z.infer<typeof Finding>;
export type FindingQuery = z.infer<typeof FindingQuery>;
export type DismissFinding = z.infer<typeof DismissFinding>;
