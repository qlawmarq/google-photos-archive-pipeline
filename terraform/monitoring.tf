# Cloud Monitoring notification channels and alert policies
# This file configures email notifications for Drive Worker and Photo Processor

# Email notification channel
resource "google_monitoring_notification_channel" "email" {
  display_name = "Photo Sync Email Notifications"
  type         = "email"

  labels = {
    email_address = var.notification_email
  }

  enabled = true
}

# Drive Worker - Success notification
resource "google_monitoring_alert_policy" "drive_worker_success" {
  display_name = "Drive Worker - Sync Completed"
  combiner     = "OR"
  enabled      = true

  conditions {
    display_name = "Drive sync completed successfully"

    condition_matched_log {
      filter = <<-EOT
        resource.type="cloud_run_revision"
        resource.labels.service_name="drive-worker"
        textPayload=~"Drive sync completed"
      EOT
    }
  }

  notification_channels = [
    google_monitoring_notification_channel.email.name
  ]

  alert_strategy {
    notification_rate_limit {
      period = "300s"  # 5 minutes - prevents duplicate notifications for the same execution
    }
  }

  documentation {
    content = <<-EOT
# Drive Worker Sync Completed

The Drive Worker has successfully completed a sync operation.

## Details
This notification is sent once per scheduled execution.

## Next Steps
- Check Cloud Logging for detailed sync information
- Verify files in the ingest bucket: gs://${var.ingest_bucket_name}

## View Logs
\`\`\`bash
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="drive-worker" AND textPayload=~"Drive sync completed"' --limit=10
\`\`\`
    EOT
    mime_type = "text/markdown"
  }
}

# Drive Worker - Error notification
resource "google_monitoring_alert_policy" "drive_worker_error" {
  display_name = "Drive Worker - Error Alert"
  combiner     = "OR"
  enabled      = true

  conditions {
    display_name = "Drive Worker encountered an error"

    condition_matched_log {
      filter = <<-EOT
        resource.type="cloud_run_revision"
        resource.labels.service_name="drive-worker"
        severity>=ERROR
      EOT
    }
  }

  notification_channels = [
    google_monitoring_notification_channel.email.name
  ]

  alert_strategy {
    notification_rate_limit {
      period = "300s"  # 5 minutes
    }
  }

  documentation {
    content = <<-EOT
# Drive Worker Error Alert

The Drive Worker encountered an error during execution.

## Troubleshooting Steps
1. Check Cloud Logging for detailed error messages
2. Verify Drive folder permissions
3. Check service account permissions
4. Verify DRIVE_FOLDER_ID environment variable

## View Error Logs
\`\`\`bash
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="drive-worker" AND severity>=ERROR' --limit=20
\`\`\`

## Common Issues
- Drive folder not shared with service account: photo-sync-sa@PROJECT_ID.iam.gserviceaccount.com
- Network timeout during large file downloads
- Insufficient GCS bucket permissions
    EOT
    mime_type = "text/markdown"
  }
}

# Photo Processor - Error notification
resource "google_monitoring_alert_policy" "photo_processor_error" {
  display_name = "Photo Processor - Error Alert"
  combiner     = "OR"
  enabled      = true

  conditions {
    display_name = "Photo Processor encountered an error"

    condition_matched_log {
      filter = <<-EOT
        resource.type="cloud_run_revision"
        resource.labels.service_name="photo-processor"
        severity>=ERROR
      EOT
    }
  }

  notification_channels = [
    google_monitoring_notification_channel.email.name
  ]

  alert_strategy {
    notification_rate_limit {
      period = "300s"  # 5 minutes
    }
  }

  documentation {
    content = <<-EOT
# Photo Processor Error Alert

The Photo Processor encountered an error while processing an image.

## Troubleshooting Steps
1. Check Cloud Logging for the specific file that failed
2. Verify archive bucket permissions
3. Check image file format compatibility
4. Verify ARCHIVE_BUCKET environment variable

## View Error Logs
\`\`\`bash
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="photo-processor" AND severity>=ERROR' --limit=20
\`\`\`

## Common Issues
- Unsupported image format
- Corrupted image file
- HEIC conversion failure
- Insufficient memory for large images
- Archive bucket permission denied
    EOT
    mime_type = "text/markdown"
  }
}
