# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a Google Cloud Platform (GCP) automation system that archives Google Photos exports to Google Cloud Storage. It uses two Cloud Functions (Gen2) orchestrated via Terraform:

1. **Drive Worker** (`drive_worker_main.py`): HTTP-triggered function (via Cloud Scheduler) that scans a Google Drive folder for Google Takeout ZIPs/images and copies/extracts them to an ingest GCS bucket.
2. **Photo Processor** (`main.py`): GCS finalize event-triggered function that processes images from the ingest bucket, converts HEIC to JPEG, organizes by year/month, handles duplicates via hash indexing, and archives to the target bucket.

The system exists because Google Photos API no longer permits automated retrieval of all library content.

## Architecture

- **Data Flow**: Google Photos → Takeout → Google Drive → Drive Worker → Ingest Bucket → Photo Processor → Archive Bucket
- **Entry Points**:
  - Drive Worker: `drive_worker_main.py:drive_sync()` (HTTP function)
  - Photo Processor: `main.py:process_photo()` (CloudEvent function)
- **Infrastructure**: All resources defined in `terraform/` (GCS buckets, Cloud Functions, IAM, Cloud Scheduler, Eventarc triggers)

## Development Commands

### Prerequisites
- Python 3.11+ with `uv` package manager
- Terraform ≥ 1.6
- `gcloud` CLI configured with your GCP project
- `gsutil` for bucket operations

### Build & Package Functions
```bash
# Set your source bucket first (globally unique name)
export SOURCE_BUCKET_NAME=photo-sync-source-<project>

# Build both functions, upload ZIPs to GCS, and generate terraform/build.auto.tfvars
scripts/build.sh
```

The build script:
- Runs `uv sync` to install dependencies
- Exports `requirements.txt` for Cloud Functions buildpack
- Creates timestamped ZIPs: `drive-worker-YYYYMMDDHHMMSS.zip` and `photo-processor-YYYYMMDDHHMMSS.zip`
- Uploads to `gs://$SOURCE_BUCKET_NAME/`
- Writes `terraform/build.auto.tfvars` with zip object names and release version

### Local Development
```bash
cd functions

# Install dependencies (creates .venv)
uv sync

# Activate virtual environment
source .venv/bin/activate  # or .venv/Scripts/activate on Windows

# Run functions locally (using functions-framework)
functions-framework --target=drive_sync --source=drive_worker_main.py --debug
functions-framework --target=process_photo --source=main.py --signature-type=cloudevent --debug
```

### Deploy Infrastructure
```bash
cd terraform

# First time: copy example tfvars and customize
cp example.terraform.tfvars terraform.tfvars
# Edit terraform.tfvars with your project_id, region, bucket names, drive_folder_id, etc.

# Initialize Terraform
terraform init

# Plan changes
terraform plan

# Apply infrastructure
terraform apply
```

### Manual Testing
```bash
# Trigger Drive Worker manually via Cloud Scheduler
gcloud scheduler jobs run drive-worker-schedule --location <REGION>

# View Drive Worker logs
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="drive-worker"' --limit=50

# View Photo Processor logs
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="photo-processor"' --limit=50
```

## Key Configuration Variables

All environment variables are set via Terraform in `terraform/functions.tf`. Key toggles:

### Drive Worker (`drive_worker_main.py`)
- `INGEST_BUCKET_NAME`: Target bucket for extracted/copied files
- `DRIVE_FOLDER_ID`: Google Drive folder ID to scan
- `REFRESH_INDEX_BEFORE_SYNC`: Pre-sync index refresh (default: `true`)
- `INDEX_REFRESH_SINCE_DAYS`: Limit refresh to objects updated in last N days (default: `30`)
- `INDEX_REFRESH_MAX_OBJECTS`: Max objects to process per refresh (default: `500`)
- `MAX_ZIP_FILES`: Throttle ZIP extraction, 0 = no limit (default: `0`)
- `DELETE_DRIVE_ZIPS`: Delete ZIPs from Drive after extraction (default: `false`, requires Editor permission)

