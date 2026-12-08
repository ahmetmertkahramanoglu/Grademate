"""Tests for the Google Drive gateway."""

from unittest.mock import Mock, patch

import pytest

from grademate.gateways.drive import create_drive_client, download_file


def test_create_drive_client():
    credentials = Mock()

    with patch("grademate.gateways.drive.build") as mock_build:
        client = create_drive_client(credentials)

    mock_build.assert_called_once_with(
        "drive",
        "v3",
        credentials=credentials,
        cache_discovery=False,
    )

    assert client is mock_build.return_value


def test_download_file():
    credentials = Mock()
    expected_content = b"print('Hello, GradeMate!')"

    with (
        patch("grademate.gateways.drive.create_drive_client") as mock_client,
        patch("grademate.gateways.drive.MediaIoBaseDownload") as mock_download,
    ):
        drive = mock_client.return_value
        get_media = drive.files.return_value.get_media

        def fake_download(buffer, request):
            downloader = Mock()

            def next_chunk():
                buffer.write(expected_content)
                return None, True

            downloader.next_chunk.side_effect = next_chunk
            return downloader

        mock_download.side_effect = fake_download

        result = download_file(credentials, "file-123")

        assert result == expected_content

        mock_client.assert_called_once_with(credentials)
        get_media.assert_called_once_with(fileId="file-123")
        mock_download.assert_called_once()


def test_download_file_multiple_chunks():
    credentials = Mock()
    chunks = [b"print(", b"'Hello'", b")"]

    with (
        patch("grademate.gateways.drive.create_drive_client"),
        patch("grademate.gateways.drive.MediaIoBaseDownload") as mock_download,
    ):

        def fake_download(buffer, request):
            downloader = Mock()
            remaining = iter(chunks)

            def next_chunk():
                chunk = next(remaining)
                buffer.write(chunk)
                return None, buffer.getvalue() == b"".join(chunks)

            downloader.next_chunk.side_effect = next_chunk
            return downloader

        mock_download.side_effect = fake_download

        result = download_file(credentials, "file-456")

        assert result == b"print('Hello')"


def test_download_file_api_error():
    credentials = Mock()

    with (
        patch("grademate.gateways.drive.create_drive_client"),
        patch("grademate.gateways.drive.MediaIoBaseDownload") as mock_download,
    ):
        downloader = mock_download.return_value

        downloader.next_chunk.side_effect = RuntimeError("Drive API unavailable")

        with pytest.raises(RuntimeError, match="Drive API unavailable"):
            download_file(credentials, "file-789")
