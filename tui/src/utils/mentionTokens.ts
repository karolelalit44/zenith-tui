export interface MentionToken {
  raw: string;

  text: string;

  start: number;

  end: number;
}

const TOKEN_CHARS = /[^\s@]/;

export function parseMentions(input: string): MentionToken[] {
  const tokens: MentionToken[] = [];
  let i = 0;
  while (i < input.length) {
    if (input[i] === '@') {
      let j = i + 1;
      while (j < input.length && TOKEN_CHARS.test(input[j])) {
        j += 1;
      }
      tokens.push({
        raw: input.slice(i, j),
        text: input.slice(i + 1, j),
        start: i,
        end: j,
      });
      i = j;
    } else {
      i += 1;
    }
  }
  return tokens;
}

export function activeMentionAtOffset(input: string, position: number): MentionToken | undefined {
  const before = input.slice(0, position);
  const tokens = parseMentions(before);
  const last = tokens[tokens.length - 1];
  if (!last) return undefined;
  if (position >= last.start && position <= last.end) return last;
  return undefined;
}

export function replaceMention(input: string, token: MentionToken, newText: string): { value: string; end: number } {
  const value = `${input.slice(0, token.start)}@${newText}${input.slice(token.end)}`;
  return { value, end: token.start + 1 + newText.length };
}

export function insertMentionAt(input: string, position: number, text: string): { value: string; end: number } {
  const value = `${input.slice(0, position)}@${text}${input.slice(position)}`;
  return { value, end: position + 1 + text.length };
}

export type StyledSegmentType = 'mention' | 'paste' | 'text';

export interface StyledSegment {
  type: StyledSegmentType;
  text: string;
  pasteInfo?: string;
}

export function parseStyledSegments(text: string): StyledSegment[] {
  const parts = text.split(/(\[Pasted (?:(?:\+\d+ lines)|\d+ chars) #\d+\]|@[^\s@]+)/g);
  const segments: StyledSegment[] = [];
  for (const part of parts) {
    if (!part) continue;
    const pasteMatch = part.match(/\[Pasted ((?:\+\d+ lines)|\d+ chars) #\d+\]/);
    if (pasteMatch) {
      segments.push({ type: 'paste', text: part, pasteInfo: pasteMatch[1] });
    } else if (part.startsWith('@') && part.length > 1) {
      segments.push({ type: 'mention', text: part });
    } else {
      segments.push({ type: 'text', text: part });
    }
  }
  return segments;
}
