# Lets GitHub Actions deploy without a stored AWS key.
# GitHub proves which repository and branch is running, and AWS gives it a short login.

locals {
  deploys = var.github_repo == "" ? 0 : 1
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = local.deploys
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "deploy" {
  count = local.deploys
  name  = "${local.name}-deploy"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = aws_iam_openid_connect_provider.github[0].arn }
      # both must match exactly: our repository, and our main branch
      Condition = { StringEquals = {
        "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
        "token.actions.githubusercontent.com:sub" = "repo:${var.github_repo}:ref:refs/heads/${var.github_branch}"
      } }
    }]
  })
}

resource "aws_iam_role_policy" "deploy" {
  count = local.deploys
  role  = aws_iam_role.deploy[0].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "ecr:GetAuthorizationToken", Resource = "*" },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:CompleteLayerUpload",
          "ecr:DescribeImages", "ecr:GetDownloadUrlForLayer", "ecr:InitiateLayerUpload",
          "ecr:PutImage", "ecr:UploadLayerPart",
        ]
        Resource = [for repo in aws_ecr_repository.app : repo.arn]
      },
      { Effect = "Allow", Action = "eks:DescribeCluster", Resource = module.eks.cluster_arn },
    ]
  })
}

# inside the cluster it may only change the checker's own namespace
resource "aws_eks_access_entry" "deploy" {
  count         = local.deploys
  cluster_name  = module.eks.cluster_name
  principal_arn = aws_iam_role.deploy[0].arn
}

resource "aws_eks_access_policy_association" "deploy" {
  count         = local.deploys
  cluster_name  = module.eks.cluster_name
  principal_arn = aws_eks_access_entry.deploy[0].principal_arn
  policy_arn    = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSEditPolicy"
  access_scope {
    type       = "namespace"
    namespaces = ["checker"]
  }
}
