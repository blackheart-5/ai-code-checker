output "cluster_name" {
  value = module.eks.cluster_name
}

output "region" {
  value = var.region
}

output "webhook_url" {
  description = "Put this in the GitHub App's webhook settings"
  value       = "${aws_apigatewayv2_api.public.api_endpoint}/webhooks/github"
}

output "queue_url" {
  value = aws_sqs_queue.checks.url
}

output "images" {
  value = { for name, repo in aws_ecr_repository.app : name => repo.repository_url }
}

output "database_host" {
  value = aws_db_instance.main.address
}

output "database_secret" {
  description = "Where AWS keeps the database password"
  value       = aws_db_instance.main.master_user_secret[0].secret_arn
}

output "deploy_role" {
  description = "For the GitHub Actions variable AWS_ROLE"
  value       = one(aws_iam_role.deploy[*].arn)
}
