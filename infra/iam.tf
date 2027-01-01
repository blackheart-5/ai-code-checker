# Who may do what. The sandbox gets nothing.

data "aws_iam_policy_document" "pods" {
  statement {
    actions = ["sts:AssumeRole", "sts:TagSession"]
    principals {
      type        = "Service"
      identifiers = ["pods.eks.amazonaws.com"]
    }
  }
}

locals {
  permissions = {
    api = [{
      Effect   = "Allow"
      Action   = ["sqs:SendMessage"]
      Resource = aws_sqs_queue.checks.arn
    }]
    worker = [
      {
        Effect = "Allow"
        # it also sends, to queue lost runs again
        Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:ChangeMessageVisibility", "sqs:SendMessage"]
        Resource = aws_sqs_queue.checks.arn
      },
      {
        Effect    = "Allow"
        Action    = ["cloudwatch:PutMetricData"]
        Resource  = "*" # AWS offers no narrower choice, so the namespace is limited instead
        Condition = { StringEquals = { "cloudwatch:namespace" = local.name } }
      },
    ]
  }
}

resource "aws_iam_role" "pod" {
  for_each           = local.permissions
  name               = "${local.name}-${each.key}"
  assume_role_policy = data.aws_iam_policy_document.pods.json
}

resource "aws_iam_role_policy" "pod" {
  for_each = local.permissions
  role     = aws_iam_role.pod[each.key].name
  policy   = jsonencode({ Version = "2012-10-17", Statement = each.value })
}

# gives the role to pods that use this service account, so no keys are stored
resource "aws_eks_pod_identity_association" "pod" {
  for_each        = local.permissions
  cluster_name    = module.eks.cluster_name
  namespace       = "checker"
  service_account = each.key
  role_arn        = aws_iam_role.pod[each.key].arn
}
