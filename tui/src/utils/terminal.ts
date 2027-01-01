export function clearTerminalScreen(): void {
  try {
    if (process.stdout.isTTY) {
      console.clear();
    }
  } catch {}

  try {
    process.stdout.write('\x1B[H\x1B[2J\x1B[3J\x1B[H');
  } catch {}
}
