import { Box, Text } from 'ink';
import React, { Component, type ReactNode, useMemo } from 'react';
import { contentWidth as computeContentWidth } from '../../../constants/layout';
import { useTerminalDimensions } from '../../../hooks/useTerminalDimensions';
import { useTheme } from '../../../theme/ThemeContext';
import type {
  MessageEvent,
  ScenarioEvent,
  ThinkingEvent,
  TurnManifestEvent,
  WarningEvent,
} from '../../../types/scenario';
import { consolidateCompactionEvents } from '../../../utils/compaction';
import { consolidateOrchestrationEvents } from '../../../utils/orchestration';
import { foldReadOnlyRepeats, pairToolEvents, progressDuplicatesPendingToolStep } from '../../../utils/pairToolEvents';
import { estimateEventStreamHeight, lineOffsetToEventStart } from '../../../utils/scrollWindow';
import { isDegenerateMessage } from '../../../utils/text';
import { componentRegistry } from './componentRegistry';

interface ScenarioRendererProps {
  events: ScenarioEvent[];
  isRunning: boolean;
  isHistorical?: boolean;
  thinkingCollapsed?: boolean;

  calmMode?: boolean;
  historyExpanded?: boolean;
  workspaceName?: string;
  gitBranch?: string;

  scrollOffset?: number;

  maxDynamicLines?: number;
  showStatusRow?: boolean;

  expandedWarnings?: boolean;
}

class EventErrorBoundary extends Component<
  { children: ReactNode; eventKind: string; errorColor: string },
  { hasError: boolean }
> {
  state = { hasError: false };

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  render() {
    if (this.state.hasError) {
      return (
        <Box paddingX={1} marginBottom={1}>
          <Text color={this.props.errorColor}>[Render error in {this.props.eventKind} event — skipped]</Text>
        </Box>
      );
    }
    return this.props.children;
  }
}

