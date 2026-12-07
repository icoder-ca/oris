# Sourced by the other scripts. Keeps everything that is not source code OUT of
# this folder (it is synced to iCloud): the virtualenv lives elsewhere and
# Python is told not to write __pycache__.
#
#   ORIS_VENV   where the virtualenv lives (default: the scratchpad path below)
#   ORIS_PYTHON which python creates it (default: the python.org 3.11)

ORIS_VENV="${ORIS_VENV:-/private/tmp/claude-501/-Users-shah-Desktop-Everything-AeroSIM-AeroSIM-AeroSIM/cb729905-de78-4d83-a298-af031f3873bc/scratchpad/oris-venv}"
ORIS_PYTHON="${ORIS_PYTHON:-/Library/Frameworks/Python.framework/Versions/3.11/bin/python3}"
BACKEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

export PYTHONDONTWRITEBYTECODE=1
export PYTHONUNBUFFERED=1

case "$ORIS_VENV/" in
  "$BACKEND_DIR"/*)
    echo "ORIS_VENV must not be inside $BACKEND_DIR (iCloud-synced)." >&2
    exit 1
    ;;
esac

if [ ! -x "$ORIS_VENV/bin/python" ]; then
  echo "Creating virtualenv at $ORIS_VENV ..." >&2
  "$ORIS_PYTHON" -m venv "$ORIS_VENV"
  "$ORIS_VENV/bin/pip" install --quiet --upgrade pip
  "$ORIS_VENV/bin/pip" install --quiet -r "$BACKEND_DIR/requirements-dev.txt"
fi
