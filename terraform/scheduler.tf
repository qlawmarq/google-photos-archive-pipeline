resource "google_cloud_scheduler_job" "drive_worker_schedule" {
  name        = "drive-worker-schedule"
  description = "Invoke drive worker HTTP function on a schedule"
  schedule    = var.schedule_cron
  time_zone   = "Asia/Tokyo"
  region      = var.region

  http_target {
    http_method = "POST"
    uri         = google_cloudfunctions2_function.drive_worker.service_config[0].uri

    oidc_token {
      service_account_email = google_service_account.photo_sync_sa.email
      audience              = google_cloudfunctions2_function.drive_worker.service_config[0].uri
    }
  }

  depends_on = [
    google_cloudfunctions2_function.drive_worker,
  ]
}
