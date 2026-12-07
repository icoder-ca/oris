#!/usr/bin/env bash
# Run the API locally on http://127.0.0.1:8787 with the in-memory store and
# the mock engine. No keys, no network.
#
#   scripts/dev.sh              # start
#   PORT=9000 scripts/dev.sh    # another port
#   ENGINE=soniox SONIOX_API_KEY=... scripts/dev.sh   # try the real speech engine
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_env.sh"
cd "$BACKEND_DIR"

export ENV=dev
export STORE=memory
export ENGINE="${ENGINE:-mock}"
export APPSTORE_ENV=xcode

exec "$ORIS_VENV/bin/python" -m uvicorn --factory app.main:create_app \
  --host 127.0.0.1 --port "${PORT:-8787}" \
  --no-access-log --ws-max-size 1048576
