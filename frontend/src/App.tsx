import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { FilterBar, resolveFilters } from "./components/FilterBar";
import { KpiStrip } from "./components/KpiStrip";
import { OUTCOMES, RANGE_KEYS } from "./types";
import type { FilterOptions, Filters, Outcome, RangeKey, Summary } from "./types";

const REFRESH_MS = 60 * 60 * 1000;

function readFilters(): Filters {
  const p = new URLSearchParams(window.location.search);
  const from = p.get("from") ?? "";
  const to = p.get("to") ?? "";
  const rangeParam = p.get("range");
  const range: RangeKey = (RANGE_KEYS as readonly string[]).includes(rangeParam ?? "")
    ? (rangeParam as RangeKey)
    : from && to
      ? "custom"
      : "7d";
  return {
    range,
    from,
    to,
    sources: p.getAll("source"),
    outcomes: p.getAll("outcome").filter((o): o is Outcome => (OUTCOMES as readonly string[]).includes(o)),
  };
}

function writeFilters(f: Filters) {
  const p = new URLSearchParams();
  if (f.range === "custom") {
    if (f.from) p.set("from", f.from);
    if (f.to) p.set("to", f.to);
  } else {
    p.set("range", f.range);
  }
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

  const effective = useMemo(() => (options ? resolveFilters(options, filters) : null), [options, filters]);

  useEffect(() => {
    const controller = new AbortController();
    api
      .filterOptions(controller.signal)
      .then(setOptions)
      .catch((e: Error) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => controller.abort();
  }, [refreshTick]);

  useEffect(() => {
    const id = window.setInterval(() => setRefreshTick((t) => t + 1), REFRESH_MS);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    writeFilters(filters);
  }, [filters]);

  useEffect(() => {
    if (!effective || !effective.from || !effective.to) return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    api
      .summary(effective, controller.signal)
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
  }, [effective]);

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
