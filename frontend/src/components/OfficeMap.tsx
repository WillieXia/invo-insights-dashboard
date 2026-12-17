import { geoAlbersUsa, geoPath } from "d3-geo";
import { useEffect, useMemo, useState } from "react";
import { feature, mesh } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import { formatRoas, formatUsd, spendMetrics } from "../spend";
import type { Validity } from "../spend";
import type { OfficeMetrics } from "../types";

const WIDTH = 975;
const HEIGHT = 610;
const MIN_R = 9;
const MAX_R = 24;
const projection = geoAlbersUsa().scale(1300).translate([WIDTH / 2, HEIGHT / 2]);
const path = geoPath();
const number = new Intl.NumberFormat("en-US");
const percent = (part: number, whole: number) => (whole ? `${((part / whole) * 100).toFixed(1)}%` : "n/a");

const ZONES: Record<string, { label: string; coords: [number, number] }> = {
  hawaii: { label: "Hawaii time", coords: [-157.8583, 21.3069] },
  alaska: { label: "Alaska time", coords: [-149.9003, 61.2181] },
  pacific: { label: "Pacific time", coords: [-120.5, 38.5] },
  arizona: { label: "Arizona time", coords: [-111.7, 34.2] },
  mountain: { label: "Mountain time", coords: [-106.5, 40.5] },
  central: { label: "Central time", coords: [-93.5, 37.5] },
  eastern: { label: "Eastern time", coords: [-80.5, 38.5] },
};

function zoneOf(tz: string): string | null {
  if (tz === "Pacific/Honolulu") return "hawaii";
  if (["America/Anchorage", "America/Juneau", "America/Sitka", "America/Nome", "America/Yakutat"].includes(tz)) return "alaska";
  if (tz === "America/Los_Angeles") return "pacific";
  if (tz === "America/Phoenix") return "arizona";
  if (tz === "America/Denver" || tz === "America/Boise") return "mountain";
  if (tz === "America/Chicago" || tz === "America/Menominee" || tz.startsWith("America/North_Dakota/")) return "central";
  if (tz === "America/Indiana/Knox" || tz === "America/Indiana/Tell_City") return "central";
  if (tz === "America/New_York" || tz === "America/Detroit" || tz.startsWith("America/Indiana/")) return "eastern";
  if (tz.startsWith("America/Kentucky/")) return "eastern";
  return null;
}

interface Shapes {
  nation: string;
  states: string;
}

interface Pin {
  office: OfficeMetrics;
  zone: string;
  cx: number;
  cy: number;
  x: number;
  y: number;
  r: number;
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

function layout(offices: OfficeMetrics[]): { pins: Pin[]; unmapped: OfficeMetrics[] } {
  const maxRevenue = Math.max(0, ...offices.map((o) => o.revenue));
  const radius = (o: OfficeMetrics) => MIN_R + (MAX_R - MIN_R) * (maxRevenue ? Math.sqrt(o.revenue / maxRevenue) : 0);
  const groups = new Map<string, OfficeMetrics[]>();
  const unmapped: OfficeMetrics[] = [];
  for (const o of offices) {
    const zone = zoneOf(o.timezone);
    if (!zone) {
      unmapped.push(o);
      continue;
    }
    groups.set(zone, [...(groups.get(zone) ?? []), o]);
  }
  const pins: Pin[] = [];
  for (const [zone, members] of groups) {
    const point = projection(ZONES[zone].coords);
    if (!point) {
      unmapped.push(...members);
      continue;
    }
    const [cx, cy] = point;
    const spread = members.length > 1 ? Math.max(...members.map(radius)) + 6 : 0;
    members.forEach((office, i) => {
      const angle = Math.PI + (i * 2 * Math.PI) / members.length;
      pins.push({
        office,
        zone: ZONES[zone].label,
        cx,
        cy,
        x: cx + spread * Math.cos(angle),
        y: cy + spread * Math.sin(angle),
        r: radius(office),
      });
    });
  }
  return { pins: pins.sort((a, b) => b.r - a.r), unmapped };
}

function Details({ pin, valid }: { pin: Pin; valid: Validity }) {
  const o = pin.office;
  const m = paidMetrics(o, valid);
  const left = pin.x / WIDTH < 0.55;
  const top = Math.min(Math.max(pin.y / HEIGHT, 0.3), 0.7);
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
      className={`office-tip ${left ? "is-right" : "is-left"}`}
      style={{ left: `${(pin.x / WIDTH) * 100}%`, top: `${top * 100}%` }}
    >
      <div className="office-tip-head">
        <strong>{o.name}</strong>
        <span>
          {pin.zone} · {o.timezone}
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

export function OfficeMap({ data, valid }: { data: OfficeMetrics[] | null; valid: Validity }) {
  const { shapes, failed } = useShapes();
  const [active, setActive] = useState<string | null>(null);
  const { pins, unmapped } = useMemo(() => layout(data ?? []), [data]);
  const ranked = useMemo(() => [...(data ?? [])].sort((a, b) => b.revenue - a.revenue), [data]);
  const current = pins.find((p) => p.office.location_id === active) ?? null;
  const fanned = pins.filter((p) => p.x !== p.cx || p.y !== p.cy);
  const hubs = [...new Map(pins.map((p) => [`${p.cx},${p.cy}`, p])).values()];

  return (
    <section className="card" id="offices" aria-label="Office performance map">
      <header className="card-header">
        <h2>Offices</h2>
        <span className="muted">
          Pin size = booked revenue · ROAS uses paid-campaign revenue · spend allocated by each office's share of campaign calls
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
              {fanned.map((p) => (
                <line key={`l-${p.office.location_id}`} x1={p.cx} y1={p.cy} x2={p.x} y2={p.y} className="map-leader" />
              ))}
              {hubs.map((p) => (
                <circle key={`h-${p.zone}`} cx={p.cx} cy={p.cy} r={3} className="map-hub" />
              ))}
              {pins.map((p) => (
                <circle
                  key={p.office.location_id}
                  cx={p.x}
                  cy={p.y}
                  r={p.r}
                  className={`map-pin${p.office.location_id === active ? " is-active" : ""}`}
                  onPointerEnter={() => setActive(p.office.location_id)}
                />
              ))}
            </svg>
            {current && <Details pin={current} valid={valid} />}
          </div>
          <ol className="office-list" onPointerLeave={() => setActive(null)}>
            {ranked.map((o) => {
              const m = paidMetrics(o, valid);
              const mapped = pins.some((p) => p.office.location_id === o.location_id);
              return (
                <li key={o.location_id}>
                  <button
                    type="button"
                    className={o.location_id === active ? "is-active" : ""}
                    aria-describedby={o.location_id === active ? "office-details" : undefined}
                    disabled={!mapped}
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
          {failed && <p className="card-foot">The map outline could not load; pins and the office list are still accurate.</p>}
          <p className="card-foot">Pins mark each office's time zone, not its street address.</p>
          {unmapped.length > 0 && (
            <p className="card-foot">Not on the map (time zone outside the US): {unmapped.map((o) => o.name).join(", ")}</p>
          )}
        </div>
      )}
    </section>
  );
}
