import argparse
import csv
import hashlib
from datetime import datetime
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Split a calls CSV into a base file and later hourly batch files")
    parser.add_argument("calls", type=Path)
    parser.add_argument("incoming", type=Path)
    parser.add_argument("--batches", type=int, default=4)
    parser.add_argument("--base-share", type=float, default=0.6)
    parser.add_argument("--callers", type=int, default=0)
    args = parser.parse_args()

    with args.calls.open(newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        rows = list(reader)
    updated = header.index("updated_at")
    if args.callers:
        caller = header.index("caller_number_hash")
        call = header.index("call_id")
        for r in rows:
            if r[caller]:
                bucket = int(hashlib.sha256(r[call].encode()).hexdigest(), 16) % args.callers
                r[caller] = f"h_pool_{bucket:04d}"
    rows.sort(key=lambda r: datetime.fromisoformat(r[updated]))
    base = int(len(rows) * args.base_share)
    rest = rows[base:]
    size = -(-len(rest) // args.batches) if args.batches else 0

    args.incoming.mkdir(parents=True, exist_ok=True)
    parts = [("calls", rows[:base], args.calls)] + [
        (f"batch_{i + 1:02d}", rest[i * size : (i + 1) * size], args.incoming / f"batch_{i + 1:02d}.csv")
        for i in range(args.batches)
    ]
    for name, part, path in parts:
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(part)
        print(f"{name}: {len(part)} rows")


if __name__ == "__main__":
    main()
