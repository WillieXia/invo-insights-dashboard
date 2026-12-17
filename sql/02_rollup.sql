LOCK TABLE calls IN SHARE MODE;
SET LOCAL invo.rollup_rebuild = on;
DELETE FROM calls_daily WHERE is_pseudo = :pseudo;

INSERT INTO calls_daily (day, campaign_id, location_id, outcome, answered, agent_id, is_pseudo, calls, revenue)
SELECT (started_at AT TIME ZONE 'UTC')::date, campaign_id, location_id, outcome, answered, agent_id, is_pseudo,
       count(*), COALESCE(sum(revenue_usd), 0)
FROM calls
WHERE is_pseudo = :pseudo
GROUP BY 1, 2, 3, 4, 5, 6, 7;

SELECT calls_meta_recompute();
