# A dashboard and two alarms.

resource "aws_sns_topic" "alarms" {
  name = "${local.name}-alarms"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

locals {
  alarms = {
    "checks-failing" = {
      description = "A check failed 3 times and was put aside"
      metric      = "ApproximateNumberOfMessagesVisible"
      queue       = aws_sqs_queue.dead.name
      above       = 0
    }
    "checks-waiting" = {
      description = "A pull request has waited over 15 minutes, so the worker may be down"
      metric      = "ApproximateAgeOfOldestMessage"
      queue       = aws_sqs_queue.checks.name
      above       = 900
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "queue" {
  for_each            = local.alarms
  alarm_name          = "${local.name}-${each.key}"
  alarm_description   = each.value.description
  namespace           = "AWS/SQS"
  metric_name         = each.value.metric
  dimensions          = { QueueName = each.value.queue }
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = each.value.above
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = local.name
  dashboard_body = jsonencode({ widgets = [
    for i, w in [
      { title = "Waiting in the queue (seconds)", stat = "Average", metrics = [[local.name, "QueueWait"]] },
      { title = "Time for one check (seconds)", stat = "Average", metrics = [[local.name, "CheckTime"]] },
      { title = "Results", stat = "Sum", metrics = [[local.name, "Passed"], [local.name, "Flagged"], [local.name, "Incomplete"], [local.name, "Error"]] },
      { title = "Put aside after 3 failures", stat = "Maximum", metrics = [["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", aws_sqs_queue.dead.name]] },
      ] : {
      type   = "metric"
      x      = (i % 2) * 12
      y      = floor(i / 2) * 6
      width  = 12
      height = 6
      properties = {
        title = w.title, stat = w.stat, metrics = w.metrics, region = var.region, period = 300, view = "timeSeries"
      }
    }
  ] })
}
