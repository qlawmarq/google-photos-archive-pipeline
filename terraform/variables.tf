variable "project_id" {
  description = "GCP Project ID"
  type        = string
}

variable "region" {
  description = "Deployment region (e.g., asia-northeast1)"
  type        = string
  default     = "asia-northeast1"
}

variable "ingest_bucket_name" {
  description = "Name for the ingest GCS bucket"
  type        = string
}

variable "archive_bucket_name" {
  description = "Name for the archive GCS bucket"
  type        = string
}

variable "source_bucket_name" {
  description = "Bucket to store function source zips"
  type        = string
}

variable "create_source_bucket" {
  description = "Whether to create the source bucket (true) or reuse existing (false)"
  type        = bool
  default     = true
}

variable "drive_folder_id" {
  description = "Google Drive folder ID shared with the service account"
  type        = string
}

variable "schedule_cron" {
  description = "Cron schedule for Drive worker (Cloud Scheduler)"
  type        = string
  default     = "0 * * * *" # hourly
}

variable "drive_worker_zip_object" {
  description = "GCS object name of the drive worker source zip"
  type        = string
  default     = "drive-worker.zip"
}

variable "photo_processor_zip_object" {
  description = "GCS object name of the photo processor source zip"
  type        = string
  default     = "photo-processor.zip"
}

variable "release_version" {
  description = "Release version string to force a new revision deploy"
  type        = string
  default     = "dev"
}

variable "ingest_zip_retention_days" {
  description = "Lifecycle retention in days for zip/ prefix objects in ingest bucket"
  type        = number
  default     = 30
}

variable "notification_email" {
  description = "Email address for Cloud Monitoring notifications"
  type        = string
}
