import { OUTCOMES, OUTCOME_LABELS } from "../types";
import type { FilterOptions, Filters, Outcome } from "../types";

interface Props {
  options: FilterOptions;
  filters: Filters;
  onChange: (next: Filters) => void;
  onRefresh: () => void;
  lastUpdated: Date | null;
  loading: boolean;
}

function shiftDate(date: string, days: number): string {
  return new Date(Date.parse(`${date}T00:00:00Z`) - days * 86_400_000).toISOString().slice(0, 10);
}

export function presetRange(options: FilterOptions, days: number | "all"): { from: string; to: string } {
  const to = options.max_date.slice(0, 10);
  const from = days === "all" ? options.min_date.slice(0, 10) : shiftDate(to, days - 1);
  return { from, to };
}

function toggle<T>(list: T[], item: T): T[] {
  return list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
}

export function FilterBar({ options, filters, onChange, onRefresh, lastUpdated, loading }: Props) {
  const presets: { label: string; days: number | "all" }[] = [
    { label: "Last 7 days", days: 7 },
    { label: "Last 30 days", days: 30 },
    { label: "All data", days: "all" },
  ];
  const isActive = (days: number | "all") => {
    const range = presetRange(options, days);
    return filters.from === range.from && filters.to === range.to;
  };
  const filtered = filters.sources.length > 0 || filters.outcomes.length > 0;

  return (
    <section className="filter-bar" aria-label="Filters">
      <div className="filter-group" role="group" aria-label="Date range">
        {presets.map((p) => (
          <button
            key={p.label}
            type="button"
            className="chip"
            aria-pressed={isActive(p.days)}
            onClick={() => onChange({ ...filters, ...presetRange(options, p.days) })}
          >
            {p.label}
          </button>
        ))}
        <label className="date-field">
          From
          <input
            type="date"
            value={filters.from}
            min={options.min_date.slice(0, 10)}
            max={filters.to || options.max_date.slice(0, 10)}
            onChange={(e) => onChange({ ...filters, from: e.target.value })}
          />
        </label>
        <label className="date-field">
          To
          <input
            type="date"
            value={filters.to}
            min={filters.from || options.min_date.slice(0, 10)}
            max={options.max_date.slice(0, 10)}
            onChange={(e) => onChange({ ...filters, to: e.target.value })}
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
