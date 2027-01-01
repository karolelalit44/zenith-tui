import { Box, Text } from 'ink';
import React, { useRef } from 'react';
import {
  EXPLORE_TOOL,
  FILE_DELETE_TOOL_SET,
  FILE_MUTATION_TOOL_SET,
  FILE_READ_TOOL_SET,
  getToolStepPrimaryParam,
  getToolStepStatusText,
  getToolVerbLabel,
  isRecoverableMiss,
  LIST_DIR_TOOL_SET,
  SEARCH_TOOL_SET,
  SHELL_TOOL_SET,
  TODO_TOOL,
  TOOL_META_INTERRUPTED,
  TOOL_META_REPEAT_COUNT,
} from '../../../constants/toolDisplay';
import { useTheme } from '../../../theme/ThemeContext';
import type { ToolStepEvent } from '../../../types/scenario';
import { countWord, formatDuration, stripAnsi } from '../../../utils/text';
import { getWorkspaceFolderName, toWorkspaceRelative } from '../../../utils/workspacePath';
import { LiveElapsed } from '../../ui/LiveElapsed';
import { Spinner } from '../../ui/Spinner';
import type { EventRenderContext } from './componentRegistry';
import { DirectoryListingCard } from './DirectoryListingCard';
import { ERROR_TONE_MARKER, type ErrorTone, formatErrorSummary } from './errorSummary';
import { buildUnifiedDiff, FileDiffBlock } from './FileDiffBlock';
import { WebResearchCard } from './WebResearchCard';

interface ExploreMeta {
  crewmate_name?: string;
  crewmate_role?: string;
  thoroughness?: string;
  cached?: boolean;
  tokens_used?: number;
  tool_calls?: number;
  verified_count?: number;
  proposed_count?: number;
  unverified_count?: number;
  blocked_count?: number;
  affected_files?: string[];
}

function readExploreMeta(metadata: Record<string, unknown> | undefined): ExploreMeta {
  const m = metadata ?? {};
  const num = (key: string): number | undefined => {
    const v = m[key];
    return typeof v === 'number' && Number.isFinite(v) ? v : undefined;
  };
  return {
    crewmate_name: typeof m.crewmate_name === 'string' ? m.crewmate_name : undefined,
    crewmate_role: typeof m.crewmate_role === 'string' ? m.crewmate_role : undefined,
    thoroughness: typeof m.thoroughness === 'string' ? m.thoroughness : undefined,
    cached: m.cached === true,
    tokens_used: num('tokens_used'),
    tool_calls: num('tool_calls'),
    verified_count: num('verified_count'),
    proposed_count: num('proposed_count'),
    unverified_count: num('unverified_count'),
    blocked_count: num('blocked_count'),
    affected_files: Array.isArray(m.affected_files)
      ? (m.affected_files as unknown[]).filter((f): f is string => typeof f === 'string').slice(0, 6)
      : undefined,
  };
}

