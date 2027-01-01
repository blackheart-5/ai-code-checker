# The public HTTPS address for GitHub:
# API Gateway (public, HTTPS) -> private link -> system node -> API pods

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

resource "aws_vpc_security_group_egress_rule" "entrance" {
  security_group_id = aws_security_group.entrance.id
  description       = "To the API on the nodes"
  cidr_ipv4         = module.vpc.vpc_cidr_block
  ip_protocol       = "tcp"
  from_port         = local.api_port
  to_port           = local.api_port
}

# Cloud Map is an address book. API Gateway looks up here where the API runs.
# A load balancer would also follow nodes that get replaced. This does not:
# run "terraform apply" again if the system node changes.
resource "aws_service_discovery_http_namespace" "main" {
  name = local.name
}

resource "aws_service_discovery_service" "api" {
  name         = "api"
  namespace_id = aws_service_discovery_http_namespace.main.id
}

data "aws_instances" "system" {
  instance_tags = {
    "eks:cluster-name"   = module.eks.cluster_name
    "eks:nodegroup-name" = split(":", module.eks.eks_managed_node_groups["system"].node_group_id)[1]
  }
  instance_state_names = ["running"]
}

resource "aws_service_discovery_instance" "api" {
  service_id  = aws_service_discovery_service.api.id
  instance_id = "system-node"
  attributes = {
    AWS_INSTANCE_IPV4 = data.aws_instances.system.private_ips[0]
    AWS_INSTANCE_PORT = local.api_port
  }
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
  integration_uri    = aws_service_discovery_service.api.arn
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