export const ScenarioRenderer: React.FC<ScenarioRendererProps> = React.memo(
  ({
    events,
    isRunning,
    isHistorical = false,
    thinkingCollapsed = false,
    calmMode = false,
    historyExpanded = false,
    workspaceName,
    gitBranch,
    scrollOffset,
    maxDynamicLines,
    showStatusRow = true,
    expandedWarnings = false,
  }) => {
    const { theme } = useTheme();
    const { rows: termRows, columns: termCols } = useTerminalDimensions();

    const renderContext = useMemo(
      () => ({
        thinkingCollapsed,
        calmMode,
        isHistorical,
        isRunning,
        workspaceName,
        gitBranch,
        scrollOffset,
        maxDynamicLines,
        expandedWarnings,
      }),
      [
        thinkingCollapsed,
        calmMode,
        isHistorical,
        isRunning,
        workspaceName,
        gitBranch,
        scrollOffset,
        maxDynamicLines,
        expandedWarnings,
      ],
    );

    const dynamicLimit = Math.max(6, Math.min(maxDynamicLines ?? 20, Math.max(6, termRows - 8)));
    const hasOverflow = !isHistorical && events.length > dynamicLimit;
    const expanded = hasOverflow && historyExpanded;

    const visibleEvents = useMemo(() => {
      let source = events;
      source = source.filter((e) => !String(e.kind).startsWith('session_') || e.kind === 'session_summarized');
      source = source.filter((e) => e.kind !== 'permission_request');
      source = source.filter((e) => !(e.kind === 'warning' && (e as WarningEvent).code === 'STREAM_RETRY'));
      source = source.filter((e) => !(e.kind === 'message' && isDegenerateMessage((e as MessageEvent).text)));
      if (!isRunning) {
        source = source.filter((e) => e.kind !== 'progress');
      } else {
        source = source.filter((e) => e.kind !== 'progress' || !progressDuplicatesPendingToolStep(e, events));
      }
      source = pairToolEvents(source);
      source = foldReadOnlyRepeats(source);
      const grouped: ScenarioEvent[] = [];
      for (const ev of source) {
        const prev = grouped[grouped.length - 1];
        if (ev.kind === 'thinking' && prev && prev.kind === 'thinking') {
          if ((prev as ThinkingEvent).partial && !(ev as ThinkingEvent).partial) {
            grouped[grouped.length - 1] = ev;
          }
          continue; // collapse back-to-back duplicates from split streams
        }
        grouped.push(ev);
      }
      const source2 = grouped;
      const consolidatedOrch = consolidateOrchestrationEvents(source2);

      const result: ScenarioEvent[] = [];
      let orchInserted = false;
      let compactionInserted = false;
      const consolidatedCompaction = consolidateCompactionEvents(events);

      for (const e of source2) {
        if (e.kind === 'captain_orchestration') {
          if (isHistorical && !orchInserted && consolidatedOrch) {
            result.push(consolidatedOrch);
            orchInserted = true;
          }
        } else if (e.kind === 'todo_board') {
        } else if (e.kind === 'tool_step' && e.tool === 'todo' && e.success) {
        } else if (
          e.kind === 'crewmate_spawned' ||
          e.kind === 'crewmate_status' ||
          e.kind === 'crewmate_complete' ||
          e.kind === 'crewmate_failed'
        ) {
        } else if (
          e.kind === 'context_compaction_started' ||
          e.kind === 'context_compaction_phase' ||
          e.kind === 'context_compacted' ||
          e.kind === 'context_compaction_ended'
        ) {
          if (!compactionInserted && consolidatedCompaction) {
            result.push(consolidatedCompaction);
            compactionInserted = true;
          }
        } else {
          result.push(e);
        }
      }

      const hasSuccess = result.some((e) => e.kind === 'success');
      if (!hasSuccess) {
        if (isRunning && showStatusRow && !isHistorical) {
          const liveRow: ScenarioEvent = { kind: 'success', id: 'evt_live_status_row', message: '', elapsedMs: 0 };
          return [...result, liveRow];
        }
        return result;
      }
      if (isHistorical) {
        return result.map((e) => {
          if (e.kind === 'success' && (!e.elapsedMs || e.elapsedMs <= 0)) {
            return { ...e, elapsedMs: 1000 };
          }
          return e;
        });
      }
      if (!showStatusRow) {
        return result.filter((e) => e.kind !== 'success');
      }
      return result;
    }, [events, isRunning, isHistorical, showStatusRow]);

    const displayedEvents = useMemo(() => {
      if (!showStatusRow && !isHistorical) {
        const nonSuccess = visibleEvents.filter((e) => e.kind !== 'success');
        if (!hasOverflow || expanded) {
          return nonSuccess;
        }
        const maxStart = Math.max(0, nonSuccess.length - dynamicLimit);
        const startLine = lineOffsetToEventStart(
          scrollOffset,
          estimateEventStreamHeight({ messageLineCount: 0, nonMessageEventCount: nonSuccess.length }),
          dynamicLimit,
          nonSuccess.length,
        );
        const start = startLine === undefined ? maxStart : Math.max(0, Math.min(maxStart, startLine));
        return nonSuccess.slice(start, start + dynamicLimit);
      }
      if (!hasOverflow || expanded) {
        return visibleEvents;
      }
      const successEvents = visibleEvents.filter((e) => e.kind === 'success');
      const otherEvents = visibleEvents.filter((e) => e.kind !== 'success');
      return [...otherEvents.slice(-dynamicLimit), ...successEvents];
    }, [visibleEvents, hasOverflow, expanded, dynamicLimit, showStatusRow, isHistorical, scrollOffset]);

    const pinnedEarly = useMemo(() => {
      if (!hasOverflow || expanded) return null;
      const firstAssistantMessage = visibleEvents.find((e) => e.kind === 'message');
      if (!firstAssistantMessage) return null;
      return displayedEvents.some((e) => e.id === firstAssistantMessage.id) ? null : firstAssistantMessage;
    }, [visibleEvents, displayedEvents, hasOverflow, expanded]);

    const successManifests = useMemo(() => {
      const map = new Map<string, TurnManifestEvent>();
      let lastManifest: TurnManifestEvent | null = null;
      for (const e of visibleEvents) {
        if (e.kind === 'turn_manifest') lastManifest = e;
        else if (e.kind === 'success') {
          const m = (e as import('../../../types/scenario').SuccessEvent).manifest || lastManifest;
          if (m) map.set(e.id, m);
        }
      }
      return map;
    }, [visibleEvents]);

    const renderEvent = (event: ScenarioEvent) => {
      const Component = componentRegistry.getComponent(event.kind);
      const manifest = event.kind === 'success' ? successManifests.get(event.id) : undefined;
      return (
        <EventErrorBoundary key={event.id} eventKind={event.kind} errorColor={theme.colors.status.warning}>
          <Component event={event} context={renderContext} manifest={manifest} turnEvents={events} />
        </EventErrorBoundary>
      );
    };

    const contentWidth = termCols ? computeContentWidth(termCols) : '100%';

    return (
      <Box flexDirection="column" width={contentWidth}>
        {pinnedEarly && renderEvent(pinnedEarly)}

        {hasOverflow && !expanded && (
          <Box paddingX={1} marginBottom={1}>
            <Text color={theme.colors.text.muted} italic>
              ... {Math.max(1, visibleEvents.length - dynamicLimit)} earlier events hidden — ctrl+R to show all
            </Text>
          </Box>
        )}

        {displayedEvents.map((event) => {
          const rendered = renderEvent(event);
          return rendered ? (
            <Box key={event.id} flexDirection="column" width={contentWidth}>
              {rendered}
            </Box>
          ) : null;
        })}
      </Box>
    );
  },
);
