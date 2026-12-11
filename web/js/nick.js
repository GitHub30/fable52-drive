// Leaderboard name rule, shared by the client (scores.js) and the Worker (workers/live-proxy/worker.js cleanName,
// which carries an identical copy: the Worker is deployed as a single file). Keep the two in sync: the client cleans
// the name before posting and when it looks for its own row, so both sides must produce exactly the same string.
// NFKC, only letters / marks / digits / space . _ - ・ (everything else becomes a space), spaces collapsed, ≤ max code points.
export function cleanNick(s, max = 16) {
  const v = String(s ?? '').normalize('NFKC').replace(/[^\p{L}\p{M}\p{N} ._\-・]/gu, ' ').replace(/\s+/g, ' ').trim();
  return [...v].slice(0, max).join('').trim();
}
