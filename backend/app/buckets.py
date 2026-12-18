from bisect import bisect_right

HOURS = 24
DURATION_EDGES = (
    *range(0, 60, 5),
    *range(60, 300, 15),
    *range(300, 900, 30),
    900,
)
VALUE_STEP = 25
VALUE_EDGES = tuple(range(0, 1001, VALUE_STEP))

HOUR_COLUMNS = tuple(f"h{i:02d}" for i in range(HOURS))
DURATION_COLUMNS = tuple(f"d{i:02d}" for i in range(len(DURATION_EDGES)))
VALUE_COLUMNS = tuple(f"v{i:02d}" for i in range(len(VALUE_EDGES)))


def duration_bucket(seconds: int) -> int:
    return bisect_right(DURATION_EDGES, seconds) - 1


def value_bucket(revenue: float) -> int:
    return bisect_right(VALUE_EDGES, revenue) - 1


def duration_bucket_sql(column: str) -> str:
    return (
        f"CASE WHEN {column} < 60 THEN {column} / 5 "
        f"WHEN {column} < 300 THEN 12 + ({column} - 60) / 15 "
        f"WHEN {column} < 900 THEN 28 + ({column} - 300) / 30 ELSE 48 END"
    )


def value_bucket_sql(column: str) -> str:
    return f"least(floor({column} / {VALUE_STEP}), {len(VALUE_EDGES) - 1})::int"


def hour_sql(column: str) -> str:
    return f"extract(hour FROM {column} AT TIME ZONE 'UTC')::int"


def _order_stat(edges: tuple[int, ...], counts: list[int], k: int) -> float:
    seen = 0
    for i, n in enumerate(counts):
        if n and k < seen + n:
            low = edges[i]
            if i + 1 == len(edges):
                return float(low)
            return low + (k - seen + 0.5) / n * (edges[i + 1] - low)
        seen += n
    return float(edges[-1])


def estimate(edges: tuple[int, ...], counts: list[int], share: float) -> float:
    total = sum(counts)
    if total == 0:
        return 0.0
    position = share * (total - 1)
    below = int(position)
    low = _order_stat(edges, counts, below)
    if below + 1 >= total:
        return low
    return low + (position - below) * (_order_stat(edges, counts, below + 1) - low)


def width_at(edges: tuple[int, ...], value: float) -> float:
    i = bisect_right(edges, value) - 1
    if i + 1 >= len(edges):
        return float("inf")
    return float(edges[i + 1] - edges[max(i, 0)])
