import { MAX_TODO_ACTIVITY_ENTRIES } from '../constants/todo';
import type { ScenarioEvent, TodoBoardChange, TodoBoardEvent, TodoItem, TodoStatus } from '../types/scenario';

const TODO_BOARD_KIND = 'todo_board';

export { MAX_TODO_ACTIVITY_ENTRIES };

export interface TodoBoardActivityEntry {
  action: TodoBoardEvent['action'];
  message: string;
  change?: TodoBoardChange;
}

export interface ConsolidatedTodoBoard extends TodoBoardEvent {
  activity: TodoBoardActivityEntry[];
  lastChange?: TodoBoardChange;
  lastMessage?: string;
  pending?: boolean;
}

function buildPendingBoard(
  ev: ScenarioEvent & { params?: Record<string, unknown> },
  rawTasks: unknown[],
): ConsolidatedTodoBoard {
  const items: TodoItem[] = rawTasks.map((t: any, idx: number) => {
    const rawStatus = String(t.status || 'todo').toLowerCase();
    const status: TodoStatus =
      rawStatus === 'completed' || rawStatus === 'done'
        ? 'done'
        : rawStatus === 'in_progress' || rawStatus === 'in-progress'
          ? 'in_progress'
          : rawStatus === 'blocked'
            ? 'blocked'
            : rawStatus === 'cancelled' || rawStatus === 'canceled'
              ? 'cancelled'
              : 'todo';
    return {
      id: String(t.id || `t${idx + 1}`),
      title: String(t.title || ''),
      status,
      priority: (t.priority || 'medium') as any,
      createdAt: 0,
      updatedAt: 0,
      subtasks: [],
      notes: t.notes ? String(t.notes) : undefined,
      depends_on: Array.isArray(t.depends_on) ? t.depends_on.map(String) : undefined,
    };
  });
  return {
    kind: 'todo_board',
    id: ev.id,
    action: 'snapshot',
    board: items,
    activity: [{ action: 'snapshot', message: 'Awaiting tool result…' }],
    pending: true,
  };
}

export function consolidateTodoBoardEvents(events: ScenarioEvent[]): ConsolidatedTodoBoard | null {
  let lastBoardIdx = -1;
  for (let i = events.length - 1; i >= 0; i--) {
    if (events[i].kind === TODO_BOARD_KIND) {
      lastBoardIdx = i;
      break;
    }
  }

  for (let i = events.length - 1; i > lastBoardIdx; i--) {
    const ev = events[i];
    if (ev.kind === 'tool_step' && ev.tool === 'todo') {
      const boardData = ev.metadata?.board;
      if (Array.isArray(boardData) && boardData.length > 0) {
        return {
          kind: 'todo_board',
          id: ev.id,
          action: (ev.metadata?.action as any) || 'snapshot',
          board: boardData as TodoItem[],
          activity: [{ action: 'snapshot', message: ev.output || 'Tasks updated' }],
          message: ev.output,
        };
      }
      const rawTasks = (ev as any).params?.tasks;
      if ((ev as any).pending === true && Array.isArray(rawTasks) && rawTasks.length > 0) {
        return buildPendingBoard(ev, rawTasks);
      }
    } else if (ev.kind === 'tool_call' && ev.tool === 'todo') {
      const rawTasks = ev.params?.tasks;
      if (Array.isArray(rawTasks) && rawTasks.length > 0) {
        return buildPendingBoard(ev, rawTasks);
      }
    }
  }

  if (lastBoardIdx === -1) {
    return null;
  }

  const present = events.filter((e): e is TodoBoardEvent => e.kind === TODO_BOARD_KIND);
  const last = present[present.length - 1];
  const activity: TodoBoardActivityEntry[] = [];

  for (const evt of present) {
    const message = evt.message ?? '';
    if (activity.length >= MAX_TODO_ACTIVITY_ENTRIES) {
      activity.shift();
    }
    activity.push({ action: evt.action, message, change: evt.change });
  }

  return {
    kind: 'todo_board',
    id: last.id,
    action: last.action,
    board: last.board,
    change: last.change,
    message: last.message,
    activity,
    lastChange: last.change,
    lastMessage: last.message,
  };
}