const ExploreCrewCard: React.FC<{
  event: ToolStepEvent;
  isPending: boolean;
  state: ExecutionState;
  context?: EventRenderContext;
  metaPill: React.ReactNode;
}> = React.memo(({ event, isPending, state, metaPill }) => {
  const { theme } = useTheme();
  const meta = readExploreMeta(event.metadata);
  const crewmateName = meta.crewmate_name ?? 'Apogee';
  const crewmateRole = meta.crewmate_role ?? 'Codebase Explorer';
  const objective = collapseFirstLine(String(event.params.objective ?? ''));
  const ok = state === 'success';
  const summary =
    ok && !isPending
      ? stripAnsi(event.output || '')
          .replace(/^\[explore\][^\n]*\n?/, '')
          .trim()
      : '';

  const borderColor = isPending
    ? theme.colors.status.info
    : state === 'failed'
      ? theme.colors.status.error
      : state === 'cancelled'
        ? theme.colors.status.warning
        : theme.colors.border.muted;

  const chips: { color: string; glyph: string; label: string }[] = [];
  if ((meta.verified_count ?? 0) > 0)
    chips.push({ color: theme.colors.status.success, glyph: '●', label: `${meta.verified_count} verified` });
  if ((meta.proposed_count ?? 0) > 0)
    chips.push({ color: theme.colors.status.warning, glyph: '●', label: `${meta.proposed_count} proposed` });
  if ((meta.unverified_count ?? 0) > 0)
    chips.push({ color: theme.colors.text.dim, glyph: '○', label: `${meta.unverified_count} unverified` });

  const statParts: string[] = [];
  if (typeof meta.tokens_used === 'number' && meta.tokens_used > 0)
    statParts.push(`${(meta.tokens_used / 1000).toFixed(1)}k tok`);
  if (typeof meta.tool_calls === 'number' && meta.tool_calls > 0) statParts.push(`${meta.tool_calls} calls`);

  return (
    <Box flexDirection="column" width="100%" marginBottom={1} paddingX={1}>
      <Box
        flexDirection="column"
        backgroundColor={theme.colors.code.background}
        borderStyle="round"
        borderColor={borderColor}
        paddingX={1}
        paddingY={0}
      >
        {}
        <Box flexDirection="row" alignItems="center" width="100%" flexWrap="nowrap">
          <Text
            color={isPending ? theme.colors.status.info : ok ? theme.colors.status.success : theme.colors.status.error}
            bold
          >
            ◆{' '}
          </Text>
          <Text color={theme.colors.text.bright} bold wrap="truncate-end">
            {crewmateName}
          </Text>
          <Text color={theme.colors.text.dim}> · {crewmateRole}</Text>
          <Box flexGrow={1} flexShrink={1} />
          {!isPending && meta.cached ? (
            <Box flexShrink={0} marginRight={1}>
              <Text color={theme.colors.status.warning}>↺ reused intelligence</Text>
            </Box>
          ) : null}
          <Box flexShrink={0}>
            <Text color={theme.colors.text.dim}>{meta.thoroughness ?? 'standard'}</Text>
          </Box>
          {metaPill}
        </Box>

        {}
        <Box flexDirection="row" alignItems="center">
          <Text
            color={isPending ? theme.colors.status.info : ok ? theme.colors.status.success : theme.colors.status.error}
            bold
          >
            {isPending ? <Spinner suffix=" " /> : ok ? '  ' : state === 'cancelled' ? '⊘ ' : '✗ '}
          </Text>
          <Text color={theme.colors.text.bright} wrap="truncate-end">
            {objective || 'Exploring…'}
          </Text>
        </Box>

        {}
        {!isPending && ok && chips.length > 0 ? (
          <Box flexDirection="row" paddingLeft={2} columnGap={2}>
            {chips.map((chip) => (
              <Text key={chip.label} color={chip.color}>
                {chip.glyph} {chip.label}
              </Text>
            ))}
            {statParts.length > 0 ? <Text color={theme.colors.text.dim}>{statParts.join(' · ')}</Text> : null}
          </Box>
        ) : null}

        {}
        {!isPending && ok && summary ? (
          <Box flexDirection="column" paddingLeft={2}>
            <Text color={theme.colors.code.output} wrap="truncate-end">
              {formatCommandOutput(summary, 4)}
            </Text>
          </Box>
        ) : null}

        {}
        {!isPending && ok && meta.affected_files && meta.affected_files.length > 0 ? (
          <Box paddingLeft={2}>
            <Text color={theme.colors.text.dim} wrap="truncate-end">
              ⌲ {meta.affected_files.join(', ')}
            </Text>
          </Box>
        ) : null}

        {}
        {!isPending && !ok
          ? (() => {
              const failureText =
                event.error ||
                (state === 'failed' && event.output
                  ? stripAnsi(event.output)
                      .replace(/^\[explore\][^\n]*\n?/, '')
                      .trim()
                  : '') ||
                '';
              if (!failureText) return null;
              return (
                <Box paddingLeft={2}>
                  <Text
                    color={state === 'cancelled' ? theme.colors.status.warning : theme.colors.status.error}
                    wrap="truncate-end"
                  >
                    {formatErrorSummary(failureText)}
                  </Text>
                </Box>
              );
            })()
          : null}
      </Box>
    </Box>
  );
});
ExploreCrewCard.displayName = 'ExploreCrewCard';

