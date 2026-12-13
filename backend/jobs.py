"""Job status, daily render counters and the list of users: SQLite by default, DynamoDB with the optional AWS backend.

Jobs and counters expire on their own (expires_at, Unix seconds). The user list
(name, email, and each video's first photo) is kept until deleted on the /user page.
"""
import json
import sqlite3
import threading
import time
from decimal import Decimal
from pathlib import Path
from typing import Protocol


class JobStore(Protocol):
    def create(self, job: dict) -> None: ...
    def get(self, job_id: str) -> dict | None: ...
    def update(self, job_id: str, **fields) -> None: ...
    def count(self, key: str) -> int: ...
    def take(self, key: str, limit: int, ttl_seconds: int) -> bool: ...
    def give_back(self, key: str) -> None: ...
    def record_render(self, name: str, email: str, render: dict) -> None: ...
    def list_users(self) -> list[dict]: ...
    def delete_user(self, email: str) -> list[str]: ...  # returns the first-photo keys to delete


def _group(profiles: list[dict], renders: list[dict]) -> list[dict]:
    by_email: dict[str, list[dict]] = {}
    for r in renders:
        by_email.setdefault(r.pop("email"), []).append(r)
    users = [{**p, "renders": sorted(by_email.get(p["email"], []), key=lambda r: -r["created_at"])}
             for p in profiles]
    return sorted(users, key=lambda u: -u["last_seen"])


class SQLiteJobStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.lock = threading.Lock()
        with self.lock:
            self.db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, data TEXT, expires_at INTEGER)")
            self.db.execute("CREATE TABLE IF NOT EXISTS counters (key TEXT PRIMARY KEY, n INTEGER, expires_at INTEGER)")
            self.db.execute("CREATE TABLE IF NOT EXISTS users (email TEXT PRIMARY KEY, name TEXT, first_seen INTEGER,"
                            " last_seen INTEGER, videos INTEGER)")
            self.db.execute("CREATE TABLE IF NOT EXISTS renders (id TEXT PRIMARY KEY, email TEXT, created_at INTEGER,"
                            " photos INTEGER, seconds REAL, first_photo TEXT)")

    def _purge(self) -> None:
        now = int(time.time())
        self.db.execute("DELETE FROM jobs WHERE expires_at < ?", (now,))
        self.db.execute("DELETE FROM counters WHERE expires_at < ?", (now,))

    def create(self, job: dict) -> None:
        with self.lock:
            self._purge()
            self.db.execute("INSERT INTO jobs VALUES (?, ?, ?)", (job["id"], json.dumps(job), job["expires_at"]))

    def get(self, job_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT data FROM jobs WHERE id = ? AND expires_at >= ?",
                                  (job_id, int(time.time()))).fetchone()
        return json.loads(row[0]) if row else None

    def update(self, job_id: str, **fields) -> None:
        with self.lock:
            row = self.db.execute("SELECT data FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row:
                self.db.execute("UPDATE jobs SET data = ? WHERE id = ?", (json.dumps({**json.loads(row[0]), **fields}), job_id))

    def count(self, key: str) -> int:
        with self.lock:
            row = self.db.execute("SELECT n FROM counters WHERE key = ? AND expires_at >= ?",
                                  (key, int(time.time()))).fetchone()
        return row[0] if row else 0

    def take(self, key: str, limit: int, ttl_seconds: int) -> bool:
        with self.lock:
            self._purge()
            row = self.db.execute("SELECT n FROM counters WHERE key = ?", (key,)).fetchone()
            if row and row[0] >= limit:
                return False
            self.db.execute("INSERT INTO counters VALUES (?, 1, ?) ON CONFLICT(key) DO UPDATE SET n = n + 1",
                            (key, int(time.time()) + ttl_seconds))
            return True

    def give_back(self, key: str) -> None:
        with self.lock:
            self.db.execute("UPDATE counters SET n = MAX(n - 1, 0) WHERE key = ?", (key,))

    def unfinished(self) -> list[str]:
        """Jobs that were queued or rendering when the server stopped (the local queue is in memory)."""
        with self.lock:
            rows = self.db.execute("SELECT data FROM jobs WHERE expires_at >= ?", (int(time.time()),)).fetchall()
        jobs = [json.loads(row[0]) for row in rows]
        return [j["id"] for j in sorted(jobs, key=lambda j: j.get("created_at", 0))
                if j["status"] in ("queued", "rendering")]

    def record_render(self, name: str, email: str, render: dict) -> None:
        now = int(time.time())
        with self.lock:
            self.db.execute("INSERT INTO users VALUES (?, ?, ?, ?, 1) ON CONFLICT(email) DO UPDATE SET"
                            " name = excluded.name, last_seen = excluded.last_seen, videos = videos + 1",
                            (email, name, now, now))
            self.db.execute("INSERT OR REPLACE INTO renders VALUES (?, ?, ?, ?, ?, ?)",
                            (render["id"], email, render["created_at"], render["photos"], render["seconds"],
                             render["first_photo"]))

    def list_users(self) -> list[dict]:
        with self.lock:
            profiles = [dict(zip(("email", "name", "first_seen", "last_seen", "videos"), row))
                        for row in self.db.execute("SELECT email, name, first_seen, last_seen, videos FROM users")]
            renders = [dict(zip(("id", "email", "created_at", "photos", "seconds", "first_photo"), row))
                       for row in self.db.execute("SELECT * FROM renders")]
        return _group(profiles, renders)

    def delete_user(self, email: str) -> list[str]:
        with self.lock:
            keys = [r[0] for r in self.db.execute("SELECT first_photo FROM renders WHERE email = ?", (email,))]
            self.db.execute("DELETE FROM renders WHERE email = ?", (email,))
            self.db.execute("DELETE FROM users WHERE email = ?", (email,))
        return keys


def _plain(value):
    """DynamoDB returns numbers as Decimal."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


def _dynamo(value):
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, list):
        return [_dynamo(v) for v in value]
    if isinstance(value, dict):
        return {k: _dynamo(v) for k, v in value.items()}
    return value


class DynamoJobStore:
    """Jobs table: partition key "pk", job#<id> for jobs and count#<key> for counters, TTL on expires_at.
    Users table: "pk" = email, "sk" = "profile" or "render#<created_at>#<job id>"; no TTL."""

    def __init__(self, table: str, region: str, users_table: str, resource=None):
        import boto3

        dynamo = resource or boto3.resource("dynamodb", region_name=region)
        self.table = dynamo.Table(table)
        self.users = dynamo.Table(users_table)

    def create(self, job: dict) -> None:
        self.table.put_item(Item=_dynamo({"pk": f"job#{job['id']}", **job}),
                            ConditionExpression="attribute_not_exists(pk)")

    def get(self, job_id: str) -> dict | None:
        item = self.table.get_item(Key={"pk": f"job#{job_id}"}, ConsistentRead=True).get("Item")
        if not item or int(item.get("expires_at", 0)) < time.time():
            return None  # DynamoDB deletes expired items within a day or two, not at once
        item.pop("pk")
        return _plain(item)

    def update(self, job_id: str, **fields) -> None:
        names = {f"#f{i}": k for i, k in enumerate(fields)}
        values = {f":v{i}": _dynamo(v) for i, v in enumerate(fields.values())}
        self.table.update_item(
            Key={"pk": f"job#{job_id}"},
            UpdateExpression="SET " + ", ".join(f"#f{i} = :v{i}" for i in range(len(fields))),
            ExpressionAttributeNames=names, ExpressionAttributeValues=values,
            ConditionExpression="attribute_exists(pk)")

    def count(self, key: str) -> int:
        item = self.table.get_item(Key={"pk": f"count#{key}"}, ConsistentRead=True).get("Item")
        if not item or int(item.get("expires_at", 0)) < time.time():
            return 0
        return int(item["n"])

    def take(self, key: str, limit: int, ttl_seconds: int) -> bool:
        from botocore.exceptions import ClientError

        try:  # atomic: two requests at once can't both take the last render
            self.table.update_item(
                Key={"pk": f"count#{key}"},
                UpdateExpression="ADD n :one SET expires_at = if_not_exists(expires_at, :exp)",
                ConditionExpression="attribute_not_exists(n) OR n < :limit",
                ExpressionAttributeValues={":one": 1, ":limit": limit, ":exp": int(time.time()) + ttl_seconds})
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def give_back(self, key: str) -> None:
        from botocore.exceptions import ClientError

        try:
            self.table.update_item(Key={"pk": f"count#{key}"}, UpdateExpression="ADD n :minus",
                                   ConditionExpression="n > :zero",
                                   ExpressionAttributeValues={":minus": -1, ":zero": 0})
        except ClientError as e:
            if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise

    def record_render(self, name: str, email: str, render: dict) -> None:
        now = int(time.time())
        self.users.update_item(
            Key={"pk": email, "sk": "profile"},
            UpdateExpression="SET #name = :name, last_seen = :now, first_seen = if_not_exists(first_seen, :now)"
                             " ADD videos :one",
            ExpressionAttributeNames={"#name": "name"},
            ExpressionAttributeValues={":name": name, ":now": now, ":one": 1})
        self.users.put_item(Item=_dynamo({"pk": email, "sk": f"render#{render['created_at']:012d}#{render['id']}",
                                          **render}))

    def list_users(self) -> list[dict]:
        profiles, renders, kwargs = [], [], {}
        while True:  # a full scan: fine for thousands of users
            page = self.users.scan(**kwargs)
            for item in map(_plain, page["Items"]):
                email, sort = item.pop("pk"), item.pop("sk")
                (profiles if sort == "profile" else renders).append({**item, "email": email})
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return _group(profiles, renders)

    def delete_user(self, email: str) -> list[str]:
        from boto3.dynamodb.conditions import Key

        items, kwargs = [], {"KeyConditionExpression": Key("pk").eq(email)}
        while True:
            page = self.users.query(**kwargs)
            items += page["Items"]
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        with self.users.batch_writer() as batch:
            for item in items:
                batch.delete_item(Key={"pk": item["pk"], "sk": item["sk"]})
        return [item["first_photo"] for item in items if "first_photo" in item]
