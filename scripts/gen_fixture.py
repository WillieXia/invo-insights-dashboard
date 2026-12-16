import csv
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "fixtures"
START = datetime(2026, 9, 1, tzinfo=UTC)
DAYS = 60
CALLS = 1200
SEED = 7

LOCATIONS = [
    ("loc_a", "Fixture North", "America/New_York"),
    ("loc_b", "Fixture South", "America/Chicago"),
    ("loc_c", "Fixture West", "America/Los_Angeles"),
]
CAMPAIGNS = [
    ("fx_search", "Fixture - Search", "paid_search", "200.00"),
    ("fx_brand", "Fixture - Brand", "paid_search", "80.00"),
    ("fx_social", "Fixture - Social", "social", "120.00"),
    ("fx_display", "Fixture - Display", "display", "60.00"),
    ("fx_referral", "Fixture - Referral", "referral", "0.00"),
    ("fx_organic", "Fixture - Organic", "organic", "0.00"),
]
ANSWERED_OUTCOMES = ["booked", "qualified_lead", "not_qualified", None]
ANSWERED_WEIGHTS = [30, 25, 40, 5]
MISSED_OUTCOMES = ["missed", "voicemail", None]
MISSED_WEIGHTS = [60, 30, 10]


def stamp(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def build(rng):
    rows = []
    for i in range(CALLS):
        if i == 0:
            started = START + timedelta(minutes=5)
        elif i == 1:
            started = START + timedelta(days=DAYS - 1, hours=23, minutes=50)
        else:
            started = START + timedelta(seconds=rng.randrange(DAYS * 86400))
        if i % 150 == 3 and rows:
            started = datetime.strptime(rows[-1]["started_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        campaign = None if rng.random() < 0.05 else rng.choice(CAMPAIGNS)
        answered = rng.random() < 0.8
        if answered:
            outcome = rng.choices(ANSWERED_OUTCOMES, ANSWERED_WEIGHTS)[0]
            duration = rng.randint(60, 900)
        else:
            outcome = rng.choices(MISSED_OUTCOMES, MISSED_WEIGHTS)[0]
            duration = rng.randint(5, 40)
        ended = started + timedelta(seconds=duration)
        rows.append(
            {
                "call_id": f"fx_{i:05d}",
                "started_at": stamp(started),
                "ended_at": stamp(ended),
                "duration_seconds": str(duration),
                "caller_number_hash": f"h_{rng.getrandbits(32):08x}",
                "tracking_number": f"+1-555-01{rng.randrange(100):02d}",
                "campaign_id": campaign[0] if campaign else "",
                "marketing_channel": campaign[2] if campaign else "unknown",
                "location_id": rng.choice(LOCATIONS)[0],
                "answered": "true" if answered else "false",
                "outcome": outcome or "",
                "revenue_usd": f"{rng.randint(80, 600)}.00" if outcome == "booked" else "",
                "agent_id": f"agt_{rng.randint(1, 9):02d}" if answered else "",
                "updated_at": stamp(ended + timedelta(seconds=rng.randint(5, 120))),
            }
        )
    stale = []
    for row in rng.sample(rows, 80):
        if row["outcome"]:
            earlier = datetime.strptime(row["updated_at"], "%Y-%m-%dT%H:%M:%SZ") - timedelta(seconds=3)
            stale.append({**row, "outcome": "", "revenue_usd": "", "updated_at": stamp(earlier)})
    rows += stale
    rng.shuffle(rows)
    return sorted(rows, key=lambda r: r["started_at"])


def write(name, header, rows):
    with open(OUT / name, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def main():
    OUT.mkdir(exist_ok=True)
    rng = random.Random(SEED)
    write("locations.csv", ["location_id", "name", "timezone"], LOCATIONS)
    write("campaigns.csv", ["campaign_id", "name", "channel", "daily_budget_usd"], CAMPAIGNS)
    calls = build(rng)
    write("calls.csv", list(calls[0].keys()), [list(r.values()) for r in calls])


if __name__ == "__main__":
    main()
