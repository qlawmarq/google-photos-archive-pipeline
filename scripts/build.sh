#!/usr/bin/env bash
set -euo pipefail

# Build and package Cloud Functions using uv vendoring

ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
FN_DIR="$ROOT_DIR/functions"
# Source bucket to upload zips; must be set via env
if [ -z "${SOURCE_BUCKET_NAME:-}" ]; then
  echo "ERROR: SOURCE_BUCKET_NAME env var is not set."
  echo "Set it to your function source bucket name, e.g.:"
  echo "  export SOURCE_BUCKET_NAME=photo-sync-source-<your-project>"
  exit 1
fi
SRC_BUCKET="$SOURCE_BUCKET_NAME"
TS=$(date +%Y%m%d%H%M%S)

cd "$FN_DIR"

# Sync and vendor dependencies into ./vendor
uv sync
# Export runtime requirements for Cloud Functions buildpack to install on Linux
uv export --no-hashes > requirements.txt

echo "Packaging drive-worker-$TS.zip (excluding vendor/.venv)..."
zip -r "$ROOT_DIR/drive-worker-$TS.zip" . -x "*.pyc" "__pycache__/*" "vendor/*" ".venv/*"

# Package photo processor (same source; different entry point)
cp "$ROOT_DIR/drive-worker-$TS.zip" "$ROOT_DIR/photo-processor-$TS.zip"

# Optionally upload zips if SOURCE_BUCKET_NAME is set
UPLOAD_CMD_1="gsutil cp \"$ROOT_DIR/drive-worker-$TS.zip\" gs://$SRC_BUCKET/drive-worker-$TS.zip"
UPLOAD_CMD_2="gsutil cp \"$ROOT_DIR/photo-processor-$TS.zip\" gs://$SRC_BUCKET/photo-processor-$TS.zip"
echo "Upload commands (copy/paste):"
echo "  $UPLOAD_CMD_1"
echo "  $UPLOAD_CMD_2"
echo "Executing uploads..."
eval "$UPLOAD_CMD_1"
eval "$UPLOAD_CMD_2"

# Write Terraform auto tfvars with zip object names and release version
cat > "$ROOT_DIR/terraform/build.auto.tfvars" <<EOF
drive_worker_zip_object   = "drive-worker-$TS.zip"
photo_processor_zip_object = "photo-processor-$TS.zip"
release_version           = "$TS"
EOF

echo "Build complete: drive-worker-$TS.zip, photo-processor-$TS.zip"
echo "Terraform vars written to terraform/build.auto.tfvars"
echo "Uploaded to:"
echo "  gs://$SRC_BUCKET/drive-worker-$TS.zip"
echo "  gs://$SRC_BUCKET/photo-processor-$TS.zip"
