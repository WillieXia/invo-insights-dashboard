import argparse
import dataclasses
import random
import statistics
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gen_fixture
import gen_pseudo


def fixture_profile():
    calls = gen_fixture.build(random.Random(gen_fixture.SEED))
    campaigns = [
        dict(zip(["campaign_id", "name", "channel", "daily_budget_usd"], c, strict=True)) for c in gen_fixture.CAMPAIGNS
    ]
    locations = [dict(zip(["location_id", "name", "timezone"], loc, strict=True)) for loc in gen_fixture.LOCATIONS]
    return gen_pseudo.build_profile(calls, campaigns, locations)


DAILY = 300
PROFILE = fixture_profile()
REAL_START = PROFILE.first_real.date()
WINDOW = gen_pseudo.pseudo_window(PROFILE, gen_pseudo.PSEUDO_DAYS)
RAW_DAYS = list(gen_pseudo.generate(PROFILE, WINDOW, daily_mean=DAILY))
RAW = [r for _, rows in RAW_DAYS for r in rows]
BY_DAY = [(day, gen_pseudo.latest_versions(rows)) for day, rows in RAW_DAYS]
CALLS = [r for _, rows in BY_DAY for r in rows]


def flatten(days):
    return [r for _, rows in days for r in rows]


def on(day):
    return [r for r in CALLS if r["started_at"].startswith(day.isoformat())]


class Generation(unittest.TestCase):
    def test_deterministic(self):
        self.assertEqual(RAW, flatten(gen_pseudo.generate(PROFILE, WINDOW, daily_mean=DAILY)))

    def test_different_seed_differs(self):
        other = flatten(gen_pseudo.generate(PROFILE, WINDOW, seed=gen_pseudo.SEED + 1, daily_mean=DAILY))
        self.assertNotEqual(RAW, other)

    def test_covers_two_years_of_history_and_every_real_day(self):
        self.assertEqual(WINDOW.start, REAL_START - timedelta(days=gen_pseudo.PSEUDO_DAYS))
        self.assertEqual(CALLS[0]["started_at"][:10], WINDOW.start.isoformat())
        self.assertEqual(CALLS[-1]["started_at"][:10], PROFILE.last_real.date().isoformat())
        real_days = {
            PROFILE.first_real.date() + timedelta(days=i)
            for i in range((PROFILE.last_real.date() - PROFILE.first_real.date()).days + 1)
        }
        pseudo_days = {date.fromisoformat(r["started_at"][:10]) for r in CALLS}
        self.assertLessEqual(real_days, pseudo_days)
        self.assertGreater(len(CALLS), 10_000)

    def test_ids_unique_and_marked_pseudo(self):
        ids = [r["call_id"] for r in CALLS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(i.startswith("p_") for i in ids))
        self.assertTrue(all(r["is_pseudo"] == "true" for r in CALLS))

    def test_rows_follow_the_load_rules(self):
        for r in CALLS:
            self.assertGreater(int(r["duration_seconds"]), 0)
            self.assertLess(r["started_at"], r["ended_at"])
            if r["revenue_usd"]:
                self.assertEqual(r["outcome"], "booked")
            if r["outcome"] == "booked":
                self.assertTrue(r["revenue_usd"])
            if r["answered"] == "false":
                self.assertEqual(r["agent_id"], "")
                self.assertIn(r["outcome"], ("missed", "voicemail"))

    def test_references_exist(self):
        campaigns = {c["campaign_id"] for c in PROFILE.pseudo_campaigns} | {s.campaign_id for s in PROFILE.sources}
        offices = {o.location_id for o in PROFILE.offices}
        for r in CALLS:
            self.assertTrue(not r["campaign_id"] or r["campaign_id"] in campaigns)
            self.assertIn(r["location_id"], offices)

    def test_volume_grows_toward_the_real_level(self):
        first = [r for r in CALLS if r["started_at"] < "2024-11-01"]
        last = [r for r in CALLS if r["started_at"] >= gen_pseudo.stamp(PROFILE.first_real - timedelta(days=61))]
        self.assertGreater(len(last), len(first) * 1.2)


