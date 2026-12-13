"""Builds the storage, queue and job store that the settings ask for."""
from dataclasses import dataclass

from config import Config
from jobqueue import JobQueue, LocalQueue, SQSQueue
from jobs import DynamoJobStore, JobStore, SQLiteJobStore
from storage import LocalStorage, S3Storage, Storage


@dataclass
class Services:
    cfg: Config
    storage: Storage
    queue: JobQueue
    jobs: JobStore


def build(cfg: Config) -> Services:
    if cfg.backend == "aws":
        return Services(cfg, S3Storage(cfg.bucket, cfg.region), SQSQueue(cfg.queue_url, cfg.region),
                        DynamoJobStore(cfg.table, cfg.region, cfg.users_table))
    return Services(cfg, LocalStorage(cfg.data_dir, cfg.secret), LocalQueue(),
                    SQLiteJobStore(cfg.data_dir / "jobs.sqlite3"))
