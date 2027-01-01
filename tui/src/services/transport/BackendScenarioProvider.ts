import { appConfig } from '../../config/appConfig';
import type { Scenario, ScenarioListener, ScenarioMode, ScenarioProvider, ScenarioRunner } from '../../types/scenario';
import { isDegenerateMessage } from '../../utils/text';
import { mapRawEvent, uid } from './rawEventMapper';
import { type WebSocketClient, wsClient } from './WebSocketClient';

export class BackendScenarioProvider implements ScenarioProvider {
  readonly name = 'backend';
  private abortFlag = false;

  resolve(prompt: string, mode: ScenarioMode): Scenario {
    return {
      id: `backend_${Date.now()}`,
      mode,
      prompt,
      events: [],
    };
  }

  execute(scenario: Scenario, onEvent: ScenarioListener, onComplete: () => void): ScenarioRunner {
    this.abortFlag = false;
    let eventIndex = 0;
    let lastSequence = -1;
    let partialMessageIndex: number | null = null;
    let lastPartialMessageIndex: number | null = null;
    let partialMessageId: string | null = null;
    let accumulatedText = '';
    let completed = false;
    let staleTimer: ReturnType<typeof setTimeout> | null = null;
    let currentThinkingIndex: number | null = null;
    let mergedThinkingThoughts: string[] = [];
    let mergedThinkingId: string | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let disconnectEventIndex: number | null = null;

    const nextLocalIndex = () => eventIndex++;

    const resetStaleTimer = () => {
      if (staleTimer) clearTimeout(staleTimer);
      staleTimer = setTimeout(() => {
        if (!completed) {
          onEvent(
            {
              kind: 'error',
              id: uid(),
              message: 'Backend response timed out. The backend may have disconnected.',
              code: 'STALE_TIMEOUT',
              recoverable: true,
            },
            nextLocalIndex(),
          );
          finalize();
          onComplete();
        }
      }, appConfig.ws.staleTimeoutMs);
    };

    const finalize = () => {
      if (completed) return;
      completed = true;
      if (staleTimer) {
        clearTimeout(staleTimer);
        staleTimer = null;
      }
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      unsubscribe();
      statusUnsub();
    };

    const tryResumeSession = async () => {
      if (completed || !scenario.sessionId) return false;
      try {
        await wsClient.send('session.resume', { session_id: scenario.sessionId });
        if (disconnectEventIndex !== null) {
          onEvent(
            {
              kind: 'warning',
              id: uid(),
              message: 'Connection re-established, continuing...',
              code: 'RECONNECTED',
            },
            disconnectEventIndex,
          );
          disconnectEventIndex = null;
        }
        return true;
      } catch {
        return false;
      }
    };

    const handleDisconnect = () => {
      if (completed) return;
      if (disconnectEventIndex !== null) return;
      disconnectEventIndex = nextLocalIndex();
      onEvent(
        {
          kind: 'warning',
          id: uid(),
          message: 'Connection lost — reconnecting...',
          code: 'RECONNECTING',
        },
        disconnectEventIndex,
      );
      if (reconnectTimer) clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(async () => {
        if (completed) return;

        onEvent(
          {
            kind: 'error',
            id: uid(),
            message: 'Connection to backend lost. Check that zenith serve is running.',
          },
          disconnectEventIndex ?? nextLocalIndex(),
        );
        disconnectEventIndex = null;
        finalize();
        onComplete();
      }, appConfig.ws.reconnectWaitMs);
    };

    const handleReconnect = async () => {
      if (completed) return;
      if (disconnectEventIndex === null) return;
      const resumed = await tryResumeSession();
      if (resumed) {
        if (reconnectTimer) {
          clearTimeout(reconnectTimer);
          reconnectTimer = null;
        }
        resetStaleTimer();
      }
    };

    resetStaleTimer();

    const unsubscribe = wsClient.onEvent((rpcEvent) => {
      if (this.abortFlag || completed) return;

      resetStaleTimer();

      const {
        kind,
        data,
        id: rpcId,
        sequence,
      } = rpcEvent.params as {
        kind: string;
        data: Record<string, unknown> | undefined;
        id?: string;
        sequence?: unknown;
      };
      if (typeof sequence === 'number') lastSequence = Math.max(lastSequence, sequence);

      if (kind === 'message' && data?.partial === true) {
        const token = String(data.text || '');
        accumulatedText += token;

        const eventId = partialMessageId ?? rpcId ?? uid();
        partialMessageId = eventId;

        if (partialMessageIndex === null) {
          partialMessageIndex = nextLocalIndex();
          lastPartialMessageIndex = partialMessageIndex;
        }

        onEvent(
          {
            kind: 'message',
            id: eventId,
            text: accumulatedText,
            partial: true,
          },
          partialMessageIndex,
        );
        return;
      }

      if (kind === 'message' && !data?.partial) {
        const fullText = String(data?.text || accumulatedText);

        if (isDegenerateMessage(fullText)) {
          if (partialMessageIndex !== null) {
            onEvent(
              {
                kind: 'message',
                id: partialMessageId ?? rpcId ?? uid(),
                text: '',
                partial: false,
                iteration: typeof data?.iteration === 'number' ? data.iteration : undefined,
              },
              partialMessageIndex,
            );
          }
          partialMessageIndex = null;
          lastPartialMessageIndex = null;
          partialMessageId = null;
          accumulatedText = '';
          return;
        }

        let targetIndex: number;
        if (partialMessageIndex !== null) {
          targetIndex = partialMessageIndex;
        } else if (lastPartialMessageIndex !== null) {
          targetIndex = lastPartialMessageIndex;
        } else {
          targetIndex = nextLocalIndex();
        }

        onEvent(
          {
            kind: 'message',
            id: partialMessageId ?? rpcId ?? uid(),
            text: fullText,
            partial: false,
            iteration: typeof data?.iteration === 'number' ? data.iteration : undefined,
          },
          targetIndex,
        );
        partialMessageIndex = null;
        lastPartialMessageIndex = null;
        partialMessageId = null;
        accumulatedText = '';
        return;
      }

      const isTerminalEvent = (kind === 'success' && !data?.tool) || kind === 'error';

      if (isTerminalEvent && partialMessageIndex !== null) {
        if (accumulatedText && !isDegenerateMessage(accumulatedText)) {
          onEvent(
            {
              kind: 'message',
              id: partialMessageId ?? uid(),
              text: accumulatedText,
              partial: false,
            },
            partialMessageIndex,
          );
        }
        partialMessageIndex = null;
        partialMessageId = null;
        accumulatedText = '';
      }

      if (
        partialMessageIndex !== null &&
        (kind === 'tool_call' ||
          kind === 'tool_result' ||
          kind === 'turn_manifest' ||
          kind === 'success' ||
          kind === 'error')
      ) {
        const pendingText = accumulatedText;
        if (pendingText && !isDegenerateMessage(pendingText)) {
          onEvent(
            {
              kind: 'message',
              id: partialMessageId ?? uid(),
              text: pendingText,
              partial: false,
            },
            partialMessageIndex,
          );
        }
        partialMessageIndex = null;
        lastPartialMessageIndex = null;
        partialMessageId = null;
        accumulatedText = '';
      }

      const mapped = mapRawEvent(kind, data, rpcId);

      if (kind === 'thinking') {
        const thinkingEv = mapped as import('../../types/scenario').ThinkingEvent;
        const newThoughts = thinkingEv.thoughts;
        mergedThinkingThoughts = newThoughts
          .map((t) => (typeof t === 'string' ? t : t.text))
          .filter(Boolean) as string[];

        if (currentThinkingIndex !== null) {
          const mergedId = mergedThinkingId ?? thinkingEv.id;
          mergedThinkingId = mergedId;
          onEvent(
            {
              kind: 'thinking',
              id: mergedId,
              thoughts: [...mergedThinkingThoughts],
              duration: thinkingEv.duration || 0,
              partial: thinkingEv.partial,
            },
            currentThinkingIndex,
          );
        } else {
          const newId = mergedThinkingId ?? thinkingEv.id;
          mergedThinkingId = newId;
          currentThinkingIndex = nextLocalIndex();
          onEvent({ ...mapped, id: newId }, currentThinkingIndex);
        }

        if (!thinkingEv.partial) {
          currentThinkingIndex = null;
          mergedThinkingThoughts = [];
          mergedThinkingId = null;
        }
      } else {
        currentThinkingIndex = null;
        mergedThinkingThoughts = [];
        currentThinkingIndex = nextLocalIndex();
        onEvent(mapped, currentThinkingIndex);
      }

      const isTerminal = (kind === 'success' && !data?.tool) || kind === 'error';

      if (isTerminal) {
        finalize();
        onComplete();
      }
    });

    const statusUnsub = wsClient.onStatusChange((status) => {
      if (completed) return;
      if (status === 'disconnected' && disconnectEventIndex === null) {
        handleDisconnect();
      } else if (status === 'connected' && disconnectEventIndex !== null) {
        handleReconnect();
      }
    });

    return {
      abort: () => {
        this.abortFlag = true;
        finalize();
      },
    };
  }

