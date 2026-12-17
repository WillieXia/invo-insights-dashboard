import argparse
import csv
import hashlib
import math
import random
import statistics
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from itertools import accumulate
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = 11
PSEUDO_DAYS = 730
DAILY_MEAN = 10_000
LOW_FACTOR = 0.05
HIGH_FACTOR = 3.0
GROWTH_START = 0.6
DAY_NOISE_SIGMA = 0.12
ANSWER_NOISE_SIGMA = 0.05
BOOKING_NOISE_SIGMA = 0.25
DOW_EXPONENT = 2.0
CALLER_RETRIES = 8
BLANK_OUTCOME_SHARE = 0.084
FILL_SHARE = 0.87
RESEND_SHARE = 0.02
RESEND_AGAIN_SHARE = 0.04
REVISION_SECONDS = (2 * 3600, 72 * 3600)
QUARTER_END_BOOST = 1.12
QUARTER_END_MONTHS = frozenset({3, 6, 9, 12})
PRICE_DRIFT_PER_YEAR = 0.04
PSEUDO_SOURCE = "pseudo/calls.csv"
STAMP = "%Y-%m-%dT%H:%M:%SZ"
MONTH_FACTOR = {
    1: 1.06,
    2: 0.97,
    3: 1.04,
    4: 0.98,
    5: 1.00,
    6: 1.05,
    7: 0.92,
    8: 0.95,
    9: 1.06,
    10: 1.03,
    11: 1.08,
    12: 0.93,
}
ANSWERED_OUTCOMES = ("booked", "qualified_lead", "not_qualified", "")

CALL_FIELDS = [
    "call_id",
    "started_at",
    "ended_at",
    "duration_seconds",
    "caller_number_hash",
    "tracking_number",
    "campaign_id",
    "marketing_channel",
    "location_id",
    "answered",
    "outcome",
    "revenue_usd",
    "agent_id",
    "updated_at",
    "is_pseudo",
    "source_file",
]
CAMPAIGN_FIELDS = ["campaign_id", "name", "channel", "daily_budget_usd", "is_pseudo"]
LOCATION_FIELDS = ["location_id", "name", "timezone", "is_pseudo"]


@dataclass(frozen=True)
class Lifecycle:
    start: date | None = None
    end: date | None = None
    ramp_days: int = 0
    wind_down_days: int = 0
    windows: tuple[tuple[date, date], ...] = ()

    def level(self, day: date) -> float:
        if self.windows and not any(a <= day <= b for a, b in self.windows):
            return 0.0
        if (self.start and day < self.start) or (self.end and day > self.end):
            return 0.0
        level = 1.0
        if self.start and self.ramp_days:
            level = min(level, ((day - self.start).days + 1) / self.ramp_days)
        if self.end and self.wind_down_days:
            level = min(level, ((self.end - day).days + 1) / self.wind_down_days)
        return max(0.0, level)


@dataclass(frozen=True)
class Anomaly:
    name: str
    start: date
    end: date
    channels: frozenset[str] = frozenset()
    campaigns: frozenset[str] = frozenset()
    volume: float = 1.0
    answer: float = 1.0
    revenue: float = 1.0
    unattributed: float = 0.0
    quiet_hours: tuple[int, int] | None = None

    def applies(self, channel: str, campaign_id: str | None, day: date) -> bool:
        if not self.start <= day <= self.end:
            return False
        if not self.channels and not self.campaigns:
            return True
        return channel in self.channels or campaign_id in self.campaigns


HOLIDAYS = [
    date(2024, 9, 2),
    date(2024, 11, 28),
    date(2024, 12, 25),
    date(2025, 1, 1),
    date(2025, 5, 26),
    date(2025, 7, 4),
    date(2025, 9, 1),
    date(2025, 11, 27),
    date(2025, 12, 25),
    date(2026, 1, 1),
    date(2026, 5, 25),
    date(2026, 7, 4),
]