class DailyVolume(unittest.TestCase):
    def test_every_day_stays_within_the_bounds(self):
        low, high = gen_pseudo.bounds(DAILY)
        for day, rows in BY_DAY:
            self.assertTrue(low <= len(rows) <= high, (day, len(rows)))

    def test_average_hits_the_target(self):
        average = len(CALLS) / len(BY_DAY)
        self.assertLess(abs(average - DAILY) / DAILY, 0.05)

    def test_weekends_follow_the_day_of_week_profile(self):
        quiet_weekends = dataclasses.replace(PROFILE, dow_factor=[1, 1, 1, 1, 1, 0.5, 0.2])
        counts = [
            (day, len(gen_pseudo.latest_versions(rows)))
            for day, rows in gen_pseudo.generate(quiet_weekends, WINDOW, daily_mean=DAILY)
        ]
        weekday = [n for day, n in counts if day.weekday() < 5]
        weekend = [n for day, n in counts if day.weekday() >= 5]
        self.assertLess(statistics.mean(weekend), statistics.mean(weekday) * 0.4)

    def test_days_vary(self):
        counts = [len(rows) for _, rows in BY_DAY]
        self.assertGreater(statistics.pstdev(counts) / statistics.mean(counts), 0.1)

    def test_quarter_end_is_busier_than_mid_quarter(self):
        quarter_end = [
            len(rows) for day, rows in BY_DAY if day.month in gen_pseudo.QUARTER_END_MONTHS and day.day >= 25
        ]
        mid_quarter = [
            len(rows) for day, rows in BY_DAY if day.month in gen_pseudo.QUARTER_END_MONTHS and 10 <= day.day < 20
        ]
        self.assertGreater(statistics.mean(quarter_end), statistics.mean(mid_quarter) * 1.05)

    def test_the_bounds_do_not_flatten_the_shape(self):
        low, high = gen_pseudo.bounds(DAILY)
        counts = [len(rows) for _, rows in BY_DAY]
        near_cap = sum(1 for n in counts if n >= high * 0.95)
        self.assertLess(near_cap / len(counts), 0.01)

    def test_small_daily_means_still_hit_the_target(self):
        for mean in (5, 20, 60):
            low, high = gen_pseudo.bounds(mean)
            self.assertLess(low, high)
            rng = random.Random(1)
            totals = [gen_pseudo.day_total(rng, mean, mean) for _ in range(2000)]
            self.assertTrue(all(low <= n <= high for n in totals))
            self.assertLess(abs(statistics.mean(totals) - mean) / mean, 0.1)

    def test_daily_mean_must_be_positive(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            gen_pseudo.positive_int("0")
        self.assertEqual(gen_pseudo.positive_int("5"), 5)

    def test_peak_days_exceed_the_mean(self):
        counts = [len(rows) for _, rows in BY_DAY]
        self.assertGreater(max(counts), DAILY * 1.2)


class Revisions(unittest.TestCase):
    def versions(self):
        grouped = {}
        for r in RAW:
            grouped.setdefault(r["call_id"], []).append(r)
        return grouped

    def test_versions_keep_the_call_fixed(self):
        fixed = (
            "started_at",
            "ended_at",
            "duration_seconds",
            "tracking_number",
            "campaign_id",
            "location_id",
            "agent_id",
            "caller_number_hash",
            "answered",
        )
        for call_id, rows in self.versions().items():
            first = min(rows, key=lambda r: r["updated_at"])
            for other in rows:
                for field in fixed:
                    self.assertEqual(other[field], first[field], (call_id, field))

    def test_a_blank_outcome_is_only_ever_filled_in(self):
        for call_id, rows in self.versions().items():
            ordered = sorted(rows, key=lambda r: r["updated_at"])
            for earlier, later in zip(ordered, ordered[1:], strict=False):
                if earlier["outcome"]:
                    self.assertEqual(later["outcome"], earlier["outcome"], call_id)
                if earlier["revenue_usd"]:
                    self.assertEqual(later["revenue_usd"], earlier["revenue_usd"], call_id)

    def test_revisions_come_hours_after_the_previous_version(self):
        for rows in self.versions().values():
            ordered = sorted(rows, key=lambda r: r["updated_at"])
            for earlier, later in zip(ordered, ordered[1:], strict=False):
                gap = gen_pseudo.parse_stamp(later["updated_at"]) - gen_pseudo.parse_stamp(earlier["updated_at"])
                self.assertGreaterEqual(gap.total_seconds(), 2 * 3600)
                self.assertLessEqual(gap.total_seconds(), 72 * 3600)

    def test_error_rates_match_the_real_data(self):
        calls = len(CALLS)
        revised = sum(1 for rows in self.versions().values() if len(rows) > 1)
        self.assertLess(abs(revised / calls - 0.079), 0.02)
        answered = [r for r in CALLS if r["answered"] == "true"]
        unfilled = sum(1 for r in answered if not r["outcome"])
        self.assertLess(abs(unfilled / len(answered) - 0.0104), 0.008)

    def test_pseudo_rows_name_their_own_source_file(self):
        self.assertTrue(all(r["source_file"] == "pseudo/calls.csv" for r in RAW))

    def test_blank_first_versions_exist(self):
        self.assertTrue(any(r["answered"] == "true" and not r["outcome"] for r in RAW))


class Phasing(unittest.TestCase):
    def test_pseudo_sources_phase_out_before_real_data(self):
        for spec in PROFILE.pseudo_campaigns:
            days = [r["started_at"][:10] for r in CALLS if r["campaign_id"] == spec["campaign_id"]]
            self.assertTrue(days, spec["campaign_id"])
            self.assertLess(max(days), REAL_START.isoformat())
        for spec in PROFILE.pseudo_locations:
            days = [r["started_at"][:10] for r in CALLS if r["location_id"] == spec["location_id"]]
            self.assertTrue(days, spec["location_id"])
            self.assertLess(max(days), (REAL_START - timedelta(days=30)).isoformat())


class Anomalies(unittest.TestCase):
    def test_outage_silences_the_afternoon(self):
        hours = {int(r["started_at"][11:13]) for r in on(date(2025, 2, 11))}
        self.assertFalse(hours & set(range(14, 22)))

    def test_lost_display_tracking_yields_no_display_calls(self):
        for offset in range(7):
            day = date(2026, 3, 3) + timedelta(days=offset)
            self.assertFalse([r for r in on(day) if r["marketing_channel"] == "display"])

    def test_tracking_misconfiguration_raises_unattributed_share(self):
        def share(first, last):
            rows = [r for r in CALLS if first.isoformat() <= r["started_at"][:10] <= last.isoformat()]
            return sum(1 for r in rows if not r["campaign_id"]) / len(rows)

        self.assertGreater(share(date(2025, 6, 10), date(2025, 6, 17)), share(date(2025, 5, 1), date(2025, 5, 31)) * 3)

    def test_holiday_staffing_lowers_answer_rate(self):
        def rate(first, last):
            rows = [r for r in CALLS if first.isoformat() <= r["started_at"][:10] <= last.isoformat()]
            return sum(1 for r in rows if r["answered"] == "true") / len(rows)

        self.assertLess(rate(date(2025, 12, 15), date(2026, 1, 5)), rate(date(2025, 10, 1), date(2025, 11, 15)) - 0.05)

    def test_pricing_change_lowers_booked_revenue(self):
        def average(first, last):
            values = [
                float(r["revenue_usd"])
                for r in CALLS
                if first.isoformat() <= r["started_at"][:10] <= last.isoformat() and r["revenue_usd"]
            ]
            return sum(values) / len(values)

        self.assertLess(
            average(date(2025, 9, 1), date(2025, 9, 30)), average(date(2025, 10, 1), date(2025, 10, 31)) * 0.9
        )


class Lifecycles(unittest.TestCase):
    def test_windows_start_and_end(self):
        life = gen_pseudo.Lifecycle(start=date(2025, 1, 1), end=date(2025, 1, 31), ramp_days=10, wind_down_days=10)
        self.assertEqual(life.level(date(2024, 12, 31)), 0.0)
        self.assertEqual(life.level(date(2025, 2, 1)), 0.0)
        self.assertAlmostEqual(life.level(date(2025, 1, 1)), 0.1)
        self.assertEqual(life.level(date(2025, 1, 15)), 1.0)
        self.assertAlmostEqual(life.level(date(2025, 1, 31)), 0.1)

    def test_seasonal_windows(self):
        life = gen_pseudo.Lifecycle(windows=((date(2025, 3, 1), date(2025, 3, 31)),))
        self.assertEqual(life.level(date(2025, 3, 15)), 1.0)
        self.assertEqual(life.level(date(2025, 4, 1)), 0.0)


if __name__ == "__main__":
    unittest.main()
