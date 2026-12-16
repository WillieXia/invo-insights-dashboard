$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Get-Content (Join-Path $root ".env") | ForEach-Object {
    if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
        Set-Item -Path "Env:$($Matches[1])" -Value $Matches[2].Trim()
    }
}

$db = $env:PGDATABASE
$env:PGDATABASE = "postgres"
$exists = psql -tAc "SELECT 1 FROM pg_database WHERE datname = '$db'"
if (-not $exists) { psql -v ON_ERROR_STOP=1 -c "CREATE DATABASE $db" }

$env:PGDATABASE = $db
psql -v ON_ERROR_STOP=1 -f sql/01_schema.sql
psql -v ON_ERROR_STOP=1 -f sql/02_load.sql
psql -c "SELECT (SELECT count(*) FROM raw.calls) AS raw_calls, (SELECT count(*) FROM calls) AS calls, (SELECT count(*) FROM campaigns) AS campaigns, (SELECT count(*) FROM locations) AS locations"
