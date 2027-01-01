import { Box, Static, Text } from 'ink';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { BootLoading } from './components/BootLoading';
import { PinnedOrchestrationCard } from './components/Display/Scenario/PinnedOrchestrationCard';
import { PinnedTodoCard } from './components/Display/Scenario/PinnedTodoCard';
import { ScenarioRenderer } from './components/Display/Scenario/ScenarioRenderer';
import { SuccessCard } from './components/Display/Scenario/SuccessCard';
import { UserMessageBlock } from './components/Display/Scenario/UserMessageBlock';
import { ScrollIndicator } from './components/Display/ScrollIndicator';
import { AutocompleteDropdown } from './components/Input/AutocompleteDropdown/AutocompleteDropdown';
import { CommandInput } from './components/Input/CommandInput';
import { CommandPalette } from './components/Input/CommandPalette';
import { FilePickerModal } from './components/Input/FilePicker/FilePickerModal';
import { OptionBanner } from './components/ui/OptionBanner';
import { contentWidth as contentWidthForColumns } from './constants/layout';
import { useAutocomplete } from './hooks/useAutocomplete';
import { useConversation } from './hooks/useConversation';
import { useOverlayManager } from './hooks/useOverlayManager';
import { useProvider } from './hooks/useProvider';
import { useScenario } from './hooks/useScenario';
import { useScrollState } from './hooks/useScrollState';
import { useTerminalDimensions } from './hooks/useTerminalDimensions';
import { useTerminalKeyboard } from './hooks/useTerminalKeyboard';
import { OverlayRouter } from './routes/OverlayRouter';
import { ExitScreen } from './screens/Exit/ExitScreen';
import { SetupWizard } from './screens/SetupWizard/SetupWizard';
import { WelcomeScreen } from './screens/Welcome/WelcomeScreen';
import type { CommandRunContext } from './services/api/CommandRegistry';
import { dispatchCommand } from './services/api/CommandRegistry';
import { startupService } from './services/api/StartupService';
import { estimateTokensForEvents } from './services/api/tokenEstimationService';
import { initUserProfileSync, loadUserProfile, saveUserProfile } from './services/api/userProfileService';
import { savePlanToFile } from './services/export/markdownExport';
import { getActiveGitBranch } from './services/git';
import { providerRepository } from './services/providers/ProviderRepository';
import type { SessionSummary } from './services/transport/WebSocketClient';
import { wsClient } from './services/transport/WebSocketClient';
import { useTheme } from './theme/ThemeContext';
import type {
  PermissionRequestEvent,
  ScenarioEvent,
  ScenarioMode,
  SuccessEvent,
  TokenInfo,
  TurnManifestEvent,
  WarningEvent,
} from './types/scenario';
import type { AppStartupState } from './types/startup';
import { consolidateCompactionEvents } from './utils/compaction';
import { convertHistoryToTurns } from './utils/historyToTurns';
import { consolidateOrchestrationEvents } from './utils/orchestration';
import { estimateEventStreamHeight } from './utils/scrollWindow';
import { sanitizeSingleLine, truncateEnd } from './utils/text';
import { consolidateTodoBoardEvents } from './utils/todoBoard';
import { resolveWorkspaceRoot } from './utils/workspacePath';

interface StaticItem {
  id: string;
  type: 'message' | 'response';
  turn: import('./hooks/useConversation').ConversationTurn;
}

export interface RetryTarget {
  prompt: string;
  mode: ScenarioMode;
  model?: string;
}

