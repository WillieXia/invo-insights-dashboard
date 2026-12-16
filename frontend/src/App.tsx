import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { CallFeed } from "./components/CallFeed";
import { FilterBar, RANGE_LABELS, formatDay, resolveFilters } from "./components/FilterBar";
import { Hero } from "./components/Hero";
import { KpiStrip } from "./components/KpiStrip";
import { OutcomeMix } from "./components/OutcomeMix";
import { OutcomesBySource } from "./components/OutcomesBySource";
import { VolumeChart } from "./components/VolumeChart";
import { compareSummaries, comparisonWindows } from "./period";
import type { PriorResult } from "./period";
import { summarize } from "./summarize";
import { useDebounced } from "./useDebounced";
import { OUTCOMES, RANGE_KEYS, SOURCE_ID_PATTERN, hasData } from "./types";
import type {
  FilterOptions,
  Filters,
  Granularity,
  KpiSummary,
  Outcome,
  RangeKey,
  SourceOutcomes,
  VolumePoint,
} from "./types";

const REFRESH_MS = 60 * 60 * 1000;
const FILTER_DEBOUNCE_MS = 250;
const HOURLY_MAX_DAYS = 7;

function spanDays(from: string, to: string): number {
  return (Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000 + 1;
}

function formatStart(iso: string): string {
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
}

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
    sources: p.getAll("source").filter((s) => SOURCE_ID_PATTERN.test(s)),
    outcomes: p.getAll("outcome").filter((o): o is Outcome => (OUTCOMES as readonly string[]).includes(o)),
    pseudo: p.get("pseudo") === "1",
  };
}

function writeFilters(f: Filters, granularity: Granularity) {
  const p = new URLSearchParams();
  if (f.range === "custom") {
    if (f.from) p.set("from", f.from);
    if (f.to) p.set("to", f.to);
  } else {
    p.set("range", f.range);
  }
  f.sources.forEach((s) => p.append("source", s));
  f.outcomes.forEach((o) => p.append("outcome", o));
  if (f.pseudo) p.set("pseudo", "1");
  p.set("view", granularity);
  window.history.replaceState(null, "", `?${p.toString()}`);
}

