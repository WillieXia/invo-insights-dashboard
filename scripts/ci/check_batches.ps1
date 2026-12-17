param([string]$Python = "python3")

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root

$snapshot = @"
SELECT concat_ws(' ',
    (SELECT count(*) || ':' || md5(string_agg(c::text, ',' ORDER BY c.call_id)) FROM calls c),
    (SELECT count(*) || ':' || md5(string_agg(d::text, ',' ORDER BY d::text)) FROM calls_daily d),
    (SELECT count(*) || ':' || md5(string_agg(j::text, ',' ORDER BY j.include_pseudo, j.started_at, j.call_id))
     FROM call_journey j),
    (SELECT md5(string_agg(a.check_name || '=' || a.rows || '/' || a.total, ',' ORDER BY a.position)) FROM load_audit a),
    (SELECT count(*) FROM call_journey_state))
"@

function Get-Snapshot {
    $value = psql -v ON_ERROR_STOP=1 -tA -c $snapshot
    if ($LASTEXITCODE -ne 0) { throw "snapshot query failed" }
    return $value
}

function Reset-Data {
    Remove-Item data/incoming, data/later -Recurse -Force -ErrorAction SilentlyContinue
    Copy-Item fixtures/calls.csv data/calls.csv -Force
}

try {
    Reset-Data
    & $Python scripts/ci/split_batches.py data/calls.csv data/incoming --batches 0 --base-share 1 --callers 150
    if ($LASTEXITCODE -ne 0) { throw "pooling callers failed" }
    & ./scripts/load.ps1
    $full = Get-Snapshot

    & $Python scripts/ci/split_batches.py data/calls.csv data/incoming --batches 4
    if ($LASTEXITCODE -ne 0) { throw "splitting the fixture failed" }
    New-Item -ItemType Directory -Force data/later | Out-Null
    Move-Item data/incoming/batch_03.csv, data/incoming/batch_04.csv data/later/

    & ./scripts/load.ps1
    psql -v ON_ERROR_STOP=1 -q -c "DELETE FROM call_journey_state"
    if ($LASTEXITCODE -ne 0) { throw "could not mark call_journey stale" }
    Move-Item data/later/*.csv data/incoming/
    & ./scripts/load.ps1 -Incoming
    & ./scripts/load.ps1 -Incoming
    $batched = Get-Snapshot

    $loaded = psql -v ON_ERROR_STOP=1 -tA -c "SELECT count(*) FROM raw.load_batches"
    if ($loaded -ne "4") { throw "expected 4 recorded batches, found $loaded" }
    if ($batched -ne $full) {
        throw "hourly batches differ from a full reload:`n full:    $full`n batched: $batched"
    }
    $returning = psql -v ON_ERROR_STOP=1 -tA -c "SELECT count(*) FROM call_journey WHERE is_returning"
    if ([int]$returning -eq 0) { throw "the check data has no returning callers, so journeys were not exercised" }
    Write-Output "hourly batches match a full reload: $batched"
} finally {
    Reset-Data
}