export const App: React.FC = () => {
  const { theme } = useTheme();
  const [startupState, setStartupState] = useState<AppStartupState>(() => startupService.state);
  const [workspace] = useState(() => resolveWorkspaceRoot());
  const [thinkingCollapsed, setThinkingCollapsed] = useState(() => loadUserProfile().settings.thinkingCollapsed);
  const [calmMode, setCalmMode] = useState(() => loadUserProfile().settings.calmMode);
  const [exitPhase, setExitPhase] = useState<'idle' | 'exiting'>('idle');

  useEffect(() => {
    initUserProfileSync();
    startupService.initialize().then(setStartupState);
    const unsub = startupService.subscribe(setStartupState);
    return unsub;
  }, []);

  const toggleThinking = useCallback(() => setThinkingCollapsed((p) => !p), []);
  const toggleCalmMode = useCallback(() => {
    setCalmMode((prev) => {
      const next = !prev;
      saveUserProfile({ settings: { calmMode: next } });
      return next;
    });
  }, []);
  const [showPalette, setShowPalette] = useState(false);
  const [historyExpanded, setHistoryExpanded] = useState(false);
  const [expandedWarnings, setExpandedWarnings] = useState(false);

  const [retryTarget, setRetryTarget] = useState<RetryTarget | null>(null);
  const handleRetryDismiss = useCallback(() => setRetryTarget(null), []);

  const {
    turns,
    completedTurns,
    activeTurn,
    totalTokens,
    runTokens,
    runPrompt,
    runCompletion,
    runEstimated,
    contextInfo,
    staticKey,
    addTurn,
    completeActiveTurn,
    abortActiveTurn,
    clearTurns,
    loadTurns,
    remountStatic,
  } = useConversation();

  const termDims = useTerminalDimensions(remountStatic);
  const contentWidth = termDims.columns ? contentWidthForColumns(termDims.columns) : '100%';

  const { scrollState, scrollUp, scrollDown, scrollToTop, scrollToBottom, resetScroll, updateContentHeight } =
    useScrollState();

  const { selectedMode, overlay, isOverlayOpen, openOverlay, closeOverlay, closeAllOverlays, handleModeSelect } =
    useOverlayManager();

  useEffect(() => {
    if (startupState.phase !== 'ready') return;
    let cancelled = false;
    providerRepository.fetchProviderList().then((list) => {
      if (cancelled) return;
      if (list && list.connected.length === 0) {
        openOverlay('provider');
      }
    });
    return () => {
      cancelled = true;
    };
  }, [startupState.phase, openOverlay]);

  const {
    input,
    showAutocomplete,
    showFilePicker,
    pickerPath,
    pickerQuery,
    handleInputChange,
    handleAutocompleteSelect,
    clearInput,
    insertFilePath,
    closeFilePicker,
    closeAutocomplete,
    addHistory,
    historyUp,
    historyDown,
    attachments,
    removeAttachment,
    clearAttachments,
  } = useAutocomplete();

  const handleSetShowPalette = useCallback(
    (show: boolean) => {
      setShowPalette(show);
      if (show) {
        closeAutocomplete();
        closeFilePicker();
      }
    },
    [closeAutocomplete, closeFilePicker],
  );

  const {
    events,
    isRunning,
    startScenario,
    abort,
    startCompaction,
    resetEvents,
    eventsRef,
    lastSessionId,
    setActiveSessionId,
    lastManifest,
    continueFromManifest,
  } = useScenario();
  const { activeProvider } = useProvider();
  const activeGitBranch = useMemo(() => getActiveGitBranch(workspace), [workspace]);
  const [continueTarget, setContinueTarget] = useState<{ prompt: string; manifest: TurnManifestEvent } | null>(null);
  const [permissionTarget, setPermissionTarget] = useState<PermissionRequestEvent | null>(null);
  const [resolvedPermissionIds, setResolvedPermissionIds] = useState<Set<string>>(() => new Set());

  useEffect(() => {
    if (permissionTarget) return;
    for (let i = events.length - 1; i >= 0; i -= 1) {
      const event = events[i];
      if (event.kind === 'permission_request') {
        const request = event as PermissionRequestEvent;
        if (!resolvedPermissionIds.has(request.requestId)) {
          setPermissionTarget(request);
        }
        break;
      }
    }
  }, [events, permissionTarget, resolvedPermissionIds]);

  const [retryNotice, setRetryNotice] = useState<string | null>(null);
  const lastRetryNoticeId = useRef<string | null>(null);
  const retryScanFrom = useRef(0);
  const retryNoticeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    if (events.length < retryScanFrom.current) {
      retryScanFrom.current = 0;
    }
    let notice: WarningEvent | null = null;
    for (let i = retryScanFrom.current; i < events.length; i++) {
      const e = events[i];
      if (e.kind === 'warning' && (e as WarningEvent).code === 'STREAM_RETRY') {
        notice = e as WarningEvent;
      }
    }
    retryScanFrom.current = events.length;
    if (!notice || notice.id === lastRetryNoticeId.current) return;
    lastRetryNoticeId.current = notice.id;
    setRetryNotice(notice.message || 'Provider hiccup; request retried successfully.');
    if (retryNoticeTimer.current) clearTimeout(retryNoticeTimer.current);
    retryNoticeTimer.current = setTimeout(() => {
      retryNoticeTimer.current = null;
      setRetryNotice(null);
    }, 4500);
  }, [events]);

  const lastTokenUpdateRef = useRef(0);
  const [liveRunTokens, setLiveRunTokens] = useState(runTokens);

  const compactionEvent = useMemo(() => consolidateCompactionEvents(events), [events]);

  const footerContext = useMemo(() => {
    if (!compactionEvent) return null;
    const used = compactionEvent.afterTokens ?? compactionEvent.beforeTokens;
    return {
      used: typeof used === 'number' ? used : null,
      total: compactionEvent.totalTokens ?? null,
    };
  }, [compactionEvent]);

  const liveSuccessTokenInfo = useMemo(() => {
    let latest: TokenInfo | undefined;
    for (const e of events) {
      if (e.kind === 'success' && e.tokenInfo) latest = e.tokenInfo;
    }
    return latest;
  }, [events]);

  const footerContextPercent = useMemo(() => {
    if (footerContext && typeof footerContext.used === 'number' && footerContext.total && footerContext.total > 0) {
      return Math.min(100, (footerContext.used / footerContext.total) * 100);
    }
    if (liveSuccessTokenInfo && typeof liveSuccessTokenInfo.percent === 'number' && liveSuccessTokenInfo.total > 0) {
      return Math.max(0, Math.min(100, liveSuccessTokenInfo.percent * 100));
    }
    if (contextInfo && contextInfo.total > 0) {
      return Math.max(0, Math.min(100, contextInfo.percent * 100));
    }
    return undefined;
  }, [footerContext, contextInfo, liveSuccessTokenInfo]);

  const todoPanel = useMemo(() => {
    const liveBoard = consolidateTodoBoardEvents(events);
    let board: typeof liveBoard = liveBoard;
    if (!board?.board || board.board.length === 0) {
      if (turns.length === 0) return null;
      const turnBoard = consolidateTodoBoardEvents(turns[turns.length - 1].events);
      board = turnBoard?.board && turnBoard.board.length > 0 ? turnBoard : null;
    }
    if (!board) return null;
    const hasOutstanding = board.board.some(
      (t) => t.status === 'todo' || t.status === 'in_progress' || t.status === 'blocked',
    );
    return { board, show: isRunning || hasOutstanding };
  }, [events, turns, isRunning]);

  const activeOrchestration = useMemo(() => {
    const liveOrch = consolidateOrchestrationEvents(events);
    if (liveOrch?.crewmates && liveOrch.crewmates.length > 0) return liveOrch;
    if (turns.length === 0) return null;
    const turnOrch = consolidateOrchestrationEvents(turns[turns.length - 1].events);
    return turnOrch?.crewmates && turnOrch.crewmates.length > 0 ? turnOrch : null;
  }, [events, turns]);

  const liveSuccessEvent = useMemo<SuccessEvent>(() => {
    const existing = events.find((event): event is SuccessEvent => event.kind === 'success');
    return existing ?? { kind: 'success', id: 'evt_live_status_row', message: '', elapsedMs: 0 };
  }, [events]);

  const liveSuccessContext = useMemo(
    () => ({
      isRunning: true,
      isHistorical: false,
    }),
    [],
  );

  const activeTaskActivity = useMemo(() => {
    if (!isRunning || events.length === 0) return undefined;
    for (let i = events.length - 1; i >= 0; i--) {
      const e = events[i];
      if (e.kind === 'message') {
        return undefined;
      }
      if (e.kind === 'progress' && e.label) {
        return { label: e.label, percent: e.percent };
      }
      if (e.kind === 'tool_step' && e.tool) {
        if (e.pending) {
          const p = (e.params?.filepath || e.params?.path || e.params?.command || e.params?.query || '') as string;
          const out = p ? `${e.tool} (${p})` : e.tool;
          return { label: out, tool: e.tool };
        }
        return undefined;
      }
      if (e.kind === 'tool_call' && e.tool) {
        const p = (e.params?.filepath || e.params?.path || e.params?.command || e.params?.query || '') as string;
        const out = p ? `${e.tool} (${p})` : e.tool;
        return { label: out, tool: e.tool };
      }
      if (e.kind === 'thinking') {
        return { label: 'Reasoning...', isThinking: true };
      }
    }
    return undefined;
  }, [isRunning, events]);

  useEffect(() => {
    if (!isRunning) {
      setLiveRunTokens(runTokens);
      return;
    }
    if (
      liveSuccessTokenInfo &&
      typeof liveSuccessTokenInfo.runTotal === 'number' &&
      liveSuccessTokenInfo.runTotal > 0
    ) {
      setLiveRunTokens(liveSuccessTokenInfo.runTotal);
      return;
    }
    const now = Date.now();
    if (now - lastTokenUpdateRef.current > 2000) {
      lastTokenUpdateRef.current = now;
      setLiveRunTokens(runTokens + estimateTokensForEvents(events));
    }
  }, [runTokens, isRunning, events, liveSuccessTokenInfo]);

  const activeMessageText = useMemo(() => {
    for (let i = events.length - 1; i >= 0; i--) {
      if (events[i].kind === 'message') {
        return (events[i] as import('./types/scenario').MessageEvent).text || '';
      }
    }
    return '';
  }, [events]);

  const liveContentHeight = useMemo(() => {
    if (!isRunning) return completedTurns.length * 15;
    return estimateEventStreamHeight({
      messageLineCount: activeMessageText ? activeMessageText.split('\n').length : 0,
      nonMessageEventCount: events.filter((e) => e.kind !== 'message').length,
    });
  }, [isRunning, completedTurns.length, activeMessageText, events]);

  const localScrollOffset = scrollState.isUserScrolled ? scrollState.scrollOffset : undefined;

  useEffect(() => {
    if (!isRunning || scrollState.isUserScrolled) {
      updateContentHeight(liveContentHeight);
    } else {
      const timer = setTimeout(() => {
        updateContentHeight(liveContentHeight);
      }, 250);
      return () => clearTimeout(timer);
    }
  }, [liveContentHeight, updateContentHeight, isRunning, scrollState.isUserScrolled]);

  useEffect(() => {
    if (!isRunning && activeTurn?.isComplete) {
      resetScroll();
    }
  }, [isRunning, activeTurn?.isComplete, resetScroll]);

  const handleCompact = useCallback(() => {
    if (isRunning) {
      addTurn('/compact', selectedMode);
      completeActiveTurn([
        {
          kind: 'warning',
          id: `evt_compact_busy_${Date.now()}`,
          message: 'Cannot compact while a turn is running — wait for it to finish or press ESC.',
        } as ScenarioEvent,
      ]);
      return;
    }
    addTurn('/compact', selectedMode);
    startCompaction();
  }, [addTurn, selectedMode, startCompaction, isRunning, completeActiveTurn]);

  const handleClearTools = useCallback(() => {
    if (!lastSessionId) return;
    wsClient
      .contextClearTools(lastSessionId)
      .then((res) => {
        if (res.removed > 0) {
          addTurn('/clear-tools', selectedMode);
          completeActiveTurn([
            {
              kind: 'message',
              id: `evt_cleartools_${Date.now()}`,
              text: `Cleared tool output from ${res.removed} message(s)`,
              partial: false,
            } as ScenarioEvent,
          ]);
        }
      })
      .catch(() => {});
  }, [lastSessionId, addTurn, completeActiveTurn, selectedMode]);

  const handleSavePlan = useCallback(() => {
    const targetTurn = turns[turns.length - 1];
    const targetEvents = isRunning ? events : targetTurn?.events || [];
    if (targetEvents.length > 0) {
      savePlanToFile(targetEvents, targetTurn?.prompt || 'Plan Request', workspace, 'implementation-plan.md');
    }
  }, [turns, events, isRunning, workspace]);

  const handleExit = useCallback(() => {
    setExitPhase('exiting');
  }, []);

  const handleSessionResume = useCallback(
    (sessionId: string, _summary: SessionSummary, messages?: Record<string, unknown>[]) => {
      abort();
      setActiveSessionId(sessionId);
      resetEvents();
      const turns = convertHistoryToTurns(messages ?? [], selectedMode);
      if (turns.length > 0) {
        loadTurns(turns);
      } else {
        clearTurns();
      }
    },
    [abort, setActiveSessionId, resetEvents, clearTurns, loadTurns, selectedMode],
  );

  const handleCancel = useCallback(() => {
    abort();
    abortActiveTurn(eventsRef.current);
    setRetryTarget(null);
  }, [abort, abortActiveTurn, eventsRef]);

  const handleNewChat = useCallback(() => {
    abort();
    abortActiveTurn(eventsRef.current);
    setActiveSessionId(null);
    clearTurns();
    resetEvents();
    resetScroll();
    setRetryTarget(null);
    setContinueTarget(null);
  }, [abort, abortActiveTurn, eventsRef, setActiveSessionId, clearTurns, resetEvents, resetScroll]);

  const commandCtx = useMemo<CommandRunContext>(
    () => ({
      openOverlay,
      clearTurns: handleNewChat,
      clearTools: handleClearTools,
      setMode: handleModeSelect,
      openPalette: () => handleSetShowPalette(true),
      toggleThinking,
      toggleCalmMode,
      savePlan: handleSavePlan,
      triggerExit: handleExit,
      compactTurns: handleCompact,
      openChanges: () => openOverlay('changes'),
    }),
    [
      openOverlay,
      handleNewChat,
      handleClearTools,
      handleModeSelect,
      handleSetShowPalette,
      toggleThinking,
      toggleCalmMode,
      handleSavePlan,
      handleExit,
      handleCompact,
    ],
  );

  const handleSubmit = useCallback(
    (value: string) => {
      const trimmed = value.trim();
      if (!trimmed) return;
      if (trimmed.startsWith('/')) {
        clearInput();
        dispatchCommand(trimmed, commandCtx);
        return;
      }

      if (isRunning) return;
      const providerId = activeProvider.id;
      const modelId = activeProvider.config.model || activeProvider.meta.defaultModel || undefined;

      addHistory(trimmed);
      addTurn(trimmed, selectedMode, modelId, attachments);
      clearInput();
      clearAttachments();
      setRetryTarget(null);
      setHistoryExpanded(false);
      setExpandedWarnings(false);
      startScenario(trimmed, selectedMode, providerId, modelId, attachments);
    },
    [
      selectedMode,
      startScenario,
      activeProvider.id,
      activeProvider.config.model,
      activeProvider.meta.defaultModel,
      addTurn,
      clearInput,
      clearAttachments,
      commandCtx,
      addHistory,
      attachments,
      isRunning,
    ],
  );

  useTerminalKeyboard({
    turns,
    isRunning,
    events,
    eventsRef,
    overlay,
    openOverlay,
    closeOverlay,
    closeAllOverlays,
    abort,
    abortActiveTurn,
    clearTurns: handleNewChat,
    onToggleThinking: toggleThinking,
    scrollUp,
    scrollDown,
    scrollToTop,
    scrollToBottom,
    showPalette,
    setShowPalette: handleSetShowPalette,
    slashMenuOpen: showAutocomplete,
    onToggleHistoryExpanded: () => setHistoryExpanded((v) => !v),
    onToggleExpandedWarnings: () => setExpandedWarnings((v) => !v),
  });

  useEffect(() => {
    if (!isRunning && events.length > 0 && activeTurn && !activeTurn.isComplete) {
      const hadRecoverableError = eventsRef.current.some((e) => e.kind === 'error' && e.recoverable);
      const successEvt = eventsRef.current.find((e) => e.kind === 'success') as SuccessEvent | undefined;
      const manifestEvt =
        lastManifest?.manifest ||
        (eventsRef.current.find((e) => e.kind === 'turn_manifest') as TurnManifestEvent | undefined) ||
        successEvt?.manifest;
      const isTruncated =
        successEvt?.truncated === true ||
        successEvt?.finishReason === 'length' ||
        Boolean(manifestEvt?.remaining?.some((r) => r.toLowerCase().includes('token limit')));
      const hasPendingViaManifest = (manifestEvt?.remaining?.length ?? 0) > 0;
      const isStalled = manifestEvt?.stalled === true;
      const isNonTruncatedIncomplete =
        !isTruncated &&
        !isStalled &&
        hasPendingViaManifest &&
        ((successEvt && successEvt.completed === false) || (manifestEvt && manifestEvt.completed === false));
      const isIncomplete = isTruncated || isNonTruncatedIncomplete;

      if (hadRecoverableError) {
        if (manifestEvt) {
          setContinueTarget({
            prompt: activeTurn.prompt,
            manifest: manifestEvt,
          });
        } else {
          setRetryTarget({
            prompt: activeTurn.prompt,
            mode: activeTurn.mode,
            model: activeTurn.model,
          });
        }
      } else if (isIncomplete) {
        const effectiveManifest: TurnManifestEvent = manifestEvt || {
          kind: 'turn_manifest',
          id: `manifest_${Date.now()}`,
          created: [],
          modified: [],
          remaining: isTruncated ? ['Response truncated by token limit.'] : [],
          completed: false,
          stalled: false,
          files: [],
        };
        const continuePrompt = isTruncated
          ? 'Your response was cut off by the token limit. Please continue directly from where you left off without repeating any prior text.'
          : activeTurn.prompt;
        setContinueTarget({
          prompt: continuePrompt,
          manifest: effectiveManifest,
        });
      }
      const finalTurnEvents = eventsRef.current.length >= events.length ? eventsRef.current : events;
      completeActiveTurn(finalTurnEvents);
      scrollToBottom();
    }
  }, [isRunning, events, eventsRef, activeTurn, completeActiveTurn, lastManifest, scrollToBottom]);

  const handleAutocompleteSelectWithRouter = useCallback(
    (cmd: string) => {
      if (cmd.startsWith('/')) {
        clearInput();
        dispatchCommand(cmd, commandCtx);
      } else {
        handleAutocompleteSelect(cmd);
      }
    },
    [clearInput, commandCtx, handleAutocompleteSelect],
  );

  const handlePermissionDecision = useCallback(
    (decision: 'allow' | 'deny', remember: boolean = false) => {
      if (!permissionTarget) return;
      const sessionId = permissionTarget.sessionId || lastSessionId;
      if (!sessionId) {
        setResolvedPermissionIds((current) => {
          const next = new Set(current);
          next.add(permissionTarget.requestId);
          return next;
        });
        setPermissionTarget(null);
        return;
      }
      setResolvedPermissionIds((current) => {
        const next = new Set(current);
        next.add(permissionTarget.requestId);
        return next;
      });
      void wsClient.permissionRespond(sessionId, permissionTarget.requestId, decision, remember);
      setPermissionTarget(null);
    },
    [permissionTarget, lastSessionId],
  );

  const handleRetry = useCallback(() => {
    if (!retryTarget || isRunning) return;
    const { prompt, mode, model } = retryTarget;
    addTurn(prompt, mode, model);
    clearInput();
    setRetryTarget(null);
    startScenario(prompt, mode, activeProvider.id, model);
  }, [retryTarget, isRunning, activeProvider.id, addTurn, clearInput, startScenario]);

  const handleContinue = useCallback(() => {
    if (!continueTarget || isRunning) return;
    const { prompt, manifest } = continueTarget;
    addTurn(prompt, selectedMode, activeProvider.config.model);
    clearInput();
    setContinueTarget(null);
    continueFromManifest(prompt, selectedMode, manifest, activeProvider.id, activeProvider.config.model);
  }, [
    continueTarget,
    isRunning,
    selectedMode,
    activeProvider.id,
    activeProvider.config.model,
    addTurn,
    clearInput,
    continueFromManifest,
  ]);

  const handleContinueDismiss = useCallback(() => setContinueTarget(null), []);

  const handleOpenHelp = useCallback(() => openOverlay('help'), [openOverlay]);

  const handleToggleMode = useCallback(
    () => handleModeSelect(selectedMode === 'plan' ? 'build' : 'plan'),
    [handleModeSelect, selectedMode],
  );

  const handleSetupComplete = useCallback(() => {
    setStartupState({ phase: 'ready', result: startupState.result, error: null });
  }, [startupState]);

  const staticItems: StaticItem[] = useMemo(() => {
    const items: StaticItem[] = [];
    for (let i = 0; i < turns.length; i++) {
      const turn = turns[i];
      items.push({ id: `msg_${turn.id}`, type: 'message', turn });
      if (turn.isComplete && turn.events.length > 0) {
        items.push({ id: `resp_${turn.id}`, type: 'response', turn });
      }
    }
    return items;
  }, [turns]);

  const showScrollIndicator = scrollState.isUserScrolled && (isRunning || completedTurns.length > 0);

  if (startupState.phase === 'loading') {
    return <BootLoading />;
  }

  if (startupState.phase === 'setup' || startupState.phase === 'error') {
    return (
      <Box flexDirection="column" paddingX={1} paddingTop={1} width="100%">
        <SetupWizard startupState={startupState} onComplete={handleSetupComplete} />
      </Box>
    );
  }

  if (exitPhase === 'exiting') {
    return <ExitScreen />;
  }

  return (
    <Box flexDirection="column" paddingX={1} paddingTop={1} width="100%">
      {turns.length === 0 && !isRunning && <WelcomeScreen workspace={workspace} />}

      {scrollState.isUserScrolled && turns.length > 3 && (
        <Box paddingX={1} marginBottom={1}>
          <Text color={theme.colors.text.muted} dimColor>
            ... earlier turns hidden (scroll up to view)
          </Text>
        </Box>
      )}

      {}
      <Static key={staticKey} items={staticItems}>
        {(item) => {
          if (item.type === 'message') {
            return (
              <Box key={item.id} flexDirection="column" width="100%">
                <UserMessageBlock
                  prompt={item.turn.prompt}
                  model={item.turn.model}
                  timestamp={item.turn.timestamp}
                  timestampLong={item.turn.timestampLong}
                />
              </Box>
            );
          }

          return (
            <Box key={item.id} flexDirection="column" width={contentWidth}>
              <ScenarioRenderer
                events={item.turn.events}
                isRunning={false}
                isHistorical={true}
                thinkingCollapsed={thinkingCollapsed}
                calmMode={calmMode}
                expandedWarnings={expandedWarnings}
                workspaceName={workspace}
                gitBranch={activeGitBranch}
              />
            </Box>
          );
        }}
      </Static>

      {}
      {}
      {(isRunning || (activeTurn && !activeTurn.isComplete)) && (
        <Box flexDirection="column" width={contentWidth}>
          <ScenarioRenderer
            events={events}
            isRunning={isRunning}
            isHistorical={false}
            thinkingCollapsed={thinkingCollapsed}
            calmMode={calmMode}
            historyExpanded={historyExpanded}
            expandedWarnings={expandedWarnings}
            workspaceName={workspace}
            gitBranch={activeGitBranch}
            scrollOffset={localScrollOffset}
            maxDynamicLines={scrollState.viewportHeight}
            showStatusRow={false}
          />
          {scrollState.isUserScrolled && (
            <Box paddingX={1} marginTop={0}>
              <Text color={theme.colors.text.dim} dimColor>
                ▸ PgDn / End to follow live output (
                {Math.max(0, scrollState.contentHeight - (scrollState.scrollOffset + scrollState.viewportHeight))} lines
                below · ↑/↓ also scroll while running)
              </Text>
            </Box>
          )}
        </Box>
      )}

      {!showFilePicker && !isOverlayOpen && !showPalette && (
        <Box flexDirection="column" width="100%">
          {permissionTarget && (
            <OptionBanner
              title="Permission required"
              message={`${permissionTarget.tool} · ${sanitizeSingleLine(JSON.stringify(permissionTarget.params)).slice(
                0,
                90,
              )}`}
              options={[
                { label: 'Allow once', value: 'allow_once' },
                { label: 'Allow for session', value: 'allow_session' },
                { label: 'Deny', value: 'deny' },
              ]}
              onSelect={(value) => {
                if (value === 'deny') {
                  handlePermissionDecision('deny', false);
                } else if (value === 'allow_session') {
                  handlePermissionDecision('allow', true);
                } else {
                  handlePermissionDecision('allow', false);
                }
              }}
              onClose={() => handlePermissionDecision('deny', false)}
            />
          )}
          {continueTarget && (
            <OptionBanner
              title={
                continueTarget.manifest.remaining?.some((r) => r.toLowerCase().includes('token limit'))
                  ? 'Output truncated by token limit'
                  : 'Continue where you left off'
              }
              message={`Resume: ${truncateEnd(sanitizeSingleLine(continueTarget.prompt), 90)}`}
              options={[
                { label: 'Continue', value: 'continue' },
                { label: 'Dismiss', value: 'dismiss' },
              ]}
              onSelect={(value) => (value === 'continue' ? handleContinue() : handleContinueDismiss())}
              onClose={handleContinueDismiss}
            />
          )}
          {retryTarget && (
            <OptionBanner
              title="Task failed"
              message={`Retry: ${truncateEnd(sanitizeSingleLine(retryTarget.prompt), 90)}`}
              options={[
                { label: 'Retry', value: 'retry' },
                { label: 'Dismiss', value: 'dismiss' },
              ]}
              onSelect={(value) => (value === 'retry' ? handleRetry() : handleRetryDismiss())}
              onClose={handleRetryDismiss}
            />
          )}

          {activeOrchestration && (
            <Box marginBottom={1} width="100%">
              <PinnedOrchestrationCard event={activeOrchestration} isRunning={isRunning} />
            </Box>
          )}

          {todoPanel?.show && (
            <Box marginBottom={1} width="100%">
              <PinnedTodoCard event={todoPanel.board} isRunning={isRunning} activeActivity={activeTaskActivity} />
            </Box>
          )}

          {retryNotice && (
            <Box marginBottom={1} paddingX={1} width="100%">
              <Text color={theme.colors.status.info} bold>
                ↻{' '}
              </Text>
              <Text color={theme.colors.text.bright}>{retryNotice}</Text>
            </Box>
          )}

          {(isRunning || (activeTurn && !activeTurn.isComplete)) && (
            <Box width="100%">
              <SuccessCard
                event={liveSuccessEvent}
                context={liveSuccessContext}
                manifest={lastManifest?.manifest}
                turnEvents={events}
              />
            </Box>
          )}

          <CommandInput
            calmMode={calmMode}
            input={input}
            onInputChange={handleInputChange}
            onSubmit={handleSubmit}
            running={isRunning}
            disabled={!!retryTarget || !!continueTarget || !!permissionTarget}
            disabledMessage={
              permissionTarget
                ? 'Approve or deny the requested tool action…'
                : retryTarget
                  ? 'Choose an action above…'
                  : continueTarget
                    ? 'Choose an action above…'
                    : undefined
            }
            attachments={attachments}
            onRemoveAttachment={removeAttachment}
            onClearAttachments={clearAttachments}
            historyUp={historyUp}
            historyDown={historyDown}
            scrollUp={scrollUp}
            scrollDown={scrollDown}
            mode={selectedMode}
            runTokens={liveRunTokens}
            contextPercent={footerContextPercent}
            workspaceName={workspace}
            onCancel={handleCancel}
            onOpenHelp={handleOpenHelp}
            onOpenMode={handleToggleMode}
            onClearInput={clearInput}
            slashMenuOpen={showAutocomplete}
          />
        </Box>
      )}

      {showPalette && (
        <Box marginTop={1} width="100%">
          <CommandPalette ctx={commandCtx} onClose={() => handleSetShowPalette(false)} />
        </Box>
      )}

      {showAutocomplete && (
        <Box marginTop={1} width="100%">
          <AutocompleteDropdown
            input={input}
            onSelect={handleAutocompleteSelectWithRouter}
            onClose={closeAutocomplete}
            onQueryChange={handleInputChange}
          />
        </Box>
      )}

      {showFilePicker && (
        <Box marginTop={1} width="100%">
          <FilePickerModal
            onSelectFile={insertFilePath}
            onClose={closeFilePicker}
            initialPath={pickerPath}
            initialQuery={pickerQuery}
          />
        </Box>
      )}

      {showScrollIndicator && (
        <ScrollIndicator
          visible={true}
          scrollOffset={scrollState.scrollOffset}
          totalLines={scrollState.contentHeight}
        />
      )}

      <OverlayRouter
        overlay={overlay}
        isOverlayOpen={isOverlayOpen}
        selectedMode={selectedMode}
        totalTokens={totalTokens}
        events={events}
        runTokens={runTokens}
        runPrompt={runPrompt}
        runCompletion={runCompletion}
        runEstimated={runEstimated}
        contextInfo={contextInfo}
        onSelectMode={handleModeSelect}
        onClose={closeOverlay}
        onComplete={handleSetupComplete}
        onResumeSession={handleSessionResume}
        onCompactNow={handleCompact}
      />
    </Box>
  );
};
