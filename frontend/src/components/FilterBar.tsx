import { useEffect, useRef } from "react";
import { shiftDate, shiftMonths } from "../period";
import { OUTCOMES, OUTCOME_COLORS, OUTCOME_LABELS } from "../types";
import type { Filters, Granularity, LoadedOptions, Outcome, RangeKey } from "../types";

interface Props {
  options: LoadedOptions;
  filters: Filters;
  onChange: (next: Filters) => void;
  granularity?: Granularity;
  hourlyAllowed?: boolean;
  onGranularityChange?: (g: Granularity) => void;
}

type PresetKey = Exclude<RangeKey, "custom">;

export const RANGE_LABELS: Record<RangeKey, string> = {
  "7d": "Last 7 days",
  "30d": "Last 30 days",
  "3m": "Last 3 months",
  "6m": "Last 6 months",
  "1y": "Last 1 year",
  custom: "Custom range",
};

const PRESET_SPAN: Record<PresetKey, { days?: number; months?: number }> = {
  "7d": { days: 7 },
  "30d": { days: 30 },
  "3m": { months: 3 },
  "6m": { months: 6 },
  "1y": { months: 12 },
};

export function presetRange(options: LoadedOptions, key: PresetKey): { from: string; to: string } {
  const to = options.max_date.slice(0, 10);
  const span = PRESET_SPAN[key];
  const from = span.days ? shiftDate(to, span.days - 1) : shiftDate(shiftMonths(to, span.months ?? 0), -1);
  const earliest = shiftDate(to, options.max_window_days - 1);
  return { from: from < earliest ? earliest : from, to };
}

export function formatDay(date: string): string {
  return new Date(`${date}T00:00:00Z`).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
}

export function resolveFilters(options: LoadedOptions, filters: Filters): Filters {
  return filters.range === "custom" ? filters : { ...filters, ...presetRange(options, filters.range) };
}

function toggle<T>(list: T[], item: T): T[] {
  return list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
}

function closeDropdown(target: EventTarget) {
  (target as HTMLElement).closest("details")?.removeAttribute("open");
}

function Icon({ name }: { name: "calendar" | "source" | "office" | "outcome" }) {
  const paths = {
    calendar: "M7 3v3M17 3v3M4 9h16M5 5h14a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z",
    source: "M4 6h16M7 12h10M10 18h4",
    office: "M12 21s-6-5.6-6-11a6 6 0 0 1 12 0c0 5.4-6 11-6 11zM12 12.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
    outcome: "M20 6 9 17l-5-5",
  };
  return (
    <svg className="pill-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path d={paths[name]} />
    </svg>
  );
}