  executeCompaction(
    sessionId: string,
    onEvent: ScenarioListener,
    onComplete: () => void,
    client: WebSocketClient = wsClient,
  ): ScenarioRunner {
    const COMPACTION_EVENT_KINDS = new Set([
      'context_compaction_started',
      'context_compaction_phase',
      'context_compacted',
      'context_compaction_ended',
    ]);

    let eventIndex = 0;
    let completed = false;

    const unsubscribe = client.onEvent((rpcEvent) => {
      if (completed) return;
      const { kind, data, id: rpcId } = rpcEvent.params;
      if (COMPACTION_EVENT_KINDS.has(kind)) {
        onEvent(mapRawEvent(kind, data, rpcId), eventIndex++);
        if (kind === 'context_compaction_ended') {
          completed = true;
          unsubscribe();
          onComplete();
        }
      }
    });

    client.contextCompact(sessionId).then(
      () => {
        if (!completed) {
          completed = true;
          unsubscribe();
          onComplete();
        }
      },
      (err) => {
        if (completed) return;
        completed = true;
        unsubscribe();
        onEvent(
          {
            kind: 'error',
            id: uid(),
            message: err instanceof Error ? err.message : String(err),
          },
          eventIndex++,
        );
        onComplete();
      },
    );

    return {
      abort: () => {
        completed = true;
        unsubscribe();
      },
    };
  }
}

export const backendScenarioProvider = new BackendScenarioProvider();
