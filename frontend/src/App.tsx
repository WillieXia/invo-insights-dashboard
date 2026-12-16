import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { CallFeed } from "./components/CallFeed";
import { FilterBar, presetRange } from "./components/FilterBar";
import { KpiStrip } from "./components/KpiStrip";
import { OutcomesBySource } from "./components/OutcomesBySource";
import { VolumeChart } from "./components/VolumeChart";
import { OUTCOMES } from "./types";
import type {
  FilterOptions,
  Filters,
  Granularity,
  Outcome,
  SourceOutcomes,
  Summary,
  VolumePoint,
} from "./types";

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

function writeFilters(f: Filters, granularity: Granularity) {
  const p = new URLSearchParams();
  if (f.from) p.set("from", f.from);
  if (f.to) p.set("to", f.to);
  f.sources.forEach((s) => p.append("source", s));
  f.outcomes.forEach((o) => p.append("outcome", o));
  p.set("view", granularity);
  window.history.replaceState(null, "", `?${p.toString()}`);
}

export default function App() {
  const [options, setOptions] = useState<FilterOptions | null>(null);
  const [filters, setFilters] = useState<Filters>(readFilters);
  const [granularity, setGranularity] = useState<Granularity>(
    new URLSearchParams(window.location.search).get("view") === "hour" ? "hour" : "day",
  );
  const [summary, setSummary] = useState<Summary | null>(null);
  const [bySource, setBySource] = useState<SourceOutcomes[] | null>(null);
  const [volume, setVolume] = useState<VolumePoint[] | null>(null);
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
    writeFilters(filters, granularity);
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    Promise.all([
      api.summary(filters, controller.signal),
      api.outcomesBySource(filters, controller.signal),
      api.volume(filters, granularity, controller.signal),
    ])
      .then(([s, b, v]) => {
        setSummary(s);
        setBySource(b);
        setVolume(v);
        setLastUpdated(new Date());
        setLoading(false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setError(e.message);
        setLoading(false);
      });
    return () => controller.abort();
  }, [options, filters, granularity, refreshTick]);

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
      <div className="grid">
        <OutcomesBySource data={bySource} />
        <VolumeChart data={volume} granularity={granularity} onGranularityChange={setGranularity} />
      </div>
      {options && filters.from && filters.to && <CallFeed filters={filters} refreshTick={refreshTick} />}
    </div>
  );
}
