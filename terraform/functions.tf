locals {
  source_bucket_name  = var.create_source_bucket ? google_storage_bucket.source[0].name : var.source_bucket_name
}

resource "google_cloudfunctions2_function" "drive_worker" {
  name        = "drive-worker"
  location    = var.region
  description = "Drive API worker to copy images to ingest bucket"

  build_config {
    runtime     = "python311"
    entry_point = "drive_sync"
    source {
      storage_source {
        bucket = local.source_bucket_name
        object = var.drive_worker_zip_object
      }
    }
  }

  service_config {
    available_memory        = "512M"
    timeout_seconds         = 540
    service_account_email   = google_service_account.photo_sync_sa.email
    environment_variables = {
      INGEST_BUCKET_NAME = google_storage_bucket.ingest.name
      DRIVE_FOLDER_ID    = var.drive_folder_id
      STATE_OBJECT_NAME  = "state/drive_worker_last_run"
      LOG_LEVEL          = "INFO"
      MAX_ZIP_FILES      = "0"
      DELETE_DRIVE_ZIPS  = "false"
      REFRESH_INDEX_BEFORE_SYNC = "true"
      ARCHIVE_BUCKET            = google_storage_bucket.archive.name
      STATE_ARCHIVE_INDEX_OBJECT_NAME = "state/archive_index_refresh_last_run"
      INDEX_REFRESH_SINCE_DAYS  = tostring(var.ingest_zip_retention_days)
      INDEX_REFRESH_MAX_OBJECTS = "500"
      RELEASE_VERSION    = var.release_version
    }
  }

  # HTTP trigger (2nd gen Functions are always HTTP)
  labels = {
    component = "drive-worker"
  }

  depends_on = [
    google_project_service.run,
    google_project_service.cloudbuild,
    google_project_service.artifactregistry,
    google_project_service.drive,
  ]
}

# GCS finalize event-driven function
resource "google_cloudfunctions2_function" "photo_processor" {
  name        = "photo-processor"
  location    = var.region
  description = "Processes ingested images and archives to target bucket"

  build_config {
    runtime     = "python311"
    entry_point = "process_photo"
    source {
      storage_source {
        bucket = local.source_bucket_name
        object = var.photo_processor_zip_object
      }
    }
  }

  service_config {
    available_memory        = "1024M"
    timeout_seconds         = 540
    service_account_email   = google_service_account.photo_sync_sa.email
    environment_variables = {
      ARCHIVE_BUCKET = google_storage_bucket.archive.name
      ENABLE_RENAME  = "true"
      LOG_LEVEL      = "INFO"
      ENABLE_HASH_INDEX = "true"
      DELETE_INGEST_SOURCE = "false"
      RELEASE_VERSION = var.release_version
    }
  }

  event_trigger {
    trigger_region = var.region
    event_type     = "google.cloud.storage.object.v1.finalized"
    retry_policy   = "RETRY_POLICY_DO_NOT_RETRY"
    event_filters {
      attribute = "bucket"
      value     = google_storage_bucket.ingest.name
    }
  }

  labels = {
    component = "photo-processor"
  }

  depends_on = [
    google_project_service.run,
    google_project_service.eventarc,
    google_project_service.cloudbuild,
    google_project_service.artifactregistry,
    google_project_service.pubsub,
    google_storage_bucket_iam_member.ingest_eventarc_admin,
    google_project_iam_member.gcs_pubsub_publisher,
  ]
}
