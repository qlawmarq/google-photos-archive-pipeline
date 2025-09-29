import os
import io
import logging
from datetime import datetime, timezone, timedelta

import functions_framework
import google.auth
from google.cloud import storage
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

INGEST_BUCKET_NAME = os.environ.get("INGEST_BUCKET_NAME")
DRIVE_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID")
STATE_OBJECT_NAME = os.environ.get("STATE_OBJECT_NAME", "state/drive_worker_last_run")
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()

logging.getLogger().setLevel(getattr(logging, LOG_LEVEL, logging.INFO))

 


def _get_drive_service():
    # Request Drive readonly scope
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/drive.readonly"])
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _load_last_run(storage_client: storage.Client, bucket_name: str, object_name: str) -> datetime:
    bucket = storage_client.bucket(bucket_name)
    blob = bucket.blob(object_name)
    if blob.exists():
        data = blob.download_as_text().strip()
        try:
            return datetime.fromisoformat(data)
        except Exception:
            pass
    # default: 24h ago to catch recent files on first run
    return datetime.now(timezone.utc) - timedelta(hours=24)


def _save_last_run(storage_client: storage.Client, bucket_name: str, object_name: str, ts: datetime) -> None:
    bucket = storage_client.bucket(bucket_name)
    blob = bucket.blob(object_name)
    blob.upload_from_string(ts.isoformat())


@functions_framework.http
def drive_sync(request):
    """
    Lists new/updated image files in a shared Drive folder and copies them to the ingest GCS bucket.
    Requires the Drive folder to be shared to the function's service account.
    """
    if not INGEST_BUCKET_NAME or not DRIVE_FOLDER_ID:
        logging.error("INGEST_BUCKET_NAME or DRIVE_FOLDER_ID is not set")
        return ("Missing configuration", 500)

    storage_client = storage.Client()
    ingest_bucket = storage_client.bucket(INGEST_BUCKET_NAME)

    drive = _get_drive_service()

    # Load last run timestamp
    last_run = _load_last_run(storage_client, INGEST_BUCKET_NAME, STATE_OBJECT_NAME)

    q = f"'{DRIVE_FOLDER_ID}' in parents and trashed = false and mimeType contains 'image/' and modifiedTime > '{last_run.strftime('%Y-%m-%dT%H:%M:%SZ')}'"
    page_token = None
    copied = 0
    while True:
        resp = drive.files().list(
            q=q,
            spaces="drive",
            fields="nextPageToken, files(id, name, mimeType, modifiedTime)",
            pageToken=page_token,
            pageSize=100
        ).execute()

        for f in resp.get("files", []):
            file_id = f["id"]
            name = f["name"]
            mime = f.get("mimeType", "application/octet-stream")

            # Download file content
            request = drive.files().get_media(fileId=file_id)
            buf = io.BytesIO()
            downloader = MediaIoBaseDownload(buf, request)
            done = False
            while not done:
                status, done = downloader.next_chunk()
                if status:
                    logging.debug(f"Downloading {name}: {int(status.progress()*100)}%")
            buf.seek(0)

            # Upload to ingest bucket, preserving the original name
            dest_blob = ingest_bucket.blob(name)
            dest_blob.upload_from_file(buf, content_type=mime)
            copied += 1
            logging.info(f"Copied Drive:{name} -> gs://{INGEST_BUCKET_NAME}/{name}")

        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    # Save last run timestamp
    _save_last_run(storage_client, INGEST_BUCKET_NAME, STATE_OBJECT_NAME, datetime.now(timezone.utc))

    return {"copied": copied}
