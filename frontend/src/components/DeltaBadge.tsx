import type { Delta } from "../period";

const ARROWS = { up: "▲", down: "▼", flat: "■" } as const;

interface Props {
  delta: Delta | null | undefined;
  label: string | null;
  emptyText: string;
  variant?: "plain" | "hero";
  showLabel?: boolean;
  invert?: boolean;
}

export function DeltaBadge({ delta, label, emptyText, variant = "plain", showLabel = false, invert = false }: Props) {
  if (delta === undefined) return null;
  if (delta === null || label === null) {
    return <span className={`delta delta-${variant} delta-none`}>{emptyText}</span>;
  }
  return (
    <span
      key={`${delta.direction}${delta.text}`}
      className={`delta delta-${variant} delta-${delta.direction}${invert ? " delta-invert" : ""}`}
      title={`${delta.text} ${label}`}>
      <span aria-hidden="true">{ARROWS[delta.direction]}</span> {delta.text}
      <span className={showLabel ? "delta-basis" : "sr-only"}> {label}</span>
    </span>
  );
}
