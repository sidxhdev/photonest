"""API validation, upload links, daily limits and the full local flow."""
import time

import pytest

import main
import worker
from conftest import body, jpeg, make_video, upload_all
from storage import photo_key, video_key


def test_health(client):
    assert client.get("/api/health").json() == {"ok": True}


def test_create_returns_one_upload_link_per_photo(client):
    reply = client.post("/api/renders", json=body(3))
    assert reply.status_code == 201
    data = reply.json()
    assert len(data["id"]) == 32
    assert len(data["uploads"]) == 3
    assert all(u["url"] == "/api/local/upload" and u["fields"]["Content-Type"] == "image/jpeg" for u in data["uploads"])


@pytest.mark.parametrize("changes, message", [
    ({"email": "not-an-email"}, "email"),
    ({"email": ""}, "email"),
    ({"name": "   "}, "name"),
    ({"name": "x" * 61}, "name"),
    ({"photos": [{"content_type": "image/jpeg", "size": 1}]}, "photos"),
    ({"photos": [{"content_type": "image/jpeg", "size": 1}] * 16}, "photos"),
    ({"photos": [{"content_type": "image/gif", "size": 1}] * 2}, "content_type"),
    ({"photos": [{"content_type": "image/jpeg", "size": 21 * 1024 * 1024}] * 2}, "over 20 MB"),
    ({"spots": [{"x": 0.4, "y": 0.4, "s": 0.2}]}, "one spot and one duration per photo"),
    ({"seconds": [0.4, 1]}, "seconds"),
    ({"seconds": [1, 6.5]}, "seconds"),
    ({"spots": [{"x": 0.9, "y": 0.4, "s": 0.2}] * 2}, "inside the photo"),
    ({"spots": [{"x": 0.1, "y": 0.1, "s": 0.7}] * 2}, "spots"),
    ({"texts": []}, "texts"),  # unknown fields are refused
])
def test_create_rejects_bad_input(client, changes, message):
    reply = client.post("/api/renders", json=body(2, **changes))
    assert reply.status_code == 422
    assert message in reply.json()["detail"]


def test_name_is_tidied_and_email_lowercased(client, svc):
    reply = client.post("/api/renders", json=body(2, name="  Ana   Maria ", email="Ana@Example.COM"))
    job = svc.jobs.get(reply.json()["id"])
    assert (job["name"], job["email"]) == ("Ana Maria", "ana@example.com")


def test_large_request_body_is_refused(client):
    reply = client.post("/api/renders", content=b"{" + b" " * 70_000 + b"}", headers={"content-type": "application/json"})
    assert reply.status_code == 413


def test_full_flow_makes_a_video_and_deletes_the_photos(client, svc):
    job_id, started = make_video(client, n=3)
    assert started.status_code == 202
    assert started.json() == {"status": "queued", "remaining": 4}
    assert client.get(f"/api/renders/{job_id}").json()["status"] == "queued"

    worker.process(svc, job_id)

    status = client.get(f"/api/renders/{job_id}").json()
    assert status["status"] == "done" and status["progress"] == 1
    video = client.get(status["video_url"])
    assert video.status_code == 200 and video.headers["content-type"] == "video/mp4"
    assert video.content[4:8] == b"ftyp"  # an MP4 file
    download = client.get(status["download_url"])
    assert 'filename="photonest.mp4"' in download.headers["content-disposition"]
    assert all(svc.storage.size(photo_key(job_id, i)) is None for i in range(3))  # photos deleted
    assert svc.storage.size(video_key(job_id)) > 0


def test_status_never_shows_name_or_email(client, svc):
    job_id, _ = make_video(client)
    worker.process(svc, job_id)
    text = client.get(f"/api/renders/{job_id}").text
    assert "ana" not in text.lower()


def test_unknown_and_malformed_job_ids(client):
    assert client.get("/api/renders/" + "0" * 32).status_code == 404
    assert client.get("/api/renders/../../etc/passwd").status_code == 404
    assert client.get("/api/renders/abc").status_code == 422


def test_start_before_uploading_fails(client):
    created = client.post("/api/renders", json=body(2)).json()
    reply = client.post(f"/api/renders/{created['id']}/start")
    assert reply.status_code == 400 and "Photo 1" in reply.json()["detail"]


def test_start_twice_fails(client):
    job_id, _ = make_video(client)
    assert client.post(f"/api/renders/{job_id}/start").status_code == 409


def test_five_videos_per_email_per_day(client):
    for i in range(5):
        _, started = make_video(client, ip=f"10.0.0.{i}")
        assert started.status_code == 202
        assert started.json()["remaining"] == 4 - i
    reply = client.post("/api/renders", json=body(2))
    assert reply.status_code == 429 and "5 videos for today" in reply.json()["detail"]
    other = client.post("/api/renders", json=body(2, email="ben@example.com"))
    assert other.status_code == 201  # the limit is per email


def test_email_limit_also_checked_at_start(client):
    created = [client.post("/api/renders", json=body(2)).json() for _ in range(6)]  # all before any start
    for i, c in enumerate(created):
        upload_all(client, c, [jpeg((255, 0, 0)), jpeg((0, 0, 255))])
        reply = client.post(f"/api/renders/{c['id']}/start")
        assert reply.status_code == (202 if i < 5 else 429)