export default function App() {
  const [options, setOptions] = useState<FilterOptions | null>(null);
  const [filters, setFilters] = useState<Filters>(readFilters);
  const [granularity, setGranularity] = useState<Granularity>(
    new URLSearchParams(window.location.search).get("view") === "hour" ? "hour" : "day",
  );
  const [summary, setSummary] = useState<KpiSummary | null>(null);
  const [bySource, setBySource] = useState<SourceOutcomes[] | null>(null);
  const [volume, setVolume] = useState<VolumePoint[] | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [summaryFor, setSummaryFor] = useState<Filters | null>(null);
  const [priorResult, setPriorResult] = useState<{ for: Filters; result: PriorResult } | null>(null);

  const loaded = options && hasData(options) ? options : null;
  const effective = useMemo(() => (loaded ? resolveFilters(loaded, filters) : null), [loaded, filters]);
  const requested = useDebounced(effective, FILTER_DEBOUNCE_MS);
  const hourlyAllowed = !requested || !requested.from || !requested.to || spanDays(requested.from, requested.to) <= HOURLY_MAX_DAYS;
  const volumeGranularity: Granularity = hourlyAllowed ? granularity : "day";
  const earliest = loaded?.min_date ?? null;
  const latest = loaded?.max_date;
  const windows = useMemo(
    () =>
      requested && earliest
        ? comparisonWindows(requested.from, requested.to, earliest, latest)
        : null,
    [requested, earliest, latest],
  );
  const prior = windows?.prior ?? null;

  useEffect(() => {
    const controller = new AbortController();
    api
      .filterOptions(filters.pseudo, controller.signal)
      .then(setOptions)
      .catch((e: Error) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => controller.abort();
  }, [refreshTick, filters.pseudo]);

  useEffect(() => {
    if (!options) return;
    const known = new Set(options.sources.map((s) => s.id));
    setFilters((f) => {
      const kept = f.sources.filter((s) => known.has(s));
      return kept.length === f.sources.length ? f : { ...f, sources: kept };
    });
  }, [options]);

  useEffect(() => {
    const id = window.setInterval(() => setRefreshTick((t) => t + 1), REFRESH_MS);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    writeFilters(filters, granularity);
  }, [filters, granularity]);

  useEffect(() => {
    if (!requested || !requested.from || !requested.to || !windows) return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    api
      .outcomesBySource({ ...requested, to: windows.currentTo }, controller.signal)
      .then((b) => {
        setSummary(summarize(b));
        setSummaryFor(requested);
        setBySource(b);
        setLastUpdated(new Date());
        setLoading(false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setError(e.message);
        setLoading(false);
      });
    return () => controller.abort();
  }, [requested, windows]);

  useEffect(() => {
    if (!requested || !requested.from || !requested.to) return;
    const controller = new AbortController();
    api
      .volume(requested, volumeGranularity, controller.signal)
      .then(setVolume)
      .catch((e: Error) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => controller.abort();
  }, [requested, volumeGranularity]);

  useEffect(() => {
    if (!requested || !requested.from || !requested.to) {
      setPriorResult(null);
      return;
    }
    if (!prior) {
      setPriorResult({ for: requested, result: { status: "none" } });
      return;
    }
    const controller = new AbortController();
    setPriorResult(null);
    api
      .outcomesBySource({ ...requested, from: prior.from, to: prior.to }, controller.signal)
      .then((b) => setPriorResult({ for: requested, result: { status: "ok", summary: summarize(b) } }))
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setPriorResult({ for: requested, result: { status: "error" } });
        setError(`Prior-period comparison failed: ${e.message}`);
      });
    return () => controller.abort();
  }, [requested, prior]);

  const refresh = useCallback(() => setRefreshTick((t) => t + 1), []);
  const paired = summary && summaryFor === requested && priorResult?.for === requested ? priorResult.result : null;
  const comparison = summary && paired ? compareSummaries(summary, paired) : null;
  const compareLabel = prior?.label ?? null;

  return (
    <div className="shell">
      <nav className="topnav" aria-label="Dashboard">
        <div className="topnav-inner">
          <a className="brand" href="#top">
            <span className="brand-mark" aria-hidden="true" />
            INVO Insights
          </a>
          <div className="topnav-links">
            <a href="#top" aria-current="page">
              Overview
            </a>
            <a href="#sources">Sources</a>
            <a href="#volume">Volume</a>
            <a href="#calls">Calls</a>
          </div>
          <div className="topnav-status">
            <span className="muted" aria-live="polite">
              {loading ? "Updating..." : lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString()}` : ""}
            </span>
            <button type="button" className="button" onClick={refresh} disabled={loading}>
              Refresh
            </button>
          </div>
        </div>
      </nav>
      <main className="app" id="top">
        {options && !loaded && <p className="empty">No calls have been loaded yet.</p>}
        {loaded && effective && (
          <Hero
            summary={summary}
            delta={comparison ? comparison.deltas.revenue : undefined}
            emptyText={comparison?.emptyText ?? ""}
            label={compareLabel}
            rangeLabel={RANGE_LABELS[filters.range]}
            dates={`${formatDay(effective.from)} to ${formatDay(effective.to)} · Inbound call performance by marketing source`}
            volume={volume}
          >
            <FilterBar options={loaded} filters={filters} onChange={setFilters} />
          </Hero>
        )}
        {loaded?.has_pseudo && filters.pseudo && (
          <p className="pseudo-banner" role="status">
            Pseudo data is included.{" "}
            {loaded.real_start
              ? `Calls before ${formatStart(loaded.real_start)} are synthetic test data, not real calls.`
              : "Every call shown is synthetic test data, not a real call."}
          </p>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <KpiStrip
          summary={summary}
          deltas={comparison?.deltas ?? null}
          label={compareLabel}
          emptyText={comparison?.emptyText ?? ""}
        />
        <div className="grid">
          <OutcomeMix data={bySource} />
          <VolumeChart
            data={volume}
            granularity={volumeGranularity}
            hourlyAllowed={hourlyAllowed}
            onGranularityChange={setGranularity}
            realStart={filters.pseudo ? (loaded?.real_start ?? null) : null}
          />
        </div>
        <OutcomesBySource data={bySource} />
        {requested && requested.from && requested.to && <CallFeed filters={requested} />}
      </main>
    </div>
  );
}
