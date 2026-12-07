import { expect, test, type Page } from '@playwright/test';

import { axeViolations } from './support/axe';
import { open } from './support/open';

const api = 'http://localhost:4110';
const fetchJson = async <T>(page: Page, path: string) =>
  (await (await page.request.get(`${api}${path}`)).json()) as T;

test.describe('the repository detail', () => {
  test('presents the analysis with evidence linked to the code at its commit', async ({
    page,
  }) => {
    await open(page, '/repositories/repo-1');
    const analysis = page.getByTestId('analysis');
    const served = await fetchJson<{
      commit: string;
      summary: string;
      entryPoints: { path: string }[];
      modules: unknown[];
      dependencies: {
        vulnerable: boolean;
        path: string | null;
        line: number | null;
      }[];
      concerns: {
        title: string;
        detail: string;
        evidence: { path: string; line: number | null }[];
      }[];
      scanners: string[];
      advisoriesDated: string | null;
    }>(page, '/repositories/repo-1/analysis');
    const repo = await fetchJson<{ url: string }>(page, '/repositories/repo-1');

    await expect(analysis).toHaveAttribute('data-commit', served.commit);
    await expect(analysis).toContainText(served.summary);
    for (const title of [
      'Summary',
      'Scanners',
      'Entry points',
      'Architecture',
      'Languages',
      'Dependencies',
      'Findings',
      'Tests and builds',
      'Documentation',
      'Concerns',
      'Not looked at',
    ])
      await expect(analysis.locator(`[data-row="${title}"]`)).toBeVisible();
    await expect(analysis.getByTestId('download-report')).toBeEnabled();
    await expect(analysis.getByTestId('analysis-scanners')).toBeVisible();
    const coverage = served.concerns.filter((concern) => {
      const text = `${concern.title} ${concern.detail}`.toLowerCase();
      return (
        text.includes('not scanned') ||
        text.includes('not checked') ||
        text.includes('could not be parsed') ||
        text.includes('could not be read') ||
        text.includes('stopped early') ||
        text.includes('were left out') ||
        text.includes('only the first')
      );
    });
    expect(await analysis.getByTestId('concern').count()).toBe(
      served.concerns.length - coverage.length,
    );
    expect(await analysis.getByTestId('coverage-concern').count()).toBe(
      coverage.length,
    );

    const evidence = served.concerns.find(
      (concern) => !coverage.includes(concern),
    )?.evidence[0];
    expect(evidence).toBeTruthy();
    const link = analysis
      .getByTestId('concern')
      .first()
      .getByTestId('code-link')
      .first();
    await expect(link).toHaveAttribute(
      'href',
      `${repo.url}/blob/${served.commit}/${evidence!.path}${evidence!.line !== null ? `#L${evidence!.line}` : ''}`,
    );
    const firstDep = served.dependencies.find((dep) => dep.path !== null);
    expect(firstDep).toBeTruthy();
    await expect(
      analysis
        .locator('[data-row="Dependencies"]')
        .getByTestId('code-link')
        .first(),
    ).toHaveAttribute(
      'href',
      `${repo.url}/blob/${served.commit}/${firstDep!.path}${firstDep!.line !== null ? `#L${firstDep!.line}` : ''}`,
    );
    await expect(analysis.getByTestId('vulnerable-count')).toContainText(
      `${served.dependencies.filter((dep) => dep.vulnerable).length} with a known advisory`,
    );
  });

  test('lists the findings and the task history of the repository', async ({
    page,
  }) => {
    await open(page, '/repositories/repo-1');
    const findings = await fetchJson<{
      items: {
        commit: string;
        location: { path: string; line: number | null };
      }[];
    }>(page, '/findings?repositoryId=repo-1&limit=200');
    const tasks = await fetchJson<{ items: { id: string }[] }>(
      page,
      '/tasks?repositoryId=repo-1&limit=50',
    );
    await expect(page.getByTestId('repository-findings')).toContainText(
      `Findings (${findings.items.length})`,
    );
    // Each opens at the commit it was found at, which for a fixed one is not
    // the commit the repository is indexed at now.
    const links = page.getByTestId('finding-location');
    await expect(links).toHaveCount(findings.items.length);
    expect(new Set(findings.items.map(({ commit }) => commit)).size).toBe(2);
    expect(
      await links.evaluateAll((all) =>
        all.map((link) => link.getAttribute('href')),
      ),
    ).toEqual(
      findings.items.map(
        ({ commit, location }) =>
          `https://github.com/forgemind/api/blob/${commit}/${location.path}#L${location.line}`,
      ),
    );
    await expect(page.getByTestId('repository-tasks')).toContainText(
      `Task history (${tasks.items.length})`,
    );
    await page.getByTestId(`history-${tasks.items[0]?.id}`).click();
    await expect(page).toHaveURL(new RegExp(`/tasks/${tasks.items[0]?.id}$`));
  });

  test('counts nothing it could not load', async ({ page }) => {
    await page.route(/\/findings\?/, (route) =>
      route.fulfill({
        status: 404,
        json: { error: { code: 'not_found', message: 'Not Found' } },
      }),
    );
    await page.route(/\/tasks\?/, (route) => route.abort());
    await open(page, '/repositories/repo-1');
    const findings = page.getByTestId('repository-findings');
    await expect(findings).toContainText('Could not load findings.');
    await expect(findings).not.toContainText('(');
    const tasks = page.getByTestId('repository-tasks');
    await expect(tasks).toContainText('Could not load tasks.');
    await expect(tasks).not.toContainText('(');
  });

  test('says why there is no analysis for a broken connection', async ({
    page,
  }) => {
    await open(page, '/repositories/repo-4');
    await expect(page.getByTestId('analysis-missing')).toContainText(
      'No analysis available',
    );
    await expect(page.getByTestId('analysis-missing')).toContainText(
      'suspended',
    );
    await expect(page.getByTestId('analysis')).toHaveCount(0);
  });

  test('keeps the analysis it had while the repository is indexed again', async ({
    page,
  }) => {
    await page.route(
      new RegExp(`^${api}/repositories/repo-1$`),
      async (route) => {
        const response = await route.fetch();
        await route.fulfill({
          response,
          json: {
            ...(await response.json()),
            status: 'analyzing',
            statusMessage: 'Indexing the repository',
          },
        });
      },
    );
    const served = await fetchJson<{ commit: string }>(
      page,
      '/repositories/repo-1/analysis',
    );
    await open(page, '/repositories/repo-1');
    await expect(page.getByTestId('analysis')).toHaveAttribute(
      'data-commit',
      served.commit,
    );
    await expect(page.getByTestId('analysis-reindexing')).toContainText(
      'Indexing again; this is the analysis from before',
    );
    await expect(page.getByTestId('analysis-missing')).toHaveCount(0);
  });

  test('says the analysis comes once a first indexing finishes', async ({
    page,
  }) => {
    await page.route(
      new RegExp(`^${api}/repositories/repo-1$`),
      async (route) => {
        const response = await route.fetch();
        await route.fulfill({
          response,
          json: {
            ...(await response.json()),
            status: 'analyzing',
            statusMessage: 'Indexing the repository',
            lastAnalyzedAt: null,
            lastAnalyzedCommit: null,
          },
        });
      },
    );
    await open(page, '/repositories/repo-1');
    await expect(page.getByTestId('analysis-missing')).toContainText(
      'Indexing in progress',
    );
    await expect(page.getByTestId('analysis')).toHaveCount(0);
  });

  test('shows a concern that has no evidence to point at', async ({ page }) => {
    await page.route(/\/repositories\/repo-1\/analysis$/, async (route) => {
      const response = await route.fetch();
      await route.fulfill({
        response,
        json: {
          ...(await response.json()),
          concerns: [
            {
              title: 'The scan for credentials stopped early',
              detail: 'It gives itself 20 seconds to read keys.',
              evidence: [],
            },
          ],
        },
      });
    });
    await open(page, '/repositories/repo-1');
    const concern = page.getByTestId('concern');
    await expect(concern).toHaveCount(1);
    await expect(concern).toContainText(
      'The scan for credentials stopped early',
    );
    await expect(concern).toContainText(
      'No evidence was recorded for this concern.',
    );
  });

  test('has no axe violations', async ({ page }) => {
    await open(page, '/repositories/repo-1');
    await expect(page.getByTestId('analysis')).toBeVisible();
    expect(await axeViolations(page)).toEqual([]);
  });
});

test('starts a task on this repository without leaving the path', async ({
  page,
}) => {
  const repository = await fetchJson<{ fullName: string }>(
    page,
    '/repositories/repo-1',
  );
  await open(page, '/repositories/repo-1');
  await page.getByTestId('new-task').click();
  await expect(page).toHaveURL(/\/tasks\/new\?repository=repo-1$/);
  await expect(page.getByTestId('composer-repository')).toContainText(
    repository.fullName,
  );
});
