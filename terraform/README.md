# Terraform Deployment

## Variables

Set via `terraform.tfvars` or `-var` flags. Purpose of each:

- `project_id`: Your GCP project identifier; used by all resources and API enablement.
- `region`: Region for Functions/Scheduler and bucket locations (e.g., `asia-northeast1`).
- `ingest_bucket_name`: Target bucket where the Drive worker places extracted/copied items (prefix `zip/`).
- `archive_bucket_name`: Final storage bucket for processed images (`YYYY/MM/` hierarchy).
- `source_bucket_name`: Bucket that hosts function source zips built by `scripts/build.sh`.
- `create_source_bucket`: If `true`, Terraform creates `source_bucket_name`; set `false` to reuse an existing bucket.
- `drive_folder_id`: ID of the Drive folder (shared to the service account) to read ZIPs/images from.
- `schedule_cron`: Cloud Scheduler cadence for invoking the Drive worker.
- `drive_worker_zip_object`: GCS object name of the Drive worker source zip (set by build script).
- `photo_processor_zip_object`: GCS object name of the photo processor source zip (set by build script).
- `release_version`: Arbitrary string (set by build script) to force a new revision deploy.
- `ingest_zip_retention_days`: Lifecycle retention (days) for deleting `zip/` objects in the ingest bucket.

Example `terraform.tfvars`:

```
project_id         = "my-gcp-project"
region             = "asia-northeast1"
ingest_bucket_name = "photos-ingest-my-gcp-project"
archive_bucket_name = "photos-archive-my-gcp-project"
source_bucket_name = "photo-sync-source-my-gcp-project"
drive_folder_id    = "0ABCDxyzEFG..."
schedule_cron      = "0 * * * *"
```

## Build & Deploy

1. Build function sources (see `scripts/build.sh`). The script writes timestamped zips and `terraform/build.auto.tfvars`.
2. If `SOURCE_BUCKET_NAME` env var is set, zips are uploaded automatically. Otherwise, upload manually.
3. `terraform init && terraform apply` — Terraform reads `terraform/build.auto.tfvars` and redeploys with new source objects and `release_version`.

## Notes

- Cloud Scheduler uses OIDC to call the Drive worker; ensure the Drive folder is shared to the service account email.
- If reusing an existing source bucket, set `create_source_bucket=false` in `terraform.tfvars` and provide its name in `source_bucket_name`.
- The photo processor is event-driven on `Object Finalize` of the ingest bucket.
- Edit `time_zone` or `schedule_cron` to change frequency.
- Rebuilds produce new zip names; Terraform uses them to force a new revision deploy. Alternatively, set `release_version` manually to trigger redeploys.
