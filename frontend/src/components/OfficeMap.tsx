import { geoPath } from "d3-geo";
import { useEffect, useMemo, useState } from "react";
import { feature, mesh } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import { formatRoas, formatUsd, spendMetrics } from "../spend";
import type { Validity } from "../spend";
import type { OfficeMetrics } from "../types";
import { LoadingIndicator, busyClass } from "./Loading";

const WIDTH = 975;
const HEIGHT = 610;
const path = geoPath();
const number = new Intl.NumberFormat("en-US");
const percent = (part: number, whole: number) => (whole ? `${((part / whole) * 100).toFixed(1)}%` : "n/a");

interface Shapes {
  nation: string;
  states: string;
}

type StatesTopology = Topology<{ states: GeometryCollection; nation: GeometryCollection }>;

const NO_SHAPES: Shapes = { nation: "", states: "" };

function useShapes(): { shapes: Shapes | null; failed: boolean } {
  const [state, setState] = useState<{ shapes: Shapes | null; failed: boolean }>({ shapes: null, failed: false });
  useEffect(() => {
    let live = true;
    import("us-atlas/states-albers-10m.json")
      .then((mod) => {
        const us = mod.default as unknown as StatesTopology;
        const nation = path(feature(us, us.objects.nation)) ?? "";
        const states = path(mesh(us, us.objects.states, (a, b) => a !== b)) ?? "";
        if (live) setState({ shapes: { nation, states }, failed: false });
      })
      .catch(() => {
        if (live) setState({ shapes: NO_SHAPES, failed: true });
      });
    return () => {
      live = false;
    };
  }, []);
  return state;
}

function paidMetrics(o: OfficeMetrics, valid: Validity) {
  return spendMetrics({ spend: o.spend, calls: o.calls, booked: o.paid_booked, revenue: o.paid_revenue }, valid);
}

function Details({ office: o, valid }: { office: OfficeMetrics; valid: Validity }) {
  const m = paidMetrics(o, valid);
  const rows: [string, string][] = [
    ["Calls", number.format(o.calls)],
    ["Answer rate", percent(o.answered, o.calls)],
    ["Booked", number.format(o.booked)],
    ["Booking rate", percent(o.booked, o.answered)],
    ["Qualified leads", number.format(o.qualified_leads)],
    ["Missed", number.format(o.missed)],
    ["Agents", number.format(o.agents)],
    ["Rev / agent", o.agents ? formatUsd(o.revenue / o.agents) : "n/a"],
  ];
  return (
    <div id="office-details" role="tooltip" className="office-tip">
      <div className="office-tip-head">
        <strong>{o.name}</strong>
        <span>{o.timezone}</span>
      </div>
      <div className="office-tip-hero">
        <div>
          <span>Revenue</span>
          <strong>{formatUsd(o.revenue)}</strong>
        </div>
        <div>
          <span>Est. ad spend</span>
          <strong>{formatUsd(o.spend)}</strong>
        </div>
        <div>
          <span>ROAS</span>
          <strong className={m.roas !== null && m.roas < 1 ? "is-loss" : ""}>{formatRoas(m.roas)}</strong>
        </div>
        <div>
          <span>Ad cost / booking</span>
          <strong>{formatUsd(m.costPerBooking, true)}</strong>
        </div>
      </div>
      <dl className="office-tip-grid">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function OfficeMap({ data, valid, busy }: { data: OfficeMetrics[] | null; valid: Validity; busy: boolean }) {
  const { shapes, failed } = useShapes();
  const [active, setActive] = useState<string | null>(null);
  const ranked = useMemo(() => [...(data ?? [])].sort((a, b) => b.revenue - a.revenue), [data]);
  const current = ranked.find((o) => o.location_id === active) ?? null;

  return (
    <section className={busyClass("card", busy)} id="offices" aria-label="Office performance map">
      <LoadingIndicator busy={busy} />
      <header className="card-header">
        <h2>Offices</h2>
        <span className="muted">
          Hover an office for details · ROAS uses paid-campaign revenue · spend allocated by each office's share of
          campaign calls
        </span>
      </header>
      {data === null || shapes === null ? (
        <div className="skeleton map-skeleton" />
      ) : data.length === 0 ? (
        <p className="empty">No calls match these filters.</p>
      ) : (
        <div className="office-layout">
          <div className="office-map">
            <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true">
              <path d={shapes.nation} className="map-nation" />
              <path d={shapes.states} className="map-states" />
            </svg>
            {current && <Details office={current} valid={valid} />}
          </div>
          <ol className="office-list" onPointerLeave={() => setActive(null)}>
            {ranked.map((o) => {
              const m = paidMetrics(o, valid);
              return (
                <li key={o.location_id}>
                  <button
                    type="button"
                    className={o.location_id === active ? "is-active" : ""}
                    aria-describedby={o.location_id === active ? "office-details" : undefined}
                    onPointerEnter={() => setActive(o.location_id)}
                    onFocus={() => setActive(o.location_id)}
                    onBlur={() => setActive(null)}
                  >
                    <span className="office-name">{o.name}</span>
                    <span className="office-revenue">{formatUsd(o.revenue)}</span>
                    <span className="office-roas">{o.spend > 0 ? `${formatRoas(m.roas)} ROAS` : "no spend"}</span>
                  </button>
                </li>
              );
            })}
          </ol>
          {failed && <p className="card-foot">The map outline could not load; the office list is still accurate.</p>}
        </div>
      )}
    </section>
  );
}