ANOMALIES = [
    Anomaly("Phone system outage (14:00-22:00 UTC)", date(2025, 2, 11), date(2025, 2, 11), quiet_hours=(14, 22)),
    Anomaly(
        "Paid ads paused",
        date(2025, 4, 1),
        date(2025, 4, 30),
        channels=frozenset({"paid_search", "display"}),
        volume=0.35,
    ),
    Anomaly("Tracking misconfiguration", date(2025, 6, 10), date(2025, 6, 17), unattributed=0.35),
    Anomaly("Pricing change", date(2025, 9, 1), date(2025, 9, 30), revenue=0.75),
    Anomaly(
        "Black Friday social promo",
        date(2025, 11, 28),
        date(2025, 11, 30),
        campaigns=frozenset({"cmp_04", "cmp_05"}),
        volume=3.5,
    ),
    Anomaly("Holiday staffing shortage", date(2025, 12, 15), date(2026, 1, 5), answer=0.72),
    Anomaly("Winter storm surge", date(2026, 1, 24), date(2026, 1, 26), volume=1.3, answer=0.8),
    Anomaly(
        "Emergency search surge", date(2026, 1, 24), date(2026, 1, 26), campaigns=frozenset({"cmp_03"}), volume=3.0
    ),
    Anomaly("Display tracking lost", date(2026, 3, 3), date(2026, 3, 9), channels=frozenset({"display"}), volume=0.0),
    Anomaly("Viral social post", date(2026, 5, 18), date(2026, 5, 18), channels=frozenset({"social"}), volume=6.0),
] + [Anomaly("Holiday", day, day, volume=0.45) for day in HOLIDAYS]

PSEUDO_CAMPAIGNS = [
    {
        "campaign_id": "pseudo_cmp_01",
        "name": "Print - Local Mailer",
        "channel": "print",
        "budget": "120.00",
        "tracking": "+1-555-0201",
        "share": 0.048,
        "answer": 0.97,
        "booking": 0.85,
        "lifecycle": Lifecycle(end=date(2026, 3, 31), wind_down_days=60),
    },
    {
        "campaign_id": "pseudo_cmp_02",
        "name": "Radio - Morning Drive",
        "channel": "radio",
        "budget": "300.00",
        "tracking": "+1-555-0202",
        "share": 0.06,
        "answer": 0.95,
        "booking": 0.7,
        "lifecycle": Lifecycle(end=date(2026, 6, 15), wind_down_days=45),
    },
    {
        "campaign_id": "pseudo_cmp_03",
        "name": "Search - Legacy Brand Terms",
        "channel": "paid_search",
        "budget": "150.00",
        "tracking": "+1-555-0203",
        "share": 0.06,
        "answer": 1.0,
        "booking": 1.0,
        "lifecycle": Lifecycle(end=date(2025, 9, 30), wind_down_days=30),
    },
    {
        "campaign_id": "pseudo_cmp_04",
        "name": "Social - Spring Contest",
        "channel": "social",
        "budget": "90.00",
        "tracking": "+1-555-0204",
        "share": 0.072,
        "answer": 1.02,
        "booking": 0.6,
        "lifecycle": Lifecycle(windows=((date(2025, 3, 1), date(2025, 5, 15)), (date(2026, 3, 1), date(2026, 5, 15)))),
    },
]

PSEUDO_LOCATIONS = [
    {
        "location_id": "pseudo_loc_01",
        "name": "Downtown Annex Office",
        "timezone": "America/New_York",
        "weight": 0.07,
        "agents": ["agt_p01", "agt_p02", "agt_p03", "agt_p04"],
        "lifecycle": Lifecycle(end=date(2026, 2, 28), wind_down_days=30),
    },
    {
        "location_id": "pseudo_loc_02",
        "name": "Harbor Seasonal Office",
        "timezone": "America/New_York",
        "weight": 0.05,
        "agents": ["agt_p05", "agt_p06", "agt_p07", "agt_p08"],
        "lifecycle": Lifecycle(windows=((date(2025, 5, 1), date(2025, 9, 30)),)),
    },
]

CAMPAIGN_LAUNCHES = {
    "cmp_07": Lifecycle(start=date(2025, 3, 10), ramp_days=45),
    "cmp_11": Lifecycle(start=date(2025, 1, 15), ramp_days=45),
    "cmp_12": Lifecycle(start=date(2025, 6, 1), ramp_days=60),
}
LOCATION_LAUNCHES = {"loc_08": Lifecycle(start=date(2025, 3, 1), ramp_days=30)}


