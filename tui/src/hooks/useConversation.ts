import { useCallback, useMemo, useState } from 'react';
import { estimateTokensForEvents } from '../services/api/tokenEstimationService';
import type {
  FileAttachment,
  ScenarioEvent,
  ScenarioMode,
  SuccessEvent,
  ThinkingEvent,
  TokenInfo,
} from '../types/scenario';
import { clearTerminalScreen } from '../utils/terminal';

export function closeOrphanedPartialThinking(events: ScenarioEvent[]): ScenarioEvent[] {
  let touched = false;
  const next = events.map((e) => {
    if (e.kind === 'thinking' && (e as ThinkingEvent).partial === true) {
      touched = true;
      return { ...e, partial: false };
    }
    return e;
  });
  return touched ? next : events;
}

export interface ConversationTurn {
  id: string;
  prompt: string;
  mode: ScenarioMode;
  model?: string;
  events: ScenarioEvent[];
  isComplete: boolean;

  timestamp: string;

  timestampLong: string;
  startedAt: number;

  attachments?: FileAttachment[];
}

export interface ContextInfoSnapshot {
  used: number;

  remaining: number;

  total: number;

  percent: number;

  windowEstimated: boolean;
}

function getSuccessTokenInfo(turn: ConversationTurn): TokenInfo | undefined {
  if (!turn.isComplete) return undefined;
  const successEvent = turn.events.find(
    (e): e is SuccessEvent => e.kind === 'success' && 'tokenInfo' in e && Boolean((e as SuccessEvent).tokenInfo),
  );
  return successEvent?.tokenInfo;
}

export interface UseConversationReturn {
  turns: ConversationTurn[];
  completedTurns: ConversationTurn[];
  activeTurn: ConversationTurn | null;
  totalTokens: number;

  runTokens: number;

  runPrompt: number;

  runCompletion: number;

  runEstimated: boolean;

  contextInfo: ContextInfoSnapshot | undefined;
  staticKey: number;
  addTurn: (prompt: string, mode: ScenarioMode, model?: string, attachments?: FileAttachment[]) => string;
  completeActiveTurn: (events: ScenarioEvent[]) => void;
  abortActiveTurn: (events?: ScenarioEvent[]) => void;
  clearTurns: () => void;
  loadTurns: (turns: ConversationTurn[]) => void;
  remountStatic: () => void;
}

