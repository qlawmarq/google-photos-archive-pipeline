# Repository Guidelines

## Project Structure & Module Organization
`functions/` holds the Cloud Functions sources. `main.py` is the GCS finalize photo processor; `drive_worker_main.py` is the Drive worker HTTP entrypoint. Keep helpers near callers and rely on module-level constants for tunables. `scripts/` contains operational tooling—currently `build.sh` for packaging and uploads. Infrastructure definitions live under `terraform/`, with `.tf` modules split by concern (services, IAM, storage, scheduler). Generated artifacts (zip bundles, vendored deps, tfstate) are ignored; let the existing `.gitignore` rules stand.

## Build, Test, and Development Commands
- `uv sync` installs and vendors dependencies inside `functions/.venv`, mirroring the Cloud Functions environment.
- `uv run functions-framework --target drive_sync --signature-type=http --port=8080` runs the Drive worker locally for manual Drive-to-GCS testing.
- `uv run functions-framework --target process_photo --signature-type=cloudevent --port=8081` replays storage finalize events; post a CloudEvent JSON with `curl` to validate photo processing.
- `SOURCE_BUCKET_NAME=photo-sync-source-<project> scripts/build.sh` builds drive/processor zip bundles, uploads them to GCS, and writes `terraform/build.auto.tfvars`.
- `cd terraform && terraform apply` deploys or updates infrastructure once credentials and vars are set.

## Coding Style & Naming Conventions
Use Python 3.11 with four-space indentation and type hints for new helpers. Follow the existing lowercase_with_underscores function names and ALL_CAPS module constants for env-controlled flags. Prefer `logging` over prints and respect `LOG_LEVEL`. Keep imports lightweight at module top; defer heavy imports inside functions when they are optional in certain execution paths.

## Testing Guidelines
There is no automated suite yet. When adding tests, prefer `pytest` under `functions/tests/` with filenames `test_<module>.py` and target key behaviors such as duplicate detection and HEIC conversion. Until then, validate changes by exercising the local functions-framework servers, using saved CloudEvent fixtures that represent real ingest objects, and capturing relevant log excerpts. Document any manual verification steps in your PR descriptions.

## Commit & Pull Request Guidelines
Adopt Conventional Commit prefixes (`feat:`, `fix:`, `chore:`) as seen in history. Keep each commit focused and ensure it passes local validation. Pull requests should include a concise summary, deployment or runbook impacts, linked issues, and screenshots/log snippets when behavior changes. Call out any Terraform variable or IAM updates so reviewers can plan rollouts.

## Deployment & Configuration Notes
Do not commit `terraform/terraform.tfvars`, `terraform/build.auto.tfvars`, or generated zip bundles. Share the Google Drive folder with the function service account before running `drive_sync`. If you enable deletion toggles such as `DELETE_DRIVE_ZIPS` or `DELETE_INGEST_SOURCE`, note the required Drive permissions and bucket lifecycle expectations in your review.
