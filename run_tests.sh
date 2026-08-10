#!/bin/bash
# Thin wrapper — delegates to Python for cross-platform compatibility.
# See run_tests.py for full usage and options.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/run_tests.py" "$@"