export function FilterBar({ options, filters, onChange, granularity, hourlyAllowed, onGranularityChange }: Props) {
  const root = useRef<HTMLElement>(null);
  const resolved = resolveFilters(options, filters);
  const filtered = filters.sources.length > 0 || filters.locations.length > 0 || filters.outcomes.length > 0;
  const setDate = (field: "from" | "to", value: string) =>
    onChange({ ...resolved, range: "custom", [field]: value });
  const setRange = (key: RangeKey) =>
    onChange(key === "custom" ? { ...resolved, range: "custom" } : { ...filters, range: key });

  useEffect(() => {
    const onPointer = (e: PointerEvent) => {
      root.current?.querySelectorAll("details[open]").forEach((d) => {
        if (!d.contains(e.target as Node)) d.removeAttribute("open");
      });
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") root.current?.querySelectorAll("details[open]").forEach((d) => d.removeAttribute("open"));
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  return (
    <section className="hero-filters" aria-label="Filters" ref={root}>
      <details className="dropdown">
        <summary className="pill">
          <Icon name="calendar" />
          {RANGE_LABELS[filters.range]}
        </summary>
        <div className="dropdown-panel">
          <div className="dropdown-title">Date range</div>
          {(Object.keys(RANGE_LABELS) as RangeKey[]).map((k) => (
            <button
              key={k}
              type="button"
              className="option"
              aria-pressed={filters.range === k}
              onClick={(e) => {
                setRange(k);
                closeDropdown(e.currentTarget);
              }}
            >
              {RANGE_LABELS[k]}
            </button>
          ))}
        </div>
      </details>
      {filters.range === "custom" && (
        <>
          <label className="pill pill-date">
            From
            <input
              type="date"
              value={resolved.from}
              min={shiftDate(resolved.to, options.max_window_days - 1)}
              max={resolved.to || options.max_date.slice(0, 10)}
              onChange={(e) => setDate("from", e.target.value)}
            />
          </label>
          <label className="pill pill-date">
            To
            <input
              type="date"
              value={resolved.to}
              min={resolved.from || options.min_date.slice(0, 10)}
              max={options.max_date.slice(0, 10)}
              onChange={(e) => setDate("to", e.target.value)}
            />
          </label>
        </>
      )}
      <details className="dropdown">
        <summary className={`pill ${filters.sources.length ? "pill-active" : ""}`}>
          <Icon name="source" />
          {filters.sources.length ? "Sources" : "All sources"}
          {filters.sources.length > 0 && <span className="pill-count">{filters.sources.length}</span>}
        </summary>
        <div className="dropdown-panel">
          <div className="dropdown-title">Marketing sources</div>
          <div className="dropdown-list">
            {options.sources.map((s) => (
              <label key={s.id} className="check">
                <input
                  type="checkbox"
                  checked={filters.sources.includes(s.id)}
                  onChange={() => onChange({ ...filters, sources: toggle(filters.sources, s.id) })}
                />
                <span className="check-name">{s.name}</span>
                <span className="check-meta">{s.channel.replace(/_/g, " ")}</span>
              </label>
            ))}
          </div>
          <div className="dropdown-foot">
            <button type="button" onClick={() => onChange({ ...filters, sources: options.sources.map((s) => s.id) })}>
              Select all
            </button>
            <button type="button" onClick={() => onChange({ ...filters, sources: [] })}>
              Clear
            </button>
          </div>
        </div>
      </details>
      <details className="dropdown">
        <summary className={`pill ${filters.locations.length ? "pill-active" : ""}`}>
          <Icon name="office" />
          {filters.locations.length ? "Offices" : "All offices"}
          {filters.locations.length > 0 && <span className="pill-count">{filters.locations.length}</span>}
        </summary>
        <div className="dropdown-panel">
          <div className="dropdown-title">Offices</div>
          <div className="dropdown-list">
            {options.locations.map((l) => (
              <label key={l.id} className="check">
                <input
                  type="checkbox"
                  checked={filters.locations.includes(l.id)}
                  onChange={() => onChange({ ...filters, locations: toggle(filters.locations, l.id) })}
                />
                <span className="check-name">{l.name}</span>
                <span className="check-meta">{l.timezone.replace("America/", "").replace(/_/g, " ")}</span>
              </label>
            ))}
          </div>
          <div className="dropdown-foot">
            <button type="button" onClick={() => onChange({ ...filters, locations: [] })}>
              Show all offices
            </button>
          </div>
        </div>
      </details>
      <details className="dropdown">
        <summary className={`pill ${filters.outcomes.length ? "pill-active" : ""}`}>
          <Icon name="outcome" />
          {filters.outcomes.length ? "Outcomes" : "All outcomes"}
          {filters.outcomes.length > 0 && <span className="pill-count">{filters.outcomes.length}</span>}
        </summary>
        <div className="dropdown-panel">
          <div className="dropdown-title">Call outcomes</div>
          <div className="dropdown-list">
            {OUTCOMES.map((o: Outcome) => (
              <label key={o} className="check">
                <input
                  type="checkbox"
                  checked={filters.outcomes.includes(o)}
                  onChange={() => onChange({ ...filters, outcomes: toggle(filters.outcomes, o) })}
                />
                <span className="dot" style={{ background: OUTCOME_COLORS[o] }} aria-hidden="true" />
                <span className="check-name">{OUTCOME_LABELS[o]}</span>
              </label>
            ))}
          </div>
          <div className="dropdown-foot">
            <button type="button" onClick={() => onChange({ ...filters, outcomes: [...OUTCOMES] })}>
              Select all
            </button>
            <button type="button" onClick={() => onChange({ ...filters, outcomes: [] })}>
              Clear
            </button>
          </div>
        </div>
      </details>
      {onGranularityChange && (
      <div className="segmented pill-segmented" role="group" aria-label="Chart granularity">
        <button
          type="button"
          aria-pressed={granularity === "hour"}
          disabled={!hourlyAllowed}
          title={hourlyAllowed ? "Show charts by hour" : "Hourly view is available for ranges up to 31 days"}
          onClick={() => onGranularityChange("hour")}
        >
          Hourly
        </button>
        <button type="button" aria-pressed={granularity === "day"} onClick={() => onGranularityChange("day")}>
          Daily
        </button>
      </div>
      )}
      {options.has_pseudo && (
        <label className="pill switch">
          <input
            type="checkbox"
            checked={filters.pseudo}
            onChange={(e) => onChange({ ...filters, pseudo: e.target.checked })}
          />
          <span className="switch-track" aria-hidden="true" />
          Pseudo data
        </label>
      )}
      {filtered && (
        <button type="button" className="pill pill-clear" onClick={() => onChange({ ...filters, sources: [], locations: [], outcomes: [] })}>
          Clear filters
        </button>
      )}
    </section>
  );
}
