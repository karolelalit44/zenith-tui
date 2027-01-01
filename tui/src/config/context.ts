import type { CompactionPhase } from '../types/scenario';

export const COMPACTION_PHASE_ORDER: readonly CompactionPhase[] = [
  'preparing',
  'preserving',
  'compacting',
  'verifying',
  'ready',
];

export const COMPACTION_TRIGGER_LABELS: Record<string, string> = Object.freeze({
  automatic: 'automatic',
  manual: 'manual',
});