@dataclass
class Source:
    campaign_id: str | None
    channel: str
    tracking: list[str]
    weight: float
    answer_rate: float
    mix: tuple[float, ...]
    lifecycle: Lifecycle = Lifecycle()


@dataclass
class Office:
    location_id: str
    weight: float
    agents: list[str]
    lifecycle: Lifecycle = Lifecycle()


@dataclass
class Profile:
    first_real: datetime
    last_real: datetime
    real_days: int
    sources: list[Source]
    offices: list[Office]
    hour_weights: list[float]
    dow_factor: list[float]
    voicemail_share: float
    durations: dict[str, list[int]]
    revenues: list[float]
    repeat_share: float = 0.0
    repeat_gaps: list[float] = field(default_factory=list)
    pseudo_campaigns: list[dict] = field(default_factory=list)
    pseudo_locations: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class Window:
    start: date
    end: date

    def days(self) -> list[date]:
        return [self.start + timedelta(days=i) for i in range((self.end - self.start).days)]


def pseudo_window(profile: Profile, history_days: int) -> Window:
    start = profile.first_real.date() - timedelta(days=history_days)
    return Window(start, profile.last_real.date() + timedelta(days=1))


def parse_stamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def stamp(value: datetime) -> str:
    return value.strftime(STAMP)


def latest_versions(rows: list[dict]) -> list[dict]:
    latest: dict[str, dict] = {}
    for row in rows:
        current = latest.get(row["call_id"])
        if current is None or row["updated_at"] > current["updated_at"]:
            latest[row["call_id"]] = row
    return list(latest.values())


def duration_bucket(row: dict) -> str:
    answered = row["answered"] == "true"
    return row["outcome"] or ("unknown" if answered else "missed")


def normalized(values: list[float]) -> tuple[float, ...]:
    total = sum(values)
    return tuple(v / total for v in values)


def answered_mix(rows: list[dict], fallback: tuple[float, ...]) -> tuple[float, ...]:
    counts = Counter(r["outcome"] for r in rows if r["answered"] == "true")
    if not sum(counts.values()):
        return fallback
    return normalized([float(counts[o]) for o in ANSWERED_OUTCOMES])


def caller_returns(rows: list[dict]) -> tuple[float, list[float]]:
    last_seen: dict[str, datetime] = {}
    gaps: list[float] = []
    for r in sorted(rows, key=lambda r: r["started_at"]):
        at = parse_stamp(r["started_at"])
        previous = last_seen.get(r["caller_number_hash"])
        if previous is not None:
            gaps.append((at - previous).total_seconds() / 86400)
        last_seen[r["caller_number_hash"]] = at
    return len(gaps) / max(1, len(rows)), gaps


