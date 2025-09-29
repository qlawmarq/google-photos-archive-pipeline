resource "google_service_account" "photo_sync_sa" {
  account_id   = "photo-sync-sa"
  display_name = "Photo Sync Service Account"
}

# Storage permissions for processing and writing
resource "google_project_iam_member" "sa_storage_admin" {
  project = var.project_id
  role    = "roles/storage.objectAdmin"
  member  = "serviceAccount:${google_service_account.photo_sync_sa.email}"
}

# Invoke permission for 2nd gen Functions (Cloud Run under the hood)
resource "google_project_iam_member" "sa_run_invoker" {
  project = var.project_id
  role    = "roles/run.invoker"
  member  = "serviceAccount:${google_service_account.photo_sync_sa.email}"
}

# Optional: Cloud Functions invoker (compat)
resource "google_project_iam_member" "sa_cf_invoker" {
  project = var.project_id
  role    = "roles/cloudfunctions.invoker"
  member  = "serviceAccount:${google_service_account.photo_sync_sa.email}"
}

