# Google Photos → Google Cloud Storage Automation

This project automates archiving images from Google Photos into Google Cloud Storage (GCS) via Google Drive. It exists because Google Photos’ API no longer permits automated retrieval of all library content. By leveraging Google Takeout exports to Drive and Cloud Functions, this tool preserves metadata, organizes images by year/month, converts HEIC, prevents duplicates, and optionally cleans up sources.

## Overview

- Inputs: A Google Drive folder containing Google Photos exports (ZIPs from Google Takeout) or images, shared to a service account.
- Flow: Drive Worker (HTTP + Scheduler) copies/extracts to an ingest bucket → Photo Processor (GCS finalize trigger) archives to a target bucket.
- Outputs: `gs://<ARCHIVE_BUCKET>/<YYYY>/<MM>/<filename>` with optional renaming `YYYYMMDD_HHMMSS_XXXX.ext` and metadata (`photo_date`, `file_hash`, `camera_model`).

## Architecture

```
Drive (shared folder) → Drive Worker (HTTP) → gs://<INGEST_BUCKET>/zip/<zip>/<entry>
                                             ↓ finalize
                                   Photo Processor (event) → gs://<ARCHIVE_BUCKET>/<YYYY>/<MM>/
                         Pre‑sync index refresh (archive)  ─► indexes/hash/<sha256>
```

## Requirements

- Tools: gcloud, Terraform ≥ 1.6, Python 3.11, uv, gsutil.
- APIs: run, eventarc, cloudbuild, artifactregistry, pubsub, drive (enabled via Terraform).
- Buckets: Choose globally‑unique names, e.g.:
  - `<project>-photo-ingest-<region>-<env>`
  - `<project>-photo-archive-<region>-<env>`
- Service account: Share the Drive folder with `photo-sync-sa@<PROJECT_ID>.iam.gserviceaccount.com`.

## Google Drive Setup

1. Create a folder to receive exports.
2. Google Takeout → select “Google Photos” → Destination: “Add to Drive”.
   - Schedule: one‑time or every 2 months (Google Takeout limitation).
   - Exports appear as `takeout-*.zip` in Drive.
3. Share the folder to the service account `photo-sync-sa@<PROJECT_ID>.iam.gserviceaccount.com` (Viewer). Grant Editor if you enable ZIP deletion.
4. Retrieve folder ID: open the folder in Drive and copy the ID from the URL `https://drive.google.com/drive/folders/<FOLDER_ID>`.

## Setup

1. Configure Terraform variables (`terraform/terraform.tfvars`)

```
project_id             = "<PROJECT_ID>"
region                 = "<REGION>"             # e.g., asia-northeast1
ingest_bucket_name     = "<INGEST_BUCKET>"      # globally unique
archive_bucket_name    = "<ARCHIVE_BUCKET>"     # globally unique
source_bucket_name     = "<SOURCE_BUCKET>"      # for function zips
drive_folder_id        = "<FOLDER_ID>"
schedule_cron          = "0 2 1 * *"            # monthly (JST example)
ingest_zip_retention_days = 30                   # lifecycle cleanup
```

2. Build & upload sources

```
export SOURCE_BUCKET_NAME=<SOURCE_BUCKET>
scripts/build.sh
```

3. Deploy

```
cd terraform && terraform init && terraform apply
```

## Terraform Variables & tfvars Workflow

- Do not commit `terraform/terraform.tfvars`. Use `terraform/example.terraform.tfvars` as a template: copy to `terraform/terraform.tfvars` and customize per project/environment.
- Alternatives:
  - Environment variables `TF_VAR_<name>` (e.g., `TF_VAR_project_id`, `TF_VAR_ingest_bucket_name`).
  - Pass a var file: `terraform apply -var-file=terraform/production.tfvars`.
- The build script writes `terraform/build.auto.tfvars` with timestamped zip object names and `release_version`. Terraform auto‑loads `*.auto.tfvars`. Do not edit or commit this file.
- Recommended (optional): configure a remote backend (e.g., GCS) for Terraform state when working in teams.

## Usage

- Trigger Drive worker: `gcloud scheduler jobs run drive-worker-schedule --location <REGION>`
- Check ingest: `gsutil ls gs://<INGEST_BUCKET>/zip/<zip_basename>/`
- Check archive: `gsutil ls gs://<ARCHIVE_BUCKET>/$(date +%Y)/$(date +%m)/`

## Configuration (key toggles)

- Drive worker: `REFRESH_INDEX_BEFORE_SYNC`, `INDEX_REFRESH_SINCE_DAYS`, `INDEX_REFRESH_MAX_OBJECTS`, `MAX_ZIP_FILES`, `DELETE_DRIVE_ZIPS`.
- Photo processor: `ENABLE_RENAME`, `ENABLE_HASH_INDEX`, `DELETE_INGEST_SOURCE`, `LOG_LEVEL`.
- Ingest lifecycle: `ingest_zip_retention_days` to auto‑delete `zip/` objects after N days.

## Notes

- Google Photos API does not support automated exports of existing libraries; this pipeline uses Drive + Takeout.
- Pre‑sync index refresh indexes recent archive objects to prevent duplicates even for manual uploads.
