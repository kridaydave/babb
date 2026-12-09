export function computeBackoffMs(attempt: number, baseMs = 100, capMs = 10_000): number {
  const safeAttempt = Math.max(0, Math.min(20, Math.floor(attempt)));
  return Math.min(capMs, baseMs * 2 ** safeAttempt);
}
