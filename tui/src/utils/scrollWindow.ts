export const EVENT_LINE_COST = 3;

export interface EventStreamHeightInput {
  messageLineCount: number;

  nonMessageEventCount: number;
}

export function estimateEventStreamHeight({ messageLineCount, nonMessageEventCount }: EventStreamHeightInput): number {
  return Math.max(messageLineCount, 1) + nonMessageEventCount * EVENT_LINE_COST;
}

export function lineOffsetToEventStart(
  scrollLines: number | undefined,
  totalHeight: number,
  viewportHeight: number,
  eventCount: number,
): number | undefined {
  if (scrollLines === undefined) return undefined;
  const maxLineOffset = Math.max(0, totalHeight - viewportHeight);
  const linesFromBottom = Math.max(0, totalHeight - (scrollLines + viewportHeight));
  const eventsFromBottom = Math.floor(linesFromBottom / EVENT_LINE_COST);
  const eventStart = eventCount - eventsFromBottom - Math.ceil(viewportHeight / EVENT_LINE_COST);
  if (maxLineOffset <= 0) return 0;
  return Math.max(0, Math.min(Math.max(0, eventCount - 1), eventStart));
}