def test_network_limit_stops_new_emails_bypassing_the_daily_limit(client, set_cfg, svc):
    set_cfg(renders_per_ip=2)
    for i in range(2):
        assert make_video(client, email=f"user{i}@example.com")[1].status_code == 202
    _, third = make_video(client, email="user2@example.com")
    assert third.status_code == 429 and "network" in third.json()["detail"]
    # the refused render doesn't count against that email
    assert svc.jobs.count(main.counter("email", "user2@example.com", main.today())) == 0


def test_too_many_requests_per_hour(client, set_cfg):
    set_cfg(creates_per_ip_hour=3)
    codes = [client.post("/api/renders", json=body(2, email=f"u{i}@example.com")).status_code for i in range(4)]
    assert codes == [201, 201, 201, 429]


def test_client_ip_from_load_balancer_header(set_cfg):
    from starlette.requests import Request

    request = Request({"type": "http", "headers": [(b"x-forwarded-for", b"6.6.6.6, 1.2.3.4")], "client": ("10.0.0.9", 1)})
    assert main.client_ip(request) == "10.0.0.9"  # header ignored unless we sit behind the load balancer
    set_cfg(trust_proxy=True)
    assert main.client_ip(request) == "1.2.3.4"  # the last entry is the one the load balancer saw


def test_bad_photo_fails_with_a_clear_message_and_refunds_the_render(client, svc):
    job_id, started = make_video(client, files=[jpeg((255, 0, 0)), b"this is not an image"])
    assert started.status_code == 202
    worker.process(svc, job_id)
    status = client.get(f"/api/renders/{job_id}").json()
    assert status == {"status": "error", "progress": 0, "error": "Photo 2 couldn't be read. It may be damaged."}
    assert svc.jobs.count(main.counter("email", "ana@example.com", main.today())) == 0


def test_huge_image_dimensions_are_refused(client, svc, set_cfg):
    set_cfg(max_photo_pixels=100_000)
    job_id, _ = make_video(client, files=[jpeg((255, 0, 0)), jpeg((0, 0, 255), size=(400, 300))])
    worker.process(svc, job_id)
    assert "too large (400×300)" in client.get(f"/api/renders/{job_id}").json()["error"]


def test_local_upload_link_checks(client):
    target = client.post("/api/renders", json=body(2)).json()["uploads"][0]
    send = lambda fields, data=b"x" * 10: client.post(target["url"], data=fields,
                                                      files={"file": ("p.jpg", data, "image/jpeg")})
    assert send({**target["fields"], "signature": "0" * 64}).status_code == 403
    assert send({**target["fields"], "key": "uploads/other/photo-00"}).status_code == 403
    assert send({**target["fields"], "max_bytes": "999999999"}).status_code == 403
    assert send(target["fields"], b"x" * (20 * 1024 * 1024 + 1)).status_code in (400, 413)
    assert send(target["fields"]).status_code == 204


def test_local_upload_link_expires(client, monkeypatch):
    target = client.post("/api/renders", json=body(2)).json()["uploads"][0]
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 16 * 60)
    reply = client.post(target["url"], data=target["fields"], files={"file": ("p.jpg", b"x", "image/jpeg")})
    assert reply.status_code == 403


def test_cors_allows_only_the_configured_site(client):
    allowed = client.options("/api/renders", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
    other = client.options("/api/renders", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in other.headers


def test_cleanup_deletes_old_files_only(svc):
    import os
    import time as clock

    root = svc.storage.root
    files = {"uploads/old/photo-00": 2, "uploads/new/photo-00": 0, "videos/old.mp4": 8, "videos/new.mp4": 6,
             "firsts/old.jpg": 30}  # age in days; first photos are kept for the /user page
    for key, days in files.items():
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        stamp = clock.time() - days * 86400
        os.utime(path, (stamp, stamp))
    worker.cleanup(svc)
    left = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())
    assert left == ["firsts/old.jpg", "uploads/new/photo-00", "videos/new.mp4"]
    assert not (root / "uploads/old").exists()  # empty folders removed too


def test_queued_jobs_survive_a_restart(client, svc):
    done_id, _ = make_video(client)
    worker.process(svc, done_id)
    waiting_id, _ = make_video(client)
    while svc.queue.receive(0):  # a restart empties the in-memory queue
        pass
    worker.requeue_unfinished(svc)
    assert [m.job_id for m in svc.queue.receive(0)] == [waiting_id]  # only the unfinished job comes back
    assert svc.queue.receive(0) == []


def test_allowed_origins_setting(monkeypatch):
    import config

    monkeypatch.setenv("ALLOWED_ORIGINS", "https://a.vercel.app, https://www.b.com")
    assert config.load().cors_origins == ["https://a.vercel.app", "https://www.b.com"]
    monkeypatch.setenv("ALLOWED_ORIGINS", "")
    monkeypatch.setenv("PHOTONEST_CORS_ORIGINS", "https://c.com")
    assert config.load().cors_origins == ["https://c.com"]
