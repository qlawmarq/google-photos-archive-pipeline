data "google_project" "current" {
  project_id = var.project_id
}

# Grant Eventarc service account access to validate and manage bucket triggers
resource "google_storage_bucket_iam_member" "ingest_eventarc_admin" {
  bucket = var.ingest_bucket_name
  role   = "roles/storage.admin"
  member = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-eventarc.iam.gserviceaccount.com"
}

# Grant Pub/Sub Publisher to Cloud Storage service account so it can publish events
resource "google_project_iam_member" "gcs_pubsub_publisher" {
  project = var.project_id
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:service-${data.google_project.current.number}@gs-project-accounts.iam.gserviceaccount.com"
}
