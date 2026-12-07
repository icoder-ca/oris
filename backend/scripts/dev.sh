#!/usr/bin/env bash
# Run the API locally on http://127.0.0.1:8787 with the in-memory store, the
# mock engine and the mock language model. No keys, no network.
#
#   scripts/dev.sh              # start
#   PORT=9000 scripts/dev.sh    # another port
#   ENGINE=soniox SONIOX_API_KEY=... scripts/dev.sh   # try the real speech engine
#   LLM=none scripts/dev.sh     # no refined pass, /v1/clarify answers 503
#   LLM=anthropic ANTHROPIC_API_KEY=... scripts/dev.sh   # the real language model
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_env.sh"
cd "$BACKEND_DIR"

export ENV=dev
export STORE=memory
export ENGINE="${ENGINE:-mock}"
export LLM="${LLM:-mock}"
export APPSTORE_ENV=xcode

exec "$ORIS_VENV/bin/python" -m uvicorn --factory app.main:create_app \
  --host 127.0.0.1 --port "${PORT:-8787}" \
  --no-access-log --ws-max-size 1048576
