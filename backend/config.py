"""Settings, read from environment variables.

The defaults run everything on this machine with no AWS account: files on disk,
an in-process queue and a SQLite job store. Production sets PHOTONEST_BACKEND=aws.
"""
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _list(value: str) -> list[str]:
    return [item.strip().rstrip("/") for item in value.split(",") if item.strip()]


@dataclass(frozen=True)
class Config:
    backend: str = "local"  # "local" or "aws"
    data_dir: Path = Path(__file__).parent / "data"
    region: str = "us-east-1"
    bucket: str = ""
    queue_url: str = ""
    table: str = ""
    users_table: str = ""
    admin_token: str = ""  # opens the /user page; admin pages are off when empty
    # Browser origins allowed to call the API, e.g. https://photonest.vercel.app
    cors_origins: list[str] = field(default_factory=lambda: ["http://localhost:5173"])
    cors_origin_regex: str = ""  # optional, e.g. for Vercel preview deployments
    renders_per_email: int = 5  # per UTC day
    renders_per_ip: int = 20  # per UTC day, so new emails can't bypass the email limit
    creates_per_ip_hour: int = 60  # render requests started (uploads) per hour
    max_photo_bytes: int = 20 * 1024 * 1024
    max_photo_pixels: int = 50_000_000
    retention_days: int = 7  # videos and job records are deleted after this
    trust_proxy: bool = False  # behind a reverse proxy such as Caddy: read the client IP from X-Forwarded-For
    run_worker_in_api: bool = True  # local development: render inside the API process
    secret: str = field(default_factory=lambda: secrets.token_hex(32))  # signs local upload links


def load() -> Config:
    backend = _env("PHOTONEST_BACKEND", "local")
    if backend not in ("local", "aws"):
        raise ValueError("PHOTONEST_BACKEND must be 'local' or 'aws'")
    cfg = Config(
        backend=backend,
        data_dir=Path(_env("PHOTONEST_DATA_DIR") or Config.data_dir),
        region=_env("AWS_REGION") or _env("AWS_DEFAULT_REGION") or "us-east-1",
        bucket=_env("PHOTONEST_BUCKET"),
        queue_url=_env("PHOTONEST_QUEUE_URL"),
        table=_env("PHOTONEST_TABLE"),
        users_table=_env("PHOTONEST_USERS_TABLE"),
        admin_token=_env("PHOTONEST_ADMIN_TOKEN"),
        # ALLOWED_ORIGINS is what deploy/aws/setup.sh writes; PHOTONEST_CORS_ORIGINS also works.
        cors_origins=_list(_env("ALLOWED_ORIGINS") or _env("PHOTONEST_CORS_ORIGINS", "http://localhost:5173")),
        cors_origin_regex=_env("PHOTONEST_CORS_ORIGIN_REGEX"),
        renders_per_email=int(_env("PHOTONEST_RENDERS_PER_EMAIL", "5")),
        renders_per_ip=int(_env("PHOTONEST_RENDERS_PER_IP", "20")),
        creates_per_ip_hour=int(_env("PHOTONEST_CREATES_PER_IP_HOUR", "60")),
        retention_days=int(_env("PHOTONEST_RETENTION_DAYS", "7")),
        trust_proxy=_env("PHOTONEST_TRUST_PROXY", "0") == "1",
        run_worker_in_api=_env("PHOTONEST_WORKER_IN_API", "1" if backend == "local" else "0") == "1",
        secret=_env("PHOTONEST_SECRET") or secrets.token_hex(32),
    )
    if backend == "aws":
        missing = [n for n, v in (("PHOTONEST_BUCKET", cfg.bucket), ("PHOTONEST_QUEUE_URL", cfg.queue_url),
                                  ("PHOTONEST_TABLE", cfg.table), ("PHOTONEST_USERS_TABLE", cfg.users_table)) if not v]
        if missing:
            raise ValueError(f"PHOTONEST_BACKEND=aws needs {', '.join(missing)}")
    return cfg
