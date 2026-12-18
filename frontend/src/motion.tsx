import { useEffect, useRef, useState } from "react";

const NUMBER = /\d[\d,]*(?:\.\d+)?/;
const DURATION = 700;
export const CHART_MS = 700;
const REVEAL = [
  ".app .card:not(.detail-card)",
  ".app .funnel",
  ".app .kpi-strip",
  ".app .key-findings",
  ".app .diag-counters",
  ".app .diag-banner",
  ".app .insight-group-head",
].join(", ");

export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;
}

interface Parsed {
  value: number;
  decimals: number;
  grouped: boolean;
  before: string;
  after: string;
}

export function parseNumber(text: string): Parsed | null {
  const m = NUMBER.exec(text);
  if (!m) return null;
  const raw = m[0];
  const dot = raw.indexOf(".");
  const integer = dot < 0 ? raw : raw.slice(0, dot);
  return {
    value: Number(raw.replace(/,/g, "")),
    decimals: dot < 0 ? 0 : raw.length - dot - 1,
    grouped: raw.includes(",") || integer.length < 4,
    before: text.slice(0, m.index),
    after: text.slice(m.index + raw.length),
  };
}

export function formatLike(value: number, parsed: Parsed): string {
  const body = value.toLocaleString("en-US", {
    minimumFractionDigits: parsed.decimals,
    maximumFractionDigits: parsed.decimals,
    useGrouping: parsed.grouped,
  });
  return `${parsed.before}${body}${parsed.after}`;
}

export function useTween(target: number, duration = DURATION): number {
  const [value, setValue] = useState(() => (prefersReducedMotion() ? target : 0));
  const shown = useRef(value);
  useEffect(() => {
    const origin = shown.current;
    if (origin === target) return;
    if (prefersReducedMotion() || !Number.isFinite(target) || !Number.isFinite(origin)) {
      shown.current = target;
      setValue(target);
      return;
    }
    const start = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const t = Math.min((now - start) / duration, 1);
      const next = t === 1 ? target : origin + (target - origin) * (1 - (1 - t) ** 3);
      shown.current = next;
      setValue(next);
      if (t < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [target, duration]);
  return value;
}

export function AnimatedNumber({ text }: { text: string }) {
  const parsed = parseNumber(text);
  const value = useTween(parsed ? parsed.value : 0);
  if (!parsed || value === parsed.value) return <>{text}</>;
  return (
    <>
      <span aria-hidden="true">{formatLike(value, parsed)}</span>
      <span className="sr-only">{text}</span>
    </>
  );
}

function placeIndicator(group: HTMLElement) {
  const on = group.querySelector<HTMLElement>(':scope > button[aria-pressed="true"]');
  if (!on) {
    delete group.dataset.indicator;
    return;
  }
  group.style.setProperty("--seg-x", `${on.offsetLeft}px`);
  group.style.setProperty("--seg-w", `${on.offsetWidth}px`);
  if (!group.dataset.indicator) {
    group.dataset.indicator = "placed";
    requestAnimationFrame(() => {
      if (group.dataset.indicator) group.dataset.indicator = "ready";
    });
  }
}

export function useMotionEffects(): void {
  useEffect(() => {
    const seen = new WeakSet<Element>();
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (!e.isIntersecting) continue;
          (e.target as HTMLElement).dataset.reveal = "in";
          io.unobserve(e.target);
        }
      },
      { rootMargin: "0px 0px -6% 0px" },
    );
    let frame = 0;
    const scan = () => {
      frame = 0;
      if (!prefersReducedMotion()) {
        for (const el of document.querySelectorAll<HTMLElement>(REVEAL)) {
          if (seen.has(el)) continue;
          seen.add(el);
          el.dataset.reveal = "wait";
          io.observe(el);
        }
      }
      for (const group of document.querySelectorAll<HTMLElement>(".segmented")) placeIndicator(group);
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(scan);
    };
    const mo = new MutationObserver(schedule);
    mo.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["aria-pressed"] });
    window.addEventListener("resize", schedule);
    document.fonts?.ready.then(schedule);
    scan();
    return () => {
      mo.disconnect();
      io.disconnect();
      window.removeEventListener("resize", schedule);
      cancelAnimationFrame(frame);
    };
  }, []);
}

export function useScrollSpy(ids: string[], enabled: boolean, offset = 140): string {
  const [active, setActive] = useState(ids[0] ?? "");
  const key = ids.join(" ");
  useEffect(() => {
    if (!enabled) return;
    const list = key.split(" ");
    let frame = 0;
    const update = () => {
      frame = 0;
      let current = list[0] ?? "";
      const bottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4;
      for (const id of list.slice(1)) {
        const el = document.getElementById(id);
        if (el && el.getBoundingClientRect().top <= offset) current = id;
      }
      if (bottom) {
        const last = list[list.length - 1];
        if (last && document.getElementById(last)) current = last;
      }
      setActive(current);
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    update();
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      cancelAnimationFrame(frame);
    };
  }, [key, enabled, offset]);
  return active;
}