def build_profile(calls: list[dict], campaigns: list[dict], locations: list[dict]) -> Profile:
    rows = latest_versions(calls)
    times = [parse_stamp(r["started_at"]) for r in rows]
    first, last = min(times), max(times)
    real_days = (last.date() - first.date()).days + 1

    answered_rows = [r for r in rows if r["answered"] == "true"]
    global_answer = len(answered_rows) / len(rows)
    global_mix = answered_mix(rows, (0.3, 0.25, 0.4, 0.05))
    unanswered = [r for r in rows if r["answered"] != "true"]
    voicemail_share = sum(1 for r in unanswered if r["outcome"] == "voicemail") / max(1, len(unanswered))

    durations: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        durations[duration_bucket(r)].append(int(r["duration_seconds"]))
    durations["all"] = [int(r["duration_seconds"]) for r in rows]
    revenues = [float(r["revenue_usd"]) for r in rows if r["outcome"] == "booked" and r["revenue_usd"]]
    repeat_share, repeat_gaps = caller_returns(rows)

    hours = Counter(t.hour for t in times)
    hour_weights = [float(hours[h]) for h in range(24)]
    weekday_days = Counter((first.date() + timedelta(days=i)).weekday() for i in range(real_days))
    weekday_calls = Counter(t.weekday() for t in times)
    rates = [weekday_calls[d] / weekday_days[d] if weekday_days[d] else 0.0 for d in range(7)]
    mean_rate = sum(rates) / 7
    dow_factor = [r / mean_rate for r in rates]

    grouped: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        grouped[r["campaign_id"] or f"~{r['marketing_channel']}"].append(r)
    sources = []
    for key, group in sorted(grouped.items()):
        campaign_id = None if key.startswith("~") else key
        channel = Counter(r["marketing_channel"] for r in group).most_common(1)[0][0]
        sources.append(
            Source(
                campaign_id=campaign_id,
                channel=channel,
                tracking=sorted({r["tracking_number"] for r in group}),
                weight=len(group),
                answer_rate=sum(1 for r in group if r["answered"] == "true") / len(group),
                mix=answered_mix(group, global_mix),
                lifecycle=CAMPAIGN_LAUNCHES.get(key, Lifecycle()),
            )
        )
    for spec in PSEUDO_CAMPAIGNS:
        booked, qualified, not_qualified, none = global_mix
        mix = normalized([booked * spec["booking"], qualified, not_qualified, none])
        sources.append(
            Source(
                campaign_id=spec["campaign_id"],
                channel=spec["channel"],
                tracking=[spec["tracking"]],
                weight=spec["share"] * len(rows),
                answer_rate=min(0.98, global_answer * spec["answer"]),
                mix=mix,
                lifecycle=spec["lifecycle"],
            )
        )

    by_location: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_location[r["location_id"]].append(r)
    offices = []
    for loc in locations:
        group = by_location.get(loc["location_id"], [])
        agents = sorted({r["agent_id"] for r in group if r["agent_id"]}) or ["agt_00"]
        offices.append(
            Office(
                loc["location_id"],
                len(group) / len(rows),
                agents,
                LOCATION_LAUNCHES.get(loc["location_id"], Lifecycle()),
            )
        )
    for spec in PSEUDO_LOCATIONS:
        offices.append(Office(spec["location_id"], spec["weight"], spec["agents"], spec["lifecycle"]))

    return Profile(
        first_real=first,
        last_real=last,
        real_days=real_days,
        sources=sources,
        offices=offices,
        hour_weights=hour_weights,
        dow_factor=dow_factor,
        voicemail_share=voicemail_share,
        durations=dict(durations),
        revenues=revenues,
        repeat_share=repeat_share,
        repeat_gaps=repeat_gaps,
        pseudo_campaigns=PSEUDO_CAMPAIGNS,
        pseudo_locations=PSEUDO_LOCATIONS,
    )


def pick_duration(rng: random.Random, profile: Profile, bucket: str) -> int:
    pool = profile.durations.get(bucket) or profile.durations["all"]
    return max(1, round(rng.choice(pool) * rng.uniform(0.9, 1.1)))


def bounds(mean: int) -> tuple[int, int]:
    return max(1, round(mean * LOW_FACTOR)), max(2, round(mean * HIGH_FACTOR))


def quarter_boost(day: date) -> float:
    if day.month not in QUARTER_END_MONTHS:
        return 1.0
    next_month = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
    return QUARTER_END_BOOST if (next_month - day).days <= 7 else 1.0


@dataclass
class Exposure:
    day: date
    shape: float
    base: float
    sources: list[tuple[Source, float, list[Anomaly]]]
    offices: list[float]
    hours: list[float]


def exposure(profile: Profile, span: int, i: int, day: date, rng: random.Random) -> Exposure:
    growth = GROWTH_START + (1 - GROWTH_START) * i / max(1, span - 1)
    shock = math.exp(rng.gauss(0, DAY_NOISE_SIGMA))
    dow = profile.dow_factor[day.weekday()] ** DOW_EXPONENT
    shape = growth * MONTH_FACTOR[day.month] * quarter_boost(day) * dow * shock
    todays = [a for a in ANOMALIES if a.start <= day <= a.end]
    live = [(src, src.weight * src.lifecycle.level(day)) for src in profile.sources]
    live = [(src, w) for src, w in live if w > 0]
    mix_total = sum(w for _, w in live)
    sources = []
    anomaly_factor = 0.0
    for src, w in live:
        active = [a for a in todays if a.applies(src.channel, src.campaign_id, day)]
        volume = math.prod(a.volume for a in active)
        share = w / mix_total * volume
        if share > 0:
            sources.append((src, share, active))
        anomaly_factor += share
    quiet = {h for a in todays if a.quiet_hours for h in range(*a.quiet_hours)}
    hours = [0.0 if h in quiet else w for h, w in enumerate(profile.hour_weights)]
    offices = [o.weight * o.lifecycle.level(day) for o in profile.offices]
    keep = sum(hours) / sum(profile.hour_weights)
    return Exposure(day, shape, anomaly_factor * keep, sources, offices, hours)


