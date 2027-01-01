export const SPINNER_FRAMES = ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏'];

export const ZENITH_PULSE_FRAMES = ['✣', '✳', '⨳', '✳'];

export const ZENITH_PULSE_TICKS_PER_FRAME = 2;

export function zenithPulseGlyphForTick(tick: number): string {
  const frame = Math.floor(tick / ZENITH_PULSE_TICKS_PER_FRAME) % ZENITH_PULSE_FRAMES.length;
  return ZENITH_PULSE_FRAMES[frame];
}

export const ZENITH_RETICLE = '⨳';

export function isZenithBright(glyph: string): boolean {
  return glyph === '⨳';
}

export function isZenithDim(glyph: string): boolean {
  return glyph === '✣';
}
