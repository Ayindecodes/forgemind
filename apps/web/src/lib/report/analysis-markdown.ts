import type {
  Finding,
  Repository,
  RepositoryAnalysis,
} from '@forgemind/contract';

/** Concerns that say what the analysis did not cover, not what it found. */
export function isCoverageConcern(concern: {
  title: string;
  detail: string;
}): boolean {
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
}

function cite(path: string, line: number | null): string {
  return line === null ? path : `${path}:${line}`;
}

/** The repository analysis as Markdown for download or pasting. */
export function analysisToMarkdown(
  repository: Repository,
  analysis: RepositoryAnalysis,
  findings: readonly Finding[],
): string {
  const list = (items: readonly string[], empty: string) =>
    items.length === 0
      ? `_${empty}_`
      : items.map((item) => `- ${item}`).join('\n');

  const entryPoints =
    analysis.entryPoints.length === 0
      ? '_None identified._'
      : analysis.entryPoints
          .map((entry) => `- \`${entry.path}\` (${entry.kind})`)
          .join('\n');

  const modules =
    analysis.modules.length === 0
      ? '_No modules identified._'
      : analysis.modules
          .map(
            (module) =>
              `- **${module.name}** (${module.importance}) at \`${module.path}\` — ${module.description}`,
          )
          .join('\n');

  const dependencies =
    analysis.dependencies.length === 0
      ? '_None recorded._'
      : analysis.dependencies
          .map((dep) => {
            const where =
              dep.path === null ? '' : ` at \`${cite(dep.path, dep.line)}\``;
            const mark = dep.vulnerable ? ' — vulnerable' : '';
            return `- \`${dep.name}@${dep.version}\` (${dep.ecosystem})${where}${mark}`;
          })
          .join('\n');

  const findingLines =
    findings.length === 0
      ? '_No findings on this repository._'
      : findings
          .map((finding) => {
            const where = cite(finding.location.path, finding.location.line);
            return `- **${finding.severity}** ${finding.title} (\`${where}\` @ \`${finding.commit}\`, ${finding.tool}, ${finding.status})`;
          })
          .join('\n');

  const coverage = analysis.concerns.filter(isCoverageConcern);
  const other = analysis.concerns.filter(
    (concern) => !isCoverageConcern(concern),
  );

  const concernBlock = (items: typeof analysis.concerns, empty: string) =>
    items.length === 0
      ? `_${empty}_`
      : items
          .map((concern) => {
            const evidence =
              concern.evidence.length === 0
                ? '_No evidence was recorded._'
                : concern.evidence
                    .map(
                      (location) => `\`${cite(location.path, location.line)}\``,
                    )
                    .join(', ');
            return `- **${concern.title}** — ${concern.detail} (${evidence})`;
          })
          .join('\n');

  const scanners =
    analysis.scanners.length === 0
      ? '_Not recorded on this analysis._'
      : analysis.scanners.map((tool) => `- ${tool}`).join('\n');

  return [
    `# Technical report: ${repository.fullName} @ ${analysis.commit}`,
    '',
    `Analysed ${analysis.analyzedAt}.`,
    analysis.advisoriesDated
      ? `Advisory database dated ${analysis.advisoriesDated}.`
      : 'Advisory database was not checked for this analysis.',
    '',
    '## Summary',
    analysis.summary,
    analysis.frameworks.length > 0
      ? `Frameworks: ${analysis.frameworks.join(', ')}.`
      : '',
    '',
    '## Scanners',
    scanners,
    '',
    '## Structure',
    '### Entry points',
    entryPoints,
    '',
    '### Modules',
    modules,
    '',
    '### Languages',
    list(
      repository.languages.map(
        (language) => `${language.name} (${Math.round(language.share * 100)}%)`,
      ),
      'None recognised.',
    ),
    '',
    '## Dependencies',
    dependencies,
    '',
    '## Findings',
    findingLines,
    '',
    '## Concerns',
    concernBlock(other, 'None raised.'),
    '',
    '## Not looked at',
    concernBlock(
      coverage,
      'Nothing was left unscanned that the analysis recorded.',
    ),
    '',
    '## Tests and builds',
    list(
      [
        ...analysis.testCommands.map((command) => `test: \`${command}\``),
        ...analysis.buildCommands.map((command) => `build: \`${command}\``),
      ],
      'No commands identified.',
    ),
    '',
    '## Documentation',
    list(
      analysis.documentation.map((doc) => `${doc.title} (\`${doc.path}\`)`),
      'None found.',
    ),
    '',
  ]
    .filter((line, index, all) => !(line === '' && all[index - 1] === ''))
    .join('\n');
}
