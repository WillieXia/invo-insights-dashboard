import { OUTCOMES, OUTCOME_LABELS } from "../types";
import type { FilterOptions, Filters, Outcome, RangeKey } from "../types";

interface Props {
  options: FilterOptions;
  filters: Filters;
  onChange: (next: Filters) => void;
  onRefresh: () => void;
  lastUpdated: Date | null;
  loading: boolean;
}

type PresetKey = Exclude<RangeKey, "custom">;

const PRESETS: { key: PresetKey; label: string }[] = [
  { key: "7d", label: "Last 7 days" },
  { key: "30d", label: "Last 30 days" },
  { key: "all", label: "All data" },
];

function shiftDate(date: string, days: number): string {
  return new Date(Date.parse(`${date}T00:00:00Z`) - days * 86_400_000).toISOString().slice(0, 10);
}

export function presetRange(options: FilterOptions, key: PresetKey): { from: string; to: string } {
  const to = options.max_date.slice(0, 10);
  const earliest = shiftDate(to, options.max_window_days - 1);
  const days = key === "7d" ? 7 : key === "30d" ? 30 : null;
  if (days !== null) return { from: shiftDate(to, days - 1), to };
  const min = options.min_date.slice(0, 10);
  return { from: min > earliest ? min : earliest, to };
}

export function resolveFilters(options: FilterOptions, filters: Filters): Filters {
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

  return (
    <section className="filter-bar" aria-label="Filters">
      <div className="filter-group" role="group" aria-label="Date range">
        {PRESETS.map((p) => (
          <button
            key={p.key}
            type="button"
            className="chip"
            aria-pressed={filters.range === p.key}
            onClick={() => onChange({ ...filters, range: p.key })}
          >
            {p.label}
          </button>
        ))}
        <label className="date-field">
          From
          <input
            type="date"
            value={resolved.from}
            min={options.min_date.slice(0, 10)}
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
      </div>

      <div className="filter-group">
        <details className="dropdown">
          <summary>
            Marketing source{filters.sources.length ? ` (${filters.sources.length})` : ": all"}
          </summary>
          <div className="dropdown-panel">
            {options.sources.map((s) => (
              <label key={s} className="check">
                <input
                  type="checkbox"
                  checked={filters.sources.includes(s)}
                  onChange={() => onChange({ ...filters, sources: toggle(filters.sources, s) })}
                />
                {s}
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
