CREATE INDEX IF NOT EXISTS calls_started_at_call_id_idx ON calls (started_at DESC, call_id DESC);
CREATE INDEX IF NOT EXISTS calls_campaign_started_idx ON calls (campaign_id, started_at);
CREATE INDEX IF NOT EXISTS calls_outcome_started_idx ON calls (outcome, started_at);
DROP INDEX IF EXISTS calls_started_at_idx;
DROP INDEX IF EXISTS calls_campaign_id_idx;
DROP INDEX IF EXISTS calls_outcome_idx;
ANALYZE calls;
