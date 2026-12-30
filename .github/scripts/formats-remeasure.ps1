# Formats re-measure on windows-latest (prepared by سراج, 2026-12-29)
# Mirrors formats-engine/run_all.sh, in PowerShell, without the test suite
# (the required formats job already runs it) and without packing.
# Output: regenerated data/capability.json, data/audit.json,
# reports/capability-report.md, measurements.json, manifest.json
# in the working tree, for the workflow to upload as an artifact.
# Nothing here commits or pushes: the archive + EXPECTED + README land
# in one commit by a human, candidate unsigned until Mohamed signs.
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

Set-Location formats-engine

# Stamp the measuring build first: the tables are only true for this FFmpeg.
ffmpeg -version | Select-Object -First 3
ffprobe -version | Select-Object -First 1
python --version

python -m formats_engine.cli catalog
if ($LASTEXITCODE -ne 0) { throw 'catalog failed' }

# Three whole passes, spaced, exactly as run_all.sh: a row's samples must
# come from different machine states. AUDIT_SPACING_SECONDS overrides.
$spacing = 600
if ($env:AUDIT_SPACING_SECONDS) { $spacing = [int]$env:AUDIT_SPACING_SECONDS }
New-Item -ItemType Directory -Force data/runs | Out-Null

foreach ($pass in 1..3) {
  Remove-Item data/audit-part-*.json -ErrorAction SilentlyContinue
  foreach ($i in 0..7) {
    python -m formats_engine.cli audit --shard "$i/8" --out "data/audit-part-$i.json"
    if ($LASTEXITCODE -ne 0) { throw "audit pass $pass shard $i failed" }
  }
  $parts = Get-ChildItem data/audit-part-*.json | ForEach-Object { $_.FullName }
  python -m formats_engine.cli merge-audit @parts --out "data/runs/pass-$pass.json"
  if ($LASTEXITCODE -ne 0) { throw "merge-audit pass $pass failed" }
  if ($pass -lt 3) { Start-Sleep -Seconds $spacing }
}

$runs = Get-ChildItem data/runs/pass-*.json | ForEach-Object { $_.FullName }
python -m formats_engine.cli merge-runs @runs --out data/audit.json
if ($LASTEXITCODE -ne 0) { throw 'merge-runs failed' }
python -m formats_engine.cli report
if ($LASTEXITCODE -ne 0) { throw 'report failed' }
python -m formats_engine.cli measurements --out measurements.json
if ($LASTEXITCODE -ne 0) { throw 'measurements failed' }
python -m formats_engine.cli manifest --out manifest.json
if ($LASTEXITCODE -ne 0) { throw 'manifest failed' }

# Same cleanup run_all.sh does before packing: build output is not a package.
Get-ChildItem -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
Get-ChildItem -Recurse -Filter *.pyc | Remove-Item -Force
Remove-Item -Recurse -Force work, data/runs -ErrorAction SilentlyContinue
Remove-Item data/audit-part-*.json -ErrorAction SilentlyContinue

Write-Output 're-measure done: capability/audit/report/measurements/manifest regenerated'