def solve_scale(exposures: list[Exposure], mean: int) -> float:
    low, high = bounds(mean)
    expected = [e.shape * e.base for e in exposures]

    def average(k: float) -> float:
        return sum(min(max(k * x, low), high) for x in expected) / len(expected)

    if not any(x > 0 for x in expected):
        return 0.0
    lo, hi = 0.0, 1.0
    while average(hi) < mean:
        hi *= 2
        if hi > 1e18:
            return hi
    for _ in range(100):
        mid = (lo + hi) / 2
        if average(mid) < mean:
            lo = mid
        else:
            hi = mid
    return hi


def day_total(rng: random.Random, expected: float, mean: int) -> int:
    low, high = bounds(mean)
    margin = min(3 * math.sqrt(high), (high - low) / 4)
    center = min(max(expected, low + margin), high - margin)
    return min(high, max(low, round(rng.gauss(center, math.sqrt(center)))))


@dataclass
class Plan:
    src: Source
    weight: float
    answer: float
    revenue_mult: float
    unattributed: float
    mix: tuple[float, ...]


def plan_sources(rng: random.Random, e: Exposure) -> list[Plan]:
    plans = []
    for src, weight, active in e.sources:
        answer_mult = math.prod(a.answer for a in active)
        revenue_mult = math.prod(a.revenue for a in active)
        unattributed = max((a.unattributed for a in active), default=0.0)
        answer = min(0.98, src.answer_rate * answer_mult * math.exp(rng.gauss(0, ANSWER_NOISE_SIGMA)))
        booked, qualified, not_qualified, _ = src.mix
        booked *= math.exp(rng.gauss(0, BOOKING_NOISE_SIGMA))
        mix = normalized([booked, qualified, not_qualified, 0.0])
        plans.append(Plan(src, weight, answer, revenue_mult, unattributed, mix))
    return plans


def pick(rng: random.Random, cumulative: list[float]) -> int:
    return bisect_right(cumulative, rng.random() * cumulative[-1])


def make_call(
    rng: random.Random,
    profile: Profile,
    day: date,
    plan: Plan,
    offices: list[Office],
    office_cum: list[float],
    hour_cum: list[float],
    window: Window,
) -> dict:
    hour = pick(rng, hour_cum)
    started = datetime(day.year, day.month, day.day, hour, rng.randrange(60), rng.randrange(60), tzinfo=UTC)
    office = offices[pick(rng, office_cum)]
    src = plan.src
    campaign_id, channel, tracking = src.campaign_id, src.channel, rng.choice(src.tracking)
    if campaign_id is not None and plan.unattributed and rng.random() < plan.unattributed:
        pool = [s for s in profile.sources if s.campaign_id is None and s.channel == channel] or [
            s for s in profile.sources if s.campaign_id is None
        ]
        if pool:
            campaign_id, tracking = None, rng.choice(rng.choice(pool).tracking)

    answered = rng.random() < plan.answer
    revenue = None
    if answered:
        outcome = rng.choices(ANSWERED_OUTCOMES, weights=plan.mix)[0]
        duration = pick_duration(rng, profile, outcome or "unknown")
        agent = rng.choice(office.agents)
        if outcome == "booked" and profile.revenues:
            years_back = (window.end - day).days / 365
            price = 1 - PRICE_DRIFT_PER_YEAR * years_back
            revenue = round(rng.choice(profile.revenues) * rng.uniform(0.85, 1.15) * plan.revenue_mult * price, 2)
    else:
        outcome = "voicemail" if rng.random() < profile.voicemail_share else "missed"
        duration = pick_duration(rng, profile, outcome)
        agent = ""
    ended = started + timedelta(seconds=duration)
    updated = ended + timedelta(seconds=rng.randint(1, 30))
    return {
        "started_at": stamp(started),
        "ended_at": stamp(ended),
        "duration_seconds": str(duration),
        "caller_number_hash": "",
        "tracking_number": tracking,
        "campaign_id": campaign_id or "",
        "marketing_channel": channel,
        "location_id": office.location_id,
        "answered": "true" if answered else "false",
        "outcome": outcome,
        "revenue_usd": f"{revenue:.2f}" if revenue is not None else "",
        "agent_id": agent,
        "updated_at": stamp(updated),
        "is_pseudo": "true",
        "source_file": PSEUDO_SOURCE,
    }


