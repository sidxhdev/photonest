"""The /user admin page's API, and keeping each video's first photo."""
import pytest

import worker
from conftest import COLORS, jpeg, make_video
from storage import photo_key

KEY = "a-long-admin-key-for-tests"
AUTH = {"Authorization": f"Bearer {KEY}"}


@pytest.fixture
def admin(set_cfg):
    set_cfg(admin_token=KEY)


def test_admin_is_off_without_a_token(client):
    assert client.get("/api/admin/users", headers=AUTH).status_code == 404


def test_admin_needs_the_right_key(client, admin):
    assert client.get("/api/admin/users").status_code == 401
    assert client.get("/api/admin/users", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/admin/users", headers=AUTH).json() == {"users": []}


def test_wrong_keys_are_rate_limited(client, admin):
    codes = [client.get("/api/admin/users", headers={"Authorization": f"Bearer guess{i}"}).status_code
             for i in range(12)]
    assert codes[:10] == [401] * 10 and codes[10:] == [429, 429]
    assert client.get("/api/admin/users", headers=AUTH).status_code == 200  # the right key still works


def test_users_and_first_photos_are_kept(client, svc, admin):
    first_id, _ = make_video(client, n=2, files=[jpeg(COLORS[0]), jpeg(COLORS[1])])
    worker.process(svc, first_id)
    second_id, _ = make_video(client, n=3)
    make_video(client, n=2, email="Bo@Example.com")

    users = {u["email"]: u for u in client.get("/api/admin/users", headers=AUTH).json()["users"]}
    assert set(users) == {"ana@example.com", "bo@example.com"}  # emails are stored in lower case
    ana = users["ana@example.com"]
    assert ana["name"] == "Ana" and ana["videos"] == 2
    assert sorted(r["id"] for r in ana["renders"]) == sorted([second_id, first_id])
    render = next(r for r in ana["renders"] if r["id"] == first_id)
    assert render["photos"] == 2 and render["seconds"] == 1.0

    # The render deleted the uploaded photos, but the first photo was copied and kept.
    assert svc.storage.size(photo_key(first_id, 0)) is None
    image = client.get(render["first_photo_url"])
    assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"
    assert image.content == jpeg(COLORS[0])


def test_a_video_that_was_never_started_is_not_listed(client, admin):
    from conftest import body

    client.post("/api/renders", json=body(2))
    assert client.get("/api/admin/users", headers=AUTH).json() == {"users": []}


def test_delete_user_removes_details_and_photos(client, svc, admin):
    job_id, _ = make_video(client)
    make_video(client, email="bo@example.com")
    users = {u["email"]: u for u in client.get("/api/admin/users", headers=AUTH).json()["users"]}
    url = users["ana@example.com"]["renders"][0]["first_photo_url"]

    assert client.delete("/api/admin/users", params={"email": "ana@example.com"}).status_code == 401
    reply = client.delete("/api/admin/users", params={"email": "ANA@example.com"}, headers=AUTH)
    assert reply.json() == {"deleted": 1}
    assert [u["email"] for u in client.get("/api/admin/users", headers=AUTH).json()["users"]] == ["bo@example.com"]
    assert svc.storage.size(f"firsts/{job_id}.jpg") is None
    assert client.get(url).status_code == 404


def test_saving_the_user_never_blocks_the_video(client, svc, admin, monkeypatch):
    def broken(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(svc.storage, "copy", broken)
    job_id, started = make_video(client)
    assert started.status_code == 202
    worker.process(svc, job_id)
    assert client.get(f"/api/renders/{job_id}").json()["status"] == "done"


def test_cors_allows_the_admin_page(client, set_cfg):
    reply = client.options("/api/admin/users", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "DELETE",
        "Access-Control-Request-Headers": "authorization"})
    assert reply.status_code == 200 and "DELETE" in reply.headers["access-control-allow-methods"]
