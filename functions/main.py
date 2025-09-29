import os
import io
import hashlib
import logging
import tempfile
from datetime import datetime, timezone, timedelta

from typing import Optional

import functions_framework
from google.cloud import storage
import google.auth
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

"""Cloud Functions: GCS event processor + Drive worker.
Avoid heavy imports at module load to keep startup safe.
"""

ARCHIVE_BUCKET = os.environ.get("ARCHIVE_BUCKET")
ENABLE_RENAME = os.environ.get("ENABLE_RENAME", "false").lower() == "true"
ENABLE_HASH_INDEX = os.environ.get("ENABLE_HASH_INDEX", "true").lower() == "true"
DELETE_INGEST_SOURCE = os.environ.get("DELETE_INGEST_SOURCE", "false").lower() == "true"
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()
SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif"}

logging.getLogger().setLevel(getattr(logging, LOG_LEVEL, logging.INFO))


def _compute_sha256(data: bytes) -> str:
    h = hashlib.sha256()
    h.update(data)
    return h.hexdigest()


def _extract_basic_metadata(img) -> dict:
    meta = {}
    try:
        meta["width"], meta["height"] = img.size
    except Exception:
        pass
    try:
        exif = img.info.get("exif")
        if exif:
            meta["exif"] = exif
    except Exception:
        pass
    try:
        icc = img.info.get("icc_profile")
        if icc:
            meta["icc_profile"] = icc
    except Exception:
        pass
    # Camera model (EXIF tag 272) if available
    try:
        exif_dict = img.getexif()
        model = exif_dict.get(272)
        if isinstance(model, bytes):
            model = model.decode("utf-8", errors="ignore")
        if model:
            meta["camera_model"] = str(model).strip()
    except Exception:
        pass
    return meta


def _rename_filename(photo_date: Optional[datetime], base_name: str, override_ext: Optional[str] = None) -> str:
    base, ext = os.path.splitext(base_name)
    ext = (override_ext or ext or ".jpg").lower()
    if not ENABLE_RENAME or not photo_date:
        return f"{base}{ext}"
    ts = photo_date.strftime("%Y%m%d_%H%M%S")
    # Match existing script: 4-char uppercase alnum
    import string, random
    random_suffix = ''.join(random.choice(string.ascii_uppercase + string.digits) for _ in range(4))
    return f"{ts}_{random_suffix}{ext}"


def _archive_path(photo_date: Optional[datetime], filename: str) -> str:
    if photo_date:
        y = photo_date.strftime("%Y")
        m = photo_date.strftime("%m")
        return f"{y}/{m}/{filename}"
    return f"unknown_date/{filename}"


