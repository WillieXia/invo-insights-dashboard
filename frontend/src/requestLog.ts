export interface RequestFailure {
  id: number;
  at: string;
  path: string;
  status: number | null;
  message: string;
  retryAfter: string | null;
}

export type FailureInput = Omit<RequestFailure, "id" | "at">;

export const MAX_FAILURES = 100;

export interface RequestLog {
  record: (failure: FailureInput) => void;
  list: () => readonly RequestFailure[];
  clear: () => void;
  subscribe: (listener: () => void) => () => void;
}

export function createRequestLog(cap: number = MAX_FAILURES, now: () => Date = () => new Date()): RequestLog {
  let entries: readonly RequestFailure[] = [];
  let nextId = 1;
  const listeners = new Set<() => void>();
  const emit = () => {
    for (const listener of listeners) listener();
  };
  return {
    record(failure) {
      entries = [{ id: nextId++, at: now().toISOString(), ...failure }, ...entries].slice(0, cap);
      emit();
    },
    list: () => entries,
    clear() {
      if (entries.length === 0) return;
      entries = [];
      emit();
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

export const requestLog = createRequestLog();
