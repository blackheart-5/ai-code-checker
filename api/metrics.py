"""Numbers that show whether the checker is healthy.

They are always written to the log. On AWS they also go to CloudWatch.
"""
import logging
import os

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

NAMESPACE = os.environ.get("METRICS_NAMESPACE")
cloudwatch = NAMESPACE and boto3.client(
    "cloudwatch", config=Config(connect_timeout=2, read_timeout=5, retries={"total_max_attempts": 2}))
log = logging.getLogger("metrics")


def record(**values):
    """Record numbers such as CheckTime=83 (seconds) or Flagged=1 (a count)."""
    log.info(" ".join(f"{name}={value:g}" for name, value in values.items()))
    if not cloudwatch:
        return
    try:
        cloudwatch.put_metric_data(Namespace=NAMESPACE, MetricData=[
            {"MetricName": name, "Value": value,
             "Unit": "Seconds" if name in ("QueueWait", "CheckTime") else "Count"}
            for name, value in values.items()])
    except (BotoCoreError, ClientError):
        # a missing number must never stop a check
        log.exception("Could not send metrics")