@functions_framework.cloud_event
def process_photo(cloud_event):
    # CloudEvent from GCS finalize
    data = cloud_event.data
    src_bucket = data.get("bucket")
    src_name = data.get("name")

    if not ARCHIVE_BUCKET:
        logging.error("ARCHIVE_BUCKET is not set")
        return

    storage_client = storage.Client()
    ingest_bucket = storage_client.bucket(src_bucket)
    archive_bucket = storage_client.bucket(ARCHIVE_BUCKET)

    src_blob = ingest_bucket.blob(src_name)
    if not src_blob.exists():
        logging.warning(f"Blob not found: {src_bucket}/{src_name}")
        return

    # Download into memory (small/medium images); switch to temp file if needed
    buf = io.BytesIO()
    src_blob.download_to_file(buf)
    buf.seek(0)
    content = buf.read()

    # Skip non-image objects early
    original_ext = os.path.splitext(src_name)[1].lower()
    content_type = src_blob.content_type or "application/octet-stream"
    if not (content_type.startswith("image/") or original_ext in SUPPORTED_EXTS):
        logging.info(f"Skipping non-image object: {src_name} (content_type={content_type})")
        return

    # Duplicate index check (optional)
    file_hash = _compute_sha256(content)
    if ENABLE_HASH_INDEX:
        index_blob = archive_bucket.blob(f"indexes/hash/{file_hash}")
        if index_blob.exists():
            logging.info(f"Duplicate detected; skipping {src_name}")
            return

    # Lazy import imaging deps to avoid failing the Drive worker on startup
    from PIL import Image
    from pillow_heif import register_heif_opener
    register_heif_opener()

    # Open image; HEIC supported via pillow-heif
    img = Image.open(io.BytesIO(content))
    metadata = _extract_basic_metadata(img)

    # Photo date from EXIF if available
    photo_date: Optional[datetime] = None
    try:
        exif = img.getexif()
        dt = exif.get(36867) or exif.get(306)  # DateTimeOriginal or DateTime
        if isinstance(dt, bytes):
            dt = dt.decode("utf-8", errors="ignore")
        if dt:
            photo_date = datetime.strptime(str(dt), "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass

    # Convert to JPEG only for HEIC/HEIF
    out_buf = io.BytesIO()
    dest_content_type = src_blob.content_type or "application/octet-stream"
    converted_to_jpeg = False
    if original_ext in {".heic", ".heif"}:
        try:
            save_kwargs = {"format": "JPEG", "quality": 95, "optimize": True}
            if metadata.get("icc_profile"):
                save_kwargs["icc_profile"] = metadata["icc_profile"]
            if metadata.get("exif"):
                save_kwargs["exif"] = metadata["exif"]
            rgb = img.convert("RGB")
            rgb.save(out_buf, **save_kwargs)
            converted_to_jpeg = True
            dest_content_type = "image/jpeg"
        except Exception:
            out_buf = io.BytesIO(content)
    else:
        out_buf = io.BytesIO(content)
    out_buf.seek(0)

    # Destination path and upload
    # Decide extension based on conversion result
    dest_ext = ".jpg" if converted_to_jpeg else (original_ext or ".jpg")
    dest_name = _rename_filename(photo_date, os.path.basename(src_name), dest_ext)
    dest_path = _archive_path(photo_date, dest_name)
    dest_blob = archive_bucket.blob(dest_path)

    dest_blob.metadata = {
        "upload_date": datetime.utcnow().isoformat(),
        "photo_date": photo_date.isoformat() if photo_date else "",
        "file_hash": file_hash,
        "original_name": os.path.basename(src_name),
        "camera_model": metadata.get("camera_model", "unknown"),
    }
    dest_blob.upload_from_file(out_buf, content_type=dest_content_type)
    dest_blob.patch()

    # Create index marker (optional)
    if ENABLE_HASH_INDEX:
        index_blob.upload_from_string("")

    # Optionally delete source object from ingest bucket after successful archival
    if DELETE_INGEST_SOURCE:
        try:
            src_blob.delete()
            logging.info(f"Deleted ingest source: {src_bucket}/{src_name}")
        except Exception as e:
            logging.warning(f"Failed to delete ingest source {src_bucket}/{src_name}: {e}")

    logging.info(f"Archived {src_bucket}/{src_name} -> {ARCHIVE_BUCKET}/{dest_path}")


# ---- Drive worker (HTTP) ----
INGEST_BUCKET_NAME = os.environ.get("INGEST_BUCKET_NAME")
DRIVE_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID")
STATE_OBJECT_NAME = os.environ.get("STATE_OBJECT_NAME", "state/drive_worker_last_run")
DELETE_DRIVE_ZIPS = os.environ.get("DELETE_DRIVE_ZIPS", "false").lower() == "true"

# Archive index refresh configuration
REFRESH_INDEX_BEFORE_SYNC = os.environ.get("REFRESH_INDEX_BEFORE_SYNC", "true").lower() == "true"
ARCHIVE_BUCKET_NAME = os.environ.get("ARCHIVE_BUCKET")
STATE_ARCHIVE_INDEX_OBJECT_NAME = os.environ.get(
    "STATE_ARCHIVE_INDEX_OBJECT_NAME",
    "state/archive_index_refresh_last_run"
)
INDEX_REFRESH_SINCE_DAYS = int(os.environ.get("INDEX_REFRESH_SINCE_DAYS", "30"))
INDEX_REFRESH_MAX_OBJECTS = int(os.environ.get("INDEX_REFRESH_MAX_OBJECTS", "500"))
MAX_ZIP_FILES = int(os.environ.get("MAX_ZIP_FILES", "0"))  # 0 = no limit
SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif"}


def _get_drive_service():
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
    # First run: process all files since epoch
    return datetime(1970, 1, 1, tzinfo=timezone.utc)


def _save_last_run(storage_client: storage.Client, bucket_name: str, object_name: str, ts: datetime) -> None:
    bucket = storage_client.bucket(bucket_name)
    blob = bucket.blob(object_name)
    blob.upload_from_string(ts.isoformat())


@functions_framework.http
def drive_sync(request):
    if not INGEST_BUCKET_NAME or not DRIVE_FOLDER_ID:
        logging.error("INGEST_BUCKET_NAME or DRIVE_FOLDER_ID is not set")
        return ("Missing configuration", 500)

    storage_client = storage.Client()
    ingest_bucket = storage_client.bucket(INGEST_BUCKET_NAME)
    # Optional pre-sync archive index refresh
    if REFRESH_INDEX_BEFORE_SYNC and ARCHIVE_BUCKET_NAME:
        try:
            _refresh_archive_index(storage_client)
        except Exception as e:
            logging.warning(f"Archive index refresh skipped due to error: {e}")
    drive = _get_drive_service()

    last_run = _load_last_run(storage_client, INGEST_BUCKET_NAME, STATE_OBJECT_NAME)
    q = (
        f"'{DRIVE_FOLDER_ID}' in parents and trashed = false "
        f"and (mimeType contains 'image/' "
        f"     or mimeType = 'application/zip' "
        f"     or mimeType = 'application/x-zip' "
        f"     or mimeType = 'application/x-zip-compressed') "
        f"and modifiedTime > '{last_run.strftime('%Y-%m-%dT%H:%M:%SZ')}'"
    )
    logging.info(f"Drive sync starting for folder {DRIVE_FOLDER_ID}")
    logging.debug(f"Query: {q}")
    page_token = None
    copied = 0
    while True:
        resp = drive.files().list(
            q=q,
            spaces="drive",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
            fields="nextPageToken, files(id, name, mimeType, modifiedTime, parents)",
            pageToken=page_token,
            pageSize=100
        ).execute()
        files = resp.get("files", [])
        logging.info(f"Found {len(files)} new/updated items in Drive folder")
        for f in files:
            file_id = f["id"]
            name = f["name"]
            mime = f.get("mimeType", "application/octet-stream")
            logging.debug(f"Item: id={file_id} name={name} mime={mime} parents={f.get('parents')}")

            if mime in ("application/zip", "application/x-zip-compressed") or name.lower().endswith(".zip"):
                copied += _process_drive_zip(drive, ingest_bucket, file_id, name)
            else:
                # Direct image copy
                request_media = drive.files().get_media(fileId=file_id)
                buf = io.BytesIO()
                downloader = MediaIoBaseDownload(buf, request_media)
                done = False
                while not done:
                    status, done = downloader.next_chunk()
                    if status:
                        logging.debug(f"Downloading {name}: {int(status.progress()*100)}%")
                buf.seek(0)
                dest_blob = ingest_bucket.blob(name)
                dest_blob.upload_from_file(buf, content_type=mime)
                copied += 1
                logging.info(f"Copied Drive:{name} -> gs://{INGEST_BUCKET_NAME}/{name}")

        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    # No additional fallback listing to keep logs concise

    _save_last_run(storage_client, INGEST_BUCKET_NAME, STATE_OBJECT_NAME, datetime.now(timezone.utc))
    logging.info(f"Drive sync completed. Copied: {copied}")
    return {"copied": copied}


def _process_drive_zip(drive, ingest_bucket, file_id: str, zip_name: str) -> int:
    """Download a ZIP from Drive and upload contained images to ingest bucket.
    Returns number of files copied.
    """
    import zipfile
    import tempfile as _tmp
    copied = 0
    base = os.path.splitext(os.path.basename(zip_name))[0]

    # Download ZIP to temp file
    tmp_fd, tmp_path = _tmp.mkstemp(suffix=".zip")
    os.close(tmp_fd)
    try:
        request_media = drive.files().get_media(fileId=file_id)
        with open(tmp_path, "wb") as f:
            downloader = MediaIoBaseDownload(f, request_media)
            done = False
            while not done:
                status, done = downloader.next_chunk()
                if status:
                    logging.debug(f"Downloading ZIP {zip_name}: {int(status.progress()*100)}%")

        # Extract entries and upload
        with zipfile.ZipFile(tmp_path, "r") as z:
            count = 0
            for info in z.infolist():
                if info.is_dir():
                    continue
                entry_name = info.filename
                ext = os.path.splitext(entry_name)[1].lower()
                if ext not in SUPPORTED_EXTS:
                    continue
                # Limit extraction per run if configured
                if MAX_ZIP_FILES and count >= MAX_ZIP_FILES:
                    break
                with z.open(info, "r") as entry_file:
                    # Preserve relative path under zip prefix to avoid collisions
                    dest_name = f"zip/{base}/{entry_name}"
                    dest_blob = ingest_bucket.blob(dest_name)
                    # Guess content type by extension
                    content_type = (
                        "image/jpeg" if ext in {".jpg", ".jpeg"}
                        else "image/png" if ext == ".png"
                        else "image/heic" if ext in {".heic", ".heif"}
                        else "application/octet-stream"
                    )
                    dest_blob.upload_from_file(entry_file, content_type=content_type)
                    copied += 1
                    count += 1
                    logging.info(f"Extracted {entry_name} from {zip_name} -> gs://{ingest_bucket.name}/{dest_name}")
    finally:
        try:
            os.remove(tmp_path)
        except Exception:
            pass
        # Optionally delete ZIP from Drive (requires Editor permission)
        if DELETE_DRIVE_ZIPS:
            try:
                drive.files().delete(fileId=file_id).execute()
                logging.info(f"Deleted Drive ZIP: {zip_name} ({file_id})")
            except Exception as e:
                logging.warning(f"Failed to delete Drive ZIP {zip_name} ({file_id}): {e}")
    return copied


def _refresh_archive_index(storage_client: storage.Client) -> None:
    """Create hash index markers for archive objects updated since last run.
    Bounded by INDEX_REFRESH_MAX_OBJECTS to avoid long runs.
    """
    if not ARCHIVE_BUCKET_NAME:
        return
    archive_bucket = storage_client.bucket(ARCHIVE_BUCKET_NAME)

    # Load last run timestamp (stored in archive bucket)
    since_ts = datetime.now(timezone.utc) - timedelta(days=INDEX_REFRESH_SINCE_DAYS)
    try:
        state_blob = archive_bucket.blob(STATE_ARCHIVE_INDEX_OBJECT_NAME)
        if state_blob.exists():
            data = state_blob.download_as_text().strip()
            since_ts = datetime.fromisoformat(data)
    except Exception:
        pass

    processed = 0
    for blob in archive_bucket.list_blobs():
        # Skip index and state paths
        if blob.name.startswith("indexes/") or blob.name.startswith("state/"):
            continue
        # Only consider recently updated
        try:
            if blob.updated and blob.updated.replace(tzinfo=timezone.utc) <= since_ts:
                continue
        except Exception:
            pass

        # Ensure file_hash metadata and index marker
        try:
            meta = blob.metadata or {}
            file_hash = meta.get("file_hash")
            if not file_hash:
                # Compute SHA256 by streaming
                buf = io.BytesIO()
                blob.download_to_file(buf)
                buf.seek(0)
                content = buf.read()
                file_hash = _compute_sha256(content)
                blob.metadata = {**meta, "file_hash": file_hash}
                blob.patch()

            index_blob = archive_bucket.blob(f"indexes/hash/{file_hash}")
            if not index_blob.exists():
                index_blob.upload_from_string("")
        except Exception as e:
            logging.warning(f"Indexing failed for {blob.name}: {e}")
            continue

        processed += 1
        if processed >= INDEX_REFRESH_MAX_OBJECTS:
            break

    # Save last run timestamp
    try:
        archive_bucket.blob(STATE_ARCHIVE_INDEX_OBJECT_NAME).upload_from_string(
            datetime.now(timezone.utc).isoformat()
        )
    except Exception as e:
        logging.warning(f"Failed to save archive index state: {e}")
