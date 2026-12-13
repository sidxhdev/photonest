"""The AWS versions (S3, SQS, DynamoDB), against moto's in-memory fake of AWS."""
import dataclasses

import boto3
import pytest
from moto import mock_aws

import main
import services
import worker
from conftest import body, jpeg
from jobqueue import SQSQueue
from jobs import DynamoJobStore
from storage import S3Storage, photo_key, video_key

REGION = "us-east-1"


@pytest.fixture
def aws(monkeypatch):
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "testing")
    with mock_aws():
        boto3.client("s3", region_name=REGION).create_bucket(Bucket="photonest-test")
        url = boto3.client("sqs", region_name=REGION).create_queue(QueueName="renders")["QueueUrl"]
        boto3.client("dynamodb", region_name=REGION).create_table(
            TableName="photonest", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}])
        boto3.client("dynamodb", region_name=REGION).create_table(
            TableName="photonest-users", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                                  {"AttributeName": "sk", "AttributeType": "S"}])
        yield {"bucket": "photonest-test", "queue_url": url, "table": "photonest", "users_table": "photonest-users"}


def test_s3_storage(aws, tmp_path):
    s3 = S3Storage(aws["bucket"], REGION)
    post = s3.presign_upload("uploads/j/photo-00", "image/jpeg", 1000)
    assert post["url"].startswith("https://photonest-test.s3")
    assert post["fields"]["Content-Type"] == "image/jpeg" and "policy" in post["fields"]
    assert s3.size("uploads/j/photo-00") is None
    src = tmp_path / "a.mp4"
    src.write_bytes(b"0123456789")
    s3.upload(src, "videos/j.mp4", "video/mp4")
    assert s3.size("videos/j.mp4") == 10
    s3.download("videos/j.mp4", tmp_path / "b.mp4")
    assert (tmp_path / "b.mp4").read_bytes() == b"0123456789"
    play, download = s3.video_urls("videos/j.mp4")
    assert "X-Amz-Signature" in play and "attachment" in download
    s3.copy("videos/j.mp4", "firsts/j.jpg")
    assert s3.size("firsts/j.jpg") == 10 and "X-Amz-Signature" in s3.url("firsts/j.jpg")
    s3.delete(["videos/j.mp4"])
    assert s3.size("videos/j.mp4") is None


def test_sqs_queue(aws):
    q = SQSQueue(aws["queue_url"], REGION)
    q.send("job1")
    [message] = q.receive(0)
    assert message.job_id == "job1"
    q.keep_alive(message, 60)
    q.done(message)
    assert q.receive(0) == []


def test_dynamo_job_store(aws):
    store = DynamoJobStore(aws["table"], REGION, aws["users_table"])
    store.create({"id": "j1", "status": "queued", "progress": 0, "seconds": [0.5, 1.5], "expires_at": 9_999_999_999})
    store.update("j1", status="rendering", progress=0.25)
    assert store.get("j1") == {"id": "j1", "status": "rendering", "progress": 0.25, "seconds": [0.5, 1.5],
                               "expires_at": 9_999_999_999}
    assert store.get("missing") is None
    assert [store.take("k", 2, 60) for _ in range(3)] == [True, True, False]
    assert store.count("k") == 2
    store.give_back("k")
    assert store.count("k") == 1
    store.give_back("never-taken")  # no error


def test_dynamo_hides_expired_jobs(aws):
    store = DynamoJobStore(aws["table"], REGION, aws["users_table"])
    store.create({"id": "old", "status": "done", "expires_at": 1})
    assert store.get("old") is None


def test_dynamo_user_list(aws):
    store = DynamoJobStore(aws["table"], REGION, aws["users_table"])
    store.record_render("Ana", "ana@example.com", {"id": "a1", "created_at": 100, "photos": 3, "seconds": 6.0,
                                                   "first_photo": "firsts/a1.jpg"})
    store.record_render("Ana B", "ana@example.com", {"id": "a2", "created_at": 200, "photos": 2, "seconds": 4.5,
                                                     "first_photo": "firsts/a2.png"})
    store.record_render("Bo", "bo@example.com", {"id": "b1", "created_at": 150, "photos": 2, "seconds": 4.0,
                                                 "first_photo": "firsts/b1.jpg"})
    users = store.list_users()
    assert [u["email"] for u in users] == ["bo@example.com", "ana@example.com"] or \
        [u["email"] for u in users] == ["ana@example.com", "bo@example.com"]
    ana = next(u for u in users if u["email"] == "ana@example.com")
    assert ana["name"] == "Ana B" and ana["videos"] == 2
    assert [r["id"] for r in ana["renders"]] == ["a2", "a1"] and ana["renders"][0]["seconds"] == 4.5
    assert sorted(store.delete_user("ana@example.com")) == ["firsts/a1.jpg", "firsts/a2.png"]
    assert [u["email"] for u in store.list_users()] == ["bo@example.com"]


def test_full_flow_on_aws(aws, monkeypatch, tmp_path):
    cfg = dataclasses.replace(main.cfg, backend="aws", data_dir=tmp_path, bucket=aws["bucket"],
                              queue_url=aws["queue_url"], table=aws["table"], users_table=aws["users_table"],
                              region=REGION, admin_token="secret-key")
    svc = services.build(cfg)
    monkeypatch.setattr(main, "cfg", cfg)
    monkeypatch.setattr(main, "svc", svc)
    from fastapi.testclient import TestClient

    client = TestClient(main.app)
    created = client.post("/api/renders", json=body(2)).json()
    assert created["uploads"][0]["url"].startswith("https://photonest-test.s3")
    s3 = boto3.client("s3", region_name=REGION)
    for i, color in enumerate([(255, 0, 0), (0, 0, 255)]):  # what the browser's form POST would do
        s3.put_object(Bucket=aws["bucket"], Key=photo_key(created["id"], i), Body=jpeg(color))
    assert client.post(f"/api/renders/{created['id']}/start").json() == {"status": "queued", "remaining": 4}

    [message] = svc.queue.receive(0)
    worker.process(svc, message.job_id)
    svc.queue.done(message)

    status = client.get(f"/api/renders/{created['id']}").json()
    assert status["status"] == "done" and "X-Amz-Signature" in status["video_url"]
    assert svc.storage.size(video_key(created["id"])) > 1000
    assert svc.storage.size(photo_key(created["id"], 0)) is None

    [user] = client.get("/api/admin/users", headers={"Authorization": "Bearer secret-key"}).json()["users"]
    assert user["email"] == "ana@example.com"
    first = user["renders"][0]["first_photo_url"]
    assert "X-Amz-Signature" in first and svc.storage.size(f"firsts/{created['id']}.jpg") > 0
