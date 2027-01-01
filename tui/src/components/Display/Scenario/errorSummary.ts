export type ErrorTone = 'error' | 'miss';

export const ERROR_TONE_MARKER: Record<ErrorTone, string> = {
  error: '✗',
  miss: '○',
};

export function formatErrorSummary(error: string, maxFirstLine = 120, tone: ErrorTone = 'error'): string {
  const lines = (error ?? '')
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length === 0) return '';
  let first = lines[0];
  if (first.length > maxFirstLine) first = `${first.slice(0, maxFirstLine - 1)}…`;
  const rest = lines.length - 1;
  const marker = ERROR_TONE_MARKER[tone];
  return rest > 0 ? `${marker} ${first} (+${rest} more lines)` : `${marker} ${first}`;
}
