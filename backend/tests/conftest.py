import dataclasses
import os
import sys
import tempfile
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ["PHOTONEST_BACKEND"] = "local"
os.environ["PHOTONEST_WORKER_IN_API"] = "0"  # tests run the worker step by step
os.environ.setdefault("PHOTONEST_DATA_DIR", tempfile.mkdtemp(prefix="photonest-test-"))

import main  # noqa: E402
import services  # noqa: E402


@pytest.fixture
def svc(tmp_path, monkeypatch):
    """Fresh local storage, queue and job store for every test."""
    cfg = dataclasses.replace(main.cfg, data_dir=tmp_path)
    fresh = services.build(cfg)
    monkeypatch.setattr(main, "cfg", cfg)
    monkeypatch.setattr(main, "svc", fresh)
    monkeypatch.setattr(main, "local", fresh.storage)
    return fresh


@pytest.fixture
def set_cfg(svc, monkeypatch):
    def change(**values):
        cfg = dataclasses.replace(main.cfg, **values)
        monkeypatch.setattr(main, "cfg", cfg)
        svc.cfg = cfg
    return change


@pytest.fixture
def client(svc):
    from fastapi.testclient import TestClient

    return TestClient(main.app)


def jpeg(color, size=(320, 224)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG", quality=95)
    return buf.getvalue()


COLORS = [(255, 0, 0), (0, 192, 0), (0, 0, 255), (255, 220, 0)]


def body(n=2, email="ana@example.com", name="Ana", **changes) -> dict:
    data = {
        "name": name, "email": email,
        "photos": [{"content_type": "image/jpeg", "size": 5000}] * n,
        "spots": [{"x": 0.4, "y": 0.4, "s": 0.2}] * n,
        "seconds": [0.5] * n,
    }
    return {**data, **changes}


def upload_all(client, created, files) -> None:
    for target, data in zip(created["uploads"], files):
        reply = client.post(target["url"], data=target["fields"], files={"file": ("photo.jpg", data, "image/jpeg")})
        assert reply.status_code == 204, reply.text


def make_video(client, n=2, email="ana@example.com", files=None, ip=None):
    """Create, upload and start a render. Returns (job id, start reply)."""
    headers = {"x-forwarded-for": ip} if ip else {}
    created = client.post("/api/renders", json=body(n, email=email), headers=headers)
    assert created.status_code == 201, created.text
    upload_all(client, created.json(), files or [jpeg(COLORS[i % 4]) for i in range(n)])
    return created.json()["id"], client.post(f"/api/renders/{created.json()['id']}/start", headers=headers)
