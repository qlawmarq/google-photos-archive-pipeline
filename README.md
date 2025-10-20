# Google Photos → Google Cloud Storage Automation

This project automates archiving images from Google Photos into Google Cloud Storage (GCS) via Google Drive. It exists because Google Photos’ API no longer permits automated retrieval of all library content. By leveraging Google Takeout exports to Drive and Cloud Functions, this tool preserves metadata, organizes images by year/month, converts HEIC, prevents duplicates, and optionally cleans up sources.

## Overview

- Inputs: A Google Drive folder containing Google Photos exports (ZIPs from Google Takeout) or images, shared to a service account.
- Flow: Drive Worker (HTTP + Scheduler) copies/extracts to an ingest bucket → Photo Processor (GCS finalize trigger) archives to a target bucket.
- Outputs: `gs://<ARCHIVE_BUCKET>/<YYYY>/<MM>/<filename>` with optional renaming `YYYYMMDD_HHMMSS_XXXX.ext` and metadata (`photo_date`, `file_hash`, `camera_model`).

## Architecture

```mermaid
flowchart TD
  GP[Google Photos]
  T[Google Takeout Export - ZIPs]
  GD[Google Drive Shared Folder]
  DW[Drive Worker - Cloud Functions + Scheduler]
  IB[(GCS Ingest Bucket)]
  PP[Photo Processor - GCS finalize event]
  AB[(GCS Archive Bucket)]
  IDX[Index Refresh- Pre‑sync]
  DUP[Hash Index - indexes/hash/<sha256>]
  LC[Lifecycle Rules -zip/ cleanup]

  GP --> T --> GD
  GD --> DW --> IB
  IB -->|finalize| PP --> AB
  AB --> DUP
  DW -. optional .-> IDX
  IB -. optional .-> LC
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
notification_email     = "your-email@example.com"  # for alerts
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

What it does
- Automatically archives Google Photos exports (ZIPs in Drive) and direct images to GCS.
- Organizes files under `/<YYYY>/<MM>/` and converts HEIC/HEIF to JPEG.
- Prevents duplicate uploads using a hash index; indexes recent, manual uploads before each run.
- Optional cleanup: delete Drive ZIPs (requires Editor) and ingest sources; lifecycle removes old ZIP extracts.

Typical run (scheduled)
1. Cloud Scheduler invokes the Drive Worker at your cadence.
2. Drive Worker scans the shared Drive folder, extracts `takeout-*.zip` and copies supported images to `gs://<INGEST_BUCKET>/zip/<zip_basename>/<entry>`.
3. Each new object finalizes and triggers the Photo Processor.
4. Photo Processor archives images to `gs://<ARCHIVE_BUCKET>/<YYYY>/<MM>/`, sets metadata (`photo_date`, `file_hash`, `camera_model`), and (optionally) deletes the ingest source.

Manual trigger
```
gcloud scheduler jobs run drive-worker-schedule --location <REGION>
```

Outputs
- Archive path: `gs://<ARCHIVE_BUCKET>/<YYYY>/<MM>/<filename>`
- Renaming (when enabled): `YYYYMMDD_HHMMSS_XXXX.ext` using EXIF date; otherwise the original filename is kept.
- Metadata on archived objects: `upload_date`, `photo_date`, `file_hash`, `original_name`, `camera_model`.

Behavior details
- Duplicates: The processor skips files whose SHA256 is already indexed. The worker refreshes the index for recently updated archive objects so manual uploads are covered.
- HEIC/HEIF: Converted to high‑quality JPEG; EXIF/ICC preserved where available.
- Ingest cleanup: Enable `DELETE_INGEST_SOURCE=true` to remove sources after archival.
- Drive ZIP cleanup: Enable `DELETE_DRIVE_ZIPS=true` (and grant Editor to the service account) to delete processed ZIPs.
- Lifecycle: `ingest_zip_retention_days` deletes old `zip/` entries automatically.

