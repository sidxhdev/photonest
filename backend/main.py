"""PhotoNest API: checks render requests, hands out upload links, queues jobs and reports their status.

Flow:
  1. POST /api/renders             name, email, photo sizes and settings -> job id and one upload link per photo
  2. the browser uploads each photo straight to storage (the server's disk, or S3 with the AWS backend)
  3. POST /api/renders/{id}/start  checks the uploads, counts the render against the daily limits, queues it
  4. GET  /api/renders/{id}        status and progress; when done, links to play and download the video

Admin (the /user page, needs PHOTONEST_ADMIN_TOKEN):
  GET    /api/admin/users          everyone who made a video, with each video's first photo
  DELETE /api/admin/users?email=   delete one person's details and saved photos
"""
import hashlib
import hmac
import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path as PathParam, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

import config
import worker
from services import build
from storage import LocalStorage, first_photo_key, media_type, photo_key, video_key

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("photonest.api")
cfg = config.load()
svc = build(cfg)

MAX_JSON_BYTES = 64 * 1024
DAY_TTL = 26 * 3600  # daily counters live a little past midnight UTC, then expire
JobId = Annotated[str, PathParam(pattern="^[0-9a-f]{32}$")]


# ---------- Request models ----------

class Spot(BaseModel):
    s: float = Field(ge=0.05, le=0.6)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def inside(self):
        if self.x + self.s > 1.001 or self.y + self.s > 1.001:
            raise ValueError("spot must be inside the photo")
        return self


class PhotoInfo(BaseModel):
    content_type: Literal["image/jpeg", "image/png", "image/webp"]
    size: int = Field(gt=0)


class CreateRender(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=60)
    email: EmailStr
    photos: list[PhotoInfo] = Field(min_length=2, max_length=15)
    spots: list[Spot]
    seconds: list[Annotated[float, Field(ge=0.5, le=6)]]

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError("enter your name")
        return value

    @model_validator(mode="after")
    def one_each(self):
        if not len(self.photos) == len(self.spots) == len(self.seconds):
            raise ValueError("need one spot and one duration per photo")
        for i, photo in enumerate(self.photos):
            if photo.size > cfg.max_photo_bytes:
                raise ValueError(f"photo {i + 1} is over {cfg.max_photo_bytes // (1024 * 1024)} MB")
        return self


# ---------- App ----------

@asynccontextmanager
async def lifespan(_app: FastAPI):
    stop = threading.Event()
    if cfg.run_worker_in_api:  # local development: render in a background thread
        threading.Thread(target=worker.run, args=(svc, stop), daemon=True, name="render-worker").start()
    yield
    stop.set()


