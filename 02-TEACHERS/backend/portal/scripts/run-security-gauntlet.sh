#!/usr/bin/env bash
# Compatibility entry point for the complete workspace gate.
set -euo pipefail
PORTAL_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
GATE="$PORTAL_ROOT/../../../scripts/security_gate.py"
if [[ ! -f "$GATE" ]]; then
  echo "The complete workspace gate is absent. For Portal-only CI use scripts/run_security_tests.py --scope portal; that does not verify the workspace." >&2
  exit 2
fi
exec "${CBG_SECURITY_PYTHON:-python3}" "$GATE" "$@"
