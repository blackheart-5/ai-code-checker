# The public HTTPS address for GitHub:
# API Gateway (public, HTTPS) -> private link -> internal load balancer -> API pods

locals {
  api_port = 30080 # the port that k8s-aws/app.yaml opens on each node
}

resource "aws_security_group" "entrance" {
  name_prefix = "${local.name}-entrance-"
  description = "API Gateway and the internal load balancer"
  vpc_id      = module.vpc.vpc_id
  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "entrance" {
  security_group_id            = aws_security_group.entrance.id
  description                  = "Only from API Gateway, which uses this same group"
  referenced_security_group_id = aws_security_group.entrance.id
  ip_protocol                  = "tcp"
  from_port                    = 80
  to_port                      = 80
}

resource "aws_vpc_security_group_egress_rule" "entrance" {
  security_group_id = aws_security_group.entrance.id
  description       = "To the load balancer and the nodes"
  cidr_ipv4         = module.vpc.vpc_cidr_block
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = local.api_port
}

resource "aws_lb" "api" {
  name               = local.name
  load_balancer_type = "network"
  internal           = true
  subnets            = module.vpc.private_subnets
  security_groups    = [aws_security_group.entrance.id]
}

resource "aws_lb_target_group" "api" {
  name     = local.name
  vpc_id   = module.vpc.vpc_id
  protocol = "TCP"
  port     = local.api_port
  health_check {
    protocol = "HTTP"
    path     = "/healthz"
  }
}

resource "aws_lb_listener" "api" {
  load_balancer_arn = aws_lb.api.arn
  port              = 80
  protocol          = "TCP"
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }
}

resource "aws_autoscaling_attachment" "api" {
  autoscaling_group_name = module.eks.eks_managed_node_groups["system"].node_group_autoscaling_group_names[0]
  lb_target_group_arn    = aws_lb_target_group.api.arn
}

resource "aws_apigatewayv2_api" "public" {
  name          = local.name
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_vpc_link" "api" {
  name               = local.name
  subnet_ids         = module.vpc.private_subnets
  security_group_ids = [aws_security_group.entrance.id]
}

resource "aws_apigatewayv2_integration" "api" {
  api_id             = aws_apigatewayv2_api.public.id
  integration_type   = "HTTP_PROXY"
  integration_method = "ANY"
  integration_uri    = aws_lb_listener.api.arn
  connection_type    = "VPC_LINK"
  connection_id      = aws_apigatewayv2_vpc_link.api.id
}

# only these two addresses are public
resource "aws_apigatewayv2_route" "api" {
  for_each  = toset(["POST /webhooks/github", "GET /healthz"])
  api_id    = aws_apigatewayv2_api.public.id
  route_key = each.key
  target    = "integrations/${aws_apigatewayv2_integration.api.id}"
}

resource "aws_apigatewayv2_stage" "public" {
  api_id      = aws_apigatewayv2_api.public.id
  name        = "$default"
  auto_deploy = true
  default_route_settings {
    throttling_rate_limit  = 10 # requests a second
    throttling_burst_limit = 20
  }
}
