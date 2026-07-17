#!/usr/bin/env bash
# pdpd — production launcher (POSIX).
#
# Starts pdpd on the platform defaults. It sets NOTHING: no PDPD_* overrides, no global
# state. Resolution falls through to the platform default data directory and port set.
# There is deliberately no --reset here — reset exists only in pdpd-test (spec 07 §4-5).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"

# Any arguments pass straight through (e.g. --port for a one-off, per-process only).
exec uv run --project "$REPO_ROOT/backend" pdpd "$@"
