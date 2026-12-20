#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
python="$root/.venv/bin/python"
if [[ ! -x "$python" ]]; then
  echo "Environnement Python absent : $root/.venv" >&2
  exit 1
fi

dist="$root/app/dist/index.html"
rebuild=0
if [[ ! -f "$dist" ]]; then
  rebuild=1
elif find "$root/app/src" "$root/app/index.html" "$root/app/package.json" "$root/app/vite.config.ts" "$root/app/tsconfig.json" -newer "$dist" 2>/dev/null | grep -q .; then
  rebuild=1
fi
if [[ "$rebuild" -eq 1 ]]; then
  (cd "$root/app" && npm run build)
fi

port=8765
if command -v lsof >/dev/null 2>&1; then
  mapfile -t pids < <(lsof -t -iTCP:"$port" -sTCP:LISTEN 2>/dev/null || true)
else
  pids=()
fi
for pid in "${pids[@]:-}"; do
  [[ -n "$pid" ]] || continue
  args="$(ps -p "$pid" -o args= 2>/dev/null || true)"
  if [[ "$args" != *studio_sync* ]]; then
    echo "Le port ${port} est occupé par un autre programme (PID ${pid})." >&2
    exit 1
  fi
  kill "$pid"
done
if [[ "${#pids[@]}" -gt 0 ]]; then
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if ! curl -fsS "http://127.0.0.1:${port}/api/manifest" >/dev/null 2>&1; then
      break
    fi
    sleep 0.2
  done
fi

(cd "$root/sync" && "$python" -m studio_sync.cli serve --port "$port") &
server_pid=$!
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
  if curl -fsS "http://127.0.0.1:${port}/api/manifest" >/dev/null 2>&1; then
    echo "Studio Offline démarre sur http://127.0.0.1:${port}/."
    exit 0
  fi
  if ! kill -0 "$server_pid" 2>/dev/null; then
    echo "Le serveur Studio Offline s'est arrêté au démarrage." >&2
    exit 1
  fi
  sleep 0.2
done
echo "Studio Offline démarre sur http://127.0.0.1:${port}/."
