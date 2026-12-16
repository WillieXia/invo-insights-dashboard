import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { lastKnown } from "./diagnostics";
import type { DiagState } from "./diagnostics";

export function useDiagnostics(intervalMs: number) {
  const [state, setState] = useState<DiagState>({ kind: "loading" });
  const [loading, setLoading] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    api
      .diagnostics(controller.signal)
      .then((data) => {
        setState({ kind: "ok", data, at: new Date() });
        setLoading(false);
      })
      .catch((e: Error) => {
        if (controller.signal.aborted) return;
        setState((prev) => ({ kind: "unreachable", message: e.message, at: new Date(), last: lastKnown(prev) }));
        setLoading(false);
      });
    return () => controller.abort();
  }, [tick]);

  useEffect(() => {
    const poll = () => {
      if (!document.hidden) setTick((t) => t + 1);
    };
    const id = window.setInterval(poll, intervalMs);
    document.addEventListener("visibilitychange", poll);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [intervalMs]);

  const refresh = useCallback(() => setTick((t) => t + 1), []);
  return { state, loading, refresh };
}
