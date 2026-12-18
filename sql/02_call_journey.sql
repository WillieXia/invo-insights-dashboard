SET LOCAL timezone = 'UTC';
SET LOCAL work_mem = '256MB';
LOCK TABLE calls IN SHARE MODE;
TRUNCATE call_journey, call_journey_state;

INSERT INTO call_journey (include_pseudo, started_at, call_id, is_returning, booked_later, callback_24h, callback_7d, booked_7d,
                          first_booking, calls_to_book, days_to_book, caller_number_hash, campaign_id, location_id,
                          outcome, answered, revenue_usd, is_pseudo)
WITH scoped AS (
    SELECT s.include_pseudo, c.call_id, c.caller_number_hash AS h, c.started_at AS t,
           COALESCE(c.outcome = 'booked', false) AS booked, c.campaign_id, c.location_id, c.outcome, c.answered,
           c.revenue_usd, c.is_pseudo
    FROM (VALUES (false), (true)) s(include_pseudo)
    JOIN calls c ON s.include_pseudo OR NOT c.is_pseudo
), w AS (
    SELECT include_pseudo, call_id, h, t, booked, campaign_id, location_id, outcome, answered, revenue_usd, is_pseudo,
           min(t) OVER caller AS first_at,
           max(t) FILTER (WHERE booked) OVER caller AS last_booked,
           count(*) OVER (caller_time RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS calls_upto,
           count(*) OVER (caller_time RANGE BETWEEN CURRENT ROW AND CURRENT ROW) AS peers,
           count(*) FILTER (WHERE booked) OVER (caller_time RANGE BETWEEN CURRENT ROW AND CURRENT ROW) AS booked_peers,
           count(*) OVER (caller_time RANGE BETWEEN CURRENT ROW AND INTERVAL '24 hours' FOLLOWING) AS within_24h,
           count(*) OVER (caller_time RANGE BETWEEN CURRENT ROW AND INTERVAL '7 days' FOLLOWING) AS within_7d,
           count(*) FILTER (WHERE booked)
               OVER (caller_time RANGE BETWEEN CURRENT ROW AND INTERVAL '7 days' FOLLOWING) AS booked_within_7d,
           row_number() OVER (PARTITION BY include_pseudo, h, booked ORDER BY t, call_id) AS booking_rank
    FROM scoped
    WINDOW caller AS (PARTITION BY include_pseudo, h), caller_time AS (PARTITION BY include_pseudo, h ORDER BY t)
)
SELECT include_pseudo,
       t,
       call_id,
       h IS NOT NULL AND first_at < t,
       h IS NOT NULL AND COALESCE(last_booked >= t, false),
       h IS NOT NULL AND within_24h > peers,
       h IS NOT NULL AND within_7d > peers,
       h IS NOT NULL AND booked_within_7d > booked_peers,
       h IS NOT NULL AND booked AND booking_rank = 1,
       CASE WHEN h IS NOT NULL AND booked AND booking_rank = 1 THEN calls_upto END,
       CASE WHEN h IS NOT NULL AND booked AND booking_rank = 1
            THEN floor(extract(epoch FROM t - first_at) / 86400)::int END,
       h,
       campaign_id,
       location_id,
       outcome,
       answered,
       revenue_usd,
       is_pseudo
FROM w
ORDER BY include_pseudo, t, call_id;

INSERT INTO call_journey_state (built_at, follow_up_days) VALUES (now(), 7);

ANALYZE call_journey;
