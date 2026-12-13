"""The render queue: an in-process queue by default, Amazon SQS with the optional AWS backend."""
import queue
from dataclasses import dataclass
from typing import Protocol


@dataclass
class Message:
    job_id: str
    receipt: str = ""


class JobQueue(Protocol):
    def send(self, job_id: str) -> None: ...
    def receive(self, wait_seconds: int) -> list[Message]: ...
    def done(self, message: Message) -> None: ...
    def keep_alive(self, message: Message, seconds: int) -> None: ...


class LocalQueue:
    def __init__(self):
        self.q: queue.Queue[str] = queue.Queue()

    def send(self, job_id: str) -> None:
        self.q.put(job_id)

    def receive(self, wait_seconds: int) -> list[Message]:
        try:
            return [Message(self.q.get(timeout=wait_seconds))]
        except queue.Empty:
            return []

    def done(self, message: Message) -> None:
        pass

    def keep_alive(self, message: Message, seconds: int) -> None:
        pass


class SQSQueue:
    def __init__(self, url: str, region: str, client=None):
        import boto3

        self.url = url
        self.sqs = client or boto3.client("sqs", region_name=region)

    def send(self, job_id: str) -> None:
        self.sqs.send_message(QueueUrl=self.url, MessageBody=job_id)

    def receive(self, wait_seconds: int) -> list[Message]:
        reply = self.sqs.receive_message(QueueUrl=self.url, MaxNumberOfMessages=1, WaitTimeSeconds=wait_seconds)
        return [Message(m["Body"], m["ReceiptHandle"]) for m in reply.get("Messages", [])]

    def done(self, message: Message) -> None:
        self.sqs.delete_message(QueueUrl=self.url, ReceiptHandle=message.receipt)

    def keep_alive(self, message: Message, seconds: int) -> None:
        self.sqs.change_message_visibility(QueueUrl=self.url, ReceiptHandle=message.receipt,
                                           VisibilityTimeout=seconds)
