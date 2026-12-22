import sys
from types import SimpleNamespace

from backend import gcs_storage
from backend.gcs_storage import GCSStorageService


def test_hls_upload_uses_extended_resumable_upload_retry(monkeypatch):
    class FakeYoutubeDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def download(self, _urls):
            with open(self.options["outtmpl"], "wb") as output:
                output.write(b"muxed video")

    class FakeRetry:
        deadline = None

        def with_deadline(self, deadline):
            self.deadline = deadline
            return self

    class FakeBlob:
        chunk_size = None
        upload_options = None

        def upload_from_filename(self, _filename, **options):
            self.upload_options = options

    blob = FakeBlob()
    retry = FakeRetry()
    client = SimpleNamespace(
        bucket=lambda _bucket_name: SimpleNamespace(blob=lambda _blob_name: blob)
    )
    service = GCSStorageService("test-bucket")
    monkeypatch.setitem(sys.modules, "yt_dlp", SimpleNamespace(YoutubeDL=FakeYoutubeDL))
    monkeypatch.setattr(service, "_get_client", lambda: client)
    monkeypatch.setattr(service, "generate_download_signed_url", lambda _blob_name: "signed-url")
    monkeypatch.setattr(gcs_storage, "GCS_DEFAULT_RETRY", retry)

    result = service.download_and_upload_hls_to_gcs(
        hls_url="https://example.test/stream.m3u8",
        blob_name="lectures/video.mp4",
        video_id="video",
    )

    assert result["status"] == "success"
    assert retry.deadline == gcs_storage.GCS_VIDEO_UPLOAD_RETRY_DEADLINE_SECONDS
    assert blob.chunk_size == 4 * 1024 * 1024
    assert blob.upload_options["timeout"] == gcs_storage.GCS_VIDEO_UPLOAD_TIMEOUT
    assert blob.upload_options["retry"] is retry


def test_bundle_reports_video_failure_as_partial_success(monkeypatch, capsys):
    service = GCSStorageService("test-bucket")
    monkeypatch.setattr(service, "upload_blob_text", lambda *_args, **_kwargs: "gs://test-bucket/doc")
    monkeypatch.setattr(service, "generate_download_signed_url", lambda _blob_name: "signed-url")
    monkeypatch.setattr(
        service,
        "download_and_upload_hls_to_gcs",
        lambda **_kwargs: {
            "status": "error",
            "blob_name": "lectures/video.mp4",
            "error": "upload timed out",
        },
    )

    result = service.upload_lecture_bundle(
        video_id="video",
        title="Test lecture",
        cues=[],
        streams_info={"hls": {"master_url": "https://example.test/stream.m3u8"}},
    )

    output = capsys.readouterr().out
    assert result["status"] == "partial_success"
    assert result["video_uploaded"] is False
    assert result["video_details"]["error"] == "upload timed out"
    assert "[GCS Bundle Upload Partial]" in output
    assert "Video Upload:     error" in output
    assert "[GCS Bundle Upload Complete]" not in output


def test_hls_download_retries_tls_error_and_falls_back_to_alternate_cdn(monkeypatch):
    attempted_urls = []

    class FakeYoutubeDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def download(self, urls):
            url = urls[0]
            attempted_urls.append(url)
            if "vod-adaptive-ak.vimeocdn.com" in url:
                raise RuntimeError(
                    "ERROR: [generic] playlist: Failed to download m3u8 information: "
                    "[SSL: TLSV1_ALERT_INTERNAL_ERROR] tlsv1 alert internal error (_ssl.c:1081)"
                )
            with open(self.options["outtmpl"], "wb") as output:
                output.write(b"muxed fallback video")

    class FakeBlob:
        chunk_size = None

        def upload_from_filename(self, _filename, **_options):
            return None

    client = SimpleNamespace(
        bucket=lambda _bucket_name: SimpleNamespace(blob=lambda _blob_name: FakeBlob())
    )
    service = GCSStorageService("test-bucket")
    monkeypatch.setitem(sys.modules, "yt_dlp", SimpleNamespace(YoutubeDL=FakeYoutubeDL))
    monkeypatch.setattr(service, "_get_client", lambda: client)
    monkeypatch.setattr(service, "generate_download_signed_url", lambda _blob_name: "signed-url")
    monkeypatch.setattr(gcs_storage, "HLS_RETRY_BACKOFF_SECONDS", 0.0)

    primary = "https://vod-adaptive-ak.vimeocdn.com/playlist.m3u8"
    fallback = "https://skyfire.vimeocdn.com/playlist.m3u8"

    result = service.download_and_upload_hls_to_gcs(
        hls_url=primary,
        fallback_urls=[fallback],
        blob_name="courses/ml/lectures/1234666330/video.mp4",
        video_id="1234666330",
    )

    assert result["status"] == "success"
    assert attempted_urls == [primary, primary, fallback]


def test_get_video_download_streams_preserves_hls_fallback_urls():
    from backend.video_client import get_video_download_streams

    config = {
        "video": {"title": "ML Paradigms Live Session -5", "duration": 3600, "owner": {"name": "IIITDWD"}},
        "request": {
            "files": {
                "progressive": [],
                "hls": {
                    "default_cdn": "akfire_interconnect_quic",
                    "cdns": {
                        "akfire_interconnect_quic": {"url": "https://vod-adaptive-ak.vimeocdn.com/master.m3u8"},
                        "fastly_skyfire": {"url": "https://skyfire.vimeocdn.com/master.m3u8"},
                    },
                },
            }
        },
    }

    streams = get_video_download_streams(config, video_id="1234666330")
    assert streams["hls"]["master_url"] == "https://vod-adaptive-ak.vimeocdn.com/master.m3u8"
    assert streams["hls"]["cdn"] == "akfire_interconnect_quic"
    assert streams["hls"]["fallback_urls"] == ["https://skyfire.vimeocdn.com/master.m3u8"]
