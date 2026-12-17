SET LOCAL timezone = 'UTC';

CREATE TEMP TABLE journey_callers ON COMMIT DROP AS
SELECT caller_number_hash AS h FROM replaced WHERE caller_number_hash IS NOT NULL
UNION
SELECT c.caller_number_hash FROM calls c JOIN changed USING (call_id) WHERE c.caller_number_hash IS NOT NULL;

DELETE FROM call_journey j USING replaced r WHERE j.started_at = r.started_at AND j.call_id = r.call_id;

DELETE FROM call_journey j USING calls c
WHERE c.caller_number_hash IN (SELECT h FROM journey_callers)
  AND j.started_at = c.started_at AND j.call_id = c.call_id;

INSERT INTO call_journey (include_pseudo, started_at, call_id, is_returning, booked_later, callback_24h, callback_7d,
                          booked_7d, first_booking, calls_to_book, days_to_book)
SELECT include_pseudo, started_at, call_id, is_returning, booked_later, callback_24h, callback_7d, booked_7d,
       first_booking, calls_to_book, days_to_book
FROM call_journey_source
WHERE caller_number_hash = ANY ((SELECT array_agg(h) FROM journey_callers)::text[]);

INSERT INTO call_journey (include_pseudo, started_at, call_id, is_returning, booked_later, callback_24h, callback_7d,
                          booked_7d, first_booking, calls_to_book, days_to_book)
SELECT s.include_pseudo, c.started_at, c.call_id, false, false, false, false, false, false, NULL, NULL
FROM calls c
JOIN changed USING (call_id)
CROSS JOIN (VALUES (false), (true)) s(include_pseudo)
WHERE c.caller_number_hash IS NULL AND (s.include_pseudo OR NOT c.is_pseudo);

INSERT INTO call_journey_state (built_at, follow_up_days) VALUES (now(), 7);
