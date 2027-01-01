export const CONTENT_PAD_X = 1;

export const CONTENT_WIDTH_INSET = 2;

export const TABLE_WIDTH_INSET = 6;

export const FOOTER_EDGE_PAD = 6;

export const NESTED_PAD_X = 2;

export const ROW_GAP = 1;

export function contentWidth(columns: number, inset: number = CONTENT_WIDTH_INSET): number {
  const safeColumns = Math.max(1, Math.floor(columns || 0));
  const safeInset = Math.max(0, Math.floor(inset || 0));
  return Math.max(1, safeColumns - safeInset);
}