### Photo Processor (`main.py`)
- `ARCHIVE_BUCKET`: Final storage bucket name
- `ENABLE_RENAME`: Rename files to `YYYYMMDD_HHMMSS_XXXX.ext` using EXIF date (default: `true`)
- `ENABLE_HASH_INDEX`: Use `indexes/hash/<sha256>` for O(1) duplicate detection (default: `true`)
- `DELETE_INGEST_SOURCE`: Delete source from ingest bucket after archival (default: `false`)

### Both Functions
- `LOG_LEVEL`: Logging verbosity (`INFO`, `DEBUG`, etc.)

### Notifications (`terraform/monitoring.tf`)
- `notification_email`: Email address for Cloud Monitoring alerts
- Notifications sent for:
  - Drive Worker successful completion (once per execution)
  - Drive Worker errors
  - Photo Processor errors
- Initial notifications may go to spam; add `ErrorReportingNotifications-noreply@google.com` to contacts
- Cost: Free in 2025, ~$0.30/month starting May 2026

## Important Implementation Details

### Dependency Management
- Uses **uv** for fast Python dependency resolution
- `pyproject.toml`: Source of truth for dependencies
- `requirements.txt`: Auto-generated by `uv export --no-hashes` for Cloud Functions buildpack
- Never manually edit `requirements.txt`

### Terraform State
- `terraform/build.auto.tfvars`: Auto-generated by build script (timestamped zips, release version), DO NOT edit or commit
- `terraform/terraform.tfvars`: User-specific config, DO NOT commit (use `example.terraform.tfvars` as template)
- Recommended: Configure remote backend (GCS) for team collaboration

### Hash Index for Duplicate Detection
- Photo Processor computes SHA256 of each image
- Creates zero-byte marker at `indexes/hash/<sha256>` in archive bucket
- Drive Worker can refresh index for recent objects (`INDEX_REFRESH_SINCE_DAYS`) to catch manual uploads
- O(1) duplicate check via `blob.exists()`

### HEIC/HEIF Conversion
- Uses `pillow-heif` to convert HEIC/HEIF to high-quality JPEG
- Preserves EXIF and ICC profile metadata where available
- Photo Processor handles conversion transparently in `main.py`

### File Organization
- Archive structure: `gs://<ARCHIVE_BUCKET>/<YYYY>/<MM>/<filename>`
- EXIF date extraction determines year/month; falls back to `unknown_date/` if unavailable
- Metadata set on archived objects: `upload_date`, `photo_date`, `file_hash`, `original_name`, `camera_model`

### Lifecycle & Cleanup
- Ingest bucket has lifecycle rule for `zip/` prefix: deletes after `ingest_zip_retention_days` (default: 30)
- Optional: Enable `DELETE_INGEST_SOURCE=true` to clean ingest bucket after archival
- Optional: Enable `DELETE_DRIVE_ZIPS=true` (requires service account Editor on Drive folder) to delete processed ZIPs

## Service Account Permissions
- Service account: `photo-sync-sa@<PROJECT_ID>.iam.gserviceaccount.com`
- Share Google Drive folder with this account (Viewer minimum, Editor if deleting ZIPs)
- IAM roles managed in `terraform/iam.tf` and `terraform/eventarc_iam.tf`

## Common Workflows

### Adding New Dependencies
```bash
cd functions
uv add <package-name>
# Rebuilds uv.lock and updates pyproject.toml
# Then rebuild functions: scripts/build.sh
```

### Changing Configuration
1. Edit `terraform/terraform.tfvars` for Terraform variables
2. Edit `terraform/functions.tf` for function environment variables
3. Run `terraform apply`

### Testing Changes Locally
1. Modify Python code in `functions/`
2. Use `functions-framework` to run locally with test events
3. Build and deploy: `scripts/build.sh && cd terraform && terraform apply`

### Debugging Failed Uploads
1. Check Photo Processor logs for errors
2. Verify EXIF metadata: `gcloud storage objects describe gs://<ARCHIVE_BUCKET>/<path>`
3. Check hash index: `gsutil ls gs://<ARCHIVE_BUCKET>/indexes/hash/<sha256>` (should exist for duplicates)
4. Increase `LOG_LEVEL=DEBUG` in Terraform config and redeploy
