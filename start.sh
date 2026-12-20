#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
python="$root/.venv/bin/python"
if [[ ! -x "$python" ]]; then
  echo "Environnement Python absent : $root/.venv" >&2
  exit 1
fi
if [[ ! -f "$root/app/dist/index.html" ]]; then
  (cd "$root/app" && npm run build)
fi
port=8765
if curl -fsS "http://127.0.0.1:${port}/api/manifest" >/dev/null 2>&1; then
  echo "Studio Offline est déjà disponible sur http://127.0.0.1:${port}/."
  exit 0
fi
(cd "$root/sync" && "$python" -m studio_sync.cli serve --port "$port") &
echo "Studio Offline démarre sur http://127.0.0.1:${port}/."
