import { OUTCOMES, OUTCOME_LABELS } from "../types";
import type { Filters, LoadedOptions, Outcome, RangeKey } from "../types";

interface Props {
  options: LoadedOptions;
  filters: Filters;
  onChange: (next: Filters) => void;
  onRefresh: () => void;
  lastUpdated: Date | null;
  loading: boolean;
}

type PresetKey = Exclude<RangeKey, "custom">;

const RANGE_OPTIONS: { key: RangeKey; label: string }[] = [
  { key: "7d", label: "Last 7 days" },
  { key: "30d", label: "Last 30 days" },
  { key: "3m", label: "Last 3 months" },
  { key: "6m", label: "Last 6 months" },
  { key: "1y", label: "Last 1 year" },
  { key: "custom", label: "Custom range" },
];

const PRESET_SPAN: Record<PresetKey, { days?: number; months?: number }> = {
  "7d": { days: 7 },
  "30d": { days: 30 },
  "3m": { months: 3 },
  "6m": { months: 6 },
  "1y": { months: 12 },
};

function shiftDate(date: string, days: number): string {
  return new Date(Date.parse(`${date}T00:00:00Z`) - days * 86_400_000).toISOString().slice(0, 10);
}

function shiftMonths(date: string, months: number): string {
  const [y, m, d] = date.split("-").map(Number);
  const target = new Date(Date.UTC(y, m - 1 - months, 1));
  const lastDay = new Date(Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0)).getUTCDate();
  target.setUTCDate(Math.min(d, lastDay));
  return target.toISOString().slice(0, 10);
}

export function presetRange(options: LoadedOptions, key: PresetKey): { from: string; to: string } {
  const to = options.max_date.slice(0, 10);
  const span = PRESET_SPAN[key];
  const from = span.days ? shiftDate(to, span.days - 1) : shiftDate(shiftMonths(to, span.months ?? 0), -1);
  const earliest = shiftDate(to, options.max_window_days - 1);
  return { from: from < earliest ? earliest : from, to };
}

function formatDay(date: string): string {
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

export function FilterBar({ options, filters, onChange, onRefresh, lastUpdated, loading }: Props) {
  const resolved = resolveFilters(options, filters);
  const filtered = filters.sources.length > 0 || filters.outcomes.length > 0;
  const setDate = (field: "from" | "to", value: string) =>
    onChange({ ...resolved, range: "custom", [field]: value });
  const setRange = (key: RangeKey) =>
    onChange(key === "custom" ? { ...resolved, range: "custom" } : { ...filters, range: key });

  return (
    <section className="filter-bar" aria-label="Filters">
      <div className="filter-group">
        <label className="date-field">
          Date range
          <select
            className="select"
            value={filters.range}
            onChange={(e) => setRange(e.target.value as RangeKey)}
          >
            {RANGE_OPTIONS.map((r) => (
              <option key={r.key} value={r.key}>
                {r.label}
              </option>
            ))}
          </select>
        </label>
        {filters.range === "custom" ? (
          <>
            <label className="date-field">
              From
              <input
                type="date"
                value={resolved.from}
                min={shiftDate(resolved.to, options.max_window_days - 1)}
                max={resolved.to || options.max_date.slice(0, 10)}
                onChange={(e) => setDate("from", e.target.value)}
              />
            </label>
            <label className="date-field">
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
        ) : (
          <span className="muted">
            {formatDay(resolved.from)} to {formatDay(resolved.to)}
          </span>
        )}
      </div>

      {options.has_pseudo && (
        <label className="switch">
          <input
            type="checkbox"
            checked={filters.pseudo}
            onChange={(e) => onChange({ ...filters, pseudo: e.target.checked })}
          />
          <span className="switch-track" aria-hidden="true" />
          Include pseudo data
        </label>
      )}

      <div className="filter-group">
        <details className="dropdown">
          <summary>
            Marketing source{filters.sources.length ? ` (${filters.sources.length})` : ": all"}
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
        <div className="filter-group" role="group" aria-label="Outcome">
          {OUTCOMES.map((o: Outcome) => (
            <button
              key={o}
              type="button"
              className="chip"
              aria-pressed={filters.outcomes.includes(o)}
              onClick={() => onChange({ ...filters, outcomes: toggle(filters.outcomes, o) })}
            >
              {OUTCOME_LABELS[o]}
            </button>
          ))}
        </div>
        {filtered && (
          <button
            type="button"
            className="link-button"
            onClick={() => onChange({ ...filters, sources: [], outcomes: [] })}
          >
            Clear filters
          </button>
        )}
      </div>

      <div className="filter-group refresh">
        <span className="muted" aria-live="polite">
          {loading ? "Updating..." : lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString()}` : ""}
        </span>
        <button type="button" className="button" onClick={onRefresh} disabled={loading}>
          Refresh
        </button>
      </div>
    </section>
  );
}
