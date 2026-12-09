#!/usr/bin/env bash
# Run the test suite without writing caches into this (iCloud-synced) folder.
#
#   scripts/test.sh                      # everything
#   scripts/test.sh tests/test_relay.py  # any pytest arguments
#
# Optional SQL parity tests against a local Postgres that has
# every file in migrations/ applied in order (see README):
#   ORIS_TEST_PG_DSN=postgresql://postgres@127.0.0.1:5432/oris_test scripts/test.sh
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_env.sh"
cd "$BACKEND_DIR"
exec "$ORIS_VENV/bin/python" -m pytest -p no:cacheprovider "$@"
