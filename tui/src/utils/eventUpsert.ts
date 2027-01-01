import type { ScenarioEvent } from '../types/scenario';

export function upsertEvent(events: ScenarioEvent[], event: ScenarioEvent, index?: number): ScenarioEvent[] {
  const existingIndex = events.findIndex((e) => Boolean(e.id) && e.id === event.id);
  if (existingIndex >= 0) {
    const next = [...events];
    next[existingIndex] = event;
    return next;
  }
  if (typeof index === 'number' && index >= 0 && index < events.length && events[index].kind === 'progress') {
    const next = [...events];
    next[index] = event;
    return next;
  }
  return [...events, event];
}

export interface PendingToolStep {
  callId?: string;
  index?: number;
  tool: string;
  params: Record<string, unknown>;
  text?: string;
}

export function resolvePendingToolStep(
  pending: Map<string, PendingToolStep>,
  id: string,
  tool: string,
): { key: string; step: PendingToolStep } | null {
  const exact = pending.get(id);
  if (exact) {
    pending.delete(id);
    return { key: id, step: exact };
  }
  for (const [key, step] of pending) {
    if (step.tool === tool) {
      pending.delete(key);
      return { key, step };
    }
  }
  return null;
}
