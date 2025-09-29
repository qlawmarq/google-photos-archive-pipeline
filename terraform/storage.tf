resource "google_storage_bucket" "ingest" {
  name                        = var.ingest_bucket_name
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = false

  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      age            = var.ingest_zip_retention_days
      matches_prefix = ["zip/"]
    }
  }
}

resource "google_storage_bucket" "archive" {
  name                        = var.archive_bucket_name
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = false
}

resource "google_storage_bucket" "source" {
  count                       = var.create_source_bucket ? 1 : 0
  name                        = var.source_bucket_name
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = true
}
