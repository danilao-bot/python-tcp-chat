#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/home/ubuntu/python-tcp-chat}"
DEPLOY_SHA="${DEPLOY_SHA:-}"

cd "$APP_DIR"
PREV_SHA="$(git rev-parse HEAD)"
echo "Current commit: $PREV_SHA"

rollback() {
  echo "ERROR: Deployment failed, rolling back to $PREV_SHA..."
  git checkout -f "$PREV_SHA" || true
  git reset --hard "$PREV_SHA" || true
  sudo systemctl restart chat-server chat-web || true
  exit 1
}
trap rollback ERR

git fetch origin main
if [ -n "$DEPLOY_SHA" ]; then
  git checkout -f "$DEPLOY_SHA"
else
  git reset --hard origin/main
fi

# Ensure no stale detached edits conflict and Python compiles cleanly
python3 -m py_compile src/*.py tests/*.py deploy/smoke_test.py

sudo systemctl restart chat-server chat-web
sleep 2

for svc in chat-server chat-web caddy; do
  status="$(sudo systemctl is-active "$svc")"
  echo "Service $svc: $status"
  if [ "$status" != "active" ]; then
    echo "Service $svc is not active!"
    false
  fi
done

echo "Deployed $(git rev-parse --short HEAD) successfully."
