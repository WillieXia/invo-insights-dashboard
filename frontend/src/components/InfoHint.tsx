export function InfoHint({ text, align = "right" }: { text: string; align?: "left" | "right" }) {
  return (
    <button
      type="button"
      className={`kpi-hint hint-${align}`}
      data-hint={text}
      aria-label={`How this is calculated: ${text}`}
    >
      i
    </button>
  );
}
