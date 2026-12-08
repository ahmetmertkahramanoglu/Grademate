"""Google Drive gateway for downloading submission files."""

from io import BytesIO

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload


def create_drive_client(credentials: Credentials):
    """Create an authenticated Google Drive API client."""
    return build(
        "drive",
        "v3",
        credentials=credentials,
        cache_discovery=False,
    )


def download_file(
    credentials: Credentials,
    file_id: str,
) -> bytes:
    """Download a file from Google Drive."""
    drive = create_drive_client(credentials)

    request = drive.files().get_media(fileId=file_id)

    buffer = BytesIO()

    downloader = MediaIoBaseDownload(buffer, request)

    done = False

    while not done:
        _, done = downloader.next_chunk()

    return buffer.getvalue()