app = FastAPI(title="PhotoNest", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=cfg.cors_origins, allow_origin_regex=cfg.cors_origin_regex or None,
                   allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type", "Authorization"], max_age=600)


@app.middleware("http")
async def limit_body(request: Request, call_next):
    """Requests carry small JSON; only the local upload endpoint receives files."""
    size = int(request.headers.get("content-length") or 0)
    limit = cfg.max_photo_bytes + MAX_JSON_BYTES if request.url.path == "/api/local/upload" else MAX_JSON_BYTES
    if size > limit:
        return JSONResponse({"detail": "Request too large."}, status_code=413)
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def readable_errors(_request: Request, exc: RequestValidationError):
    first = exc.errors()[0]
    field = ".".join(str(part) for part in first["loc"][1:])
    message = first["msg"].removeprefix("Value error, ")
    return JSONResponse({"detail": f"{field}: {message}" if field else message}, status_code=422)


def client_ip(request: Request) -> str:
    if cfg.trust_proxy:  # the reverse proxy (Caddy) puts the address it saw last
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def counter(kind: str, value: str, period: str) -> str:
    """Counters are stored under a hash, not the raw email or IP address."""
    return f"{kind}:{hashlib.sha256(value.encode()).hexdigest()[:32]}:{period}"


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def limit_message() -> str:
    return f"You've used your {cfg.renders_per_email} videos for today. Please come back tomorrow."


@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/renders", status_code=201)
def create(body: CreateRender, request: Request):
    hour = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")
    if not svc.jobs.take(counter("create", client_ip(request), hour), cfg.creates_per_ip_hour, 2 * 3600):
        raise HTTPException(429, "Too many requests. Please wait a while and try again.")
    email = body.email.lower()
    if svc.jobs.count(counter("email", email, today())) >= cfg.renders_per_email:
        raise HTTPException(429, limit_message())

    job_id = uuid.uuid4().hex  # 128 random bits: the only way to reach this job
    now = int(time.time())
    svc.jobs.create({
        "id": job_id, "status": "uploading", "progress": 0, "name": body.name, "email": email,
        "photos": len(body.photos), "types": [p.content_type for p in body.photos], "spots": [s.model_dump() for s in body.spots], "seconds": body.seconds,
        "created_at": now, "expires_at": now + cfg.retention_days * 86400,
    })
    uploads = [svc.storage.presign_upload(photo_key(job_id, i), p.content_type, cfg.max_photo_bytes)
               for i, p in enumerate(body.photos)]
    return {"id": job_id, "uploads": uploads}


@app.post("/api/renders/{job_id}/start", status_code=202)
def start(job_id: JobId, request: Request):
    job = svc.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Video not found.")
    if job["status"] != "uploading":
        raise HTTPException(409, "This video has already started.")
    for i in range(job["photos"]):
        size = svc.storage.size(photo_key(job_id, i))
        if size is None or size > cfg.max_photo_bytes:
            raise HTTPException(400, f"Photo {i + 1} didn't finish uploading. Please try again.")

    email_key = counter("email", job["email"], today())
    ip_key = counter("ip", client_ip(request), today())
    if not svc.jobs.take(email_key, cfg.renders_per_email, DAY_TTL):
        raise HTTPException(429, limit_message())
    if not svc.jobs.take(ip_key, cfg.renders_per_ip, DAY_TTL):
        svc.jobs.give_back(email_key)
        raise HTTPException(429, "Too many videos from your network today. Please come back tomorrow.")
    svc.jobs.update(job_id, status="queued", counters=[email_key, ip_key])
    save_user(job)
    svc.queue.send(job_id)
    return {"status": "queued", "remaining": max(0, cfg.renders_per_email - svc.jobs.count(email_key))}


def save_user(job: dict) -> None:
    """Keep the person's name and email, and a copy of the first photo, for the /user page.
    A failure here must not stop the video, so it is only logged."""
    try:
        first = first_photo_key(job["id"], job.get("types", ["image/jpeg"])[0])
        svc.storage.copy(photo_key(job["id"], 0), first)
        svc.jobs.record_render(job["name"], job["email"], {
            "id": job["id"], "created_at": job["created_at"], "photos": job["photos"],
            "seconds": round(sum(job["seconds"]), 1), "first_photo": first})
    except Exception:
        log.exception("could not save user for job %s", job["id"])


@app.get("/api/renders/{job_id}")
def status(job_id: JobId):
    job = svc.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Video not found. Videos are deleted after "
                                 f"{cfg.retention_days} days.")
    out = {"status": job["status"], "progress": job.get("progress", 0)}
    if job["status"] == "error":
        out["error"] = job.get("error", "Something went wrong.")
    if job["status"] == "done":
        out["video_url"], out["download_url"] = svc.storage.video_urls(video_key(job_id))
    return out


# ---------- Admin: the /user page ----------

def require_admin(request: Request) -> None:
    if not cfg.admin_token:  # admin pages are off unless a token is set
        raise HTTPException(404, "Not found.")
    given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if hmac.compare_digest(given.encode(), cfg.admin_token.encode()):
        return
    hour = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")
    if not svc.jobs.take(counter("admin", client_ip(request), hour), 10, 2 * 3600):
        raise HTTPException(429, "Too many wrong keys. Please wait an hour.")
    raise HTTPException(401, "Wrong admin key.")


@app.get("/api/admin/users")
def admin_users(request: Request):
    require_admin(request)
    users = svc.jobs.list_users()
    for user in users:
        for render in user["renders"]:
            render["first_photo_url"] = svc.storage.url(render.pop("first_photo"))
    return {"users": users}


@app.delete("/api/admin/users")
def admin_delete_user(request: Request, email: Annotated[str, Query(min_length=3, max_length=320)]):
    require_admin(request)
    keys = svc.jobs.delete_user(email.lower())
    if keys:
        svc.storage.delete(keys)
    return {"deleted": len(keys)}


# ---------- Local development only: stand-ins for S3's signed links ----------

if isinstance(svc.storage, LocalStorage):
    local: LocalStorage = svc.storage

    @app.post("/api/local/upload", status_code=204)
    async def local_upload(request: Request):
        form = await request.form(max_files=1, max_fields=10)
        fields = {k: form.get(k) for k in ("key", "Content-Type", "max_bytes", "expires")}
        file = form.get("file")
        if not all(isinstance(v, str) for v in fields.values()) or not local.check(fields, str(form.get("signature"))):
            raise HTTPException(403, "Upload link is invalid or expired.")
        if file is None or isinstance(file, str) or not file.size or file.size > int(fields["max_bytes"]):
            raise HTTPException(400, "File is missing or too large.")
        target = local.path(fields["key"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(await file.read())
        return Response(status_code=204)

    @app.get("/api/local/files")
    def local_file(key: str, expires: str, download: str, signature: str):
        if not local.check({"key": key, "expires": expires, "download": download}, signature):
            raise HTTPException(403, "Link is invalid or expired.")
        path = local.path(key)
        if not path.is_file():
            raise HTTPException(404, "File not found.")
        return FileResponse(path, media_type=media_type(key),
                            filename="photonest.mp4" if download == "1" else None)
