# The Kubernetes cluster, with separate machines for untrusted code.

resource "aws_security_group" "system" {
  name_prefix = "${local.name}-system-"
  description = "Nodes that run our own programs"
  vpc_id      = module.vpc.vpc_id
  lifecycle {
    create_before_destroy = true
  }
}

module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "21.31.0"

  name               = local.name
  kubernetes_version = var.kubernetes_version
  upgrade_policy     = { support_type = "STANDARD" } # never pay for extended support

  vpc_id     = module.vpc.vpc_id
  subnet_ids = module.vpc.private_subnets

  # the proxy has the fixed address 10.96.80.80, as on kind
  service_ipv4_cidr = "10.96.0.0/16"

  # GitHub Actions deploys from outside, so the address is public. Every call still needs an AWS login.
  endpoint_public_access                   = true
  enable_cluster_creator_admin_permissions = true

  addons = {
    coredns                = {}
    kube-proxy             = {}
    eks-pod-identity-agent = { before_compute = true }
    vpc-cni = {
      before_compute       = true
      configuration_values = jsonencode({ enableNetworkPolicy = "true" }) # without this, policies do nothing
    }
  }

  eks_managed_node_groups = {
    # our own programs
    system = {
      ami_type       = "AL2023_x86_64_STANDARD"
      instance_types = ["t3.medium"]
      min_size       = 1
      max_size       = 2
      desired_size   = 1
      labels         = { role = "system" }

      # marks these nodes, so that only they may reach the database
      vpc_security_group_ids = [aws_security_group.system.id]
    }

    # untrusted code only: the taint keeps everything else away
    sandbox = {
      ami_type       = "AL2023_x86_64_STANDARD"
      instance_types = ["t3.medium"]
      min_size       = 1
      max_size       = 2
      desired_size   = 1
      labels         = { role = "sandbox" }
      taints         = { sandbox = { key = "sandbox", value = "true", effect = "NO_SCHEDULE" } }

      cloudinit_pre_nodeadm = [
        {
          content_type = "text/x-shellscript; charset=\"us-ascii\""
          content = templatefile("${path.module}/files/install-gvisor.sh", {
            release = var.gvisor_release
            sha512  = var.gvisor_sha512
          })
        },
        {
          content_type = "application/node.eks.aws"
          content      = file("${path.module}/files/gvisor-node.yaml")
        },
      ]
    }
  }

  # the load balancer may reach the API on the nodes
  node_security_group_additional_rules = {
    api = {
      type                     = "ingress"
      protocol                 = "tcp"
      from_port                = local.api_port
      to_port                  = local.api_port
      source_security_group_id = aws_security_group.entrance.id
    }
  }
}
