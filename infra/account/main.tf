# Run this once, before anything else. It makes:
#  - a budget that emails you when spending grows (it does not stop the spending)
#  - a private bucket that holds Terraform's record of the main setup

terraform {
  required_version = ">= 1.11"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }
}

variable "region" {
  type    = string
  default = "us-east-2"
}

variable "alert_email" {
  description = "Where AWS sends the warnings"
  type        = string
}

variable "monthly_limit" {
  description = "Monthly budget in US dollars"
  type        = number
  default     = 20
}

provider "aws" {
  region = var.region
}

data "aws_caller_identity" "me" {}

resource "aws_budgets_budget" "monthly" {
  name         = "ai-code-checker"
  budget_type  = "COST"
  limit_amount = var.monthly_limit
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # warn at 25%, 50% and 100% of what was really spent
  dynamic "notification" {
    for_each = [25, 50, 100]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.alert_email]
    }
  }

  # and when AWS predicts that the month will go over
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.alert_email]
  }
}

resource "aws_s3_bucket" "state" {
  bucket = "ai-code-checker-state-${data.aws_caller_identity.me.account_id}"
}

# keep old versions, so a broken state file can be recovered
resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

output "state_bucket" {
  value = aws_s3_bucket.state.id
}
