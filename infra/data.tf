# The queue and the database.

resource "aws_sqs_queue" "dead" {
  name                      = "${local.name}-dead"
  message_retention_seconds = 1209600 # 14 days, to leave time to look at them
  sqs_managed_sse_enabled   = true    # encrypted
}

resource "aws_sqs_queue" "checks" {
  name                       = local.name
  visibility_timeout_seconds = 900 # the same as elasticmq.conf
  sqs_managed_sse_enabled    = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dead.arn
    maxReceiveCount     = 3
  })
}

resource "aws_security_group" "database" {
  name_prefix = "${local.name}-database-"
  description = "Only the system nodes may connect, not the sandbox nodes"
  vpc_id      = module.vpc.vpc_id
  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "database" {
  security_group_id            = aws_security_group.database.id
  referenced_security_group_id = aws_security_group.system.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_db_instance" "main" {
  identifier        = local.name
  engine            = "postgres"
  engine_version    = "16"
  instance_class    = "db.t4g.micro"
  allocated_storage = 20
  storage_type      = "gp3"
  storage_encrypted = true

  db_name                     = "checker"
  username                    = "checker"
  manage_master_user_password = true # AWS makes the password and keeps it out of our files

  db_subnet_group_name   = module.vpc.database_subnet_group_name
  vpc_security_group_ids = [aws_security_group.database.id]
  publicly_accessible    = false

  # this is a demo: no copy is kept when it is deleted
  skip_final_snapshot     = true
  backup_retention_period = 1
}