export function useConversation(): UseConversationReturn {
  const [turns, setTurns] = useState<ConversationTurn[]>([]);
  const [staticKey, setStaticKey] = useState(0);

  const remountStatic = useCallback(() => {
    setStaticKey((k) => k + 1);
  }, []);

  const activeTurn = turns.length > 0 && !turns[turns.length - 1].isComplete ? turns[turns.length - 1] : null;
  const completedTurns = activeTurn ? turns.filter((t) => t.isComplete) : turns;

  const totalTokens = useMemo(() => {
    return turns.reduce((sum, t) => {
      if (!t.isComplete) return sum;

      const reported = getSuccessTokenInfo(t);
      if (reported && reported.used > 0) {
        return sum + reported.used;
      }

      return sum + estimateTokensForEvents(t.events);
    }, 0);
  }, [turns]);

  const runTokens = useMemo(() => {
    return turns.reduce((sum, t) => {
      if (!t.isComplete) return sum;

      const reported = getSuccessTokenInfo(t);
      if (reported && typeof reported.runTotal === 'number' && reported.runTotal > 0) {
        return sum + reported.runTotal;
      }
      if (reported && reported.used > 0) {
        return sum + reported.used;
      }

      return sum + estimateTokensForEvents(t.events);
    }, 0);
  }, [turns]);

  const runPrompt = useMemo(() => {
    return turns.reduce((sum, t) => {
      const reported = getSuccessTokenInfo(t);
      if (reported && typeof reported.runTotal === 'number' && reported.runTotal > 0) {
        return sum + (typeof reported.runPrompt === 'number' ? reported.runPrompt : 0);
      }
      return sum;
    }, 0);
  }, [turns]);

  const runCompletion = useMemo(() => {
    return turns.reduce((sum, t) => {
      const reported = getSuccessTokenInfo(t);
      if (reported && typeof reported.runTotal === 'number' && reported.runTotal > 0) {
        return sum + (typeof reported.runCompletion === 'number' ? reported.runCompletion : 0);
      }
      return sum;
    }, 0);
  }, [turns]);

  const runEstimated = useMemo(() => {
    for (let i = turns.length - 1; i >= 0; i -= 1) {
      const t = turns[i];
      if (!t.isComplete) continue;
      const reported = getSuccessTokenInfo(t);
      if (reported) return reported.estimated === true;
      return true;
    }
    return false;
  }, [turns]);

  const contextInfo = useMemo<ContextInfoSnapshot | undefined>(() => {
    let snapshot: ContextInfoSnapshot | undefined;
    for (const t of turns) {
      const reported = getSuccessTokenInfo(t);
      if (reported && reported.total > 0) {
        snapshot = {
          used: reported.used,
          remaining: reported.remaining,
          total: reported.total,
          percent: reported.percent,
          windowEstimated: reported.windowEstimated === true,
        };
      }
    }
    return snapshot;
  }, [turns]);

  const addTurn = useCallback(
    (prompt: string, mode: ScenarioMode, model?: string, attachments?: FileAttachment[]): string => {
      const now = new Date();
      const timeShort = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
      const timeLong = `${timeShort}, ${now.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}`;
      const turnId = `turn_${Date.now()}`;

      setTurns((prev) => [
        ...prev,
        {
          id: turnId,
          prompt,
          mode,
          model,
          events: [],
          isComplete: false,
          timestamp: timeShort,
          timestampLong: timeLong,
          startedAt: Date.now(),
          attachments: attachments && attachments.length > 0 ? attachments.map((a) => ({ ...a })) : undefined,
        },
      ]);

      return turnId;
    },
    [],
  );

  const completeActiveTurn = useCallback((events: ScenarioEvent[]) => {
    setTurns((prev) => {
      const lastIdx = prev.length - 1;
      const last = prev[lastIdx];
      const elapsedMs = last ? Math.max(1000, Date.now() - last.startedAt) : undefined;
      const closedEvents = closeOrphanedPartialThinking(events);

      const stampedEvents =
        elapsedMs !== undefined
          ? closedEvents.map((e) =>
              e.kind === 'success'
                ? {
                    ...e,
                    elapsedMs: typeof e.elapsedMs === 'number' && e.elapsedMs > 0 ? e.elapsedMs : elapsedMs,
                  }
                : e,
            )
          : events;

      const finalEvents = stampedEvents;

      return prev.map((t, i) => (i === lastIdx ? { ...t, events: finalEvents, isComplete: true } : t));
    });
  }, []);

  const abortActiveTurn = useCallback((currentEvents: ScenarioEvent[] = []) => {
    setTurns((prev) => {
      const lastIdx = prev.length - 1;
      const last = prev[lastIdx];
      if (last && !last.isComplete) {
        const elapsedMs = Math.max(1000, Date.now() - last.startedAt);
        const rawEvents = currentEvents && currentEvents.length > 0 ? currentEvents : last.events;
        const sourceEvents = closeOrphanedPartialThinking(rawEvents);

        const stampedEvents = sourceEvents.map((e) => {
          const updated = { ...e };
          if (updated.kind === 'tool_step' && updated.pending) {
            updated.pending = false;
            updated.success = updated.success ?? true;
          }
          if (updated.kind === 'success') {
            updated.elapsedMs =
              typeof updated.elapsedMs === 'number' && updated.elapsedMs > 0 ? updated.elapsedMs : elapsedMs;
          }
          return updated;
        });

        const finalEvents = stampedEvents;

        return prev.map((t, i) => (i === lastIdx ? { ...t, events: finalEvents, isComplete: true } : t));
      }
      return prev;
    });
  }, []);

  const clearTurns = useCallback(() => {
    setTurns([]);
    setStaticKey((k) => k + 1);
    clearTerminalScreen();
  }, []);

  const loadTurns = useCallback((newTurns: ConversationTurn[]) => {
    setTurns(newTurns);
    setStaticKey((k) => k + 1);
    clearTerminalScreen();
  }, []);

  return {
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
  };
}
