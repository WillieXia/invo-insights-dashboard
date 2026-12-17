import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { CallTrend } from "./components/CallTrend";
import { DiagnosticsView } from "./components/DiagnosticsView";
import { FilterBar, RANGE_LABELS, formatDay, resolveFilters } from "./components/FilterBar";
import { FunnelStrip } from "./components/FunnelStrip";
import type { SourceMetric } from "./components/SourceTrend";
import { InsightsView } from "./components/InsightsView";
import { Hero } from "./components/Hero";
import { OfficeTable } from "./components/OfficeTable";
import { ReturnBySource } from "./components/ReturnBySource";
import { SpendStrip } from "./components/SpendStrip";
import { POLL_BACKGROUND_MS, POLL_VISIBLE_MS, formatUtc, hintLabel, toneOf } from "./diagnostics";
import { compareSummaries, comparisonWindows, spendDeltas } from "./period";
import type { ComparisonWindows, PriorResult } from "./period";
import { paidTotals, spendMetrics, validity } from "./spend";
import { summarize } from "./summarize";
import { useDebounced } from "./useDebounced";
import { useDiagnostics } from "./useDiagnostics";
import { OUTCOMES, RANGE_KEYS, SOURCE_ID_PATTERN, hasData } from "./types";
import type {
  FilterOptions,
  Filters,
  Granularity,
  HistoryPoint,
  KpiSummary,
  OfficeMetrics,
  Outcome,
  RangeKey,
  SourceHistoryPoint,
  SourceOutcomes,
  VolumePoint,
} from "./types";

const REFRESH_MS = 60 * 60 * 1000;
const FILTER_DEBOUNCE_MS = 250;

interface Snapshot {
  filters: Filters;
  windows: ComparisonWindows | null;
}
const HOURLY_MAX_DAYS = 31;

type Tab = "dashboard" | "insights" | "diagnostics";
type Feed = "sources" | "prior" | "offices" | "history" | "sourceHistory" | "volume";

const IDLE_FEEDS: Record<Feed, boolean> = {
  sources: false,
  prior: false,
  offices: false,
  history: false,
  sourceHistory: false,
  volume: false,
};

function readTab(): Tab {
  const tab = new URLSearchParams(window.location.search).get("tab");
  return tab === "diagnostics" || tab === "insights" ? tab : "dashboard";
}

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
    locations: p.getAll("location").filter((l) => SOURCE_ID_PATTERN.test(l)),
    outcomes: p.getAll("outcome").filter((o): o is Outcome => (OUTCOMES as readonly string[]).includes(o)),
    pseudo: p.get("pseudo") === "1",
  };
}

function writeFilters(f: Filters, granularity: Granularity, tab: Tab) {
  const p = new URLSearchParams();
  if (f.range === "custom") {
    if (f.from) p.set("from", f.from);
    if (f.to) p.set("to", f.to);
  } else {
    p.set("range", f.range);
  }
  f.sources.forEach((s) => p.append("source", s));
  f.locations.forEach((l) => p.append("location", l));
  f.outcomes.forEach((o) => p.append("outcome", o));
  if (f.pseudo) p.set("pseudo", "1");
  p.set("view", granularity);
  if (tab !== "dashboard") p.set("tab", tab);
  window.history.replaceState(null, "", `?${p.toString()}`);
}

function requestKey(filters: Filters | undefined, granularity: Granularity | null): string {
  return JSON.stringify([filters ?? null, granularity]);
}

