import { shiftDate, shiftMonths } from "../period";
import { OUTCOMES, OUTCOME_COLORS, OUTCOME_LABELS } from "../types";
import type { Filters, LoadedOptions, Outcome, RangeKey } from "../types";

interface Props {
  options: LoadedOptions;
  filters: Filters;
  onChange: (next: Filters) => void;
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

export function FilterBar({ options, filters, onChange }: Props) {
  const resolved = resolveFilters(options, filters);
  const filtered = filters.sources.length > 0 || filters.outcomes.length > 0;
  const setDate = (field: "from" | "to", value: string) =>
    onChange({ ...resolved, range: "custom", [field]: value });
  const setRange = (key: RangeKey) =>
    onChange(key === "custom" ? { ...resolved, range: "custom" } : { ...filters, range: key });

  return (
    <section className="hero-filters" aria-label="Filters">
      <label className="pill pill-select">
        <span className="sr-only">Date range</span>
        <select value={filters.range} onChange={(e) => setRange(e.target.value as RangeKey)}>
          {(Object.keys(RANGE_LABELS) as RangeKey[]).map((k) => (
            <option key={k} value={k}>
              {RANGE_LABELS[k]}
            </option>
          ))}
        </select>
      </label>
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
        <summary className="pill">
          {filters.sources.length ? `${filters.sources.length} sources` : "All sources"}
        </summary>
        <div className="dropdown-panel">
          {options.sources.map((s) => (
            <label key={s.id} className="check">
              <input
                type="checkbox"
                checked={filters.sources.includes(s.id)}
                onChange={() => onChange({ ...filters, sources: toggle(filters.sources, s.id) })}
              />
              {s.name}
            </label>
          ))}
        </div>
      </details>
      <details className="dropdown">
        <summary className="pill">
          {filters.outcomes.length ? `${filters.outcomes.length} outcomes` : "All outcomes"}
        </summary>
        <div className="dropdown-panel">
          {OUTCOMES.map((o: Outcome) => (
            <label key={o} className="check">
              <input
                type="checkbox"
                checked={filters.outcomes.includes(o)}
                onChange={() => onChange({ ...filters, outcomes: toggle(filters.outcomes, o) })}
              />
              <span className="dot" style={{ background: OUTCOME_COLORS[o] }} aria-hidden="true" />
              {OUTCOME_LABELS[o]}
            </label>
          ))}
        </div>
      </details>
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
        <button type="button" className="pill pill-clear" onClick={() => onChange({ ...filters, sources: [], outcomes: [] })}>
          Clear filters
        </button>
      )}
    </section>
  );
}
