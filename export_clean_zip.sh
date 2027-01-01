#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
OUT_ZIP="${1:-$HOME/Desktop/ThreadsVideoStudio_v1.0.0_Clean.zip}"
STAGE_DIR="$(mktemp -d)"
APP_STAGE="$STAGE_DIR/ThreadsVideoStudio"

cleanup() {
  rm -rf "$STAGE_DIR"
}
trap cleanup EXIT

mkdir -p "$APP_STAGE"

rsync -a \
  --exclude '.git/' \
  --exclude '.venv/' \
  --exclude 'venv/' \
  --exclude '__pycache__/' \
  --exclude '*.pyc' \
  --exclude '.DS_Store' \
  --exclude 'threads_auto.json' \
  --exclude 'threads_auth.json' \
  --exclude 'threads_tiktok_auth.json' \
  --exclude 'client_secret.json' \
  --exclude '.env' \
  --exclude 'config.toml' \
  --exclude 'results/' \
  --exclude 'assets/temp/' \
  --exclude 'video_creation/data/licensing.db' \
  --exclude 'video_creation/data/publish_status.json' \
  --exclude 'video_creation/data/tiktok_studio_insights.json' \
  --exclude 'video_creation/data/youtube_token.json' \
  --exclude 'video_creation/data/youtube_client_secret.json' \
  --exclude 'video_creation/data/youtube.key' \
  --exclude 'video_creation/data/threads_trends.json' \
  --exclude 'vercel_license_server/' \
  "$ROOT_DIR/" "$APP_STAGE/"

mkdir -p "$APP_STAGE/results" "$APP_STAGE/video_creation/data"

rm -f "$OUT_ZIP"
(cd "$STAGE_DIR" && zip -rq "$OUT_ZIP" "ThreadsVideoStudio")
echo "Created clean release zip: $OUT_ZIP"
