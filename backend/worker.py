"""Render worker: takes jobs from the queue, checks the photos, renders, uploads the video.

On a single server (and in local development) it runs as a thread inside the API
(see main.py). With the AWS backend it runs as its own process (`python worker.py`).
"""
import logging
import signal
import tempfile
import threading
import time
from pathlib import Path

from PIL import Image

from render import render
from services import Services
from storage import LocalStorage, photo_key, video_key

log = logging.getLogger("photonest.worker")
VISIBILITY_SECONDS = 15 * 60  # same as the SQS queue's visibility timeout; extended while rendering
HEARTBEAT_SECONDS = 60
CLEANUP_SECONDS = 3600
ABANDONED_UPLOAD_SECONDS = 86400  # photos uploaded but never rendered
FORMATS = {"JPEG", "MPO", "PNG", "WEBP"}  # MPO is the multi-picture JPEG some phones save


class UserError(Exception):
    """A problem with the user's photos. The message is shown to them."""


def check_photo(path: Path, number: int, max_pixels: int) -> None:
    try:
        with Image.open(path) as im:  # reads only the header: safe for huge images
            if im.format not in FORMATS:
                raise UserError(f"Photo {number} isn't a JPG, PNG or WebP image.")
            if im.width * im.height > max_pixels:
                raise UserError(f"Photo {number} is too large ({im.width}×{im.height}). "
                                f"Please use photos under {max_pixels // 1_000_000} megapixels.")
            im.verify()
    except UserError:
        raise
    except Exception:
        raise UserError(f"Photo {number} couldn't be read. It may be damaged.") from None


def fail(svc: Services, job: dict, message: str) -> None:
    svc.jobs.update(job["id"], status="error", error=message)
    for key in job.get("counters", []):  # a failed video doesn't use up the day's renders
        svc.jobs.give_back(key)


def process(svc: Services, job_id: str) -> None:
    job = svc.jobs.get(job_id)
    if not job or job["status"] not in ("queued", "rendering"):  # "rendering": retry after a crash
        return
    keys = [photo_key(job_id, i) for i in range(job["photos"])]
    svc.jobs.update(job_id, status="rendering", progress=0)
    last = [0.0]

    def progress(p: float) -> None:
        if time.monotonic() - last[0] >= 1:  # at most one status write a second
            last[0] = time.monotonic()
            svc.jobs.update(job_id, progress=round(min(p, 0.99), 3))

    try:
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i, key in enumerate(keys):
                path = Path(tmp) / f"photo-{i:02d}"
                svc.storage.download(key, path)
                check_photo(path, i + 1, svc.cfg.max_photo_pixels)
                paths.append(path)
            out = Path(tmp) / "video.mp4"
            spots = [(s["x"], s["y"], s["s"]) for s in job["spots"]]
            render(paths, spots, out, seconds=job["seconds"], on_progress=progress)
            svc.storage.upload(out, video_key(job_id), "video/mp4")
        svc.jobs.update(job_id, status="done", progress=1)
        log.info("render %s done", job_id)
    except UserError as e:
        fail(svc, job, str(e))
    except Exception:
        log.exception("render %s failed", job_id)
        fail(svc, job, "Something went wrong while making your video. Please try again.")
    finally:
        svc.storage.delete(keys)  # photos are not kept once the video is made


def cleanup(svc: Services) -> None:
    """Files on disk have no S3 lifecycle rules, so delete old ones here."""
    if not isinstance(svc.storage, LocalStorage):
        return
    try:
        uploads = svc.storage.delete_older("uploads", ABANDONED_UPLOAD_SECONDS)
        videos = svc.storage.delete_older("videos", svc.cfg.retention_days * 86400)
        if uploads or videos:
            log.info("cleanup: deleted %d old photos and %d old videos", uploads, videos)
    except Exception:
        log.exception("cleanup failed")


def requeue_unfinished(svc: Services) -> None:
    """The local queue lives in memory: after a restart, put waiting jobs back in line."""
    unfinished = getattr(svc.jobs, "unfinished", None)
    if svc.cfg.backend == "local" and unfinished:
        for job_id in unfinished():
            log.info("requeueing %s after restart", job_id)
            svc.queue.send(job_id)


def run(svc: Services, stop: threading.Event) -> None:
    wait = 20 if svc.cfg.backend == "aws" else 1  # SQS long polling; short locally so shutdown is quick
    requeue_unfinished(svc)
    next_cleanup = 0.0
    while not stop.is_set():
        if time.monotonic() >= next_cleanup:
            cleanup(svc)
            next_cleanup = time.monotonic() + CLEANUP_SECONDS
        try:
            messages = svc.queue.receive(wait)
        except Exception:
            log.exception("could not read the queue")
            stop.wait(5)
            continue
        for message in messages:
            finished = threading.Event()

            def heartbeat() -> None:  # keep the job hidden from other workers while it renders
                while not finished.wait(HEARTBEAT_SECONDS):
                    try:
                        svc.queue.keep_alive(message, VISIBILITY_SECONDS)
                    except Exception:
                        log.exception("could not extend the job's visibility")

            beat = threading.Thread(target=heartbeat, daemon=True)
            beat.start()
            try:
                process(svc, message.job_id)
            finally:
                finished.set()
                beat.join()
            svc.queue.done(message)


if __name__ == "__main__":
    import config
    from services import build

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop_event = threading.Event()
    # SIGTERM on shutdown: finish the current video, then exit.
    signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
    signal.signal(signal.SIGINT, lambda *_: stop_event.set())
    log.info("worker started")
    run(build(config.load()), stop_event)
    log.info("worker stopped")
