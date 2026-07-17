#!/usr/bin/env bash
# pdpd-test — test-instance launcher (POSIX).
#
# Starts a factory-fresh (or previously-used) TEST instance that cannot see production data.
# Overrides are set as PROCESS-SCOPED environment only (not exported machine-wide):
#   PDPD_DATA_DIR = <platform default>-test   (derived from the app's own single source)
#   PDPD_PORT     = 8777                        (DB port derives to 9777)
#
# Usage:
#   pdpd-test              start the test instance (zero args works)
#   pdpd-test --reset      wipe ONLY the test copy back to factory-fresh (spec 07 §5)
#   pdpd-test --fresh      alias for --reset
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"

# Single source of truth for the test data dir: the app computes it, we don't hardcode paths.
TEST_DATA_DIR="$(uv run --project "$REPO_ROOT/backend" python -c 'from pdpd.paths import default_test_data_dir; print(default_test_data_dir())')"

# Process-scoped only — this invocation and its children, nothing global.
PDPD_DATA_DIR="$TEST_DATA_DIR" PDPD_PORT="8777" \
    exec uv run --project "$REPO_ROOT/backend" pdpd "$@"
