"""The queue between the API and the worker."""
import os

import boto3
from botocore.config import Config

# give up quickly, because GitHub waits only 10 seconds for the API
CONFIG = Config(connect_timeout=2, retries={"total_max_attempts": 2})

if "QUEUE_URL" in os.environ:
    QUEUE_URL = os.environ["QUEUE_URL"]
    sqs = boto3.client("sqs", config=CONFIG)
else:
    # the local queue from compose.yaml, which accepts any credentials
    QUEUE_URL = "http://127.0.0.1:9324/000000000000/checks"
    sqs = boto3.client("sqs", config=CONFIG, endpoint_url="http://127.0.0.1:9324",
                       region_name="us-east-1", aws_access_key_id="local",
                       aws_secret_access_key="local")  # noqa: S106


def send(run_id):
    sqs.send_message(QueueUrl=QUEUE_URL, MessageBody=str(run_id))


def receive(wait=20):
    """Wait for one message and return it, or None."""
    messages = sqs.receive_message(
        QueueUrl=QUEUE_URL, MaxNumberOfMessages=1, WaitTimeSeconds=wait).get("Messages", [])
    return messages[0] if messages else None


def delete(message):
    sqs.delete_message(QueueUrl=QUEUE_URL, ReceiptHandle=message["ReceiptHandle"])


def retry_in(message, seconds):
    """Let a worker see the message again after a short wait."""
    sqs.change_message_visibility(
        QueueUrl=QUEUE_URL, ReceiptHandle=message["ReceiptHandle"], VisibilityTimeout=seconds)
