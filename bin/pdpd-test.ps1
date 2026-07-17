# pdpd-test — test-instance launcher (PowerShell).
#
# Starts a factory-fresh (or previously-used) TEST instance that cannot see production data.
# Overrides are set as PROCESS-SCOPED environment only ($env:), never machine-wide:
#   PDPD_DATA_DIR = <platform default>-test   (derived from the app's own single source)
#   PDPD_PORT     = 8777                        (DB port derives to 9777)
#
# Usage:
#   pdpd-test              start the test instance (zero args works)
#   pdpd-test --reset      wipe ONLY the test copy back to factory-fresh (spec 07 §5)
#   pdpd-test --fresh      alias for --reset

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot

# Single source of truth for the test data dir: the app computes it, we don't hardcode paths.
$TestDataDir = (& uv run --project "$RepoRoot\backend" python -c "from pdpd.paths import default_test_data_dir; print(default_test_data_dir())").Trim()
if ($LASTEXITCODE -ne 0) { throw "could not resolve the test data directory" }

# Process-scoped only — this window and its children, nothing global.
$env:PDPD_DATA_DIR = $TestDataDir
$env:PDPD_PORT = "8777"

& uv run --project "$RepoRoot\backend" pdpd @args
exit $LASTEXITCODE
