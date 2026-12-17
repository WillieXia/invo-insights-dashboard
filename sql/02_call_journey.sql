SET LOCAL timezone = 'UTC';
SET LOCAL work_mem = '256MB';
LOCK TABLE calls IN SHARE MODE;
TRUNCATE call_journey, call_journey_state;

INSERT INTO call_journey (include_pseudo, started_at, call_id, is_returning, booked_later, callback_24h, callback_7d,
                          booked_7d, first_booking, calls_to_book, days_to_book)
SELECT include_pseudo, started_at, call_id, is_returning, booked_later, callback_24h, callback_7d, booked_7d,
       first_booking, calls_to_book, days_to_book
FROM call_journey_source
ORDER BY include_pseudo, started_at, call_id;

INSERT INTO call_journey_state (built_at, follow_up_days) VALUES (now(), 7);
