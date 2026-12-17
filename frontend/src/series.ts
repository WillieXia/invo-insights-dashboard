export function movingAverage<T extends { bucket: string }>(
  rows: T[],
  keys: (keyof T)[],
  window: number,
  bucketMs: number,
): T[] {
  if (!rows.length) return rows;
  const times = rows.map((r) => Date.parse(r.bucket));
  const first = times[0];
  return rows.map((row, i) => {
    const start = Math.max(first, times[i] - (window - 1) * bucketMs);
    const buckets = Math.round((times[i] - start) / bucketMs) + 1;
    const next = { ...row };
    for (const key of keys) {
      let total = 0;
      for (let k = i; k >= 0 && times[k] >= start; k--) total += Number(rows[k][key]);
      (next as Record<keyof T, unknown>)[key] = total / buckets;
    }
    return next;
  });
}

export function zoomSlice<T extends { bucket: string }>(rows: T[], from: string, to: string): T[] {
  const a = rows.findIndex((r) => r.bucket === from);
  const b = rows.findIndex((r) => r.bucket === to);
  if (a < 0 || b < 0) return rows;
  return rows.slice(Math.min(a, b), Math.max(a, b) + 1);
}