const MAX_OUTPUT_LINES = 50;

const SHELL_OUTPUT_LINES = 6;

const GENERIC_OUTPUT_PREVIEW_LINES = 4;

type ExecutionState = 'running' | 'success' | 'failed' | 'cancelled';

function isExecutionInterrupted(event: ToolStepEvent): boolean {
  const meta = event.metadata ?? {};
  if (meta[TOOL_META_INTERRUPTED] === true || meta.cancelled === true) return true;
  const err = (event.error ?? '').trim().toLowerCase();
  return (
    err === 'execution interrupted' ||
    err.startsWith('execution interrupted') ||
    err === 'request cancelled' ||
    err === 'cancelled'
  );
}

function resolveExecutionState(event: ToolStepEvent, isPending: boolean): ExecutionState {
  if (isPending) return 'running';
  if (isExecutionInterrupted(event)) return 'cancelled';
  if (event.success !== false) return 'success';
  return 'failed';
}

function isToolStatusBoilerplate(line: string): boolean {
  const trimmed = line.trim();
  return trimmed.startsWith('[Tool:') && trimmed.includes('| Status:') && trimmed.endsWith(']');
}

function formatCommandOutput(output: string, maxLines = MAX_OUTPUT_LINES): string {
  const sanitized = stripAnsi(output)
    .replace(/\r\n/g, '\n')
    .replace(/\r/g, '\n')
    .split('\n')
    .filter((line) => !isToolStatusBoilerplate(line))
    .join('\n')
    .replace(/\s+$/, '');
  const lines = sanitized.split('\n');
  if (lines.length <= maxLines) return sanitized;
  const kept = lines.slice(0, maxLines).join('\n');
  return `${kept}\n… ${lines.length - maxLines} more lines`;
}

function collapseFirstLine(text: string): string {
  const line = text.split('\n')[0].trim();
  return text.includes('\n') ? `${line} …` : line;
}

interface ToolStepCardProps {
  event: ToolStepEvent;
  context?: EventRenderContext;
}

