export function movingAverage<T extends object>(rows: T[], keys: (keyof T)[], window: number): T[] {
  return rows.map((row, i) => {
    const from = Math.max(0, i - window + 1);
    const slice = rows.slice(from, i + 1);
    const next = { ...row };
    for (const key of keys) {
      const total = slice.reduce((sum, r) => sum + Number(r[key]), 0);
      (next as Record<keyof T, unknown>)[key] = total / slice.length;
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