export default function App() {
  const [tab, setTab] = useState<Tab>(readTab);
  const [options, setOptions] = useState<FilterOptions | null>(null);
  const [optionsPseudo, setOptionsPseudo] = useState<boolean | null>(null);
  const [filters, setFilters] = useState<Filters>(readFilters);
  const [granularity, setGranularity] = useState<Granularity>(
    new URLSearchParams(window.location.search).get("view") === "hour" ? "hour" : "day",
  );
  const [summary, setSummary] = useState<KpiSummary | null>(null);
  const [bySource, setBySource] = useState<SourceOutcomes[] | null>(null);
  const [history, setHistory] = useState<{ key: string; points: HistoryPoint[] } | null>(null);
  const [sourceHistory, setSourceHistory] = useState<{ key: string; rows: SourceHistoryPoint[] } | null>(null);
  const [offices, setOffices] = useState<{ key: string; rows: OfficeMetrics[] } | null>(null);
  const [funnelOpen, setFunnelOpen] = useState<SourceMetric | null>(null);
  const funnelExpanded = funnelOpen !== null;
  const [volume, setVolume] = useState<VolumePoint[] | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [pending, setPending] = useState<Record<Feed, boolean>>(IDLE_FEEDS);
  const loading = pending.sources;
  const mark = useCallback(
    (feed: Feed, on: boolean) => setPending((p) => (p[feed] === on ? p : { ...p, [feed]: on })),
    [],
  );
  const [error, setError] = useState<string | null>(null);
  const [summaryFor, setSummaryFor] = useState<Snapshot | null>(null);
  const [priorResult, setPriorResult] = useState<{ for: Snapshot; result: PriorResult } | null>(null);

  const loaded = options && hasData(options) ? options : null;
  const effective = useMemo(() => (loaded ? resolveFilters(loaded, filters) : null), [loaded, filters]);
  const snapshot = useMemo<Snapshot | null>(() => {
    if (!effective || !loaded) return null;
    const consistent = optionsPseudo === effective.pseudo;
    return {
      filters: effective,
      windows: consistent ? comparisonWindows(effective.from, effective.to, loaded.min_date, loaded.max_date) : null,
    };
  }, [effective, loaded, optionsPseudo]);
  const settled = useDebounced(snapshot, FILTER_DEBOUNCE_MS);
  const requested = settled?.filters ?? null;
  const windows = settled?.windows ?? null;
  const hourlyAllowed = !requested || !requested.from || !requested.to || spanDays(requested.from, requested.to) <= HOURLY_MAX_DAYS;
  const volumeGranularity: Granularity = hourlyAllowed ? granularity : "day";

  useEffect(() => {
    const controller = new AbortController();
    const pseudo = filters.pseudo;
    api
      .filterOptions(pseudo, controller.signal)
      .then((o) => {
        setOptions(o);
        setOptionsPseudo(pseudo);
      })
      .catch((e: Error) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => controller.abort();
  }, [refreshTick, filters.pseudo]);

  useEffect(() => {
    if (!options) return;
    const known = new Set(options.sources.map((s) => s.id));
    const offices = new Set(options.locations.map((l) => l.id));
    setFilters((f) => {
      const kept = f.sources.filter((s) => known.has(s));
      const keptOffices = f.locations.filter((l) => offices.has(l));
      return kept.length === f.sources.length && keptOffices.length === f.locations.length
        ? f
        : { ...f, sources: kept, locations: keptOffices };
    });
  }, [options]);

  useEffect(() => {
    const id = window.setInterval(() => setRefreshTick((t) => t + 1), REFRESH_MS);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    writeFilters(filters, granularity, tab);
  }, [filters, granularity, tab]);

  useEffect(() => {
    if (!settled || !settled.windows || !settled.filters.from || !settled.filters.to) return;
    const { filters: current, windows: span } = settled;
    const controller = new AbortController();
    mark("sources", true);
    setError(null);
    api
      .outcomesBySource({ ...current, to: span.currentTo }, controller.signal)
      .then((b) => {
        setSummary(summarize(b));
        setSummaryFor(settled);
        setBySource(b);
        setLastUpdated(new Date());
        mark("sources", false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setError(e.message);
        mark("sources", false);
      });
    return () => {
      controller.abort();
      mark("sources", false);
    };
  }, [settled, mark]);

  useEffect(() => {
    if (!settled || !settled.windows || !settled.filters.from || !settled.filters.to) return;
    const { filters: current, windows: span } = settled;
    const controller = new AbortController();
    const key = requestKey(settled.filters, null);
    mark("offices", true);
    api
      .offices({ ...current, to: span.currentTo }, controller.signal)
      .then((rows) => {
        setOffices({ key, rows });
        mark("offices", false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setOffices(null);
        setError(e.message);
        mark("offices", false);
      });
    return () => {
      controller.abort();
      mark("offices", false);
    };
  }, [settled, mark]);

  useEffect(() => {
    if (!settled || !settled.windows || !settled.filters.from || !settled.filters.to) return;
    const { filters: current, windows: span } = settled;
    const controller = new AbortController();
    const key = requestKey(settled.filters, volumeGranularity);
    mark("history", true);
    api
      .history({ ...current, to: span.currentTo }, volumeGranularity, controller.signal)
      .then((points) => {
        setHistory({ key, points });
        mark("history", false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setHistory(null);
        setError(e.message);
        mark("history", false);
      });
    return () => {
      controller.abort();
      mark("history", false);
    };
  }, [settled, volumeGranularity, mark]);

  useEffect(() => {
    if (!funnelExpanded || !settled || !settled.windows || !settled.filters.from || !settled.filters.to) return;
    const { filters: current, windows: span } = settled;
    const controller = new AbortController();
    const key = requestKey(settled.filters, volumeGranularity);
    mark("sourceHistory", true);
    api
      .sourceHistory({ ...current, to: span.currentTo }, volumeGranularity, controller.signal)
      .then((rows) => {
        setSourceHistory({ key, rows });
        mark("sourceHistory", false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setSourceHistory(null);
        setError(e.message);
        mark("sourceHistory", false);
      });
    return () => {
      controller.abort();
      mark("sourceHistory", false);
    };
  }, [settled, volumeGranularity, funnelExpanded, mark]);

  useEffect(() => {
    if (!requested || !requested.from || !requested.to) return;
    const controller = new AbortController();
    mark("volume", true);
    api
      .volume(requested, volumeGranularity, controller.signal)
      .then((points) => {
        setVolume(points);
        mark("volume", false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setError(e.message);
        mark("volume", false);
      });
    return () => {
      controller.abort();
      mark("volume", false);
    };
  }, [requested, volumeGranularity, mark]);

  useEffect(() => {
    if (!settled || !settled.windows || !settled.filters.from || !settled.filters.to) {
      setPriorResult(null);
      return;
    }
    const prior = settled.windows.prior;
    if (!prior) {
      setPriorResult({ for: settled, result: { status: "none" } });
      return;
    }
    const controller = new AbortController();
    setPriorResult(null);
    mark("prior", true);
    api
      .outcomesBySource({ ...settled.filters, from: prior.from, to: prior.to }, controller.signal)
      .then((b) => {
        setPriorResult({ for: settled, result: { status: "ok", summary: summarize(b), rows: b } });
        mark("prior", false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setPriorResult({ for: settled, result: { status: "error" } });
        setError(`Prior-period comparison failed: ${e.message}`);
        mark("prior", false);
      });
    return () => {
      controller.abort();
      mark("prior", false);
    };
  }, [settled, mark]);

  const refresh = useCallback(() => setRefreshTick((t) => t + 1), []);
  const diagnostics = useDiagnostics(tab === "diagnostics" ? POLL_VISIBLE_MS : POLL_BACKGROUND_MS);
  const refreshDiagnostics = diagnostics.refresh;
  const showTab = useCallback(
    (next: Tab) => {
      setTab(next);
      if (next === "diagnostics") refreshDiagnostics();
      window.scrollTo({ top: 0 });
    },
    [refreshDiagnostics],
  );
  const hint = hintLabel(diagnostics.state);
  const paired = summary && summaryFor === settled && priorResult?.for === settled ? priorResult.result : null;
  const comparison = summary && paired ? compareSummaries(summary, paired) : null;
  const compareLabel = windows?.prior?.label ?? null;
  const historyKey = requestKey(settled?.filters, volumeGranularity);
  const historyPoints = history && history.key === historyKey ? history.points : null;
  const officeRows = offices && offices.key === requestKey(settled?.filters, null) ? offices.rows : null;
  const valid = useMemo(() => validity(requested?.outcomes ?? []), [requested]);
  const spend = useMemo(() => (bySource ? spendMetrics(paidTotals(bySource), valid) : null), [bySource, valid]);
  const priorSpend = paired?.status === "ok" ? spendMetrics(paidTotals(paired.rows), valid) : null;
  const spendChange = spend && paired && comparison ? spendDeltas(spend, priorSpend) : null;
  const waiting = snapshot !== settled || settled === null;
  const sourcesBusy = waiting || pending.sources || summary === null;
  const priorBusy = sourcesBusy || pending.prior;
  const volumeBusy = waiting || pending.volume || volume === null;
  const historyBusy = waiting || pending.history || historyPoints === null;
  const officesBusy = waiting || pending.offices || officeRows === null;
  const sourceHistoryBusy = funnelExpanded && (waiting || pending.sourceHistory);

  return (
    <div className="shell">
      <nav className="topnav" aria-label="Dashboard">
        <div className="topnav-inner">
          <a className="brand" href="#top">
            <span className="brand-mark" aria-hidden="true" />
            INVO Insights
          </a>
          <div className="view-tabs segmented" role="group" aria-label="View">
            <button type="button" aria-pressed={tab === "dashboard"} onClick={() => showTab("dashboard")}>
              Overview
            </button>
            <button type="button" aria-pressed={tab === "insights"} onClick={() => showTab("insights")}>
              Insights
            </button>
            <button type="button" aria-pressed={tab === "diagnostics"} onClick={() => showTab("diagnostics")}>
              Diagnostics
            </button>
          </div>
          {tab === "dashboard" && (
            <div className="topnav-links">
              <a href="#top" aria-current="page">
                Overview
              </a>
              <a href="#sources">Sources</a>
              <a href="#volume">Volume</a>
            </div>
          )}
          <div className="topnav-status">
            {tab !== "diagnostics" ? (
              <>
                {hint && (
                  <button
                    type="button"
                    className={`diag-hint diag-hint-${toneOf(diagnostics.state)}`}
                    onClick={() => showTab("diagnostics")}
                    title="Open diagnostics"
                  >
                    <span className="diag-hint-dot" aria-hidden="true" />
                    {hint}
                  </button>
                )}
                <span className="muted" aria-live="polite">
                  {loading ? "Updating..." : lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString()}` : ""}
                </span>
                <button type="button" className="button" onClick={refresh} disabled={loading}>
                  Refresh
                </button>
              </>
            ) : (
              <>
                <span className="muted" aria-live="polite">
                  {diagnostics.loading
                    ? "Checking..."
                    : diagnostics.state.kind === "loading"
                      ? ""
                      : `Polled ${formatUtc(diagnostics.state.at.toISOString())} · every ${POLL_VISIBLE_MS / 1000} s`}
                </span>
                <button
                  type="button"
                  className="button"
                  onClick={diagnostics.refresh}
                  disabled={diagnostics.loading}
                >
                  Refresh
                </button>
              </>
            )}
          </div>
        </div>
      </nav>
      {tab === "diagnostics" ? (
        <main className="app" id="top">
          <DiagnosticsView state={diagnostics.state} />
        </main>
      ) : tab === "insights" ? (
        <main className="app" id="top">
          {options && !loaded && <p className="empty">No calls have been loaded yet.</p>}
          {loaded && effective && (
            <section className="hero hero-compact" aria-label="Insights filters">
              <div className="hero-bg" aria-hidden="true">
                <div className="hero-bubble hero-bubble-a" />
                <div className="hero-bubble hero-bubble-b" />
              </div>
              <div className="hero-main">
                <div className="hero-eyebrow">Insights · {RANGE_LABELS[filters.range]}</div>
                <p className="hero-sub">
                  {formatDay(effective.from)} to {formatDay(effective.to)} · Patterns behind the numbers, from real calls
                </p>
              </div>
              <div className="hero-controls">
                <FilterBar options={loaded} filters={filters} onChange={setFilters} />
              </div>
            </section>
          )}
          {loaded?.has_pseudo && filters.pseudo && (
            <p className="pseudo-banner" role="status">
              Pseudo data is included, so these charts mix synthetic and real calls.
            </p>
          )}
          <InsightsView filters={requested} refreshTick={refreshTick} />
        </main>
      ) : (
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
              sources={bySource}
              priorSources={paired?.status === "ok" ? paired.rows : null}
              roasValid={valid.perBooking}
              busy={priorBusy}
            >
              <FilterBar
                options={loaded}
                filters={filters}
                onChange={setFilters}
                granularity={volumeGranularity}
                hourlyAllowed={hourlyAllowed}
                onGranularityChange={setGranularity}
              />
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
          <FunnelStrip
            summary={summary}
            deltas={comparison?.deltas ?? null}
            label={compareLabel}
            emptyText={comparison?.emptyText ?? ""}
            sources={bySource}
            history={sourceHistory && sourceHistory.key === historyKey ? sourceHistory.rows : null}
            granularity={volumeGranularity}
            open={funnelOpen}
            onOpen={setFunnelOpen}
            busy={priorBusy}
            historyBusy={sourceHistoryBusy}
          />
          <span id="sources" />
          <CallTrend
            data={volume}
            granularity={volumeGranularity}
            realStart={filters.pseudo ? (loaded?.real_start ?? null) : null}
            sources={bySource && bySource.filter((x) => x.total > 0)}
            busy={volumeBusy}
            sourcesBusy={sourcesBusy}
          />
          <SpendStrip
            metrics={spend}
            deltas={spendChange}
            label={compareLabel}
            emptyText={comparison?.emptyText ?? ""}
            filtered={(requested?.outcomes.length ?? 0) > 0}
            officeShare={(requested?.locations.length ?? 0) > 0}
            history={historyPoints}
            granularity={volumeGranularity}
            valid={valid}
            busy={priorBusy}
            historyBusy={historyBusy}
          />
          <ReturnBySource data={bySource} valid={valid} busy={sourcesBusy} />
          <OfficeTable data={officeRows} valid={valid} busy={officesBusy} />
        </main>
      )}
    </div>
  );
}