export const ToolStepCard: React.FC<ToolStepCardProps> = React.memo(({ event, context }) => {
  const { theme } = useTheme();
  const isPending = Boolean(event.pending && context?.isRunning && !context?.isHistorical);

  const pendingStartRef = useRef<Map<string, number>>(new Map());
  const startedAt = isPending ? (pendingStartRef.current.get(event.id) ?? Date.now()) : undefined;
  if (isPending && startedAt !== undefined) {
    pendingStartRef.current.set(event.id, startedAt);
  } else {
    pendingStartRef.current.delete(event.id);
  }
  const elapsedMs = isPending && startedAt !== undefined ? Date.now() - startedAt : 0;

  const state = resolveExecutionState(event, isPending);
  const isSuccess = state === 'success';
  const recoverableMiss = isRecoverableMiss(event.metadata);
  const tone: ErrorTone = recoverableMiss ? 'miss' : 'error';
  const failureColor = recoverableMiss ? theme.colors.text.muted : theme.colors.status.error;
  const failureGlyph = ERROR_TONE_MARKER[tone];

  const metaDurMs =
    typeof event.metadata?.duration_ms === 'number' ? Math.max(0, event.metadata.duration_ms) : undefined;
  const durationSec = metaDurMs !== undefined ? metaDurMs : isPending ? elapsedMs : 0;
  const durationText =
    durationSec > 0 || isPending ? formatDuration(isPending ? Math.max(1000, durationSec) : durationSec) : '';

  const repeatMeta = event.metadata?.[TOOL_META_REPEAT_COUNT];
  const repeatCount = typeof repeatMeta === 'number' && repeatMeta > 1 ? repeatMeta : 0;

  const primary = getToolStepPrimaryParam(event.tool, event.params);
  const statusText = !isPending ? getToolStepStatusText(event) : '';
  const verb = getToolVerbLabel(event.tool);
  const textTrimmed = event.text ? event.text.trim() : '';
  const isGenericTemplate =
    textTrimmed.length > 0 &&
    textTrimmed.startsWith('Executing ') &&
    (textTrimmed.endsWith('...') || textTrimmed.endsWith('…'));
  const hasTextHeader = textTrimmed.length > 0 && !isGenericTemplate;
  const headerText = (hasTextHeader ? event.text : `${verb}${primary ? ` ${primary.value}` : ''}`) || '';

  const statusGlyph = (() => {
    if (isPending) {
      return (
        <Text color={theme.colors.status.info} bold>
          <Spinner suffix=" " />
        </Text>
      );
    }
    if (state === 'cancelled') {
      return (
        <Text color={theme.colors.status.warning} bold>
          ⊘{' '}
        </Text>
      );
    }
    return (
      <Text color={isSuccess ? theme.colors.status.success : failureColor} bold>
        {isSuccess ? ' ' : failureGlyph}{' '}
      </Text>
    );
  })();

  const metaPill = (
    <>
      {repeatCount > 0 ? (
        <Box flexShrink={0} marginLeft={1}>
          <Text color={theme.colors.text.dim}>×{repeatCount}</Text>
        </Box>
      ) : null}
      {isPending && startedAt !== undefined ? (
        <Box flexShrink={0} marginLeft={1}>
          <LiveElapsed startedAt={startedAt} color={theme.colors.text.dim} />
        </Box>
      ) : durationText ? (
        <Box flexShrink={0} marginLeft={1}>
          <Text color={theme.colors.text.dim}>~ {durationText}</Text>
        </Box>
      ) : null}
    </>
  );

  const toolKey = event.tool.toLowerCase();
  const isShellCommand = SHELL_TOOL_SET.has(toolKey);
  const isGrepSearch = SEARCH_TOOL_SET.has(toolKey);
  const isFileRead = FILE_READ_TOOL_SET.has(toolKey);
  const isGrep = toolKey === 'grep' || toolKey === 'grep_search';
  const isGlob = toolKey === 'glob';
  const isFileMutation = FILE_MUTATION_TOOL_SET.has(toolKey);

  const cmdString = primary?.value ?? (event.params.command as string) ?? '';

  const isCreateFile = toolKey === 'file_write' || toolKey === 'write_file' || toolKey === 'create_file';

  const explicitlyRequested = Boolean(
    event.params?.show_content ||
      event.params?.render_code ||
      event.params?.show_diff ||
      event.metadata?.show_content ||
      event.metadata?.render_code,
  );

  const diffOrContent = (() => {
    const serverDiff = typeof event.metadata?.diff === 'string' ? event.metadata.diff : '';
    if (isCreateFile && !explicitlyRequested) {
      const overwroteExisting = event.metadata?.overwritten === true;
      return overwroteExisting ? serverDiff : '';
    }

    const explicitDiff = serverDiff || (event.params?.diff as string) || (event.params?.patch as string) || '';
    if (explicitDiff) return explicitDiff;

    const lower = event.tool.toLowerCase();
    const isEditTool =
      lower === 'file_edit' || lower === 'multi_edit' || lower === 'edit_file' || lower === 'replace_file_content';
    if (isEditTool && event.params) {
      const oldContent =
        (event.params.old_content as string) ??
        (event.params.target_content as string) ??
        (event.params.TargetContent as string) ??
        '';
      const newContent =
        (event.params.new_content as string) ??
        (event.params.replacement_content as string) ??
        (event.params.ReplacementContent as string) ??
        '';
      if (oldContent || newContent) return buildUnifiedDiff(oldContent, newContent);
    }

    if (explicitlyRequested) {
      return (event.params?.content as string) || (event.params?.code as string) || '';
    }

    return '';
  })();

  if (isShellCommand) {
    const meta = event.metadata ?? {};
    const exitCode = typeof meta.exit_code === 'number' ? meta.exit_code : undefined;

    const isDedicatedBypassRefusal =
      !isPending && !isSuccess && typeof event.error === 'string' && event.error.includes('Refused: Do not use shell');
    if (isDedicatedBypassRefusal) {
      return (
        <Box flexDirection="column" width="100%" marginBottom={1} paddingX={1}>
          <Box flexDirection="row" alignItems="center">
            <Text color={theme.colors.status.warning} bold>
              ⚠{' '}
            </Text>
            <Text color={theme.colors.text.dim} wrap="truncate-end">
              {formatErrorSummary(event.error)}
            </Text>
          </Box>
        </Box>
      );
    }

    const borderColor = isPending
      ? theme.colors.status.info
      : state === 'cancelled'
        ? theme.colors.status.warning
        : theme.colors.border.muted;

    const promptLine = collapseFirstLine(cmdString);
    const folderName = getWorkspaceFolderName(context?.workspaceName);

    const cmdOutputText =
      event.output ||
      (typeof event.metadata?.output === 'string' ? event.metadata.output : '') ||
      (typeof event.metadata?.result === 'string' ? event.metadata.result : '') ||
      event.error ||
      '';

    const trimInfo = event.metadata?.trim as { charsRemoved?: number } | undefined;
    return (
      <Box flexDirection="column" width="100%" marginBottom={1} paddingX={1}>
        <Box
          flexDirection="column"
          backgroundColor={theme.colors.code.background}
          borderStyle="round"
          borderColor={borderColor}
          paddingX={1}
          paddingY={0}
        >
          {}
          <Box flexDirection="row" alignItems="center" width="100%" flexWrap="nowrap">
            <Box flexDirection="row" alignItems="center" flexGrow={1} flexShrink={1} overflow="hidden">
              <Text color={theme.colors.decorative.trafficLight.red}>● </Text>
              <Text color={theme.colors.decorative.trafficLight.yellow}>● </Text>
              <Text color={theme.colors.decorative.trafficLight.green}>● </Text>
              <Text color={theme.colors.status.info} bold wrap="truncate-end">
                {folderName}
              </Text>
              {context?.gitBranch ? (
                <>
                  <Text color={theme.colors.text.dim}>:</Text>
                  <Text color={theme.colors.status.warning} wrap="truncate-end">
                    {context.gitBranch}
                  </Text>
                </>
              ) : null}
            </Box>

            {metaPill}
          </Box>

          {}
          <Box flexDirection="row" alignItems="center">
            {isPending ? (
              <Text color={theme.colors.status.info} bold>
                <Spinner suffix=" " />
              </Text>
            ) : state === 'cancelled' ? (
              <Text color={theme.colors.status.warning} bold>
                ⊘{' '}
              </Text>
            ) : null}

            <Text color={theme.colors.text.bright} bold>
              ❯❯{' '}
            </Text>

            <Text color={theme.colors.text.bright} bold wrap="truncate-end">
              {promptLine || headerText}
            </Text>
          </Box>

          {}
          {!isPending && cmdOutputText.trim().length > 0 ? (
            <Box flexDirection="column" paddingLeft={2} marginTop={0} marginBottom={0}>
              <Text color={theme.colors.code.output} wrap="truncate-end">
                {formatCommandOutput(cmdOutputText, SHELL_OUTPUT_LINES)}
              </Text>
            </Box>
          ) : null}

          {(state === 'failed' || state === 'cancelled') && event.error ? (
            <Box paddingLeft={2}>
              <Text color={state === 'cancelled' ? theme.colors.status.warning : failureColor} wrap="truncate-end">
                {formatErrorSummary(event.error, 120, tone)}
              </Text>
            </Box>
          ) : null}
          {!isPending && typeof exitCode === 'number' && exitCode !== 0 ? (
            <Box paddingLeft={2}>
              <Text color={theme.colors.text.dim} wrap="truncate-end">
                · exit {exitCode}
              </Text>
            </Box>
          ) : null}
          {!isPending && trimInfo ? (
            <Box paddingLeft={2}>
              <Text color={theme.colors.text.dim} wrap="truncate-end">
                · trimmed {String(trimInfo.charsRemoved ?? '')} chars
              </Text>
            </Box>
          ) : null}
        </Box>
      </Box>
    );
  }

  if (toolKey === EXPLORE_TOOL) {
    return <ExploreCrewCard event={event} isPending={isPending} state={state} context={context} metaPill={metaPill} />;
  }

  if (LIST_DIR_TOOL_SET.has(toolKey)) {
    return (
      <DirectoryListingCard
        event={event}
        isPending={isPending}
        state={state}
        elapsedMs={elapsedMs}
        context={context}
        metaPill={metaPill}
      />
    );
  }

  if (toolKey === 'websearch' || toolKey === 'webfetch') {
    return <WebResearchCard event={event} context={context} />;
  }

  if (toolKey === 'discover_capabilities') {
    const raw = event.output || '';
    const lines = raw
      .split('\n')
      .map((l) => l.trim())
      .filter((l) => l.startsWith('- '));
    const parsed = lines
      .map((l) => {
        const m = l.match(/^-\s+(\S+)\s+\[(read-only|mutating)\]:\s+tools:\s+(.*)$/);
        if (!m) return null;
        return {
          id: m[1],
          flag: m[2] as 'read-only' | 'mutating',
          tools: m[3]
            .split(',')
            .map((s) => s.trim())
            .filter(Boolean),
        };
      })
      .filter(Boolean) as { id: string; flag: 'read-only' | 'mutating'; tools: string[] }[];
    const caps =
      parsed.length > 0
        ? parsed
        : ((event.metadata?.capabilities as string[] | undefined)?.map((id) => ({
            id,
            flag: 'read-only' as const,
            tools: [],
          })) ?? []);
    const totalCaps = caps.length;
    const totalTools = caps.reduce((a, c) => a + c.tools.length, 0);
    const isGrouped = parsed.length > 0;
    return (
      <Box flexDirection="column" width="100%" marginBottom={1} paddingX={1}>
        <Box
          flexDirection="column"
          backgroundColor={theme.colors.code.background}
          borderStyle="round"
          borderColor={theme.colors.border.muted}
          paddingX={1}
          paddingY={0}
        >
          <Box flexDirection="row" alignItems="center" width="100%" flexWrap="nowrap" justifyContent="space-between">
            <Box flexDirection="row" alignItems="center" flexGrow={1} flexShrink={1} overflow="hidden">
              <Text color={theme.colors.status.accent} bold>
                ◆{' '}
              </Text>
              <Text color={theme.colors.text.bright} bold>
                Discovered {totalCaps} {totalCaps === 1 ? 'capability' : 'capabilities'}
              </Text>
              <Text color={theme.colors.text.dim}> · {totalTools} tools</Text>
            </Box>
            {metaPill}
          </Box>
          {!isPending && isGrouped ? (
            <Box flexDirection="column" paddingLeft={1} marginTop={0}>
              {caps.slice(0, 12).map((cap) => (
                <Box key={cap.id} flexDirection="row" alignItems="center" flexWrap="wrap">
                  <Text
                    color={cap.flag === 'read-only' ? theme.colors.status.success : theme.colors.status.warning}
                    bold
                  >
                    {cap.flag === 'read-only' ? '● ' : '◐ '}
                  </Text>
                  <Text color={theme.colors.text.bright} bold>
                    {cap.id}
                  </Text>
                  <Text color={cap.flag === 'read-only' ? theme.colors.status.success : theme.colors.status.warning}>
                    {' '}
                    [{cap.flag}]
                  </Text>
                  {cap.tools.length > 0 && (
                    <Text color={theme.colors.text.dim} wrap="truncate-end">
                      {' '}
                      — {cap.tools.join(' · ')}
                    </Text>
                  )}
                </Box>
              ))}
              {caps.length > 12 && (
                <Text color={theme.colors.text.dim} italic>
                  +{caps.length - 12} more capabilities
                </Text>
              )}
              <Box marginTop={0}>
                <Text color={theme.colors.text.dim} italic wrap="truncate-end">
                  Call get_tool_definition('tool_name') to load schema
                </Text>
              </Box>
            </Box>
          ) : (
            <Box paddingLeft={1}>
              <Text color={theme.colors.text.dim} wrap="truncate-end">
                {formatCommandOutput(raw, 8)}
              </Text>
            </Box>
          )}
        </Box>
      </Box>
    );
  }

  const isFileDelete = FILE_DELETE_TOOL_SET.has(toolKey);

  const outputText =
    event.output ||
    (typeof event.metadata?.output === 'string' ? event.metadata.output : '') ||
    (typeof event.metadata?.content === 'string' ? event.metadata.content : '') ||
    (typeof event.metadata?.result === 'string' ? event.metadata.result : '') ||
    '';

  const patchTitle = (() => {
    if (toolKey !== 'apply_patch' && toolKey !== 'patch') return null;
    const files = event.metadata?.files;
    if (Array.isArray(files) && files.length === 1) {
      return toWorkspaceRelative(String(files[0]), context?.workspaceName);
    }
    if (Array.isArray(files) && files.length > 1) {
      const first = toWorkspaceRelative(String(files[0]), context?.workspaceName);
      return `${first} +${files.length - 1} more`;
    }
    return null;
  })();

  const inlineCount = (() => {
    if (!isSuccess || isPending || outputText.trim().length === 0) return '';
    const count = outputText.split('\n').filter((l) => l.trim()).length;
    if (isFileRead) return countWord(count, 'line');
    if (isGrepSearch) return countWord(count, 'match');
    return '';
  })();

  const readSummary = (() => {
    if (!isFileRead || !isSuccess || isPending) return '';
    const meta = event.metadata ?? {};
    const total = typeof meta.total_lines === 'number' ? meta.total_lines : undefined;
    if (total === undefined) return inlineCount;
    if (total === 0) return 'empty';
    const showing = typeof meta.showing === 'number' ? meta.showing : total;
    const base = total > showing ? `lines ${showing} of ${total}` : countWord(total, 'line');
    return meta.from_cache === true ? `${base} · cached` : base;
  })();

  return (
    <Box flexDirection="column" width="100%" marginBottom={1} paddingX={1}>
      {}
      <Box flexDirection="row" alignItems="center" width="100%" flexWrap="nowrap">
        {!isFileDelete ? statusGlyph : null}
        <Box flexGrow={1} flexShrink={1} overflow="hidden">
          {isFileDelete ? (
            hasTextHeader ? (
              <Text color={theme.colors.text.bright} wrap="truncate-end">
                {headerText}
              </Text>
            ) : isSuccess ? (
              <Text color={theme.colors.status.success} bold wrap="truncate-end">
                {`✓ Deleted ${toWorkspaceRelative(primary?.value ?? (event.metadata?.path as string) ?? headerText.replace(/^Delete\s+/i, '').replace(/ removed$/i, ''), context?.workspaceName)}`}
              </Text>
            ) : (
              <Text color={failureColor} bold wrap="truncate-end">
                {statusText || `${headerText} ${recoverableMiss ? 'could not find path' : 'failed'}`}
              </Text>
            )
          ) : isFileRead ? (
            hasTextHeader && !isSuccess ? (
              <Text color={theme.colors.text.bright} wrap="truncate-end">
                {headerText}
              </Text>
            ) : (
              <Text wrap="truncate-end">
                <Text color={isSuccess ? theme.colors.text.muted : theme.colors.text.bright}>▤ Read </Text>
                <Text color={isSuccess ? theme.colors.text.muted : theme.colors.text.bright} wrap="truncate-end">
                  {hasTextHeader
                    ? toWorkspaceRelative((event.text ?? '').replace(/^Read\s+/i, ''), context?.workspaceName)
                    : toWorkspaceRelative(
                        primary?.value ?? (event.metadata?.path as string) ?? headerText,
                        context?.workspaceName,
                      )}
                </Text>
                {readSummary ? <Text color={theme.colors.text.dim}> · {readSummary}</Text> : null}
              </Text>
            )
          ) : isGrep ? (
            hasTextHeader && !isSuccess ? (
              <Text color={theme.colors.text.bright} wrap="truncate-end">
                {headerText}
              </Text>
            ) : (
              <Text wrap="truncate-end">
                <Text color={isSuccess ? theme.colors.text.muted : theme.colors.text.bright}>⌕ Grep </Text>
                <Text color={isSuccess ? theme.colors.text.muted : theme.colors.text.bright} wrap="truncate-end">
                  {hasTextHeader
                    ? (event.text ?? '').replace(/^(Grep|Search)\s+/i, '')
                    : `"${primary?.value ?? (event.metadata?.pattern as string) ?? ''}"`}
                </Text>
                {inlineCount ? <Text color={theme.colors.text.dim}> · {inlineCount}</Text> : null}
              </Text>
            )
          ) : isGlob ? (
            hasTextHeader && !isSuccess ? (
              <Text color={theme.colors.text.bright} wrap="truncate-end">
                {headerText}
              </Text>
            ) : (
              <Text wrap="truncate-end">
                <Text color={isSuccess ? theme.colors.text.muted : theme.colors.text.bright}>⬢ Glob </Text>
                <Text color={isSuccess ? theme.colors.text.muted : theme.colors.text.bright} wrap="truncate-end">
                  {hasTextHeader
                    ? (event.text ?? '').replace(/^Glob\s+/i, '')
                    : `"${primary?.value ?? (event.metadata?.pattern as string) ?? ''}"`}
                </Text>
                {inlineCount ? <Text color={theme.colors.text.dim}> · {inlineCount}</Text> : null}
              </Text>
            )
          ) : isFileMutation && isSuccess ? (
            hasTextHeader ? (
              <Text color={theme.colors.text.muted} wrap="truncate-end">
                {headerText}
              </Text>
            ) : (
              <Text wrap="truncate-end">
                <Text color={theme.colors.status.success}>
                  {toolKey === 'file_write' || toolKey === 'write_file' || toolKey === 'create_file'
                    ? '● Create '
                    : toolKey === 'apply_patch' || toolKey === 'patch'
                      ? '● Patch '
                      : '● Update '}
                </Text>
                <Text color={theme.colors.text.muted} wrap="truncate-end">
                  {patchTitle ??
                    toWorkspaceRelative(
                      primary?.value ?? (event.metadata?.path as string) ?? headerText,
                      context?.workspaceName,
                    )}
                </Text>
              </Text>
            )
          ) : (
            <Text
              color={
                state === 'cancelled' ? theme.colors.status.warning : isSuccess ? theme.colors.text.muted : failureColor
              }
              bold={!isSuccess}
              wrap="truncate-end"
            >
              {!isSuccess
                ? statusText || `${headerText} ${recoverableMiss ? 'could not find path' : 'failed'}`
                : hasTextHeader && event.tool !== 'get_tool_definition' && event.tool !== 'discover_capabilities'
                  ? headerText
                  : statusText}
            </Text>
          )}
        </Box>
        {metaPill}
      </Box>
      {}
      {!isPending && !isSuccess && event.error ? (
        <Box paddingLeft={2}>
          <Text color={state === 'cancelled' ? theme.colors.status.warning : failureColor} wrap="truncate-end">
            {formatErrorSummary(event.error, 120, tone)}
          </Text>
        </Box>
      ) : null}
      {}
      {isFileMutation && !isPending && isSuccess && diffOrContent ? (
        <FileDiffBlock
          diffOrContent={diffOrContent}
          title={
            patchTitle ?? (primary?.value ? toWorkspaceRelative(primary.value, context?.workspaceName) : undefined)
          }
          expanded={context?.expandedWarnings === true}
        />
      ) : null}
      {}
      {!isFileMutation &&
      !isPending &&
      isSuccess &&
      (!isFileRead || explicitlyRequested) &&
      !isGrepSearch &&
      toolKey !== TODO_TOOL &&
      outputText.trim().length > 0 ? (
        <Box flexDirection="column" paddingLeft={2} marginTop={0}>
          <Text color={theme.colors.text.dim} wrap="truncate-end">
            {formatCommandOutput(outputText, GENERIC_OUTPUT_PREVIEW_LINES)}
          </Text>
        </Box>
      ) : null}
    </Box>
  );
});

ToolStepCard.displayName = 'ToolStepCard';
