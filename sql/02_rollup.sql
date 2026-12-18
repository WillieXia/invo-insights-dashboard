LOCK TABLE calls IN SHARE MODE;
SET LOCAL invo.rollup_rebuild = on;
DELETE FROM calls_daily WHERE is_pseudo = :pseudo;
DELETE FROM agents_daily WHERE is_pseudo = :pseudo;

SELECT rollup_fill(format('SELECT %s, 1 AS sign FROM calls WHERE is_pseudo = %L', rollup_source_columns(), :'pseudo'));

SELECT calls_meta_recompute();

ANALYZE calls_daily, agents_daily;