class CallerPool:
    def __init__(self, profile: Profile) -> None:
        self.gaps = profile.repeat_gaps
        self.share = profile.repeat_share
        self.horizon = int(max(self.gaps, default=0)) + 2
        self.by_day: dict[date, list[str]] = defaultdict(list)
        self.last_day: dict[str, date] = {}
        self.created = 0

    def pick(self, rng: random.Random, day: date) -> str:
        caller = None
        if self.gaps and rng.random() < self.share:
            target = day - timedelta(days=math.ceil(rng.choice(self.gaps)))
            pool = self.by_day.get(target)
            if pool:
                for _ in range(CALLER_RETRIES):
                    candidate = rng.choice(pool)
                    if self.last_day.get(candidate) == target:
                        caller = candidate
                        break
        if caller is None:
            self.created += 1
            caller = "h_" + hashlib.md5(f"pseudo-caller-{self.created}".encode()).hexdigest()[:8]
        self.by_day[day].append(caller)
        self.last_day[caller] = day
        return caller

    def expire(self, day: date) -> None:
        old = day - timedelta(days=self.horizon)
        for caller in self.by_day.pop(old, []):
            if self.last_day.get(caller) == old:
                del self.last_day[caller]


def revise(rng: random.Random, row: dict) -> list[dict]:
    answered = row["answered"] == "true"
    if answered and rng.random() < BLANK_OUTCOME_SHARE:
        first = dict(row, outcome="", revenue_usd="")
        filled = rng.random() < FILL_SHARE
    else:
        first = dict(row)
        filled = False
    versions = [first]
    if filled:
        versions.append(dict(row))
    if rng.random() < RESEND_SHARE:
        versions.append(dict(versions[-1]))
        if rng.random() < RESEND_AGAIN_SHARE:
            versions.append(dict(versions[-1]))
    at = parse_stamp(row["updated_at"])
    for version in versions[1:]:
        at = at + timedelta(seconds=rng.randint(*REVISION_SECONDS))
        version["updated_at"] = stamp(at)
    return versions


def generate(
    profile: Profile, window: Window, seed: int = SEED, daily_mean: int = DAILY_MEAN
) -> Iterator[tuple[date, list[dict]]]:
    rng = random.Random(seed)
    days = window.days()
    exposures = [exposure(profile, len(days), i, day, rng) for i, day in enumerate(days)]
    scale = solve_scale(exposures, daily_mean)
    low, high = bounds(daily_mean)
    callers = CallerPool(profile)
    counter = 0
    for e in exposures:
        expected = min(max(scale * e.shape * e.base, low), high)
        total = day_total(rng, expected, daily_mean)
        plans = plan_sources(rng, e) if e.sources else []
        if not plans or not sum(e.offices) or not sum(e.hours):
            yield e.day, []
            callers.expire(e.day)
            continue
        src_cum = list(accumulate(p.weight for p in plans))
        office_cum = list(accumulate(e.offices))
        hour_cum = list(accumulate(e.hours))
        rows = []
        for _ in range(total):
            plan = plans[pick(rng, src_cum)]
            row = make_call(rng, profile, e.day, plan, profile.offices, office_cum, hour_cum, window)
            row["caller_number_hash"] = callers.pick(rng, e.day)
            rows.append(row)
        rows.sort(key=lambda r: (r["started_at"], r["tracking_number"]))
        out = []
        for row in rows:
            counter += 1
            call_id = f"p_{counter:06d}"
            for version in revise(rng, row):
                version["call_id"] = call_id
                out.append({k: version[k] for k in CALL_FIELDS})
        yield e.day, out
        callers.expire(e.day)


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def pseudo_dimensions(profile: Profile) -> tuple[list[dict], list[dict]]:
    campaigns = [
        {
            "campaign_id": c["campaign_id"],
            "name": c["name"],
            "channel": c["channel"],
            "daily_budget_usd": c["budget"],
            "is_pseudo": "true",
        }
        for c in profile.pseudo_campaigns
    ]
    locations = [
        {"location_id": loc["location_id"], "name": loc["name"], "timezone": loc["timezone"], "is_pseudo": "true"}
        for loc in profile.pseudo_locations
    ]
    return campaigns, locations


