import json
import shutil
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field, ValidationError, model_validator

from render import render

app = FastAPI(title="PhotoNest")
DATA = Path(__file__).parent / "data"
MAX_BYTES = 20 * 1024 * 1024
jobs: dict[str, dict] = {}  # in memory: swap for Redis/DB in production


class Spot(BaseModel):
    s: float = Field(ge=0.05, le=0.6)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def inside(self):
        if self.x + self.s > 1.001 or self.y + self.s > 1.001:
            raise ValueError("spot must be inside the photo")
        return self


class Text(BaseModel):
    text: str = Field(min_length=1, max_length=60)
    x: float = Field(ge=0, le=1)  # centre, fraction of width
    y: float = Field(ge=0, le=1)  # centre, fraction of height
    size: float = Field(ge=0.02, le=0.2)  # fraction of height
    start: float = Field(ge=0, le=240)
    end: float | None = Field(None, ge=0, le=240)  # None = until the video ends


class Settings(BaseModel):
    spots: list[Spot] = Field(min_length=2, max_length=40)
    texts: list[Text] = Field(default_factory=list, max_length=20)
    seconds: list[Annotated[float, Field(ge=0.5, le=6)]]

    @model_validator(mode="after")
    def one_per_photo(self):
        if len(self.seconds) != len(self.spots):
            raise ValueError("need one duration per photo")
        return self


def save(upload: UploadFile, path: Path):
    if upload.size and upload.size > MAX_BYTES:
        raise HTTPException(413, f"{upload.filename} is over 20 MB")
    with path.open("wb") as f:
        shutil.copyfileobj(upload.file, f)


def run(job_id: str, paths, settings: Settings, music):
    job = jobs[job_id]
    try:
        job["status"] = "rendering"
        render(paths, [(p.x, p.y, p.s) for p in settings.spots], DATA / job_id / "out.mp4",
               texts=[t.model_dump() for t in settings.texts], seconds=settings.seconds,
               music=music, on_progress=lambda p: job.update(progress=p))
        job["status"] = "done"
    except Exception as e:
        job.update(status="error", error=str(e))


@app.post("/api/renders", status_code=202)
def create(background: BackgroundTasks, photos: list[UploadFile] = File(...),
           settings: str = Form(...), music: UploadFile | None = File(None)):
    try:
        cfg = Settings.model_validate(json.loads(settings))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, str(e))
    if len(photos) != len(cfg.spots):
        raise HTTPException(422, "need one spot per photo")
    job_id = uuid.uuid4().hex
    folder = DATA / job_id
    folder.mkdir(parents=True)
    paths = []
    for i, upload in enumerate(photos):
        path = folder / f"{i:02d}"
        save(upload, path)
        try:
            with Image.open(path) as im:
                im.verify()
        except Exception:
            shutil.rmtree(folder)
            raise HTTPException(415, f"{upload.filename} is not a supported image")
        paths.append(path)
    music_path = None
    if music:
        music_path = folder / "music"
        save(music, music_path)
    jobs[job_id] = {"status": "queued", "progress": 0}
    background.add_task(run, job_id, paths, cfg, music_path)
    return {"id": job_id}


@app.get("/api/renders/{job_id}")
def status(job_id: str):
    if job_id not in jobs:
        raise HTTPException(404)
    return jobs[job_id]


@app.get("/api/renders/{job_id}/video")
def video(job_id: str):
    if jobs.get(job_id, {}).get("status") != "done":
        raise HTTPException(404)
    return FileResponse(DATA / job_id / "out.mp4", media_type="video/mp4", filename="recap.mp4")