Monitoring and Notifications
```
# Drive Worker logs
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="drive-worker"' --limit=50

# Photo Processor logs
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="photo-processor"' --limit=50
```

Email notifications are automatically sent to the configured `notification_email` address for:
- Drive Worker successful completion (once per execution)
- Drive Worker errors
- Photo Processor errors

Note: Initial notifications may arrive in spam/junk folder. Add `ErrorReportingNotifications-noreply@google.com` to your contacts to ensure delivery.

## Configuration (key toggles)

- `REFRESH_INDEX_BEFORE_SYNC` (Drive worker)

  - Purpose: Refresh archive hash index before copying/extracting to ensure duplicates are detected for manual/pre‑existing files.
  - Default: `true`
  - Set in: `terraform/functions.tf` under `google_cloudfunctions2_function.drive_worker.service_config.environment_variables`.

- `INDEX_REFRESH_SINCE_DAYS` (Drive worker)

  - Purpose: Limit index refresh to objects updated within the last N days.
  - Default: `30`
  - Set in: same env block as above (`environment_variables`).

- `INDEX_REFRESH_MAX_OBJECTS` (Drive worker)

  - Purpose: Cap the number of archive objects processed per refresh to avoid long runs.
  - Default: `500`
  - Set in: same env block.

- `MAX_ZIP_FILES` (Drive worker)

  - Purpose: Throttle ZIP extraction; process at most N image entries per run (0 = no limit).
  - Default: `0`
  - Set in: same env block.

- `DELETE_DRIVE_ZIPS` (Drive worker)

  - Purpose: Delete ZIPs from Drive after successful extraction (requires Editor permission on the Drive folder for the service account).
  - Default: `false`
  - Set in: same env block.

- `ENABLE_RENAME` (Photo processor)

  - Purpose: Rename archived files to `YYYYMMDD_HHMMSS_XXXX.ext` based on EXIF date.
  - Default: `true`
  - Set in: `terraform/functions.tf` under `google_cloudfunctions2_function.photo_processor.service_config.environment_variables`.

- `ENABLE_HASH_INDEX` (Photo processor)

  - Purpose: Create and use `indexes/hash/<sha256>` markers for O(1) duplicate detection.
  - Default: `true`
  - Set in: same env block.

- `DELETE_INGEST_SOURCE` (Photo processor)

  - Purpose: Delete source objects in the ingest bucket after successful archival to keep it clean and prevent reprocessing.
  - Default: `false`
  - Set in: same env block.

- `LOG_LEVEL` (both)

  - Purpose: Control verbosity (`INFO`, `DEBUG`, etc.).
  - Default: `INFO`
  - Set in: respective env blocks.

- `ingest_zip_retention_days` (Terraform variable)
  - Purpose: Lifecycle policy to auto‑delete `zip/` prefix objects in the ingest bucket after N days.
  - Default: `30`
  - Set in: `terraform/terraform.tfvars` (or `TF_VAR_ingest_zip_retention_days`).

## Troubleshooting

### Error 409: Bucket already exists

If you encounter this error during `terraform apply`:

```
Error: googleapi: Error 409: Your previous request to create the named bucket succeeded and you already own it., conflict

  with google_storage_bucket.source[0],
  on storage.tf line 25
```

**Cause**: The source bucket exists but is not in the Terraform state file.

**Solution 1 (Recommended)**: Import the existing bucket into Terraform

```bash
cd terraform
terraform import 'google_storage_bucket.source[0]' <SOURCE_BUCKET_NAME>
terraform plan  # Verify no changes needed
terraform apply
```

**Solution 2**: Use the existing bucket without Terraform management

Add to `terraform/terraform.tfvars`:
```hcl
create_source_bucket = false
```

Then run `terraform apply`.

## Notes

- Google Photos API does not support automated exports of existing libraries; this pipeline uses Drive + Takeout.
- Pre‑sync index refresh indexes recent archive objects to prevent duplicates even for manual uploads.