class Stats:
    def __init__(self) -> None:
        self.daily: dict[date, int] = {}
        self.raw_rows = 0
        self.offices: Counter = Counter()
        self.outcomes: Counter = Counter()
        self.unfilled = 0
        self.answered = 0
        self.unattributed = 0

    def add(self, day: date, rows: list[dict]) -> None:
        self.raw_rows += len(rows)
        latest = latest_versions(rows)
        self.daily[day] = len(latest)
        for r in latest:
            self.offices[r["location_id"]] += 1
            self.outcomes[r["outcome"] or "unknown"] += 1
            self.answered += r["answered"] == "true"
            self.unfilled += r["answered"] == "true" and not r["outcome"]
            self.unattributed += not r["campaign_id"]

    def report(self, profile: Profile, window: Window, daily_mean: int) -> None:
        counts = list(self.daily.values())
        total = sum(counts)
        if not counts or total == 0:
            print("pseudo window produced no calls")
            return
        weekday = [n for d, n in self.daily.items() if d.weekday() < 5] or [0]
        weekend = [n for d, n in self.daily.items() if d.weekday() >= 5] or [0]
        by_month: dict[str, list[int]] = defaultdict(list)
        for d, n in self.daily.items():
            by_month[d.strftime("%Y-%m")].append(n)
        print(
            f"pseudo window {window.start} to {window.end - timedelta(days=1)}: {total} calls, {self.raw_rows} raw rows"
        )
        print(
            f"errors: {self.raw_rows - total} duplicate rows, "
            f"{self.unattributed / total:.1%} missing campaign, "
            f"{self.unfilled / max(self.answered, 1):.1%} of answered calls with no outcome"
        )
        print(f"per day: mean {total / len(counts):.0f} (target {daily_mean}), min {min(counts)}, max {max(counts)}")
        print(f"weekday mean {statistics.mean(weekday):.0f}, weekend mean {statistics.mean(weekend):.0f}")
        print(
            "per-day mean by month: " + ", ".join(f"{m} {statistics.mean(v):.0f}" for m, v in sorted(by_month.items()))
        )
        print("offices: " + ", ".join(f"{k} {v / total:.1%}" for k, v in sorted(self.offices.items())))
        print("outcomes: " + ", ".join(f"{k} {v / total:.1%}" for k, v in self.outcomes.most_common()))
        in_window = [a for a in ANOMALIES if window.start <= a.start < window.end and a.name != "Holiday"]
        for a in in_window:
            print(f"  anomaly {a.start} to {a.end}: {a.name}")


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate pseudo calls for the history before the real data and alongside it"
    )
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--out", type=Path, default=ROOT / "pseudo")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--days", type=int, default=PSEUDO_DAYS)
    parser.add_argument("--daily-mean", type=positive_int, default=DAILY_MEAN)
    args = parser.parse_args()

    profile = build_profile(
        read_csv(args.data / "calls.csv"), read_csv(args.data / "campaigns.csv"), read_csv(args.data / "locations.csv")
    )
    window = pseudo_window(profile, args.days)
    campaigns, locations = pseudo_dimensions(profile)

    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(args.out / "campaigns.csv", CAMPAIGN_FIELDS, campaigns)
    write_csv(args.out / "locations.csv", LOCATION_FIELDS, locations)
    stats = Stats()
    with open(args.out / "calls.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CALL_FIELDS, lineterminator="\n")
        writer.writeheader()
        for day, rows in generate(profile, window, args.seed, args.daily_mean):
            writer.writerows(rows)
            stats.add(day, rows)
    stats.report(profile, window, args.daily_mean)


if __name__ == "__main__":
    main()
