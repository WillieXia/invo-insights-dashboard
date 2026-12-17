import { geoAlbersUsa, geoPath } from "d3-geo";
import { useEffect, useMemo, useState } from "react";
import { feature, mesh } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import { formatRoas, formatUsd, spendMetrics } from "../spend";
import type { Validity } from "../spend";
import type { OfficeMetrics } from "../types";
import { LoadingIndicator, busyClass } from "./Loading";

const WIDTH = 975;
const HEIGHT = 610;
const PIN_R = 11;
const projection = geoAlbersUsa().scale(1300).translate([WIDTH / 2, HEIGHT / 2]);
const path = geoPath();
const number = new Intl.NumberFormat("en-US");
const percent = (part: number, whole: number) => (whole ? `${((part / whole) * 100).toFixed(1)}%` : "n/a");

const PLACES: Record<string, { city: string; coords: [number, number] }> = {
  loc_01: { city: "Boston, MA", coords: [-71.0589, 42.3601] },
  loc_02: { city: "Philadelphia, PA", coords: [-75.1652, 39.9526] },
  loc_03: { city: "Chicago, IL", coords: [-87.6553, 41.9434] },
  loc_04: { city: "Nashville, TN", coords: [-86.7991, 36.152] },
  loc_05: { city: "Denver, CO", coords: [-104.9903, 39.7392] },
  loc_06: { city: "Phoenix, AZ", coords: [-112.074, 33.4484] },
  loc_07: { city: "San Diego, CA", coords: [-117.1611, 32.7157] },
  loc_08: { city: "Seattle, WA", coords: [-122.3321, 47.6062] },
};

interface Pin {
  office: OfficeMetrics;
  city: string;
  x: number;
  y: number;
}

function pinsFor(offices: OfficeMetrics[]): Pin[] {
  return offices.flatMap((office) => {
    const place = PLACES[office.location_id];
    const point = place ? projection(place.coords) : null;
    return place && point ? [{ office, city: place.city, x: point[0], y: point[1] }] : [];
  });
}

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

function Details({ office: o, pin, valid }: { office: OfficeMetrics; pin: Pin | null; valid: Validity }) {
  const m = paidMetrics(o, valid);
  const x = pin ? pin.x / WIDTH : 0.5;
  const y = pin ? Math.min(Math.max(pin.y / HEIGHT, 0.3), 0.7) : 0.5;
  const side = x < 0.55 ? "is-right" : "is-left";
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
    <div
      id="office-details"
      role="tooltip"
      className={`office-tip ${side}`}
      style={{ left: `${x * 100}%`, top: `${y * 100}%` }}
    >
      <div className="office-tip-head">
        <strong>{o.name}</strong>
        <span>
          {pin ? `${pin.city} · ` : ""}
          {o.timezone}
        </span>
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
  const pins = useMemo(() => pinsFor(data ?? []), [data]);
  const current = ranked.find((o) => o.location_id === active) ?? null;
  const currentPin = pins.find((p) => p.office.location_id === active) ?? null;

  return (
    <section className={busyClass("card", busy)} id="offices" aria-label="Office performance map">
      <LoadingIndicator busy={busy} />
      <header className="card-header">
        <h2>Offices</h2>
        <span className="muted">
          Hover a pin or office for details · office cities are illustrative · ROAS uses paid-campaign revenue · spend allocated by each office's share of
          campaign calls
        </span>
      </header>
      {data === null || shapes === null ? (
        <div className="skeleton map-skeleton" />
      ) : data.length === 0 ? (
        <p className="empty">No calls match these filters.</p>
      ) : (
        <div className="office-layout">
          <div className="office-map" onPointerLeave={() => setActive(null)}>
            <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true">
              <path d={shapes.nation} className="map-nation" />
              <path d={shapes.states} className="map-states" />
              {pins.map((p) => (
                <circle
                  key={p.office.location_id}
                  cx={p.x}
                  cy={p.y}
                  r={PIN_R}
                  className={`map-pin${p.office.location_id === active ? " is-active" : ""}`}
                  onPointerEnter={() => setActive(p.office.location_id)}
                />
              ))}
            </svg>
            {current && <Details office={current} pin={currentPin} valid={valid} />}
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
