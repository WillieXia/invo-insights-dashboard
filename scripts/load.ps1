param(
    [switch]$Pseudo,
    [switch]$PseudoOnly,
    [int]$PseudoDailyCalls = 10000
)

$ErrorActionPreference = "Stop"
function Find-Python {
    foreach ($name in "python3", "python") {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        try {
            & $cmd.Source -c "import sys" *> $null
            if ($LASTEXITCODE -eq 0) { return $cmd.Source }
        } catch {
            continue
        }
    }
    throw "python is required to generate pseudo data"
}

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
psql -1 -v ON_ERROR_STOP=1 -q -f sql/01_schema.sql
if ($LASTEXITCODE -ne 0) { throw "schema setup failed" }
psql -v ON_ERROR_STOP=1 -q -f sql/06_pipeline_login.sql
if ($LASTEXITCODE -ne 0) { throw "pipeline login setup failed" }

if (-not $env:PIPELINE_PASSWORD) { throw "Set PIPELINE_PASSWORD in .env and run ALTER ROLE pipeline_role PASSWORD '...' as an admin" }
$env:PGUSER = if ($env:PIPELINE_USER) { $env:PIPELINE_USER } else { "pipeline_role" }
$env:PGPASSWORD = $env:PIPELINE_PASSWORD
if (-not $PseudoOnly) {
    psql -v ON_ERROR_STOP=1 -f sql/02_load.sql
    if ($LASTEXITCODE -ne 0) { throw "load failed" }
}
if ($Pseudo -or $PseudoOnly) {
    & (Find-Python) scripts/gen_pseudo.py --daily-mean $PseudoDailyCalls
    if ($LASTEXITCODE -ne 0) { throw "pseudo data generation failed" }
    psql -v ON_ERROR_STOP=1 -f sql/02_load_pseudo.sql
    if ($LASTEXITCODE -ne 0) { throw "pseudo load failed" }
}
psql -c "SELECT (SELECT count(*) FROM raw.calls WHERE NOT is_pseudo) AS raw_calls, (SELECT count(*) FROM calls WHERE NOT is_pseudo) AS calls, (SELECT count(*) FROM calls WHERE is_pseudo) AS pseudo_calls, (SELECT count(*) FROM campaigns) AS campaigns, (SELECT count(*) FROM locations) AS locations"
