# pdpd — production launcher (PowerShell).
#
# Starts pdpd on the platform defaults. It sets NOTHING: no PDPD_* overrides, no global
# state. Resolution falls through to the platform default data directory and port set.
# There is deliberately no --reset here — reset exists only in pdpd-test (spec 07 §4-5).

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot

# Any arguments pass straight through (e.g. --port for a one-off, per-process only).
& uv run --project "$RepoRoot\backend" pdpd @args
exit $LASTEXITCODE
