"""Where photos and videos live: a folder on disk by default, S3 with the optional AWS backend.

Browsers upload and download directly with short-lived signed links, so large
files never pass through the API. Both versions hand out links of the same shape
(a form POST with fields, and a plain GET URL), so the frontend needs no special case.
"""
import hashlib
import hmac
import json
import mimetypes
import shutil
import time
from pathlib import Path
from typing import Protocol
from urllib.parse import urlencode

UPLOAD_SECONDS = 15 * 60
DOWNLOAD_SECONDS = 60 * 60
VIDEO_FILENAME = "photonest.mp4"


class Storage(Protocol):
    def presign_upload(self, key: str, content_type: str, max_bytes: int) -> dict: ...
    def size(self, key: str) -> int | None: ...
    def download(self, key: str, path: Path) -> None: ...
    def upload(self, path: Path, key: str, content_type: str) -> None: ...
    def video_urls(self, key: str) -> tuple[str, str]: ...  # (play, download)
    def url(self, key: str) -> str: ...  # short-lived link to view a file
    def copy(self, src: str, dst: str) -> None: ...
    def delete(self, keys: list[str]) -> None: ...


def photo_key(job_id: str, i: int) -> str:
    return f"uploads/{job_id}/photo-{i:02d}"  # S3 deletes uploads/ after 1 day as a backstop


def video_key(job_id: str) -> str:
    return f"videos/{job_id}.mp4"  # S3 deletes videos/ after the retention period


EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def first_photo_key(job_id: str, content_type: str) -> str:
    return f"firsts/{job_id}.{EXTENSIONS[content_type]}"  # kept until deleted on the /user page


def media_type(key: str) -> str:
    return mimetypes.guess_type(key)[0] or "application/octet-stream"


class LocalStorage:
    """Files under data_dir/objects, with HMAC-signed links served by the API itself."""

    def __init__(self, data_dir: Path, secret: str):
        self.root = data_dir / "objects"
        self.root.mkdir(parents=True, exist_ok=True)
        self.secret = secret.encode()

    def path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root.resolve() not in path.parents:
            raise ValueError("bad key")
        return path

    def sign(self, payload: dict) -> str:
        message = json.dumps(payload, sort_keys=True).encode()
        return hmac.new(self.secret, message, hashlib.sha256).hexdigest()

    def check(self, payload: dict, signature: str) -> bool:
        try:
            return hmac.compare_digest(self.sign(payload), signature) and int(payload["expires"]) >= time.time()
        except (KeyError, TypeError, ValueError):
            return False

    def presign_upload(self, key: str, content_type: str, max_bytes: int) -> dict:
        fields = {"key": key, "Content-Type": content_type, "max_bytes": str(max_bytes),
                  "expires": str(int(time.time()) + UPLOAD_SECONDS)}
        return {"url": "/api/local/upload", "fields": {**fields, "signature": self.sign(fields)}}

    def size(self, key: str) -> int | None:
        path = self.path(key)
        return path.stat().st_size if path.is_file() else None

    def download(self, key: str, path: Path) -> None:
        shutil.copyfile(self.path(key), path)

    def upload(self, path: Path, key: str, content_type: str) -> None:
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)

    def _link(self, key: str, download: bool) -> str:
        payload = {"key": key, "expires": str(int(time.time()) + DOWNLOAD_SECONDS), "download": str(int(download))}
        return f"/api/local/files?{urlencode({**payload, 'signature': self.sign(payload)})}"

    def video_urls(self, key: str) -> tuple[str, str]:
        return self._link(key, False), self._link(key, True)

    def url(self, key: str) -> str:
        return self._link(key, False)

    def copy(self, src: str, dst: str) -> None:
        target = self.path(dst)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.path(src), target)

    def delete(self, keys: list[str]) -> None:
        for key in keys:
            self.path(key).unlink(missing_ok=True)

    def delete_older(self, prefix: str, seconds: float) -> int:
        """Delete files under prefix older than seconds (S3 does this with lifecycle rules)."""
        folder, cutoff, count = self.root / prefix, time.time() - seconds, 0
        if not folder.is_dir():
            return 0
        for path in sorted(folder.rglob("*"), reverse=True):  # files first, then their empty folders
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    count += 1
                elif path.is_dir() and not any(path.iterdir()):
                    path.rmdir()
            except FileNotFoundError:
                pass
        return count


class S3Storage:
    def __init__(self, bucket: str, region: str, client=None):
        import boto3
        from botocore.config import Config as BotoConfig

        self.bucket = bucket
        self.s3 = client or boto3.client(
            "s3", region_name=region,
            config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "virtual"}))

    def presign_upload(self, key: str, content_type: str, max_bytes: int) -> dict:
        # S3 itself rejects a file over max_bytes or with another content type.
        return self.s3.generate_presigned_post(
            self.bucket, key, Fields={"Content-Type": content_type},
            Conditions=[{"Content-Type": content_type}, ["content-length-range", 1, max_bytes]],
            ExpiresIn=UPLOAD_SECONDS)

    def size(self, key: str) -> int | None:
        from botocore.exceptions import ClientError

        try:
            return self.s3.head_object(Bucket=self.bucket, Key=key)["ContentLength"]
        except ClientError as e:
            if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
                return None
            raise

    def download(self, key: str, path: Path) -> None:
        self.s3.download_file(self.bucket, key, str(path))

    def upload(self, path: Path, key: str, content_type: str) -> None:
        self.s3.upload_file(str(path), self.bucket, key, ExtraArgs={"ContentType": content_type})

    def video_urls(self, key: str) -> tuple[str, str]:
        def url(extra: dict) -> str:
            return self.s3.generate_presigned_url(
                "get_object", Params={"Bucket": self.bucket, "Key": key, "ResponseContentType": "video/mp4", **extra},
                ExpiresIn=DOWNLOAD_SECONDS)
        return url({}), url({"ResponseContentDisposition": f'attachment; filename="{VIDEO_FILENAME}"'})

    def url(self, key: str) -> str:
        return self.s3.generate_presigned_url("get_object", Params={"Bucket": self.bucket, "Key": key},
                                              ExpiresIn=DOWNLOAD_SECONDS)

    def copy(self, src: str, dst: str) -> None:
        self.s3.copy_object(Bucket=self.bucket, Key=dst, CopySource={"Bucket": self.bucket, "Key": src})

    def delete(self, keys: list[str]) -> None:
        if keys:
            self.s3.delete_objects(Bucket=self.bucket, Delete={"Objects": [{"Key": k} for k in keys], "Quiet": True})
