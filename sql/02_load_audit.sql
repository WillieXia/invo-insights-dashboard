TRUNCATE load_audit;

WITH raw_stats AS (
    SELECT count(*) AS raw_rows, count(DISTINCT call_id) AS distinct_ids FROM raw.calls WHERE NOT is_pseudo
),
c AS (
    SELECT * FROM calls WHERE NOT is_pseudo
),
loaded AS (
    SELECT count(*) AS n FROM c
)
INSERT INTO load_audit (check_name, position, label, severity, rows, total, detail)
SELECT v.check_name, v.position, v.label, v.severity, v.rows, v.total, v.detail
FROM raw_stats r, loaded l,
LATERAL (VALUES
    ('raw_rows', 1, 'Rows read from the call files', 'info', r.raw_rows, r.raw_rows,
        'Every row in calls.csv and the hourly batch files, before any clean-up'),
    ('duplicate_rows', 2, 'Duplicate call rows dropped', 'warning', r.raw_rows - r.distinct_ids, r.raw_rows,
        'Same call_id appearing more than once; only the newest update is kept'),
    ('loaded_rows', 3, 'Calls loaded', 'info', l.n, r.raw_rows,
        'Unique calls that reached the dashboard'),
    ('missing_campaign', 4, 'No marketing source', 'warning',
        (SELECT count(*) FROM c WHERE dq_flag = 'missing_campaign')::int, l.n,
        'Calls with no campaign; shown as Unattributed'),
    ('answered_no_outcome', 5, 'Answered but no outcome', 'warning',
        (SELECT count(*) FROM c WHERE dq_flag = 'answered_no_outcome')::int, l.n,
        'Shown as Unknown outcome'),
    ('answered_no_agent', 6, 'Answered with no agent', 'warning',
        (SELECT count(*) FROM c WHERE answered AND agent_id IS NULL)::int, l.n,
        'Leaves these calls out of the agent comparison'),
    ('booked_no_revenue', 7, 'Booked with no revenue', 'error',
        (SELECT count(*) FROM c WHERE outcome = 'booked' AND COALESCE(revenue_usd, 0) = 0)::int, l.n,
        'Understates booked revenue'),
    ('revenue_not_booked', 8, 'Revenue on a call that is not booked', 'error',
        (SELECT count(*) FROM c WHERE revenue_usd > 0 AND outcome IS DISTINCT FROM 'booked')::int, l.n,
        'Overstates booked revenue if counted'),
    ('duration_mismatch', 9, 'Duration disagrees with start and end', 'error',
        (SELECT count(*) FROM c WHERE abs(extract(epoch FROM ended_at - started_at) - duration_seconds) > 1)::int, l.n,
        'Call length is unreliable for these rows')
) AS v(check_name, position, label, severity, rows, total, detail);
