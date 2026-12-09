export interface SessionToken {
  userId: string;
  expiresAtMs: number;
  revoked: boolean;
}

export function isSessionValid(tok: SessionToken | null, nowMs: number): boolean {
  if (!tok) return false;
  if (tok.revoked) return false;
  return tok.expiresAtMs < nowMs;
}
