import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { FilterBar, presetRange } from "./components/FilterBar";
import { KpiStrip } from "./components/KpiStrip";
import { OUTCOMES } from "./types";
import type { FilterOptions, Filters, Outcome, Summary } from "./types";

const REFRESH_MS = 60 * 60 * 1000;

function readFilters(): Filters {
  const p = new URLSearchParams(window.location.search);
  return {
    from: p.get("from") ?? "",
    to: p.get("to") ?? "",
    sources: p.getAll("source"),
    outcomes: p.getAll("outcome").filter((o): o is Outcome => (OUTCOMES as readonly string[]).includes(o)),
  };
}

function writeFilters(f: Filters) {
  const p = new URLSearchParams();
  if (f.from) p.set("from", f.from);
  if (f.to) p.set("to", f.to);
  f.sources.forEach((s) => p.append("source", s));
  f.outcomes.forEach((o) => p.append("outcome", o));
  window.history.replaceState(null, "", `?${p.toString()}`);
}

export default function App() {
  const [options, setOptions] = useState<FilterOptions | null>(null);
  const [filters, setFilters] = useState<Filters>(readFilters);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api
      .filterOptions(controller.signal)
      .then((o) => {
        setOptions(o);
        setFilters((f) => (f.from && f.to ? f : { ...f, ...presetRange(o, 7) }));
      })
      .catch((e: Error) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const id = window.setInterval(() => setRefreshTick((t) => t + 1), REFRESH_MS);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    if (!options || !filters.from || !filters.to) return;
    writeFilters(filters);
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    api
      .summary(filters, controller.signal)
      .then((s) => {
        setSummary(s);
        setLastUpdated(new Date());
        setLoading(false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setError(e.message);
        setLoading(false);
      });
    return () => controller.abort();
  }, [options, filters, refreshTick]);

  const refresh = useCallback(() => setRefreshTick((t) => t + 1), []);

  return (
    <div className="app">
      <header className="app-header">
        <h1>INVO Insights</h1>
        <p className="muted">Inbound call performance by marketing source</p>
      </header>
      {options && (
        <FilterBar
          options={options}
          filters={filters}
          onChange={setFilters}
          onRefresh={refresh}
          lastUpdated={lastUpdated}
          loading={loading}
        />
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <KpiStrip summary={summary} />
    </div>
  );
}
